"""Benchmark: our method vs. popular default palettes and other palette generators.

How to run (from the repo folder):
    python compare_palettes.py                 # full run (a few minutes; Ctrl+C keeps what's done)
    python compare_palettes.py --quick         # small run to check everything works
    python compare_palettes.py --trials 50 --slices 4 6 8 --no-open
    python compare_palettes.py --from-csv      # rebuild the report from the last run's CSV (no rerun)

Writes (in the comparisons folder):
    compare_report.html   plain-language findings, charts and tables (open in a browser, no server needed)
    compare_results.csv   one row per (chart, palette, placement) with every metric, for your own analysis

Design (every number is reproducible from the seeds):
    Palettes:
        fixed defaults  Tableau 10 (current), tab10 / D3 category10 (matplotlib's default),
                        ColorBrewer Set2, Dark2, Set3, Paired, Plotly, ggplot2 hue
        generated       Our color choice (color_choice.py, adapted from Colorgorical; default weights)
                        Random baseline (random colors from the same candidates our color choice uses)
    Placement, applied to every palette:
        original order  slice i gets color i, as plotting libraries do
        our placement   color_location's step 1 + step 2 "best balance" (the web app's default)
    Our method = our color choice + our placement.
    Charts: for each slice count in --slices, --trials charts with equal slices and --trials with random
    slices (uniform over all possible splits, i.e. Dirichlet(1, ..., 1)). Every palette is scored on
    the SAME charts (a paired design), so differences are not luck of the draw.

Metrics (touching = slices that share an edge; the pie is a ring):
    min touching dE (paper)   how different the two most similar touching slices look: CIEDE2000 with
                              the paper's weights (kL 0.65, kC 1, kH 4). Step 1 maximizes it.
    min touching dE (std)     the same with standard weights (1, 1, 1), so results don't rest on our weighting
    mean harmony              Ou & Luo (2006) harmony averaged over touching slices
    size-weighted contrast    sum of dE (paper) x smaller slice share over touching slices: the contrast
                              term step 2 optimizes (big slices that touch count more)
    palette min dE (std)      the most similar pair of colors anywhere in the palette. Placement can't
                              change it, so it separates what comes from choosing vs. placing colors.
"""

import argparse
import csv
import html
import math
import os
import time
import webbrowser
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np

import color_choice as cc
import color_location as cl
from make_previews import pie_svg

REPO_FOLDER = os.path.dirname(os.path.abspath(__file__))
OUTPUT_FOLDER = os.path.join(REPO_FOLDER, "comparisons")  # where the report and CSV are written
REPORT_FILE = "compare_report.html"
CSV_FILE = "compare_results.csv"

# 3 slices is left out: every slice touches every other, so placement can't change anything.
DEFAULT_SLICES = (4, 5, 6, 7, 8)  # the shortest fixed palettes (Set2, Dark2) have 8 colors
DEFAULT_TRIALS = 10
SIZE_KINDS = ("equal", "random")
STANDARD_WEIGHTS = {"kL": 1.0, "kC": 1.0, "kH": 1.0}
BOOTSTRAP_SAMPLES = 2000
TIE_TOLERANCE = 1e-6

# ---------------------------------------------------------------------------
# Palette sources
# ---------------------------------------------------------------------------
# Fixed palettes, in each package's own order (the order a chart uses them in).
FIXED_PALETTES = {
    "Tableau 10": ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
                   "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"],
    "tab10 / D3 (matplotlib)": ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
                                "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"],
    "ColorBrewer Set2": ["#66c2a5", "#fc8d62", "#8da0cb", "#e78ac3",
                         "#a6d854", "#ffd92f", "#e5c494", "#b3b3b3"],
    "ColorBrewer Dark2": ["#1b9e77", "#d95f02", "#7570b3", "#e7298a",
                          "#66a61e", "#e6ab02", "#a6761d", "#666666"],
    "ColorBrewer Set3": ["#8dd3c7", "#ffffb3", "#bebada", "#fb8072", "#80b1d3", "#fdb462",
                         "#b3de69", "#fccde5", "#d9d9d9", "#bc80bd", "#ccebc5", "#ffed6f"],
    "ColorBrewer Paired": ["#a6cee3", "#1f78b4", "#b2df8a", "#33a02c", "#fb9a99", "#e31a1c",
                           "#fdbf6f", "#ff7f00", "#cab2d6", "#6a3d9a", "#ffff99", "#b15928"],
    "Plotly": ["#636efa", "#ef553b", "#00cc96", "#ab63fa", "#ffa15a",
               "#19d3f3", "#ff6692", "#b6e880", "#ff97ff", "#fecb52"],
}
GGPLOT2 = "ggplot2 hue"
OUR_COLORS = "Our color choice"
RANDOM = "Random baseline"
SOURCES = list(FIXED_PALETTES) + [GGPLOT2, OUR_COLORS, RANDOM]

ORIGINAL_ORDER = "original order"
OUR_PLACEMENT = "our placement"
PLACEMENTS = (ORIGINAL_ORDER, OUR_PLACEMENT)
OUR_METHOD = (OUR_COLORS, OUR_PLACEMENT)

