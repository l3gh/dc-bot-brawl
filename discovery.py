import asyncio
import re
from datetime import datetime, timezone
from typing import Literal

import discord
from discord import app_commands

from brawl_api import BSError, InvalidLookup
from presentation import (
    BS_GOLD,
    BS_MINT,
    PagedCard,
    _items,
    display_name,
    mode_name,
    parse_time,
    send_pages,
)


@app_commands.command(
    name="events", description="Browse live and upcoming Brawl Stars maps."
)
async def events_cmd(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    events = _items(await interaction.client.brawl.get("/events/rotation"))
    now = datetime.now(timezone.utc)
    live, upcoming, unknown = [], [], []
    for entry in events:
        event = entry.get("event") or {}
        start = parse_time(entry.get("startTime"))
        end = parse_time(entry.get("endTime"))
        if end and end <= now:
            continue
        mode = mode_name(event.get("mode") or "Unknown mode")
        map_name = display_name(event.get("map") or "Map unavailable")
        title = f"**{map_name}**\n-# {mode}"
        if start and start > now:
            upcoming.append(
                (start, f"{title} · Starts {discord.utils.format_dt(start, 'R')}")
            )
        elif end:
            live.append((end, f"{title} · Ends {discord.utils.format_dt(end, 'R')}"))
        else:
            unknown.append(f"{title} · Schedule unavailable")

    groups = {
        "Live now": [line for _, line in sorted(live)],
        "Upcoming": [line for _, line in sorted(upcoming)],
    }
    if unknown:
        groups["Schedule unavailable"] = unknown
    if not live and upcoming:
        groups = {"Upcoming": groups.pop("Upcoming"), **groups}
    card = PagedCard(
        interaction.user.id,
        "Map rotation",
        groups,
        color=BS_MINT,
        select_label="Choose a schedule",
        empty="No maps in this schedule.",
    )
    await card.send(interaction)


async def autocomplete_brawler(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    try:
        catalog = await asyncio.wait_for(
            interaction.client.brawl.brawlers(), timeout=1.5
        )
    except (BSError, asyncio.TimeoutError):
        return []
    query = current.strip().casefold()
    names = sorted(item["name"] for item in catalog if query in item["name"].casefold())
    names.sort(key=lambda name: not name.casefold().startswith(query))
    return [app_commands.Choice(name=name, value=name) for name in names[:25]]


async def find_brawler(interaction: discord.Interaction, name: str) -> dict:
    catalog = await interaction.client.brawl.brawlers()
    search = name.strip().casefold()
    exact = next((item for item in catalog if item["name"].casefold() == search), None)
    if exact:
        return exact
    matches = [item for item in catalog if search and search in item["name"].casefold()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise InvalidLookup("Several brawlers match. Pick a name from the suggestions.")
    raise InvalidLookup("Brawler not found. Pick a name from the suggestions.")


@app_commands.command(
    name="rankings",
    description="Browse player, club or brawler trophy rankings.",
)
@app_commands.describe(
    board="Players or clubs (default: players)",
    country="Two-letter country code or global",
    brawler="Filter player rankings to a specific brawler",
)
@app_commands.autocomplete(brawler=autocomplete_brawler)
async def rankings_cmd(
    interaction: discord.Interaction,
    board: Literal["Players", "Clubs"] = "Players",
    country: str = "global",
    brawler: str | None = None,
) -> None:
    await interaction.response.defer()
    region = country.strip().upper()
    if region == "GLOBAL":
        region = "global"
    elif not re.fullmatch(r"[A-Z]{2}", region):
        raise InvalidLookup("Use `global` or a two-letter country code such as `US`.")
    if brawler is not None:
        if board == "Clubs":
            raise InvalidLookup("Choose Players to rank a specific brawler.")
        match = await find_brawler(interaction, brawler)
        category = f"brawlers/{match['id']}"
        title = f"{match['name']} rankings"
    elif board == "Clubs":
        category, title = "clubs", "Club rankings"
    else:
        category, title = "players", "Player rankings"
    entries = _items(
        await interaction.client.brawl.get(f"/rankings/{region}/{category}?limit=100")
    )
    lines = [
        f"`#{entry.get('rank', index)}`  **{display_name(entry['name'])}**\n"
        f"-# {entry.get('trophies', 0):,} trophies · `{entry.get('tag', '?')}`"
        for index, entry in enumerate(entries, 1)
    ]
    await send_pages(
        interaction,
        title,
        lines,
        subtitle=region.title() if region == "global" else region,
        color=BS_GOLD,
    )


COMMANDS = (events_cmd, rankings_cmd)
