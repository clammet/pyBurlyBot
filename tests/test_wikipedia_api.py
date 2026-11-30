from typing import cast
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from pyburlybot_modules import wikipedia, wikipedia_api
from util.event import Event
from util.http import HTTPStatusError, Response
from util.types import BotLike


class WikipediaAPITest(TestCase):
    def test_uses_search_rank_and_parses_the_article_and_suggestion(self) -> None:
        payload = {
            "query": {
                "searchinfo": {"suggestion": "Thanksgiving"},
                "pages": [
                    {
                        "index": 2,
                        "title": "Thanksgiving (Canada)",
                        "fullurl": "https://en.wikipedia.org/wiki/Thanksgiving_(Canada)",
                    },
                    {
                        "index": 1,
                        "title": "Thanksgiving",
                        "fullurl": "https://en.wikipedia.org/wiki/Thanksgiving",
                        "extract": "Thanksgiving is a holiday.\nIt has several traditions.",
                    },
                ],
            }
        }
        with patch.object(wikipedia_api.http, "get_json", return_value=payload) as get:
            result = wikipedia_api.search("Thanskgiving & traditions")

        self.assertEqual(
            result,
            wikipedia_api.SearchResult(
                wikipedia_api.Article(
                    "Thanksgiving",
                    "Thanksgiving is a holiday. It has several traditions.",
                    "https://en.wikipedia.org/wiki/Thanksgiving",
                ),
                "Thanksgiving",
            ),
        )
        url = urlsplit(get.call_args.args[0])
        self.assertEqual(url.scheme, "https")
        self.assertEqual(
            parse_qs(url.query)["gsrsearch"], ["Thanskgiving & traditions"]
        )

    def test_uses_a_ranked_alternative_for_a_disambiguation_page(self) -> None:
        payload = {
            "query": {
                "pages": [
                    {
                        "index": 1,
                        "title": "Mercury",
                        "fullurl": "https://en.wikipedia.org/wiki/Mercury",
                        "pageprops": {"disambiguation": ""},
                    },
                    {
                        "index": 2,
                        "title": "Mercury (element)",
                        "fullurl": "https://en.wikipedia.org/wiki/Mercury_(element)",
                    },
                ]
            }
        }
        with patch.object(wikipedia_api.http, "get_json", return_value=payload):
            result = wikipedia_api.search("Mercury")

        self.assertTrue(result.ambiguous)
        assert result.article is not None
        self.assertEqual(result.article.title, "Mercury (element)")

    def test_handles_a_response_with_no_results(self) -> None:
        with patch.object(
            wikipedia_api.http, "get_json", return_value={"batchcomplete": True}
        ):
            self.assertEqual(
                wikipedia_api.search("nonsense"), wikipedia_api.SearchResult(None)
            )

    def test_command_handles_non_json_responses(self) -> None:
        for status, reason in ((200, "OK"), (403, "Forbidden")):
            with self.subTest(status=status):
                response = Response(
                    wikipedia_api.API_URL, status, reason, {}, b"<html>"
                )
                bot = Mock()
                with (
                    patch.object(
                        wikipedia_api.http,
                        "get",
                        return_value=response,
                        side_effect=HTTPStatusError(response)
                        if status == 403
                        else None,
                    ),
                    self.assertLogs(wikipedia.__name__, "WARNING"),
                ):
                    wikipedia.wiki(
                        Event("privmsged", argument="thanksgiving"), cast(BotLike, bot)
                    )
                bot.say.assert_called_once_with(
                    "Wikipedia is unavailable. Try again later."
                )
