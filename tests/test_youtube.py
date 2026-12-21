from unittest import TestCase
from unittest.mock import Mock, patch

from pyburlybot_modules import googleapi, youtube
from util.event import Event


class YoutubeTests(TestCase):
    def test_shorts_in_mixed_message_preserve_last_video_history(self) -> None:
        bot = Mock()
        message = (
            "video: https://youtube.com/shorts/P45cmvvAO2Q "
            "https://m.youtube.com/shorts/abc-123_XYZ?si=share "
            "https://www.youtube.com/watch?v=abcdefghijk"
        )
        event = Event(
            "privmsged", target="#test", regex_match=youtube.VIDEO_URL.search(message)
        )
        youtube.seen_video(event, bot)

        bot.say.assert_called_once_with(
            "https://www.youtube.com/watch?v=P45cmvvAO2Q "
            "https://www.youtube.com/watch?v=abc-123_XYZ"
        )
        bot.getModule.return_value.google_youtube_check.assert_called_once_with(
            bot, "abcdefghijk"
        )
        self.assertEqual(bot.dbQuery.call_args.args[1], ("#test", "abcdefghijk"))

    def test_thumbnail_falls_back_to_best_available_size(self) -> None:
        thumbnails = {
            "medium": {"url": "medium.jpg"},
            "standard": {"url": "standard.jpg"},
            "high": {"url": "high.jpg"},
            "maxres": {"url": "maxres.jpg"},
        }
        video = {"snippet": {"thumbnails": thumbnails}}
        with patch.object(googleapi, "google_youtube_details", return_value=video):
            for size in ("maxres", "standard", "high", "medium"):
                self.assertEqual(
                    googleapi.google_youtube_thumbnail(Mock(), "abcdefghijk"),
                    thumbnails.pop(size)["url"],
                )
            self.assertIsNone(googleapi.google_youtube_thumbnail(Mock(), "abcdefghijk"))

    def test_explicit_video_bypasses_history(self) -> None:
        bot = Mock()
        for argument in (
            "abc-123_XYZ",
            "https://youtu.be/abc-123_XYZ?t=10",
            "https://www.youtube.com/watch?list=123&v=abc-123_XYZ&t=10",
            "https://m.youtube.com/shorts/abc-123_XYZ",
        ):
            with self.subTest(argument=argument):
                api = bot.getModule.return_value
                api.reset_mock()
                youtube.youtube_thumbnail(Event("privmsged", argument=argument), bot)
                api.google_youtube_thumbnail.assert_called_once_with(bot, "abc-123_XYZ")
        bot.dbQuery.assert_not_called()

    def test_last_video_in_channel(self) -> None:
        bot = Mock()
        event = Event("privmsged", target="#test")
        bot.dbQuery.return_value = None
        youtube.youtube_thumbnail(event, bot)
        bot.getModule.assert_not_called()

        bot.dbQuery.return_value = {"id": "abcdefghijk"}
        youtube.youtube_thumbnail(event, bot)
        self.assertEqual(bot.dbQuery.call_args.args[1], ("#test",))
        bot.getModule.return_value.google_youtube_thumbnail.assert_called_once_with(
            bot, "abcdefghijk"
        )
