"""Loading and running the sentiment models listed in models.json.

Each model is an 8-bit ONNX file plus its Hugging Face tokenizer. No PyTorch: ONNX Runtime
runs the model and the `tokenizers` library turns text into token ids. The bake-off notebook
imports this module, so it measures exactly what the service runs.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "models.json"
DEFAULT_MODELS_DIR = ROOT / "models"
MAX_TOKENS = 512  # the models' position limit


def load_catalog(path: Path = CATALOG_PATH) -> dict:
    return json.loads(path.read_text())


@dataclass(frozen=True)
class Result:
    model: str
    negativity: float  # 0 = not negative at all, 1 = as negative as the model can say
    label: str  # the single most likely label
    scores: dict[str, float]  # every label's probability, summing to 1


def negativity(scores: dict[str, float], negative_labels: list[str]) -> float:
    """Total probability of the labels that count as negative, capped at 1."""
    return min(1.0, sum(scores[label] for label in negative_labels))


def softmax(logits: np.ndarray) -> np.ndarray:
    shifted = np.exp(logits - logits.max())
    return shifted / shifted.sum()


_MENTION = re.compile(r"(?<!\S)@\S+")
_LINK = re.compile(r"(?<!\S)http\S*")


def preprocess_twitter(text: str) -> str:
    """The cleanup the cardiffnlp model card asks for: hide user names and links."""
    return _LINK.sub("http", _MENTION.sub("@user", text))


PREPROCESSORS = {None: lambda text: text, "twitter": preprocess_twitter}


class SentimentModel:
    def __init__(self, name: str, spec: dict, models_dir: Path = DEFAULT_MODELS_DIR, threads: int = 1):
        folder = models_dir / name
        if not (folder / "model.onnx").exists():
            raise FileNotFoundError(f"{folder}/model.onnx is missing; run: uv run python scripts/fetch_models.py {name}")
        self.name = name
        self.labels: list[str] = spec["labels"]
        self.negative_labels: list[str] = spec["negative_labels"]
        self._preprocess = PREPROCESSORS[spec["preprocess"]]

        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.no_padding()

        options = ort.SessionOptions()
        options.intra_op_num_threads = threads  # one vCPU on Cloud Run; requests run side by side instead
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}

        config = json.loads((folder / "config.json").read_text())
        order = [config["id2label"][str(i)] for i in range(len(config["id2label"]))]
        if order != self.labels:
            raise ValueError(f"{name}: labels in models.json {self.labels} don't match the model's {order}")

    def analyze(self, text: str) -> Result:
        encoding = self._tokenizer.encode(self._preprocess(text))
        feed = {
            "input_ids": np.array([encoding.ids], dtype=np.int64),
            "attention_mask": np.array([encoding.attention_mask], dtype=np.int64),
        }
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.array([encoding.type_ids], dtype=np.int64)
        (logits,) = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})
        probabilities = softmax(logits[0].astype(np.float64))
        scores = {label: float(p) for label, p in zip(self.labels, probabilities)}
        return Result(
            model=self.name,
            negativity=negativity(scores, self.negative_labels),
            label=max(scores, key=scores.get),
            scores=scores,
        )


def load_models(names: list[str], models_dir: Path = DEFAULT_MODELS_DIR, threads: int = 1) -> dict[str, SentimentModel]:
    catalog = load_catalog()
    unknown = [n for n in names if n not in catalog]
    if unknown:
        raise ValueError(f"unknown model(s) {unknown}; known: {list(catalog)}")
    return {name: SentimentModel(name, catalog[name], models_dir, threads) for name in names}
