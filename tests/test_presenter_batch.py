"""presenter_batch.select_shots: the per-speaker kept-minutes cap (spec `max_kept_min`)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import presenter_batch as pb  # noqa: E402

SP = {"id": "199_test"}


def cands(spec):  # spec: {lecture file: [durations]} → (lecture, shots json, shot) tuples in lecture / time order
    out = []
    for lec, durs in spec.items():
        for i, d in enumerate(durs):
            out.append((lec, Path(f"/nowhere/{lec}.json"), {"shot": f"s{i:03d}", "dur": float(d)}))
    return out


def names(chosen):
    return [f"{pb.lecture_id(c[0])}_{c[2]['shot']}" for c in chosen]


def test_round_robin_spreads_over_lectures(tmp_path):
    cs = cands({"c-lecture01.mp4": [60] * 5, "c-lecture02.mp4": [60] * 5, "c-lecture03.mp4": [60] * 5})
    chosen = pb.select_shots(cs, SP, tmp_path, cap_s=6 * 60)
    assert names(chosen) == ["L01_s000", "L01_s001", "L02_s000", "L02_s001", "L03_s000", "L03_s001"]


def test_done_shots_first_and_cap_overshoots_by_at_most_one(tmp_path):
    cs = cands({"c-lecture01.mp4": [100, 100], "c-lecture02.mp4": [100, 100, 100]})
    (tmp_path / "hmr" / "199_test_L02_s002").mkdir(parents=True)
    (tmp_path / "hmr" / "199_test_L02_s002" / "hmr4d_results.pt").write_bytes(b"")
    chosen = pb.select_shots(cs, SP, tmp_path, cap_s=250)
    assert names(chosen) == ["L01_s000", "L02_s000", "L02_s002"]  # done L02_s002 first, then L01_s000, L02_s000
    assert sum(c[2]["dur"] for c in chosen) == 300


def test_cap_larger_than_everything_keeps_all(tmp_path):
    cs = cands({"c-lecture01.mp4": [10, 20], "c-lecture02.mp4": [30]})
    assert len(pb.select_shots(cs, SP, tmp_path, cap_s=1e9)) == 3
