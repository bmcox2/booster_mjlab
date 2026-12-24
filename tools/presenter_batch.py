"""Lecture video → K1 training clips (track G, G2 in notes/plans/presentation_plan.md).

Stages (each cached by file times; `--stages X` runs up to and including X):
  cut       kept shots (tools/presenter_shots.py output in <data_dir>/shots/<course>/L<nn>.json) → one mp4 per shot
            (= one "take") + 16 kHz mono wav, under <out_dir>/cut, <out_dir>/audio; index <out_dir>/takes.json.
            Spec `max_kept_min` caps each speaker's shots (select_shots: GVHMR-done first, then round robin);
            `max_shot_s` then splits longer shots into pieces, one take each (presenter_split.py: GVHMR's RAM use)
  hmr       GVHMR on the club PC (tools/gvhmr_run.py in GVHMR's venv, one speaker after the other by gvhmr_queue.sh):
            copy shots over, check free RAM / GPU before each speaker, run at low priority, wait out VPN drops, copy results back to <out_dir>/hmr/<take>/, remove our shot videos there
  takes     GVHMR's smpl_params_global → AMASS-style npz per take (Y-up as GVHMR writes it; beat2_to_gmr's up-axis
            detection turns it Z-up), resampled to exactly 30 fps
  segment   beat2_segments.segment_take on each take: tier A (feet still) / B (foot shifts), 4–20 s clips
  convert   beat2_to_gmr.convert per clip (trim, Z-up, start at the origin)
  retarget  GMR + tools/ik_configs/smplx_to_k1_torso.json (beat2_batch.retarget)
  clean     tools/presenter_clean.py (spec [clean]): legs on one fixed stance under GVHMR's trunk, turns past the
            hips' twist as a pivot (two steps); her hand contacts (hands together, on a thigh, on the torso) from
            the SMPL-X mesh pulled onto the K1 by arm IK. k1/<clip>.pkl -> k1/<clip>_clean.pkl (+ .json)
  ground    ground_clip (beat2_batch.ground) on the clean clip
  (labels)  tools/presenter_labels.py: board / turns / audience per clip -> <out_dir>/labels.json (part of qc)
  qc        Gate 1 (beat2_batch.qc → clip_qc), limits from the spec's [qc]; writes <out_dir>/qc.json + report
  combine   <out_dir>/combined/<name>-{train,heldout}.npz via combine-motions (speaker-based leakage check);
            --upload also makes W&B artifacts

Take names: <speaker id>_L<lecture>_s<shot>, e.g. 101_zelenski_L26_s004 → clips zelenski_L26_s004_t5-15[_shift].

  uv run python tools/presenter_batch.py --spec tools/datasets/presenter_v0.toml [--stages qc] [--workers 8]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pickle
import re
import shlex
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import beat2_batch as bb  # noqa: E402
import beat2_segments as bs  # noqa: E402
import beat2_to_gmr as b2g  # noqa: E402
from presenter_split import split_shot  # noqa: E402

STAGES = ("cut", "hmr", "takes", "segment", "convert", "retarget", "clean", "ground", "qc", "combine")
FPS = 30.0


def expand(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else REPO / q


def load_spec(path: Path) -> dict:
    spec = tomllib.loads(path.read_text())
    for k in ("data_dir", "out_dir", "ik_config"):
        spec[k] = expand(spec[k])
    spec["model_dir"] = expand(spec.get("model_dir", str(b2g.DEFAULT_MODEL_DIR)))
    spec["segment_cfg"] = bs.SegmentCfg(**spec.get("segments", {}))
    spec.setdefault("qc", {})
    return spec


def lecture_id(file: str) -> str:
    return f"L{int(re.findall(r'(\d+)', Path(file).stem)[-1]):02d}"


def probe_fps(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout.strip()
    a, b = out.split("/")
    return float(a) / float(b)


# ---------------------------------------------------------------------------------------- cut

def shot_has_result(take: str, out: Path) -> bool:
    """GVHMR has run on this shot, whole or on at least one of its pieces."""
    return any(f.exists() for n in (take, f"{take}p[0-9][0-9]") for f in (out / "hmr").glob(f"{n}/hmr4d_results.pt"))


def pieces(take: str, shot: dict, out: Path, max_s: float | None) -> list[dict]:
    """The takes a shot is cut into. One whose whole shot already went through GVHMR stays whole."""
    return [shot] if (out / "hmr" / take / "hmr4d_results.pt").exists() else split_shot(shot, max_s)


def select_shots(cands: list[tuple], sp: dict, out: Path, cap_s: float) -> list[tuple]:
    """Pick a speaker's shots up to cap_s seconds (spec `max_kept_min`): shots whose GVHMR result already exists
    first (free), then one shot from each lecture in turn (round robin, each lecture in time order), so every lecture
    contributes. Returns them in the original (lecture, time) order. A shot that would pass the cap still goes in:
    the total ends at most one shot over."""
    def take_of(c):
        return f"{sp['id']}_{lecture_id(c[0])}_{c[2]['shot']}"

    done = [c for c in cands if shot_has_result(take_of(c), out)]
    done_ids = {id(c) for c in done}
    queues: dict[str, list] = {}
    for c in cands:
        if id(c) not in done_ids:
            queues.setdefault(c[0], []).append(c)
    order = done[:]
    while any(queues.values()):
        for lec in list(queues):
            if queues[lec]:
                order.append(queues[lec].pop(0))
    chosen, total = [], 0.0
    for c in order:
        if total >= cap_s:
            break
        chosen.append(c)
        total += c[2]["dur"]
    rank = {id(c): i for i, c in enumerate(cands)}
    return sorted(chosen, key=lambda c: rank[id(c)])


def ffmpeg_cut(raw: Path, shot: dict, codec: list[str], dst: Path) -> None:
    """Cut one shot out of the lecture. Under another name until it is whole: an interrupted ffmpeg leaves a valid but
    short file, which a rerun would take as finished (107_smith_L05_s003: 12 of 35 min, 2026-12-22)."""
    tmp = dst.with_name(f"{dst.stem}.part{dst.suffix}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{shot['start']:.3f}", "-i", str(raw),
                    "-t", f"{shot['dur']:.3f}", *codec, str(tmp)], check=True)
    tmp.replace(dst)


def cut(spec: dict, args) -> list[dict]:
    out = spec["out_dir"]
    (out / "cut").mkdir(parents=True, exist_ok=True)
    (out / "audio").mkdir(parents=True, exist_ok=True)
    takes = []
    cap, max_s = spec.get("max_kept_min"), spec.get("max_shot_s")
    for sp in spec["speaker"]:
        cands = []  # (lecture file, shot list path, shot)
        for lec in sp["lectures"]:
            raw = spec["data_dir"] / "raw" / sp["course"] / lec
            shots_json = spec["data_dir"] / "shots" / sp["course"] / f"{lecture_id(lec)}.json"
            if not shots_json.exists():
                sys.exit(f"[cut] no shot list {shots_json}: run tools/presenter_shots.py on {raw} first")
            cands += [(lec, shots_json, s) for s in json.loads(shots_json.read_text())["shots"]]
        if cap:
            chosen = select_shots(cands, sp, out, cap * 60)
            total = sum(s["dur"] for _, _, s in cands) / 60
            print(f"[cut] {sp['id']}: {sum(s['dur'] for _, _, s in chosen) / 60:.1f} of {total:.1f} kept min "
                  f"(cap {cap})")
            cands = chosen
        cands = [(lec, sj, p) for lec, sj, s in cands
                 for p in pieces(f"{sp['id']}_{lecture_id(lec)}_{s['shot']}", s, out, max_s)]
        fps_of = {}
        for lec, shots_json, s in cands:
            raw = spec["data_dir"] / "raw" / sp["course"] / lec
            if lec not in fps_of:
                fps_of[lec] = probe_fps(raw)
            take = f"{sp['id']}_{lecture_id(lec)}_{s['shot']}"
            mp4, wav = out / "cut" / f"{take}.mp4", out / "audio" / f"{take}.wav"
            if args.force or not bb.newer(mp4, shots_json):
                ffmpeg_cut(raw, s, ["-an", "-c:v", "libx264", "-crf", "18", "-preset", "fast"], mp4)
            if args.force or not bb.newer(wav, shots_json):
                ffmpeg_cut(raw, s, ["-vn", "-ac", "1", "-ar", "16000"], wav)
            takes.append(dict(take=take, speaker=sp["id"], set=sp["set"], course=sp["course"], lecture=lec,
                              start=s["start"], end=s["end"], framing=s["framing"], static=s["static"],
                              person_h=s["person_h"], src_fps=fps_of[lec]))
    (out / "takes.json").write_text(json.dumps(takes, indent=1))
    mins = sum(t["end"] - t["start"] for t in takes) / 60
    print(f"[cut] {len(takes)} takes, {mins:.1f} min")
    return takes


# ---------------------------------------------------------------------------------------- hmr (club PC)

def ssh(spec: dict, cmd: str, check: bool = True, timeout: int = 120) -> str:
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=30", "-o", "ServerAliveInterval=30",
                            spec["club"]["host"], cmd], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:  # e.g. the VPN dropped in the middle
        if check:
            sys.exit(f"[hmr] ssh timed out: {cmd[:80]}...")
        return ""
    if check and r.returncode != 0:
        sys.exit(f"[hmr] ssh failed ({r.returncode}): {cmd[:80]}...\n{r.stderr[-500:]}")
    return r.stdout


GVHMR_RUNNING = "pgrep -fc '[g]vhmr_run.py|[g]vhmr_queue.sh' || true"


def has_result(t: dict, out: Path) -> bool:
    return (out / "hmr" / t["take"] / "hmr4d_results.pt").exists()


def failed_for_good(t: dict, out: Path) -> bool:
    """GVHMR failed on this shot before for a reason a rerun won't fix (out of GPU memory on the shared PC = retry)."""
    f = out / "hmr" / t["take"] / "FAILED.txt"
    return f.exists() and "OutOfMemoryError" not in f.read_text()


