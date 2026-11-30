import sqlite3
import tempfile
from pathlib import Path
import unittest
from datetime import datetime, timedelta

import hikari
from aiohttp import web
from aiohttp.test_utils import TestServer

from reminder import CheckError, REQUIRED_PERMISSIONS, TOKYO, check, game_start, rest_client

EVENING = datetime(2026, 7, 1, 22, tzinfo=TOKYO)
RESET = EVENING - timedelta(hours=6)
BOT = {"id": "99", "username": "reminder", "discriminator": "0", "avatar": None,
       "bot": True, "mfa_enabled": False, "flags": 0}


def role(identifier, permissions=0):
    return {"id": identifier, "name": "role", "color": 0, "hoist": False, "position": 0,
            "permissions": str(int(permissions)), "managed": False, "mentionable": False}


def message(when=RESET, *, image=False, seq=0, bot=False, webhook=False):
    author = BOT if bot else {"id": "10", "username": "player", "discriminator": "0", "avatar": None}
    result = {"id": str(hikari.Snowflake.from_datetime(when) + seq), "channel_id": "123",
              "author": author, "content": "" if image else "result", "type": 0,
              "timestamp": when.isoformat(), "edited_timestamp": None, "flags": 0,
              "tts": False, "pinned": False, "attachments": [], "embeds": []}
    if image:
        result["attachments"].append({"id": "12", "filename": "result.PNG", "content_type": "image/png",
                                      "size": 100, "url": "https://example.invalid/result.png",
                                      "proxy_url": "https://example.invalid/proxy.png"})
    if webhook:
        result["webhook_id"] = "11"
    return result


class CalendarTests(unittest.TestCase):
    def test_reset_at_local_midnight_including_transition_days(self):
        for day, hour in [("2026-01-01", 17), ("2026-07-01", 16),
                          ("2026-03-08", 17), ("2026-03-09", 16),
                          ("2026-11-01", 16), ("2026-11-02", 17)]:
            with self.subTest(day=day):
                now = datetime.fromisoformat(day + "T22:00:00+09:00")
                expected = now.replace(hour=hour)
                self.assertEqual(game_start(now), expected)
                self.assertEqual(game_start(expected), expected)
                self.assertLess(game_start(expected - timedelta(milliseconds=1)), expected)


class DiscordTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the real hikari REST client and entity factory against a loopback server."""

    async def asyncSetUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.history = []
        self.cursors = []
        self.posts = []
        self.post_status = 200
        self.fail_second_page = False
        self.bot_member = {"user": BOT, "roles": ["2", "3"], "joined_at": RESET.isoformat()}
        self.channel = {"type": 0, "guild_id": "1", "id": "123", "name": "games",
                        "topic": None, "position": 0, "permission_overwrites": []}
        self.application = {"id": "99", "flags": 1 << 19, "name": "reminder", "description": "",
                            "owner": BOT, "bot_public": True, "bot_require_code_grant": False,
                            "approximate_guild_count": 1, "approximate_user_install_count": 0, "verify_key": "00" * 32}
        self.guild = {"id": "1", "name": "games", "owner_id": "1000", "icon": None, "features": [],
                      "roles": [role("1"), role("2", REQUIRED_PERMISSIONS), role("3")],
                      "splash": None, "afk_channel_id": None, "afk_timeout": 300,
                      "verification_level": 0, "default_message_notifications": 0,
                      "explicit_content_filter": 0, "mfa_level": 0, "application_id": None,
                      "system_channel_id": None, "system_channel_flags": 0, "rules_channel_id": None,
                      "public_updates_channel_id": None, "vanity_url_code": None, "description": None,
                      "banner": None, "premium_tier": 0, "preferred_locale": "en-US", "nsfw_level": 0,
                      "emojis": [], "stickers": [], "max_members": 100, "max_presences": None}
        routes = {"/oauth2/applications/@me": self.application, "/channels/123": self.channel,
                  "/users/@me": BOT, "/guilds/1/members/99": self.bot_member, "/guilds/1": self.guild}
        app = web.Application()
        for path, payload in routes.items():
            async def respond(request, payload=payload):
                self.assertEqual(request.headers["Authorization"], "Bot fixture")
                return web.json_response(payload)
            app.router.add_get(path, respond)
        app.router.add_get("/channels/123/messages", self.get_history)
        app.router.add_post("/channels/123/messages", self.create_message)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        self.rest = await self.enterAsyncContext(rest_client("fixture", url=str(server.make_url("")).rstrip("/")))

    async def get_history(self, request):
        cursor = request.query.get("before")
        self.cursors.append(cursor)
        self.assertEqual(request.query["limit"], "100")
        if cursor and self.fail_second_page:
            return web.json_response({"message": "unavailable"}, status=503)
        rows = [m for m in self.history if cursor is None or int(m["id"]) < int(cursor)]
        return web.json_response(rows[:100])

    async def create_message(self, request):
        self.posts.append(await request.json())
        if self.post_status == 0:
            request.transport.close()  # Discord accepted the body, but the response is lost.
        if self.post_status == 429 and len(self.posts) == 1:
            return web.json_response({"retry_after": 0.001, "global": False}, status=429)
        if self.post_status == 503:
            return web.json_response({"message": "unavailable"}, status=503)
        return web.json_response(message(bot=True))

    async def run_at(self, now=EVENING, dry=False):
        return await check(self.rest, 123, 456, now, self.db, dry)

    async def test_image_only_inclusive_boundary_and_previous_ms(self):
        for delta, expected in [(0, "image-found"), (-1, "would-remind")]:
            self.history = [message(RESET + timedelta(milliseconds=delta), image=True)]
            self.assertEqual(await self.run_at(dry=True), expected)
        self.assertFalse(self.posts)

    async def test_text_non_image_bot_webhook_and_system_do_not_count(self):
        self.history = [message(image=True, webhook=True, seq=4), message(image=True, bot=True, seq=3),
                        message(image=True, seq=2), message(image=True, seq=1), message()]
        self.history[2]["author"]["system"] = True
        self.history[3]["attachments"][0]["content_type"] = "application/pdf"
        self.assertEqual(await self.run_at(), "sent")
        self.assertEqual(self.posts[0]["allowed_mentions"], {"parse": [], "users": ["456"]})
        self.assertEqual(self.posts[0]["content"], "🎮 <@456> LinkedIn Games の結果を共有しませんか？ 遊び終わったら、結果画面のスクリーンショットをここに貼ってください。")
        self.assertIs(self.posts[0]["enforce_nonce"], True)

    async def test_pagination_and_completion_across_slots(self):
        self.history = [message(seq=i) for i in range(100, 0, -1)] + [message(image=True)]
        del self.history[-1]["attachments"][0]["content_type"]
        self.assertEqual(await self.run_at(), "image-found")
        self.assertEqual(self.cursors, [None, self.history[99]["id"]])
        self.history.clear()
        self.assertEqual(await self.run_at(EVENING + timedelta(hours=10)), "image-found")
        self.assertEqual(len(self.cursors), 2)
        self.assertFalse(self.posts)

    async def test_each_slot_has_its_own_claim_and_nonce(self):
        for offset in (0, 10, 17, 24):
            now = EVENING + timedelta(hours=offset)
            self.assertEqual(await self.run_at(now), "sent")
            self.assertEqual(await self.run_at(now + timedelta(minutes=1)), "slot-already-claimed")
        self.assertEqual(len({body["nonce"] for body in self.posts}), 4)

    async def test_image_after_first_reminder(self):
        self.assertEqual(await self.run_at(), "sent")
        self.history = [message(EVENING, image=True)]
        for offset in (10, 17):
            self.assertEqual(await self.run_at(EVENING + timedelta(hours=offset)), "image-found")
        self.assertEqual(len(self.posts), 1)

    async def test_ambiguous_post_not_replayed(self):
        for offset, status in [(0, 503), (10, 0)]:
            self.post_status = status
            now = EVENING + timedelta(hours=offset)
            with self.assertRaises(hikari.HTTPError):
                await self.run_at(now)
            self.assertEqual(await self.run_at(now), "slot-already-claimed")
        self.assertEqual(len(self.posts), 2)

    async def test_claim_survives_restart_after_lost_response(self):
        self.post_status = 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.sqlite3"
            db = sqlite3.connect(path)
            try:
                with self.assertRaises(hikari.HTTPError):
                    await check(self.rest, 123, 456, EVENING, db)
            finally:
                db.close()
            reopened = sqlite3.connect(path)
            try:
                self.assertEqual(await check(self.rest, 123, 456, EVENING, reopened), "slot-already-claimed")
            finally:
                reopened.close()
        self.assertEqual(len(self.posts), 1)

    async def test_rate_limit_reuses_enforced_nonce(self):
        self.post_status = 429
        self.assertEqual(await self.run_at(), "sent")
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.posts[0], self.posts[1])
        self.assertTrue(self.posts[0]["enforce_nonce"])

    async def test_failed_history_can_be_retried(self):
        self.history = [message(seq=i) for i in range(100, 0, -1)]
        self.fail_second_page = True
        with self.assertRaises(hikari.InternalServerError):
            await self.run_at()
        self.assertFalse(self.posts)
        self.fail_second_page = False
        self.assertEqual(await self.run_at(), "sent")

    async def test_dry_run_and_outside_hours(self):
        self.assertEqual(await self.run_at(dry=True), "would-remind")
        self.assertEqual(await self.run_at(EVENING + timedelta(hours=1)), "outside-slot")
        self.assertFalse(self.posts)
        self.assertEqual(await self.run_at(), "sent")

    async def test_intent_and_permission_overwrites(self):
        self.application["flags"] = 0
        with self.assertRaisesRegex(CheckError, "Intent"):
            await self.run_at()
        self.application["flags"] = 1 << 18
        history = str(int(hikari.Permissions.READ_MESSAGE_HISTORY))
        self.channel["permission_overwrites"] = [
            {"id": "1", "type": 0, "deny": history, "allow": "0"},
            {"id": "2", "type": 0, "deny": history, "allow": "0"},
            {"id": "3", "type": 0, "deny": "0", "allow": history},
            {"id": "99", "type": 1, "deny": history, "allow": "0"}]
        with self.assertRaisesRegex(CheckError, "permissions"):
            await self.run_at()
        self.assertFalse(self.cursors)
        self.assertFalse(self.posts)
        self.channel["permission_overwrites"].pop()
        self.assertEqual(await self.run_at(dry=True), "would-remind")

    async def test_everyone_deny_and_admin_or_owner(self):
        self.channel["permission_overwrites"] = [
            {"id": "1", "type": 0, "deny": str(int(REQUIRED_PERMISSIONS)), "allow": "0"}]
        with self.assertRaisesRegex(CheckError, "permissions"):
            await self.run_at(dry=True)
        self.guild["owner_id"] = BOT["id"]
        self.assertEqual(await self.run_at(dry=True), "would-remind")
        self.guild["owner_id"] = "1000"
        self.guild["roles"][1] = role("2", hikari.Permissions.ADMINISTRATOR)
        self.assertEqual(await self.run_at(dry=True), "would-remind")

    async def test_missing_assigned_role_fails_closed(self):
        self.bot_member["roles"].append("404")
        with self.assertRaises(KeyError):
            await self.run_at()
        self.assertFalse(self.cursors)
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main()
