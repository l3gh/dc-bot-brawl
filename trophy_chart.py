"""Render approximate trophy history from recent battles."""

import io

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

_BG = "#0B0C18"
_PLOT_BG = "#11121F"
_GOLD = "#F7C948"
_GOLDDIM = "#C49B20"
_ACCENT = "#4FC3F7"
_TEXT_HI = "#FFFFFF"
_TEXT_LO = "#8E90AA"
_GRID = "#1E2035"


def battlelog_to_trophy_history(
    battles: list[dict],
    current_trophies: int,
) -> list[int]:
    """
    Reconstruct trophy counts per ranked battle, ordered oldest → newest.
    X-axis is battle index, not time — avoids distortion from uneven play sessions.
    Returns a list of trophy counts (one per ranked battle + the "before" starting point).
    """
    ranked_tcs: list[int] = []
    for b in battles:
        tc = b.get("battle", {}).get("trophyChange")
        if tc is None:
            continue
        ranked_tcs.append(int(tc))

    if not ranked_tcs:
        return []

    points: list[int] = []
    running = current_trophies
    for tc in ranked_tcs:
        points.append(running)
        running -= tc

    points.append(running)
    points.reverse()
    return points


def build_trophy_graph(
    tag: str,
    player_name: str,
    history: list[int],
    current_trophies: int,
    best_trophies: int,
    battle_count: int,
) -> io.BytesIO:
    """
    Render a dark-themed trophy-per-battle chart.
    X-axis = battle number (1 = oldest), no timestamps.
    Returns a BytesIO PNG.
    """
    trophies = history
    xs = list(range(len(trophies)))

    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=150)
    fig.patch.set_facecolor(_BG)
    ax.set_facecolor(_PLOT_BG)
    for spine in ax.spines.values():
        spine.set_visible(False)

    ax.yaxis.grid(True, color=_GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)

    # ── gradient fill ─────────────────────────────────────
    y_floor = min(trophies) - (max(trophies) - min(trophies)) * 0.05
    n_strips = 50
    for i in range(n_strips):
        frac = i / n_strips
        alpha = 0.22 * (1 - frac) ** 1.8
        ax.fill_between(
            xs,
            y_floor,
            trophies,
            where=[t >= y_floor + frac * (max(trophies) - y_floor) for t in trophies],
            color=_GOLDDIM,
            alpha=alpha,
            zorder=1,
            linewidth=0,
        )

    # ── glow + line ───────────────────────────────────────
    ax.plot(xs, trophies, color=_GOLD, linewidth=6, alpha=0.15, zorder=2)
    ax.plot(xs, trophies, color=_GOLD, linewidth=1.9, alpha=1.0, zorder=3)

    # ── dots — each one is a real battle ─────────────────
    ax.scatter(
        xs, trophies, s=24, color=_PLOT_BG, edgecolors=_GOLD, linewidths=1.4, zorder=4
    )
    ax.scatter([xs[-1]], [trophies[-1]], s=70, color=_GOLD, zorder=5)

    # ── y-axis limits (must come before PB line check) ───
    spread = max(trophies) - min(trophies) or 50
    padding = max(spread * 0.25, 30)
    y_bottom = min(trophies) - padding
    y_top = max(trophies) + padding
    ax.set_ylim(y_bottom, y_top)

    # ── best-ever line (only if it fits in the visible range) ─
    if best_trophies > max(trophies) and best_trophies <= y_top:
        ax.axhline(
            best_trophies,
            color=_ACCENT,
            linewidth=1.1,
            linestyle="--",
            alpha=0.55,
            zorder=3,
        )
        ax.text(
            xs[0],
            best_trophies,
            f"  PB: {best_trophies:,}",
            color=_ACCENT,
            fontsize=7.5,
            va="bottom",
            fontfamily="DejaVu Sans",
        )

    # ── x-axis: integer battle numbers ───────────────────
    ax.tick_params(colors=_TEXT_LO, labelsize=8.5, length=0, pad=6)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{int(v):,}"))
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True, nbins=10))
    ax.xaxis.set_major_formatter(
        mticker.FuncFormatter(
            lambda v, _: f"#{int(v)}" if 0 < v <= battle_count else ""
        )
    )

    # ── x-axis labels: "oldest" / "now" ──────────────────
    ax.set_xlim(-0.5, len(xs) - 0.5)
    ax.text(
        xs[0],
        y_bottom,
        " oldest",
        color=_TEXT_LO,
        fontsize=7.5,
        ha="left",
        va="bottom",
        fontfamily="DejaVu Sans",
    )
    ax.text(
        xs[-1],
        y_bottom,
        "now ",
        color=_TEXT_LO,
        fontsize=7.5,
        ha="right",
        va="bottom",
        fontfamily="DejaVu Sans",
    )

    # ── current value annotation ──────────────────────────
    ax.annotate(
        f"  {trophies[-1]:,}",
        xy=(xs[-1], trophies[-1]),
        xytext=(8, 4),
        textcoords="offset points",
        color=_GOLD,
        fontsize=9.5,
        fontweight="bold",
        fontfamily="DejaVu Sans",
    )

    # ── net delta badge ───────────────────────────────────
    delta = trophies[-1] - trophies[0]
    delta_str = f"{'▲' if delta >= 0 else '▼'} {abs(delta):,}"
    delta_col = "#69F0AE" if delta >= 0 else "#FF5252"
    ax.text(
        0.012,
        0.96,
        delta_str,
        transform=ax.transAxes,
        color=delta_col,
        fontsize=11.5,
        fontweight="bold",
        va="top",
        fontfamily="DejaVu Sans",
    )

    # ── watermark ─────────────────────────────────────────
    ax.text(
        0.99,
        0.03,
        f"last {battle_count} ranked battles",
        transform=ax.transAxes,
        color=_TEXT_LO,
        fontsize=7.5,
        ha="right",
        va="bottom",
        fontfamily="DejaVu Sans",
    )

    # ── title ─────────────────────────────────────────────
    fig.text(
        0.065,
        0.965,
        f"{player_name}  •  #{tag}",
        color=_TEXT_HI,
        fontsize=14,
        fontweight="bold",
        va="top",
        fontfamily="DejaVu Sans",
    )
    fig.text(
        0.065,
        0.895,
        "Trophy Progress  —  last 25 battles",
        color=_TEXT_LO,
        fontsize=9,
        va="top",
        fontfamily="DejaVu Sans",
    )

    plt.tight_layout(rect=[0, 0, 1, 0.87])

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=_BG, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf
