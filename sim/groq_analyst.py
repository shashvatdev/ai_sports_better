"""Free match analysis with Groq (PICKER=groq).

Same research as the Gemini picker: free Google News headlines (sim/news.py). Groq runs open
models very fast through an OpenAI-compatible API, so timeouts are rare. The model is picked at
run time from what the key can use (GROQ_MODEL overrides). A model that is out of quota or
retired is skipped and the next one is tried. Output matches sim/analyst.py, so the dashboard is
shared.
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import config
from .analyst import SYSTEM, _clean, _prompt
from .gemini_analyst import FACTOR_KEYS, NEWS_RULES, _extract_json, _news_block
from .news import match_news

BASE = "https://api.groq.com/openai/v1"
LAST_ERROR = ""
_models = None
_dead = set()

# Best first. Matched as substrings against the ids Groq lists for the key.
PREFERRED = ["gpt-oss-120b", "kimi-k2", "llama-4-maverick", "qwen3", "llama-3.3-70b", "gpt-oss-20b",
             "llama-4-scout", "llama-3.1-8b"]
SKIP = re.compile(r"whisper|tts|guard|playai|orpheus|compound|distil|vision|prompt", re.I)


class ModelUnavailable(Exception):
    pass


def _request(api_key, path, body=None):
    req = urllib.request.Request(BASE + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {api_key}",
                                          "User-Agent": "betting-sim/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _post(api_key, body):
    return _request(api_key, "/chat/completions", body)


def candidate_models(api_key):
    global _models
    if _models is not None:
        return [m for m in _models if m not in _dead]
    if config.GROQ_MODEL:
        _models = [config.GROQ_MODEL]
        return _models
    ids = []
    try:
        ids = [m["id"] for m in _request(api_key, "/models").get("data", [])
               if m.get("active", True) and not SKIP.search(m.get("id", ""))]
    except Exception as e:
        print(f"Could not list Groq models ({e}); using defaults")
    ranked = []
    for pref in PREFERRED:
        ranked += [i for i in ids if pref in i and i not in ranked]
    _models = ranked[:6] or ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]
    print("Groq candidates:", ", ".join(_models))
    return _models


def _wait_seconds(e, detail):
    try:
        return min(60.0, float(e.headers.get("retry-after", "")))
    except (TypeError, ValueError, AttributeError):
        m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", detail)
        return min(60.0, (int(m.group(1) or 0) * 60 + float(m.group(2))) if m else 20.0)


def _call(api_key, model, body):
    """POST with retries. Raises ModelUnavailable for retired / out-of-quota models."""
    for attempt in range(3):
        try:
            return _post(api_key, body)
        except urllib.error.HTTPError as e:
            detail = e.read()[:500].decode("utf-8", "replace")
            if e.code in (401, 403):
                raise RuntimeError(f"Groq {e.code} (check GROQ_API_KEY)")
            if e.code == 404 or "decommissioned" in detail or "does not exist" in detail:
                raise ModelUnavailable(f"{model}: {e.code}")
            if e.code == 429:
                wait = _wait_seconds(e, detail)
                # A daily limit (or a long wait) won't clear this run: move to the next model.
                if "per day" in detail or wait >= 60 or attempt == 2:
                    raise ModelUnavailable(f"{model}: rate limit")
                time.sleep(wait + 1)
                continue
            if e.code == 400 and "json" in detail.lower() and body.get("response_format"):
                body = {k: v for k, v in body.items() if k != "response_format"}   # model lacks JSON mode
                continue
            if e.code in (500, 502, 503) and attempt < 2:
                time.sleep(10 * (attempt + 1))
                continue
            msg = re.search(r'"message":\s*"([^"]{0,90})', detail)
            raise RuntimeError(f"Groq {e.code}" + (f" ({msg.group(1)})" if msg else ""))
        except urllib.error.URLError as e:
            raise RuntimeError(f"Groq unreachable ({e.reason})")
        except (TimeoutError, OSError) as e:
            if attempt < 1:
                time.sleep(5)
                continue
            raise RuntimeError(f"Groq timed out ({type(e).__name__})")
    raise RuntimeError("Groq retries exhausted")


def _shape(outcomes):
    factors = ", ".join(f'"{k}": "..."' for k in FACTOR_KEYS)
    return ('Reply with only a JSON object of this shape:\n{"pick": one of ' + json.dumps(outcomes) +
            ', "win_probability": number 0-1, "confidence": "Low" | "Medium" | "High", "summary": "...", '
            '"factors": {' + factors + '}, "risks": ["..."], "used_headlines": [headline numbers]}')


def _analyse_with(api_key, model, candidate, news):
    outcomes = list(candidate["offered"])
    data = _call(api_key, model, {
        "model": model,
        "temperature": 0.2,
        "max_completion_tokens": 2500,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM + NEWS_RULES},
            {"role": "user", "content": _prompt(candidate) + "\n\nHEADLINES:\n" + _news_block(news) +
             "\n\nThe pick must be the most likely outcome. Keep each factor to 1-2 short sentences "
             "in plain English.\n" + _shape(outcomes)},
        ]})
    text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    a = _extract_json(re.sub(r"<think>.*?</think>", "", text, flags=re.S))
    if not isinstance(a, dict) or not isinstance(a.get("factors"), dict):
        raise RuntimeError("Groq answer had no usable JSON")
    used = [i for i in a.get("used_headlines", []) if isinstance(i, int) and 1 <= i <= len(news)]
    a["sources"] = [news[i - 1]["link"] for i in used] or [n["link"] for n in news[:5]]
    return a


def analyse(candidate, api_key):
    """Return the analysis dict for one candidate, or None (reason in LAST_ERROR)."""
    global LAST_ERROR
    LAST_ERROR = ""
    home, _, away = candidate["match"].partition(" vs ")
    news = match_news(home, away, candidate.get("sport", "Football"))

    a, tried, model = None, [], None
    for model in candidate_models(api_key):
        try:
            a = _analyse_with(api_key, model, candidate, news)
            break
        except ModelUnavailable as e:
            _dead.add(model)
            tried.append(str(e))
            print(f"Groq model unavailable, trying next: {e}")
        except RuntimeError as e:
            LAST_ERROR = f"{e} [{model}]"
            return None
    if a is None:
        LAST_ERROR = ("no usable Groq model (" + "; ".join(tried)[:150] + ")") if tried else "no Groq models found"
        return None

    if a.get("confidence") not in ("Low", "Medium", "High"):
        a["confidence"] = "Low"
    a["factors"] = {k: str(a["factors"].get(k, "not found"))[:600] for k in FACTOR_KEYS}
    a["summary"] = str(a.get("summary", ""))[:800]
    if not isinstance(a.get("risks"), list):
        a["risks"] = []
    a.pop("used_headlines", None)
    by_lower = {o.lower(): o for o in candidate["offered"]}
    a["pick"] = by_lower.get(str(a.get("pick", "")).strip().lower(), a.get("pick"))
    a = _clean(a, candidate)
    if not a:
        LAST_ERROR = f"Groq pick didn't match an outcome [{model}]"
        return None
    a["model"] = model
    return a
