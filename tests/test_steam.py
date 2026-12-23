import sqlite3
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from pyburlybot_modules import steam, steam_api, steam_index_api
from util.event import Event
from util.http import HTTPError, HTTPStatusError, Response


SEARCH = {
    "items": [
        {"type": "sub", "id": 1, "name": "Portal"},
        {"type": "app", "id": 620, "name": "Portal 2"},
        {"type": "app", "id": 400, "name": "Portal"},
    ]
}
REVIEWS = """<div data-featuretarget="appreviews" data-props='{
    "appid":400,
    "summary_options":{
        "summaryRecent":{"nReviews":12,"nReviewsPositive":7,"eReviewScore":5},
        "summaryDisplayed":{"nReviews":100,"nReviewsPositive":99,"eReviewScore":8},
        "summaryGlobalNoOutliers":{"nReviews":200,"nReviewsPositive":195,"eReviewScore":8}
    }
}'></div>"""


def details(**fields: object) -> dict:
    return {"400": {"success": True, "data": fields}}


class SteamAPITest(TestCase):
    def test_exact_app_beats_package_and_higher_ranked_sequel(self) -> None:
        responses = [
            SEARCH,
            details(
                name="Portal",
                short_description="Solve &amp; escape.\r\nAperture\x00",
                developers=["Valve"],
                publishers=["Valve", "Other"],
                release_date={"date": "Oct 10, 2007"},
                price_overview={"currency": "USD", "final": 999, "discount_percent": 0},
            ),
            details(
                price_overview={"currency": "AUD", "final": 283, "discount_percent": 80}
            ),
        ]
        with (
            patch.object(steam_api.http, "get_json", side_effect=responses) as get,
            patch.object(steam_api.http, "get_text", return_value=REVIEWS),
        ):
            game = steam_api.search("portal", ("USD", "AUD"))
        self.assertEqual(
            game,
            steam_api.Game(
                400,
                "Portal",
                "Solve & escape. Aperture",
                "Oct 10, 2007",
                ("Valve",),
                ("Valve", "Other"),
                steam_api.ReviewScore("Mixed", 58),
                steam_api.ReviewScore("Very Positive", 97),
                False,
                (steam_api.Price("USD", 999, 0), steam_api.Price("AUD", 283, 80)),
            ),
        )
        params = [parse_qs(urlsplit(call.args[0]).query) for call in get.call_args_list]
        self.assertEqual(params[1]["appids"], ["400"])
        self.assertEqual(params[2]["cc"], ["AU"])
        self.assertEqual(params[2]["filters"], ["price_overview"])

    def test_ranked_free_game_skips_other_stores(self) -> None:
        responses = [
            SEARCH,
            {"620": {"success": True, "data": {"name": "Portal 2", "is_free": True}}},
        ]
        with (
            patch.object(steam_api.http, "get_json", side_effect=responses),
            patch.object(steam_api.http, "get_text", return_value="<html></html>"),
        ):
            game = steam_api.search("port", ("USD", "AUD"))
        assert game
        self.assertTrue(game.free)
        self.assertEqual(game.prices, ())
        self.assertIsNone(game.recent)

    def test_unavailable_and_wrong_currency_prices_are_not_free_or_relabelled(
        self,
    ) -> None:
        responses = [
            SEARCH,
            details(name="Portal"),
            HTTPError("timeout"),
            details(price_overview={"currency": "USD", "final": 100}),
        ]
        with (
            patch.object(steam_api.http, "get_json", side_effect=responses),
            patch.object(steam_api.http, "get_text", return_value=REVIEWS),
            self.assertLogs(steam_api.__name__, "WARNING"),
        ):
            game = steam_api.search("portal", ("USD", "EUR", "AUD"))
        assert game
        self.assertFalse(game.free)
        self.assertEqual(game.prices, ())
        self.assertEqual(game.recent, steam_api.ReviewScore("Mixed", 58))

    def test_review_label_comes_from_steam_even_at_the_same_percentage(self) -> None:
        for code, label in ((7, "Positive"), (8, "Very Positive"), (99, None)):
            summary = {"nReviews": 100, "nReviewsPositive": 89, "eReviewScore": code}
            self.assertEqual(
                steam_api._review_score(summary), steam_api.ReviewScore(label, 89)
            )

    def test_no_results_stops_at_search(self) -> None:
        with patch.object(steam_api.http, "get_json", return_value={"items": []}):
            self.assertIsNone(steam_api.search("unknown", ("USD",)))


