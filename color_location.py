"""Decides which pie slice gets which color (Li et al. 2023, "Color assignment optimization
for categorical data visualization with adjacent blocks").

color_choice.py picks WHICH colors to use. This file decides WHERE each one goes, so that
slices that touch each other never get colors that are hard to tell apart.

Main functions:
    locate_colors(hex_colors, n_slices, values)  ->  ["#cbe013", "#1f77b4", ...]   (one color per slice, in slice order)
    locate_colors_by_stage(hex_colors, ...)      ->  every stage's result and timing (used by app.py and chart.py)
    balanced_assignment(...)                     ->  step 2 with the harmony weight picked automatically

How it works:
    0. (Algorithm 2) If there are more colors than slices, drop colors one at a time,
       always dropping the color that is most similar to the others.
    1. (Algorithm 1, graph matching) Build two graphs:
         - the "dual graph" of the chart: one node per slice, an edge between slices that touch
           (for a pie chart this is a ring: 0-1-2-...-(n-1)-0)
         - a complete graph of the colors: every color connected to every other color
       Find a way to place the dual graph inside the color graph (subgraph isomorphism, VF2).
       That placement is a color assignment. Look at its worst (smallest) neighbor difference,
       then delete every color-graph edge that is that close or closer, so those color pairs
       can never be neighbors again. Repeat until no placement exists; the last one found is
       the answer. It has the largest possible "smallest difference between touching slices".
    2. (Genetic algorithm) Start from the step-1 answer plus random shuffles of it and evolve
       them to maximize, over every pair of touching slices,
           delta_E * min(size_i, size_j)  +  harmony_weight * harmony * (size_i + size_j)
       Any assignment whose smallest touching delta E is below step 1's is never accepted, so
       step 2 can only make the chart nicer, never harder to read.

How to run:
    python color_location.py 8 --random-seed 1
    python color_location.py 8 --extra-colors 4 --random-seed 1        # pick 12 colors, keep the best 8
    python color_location.py 5 --values 40 25 20 10 5 --random-seed 1  # unequal slices
    python color_location.py 8 --harmony-weight 0 --random-seed 1      # step 2 ignores harmony
    python color_location.py 8 --step1-only --random-seed 1            # skip the genetic algorithm
(See README.md for timings.)
"""

import argparse
import time

import networkx as nx
import numpy as np
from networkx.algorithms.isomorphism import GraphMatcher

import color_choice as cc

# CIEDE2000 correction weights used by the paper (from Yang et al. 2012, for digital screens).
# Setting all three to 1 gives the standard formula used in color_choice.py.
KL, KC, KH = 0.65, 1.0, 4.0

# The paper caps delta E because past some point every pair is "obviously different" and
# bigger numbers stop mattering. It doesn't give a value, so the cap is off by default.
MAX_DELTA_E = None

# Step 2 settings. The paper's Table 1 got its best score with harmony weight 0.7.
HARMONY_WEIGHT = 0.7
# Harmony weights to compare side by side (the web app's default; matches the paper's Fig. 13).
COMPARE_HARMONY_WEIGHTS = (0, 1, 5, 10)
# Stands in for an infinite harmony weight ("harmony only") when finding the balanced result:
# any real harmony gain outweighs any contrast gain, but contrast still breaks harmony ties.
HARMONY_ONLY_WEIGHT = 1e6
POPULATION_SIZE = 60
GENERATIONS = 300
MUTATION_RATE = 0.8   # tested against brute force on 6-7 slices: 0.8 found the best answer 19/20 times, 0.3 only 12/20
ELITE_COUNT = 2       # best individuals copied unchanged into the next generation
TOURNAMENT_SIZE = 3   # how many individuals compete to become a parent


# ---------------------------------------------------------------------------
# Color difference
# ---------------------------------------------------------------------------
def color_difference(hex1, hex2, kL=KL, kC=KC, kH=KH, max_delta_e=MAX_DELTA_E):
    """Returns how different two hex colors look (CIEDE2000 with the paper's weights)."""
    delta_e = float(cc.ciede2000(cc.hex_to_lab(hex1), cc.hex_to_lab(hex2), kL, kC, kH))
    return delta_e if max_delta_e is None else min(delta_e, max_delta_e)


