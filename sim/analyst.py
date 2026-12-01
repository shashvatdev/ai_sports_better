"""Deep match analysis with Claude + live web search (PICKER=analyst, the default).

For each shortlisted match Claude researches recent form, home/away record, head to
head, injuries and suspensions, the expected starting XI / playing XI, bench and
rotation, key players' form and match context, then calls `submit_analysis` with a
structured report. The bet decision itself is made in code (see decide()).
"""
from . import config

ANALYSIS_TOOL = {
    "name": "submit_analysis",
    "description": "Submit the final structured analysis for this match. Call exactly once, after research.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "pick": {"type": "string", "description": "Exactly one of the outcome names given."},
            "win_probability": {"type": "number", "description": "Your honest probability (0-1) that the pick wins."},
            "confidence": {"type": "string", "enum": ["Low", "Medium", "High"]},
            "summary": {"type": "string", "description": "2-3 sentence verdict in plain English."},
            "factors": {
                "type": "object",
                "properties": {
                    "recent_form": {"type": "string"},
                    "home_away": {"type": "string"},
                    "head_to_head": {"type": "string"},
                    "injuries_suspensions": {"type": "string"},
                    "expected_lineup": {"type": "string"},
                    "key_players": {"type": "string"},
                    "bench_rotation": {"type": "string"},
                    "context": {"type": "string", "description": "Motivation, fixture congestion, pitch/weather, venue."},
                },
                "required": ["recent_form", "home_away", "head_to_head", "injuries_suspensions",
                             "expected_lineup", "key_players", "bench_rotation", "context"],
                "additionalProperties": False,
            },
            "risks": {"type": "array", "items": {"type": "string"}, "description": "What could make this bet lose."},
            "sources": {"type": "array", "items": {"type": "string"}, "description": "URLs actually used."},
        },
        "required": ["pick", "win_probability", "confidence", "summary", "factors", "risks", "sources"],
        "additionalProperties": False,
    },
}

SYSTEM = """You are a professional sports betting analyst running a virtual-money simulation.
The goal is to WIN the bets that get placed, so be strict and honest: a bet is only placed when
the evidence clearly points one way. Inflated probabilities lose money.

For the match given, research with web search (prefer the latest news, official team news,
lineup and injury reports, recent results tables):
- recent form (last 5-6 matches, goals/runs scored and conceded)
- home vs away record this season, venue and pitch/conditions
- head-to-head history
- injuries, suspensions, players rested or returning
- expected starting XI / playing XI and how strong the bench is; rotation risk
- form of key players
- context: motivation, table position, fixture congestion, travel, weather

Then give your final analysis. Facts in the factors must come from your research; if you could
not find something, say "not found" for that factor instead of guessing. Write factor text and
the summary in plain English, short and specific, with numbers where possible.
win_probability is your own estimate for the pick, not the bookmaker's."""


def _prompt(c):
    opts = "\n".join(f"  - {n}: decimal odds {c['offered'][n]['price']:.2f} (bookmaker consensus {c['probs'][n]:.0%})"
                     for n in c["probs"])
    return (f"Match: {c['match']}\nCompetition: {c['league']}\nStart: {c['start']} IST\n"
            f"Outcome names and current odds:\n{opts}\n\nResearch this match and submit your analysis.")


def analyse(candidate):
    """Return the analysis dict for one candidate, or None if it could not be produced."""
    import anthropic

    client = anthropic.Anthropic()
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": config.MAX_SEARCHES_PER_MATCH},
             ANALYSIS_TOOL]
    messages = [{"role": "user", "content": _prompt(candidate)}]
    nudged = False
    for _ in range(6):
        try:
            resp = client.beta.messages.create(
                model=config.CLAUDE_MODEL,
                max_tokens=16000,
                system=SYSTEM + "\nSubmit the analysis by calling submit_analysis exactly once.",
                messages=messages,
                tools=tools,
                output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.RateLimitError:
            print("Claude rate limit; skipping analysis for this match.")
            return None
        except anthropic.APIStatusError as e:
            print(f"Claude API error {e.status_code}: {e.message}")
            return None
        except anthropic.APIConnectionError:
            print("Could not connect to the Claude API.")
            return None

        for block in resp.content:
            if block.type == "tool_use" and block.name == "submit_analysis":
                return _clean(block.input, candidate)
        if resp.stop_reason == "refusal":
            return None
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "pause_turn":
            continue  # server-side search loop paused; resend to resume
        if nudged:
            return None
        messages.append({"role": "user", "content": "Now call submit_analysis with your findings."})
        nudged = True
    return None


def _clean(a, c):
    if a.get("pick") not in c["offered"]:
        return None
    try:
        p = float(a.get("win_probability", 0))
    except (TypeError, ValueError):
        return None
    a["win_probability"] = round(min(max(p, 0.0), 0.99), 3)
    a["sources"] = [s for s in a.get("sources", []) if isinstance(s, str) and s.startswith(("http://", "https://"))][:10]
    a["risks"] = [str(r)[:300] for r in a.get("risks", [])][:6]
    a["model"] = config.CLAUDE_MODEL
    return a


def decide(analysis, candidate):
    """Apply the 'only bet when it looks like a winner' rules. Returns (bet?, reason)."""
    pick = analysis["pick"]
    p = analysis["win_probability"]
    odds = candidate["offered"][pick]["price"]
    market = candidate["probs"][pick]
    if analysis["confidence"] == "Low":
        return False, "AI confidence is Low"
    if p < config.MIN_WIN_PROB:
        return False, f"Win chance {p:.0%} is below the {config.MIN_WIN_PROB:.0%} threshold"
    if p - market > config.MAX_OVER_MARKET:
        return False, f"AI ({p:.0%}) is far more optimistic than the market ({market:.0%}), too risky"
    if p * odds < 1.0:
        return False, f"Odds of {odds:.2f} are too low: even at a {p:.0%} win chance this loses money long-term"
    return True, ""
