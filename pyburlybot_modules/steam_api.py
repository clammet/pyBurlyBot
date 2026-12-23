"""Search Steam and read regional prices and the store's review summaries."""

from dataclasses import dataclass
from html import unescape
from json import loads
from logging import getLogger
from typing import Any
from urllib.parse import urlencode

from lxml.etree import LxmlError
from lxml.html import fromstring

from util.http import HTTPError, http

log = getLogger(__name__)
STORE = "https://store.steampowered.com"
# Steam selects local pricing by country. Use the US for USD and France for EUR.
COUNTRIES = {
    code: code[:2]
    for code in (
        "AED AUD BRL CAD CHF CLP CNY COP CRC GBP HKD ILS IDR INR JPY KRW KWD KZT "
        "MXN MYR NOK NZD PEN PHP PLN QAR RUB SAR SGD THB TWD UAH USD UYU VND ZAR"
    ).split()
}
COUNTRIES["EUR"] = "FR"

# Steam's EUserReviewScore accounts for review volume as well as positivity.
REVIEW_LABELS = {
    1: "Overwhelmingly Negative",
    2: "Very Negative",
    3: "Negative",
    4: "Mostly Negative",
    5: "Mixed",
    6: "Mostly Positive",
    7: "Positive",
    8: "Very Positive",
    9: "Overwhelmingly Positive",
}


@dataclass(frozen=True, slots=True)
class ReviewScore:
    label: str | None
    percent: int


@dataclass(frozen=True, slots=True)
class Price:
    currency: str
    cents: int
    discount: int


@dataclass(frozen=True, slots=True)
class Game:
    appid: int
    name: str
    description: str
    release: str
    developers: tuple[str, ...]
    publishers: tuple[str, ...]
    recent: ReviewScore | None
    overall: ReviewScore | None
    free: bool
    prices: tuple[Price, ...]


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(
        "".join(c for c in unescape(value) if c.isprintable() or c.isspace()).split()
    )


def _names(values: object) -> tuple[str, ...]:
    if not isinstance(values, list):
        return ()
    return tuple(name for value in values if (name := _text(value)))


def _find_app(query: str) -> int | None:
    params = urlencode({"term": query, "l": "english", "cc": "US"})
    data = http.get_json(f"{STORE}/api/storesearch/?{params}")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise HTTPError("Invalid Steam search results")
    first = None
    for item in data["items"]:
        if not isinstance(item, dict) or item.get("type") != "app":
            continue
        appid = item.get("id")
        if type(appid) is not int or appid <= 0:
            continue
        # Steam sometimes ranks a popular sequel above an exact title match.
        if _text(item.get("name")).casefold() == query.casefold():
            return appid
        if first is None:
            first = appid
    return first


def _details(appid: int, currency: str, *, price_only: bool) -> dict[str, Any]:
    filters = "price_overview"
    if not price_only:
        filters += ",basic,release_date,developers,publishers"
    params = urlencode(
        {"appids": appid, "cc": COUNTRIES[currency], "l": "english", "filters": filters}
    )
    payload = http.get_json(f"{STORE}/api/appdetails?{params}")
    entry = payload.get(str(appid)) if isinstance(payload, dict) else None
    if not isinstance(entry, dict) or not entry.get("success"):
        raise HTTPError(f"Steam has no details for app {appid} in {currency}")
    data = entry.get("data")
    # The price-only response can be an empty array for an unpriced game.
    if price_only and data == []:
        return {}
    if not isinstance(data, dict):
        raise HTTPError(f"Invalid Steam details for app {appid}")
    return data


def _price(data: dict[str, Any], currency: str) -> Price | None:
    price = data.get("price_overview")
    if not isinstance(price, dict) or price.get("currency") != currency:
        return None
    cents = price.get("final")
    discount = price.get("discount_percent", 0)
    if type(cents) is not int or cents < 0:
        return None
    if type(discount) is not int or not 0 <= discount <= 100:
        return None
    return Price(currency, cents, discount)


def _review_score(summary: object) -> ReviewScore | None:
    if not isinstance(summary, dict):
        return None
    count, positive = summary.get("nReviews"), summary.get("nReviewsPositive")
    if (
        type(count) is int
        and type(positive) is int
        and count > 0
        and 0 <= positive <= count
    ):
        score = summary.get("eReviewScore")
        label = REVIEW_LABELS.get(score) if type(score) is int else None
        return ReviewScore(label, 100 * positive // count)
    return None


def _reviews(appid: int) -> tuple[ReviewScore | None, ReviewScore | None]:
    # The store embeds both time windows in the review widget. Its displayed
    # score can be language-specific even when the recent score is global.
    try:
        page = fromstring(http.get_text(f"{STORE}/app/{appid}/?l=english&cc=us"))
        for props in page.xpath('//*[@data-featuretarget="appreviews"]/@data-props'):
            widget = loads(props)
            if not isinstance(widget, dict) or widget.get("appid") != appid:
                continue
            options = widget.get("summary_options")
            if isinstance(options, dict):
                overall = options.get("summaryGlobalNoOutliers") or options.get(
                    "summaryDisplayed"
                )
                return _review_score(options.get("summaryRecent")), _review_score(
                    overall
                )
    except HTTPError, LxmlError, ValueError:
        log.warning("Could not read Steam reviews for %d", appid, exc_info=True)
    return None, None


def search(query: str, currencies: tuple[str, ...]) -> Game | None:
    """Look up the best matching app and its prices in the requested stores."""
    appid = _find_app(query)
    if appid is None:
        return None
    details = _details(appid, currencies[0], price_only=False)
    name = _text(details.get("name"))
    if not name:
        raise HTTPError(f"Missing Steam title for app {appid}")
    release = details.get("release_date")
    date = _text(release.get("date")) if isinstance(release, dict) else ""
    free = details.get("is_free") is True
    prices = []
    if not free:
        for currency in currencies:
            try:
                data = (
                    details
                    if currency == currencies[0]
                    else _details(appid, currency, price_only=True)
                )
            except HTTPError as error:
                log.warning("Steam price lookup failed: %s", error)
                continue
            if price := _price(data, currency):
                prices.append(price)
    recent, overall = _reviews(appid)
    return Game(
        appid,
        name,
        _text(details.get("short_description")),
        date,
        _names(details.get("developers")),
        _names(details.get("publishers")),
        recent,
        overall,
        free,
        tuple(prices),
    )