def pull_hmr(todo: list[dict], spec: dict) -> list[dict]:
    """Copy finished GVHMR results back; returns the shots of `todo` still without one. Not while a run writes there."""
    out, club = spec["out_dir"], spec["club"]
    (out / "hmr").mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsync", "-a", "--include=*/", "--include=hmr4d_results.pt", "--include=bbx.pt",
                    "--include=vitpose.pt", "--include=FAILED.txt", "--include=vo.json", "--exclude=*",
                    f"{club['host']}:{club['work_dir']}/out/", str(out / "hmr") + "/"], check=True)
    got = [t for t in todo if has_result(t, out)]
    if got:  # free the shared disk: our shot videos there (the small results stay)
        ssh(spec, "rm -f " + " ".join(shlex.quote(f"{club['work_dir']}/videos/{t['take']}.mp4") for t in got), check=False)
    return [t for t in todo if not has_result(t, out)]


def jobs_by_speaker(todo: list[dict], remote_work: str) -> dict[str, list[dict]]:
    """One gvhmr_run.py job list per speaker, in order: gvhmr_queue.sh checks the club PC for room before each."""
    lists: dict[str, list[dict]] = {}
    for t in todo:
        lists.setdefault(t["take"].rsplit("_L", 1)[0], []).append(
            dict(video=f"{remote_work}/videos/{t['take']}.mp4", out=f"{remote_work}/out", static=t["static"]))
    return lists


