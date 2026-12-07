# Technical details

The research and implementation details behind the [README](../README.md): how each step works,
why the settings are what they are, timings, limitations, and how the benchmark is designed.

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

## Web app defaults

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
Population and generations can be raised in the web app (Advanced settings → "Search effort") or
passed to `locate_colors` / `locate_colors_by_stage`.

**Randomness.** The seed controls the starting population, parent picks, crossover points and
swaps. The same seed gives the same result. In optimal mode, all three runs (max contrast, max
harmony, middle) use the same seed.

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
- **Genetic algorithm accuracy:** against brute force on 6–7 slices, it found the best ordering about 19 times in 20. Its settings are not from the paper (see [Genetic algorithm settings](#genetic-algorithm-settings)).

## Palette comparison (benchmark)

    python compare_palettes.py            # full run: slices 4-8, equal + random sizes, 10 charts each (roughly 3 to 6 minutes)
    python compare_palettes.py --quick    # small run to check it works (under a minute)
    python compare_palettes.py --trials 50 --slices 4 6 8 --seed 1 --no-open
    python compare_palettes.py --from-csv  # rebuild the report from the last CSV, no rerun

Writes `comparisons/compare_report.html` (plain-language findings, a simple "at a glance" table and charts, with
detailed statistics in a collapsed section; opens in a browser) and `comparisons/compare_results.csv`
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

## Preview pages (no server needed)

    python make_previews.py                              # write all three pages and open them
    python make_previews.py --no-open                    # write them without opening a browser
    python make_previews.py -n 8                         # 8 slices per palette
    python make_previews.py --values 40 25 15 10 6 4     # unequal slices (location pages)
    python make_previews.py --extra 3                    # extra page picks 3 more than it uses

The pages are written to the `comparisons` folder. All three use the same sample palettes: tab10 (matplotlib's default), five random seeds, and three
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

## References

- Gramazio, Laidlaw & Schloss (2017). *Colorgorical: creating discriminable and preferable color palettes for information visualization.* IEEE TVCG 23(1).
- Li, Li, Sun, Li & Wang (2023). *Color assignment optimization for categorical data visualization with adjacent blocks.* Journal of Visualization 26:917–936.
- Ou & Luo (2006). *A colour harmony model for two-colour combinations.* Color Research & Application 31(3).
- Sharma, Wu & Dalal (2005). *The CIEDE2000 color-difference formula: implementation notes, supplementary test data, and mathematical observations.* Color Research & Application 30(1).
