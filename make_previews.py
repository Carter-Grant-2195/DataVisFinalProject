"""Writes the preview pages: static HTML files you open in a browser (no server needed).

How to run (from the repo folder):
    python make_previews.py                              # write all three pages and open them
    python make_previews.py --no-open                    # write them without opening a browser
    python make_previews.py -n 8                         # 8 slices per sample palette
    python make_previews.py --values 40 25 15 10 6 4     # unequal slices (location pages)
    python make_previews.py --extra 3                    # extra-colors page picks 3 more than it uses

Pages, written to the comparisons folder (all use the same sample palettes, see sample_palettes):
    color_preview.html                  each palette's swatches, an equal-slice pie, and palette stats
    color_location_preview.html         the same palettes placed around the pie: in the order picked,
                                        after step 1 (before step 2), and after step 2 at each
                                        harmony weight in PREVIEW_HARMONY_WEIGHTS
    color_location_extra_preview.html   same, but each palette picks extra colors and the most
                                        similar are dropped first (shown faded)
"""

import argparse
import html
import math
import os
import webbrowser

import color_choice as cc
import color_location as cl

REPO_FOLDER = os.path.dirname(os.path.abspath(__file__))
OUTPUT_FOLDER = os.path.join(REPO_FOLDER, "comparisons")  # where the preview pages are written

# Harmony weights shown on the location pages (weight 1 gave the same pies as 0 for these palettes;
# the web app compares color_location.COMPARE_HARMONY_WEIGHTS instead)
PREVIEW_HARMONY_WEIGHTS = (0, 5, 10)
DEFAULT_SLICES = 6
DEFAULT_EXTRA_COLORS = 2  # extra-colors page: picks n + 2 colors (8 for the default 6 slices)
# matplotlib's tab10 (= D3 category10, the "classic" Tableau colors). Tableau's current default
# is a different palette; compare_palettes.py benchmarks both.
TAB10 = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
              "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"]


# ---------------------------------------------------------------------------
# Sample palettes (shared by every page)
# ---------------------------------------------------------------------------
def sample_palettes(n):
    """Returns [(name, colors)]: tab10, five random seeds, and three seed-color weightings."""
    samples = [("tab10 / D3 (matplotlib default, reference)", TAB10[:n])]
    for s in range(5):
        samples.append((f"Default weights, random_seed={s}", cc.choose_colors(n, random_seed=s)))
    samples.append(("Seed #1f77b4, distance only",
                    cc.choose_colors(n, seed_colors=["#1f77b4"], preference_weight=0)))
    samples.append(("Seed #1f77b4, preference only",
                    cc.choose_colors(n, seed_colors=["#1f77b4"], distance_weight=0)))
    samples.append(("Seed #1f77b4, equal weights",
                    cc.choose_colors(n, seed_colors=["#1f77b4"],
                                     distance_weight=1, preference_weight=1)))
    return samples


def fmt_stats(stats):
    """Rounds palette_stats numbers to 2 decimals for display."""
    return {k: (round(v, 2) if v is not None else None) for k, v in stats.items()}


def pie_svg(colors, values=None, size=150, borders=False):
    """SVG pie, slice i = colors[i], clockwise from 12 o'clock (same layout as chart.py).

    borders=False (location pages) shows touching colors exactly as they'd look in a chart.
    """
    values = [1] * len(colors) if values is None else list(values)
    radius = size / 2 - 2
    center = size / 2
    total = sum(values)
    if len(colors) == 1:
        return (f'<svg width="{size}" height="{size}"><circle cx="{center}" cy="{center}" '
                f'r="{radius}" fill="{colors[0]}"/></svg>')
    stroke = ' stroke="#fff" stroke-width="1"' if borders else ""
    parts, start = [], -math.pi / 2
    for color, value in zip(colors, values):
        end = start + 2 * math.pi * value / total
        x0, y0 = center + radius * math.cos(start), center + radius * math.sin(start)
        x1, y1 = center + radius * math.cos(end), center + radius * math.sin(end)
        large = 1 if end - start > math.pi else 0
        parts.append(f'<path d="M{center},{center} L{x0:.2f},{y0:.2f} A{radius},{radius} 0 {large} 1 '
                     f'{x1:.2f},{y1:.2f} Z" fill="{color}"{stroke}/>')
        start = end
    return f'<svg width="{size}" height="{size}">{"".join(parts)}</svg>'