class SteamStorageTest(TestCase):
    def setUp(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.bot = Mock(network="test")
        self.bot.dbCheckCreateTable.side_effect = lambda _, sql: self.db.execute(sql)
        self.bot.dbQuery.side_effect = lambda sql, params: self.db.execute(
            sql, params
        ).fetchall()
        steam.init(self.bot)

    def test_currency_changes_are_unique_and_scoped_to_the_conversation(self) -> None:
        for command in (
            "addcurrency aud",
            "addcurrency AUD",
            "addcurrency XYZ",
            "addcurrency EUR",
            "removecurrency EUR",
        ):
            steam.steam(Event("privmsged", target="#Games", argument=command), self.bot)
        self.assertEqual(steam._currencies(self.bot, "#games"), ("USD", "AUD"))
        self.assertEqual(steam._currencies(self.bot, "#other"), ("USD",))
        self.bot.network = "elsewhere"
        self.assertEqual(steam._currencies(self.bot, "#games"), ("USD",))


class SteamHistoryTest(TestCase):
    def setUp(self) -> None:
        self.bot = Mock()
        self.bot.getOption.return_value = "test-key"
        self.bot.getModule.return_value = steam_index_api

    def test_only_discounted_stores_use_the_historical_summary(self) -> None:
        game = steam_api.Game(
            400,
            "Portal",
            "",
            "",
            (),
            (),
            None,
            None,
            False,
            (steam_api.Price("USD", 999, 0), steam_api.Price("AUD", 499, 50)),
        )
        history = {
            "data": {
                "appId": 400,
                "currency": "AUD",
                "lowest": {"finalPrice": 199},
                "changes": [{"finalPrice": 499}],
            }
        }
        with patch.object(
            steam_index_api.http, "get_json", return_value=history
        ) as get:
            self.assertEqual(steam._historical_lows(self.bot, game), {"AUD": 199})
        get.assert_called_once_with(
            "https://public-api.steamidx.com/v1/apps/400/prices/history?currency=AUD&limit=1",
            headers={"Authorization": "Bearer test-key"},
        )

    def test_mismatched_or_invalid_history_is_ignored(self) -> None:
        for appid, currency, price in (
            (620, "AUD", 199),
            (400, "USD", 199),
            (400, "AUD", -1),
            (400, "AUD", False),
        ):
            data = {
                "appId": appid,
                "currency": currency,
                "lowest": {"finalPrice": price},
            }
            self.assertIsNone(steam_index_api._lowest({"data": data}, 400, "AUD"))

    def test_preserves_zero_low_and_stops_on_rate_limit(self) -> None:
        responses = [
            {"data": {"appId": 400, "currency": "USD", "lowest": {"finalPrice": 0}}},
            HTTPStatusError(
                Response(
                    "https://public-api.steamidx.com", 429, "Too Many Requests", {}, b""
                )
            ),
        ]
        with (
            patch.object(steam_index_api.http, "get_json", side_effect=responses),
            self.assertLogs(steam_index_api.__name__, "WARNING"),
        ):
            result = steam_index_api.store_lows(self.bot, 400, ("USD", "AUD", "GBP"))
        self.assertEqual(result, (("USD", 0),))

    def test_no_key_skips_history_requests(self) -> None:
        self.bot.getOption.return_value = ""
        with patch.object(steam_index_api.http, "get_json") as get:
            self.assertEqual(steam_index_api.store_lows(self.bot, 400, ("USD",)), ())
        get.assert_not_called()
