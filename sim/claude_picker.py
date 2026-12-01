"""Optional picker that asks Claude to choose bets (PICKER=claude). Costs money per run.

Claude sees each candidate match with the bookmakers' consensus probabilities and the
offered prices, and picks up to `limit` bets with a short reason. The odds used for
the bet are always the ones from the data, never ones Claude writes.
"""
import json

from . import config

SCHEMA = {
    "type": "object",
    "properties": {
        "bets": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "match_id": {"type": "string"},
                    "pick": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["Low", "Medium", "High"]},
                    "reason": {"type": "string"},
                },
                "required": ["match_id", "pick", "confidence", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["bets"],
    "additionalProperties": False,
}

SYSTEM = (
    "You run a paper-trading sports betting simulation with virtual money. Your goal is long-run "
    "profit, so only pick a bet when you believe the true chance of the outcome is higher than the "
    "offered odds imply (probability x odds > 1). Picking zero bets is fine. Use only the match_id "
    "values and outcome names given. Write each reason in simple Hinglish, one or two sentences."
)


def claude_picks(candidates, limit):
    """candidates: list of dicts with match_id, match, league, start, probs, offered. Returns list of picks."""
    if not candidates or limit <= 0:
        return []
    import anthropic  # only needed in this mode

    lines = []
    for c in candidates:
        opts = ", ".join(f"{n}: odds {c['offered'][n]['price']:.2f} (market {c['probs'][n]:.0%})" for n in c["probs"])
        lines.append(f"- match_id={c['match_id']} | {c['match']} | {c['league']} | starts {c['start']} IST | {opts}")
    prompt = (f"Candidate matches (pick at most {limit}):\n" + "\n".join(lines))

    client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIStatusError as e:
        print(f"Claude API error {e.status_code}: {e.message}. Is run mein Claude bets skip.")
        return []
    except anthropic.APIConnectionError:
        print("Claude API se connect nahi hua. Is run mein Claude bets skip.")
        return []
    if resp.stop_reason in ("refusal", "max_tokens"):
        print(f"Claude ne jawab poora nahi diya ({resp.stop_reason}). Skip.")
        return []
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        bets = json.loads(text).get("bets", [])
    except json.JSONDecodeError:
        print("Claude ka JSON parse nahi hua. Skip.")
        return []
    by_id = {c["match_id"]: c for c in candidates}
    out = []
    for b in bets:
        c = by_id.get(b.get("match_id"))
        if not c or b.get("pick") not in c["offered"]:
            continue
        out.append({"match_id": c["match_id"], "pick": b["pick"],
                    "odds": round(c["offered"][b["pick"]]["price"], 2),
                    "prob": round(c["probs"][b["pick"]], 4),
                    "edge": round(c["probs"][b["pick"]] * c["offered"][b["pick"]]["price"] - 1, 4),
                    "confidence": b.get("confidence", "Low"), "reason": b.get("reason", "")[:400]})
        if len(out) >= limit:
            break
    return out