def difference_matrix(hex_colors, kL=KL, kC=KC, kH=KH, max_delta_e=MAX_DELTA_E):
    """Returns an n x n array where entry [i, j] is the difference between color i and color j."""
    labs = np.array([cc.hex_to_lab(color) for color in hex_colors])
    diffs = cc.ciede2000(labs[:, None, :], labs[None, :, :], kL, kC, kH)
    # CIEDE2000 is symmetric in theory, but rounding can make [i, j] and [j, i] differ in the last
    # digit. assign_colors relies on exact symmetry (otherwise it can loop forever), so enforce it.
    diffs = np.minimum(diffs, diffs.T)
    if max_delta_e is not None:
        diffs = np.minimum(diffs, max_delta_e)
    return diffs


# ---------------------------------------------------------------------------
# Color harmony (Ou & Luo 2006, "A colour harmony model for two-colour combinations")
# Positive = the pair looks harmonious, negative = it clashes. Typical range about -1 to 1.
# ---------------------------------------------------------------------------
def _hue_effect(L, chroma, hue):
    """One color's contribution to harmony from its hue (the H_SY term in Ou & Luo)."""
    chroma_effect = 0.5 + 0.5 * np.tanh(-2 + 0.5 * chroma)  # grays have almost no hue effect
    hue_score = (-0.08 - 0.14 * np.sin(np.radians(hue + 50))
                 - 0.07 * np.sin(np.radians(2 * hue + 90)))
    yellow_effect = ((0.22 * L - 12.8) / 10) * np.exp((90 - hue) / 10 - np.exp((90 - hue) / 10))
    return chroma_effect * (hue_score + yellow_effect)


def ou_luo_harmony(lab1, lab2):
    """Returns the Ou & Luo harmony score for two Lab colors (or arrays of them)."""
    L1, chroma1, hue1 = np.moveaxis(cc.lab_to_lch(lab1), -1, 0)
    L2, chroma2, hue2 = np.moveaxis(cc.lab_to_lch(lab2), -1, 0)
    _, a1, b1 = cc.split_lab(lab1)
    _, a2, b2 = cc.split_lab(lab2)

    # chromatic difference: similar colorfulness and hue -> more harmonious
    d_chroma = chroma1 - chroma2
    d_hue_sq = np.maximum((a1 - a2) ** 2 + (b1 - b2) ** 2 - d_chroma ** 2, 0)
    color_diff = np.sqrt(d_hue_sq + (d_chroma / 1.46) ** 2)
    chromatic = 0.04 + 0.53 * np.tanh(0.8 - 0.045 * color_diff)

    # lightness: lighter pairs and pairs with lightness contrast -> more harmonious
    lightness_sum = 0.28 + 0.54 * np.tanh(-3.88 + 0.029 * (L1 + L2))
    lightness_diff = 0.14 + 0.15 * np.tanh(-2 + 0.2 * np.abs(L1 - L2))

    hue = _hue_effect(L1, chroma1, hue1) + _hue_effect(L2, chroma2, hue2)
    return chromatic + lightness_sum + lightness_diff + hue


def harmony_matrix(hex_colors):
    """Returns an n x n array where entry [i, j] is the harmony of color i next to color j."""
    labs = np.array([cc.hex_to_lab(color) for color in hex_colors])
    return ou_luo_harmony(labs[:, None, :], labs[None, :, :])


# ---------------------------------------------------------------------------
# Dual graphs (which slices / blocks touch which)
# ---------------------------------------------------------------------------
def pie_dual_graph(n_slices):
    """Returns the dual graph of a pie chart: slice i touches slice i+1, and the last touches the first."""
    if n_slices < 1:
        raise ValueError("n_slices must be at least 1")
    graph = nx.Graph()
    graph.add_nodes_from(range(n_slices))
    if n_slices > 1:
        graph.add_edges_from((i, (i + 1) % n_slices) for i in range(n_slices))
    return graph


def dual_graph_from_edges(n_categories, touching_pairs):
    """Returns a dual graph for any chart, given the pairs of categories (i, j) that touch.

    e.g. a stacked bar with 4 layers: dual_graph_from_edges(4, [(0, 1), (1, 2), (2, 3)])
    """
    graph = nx.Graph()
    graph.add_nodes_from(range(n_categories))
    graph.add_edges_from((i, j) for i, j in touching_pairs if i != j)
    return graph


