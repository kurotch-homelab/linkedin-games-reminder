import sqlite3
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, call

from reminder import (CheckError, Discord, REQUIRED_PERMISSIONS, TOKYO, check,
                      game_start, has_human_image, is_image)

EVENING = datetime(2026, 7, 1, 22, tzinfo=TOKYO)
RESET = EVENING - timedelta(hours=6)


def message(when=RESET, *, images=False, bot=False, webhook=False, seq=0):
    identifier = ((int(when.timestamp() * 1000) - 1420070400000) << 22) + seq
    msg = {"id": str(identifier), "author": {"id": "10", "bot": bot},
           "content": "" if images else "result", "attachments": []}
    if images:
        msg["attachments"].append({"content_type": "image/png", "filename": "result.png"})
    if webhook:
        msg["webhook_id"] = "11"
    return msg


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.api = MagicMock(channel="123")
        self.api.page.return_value = []
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def run_at(self, now=EVENING, dry=False):
        return check(self.api, "456", now, self.db, dry)

    def test_resets_and_dst_transition_midnights(self):
        for day, hour in [("2026-01-01", 17), ("2026-07-01", 16),
                          ("2026-03-08", 17), ("2026-03-09", 16),
                          ("2026-11-01", 16), ("2026-11-02", 17)]:
            with self.subTest(day=day):
                now = datetime.fromisoformat(day + "T22:00:00+09:00")
                expected = now.replace(hour=hour)
                self.assertEqual(game_start(now), expected)
                self.assertEqual(game_start(expected), expected)
                self.assertLess(game_start(expected - timedelta(milliseconds=1)), expected)

    def test_image_only_inclusive_boundary_and_previous_ms(self):
        for delta, expected in [(0, True), (-1, False)]:
            self.api.page.return_value = [message(RESET + timedelta(milliseconds=delta), images=True)]
            self.assertEqual(has_human_image(self.api, RESET), expected)

    def test_text_pdf_webhook_and_bot_ignored(self):
        messages = [message(images=True, webhook=True, seq=3), message(images=True, bot=True, seq=2),
                    message(seq=1), message()]
        messages[2]["attachments"] = [{"filename": "looks.png", "content_type": "application/pdf"}]
        self.api.page.return_value = messages
        self.assertEqual(self.run_at(), "sent")
        self.api.send.assert_called_once_with("456")
        self.assertTrue(is_image({"filename": "RESULT.JPG"}))

    def test_paginate_and_cache_image_across_slots(self):
        first = [message(seq=i) for i in range(100, 0, -1)]
        self.api.page.side_effect = [first, [message(images=True)]]
        self.assertEqual(self.run_at(), "image-found")
        self.api.page.assert_called_with(int(first[-1]["id"]))
        self.assertEqual(self.run_at(EVENING + timedelta(hours=10)), "image-found")
        self.assertEqual(self.api.page.call_count, 2)
        self.api.send.assert_not_called()

    def test_distinct_slots_and_retries_across_midnight(self):
        for offset in (0, 10, 17, 24):
            now = EVENING + timedelta(hours=offset)
            self.assertEqual(self.run_at(now), "sent")
            self.assertEqual(self.run_at(now + timedelta(minutes=1)), "slot-already-claimed")
        self.assertEqual(self.api.send.call_count, 4)

    def test_image_between_evening_and_morning(self):
        self.assertEqual(self.run_at(), "sent")
        self.api.page.return_value = [message(EVENING, images=True)]
        for offset in (10, 17):
            self.assertEqual(self.run_at(EVENING + timedelta(hours=offset)), "image-found")
        self.api.send.assert_called_once()

    def test_lost_post_response(self):
        self.api.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_at()
        self.assertEqual(self.run_at(), "slot-already-claimed")
        self.api.send.assert_called_once()

    def test_failed_second_page_retry(self):
        first = [message(seq=i) for i in range(100, 0, -1)]
        self.api.page.side_effect = [first, TimeoutError(), first, first]
        for error in (TimeoutError, CheckError):
            with self.assertRaises(error):
                self.run_at()
        self.api.send.assert_not_called()
        self.api.page.side_effect = None
        self.assertEqual(self.run_at(), "sent")

    def test_dry_run_and_off_hours(self):
        self.assertEqual(self.run_at(EVENING, True), "would-remind")
        self.assertEqual(self.run_at(EVENING + timedelta(hours=1)), "outside-slot")
        self.api.send.assert_not_called()
        self.assertEqual(self.run_at(), "sent")

    def test_missing_permissions_or_intent(self):
        for flags, perms in [(0, REQUIRED_PERMISSIONS), (1 << 19, 3072)]:
            api = Discord("123", "test-only")
            api.request = MagicMock(side_effect=[{"flags": flags, "id": "99"},
                                                {"type": 0, "guild_id": "1"},
                                                {"id": "100"}, {"permissions": str(perms)}])
            with self.assertRaises(CheckError):
                check(api, "456", EVENING, self.db)
            self.assertFalse(any("/messages" in str(call) for call in api.request.call_args_list))

    def test_effective_permissions_for_current_bot_user(self):
        api = Discord("123", "test-only")
        api.request = MagicMock(side_effect=[
            {"flags": 1 << 18}, {"type": 0, "guild_id": "1"},
            {"id": "100"}, {"permissions": str(REQUIRED_PERMISSIONS)}])
        api.verify()
        self.assertEqual(api.request.call_args_list, [
            call("/applications/@me"), call("/channels/123"), call("/users/@me"),
            call("/channels/123/permissions/member/100")])

    def test_targeted_mention(self):
        api = Discord("123", "test-only")
        api.request = MagicMock(return_value={"id": "789"})
        api.send("456")
        api.request.assert_called_once_with("/channels/123/messages", {
            "content": "🎮 <@456> LinkedIn Games の結果を共有しませんか？ 遊び終わったら、結果画面のスクリーンショットをここに貼ってください。",
            "allowed_mentions": {"parse": [], "users": ["456"]}})


if __name__ == "__main__":
    unittest.main()
