"""Optional, best-effort command audit logging."""

import asyncio
import logging
import os

import aiohttp
import discord
from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger(__name__)
WEBHOOK_URL = os.getenv("LOG_WEBHOOK_URL", "")
_tasks: set[asyncio.Task] = set()


async def send_log(embed: dict) -> None:
    if not WEBHOOK_URL:
        return
    try:
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                WEBHOOK_URL, json={"username": "BrawlBot", "embeds": [embed]}
            ) as response:
                response.raise_for_status()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        # Never log the URL: Discord webhook URLs contain credentials.
        log.warning("Command audit webhook failed")


def _schedule(embed: dict) -> None:
    if WEBHOOK_URL:
        task = asyncio.create_task(send_log(embed))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


async def log_interaction(interaction: discord.Interaction, command_name: str) -> None:
    """Queue logging without delaying the interaction acknowledgement."""
    user = interaction.user
    guild = interaction.guild
    _schedule(
        {
            "title": f"/{command_name}",
            "color": 16448246,
            "fields": [
                {
                    "name": "User",
                    "value": f"{user.display_name} ({user})"[:1024],
                    "inline": False,
                },
                {
                    "name": "Location",
                    "value": f"{guild.name} ({guild.id})"[:1024] if guild else "DM",
                    "inline": False,
                },
            ],
        }
    )
