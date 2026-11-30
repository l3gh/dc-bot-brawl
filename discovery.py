import asyncio
import re
from datetime import datetime, timezone

import discord
from discord import app_commands

from brawl_api import BSError, InvalidLookup
from presentation import (
    BS_GOLD,
    BS_MINT,
    Card,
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
    raise InvalidLookup(
        "Brawler not found. Pick a name from the suggestions or use `/brawlerlist`."
    )


@app_commands.command(
    name="brawlerlist", description="Browse the full Brawl Stars brawler catalog."
)
async def brawlerlist_cmd(interaction: discord.Interaction) -> None:
    await interaction.response.defer()
    catalog = await interaction.client.brawl.brawlers()
    names = sorted(display_name(item["name"]) for item in catalog)
    await send_pages(interaction, "Brawler catalog", names)


@app_commands.command(
    name="brawlerinfo", description="Look up a brawler's gadgets and star powers."
)
@app_commands.autocomplete(name=autocomplete_brawler)
async def brawlerinfo_cmd(interaction: discord.Interaction, name: str) -> None:
    await interaction.response.defer()
    brawler = await find_brawler(interaction, name)
    card = Card(brawler["name"])
    sections = []
    for key, label in (("gadgets", "Gadgets"), ("starPowers", "Star powers")):
        values = brawler.get(key) or []
        names = "\n".join(f"• {display_name(item['name'])}" for item in values)
        sections.append(
            discord.ui.TextDisplay(f"**{label}**\n{names or 'None listed'}")
        )
    card.layout(discord.ui.Separator(), *sections)
    await card.send(interaction)


async def show_rankings(
    interaction: discord.Interaction, country: str, category: str, label: str
) -> None:
    region = country.strip().upper()
    if region == "GLOBAL":
        region = "global"
    elif not re.fullmatch(r"[A-Z]{2}", region):
        raise InvalidLookup("Use `global` or a two-letter country code such as `US`.")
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
        label,
        lines,
        subtitle=region.title() if region == "global" else region,
        color=BS_GOLD,
    )


@app_commands.command(
    name="rankings_players",
    description="Browse the top players globally or by country.",
)
@app_commands.describe(country="Two-letter country code or global")
async def rankings_players_cmd(
    interaction: discord.Interaction, country: str = "global"
) -> None:
    await interaction.response.defer()
    await show_rankings(interaction, country, "players", "Player rankings")


@app_commands.command(
    name="rankings_clubs", description="Browse the top clubs globally or by country."
)
@app_commands.describe(country="Two-letter country code or global")
async def rankings_clubs_cmd(
    interaction: discord.Interaction, country: str = "global"
) -> None:
    await interaction.response.defer()
    await show_rankings(interaction, country, "clubs", "Club rankings")


@app_commands.command(
    name="rankings_brawler",
    description="Browse the top players for a specific brawler.",
)
@app_commands.describe(country="Two-letter country code or global")
@app_commands.autocomplete(brawler=autocomplete_brawler)
async def rankings_brawler_cmd(
    interaction: discord.Interaction, brawler: str, country: str = "global"
) -> None:
    await interaction.response.defer()
    match = await find_brawler(interaction, brawler)
    await show_rankings(
        interaction, country, f"brawlers/{match['id']}", f"{match['name']} rankings"
    )


COMMANDS = (
    events_cmd,
    brawlerlist_cmd,
    brawlerinfo_cmd,
    rankings_players_cmd,
    rankings_clubs_cmd,
    rankings_brawler_cmd,
)
