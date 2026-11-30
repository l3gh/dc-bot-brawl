"""Show Ranked Elo snapshots saved by the l3gh.com tracker."""

import asyncio
import io
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from discord import app_commands
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

from brawl_api import InvalidLookup, validate_tag
from presentation import BS_MINT, Card, display_name, resolve_tag
from trophy_chart import graph_lock


TRACKER_URL = "https://l3gh.com"
TRACKER_UNAVAILABLE = "The Ranked Elo tracker is unavailable. Try again shortly."
SNAPSHOT_GAP = timedelta(minutes=15)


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


def build_ranked_graph(times: list[datetime], scores: list[int]) -> io.BytesIO:
    background = "#171925"
    muted = "#C0C4D8"
    mint = "#5AD8A6"
    figure = Figure(figsize=(8, 3.4), dpi=150, facecolor=background, layout="constrained")
    axis = figure.subplots()
    axis.set_facecolor(background)

    # Leave a break when the tracker missed several polls.
    plotted_times = [times[0]]
    plotted_scores = [scores[0]]
    for index, (time, score) in enumerate(zip(times[1:], scores[1:]), 1):
        if time - times[index - 1] > SNAPSHOT_GAP:
            plotted_times.append(time)
            plotted_scores.append(float("nan"))
        plotted_times.append(time)
        plotted_scores.append(score)
    axis.plot(plotted_times, plotted_scores, color=mint, linewidth=2, marker=".", markersize=3)
    axis.scatter([times[-1]], [scores[-1]], color=mint, s=36, zorder=4)

    spread = max(scores) - min(scores)
    padding = max(25, spread * 0.15)
    axis.set_ylim(max(0, min(scores) - padding), max(scores) + padding)
    if len(times) == 1:
        window = timedelta(minutes=5)
        axis.set_xlim(times[0] - window, times[0] + window)
    else:
        axis.margins(x=0.04)
    locator = AutoDateLocator(tz=timezone.utc, minticks=3, maxticks=7)
    axis.xaxis.set_major_locator(locator)
    axis.xaxis.set_major_formatter(ConciseDateFormatter(locator, tz=timezone.utc))
    axis.xaxis.get_offset_text().set_color(muted)
    axis.yaxis.set_major_locator(MaxNLocator(nbins=4, integer=True))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.set_title("Ranked Elo over time", loc="left", color="#F2F3FA", fontsize=13, pad=12)
    axis.set_xlabel("Snapshot time (UTC)", color=muted, fontsize=9, labelpad=8)
    axis.tick_params(colors=muted, labelsize=9, length=0, pad=7)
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

    async with graph_lock:
        output = await asyncio.to_thread(build_ranked_graph, times, scores)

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
                "attachment://ranked_graph.png", description="Recorded Ranked Elo by time"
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
