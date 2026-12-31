"""The library: only papers a person confirmed, with quotes checked against the PDF by the script itself."""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.library import LIBRARY_DIR, load_library
from scripts.add_library import main as add
from scripts.add_library import score

FIX = Path(__file__).parent / "fixtures"
PDF = FIX / "cite_demo.pdf"
URL = "https://example.org/paper"


def saved(tmp_path, **over) -> Path:
    spec = json.loads((FIX / "cite_demo.spec.json").read_text())
    values = {"params": {}, "initial": {}, "tEnd": 50}
    b = {"format": "specphys-bundle", "version": 1, "spec": spec, "original": None, "pins": [{"name": "slow", **values}],
         "paper": {"file_name": "x.pdf", "sha256": hashlib.sha256(PDF.read_bytes()).hexdigest()}, "extraction": {"model": "m"}, **over}
    f = tmp_path / "f.specphys.json"
    f.write_text(json.dumps(b))
    return f


def answers(*xs):
    it = iter(xs)
    return lambda _: next(it)


YES = ("y", "yes", "Y", "Djc", "a note")


def test_add_and_serve(tmp_path, monkeypatch, capsys):
    lib = tmp_path / "lib"
    assert add([str(saved(tmp_path)), str(PDF), "--url", URL, "--id", "demo"], ask=answers(*YES), folder=lib) == 0
    out = capsys.readouterr().out
    assert "Equations" in out and "Checks" in out and "Quotes found in the PDF: 8 of" in out
    entry = load_library(lib)["demo"]
    assert entry.checked_by == "Djc" and entry.note == "a note" and entry.pins[0].name == "slow" and entry.total > 0
    # The quotes were checked here, not copied from the file.
    assert any(p.citation and p.citation.check and p.citation.check.status == "verified" for p in entry.spec.parameters)

    monkeypatch.setattr(main, "LIBRARY", {"demo": entry})
    client = TestClient(main.app)
    assert client.get("/library").json()[0]["passed"] == entry.passed
    assert client.get("/library/demo").json()["url"] == URL
    assert client.get("/library/nope").status_code == 404


@pytest.mark.parametrize("n", [0, 1, 2])
def test_one_no_and_nothing_is_written(tmp_path, n):
    lib = tmp_path / "lib"
    said = ["y"] * n + ["no"]
    assert add([str(saved(tmp_path)), str(PDF), "--url", URL], ask=answers(*said), folder=lib) == 1
    assert not lib.exists()


def test_wrong_pdf_and_wrong_file_are_refused(tmp_path, capsys):
    f = saved(tmp_path, paper={"sha256": "0" * 64})
    assert add([str(f), str(PDF), "--url", URL], ask=answers(), folder=tmp_path) == 2
    assert "not the PDF this model was read from" in capsys.readouterr().out
    f.write_text((FIX / "cite_demo.spec.json").read_text())
    assert add([str(f), str(PDF), "--url", URL], ask=answers(), folder=tmp_path) == 2
    assert "Save file" in capsys.readouterr().out


def test_no_silent_overwrite_and_bad_link(tmp_path):
    lib = tmp_path / "lib"
    args = [str(saved(tmp_path)), str(PDF), "--url", URL, "--id", "demo"]
    assert add(args, ask=answers(*YES), folder=lib) == 0
    assert add(args, ask=answers(*YES), folder=lib) == 2
    assert add([*args, "--replace"], ask=answers(*YES), folder=lib) == 0
    bad = [a if a != URL else "javascript:alert(1)" for a in args]
    assert add([*bad, "--replace"], ask=answers(*YES), folder=lib) == 1


def test_damaged_entry_does_not_stop_the_site(tmp_path, capsys):
    (tmp_path / "x.json").write_text("{}")
    assert load_library(tmp_path) == {} and "skipped x.json" in capsys.readouterr().out


@pytest.mark.parametrize("name", sorted(p.stem for p in LIBRARY_DIR.glob("*.json")) or [None])
def test_every_entry_still_gives_the_score_it_shows(name):
    if name is None:
        pytest.skip("the library is empty")
    p = load_library()[name]
    assert score(p.spec)[:2] == (p.passed, p.total)