def hmr(takes: list[dict], spec: dict, args) -> None:
    out, club = spec["out_dir"], spec["club"]
    failed = [t["take"] for t in takes if not has_result(t, out) and failed_for_good(t, out)]
    todo = [t for t in takes if args.force or not (has_result(t, out) or t["take"] in failed)]
    if failed and not args.force:
        print(f"[hmr] {len(failed)} shot(s) failed before and are skipped (--force retries): {', '.join(failed[:5])}")
    if not todo:
        return
    # the club PC is shared: refuse to start unless there is room (RAM, GPU memory) and no GVHMR run of ours is going
    state = ssh(spec, "free -g | awk '/Mem:/{print $7}'; nvidia-smi --query-gpu=memory.total,memory.used "
                      f"--format=csv,noheader,nounits; {GVHMR_RUNNING}")
    ram, gpu, running = state.split("\n")[:3]
    gpu_total, gpu_used = (int(x) for x in gpu.split(","))
    free_gpu = (gpu_total - gpu_used) / 1024
    print(f"[hmr] club PC: {ram} GB RAM available, {free_gpu:.1f} GB GPU free, {running.strip()} GVHMR process(es) of ours")
    if int(running.strip() or 0) > 0:
        sys.exit("[hmr] a GVHMR run of ours is already going there; wait for it")
    if not args.force:  # a run that finished while the laptop was off or the VPN down
        n = len(todo)
        todo = [t for t in pull_hmr(todo, spec) if not failed_for_good(t, out)]
        if len(todo) < n:
            print(f"[hmr] {n - len(todo)} shot(s) had already finished there")
        whole = {w for t in todo if (w := re.sub(r"p\d+$", "", t["take"])) != t["take"] and has_result(dict(take=w), out)}
        if whole:  # GVHMR got through them before they were split: no need to run the pieces
            sys.exit(f"[hmr] finished there as whole shots: {', '.join(sorted(whole))}; run this again to use them")
        if not todo:
            return
    if int(ram) < club["min_free_ram_gb"] or free_gpu < club["min_free_gpu_gb"]:
        sys.exit(f"[hmr] not enough room on the shared club PC (need {club['min_free_ram_gb']} GB RAM, "
                 f"{club['min_free_gpu_gb']} GB GPU); try later")
    work, gv, host = club["work_dir"], club["gvhmr_dir"], club["host"]
    ssh(spec, f"mkdir -p {work}/videos {work}/out")
    subprocess.run(["rsync", "-a", "--ignore-existing", *[str(out / "cut" / f"{t['take']}.mp4") for t in todo],
                    f"{host}:{work}/videos/"], check=True)
    lists = jobs_by_speaker(todo, f"/home/{host.split('@')[0]}/{work}")
    (out / "hmr_jobs").mkdir(exist_ok=True)
    for spk, jobs in lists.items():
        (out / "hmr_jobs" / f"jobs_{spk}.json").write_text(json.dumps(jobs, indent=1))
    subprocess.run(["scp", "-q", str(TOOLS / "gvhmr_run.py"), str(TOOLS / "gvhmr_queue.sh"), f"{host}:{gv}/"], check=True)
    subprocess.run(["scp", "-q", *[str(out / "hmr_jobs" / f"jobs_{spk}.json") for spk in lists], f"{host}:{work}/"], check=True)
    log = f"{work}/gvhmr_run.log"
    files = " ".join(shlex.quote(f"/home/{host.split('@')[0]}/{work}/jobs_{spk}.json") for spk in lists)
    ssh(spec, f"cd {gv} && (setsid nohup bash gvhmr_queue.sh {club['min_free_ram_gb']} {club['min_free_gpu_gb']} {files} "
              f"> $HOME/{log} 2>&1 < /dev/null &)")
    print(f"[hmr] {len(todo)} shot(s) of {', '.join(lists)} running on the club PC; log ~/{log} there", flush=True)
    t0, seen = time.time(), 0
    while True:
        time.sleep(30)
        txt = ssh(spec, f"grep -E '^\\[([0-9]+/|done|room|queue)' {log} || true", check=False)
        lines = [l for l in txt.splitlines() if l.strip()]
        for l in lines[seen:]:
            print("  " + l, flush=True)
        seen = max(seen, len(lines))  # no lines = the VPN is down: keep waiting, the run there goes on
        if any(l.startswith("[queue done]") for l in lines):
            break
        if ssh(spec, GVHMR_RUNNING, check=False).strip() == "0":  # "" = unreachable, not stopped
            print("[hmr] the GVHMR run is not going any more; last log lines:")
            print(ssh(spec, f"tail -20 {log}", check=False))
            break
    left = pull_hmr(todo, spec)
    print(f"[hmr] {len(todo) - len(left)}/{len(todo)} results back in {time.time() - t0:.0f} s")
    unfinished = [t for t in left if not (out / "hmr" / t["take"] / "FAILED.txt").exists()]
    if unfinished:
        sys.exit(f"[hmr] {len(unfinished)} shot(s) were not run; run this again")