def min_adjacent_difference(colors_in_order, dual_graph, **difference_kwargs):
    """Returns the smallest color difference between any two touching categories (None if nothing touches).

    colors_in_order[i] is the color of category i.
    """
    differences = [color_difference(colors_in_order[i], colors_in_order[j], **difference_kwargs)
                   for i, j in dual_graph.edges]
    return min(differences) if differences else None


def mean_adjacent_harmony(colors_in_order, dual_graph):
    """Returns the average Ou & Luo harmony over touching categories (None if nothing touches)."""
    harmonies = [float(ou_luo_harmony(cc.hex_to_lab(colors_in_order[i]), cc.hex_to_lab(colors_in_order[j])))
                 for i, j in dual_graph.edges]
    return sum(harmonies) / len(harmonies) if harmonies else None


# ---------------------------------------------------------------------------
# Algorithm 2: pre-delete colors
# ---------------------------------------------------------------------------
def predelete_colors(hex_colors, n_keep, **difference_kwargs):
    """Drops colors until n_keep are left, always dropping the one most similar to the rest.

    "Most similar" = smallest difference to its closest neighbor color. Ties are broken by the
    second-smallest difference, then the third, and so on. Keeps the original order of the
    colors that survive.
    """
    if n_keep < 1:
        raise ValueError("n_keep must be at least 1")
    if n_keep > len(hex_colors):
        raise ValueError(f"Can't keep {n_keep} colors out of {len(hex_colors)}")

    kept = list(hex_colors)
    while len(kept) > n_keep:
        diffs = difference_matrix(kept, **difference_kwargs)
        # for each color: its differences to every OTHER color, smallest first
        sorted_diffs = [sorted(np.delete(row, i)) for i, row in enumerate(diffs)]
        # Python compares lists element by element, which is exactly the tie-break rule above
        most_similar = min(range(len(kept)), key=lambda i: sorted_diffs[i])
        kept.pop(most_similar)
    return kept


# ---------------------------------------------------------------------------
# Step 1 (Algorithm 1): graph matching based color assignment
# ---------------------------------------------------------------------------
def find_placement(color_graph, dual_graph):
    """Returns {category: color index} placing dual_graph inside color_graph, or None if impossible.

    Uses VF2 (networkx). "Monomorphism" means every edge in the dual graph must exist in the
    color graph, but the color graph is allowed to have extra edges.
    """
    matcher = GraphMatcher(color_graph, dual_graph)
    color_to_category = next(matcher.subgraph_monomorphisms_iter(), None)
    if color_to_category is None:
        return None
    return {category: color for color, category in color_to_category.items()}


def check_dual_graph(hex_colors, dual_graph):
    """Raises ValueError if the dual graph's nodes aren't 0..n-1 or there are too few colors."""
    n_categories = dual_graph.number_of_nodes()
    if sorted(dual_graph.nodes) != list(range(n_categories)):
        raise ValueError("dual_graph nodes must be the category numbers 0, 1, ..., n-1")
    if len(hex_colors) < n_categories:
        raise ValueError(f"Need at least {n_categories} colors but got {len(hex_colors)}")
    return n_categories


def assign_colors(hex_colors, dual_graph, **difference_kwargs):
    """Returns one color per category (list, category order) maximizing the smallest neighbor difference.

    hex_colors can have more colors than the dual graph has categories; the extra ones go unused.
    """
    n_categories = check_dual_graph(hex_colors, dual_graph)
    if dual_graph.number_of_edges() == 0:  # nothing touches, so any order is as good as any other
        return list(hex_colors[:n_categories])

    diffs = difference_matrix(hex_colors, **difference_kwargs)
    color_graph = nx.complete_graph(len(hex_colors))  # every color can neighbor every other color
    best = None

    while True:
        placement = find_placement(color_graph, dual_graph)
        if placement is None:  # the last edges we deleted made it impossible, so keep the previous answer
            break
        best = placement

        # worst neighbor pair in this placement
        worst = min(diffs[placement[i], placement[j]] for i, j in dual_graph.edges)

        # forbid every color pair at least that similar from ever being neighbors again
        too_close = [(a, b) for a, b in color_graph.edges if diffs[a, b] <= worst]
        if not too_close:  # can't happen with a symmetric matrix; guards against looping forever
            break
        color_graph.remove_edges_from(too_close)

    return [hex_colors[best[category]] for category in range(n_categories)]


