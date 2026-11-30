import asyncio

import discord
from discord import app_commands

from brawl_api import InvalidLookup, _enc, _norm
from presentation import (
    _embed,
    _err,
    _items,
    display_name,
    mode_name,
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


@app_commands.command(name="profile", description="Full Brawl Stars player profile.")
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Explicit Brawl Stars player tag",
)
async def profile_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    bs_tag = await resolve_tag(interaction, user, tag)

    p = await api.get(f"/players/{_enc(bs_tag)}")

    club = p.get("club") or {}
    em = _embed(f"{p.get('name', '?')}  •  #{bs_tag}")
    em.add_field(name="🏆 Trophies", value=f"{p.get('trophies', 0):,}", inline=True)
    em.add_field(
        name="Best Ever", value=f"{p.get('highestTrophies', 0):,}", inline=True
    )
    em.add_field(name="Exp Level", value=str(p.get("expLevel", "?")), inline=True)
    em.add_field(
        name="⚡ 3v3 Wins", value=f"{p.get('3vs3Victories', 0):,}", inline=True
    )
    em.add_field(name="Solo Wins", value=f"{p.get('soloVictories', 0):,}", inline=True)
    em.add_field(name="Duo Wins", value=f"{p.get('duoVictories', 0):,}", inline=True)
    em.add_field(
        name="🥊 Brawlers", value=str(len((p.get("brawlers") or []))), inline=True
    )
    if club:
        em.add_field(name="🛡️ Club", value=club.get("name", "?"), inline=False)
    await interaction.followup.send(embed=em)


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

    battles = _items(log_data)[:count]
    if not battles:
        await interaction.followup.send(embed=_err("No recent battles found."))
        return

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
        res_icon = f"`#{rank}`" if rank is not None else RESULT_ICON.get(result, "❓")
        tc_str = f" · {tc:+d} 🏆" if tc is not None else ""
        mode_label = mode_name(mode)
        map_name = display_name(event.get("map") or "Map unavailable")
        lines.append(f"**{mode_label}** · {map_name}\n{res_icon} · {label}{tc_str}")

    await send_pages(interaction, f"{p.get('name', '?')} · Recent battles", lines)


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

    brawlers: list[dict] = list(p.get("brawlers") or [])
    if sort == "name":
        brawlers.sort(key=lambda b: b.get("name", "").lower())
    else:
        brawlers.sort(key=lambda b: b.get(sort, 0), reverse=True)

    lines = []
    for b in brawlers:
        name = display_name(b.get("name", "?").title())
        tr = b.get("trophies", 0)
        ht = b.get("highestTrophies", 0)
        pw = b.get("power", 0)
        rk = b.get("rank", 0)
        lines.append(f"**{name}** · 🏆 {tr:,} ↑{ht:,} · P{pw} R{rk}")

    await send_pages(
        interaction,
        f"{p.get('name', '?')} · Brawlers",
        lines,
        empty="No brawlers found.",
    )