# ---------------------------------------------------------------------------------------- takes

def gvhmr_take(job) -> str:
    t, out = job
    import torch
    from scipy.interpolate import interp1d
    from scipy.spatial.transform import Rotation as R, Slerp
    res = out / "hmr" / t["take"] / "hmr4d_results.pt"
    dst = out / "takes" / f"{t['take']}.npz"
    g = torch.load(res, map_location="cpu", weights_only=True)["smpl_params_global"]
    root, body, trans = (g[k].numpy().astype(np.float64) for k in ("global_orient", "body_pose", "transl"))
    betas = np.zeros(b2g.NUM_BETAS)
    b = g["betas"].numpy().mean(axis=0)
    betas[: len(b)] = b
    n, src = len(root), float(t["src_fps"])
    if abs(src - FPS) > 1e-3:  # resample to exactly 30 fps (GMR's frame skip assumes integer ratios)
        ts = np.arange(n) / src
        tq = np.arange(0, ts[-1] + 1e-9, 1 / FPS)
        root = Slerp(ts, R.from_rotvec(root))(tq).as_rotvec()
        body = np.stack([Slerp(ts, R.from_rotvec(body[:, 3 * j:3 * j + 3]))(tq).as_rotvec() for j in range(21)], 1).reshape(len(tq), 63)
        trans = interp1d(ts, trans, axis=0)(tq)
    dst.parent.mkdir(parents=True, exist_ok=True)
    np.savez(dst, root_orient=root.astype(np.float32), pose_body=body.astype(np.float32), trans=trans.astype(np.float32),
             betas=betas.astype(np.float32), gender=np.array("neutral"), mocap_frame_rate=np.array(FPS))
    return t["take"]


