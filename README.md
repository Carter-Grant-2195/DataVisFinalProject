# DataVisFinalProject
Project for cs 6630 final (https://docs.google.com/document/d/1xHukBca6oPdJbTbyRQN4e66i2AsgVl7TfDzTnQ4DGJ0/edit?usp=sharing)

This project picks a color palette for a pie chart. It then decides which slice gets each
color, so that slices that touch are easy to tell apart and still look good together.

## What's new

A quick guide to the latest changes and where each one is described below.

- **Simpler web app.** The settings panel now has three sections: Pie values, Color
  discriminability and Color harmony. Each shows only its main settings, and the rest sit under
  "Advanced settings". "Best balance" is now the default. See [Using the web app](#using-the-web-app).
- **Softer default colors.** Our color choice now uses lightness 45–85 and caps colorfulness
  (chroma) at 50, so it no longer picks clashing neon colors. The cap is a new "Max colorfulness"
  advanced setting, or `--max-chroma` on the command line. See [Why the colors are capped](#why-the-colors-are-capped).
- **Palette comparison benchmark.** `compare_palettes.py` compares our method with Tableau 10,
  matplotlib, ColorBrewer, Plotly, ggplot2 and a random baseline, on equal and random slice sizes.
  It writes a plain-language report (`compare_report.html`) and the raw data (`compare_results.csv`).
  See [Palette comparison (benchmark)](#palette-comparison-benchmark).
- **Naming.** The full pipeline is called **our method**, and its color-picking step is **our color
  choice**. That step is adapted from Colorgorical but is not the Colorgorical tool itself.
- **Bug fix.** Step 1 (graph matching) could loop forever when rounding made two color differences
  disagree in the last digit, which froze the app or benchmark on some palettes. Fixed in
  `color_location.py`.
- **Preview pages.** The reference palette there is now correctly labelled tab10 (matplotlib's
  default) rather than Tableau 10. Run `python make_previews.py` to regenerate the pages.

## Quick start

    python run.py

That one command:

- checks the Python version
- pip-installs anything in `requirements.txt` that's missing
- starts the web app on a free port, starting from 5000 (macOS often uses 5000 for AirPlay)
- opens the app in your browser

Stop it with Ctrl+C.

| Option | What it does |
|---|---|
| `--port 8000` | preferred port |
| `--no-browser` | don't open a browser tab |
| `--no-install` | only report missing packages, don't install them |
| `--debug` | Flask auto-reload when you edit a file |

`run.py` installs packages into whichever Python runs it. To keep them separate, make a
virtual environment first: `python -m venv .venv && source .venv/bin/activate`. To install by
hand instead: `pip install -r requirements.txt` (numpy, networkx, matplotlib, flask).

## Repo layout

```
run.py                       set up + launch the web app (start here)
app.py                       Flask web app: reads the form, runs the pipeline, renders the page
templates/index.html         the web page
color_choice.py              picks WHICH colors to use (adapted from Colorgorical)
color_location.py            decides WHICH SLICE gets each color (Li et al. 2023)
chart.py                     draws pie charts with matplotlib
make_previews.py             writes the three preview pages below
compare_palettes.py          benchmark vs default palettes and generators (see "Palette comparison")
color_preview.html           generated: sample palettes as swatches + pies
color_location_preview.html        generated: the same palettes placed by step 1 and step 2 (λ = 0, 5, 10)
color_location_extra_preview.html  generated: same, but 8 colors picked and the 2 most similar dropped
requirements.txt             Python packages needed
```

How the files depend on each other: `run.py` → `app.py` → `chart.py` → `color_location.py` → `color_choice.py`.
Each file only imports the ones to its right. `color_choice.py`, `color_location.py` and
`chart.py` also work from the command line on their own.

## How it works

1. **Pick colors** (`color_choice.choose_colors`). This is our color choice step, adapted from Colorgorical's scoring (Gramazio et al. 2017); it is not the original Colorgorical tool.
   - The palette starts from your seed colors, or from one random candidate.
   - It then repeatedly adds the candidate color with the best score, where the score is
     *distance weight* × how different the color is from the palette + *preference weight* × how nice it looks with the palette.
   - Candidates are limited to a lightness range, and optionally a hue range.
2. **Drop extra colors** (`color_location.predelete_colors`, Algorithm 2 in Li et al.). If you
   picked more colors than there are slices, the color most similar to the others is dropped,
   one at a time, until there's one color per slice.
3. **Step 1: graph matching** (`color_location.assign_colors`, Algorithm 1). This gives each
   slice a color so that the *smallest* ΔE between touching slices is as large as possible.
   - The pie's "which slices touch" graph is a ring.
   - VF2 subgraph matching places that ring inside a graph of all the colors.
   - Each time it finds a placement, it deletes every color pair at least as similar as that placement's worst pair, then searches again.
   - When no placement is left, the last one found is the answer.
4. **Step 2: genetic algorithm** (`color_location.optimize_assignment`). This starts from the
   step-1 answer and evolves it to maximize, summed over touching slices:
   `ΔE × min(slice sizes) + λ × harmony × (sum of slice sizes)`.
   - Harmony is the Ou & Luo (2006) two-color harmony score.
   - Any result whose smallest touching ΔE is below step 1's is rejected, so step 2 can only make the chart look nicer, never harder to read.

5. **Optimal (optional)** (`color_location.balanced_assignment`). This picks the harmony weight
   automatically instead of using a fixed λ.
   - It runs step 2 at both extremes: **max contrast** (λ = 0) and **max harmony** (λ → ∞). Both keep step 1's smallest touching ΔE.
   - It scales the contrast and harmony terms to 0–1 between those two results and maximizes their equal-weighted sum.
     That is the same as running step 2 once with λ = (contrast lost going from max contrast to max harmony) ÷ (harmony gained).
   - A configuration in between is used only if it beats both extremes on that balanced score.
     Otherwise it's a tie, and ties go to max contrast, since readability comes first.
   - If max harmony costs no contrast, max harmony is the answer.
   - It's not "highest mean harmony": that would always pick the max-harmony extreme and ignore every bit of contrast above step 1's minimum.

`color_location.locate_colors_by_stage` runs steps 2–4 (and step 5 with `balanced=True`) and returns every stage's result and
timing. The web app, `chart.py` and the location preview use it. `color_location.locate_colors`
returns just the final colors.

ΔE is CIEDE2000. `color_location` uses the paper's weights (kL = 0.65, kC = 1, kH = 4), and
`color_choice` uses the standard ones (all 1).

## Why the colors are capped

Picking each new color as far as possible from the others pushes the choice to the edges of what a
screen can show: neon greens, electric blues and near-black colors. Those are easy to tell apart but
clash. So candidates are limited to lightness 45–85 and chroma (colorfulness) ≤ 50
(`LIGHTNESS_RANGE`, `MAX_CHROMA` in `color_choice.py`). Tested on 24 palettes (5, 6 and 8 colors,
8 seeds each, default weights):

| Candidates | Palette min ΔE (higher = easier to tell apart) | Mean pair harmony |
|---|---:|---:|
| Lightness 25–85, no cap (old default) | 35.5 | −0.27 |
| **Lightness 45–85, chroma ≤ 50 (default)** | **28.7** | **−0.09** |
| Tableau 10, for reference | 22.1 | −0.15 |

Raising the preference weight instead raised harmony more but cut contrast nearly in half, and made
palettes mostly blue and teal (the preference model favors cool colors). The cap can be changed or
removed under "Advanced settings" in the web app, or with `--max-chroma` on the command line
(0 = no cap).

## Genetic algorithm settings

Li et al. say step 2 uses a genetic algorithm seeded with the step-1 result, and that it never
accepts a result whose smallest touching ΔE is below step 1's. **They don't give any other
settings.** Everything else below was chosen for this project. The constants are at the top of
`color_location.py`.

| Setting | Value | Constant | Source |
|---|---|---|---|
| Start from the step-1 result | yes | — | paper |
| Never go below step 1's smallest touching ΔE | yes | — | paper |
| Population size | 60 | `POPULATION_SIZE` | our choice; checked (see below) |
| Generations | 300 (fixed, no early stopping) | `GENERATIONS` | our choice; checked (see below) |
| Mutation rate | 0.8 | `MUTATION_RATE` | our choice; tuned (0.3 found the best ordering only 12/20 times) |
| Elites kept unchanged each generation | 2 | `ELITE_COUNT` | our choice |
| Parent selection | tournament: best of 3 random arrangements | `TOURNAMENT_SIZE` | our choice |
| Crossover | order crossover: keep a random stretch of one parent, fill the rest in the other parent's order | — | our choice |
| Mutation | swap one used color with another used or spare color | — | our choice |
| Starting population | step-1 result + copies of it with 1–3 swaps + random shuffles (alternating) | — | our choice |
| Ranking | allowed arrangements by score; disallowed ones below them, by smallest touching ΔE | — | our choice (enforces the paper's rule) |
| "Infinite" harmony weight (optimal mode) | 1,000,000 | `HARMONY_ONLY_WEIGHT` | our choice |

**How an arrangement is stored.** Each one is an ordering of *all* the candidate colors. The
first *n* are the slice colors, in slice order, and the rest are unused spares. This lets
crossover and mutation swap a spare color in when there are more colors than slices.

**How the settings were checked.** On 20 pies with 6–7 slices, each setting was compared against
the true best ordering, found by trying every possibility:

| Population | Generations | Mutation rate | Found the best ordering | Time per run |
|---:|---:|---:|---:|---:|
| 60 | 300 | 0.3 | 12 / 20 | 0.26 s |
| **60** | **300** | **0.8** | **19 / 20** | **0.28 s** |
| 100 | 300 | 0.8 | 19 / 20 | 0.46 s |
| 60 | 600 | 0.8 | 19 / 20 | 0.55 s |
| 100 | 500 | 0.8 | 20 / 20 | 0.77 s |

60 × 300 was kept because doubling either one didn't find the best ordering more often, but did
double the time. This was only measured on 6–7 slices, where every ordering can be tried. With
10–13 slices there are far more orderings, and accuracy at 60 × 300 hasn't been measured.
Population and generations can be raised in the web app ("GA population", "GA generations") or
passed to `locate_colors` / `locate_colors_by_stage`.

**Randomness.** The seed controls the starting population, parent picks, crossover points and
swaps. The same seed gives the same result. In optimal mode, all three runs (max contrast, max
harmony, middle) use the same seed.

## Using the web app

Start it with `python run.py`, or `python app.py` and then open http://127.0.0.1:5000. It runs
with the default settings as soon as it loads.

**Left panel (settings).** Each section shows only the main settings; the rest are under
"Advanced settings", which opens by itself (marked "changed") when any of them differs from its default.
1. **Pie values:** slice sizes, separated by commas or spaces. Each slice is its value divided by the sum. 2–13 slices.
2. **Color discriminability** (picking the colors):
   - **Easy to tell apart** (distance weight) and **Look good together** (preference weight) sliders. Only their ratio matters.
   - *Advanced:* seed, lightness range, optional hue range, extra colors to pick, and whether to drop the most similar extras first.
     The seed is a whole number (e.g. `42`), or starting colors beginning with `#` (e.g. `#1f77b4, #ff7f0e`); blank = random.
     A random run shows a **Keep this seed** button so you can repeat it.
3. **Color harmony** (placing the colors):
   - **Best balance (recommended):** max contrast, the balanced optimum (outlined), and max harmony.
   - **Compare harmony levels:** one pie per harmony level (λ) you list.
   - *Advanced:* genetic algorithm search effort (generations, population), the three ΔE weights, and an optional ΔE cap.
- **Also show grayscale versions** of every pie, and **Reset to defaults**.

**Right side (results)**
1. **Chosen colors**, in the order picked, with names. Colors dropped for being too similar are faded.
2. **Final placement:** the best-balance pies, or one pie per harmony level. The outlined pie is the recommended
   (best balance) or most harmonious (compare) one.
3. **Starting point:** the colors in the order picked, and after step 1 only, for comparison.

Each pie card shows:
- the smallest ΔE between touching slices
- the mean harmony
- the step-2 score (compare mode), or the contrast and harmony terms (best balance)
- the run time
- a strip of the slice colors and a table of each slice's color

Every setting goes into the URL, so a result can be bookmarked or shared.

**Defaults** come from the constants in `color_choice.py` and `color_location.py`, so the page
behaves like calling those functions with no extra arguments. The one exception is the
example slice values, since those files have none.

| Setting | Default | Defined in |
|---|---|---|
| Distance / preference weight | 1.0 / 0.5 | `color_choice.DISTANCE_WEIGHT`, `PREFERENCE_WEIGHT` |
| Lightness range | 45–85 | `color_choice.LIGHTNESS_RANGE` |
| Max colorfulness (chroma) | 50 | `color_choice.MAX_CHROMA` |
| Seed | blank (random) | `choose_colors(random_seed=None)` |
| Step 2 display | best balance ("optimal") | `app.DEFAULTS["step2_mode"]` |
| Harmony weights to compare | 0, 1, 5, 10 | `color_location.COMPARE_HARMONY_WEIGHTS` |
| Drop most similar extras | on | `locate_colors(predelete=True)` |
| Generations / population | 300 / 60 | `color_location.GENERATIONS`, `POPULATION_SIZE` |
| ΔE weights kL, kC, kH | 0.65, 1, 4 | `color_location.KL`, `KC`, `KH` |
| ΔE cap | none | `color_location.MAX_DELTA_E` |

## Preview pages (no server needed)

    python make_previews.py                              # write all three pages and open them
    python make_previews.py --no-open                    # write them without opening a browser
    python make_previews.py -n 8                         # 8 slices per palette
    python make_previews.py --values 40 25 15 10 6 4     # unequal slices (location pages)
    python make_previews.py --extra 3                    # extra page picks 3 more than it uses

All three pages use the same sample palettes: tab10 (matplotlib's default), five random seeds, and three
seed-color weightings (`sample_palettes` in `make_previews.py`). Writing all three takes about
15 seconds.

- `color_preview.html` shows each palette's swatches, an equal-slice pie and the palette stats.
- `color_location_preview.html` repeats that, then shows a row of pies for each palette:
  - in the order picked
  - after step 1 (before step 2)
  - after step 2 at harmony weights 0, 5 and 10 (`PREVIEW_HARMONY_WEIGHTS` in `make_previews.py`; weight 1 gave the same pies as 0 for these palettes)

  Each pie shows its smallest touching ΔE and mean harmony. ★ marks the step-2 pie(s) with the highest mean harmony.
- `color_location_extra_preview.html` is the same page, but each palette picks 8 colors for the 6 slices.
  The 2 most similar are dropped before step 1 and shown faded. The "order picked" pie uses the first 6 colors.
  With `-n` or `--values`, it picks 2 more colors than there are slices; `--extra` changes how many more.

## Command line

Run these from the repo folder.

    python color_choice.py 6 --random-seed 1                            # pick colors only

    python color_location.py 8 --random-seed 1                          # pick + place, print each stage
    python color_location.py 8 --extra-colors 4 --random-seed 1         # pick 12, keep the best 8
    python color_location.py 5 --values 40 25 20 10 5 --random-seed 1   # unequal slice sizes
    python color_location.py 8 --harmony-weight 5 --random-seed 1       # weight harmony more
    python color_location.py 8 --step1-only --random-seed 1             # skip the genetic algorithm

    python chart.py 8 --random-seed 1                                   # draw picked / step 1 / step 2 in a window
    python chart.py 8 --random-seed 1 --grayscale --out pies.png        # add a grayscale row, save to a file

From the command line, `--harmony-weight` defaults to 0.7 (`color_location.HARMONY_WEIGHT`, the
best value in the paper's Table 1). There, seed colors and the random seed are separate
options: `--seed-colors "#1f77b4"` and `--random-seed 1`.

## From Python

```python
import color_choice as cc, color_location as cl, chart

values = [40, 25, 15, 10, 6, 4]
chosen = cc.choose_colors(len(values), random_seed=1)
located = cl.locate_colors(chosen, values=values, random_seed=1)   # one color per slice, in order

stages = cl.locate_colors_by_stage(chosen, values=values, harmony_weights=[0, 1, 5, 10], random_seed=1)
fig = chart.compare_pies(values, [("picked", chosen), ("step 1", stages["step1"])]
                         + [(f"λ={r['harmony_weight']}", r["colors"]) for r in stages["optimized"]])
chart.save_or_show(fig, "pies.png")
```

## Processing time

Timings were measured on an Apple M2. Each pie had 4 extra colors to drop. Step 1 shows the
median and worst of 3 palettes (2 palettes for 13 and 14 slices).

| Slices | Pick colors | Drop extras | Step 1: graph matching | Step 2: genetic algorithm (per harmony weight) |
|---:|---:|---:|---:|---:|
| 3–6 | 0.03–0.05 s | < 0.01 s | < 0.01 s | 0.28 s |
| 8 | 0.07 s | < 0.01 s | 0.02 s | 0.28 s |
| 10 | 0.10 s | < 0.01 s | 0.16 s (worst 0.33 s) | 0.29 s |
| 11 | 0.11 s | < 0.01 s | 0.85 s (worst 1.1 s) | 0.29 s |
| 12 | 0.13 s | < 0.01 s | 1.7 s (worst 3.0 s) | 0.29 s |
| 13 | 0.14 s | < 0.01 s | 21 s | 0.29 s |
| 14 | 0.15 s | < 0.01 s | 48 s | 0.30 s |
| 15 | — | — | 75 s on one palette; another was stopped after more than 10 min | — |

- **Step 1 is the bottleneck.** Its time grows exponentially, roughly ×2–10 per extra slice from 10 slices up.
  - *Why:* the last search has to prove that no better ordering exists. For a pie, that means proving there's no ring through every remaining color (a Hamiltonian cycle), which is NP-complete.
  - *How much it varies:* the time depends heavily on the palette, not just the slice count.
  - *In practice:* up to about 12 slices finishes in seconds. The web app refuses more than 13 slices and warns at 12 or more. The paper reports the same behavior (Section 5.3).
- **Step 2 is roughly constant**, at about 0.3 s per harmony weight. Its time scales with `generations × population_size`, not with the slice count. The four default harmony weights add about 1.2 s. Optimal mode runs step 2 two or three times (about 0.8 s).
- **Picking colors and dropping extras** grow slowly and never matter in practice.

## Known limitations

- **There's no universal "large enough" λ:** each chart has a last λ where the best ordering changes. For the 6-slice sample palettes with equal slices, that was 25 or less for 8 of 9 palettes (59 for the last). With unequal slices, it ranged up to about 1500. Optimal mode avoids picking λ by hand.
- **Harmony weight scale:** at λ = 0.7 the harmony term barely changes the result, because ΔE values are around 30–40 while harmony is around ±1. Visible differences start around λ = 5, which matches the paper's Fig. 13. The location previews show this: λ = 0 and 1 gave the same pies, and 5 often matches 0 too.
- **Ou & Luo formula:** it was implemented from the original model, not copied from Li et al. (who don't print it). Check it against Ou & Luo (2006) before citing it.
- **ΔE cap:** Li et al. cap ΔE but don't give a value, so the cap is off by default.
- **Genetic algorithm accuracy:** against brute force on 6–7 slices, it found the best ordering about 19 times in 20. Its settings are not from the paper (see Genetic algorithm settings).

## References

- Gramazio, Laidlaw & Schloss (2017). *Colorgorical: creating discriminable and preferable color palettes for information visualization.* IEEE TVCG 23(1).
- Li, Li, Sun, Li & Wang (2023). *Color assignment optimization for categorical data visualization with adjacent blocks.* Journal of Visualization 26:917–936.
- Ou & Luo (2006). *A colour harmony model for two-colour combinations.* Color Research & Application 31(3).
- Sharma, Wu & Dalal (2005). *The CIEDE2000 color-difference formula: implementation notes, supplementary test data, and mathematical observations.* Color Research & Application 30(1).

## Palette comparison (benchmark)

    python compare_palettes.py            # full run: slices 4-8, equal + random sizes, 10 charts each (2-4 min)
    python compare_palettes.py --quick    # small run to check it works (~1 minute)
    python compare_palettes.py --trials 50 --slices 4 6 8 --seed 1 --no-open
    python compare_palettes.py --from-csv  # rebuild the report from the last CSV, no rerun

Writes `compare_report.html` (plain-language findings, a simple "at a glance" table and charts, with
detailed statistics in a collapsed section; opens in a browser) and `compare_results.csv`
(one row per chart × palette × placement, for your own analysis).

**What it compares.** Each palette is scored with its colors in their **original order**
(slice *i* gets color *i*, as plotting libraries do) and after **our placement** (step 1 + step 2
"best balance"). That separates what comes from *choosing* colors from what comes from *placing* them.
**Our method** = our color choice + our placement.

| Palette | Colors |
|---|---|
| Tableau 10 | Tableau's current default (2016) |
| tab10 / D3 | matplotlib's default (D3 category10, the classic Tableau colors) |
| ColorBrewer Set2, Dark2, Set3, Paired | qualitative ColorBrewer sets |
| Plotly | Plotly's default |
| ggplot2 hue | ggplot2's default (`scales::hue_pal`, computed in polar CIELUV like R's `hcl()`) |
| Our color choice | `color_choice.choose_colors` (adapted from Colorgorical) with default weights, a new seed per chart |
| Random baseline | random colors from the same candidates our color choice uses |

**Charts.** For each slice count, `--trials` charts with equal slices and `--trials` with random
slices (uniform over all splits: Dirichlet(1, …, 1)). Every condition is scored on the same charts
(a paired design), and every chart has its own seed, so the whole run is reproducible.

**Metrics.** Min touching ΔE with the paper's weights *and* standard weights; mean touching harmony;
size-weighted contrast (step 2's contrast term); and palette min ΔE over all pairs (which placement
can't change). The report gives means with 95% bootstrap CIs, and a head-to-head of our method
against every other condition: wins/ties/losses, mean paired difference, and an exact sign test
with Holm correction.

Default slice counts stop at 8 because Set2 and Dark2 have 8 colors; with `--slices` above 8,
palettes that are too short are skipped for that slice count. A full run scores 100 charts × 10
sources × 2 placements in a few minutes. It uses all CPU cores but two (`--workers` changes that),
prints each chart as it finishes, and Ctrl+C stops early but still writes the report from the charts done.