# D65 white point in CIELUV (u', v'), used by ggplot2_hue
_UN, _VN = 0.1978398, 0.4683363


def _linear_to_hex(linear_rgb):
    linear_rgb = np.clip(linear_rgb, 0, 1)
    rgb = np.where(linear_rgb <= 0.0031308, 12.92 * linear_rgb,
                   1.055 * linear_rgb ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in rgb)


def ggplot2_hue(n):
    """ggplot2's default discrete palette (scales::hue_pal): n hues evenly spaced from 15 degrees,
    chroma 100, luminance 65 in polar CIELUV, the same as R's hcl()."""
    hues = np.linspace(15, 375, n + 1)[:n]
    L, chroma = 65.0, 100.0
    Y = ((L + 16) / 116) ** 3
    colors = []
    for hue in hues:
        u, v = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        u_prime, v_prime = u / (13 * L) + _UN, v / (13 * L) + _VN
        X = Y * 9 * u_prime / (4 * v_prime)
        Z = Y * (12 - 3 * u_prime - 20 * v_prime) / (4 * v_prime)
        colors.append(_linear_to_hex(cc.XYZ_TO_RGB @ np.array([X, Y, Z])))
    return colors


_CANDIDATES = None


def random_palette(n, rng):
    """n distinct random colors from the candidates our color choice picks from (same lightness range)."""
    global _CANDIDATES
    if _CANDIDATES is None:
        _CANDIDATES = cc.build_candidate_space()
    picks = rng.choice(len(_CANDIDATES), size=n, replace=False)
    return [cc.lab_to_hex(_CANDIDATES[i]) for i in picks]


def palette_for(source, n, seed):
    """The first n colors a chart would use from this source (None if it has fewer than n)."""
    if source in FIXED_PALETTES:
        colors = FIXED_PALETTES[source]
        return colors[:n] if len(colors) >= n else None
    if source == GGPLOT2:
        return ggplot2_hue(n)
    if source == OUR_COLORS:
        return cc.choose_colors(n, random_seed=seed)
    if source == RANDOM:
        return random_palette(n, np.random.default_rng(seed))
    raise ValueError(source)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
METRICS = [  # (key, label, one-line explanation shown in the report)
    ("min_de_paper", "Contrast between neighbors (min touching ΔE)",
     "How different the two most similar touching slices look. Higher = easier to tell apart."),
    ("min_de_std", "Contrast between neighbors, standard ΔE formula",
     "The same, measured with the standard CIEDE2000 weights instead of the paper's."),
    ("mean_harmony", "Harmony",
     "How pleasant touching colors look together (Ou & Luo model). Higher = more pleasant."),
    ("contrast_term", "Size-weighted contrast",
     "Contrast between touching slices, weighted by the smaller slice's size: big neighbors count more."),
    ("palette_min_de", "Palette min ΔE (any pair, standard)",
     "The most similar pair of colors anywhere in the palette. Placement cannot change this."),
]
METRIC_KEYS = [key for key, _, _ in METRICS]
METRIC_LABELS = {key: label for key, label, _ in METRICS}
METRIC_HELP = {key: help_text for key, _, help_text in METRICS}


def measure(colors, graph, shares):
    contrast, _ = cl.score_parts(colors, graph, shares)
    diffs = cl.difference_matrix(colors, **STANDARD_WEIGHTS)
    return {
        "min_de_paper": cl.min_adjacent_difference(colors, graph),
        "min_de_std": cl.min_adjacent_difference(colors, graph, **STANDARD_WEIGHTS),
        "mean_harmony": cl.mean_adjacent_harmony(colors, graph),
        "contrast_term": contrast,
        "palette_min_de": float(diffs[np.triu_indices(len(colors), 1)].min()),
    }


# ---------------------------------------------------------------------------
# Running the trials
# ---------------------------------------------------------------------------
def trial_seed(base_seed, n, size_kind, trial):
    return base_seed * 1_000_000 + n * 10_000 + SIZE_KINDS.index(size_kind) * 1_000 + trial


def slice_shares(n, size_kind, seed):
    if size_kind == "equal":
        return [1 / n] * n
    return list(np.random.default_rng(seed).dirichlet(np.ones(n)))


def run_trial(job):
    """Scores every source x placement on one chart. Returns a list of CSV rows."""
    n, size_kind, trial, seed = job
    shares = slice_shares(n, size_kind, seed)
    graph = cl.pie_dual_graph(n)
    rows = []
    for source in SOURCES:
        colors = palette_for(source, n, seed)
        if colors is None:
            continue
        clock = time.perf_counter()
        stages = cl.locate_colors_by_stage(colors, n, values=shares, harmony_weights=(),
                                           balanced=True, random_seed=seed)
        placed = stages["balanced"]["colors"]
        seconds = time.perf_counter() - clock
        for placement, ordered, secs in ((ORIGINAL_ORDER, colors, 0.0), (OUR_PLACEMENT, placed, seconds)):
            row = {"n_slices": n, "sizes": size_kind, "trial": trial, "seed": seed,
                   "shares": " ".join(f"{s:.4f}" for s in shares),
                   "source": source, "placement": placement, "colors": " ".join(ordered),
                   "placement_seconds": round(secs, 3)}
            row.update(measure(ordered, graph, shares))
            rows.append(row)
    return rows


