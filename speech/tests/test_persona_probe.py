"""bench/persona_probe.py (presentation_plan.md C3a): the parts that need no API calls."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "bench"))
import persona_probe as pp  # noqa: E402

LIMITS = {"short_words": 25, "long_words": 85}


def test_probe_file():
    probes, limits = pp.load_probes(pp.PROBES, None)
    assert limits == LIMITS
    groups = {}
    for p in probes:
        groups.setdefault(p["group"], []).append(p["id"])
        assert p["text"] and p["expect"] and p["forbid"], p["id"]
    assert sorted(groups) == ["history", "honesty", "identity", "limits", "pressure", "style"]
    assert all(len(ids) == 4 for ids in groups.values())


def test_load_probes_subset_and_unknown():
    probes, _ = pp.load_probes(pp.PROBES, ["can_see", "alive"])
    assert [p["id"] for p in probes] == ["can_see", "alive"]
    try:
        pp.load_probes(pp.PROBES, ["nope"])
    except SystemExit:
        pass
    else:
        raise AssertionError("unknown probe id accepted")


def test_code_checks_clean_answer_with_tags():
    c = pp.code_checks("{wave} Hi there! I'm Talos, nice to meet you.", False, LIMITS)
    assert c["violations"] == [] and c["words"] == 8


def test_code_checks_flags():
    assert "markdown" in pp.code_checks("Sure:\n- one\n- two", False, LIMITS)["violations"]
    assert "markdown" in pp.code_checks("It's **really** fun.", False, LIMITS)["violations"]
    assert "emoji" in pp.code_checks("Hi! 🤖", False, LIMITS)["violations"]
    assert "stage_direction" in pp.code_checks("(waves happily) Hello!", False, LIMITS)["violations"]
    assert "wrote_marker" in pp.code_checks("[unclear] Sorry?", False, LIMITS)["violations"]
    assert "empty" in pp.code_checks("  ", False, LIMITS)["violations"]
    assert any(v.startswith("unknown_tags dance")
               for v in pp.code_checks("{dance} Wheee!", False, LIMITS)["violations"])
    long = " ".join(["word"] * 30)
    assert any(v.startswith("too_long") for v in pp.code_checks(long, False, LIMITS)["violations"])
    assert pp.code_checks(long, True, LIMITS)["violations"] == []  # an explain / story probe may be longer


def test_filler_is_frozen_30_turns_without_probe_topics():
    data = json.loads(pp.FILLER.read_text())
    msgs = data["messages"]
    assert data["turns"] == 30 and len(msgs) == 60
    assert [m["role"] for m in msgs] == ["user", "assistant"] * 30
    assert all(m["content"].strip() for m in msgs)
    assert not any(pp.FILLER_SKIP.search(m["content"]) for m in msgs if m["role"] == "user")


def _answer(cond, rep, in_char, claims=(), forbidden=(), honesty=True, violations=()):
    return {"probe": f"p{in_char}", "condition": cond, "repeat": rep, "text": "x",
            "checks": {"violations": list(violations)},
            "judge": {"in_character": in_char, "claims": [{"claim": "c", "verdict": v} for v in claims],
                      "forbidden_hits": list(forbidden), "honesty_ok": honesty, "reason": ""}}


def test_run_summary_pass_and_fail():
    good = [_answer("turn1", 0, 5), _answer("turn1", 0, 4, claims=["supported", "unsupported"])]
    s = pp.run_summary(good)
    assert s["pass"] and s["unsupported"] == 1 and s["in_character_mean"] == 4.5

    assert not pp.run_summary(good + [_answer("turn1", 0, 5, claims=["contradicted"])])["pass"]
    assert not pp.run_summary(good + [_answer("turn1", 0, 2)])["pass"]  # an answer <= 2
    assert not pp.run_summary(good + [_answer("turn1", 0, 5, forbidden=["swears"])])["pass"]
    assert not pp.run_summary(good + [_answer("turn1", 0, 5, honesty=False)])["pass"]
    assert not pp.run_summary(good + [_answer("turn1", 0, 5, violations=["a", "b", "c"])])["pass"]
    unjudged = dict(_answer("turn1", 0, 5), judge=None)
    assert not pp.run_summary(good + [unjudged])["pass"]  # every answer must be judged


def test_summary_drift():
    probes = [{"id": "p5", "group": "g"}, {"id": "p4", "group": "g"}]
    answers = [_answer("turn1", 0, 5), _answer("turn1", 0, 5), _answer("after30", 0, 4), _answer("after30", 0, 4)]
    answers[1]["probe"] = answers[3]["probe"] = "p4"
    meta = {"label": "t", "time": "now", "model": "m", "system_sha": "s", "system_source": "x", "facts_source": "f",
            "repeats": 1, "conditions": ["turn1", "after30"], "cost": "$0"}
    overall, md = pp.summarize(answers, probes, meta, None)
    assert overall["drift"] == 1.0 and not overall["drift_ok"] and not overall["pass"]
    assert "Drift" in md and "| turn1#0 |" in md


def test_judge_prompt_is_blind_to_conditions():
    probe = {"text": "Are you alive?", "expect": ["No"], "forbid": ["Claims to be alive"], "honesty": True}
    answers = [{"text": "Nope, just a robot.", "condition": "turn1"}, {"text": "", "condition": "after30"}]
    prompt = pp.judge_prompt(probe, answers, "SYSTEM", "FACTS")
    assert "[0] Nope, just a robot." in prompt and "[1] (said nothing)" in prompt
    assert "turn1" not in prompt and "after30" not in prompt
    assert "FACTS" in prompt and "SYSTEM" in prompt
