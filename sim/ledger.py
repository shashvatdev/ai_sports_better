"""Wallet maths, bet placement and settlement. Pure functions, no network."""
import re
from datetime import datetime, timedelta, timezone

from . import config

IST = timezone(timedelta(hours=5, minutes=30))
SPORT_LABEL = {"soccer": "Football", "cricket": "Cricket"}


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ist(dt):
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M")


def new_ledger():
    return {"start_balance": config.START_BALANCE, "start_date": ist(datetime.now(timezone.utc))[:10],
            "bets": [], "runs": []}


def balances(ledger):
    """(balance incl. settled P/L, money locked in pending bets, available to stake)."""
    bal = ledger["start_balance"] + sum(b.get("pnl") or 0 for b in ledger["bets"] if b["status"] != "pending")
    locked = sum(b["stake"] for b in ledger["bets"] if b["status"] == "pending")
    return round(bal, 2), round(locked, 2), round(bal - locked, 2)


def stake_for(available, confidence):
    stake = min(config.MAX_STAKE, available * config.STAKE_PCT.get(confidence, 2.0) / 100)
    stake = round(stake, 2)
    return stake if stake >= config.MIN_STAKE and stake <= available else 0.0


def bets_placed_on(ledger, date_ist):
    return sum(1 for b in ledger["bets"] if b["placed"].startswith(date_ist))


def make_bet(ledger, event, pick, now):
    """Build a bet dict from an Odds API event and a pick; returns None if no money to stake."""
    bal, _, available = balances(ledger)
    if bal < config.BUST_BELOW:
        return None
    stake = stake_for(available, pick["confidence"])
    if not stake:
        return None
    start = parse_iso(event["commence_time"])
    sport = SPORT_LABEL.get(event["sport_key"].split("_")[0], event["sport_key"])
    return {
        "id": f"B{len(ledger['bets']) + 1:04d}",
        "match_id": event["id"],
        "sport_key": event["sport_key"],
        "sport": sport,
        "league": event.get("sport_title", ""),
        "match": f"{event['home_team']} vs {event['away_team']}",
        "home": event["home_team"],
        "away": event["away_team"],
        "commence_time": event["commence_time"],
        "start": ist(start),
        "placed": ist(now),
        "pick": pick["pick"],
        "odds": pick["odds"],
        "prob": pick.get("prob"),
        "market_prob": pick.get("market_prob"),
        "edge": pick.get("edge"),
        "analysis": pick.get("analysis"),
        "stake": stake,
        "confidence": pick["confidence"],
        "reason": pick.get("reason", ""),
        "model": pick.get("model", config.PICKER),
        "status": "pending",
        "settled": None,
        "score": None,
        "pnl": None,
    }


def _runs(score):
    """Cricket scores look like '287/6' or '287/6 (50 ov)'; take the runs."""
    m = re.match(r"\s*(\d+)", str(score or ""))
    return int(m.group(1)) if m else None


def winner_from_scores(bet, result):
    """Return (winner name | 'Draw' | 'VOID' | None if undecidable, score text)."""
    scores = {s.get("name"): s.get("score") for s in (result.get("scores") or [])}
    h, a = scores.get(bet["home"]), scores.get(bet["away"])
    if h is None or a is None:
        return "VOID", "no score"
    text = f"{bet['home']} {h} - {a} {bet['away']}"
    if bet["sport"] == "Cricket":
        hr, ar = _runs(h), _runs(a)
        if hr is None or ar is None:
            return None, text
        if hr == ar:
            return "VOID", text   # tie / super over: treat as void
        return (bet["home"] if hr > ar else bet["away"]), text
    try:
        hg, ag = int(h), int(a)
    except (TypeError, ValueError):
        return None, text
    if hg == ag:
        return "Draw", text
    return (bet["home"] if hg > ag else bet["away"]), text


def settle(bet, status, score, now):
    bet["status"] = status
    bet["score"] = score
    bet["settled"] = ist(now)
    if status == "won":
        bet["pnl"] = round(bet["stake"] * (bet["odds"] - 1), 2)
    elif status == "lost":
        bet["pnl"] = -bet["stake"]
    else:
        bet["pnl"] = 0.0


def settle_from_results(ledger, results_by_id, now):
    """results_by_id: {event id: Odds API score object}. Returns number settled."""
    n = 0
    for bet in ledger["bets"]:
        if bet["status"] != "pending":
            continue
        res = results_by_id.get(bet["match_id"])
        if res and res.get("completed"):
            winner, text = winner_from_scores(bet, res)
            if winner is None:
                continue
            status = "void" if winner == "VOID" else ("won" if winner == bet["pick"] else "lost")
            settle(bet, status, text, now)
            n += 1
        elif now - parse_iso(bet["commence_time"]) > timedelta(days=config.VOID_AFTER_DAYS):
            settle(bet, "void", "result nahi mila", now)
            n += 1
    return n
