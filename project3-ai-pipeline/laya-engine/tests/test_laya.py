"""Laya engine tests.

The ONNX test builds a *tiny synthetic* model + tokenizer with the same interface as the
real ModernBERT export (inputs input_ids/attention_mask -> logits[n, 2]), so the full
tokenize -> onnxruntime -> NLI-softmax path is exercised without downloading anything.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.backends import OnnxZeroShot
from app.config import Settings
from app.main import create_app


def mock_settings(**kw) -> Settings:
    s = Settings()
    object.__setattr__(s, "backend", "mock")
    for k, v in kw.items():
        object.__setattr__(s, k, v)
    return s


@pytest.fixture()
def client():
    app = create_app(mock_settings(), load_in_background=False)
    with TestClient(app) as c:
        yield c


def test_health_ready(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ready"


def test_predict_default_labels(client):
    r = client.post("/predict", json={"text": "How do I reset my password?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["label"] == "question"
    assert abs(sum(body["scores"].values()) - 1.0) < 1e-4
    assert list(body["scores"].values()) == sorted(body["scores"].values(), reverse=True)


def test_predict_custom_labels_and_multilabel(client):
    r = client.post("/predict", json={"text": "The app is broken and slow", "labels": ["complaint", "praise"],
                                      "multi_label": True})
    body = r.json()
    assert body["label"] == "complaint" and body["multi_label"] is True
    assert all(0 <= v <= 1 for v in body["scores"].values())


@pytest.mark.parametrize("payload,status", [
    ({"text": ""}, 422),
    ({"text": "x", "labels": []}, 422),
    ({"text": "x", "labels": [str(i) for i in range(50)]}, 422),
    ({"text": "x", "hypothesis_template": "no placeholder"}, 422),
])
def test_validation(client, payload, status):
    assert client.post("/predict", json=payload).status_code == status


def test_not_ready_returns_503():
    s = mock_settings()
    object.__setattr__(s, "backend", "does-not-exist")
    app = create_app(s, load_in_background=False)
    with TestClient(app) as c:
        assert c.get("/health").status_code == 503
        assert c.post("/predict", json={"text": "hi"}).status_code == 503


# --------------------------------------------------------------------------- ONNX path
def _build_tiny_model(model_dir: Path) -> None:
    import onnx
    from onnx import TensorProto, helper
    from tokenizers import Tokenizer, models, pre_tokenizers, processors

    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "this", "text", "is", "about", "sports", "cooking",
             "football", "match", "recipe", "."]
    vocab = {w: i for i, w in enumerate(words)}
    tok = Tokenizer(models.WordLevel(vocab=vocab, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", pair="[CLS] $A [SEP] $B:1 [SEP]:1",
        special_tokens=[("[CLS]", 2), ("[SEP]", 3)])
    tok.save(str(model_dir / "tokenizer.json"))
    (model_dir / "config.json").write_text(json.dumps(
        {"id2label": {"0": "entailment", "1": "not_entailment"}, "pad_token_id": 0}))

    # logits[:,0] = 0.1 * sum(input_ids * mask) ; logits[:,1] = 0  (higher ids -> more "entailment")
    nodes = [
        helper.make_node("Mul", ["input_ids", "attention_mask"], ["masked"]),
        helper.make_node("Cast", ["masked"], ["masked_f"], to=TensorProto.FLOAT),
        helper.make_node("ReduceSum", ["masked_f", "axes"], ["s"], keepdims=1),
        helper.make_node("Mul", ["s", "scale"], ["ent"]),
        helper.make_node("Mul", ["s", "zero"], ["not_ent"]),
        helper.make_node("Concat", ["ent", "not_ent"], ["logits"], axis=1),
    ]
    graph = helper.make_graph(
        nodes, "tiny",
        [helper.make_tensor_value_info("input_ids", TensorProto.INT64, ["n", "s"]),
         helper.make_tensor_value_info("attention_mask", TensorProto.INT64, ["n", "s"])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["n", 2])],
        initializer=[helper.make_tensor("axes", TensorProto.INT64, [1], [1]),
                     helper.make_tensor("scale", TensorProto.FLOAT, [], [0.1]),
                     helper.make_tensor("zero", TensorProto.FLOAT, [], [0.0])])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    (model_dir / "onnx").mkdir()
    onnx.save(model, str(model_dir / "onnx" / "model_quantized.onnx"))


def test_onnx_backend_with_synthetic_model(tmp_path):
    _build_tiny_model(tmp_path)
    be = OnnxZeroShot(tmp_path, "onnx/model_quantized.onnx", max_length=32, threads=1)
    tmpl = "This text is about {}."
    single = be.predict("football match", ["sports", "cooking"], tmpl, multi_label=False)
    assert set(single) == {"sports", "cooking"}
    assert abs(sum(single.values()) - 1) < 1e-6
    # "cooking" has id 9 > "sports" id 8 -> synthetic model favours cooking; proves wiring is correct
    assert single["cooking"] > single["sports"]
    multi = be.predict("football match", ["sports", "cooking"], tmpl, multi_label=True)
    assert all(0.5 < v <= 1 for v in multi.values())  # sigmoid-like entail-vs-not per label
    # truncation keeps the hypothesis intact even for very long input
    long = be.predict("football " * 500, ["sports"], tmpl, multi_label=False)
    assert long["sports"] == pytest.approx(1.0)  # single label -> entail-vs-not softmax
    encs = be.tokenizer.encode_batch([("football " * 500, tmpl.format("sports"))])
    assert len(encs[0].ids) == 32 and be.tokenizer.decode(encs[0].ids).endswith("about sports . [SEP]")
    assert np.isfinite(list(single.values())).all()


def test_onnx_backend_served_via_api(tmp_path):
    repo = "test/tiny"
    cache = tmp_path / repo.replace("/", "__")
    cache.mkdir()
    _build_tiny_model(cache)
    s = Settings()
    for k, v in {"backend": "onnx", "model_dir": str(tmp_path), "model_repo": repo,
                 "hf_endpoint": "http://127.0.0.1:9"}.items():  # unreachable: must use cache
        object.__setattr__(s, k, v)
    with TestClient(create_app(s, load_in_background=False)) as c:
        assert c.get("/health").status_code == 200
        r = c.post("/predict", json={"text": "recipe", "labels": ["sports", "cooking"]})
        assert r.status_code == 200 and r.json()["model"].startswith("onnx:")


def test_download_falls_back_to_mirror(tmp_path, monkeypatch):
    """#5: when the primary endpoint is down, the mirror (same path layout) is used."""
    import httpx
    from app import download

    seen = []

    def fake_stream(method, url, **kw):
        seen.append(url)
        if url.startswith("https://primary"):
            raise httpx.ConnectError("down")
        return _Ctx(b"weights")

    class _Ctx:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass
        def iter_bytes(self, n): yield self.body

    monkeypatch.setattr(download.httpx, "stream", fake_stream)
    download.ensure_files("org/model", ["a.bin"], tmp_path, revision="abc", endpoint="https://primary",
                          fallback_endpoint="https://mirror/", attempts=1)
    assert (tmp_path / "a.bin").read_bytes() == b"weights"
    assert seen == ["https://primary/org/model/resolve/abc/a.bin", "https://mirror/org/model/resolve/abc/a.bin"]