def takes_stage(takes: list[dict], spec: dict, args) -> list[dict]:
    out = spec["out_dir"]
    have = [t for t in takes if (out / "hmr" / t["take"] / "hmr4d_results.pt").exists()]
    todo = [t for t in have if args.force or not bb.newer(out / "takes" / f"{t['take']}.npz",
                                                          out / "hmr" / t["take"] / "hmr4d_results.pt")]
    for t in todo:
        gvhmr_take((t, out))
    print(f"[takes] {len(have)} takes with GVHMR results ({len(todo)} converted now); "
          f"{len(takes) - len(have)} without")
    return have


# ---------------------------------------------------------------------------------------- segment / convert

def segment(takes: list[dict], spec: dict, args) -> list[dict]:
    out = spec["out_dir"]
    jobs = [(out / "takes" / f"{t['take']}.npz", t["set"], "train", spec["model_dir"], spec["segment_cfg"]) for t in takes]
    res = bs.pool_map(bs.segment_take, jobs, args.workers)
    meta = {t["take"]: t for t in takes}
    clips = []
    for r in res:
        if "error" in r:
            print(f"[segment] {r['take']}: {r['error']}")
            continue
        for c in r["clips"]:
            m = meta[c["take"]]
            c.update(framing=m["framing"], course=m["course"], lecture=m["lecture"], set=m["set"],
                     lecture_start=m["start"] + c["start"],
                     smplx=out / "smplx" / f"{c['name']}.npz", k1=out / "k1" / f"{c['name']}.pkl",
                     clean=out / "k1" / f"{c['name']}_clean.pkl", grounded=out / "k1" / f"{c['name']}_grounded.pkl")
            clips.append(c)
    (out / "segments.json").write_text(json.dumps(dict(takes=res), indent=1, default=str))
    a = sum(c["end"] - c["start"] for c in clips if c["tier"] == "A") / 60
    b = sum(c["end"] - c["start"] for c in clips if c["tier"] == "B") / 60
    print(f"[segment] {len(clips)} clips from {len(takes)} takes: tier A {a:.1f} min, tier B {b:.1f} min")
    return clips


