"""Repair loop stress test: ten broken specs. Each must be reported completely, briefly and in a way that
can be acted on, and each must be repairable with one small patch."""

import copy
from types import SimpleNamespace

import anthropic
import httpx
import pytest
import sympy as sp

from app.extractor import ExtractionError, extract_spec
from app.main import EXAMPLES
from app.parser import make_symbols, parse_equation
from app.prompts import PATCH_NAME, repair_prompt
from app.repair import apply_patch, error_text, find_errors
from tests.test_extract import BAD_SPEC, FAKE_PDF, GOOD_SPEC, TEXT_ONLY, FakeMessages

BASE = {k: EXAMPLES[k].model_dump(mode="json") for k in ("lorenz1963", "heat_equation", "kuramoto", "mackey_glass", "hydrogen")}


def broken(name, *edits):
    d = copy.deepcopy(BASE[name])
    return apply_patch(d, [dict(zip(("path", "value"), e)) if len(e) == 2 else {"path": e[0], "remove": True} for e in edits])


# name, base, what is wrong, words the message must contain, the patch that repairs it
CASES = [
    ("unclosed bracket", "lorenz1963", [("equations[0].rhs", "sigma*(Y - X")],
     ["equations[0].rhs", "never closed"], [("equations[0].rhs", "sigma*(Y - X)")]),
    ("forbidden function", "lorenz1963", [("equations[1].rhs", "gammaln(X)")],
     ["equations[1].rhs", "'gammaln' is not allowed", "sqrt"], [("equations[1].rhs", "-X*Z + r*X - Y")]),
    ("undeclared symbol", "lorenz1963", [("equations[0].rhs", "sigmaa*(Y - X)")],
     ["unknown symbol 'sigmaa'", "did you mean 'sigma'"], [("equations[0].rhs", "sigma*(Y - X)")]),
    ("missing initial value", "lorenz1963", [("state_variables[2].initial_value",)],
     ["state_variables[2].initial_value", "missing", "assumptions"], [("state_variables[2].initial_value", 0)]),
    ("missing equation", "lorenz1963", [("equations[2]",)],
     ["no equation for state 'Z'"], [("equations[2]", {"state": "Z", "rhs": "X*Y - b*Z"})]),
    ("third space derivative", "heat_equation", [("pde.equations[0].rhs", "-u_xxx")],
     ["above 2nd order", "extractable=false"], [("extractable", False), ("not_extractable_reason", "needs u_xxx")]),
    ("range excludes the default", "lorenz1963", [("parameters[0].min", 20)],
     ["parameters[0]", "20", "min or max"], [("parameters[0].min", 1)]),
    ("three faults at once", "lorenz1963",
     [("parameters[0].min", 20), ("equations[0].rhs", "gammaln(X)"), ("equations[1].rhs", "foo*X - Y - X*Z")],
     ["parameters[0]", "gammaln", "'foo'"],
     [("parameters[0].min", 1), ("equations[0].rhs", "sigma*(Y - X)"), ("equations[1].rhs", "r*X - Y - X*Z")]),
]


class Script(FakeMessages):
    """FakeMessages whose replies can also be patches: ("patch", edits)."""

    def create(self, **kw):
        kw = {**kw, "messages": copy.deepcopy(kw["messages"])}
        reply = self.tool_inputs[0]
        if isinstance(reply, Exception):
            self.tool_inputs.pop(0)
            raise reply
        if isinstance(reply, tuple):
            self.tool_inputs[0] = {"edits": [{"path": e[0], "value": e[1]} for e in reply[1]]}
            out = super().create(**kw)
            out.content[0].name = PATCH_NAME
            return out
        return super().create(**kw)


def client(*replies):
    return SimpleNamespace(messages=Script(replies))


@pytest.mark.parametrize("name,base,faults,words,patch", CASES, ids=[c[0] for c in CASES])
def test_broken_spec_is_explained_and_repaired_in_one_retry(name, base, faults, words, patch):
    c = client(broken(base, *faults), ("patch", patch))
    res = extract_spec(FAKE_PDF, client=c, model="m")
    assert res.attempts == 2 and res.valid_on == 2
    message = c.messages.calls[1]["messages"][-1]["content"][0]["content"]
    for w in words:
        assert w in message, message
    assert len(message.split()) < 120, message
    assert "pydantic" not in message.lower() and "Value error" not in message
    if name != "third space derivative":
        syms = make_symbols(["t", "X", "Y", "Z", "sigma", "r", "b"])
        for got, want in zip(res.spec.equations, BASE[base]["equations"], strict=True):
            assert sp.simplify(parse_equation(got.rhs, syms) - parse_equation(want["rhs"], syms)) == 0


