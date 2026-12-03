"""Render approximate trophy history from recent battles."""

import asyncio
import io

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

from brawl_api import battle_trophy_change, find_battle_player

# Matplotlib font and rendering state is shared across chart commands.
graph_lock = asyncio.Lock()


def battlelog_to_trophy_history(
    battles: list[dict],
    current_trophies: int,
    tag: str | None = None,
) -> list[int]:
    """Reconstruct the starting total and the total after each reported change."""
    points: list[int] = []
    running = current_trophies
    for entry in battles:
        battle = entry.get("battle", {})
        player = find_battle_player(battle, tag) if tag is not None else {}
        change = battle_trophy_change(battle, player)
        if change is not None:
            points.append(running)
            running -= change

    if not points:
        return []

    points.append(running)
    points.reverse()
    return points


def build_trophy_graph(history: list[int]) -> io.BytesIO:
    """Plot the starting total and the total after each reported change."""
    background = "#171925"
    muted = "#C0C4D8"
    gold = "#FFC64B"
    figure = Figure(
        figsize=(8, 3.4), dpi=150, facecolor=background, layout="constrained"
    )
    axis = figure.subplots()
    axis.set_facecolor(background)

    battles = range(len(history))
    spread = max(history) - min(history)
    padding = max(4, spread * 0.18)
    baseline = min(history) - padding
    axis.set_ylim(baseline, max(history) + padding)
    axis.set_xlim(-0.2, len(history) - 0.8)
    axis.fill_between(battles, history, baseline, color=gold, alpha=0.10, linewidth=0)
    axis.plot(battles, history, color=gold, linewidth=2.2, marker="o", markersize=3)
    axis.scatter([battles[-1]], [history[-1]], color=gold, s=34, zorder=4)

    axis.set_title(
        "Trophies by battle", loc="left", color="#F2F3FA", fontsize=13, pad=12
    )
    axis.set_xlabel(
        "Battles with reported changes", color=muted, fontsize=9, labelpad=8
    )
    axis.yaxis.set_major_locator(MaxNLocator(nbins=4, integer=True))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
    axis.tick_params(colors=muted, labelsize=9, length=0, pad=7)
    axis.set_axisbelow(True)
    axis.yaxis.grid(True, color="#34374A", linewidth=0.8)
    for spine in axis.spines.values():
        spine.set_visible(False)

    output = io.BytesIO()
    figure.savefig(output, format="png")
    output.seek(0)
    return output