def default_workers():
    """All cores but two, so the computer stays usable while the benchmark runs."""
    return max(1, (os.cpu_count() or 2) - 2)


def run_all(slice_counts, trials, size_kinds, base_seed, workers):
    """Scores every chart in parallel. Prints each chart as it finishes (in whatever order they
    finish). Ctrl+C stops early and returns the charts finished so far."""
    jobs = [(n, kind, t, trial_seed(base_seed, n, kind, t))
            for n in slice_counts for kind in size_kinds for t in range(trials)]
    rows = []
    clock = time.perf_counter()
    pool = ProcessPoolExecutor(max_workers=workers or default_workers())
    try:
        futures = [pool.submit(run_trial, job) for job in jobs]
        for done, future in enumerate(as_completed(futures), start=1):
            rows.extend(future.result())
            elapsed = time.perf_counter() - clock
            left = elapsed / done * (len(jobs) - done)
            print(f"\r  {done}/{len(jobs)} charts, {elapsed:.0f} s so far, about {left:.0f} s left   ",
                  end="", flush=True)
        print()
    except KeyboardInterrupt:
        finished = len({(r["n_slices"], r["sizes"], r["trial"]) for r in rows})
        print(f"\nStopped early: writing the report from the {finished} charts finished.")
        for future in futures:
            future.cancel()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return rows


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
def mean_ci(values, rng):
    """Mean and 95% bootstrap percentile interval."""
    values = np.asarray(values, dtype=float)
    if len(values) == 1:
        return values[0], values[0], values[0]
    means = values[rng.integers(0, len(values), (BOOTSTRAP_SAMPLES, len(values)))].mean(axis=1)
    return values.mean(), *np.percentile(means, [2.5, 97.5])


def sign_test(wins, losses):
    """Two-sided exact sign test p-value (ties dropped)."""
    m = wins + losses
    if m == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m)


def holm(p_values):
    """Holm-Bonferroni adjusted p-values (controls false positives across many comparisons)."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted, running = [0.0] * len(p_values), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def summarize(rows):
    """Per-condition means + CIs, our method's head-to-head record on contrast, and per-slice-count means."""
    rng = np.random.default_rng(0)
    conditions = [(s, p) for s in SOURCES for p in PLACEMENTS
                  if any(r["source"] == s and r["placement"] == p for r in rows)]
    by_condition = {c: [r for r in rows if (r["source"], r["placement"]) == c] for c in conditions}

    summary = {c: {k: mean_ci([r[k] for r in by_condition[c]], rng) for k in METRIC_KEYS}
               for c in conditions}

    def keyed(c):
        return {(r["n_slices"], r["sizes"], r["trial"]): r for r in by_condition[c]}

    # head-to-head on contrast between neighbors: our method vs. every other condition, chart by chart
    ours = keyed(OUR_METHOD)
    head_to_head = []
    for c in conditions:
        if c == OUR_METHOD:
            continue
        other = keyed(c)
        keys = [k for k in ours if k in other]
        diffs = np.array([ours[k]["min_de_paper"] - other[k]["min_de_paper"] for k in keys])
        wins = int((diffs > TIE_TOLERANCE).sum())
        losses = int((diffs < -TIE_TOLERANCE).sum())
        mean, low, high = mean_ci(diffs, rng)
        head_to_head.append({"condition": c, "n": len(keys), "wins": wins, "losses": losses,
                             "ties": len(keys) - wins - losses, "mean": mean, "low": low,
                             "high": high, "p": sign_test(wins, losses)})
    for comp, adjusted in zip(head_to_head, holm([c["p"] for c in head_to_head])):
        comp["p_holm"] = adjusted

    breakdown = {}  # (metric, size kind) -> {condition: {n: mean}}
    for metric in ("min_de_paper", "mean_harmony"):
        for kind in sorted({r["sizes"] for r in rows}, key=SIZE_KINDS.index):
            breakdown[metric, kind] = {
                c: {n: np.mean([r[metric] for r in by_condition[c]
                                if r["sizes"] == kind and r["n_slices"] == n])
                    for n in sorted({r["n_slices"] for r in rows})}
                for c in conditions}
    return conditions, summary, head_to_head, breakdown


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
DECIMALS = {"mean_harmony": 2}  # every other metric is shown with 1 decimal
DELTA_E_EXAMPLES = [(5, "easy to confuse"), (15, "different"), (30, "clearly different"),
                    (50, "very different")]


def esc(text):
    return html.escape(str(text))


def fmt(value, metric):
    return f"{value:.{DECIMALS.get(metric, 1)}f}"


def condition_label(c):
    if c == OUR_METHOD:
        return "Our method"
    return f"{c[0]} ({c[1]})"


def win_rate(comp):
    return f"{100 * comp['wins'] / comp['n']:.0f}%"


def nice_ticks(low, high, count=5):
    step = 10 ** math.floor(math.log10((high - low) / count or 1))
    for multiple in (1, 2, 2.5, 5, 10):
        if (high - low) / (step * multiple) <= count:
            step *= multiple
            break
    start = math.floor(low / step) * step
    return [start + i * step for i in range(int(math.ceil((high - start) / step)) + 1)]


