"""Tiny client for The Odds API v4 (https://the-odds-api.com). Free tier: 500 credits/month."""
import json
import urllib.parse
import urllib.request

BASE = "https://api.the-odds-api.com/v4"


class OddsAPI:
    def __init__(self, api_key):
        if not api_key:
            raise SystemExit("ODDS_API_KEY set nahi hai. README dekho.")
        self.key = api_key
        self.remaining = None
        self.used = None

    def _get(self, path, **params):
        params["apiKey"] = self.key
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": "betting-sim"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rem, used = r.headers.get("x-requests-remaining"), r.headers.get("x-requests-used")
            if rem is not None:
                self.remaining = int(float(rem))
            if used is not None:
                self.used = int(float(used))
            return json.load(r)

    def active_sports(self):
        """Free call: sports currently in season."""
        return {s["key"]: s for s in self._get("/sports") if s.get("active")}

    def odds(self, sport_key, regions):
        """Upcoming events with head-to-head (match winner) odds. Costs 1 credit per region."""
        return self._get(f"/sports/{sport_key}/odds", regions=regions, markets="h2h",
                         oddsFormat="decimal", dateFormat="iso")

    def scores(self, sport_key, days_from=3):
        """Recent results (completed within days_from). Costs 2 credits."""
        return self._get(f"/sports/{sport_key}/scores", daysFrom=days_from, dateFormat="iso")
