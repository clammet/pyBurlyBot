"""English Wikipedia article search through the MediaWiki Action API."""

from dataclasses import dataclass
from operator import itemgetter
from urllib.parse import urlencode

from util.http import HTTPError, http


API_URL = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "pyBurlyBot/3 (https://github.com/clammet/pyBurlyBot)"
RESULT_LIMIT = 4
EXTRACT_LENGTH = 800


class WikipediaAPIError(HTTPError):
    """MediaWiki reported an error or returned unexpected data."""


@dataclass(frozen=True, slots=True)
class Article:
    title: str
    extract: str
    url: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    article: Article | None
    suggestion: str | None = None
    ambiguous: bool = False


def _parse_page(page: object) -> tuple[int, bool, Article]:
    if not isinstance(page, dict):
        raise WikipediaAPIError("Wikipedia returned an invalid page.")
    rank = page.get("index")
    title = page.get("title")
    url = page.get("fullurl")
    extract = page.get("extract", "")
    properties = page.get("pageprops", {})
    if (
        type(rank) is not int
        or not isinstance(title, str)
        or not isinstance(url, str)
        or not isinstance(extract, str)
        or not isinstance(properties, dict)
    ):
        raise WikipediaAPIError("Wikipedia returned invalid page information.")
    article = Article(title, " ".join(extract.split())[:EXTRACT_LENGTH], url)
    return rank, "disambiguation" in properties, article


def search(query: str) -> SearchResult:
    """Return a ranked article preview and an optional spelling suggestion."""
    params = {
        "action": "query",
        "format": "json",
        "formatversion": 2,
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 0,
        "gsrlimit": RESULT_LIMIT,
        "gsrinfo": "suggestion",
        "prop": "info|extracts|pageprops",
        "inprop": "url",
        "ppprop": "disambiguation",
        "exintro": 1,
        "explaintext": 1,
        "exchars": EXTRACT_LENGTH,
        "exlimit": RESULT_LIMIT,
    }
    payload = http.get_json(
        "%s?%s" % (API_URL, urlencode(params)), headers={"User-Agent": USER_AGENT}
    )
    if not isinstance(payload, dict):
        raise WikipediaAPIError("Wikipedia returned an invalid response.")
    if "error" in payload:
        raise WikipediaAPIError(
            "Wikipedia returned an API error: %s" % payload["error"]
        )

    results = payload.get("query", {})
    if not isinstance(results, dict):
        raise WikipediaAPIError("Wikipedia returned invalid search results.")
    pages = results.get("pages", [])
    search_info = results.get("searchinfo", {})
    if not isinstance(pages, list) or not isinstance(search_info, dict):
        raise WikipediaAPIError("Wikipedia returned invalid search results.")
    suggestion = search_info.get("suggestion")
    if suggestion is not None and not isinstance(suggestion, str):
        raise WikipediaAPIError("Wikipedia returned an invalid spelling suggestion.")
    if not pages:
        return SearchResult(None, suggestion)

    # MediaWiki orders the pages by ID and supplies their search rank separately.
    ranked = sorted((_parse_page(page) for page in pages), key=itemgetter(0))
    first = ranked[0]
    best = next((hit for hit in ranked if not hit[1]), first)
    return SearchResult(best[2], suggestion, ambiguous=first[1])
