"""Steam store lookups and per-channel currency preferences."""

from logging import getLogger

from pyburlybot_modules import steam_api
from util import Mapping, functionHelp, irc_casefold
from util.event import Event
from util.http import HTTPError
from util.types import BotLike

log = getLogger(__name__)
# Each additional store costs one HTTP request and space on the IRC line.
MAX_CURRENCIES = 6


def init(bot: BotLike) -> bool:
    bot.dbCheckCreateTable(
        "steam_currencies",
        """CREATE TABLE steam_currencies (
            network TEXT NOT NULL,
            target TEXT NOT NULL,
            currency TEXT NOT NULL,
            PRIMARY KEY (network, target, currency)
        )""",
    )
    return True


def _currencies(bot: BotLike, target: str) -> tuple[str, ...]:
    rows = bot.dbQuery(
        "SELECT currency FROM steam_currencies WHERE network = ? AND target = ? ORDER BY rowid",
        (bot.network, target),
    )
    return ("USD", *(row["currency"] for row in rows))


def _change_currency(bot: BotLike, target: str, command: str, code: str) -> None:
    if code not in steam_api.COUNTRIES:
        return bot.say(
            "Supported currencies: " + ", ".join(sorted(steam_api.COUNTRIES))
        )
    key = (bot.network, target, code)
    if command == "removecurrency":
        if code == "USD":
            return bot.say("USD is the default Steam currency.")
        bot.dbQuery(
            "DELETE FROM steam_currencies WHERE network = ? AND target = ? AND currency = ?",
            key,
        )
    elif code != "USD":
        bot.dbQuery(
            "INSERT OR IGNORE INTO steam_currencies (network, target, currency) "
            "SELECT ?, ?, ? WHERE (SELECT count(*) FROM steam_currencies "
            "WHERE network = ? AND target = ?) < ?",
            (*key, bot.network, target, MAX_CURRENCIES - 1),
        )
    currencies = _currencies(bot, target)
    if command == "addcurrency" and code not in currencies:
        return bot.say("Steam currency limit reached. Use removecurrency <code> first.")
    bot.say("Steam currencies: " + ", ".join(currencies))


def _historical_lows(bot: BotLike, game: steam_api.Game) -> dict[str, int]:
    sale = {p.currency: p.cents for p in game.prices if p.discount and p.cents}
    if game.free or not sale or not bot.isModuleAvailable("steam_index_api"):
        return {}
    api = bot.getModule("steam_index_api")
    # A new Steam discount can arrive before the tracker has recorded it.
    return {
        currency: cents
        for currency, cents in api.store_lows(bot, game.appid, tuple(sale))
        if cents <= sale[currency]
    }


def _prices(game: steam_api.Game, lows: dict[str, int]) -> str:
    if game.free or (game.prices and all(price.cents == 0 for price in game.prices)):
        return "Free"
    entries = []
    for price in game.prices:
        symbol = (
            "$"
            if price.currency in {"USD", "AUD", "CAD", "NZD", "SGD", "HKD", "TWD"}
            else ""
        )
        entry = f"{symbol}{price.cents / 100:.2f}{price.currency}"
        if price.discount:
            entry += f" -{price.discount}%"
            if price.currency in lows:
                entry += f" ({symbol}{lows[price.currency] / 100:.2f})"
        entries.append(entry)
    return ", ".join(entries) or "N/A"


def _score(score: steam_api.ReviewScore | None) -> str:
    if score is None:
        return "N/A"
    if score.label is None:
        return f"{score.percent}%"
    return f"{score.label} ({score.percent}%)"


def steam(event: Event, bot: BotLike) -> None:
    """steam <game name> or steam addcurrency/removecurrency <code>. Show Steam prices and recent/all reviews."""
    query = (event.argument or "").strip()
    if not query:
        return bot.say(functionHelp(steam))
    target = irc_casefold((event.nick if event.isPM() else event.target) or "")
    command, _, argument = query.partition(" ")
    if command.casefold() in ("addcurrency", "removecurrency"):
        return _change_currency(
            bot, target, command.casefold(), argument.strip().upper()
        )

    try:
        game = steam_api.search(query, _currencies(bot, target))
    except HTTPError as error:
        log.warning("Steam lookup failed: %s", error)
        return bot.say("Steam is unavailable. Try again later.")
    if game is None:
        return bot.say("No matching Steam game found.")

    lows = _historical_lows(bot, game)
    prices = _prices(game, lows)
    # attribution = " Data from Steam Index https://steamidx.com" if lows else ""
    attribution = ""
    suffix = f"{attribution} https://s.team/a/{game.appid}"
    reviews = f"{_score(game.recent)}/{_score(game.overall)}"
    developers = ", ".join(game.developers) or "N/A"
    publishers = ", ".join(game.publishers) or "N/A"
    info = f"[{prices}] {reviews} {game.release or 'TBA'}"
    credits = f"{developers}/{publishers}"
    # Leave room for both the title and the description on games with long credits.
    if not bot.checkSay(f"{info} {credits}{suffix} " + " " * 100):
        # Let assembleMsgWLen shorten the credits too, keeping the links intact.
        info = info.replace("{", "{{").replace("}", "}}")
        return bot.say(
            "{0} %s {1} {2}%s" % (info, suffix),
            strins=[game.name, credits, game.description],
        )
    metadata = f"{info} {credits}"
    title_fits = bot.checkSay(f"{game.name} {metadata} {game.description[:40]}{suffix}")
    # say passes strins to assembleMsgWLen after adding the IRC target.
    metadata = metadata.replace("{", "{{").replace("}", "}}")
    bot.say(
        "{0} %s {1}%s" % (metadata, suffix),
        strins=[game.name, game.description],
        fcfs=title_fits,
    )


mappings = (Mapping(command="steam", function=steam),)