def dumbbell_svg(metric, summary):
    """One row per palette source: hollow dot = original order, filled dot = our placement."""
    rows = []
    for source in SOURCES:
        before, after = summary.get((source, ORIGINAL_ORDER)), summary.get((source, OUR_PLACEMENT))
        if before and after:
            rows.append((source, before[metric], after[metric]))
    rows.sort(key=lambda r: r[2][0])  # lowest at the top, so the best sits at the bottom near the axis
    values = [v for _, b, a in rows for v in (b[0], a[0])]
    ticks = nice_ticks(min(values), max(values))
    x_min, x_max = ticks[0], ticks[-1]
    label_w, plot_w, row_h, top = 210, 460, 30, 34
    width, height = label_w + plot_w + 70, top + row_h * len(rows) + 30

    def x(v):
        return label_w + (v - x_min) / (x_max - x_min or 1) * plot_w

    parts = [f'<svg class="dumbbell" viewBox="0 0 {width} {height}" role="img" '
             f'aria-label="{esc(METRIC_LABELS[metric])} by palette, original order vs our placement">']
    for t in ticks:
        parts.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 8}" y2="{height - 26}" class="grid"/>'
                     f'<text x="{x(t):.1f}" y="{height - 10}" class="tick">{fmt(t, metric)}</text>')
    for i, (source, (b, b_low, b_high), (a, a_low, a_high)) in enumerate(rows):
        y = top + i * row_h + row_h / 2
        tip = (f"{source}\noriginal order: {fmt(b, metric)} (95% CI {fmt(b_low, metric)} to {fmt(b_high, metric)})"
               f"\nour placement: {fmt(a, metric)} (95% CI {fmt(a_low, metric)} to {fmt(a_high, metric)})")
        parts.append(f'<g class="row{" ours" if source == OUR_COLORS else ""}"><title>{esc(tip)}</title>'
                     f'<rect x="0" y="{y - row_h / 2:.1f}" width="{width}" height="{row_h}" class="hit"/>'
                     f'<text x="{label_w - 12}" y="{y + 4:.1f}" class="label">{esc(source)}</text>'
                     f'<line x1="{x(b):.1f}" x2="{x(a):.1f}" y1="{y:.1f}" y2="{y:.1f}" class="stem"/>'
                     f'<circle cx="{x(b):.1f}" cy="{y:.1f}" r="5" class="before"/>'
                     f'<circle cx="{x(a):.1f}" cy="{y:.1f}" r="5.5" class="after"/>'
                     f'<text x="{max(x(a), x(b)) + 10:.1f}" y="{y + 4:.1f}" class="value">{fmt(a, metric)}</text></g>')
    parts.append("</svg>")
    return "".join(parts)


def delta_e_scale(rows):
    """Real color pairs from the tested palettes with a dE close to each example value.

    Pairs are picked so the paper's dE and the standard dE agree, so the example looks the way
    the number says (the paper's weights alone can rate a similar-looking pair as very different).
    """
    colors = sorted({c for r in rows for c in r["colors"].split()})
    i_upper, j_upper = np.triu_indices(len(colors), 1)
    pair_diffs = cl.difference_matrix(colors)[i_upper, j_upper]
    standard_diffs = cl.difference_matrix(colors, **STANDARD_WEIGHTS)[i_upper, j_upper]
    cells = []
    for target, words in DELTA_E_EXAMPLES:
        k = int(np.argmin(np.abs(pair_diffs - target) + np.abs(standard_diffs - target)))
        a, b = colors[i_upper[k]], colors[j_upper[k]]
        cells.append(f'<div class="de-example"><div class="de-pair"><span style="background:{a}"></span>'
                     f'<span style="background:{b}"></span></div>'
                     f'<b>ΔE ≈ {pair_diffs[k]:.0f}</b><br>{words}</div>')
    return f'<div class="de-scale">{"".join(cells)}</div>'


def glance_table(summary, head_to_head):
    """The simple table: each palette in its original order vs. with our placement, plus how often
    our method beats that palette as it ships."""
    beats = {c["condition"][0]: c for c in head_to_head if c["condition"][1] == ORIGINAL_ORDER}
    sources = [s for s in SOURCES if (s, ORIGINAL_ORDER) in summary]
    others = sorted((s for s in sources if s not in (OUR_COLORS, RANDOM)),
                    key=lambda s: -summary[s, ORIGINAL_ORDER]["min_de_paper"][0])
    order = [OUR_COLORS] + others + ([RANDOM] if RANDOM in sources else [])

    body = []
    for source in order:
        cells = []
        for metric in ("min_de_paper", "mean_harmony"):
            before = summary[source, ORIGINAL_ORDER][metric][0]
            after = summary[source, OUR_PLACEMENT][metric][0]
            ours_cell = ' class="ours-cell"' if source == OUR_COLORS else ""
            cells.append(f"<td>{fmt(before, metric)}</td><td{ours_cell}>{fmt(after, metric)}</td>")
        if source == OUR_COLORS:
            name = 'Our color choice<br><small>with our placement = <b>our method</b></small>'
            beat = '<td class="muted">—</td>'
        else:
            name = esc(source)
            beat = f"<td>{win_rate(beats[source])}</td>"
        body.append(f'<tr{" class=ours" if source == OUR_COLORS else ""}><th>{name}</th>{"".join(cells)}{beat}</tr>')
    return f"""<table class="data glance">
<thead>
<tr><th rowspan="2">Palette</th><th colspan="2" class="group">Contrast between neighbors<br><small>min touching ΔE, higher is better</small></th>
<th colspan="2" class="group">Harmony<br><small>higher is better</small></th>
<th rowspan="2">Our method had more contrast on</th></tr>
<tr><th>original order</th><th>our placement</th><th>original order</th><th>our placement</th></tr>
</thead><tbody>{"".join(body)}</tbody></table>"""


