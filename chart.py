"""Draws pie charts with matplotlib for the colors from color_choice.py and color_location.py.

Main functions (app.py uses draw_pie through pie_png_base64):
    draw_pie(ax, colors, values)          -> draws one pie on a matplotlib axis
    compare_pies(values, named_palettes)  -> figure with one pie per palette, side by side
    save_or_show(fig, path)               -> writes the figure to a file, or opens a window
    pie_png_base64(colors, values)        -> one pie as a base64 PNG (used by app.py)

Slices are drawn clockwise from 12 o'clock in list order, so colors[i] is slice i and the
last slice touches the first -- the same ring that color_location.pie_dual_graph assumes.

How to run (picks colors, places them, and draws color_choice order / step 1 / step 2):
    python chart.py 8 --random-seed 1                              # opens a window
    python chart.py 8 --random-seed 1 --out pies.png               # saves instead
    python chart.py 6 --values 40 25 15 10 6 4 --random-seed 1     # unequal slices
    python chart.py 8 --random-seed 1 --grayscale                  # adds a grayscale row
    python chart.py 8 --random-seed 1 --harmony-weight 5           # step 2 cares more about harmony
"""

import argparse
import base64
import io

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.figure import Figure

import color_choice as cc
import color_location as cl


def to_grayscale(hex_color):
    """Returns the gray with the same lightness as hex_color (simulates a black-and-white print)."""
    lightness = cc.hex_to_lab(hex_color)[0]
    return cc.lab_to_hex([lightness, 0, 0])


def draw_pie(ax, colors, values=None, labels=None, title=None, show_stats=True,
             slice_borders=False, grayscale=False):
    """Draws a pie chart on ax with colors[i] for slice i.

    values:        slice sizes (defaults to equal slices)
    labels:        text next to each slice (defaults to none)
    show_stats:    add the smallest delta E and mean harmony between touching slices under the title
    slice_borders: white lines between slices. Off by default, because borders hide
                   exactly the problem color_location is trying to fix.
    grayscale:     draw in gray (the stats shown are still for the real colors)
    """
    values = np.ones(len(colors)) if values is None else np.asarray(values, dtype=float)
    if len(values) != len(colors):
        raise ValueError(f"Got {len(values)} values but {len(colors)} colors")

    face_colors = [to_grayscale(color) for color in colors] if grayscale else list(colors)
    border = {"edgecolor": "white", "linewidth": 1} if slice_borders else {"linewidth": 0}
    ax.pie(values, colors=face_colors, labels=labels, startangle=90, counterclock=False,
           wedgeprops=border)
    ax.set_aspect("equal")

    title_lines = [title] if title else []
    graph = cl.pie_dual_graph(len(colors))
    if show_stats and graph.number_of_edges() > 0:
        title_lines.append(f"min touching ΔE = {cl.min_adjacent_difference(colors, graph):.1f}"
                           f"  |  harmony = {cl.mean_adjacent_harmony(colors, graph):.2f}")
    if title_lines:
        ax.set_title("\n".join(title_lines), fontsize=10)
    return ax


def compare_pies(values, named_palettes, labels=None, grayscale=False, slice_borders=False):
    """Returns a figure with one pie per palette, side by side.

    named_palettes: list of (title, colors) pairs, e.g.
                    [("color_choice order", chosen), ("step 1", step1), ("step 2", step2)]
    grayscale:      add a second row showing every pie in gray
    """
    rows = [False, True] if grayscale else [False]
    columns = len(named_palettes)
    fig, axes = plt.subplots(len(rows), columns, figsize=(4.5 * columns, 4.8 * len(rows)),
                             squeeze=False)

    for row, gray in enumerate(rows):
        for column, (title, colors) in enumerate(named_palettes):
            draw_pie(axes[row][column], colors, values, labels,
                     title=title + (" (grayscale)" if gray else ""),
                     grayscale=gray, slice_borders=slice_borders)

    fig.tight_layout()
    return fig


def pie_png_base64(colors, values=None, grayscale=False, size_inches=3.0):
    """Returns one pie (no title) as a base64 PNG string, for embedding in a web page.

    Uses a standalone Figure instead of pyplot so it is safe to call from Flask's threads.
    """
    fig = Figure(figsize=(size_inches, size_inches))
    draw_pie(fig.add_subplot(), colors, values, show_stats=False, grayscale=grayscale)
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110, bbox_inches="tight", transparent=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def save_or_show(fig, path=None):
    """Saves the figure to path (png, pdf, svg, ...) or opens it in a window if path is None."""
    if path:
        fig.savefig(path, dpi=150, bbox_inches="tight")
        print(f"Chart written to {path}")
    else:
        plt.show()


def main():
    """Command line entry point: picks colors, places them, and draws each stage side by side."""
    parser = argparse.ArgumentParser(description="Draw pie charts for each color placement stage.")
    parser.add_argument("n_slices", type=int, help="number of pie slices")
    parser.add_argument("--values", type=float, nargs="*", help="slice sizes (default: equal)")
    parser.add_argument("--extra-colors", type=int, default=0,
                        help="pick this many extra colors so Algorithm 2 has something to drop")
    parser.add_argument("--seed-colors", nargs="*", help='starting hex colors, e.g. "#1f77b4"')
    parser.add_argument("--harmony-weight", type=float, default=cl.HARMONY_WEIGHT)
    parser.add_argument("--random-seed", type=int)
    parser.add_argument("--grayscale", action="store_true", help="add a grayscale row")
    parser.add_argument("--out", help="save to this file instead of opening a window")
    args = parser.parse_args()

    chosen = cc.choose_colors(args.n_slices + args.extra_colors, seed_colors=args.seed_colors,
                              random_seed=args.random_seed)
    stages = cl.locate_colors_by_stage(chosen, args.n_slices, values=args.values,
                                       harmony_weights=[args.harmony_weight],
                                       random_seed=args.random_seed)
    palettes = [("color_choice order", chosen[:args.n_slices]),
                ("step 1: graph matching", stages["step1"]),
                ("step 2: genetic algorithm", stages["optimized"][0]["colors"])]
    fig = compare_pies(args.values, palettes, grayscale=args.grayscale)
    save_or_show(fig, args.out)


if __name__ == "__main__":
    main()
