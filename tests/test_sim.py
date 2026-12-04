"""Offline tests: python -m unittest discover tests"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from sim import config, ledger as L, model, run

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def event(eid, home, away, start, prices_by_book, key="soccer_epl"):
    return {
        "id": eid, "sport_key": key, "sport_title": "EPL", "commence_time": start.isoformat().replace("+00:00", "Z"),
        "home_team": home, "away_team": away,
        "bookmakers": [{"key": b, "title": b, "markets": [{"key": "h2h", "outcomes": [
            {"name": n, "price": p} for n, p in prices.items()]}]} for b, prices in prices_by_book.items()],
    }


FAIR = {"A": 2.0, "Draw": 3.4, "B": 3.6}
# Two books offer A at 2.30 well above the others -> value on A.
VALUE_BOOKS = {"b1": FAIR, "b2": FAIR, "b3": FAIR, "b4": {**FAIR, "A": 2.3}, "b5": {**FAIR, "A": 2.3}}
NO_VALUE_BOOKS = {f"b{i}": FAIR for i in range(5)}


class ModelTests(unittest.TestCase):
    def test_consensus_sums_to_one(self):
        probs, offered, n = model.consensus(event("e", "A", "B", NOW, VALUE_BOOKS))
        self.assertAlmostEqual(sum(probs.values()), 1.0, places=6)
        self.assertEqual(n, 5)
        self.assertEqual(offered["A"]["price"], 2.3)  # second-best price

    def test_favourite_always_picked(self):
        p = model.favourite_pick(event("e", "A", "B", NOW, NO_VALUE_BOOKS))
        self.assertEqual(p["pick"], "A")          # highest probability, even with no value
        self.assertEqual(p["confidence"], "Medium")

    def test_single_book_is_enough(self):
        p = model.favourite_pick(event("e", "A", "B", NOW, {"b1": {"A": 4.0, "Draw": 3.5, "B": 1.9}}))
        self.assertEqual(p["pick"], "B")

    def test_no_odds_no_pick(self):
        self.assertIsNone(model.favourite_pick(event("e", "A", "B", NOW, {})))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.led = L.new_ledger()
        ev = event("e1", "A", "B", NOW + timedelta(hours=5), VALUE_BOOKS)
        pick = model.favourite_pick(ev)
        self.bet = L.make_bet(self.led, ev, pick, NOW)
        self.led["bets"].append(self.bet)

    def test_stake_rules(self):
        self.assertLessEqual(self.bet["stake"], config.MAX_STAKE)
        self.assertEqual(L.balances(self.led)[1], self.bet["stake"])

    def test_win(self):
        res = {"e1": {"completed": True, "scores": [{"name": "A", "score": "2"}, {"name": "B", "score": "1"}]}}
        L.settle_from_results(self.led, res, NOW + timedelta(hours=8))
        self.assertEqual(self.bet["status"], "won")
        self.assertAlmostEqual(self.bet["pnl"], round(self.bet["stake"] * (self.bet["odds"] - 1), 2))

    def test_draw_loses_home_pick(self):
        res = {"e1": {"completed": True, "scores": [{"name": "A", "score": "1"}, {"name": "B", "score": "1"}]}}
        L.settle_from_results(self.led, res, NOW + timedelta(hours=8))
        self.assertEqual(self.bet["status"], "lost")
        self.assertEqual(self.bet["pnl"], -self.bet["stake"])

    def test_not_completed_stays_pending(self):
        L.settle_from_results(self.led, {"e1": {"completed": False}}, NOW + timedelta(hours=6))
        self.assertEqual(self.bet["status"], "pending")

    def test_stale_bet_voided(self):
        L.settle_from_results(self.led, {}, NOW + timedelta(days=config.VOID_AFTER_DAYS + 1))
        self.assertEqual(self.bet["status"], "void")
        self.assertEqual(self.bet["pnl"], 0.0)

    def test_cricket_scores(self):
        bet = {"home": "India", "away": "Australia", "sport": "Cricket", "pick": "India"}
        w, _ = L.winner_from_scores(bet, {"scores": [{"name": "India", "score": "287/6"},
                                                     {"name": "Australia", "score": "250/10 (48.2)"}]})
        self.assertEqual(w, "India")
        w, _ = L.winner_from_scores(bet, {"scores": [{"name": "India", "score": "200/9"},
                                                     {"name": "Australia", "score": "200/7"}]})
        self.assertEqual(w, "VOID")


class FakeAPI:
    def __init__(self, events, scores=()):
        self.events, self.score_rows, self.remaining = events, list(scores), 480

    def active_sports(self):
        return {"soccer_epl": {"key": "soccer_epl", "title": "EPL", "active": True}}

    def odds(self, key, regions):
        self.remaining -= 1
        return [dict(e) for e in self.events]

    def scores(self, key, days_from=3):
        self.remaining -= 2
        return self.score_rows


class EndToEndTests(unittest.TestCase):
    def test_two_runs(self):
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            evs = [event("m1", "A", "B", NOW + timedelta(hours=6), VALUE_BOOKS),
                   event("m2", "C", "D", NOW + timedelta(hours=7), {f"b{i}": {"C": 2.0, "Draw": 3.4, "D": 3.6} for i in range(5)})]
            for e in evs:
                e.pop("sport_key"); e.pop("sport_title")  # the real API response has these differently
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
            self.assertEqual(len(led["bets"]), 2)      # every match gets a bet
            self.assertEqual([b["pick"] for b in led["bets"]], ["A", "C"])
            up = json.loads(up_path.read_text())
            self.assertEqual(len(up["matches"]), 2)
            self.assertEqual(up["matches"][0]["bet"], "B0001")
            self.assertEqual(up["matches"][1]["pick"], "C")

            # Next day: m1 finished 2-0 for A -> won; m1 not bet again.
            later = NOW + timedelta(days=1)
            scores = [{"id": "m1", "completed": True, "scores": [{"name": "A", "score": "2"}, {"name": "B", "score": "0"}]}]
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI([], scores)), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = later
                run.main()
            led = json.loads(led_path.read_text())
            self.assertEqual(led["bets"][0]["status"], "won")
            bal = L.balances(led)[0]
            self.assertGreater(bal, 1000)
            self.assertEqual(len(led["runs"]), 2)


if __name__ == "__main__":
    unittest.main()


class AnalystTests(unittest.TestCase):
    def cand(self):
        return {"match_id": "m", "match": "A vs B", "league": "EPL", "start": "x",
                "probs": {"A": 0.72, "Draw": 0.17, "B": 0.11},
                "offered": {"A": {"price": 1.45}, "Draw": {"price": 5.5}, "B": {"price": 9.0}}}

    def a(self, p, conf="High"):
        return {"pick": "A", "win_probability": p, "confidence": conf}

    def test_many_matches_all_bet(self):
        evs = [event(f"m{i}", f"H{i}", f"A{i}", NOW + timedelta(hours=2 + i),
                     {f"b{j}": {f"H{i}": 2.0, "Draw": 3.4, f"A{i}": 3.6} for j in range(5)}) for i in range(12)]
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "value"), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
        self.assertEqual(len(led["bets"]), 12)
        self.assertTrue(all(b["pick"].startswith("H") for b in led["bets"]))

    def test_weak_ai_pick_still_bet_and_failed_analysis_uses_favourite(self):
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6), {f"b{i}": {"A": 1.45, "Draw": 4.6, "B": 7.0} for i in range(5)}),
               event("m2", "C", "D", NOW + timedelta(hours=7), {f"b{i}": {"C": 3.0, "Draw": 3.2, "D": 2.4} for i in range(5)})]
        weak = {"pick": "A", "win_probability": 0.41, "confidence": "Low", "summary": "s",
                "factors": {}, "risks": [], "sources": [], "model": "test"}
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "claude"), \
                 mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}), \
                 mock.patch("sim.analyst.analyse", lambda c: dict(weak) if c["match_id"] == "m1" else None), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
        bets = {b["match_id"]: b for b in led["bets"]}
        self.assertEqual(bets["m1"]["model"], "claude")
        self.assertEqual(bets["m2"]["pick"], "D")
        self.assertEqual(bets["m2"]["model"], "market")

    def test_analyst_run_places_bet(self):
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6),
                     {f"b{i}": {"A": 1.45, "Draw": 4.6, "B": 7.0} for i in range(5)})]
        fake = {"pick": "A", "win_probability": 0.78, "confidence": "High", "summary": "s",
                "factors": {}, "risks": [], "sources": [], "model": "test"}
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "claude"), \
                 mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}), \
                 mock.patch("sim.analyst.analyse", lambda c: dict(fake)), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
            self.assertEqual(len(led["bets"]), 1)
            self.assertEqual(led["bets"][0]["analysis"]["decision"], "BET")
            up = json.loads(up_path.read_text())
            self.assertEqual(up["matches"][0]["analysis"]["pick"], "A")


NEWS = [{"title": "A v B predicted XI: A unchanged", "link": "https://news.test/1", "source": "S", "date": "01 Dec", "snippet": ""},
        {"title": "B without two centre-backs", "link": "https://news.test/2", "source": "S", "date": "01 Dec", "snippet": ""}]


def gem_json(pick="A", p=0.77):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps({
        "pick": pick, "win_probability": p, "confidence": "High", "summary": "A are in great form.",
        "factors": {"recent_form": "WWWWD", "home_away": "unbeaten at home", "head_to_head": "5-1",
                    "injuries_suspensions": "B missing 2 defenders", "expected_lineup": "full strength",
                    "key_players": "striker 6 goals in 5", "bench_rotation": "deep bench", "context": "title race"},
        "risks": ["early red card"], "used_headlines": [2]})}]}}]}


class GeminiTests(unittest.TestCase):
    def setUp(self):
        from sim import gemini_analyst as g
        self.g = g
        g._models, g._dead = None, set()
        self.p = [mock.patch.object(g, "match_news", lambda h, a, s: NEWS), mock.patch.object(g.time, "sleep", lambda s: None)]
        for x in self.p: x.start()

    def tearDown(self):
        for x in self.p: x.stop()
        self.g._models, self.g._dead = None, set()

    def test_news_mode_uses_headlines_and_json(self):
        bodies = []
        def post(key, model, body):
            bodies.append((model, body)); return gem_json()
        with mock.patch.object(self.g, "candidate_models", lambda k: ["gemini-9-flash"]), mock.patch.object(self.g, "_post", post):
            a = self.g.analyse(AnalystTests().cand(), "key")
        self.assertEqual(a["pick"], "A")
        self.assertEqual(a["sources"], ["https://news.test/2"])
        self.assertEqual(a["model"], "gemini-9-flash")
        self.assertEqual(len(bodies), 1)
        self.assertNotIn("tools", bodies[0][1])
        self.assertIn("B without two centre-backs", bodies[0][1]["contents"][0]["parts"][0]["text"])

    def test_retired_model_falls_through_to_next(self):
        import io, urllib.error
        calls = []
        def post(key, model, body):
            calls.append(model)
            if model == "old-flash":
                raise urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO(b'{"error":{"message":"no longer available to new users"}}'))
            return gem_json()
        self.g._models = ["old-flash", "new-flash"]
        with mock.patch.object(self.g, "_post", post):
            a = self.g.analyse(AnalystTests().cand(), "key")
            self.assertEqual(a["model"], "new-flash")
            self.g.analyse(AnalystTests().cand(), "key")
        self.assertEqual(calls, ["old-flash", "new-flash", "new-flash"])   # dead model not retried

    def test_zero_quota_treated_as_unavailable(self):
        import io, urllib.error
        def post(key, model, body):
            if model == "a":
                raise urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b'{"error":{"message":"Quota exceeded, limit: 0"}}'))
            return gem_json()
        self.g._models = ["a", "b"]
        with mock.patch.object(self.g, "_post", post):
            self.assertEqual(self.g.analyse(AnalystTests().cand(), "key")["model"], "b")

    def test_all_models_gone_reason(self):
        import io, urllib.error
        def post(key, model, body):
            raise urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO(b"{}"))
        self.g._models = ["a"]
        with mock.patch.object(self.g, "_post", post):
            self.assertIsNone(self.g.analyse(AnalystTests().cand(), "key"))
        self.assertIn("no usable Gemini model", self.g.LAST_ERROR)

    def test_read_timeout_does_not_crash(self):
        def post(key, model, body):
            raise TimeoutError("The read operation timed out")
        self.g._models = ["a"]
        with mock.patch.object(self.g, "_post", post):
            self.assertIsNone(self.g.analyse(AnalystTests().cand(), "key"))
        self.assertIn("timed out", self.g.LAST_ERROR)

    def test_bad_json(self):
        self.g._models = ["a"]
        with mock.patch.object(self.g, "_post", lambda k, m, b: {"candidates": [{"content": {"parts": [{"text": "nope"}]}}]}):
            self.assertIsNone(self.g.analyse(AnalystTests().cand(), "key"))
        self.assertIn("no usable JSON", self.g.LAST_ERROR)

    def test_model_listing_prefers_newest_full_flash(self):
        listing = {"models": [{"name": "models/" + n, "supportedGenerationMethods": ["generateContent"]} for n in
                   ["gemini-2.5-flash", "gemini-3.6-flash", "gemini-3.8-flash-lite", "gemini-3.8-flash", "gemini-3.8-flash-image", "gemini-3.8-pro", "gemini-3.9-flash-preview"]]}
        with mock.patch.object(self.g, "_request", lambda k, p, b=None: listing):
            models = self.g.candidate_models("key")
        self.assertEqual(models[0], "gemini-3.9-flash-preview")
        self.assertLess(models.index("gemini-3.8-flash"), models.index("gemini-3.8-flash-lite"))
        self.assertNotIn("gemini-3.8-flash-image", models)
        self.assertNotIn("gemini-3.8-pro", models)

    def test_gemini_run_places_bet(self):
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6),
                     {f"b{i}": {"A": 1.45, "Draw": 4.6, "B": 7.0} for i in range(5)})]
        self.g._models = ["a"]
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "gemini"), \
                 mock.patch.dict("os.environ", {"GEMINI_API_KEY": "x"}), \
                 mock.patch.object(self.g, "_post", lambda k, m, b: gem_json(p=0.74)), \
                 mock.patch.object(run.time, "sleep", lambda s: None), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
        self.assertEqual(len(led["bets"]), 1)
        self.assertEqual(led["bets"][0]["model"], "gemini")
        self.assertEqual(led["bets"][0]["analysis"]["model"], "a")


def groq_json(pick="A"):
    return {"choices": [{"message": {"content": gem_json(pick)["candidates"][0]["content"]["parts"][0]["text"]}}]}


class GroqTests(unittest.TestCase):
    def setUp(self):
        from sim import groq_analyst as g
        self.g = g
        g._models, g._dead = None, set()
        self.p = [mock.patch.object(g, "match_news", lambda h, a, s: NEWS), mock.patch.object(g.time, "sleep", lambda s: None)]
        for x in self.p: x.start()

    def tearDown(self):
        for x in self.p: x.stop()
        self.g._models, self.g._dead = None, set()

    def test_analyse_parses_json(self):
        bodies = []
        def post(key, body):
            bodies.append(body); return groq_json("a")    # case-insensitive pick
        self.g._models = ["m1"]
        with mock.patch.object(self.g, "_post", post):
            a = self.g.analyse(AnalystTests().cand(), "key")
        self.assertEqual(a["pick"], "A")
        self.assertEqual(a["model"], "m1")
        self.assertEqual(a["sources"], ["https://news.test/2"])
        self.assertIn("B without two centre-backs", bodies[0]["messages"][1]["content"])

    def test_daily_limit_moves_to_next_model(self):
        import io, urllib.error
        calls = []
        def post(key, body):
            calls.append(body["model"])
            if body["model"] == "m1":
                raise urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b'{"error":{"message":"Rate limit reached: tokens per day (TPD)"}}'))
            return groq_json()
        self.g._models = ["m1", "m2"]
        with mock.patch.object(self.g, "_post", post):
            self.assertEqual(self.g.analyse(AnalystTests().cand(), "key")["model"], "m2")
            self.g.analyse(AnalystTests().cand(), "key")
        self.assertEqual(calls, ["m1", "m2", "m2"])

    def test_model_ranking(self):
        listing = {"data": [{"id": i} for i in ["whisper-large-v3", "llama-3.1-8b-instant", "openai/gpt-oss-120b",
                                                  "llama-3.3-70b-versatile", "meta-llama/llama-guard-4-12b"]]}
        with mock.patch.object(self.g, "_request", lambda k, p, b=None: listing), \
             mock.patch.object(self.g.config, "GROQ_MODEL", ""):
            self.assertEqual(self.g.candidate_models("k"), ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"])

    def test_groq_run_places_bet(self):
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6), {f"b{i}": {"A": 1.45, "Draw": 4.6, "B": 7.0} for i in range(5)})]
        self.g._models = ["m1"]
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "groq"), \
                 mock.patch.dict("os.environ", {"GROQ_API_KEY": "x"}), \
                 mock.patch.object(self.g, "_post", lambda k, b: groq_json()), \
                 mock.patch.object(run.time, "sleep", lambda s: None), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
        self.assertEqual(led["bets"][0]["model"], "groq")
        self.assertEqual(led["bets"][0]["analysis"]["model"], "m1")


class SettleOnlyTests(unittest.TestCase):
    def test_settle_mode_skips_odds_and_waits_for_match_end(self):
        led = L.new_ledger()
        ev = event("e1", "A", "B", NOW + timedelta(hours=1), VALUE_BOOKS)
        led["bets"].append(L.make_bet(led, ev, model.favourite_pick(ev), NOW))
        scores = [{"id": "e1", "completed": True, "scores": [{"name": "A", "score": "3"}, {"name": "B", "score": "0"}]}]
        with tempfile.TemporaryDirectory() as d:
            led_path = Path(d) / "ledger.json"
            led_path.write_text(json.dumps(led))
            for t, expect in ((NOW + timedelta(hours=2), "pending"), (NOW + timedelta(hours=5), "won")):
                api = FakeAPI([], scores)
                api.odds = mock.Mock(side_effect=AssertionError("odds must not be fetched"))
                with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "OddsAPI", lambda k: api), \
                     mock.patch.dict("os.environ", {"RUN_MODE": "settle"}), \
                     mock.patch.object(run, "datetime", wraps=datetime) as dt:
                    dt.now.return_value = t
                    run.main()
                self.assertEqual(json.loads(led_path.read_text())["bets"][0]["status"], expect)


class OrderTests(unittest.TestCase):
    def test_outcomes_home_draw_away(self):
        books = {f"b{i}": {"B": 3.6, "Draw": 3.4, "A": 2.0} for i in range(5)}
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6), books)]
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(run, "LEDGER", Path(d) / "l.json"), mock.patch.object(run, "UPCOMING", Path(d) / "u.json"), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), mock.patch.object(run.config, "PICKER", "value"), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            u = json.loads((Path(d) / "u.json").read_text())
        self.assertEqual(list(u["matches"][0]["probs"]), ["A", "Draw", "B"])
        self.assertEqual(list(u["matches"][0]["offered"]), ["A", "Draw", "B"])
