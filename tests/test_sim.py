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

    def test_value_pick_found(self):
        p = model.value_pick(event("e", "A", "B", NOW, VALUE_BOOKS))
        self.assertEqual(p["pick"], "A")
        self.assertGreaterEqual(p["edge"], config.MIN_EDGE)

    def test_no_value_no_pick(self):
        self.assertIsNone(model.value_pick(event("e", "A", "B", NOW, NO_VALUE_BOOKS)))

    def test_too_few_books(self):
        self.assertIsNone(model.consensus(event("e", "A", "B", NOW, {"b1": FAIR, "b2": FAIR})))

    def test_best_price_outlier_ignored(self):
        # A single book with a big outlier should not create a bet (second-best price used).
        books = {**NO_VALUE_BOOKS, "odd": {**FAIR, "A": 3.0}}
        self.assertIsNone(model.value_pick(event("e", "A", "B", NOW, books)))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.led = L.new_ledger()
        ev = event("e1", "A", "B", NOW + timedelta(hours=5), VALUE_BOOKS)
        pick = model.value_pick(ev)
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
                   event("m2", "C", "D", NOW + timedelta(hours=7), NO_VALUE_BOOKS)]
            for e in evs:
                e.pop("sport_key"); e.pop("sport_title")  # the real API response has these differently
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
            self.assertEqual(len(led["bets"]), 1)
            self.assertEqual(led["bets"][0]["pick"], "A")
            up = json.loads(up_path.read_text())
            self.assertEqual(len(up["matches"]), 2)
            self.assertEqual(up["matches"][0]["bet"], "B0001")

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

    def test_bet_when_strong(self):
        from sim.analyst import decide
        self.assertTrue(decide(self.a(0.76), self.cand())[0])

    def test_no_bet_when_weak_or_low_conf(self):
        from sim.analyst import decide
        self.assertFalse(decide(self.a(0.55), self.cand())[0])
        self.assertFalse(decide(self.a(0.80, "Low"), self.cand())[0])

    def test_no_bet_when_overconfident(self):
        from sim.analyst import decide
        self.assertFalse(decide(self.a(0.95), self.cand())[0])

    def test_no_bet_when_odds_too_low(self):
        from sim.analyst import decide
        c = self.cand(); c["offered"]["A"]["price"] = 1.2
        self.assertFalse(decide(self.a(0.78), c)[0])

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


GEMINI_REPLY = {"candidates": [{
    "content": {"parts": [{"text": "```json\n" + json.dumps({
        "pick": "A", "win_probability": 0.77, "confidence": "High", "summary": "A are in great form.",
        "factors": {"recent_form": "WWWWD", "home_away": "unbeaten at home", "head_to_head": "5-1",
        "injuries_suspensions": "B missing 2 defenders", "expected_lineup": "full strength",
        "key_players": "striker 6 goals in 5", "bench_rotation": "deep bench", "context": "title race"},
        "risks": ["early red card"]}) + "\n```"}]},
    "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://example.com/news", "title": "x"}}]}}]}


class GeminiTests(unittest.TestCase):
    def test_parse_reply(self):
        from sim import gemini_analyst
        c = AnalystTests().cand()
        with mock.patch.object(gemini_analyst, "_post", lambda k, b: GEMINI_REPLY):
            a = gemini_analyst.analyse(c, "key")
        self.assertEqual(a["pick"], "A")
        self.assertEqual(a["sources"], ["https://example.com/news"])
        self.assertEqual(a["factors"]["recent_form"], "WWWWD")

    def test_bad_reply(self):
        from sim import gemini_analyst
        with mock.patch.object(gemini_analyst, "_post", lambda k, b: {"candidates": [{"content": {"parts": [{"text": "no json"}]}}]}):
            self.assertIsNone(gemini_analyst.analyse(AnalystTests().cand(), "key"))

    def test_gemini_run_places_bet(self):
        from sim import gemini_analyst
        evs = [event("m1", "A", "B", NOW + timedelta(hours=6),
                     {f"b{i}": {"A": 1.45, "Draw": 4.6, "B": 7.0} for i in range(5)})]
        with tempfile.TemporaryDirectory() as d:
            led_path, up_path = Path(d) / "ledger.json", Path(d) / "upcoming.json"
            with mock.patch.object(run, "LEDGER", led_path), mock.patch.object(run, "UPCOMING", up_path), \
                 mock.patch.object(run, "OddsAPI", lambda k: FakeAPI(evs)), \
                 mock.patch.object(run.config, "PICKER", "gemini"), \
                 mock.patch.dict("os.environ", {"GEMINI_API_KEY": "x"}), \
                 mock.patch.object(gemini_analyst, "_post", lambda k, b: GEMINI_REPLY), \
                 mock.patch.object(run, "datetime", wraps=datetime) as dt:
                dt.now.return_value = NOW
                run.main()
            led = json.loads(led_path.read_text())
            self.assertEqual(len(led["bets"]), 1)
            self.assertEqual(led["bets"][0]["model"], "gemini")


class SettleOnlyTests(unittest.TestCase):
    def test_settle_mode_skips_odds_and_waits_for_match_end(self):
        led = L.new_ledger()
        ev = event("e1", "A", "B", NOW + timedelta(hours=1), VALUE_BOOKS)
        led["bets"].append(L.make_bet(led, ev, model.value_pick(ev), NOW))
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


class GeminiTwoStepTests(unittest.TestCase):
    def test_plain_report_then_json(self):
        from sim import gemini_analyst
        report = {"candidates": [{"content": {"parts": [{"text": "A have won 5 straight at home. B missing defenders. Pick: A, 0.74, High."}]},
                                  "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://example.com/a"}}]}}]}
        calls = []
        def fake_post(key, body):
            calls.append(body)
            return report if len(calls) == 1 else GEMINI_REPLY
        with mock.patch.object(gemini_analyst, "_post", fake_post), mock.patch.object(gemini_analyst.time, "sleep", lambda s: None):
            a = gemini_analyst.analyse(AnalystTests().cand(), "key")
        self.assertEqual(len(calls), 2)
        self.assertIn("tools", calls[0])
        self.assertNotIn("tools", calls[1])
        self.assertEqual(calls[1]["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(a["pick"], "A")
        self.assertEqual(a["sources"], ["https://example.com/a"])

    def test_http_error_reason_recorded(self):
        import io, urllib.error
        from sim import gemini_analyst
        def boom(key, body):
            raise urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b'{"error": {"message": "Search grounding is not supported"}}'))
        with mock.patch.object(gemini_analyst, "_post", boom):
            self.assertIsNone(gemini_analyst.analyse(AnalystTests().cand(), "key"))
        self.assertIn("Gemini 400", gemini_analyst.LAST_ERROR)
        self.assertIn("grounding", gemini_analyst.LAST_ERROR)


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
