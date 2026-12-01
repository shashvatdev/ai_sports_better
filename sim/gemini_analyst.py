"""Free match analysis with Google Gemini + Google Search grounding (PICKER=gemini, the default).

Two steps, because Gemini can't return strict JSON while using Google Search:
  1. Research: Gemini searches the web and writes a report covering every factor.
  2. Structure: a second call (no tools) turns that report into strict JSON via responseSchema.
Uses the REST API directly (no extra packages). The output matches sim/analyst.py, so the
bet rules (analyst.decide) and the dashboard are shared.
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import config
from .analyst import SYSTEM, _clean, _prompt

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
FACTOR_KEYS = ["recent_form", "home_away", "head_to_head", "injuries_suspensions",
               "expected_lineup", "key_players", "bench_rotation", "context"]
LAST_ERROR = ""   # short reason for the last failure, shown in the dashboard's update log

RESEARCH_TAIL = """
Write your research as a plain-text report with one short paragraph per factor (recent form,
home/away, head to head, injuries and suspensions, expected lineup, key players, bench and
rotation, context), then a list of risks, then your final pick (one of the outcome names),
your win probability for it (0-1) and your confidence (Low/Medium/High)."""


def _schema(outcomes):
    s = {"type": "STRING"}
    return {
        "type": "OBJECT",
        "properties": {
            "pick": {"type": "STRING", "enum": list(outcomes)},
            "win_probability": {"type": "NUMBER"},
            "confidence": {"type": "STRING", "enum": ["Low", "Medium", "High"]},
            "summary": s,
            "factors": {"type": "OBJECT", "properties": {k: s for k in FACTOR_KEYS}, "required": FACTOR_KEYS},
            "risks": {"type": "ARRAY", "items": s},
        },
        "required": ["pick", "win_probability", "confidence", "summary", "factors", "risks"],
    }


def _post(api_key, body):
    url = URL.format(model=config.GEMINI_MODEL)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def _call(api_key, body):
    """POST with retries on rate limits / server errors. Returns (response json, error string)."""
    for attempt in range(3):
        try:
            return _post(api_key, body), ""
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            if e.code in (429, 500, 503) and attempt < 2:
                time.sleep(25 * (attempt + 1))
                continue
            print(f"Gemini API error {e.code}: {detail}")
            msg = re.search(r'"message":\s*"([^"]{0,90})', detail)
            return None, f"Gemini {e.code}" + (f" ({msg.group(1)})" if msg else "")
        except urllib.error.URLError as e:
            return None, f"Gemini unreachable ({e.reason})"
    return None, "Gemini retries exhausted"


def _text(data):
    cands = (data or {}).get("candidates") or []
    if not cands:
        return "", None
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts), cands[0]


def _extract_json(text):
    text = re.sub(r"```(?:json)?", "", text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def analyse(candidate, api_key):
    """Return the analysis dict for one candidate, or None (reason in LAST_ERROR)."""
    global LAST_ERROR
    LAST_ERROR = ""
    outcomes = list(candidate["offered"])

    # Step 1: grounded research
    research, err = _call(api_key, {
        "systemInstruction": {"parts": [{"text": SYSTEM + RESEARCH_TAIL}]},
        "contents": [{"role": "user", "parts": [{"text": _prompt(candidate)}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.3},
    })
    if err:
        LAST_ERROR = err
        return None
    report, cand = _text(research)
    if not report.strip():
        fb = str((research or {}).get("promptFeedback") or (cand or {}).get("finishReason") or "empty")
        LAST_ERROR = f"Gemini gave no report ({fb[:60]})"
        return None
    chunks = ((cand or {}).get("groundingMetadata") or {}).get("groundingChunks") or []
    sources = [c["web"]["uri"] for c in chunks if isinstance(c.get("web"), dict) and c["web"].get("uri")]

    # Step 2: structure the report as strict JSON (no tools, so JSON mode is allowed)
    time.sleep(2)
    structured, err = _call(api_key, {
        "contents": [{"role": "user", "parts": [{"text":
            "Convert this match research into the JSON schema. Use only facts from the report; "
            "write 'not found' for missing factors. Keep each factor to 1-2 short sentences in plain English. "
            f"The pick must be exactly one of: {', '.join(outcomes)}.\n\nREPORT:\n{report}"}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                             "responseSchema": _schema(outcomes)},
    })
    a = _extract_json(_text(structured)[0]) if not err else None
    if not isinstance(a, dict):
        a = _extract_json(report)   # fall back to JSON written inside the report, if any
    if not isinstance(a, dict) or not isinstance(a.get("factors"), dict):
        LAST_ERROR = err or "Gemini answer had no usable JSON"
        return None

    a["sources"] = sources
    if a.get("confidence") not in ("Low", "Medium", "High"):
        a["confidence"] = "Low"
    for k in FACTOR_KEYS:
        a["factors"][k] = str(a["factors"].get(k, "not found"))[:600]
    a["summary"] = str(a.get("summary", ""))[:800]
    if not isinstance(a.get("risks"), list):
        a["risks"] = []
    a = _clean(a, candidate)
    if not a:
        LAST_ERROR = "Gemini pick didn't match an outcome"
        return None
    a["model"] = config.GEMINI_MODEL
    return a
