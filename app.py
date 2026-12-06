"""Flask prototype: pick colors, place them, and compare pie charts in the browser.

How to run:
    python run.py      (sets everything up, picks a free port, opens the browser)
or, from the repo folder:
    python app.py      then open http://127.0.0.1:5000

The page lets you:
    1. type the pie values (each slice = value / sum of values)
    2. set the color_choice weights and the color_location settings
    3. see the colors color_choice picked (and which ones Algorithm 2 dropped)
    4. see the pie in its initial order and after step 1 (before the genetic algorithm)
    5. see one step-2 pie per harmony weight you list (like Fig. 13 in Li et al. 2023)

Every setting is in the URL, so a result can be bookmarked or shared.
"""

import time
import zlib

import matplotlib

matplotlib.use("Agg")  # draw to images, never open windows (must come before importing chart)

import numpy as np  # noqa: E402
from flask import Flask, render_template, request  # noqa: E402

import chart  # noqa: E402
import color_choice as cc  # noqa: E402
import color_location as cl  # noqa: E402

app = Flask(__name__)

# Step 1 time grows exponentially with the number of slices (see README.md):
# about 2 s at 12 slices, 20 s at 13, and minutes at 15.
MAX_SLICES = 13
SLOW_SLICES = 12

# Form defaults. Everything except "values" comes from the defaults in color_choice.py and
# color_location.py, so the page behaves like calling those functions with no extra arguments.
# (Those files have no default slice values, so the page starts with an example.)
DEFAULTS = {
    "values": "40, 25, 15, 10, 6, 4",
    "extra_colors": "0",
    "distance_weight": str(cc.DISTANCE_WEIGHT),
    "preference_weight": str(cc.PREFERENCE_WEIGHT),
    "lightness_min": str(cc.LIGHTNESS_RANGE[0]),
    "lightness_max": str(cc.LIGHTNESS_RANGE[1]),
    "max_chroma": "" if cc.MAX_CHROMA is None else str(cc.MAX_CHROMA),
    "hue_start": "",
    "hue_end": "",
    "seed": "",  # blank = choose_colors(seed_colors=None, random_seed=None): random each run
    "predelete": "on",  # locate_colors(predelete=True)
    "step2_mode": "optimal",  # "optimal": best balance (simplest for beginners); "compare": one pie per harmony weight
    "harmony_weights": ", ".join(f"{weight:g}" for weight in cl.COMPARE_HARMONY_WEIGHTS),
    "generations": str(cl.GENERATIONS),
    "population_size": str(cl.POPULATION_SIZE),
    "kL": str(cl.KL),
    "kC": str(cl.KC),
    "kH": str(cl.KH),
    "max_delta_e": "",
    "grayscale": "",
}


# Fields tucked under each section's "Advanced settings". The section opens by itself when any
# of them differs from its default, so a changed setting is never hidden from the user.
ADVANCED_FIELDS = {
    "discriminability": ["seed", "lightness_min", "lightness_max", "max_chroma", "hue_start", "hue_end",
                         "extra_colors", "predelete"],
    "harmony": ["generations", "population_size", "kL", "kC", "kH", "max_delta_e"],
}


def changed_from_default(form, key):
    """True if a form field differs from its default (numbers compared as numbers: "1" == "1.0")."""
    value, default = form[key].strip(), DEFAULTS[key].strip()
    try:
        return float(value) != float(default)
    except ValueError:
        return value != default


# ---------------------------------------------------------------------------
# Reading the form
# ---------------------------------------------------------------------------
def parse_number_list(text, name):
    """Turns "40, 25 15" into [40.0, 25.0, 15.0]."""
    try:
        return [float(part) for part in text.replace(",", " ").split()]
    except ValueError:
        raise ValueError(f"{name}: couldn't read {text!r} as a list of numbers")


def parse_float(form, key, name, optional=False):
    text = form[key].strip()
    if optional and text == "":
        return None
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{name}: {text!r} is not a number")


def parse_int(form, key, name, minimum=None, optional=False):
    text = form[key].strip()
    if optional and text == "":
        return None
    try:
        value = int(text)
    except ValueError:
        raise ValueError(f"{name}: {text!r} is not a whole number")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def parse_seed(text):
    """Reads the Seed box: a whole number, OR one or more hex colors starting with #.

    Returns (seed_colors, random_seed); blank gives ([], None), meaning random.
    """
    parts = text.replace(",", " ").split()
    if not parts:
        return [], None
    if all(part.startswith("#") for part in parts):
        for part in parts:
            try:
                cc.hex_to_lab(part)
            except ValueError:
                raise ValueError(f"Seed: {part!r} is not a hex color (use #rgb or #rrggbb).")
        return parts, None
    if len(parts) == 1 and parts[0].isdigit():
        return [], int(parts[0])
    raise ValueError(
        "Seed: enter a whole number (e.g. 42) or colors starting with # "
        "(e.g. #1f77b4, #ff7f0e), not both."
    )


