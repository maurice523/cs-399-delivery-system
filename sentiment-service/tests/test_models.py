import math

import numpy as np
import pytest

from sentiment_service.models import (
    DEFAULT_MODELS_DIR,
    SentimentModel,
    load_catalog,
    negativity,
    preprocess_twitter,
    softmax,
)

CATALOG = load_catalog()


def downloaded(name: str) -> bool:
    return (DEFAULT_MODELS_DIR / name / "model.onnx").exists()


# --- Plain functions -----------------------------------------------------------


def test_negativity_cardiff_is_the_negative_probability():
    scores = {"negative": 0.7, "neutral": 0.2, "positive": 0.1}
    assert negativity(scores, CATALOG["cardiff"]["negative_labels"]) == pytest.approx(0.7)


def test_negativity_emotion_adds_the_negative_emotions():
    scores = {"anger": 0.3, "disgust": 0.1, "fear": 0.2, "joy": 0.05, "neutral": 0.2, "sadness": 0.1, "surprise": 0.05}
    assert negativity(scores, CATALOG["emotion"]["negative_labels"]) == pytest.approx(0.7)


def test_negativity_is_capped_at_one():
    assert negativity({"a": 0.6, "b": 0.6}, ["a", "b"]) == 1.0


def test_softmax_sums_to_one_and_keeps_order():
    p = softmax(np.array([2.0, 1.0, 0.1]))
    assert math.isclose(p.sum(), 1.0)
    assert list(np.argsort(p)) == [2, 1, 0]


def test_softmax_handles_large_logits():
    assert np.isfinite(softmax(np.array([1000.0, 999.0]))).all()


def test_preprocess_twitter_hides_users_and_links():
    assert preprocess_twitter("@dispatch see https://x.y/z now") == "@user see http now"
    assert preprocess_twitter("email me at a@b.com") == "email me at a@b.com"  # not a mention


def test_catalog_negative_labels_are_real_labels():
    for name, spec in CATALOG.items():
        assert set(spec["negative_labels"]) <= set(spec["labels"]), name


def test_only_the_bakeoff_winner_ships():
    assert [n for n, s in CATALOG.items() if s["ship"]] == ["cardiff"]


# --- Real models (skipped until fetch_models.py has run) ------------------------


@pytest.mark.parametrize("name", list(CATALOG))
def test_real_model_returns_a_probability_for_every_label(name):
    if not downloaded(name):
        pytest.skip(f"{name} not downloaded")
    result = SentimentModel(name, CATALOG[name]).analyze("Third time asking, where is my order?? This is unacceptable.")
    assert set(result.scores) == set(CATALOG[name]["labels"])
    assert math.isclose(sum(result.scores.values()), 1.0, abs_tol=1e-6)
    assert result.label == max(result.scores, key=result.scores.get)
    assert 0.0 <= result.negativity <= 1.0
    assert result.negativity > 0.5  # every model should find this one negative


@pytest.mark.parametrize("name", ["cardiff", "emotion"])
def test_real_model_finds_a_thank_you_not_negative(name):
    if not downloaded(name):
        pytest.skip(f"{name} not downloaded")
    assert SentimentModel(name, CATALOG[name]).analyze("Thanks so much, the driver was great!").negativity < 0.2


def test_real_model_handles_text_past_the_token_limit():
    if not downloaded("cardiff"):
        pytest.skip("cardiff not downloaded")
    result = SentimentModel("cardiff", CATALOG["cardiff"]).analyze("where is my order " * 400)
    assert 0.0 <= result.negativity <= 1.0


def test_label_order_mismatch_is_caught(tmp_path):
    if not downloaded("cardiff"):
        pytest.skip("cardiff not downloaded")
    wrong = {**CATALOG["cardiff"], "labels": ["positive", "neutral", "negative"]}
    with pytest.raises(ValueError, match="don't match"):
        SentimentModel("cardiff", wrong)


def test_missing_model_files_explain_how_to_fetch(tmp_path):
    with pytest.raises(FileNotFoundError, match="fetch_models.py cardiff"):
        SentimentModel("cardiff", CATALOG["cardiff"], models_dir=tmp_path)