def swatches_html(colors, dropped=()):
    """Color chips with hex and name; dropped colors are faded and labeled."""
    return "".join(
        f'<div class="sw{" dropped" if c in dropped else ""}">'
        f'<div class="chip" style="background:{c}"></div><code>{c}</code>'
        f'<br>{cc.color_name(c)}{"<br><em>dropped</em>" if c in dropped else ""}</div>'
        for c in colors)


def stats_html(colors):
    stats = fmt_stats(cc.palette_stats(colors))
    return (f'<p class="stats">min &Delta;E: <b>{stats["min_delta_e"]}</b> &middot;\n'
            f'   mean &Delta;E: <b>{stats["mean_delta_e"]}</b> &middot;\n'
            f'   mean pair preference: <b>{stats["mean_pair_preference"]}</b></p>')


def write_page(path, title, intro, body, extra_css=""):
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>
<style>
 body {{ font-family: system-ui, sans-serif; margin: 24px; background: #fff; color: #222; }}
 section {{ border-bottom: 1px solid #ddd; padding: 12px 0; }}
 h2 {{ font-size: 16px; margin: 0 0 8px; }}
 .swatches {{ display: flex; gap: 8px; flex-wrap: wrap; }}
 .sw {{ text-align: center; font-size: 12px; }}
 .chip {{ width: 56px; height: 40px; border-radius: 4px; border: 1px solid #0002; }}
 .sw.dropped {{ opacity: .4; }}
 .stats {{ font-size: 13px; color: #555; }}
{extra_css}</style></head><body>
<h1>{title}</h1>
{intro}
{body}
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


# ---------------------------------------------------------------------------
# color_preview.html: the palettes themselves
# ---------------------------------------------------------------------------
def write_choice_preview(samples, path):
    sections = []
    for name, colors in samples:
        sections.append(f"""
        <section>
          <h2>{html.escape(name)}</h2>
          <div class="row">
            {pie_svg(colors, size=160, borders=True)}
            <div>
              <div class="swatches">{swatches_html(colors)}</div>
              {stats_html(colors)}
            </div>
          </div>
        </section>""")
    intro = """<p>Higher min &Delta;E (CIEDE2000) = easier to tell the most similar two slices apart
(about 10+ is clearly distinct). Pair preference is 0&ndash;1, higher = predicted more pleasing.</p>"""
    css = " .row { display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }\n"
    write_page(path, "Color choice preview", intro, "".join(sections), css)


# ---------------------------------------------------------------------------
# color_location_preview.html / color_location_extra_preview.html: where each color goes
# ---------------------------------------------------------------------------
def pie_card(title, colors, graph, values, note=""):
    """One pie with its title and the two numbers that matter for placement."""
    min_de = cl.min_adjacent_difference(colors, graph)
    harmony = cl.mean_adjacent_harmony(colors, graph)
    return f"""
      <div class="card">
        <h3>{html.escape(title)}</h3>
        {pie_svg(colors, values)}
        <p>min touching &Delta;E <b>{min_de:.1f}</b><br>mean harmony <b>{harmony:.3f}</b>{note}</p>
      </div>"""


def write_location_preview(samples, values, path, title, random_seed=0):
    """One section per sample palette: swatches, stats, then a row of pies for each stage.

    If a sample has more colors than there are slices, the most similar ones are dropped first
    (Algorithm 2) and shown faded in the swatches.
    """
    n_slices = len(values)
    sections = []
    for name, colors in samples:
        stages = cl.locate_colors_by_stage(colors, n_slices, values=values,
                                           harmony_weights=PREVIEW_HARMONY_WEIGHTS,
                                           random_seed=random_seed)
        graph = stages["graph"]
        dropped = [c for c in colors if c not in stages["candidates"]]
        best_harmony = max(cl.mean_adjacent_harmony(r["colors"], graph) for r in stages["optimized"])
        cards = [pie_card("Initial (order picked)", colors[:n_slices], graph, values),
                 pie_card("Step 1 (before step 2)", stages["step1"], graph, values,
                          f'<br><span class="muted">{stages["step1_seconds"]:.2f} s</span>')]
        for result in stages["optimized"]:
            harmony = cl.mean_adjacent_harmony(result["colors"], graph)
            star = " &#9733;" if harmony >= best_harmony - 1e-9 else ""
            cards.append(pie_card(f"Step 2, harmony weight {result['harmony_weight']:g}",
                                  result["colors"], graph, values,
                                  f'<br><span class="muted">{result["seconds"]:.2f} s</span>{star}'))
        sections.append(f"""
        <section>
          <h2>{html.escape(name)}</h2>
          <div class="swatches">{swatches_html(colors, dropped)}</div>
          {stats_html(colors)}
          <div class="pies">{''.join(cards)}</div>
        </section>""")

    total = sum(values)
    shares = ", ".join(f"{100 * v / total:.0f}%" for v in values)
    n_colors = len(samples[0][1])
    if n_colors > n_slices:
        palette_note = (f"Each palette has {n_colors} colors for {n_slices} slices: the "
                        f"{n_colors - n_slices} most similar are dropped first (shown faded), "
                        f"and the initial pie uses the first {n_slices} in the order picked.")
    else:
        palette_note = "Each palette has exactly one color per slice."
    intro = f"""<p>Same sample palettes as color_preview.html, placed around a {n_slices}-slice pie
(slices: {shares}, clockwise from 12 o'clock, no borders between slices). {palette_note}
For each palette: the order the colors were picked, step 1 (graph matching, before the genetic
algorithm), and step 2 (genetic algorithm) at each harmony weight.</p>
<p>Min touching &Delta;E = the two most similar <em>touching</em> slices (paper's CIEDE2000 weights;
higher = easier to tell apart). Step 1 maximizes it, and step 2 never lowers it.
Mean harmony = Ou &amp; Luo score averaged over touching slices (higher = more harmonious).
&#9733; marks the step-2 pie(s) with the highest mean harmony.</p>"""
    css = """ section { padding: 14px 0; }
 h3 { font-size: 12px; margin: 0 0 6px; font-weight: 600; min-height: 30px; }
 .pies { display: flex; gap: 12px; flex-wrap: wrap; }
 .card { border: 1px solid #e3e3e3; border-radius: 8px; padding: 10px; width: 172px; text-align: center; }
 .card p { font-size: 12px; margin: 6px 0 0; color: #444; }
 .muted { color: #888; }
"""
    write_page(path, title, intro, "".join(sections), css)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", type=int, default=DEFAULT_SLICES,
                        help=f"slices per sample palette (default {DEFAULT_SLICES})")
    parser.add_argument("--values", type=float, nargs="*",
                        help="slice sizes for the location pages (default: n equal slices)")
    parser.add_argument("--extra", type=int, default=DEFAULT_EXTRA_COLORS,
                        help=f"extra colors picked for the extra-colors page (default {DEFAULT_EXTRA_COLORS})")
    parser.add_argument("--no-open", action="store_true", help="don't open the pages in a browser")
    args = parser.parse_args()

    values = args.values or [1] * args.n
    n_slices = len(values)
    pages = [
        ("color_preview.html",
         lambda path: write_choice_preview(sample_palettes(n_slices), path)),
        ("color_location_preview.html",
         lambda path: write_location_preview(sample_palettes(n_slices), values, path,
                                              "Color location preview")),
        ("color_location_extra_preview.html",
         lambda path: write_location_preview(
             sample_palettes(n_slices + args.extra), values, path,
             f"Color location preview: {n_slices + args.extra} colors picked, {n_slices} used")),
    ]
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    for filename, write in pages:
        path = os.path.join(OUTPUT_FOLDER, filename)
        write(path)
        print(f"Written: {path}")
        if not args.no_open:
            webbrowser.open("file:///" + path.replace(os.sep, "/"))


if __name__ == "__main__":
    main()
