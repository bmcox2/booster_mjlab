"""GVHMR in pairs of speakers (tools/presenter_hmr_queue.py, presenter_batch.jobs_by_speaker, gvhmr_queue.sh)."""
import os
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
import presenter_batch as pb  # noqa: E402
import presenter_hmr_queue as pq  # noqa: E402


def test_next_batch_takes_ready_speakers_in_order(tmp_path):
    lists = {s: [tmp_path / f"{s}.json"] for s in "abcd"}
    for s in "acd":
        lists[s][0].touch()
    assert pq.next_batch(list("abcd"), lists, 2) == ["a", "c"]
    assert pq.next_batch(["b", "d"], lists, 2) == ["d"]
    assert pq.next_batch(["b"], lists, 2) == []


def test_jobs_by_speaker_keeps_order_and_splits():
    todo = [dict(take=t, static=False) for t in ("102_x_L02_s000", "102_x_L04_s001", "104_y_L01_s000")]
    lists = pb.jobs_by_speaker(todo, "/w")
    assert list(lists) == ["102_x", "104_y"] and [len(v) for v in lists.values()] == [2, 1]
    assert lists["104_y"][0] == dict(video="/w/videos/104_y_L01_s000.mp4", out="/w/out", static=False)


def run_queue(tmp_path, gpu_used_first: int):
    """gvhmr_queue.sh with fake free / nvidia-smi / python / sleep: GPU is `gpu_used_first` MiB full on the 2nd check only."""
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/activate").write_text("")
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, body in {
        "free": 'echo "Mem: 31 9 8 0 13 21"',
        "nvidia-smi": f'echo x >> n; [ $(wc -l < n) -eq 2 ] && echo "16303, {gpu_used_first}" || echo "16303, 4000"',
        "python": 'echo "ran $3"', "sleep": "exit 0",
    }.items():
        (fake / name).write_text(f"#!/bin/bash\n{body}\n")
        (fake / name).chmod(0o755)
    r = subprocess.run(["bash", str(TOOLS / "gvhmr_queue.sh"), "8", "8", "jobs_a.json", "jobs_b.json"], cwd=tmp_path,
                       capture_output=True, text=True, timeout=20, env=os.environ | {"PATH": f"{fake}:{os.environ['PATH']}"})
    return r.stdout.splitlines()


def test_queue_checks_room_before_each_speaker(tmp_path):
    out = run_queue(tmp_path, 14000)
    kinds = ["ran" if l.startswith("ran") else "wait" if "waits" in l else "start" if "starts" in l else l for l in out]
    assert kinds == ["start", "ran", "wait", "start", "ran", "[queue done]"], out


def test_queue_goes_straight_on_with_room(tmp_path):
    out = run_queue(tmp_path, 4000)
    assert not any("waits" in l for l in out) and out[-1] == "[queue done]" and sum(l.startswith("ran") for l in out) == 2


def test_out_of_memory_failures_are_retried(tmp_path):
    for take, msg in (("a", "OutOfMemoryError: CUDA out of memory"), ("b", "IndexError: no person")):
        (tmp_path / "hmr" / take).mkdir(parents=True)
        (tmp_path / "hmr" / take / "FAILED.txt").write_text(msg)
    assert not pb.failed_for_good(dict(take="a"), tmp_path)
    assert pb.failed_for_good(dict(take="b"), tmp_path)
    assert not pb.failed_for_good(dict(take="c"), tmp_path)
