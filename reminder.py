"""Check one LinkedIn Games reminder slot using Discord REST API v10."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
TOKYO = ZoneInfo("Asia/Tokyo")
SLOTS = (22, 8, 15)
REQUIRED_PERMISSIONS = (1 << 10) | (1 << 11) | (1 << 16)
CONTENT_FLAGS = (1 << 18) | (1 << 19)


class CheckError(Exception):
    """Safe to log. Never include Discord response bodies or credentials."""


def snowflake(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise CheckError("invalid Discord ID")
    if int(value) >= 2**64:
        raise CheckError("invalid Discord ID")
    return value


def game_start(now):
    return datetime.combine(now.astimezone(PACIFIC).date(), time.min, PACIFIC)


class Discord:
    def __init__(self, channel, token):
        self.channel = channel
        self.token = token

    def request(self, path, payload=None):
        connection = http.client.HTTPSConnection("discord.com", timeout=20)
        headers = {"Authorization": "Bot " + self.token, "Content-Type": "application/json",
                   "User-Agent": "DiscordBot (https://github.com/kurotch-homelab/linkedin-games-reminder, 1.0)"}
        try:
            connection.request("GET" if payload is None else "POST", "/api/v10" + path,
                               body=None if payload is None else json.dumps(payload), headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                raise CheckError(f"Discord HTTP {response.status}")
            return json.loads(response.read())
        finally:
            connection.close()

    def verify(self):
        app = self.request("/applications/@me")
        if not app["flags"] & CONTENT_FLAGS:
            raise CheckError("enable Message Content Intent")
        channel = self.request(f"/channels/{self.channel}")
        if channel["type"] != 0 or not channel.get("guild_id"):
            raise CheckError("expected guild text channel")
        bot = snowflake(self.request("/users/@me")["id"])
        permissions = self.request(f"/channels/{self.channel}/permissions/member/{bot}")
        if int(permissions["permissions"]) & REQUIRED_PERMISSIONS != REQUIRED_PERMISSIONS:
            raise CheckError("missing channel permissions")

    def page(self, before):
        query = "?limit=100"
        if before is not None:
            query += f"&before={before}"
        return self.request(f"/channels/{self.channel}/messages" + query)

    def send(self, user):
        content = f"🎮 <@{user}> LinkedIn Games の結果を共有しませんか？ 遊び終わったら、結果画面のスクリーンショットをここに貼ってください。"
        reply = self.request(f"/channels/{self.channel}/messages", {
            "content": content, "allowed_mentions": {"parse": [], "users": [user]},
        })
        snowflake(reply["id"])


def is_image(attachment):
    mime = attachment.get("content_type")
    if mime:
        return mime.lower().startswith("image/")
    # Discord makes content_type optional. Use the uploaded filename in that case.
    return Path(attachment["filename"]).suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".heic", ".heif",
        ".bmp", ".tif", ".tiff", ".svg", ".apng", ".jxl", ".ico",
    }


def has_human_image(api, start):
    first_id = (int(start.timestamp()) * 1000 - 1420070400000) << 22
    before = None
    while True:
        messages = api.page(before)
        if not isinstance(messages, list) or len(messages) > 100:
            raise CheckError("invalid history page")
        for message in messages:
            current = int(snowflake(message["id"]))
            if before is not None and current >= before:
                raise CheckError("invalid history order")
            if current < first_id:
                return False
            before = current
            author = message["author"]
            snowflake(author["id"])
            if message.get("webhook_id") or author.get("bot") or author.get("system"):
                continue
            attachments = message["attachments"]
            if not isinstance(attachments, list):
                raise CheckError("missing attachment metadata")
            if any(is_image(item) for item in attachments):
                return True
        if len(messages) < 100:
            return False


def check(api, user, now, db, dry_run=False):
    hour = now.astimezone(TOKYO).hour
    if hour not in SLOTS and not dry_run:
        return "outside-slot"
    start = game_start(now)
    day = start.date().isoformat()
    # Slot -1 records an observed image for the rest of the game day.
    key = (api.channel, day)
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        channel TEXT, day TEXT, slot INTEGER, PRIMARY KEY(channel, day, slot))""")
    slots = {row[0] for row in db.execute(
        "SELECT slot FROM events WHERE channel=? AND day=?", key)}
    if -1 in slots:
        return "image-found"
    if hour in slots:
        return "slot-already-claimed"
    api.verify()
    if has_human_image(api, start):
        if not dry_run:
            with db:
                db.execute("INSERT OR IGNORE INTO events VALUES (?, ?, -1)", key)
        return "image-found"
    if dry_run:
        return "would-remind" if hour in SLOTS else "no-image-outside-slot"
    # Commit before POST: an ambiguous network failure must never cause a second ping.
    with db:
        claim = db.execute("""INSERT OR IGNORE INTO events SELECT ?, ?, ?
                              WHERE NOT EXISTS (
                                SELECT 1 FROM events WHERE channel=? AND day=? AND slot=-1)""",
                           (*key, hour, *key))
    if not claim.rowcount:
        return "already-handled"
    api.send(user)
    return "sent"


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="send", action="store_false", help="check without sending (default)")
    mode.add_argument("--send", dest="send", action="store_true", help="enable live delivery during a slot")
    parser.set_defaults(send=False)
    args = parser.parse_args()
    try:
        channel = snowflake(os.environ["DISCORD_CHANNEL_ID"])
        user = snowflake(os.environ["DISCORD_USER_ID"])
        api = Discord(channel, os.environ["DISCORD_BOT_TOKEN"])
        with sqlite3.connect(os.environ.get("STATE_DB", "/state/reminder.sqlite3")) as db:
            print(check(api, user, datetime.now(timezone.utc), db, dry_run=not args.send))
    except Exception as exc:
        detail = str(exc) if isinstance(exc, CheckError) else type(exc).__name__
        print(f"reminder check failed ({detail})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