# ---------------------------------------------------------------------------
# Step 2: genetic algorithm (size + harmony)
#
# An "individual" is an ordering of ALL color indices; the first n_categories entries are the
# colors used (entry i = color of category i), the rest are unused spares. That way crossover
# and mutation can also swap a spare color in, when there are more colors than categories.
# ---------------------------------------------------------------------------
def _edge_arrays(dual_graph, sizes):
    """Returns the touching pairs as two index arrays plus their size weights from the paper."""
    n_categories = dual_graph.number_of_nodes()
    sizes = np.ones(n_categories) if sizes is None else np.asarray(sizes, dtype=float)
    if len(sizes) != n_categories:
        raise ValueError(f"Got {len(sizes)} sizes but {n_categories} categories")
    if np.any(sizes <= 0):
        raise ValueError("sizes must all be positive")
    sizes = sizes / sizes.sum()  # only ratios matter; this keeps the numbers readable

    edges = np.array(list(dual_graph.edges), dtype=int).reshape(-1, 2)
    first, second = edges[:, 0], edges[:, 1]
    difference_weight = np.minimum(sizes[first], sizes[second])  # small slices need more contrast
    harmony_weight = sizes[first] + sizes[second]                  # big slices matter more for harmony
    return first, second, difference_weight, harmony_weight


def _evaluate(population, n_categories, diffs, harmonies, edge_arrays, harmony_weight):
    """Returns (score, smallest touching delta E) for every individual in the population."""
    first, second, difference_weight, harmony_size_weight = edge_arrays
    used = population[:, :n_categories]
    color1, color2 = used[:, first], used[:, second]          # one row per individual, one column per edge
    edge_diffs = diffs[color1, color2]
    edge_harmonies = harmonies[color1, color2]
    scores = (edge_diffs * difference_weight).sum(axis=1) \
        + harmony_weight * (edge_harmonies * harmony_size_weight).sum(axis=1)
    return scores, edge_diffs.min(axis=1)


def _rank(scores, min_diffs, required_min_diff):
    """Returns individual indices best-first: allowed ones by score, then the rest by min delta E."""
    allowed = min_diffs >= required_min_diff
    ranking_value = np.where(allowed, scores, min_diffs)
    return np.lexsort((-ranking_value, ~allowed))  # sort by allowed first, then value (both descending)


def _order_crossover(parent1, parent2, rng):
    """Child keeps a random stretch of parent1 in place and fills the rest in parent2's order."""
    size = len(parent1)
    start, end = sorted(rng.choice(size + 1, 2, replace=False))
    child = np.full(size, -1)
    child[start:end] = parent1[start:end]
    kept = set(parent1[start:end].tolist())
    child[child == -1] = [gene for gene in parent2 if gene not in kept]
    return child


def _swap_mutation(individual, n_categories, rng):
    """Swaps a used color with another used color or a spare."""
    individual = individual.copy()
    i = rng.integers(n_categories)
    j = rng.integers(len(individual))
    individual[i], individual[j] = individual[j], individual[i]
    return individual


