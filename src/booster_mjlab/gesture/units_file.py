"""Robot-side units file and memory-mapped clip pack (motion-vocabulary plan, step V6).

**Units file** (``uv run vocab build-units``): everything ``generate.Units`` holds after ``__init__`` (per-unit poses,
hands, twist, strokes, audio summary, activity, speaker, emotion, reach, ...), precomputed, plus a light stand-in for
``Units.lib`` (per-clip names / takes / speakers) and the descriptors (V3) when they exist. No frame-level arrays,
except the few library clips that ``named_gestures.json`` takes variants from (``add_named`` measures those from their
frames). ``load_units`` returns a real ``Units`` object filled from the file, so ``MotionStream``, ``generate`` and
``search`` don't change. Library v0: ``Units(library)`` 5.2 s; the file loads in well under a second.

**Clip pack v1** (``build-units --clips-out``): the source clips (30 fps root position / rotation / joints) as plain
``.npy`` files in a folder, opened memory-mapped, so a clip is read from disk only when used and only its own rows.
(The ``.npz`` pack (``gesture clip-pack``) re-reads a whole array, ~98 MB, the first time each clip is used:
67 ms per new clip on the laptop.) ``use_clip_pack`` installs it in place of ``$GESTURE_CLIP_PACK``.

Until the robot day (2026-11-19) nothing the robot runs uses these: ``Units(...)`` calls stay as they are.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.context import NAMED_FILE, load_named

GESTURE_DATA = Path.home() / "robotics/data/gesture"
LIB_V0 = GESTURE_DATA / "library_v0.npz"
POLICY = Path("logs/sim2sim/y1r48dhc/policy.onnx")
SESSION = Path("speech/runs/2026-11-14_14-39-28")  # 21 turns with context tags (notes/archive/log_2026-11.md 2026-11-14)
FORMAT = 1
OBJECT_FIELDS = ("source", "named_tag")  # object arrays in Units; stored as strings
NAMED_FRAMES = ("joint_pos", "motion", "twist", "trunk_over_feet")  # the arrays add_named reads per clip


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class LightLib:
    """What code outside ``Units.__init__`` reads from ``Units.lib``: per-clip names / takes / speakers, and, for the
    named-gesture clips only, offsets into the compact frame arrays plus hand speed (``add_named``)."""

    def __init__(self, z):
        self.fps = float(z["lib_fps"])
        self.names, self.take, self.speaker = z["lib_names"], z["lib_take"], z["lib_speaker"]
        self.offset, self.length = z["lib_offset"].astype(int), z["lib_length"].astype(int)
        self.speed = z["lib_speed"].astype(np.float64)


def load_units(path: Path):
    """A ``generate.Units`` filled from a units file (no library, no per-frame work)."""
    from booster_mjlab.gesture.generate import Units

    z = np.load(path)
    if int(z["format"]) != FORMAT:
        raise ValueError(f"{path}: units file format {int(z['format'])}, this code reads {FORMAT}")
    u = Units.__new__(Units)
    for k in z.files:
        if k.startswith("u_"):
            v = z[k]
            setattr(u, k[2:], v.item() if v.ndim == 0 else v)
    for k in OBJECT_FIELDS:
        setattr(u, k, getattr(u, k).astype(object))
    u.lib = LightLib(z)
    u.lib_path = Path(path)  # add_named reads NAMED_FRAMES from here (the compact copies)
    u._grounder = None
    u._named_cache = {}
    if "d_shape_z" in z.files:
        u.descriptors = {k[2:]: z[k] for k in z.files if k.startswith("d_")}
    return u


@dataclass
class BuildUnitsCfg:
    library: Path = LIB_V0
    out: Path | None = None
    """Default: units_<library version>.npz next to the library (library_v0.npz -> units_v0.npz)."""
    named_file: Path = NAMED_FILE
    clips_out: Path | None = None
    """Also write the clip pack v1 folder here (default: clips_<version>/ next to the library)."""
    clips_dtype: str = "float32"
    """float32 (exact) or float16 (half the disk; ~1 mm / 1 mrad rounding)."""
    clips_from: Path | None = None
    """Read the source clips from this .npz pack instead of the .pkl files (e.g. clips_v0.npz)."""


def _version(library: Path) -> str:
    return library.stem.replace("library_", "")


def build_units(cfg: BuildUnitsCfg) -> Path:
    from booster_mjlab.gesture.generate import Units

    t0 = time.time()
    units = Units(cfg.library)
    t_units = time.time() - t0
    L = np.load(cfg.library)
    out = cfg.out or cfg.library.with_name(f"units_{_version(cfg.library)}.npz")
    arrays: dict[str, np.ndarray] = {}
    for k, v in units.__dict__.items():
        if k in ("lib", "lib_path", "_grounder", "_named_cache"):
            continue
        if k in OBJECT_FIELDS:
            v = np.asarray(v).astype(str)
        arrays["u_" + k] = np.asarray(v)

    # Library clips that named gestures take variants from: their frames, compact.
    named = load_named(cfg.named_file)
    names = list(L["clip_name"])
    want = sorted({names.index(v["clip"]) for vs in named.values() for v in vs if "clip" in v and v["clip"] in names})
    missing = sorted({v["clip"] for vs in named.values() for v in vs if "clip" in v and v["clip"] not in names})
    off, ln = L["clip_offset"].astype(int), L["clip_length"].astype(int)
    lib_offset, lib_length = np.zeros(len(names), int), np.zeros(len(names), int)
    parts = {k: [] for k in NAMED_FRAMES}
    pos = 0
    for ci in want:
        sl = slice(off[ci], off[ci] + ln[ci])
        for k in NAMED_FRAMES:
            parts[k].append(L[k][sl])
        lib_offset[ci], lib_length[ci] = pos, ln[ci]
        pos += ln[ci]
    for k in NAMED_FRAMES:
        arrays[k] = np.concatenate(parts[k]) if parts[k] else np.zeros((0,) + L[k].shape[1:], L[k].dtype)
    speed_col = list(L["motion_features"]).index("speed")
    desc = {}
    dpath = cfg.library.with_name(cfg.library.stem + "_descriptors.npz")
    if dpath.exists():
        D = np.load(dpath)
        if len(D["shape_z"]) == len(units.a) and np.array_equal(D["unit_start"], units.a):
            desc = {"d_" + k: D[k] for k in D.files if not k.startswith("unit_")}
        else:
            print(f"[build-units] {dpath.name} doesn't match this library's units: skipped (rerun `vocab descriptors`)")
    meta = {"library": str(cfg.library), "library_bytes": cfg.library.stat().st_size, "named_file": str(cfg.named_file),
            "named_sha": _sha(cfg.named_file), "built": time.strftime("%Y-%m-%d %H:%M:%S"), "units": len(units.a)}
    np.savez(out, format=FORMAT, meta=json.dumps(meta), lib_fps=L["fps"], lib_names=L["clip_name"],
             lib_take=L["clip_take"], lib_speaker=L["clip_speaker"], lib_offset=lib_offset, lib_length=lib_length,
             lib_speed=arrays["motion"][:, speed_col].astype(np.float32), **arrays, **desc)
    print(f"[build-units] {len(units.a)} units ({t_units:.1f} s to build from the library), named-gesture clips "
          f"{len(want)} ({pos} frames){', not in the library: ' + str(missing) if missing else ''}, "
          f"descriptors {'yes' if desc else 'no'} -> {out} ({out.stat().st_size / 1e6:.1f} MB)")
    clips = cfg.clips_out or cfg.library.with_name(f"clips_{_version(cfg.library)}")
    build_clip_pack(L["clip_source"], clips, cfg.named_file, np.dtype(cfg.clips_dtype), cfg.clips_from)
    return out


def build_clip_pack(sources, out: Path, named_file: Path, dtype: np.dtype, from_npz: Path | None = None) -> Path:
    """Clip pack v1: a folder of .npy files (memory-mappable). Same clips as ``gesture clip-pack``."""
    from booster_mjlab.gesture.generate import _load_pkl

    paths = [str(p) for p in dict.fromkeys(sources)]
    paths += [str(Path(v["pkl"]).expanduser()) for vs in load_named(named_file).values() for v in vs if "pkl" in v]
    names = [Path(p).name for p in paths]
    if len(set(names)) != len(names):
        raise SystemExit("two source clips share a file name: the pack looks clips up by name")
    src = None
    if from_npz:
        z = np.load(from_npz)
        o = np.concatenate([[0], np.cumsum(z["lengths"])]).astype(int)
        arr = {k: z[k] for k in ("root_pos", "root_rot", "dof_pos")}
        src = {str(n): {k: arr[k][o[i]:o[i + 1]] for k in arr} for i, n in enumerate(z["names"])}
    parts = {k: [] for k in ("root_pos", "root_rot", "dof_pos")}
    lengths = []
    for p, n in zip(paths, names):
        c = src[n] if src is not None and n in src else _load_pkl(p, {})
        for k in parts:
            parts[k].append(np.asarray(c[k]).astype(dtype))
        lengths.append(len(c["dof_pos"]))
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "names.npy", np.array(names))
    np.save(out / "offsets.npy", np.concatenate([[0], np.cumsum(lengths)]).astype(np.int64))
    for k, v in parts.items():
        np.save(out / f"{k}.npy", np.concatenate(v))
    size = sum(f.stat().st_size for f in out.iterdir())
    print(f"[build-units] clip pack: {len(paths)} clips, {sum(lengths) / 30 / 3600:.2f} h, {dtype} -> {out}/ "
          f"({size / 1e6:.0f} MB)")
    return out


def use_clip_pack(folder: Path) -> None:
    """Serve source clips from a clip pack v1 folder (memory-mapped) instead of $GESTURE_CLIP_PACK / .pkl files."""
    from booster_mjlab.gesture import generate as G

    names = np.load(folder / "names.npy")
    off = np.load(folder / "offsets.npy")
    z = {k: np.load(folder / f"{k}.npy", mmap_mode="r") for k in ("root_pos", "root_rot", "dof_pos")}
    G._PACK = {"z": z, "index": {str(n): (int(off[i]), int(off[i + 1])) for i, n in enumerate(names)}}


# ------------------------------------------------------------------------------------------------ check


@dataclass
class UnitsCheckCfg:
    library: Path = LIB_V0
    units: Path | None = None
    """Default: units_<version>.npz next to the library."""
    clips: Path | None = None
    """Clip pack v1 folder for the replays (default: clips_<version>/ next to the library)."""
    session: Path = SESSION
    turns: int | None = 8
    """Replay this many turns (None: all)."""
    speaker: str | None = "9_miranda"
    """Persona, as ``gesture live`` (default Miranda)."""
    startup: bool = True
    """Also measure startup time and peak RAM of each way in a fresh process."""


def _make_stream(units, speaker: str | None, seed: int = 0):
    from booster_mjlab.deploy import TrackingPolicy
    from booster_mjlab.gesture.generate import GenCfg
    from booster_mjlab.gesture.stream import MotionStream, StreamCfg

    names = TrackingPolicy(POLICY).joint_names
    gen = GenCfg(reply=Path("."), speaker=speaker, seed=seed)
    return MotionStream(units, names, gen, StreamCfg(), seed=seed)


def _same(a, b) -> bool:
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape:
        return False
    if a.dtype.kind in "fc":
        return bool(np.array_equal(a, b, equal_nan=True))
    return bool(np.array_equal(a.astype(str), b.astype(str)))


def units_check(cfg: UnitsCheckCfg) -> dict:
    """Same per-unit arrays (before and after named gestures are added) and the same replay, frame for frame, from the
    units file as from the library. Then startup time + peak RAM of each, in fresh processes."""
    from booster_mjlab.gesture import stream_replay as R
    from booster_mjlab.gesture.generate import Units

    upath = cfg.units or cfg.library.with_name(f"units_{_version(cfg.library)}.npz")
    clips = cfg.clips or cfg.library.with_name(f"clips_{_version(cfg.library)}")
    use_clip_pack(clips)
    a, b = Units(cfg.library), load_units(upath)
    keys = [k for k, v in a.__dict__.items() if isinstance(v, np.ndarray)]
    diff = [k for k in keys if not _same(getattr(a, k), getattr(b, k))]
    print(f"[units-check] {len(keys)} per-unit arrays: {'all equal' if not diff else 'DIFFERENT: ' + str(diff)}")
    result = {"arrays_equal": not diff}
    snaps, timings = [], []
    for name, units in (("library", a), ("units file", b)):
        st = _make_stream(units, cfg.speaker)
        stats = R.replay(st, cfg.session, max_turns=cfg.turns)
        snaps.append(st.snapshot(st.n_pub))
        timings.append(R.summarize(stats))
        print(f"[units-check] replay from the {name}: {stats.seconds:.0f} s of session, {st.n_pub} frames, "
              f"pieces {timings[-1].get('piece', {})}")
    diff_n = [k for k in ("joint_pos", "anchor_quat", "unit", "kind") if not _same(snaps[0][k], snaps[1][k])]
    diff_arr = [k for k in keys if not _same(getattr(a, k), getattr(b, k))]  # after add_named
    print(f"[units-check] after named gestures: {'all arrays equal' if not diff_arr else 'DIFFERENT: ' + str(diff_arr)}")
    print(f"[units-check] replay output: {'IDENTICAL' if not diff_n else 'DIFFERENT: ' + str(diff_n)}")
    result |= {"named_equal": not diff_arr, "replay_identical": not diff_n, "timings": timings}
    if cfg.startup:
        for kind, path in (("library", cfg.library), ("units", upath)):
            r = json.loads(subprocess.run(
                [sys.executable, "-c", f"from booster_mjlab.gesture.units_file import _startup_probe as p; "
                 f"p({kind!r}, {str(path)!r}, {str(clips)!r}, {cfg.speaker!r})"],
                capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
            print(f"[units-check] startup from the {kind}: units {r['units_s']:.2f} s, stream ready {r['stream_s']:.2f} s, "
                  f"total {r['total_s']:.2f} s, peak RAM {r['peak_mb']:.0f} MB")
            result[f"startup_{kind}"] = r
    return result


def _startup_probe(kind: str, path: str, clips: str, speaker: str | None) -> None:
    """Run in a fresh process: time to a ready ``MotionStream`` (as ``gesture live`` starts) and peak RAM."""
    t0 = time.perf_counter()
    from booster_mjlab.gesture.generate import Units

    use_clip_pack(Path(clips))
    t1 = time.perf_counter()
    units = Units(Path(path)) if kind == "library" else load_units(Path(path))
    t2 = time.perf_counter()
    st = _make_stream(units, speaker)
    while st.n < round(5.0 * 50):
        st.extend_idle()
    t3 = time.perf_counter()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(json.dumps({"import_s": t1 - t0, "units_s": t2 - t1, "stream_s": t3 - t2, "total_s": t3 - t0,
                      "peak_mb": peak, "pid": os.getpid()}))