def convert_one(c: dict) -> str:
    ns = SimpleNamespace(model_dir=c["_model_dir"], up=None, start=c["start"], end=c["end"], wav=None)
    with contextlib.redirect_stdout(io.StringIO()):
        b2g.convert(c["_take_npz"], c["smplx"], ns)
    return c["name"]


def convert(clips: list[dict], spec: dict, args) -> None:
    out = spec["out_dir"]
    todo = []
    for c in clips:
        src = out / "takes" / f"{c['take']}.npz"
        if args.force or not bb.newer(c["smplx"], src):
            todo.append({**c, "_take_npz": src, "_model_dir": spec["model_dir"]})
    if todo:
        bs.pool_map(convert_one, todo, args.workers)
    print(f"[convert] {len(clips)} clips ({len(todo)} converted now)")


# ---------------------------------------------------------------------------------------- clean

_CLEAN: dict = {}  # per worker process: grounder, arm IK, config


def _init_clean(cfg_kw: dict, legs: bool, contacts: bool) -> None:
    import presenter_clean as pc
    from ground_clip import DEFAULT_GMR_XML, DEFAULT_ROBOT_XML, Grounder
    g = Grounder(DEFAULT_GMR_XML, DEFAULT_ROBOT_XML)
    _CLEAN.update(pc=pc, g=g, ik=pc.ArmIK(g), cfg=pc.CleanCfg(**cfg_kw), legs=legs, contacts=contacts)


def clean_one(c: dict) -> dict:
    k = _CLEAN
    try:
        info = k["pc"].clean_clip(c["k1"], c["clean"], c["smplx"], c["_model_dir"], k["g"], k["cfg"],
                                  legs=k["legs"] and c["tier"] in c["_tiers"], contacts=k["contacts"], ik=k["ik"],
                                  head_offset=c["_head"])
    except Exception as e:  # noqa: BLE001  one bad clip must not stop the batch; it falls out at QC
        return dict(name=c["name"], error=repr(e)[:300])
    return dict(name=c["name"], **info)


def head_offsets(clips: list[dict], spec: dict, redo: bool) -> dict[str, float]:
    """Each speaker's usual head pitch (median over their clips of the clip's median, rad, + = down): taken off so the K1
    looks level. Kept in <out_dir>/head_offsets.json, so clips added later get the same value as the earlier ones."""
    path = spec["out_dir"] / "head_offsets.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    by: dict[str, list] = {}
    for c in clips:
        if redo or c["speaker"] not in known:
            with open(c["k1"], "rb") as f:
                by.setdefault(c["speaker"], []).append(float(np.median(np.asarray(pickle.load(f)["dof_pos"])[:, 1])))
    if by:
        known.update({s: round(float(np.median(v)), 4) for s, v in by.items()})
        path.write_text(json.dumps(known, indent=1))
    return known


def clean(clips: list[dict], spec: dict, args) -> None:
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    cs = spec.get("clean", {})
    legs, contacts = cs.get("legs", True), cs.get("contacts", True)
    tiers = cs.get("legs_tiers", ["A", "B"])
    cfg_kw = {k: (tuple(v) if isinstance(v, list) else v) for k, v in cs.get("cfg", {}).items()}
    head = head_offsets(clips, spec, args.force) if cs.get("head_level") else {}
    todo = [{**c, "_model_dir": spec["model_dir"], "_head": head.get(c["speaker"], 0.0)} for c in clips
            if args.force or not (bb.newer(c["clean"], c["k1"]) and bb.newer(c["clean"], c["smplx"])
                                  and c["clean"].with_suffix(".json").exists())]
    if todo:
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max(1, min(args.workers, len(todo))), mp_context=ctx, initializer=_init_clean,
                                 initargs=(cfg_kw, legs, contacts)) as pool:
            res = list(pool.map(clean_one, [{**c, "_tiers": tiers} for c in todo], chunksize=2))
        bad = [r for r in res if "error" in r]
        for r in bad[:10]:
            print(f"[clean] {r['name']}: {r['error']}")
    # summary over all clips (from the .json next to each clean clip)
    infos = []
    for c in clips:
        j = c["clean"].with_suffix(".json")
        if j.exists():
            infos.append(json.loads(j.read_text()))
    piv = sum(len(i.get("legs", {}).get("pivots", [])) for i in infos)
    held = sum(i.get("legs", {}).get("leg_ik_held", 0) > 0 for i in infos)
    con = {}
    for i in infos:
        for side in ("left", "right"):
            for span in i.get("hands", {}).get("contacts", {}).get(side, []):
                con[span.split()[0]] = con.get(span.split()[0], 0) + 1
    swaps = sum(bool(i.get("swaps")) for i in infos)
    if head:
        print("[clean] head pitch taken off: " + ", ".join(f"{s} {np.degrees(v):.0f} deg" for s, v in sorted(head.items())))
    print(f"[clean] {len(clips)} clips ({len(todo)} cleaned now): fast arm swaps smoothed in {swaps} clips, {piv} pivots, leg IK held frames in {held} clips; "
          f"hand contacts (per hand) " + ", ".join(f"{k} {v}" for k, v in sorted(con.items())))


