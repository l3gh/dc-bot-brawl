"""Show Ranked Elo snapshots saved by the l3gh.com tracker."""

import asyncio
import io
from datetime import datetime, timezone
from itertools import groupby, pairwise

import aiohttp
import discord
from discord import app_commands
from matplotlib import patheffects
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

from brawl_api import InvalidLookup, validate_tag
from presentation import BS_MINT, Card, display_name, resolve_tag
from trophy_chart import graph_lock


TRACKER_URL = "https://l3gh.com"
TRACKER_UNAVAILABLE = "The Ranked Elo tracker is unavailable. Try again shortly."
MAX_DELTA_LABELS = 12


async def tracker_json(session: aiohttp.ClientSession, file: str) -> dict | None:
    try:
        async with session.get(
            f"{TRACKER_URL}/api/brawl-ranked/{file}", allow_redirects=False
        ) as response:
            if response.status == 404:
                return None
            if response.status != 200:
                raise InvalidLookup(TRACKER_UNAVAILABLE)
            data = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
        raise InvalidLookup(TRACKER_UNAVAILABLE) from error
    if not isinstance(data, dict):
        raise InvalidLookup(TRACKER_UNAVAILABLE)
    return data


def read_snapshots(data: dict, season: int) -> tuple[list[datetime], list[int]]:
    points = data.get("points")
    if (
        type(data.get("season")) is not int
        or data["season"] != season
        or not isinstance(points, list)
    ):
        raise InvalidLookup(TRACKER_UNAVAILABLE)
    times = []
    scores = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise InvalidLookup(TRACKER_UNAVAILABLE)
        timestamp, elo = point
        if type(timestamp) is not int or type(elo) is not int or timestamp < 0 or elo < 0:
            raise InvalidLookup(TRACKER_UNAVAILABLE)
        try:
            time = datetime.fromtimestamp(timestamp / 1000, timezone.utc)
        except (OverflowError, OSError, ValueError) as error:
            raise InvalidLookup(TRACKER_UNAVAILABLE) from error
        if times and time <= times[-1]:
            raise InvalidLookup(TRACKER_UNAVAILABLE)
        times.append(time)
        scores.append(elo)
    return times, scores


def build_ranked_graph(scores: list[int]) -> io.BytesIO:
    background = "#171925"
    muted = "#C0C4D8"
    mint = "#65E2AE"
    coral = "#FF9A9E"
    figure = Figure(figsize=(6.4, 3.2), dpi=180, facecolor=background, layout="constrained")
    axis = figure.subplots()
    axis.set_facecolor(background)

    count = len(scores)
    updates = range(1, count + 1)
    deltas = [current - previous for previous, current in pairwise(scores)]
    colors = [mint if delta > 0 else coral for delta in deltas]
    min_elo, max_elo = min(scores), max(scores)
    padding = max(25, (max_elo - min_elo) * 0.17)
    lower, upper = min_elo - padding, max_elo + padding

    axis.scatter(
        1, scores[0], color=background if deltas else mint, edgecolors=mint,
        s=30, linewidths=1, zorder=3,
    )
    if deltas:
        segments = list(pairwise(zip(updates, scores)))
        axis.add_collection(LineCollection(segments, colors=colors, linewidths=1.7))
        dot_size = max(4, min(28, 280 / count))
        axis.scatter(
            updates[1:], scores[1:], c=colors, s=[dot_size] * (count - 2) + [38],
            edgecolors=background, linewidths=0.5, zorder=3,
        )

    # Leave room for the line and markers when a season has many updates.
    if len(deltas) <= MAX_DELTA_LABELS:
        for update, score, delta, color in zip(updates[1:], scores[1:], deltas, colors):
            axis.annotate(
                f"{delta:+,}".replace("-", "−"), (update, score),
                xytext=(0, 7 if delta > 0 else -7), textcoords="offset points",
                ha="center", va="bottom" if delta > 0 else "top",
                fontsize=12, color=color,
                path_effects=[patheffects.withStroke(linewidth=2.5, foreground=background)],
            )
        axis.set_xticks(updates)
    else:
        ticks = MaxNLocator(nbins=7, integer=True).tick_values(1, count)
        axis.set_xticks([tick for tick in ticks if 1 <= tick <= count])
    x_padding = max(0.45, (count - 1) * 0.035)
    axis.set_xlim(1 - x_padding, count + x_padding)
    axis.set_yticks(MaxNLocator(nbins=4, integer=True).tick_values(max(0, lower), upper))
    axis.set_ylim(lower, upper)
    axis.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.set_title("Elo", loc="left", color=muted, fontsize=12, pad=6)
    axis.set_xlabel("Recorded Elo update", color=muted, fontsize=12, labelpad=6)
    axis.tick_params(colors=muted, labelsize=11, length=0, pad=5)
    axis.set_axisbelow(True)
    axis.yaxis.grid(True, color="#34374A", linewidth=0.8)
    for spine in axis.spines.values():
        spine.set_visible(False)
    output = io.BytesIO()
    figure.savefig(output, format="png")
    output.seek(0)
    return output


