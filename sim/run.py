"""One simulation run: settle finished bets, then place new virtual bets.

Usage:  ODDS_API_KEY=... python -m sim.run
Writes docs/ledger.json (all bets) and docs/upcoming.json (matches seen this run).
"""
import json
import os
import time
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .ledger import (balances, bets_placed_on, ist, make_bet, new_ledger, parse_iso,
                     settle_from_results)
from .model import consensus, value_pick
from .odds_api import OddsAPI

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "docs" / "ledger.json"
UPCOMING = ROOT / "docs" / "upcoming.json"


def load_ledger():
    if LEDGER.exists():
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    return new_ledger()


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def credits_ok(api, cost):
    return api.remaining is None or api.remaining - cost >= config.CREDITS_RESERVE


def result_due(bet, now):
    """True once the match has probably finished, so we only pay for score lookups when useful."""
    key = bet["sport_key"]
    hours = config.SETTLE_AFTER_HOURS.get(key) or config.SETTLE_AFTER_HOURS.get(key.split("_")[0], 3)
    return now >= parse_iso(bet["commence_time"]) + timedelta(hours=hours)


def settle_only(ledger, api, now):
    """Cheap run between the daily pick runs: settle finished matches, nothing else."""
    notes = []
    due_keys = sorted({b["sport_key"] for b in ledger["bets"] if b["status"] == "pending" and result_due(b, now)})
    results = {}
    for key in due_keys:
        if not credits_ok(api, 2):
            notes.append("low API credits, settlement postponed")
            break
        try:
            for r in api.scores(key, days_from=3):
                results[r["id"]] = r
        except urllib.error.HTTPError as e:
            notes.append(f"scores {key}: HTTP {e.code}")
    return settle_from_results(ledger, results, now), notes