# ---------------------------------------------------------------------------------------- labels

def labels(clips: list[dict], spec: dict, args) -> dict[str, dict]:
    """tools/presenter_labels.py for every clip -> <out_dir>/labels.json (all clips so far, also other speakers')."""
    import presenter_labels as pl
    out = spec["out_dir"]
    path = out / "labels.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    by: dict[str, list] = {}
    for c in clips:
        if args.force or c["name"] not in known or not bb.newer(path, c["smplx"]):
            by.setdefault(c["take"], []).append((c["name"], c["start"], c["end"], c["smplx"]))
    if by:
        for r in bs.pool_map(pl.label_take, [(out / "hmr" / t / "hmr4d_results.pt", v) for t, v in by.items()], args.workers):
            known.update(r)
        path.write_text(json.dumps(known, indent=0))
    n: dict[str, int] = {}
    for c in clips:
        c["human_turn_deg"], c["activity"] = known[c["name"]]["human_turn_deg"], known[c["name"]]["activity"]
        n[c["activity"]] = n.get(c["activity"], 0) + 1
    print("[labels] " + ", ".join(f"{k} {v}" for k, v in sorted(n.items())))
    return known


# ---------------------------------------------------------------------------------------- combine

def combine(rows: list[dict], clips: list[dict], spec: dict, args) -> None:
    keep = {r["name"] for r in rows if not r.get("excluded")}
    by_set: dict[str, list[dict]] = {}
    for c in clips:
        if c["name"] in keep:
            by_set.setdefault(c["set"], []).append(c)
    heldout_names = {sp["id"].split("_", 1)[1] for sp in spec["speaker"] if sp["set"] == "heldout"}
    for name, cs in sorted(by_set.items()):
        if name == "train":
            leak = [c["name"] for c in cs if c["name"].split("_")[0] in heldout_names]
            if leak:
                sys.exit(f"[leakage] held-out speakers in the training file: {leak[:5]}")
        art = f"{spec['name']}-{name}"
        dst = spec["out_dir"] / "combined" / f"{art}.npz"
        dst.parent.mkdir(parents=True, exist_ok=True)
        hours = sum(c["end"] - c["start"] for c in cs) / 3600
        print(f"[combine] {name}: {len(cs)} clips, {hours:.2f} h -> {dst}")
        subprocess.run(["uv", "run", "combine-motions", *[str(c["grounded"]) for c in cs], "--workers", str(args.workers),
                        "--no-upload", "--output", str(dst)], check=True, cwd=REPO, capture_output=True, text=True)
        if args.upload:
            r = subprocess.run(["uv", "run", "combine-motions", str(dst), "--artifact-name", art], check=True, cwd=REPO,
                               capture_output=True, text=True)
            m = re.search(r"Uploaded artifact: (\S+)", r.stdout)
            print(f"[upload] {m.group(1) if m else art}")


