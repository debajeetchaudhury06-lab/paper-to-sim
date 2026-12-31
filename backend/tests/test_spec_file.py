"""Models that come from a file are checked by the server before the app uses them."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import EXAMPLES, app

client = TestClient(app)
SKYDIVE = json.loads((Path(__file__).parent / "fixtures" / "skydive.spec.json").read_text())


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_every_demo_survives_a_round_trip(name):
    raw = EXAMPLES[name].model_dump(mode="json")
    r = client.post("/spec/check", json={"spec": raw})
    assert r.status_code == 200 and r.json()["spec"] == raw and r.json()["original"] is None


def test_original_is_checked_too():
    assert client.post("/spec/check", json={"spec": SKYDIVE, "original": SKYDIVE}).json()["original"]["title"] == SKYDIVE["title"]
    assert client.post("/spec/check", json={"spec": SKYDIVE, "original": {"title": "x"}}).status_code == 422


@pytest.mark.parametrize("change", [
    {"equations": [{"state": "nope", "rhs": "1"}]}, {"parameters": "none"}, {"state_variables": []}, {"confidence": None},
])
def test_broken_model_is_refused_with_the_place(change):
    r = client.post("/spec/check", json={"spec": {**SKYDIVE, **change}})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"][:2] == ["body", "spec"]
