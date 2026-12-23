"""Historical Steam store prices from https://steamidx.com/api-docs."""

from logging import getLogger
from urllib.parse import urlencode

from util import Option
from util.http import HTTPError, HTTPStatusError, http
from util.types import BotLike

log = getLogger(__name__)
OPTIONS = {
    "API_KEY": Option(
        str,
        "Steam Index API key for historical Steam prices.",
        "",
        secret=True,
        writeonly=True,
    ),
}


def _lowest(payload: object, appid: int, currency: str) -> int | None:
    data = payload.get("data") if isinstance(payload, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("appId") != appid
        or data.get("currency") != currency
    ):
        return None
    lowest = data.get("lowest")
    cents = lowest.get("finalPrice") if isinstance(lowest, dict) else None
    return cents if type(cents) is int and cents >= 0 else None


def store_lows(
    bot: BotLike, appid: int, currencies: tuple[str, ...]
) -> tuple[tuple[str, int], ...]:
    """Return (currency, cents) pairs for available regional lows."""
    key = bot.getOption("API_KEY", module="steam_index_api")
    if not key:
        return ()
    url = f"https://public-api.steamidx.com/v1/apps/{appid}/prices/history"
    lows = []
    for currency in currencies:
        # The lowest price is a separate summary, independent of the changes page.
        params = urlencode({"currency": currency, "limit": 1})
        try:
            payload = http.get_json(
                f"{url}?{params}", headers={"Authorization": f"Bearer {key}"}
            )
        except HTTPStatusError as error:
            status = error.response.status
            if status == 404:
                continue
            log.warning(
                "Steam Index returned HTTP %d for %d in %s", status, appid, currency
            )
            if status in (401, 403, 429) or status >= 500:
                break
            continue
        except HTTPError:
            log.warning("Steam Index unavailable for %d in %s", appid, currency)
            break
        cents = _lowest(payload, appid, currency)
        if cents is not None:
            lows.append((currency, cents))
    return tuple(lows)
