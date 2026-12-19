"""Show Ranked Elo snapshots saved by the BrawlHub tracker."""

import asyncio
import io
from datetime import datetime, timezone
from itertools import groupby, pairwise
from typing import NamedTuple

import aiohttp
import discord
from discord import app_commands
from matplotlib import patheffects
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

from brawl_api import InvalidLookup, validate_tag
from presentation import BS_MINT, Card, display_name, resolve_player_tag
from trophy_chart import graph_lock


TRACKER_URL = "https://brawl.l3gh.com"
SNAPSHOT_URL = "https://media.l3gh.com/brawl-ranked"
TRACKER_UNAVAILABLE = "The Ranked Elo tracker is unavailable. Try again shortly."
MAX_DELTA_LABELS = 12


class _RankTier(NamedTuple):
    name: str
    group: str
    cutoff: int
    color: str
    tint: float


_RANK_GROUPS = (
    ("Bronze", "#FFA24F", (0, 250, 500)),
    ("Silver", "#9BB4EF", (750, 1000, 1250)),
    ("Gold", "#FFD139", (1500, 2000, 2500)),
    ("Diamond", "#52D6F1", (3000, 3500, 4000)),
    ("Mythic", "#ED6BEA", (4500, 5000, 5500)),
    ("Legendary", "#FF6458", (6000, 6750, 7500)),
    ("Masters", "#9ADA49", (8250, 9250, 10250)),
    ("Pro", "#D8D1C5", (11250,)),
)
_RANK_TIERS = tuple(
    _RankTier(f"{group} {division}" if len(cutoffs) > 1 else group, group, cutoff, color, tint)
    for group, color, cutoffs in _RANK_GROUPS
    for cutoff, division, tint in zip(cutoffs, ("I", "II", "III"), (0.105, 0.175, 0.24))
)


async def tracker_json(session: aiohttp.ClientSession, file: str) -> dict | None:
    try:
        async with session.get(
            f"{SNAPSHOT_URL}/{file}", allow_redirects=False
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


def _draw_rank_bands(
    axis: Axes, lower: float, upper: float, next_cutoff: int | None, label_color: str,
) -> None:
    visible = []
    for index, tier in enumerate(_RANK_TIERS):
        rank_ceiling = _RANK_TIERS[index + 1].cutoff if index + 1 < len(_RANK_TIERS) else upper
        bottom, top = max(tier.cutoff, lower), min(rank_ceiling, upper)
        if bottom >= top:
            continue
        visible.append((tier, bottom, top))
        axis.axhspan(bottom, top, color=tier.color, alpha=tier.tint, linewidth=0, zorder=0)
        if tier.cutoff >= lower:
            goal = tier.cutoff == next_cutoff
            axis.axhline(
                tier.cutoff, color=tier.color, alpha=0.9 if goal else 0.45,
                linewidth=1.2 if goal else 0.8, linestyle="--" if goal else "-", zorder=1,
            )

    if len(visible) > 8:
        # Keep division lines on broad charts and give each rank one label.
        group_cutoffs = {group: cutoffs[0] for group, _, cutoffs in _RANK_GROUPS}
        labels = []
        for group, bands in groupby(visible, key=lambda band: band[0].group):
            spans = list(bands)
            labels.append((group, group_cutoffs[group], spans[0][1], spans[-1][2]))
    else:
        labels = [(tier.name, tier.cutoff, bottom, top) for tier, bottom, top in visible]

    min_label_gap = (upper - lower) * 0.055
    previous_label = lower - min_label_gap
    for name, cutoff, bottom, top in labels:
        midpoint = (top + bottom) / 2
        if midpoint - previous_label < min_label_gap:
            continue
        axis.text(
            1.015, midpoint, f"{name} · {cutoff:,}",
            transform=axis.get_yaxis_transform(), va="center", color=label_color, fontsize=10,
        )
        previous_label = midpoint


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
    padding = max(25, min(250, (max_elo - min_elo) * 0.17))
    lower, upper = max(-25, min_elo - padding), max_elo + padding
    next_cutoff = next((tier.cutoff for tier in _RANK_TIERS if tier.cutoff > scores[-1]), None)
    if next_cutoff is not None:
        upper = max(upper, next_cutoff + max(25, (next_cutoff - lower) * 0.12))
    _draw_rank_bands(axis, lower, upper, next_cutoff, muted)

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
    axis.yaxis.set_major_locator(MaxNLocator(nbins=4, integer=True))
    axis.set_ylim(lower, upper)
    axis.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.set_title("Elo", loc="left", color=muted, fontsize=12, pad=6)
    axis.set_xlabel("Recorded Elo update", color=muted, fontsize=12, labelpad=6)
    axis.tick_params(colors=muted, labelsize=11, length=0, pad=5)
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
    tag = await resolve_player_tag(interaction.user, user, tag)
    card, file = await ranked_graph_card(interaction.client.session, tag, season)
    await card.send(interaction, file=file)


async def ranked_graph_text(
    message: discord.Message, session: aiohttp.ClientSession, args: list[str]
) -> None:
    usage = "Use `.rg [#TAG or @user] [season]`, for example `.rg #PPQ9 50`."
    season = None
    if args and args[-1].isdecimal():
        if len(args[-1]) > 16:
            raise InvalidLookup(usage)
        season = int(args.pop())
        if season <= 0:
            raise InvalidLookup(usage)
    if len(args) > 1:
        raise InvalidLookup(usage)

    tag = args[0] if args else None
    user = None
    if tag and tag.startswith("<@"):
        user = next(
            (u for u in message.mentions if tag in (f"<@{u.id}>", f"<@!{u.id}>")),
            None,
        )
        if user is None:
            raise InvalidLookup(usage)
        tag = None

    tag = await resolve_player_tag(message.author, user, tag)
    card, file = await ranked_graph_card(session, tag, season)
    await message.channel.send(view=card, file=file)


async def ranked_history(
    session: aiohttp.ClientSession, tag: str, season: int | None
) -> tuple[dict, int, dict, list[datetime], list[int]]:
    tag = validate_tag(tag)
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

    return profile, season, data, times, scores


async def ranked_graph_card(
    session: aiohttp.ClientSession, tag: str, season: int | None
) -> tuple[Card, discord.File]:
    profile, season, data, times, scores = await ranked_history(session, tag, season)
    tag = profile["tag"]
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
                description="Ranked Elo gains and drops with color-coded rank bands and cutoffs",
            )
        ),
        discord.ui.ActionRow(
            discord.ui.Button(
                label="Open web tracker", url=f"{TRACKER_URL}/ranked/?tag={tag}"
            )
        ),
        subtitle=f"Ranked Elo · `#{tag}` · Season {season}",
    )
    return card, discord.File(output, filename="ranked_graph.png")
