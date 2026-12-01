"""One simulation run: settle finished bets, then place new virtual bets.

Usage:  ODDS_API_KEY=... python -m sim.run
Writes docs/ledger.json (all bets) and docs/upcoming.json (matches seen this run).
"""
import json
import os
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


def main():
    now = datetime.now(timezone.utc)
    ledger = load_ledger()
    api = OddsAPI(os.getenv("ODDS_API_KEY", "").strip())
    notes = []

    active = api.active_sports()
    sport_keys = [k for k in config.SPORT_KEYS if k in active][: config.MAX_SPORTS_PER_RUN]

    # 1) Settle pending bets
    pending_keys = sorted({b["sport_key"] for b in ledger["bets"] if b["status"] == "pending"})
    results = {}
    for key in pending_keys:
        if not credits_ok(api, 2):
            notes.append("credits kam, settlement baad mein")
            break
        try:
            for r in api.scores(key, days_from=3):
                results[r["id"]] = r
        except urllib.error.HTTPError as e:
            notes.append(f"scores {key}: HTTP {e.code}")
    settled = settle_from_results(ledger, results, now)

    # 2) Fetch odds and place new bets
    bal, _, _ = balances(ledger)
    today = ist(now)[:10]
    slots = max(0, config.MAX_BETS_PER_DAY - bets_placed_on(ledger, today))
    already = {b["match_id"] for b in ledger["bets"]}
    window_end = now + timedelta(hours=config.BET_WINDOW_HOURS)
    events, upcoming = {}, []
    for key in sport_keys:
        if not credits_ok(api, 1):
            notes.append("credits kam, odds skip")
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

    picks = []
    candidates = []
    for ev in events.values():
        c = consensus(ev)
        entry = {"id": ev["id"], "sport": "Cricket" if ev["sport_key"].startswith("cricket") else "Football",
                 "league": ev.get("sport_title", ""), "match": f"{ev['home_team']} vs {ev['away_team']}",
                 "start": ist(parse_iso(ev["commence_time"])), "probs": {}, "offered": {}, "n_books": 0}
        if c:
            probs, offered, n = c
            entry.update(probs={k: round(v, 4) for k, v in probs.items()},
                         offered={k: v["price"] for k, v in offered.items()}, n_books=n)
            if ev["id"] not in already:
                candidates.append({"match_id": ev["id"], "match": entry["match"], "league": entry["league"],
                                   "start": entry["start"], "probs": probs, "offered": offered})
                if config.PICKER != "claude":
                    p = value_pick(ev)
                    if p:
                        p["match_id"] = ev["id"]
                        p["model"] = "value"
                        picks.append(p)
        upcoming.append(entry)

    if config.PICKER == "claude" and slots and bal >= config.BUST_BELOW:
        from .claude_picker import claude_picks
        picks = claude_picks(candidates, slots)
        for p in picks:
            p["model"] = "claude"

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
        notes.append("BUST: balance bahut kam, nayi bets band")

    bet_by_match = {b["match_id"]: b["id"] for b in ledger["bets"]}
    for u in upcoming:
        u["bet"] = bet_by_match.get(u["id"])
    upcoming.sort(key=lambda u: u["start"])

    bal, locked, _ = balances(ledger)
    ledger.setdefault("runs", []).insert(0, {
        "time": ist(now), "settled": settled, "new_bets": placed, "balance": bal,
        "matches_seen": len(upcoming), "credits_remaining": api.remaining, "picker": config.PICKER,
        "note": "; ".join(notes)})
    ledger["runs"] = ledger["runs"][:300]
    write_json(LEDGER, ledger)
    write_json(UPCOMING, {"generated": ist(now), "picker": config.PICKER,
                          "credits_remaining": api.remaining, "matches": upcoming})
    print(f"Settled {settled}, placed {placed}, balance ₹{bal:.2f} (locked ₹{locked:.2f}), "
          f"matches {len(upcoming)}, credits left {api.remaining}. {'; '.join(notes)}")


if __name__ == "__main__":
    main()
