import os
import sys

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
FLOOD = "#b7d3f6"
ROADS = "#dcdbd6"
OUTLINE = "#52514e"
LOSS_RAMP = ["#ee9a66", "#e2733a", "#c4511e", "#8a320f"]
LOSS_BINS = [0, 50_000, 250_000, 1_000_000, np.inf]
LOSS_LABELS = ["under $50k", "$50k – $250k", "$250k – $1M", "over $1M"]
CRITICAL = "#d03b3b"


def money(x):
    return f"${x / 1e9:,.1f}B" if x >= 1e9 else f"${x / 1e6:,.1f}M" if x >= 1e6 else f"${x:,.0f}"


def base(ax, area, roads, flood, bounds):
    ax.set_facecolor(SURFACE)
    if roads is not None:
        roads.plot(ax=ax, color=ROADS, linewidth=0.4, zorder=1)
    flood.plot(ax=ax, color=FLOOD, linewidth=0, zorder=2)
    area.boundary.plot(ax=ax, color=OUTLINE, linewidth=1.2, zorder=5)
    x0, y0, x1, y1 = bounds
    pad = 0.04 * max(x1 - x0, y1 - y0)
    ax.set_xlim(x0 - pad, x1 + pad)
    ax.set_ylim(y0 - pad, y1 + pad)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    for s in ax.spines.values():
        s.set_visible(False)