@app_commands.command(
    name="rankedgraph", description="Chart a tracked player's Brawl Stars Ranked Elo."
)
@app_commands.describe(
    user="Discord user whose linked tag will be used",
    tag="Brawl Stars player tag",
    season="Ranked season number (defaults to the latest tracked season)",
)
async def rankedgraph_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
    season: int | None = None,
) -> None:
    await interaction.response.defer()
    tag = validate_tag(await resolve_tag(interaction, user, tag))
    session = interaction.client.session
    profile = await tracker_json(session, f"{tag}.json")
    if profile is None:
        raise InvalidLookup(f"The tracker has no saved Ranked Elo for `#{tag}` yet.")
    seasons = profile.get("seasons")
    if (
        profile.get("tag") != tag
        or not isinstance(seasons, list)
        or any(type(value) is not int or value <= 0 for value in seasons)
    ):
        raise InvalidLookup(TRACKER_UNAVAILABLE)
    if not seasons:
        raise InvalidLookup(f"The tracker has no saved Ranked Elo for `#{tag}` yet.")
    if season is None:
        season = max(seasons)
    elif season not in seasons:
        raise InvalidLookup(f"No saved Ranked Elo for `#{tag}` in season {season}.")

    data = await tracker_json(session, f"{tag}-{season}.json")
    if data is None:
        raise InvalidLookup(TRACKER_UNAVAILABLE)
    times, scores = read_snapshots(data, season)
    if not times:
        raise InvalidLookup(f"No saved Ranked Elo for `#{tag}` in season {season}.")

    updates = [score for score, _ in groupby(scores)]
    async with graph_lock:
        output = await asyncio.to_thread(build_ranked_graph, updates)

    name = profile.get("name")
    rank = data.get("rank")
    rank_text = f" · {display_name(rank[:60])}" if isinstance(rank, str) and rank else ""
    summary = "First snapshot" if len(scores) == 1 else (
        f"{scores[-1] - scores[0]:+,} Elo across {len(scores):,} snapshots"
    )
    card = Card(name if isinstance(name, str) and name else tag, color=BS_MINT)
    card.layout(
        discord.ui.TextDisplay(
            f"**{scores[-1]:,} Elo**{rank_text}\n"
            f"-# {summary} · Last checked {discord.utils.format_dt(times[-1], 'f')}"
        ),
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(
                "attachment://ranked_graph.png",
                description="Ranked Elo gains and drops by recorded update",
            )
        ),
        discord.ui.ActionRow(
            discord.ui.Button(
                label="Open web tracker", url=f"{TRACKER_URL}/tools/ranked/?tag={tag}"
            )
        ),
        subtitle=f"Ranked Elo · `#{tag}` · Season {season}",
    )
    await card.send(interaction, file=discord.File(output, filename="ranked_graph.png"))
