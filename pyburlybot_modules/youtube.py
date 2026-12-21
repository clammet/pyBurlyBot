from util.event import Event
from util.types import BotLike
# youtube search/info module

from util import Mapping, fetchone
from re import compile as recompile, IGNORECASE
from html import unescape

from time import strftime, strptime

REQUIRES = ("googleapi",)

# title: snippet (url)
RESULT_TEXT = "{%s} (%%s)"

RESULTS_SPELL_IMG = "(SP: %s?) {0}{1}{2}{3}"
RESULTS_IMG = "{0}{1}{2}{3}"

SHORTURL = "https://youtu.be/%s"
CHANNELURL = "https://youtube.com/channel/%s"

# (URL): TITLE [duration] Views: XXX Like/Dislike: XXX/XXX Fav: XXX Comments: XXX Description: XXX
VID_INFO = (
    "%s {0} [%s] %sViews: %s Like/Dislike: %s/%s Fav: %s Comments: %s Description: {1}"
)
THREEDEE = "\x034,11\x023\x0311,4\x1fD\x0f"

DURATION_FORMATS = ["PT%HH%MM%SS", "PT%MM%SS", "PT%SS"]


VIDEO_ID = recompile(r"[a-zA-Z0-9_-]{11}")
VIDEO_URL = recompile(
    r"\bhttps?://(?:(?:www|m|music)\.)?"
    r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:[^\s#]*&)?v=|(?P<shorts>shorts)/|embed/|live/))"
    rf"(?P<video_id>{VIDEO_ID.pattern})(?![a-zA-Z0-9_-])",
    IGNORECASE,
)


def seen_video(event: Event, bot: BotLike) -> None:
    videos = list(VIDEO_URL.finditer(event.regex_match.string))
    watch_urls = [
        f"https://www.youtube.com/watch?v={video['video_id']}"
        for video in videos
        if video["shorts"]
    ]
    if watch_urls:
        bot.say(" ".join(watch_urls))

    video_id = videos[-1]["video_id"]
    if bot.getModule("googleapi").google_youtube_check(bot, video_id):
        bot.dbQuery(
            """INSERT OR REPLACE INTO youtubeseen (source, id)
            VALUES (?,?);""",
            (event.target, video_id),
        )


def _process_duration(s: str) -> str:
    t = None
    for format in DURATION_FORMATS:
        try:
            t = strptime(s, format)
        except ValueError:
            continue
    if t:
        if t.tm_hour:
            return strftime("%H:%M:%S", t)
        else:
            return strftime("%M:%S", t)
    else:
        return "?:??"


def _last_video_id(event: Event, bot: BotLike) -> str | None:
    row = bot.dbQuery(
        "SELECT id FROM youtubeseen WHERE source=?;",
        (event.target,),
        fetchone,
    )
    if not row:
        bot.say("Haven't seen any youtubes in here.")
        return None
    return row["id"]


def youtube_thumbnail(event: Event, bot: BotLike) -> None:
    """ytthumb [video ID or URL] returns the largest thumbnail, defaulting to the last video seen here."""
    video_id: str | None = (event.argument or "").strip()
    if not video_id:
        video_id = _last_video_id(event, bot)
        if not video_id:
            return
    elif not VIDEO_ID.fullmatch(video_id):
        match = VIDEO_URL.match(video_id)
        if not match:
            return bot.say("Expected a YouTube video ID or URL.")
        video_id = match["video_id"]
    url = bot.getModule("googleapi").google_youtube_thumbnail(bot, video_id)
    bot.say(url or f"No thumbnail found for ({video_id}).")


def show_youtube_info(event: Event, bot: BotLike) -> None:
    id = event.argument or _last_video_id(event, bot)
    if not id:
        return
    result = bot.getModule("googleapi").google_youtube_details(bot, id)
    if result is None:
        return bot.say("No video found for (%s)." % id)
    stats = result.get("statistics", {})
    views = stats.get("viewCount")
    likes = stats.get("likeCount")
    dislikes = stats.get("dislikeCount")
    favs = stats.get("favoriteCount")
    comments = stats.get("commentCount")
    contde = result.get("contentDetails")
    duration = _process_duration(contde.get("duration"))
    definition = contde.get("definition", "").upper()
    dimension = contde.get("dimension", "")
    dimension = THREEDEE if dimension == "3d" else ""
    plus18 = contde.get("contentRating", {}).get("ytRating", "")
    if plus18:
        plus18 = "18+"
    flags = ""
    if plus18 or dimension or definition:
        flags = "(%s) " % ",".join((x for x in [definition, dimension, plus18] if x))
    bot.say(
        VID_INFO
        % (
            SHORTURL % result["id"],
            duration,
            flags,
            views,
            likes,
            dislikes,
            favs,
            comments,
        ),
        strins=[
            result["snippet"]["title"],
            result["snippet"]["description"].replace("\n", " "),
        ],
    )


def youtube(event: Event, bot: BotLike) -> None:
    """youtube [searchterm/ID/"random"]. If no argument is provided will look up the details of the last youtube video.
    Otherwise will search Google using the provided searchterm,
    or provide detailed video information if youtube video ID is provided. random will display random video."""
    if not event.argument:
        return show_youtube_info(event, bot)
    google_api = bot.getModule("googleapi")
    if google_api.google_youtube_check(bot, event.argument):
        return show_youtube_info(event, bot)
    numresults, results = google_api.google_youtube_search(bot, event.argument)
    if results:
        lr = len(results)
        rpl = ", ".join([RESULT_TEXT] * lr)
        links = []
        titles = []
        for item in results:
            id = item["id"]
            if id["kind"] == "youtube#video":
                links.append(SHORTURL % item["id"]["videoId"])
            elif id["kind"] == "youtube#channel":
                links.append(CHANNELURL % item["id"]["channelId"])
            title = unescape(item["snippet"]["title"])
            titles.append(title)
        rpl = (rpl % tuple(range(lr))) % tuple(links)

        bot.say(rpl, fcfs=False, strins=titles)
    else:
        bot.say("(%s) No results found." % numresults)


def init(bot: BotLike) -> bool:
    bot.dbCheckCreateTable(
        "youtubeseen",
        """CREATE TABLE youtubeseen(
            source TEXT PRIMARY KEY COLLATE NOCASE,
            id TEXT
        );""",
    )
    return True


# mappings to methods
mappings = (
    Mapping(command=("youtube", "yt"), function=youtube),
    Mapping(command=("ytthumb", "ytt"), function=youtube_thumbnail),
    Mapping(types=["privmsged"], regex=VIDEO_URL, function=seen_video),
)
