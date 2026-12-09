# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = [
#     "maai==0.2.28",
#     "torch", "torchaudio",
#     "numpy", "soundfile", "matplotlib",
#     "livekit>=1.3.0", "onnxruntime", "python-dotenv", "sounddevice",
# ]
# [tool.uv]
# # maai pulls in its live-demo extras: PyAudio (needs PortAudio headers to build) and Qt. The batch path needs
# # neither, so they're overridden out (an impossible marker); onnxruntime-gpu is replaced by the CPU build.
# override-dependencies = [
#     "pyaudio; sys_platform == 'never'",
#     "pyqt5; sys_platform == 'never'", "pyqt5-qt5; sys_platform == 'never'", "pyqt5-sip; sys_platform == 'never'",
#     "pyqtgraph; sys_platform == 'never'",
#     "onnxruntime-gpu; sys_platform == 'never'",
# ]
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
# [tool.uv.sources]
# torch = { index = "pytorch-cpu" }
# torchaudio = { index = "pytorch-cpu" }
# ///
"""VAP bench (notes/plans/barge_in_plan.md, B3 follow-up): can a learned turn-taking model tell a real interruption from a
backchannel, where the length rule can't?

Runs two pretrained MaAI models (Kyoto University, https://github.com/maai-kyoto/maai) offline over a session recorded
with notes/guides/barge_in_test_script.md:
    vap     Voice Activity Projection: from both voices, who will talk in the next 0-0.6 s (p_now) and 0.6-2 s
            (p_future). Noise-robust English model, Mimi encoder, 12.5 Hz.
    bc_det  backchannel detection: is what each speaker is saying right now a backchannel ("yeah", "mm-hm")?
Channel 1 = you (the mic after echo cancelling), channel 2 = the robot (what the Player sent, duplex.wav column 1).

Read at fixed times after you start talking over it (your first sound, by VAD on the recorded headset mic):
    Part A  quiet replies: the highest p_now(you) anywhere in the reply (a false alarm level; VAP is only asked
            when VAD hears something, so this is a worst case)
    Part B  real interruptions (13 "Wait..." and 15 "Stop." are the short ones the length rule can't catch)
    Part C  backchannels only ("Mm-hm", "Yeah", "Right", "Oh, nice", "Uh-huh")
A useful signal separates B from C at 0.3-0.5 s, before the current rule decides (confirm_ms = 500).

    cd speech
    uv run bench/vap_bench.py runs/2026-12-08_12-52-42                    # headset mic as is (no echo)
    uv run bench/vap_bench.py runs/2026-12-08_12-52-42 --echo 0 5          # + simulated echo, through the canceller

The first run downloads the environment (CPU torch, ~1 GB) and the models (Hugging Face, ~0.5 GB). Writes
<session>/_vap/echo_<level>.npz (all traces) and .png (B and C turns, one panel each).
"""

from __future__ import annotations

import argparse
import sys
import types
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]
import bargein_bench as bb  # noqa: E402  (lag_ms, speech_onsets, speaking_span, ALIGN_MS)
from speech.echo import EchoSimulator, make_canceller  # noqa: E402

RATE = 16000
CHECK_S = (0.3, 0.5, 0.7)  # read the models this long after you start talking


