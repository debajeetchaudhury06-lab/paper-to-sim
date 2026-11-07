from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.ask import ask
from app.extractor import ClaudeAPIError
from app.schemas import AskMessage


class FakeClient:
    def __init__(self, text="Because r controls the forcing."):
        self.calls = []
        self.text = text
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking="hmm"),
                SimpleNamespace(type="text", text=self.text),
            ],
            usage=SimpleNamespace(input_tokens=3000, output_tokens=120),
        )


def lorenz():
    return main_mod.EXAMPLES["lorenz1963"]


def test_context_has_current_numbers():
    c = FakeClient()
    res = ask(lorenz(), "why chaos?", {"r": 10.0}, {}, None, [], client=c, model="m")
    assert res.answer == "Because r controls the forcing."  # thinking block dropped
    system = c.calls[0]["system"]
    assert '"r": 10.0' in system  # the slider value the student is looking at
    assert "stable focus" in system  # fixed points at r = 10
    assert "checks_against_paper" in system
    assert c.calls[0]["messages"][-1] == {"role": "user", "content": "why chaos?"}


def test_history_is_passed_and_capped():
    c = FakeClient()
    hist = [AskMessage(role="user" if i % 2 == 0 else "assistant", content=f"m{i}") for i in range(14)]
    ask(lorenz(), "next?", {}, {}, None, hist, client=c, model="m")
    msgs = c.calls[0]["messages"]
    assert len(msgs) == 11 and msgs[0]["content"] == "m4"


def test_refused_paper_can_still_be_asked_about():
    c = FakeClient("It is a PDE.")
    from app.schemas import ModelSpec

    spec = ModelSpec.model_validate(
        {"title": "2D PDE paper", "extractable": False, "not_extractable_reason": "2D PDE", "confidence": {"level": "high"}}
    )
    res = ask(spec, "why no simulation?", {}, {}, None, [], client=c, model="m")
    assert res.answer == "It is a PDE." and "no model the app can simulate" in c.calls[0]["system"]


def test_bad_slider_values_do_not_crash():
    c = FakeClient()
    ask(lorenz(), "q", {}, {}, -5.0, [], client=c, model="m")  # t_end before t_start
    assert "simulation_error" in c.calls[0]["system"]


def test_missing_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ClaudeAPIError, match="ANTHROPIC_API_KEY"):
        ask(lorenz(), "q", {}, {}, None, [], model="m")


def test_endpoint(monkeypatch):
    http = TestClient(main_mod.app)
    real = ask
    monkeypatch.setattr(main_mod, "ask", lambda *a, **k: real(*a, client=FakeClient("ok"), model="m"))
    r = http.post("/ask", json={"spec": lorenz().model_dump(), "question": "what is sigma?", "params": {"r": 20}})
    assert r.status_code == 200 and r.json()["answer"] == "ok"
    r = http.post("/ask", json={"spec": lorenz().model_dump(), "question": "x" * 2000})
    assert r.status_code == 422
