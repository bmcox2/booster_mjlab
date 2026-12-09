"""Barge-in settings sweep (notes/plans/barge_in_plan.md B3): a session recorded with notes/guides/barge_in_test_script.md, scored
per script part, for a grid of detector settings and several simulated echo levels.

    cd speech && uv run python bench/bargein_sweep.py runs/<session> [--a 1-10 --b 11,12,... --c 22-26 --short 13,15]

Part A: quiet replies (any duck / stop is false). Part B: you talked over it (caught = a stop after you started; the
speed is from your first sound, found by VAD on the recorded mic: record with a headset). Part C: backchannels only
(a stop is false). Each turn is run through the simulator + canceller once per echo level and cached next to the
session (_sweep_cache/), then the detector runs from the cache, so the grid is fast.
"""
import argparse, sys, itertools, pickle, numpy as np, soundfile as sf
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent)); import bargein_bench as b
from speech.echo import EchoSimulator, make_canceller
from speech.bargein import BargeInDetector, playback_level
from speech.vad import SpeechDetector, FRAME
def turns(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        a, _, z = part.partition("-")
        out += list(range(int(a), int(z) + 1)) if z else [int(a)]
    return out


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("session", type=Path)
ap.add_argument("--a", default="1-10"); ap.add_argument("--b", default="11-16,19-21"); ap.add_argument("--c", default="22-26")
ap.add_argument("--short", default="13,15", help="part B turns with a cut-in too short for the length rule")
ap.add_argument("--echo", default="none,-10,-5,0,5", help="simulated echo levels (dB vs the speaker signal)")
args = ap.parse_args()
SESSION = args.session; CACHE = SESSION / "_sweep_cache"; CACHE.mkdir(exist_ok=True)
A, B, C, SHORT = turns(args.a), turns(args.b), turns(args.c), set(turns(args.short))

def prepared(echo):
    f = CACHE / f"echo_{echo}.pkl"
    if f.exists(): return pickle.loads(f.read_bytes())
    out, aec = {}, make_canceller("webrtc")
    for n in list(A) + B + list(C):
        d, _ = sf.read(SESSION / f"turn_{n:02d}" / "duplex.wav", dtype="float32", always_2d=True)
        mic, voice = d[:, 0], d[:, 1]
        onsets = b.speech_onsets(mic)
        m = mic if echo is None else EchoSimulator({"echo_db": echo, "delay_ms": 60, "decay_ms": 250, "noise_db": -50}, seed=n).offline(mic, voice)
        lag = b.lag_ms(np.stack([m, voice], 1)); ref = np.roll(voice, int(round((lag - b.ALIGN_MS) * 16)))
        clean = aec.offline(m, ref)
        vad = SpeechDetector()
        frames = []
        levels = [((i * 320) / 16000, float(np.sqrt(np.mean(voice[i*320:(i+1)*320] ** 2)))) for i in range(len(voice) // 320)]
        span = b.speaking_span(voice)
        for i in range(0, len(clean) - FRAME + 1, FRAME):
            fr = clean[i:i + FRAME]; t = (i + FRAME) / 16000
            frames.append((t, float(np.sqrt(np.mean(fr * fr))), vad.prob(fr), playback_level(levels, t)))
        out[n] = {"frames": frames, "span": span, "onsets": onsets}
    f.write_bytes(pickle.dumps(out)); return out

def score(data, s):
    det = BargeInDetector(s); res = {"A_duck": 0, "A_stop": 0, "B_caught": 0, "B_lat": [], "B_long_caught": 0, "C_stop": 0, "C_duck": 0}
    for n, d in data.items():
        ratio = det.ratio_db; det = BargeInDetector({**s, "echo_ratio_db": ratio}) if n > 1 else det
        sp = d["span"]
        if sp is None: continue
        for t, rms, p, ref in d["frames"]:
            if sp[0] <= t <= sp[1]: det.feed(t, rms, p, ref)
        acts = det.actions; stops = [a["t"] for a in acts if a["action"] == "stop"]; ducks = [a["t"] for a in acts if a["action"] == "duck"]
        on = [o for o in d["onsets"] if sp[0] - 0.3 <= o <= sp[1]]
        if n in A: res["A_duck"] += len(ducks); res["A_stop"] += len(stops)
        elif n in B:
            if stops and on and stops[0] >= on[0] - 0.3:
                res["B_caught"] += 1; res["B_lat"].append(stops[0] - on[0]); res["B_long_caught"] += n not in SHORT
        else: res["C_stop"] += len(stops); res["C_duck"] += len(ducks)
    res["B_lat"] = float(np.median(res["B_lat"])) if res["B_lat"] else None
    return res

if __name__ == "__main__":
    base = {"threshold": 0.7, "min_speech_ms": 300, "confirm_ms": 700, "unduck_ms": 100, "echo_margin_db": 6, "echo_ratio_db": 0}
    echoes = [None if e == "none" else float(e) for e in args.echo.split(",")]
    data = {e: prepared(e) for e in echoes}
    grid = list(itertools.product([0.5, 0.7], [200, 300], [500, 700], [100, 250, 400]))
    rows = []
    for thr, ms, conf, und in grid:
        s = {**base, "threshold": thr, "min_speech_ms": ms, "confirm_ms": conf, "unduck_ms": und}
        r = {e: score(data[e], s) for e in echoes}
        rows.append(((thr, ms, conf, und), r))
    def fmt(r): return f"A {r['A_duck']}d/{r['A_stop']}s  B {r['B_long_caught']}/{len(B) - len(SHORT & set(B))} long {r['B_caught']}/{len(B)} all {('%.2f' % r['B_lat']) if r['B_lat'] is not None else ' -  '}s  C {r['C_stop']}s/{r['C_duck']}d"
    print(f"settings (threshold, duck ms, confirm ms, unduck ms) | per echo level: {args.echo} dB")
    for k, r in rows:
        print(k, " | ".join(fmt(r[e]) for e in echoes))
