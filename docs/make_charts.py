"""Render docs/recall.png from the README numbers.

    uv run --with matplotlib docs/make_charts.py docs/recall.png
"""

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

SURF, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
FULL, BASE = "#257de0", "#b3b3b3"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "text.color": INK,
        "axes.labelcolor": INK2,
        "xtick.color": INK2,
        "ytick.color": INK,
    }
)

fig, (a, b) = plt.subplots(
    1, 2, figsize=(12, 4.4), dpi=160, facecolor=SURF, gridspec_kw={"wspace": 0.55}
)


def style(ax, title):
    ax.set_facecolor(SURF)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.set_xlim(0, 1)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel("recall@10")
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold", color=INK, pad=12)


# Panel A: each stage added on the golden set (61 answerable questions)
stages = ["Dense baseline", "+ scope filters", "+ BM25 hybrid (RRF)", "+ cross-encoder rerank"]
vals = [0.549, 0.713, 0.705, 0.746]
y = range(len(stages))[::-1]
a.barh(list(y), vals, height=0.55, color=[BASE, FULL, FULL, FULL], edgecolor=SURF, linewidth=2)
for yi, v in zip(y, vals, strict=False):
    a.text(v + 0.015, yi, f"{v:.3f}", va="center", color=INK, fontsize=10)
a.set_yticks(list(y), stages)
style(a, "Golden set: what each stage adds")

# Panel B: baseline vs full pipeline by question set
sets = ["Golden (dev, n=61)", "Held-out 1 (dev, n=30)", "Held-out 2 (held-out, n=29)"]
base = [0.549, 0.717, 0.862]
full = [0.746, 0.817, 0.897]
deltas = ["+0.197", "+0.100", "+0.034"]  # from unrounded per-question scores (README)
yy = [2, 1, 0]
h = 0.34
b.barh(
    [v + h / 2 + 0.01 for v in yy],
    base,
    height=h,
    color=BASE,
    edgecolor=SURF,
    linewidth=2,
    label="Dense baseline",
)
b.barh(
    [v - h / 2 - 0.01 for v in yy],
    full,
    height=h,
    color=FULL,
    edgecolor=SURF,
    linewidth=2,
    label="Full pipeline",
)
for yi, v0, v1, d in zip(yy, base, full, deltas, strict=False):
    b.text(v0 + 0.015, yi + h / 2 + 0.01, f"{v0:.3f}", va="center", fontsize=10)
    b.text(v1 + 0.015, yi - h / 2 - 0.01, f"{v1:.3f}  ({d})", va="center", fontsize=10)
b.set_yticks(yy, sets)
style(b, "Gain shrinks on held-out questions")
b.legend(loc="lower center", bbox_to_anchor=(0.45, -0.27), ncol=2, frameon=False, fontsize=10)

fig.savefig(sys.argv[1], bbox_inches="tight", facecolor=SURF)