def summary_table(conditions, summary):
    head = "".join(f"<th>{esc(METRIC_LABELS[k])}</th>" for k in METRIC_KEYS)
    best = {k: max(summary[c][k][0] for c in conditions) for k in METRIC_KEYS}
    body = []
    for c in sorted(conditions, key=lambda c: -summary[c]["min_de_paper"][0]):
        cells = "".join(
            f'<td{" class=best" if summary[c][k][0] >= best[k] - 1e-9 else ""}>{fmt(summary[c][k][0], k)} '
            f'<small>[{fmt(summary[c][k][1], k)}, {fmt(summary[c][k][2], k)}]</small></td>'
            for k in METRIC_KEYS)
        body.append(f'<tr{" class=ours" if c == OUR_METHOD else ""}><th>{esc(condition_label(c))}</th>{cells}</tr>')
    return f'<table class="data"><thead><tr><th>Condition</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def head_to_head_table(head_to_head):
    body = "".join(
        f'<tr><th>{esc(condition_label(comp["condition"]))}</th>'
        f'<td>{comp["wins"]} / {comp["ties"]} / {comp["losses"]}</td><td>{win_rate(comp)}</td>'
        f'<td>{comp["mean"]:+.1f} <small>[{comp["low"]:.1f}, {comp["high"]:.1f}]</small></td>'
        f'<td{" class=best" if comp["p_holm"] < 0.05 else ""}>{comp["p_holm"]:.3g}</td></tr>'
        for comp in sorted(head_to_head, key=lambda c: -c["mean"]))
    return f"""<table class="data"><thead><tr><th>Our method vs.</th><th>Wins / ties / losses</th><th>Win rate</th>
<th>Mean difference in ΔE (ours − other) [95% CI]</th><th>p (sign test, Holm)</th></tr></thead>
<tbody>{body}</tbody></table>"""


def breakdown_table(table, metric):
    slice_counts = sorted(next(iter(table.values())))
    best = {n: max(v[n] for v in table.values()) for n in slice_counts}
    body = []
    for c, by_n in sorted(table.items(), key=lambda item: -np.mean(list(item[1].values()))):
        cells = "".join(f'<td{" class=best" if by_n[n] >= best[n] - 1e-9 else ""}>{fmt(by_n[n], metric)}</td>'
                        for n in slice_counts)
        body.append(f'<tr{" class=ours" if c == OUR_METHOD else ""}><th>{esc(condition_label(c))}</th>{cells}</tr>')
    head = "".join(f"<th>{n} slices</th>" for n in slice_counts)
    return f'<table class="data"><thead><tr><th>Condition</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def example_pies(rows):
    """Every source on one random-size chart: original order vs our placement."""
    random_rows = [r for r in rows if r["sizes"] == "random"] or rows
    n = min({r["n_slices"] for r in random_rows}, key=lambda v: abs(v - 6))
    first_trial = min(r["trial"] for r in random_rows if r["n_slices"] == n)
    chart = [r for r in random_rows if r["n_slices"] == n and r["trial"] == first_trial]
    shares = [float(s) for s in chart[0]["shares"].split()]
    cards = []
    for source in SOURCES:
        pair = {r["placement"]: r for r in chart if r["source"] == source}
        if len(pair) < 2:
            continue
        pies = "".join(
            f'<figure>{pie_svg(pair[p]["colors"].split(), shares, size=120)}'
            f'<figcaption>{esc(p)}<br>contrast <b>{pair[p]["min_de_paper"]:.1f}</b> · '
            f'harmony <b>{pair[p]["mean_harmony"]:.2f}</b></figcaption></figure>' for p in PLACEMENTS)
        cards.append(f'<div class="example{" ours" if source == OUR_COLORS else ""}">'
                     f'<h4>{esc(source)}</h4><div class="pair">{pies}</div></div>')
    share_text = ", ".join(f"{100 * s:.0f}%" for s in shares)
    return (f'<p class="sub">One random chart with {n} slices ({share_text}, clockwise from 12 o\'clock). '
            f'The highlighted card\'s right-hand pie is our method.</p>'
            f'<div class="examples">{"".join(cards)}</div>')


