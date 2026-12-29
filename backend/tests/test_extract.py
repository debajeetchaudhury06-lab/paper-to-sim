"""Extraction tests with the Claude client mocked out (free, offline)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.extractor import ExtractionError, extract_spec, tool_definition
from app.prompts import TOOL_NAME

FAKE_PDF = b"%PDF-1.4\n%fake test pdf\n"

GOOD_SPEC = {
    "title": "SIR model",
    "state_variables": [
        {"name": "S", "initial_value": 0.99},
        {"name": "I", "initial_value": 0.01},
        {"name": "R", "initial_value": 0.0},
    ],
    "parameters": [
        {"name": "beta", "default": 0.3, "min": 0.05, "max": 1.0},
        {"name": "gamma", "default": 0.1, "min": 0.01, "max": 0.5},
    ],
    "equations": [
        {"state": "S", "rhs": "-beta*S*I"},
        {"state": "I", "rhs": "beta*S*I - gamma*I"},
        {"state": "R", "rhs": "gamma*I"},
    ],
    "time_span": {"t_start": 0, "t_end": 160, "n_points": 800},
    "assumptions": [{"target": "population", "value": "normalised to 1", "reason": "paper uses fractions"}],
    "confidence": {"level": "high", "note": "clean"},
}

# Same spec but the I equation uses an undeclared symbol.
BAD_SPEC = {**GOOD_SPEC, "equations": [
    {"state": "S", "rhs": "-beta*S*I"},
    {"state": "I", "rhs": "beta*S*I - mu*I"},
    {"state": "R", "rhs": "gamma*I"},
]}

NOT_EXTRACTABLE = {
    "title": "Heat equation in a rod",
    "extractable": False,
    "not_extractable_reason": "Core model is a PDE",
    "confidence": {"level": "high"},
}


TEXT_ONLY = object()


class FakeMessages:
    def __init__(self, tool_inputs):
        self.tool_inputs = list(tool_inputs)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        tool_input = self.tool_inputs.pop(0)
        if tool_input is TEXT_ONLY:
            # Model answered in prose without calling the tool.
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="Here is the model...")],
                stop_reason="end_turn",
                usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
            )
        block = SimpleNamespace(type="tool_use", id=f"tu_{len(self.calls)}", name=TOOL_NAME, input=tool_input)
        return SimpleNamespace(
            content=[block],
            stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )


class FakeClient:
    def __init__(self, *tool_inputs):
        self.messages = FakeMessages(tool_inputs)


def test_good_spec_first_try():
    client = FakeClient(GOOD_SPEC)
    res = extract_spec(FAKE_PDF, client=client, model="test-model")
    assert res.attempts == 1
    assert res.spec.title == "SIR model"
    assert res.warnings == []
    call = client.messages.calls[0]
    assert call["tool_choice"] == {"type": "auto"}  # forced choice is rejected by newer models
    assert call["messages"][0]["content"][0]["type"] == "document"


def test_repair_loop_fixes_bad_spec():
    client = FakeClient(BAD_SPEC, GOOD_SPEC)
    res = extract_spec(FAKE_PDF, client=client, model="test-model")
    assert res.attempts == 2
    assert res.input_tokens == 2000
    # Second call must carry the error back as a tool_result.
    last_msg = client.messages.calls[1]["messages"][-1]
    result_block = last_msg["content"][0]
    assert result_block["type"] == "tool_result"
    assert result_block["is_error"] is True
    assert "unknown symbol 'mu'" in result_block["content"]


def test_gives_up_after_max_attempts():
    client = FakeClient(BAD_SPEC, BAD_SPEC, BAD_SPEC)
    with pytest.raises(ExtractionError) as info:
        extract_spec(FAKE_PDF, client=client, model="test-model")
    assert len(info.value.errors) == 3


def test_text_reply_is_nudged_to_call_tool():
    client = FakeClient(TEXT_ONLY, GOOD_SPEC)
    res = extract_spec(FAKE_PDF, client=client, model="test-model")
    assert res.attempts == 2
    nudge = client.messages.calls[1]["messages"][-1]
    assert nudge["role"] == "user" and TOOL_NAME in nudge["content"]


def test_text_then_bad_then_good():
    res = extract_spec(FAKE_PDF, client=FakeClient(TEXT_ONLY, BAD_SPEC, GOOD_SPEC), model="test-model")
    assert res.attempts == 3


def test_not_extractable_is_a_valid_result():
    res = extract_spec(FAKE_PDF, client=FakeClient(NOT_EXTRACTABLE), model="test-model")
    assert res.spec.extractable is False
    assert res.warnings == []


def test_blowup_becomes_warning_not_failure():
    blowup = {**GOOD_SPEC, "state_variables": [{"name": "x", "initial_value": 1.0}], "parameters": [],
              "equations": [{"state": "x", "rhs": "x^2"}], "time_span": {"t_start": 0, "t_end": 5}}
    res = extract_spec(FAKE_PDF, client=FakeClient(blowup, TEXT_ONLY), model="test-model")
    assert res.attempts == 2 and res.valid_on == 1  # asked once; no usable answer keeps the valid spec
    assert len(res.warnings) == 1


def test_rejects_non_pdf():
    with pytest.raises(ValueError, match="not a PDF"):
        extract_spec(b"hello", client=FakeClient(GOOD_SPEC), model="test-model")


def test_tool_schema_has_no_refs():
    schema = tool_definition()["input_schema"]
    assert "$defs" not in schema
    assert "$ref" not in str(schema)


# ---------- API ----------

http = TestClient(main_mod.app)


def test_extract_endpoint(monkeypatch):
    real = extract_spec
    monkeypatch.setattr(main_mod, "extract_spec", lambda data: real(data, client=FakeClient(GOOD_SPEC), model="m"))
    r = http.post("/extract", files={"file": ("paper.pdf", FAKE_PDF, "application/pdf")})
    assert r.status_code == 200
    body = r.json()
    assert body["spec"]["title"] == "SIR model"
    assert body["usage"] == {"input_tokens": 1000, "output_tokens": 200}


def test_extract_endpoint_rejects_non_pdf():
    r = http.post("/extract", files={"file": ("notes.txt", b"just text", "text/plain")})
    assert r.status_code == 400


def test_extract_endpoint_failed_extraction_is_422(monkeypatch):
    real = extract_spec
    monkeypatch.setattr(main_mod, "extract_spec", lambda data: real(data, client=FakeClient(BAD_SPEC, BAD_SPEC, BAD_SPEC), model="m"))
    r = http.post("/extract", files={"file": ("paper.pdf", FAKE_PDF, "application/pdf")})
    assert r.status_code == 422
    assert len(r.json()["detail"]["errors"]) == 3


# ---------- manual (Claude.ai) path ----------


def test_from_json_accepts_fenced_paste(tmp_path):
    import json

    from scripts.extract_cli import load_pasted_json, run_from_json

    f = tmp_path / "x.spec.json"
    f.write_text("Here you go:\n```json\n" + json.dumps(GOOD_SPEC) + "\n```\n")
    assert load_pasted_json(f)["title"] == "SIR model"
    assert run_from_json(f) == 0
    # File is rewritten as clean JSON without the fence.
    assert json.loads(f.read_text())["title"] == "SIR model"


def test_from_json_rejects_bad_spec(tmp_path):
    import json

    from scripts.extract_cli import run_from_json

    f = tmp_path / "bad.spec.json"
    f.write_text(json.dumps(BAD_SPEC))
    assert run_from_json(f) == 2


def test_chat_prompt_mentions_json_not_tool():
    from app.prompts import chat_prompt

    text = chat_prompt(tool_definition()["input_schema"])
    assert "```json" in text
    assert "through the submit_model_spec tool" not in text


def test_attempt_errors_reported_on_success():
    res = extract_spec(FAKE_PDF, client=FakeClient(TEXT_ONLY, BAD_SPEC, GOOD_SPEC), model="m")
    assert len(res.attempt_errors) == 2
    assert "without calling" in res.attempt_errors[0]
    assert "unknown symbol 'mu'" in res.attempt_errors[1]


def test_cli_save_fallback(tmp_path, capsys):
    from scripts.extract_cli import save_spec

    # A directory with the target's name makes the write fail for any user,
    # including root (which ignores read-only permissions).
    locked = tmp_path / "x.spec.json"
    locked.mkdir()
    out = save_spec(locked, '{"a": 1}')
    assert out is not None and out.name == "x.spec.recovered.json"