def optimize_assignment(hex_colors, dual_graph, initial_colors, sizes=None,
                        harmony_weight=HARMONY_WEIGHT, population_size=POPULATION_SIZE,
                        generations=GENERATIONS, mutation_rate=MUTATION_RATE,
                        random_seed=None, **difference_kwargs):
    """Step 2: improves a step-1 assignment for slice size and color harmony.

    hex_colors:     every color that may be used (the same list given to assign_colors)
    initial_colors: the step-1 answer (one color per category, category order)
    sizes:          size of each category (e.g. pie slice values); defaults to all equal
    harmony_weight: lambda in the paper; 0 = only care about size-weighted difference

    Returns one color per category. Its smallest touching delta E is never below the step-1 one.
    """
    n_categories = check_dual_graph(hex_colors, dual_graph)
    if dual_graph.number_of_edges() == 0:
        return list(initial_colors)
    if population_size < ELITE_COUNT + 1:
        raise ValueError(f"population_size must be at least {ELITE_COUNT + 1}")

    rng = np.random.default_rng(random_seed)
    n_colors = len(hex_colors)
    diffs = difference_matrix(hex_colors, **difference_kwargs)
    harmonies = harmony_matrix(hex_colors)
    edge_arrays = _edge_arrays(dual_graph, sizes)

    # the step-1 answer as an individual: its colors first, then the spares
    start = [hex_colors.index(color) for color in initial_colors]
    start += [i for i in range(n_colors) if i not in start]
    start = np.array(start)
    start_score, start_min = _evaluate(start[None, :], n_categories, diffs, harmonies,
                                       edge_arrays, harmony_weight)
    required_min_diff = start_min[0] - 1e-9  # step 2 may never go below step 1's worst pair

    # first generation: the step-1 answer, lightly mutated copies of it, and random orderings
    population = [start]
    while len(population) < population_size:
        if len(population) % 2:
            child = start
            for _ in range(rng.integers(1, 4)):
                child = _swap_mutation(child, n_categories, rng)
        else:
            child = rng.permutation(n_colors)
        population.append(child)
    population = np.array(population)

    for _ in range(generations):
        scores, min_diffs = _evaluate(population, n_categories, diffs, harmonies,
                                      edge_arrays, harmony_weight)
        order = _rank(scores, min_diffs, required_min_diff)
        rank_of = np.empty(population_size, dtype=int)
        rank_of[order] = np.arange(population_size)

        def tournament():
            contestants = rng.integers(population_size, size=TOURNAMENT_SIZE)
            return population[contestants[np.argmin(rank_of[contestants])]]

        next_population = [population[i] for i in order[:ELITE_COUNT]]  # keep the best as-is
        while len(next_population) < population_size:
            child = _order_crossover(tournament(), tournament(), rng)
            if rng.random() < mutation_rate:
                child = _swap_mutation(child, n_categories, rng)
            next_population.append(child)
        population = np.array(next_population)

    scores, min_diffs = _evaluate(population, n_categories, diffs, harmonies, edge_arrays, harmony_weight)
    best = population[_rank(scores, min_diffs, required_min_diff)[0]]
    return [hex_colors[i] for i in best[:n_categories]]


def assignment_score(colors_in_order, dual_graph, sizes=None, harmony_weight=HARMONY_WEIGHT,
                     **difference_kwargs):
    """Returns the step-2 objective (the paper's Equation 4) for an assignment. Higher = better."""
    check_dual_graph(colors_in_order, dual_graph)
    if dual_graph.number_of_edges() == 0:
        return 0.0
    colors = list(colors_in_order)
    individual = np.arange(len(colors))[None, :]
    scores, _ = _evaluate(individual, len(colors), difference_matrix(colors, **difference_kwargs),
                          harmony_matrix(colors), _edge_arrays(dual_graph, sizes), harmony_weight)
    return float(scores[0])


def score_parts(colors_in_order, dual_graph, sizes=None, **difference_kwargs):
    """Splits the step-2 objective into its two terms: (contrast, harmony).

    contrast = sum over touching slices of delta_E * min(size_i, size_j)
    harmony  = sum over touching slices of harmony * (size_i + size_j)
    so assignment_score = contrast + harmony_weight * harmony.
    """
    contrast = assignment_score(colors_in_order, dual_graph, sizes, 0, **difference_kwargs)
    with_harmony = assignment_score(colors_in_order, dual_graph, sizes, 1, **difference_kwargs)
    return contrast, with_harmony - contrast


