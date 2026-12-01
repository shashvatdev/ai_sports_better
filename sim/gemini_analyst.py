"""Free match analysis with Google Gemini + Google Search grounding (PICKER=gemini, the default).

Uses the Gemini REST API directly (no extra packages). Produces the same analysis
dict as sim/analyst.py, so the bet rules (analyst.decide) and the dashboard are shared.
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import config
from .analyst import SYSTEM, _clean, _prompt

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

FORMAT = """
When your research is done, reply with ONLY one JSON object (no other text) with exactly these keys:
{
  "pick": "<exactly one of the outcome names given>",
  "win_probability": <number between 0 and 1>,
  "confidence": "Low" | "Medium" | "High",
  "summary": "<2-3 sentence verdict>",
  "factors": {
    "recent_form": "...", "home_away": "...", "head_to_head": "...",
    "injuries_suspensions": "...", "expected_lineup": "...", "key_players": "...",
    "bench_rotation": "...", "context": "..."
  },
  "risks": ["<what could make this bet lose>", "..."]
}"""


def _post(api_key, body):
    url = URL.format(model=config.GEMINI_MODEL)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def _extract_json(text):
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def analyse(candidate, api_key):
    """Return the analysis dict for one candidate, or None."""
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM + "\n" + FORMAT}]},
        "contents": [{"role": "user", "parts": [{"text": _prompt(candidate)}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }
    data = None
    for attempt in range(3):
        try:
            data = _post(api_key, body)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < 2:
                time.sleep(20 * (attempt + 1))   # free-tier rate limit: wait and retry
                continue
            print(f"Gemini API error {e.code}: {e.read()[:300]!r}")
            return None
        except urllib.error.URLError as e:
            print(f"Could not reach the Gemini API: {e}")
            return None
    if not data:
        return None

    cands = data.get("candidates") or []
    if not cands:
        print(f"Gemini returned no answer: {str(data.get('promptFeedback', ''))[:200]}")
        return None
    parts = (cands[0].get("content") or {}).get("parts") or []
    a = _extract_json("".join(p.get("text", "") for p in parts))
    if not isinstance(a, dict) or not isinstance(a.get("factors"), dict):
        print("Could not parse Gemini's JSON answer.")
        return None

    # Sources come from the grounding metadata (the pages Google Search actually returned).
    chunks = (cands[0].get("groundingMetadata") or {}).get("groundingChunks") or []
    a["sources"] = [c["web"]["uri"] for c in chunks if isinstance(c.get("web"), dict) and c["web"].get("uri")]
    if a.get("confidence") not in ("Low", "Medium", "High"):
        a["confidence"] = "Low"
    for k in ("recent_form", "home_away", "head_to_head", "injuries_suspensions",
              "expected_lineup", "key_players", "bench_rotation", "context"):
        a["factors"][k] = str(a["factors"].get(k, "not found"))[:600]
    a["summary"] = str(a.get("summary", ""))[:800]
    if not isinstance(a.get("risks"), list):
        a["risks"] = []
    a = _clean(a, candidate)
    if a:
        a["model"] = config.GEMINI_MODEL
    return a