def report(rows: list[dict], clips: list[dict], takes: list[dict], spec: dict) -> None:
    """Short summary: minutes per stage, QC pass rate per tier and framing, the most common flags."""
    from collections import Counter
    by = {r["name"]: r for r in rows}
    lines = [f"# {spec['name']}: build summary", "",
             f"Takes (kept shots): {len(takes)}, {sum(t['end'] - t['start'] for t in takes) / 60:.1f} min. "
             f"Clips: {len(clips)}, {sum(c['end'] - c['start'] for c in clips) / 60:.1f} min.", "",
             "| Tier | Framing | Clips | Minutes | Pass QC | Minutes passing |", "|---|---|---|---|---|---|"]
    for tier in ("A", "B"):
        for fr in ("full", "knees", "upper"):
            cs = [c for c in clips if c["tier"] == tier and c["framing"] == fr]
            if not cs:
                continue
            ok = [c for c in cs if not by.get(c["name"], {}).get("excluded", True)]
            lines.append(f"| {tier} | {fr} | {len(cs)} | {sum(c['end'] - c['start'] for c in cs) / 60:.1f} | {len(ok)} | "
                         f"{sum(c['end'] - c['start'] for c in ok) / 60:.1f} |")
    flags = Counter(f.split(" ")[0] for r in rows for f in r.get("severe", []))
    lines += ["", "Severe flags (clips may have several): " + ", ".join(f"{k} {v}" for k, v in flags.most_common(12))]
    path = spec["out_dir"] / "report.md"
    path.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--stages", choices=STAGES, default=STAGES[-1], help="run up to and including this stage")
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--force", action="store_true", help="redo every stage (incl. cut and GVHMR on the club PC)")
    ap.add_argument("--redo-from", choices=STAGES, default=None, help="redo this stage and the ones after it only")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--exclude", default=None, help="none / severe / flagged (default: the spec's [qc] exclude)")
    ap.add_argument("--speakers", nargs="+", default=None,
                    help="only these speaker ids (e.g. to start GVHMR on speakers whose shot lists are done); "
                         "takes.json / qc / combine then cover only them, so finish with a run over all speakers")
    args = ap.parse_args()
    spec = load_spec(args.spec)
    if args.speakers:
        unknown = set(args.speakers) - {sp["id"] for sp in spec["speaker"]}
        if unknown:
            sys.exit(f"--speakers: not in the spec: {sorted(unknown)}")
        spec["speaker"] = [sp for sp in spec["speaker"] if sp["id"] in args.speakers]
    spec["out_dir"].mkdir(parents=True, exist_ok=True)
    stop = STAGES.index(args.stages)
    redo = STAGES.index(args.redo_from) if args.redo_from else len(STAGES)
    forced = SimpleNamespace(**{**vars(args), "force": True})

    def a(stage: str):  # the args a stage runs with: --redo-from forces it from that stage on
        return forced if STAGES.index(stage) >= redo else args

    takes = cut(spec, a("cut"))
    if stop >= STAGES.index("hmr"):
        hmr(takes, spec, a("hmr"))
    if stop < STAGES.index("takes"):
        return
    takes = takes_stage(takes, spec, a("takes"))
    if stop < STAGES.index("segment"):
        return
    clips = segment(takes, spec, a("segment"))
    if stop >= STAGES.index("convert"):
        convert(clips, spec, a("convert"))
    if stop >= STAGES.index("retarget"):
        bb.retarget(clips, spec, a("retarget"))
    if stop >= STAGES.index("clean"):
        clean(clips, spec, a("clean"))
        for c in clips:  # ground_clip reads the clean clip
            c["k1"] = c["clean"]
    if stop >= STAGES.index("ground"):
        bb.ground(clips, a("ground"))
    if stop < STAGES.index("qc"):
        return
    labels(clips, spec, a("qc"))  # before QC: it compares the K1's fastest turn with the person's
    rows = bb.qc(clips, spec, a("qc"))
    (spec["out_dir"] / "qc.json").write_text(json.dumps(dict(limits=spec["qc"], clips=rows), indent=1, default=str))
    report(rows, clips, takes, spec)
    if stop >= STAGES.index("combine"):
        combine(rows, clips, spec, a("combine"))


if __name__ == "__main__":
    main()