def turns(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        a, _, z = part.partition("-")
        out += list(range(int(a), int(z) + 1)) if z else [int(a)]
    return out


def load_maai():
    # maai/__init__ imports its live-audio module, which imports PyAudio at the top; the batch path never uses it.
    sys.modules.setdefault("pyaudio", types.ModuleType("pyaudio"))
    from maai import MaaiBatch
    return MaaiBatch(configs=[{"mode": "vap", "lang": "en", "mc": True}, {"mode": "bc_det", "lang": "en"}],
                     device="cpu")


def prepare(session: Path, numbers: list[int], echo: float | None) -> dict:
    """Per turn: you (mic, + simulated echo, through the canceller), the robot's voice, your onset, the reply span."""
    aec, out = make_canceller("webrtc"), {}
    for n in numbers:
        d, rate = sf.read(session / f"turn_{n:02d}" / "duplex.wav", dtype="float32", always_2d=True)
        assert rate == RATE
        mic, voice = d[:, 0], d[:, 1]
        span = bb.speaking_span(voice)
        onsets = [o for o in bb.speech_onsets(mic) if span and span[0] - 0.3 <= o <= span[1]]
        if echo is not None:  # same simulator + alignment as bench/bargein_sweep.py
            mic = EchoSimulator({"echo_db": echo, "delay_ms": 60, "decay_ms": 250, "noise_db": -50},
                                seed=n).offline(mic, voice)
            lag = bb.lag_ms(np.stack([mic, voice], 1))
            mic = aec.offline(mic, np.roll(voice, int(round((lag - bb.ALIGN_MS) * RATE / 1000))))
        out[n] = {"you": mic.astype(np.float32), "robot": voice.astype(np.float32), "span": span,
                  "onset": onsets[0] if onsets else None}
    return out


def at(t: np.ndarray, x: np.ndarray, when: float, since: float | None = None) -> float:
    """The model output at `when` (last frame at or before it), or with `since` its max over since .. when."""
    k = int(np.searchsorted(t, when, side="right")) - 1
    if k < 0:
        return float("nan")
    if since is not None:
        j = min(int(np.searchsorted(t, since)), k)
        return float(np.max(x[j:k + 1]))
    return float(x[k])


def separation(b: list[float], c: list[float]) -> str:
    """How many (interruption, backchannel) pairs are ordered right: 1.0 = one threshold separates them all."""
    b, c = [x for x in b if np.isfinite(x)], [x for x in c if np.isfinite(x)]
    if not b or not c:
        return "  -  "
    pairs = sum((x > y) + 0.5 * (x == y) for x in b for y in c)
    return f"{pairs / (len(b) * len(c)):.2f}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", type=Path)
    ap.add_argument("--a", default="1-10")
    ap.add_argument("--b", default="11-16,19-21")
    ap.add_argument("--c", default="22-26")
    ap.add_argument("--short", default="13,15", help="part B turns with a cut-in as short as a backchannel")
    ap.add_argument("--echo", nargs="*", default=["none"],
                    help="simulated echo levels in dB vs the speaker signal ('none' = the mic as recorded)")
    ap.add_argument("--no-plot", action="store_true")
    args = ap.parse_args()
    A, B, C, SHORT = turns(args.a), turns(args.b), turns(args.c), set(turns(args.short))
    out_dir = args.session / "_vap"
    out_dir.mkdir(exist_ok=True)
    words = {n: (args.session / f"turn_{n:02d}" / "transcript.json") for n in B + C}

    batch = load_maai()
    for echo_arg in args.echo:
        echo = None if echo_arg == "none" else float(echo_arg)
        data = prepare(args.session, A + B + C, echo)
        order = list(data)
        results = batch.process_many([(data[n]["you"], data[n]["robot"]) for n in order])
        res = dict(zip(order, results))
        print(f"\n=== echo: {echo_arg}" + ("" if echo is None else " dB (simulated, then the WebRTC canceller)"))

        # Part A: false-alarm level during quiet replies
        a_max = []
        for n in A:
            r, sp = res[n], data[n]["span"]
            if sp is None:
                continue
            t = r["time_sec"]
            inside = (t >= sp[0]) & (t <= sp[1])
            a_max.append((n, float(r["vap"]["p_now"][inside, 0].max()), float(r["bc_det"]["p_bc_det"][inside, 0].max())))
        print("Part A (quiet replies): max p_now(you) " + " ".join(f"{m:.2f}" for _, m, _ in a_max)
              + f"   max bc_det(you) " + " ".join(f"{m:.2f}" for _, _, m in a_max))

        # Parts B and C: values after your onset
        head = " ".join(f"{'p_now@' + str(s):>9}" for s in CHECK_S) + " " + \
            " ".join(f"{'p_fut@' + str(s):>9}" for s in CHECK_S) + " " + \
            " ".join(f"{'bc_max@' + str(s):>10}" for s in CHECK_S)
        print(f"{'turn':>4} {'part':5} {'onset':>6}  {head}")
        table = {}
        for n in B + C:
            r, onset = res[n], data[n]["onset"]
            if onset is None:
                print(f"{n:4d} {'B' if n in B else 'C':5} no onset found")
                continue
            t, p_now, p_fut, bc = (r["time_sec"], r["vap"]["p_now"][:, 0], r["vap"]["p_future"][:, 0],
                                   r["bc_det"]["p_bc_det"][:, 0])
            row = ([at(t, p_now, onset + s) for s in CHECK_S] + [at(t, p_fut, onset + s) for s in CHECK_S]
                   + [at(t, bc, onset + s, since=onset) for s in CHECK_S])
            table[n] = row
            part = "B" + ("s" if n in SHORT else "") if n in B else "C"
            print(f"{n:4d} {part:5} {onset:6.2f}  " + " ".join(f"{v:9.2f}" for v in row[:6]) + " "
                  + " ".join(f"{v:10.2f}" for v in row[6:]))
        names = [f"p_now@{s}" for s in CHECK_S] + [f"p_fut@{s}" for s in CHECK_S] + [f"bc_max@{s}" for s in CHECK_S]
        print("separation, interruptions above backchannels (1.00 = perfect; bc_det: backchannels above, so 1 - x):")
        for k, name in enumerate(names):
            bs = [table[n][k] for n in B if n in table]
            bss = [table[n][k] for n in B if n in table and n in SHORT]
            cs = [table[n][k] for n in C if n in table]
            flip = name.startswith("bc")
            s_all, s_short = separation(cs, bs) if flip else separation(bs, cs), \
                separation(cs, bss) if flip else separation(bss, cs)
            print(f"  {name:12} all B vs C {s_all}   short B (13, 15) vs C {s_short}")

        np.savez_compressed(out_dir / f"echo_{echo_arg}.npz", **{
            f"t{n}_{key}": val for n in order for key, val in (
                ("time", res[n]["time_sec"]), ("p_now", res[n]["vap"]["p_now"]),
                ("p_future", res[n]["vap"]["p_future"]), ("vad", res[n]["vap"]["vad"]),
                ("bc_det", res[n]["bc_det"]["p_bc_det"]),
                ("onset", np.array(np.nan if data[n]["onset"] is None else data[n]["onset"])))})
        if not args.no_plot:
            plot(out_dir / f"echo_{echo_arg}.png", B + C, B, SHORT, data, res, words, echo_arg)
            print(f"wrote {out_dir / f'echo_{echo_arg}.png'}")