def balanced_assignment(hex_colors, dual_graph, initial_colors, sizes=None,
                        population_size=POPULATION_SIZE, generations=GENERATIONS,
                        random_seed=None, **difference_kwargs):
    """Step 2 with the harmony weight chosen automatically: the "optimal" single configuration.

    Step 2 can be pushed to two ends, both keeping step 1's smallest touching delta E:
        contrast end: harmony weight 0         -> most size-weighted contrast
        harmony end:  harmony weight "infinite" -> most harmony
    Scale both terms to 0-1 between those ends and maximize their equal-weighted sum. That is the
    same as running step 2 once with
        harmony_weight = (contrast at contrast end - contrast at harmony end)
                         / (harmony at harmony end - harmony at contrast end)
    so the result trades contrast for harmony at the chart's own exchange rate instead of a fixed
    lambda.

    Special cases:
      - The two ends score exactly the same (1.0) on the balanced scale, so if nothing in between
        beats them it's a tie. Ties go to the contrast end: readability comes first.
      - If the contrast end is already the most harmonious, it's the answer (no trade-off).
      - If the harmony end costs no contrast, it's the answer (free harmony).

    Returns {"colors", "harmony_weight", "contrast_end", "harmony_end", "chosen"} with colors in
    slice order; "chosen" is "contrast end", "harmony end" or "in between".
    """
    def run(weight):
        return optimize_assignment(hex_colors, dual_graph, initial_colors, sizes=sizes,
                                   harmony_weight=weight, population_size=population_size,
                                   generations=generations, random_seed=random_seed,
                                   **difference_kwargs)

    def result(colors, weight, chosen):
        return {"colors": colors, "harmony_weight": weight, "chosen": chosen,
                "contrast_end": contrast_end, "harmony_end": harmony_end}

    contrast_end, harmony_end = run(0), run(HARMONY_ONLY_WEIGHT)
    contrast0, harmony0 = score_parts(contrast_end, dual_graph, sizes, **difference_kwargs)
    contrast1, harmony1 = score_parts(harmony_end, dual_graph, sizes, **difference_kwargs)
    contrast_cost, harmony_gain = contrast0 - contrast1, harmony1 - harmony0

    if harmony_gain <= 1e-9:
        return result(contrast_end, 0.0, "contrast end")
    if contrast_cost <= 1e-9:
        return result(harmony_end, float("inf"), "harmony end")

    weight = contrast_cost / harmony_gain
    middle = run(weight)

    def balanced_score(colors):  # contrast and harmony each scaled to 0-1 between the two ends
        contrast, harmony = score_parts(colors, dual_graph, sizes, **difference_kwargs)
        return (contrast - contrast1) / contrast_cost + (harmony - harmony0) / harmony_gain

    if balanced_score(middle) > balanced_score(contrast_end) + 1e-9:
        return result(middle, weight, "in between")
    return result(contrast_end, weight, "contrast end")


# ---------------------------------------------------------------------------
# Putting it together for a pie chart
# ---------------------------------------------------------------------------
def locate_colors_by_stage(hex_colors, n_slices=None, values=None, predelete=True,
                           harmony_weights=(HARMONY_WEIGHT,), balanced=False,
                           population_size=POPULATION_SIZE, generations=GENERATIONS,
                           random_seed=None, **difference_kwargs):
    """Runs every placement stage and returns each one's result, so they can be shown side by side.

    hex_colors:      colors from color_choice.choose_colors (any order)
    n_slices:        number of pie slices (defaults to len(values), else len(hex_colors))
    values:          pie slice sizes, used by step 2 (defaults to equal slices)
    predelete:       if there are more colors than slices, run Algorithm 2 first to drop the
                     most similar extras. If False, steps 1 and 2 choose among all of them.
    harmony_weights: run step 2 once per weight (lambda in the paper); empty = skip step 2
    balanced:        also run balanced_assignment (step 2 with the harmony weight picked automatically)

    Returns a dict:
        "graph":             the pie's dual graph
        "candidates":        the colors left after Algorithm 2 (all of them if it didn't run)
        "predelete_seconds", "step1_seconds"
        "step1":             step-1 colors, in slice order
        "optimized":         one {"harmony_weight", "colors", "seconds"} per harmony weight
        "balanced":          balanced_assignment's result plus "seconds" (None if balanced=False)
    """
    if n_slices is None:
        n_slices = len(values) if values is not None else len(hex_colors)
    if values is not None and len(values) != n_slices:
        raise ValueError(f"Got {len(values)} values but {n_slices} slices")

    clock = time.perf_counter()
    candidates = list(hex_colors)
    if predelete and len(candidates) > n_slices:
        candidates = predelete_colors(candidates, n_slices, **difference_kwargs)
    predelete_seconds = time.perf_counter() - clock

    graph = pie_dual_graph(n_slices)
    clock = time.perf_counter()
    step1 = assign_colors(candidates, graph, **difference_kwargs)
    step1_seconds = time.perf_counter() - clock

    optimized = []
    for weight in harmony_weights:
        clock = time.perf_counter()
        colors = optimize_assignment(candidates, graph, step1, sizes=values, harmony_weight=weight,
                                     population_size=population_size, generations=generations,
                                     random_seed=random_seed, **difference_kwargs)
        optimized.append({"harmony_weight": weight, "colors": colors,
                          "seconds": time.perf_counter() - clock})

    balanced_result = None
    if balanced:
        clock = time.perf_counter()
        balanced_result = balanced_assignment(candidates, graph, step1, sizes=values,
                                              population_size=population_size,
                                              generations=generations, random_seed=random_seed,
                                              **difference_kwargs)
        balanced_result["seconds"] = time.perf_counter() - clock

    return {"graph": graph, "candidates": candidates, "predelete_seconds": predelete_seconds,
            "step1": step1, "step1_seconds": step1_seconds, "optimized": optimized,
            "balanced": balanced_result}


