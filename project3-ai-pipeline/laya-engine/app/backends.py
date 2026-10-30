"""Zero-shot classification backends.

``OnnxZeroShot``  - ModernBERT NLI model (MoritzLaurer/ModernBERT-*-zeroshot-v2.0)
                    running on onnxruntime with int8 weights. Each candidate label is
                    turned into a hypothesis ("This text is about {label}.") and the
                    model scores entailment. Same maths as the HF zero-shot pipeline.
``MockZeroShot``  - deterministic keyword scorer, no model download; for tests and
                    for quick local smoke-runs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Protocol

import numpy as np


class Backend(Protocol):
    name: str

    def predict(self, text: str, labels: list[str], template: str, multi_label: bool) -> dict[str, float]:
        ...


def _softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    x = x - np.max(x, axis=axis, keepdims=True)
    e = np.exp(x)
    return e / np.sum(e, axis=axis, keepdims=True)


class OnnxZeroShot:
    def __init__(self, model_dir: Path, onnx_file: str, max_length: int = 512, threads: int = 1,
                 name: str = "onnx"):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.name = name
        cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        id2label = {int(k): str(v).lower() for k, v in cfg.get("id2label", {}).items()}
        if not id2label:
            raise ValueError("config.json has no id2label mapping")
        self.entail_idx = next((i for i, l in id2label.items() if l.startswith("entail")), 0)
        self.contra_idx = next(
            (i for i, l in id2label.items() if l.startswith("contradiction") or l.startswith("not_entail")),
            next(i for i in id2label if i != self.entail_idx),
        )

        tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        pad_id = cfg.get("pad_token_id")
        if pad_id is None:
            pad_id = tok.token_to_id("[PAD]") or 0
        pad_token = tok.id_to_token(pad_id) or "[PAD]"
        # Truncate only the input text, never the hypothesis.
        tok.enable_truncation(max_length=max_length, strategy="only_first")
        tok.enable_padding(pad_id=pad_id, pad_token=pad_token)
        self.tokenizer = tok

        so = ort.SessionOptions()
        so.intra_op_num_threads = max(1, threads)
        so.inter_op_num_threads = 1
        so.enable_cpu_mem_arena = False  # keeps RSS low / predictable under the 550M cap
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(str(model_dir / onnx_file), sess_options=so,
                                            providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.session.get_inputs()}

    def predict(self, text: str, labels: list[str], template: str, multi_label: bool) -> dict[str, float]:
        encs = self.tokenizer.encode_batch([(text, template.format(label)) for label in labels])
        feeds: dict[str, np.ndarray] = {}
        if "input_ids" in self.input_names:
            feeds["input_ids"] = np.array([e.ids for e in encs], dtype=np.int64)
        if "attention_mask" in self.input_names:
            feeds["attention_mask"] = np.array([e.attention_mask for e in encs], dtype=np.int64)
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = np.array([e.type_ids for e in encs], dtype=np.int64)
        logits = np.asarray(self.session.run(None, feeds)[0], dtype=np.float64)  # (n_labels, n_classes)

        if multi_label or len(labels) == 1:
            pair = logits[:, [self.entail_idx, self.contra_idx]]
            probs = _softmax(pair, axis=1)[:, 0]
        else:
            probs = _softmax(logits[:, self.entail_idx], axis=0)
        return {label: float(p) for label, p in zip(labels, probs)}


class MockZeroShot:
    name = "mock"
    _word = re.compile(r"[a-z0-9]+")
    # A few hints so the mock gives sensible answers for the default label set.
    _hints = {
        "question": {"what", "how", "why", "when", "where", "who", "which", "can", "does", "is"},
        "complaint": {"broken", "bad", "terrible", "angry", "not", "never", "worst", "refund", "slow", "problem"},
        "request": {"please", "need", "want", "could", "send", "give", "add", "change", "make"},
        "feedback": {"great", "love", "like", "suggest", "thanks", "good", "nice", "improve"},
        # labels from the UI spec
        "monument": {"monument", "statue", "palace", "church", "tower", "castle", "historic", "memorial", "built"},
        "sight": {"sight", "see", "visit", "view", "attraction", "canal", "square", "tour", "where"},
        "art": {"art", "museum", "painting", "gallery", "rembrandt", "gogh", "vermeer", "watch", "exhibition"},
    }

    def predict(self, text: str, labels: list[str], template: str, multi_label: bool) -> dict[str, float]:
        words = set(self._word.findall(text.lower()))
        raw = []
        for label in labels:
            label_words = set(self._word.findall(label.lower())) | self._hints.get(label.lower(), set())
            raw.append(float(len(words & label_words)))
        arr = np.array(raw) * 1.5
        if "?" in text and "question" in [l.lower() for l in labels]:
            arr[[l.lower() for l in labels].index("question")] += 2.0
        probs = 1 / (1 + np.exp(-(arr - 1.0))) if multi_label else _softmax(arr)
        return {label: float(p) for label, p in zip(labels, probs)}