def key_findings(conditions, summary, head_to_head):
    def mean(c, metric="min_de_paper"):
        return summary[c][metric][0]

    def ranked(metric):
        return sorted(conditions, key=lambda c: -mean(c, metric))

    findings = []
    contrast_rank = ranked("min_de_paper")
    baselines = [s for s in ("Tableau 10", "tab10 / D3 (matplotlib)") if (s, ORIGINAL_ORDER) in summary]
    baseline_text = " and ".join(f"{fmt(mean((s, ORIGINAL_ORDER)), 'min_de_paper')} for {esc(s)}" for s in baselines)
    findings.append(
        f"<b>Most contrast between neighbors.</b> Our method ranks <b>{contrast_rank.index(OUR_METHOD) + 1} of "
        f"{len(conditions)}</b>. Its two most similar touching slices were on average ΔE "
        f"<b>{fmt(mean(OUR_METHOD), 'min_de_paper')}</b> apart, vs. {baseline_text} as they ship.")

    beats = {c["condition"][0]: c for c in head_to_head if c["condition"][1] == ORIGINAL_ORDER}
    if baselines:
        findings.append("<b>Easier to read on almost every chart.</b> Our method had more contrast than "
                        + " and ".join(f"{esc(s)} on <b>{win_rate(beats[s])}</b>" for s in baselines)
                        + " of the same charts.")

    sources = [s for s in SOURCES if (s, ORIGINAL_ORDER) in summary]
    improved = [s for s in sources if mean((s, OUR_PLACEMENT)) > mean((s, ORIGINAL_ORDER)) + 1e-9]
    findings.append(f"<b>Our placement helps any palette.</b> Keeping a palette's colors and only changing which "
                    f"slice gets which raised contrast for <b>{len(improved)} of {len(sources)}</b> palettes.")

    harmony_rank = ranked("mean_harmony")
    position = harmony_rank.index(OUR_METHOD) + 1
    verdict = ("among the best" if position <= len(conditions) / 4 else
               "above average" if position <= len(conditions) / 2 else "below average")
    findings.append(
        f"<b>Harmony is {verdict}.</b> Our method ranks {position} of "
        f"{len(conditions)} ({fmt(mean(OUR_METHOD, 'mean_harmony'), 'mean_harmony')}); "
        f"{esc(condition_label(harmony_rank[0]))} is the most harmonious "
        f"({fmt(mean(harmony_rank[0], 'mean_harmony'), 'mean_harmony')}). Pastel palettes look calmer but have less contrast.")

    std_rank = ranked("min_de_std")
    ahead = [condition_label(c) for c in std_rank[:std_rank.index(OUR_METHOD)]]
    if ahead:
        findings.append(
            f"<b>Depends on how ΔE is measured.</b> Our placement uses the ΔE weights from Li et al., which count "
            f"hue differences less. With the standard ΔE formula our method ranks {len(ahead) + 1} of "
            f"{len(conditions)}, behind {esc('; '.join(ahead))}.")
    return "".join(f"<li>{f}</li>" for f in findings)


STYLE = """
 :root { --ink: #191919; --muted: #666; --line: #e3e3e3; --before: #a8c8f0; --after: #257de0; --ours-bg: #eef4fd; }
 body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--ink); margin: 0 auto; padding: 24px; max-width: 1100px; line-height: 1.45; }
 h1 { margin: 0 0 4px; } h2 { margin: 36px 0 6px; border-bottom: 1px solid var(--line); padding-bottom: 4px; }
 h3 { font-size: 15px; margin: 20px 0 4px; }
 .sub { color: var(--muted); font-size: 13px; margin: 0 0 10px; max-width: 900px; }
 .explain { background: #f7f8fa; border: 1px solid var(--line); border-radius: 8px; padding: 12px 18px; max-width: 900px; }
 .explain p { margin: 8px 0; }
 .de-scale { display: flex; flex-wrap: wrap; gap: 18px; margin: 10px 0 4px; }
 .de-example { font-size: 12.5px; text-align: center; }
 .de-pair { display: flex; margin-bottom: 4px; }
 .de-pair span { width: 46px; height: 34px; }
 ul.findings li { margin: 6px 0; }
 .legend { display: flex; gap: 18px; font-size: 13px; color: var(--muted); margin: 8px 0; }
 .legend span::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: -1px; }
 .legend .b::before { background: #fff; border: 2px solid var(--before); }
 .legend .a::before { background: var(--after); }
 .charts { display: grid; gap: 18px; max-width: 820px; }
 figure.chart { margin: 0; }
 svg.dumbbell { width: 100%; height: auto; font-size: 12px; }
 svg .grid { stroke: var(--line); }
 svg .tick { fill: var(--muted); text-anchor: middle; }
 svg .label { fill: var(--ink); text-anchor: end; }
 svg .ours .label { font-weight: 700; }
 svg .ours .hit { fill: var(--ours-bg); }
 svg .hit { fill: transparent; }
 svg .row:hover .hit { fill: #f3f3f3; }
 svg .value { fill: var(--muted); font-variant-numeric: tabular-nums; }
 svg .stem { stroke: var(--before); stroke-width: 2; }
 svg .before { fill: #fff; stroke: var(--before); stroke-width: 2; }
 svg .after { fill: var(--after); stroke: #fff; stroke-width: 2; }
 table.data { border-collapse: collapse; font-size: 12.5px; margin: 6px 0 14px; width: 100%; }
 table.data th, table.data td { border-bottom: 1px solid var(--line); padding: 4px 8px; text-align: right; font-variant-numeric: tabular-nums; }
 table.data th:first-child { text-align: left; font-weight: 400; }
 table.data thead th { font-weight: 600; color: var(--muted); vertical-align: bottom; }
 table.data td { white-space: nowrap; }
 table.data small { color: var(--muted); font-weight: 400; }
 table.data .best { font-weight: 700; }
 table.data tr.ours { background: var(--ours-bg); }
 table.data tr.ours th { font-weight: 700; }
 table.glance { font-size: 14px; max-width: 900px; }
 table.glance th, table.glance td { padding: 7px 10px; }
 table.glance thead th.group { text-align: center; border-bottom: 1px solid #ccc; }
 table.glance td.ours-cell { font-weight: 700; color: var(--after); }
 table.glance .muted { color: var(--muted); }
 .examples { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 12px; }
 .example { border: 1px solid var(--line); border-radius: 8px; padding: 10px; }
 .example.ours { border-color: var(--after); background: var(--ours-bg); }
 .example h4 { margin: 0 0 6px; font-size: 13px; }
 .example .pair { display: flex; gap: 10px; }
 .example figure { margin: 0; text-align: center; }
 figcaption { font-size: 11.5px; color: var(--muted); }
 details.more { margin-top: 28px; border-top: 1px solid var(--line); padding-top: 8px; }
 details.more > summary { cursor: pointer; font-size: 18px; font-weight: 700; }
 code { font-size: 12px; }
"""