def main(gpkg, event, title, out_png):
    plt.switch_backend("Agg")
    tables = os.path.splitext(gpkg)[0] + "_tables"
    summary = pd.read_csv(os.path.join(tables, "summary_by_event.csv")).set_index("event")
    eal_path = os.path.join(tables, "expected_annual_loss.csv")
    eal = pd.read_csv(eal_path).set_index("damage_category") if os.path.exists(eal_path) else None
    row = summary.loc[event]

    area = gpd.read_file(gpkg, layer="study_area")
    crs = area.crs
    bounds = area.total_bounds
    flood = gpd.read_file(gpkg, layer="flood_extents")
    flood = flood[flood["EVENT"] == event]
    try:
        roads = gpd.read_file(gpkg, layer="roads")
    except Exception:
        roads = None
    b = gpd.read_file(gpkg, layer="buildings").to_crs(crs)
    try:
        hosp = gpd.read_file(gpkg, layer="facilities_hospitals").to_crs(crs)
    except Exception:
        hosp = None

    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK, "text.parse_math": False})
    fig = plt.figure(figsize=(16, 9), facecolor=SURFACE)
    axes = [fig.add_axes([0.17, 0.02, 0.31, 0.70]), fig.add_axes([0.67, 0.02, 0.31, 0.70])]

    fig.text(0.02, 0.945, title, fontsize=22, fontweight="bold", color=INK, va="top")
    stats = []
    if "total_loss" in summary and pd.notna(row.get("total_loss")):
        stats.append((money(row["total_loss"]), f"{event} flood loss"))
    if eal is not None:
        stats.append((money(eal.loc["Total", "expected_annual_loss"]) + "/yr", "expected annual loss"))
    stats.append((f"{int(row['buildings_exposed']):,}", f"buildings in the {event} floodplain"))
    if "buildings_cut_off_from_hospital" in summary:
        cut = f"{int(row['buildings_cut_off_from_hospital']):,}"
        ppl = row.get("people_cut_off_from_hospital")
        stats.append(
            (cut, "buildings cut off from hospitals" + (f"\nabout {ppl:,.0f} people" if pd.notna(ppl) else ""))
        )
    for k, (big, small) in enumerate(stats):
        x = 0.02 + k * 0.245
        fig.text(x, 0.875, big, fontsize=26, fontweight="bold", color=INK, va="top")
        fig.text(x, 0.815, small, fontsize=11.5, color=INK_2, va="top", linespacing=1.4)

    ax = axes[0]
    base(ax, area, roads, flood, bounds)
    col = f"FB_LOSS_{event}"
    handles = [Patch(facecolor=FLOOD, edgecolor="none", label=f"{event} flooded area")]
    if col in b and b[col].fillna(0).gt(0).any():
        hit = b[b[col].fillna(0) > 0].copy()
        hit["cls"] = pd.cut(hit[col], LOSS_BINS, labels=False, right=False)
        for k, color in enumerate(LOSS_RAMP):
            sub = hit[hit["cls"] == k]
            if len(sub):
                sub.plot(ax=ax, color=color, markersize=7 + 5 * k, edgecolor=SURFACE, linewidth=0.3, zorder=6 + k)
            handles.append(
                Line2D(
                    [],
                    [],
                    marker="o",
                    linestyle="",
                    markersize=6 + k,
                    markerfacecolor=color,
                    markeredgecolor=SURFACE,
                    label=f"{LOSS_LABELS[k]}  ({(hit['cls'] == k).sum():,})",
                )
            )
        ax.set_title(f"Dollar loss by building, {event} flood", fontsize=14, color=INK, loc="left", pad=8, x=-0.3)
    else:
        ax.set_title(f"{event} flood (no depth: no dollar loss)", fontsize=14, color=INK, loc="left", pad=8, x=-0.3)
    ax.legend(
        handles=handles,
        loc="upper right",
        bbox_to_anchor=(0.0, 1.0),
        frameon=False,
        fontsize=10,
        title="Loss per building",
        title_fontsize=10,
        alignment="left",
    )

    ax = axes[1]
    base(ax, area, roads, flood, bounds)
    handles = [Patch(facecolor=FLOOD, edgecolor="none", label=f"{event} flooded area")]
    ccol = f"FB_HCUT_{event}"
    if ccol in b:
        cutb = b[b[ccol] == 1]
        if len(cutb):
            cutb.plot(ax=ax, color=CRITICAL, markersize=5, linewidth=0, zorder=6)
        handles.append(
            Line2D(
                [],
                [],
                marker="o",
                linestyle="",
                markersize=6,
                markerfacecolor=CRITICAL,
                markeredgecolor=CRITICAL,
                label=f"no dry route to\na hospital ({len(cutb):,})",
            )
        )
    if hosp is not None and len(hosp):
        hosp.plot(ax=ax, marker="P", color=INK, markersize=110, edgecolor=SURFACE, linewidth=0.8, zorder=9)
        x0, x1 = ax.get_xlim()
        y0, y1 = ax.get_ylim()
        near = 0.04 * (y1 - y0)
        placed = []
        for _, h in hosp.assign(_y=hosp.geometry.y).sort_values("_y", ascending=False).iterrows():
            hx, hy = h.geometry.x, h.geometry.y
            if not (x0 <= hx <= x1 and y0 <= hy <= y1):
                continue
            name = str(h.get("FB_NAME") or h.get("NAME") or "")
            name = name.title() if name.isupper() else name
            stack = sum(1 for px, py in placed if abs(px - hx) < 2.5 * near and abs(py - hy) < near)
            placed.append((hx, hy))
            right_side = hx > x0 + 0.55 * (x1 - x0)
            dx = -(9 + 6 * stack) if right_side else 9 + 6 * stack
            ax.annotate(
                name,
                (hx, hy),
                xytext=(dx, 6 - 14 * stack),
                textcoords="offset points",
                fontsize=8.5,
                color=INK,
                zorder=10,
                va="center",
                ha="right" if right_side else "left",
                arrowprops={"arrowstyle": "-", "color": INK_2, "linewidth": 0.6, "shrinkA": 0, "shrinkB": 4}
                if stack
                else None,
                bbox={"boxstyle": "round,pad=0.15", "facecolor": SURFACE, "edgecolor": "none", "alpha": 0.85},
            )
        handles.append(
            Line2D(
                [],
                [],
                marker="P",
                linestyle="",
                markersize=10,
                markerfacecolor=INK,
                markeredgecolor=SURFACE,
                label="hospital",
            )
        )
    ax.set_title(f"Hospital access, {event} flood", fontsize=14, color=INK, loc="left", pad=8, x=-0.3)
    ax.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.0, 1.0), frameon=False, fontsize=10)

    for a in axes:
        a.set_xlabel("")
        a.set_ylabel("")
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    print("Wrote", out_png)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("usage: python demo/make_figures.py RESULTS.gpkg EVENT TITLE OUT.png")
    main(*sys.argv[1:])
