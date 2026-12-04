"""All tunable settings in one place. Environment variables override the defaults."""
import os

# The Odds API sport keys to scan. Only the ones currently in season are used
# (the season list call is free). Each scanned sport costs 1 credit per run.
SPORT_KEYS = [
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_uefa_champs_league",
    "soccer_italy_serie_a",
    "soccer_germany_bundesliga",
    "soccer_france_ligue_one",
    "soccer_uefa_europa_league",
    "soccer_efl_champ",
    "soccer_netherlands_eredivisie",
    "cricket_international_t20",
    "cricket_odi",
    "cricket_ipl",
    "cricket_big_bash",
]
MAX_SPORTS_PER_RUN = int(os.getenv("MAX_SPORTS_PER_RUN", "") or 10)
ODDS_REGIONS = "eu"            # 1 region = 1 credit per sport
CREDITS_RESERVE = 20           # stop calling the API when fewer credits remain

# Betting rules: a bet is placed on EVERY match in the window that has odds, always on the
# most probable outcome. There are no thresholds and no daily bet limit.
START_BALANCE = 1000.0
STAKE_PCT = {"Low": 1.0, "Medium": 2.0, "High": 3.0}   # % of available balance
MAX_STAKE = 50.0
MIN_STAKE = 1.0
BUST_BELOW = 50.0

# Which matches to consider: starting between 15 minutes and this many hours from now
BET_WINDOW_HOURS = 30
# Hours after kick-off before we look up a result (saves API credits)
SETTLE_AFTER_HOURS = {"soccer": 2.5, "cricket": 4.5, "cricket_odi": 9}
# A pending bet whose match has no result this many days after start is voided
VOID_AFTER_DAYS = 5

# Market model: one bookmaker is enough to know the favourite
MIN_BOOKMAKERS = 1

# Picker (which AI researches the matches):
#   "groq" (default)   - Groq (fast open models) + free Google News headlines, free tier. Needs GROQ_API_KEY.
#   "gemini"           - Google Gemini + free Google News headlines, free tier. Needs GEMINI_API_KEY.
#   "claude"           - Claude + web search, deeper but paid. Needs ANTHROPIC_API_KEY.
#   "value"            - free odds-only model: bets the bookmakers' favourite, no research.
# If the picker's key is missing, groq falls back to gemini, then to "value".
# Every match gets a bet. Matches the AI does not research (or whose research fails) are bet on
# the bookmakers' favourite instead.
PICKER = os.getenv("PICKER", "").strip().lower() or "groq"
if PICKER == "analyst":   # old name for the Claude picker
    PICKER = "claude"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "").strip() or "claude-opus-5-5"
# Leave GEMINI_MODEL empty to auto-pick the newest available Flash model (recommended).
GEMINI_MODEL_OVERRIDE = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_MODEL = GEMINI_MODEL_OVERRIDE or "auto"
GEMINI_FALLBACK_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
# Google Search grounding needs a billing-enabled Gemini project; off = free Google News research.
GEMINI_GROUNDING = os.getenv("GEMINI_GROUNDING", "").strip().lower() in ("1", "true", "yes")
# Leave GROQ_MODEL empty to auto-pick the best available model (recommended).
GROQ_MODEL = os.getenv("GROQ_MODEL", "").strip()
GROQ_PAUSE_SECONDS = 3     # gap between Groq calls (free tier has per-minute token limits)
GEMINI_PAUSE_SECONDS = 12  # gap between Gemini calls to stay under free-tier rate limits

# Analyst settings (cost control only: this limits research, never which matches get a bet)
MAX_ANALYSES_PER_RUN = int(os.getenv("MAX_ANALYSES_PER_RUN", "") or 15)   # matches researched per run
MAX_SEARCHES_PER_MATCH = 8
ANALYSIS_TIME_BUDGET_MIN = 25   # stop researching after this long (the job has a 45 min limit)
