import asyncio

import discord
from discord import app_commands

from brawl_api import InvalidLookup, _enc, _norm
from presentation import (
    BS_GOLD,
    Card,
    PagedCard,
    _items,
    display_name,
    mode_name,
    parse_time,
    resolve_tag,
    send_pages,
)
from trophy_chart import battlelog_to_trophy_history, build_trophy_graph

_graph_lock = asyncio.Lock()


RESULT_ICON: dict[str, str] = {
    "victory": "Win",
    "defeat": "Loss",
    "draw": "Draw",
}


ROSTER_SORTS = {
    "Current trophies": "trophies",
    "Peak trophies": "highestTrophies",
    "Power level": "power",
    "Tier": "rank",
    "Name": "name",
}


def roster_card(
    owner_id: int, player: dict, tag: str, sort: str = "trophies"
) -> PagedCard:
    brawlers = player.get("brawlers") or []
    groups = {}
    for label, key in sorted(ROSTER_SORTS.items(), key=lambda item: item[1] != sort):
        if key == "name":
            ordered = sorted(
                brawlers, key=lambda brawler: brawler.get("name", "").casefold()
            )
        else:
            ordered = sorted(
                brawlers, key=lambda brawler: brawler.get(key, 0), reverse=True
            )
        groups[label] = [
            f"**{display_name(brawler.get('name') or 'Unknown')}** · {brawler.get('trophies', 0):,} trophies\n"
            f"-# Peak {brawler.get('highestTrophies', 0):,} · Power {brawler.get('power', 0)} · Tier {brawler.get('rank', 0)}"
            for brawler in ordered
        ]
    return PagedCard(
        owner_id,
        player.get("name") or tag,
        groups,
        subtitle=f"Brawlers · `#{tag}`",
        select_label="Sort brawlers",
        empty="No brawlers found.",
    )


