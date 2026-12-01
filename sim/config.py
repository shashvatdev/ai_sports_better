"""All tunable settings in one place. Environment variables override the defaults."""
import os

# The Odds API sport keys to scan. Only the ones currently in season are used
# (the season list call is free). Each scanned sport costs 1 credit per run.
SPORT_KEYS = [
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_uefa_champs_league",
    "soccer_italy_serie_a",
    "cricket_international_t20",
    "cricket_odi",
    "cricket_ipl",
    "cricket_big_bash",
]
MAX_SPORTS_PER_RUN = int(os.getenv("MAX_SPORTS_PER_RUN", "6"))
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
BET_WINDOW_HOURS = 24
# A pending bet whose match has no result this many days after start is voided
VOID_AFTER_DAYS = 5

# Value model
MIN_BOOKMAKERS = 4      # need enough bookmakers for a reliable consensus
MIN_EDGE = 0.03         # bet only if expected value >= +3%
MAX_ODDS = 5.0          # skip long shots
MIN_PROB = 0.20

# Picker: "value" (free, odds-based) or "claude" (needs ANTHROPIC_API_KEY, paid)
PICKER = os.getenv("PICKER", "value").strip().lower() or "value"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "").strip() or "claude-opus-5-5"
