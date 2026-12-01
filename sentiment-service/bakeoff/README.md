# Sentiment model bake-off

This folder compares small open-source sentiment models on messages like the ones Routewise receives. The aim is to pick the model that adds the driver-message and customer-service points to an exception's priority score.

| File | What it is |
|---|---|
| [`bakeoff.ipynb`](bakeoff.ipynb) | The comparison and the decision (**`cardiff`**). Committed with its outputs, so GitHub shows the charts. |
| `bakeoff.html` | The same notebook as a single page that opens in any browser |
| `messages.csv` | The test set (see below) |
| `results/scores.csv` | Every model's points and label for every message |

To re-run, from `sentiment-service/`:

1. Run `uv sync && uv run python scripts/fetch_models.py --all`.
2. Open the notebook with the `.venv` kernel and choose Run All.
3. To refresh the HTML copy, run `uv run jupyter nbconvert --to html bakeoff/bakeoff.ipynb`.

For slides, run `uv run jupyter nbconvert --to slides bakeoff/bakeoff.ipynb`.

## The test set: `messages.csv`

There are 40 made-up messages: 20 driver notes and 20 customer-service tickets.

| Column | Meaning |
|---|---|
| `id` | `d01`–`d20` are driver notes, `c01`–`c20` are customer tickets |
| `source` | `driver` or `customer` |
| `category` | `calm`, `factual`, `frustrated`, `angry`, `safety` (drivers), `urgent` (customers), or `tricky` |
| `trick` | What makes a message hard for a model: sarcasm, negation, mixed, shorthand, voice transcript, all caps, emoji, terse |
| `text` | The message |
| `expected_points` | **0–10, set before any model is run.** Claude drafted these using the guide below, and the user reviewed and corrected them. |
| `labeler_note` | Optional: why you gave that score, if it wasn't obvious |

## How to score

Give each message the points (0–10) its **tone** should add to the case's priority.

**Score how the writer sounds, not what went wrong.** The rules already add points for damage, lateness, deadlines and customer segment. So "Package received with two of the six boxes missing" is a bad problem written calmly, and it should score low.

| Points | The writer sounds… |
|---|---|
| 0 | Calm or positive |
| 1–2 | Neutral, just reporting facts |
| 3–4 | Mildly annoyed |
| 5–6 | Clearly frustrated |
| 7–8 | Angry, alarmed or pleading |
| 9–10 | Furious, threatening to leave, or scared and in danger |

**Tips**

- **Work down the `text` column without looking at `category`.** The category is there for the analysis afterwards, and it can bias your score. It's easiest to hide the `category` and `trick` columns while you score.
- Score whole numbers only.
- Don't change a score after the models have run. The scored file is committed on its own first, so git history shows the answer key came before the results.
