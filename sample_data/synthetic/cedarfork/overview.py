import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from . import styles as S
from . import terrain as T

INK = "#1f1f1f"


def _c(rgb, a=1.0):
    return (rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, a)


def draw(path, layers, hillshade, depth100_ft):
    fig, ax = plt.subplots(figsize=(16, 13.5), facecolor="white")
    ext = (T.X0, T.X0 + T.LX, T.Y0, T.Y0 + T.LY)
    ax.imshow(hillshade, cmap="gray", extent=ext, vmin=60, vmax=255, alpha=0.55, zorder=0)
    depth = np.ma.masked_invalid(depth100_ft)
    colors = [_c(c) for _, _, c in S.DEPTH_BREAKS]
    bounds = [0] + [b for b, _, _ in S.DEPTH_BREAKS]
    cmap = matplotlib.colors.ListedColormap(colors)
    norm = matplotlib.colors.BoundaryNorm(bounds, cmap.N)
    ax.imshow(depth, cmap=cmap, norm=norm, extent=ext, alpha=0.85, zorder=1, interpolation="nearest")
    layers["parks"].plot(ax=ax, color=_c((161, 217, 155), 0.55), linewidth=0, zorder=2)
    spec = S.specs()
    for cls in spec["roads"]["classes"][::-1]:
        sub = layers["roads"][layers["roads"]["ROAD_CLASS"] == cls[0]]
        sub.plot(ax=ax, color=_c(cls[2]), linewidth=cls[3] * 1.6, zorder=3)
    for v, _, c in S.DAMCAT:
        sub = layers["building_footprints"][layers["building_footprints"]["st_damcat"] == v]
        sub.plot(ax=ax, color=_c(c), linewidth=0, zorder=4)
    for cls in spec["streams"]["classes"]:
        sub = layers["streams"][layers["streams"]["FCODE"] == cls[0]]
        sub.plot(ax=ax, color=_c(cls[2]), linewidth=cls[3] * 1.8, zorder=5)
    layers["city_limits"].boundary.plot(ax=ax, color="#6e6e6e", linewidth=1.0, linestyle=(0, (5, 3)), zorder=6)
    layers["study_area"].boundary.plot(ax=ax, color=INK, linewidth=1.8, zorder=7)
    marks = [
        ("hospitals", "P", (215, 25, 28), 150),
        ("schools", "s", (1, 102, 94), 55),
        ("fire_stations", "^", (230, 85, 13), 60),
        ("police_stations", "D", (37, 52, 148), 45),
    ]
    for name, m, c, size in marks:
        g = layers[name]
        ax.scatter(
            g.geometry.x, g.geometry.y, marker=m, s=size, color=_c(c), edgecolor="white", linewidth=0.8, zorder=9
        )
    for _, h in layers["hospitals"].iterrows():
        x, y = h.geometry.x, h.geometry.y
        inside = ext[0] < x < ext[1] and ext[2] < y < ext[3]
        if inside:
            ax.annotate(
                h["NAME"],
                (x, y),
                xytext=(8, 6),
                textcoords="offset points",
                fontsize=8.5,
                color=INK,
                zorder=10,
                bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.85},
            )
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_color("#bdbdbd")
    x0, y0 = ext[0] + 500, ext[2] + 450
    ax.plot([x0, x0 + 1609.344], [y0, y0], color=INK, linewidth=3, solid_capstyle="butt", zorder=10)
    ax.text(x0 + 804, y0 + 120, "1 mile", ha="center", fontsize=9, color=INK, zorder=10)
    ax.annotate(
        "N",
        xy=(ext[1] - 500, ext[3] - 450),
        xytext=(ext[1] - 500, ext[3] - 1050),
        ha="center",
        fontsize=12,
        fontweight="bold",
        arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.5},
    )
    handles = [Patch(facecolor=_c(c), edgecolor="none", label=f"100-yr depth {lbl}") for _, lbl, c in S.DEPTH_BREAKS]
    handles += [Patch(facecolor=_c(c), edgecolor="none", label=lbl) for _, lbl, c in S.DAMCAT]
    handles += [Line2D([], [], color=_c(c[2]), linewidth=c[3] * 1.6, label=c[1]) for c in spec["roads"]["classes"]]
    handles += [
        Line2D(
            [],
            [],
            marker=m,
            linestyle="",
            markersize=8,
            markerfacecolor=_c(c),
            markeredgecolor="white",
            label=name.replace("_", " ").capitalize(),
        )
        for name, m, c, _ in marks
    ]
    handles += [
        Line2D([], [], color=INK, linewidth=1.8, label="Cedar Fork Creek watershed"),
        Line2D([], [], color="#6e6e6e", linewidth=1.0, linestyle=(0, (5, 3)), label="City limits"),
    ]
    ax.set_xlabel("")
    ax.set_ylabel("")
    ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(1.01, 1.0),
        fontsize=8.5,
        frameon=True,
        framealpha=0.92,
        ncol=1,
        title="Cedar Fork Creek, Lacy County, TX (synthetic)",
        title_fontsize=10,
    )
    fig.savefig(path, dpi=110, bbox_inches="tight", facecolor="white")
    plt.close(fig)
