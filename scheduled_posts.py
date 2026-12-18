"""One opt-in Ranked graph delivery per guild. All persisted instants are UTC."""

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from itertools import groupby
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord.ext import tasks

import ranked
from brawl_api import InvalidLookup
from player_store import _db

log = logging.getLogger(__name__)


def next_run(timing: str, zone: str, now: int) -> int:
    if re.fullmatch(r"[0-9]{1,5}", timing) and 5 <= int(timing) <= 10080:
        return now + int(timing) * 60
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", timing):
        raise InvalidLookup("Use 5–10080 minutes or a daily time like 18:30.")
    try:
        local = datetime.fromtimestamp(now, ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError):
        raise InvalidLookup("Use an IANA time zone like Europe/Berlin.") from None
    hour, minute = map(int, timing.split(":"))
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    if target.timestamp() <= now:
        target += timedelta(days=1)
    return int(target.timestamp())


class Post(NamedTuple):
    guild: int
    channel: int = 0
    tags: str = ""
    timing: str = "18:00"
    zone: str = "UTC"
    due: int | None = None
    revision: int = 0

    def save(self, enabled: bool):
        due = next_run(self.timing, self.zone, int(time.time())) if enabled else None
        updated = self._replace(due=due, revision=self.revision + 1)
        with _db() as db:
            changed = db.execute(
                """
                INSERT INTO ranked_posts VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(guild) DO UPDATE SET
                    channel=excluded.channel, tags=excluded.tags,
                    timing=excluded.timing, zone=excluded.zone,
                    due=excluded.due, revision=excluded.revision
                WHERE ranked_posts.revision=?
            """,
                (*updated, self.revision),
            )
            if not changed.rowcount:
                raise InvalidLookup("Schedule changed. Reopen /schedules.")
        return updated


def load(guild: int) -> Post:
    with _db() as db:
        row = db.execute(
            "SELECT * FROM ranked_posts WHERE guild=?", (guild,)
        ).fetchone()
        return Post(*row) if row else Post(guild)


def pending(now, test_guild):
    with _db() as db:
        return [
            Post(*row)
            for row in db.execute(
                "SELECT * FROM ranked_posts WHERE due<=? AND (? IS NULL OR guild=?)",
                (now, test_guild, test_guild),
            )
        ]


def claim(post: Post, now: int) -> bool:
    # Advance before Discord I/O. A concurrent edit or another worker wins once.
    due = next_run(post.timing, post.zone, now)
    if ":" not in post.timing:
        period = int(post.timing) * 60
        due -= (now - post.due) % period
    with _db() as db:
        return bool(
            db.execute(
                "UPDATE ranked_posts SET due=? WHERE guild=? AND revision=? AND due=? AND due<=?",
                (due, post.guild, post.revision, post.due, now),
            ).rowcount
        )


def destination(bot, post):
    guild = bot.get_guild(post.guild)
    channel = guild and guild.get_channel(post.channel)
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != post.guild:
        raise InvalidLookup("Choose a text channel in this server.")
    permissions = channel.permissions_for(guild.me)
    if not (
        permissions.view_channel
        and permissions.send_messages
        and permissions.attach_files
    ):
        raise InvalidLookup(
            "I need View Channel, Send Messages and Attach Files there."
        )
    return channel


async def render(session, post):
    lines = ["**Ranked Elo**"]
    files = []
    for tag in post.tags.split():
        profile, season, _, times, scores = await ranked.ranked_history(
            session, tag, None
        )
        changes = [score for score, _ in groupby(scores)]
        async with ranked.graph_lock:
            graph = await asyncio.to_thread(ranked.build_ranked_graph, changes)
        files.append(discord.File(graph, filename=f"{tag}.png"))
        name = discord.utils.escape_markdown(str(profile.get("name") or tag)[:24])
        lines.append(
            f"{name} `#{tag}` · S{season} · **{scores[-1]:,}** · collected <t:{int(times[-1].timestamp())}:f>"
        )
    return {
        "content": "\n".join(lines),
        "files": files,
        "allowed_mentions": discord.AllowedMentions.none(),
    }


class Posts:
    def __init__(self, bot):
        self.bot = bot

    @tasks.loop(seconds=30)
    async def tick(self):
        if not self.bot.is_ready():
            return
        try:
            posts = await asyncio.to_thread(
                pending, int(time.time()), self.bot.test_guild_id
            )
        except Exception:
            log.exception("Could not read Ranked schedules")
            return
        for post in posts:
            try:
                if await asyncio.to_thread(claim, post, int(time.time())):
                    message = await render(self.bot.session, post)
                    current = await asyncio.to_thread(load, post.guild)
                    if current.revision == post.revision:
                        await destination(self.bot, post).send(**message)
            except Exception:
                log.exception("Ranked post failed for guild %s", post.guild)