def main():
    now = datetime.now(timezone.utc)
    ledger = load_ledger()
    api = OddsAPI(os.getenv("ODDS_API_KEY", "").strip())

    # 1) Settle bets whose matches have finished
    settled, notes = settle_only(ledger, api, now)

    if os.getenv("RUN_MODE", "full").strip().lower() == "settle":
        bal, locked, _ = balances(ledger)
        ledger.setdefault("runs", []).insert(0, {
            "time": ist(now), "kind": "results", "settled": settled, "new_bets": 0, "balance": bal,
            "credits_remaining": api.remaining, "note": "; ".join(notes)})
        ledger["runs"] = ledger["runs"][:300]
        write_json(LEDGER, ledger)
        print(f"Settle-only run: settled {settled}, balance ₹{bal:.2f}, credits left {api.remaining}.")
        return

    active = api.active_sports()
    sport_keys = [k for k in config.SPORT_KEYS if k in active][: config.MAX_SPORTS_PER_RUN]

    # 2) Fetch odds and place new bets
    bal, _, _ = balances(ledger)
    today = ist(now)[:10]
    slots = max(0, config.MAX_BETS_PER_DAY - bets_placed_on(ledger, today))
    already = {b["match_id"] for b in ledger["bets"]}
    window_end = now + timedelta(hours=config.BET_WINDOW_HOURS)
    events, upcoming = {}, []
    for key in sport_keys:
        if not credits_ok(api, 1):
            notes.append("low API credits, odds skipped")
            break
        try:
            data = api.odds(key, config.ODDS_REGIONS)
        except urllib.error.HTTPError as e:
            notes.append(f"odds {key}: HTTP {e.code}")
            continue
        for ev in data:
            start = parse_iso(ev["commence_time"])
            if not (now + timedelta(minutes=15) <= start <= window_end):
                continue
            ev["sport_key"] = key
            ev.setdefault("sport_title", active[key].get("title", key))
            events[ev["id"]] = ev

    mode = config.PICKER
    key_env = {"gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}.get(mode)
    if key_env and not os.getenv(key_env, "").strip():
        notes.append(f"{key_env} missing, used the value model instead")
        mode = "value"

    picks = []
    candidates = []
    analyses = {}
    for ev in events.values():
        c = consensus(ev)
        entry = {"id": ev["id"], "sport": "Cricket" if ev["sport_key"].startswith("cricket") else "Football",
                 "league": ev.get("sport_title", ""), "match": f"{ev['home_team']} vs {ev['away_team']}",
                 "start": ist(parse_iso(ev["commence_time"])), "probs": {}, "offered": {}, "n_books": 0}
        if c:
            probs, offered, n = c
            # Always show outcomes as home, draw, away (consensus() returns them in arbitrary order)
            order = [x for x in (ev["home_team"], "Draw", ev["away_team"]) if x in probs] + \
                    [x for x in probs if x not in (ev["home_team"], "Draw", ev["away_team"])]
            probs = {k: probs[k] for k in order}
            offered = {k: offered[k] for k in order}
            entry.update(probs={k: round(v, 4) for k, v in probs.items()},
                         offered={k: v["price"] for k, v in offered.items()}, n_books=n)
            if ev["id"] not in already:
                candidates.append({"match_id": ev["id"], "match": entry["match"], "league": entry["league"],
                                   "sport": entry["sport"],
                                   "start": entry["start"], "probs": probs, "offered": offered})
                if mode == "value":
                    p = value_pick(ev)
                    if p:
                        p["match_id"] = ev["id"]
                        p["model"] = "value"
                        picks.append(p)
        upcoming.append(entry)

    if mode in ("gemini", "claude") and slots and bal >= config.BUST_BELOW:
        from .analyst import decide
        if mode == "gemini":
            from . import gemini_analyst
            gkey = os.getenv("GEMINI_API_KEY", "").strip()
            analyse = lambda c: gemini_analyst.analyse(c, gkey)  # noqa: E731
        else:
            from .analyst import analyse
        shortlist = [c for c in candidates if max(c["probs"].values()) >= config.SHORTLIST_MIN_FAV_PROB]
        shortlist.sort(key=lambda c: max(c["probs"].values()), reverse=True)
        for i, c in enumerate(shortlist[: config.MAX_ANALYSES_PER_RUN]):
            if len(picks) >= slots:
                break
            if mode == "gemini" and i:
                time.sleep(config.GEMINI_PAUSE_SECONDS)
            print(f"Analysing {c['match']} ...")
            a = analyse(c)
            if not a:
                why = getattr(gemini_analyst, "LAST_ERROR", "") if mode == "gemini" else ""
                notes.append(f"analysis failed for {c['match']}" + (f" ({why})" if why else ""))
                continue
            ok, why = decide(a, c)
            a["decision"] = "BET" if ok else "NO BET"
            a["no_bet_reason"] = why
            analyses[c["match_id"]] = a
            if ok:
                price = c["offered"][a["pick"]]["price"]
                picks.append({"match_id": c["match_id"], "pick": a["pick"], "odds": round(price, 2),
                              "prob": a["win_probability"], "edge": round(a["win_probability"] * price - 1, 4),
                              "market_prob": round(c["probs"][a["pick"]], 4), "confidence": a["confidence"],
                              "reason": a["summary"], "model": mode, "analysis": a})
        picks.sort(key=lambda p: p["prob"], reverse=True)
    else:
        picks.sort(key=lambda p: p.get("edge") or 0, reverse=True)
    placed = 0
    for p in picks:
        if placed >= slots:
            break
        bet = make_bet(ledger, events[p["match_id"]], p, now)
        if bet:
            ledger["bets"].append(bet)
            placed += 1
    if bal < config.BUST_BELOW:
        notes.append("BUST: balance too low, no new bets")

    bet_by_match = {b["match_id"]: b["id"] for b in ledger["bets"]}
    for u in upcoming:
        u["bet"] = bet_by_match.get(u["id"])
        u["analysis"] = analyses.get(u["id"])
    upcoming.sort(key=lambda u: u["start"])

    bal, locked, _ = balances(ledger)
    ledger.setdefault("runs", []).insert(0, {
        "time": ist(now), "kind": "picks", "settled": settled, "new_bets": placed, "balance": bal,
        "matches_seen": len(upcoming), "analysed": len(analyses), "credits_remaining": api.remaining, "picker": mode,
        "note": "; ".join(notes)})
    ledger["runs"] = ledger["runs"][:300]
    write_json(LEDGER, ledger)
    write_json(UPCOMING, {"generated": ist(now), "picker": mode,
                          "credits_remaining": api.remaining, "matches": upcoming})
    print(f"Settled {settled}, placed {placed}, balance ₹{bal:.2f} (locked ₹{locked:.2f}), "
          f"matches {len(upcoming)}, credits left {api.remaining}. {'; '.join(notes)}")


if __name__ == "__main__":
    main()