def test_unit_mismatch_is_a_warning_not_a_retry():
    d = broken("lorenz1963", ("parameters[0].units", "kg"))
    res = extract_spec(FAKE_PDF, client=client(d), model="m")
    assert res.attempts == 1 and any("unit check" in w for w in res.warnings)


BLOWUP = {**GOOD_SPEC, "state_variables": [{"name": "x", "initial_value": 1.0}], "parameters": [],
          "equations": [{"state": "x", "rhs": "x^2"}], "time_span": {"t_start": 0, "t_end": 5}, "assumptions": []}


def test_blowup_is_questioned_once():
    # a real sign error: Claude corrects it
    c = client(BLOWUP, ("patch", [("equations[0].rhs", "-x^2")]))
    res = extract_spec(FAKE_PDF, client=c, model="m")
    assert res.attempts == 2 and res.valid_on == 1 and res.warnings == [] and res.spec.equations[0].rhs == "-x^2"
    assert "test run" in c.messages.calls[1]["messages"][-1]["content"][0]["content"]
    # the paper's model really does it: Claude confirms, and the user still sees the warning
    res = extract_spec(FAKE_PDF, client=client(BLOWUP, ("patch", [])), model="m")
    assert res.attempts == 2 and res.spec.equations[0].rhs == "x^2" and len(res.warnings) == 1


@pytest.mark.parametrize("second", [
    TEXT_ONLY, ("patch", [("equations[0].rhs", "foo(x)")]), ("patch", [("nowhere.at[3].all", 1)]), {"title": "?"},
    anthropic.APIConnectionError(request=httpx.Request("POST", "http://x")),
], ids=["prose", "breaks it", "bad path", "bad resubmit", "network"])
def test_a_valid_spec_is_never_lost(second):
    res = extract_spec(FAKE_PDF, client=client(BLOWUP, second), model="m")
    assert res.spec.equations[0].rhs == "x^2" and res.valid_on == 1


def test_still_three_calls_at_most():
    c = client(BAD_SPEC, ("patch", [("equations[1].rhs", "nope*I")]), ("patch", [("bad path!", 1)]))
    with pytest.raises(ExtractionError) as info:
        extract_spec(FAKE_PDF, client=c, model="m")
    assert len(info.value.errors) == 3 and "nope" in info.value.errors[1] and "not a path" in info.value.errors[2]


def test_patches_build_on_each_other():
    d = broken("lorenz1963", ("equations[0].rhs", "gammaln(X)"), ("equations[1].rhs", "foo*X"))
    c = client(d, ("patch", [("equations[0].rhs", "sigma*(Y - X)")]), ("patch", [("equations[1].rhs", "r*X - Y - X*Z")]))
    res = extract_spec(FAKE_PDF, client=c, model="m")
    assert res.attempts == 3 and res.spec.equations[0].rhs == "sigma*(Y - X)" and res.spec.equations[1].rhs == "r*X - Y - X*Z"


def test_several_patches_in_one_reply():
    d = broken("lorenz1963", ("equations[0].rhs", "gammaln(X)"), ("equations[1].rhs", "foo*X"))
    c = client(d, ("patch", [("equations[0].rhs", "sigma*(Y - X)")]))
    real = c.messages.create

    def create(**kw):
        out = real(**kw)
        if len(c.messages.calls) == 2:
            out.content.append(SimpleNamespace(type="tool_use", id="second", name=PATCH_NAME, input={
                "edits": [{"path": "equations[1].rhs", "value": "bar*X"}]}))
        return out

    c.messages.create = create
    c.messages.tool_inputs.append(("patch", [("equations[1].rhs", "r*X - Y - X*Z")]))
    res = extract_spec(FAKE_PDF, client=c, model="m")
    assert res.spec.equations[0].rhs == "sigma*(Y - X)"  # both patches of the second reply were used
    answers = c.messages.calls[2]["messages"][-1]["content"]
    assert [a["tool_use_id"] for a in answers] == ["tu_2", "second"] and "'bar'" in answers[-1]["content"]


def test_bad_check_does_not_cost_a_retry():
    d = broken("lorenz1963", ("validation_targets[0].expression", "Zed"))
    res = extract_spec(FAKE_PDF, client=client(d), model="m")
    assert res.attempts == 1 and any("check cannot be used" in w for w in res.warnings)


