from logging import getLogger

from pyburlybot_modules import wikipedia_api
from util import Mapping, functionHelp
from util.event import Event
from util.http import HTTPError
from util.types import BotLike


log = getLogger(__name__)


def wiki(event: Event, bot: BotLike) -> None:
    """wiki \x02searchterm\x02. Will search Wikipedia for \x02searchterm\x02."""
    query = (event.argument or "").strip()
    if not query:
        return bot.say(functionHelp(wiki))
    try:
        result = wikipedia_api.search(query)
    except HTTPError as error:
        log.warning("Wikipedia lookup failed: %s", error)
        return bot.say("Wikipedia is unavailable. Try again later.")

    article = result.article
    if article is None:
        if result.suggestion:
            return bot.say(
                "No results found. Did you mean \x02%s\x02?" % result.suggestion
            )
        return bot.say("No results found.")

    prefix = "Ambiguous search: " if result.ambiguous else ""
    if result.suggestion and article.title.casefold() != query.casefold():
        prefix += "(SP: %s?) " % result.suggestion
    detail = " - %s" % article.extract if article.extract else ""
    url = article.url.replace("{", "{{").replace("}", "}}")
    bot.say("{0}{1}{2} <%s>" % url, strins=[prefix, article.title, detail], fcfs=True)


mappings = (Mapping(command=("wiki", "w", "wikipedia"), function=wiki),)