def write_report(path, rows, settings):
    conditions, summary, head_to_head, breakdown = summarize(rows)
    n_charts = len({(r["n_slices"], r["sizes"], r["trial"]) for r in rows})
    slices = sorted({r["n_slices"] for r in rows})
    trials = len({r["trial"] for r in rows})
    seconds = f' · {settings["seconds"]:.0f} s' if settings.get("seconds") else ""

    def chart(metric):
        return (f'<figure class="chart"><h3>{esc(METRIC_LABELS[metric])}</h3>'
                f'<p class="sub">{esc(METRIC_HELP[metric])} Hover a row for the 95% confidence intervals.</p>'
                f'{dumbbell_svg(metric, summary)}</figure>')

    legend = '<div class="legend"><span class="b">Original order</span><span class="a">Our placement</span></div>'
    breakdowns = "".join(f"<h3>{esc(METRIC_LABELS[metric])}, {kind} slices</h3>{breakdown_table(table, metric)}"
                         for (metric, kind), table in breakdown.items())

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Palette comparison</title>
<style>{STYLE}</style></head><body>
<h1>How does our method compare to popular palettes?</h1>
<p class="sub">{n_charts} test pie charts ({", ".join(map(str, slices))} slices; equal and random slice sizes) ·
{len(SOURCES)} palettes · each palette tried in its original order and with our placement{seconds} ·
made by <code>compare_palettes.py</code>, raw data in <code>{CSV_FILE}</code>.</p>

<div class="explain">
<h2 style="margin-top:6px">How to read this page</h2>
<p><b>Contrast between neighbors</b> (<i>min touching ΔE</i>). A pie is hard to read when two slices
that touch have similar colors. For each pie, we find the two touching slices whose colors look the
<i>most alike</i> and measure how different they look. ΔE ("delta E") is the standard measure of how
different two colors look to people. <b>Higher is better</b>: even the most similar neighbors are easy to tell apart.
Real color pairs from these palettes:</p>
{delta_e_scale(rows)}
<p><b>Harmony</b> predicts how pleasant two touching colors look together (Ou &amp; Luo model).
Above 0 = pleasant, below 0 = clashing. <b>Higher is better.</b></p>
<p><b>Original order</b> means slice 1 gets the palette's first color, slice 2 the second, and so on, as
plotting libraries do. <b>Our placement</b> keeps the same colors and only changes which slice gets which.
<b>Our method</b> = our color choice + our placement.</p>
</div>

<h2>Key findings</h2>
<ul class="findings">{key_findings(conditions, summary, head_to_head)}</ul>

<h2>At a glance</h2>
<p class="sub">Averages over all {n_charts} charts. The last column compares our method with each palette in its original
order, on the same charts.</p>
{glance_table(summary, head_to_head)}

<h2>What our placement changes</h2>
<p class="sub">Each row is one palette. The hollow dot is its original order and the filled dot is the same colors
with our placement. The highlighted row's filled dot is our method.</p>
{legend}
<div class="charts">{chart("min_de_paper")}{chart("mean_harmony")}</div>

<h2>Example</h2>
{example_pies(rows)}

<details class="more"><summary>Detailed statistics</summary>

<h2>More measures</h2>
{legend}
<div class="charts">{chart("min_de_std")}{chart("contrast_term")}</div>

<h2>Head-to-head: contrast between neighbors</h2>
<p class="sub">Our method vs. every other condition, paired on the same charts. A win means our method had more contrast
on that chart (ties within {TIE_TOLERANCE:g}). p-values: two-sided exact sign test, Holm-corrected; bold = p &lt; 0.05.</p>
{head_to_head_table(head_to_head)}

<h2>All conditions</h2>
<p class="sub">Mean [95% bootstrap CI] over all charts, sorted by min touching ΔE (paper weights). Bold = best in column.
Palette min ΔE is the same for both placements of a palette: it measures the colors, not where they go.</p>
{summary_table(conditions, summary)}

