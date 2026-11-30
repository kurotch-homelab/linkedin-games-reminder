"""Check one LinkedIn Games reminder slot using Discord REST API v10."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import logging
import os
from pathlib import Path
import re
import sqlite3
import sys
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import hikari
from hikari.impl.config import HTTPSettings, HTTPTimeoutSettings

PACIFIC = ZoneInfo("America/Los_Angeles")
TOKYO = ZoneInfo("Asia/Tokyo")
SLOTS = (22, 8, 15)
REQUIRED_PERMISSIONS = (hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES
                        | hikari.Permissions.READ_MESSAGE_HISTORY)
CONTENT_FLAGS = (hikari.ApplicationFlags.MESSAGE_CONTENT_INTENT
                 | hikari.ApplicationFlags.MESSAGE_CONTENT_INTENT_LIMITED)


class CheckError(Exception):
    """Safe to log. Never include Discord response bodies or credentials."""


def snowflake(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise CheckError("invalid Discord ID")
    if int(value) >= 2**64:
        raise CheckError("invalid Discord ID")
    return hikari.Snowflake(value)


def game_start(now):
    return datetime.combine(now.astimezone(PACIFIC).date(), time.min, PACIFIC)


@asynccontextmanager
async def rest_client(token, *, url=None):
    # A timeout or 5xx on Create Message is ambiguous. Do not replay it.
    http = HTTPSettings(max_redirects=None, timeouts=HTTPTimeoutSettings(total=20))
    app = hikari.RESTApp(url=url, http_settings=http, max_retries=0, max_rate_limit=30)
    await app.start()
    try:
        async with app.acquire(token, hikari.TokenType.BOT) as rest:
            yield rest
    finally:
        await app.close()


def channel_permissions(guild, member, channel):
    if guild.owner_id == member.id:
        return hikari.Permissions.all_permissions()
    permissions = hikari.Permissions.NONE
    for role_id in member.role_ids:  # Hikari includes @everyone here.
        permissions |= guild.roles[role_id].permissions
    if permissions & hikari.Permissions.ADMINISTRATOR:
        return hikari.Permissions.all_permissions()

    overwrites = channel.permission_overwrites
    if everyone := overwrites.get(guild.id):
        permissions = (permissions & ~everyone.deny) | everyone.allow
    deny = allow = hikari.Permissions.NONE
    for role_id in member.role_ids:
        if role_id != guild.id and (overwrite := overwrites.get(role_id)):
            deny |= overwrite.deny
            allow |= overwrite.allow
    permissions = (permissions & ~deny) | allow
    if personal := overwrites.get(member.id):
        permissions = (permissions & ~personal.deny) | personal.allow
    if member.communication_disabled_until():
        permissions &= hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.READ_MESSAGE_HISTORY
    return permissions


async def verify_channel(rest, channel_id):
    application = await rest.fetch_application()
    if not application.flags & CONTENT_FLAGS:
        raise CheckError("enable Message Content Intent")
    channel = await rest.fetch_channel(channel_id)
    if not isinstance(channel, hikari.GuildTextChannel):
        raise CheckError("expected guild text channel")
    me = await rest.fetch_my_user()
    member = await rest.fetch_member(channel.guild_id, me.id)
    guild = await rest.fetch_guild(channel.guild_id)
    if channel_permissions(guild, member, channel) & REQUIRED_PERMISSIONS != REQUIRED_PERMISSIONS:
        raise CheckError("missing channel permissions")


def is_image(attachment):
    mime = attachment.media_type
    if mime:
        return mime.lower().startswith("image/")
    # Discord makes content_type optional. Use the uploaded filename in that case.
    return Path(attachment.filename).suffix.lower() in {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".heic", ".heif",
        ".bmp", ".tif", ".tiff", ".svg", ".apng", ".jxl", ".ico",
    }


async def has_human_image(rest, channel, start):
    first_id = hikari.Snowflake.from_datetime(start)
    previous = None
    async for message in rest.fetch_messages(channel):
        if previous is not None and message.id >= previous:
            raise CheckError("invalid history order")
        if message.id < first_id:
            break
        previous = message.id
        if message.webhook_id or message.author.is_bot or message.author.is_system:
            continue
        if any(is_image(attachment) for attachment in message.attachments):
            return True
    return False


async def check(rest, channel, user, now, db, dry_run=False):
    hour = now.astimezone(TOKYO).hour
    if hour not in SLOTS and not dry_run:
        return "outside-slot"
    start = game_start(now)
    day = start.date().isoformat()
    # Slot -1 records an observed image for the rest of the game day.
    key = (str(channel), day)
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        channel TEXT, day TEXT, slot INTEGER, PRIMARY KEY(channel, day, slot))""")
    slots = {row[0] for row in db.execute(
        "SELECT slot FROM events WHERE channel=? AND day=?", key)}
    if -1 in slots:
        return "image-found"
    if hour in slots:
        return "slot-already-claimed"
    await verify_channel(rest, channel)
    if await has_human_image(rest, channel, start):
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
    nonce = hashlib.sha256(f"{channel}/{day}/{hour}".encode()).hexdigest()[:24]
    await rest.create_message(
        channel, f"🎮 <@{user}> LinkedIn Games の結果を共有しませんか？ 遊び終わったら、結果画面のスクリーンショットをここに貼ってください。",
        mentions_everyone=False, role_mentions=False, user_mentions=[user], nonce=nonce,
    )
    return "sent"


async def run(send):
    channel = snowflake(os.environ["DISCORD_CHANNEL_ID"])
    user = snowflake(os.environ["DISCORD_USER_ID"])
    async with asyncio.timeout(240), rest_client(os.environ["DISCORD_BOT_TOKEN"]) as rest:
        with sqlite3.connect(os.environ.get("STATE_DB", "/state/reminder.sqlite3")) as db:
            return await check(rest, channel, user, datetime.now(timezone.utc), db, dry_run=not send)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="send", action="store_false", help="check without sending (default)")
    mode.add_argument("--send", dest="send", action="store_true", help="enable live delivery during a slot")
    parser.set_defaults(send=False)
    args = parser.parse_args()
    logging.getLogger("hikari").setLevel(logging.CRITICAL)
    try:
        print(asyncio.run(run(args.send)))
    except hikari.HTTPResponseError as exc:
        print(f"reminder check failed (Discord HTTP {int(exc.status)})", file=sys.stderr)
        return 1
    except Exception as exc:
        detail = str(exc) if isinstance(exc, CheckError) else type(exc).__name__
        print(f"reminder check failed ({detail})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
