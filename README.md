# DataVisFinalProject

Project for CS 6630 final ([research journal](https://docs.google.com/document/d/1xHukBca6oPdJbTbyRQN4e66i2AsgVl7TfDzTnQ4DGJ0/edit?usp=sharing)).

**Pick colors for a pie chart so that neighboring slices are easy to tell apart and still look good together.**

Most charting tools color slices in a fixed order: slice 1 gets color 1, slice 2 gets color 2, and
so on. Two similar colors can end up side by side. Our method does two things instead:

1. **Chooses the colors.** It builds a palette whose colors are easy to tell apart and pleasant
   together (adapted from Colorgorical, Gramazio et al. 2017).
2. **Places the colors.** It decides which slice gets which color, so that touching slices differ as
   much as possible, then improves harmony without making any neighbors harder to tell apart
   (based on Li et al. 2023).

## Quick start

    python run.py

This installs anything missing, starts the web app and opens it in your browser. Stop it with
Ctrl+C. It needs Python 3.9+ and installs numpy, networkx, matplotlib and flask (`requirements.txt`).

Options: `--port 8000`, `--no-browser`, `--no-install` (only list missing packages), `--debug`
(auto-reload).

## Using the web app

Type your slice sizes, adjust the settings if you like, and press **Run**.

| Section | What it controls |
|---|---|
| **1. Pie values** | Your data, e.g. `40, 25, 15, 10`. 2 to 13 slices. |
| **2. Color discriminability** | How the colors are picked: **Easy to tell apart** vs. **Look good together**. |
| **3. Color harmony** | How the colors are placed: **Best balance** (recommended) or compare several harmony levels. |

Everything else is under **Advanced settings**, such as the seed, lightness range, colorfulness cap
and search effort. The defaults work well, so most people never need to open it.

The results show the chosen colors, then the final pie charts with the recommended one outlined.
Each pie lists its **min touching ΔE** (how different the two most similar neighboring slices look;
higher = easier to read) and its **harmony** (how pleasant neighboring colors look together;
higher = nicer). Every setting is saved in the URL, so you can bookmark or share a result.

## How does it compare?

    python compare_palettes.py

This tests our method against popular default palettes (Tableau 10, matplotlib, ColorBrewer,
Plotly, ggplot2) and a random baseline on 100 pie charts. It writes a plain-language report,
`comparisons/compare_report.html`, and the raw data, `comparisons/compare_results.csv`. It takes roughly 3 to 6 minutes;
`--quick` gives a check in under a minute, and `--from-csv` rebuilds the report without rerunning.

In the latest run, our method had the most contrast between neighboring slices of all 20
palette-and-placement combinations (ΔE 29.1, vs. 17.0 for Tableau 10). It ranked 5th of 20 for
harmony. Our placement step also improved contrast for every palette tested, even with their own
colors.

## Project files

| File | What it does |
|---|---|
| `run.py` | Sets up and launches the web app (start here) |
| `app.py`, `templates/index.html` | The web app |
| `color_choice.py` | Picks the colors |
| `color_location.py` | Places the colors: decides which slice gets each color |
| `chart.py` | Draws pie charts |
| `compare_palettes.py` | The comparison benchmark and its report |
| `make_previews.py` | Writes the `*_preview.html` sample pages |
| `comparisons/` | Generated pages: the benchmark report and data, and the preview pages |

`color_choice.py`, `color_location.py` and `chart.py` also run on their own from the command line,
for example `python color_location.py 6 --random-seed 1`. They can also be imported from Python:

```python
import color_choice as cc, color_location as cl

values = [40, 25, 15, 10, 6, 4]
colors = cc.choose_colors(len(values), random_seed=1)
placed = cl.locate_colors(colors, values=values, random_seed=1)  # one color per slice, in order
```

## Recent changes

- **Simpler web app:** three sections, with advanced settings hidden; "Best balance" is the default.
- **Softer default colors:** a colorfulness cap stops our method picking clashing neon colors.
- **Comparison benchmark:** `compare_palettes.py` and its report.
- **Bug fix:** color placement could freeze on some palettes. It no longer can.

## Learn more

[docs/technical-details.md](docs/technical-details.md) covers:
- how each step of the algorithm works
- why the colors are capped
- all the default settings
- the genetic algorithm settings and how they were checked
- processing times and known limitations
- how the benchmark is designed
- the preview pages
- references