class ProfileCard(Card):
    def __init__(self, owner_id: int, player: dict, tag: str) -> None:
        super().__init__(player.get("name") or tag, owner_id=owner_id)
        self.player = player
        self.tag = tag
        brawlers = player.get("brawlers") or []
        max_power = sum(brawler.get("power", 0) == 11 for brawler in brawlers)
        wins = " · ".join(
            f"**{player.get(key, 0):,}** {label}"
            for key, label in (
                ("3vs3Victories", "3v3"),
                ("soloVictories", "solo"),
                ("duoVictories", "duo"),
            )
        )
        club = (player.get("club") or {}).get("name")
        subtitle = f"`#{tag}` · Level {player.get('expLevel', '—')}"
        if club:
            subtitle += f" · {display_name(club)}"

        roster = discord.ui.Button(label="Brawlers", style=discord.ButtonStyle.primary)
        roster.callback = self.open_roster
        battles = discord.ui.Button(label="Recent battles")
        battles.callback = self.open_battles
        self.layout(
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                f"### {player.get('trophies', 0):,} trophies\n-# Peak {player.get('highestTrophies', 0):,}"
            ),
            discord.ui.TextDisplay(f"**Wins**\n{wins}"),
            discord.ui.TextDisplay(
                f"**{len(brawlers):,}** brawlers unlocked · **{max_power:,}** at power 11"
            ),
            discord.ui.ActionRow(roster, battles),
            subtitle=subtitle,
        )

    async def open_roster(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        await roster_card(interaction.user.id, self.player, self.tag).send(
            interaction, ephemeral=True
        )

    async def open_battles(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        data = await interaction.client.brawl.get(
            f"/players/{_enc(self.tag)}/battlelog"
        )
        card = PagedCard(
            interaction.user.id,
            self.title,
            {"All": battle_rows(_items(data), self.tag)},
            subtitle=f"Recent battles · `#{self.tag}`",
            empty="No recent battles found.",
        )
        await card.send(interaction, ephemeral=True)


@app_commands.command(
    name="profile",
    description="See a player's trophies, wins, brawlers and recent battles.",
)
@app_commands.describe(
    user="Discord user with a linked tag", tag="Brawl Stars player tag"
)
async def profile_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    tag = await resolve_tag(interaction, user, tag)
    player = await interaction.client.brawl.get(f"/players/{_enc(tag)}")
    await ProfileCard(interaction.user.id, player, tag).send(interaction)


def battle_rows(battles: list[dict], bs_tag: str) -> list[str]:
    lines: list[str] = []
    for b in battles:
        event = b.get("event", {})
        battle = b.get("battle", {})
        mode = event.get("mode") or battle.get("mode", "unknown")
        result = battle.get("result")

        all_entries: list[dict] = []

        players = battle.get("players") or []
        teams = battle.get("teams") or []

        all_entries.extend(players)

        for team in teams:
            if isinstance(team, list):
                all_entries.extend(team)
            elif isinstance(team, dict):
                all_entries.extend(team.get("players", []))
        rank = battle.get("rank")
        tc = battle.get("trophyChange")
        brawler = None
        for entry in all_entries:
            if _norm(entry.get("tag", "")) != _norm(bs_tag):
                continue
            if rank is None:
                rank = entry.get("rank")
            if tc is None:
                tc = entry.get("trophyChange")
            brawler_data = entry.get("brawler")
            brawlers_data = entry.get("brawlers")  # duels only

            if isinstance(brawler_data, dict):
                brawler = brawler_data.get("name")
                if tc is None:
                    tc = entry.get("trophyChange")
            elif isinstance(brawlers_data, list) and brawlers_data:
                brawler = " / ".join(b.get("name", "?").title() for b in brawlers_data)
                if tc is None:
                    tc = (
                        sum(b["trophyChange"] for b in brawlers_data)
                        if all(
                            isinstance(b.get("trophyChange"), int)
                            for b in brawlers_data
                        )
                        else None
                    )
            break

        label = display_name((brawler or "Unknown brawler").title())
        res_icon = (
            f"`#{rank}`"
            if rank is not None
            else RESULT_ICON.get(result, "Result unavailable")
        )
        tc_str = f" · **{tc:+d} trophies**" if isinstance(tc, int) else ""
        mode_label = mode_name(mode)
        map_name = display_name(event.get("map") or "Map unavailable")
        played = parse_time(b.get("battleTime"))
        time_label = f" · {discord.utils.format_dt(played, 'R')}" if played else ""
        lines.append(
            f"**{res_icon}**{tc_str} · {mode_label}\n-# {map_name} · {label}{time_label}"
        )

    return lines


@app_commands.command(name="battlelog", description="Recent battle log for a player.")
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Explicit player tag",
    count="Battles to show (1–25, default 15)",
)
async def battlelog_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
    count: app_commands.Range[int, 1, 25] = 15,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    bs_tag = await resolve_tag(interaction, user, tag)

    log_data, p = await asyncio.gather(
        api.get(f"/players/{_enc(bs_tag)}/battlelog"),
        api.get(f"/players/{_enc(bs_tag)}"),
    )

    await send_pages(
        interaction,
        p.get("name") or bs_tag,
        battle_rows(_items(log_data)[:count], bs_tag),
        subtitle=f"Recent battles · `#{bs_tag}`",
        empty="No recent battles found.",
    )


@app_commands.command(
    name="brawlers", description="List all brawlers owned by a player."
)
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Explicit player tag",
    sort="Sort field",
)
@app_commands.choices(
    sort=[
        app_commands.Choice(name="Trophies", value="trophies"),
        app_commands.Choice(name="Best trophies", value="highestTrophies"),
        app_commands.Choice(name="Power level", value="power"),
        app_commands.Choice(name="Rank", value="rank"),
        app_commands.Choice(name="Name", value="name"),
    ]
)
async def brawlers_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
    sort: str = "trophies",
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    bs_tag = await resolve_tag(interaction, user, tag)

    p = await api.get(f"/players/{_enc(bs_tag)}")

    await roster_card(interaction.user.id, p, bs_tag, sort).send(interaction)


