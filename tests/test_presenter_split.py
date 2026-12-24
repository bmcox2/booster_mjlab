"""Long shots → pieces for GVHMR (tools/presenter_split.py and its use in presenter_batch / presenter_words)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import presenter_batch as pb  # noqa: E402
import presenter_words as pw  # noqa: E402
from presenter_split import split_shot  # noqa: E402

LONG = dict(shot="s003", start=10.0, end=1206.1, dur=1196.1, static=True)
SHORT = dict(shot="s000", start=0.0, end=9.0, dur=9.0, static=True)


def finish(out: Path, take: str) -> None:
    (out / "hmr" / take).mkdir(parents=True)
    (out / "hmr" / take / "hmr4d_results.pt").touch()


def test_pieces_cover_the_shot_without_gaps():
    ps = split_shot(LONG, 120)
    assert len(ps) == 10 and ps[0]["shot"] == "s003p00" and ps[-1]["shot"] == "s003p09"
    assert ps[0]["start"] == LONG["start"] and ps[-1]["end"] == LONG["end"]
    assert all(a["end"] == b["start"] for a, b in zip(ps, ps[1:]))
    assert all(p["dur"] <= 120 and p["static"] for p in ps)


def test_short_shots_and_no_limit_stay_whole():
    assert split_shot(SHORT, 120) == [SHORT] and split_shot(LONG, None) == [LONG]
    assert split_shot({**SHORT, "end": 120.0}, 120)[0]["shot"] == "s000"


def test_shot_with_a_result_stays_whole(tmp_path):
    assert len(pb.pieces("x_L01_s003", LONG, tmp_path, 120)) == 10
    finish(tmp_path, "x_L01_s003")
    assert pb.pieces("x_L01_s003", LONG, tmp_path, 120) == [LONG]


def test_shot_with_a_finished_piece_is_kept_by_the_cap(tmp_path):
    cands = [("lecture01.mp4", None, SHORT), ("lecture01.mp4", None, LONG)]
    assert pb.select_shots(cands, dict(id="x"), tmp_path, 5) == cands[:1]
    finish(tmp_path, "x_L01_s003p04")
    assert pb.select_shots(cands, dict(id="x"), tmp_path, 5) == cands[1:]


def test_words_go_to_the_pieces_that_were_cut(tmp_path):
    (tmp_path / "shots/c").mkdir(parents=True)
    (tmp_path / "shots/c/L01.json").write_text(json.dumps(dict(shots=[SHORT, LONG])))
    (tmp_path / "audio").mkdir()
    for t in ("x_L01_s000", "x_L01_s003p00", "x_L01_s003p01"):
        (tmp_path / "audio" / f"{t}.wav").touch()
    takes = pw.lecture_takes(dict(id="x", course="c"), "lecture01.mp4", tmp_path, tmp_path, 120)
    assert [t["take"] for t in takes] == ["x_L01_s000", "x_L01_s003p00", "x_L01_s003p01"]
    assert takes[2]["start"] == pytest.approx(10 + 119.61)


def test_a_whole_result_that_arrives_late_stops_the_pieces(tmp_path, monkeypatch):
    spec = dict(out_dir=tmp_path, club=dict(host="u@h", work_dir="w", gvhmr_dir="g", min_free_ram_gb=8, min_free_gpu_gb=8))
    monkeypatch.setattr(pb, "ssh", lambda *a, **k: "20\n16000, 1000\n0\n")

    def pull(todo, spec):
        finish(tmp_path, "x_L01_s003")
        return todo
    monkeypatch.setattr(pb, "pull_hmr", pull)
    with pytest.raises(SystemExit, match="x_L01_s003; run this again"):
        pb.hmr([dict(take="x_L01_s003p00", static=True)], spec, pb.SimpleNamespace(force=False))