def test_truncated_answer_asks_for_a_shorter_full_spec():
    c = client({"title": "cut"}, GOOD_SPEC)
    real = c.messages.create

    def create(**kw):
        out = real(**kw)
        if len(c.messages.calls) == 1:
            out.stop_reason = "max_tokens"
        return out

    c.messages.create = create
    assert extract_spec(FAKE_PDF, client=c, model="m").attempts == 2
    message = c.messages.calls[1]["messages"][-1]["content"][0]["content"]
    assert "length limit" in message and "complete spec" in message and PATCH_NAME not in message


# ---- the scan itself -----------------------------------------------------------------------


def test_every_demo_is_clean():
    for name, spec in EXAMPLES.items():
        valid, errors, soft = find_errors(spec.model_dump(mode="json"))
        assert valid is not None and not errors and not soft, (name, errors, soft)


@pytest.mark.parametrize("base,edit,word", [
    ("kuramoto", ("network.equations[0].rhs", "omega[i] + K*sin(theta)"), "one value per node"),
    ("kuramoto", ("network.observables[0].expression", "mean(i, theta[j])"), "observables[0].expression"),
    ("mackey_glass", ("equations[0].rhs", "beta*lag(x)"), "lag(state, delay)"),
    ("hydrogen", ("eigen.A[0].coef", "1/q"), "unknown symbol 'q'"),
    ("heat_equation", ("pde.fields[0].initial", "sin(3*z)"), "unknown symbol 'z'"),
])
def test_other_kinds_name_the_place_once(base, edit, word):
    _, errors, _ = find_errors(broken(base, edit))
    text = error_text(errors)
    assert word in text and len(errors) == 1, text


def test_incomplete_names_do_not_cause_false_alarms():
    _, errors, _ = find_errors(broken("lorenz1963", ("parameters[0].name",)))
    assert [e.path for e in errors] == ["parameters[0].name"]  # not also "unknown symbol sigma"


@pytest.mark.parametrize("raw", [None, [], "x", {}, {"equations": 5}, {"title": "t", "kind": "network", "network": 3},
                                 {"title": "t", "state_variables": [None, 3], "equations": [None], "parameters": {"a": 1}}])
def test_garbage_is_reported_not_raised(raw):
    spec, errors, _ = find_errors(raw)
    assert spec is None and errors


def test_long_lists_are_cut():
    d = broken("lorenz1963", ("parameters", [{"name": f"p{i}"} for i in range(40)]))
    message = repair_prompt(error_text(find_errors(d)[1]))
    assert "more" in message and len(message.split()) < 220


# ---- patches ---------------------------------------------------------------------------------


def test_patch_rules():
    raw = {"a": [{"x": 1}, {"x": 2}, {"x": 3}], "b": {"c": 1}}
    out = apply_patch(raw, [{"path": "a[0]", "remove": True}, {"path": "a[2].x", "value": 9}, {"path": "b.c", "value": [1]}, {"path": "new", "value": "z"}])
    assert out == {"a": [{"x": 2}, {"x": 9}], "b": {"c": [1]}, "new": "z"}
    assert raw["a"][0] == {"x": 1}  # the original is untouched
    assert apply_patch(raw, [{"path": "a[3]", "value": 4}])["a"][-1] == 4
    for bad in ([{"path": "a[9]", "value": 1}], [{"path": "a.x", "value": 1}], [{"path": "", "value": 1}], [{"value": 1}], "x",
                [{"path": "b.c"}], [{"path": "b[0]", "value": 1}], [{"path": "__class__.x", "value": 1}], [{"path": "a", "value": 1}] * 31):
        with pytest.raises(ValueError):
            apply_patch(raw, bad)


def test_patched_values_go_through_the_whitelist():
    c = client(BAD_SPEC, *[("patch", [("equations[1].rhs", "__import__('os').system('ls')")])] * 2)
    with pytest.raises(ExtractionError):
        extract_spec(FAKE_PDF, client=c, model="m")


def test_cached_tokens_are_counted():
    c = client(GOOD_SPEC)
    real = c.messages.create

    def create(**kw):
        out = real(**kw)
        out.usage.cache_read_input_tokens, out.usage.cache_creation_input_tokens = 500, None
        return out

    c.messages.create = create
    res = extract_spec(FAKE_PDF, client=c, model="m", cache_instructions=True)
    assert res.input_tokens == 1500
    assert c.messages.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