def read_settings(form):
    """Checks every form field and returns the settings as Python values."""
    values = parse_number_list(form["values"], "Values")
    if len(values) < 2:
        raise ValueError("Give at least 2 values (one per slice).")
    if len(values) > MAX_SLICES:
        raise ValueError(
            f"At most {MAX_SLICES} slices: step 1 (graph matching) takes minutes beyond that."
        )
    if any(value <= 0 for value in values):
        raise ValueError("Values must all be positive.")

    hue_start = parse_float(form, "hue_start", "Hue start", optional=True)
    hue_end = parse_float(form, "hue_end", "Hue end", optional=True)
    if (hue_start is None) != (hue_end is None):
        raise ValueError("Give both a hue start and a hue end, or neither.")

    step2_mode = form["step2_mode"]
    if step2_mode not in ("compare", "optimal"):
        raise ValueError(f"Unknown step 2 display {step2_mode!r}.")
    harmony_weights = []
    if step2_mode == "compare":
        harmony_weights = parse_number_list(form["harmony_weights"], "Harmony weights")
        if not harmony_weights:
            raise ValueError("Give at least one harmony weight.")

    distance_weight = parse_float(form, "distance_weight", "Easy to tell apart")
    preference_weight = parse_float(form, "preference_weight", "Look good together")
    if distance_weight < 0 or preference_weight < 0:
        raise ValueError("The color selection weights can't be negative.")
    if distance_weight == 0 and preference_weight == 0:
        raise ValueError("Set at least one of the two color selection weights above 0.")

    lightness_range = (
        parse_float(form, "lightness_min", "Lightness min"),
        parse_float(form, "lightness_max", "Lightness max"),
    )
    if not 0 <= lightness_range[0] <= lightness_range[1] <= 100:
        raise ValueError("Lightness: use 0 to 100, with min no bigger than max.")
    max_chroma = parse_float(form, "max_chroma", "Max colorfulness", optional=True)
    if max_chroma is not None and max_chroma <= 0:
        raise ValueError("Max colorfulness must be above 0 (or blank for no limit).")

    return {
        "values": values,
        "extra_colors": parse_int(form, "extra_colors", "Extra colors", minimum=0),
        "distance_weight": distance_weight,
        "preference_weight": preference_weight,
        "lightness_range": lightness_range,
        "max_chroma": max_chroma,
        "hue_range": None if hue_start is None else (hue_start, hue_end),
        "seed": parse_seed(form["seed"]),
        "predelete": form.get("predelete") == "on",
        "step2_mode": step2_mode,
        "harmony_weights": harmony_weights,
        "generations": parse_int(form, "generations", "Generations", minimum=0),
        "population_size": parse_int(
            form, "population_size", "Population size", minimum=cl.ELITE_COUNT + 1
        ),
        "difference": {
            "kL": parse_float(form, "kL", "kL"),
            "kC": parse_float(form, "kC", "kC"),
            "kH": parse_float(form, "kH", "kH"),
            "max_delta_e": parse_float(form, "max_delta_e", "Max delta E", optional=True),
        },
        "grayscale": form.get("grayscale") == "on",
    }


# ---------------------------------------------------------------------------
# Running the pipeline
# ---------------------------------------------------------------------------
def describe_pie(title, colors, settings, graph, seconds=None, note=None):
    """Packs everything the template needs to show one pie: image, stats and slice colors."""
    total = sum(settings["values"])
    return {
        "title": title,
        "note": note,
        "image": chart.pie_png_base64(colors, settings["values"]),
        "gray_image": (
            chart.pie_png_base64(colors, settings["values"], grayscale=True)
            if settings["grayscale"]
            else None
        ),
        "min_delta_e": cl.min_adjacent_difference(colors, graph, **settings["difference"]),
        "harmony": cl.mean_adjacent_harmony(colors, graph),
        "seconds": seconds,
        "extra": [],  # more (label, value) rows for the card's stats
        "highlight": False,  # outline the card
        "slices": [
            {"color": color, "name": cc.color_name(color), "percent": 100 * value / total}
            for color, value in zip(colors, settings["values"])
        ],
    }


OPTIMAL_NOTES = {
    "in between": "Contrast and harmony weighted equally, each scaled between the two ends.",
    "contrast end": "Same as max contrast: nothing in between balances better (ties go to contrast).",
    "harmony end": "Same as max harmony: the extra harmony costs no contrast.",
}


def describe_optimal(balanced, settings, graph):
    """Cards for "optimal" mode: max contrast, the balanced optimum (outlined), max harmony."""
    values, difference = settings["values"], settings["difference"]
    weight = balanced["harmony_weight"]
    weight_text = "∞" if weight == float("inf") else f"{weight:.2f}"
    cards = [
        ("Max contrast (λ = 0)", balanced["contrast_end"],
         "Most size-weighted contrast between touching slices.", None, False),
        (f"Optimal (λ = {weight_text})", balanced["colors"],
         OPTIMAL_NOTES[balanced["chosen"]], balanced["seconds"], True),
        ("Max harmony (λ → ∞)", balanced["harmony_end"],
         "Most harmony that still keeps step 1's smallest touching ΔE.", None, False),
    ]
    pies = []
    for title, colors, note, seconds, highlight in cards:
        pie = describe_pie(title, colors, settings, graph, seconds=seconds, note=note)
        contrast, harmony = cl.score_parts(colors, graph, values, **difference)
        pie["extra"] = [("Contrast term", f"{contrast:.2f}"), ("Harmony term", f"{harmony:.3f}")]
        pie["highlight"] = highlight
        pies.append(pie)
    return pies


def run_pipeline(settings):
    """Picks the colors, then runs every placement stage (step 2 once per harmony weight)."""
    values = settings["values"]
    n_slices = len(values)
    graph = cl.pie_dual_graph(n_slices)
    difference = settings["difference"]

    # The Seed box gives either starting colors or a number:
    #   colors -> the palette grows from them (no randomness); the genetic algorithm still needs a
    #             number, so it gets one made from the colors (same colors = same result every time)
    #   number -> picks the random first color and drives the genetic algorithm
    #   blank  -> a random number, reported on the page so the result can be reproduced
    seed_colors, seed = settings["seed"]
    random_seed_used = not seed_colors and seed is None
    if seed_colors:
        seed = zlib.crc32(" ".join(color.lower() for color in seed_colors).encode())
        seed_label = "seed colors " + ", ".join(seed_colors)
    else:
        if seed is None:
            seed = int(np.random.default_rng().integers(1_000_000))
        seed_label = f"seed {seed}"

    clock = time.perf_counter()
    chosen = cc.choose_colors(
        n_slices + settings["extra_colors"],
        seed_colors=seed_colors,
        distance_weight=settings["distance_weight"],
        preference_weight=settings["preference_weight"],
        lightness_range=settings["lightness_range"],
        max_chroma=settings["max_chroma"],
        hue_range=settings["hue_range"],
        random_seed=seed,
    )
    choose_seconds = time.perf_counter() - clock

    stages = cl.locate_colors_by_stage(
        chosen,
        n_slices,
        values=values,
        predelete=settings["predelete"],
        harmony_weights=settings["harmony_weights"],
        balanced=settings["step2_mode"] == "optimal",
        population_size=settings["population_size"],
        generations=settings["generations"],
        random_seed=seed,
        **difference,
    )
    palette = [
        {"color": color, "name": cc.color_name(color), "kept": color in stages["candidates"]}
        for color in chosen
    ]

    if settings["step2_mode"] == "optimal":
        optimized = describe_optimal(stages["balanced"], settings, graph)
    else:
        optimized = []
        for result in stages["optimized"]:
            pie = describe_pie(
                f"Harmony weight = {result['harmony_weight']:g}",
                result["colors"],
                settings,
                graph,
                seconds=result["seconds"],
            )
            score = cl.assignment_score(
                result["colors"], graph, values, result["harmony_weight"], **difference
            )
            pie["extra"] = [("Step-2 score", f"{score:.2f}")]
            optimized.append(pie)
        # outline the most harmonious pie(s) when there is more than one to compare
        if len(optimized) > 1:
            best = max(pie["harmony"] for pie in optimized)
            for pie in optimized:
                pie["highlight"] = pie["harmony"] >= best - 1e-9

    return {
        "seed_label": seed_label,
        "random_seed": seed if random_seed_used else None,  # lets the page offer "keep this seed"
        "palette": palette,
        "palette_stats": cc.palette_stats(chosen),
        "choose_seconds": choose_seconds,
        "baseline": [
            describe_pie(
                "Initial (order picked)",
                chosen[:n_slices],
                settings,
                graph,
                note="The selected colors, in the order they were picked.",
            ),
            describe_pie(
                "Step 1 only (graph matching)",
                stages["step1"],
                settings,
                graph,
                seconds=stages["step1_seconds"],
                note="Before the genetic algorithm. Largest possible smallest touching ΔE.",
            ),
        ],
        "optimized": optimized,
    }


@app.route("/")
def index():
    form = {key: request.args.get(key, default) for key, default in DEFAULTS.items()}
    if request.args:  # checkboxes are simply missing from the URL when unticked
        form["predelete"] = request.args.get("predelete", "")
        form["grayscale"] = request.args.get("grayscale", "")

    # always run (the first visit uses the defaults, so the page never starts empty)
    result, error, warning = None, None, None
    try:
        settings = read_settings(form)
        if len(settings["values"]) >= SLOW_SLICES:
            warning = (
                f"{len(settings['values'])} slices: step 1 (graph matching) can take "
                f"from a few seconds up to a minute."
            )
        result = run_pipeline(settings)
    except ValueError as problem:
        error = str(problem)

    advanced_open = {
        section: any(changed_from_default(form, key) for key in keys)
        for section, keys in ADVANCED_FIELDS.items()
    }
    return render_template(
        "index.html",
        form=form,
        result=result,
        error=error,
        warning=warning,
        max_slices=MAX_SLICES,
        advanced_open=advanced_open,
    )


if __name__ == "__main__":
    app.run(debug=True)