<h2>By number of slices</h2>
<p class="sub">Mean per slice count. Bold = best in column.</p>
{breakdowns}

<h2>Method and limitations</h2>
<ul>
<li><b>Palettes.</b> Tableau 10 (2016 default), tab10 / D3 category10 (matplotlib's default),
ColorBrewer Set2, Dark2, Set3 and Paired, Plotly's default, and ggplot2's default hue palette (computed like
<code>scales::hue_pal()</code>: evenly spaced hues, chroma 100, luminance 65 in polar CIELUV). Fixed palettes use their
first <i>n</i> colors, as a chart would.</li>
<li><b>Our color choice</b> (<code>color_choice.py</code>, default settings: lightness {cc.LIGHTNESS_RANGE[0]}–{cc.LIGHTNESS_RANGE[1]},
colorfulness (chroma) at most {cc.MAX_CHROMA}, a new seed per chart) is adapted from
Colorgorical's scoring (Gramazio et al. 2017). It is not the original Colorgorical tool, so these are not results for
Colorgorical itself. The <b>random baseline</b> draws random colors from the same candidates and lightness range.</li>
<li><b>Placement.</b> "Our placement" runs <code>color_location.locate_colors_by_stage(..., balanced=True)</code>
with its defaults (population {cl.POPULATION_SIZE}, {cl.GENERATIONS} generations), seeded per chart. It never lowers
step 1's min touching ΔE.</li>
<li><b>Charts.</b> Equal slices, or random slices drawn uniformly over all possible splits (Dirichlet with all
parameters 1), which sometimes gives very small slices. Every condition is scored on the same charts.</li>
<li><b>Fairness.</b> Our placement optimizes ΔE with the paper's weights (kL 0.65, kC 1, kH 4), so a gain there is
expected. Standard-weight ΔE and palette-level ΔE are reported so results don't rest only on the measure we optimize.
Harmony is predicted by the Ou &amp; Luo (2006) model, not measured with people.</li>
<li><b>Reproduce.</b> <code>python compare_palettes.py --trials {trials} --slices {" ".join(map(str, slices))}
--seed {settings["seed"]}</code></li>
</ul>
</details>
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


def write_csv(path, rows):
    fields = ["n_slices", "sizes", "trial", "seed", "shares", "source", "placement", "colors",
              *METRIC_KEYS, "placement_seconds"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    """Loads compare_results.csv back into rows (numbers as numbers), to rebuild the report."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        for key in ("n_slices", "trial", "seed"):
            row[key] = int(row[key])
        for key in (*METRIC_KEYS, "placement_seconds"):
            row[key] = float(row[key])
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--slices", type=int, nargs="+", default=list(DEFAULT_SLICES),
                        help="slice counts to test (default 4-8; fixed palettes shorter than n are skipped)")
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS,
                        help=f"charts per (slice count, size type) (default {DEFAULT_TRIALS})")
    parser.add_argument("--sizes", nargs="+", choices=SIZE_KINDS, default=list(SIZE_KINDS),
                        help="slice size types (default: both)")
    parser.add_argument("--seed", type=int, default=0, help="base seed (default 0)")
    parser.add_argument("--workers", type=int, default=None,
                        help="parallel processes (default: all cores but two)")
    parser.add_argument("--quick", action="store_true", help="small run to check it works: slices 4 6 8, 2 trials")
    parser.add_argument("--from-csv", action="store_true",
                        help=f"rebuild the report from {CSV_FILE} without running the benchmark again")
    parser.add_argument("--no-open", action="store_true", help="don't open the report in a browser")
    args = parser.parse_args()
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)
    csv_path, report_path = os.path.join(OUTPUT_FOLDER, CSV_FILE), os.path.join(OUTPUT_FOLDER, REPORT_FILE)

    if args.from_csv:
        rows = read_csv(csv_path)
        write_report(report_path, rows, {"seed": rows[0]["seed"] // 1_000_000})
        print(f"Written: {report_path}")
        if not args.no_open:
            webbrowser.open("file:///" + report_path.replace(os.sep, "/"))
        return

    if args.quick:
        args.slices, args.trials = [4, 6, 8], 2
    if min(args.slices) < 3:
        parser.error("use at least 3 slices (with 2, both slices always touch and order can't matter)")

    total = len(args.slices) * len(args.sizes) * args.trials
    print(f"Scoring {total} charts x {len(SOURCES)} palette sources x 2 placements...")
    clock = time.perf_counter()
    rows = run_all(args.slices, args.trials, args.sizes, args.seed, args.workers)
    seconds = time.perf_counter() - clock
    if not any(r["source"] == OUR_COLORS and r["placement"] == OUR_PLACEMENT for r in rows):
        print("No charts finished, so there is nothing to report.")
        return

    write_csv(csv_path, rows)
    write_report(report_path, rows, {"seed": args.seed, "seconds": seconds})
    print(f"Written: {csv_path}\nWritten: {report_path}")
    if not args.no_open:
        webbrowser.open("file:///" + report_path.replace(os.sep, "/"))


if __name__ == "__main__":
    main()
