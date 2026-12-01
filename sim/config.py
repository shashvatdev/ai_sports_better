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

# Betting rules
START_BALANCE = 1000.0
STAKE_PCT = {"Low": 2.0, "Medium": 3.0, "High": 5.0}   # % of available balance
MAX_STAKE = 50.0
MIN_STAKE = 5.0
MAX_BETS_PER_DAY = 5
BUST_BELOW = 50.0

# Which matches to consider: starting between 15 minutes and this many hours from now
BET_WINDOW_HOURS = 30
# Hours after kick-off before we look up a result (saves API credits)
SETTLE_AFTER_HOURS = {"soccer": 2.5, "cricket": 4.5, "cricket_odi": 9}
# A pending bet whose match has no result this many days after start is voided
VOID_AFTER_DAYS = 5

# Value model
MIN_BOOKMAKERS = 4      # need enough bookmakers for a reliable consensus
MIN_EDGE = 0.03         # bet only if expected value >= +3%
MAX_ODDS = 5.0          # skip long shots
MIN_PROB = 0.20

# Picker (which AI researches the matches):
#   "gemini" (default) - Google Gemini + Google Search, free tier. Needs GEMINI_API_KEY.
#   "claude"           - Claude + web search, deeper but paid. Needs ANTHROPIC_API_KEY.
#   "value"            - free odds-only model, no research.
# Both AI pickers only bet when they rate the pick a strong favourite (rules below).
PICKER = os.getenv("PICKER", "").strip().lower() or "gemini"
if PICKER == "analyst":   # old name for the Claude picker
    PICKER = "claude"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "").strip() or "claude-opus-5-5"
# Leave GEMINI_MODEL empty to auto-pick the newest available Flash model (recommended).
GEMINI_MODEL_OVERRIDE = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_MODEL = GEMINI_MODEL_OVERRIDE or "auto"
GEMINI_FALLBACK_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
# Google Search grounding needs a billing-enabled Gemini project; off = free Google News research.
GEMINI_GROUNDING = os.getenv("GEMINI_GROUNDING", "").strip().lower() in ("1", "true", "yes")
GEMINI_PAUSE_SECONDS = 12  # gap between Gemini calls to stay under free-tier rate limits

# Analyst settings
MAX_ANALYSES_PER_RUN = int(os.getenv("MAX_ANALYSES_PER_RUN", "") or 8)   # matches researched per day (cost driver)
MAX_SEARCHES_PER_MATCH = 8
SHORTLIST_MIN_FAV_PROB = 0.50   # only research matches with a clear favourite
MIN_WIN_PROB = 0.60             # bet only if AI rates the pick >= 60% to win
MAX_OVER_MARKET = 0.15          # skip if AI is >15 points more optimistic than the market
