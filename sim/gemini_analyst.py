"""Free match analysis with Google Gemini (PICKER=gemini, the default).

Research comes from Google News headlines (sim/news.py), which is free. Gemini reads them and
returns strict JSON via responseSchema. Google Search grounding is no longer on the free tier for
new users, so it's opt-in (GEMINI_GROUNDING=1, needs a billing-enabled Gemini project).

The model is discovered at run time: GEMINI_MODEL if set, otherwise the newest available Flash
model. If a model is retired or has no free quota, the next candidate is tried automatically.
Output matches sim/analyst.py, so the dashboard is shared.
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import config
from .analyst import SYSTEM, _clean, _prompt
from .news import match_news

BASE = "https://generativelanguage.googleapis.com/v1beta"
FACTOR_KEYS = ["recent_form", "home_away", "head_to_head", "injuries_suspensions",
               "expected_lineup", "key_players", "bench_rotation", "context"]
LAST_ERROR = ""        # short reason for the last failure, shown in the dashboard's update log
_models = None         # candidate model ids for this run, best first
_dead = set()          # models that turned out to be unavailable this run


class ModelUnavailable(Exception):
    pass


def _request(api_key, path, body=None):
    req = urllib.request.Request(BASE + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def _post(api_key, model, body):
    return _request(api_key, f"/models/{model}:generateContent", body)


def _version(name):
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
    return float(m.group(1)) if m else 0.0


def candidate_models(api_key):
    """Model ids to try, best first. Uses GEMINI_MODEL if set, else lists what's available."""
    global _models
    if _models is not None:
        return [m for m in _models if m not in _dead]
    if config.GEMINI_MODEL_OVERRIDE:
        _models = [config.GEMINI_MODEL_OVERRIDE]
        return _models
    names = []
    try:
        data = _request(api_key, "/models?pageSize=1000")
        for m in data.get("models", []):
            name = m.get("name", "").split("/")[-1]
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if not name.startswith("gemini") or "flash" not in name:
                continue
            if re.search(r"image|tts|audio|live|embed|vision|thinking-exp|computer", name):
                continue
            names.append(name)
    except Exception as e:
        print(f"Could not list Gemini models ({e}); using defaults")
    # newest version first; prefer full Flash over Lite, stable over preview, aliases last
    names.sort(key=lambda n: (-_version(n), "lite" in n, "preview" in n or "exp" in n, "latest" in n, n))
    _models = names[:6] or list(config.GEMINI_FALLBACK_MODELS)
    print("Gemini candidates:", ", ".join(_models))
    return _models


def _call(api_key, model, body):
    """POST with retries on transient errors. Raises ModelUnavailable for retired / zero-quota models."""
    for attempt in range(3):
        try:
            return _post(api_key, model, body)
        except urllib.error.HTTPError as e:
            detail = e.read()[:400].decode("utf-8", "replace")
            gone = e.code in (403, 404) or "no longer available" in detail or re.search(r"limit:\s*0\b", detail)
            if gone:
                raise ModelUnavailable(f"{model}: {e.code}")
            if e.code in (429, 500, 503) and attempt < 2:
                time.sleep(25 * (attempt + 1))
                continue
            msg = re.search(r'"message":\s*"([^"]{0,90})', detail)
            raise RuntimeError(f"Gemini {e.code}" + (f" ({msg.group(1)})" if msg else ""))
        except urllib.error.URLError as e:
            raise RuntimeError(f"Gemini unreachable ({e.reason})")
        except (TimeoutError, OSError) as e:   # slow answer / dropped connection: retry once
            if attempt < 1:
                time.sleep(10)
                continue
            raise RuntimeError(f"Gemini timed out ({type(e).__name__})")
    raise RuntimeError("Gemini retries exhausted")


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
            "used_headlines": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        },
        "required": ["pick", "win_probability", "confidence", "summary", "factors", "risks", "used_headlines"],
    }


NEWS_RULES = """
You cannot browse. Use the numbered headlines below (newest reporting from the last week) plus
what you reliably know about these teams. Prefer the headlines for anything recent (injuries,
suspensions, predicted or confirmed lineups, form). Where neither gives you a fact, write
"not found" for that factor instead of guessing. List the numbers of the headlines you relied on
in used_headlines. Be honest and calibrated: if the evidence is thin, say so and lower confidence."""


def _news_block(news):
    if not news:
        return "No recent headlines were found for this match."
    return "\n".join(f"[{i}] {n['date']} · {n['source']} · {n['title']}" for i, n in enumerate(news, 1))


def _analyse_with(api_key, model, candidate, news):
    outcomes = list(candidate["offered"])
    if config.GEMINI_GROUNDING:
        # Paid projects: let Gemini search itself, then structure the report.
        research = _call(api_key, model, {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": _prompt(candidate) + "\n\nWrite a plain-text research report."}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.3}})
        report, cand = _text(research)
        chunks = ((cand or {}).get("groundingMetadata") or {}).get("groundingChunks") or []
        sources = [c["web"]["uri"] for c in chunks if isinstance(c.get("web"), dict) and c["web"].get("uri")]
        material = "RESEARCH REPORT:\n" + report
    else:
        sources = None
        material = "HEADLINES:\n" + _news_block(news)

    time.sleep(1)
    data = _call(api_key, model, {
        "systemInstruction": {"parts": [{"text": SYSTEM + ("" if config.GEMINI_GROUNDING else NEWS_RULES)}]},
        "contents": [{"role": "user", "parts": [{"text":
            _prompt(candidate) + f"\n\n{material}\n\nReturn the analysis as JSON. The pick must be the most likely outcome, exactly one of: "
            f"{', '.join(outcomes)}. Keep each factor to 1-2 short sentences in plain English."}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json",
                             "responseSchema": _schema(outcomes)}})
    a = _extract_json(_text(data)[0])
    if not isinstance(a, dict) or not isinstance(a.get("factors"), dict):
        raise RuntimeError("Gemini answer had no usable JSON")
    if sources is None:
        used = [i for i in a.get("used_headlines", []) if isinstance(i, int) and 1 <= i <= len(news)]
        sources = [news[i - 1]["link"] for i in used] or [n["link"] for n in news[:5]]
    a["sources"] = sources
    return a


def analyse(candidate, api_key):
    """Return the analysis dict for one candidate, or None (reason in LAST_ERROR)."""
    global LAST_ERROR
    LAST_ERROR = ""
    home, _, away = candidate["match"].partition(" vs ")
    news = [] if config.GEMINI_GROUNDING else match_news(home, away, candidate.get("sport", "Football"))

    a, tried = None, []
    for model in candidate_models(api_key):
        try:
            a = _analyse_with(api_key, model, candidate, news)
            break
        except ModelUnavailable as e:
            _dead.add(model)
            tried.append(str(e))
            print(f"Model unavailable, trying next: {e}")
        except RuntimeError as e:
            LAST_ERROR = f"{e} [{model}]"
            return None
    if a is None:
        LAST_ERROR = "no usable Gemini model (" + "; ".join(tried)[:150] + ")" if tried else "no Gemini models found"
        return None

    if a.get("confidence") not in ("Low", "Medium", "High"):
        a["confidence"] = "Low"
    for k in FACTOR_KEYS:
        a["factors"][k] = str(a["factors"].get(k, "not found"))[:600]
    a["summary"] = str(a.get("summary", ""))[:800]
    if not isinstance(a.get("risks"), list):
        a["risks"] = []
    a.pop("used_headlines", None)
    a = _clean(a, candidate)
    if not a:
        LAST_ERROR = f"Gemini pick didn't match an outcome [{model}]"
        return None
    a["model"] = model
    return a