@app_commands.command(name="top", description="Show top brawlers for a player.")
@app_commands.describe(
    length="How many entries to show",
    mode="Sort by current or peak",
    user="Discord user (uses their linked tag)",
    tag="Explicit player tag",
)
@app_commands.choices(
    length=[
        app_commands.Choice(name="Top 5", value=5),
        app_commands.Choice(name="Top 10", value=10),
        app_commands.Choice(name="Top 25", value=25),
    ],
    mode=[
        app_commands.Choice(name="Current trophies", value="current"),
        app_commands.Choice(name="Peak trophies", value="peak"),
    ],
)
async def top_cmd(
    interaction: discord.Interaction,
    length: int = 10,
    mode: str = "current",
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl

    bs_tag = await resolve_tag(interaction, user, tag)

    p = await api.get(f"/players/{_enc(bs_tag)}")

    brawlers: list[dict] = list(p.get("brawlers") or [])

    if mode == "current":
        key = "trophies"
        title_mode = "Current Trophies"
    else:
        key = "highestTrophies"
        title_mode = "Peak Trophies"

    brawlers.sort(key=lambda b: b.get(key, 0), reverse=True)
    top_list = brawlers[:length]

    lines = []
    for i, b in enumerate(top_list, 1):
        name = display_name(b.get("name", "?").title())
        tr = b.get("trophies", 0)
        ht = b.get("highestTrophies", 0)
        lines.append(f"`#{i:02}` **{name}** · 🏆 {tr:,} (↑{ht:,})")

    em = _embed(f"🏆 Top {length} Brawlers · {p.get('name', '?')} #{bs_tag}")
    em.description = "\n".join(lines) or "No data."
    em.set_footer(text=f"Sorted by {title_mode}  •  api.brawlstars.com")

    await interaction.followup.send(embed=em)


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
    embed = _embed("Player comparison")
    for player, opponent, tag in ((p1, p2, bs1), (p2, p1, bs2)):
        lines = []
        for key, label in metrics:
            score = player.get(key, 0)
            marker = " **↑**" if score > opponent.get(key, 0) else ""
            lines.append(f"{label} · {score:,}{marker}")
        lines.append(f"Brawlers · {len(player.get('brawlers') or [])}")
        embed.add_field(
            name=f"{player.get('name', '?')} · #{tag}",
            value="\n".join(lines),
            inline=True,
        )
    await interaction.followup.send(embed=embed)


@app_commands.command(name="stats", description="Quick personal stats summary.")
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Explicit Brawl Stars player tag",
)
async def stats_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    bs_tag = await resolve_tag(interaction, user, tag)

    p = await api.get(f"/players/{_enc(bs_tag)}")

    brawlers = p.get("brawlers") or []
    max_p9 = sum(1 for b in brawlers if b.get("power", 0) >= 9)
    max_p11 = sum(1 for b in brawlers if b.get("power", 0) == 11)
    total_wins = (
        p.get("3vs3Victories", 0) + p.get("soloVictories", 0) + p.get("duoVictories", 0)
    )

    em = _embed(f"📊  Quick Stats · {p.get('name', '?')} #{bs_tag}")
    em.add_field(name="🏆 Trophies", value=f"{p.get('trophies', 0):,}", inline=True)
    em.add_field(
        name="Best Ever", value=f"{p.get('highestTrophies', 0):,}", inline=True
    )
    em.add_field(name="Exp Level", value=str(p.get("expLevel", "?")), inline=True)
    em.add_field(name="🥊 Brawlers", value=str(len(brawlers)), inline=True)
    em.add_field(name="⚡ P9+ Brawlers", value=str(max_p9), inline=True)
    em.add_field(name="💎 Max (P11)", value=str(max_p11), inline=True)
    em.add_field(name="🎯 Total Wins", value=f"{total_wins:,}", inline=True)
    em.add_field(
        name="⚡ 3v3 Wins", value=f"{p.get('3vs3Victories', 0):,}", inline=True
    )
    em.add_field(name="Solo wins", value=f"{p.get('soloVictories', 0):,}", inline=True)
    if p.get("club"):
        em.add_field(name="🛡️ Club", value=p["club"].get("name", "?"), inline=False)
    await interaction.followup.send(embed=em)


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
    best_trophies = p.get("highestTrophies", 0)
    player_name = p.get("name", bs_tag)
    battles = _items(log_data)

    history = battlelog_to_trophy_history(battles, current_trophies)

    if len(history) < 2:
        em = _embed("No trophy changes found", color=0xF57C00)
        em.description = (
            "The API supplied no trophy changes for these battles.\n\n"
            f"Current trophies: **{current_trophies:,}** 🏆 "
        )
        await interaction.followup.send(embed=em)
        return

    ranked_count = len(history) - 1

    # Matplotlib is not thread-safe; serialize renders without blocking the event loop.
    async with _graph_lock:
        buf = await asyncio.to_thread(
            build_trophy_graph,
            bs_tag,
            player_name,
            history,
            current_trophies,
            best_trophies,
            ranked_count,
        )

    delta_val = history[-1] - history[0]
    sign = "+" if delta_val >= 0 else ""
    em = discord.Embed(
        title=f"🏆 {player_name}  •  #{bs_tag}",
        description=f"{sign}{delta_val:,} trophies across **{ranked_count}** battles with reported changes",
        color=0xF7C948,
    )
    em.set_footer(text="Estimated from the recent battle log")

    file = discord.File(buf, filename="trophy_graph.png")
    em.set_image(url="attachment://trophy_graph.png")
    await interaction.followup.send(embed=em, file=file)


COMMANDS = (
    profile_cmd,
    battlelog_cmd,
    brawlers_cmd,
    top_cmd,
    compare_cmd,
    stats_cmd,
    trophygraph_cmd,
)