def plot(path, numbers, B, SHORT, data, res, words, echo_arg) -> None:
    import json
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(len(numbers), 1, figsize=(11, 1.7 * len(numbers)), sharex=False)
    for ax, n in zip(axes, numbers):
        d, r, onset = data[n], res[n], data[n]["onset"]
        lo = max(0.0, (onset if onset is not None else d["span"][0]) - 3)
        hi = lo + 7
        env = lambda x: np.sqrt(np.convolve(x ** 2, np.ones(320) / 320, "same"))[::160]
        te = np.arange(len(d["robot"]))[::160] / RATE
        m = (te >= lo) & (te <= hi)
        scale = lambda e: e / (np.max(e[m]) + 1e-9)
        ax.fill_between(te[m], 0, scale(env(d["robot"]))[m], color="0.85", label="robot voice")
        ax.fill_between(te[m], 0, -scale(env(d["you"]))[m] * 0.6, color="tab:green", alpha=0.35, label="you")
        t = r["time_sec"]
        k = (t >= lo) & (t <= hi)
        ax.plot(t[k], r["vap"]["p_now"][k, 0], color="tab:blue", label="VAP p_now(you)")
        ax.plot(t[k], r["vap"]["p_future"][k, 0], color="tab:blue", ls="--", lw=1, label="VAP p_future(you)")
        ax.plot(t[k], r["bc_det"]["p_bc_det"][k, 0], color="tab:red", label="bc_det(you)")
        if onset is not None:
            for s, ls in zip((0,) + CHECK_S, ("-", ":", ":", ":")):
                ax.axvline(onset + s, color="k", lw=0.8, ls=ls)
        ax.set_ylim(-0.65, 1.05)
        ax.set_xlim(lo, hi)
        try:
            said = json.loads(words[n].read_text()).get("text", "")
        except (OSError, ValueError):
            said = ""
        tag = ("interruption" + (" (short)" if n in SHORT else "")) if n in B else "backchannel"
        ax.set_title(f"turn {n}: {tag}   asked: {said[:70]}", fontsize=8, loc="left")
        ax.tick_params(labelsize=7)
    axes[0].legend(fontsize=7, ncol=5, loc="upper left")
    axes[-1].set_xlabel("seconds into the turn (solid line: you start; dotted: +0.3 / 0.5 / 0.7 s)")
    fig.suptitle(f"VAP + backchannel detection, echo {echo_arg}", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=110)


if __name__ == "__main__":
    main()