def locate_colors(hex_colors, n_slices=None, values=None, predelete=True, optimize=True,
                  harmony_weight=HARMONY_WEIGHT, population_size=POPULATION_SIZE,
                  generations=GENERATIONS, random_seed=None, **difference_kwargs):
    """Returns the colors in the order to draw the pie slices (slice 0 first, going around).

    Same arguments as locate_colors_by_stage, plus:
    optimize:       run step 2 (genetic algorithm). If False, return the step-1 answer.
    harmony_weight: lambda in the paper (step 2 only)
    """
    stages = locate_colors_by_stage(hex_colors, n_slices, values, predelete,
                                    harmony_weights=[harmony_weight] if optimize else [],
                                    population_size=population_size, generations=generations,
                                    random_seed=random_seed, **difference_kwargs)
    return stages["optimized"][0]["colors"] if optimize else stages["step1"]


def main():
    """Command line entry point: picks colors with color_choice, places them, prints each stage."""
    parser = argparse.ArgumentParser(description="Pick colors with color_choice, then place them around a pie chart.")
    parser.add_argument("n_slices", type=int, help="number of pie slices")
    parser.add_argument("--values", type=float, nargs="*", help="slice sizes (default: equal)")
    parser.add_argument("--extra-colors", type=int, default=0,
                        help="pick this many extra colors so Algorithm 2 has something to drop")
    parser.add_argument("--seed-colors", nargs="*", help='starting hex colors, e.g. "#1f77b4"')
    parser.add_argument("--harmony-weight", type=float, default=HARMONY_WEIGHT)
    parser.add_argument("--generations", type=int, default=GENERATIONS)
    parser.add_argument("--step1-only", action="store_true", help="skip the genetic algorithm")
    parser.add_argument("--random-seed", type=int)
    args = parser.parse_args()

    chosen = cc.choose_colors(args.n_slices + args.extra_colors, seed_colors=args.seed_colors,
                              random_seed=args.random_seed)
    stages = locate_colors_by_stage(chosen, args.n_slices, values=args.values,
                                    harmony_weights=[] if args.step1_only else [args.harmony_weight],
                                    generations=args.generations, random_seed=args.random_seed)
    graph = stages["graph"]

    def report(title, colors, seconds=None):
        timing = f"  ({seconds:.2f} s)" if seconds is not None else ""
        print(f"{title}{timing}")
        for i, color in enumerate(colors):
            print(f"  slice {i}: {color}  {cc.color_name(color)}")
        if args.n_slices > 1:
            score = assignment_score(colors, graph, args.values, args.harmony_weight)
            print(f"  smallest touching delta E: {min_adjacent_difference(colors, graph):.2f}"
                  f"   mean touching harmony: {mean_adjacent_harmony(colors, graph):.3f}"
                  f"   step-2 score: {score:.3f}")

    report("color_choice order:", chosen[:args.n_slices])
    report("step 1 (graph matching):", stages["step1"],
           stages["predelete_seconds"] + stages["step1_seconds"])
    for result in stages["optimized"]:
        report("step 2 (genetic algorithm):", result["colors"], result["seconds"])


if __name__ == "__main__":
    main()