@app_commands.command(
    name="compare", description="Compare two Brawl Stars players side by side."
)
@app_commands.describe(
    tag1="First player tag (blank = your linked tag)",
    tag2="Second player tag",
    user1="First Discord user",
    user2="Second Discord user",
)
async def compare_cmd(
    interaction: discord.Interaction,
    tag1: str | None = None,
    tag2: str | None = None,
    user1: discord.User | None = None,
    user2: discord.User | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl

    try:
        bs1 = await resolve_tag(interaction, user1, tag1)
    except InvalidLookup as error:
        raise InvalidLookup(f"Player 1: {error}") from error

    if tag2 is None and user2 is None:
        raise InvalidLookup("Provide a second player with `tag2` or `user2`.")

    try:
        bs2 = await resolve_tag(interaction, user2, tag2)
    except InvalidLookup as error:
        raise InvalidLookup(f"Player 2: {error}") from error

    p1, p2 = await asyncio.gather(
        api.get(f"/players/{_enc(bs1)}"),
        api.get(f"/players/{_enc(bs2)}"),
    )

    metrics = (
        ("trophies", "Trophies"),
        ("highestTrophies", "Peak trophies"),
        ("3vs3Victories", "3v3 wins"),
        ("soloVictories", "Solo wins"),
        ("duoVictories", "Duo wins"),
    )
    names = [
        f"**{display_name(player.get('name') or tag)}** (`#{tag}`)"
        for player, tag in ((p1, bs1), (p2, bs2))
    ]
    lines = []
    for key, label in metrics:
        left, right = p1.get(key, 0), p2.get(key, 0)
        first = f"**{left:,}**" if left > right else f"{left:,}"
        second = f"**{right:,}**" if right > left else f"{right:,}"
        lines.append(f"{label} · {first} / {second}")
    lines.append(
        f"Brawlers · {len(p1.get('brawlers') or [])} / {len(p2.get('brawlers') or [])}"
    )
    card = Card("Player comparison")
    card.layout(
        discord.ui.TextDisplay(" vs ".join(names)),
        discord.ui.Separator(),
        discord.ui.TextDisplay("\n".join(lines)),
    )
    await card.send(interaction)


@app_commands.command(
    name="trophygraph",
    description="Estimate trophy progress from the recent battle log.",
)
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Explicit Brawl Stars player tag",
)
async def trophygraph_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl

    bs_tag = await resolve_tag(interaction, user, tag)

    p, log_data = await asyncio.gather(
        api.get(f"/players/{_enc(bs_tag)}"),
        api.get(f"/players/{_enc(bs_tag)}/battlelog"),
    )

    current_trophies = p.get("trophies", 0)
    player_name = p.get("name", bs_tag)
    battles = _items(log_data)

    history = battlelog_to_trophy_history(battles, current_trophies)

    card = Card(player_name, color=BS_GOLD)
    if len(history) < 2:
        card.layout(
            discord.ui.TextDisplay(
                f"**{current_trophies:,} trophies**\nThe recent battle log has no reported trophy changes."
            ),
            subtitle=f"Trophy chart · `#{bs_tag}`",
        )
        await card.send(interaction)
        return

    battle_count = len(history) - 1
    async with _graph_lock:
        buf = await asyncio.to_thread(build_trophy_graph, history)
    delta = history[-1] - history[0]
    card.layout(
        discord.ui.TextDisplay(
            f"**{current_trophies:,} trophies now**\n-# {delta:+,} across {battle_count} battles with reported changes"
        ),
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(
                "attachment://trophy_graph.png",
                description="Estimated trophies by battle",
            )
        ),
        subtitle=f"Trophy chart · `#{bs_tag}` · Estimated from recent battles",
    )
    await card.send(interaction, file=discord.File(buf, filename="trophy_graph.png"))


COMMANDS = (
    profile_cmd,
    battlelog_cmd,
    brawlers_cmd,
    compare_cmd,
    trophygraph_cmd,
)
