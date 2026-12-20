"""Word timings for the presenter takes (track G, G2 "audio + words"): Whisper on each whole lecture, then one Praat
TextGrid per take (tier ``words``, times from the take's start) in the format BEAT2's ``textgrid/`` uses, so
``booster_mjlab.gesture.textgrid.read_words`` and the label tools read them unchanged.

Whole lectures, not shots: Whisper does better with the surrounding sentences, and a shot can start mid-word.
Words are lower-case without punctuation, like BEAT2's. A word belongs to the take its start falls in.

Run with the speech project's venv (faster-whisper is installed there, the models are cached):
    speech/.venv/bin/python tools/presenter_words.py --spec tools/datasets/presenter_v0.toml [--model large-v3-turbo]
Writes <out_dir>/words/<course>_<lecture>.json (every word of the lecture) and <out_dir>/textgrid/<take>.TextGrid.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import tomllib
from pathlib import Path

MODELS = {"large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
          "distil-large-v3": "Systran/faster-distil-whisper-large-v3"}


def clean(word: str) -> str:
    return re.sub(r"[^\w']+", "", word.lower()).strip("'")


def transcribe(path: Path, model) -> list[dict]:
    segments, info = model.transcribe(str(path), language="en", word_timestamps=True, vad_filter=True,
                                      condition_on_previous_text=True)
    words = []
    for s in segments:
        for w in s.words or []:
            text = clean(w.word)
            if text:
                words.append({"w": text, "a": round(w.start, 3), "b": round(w.end, 3), "p": round(w.probability, 3)})
    return words


def textgrid(words: list[tuple[str, float, float]], dur: float) -> str:
    """BEAT2-style TextGrid: tier ``words`` with empty intervals filling the gaps."""
    iv, t = [], 0.0
    for w, a, b in words:
        a, b = max(a, t), min(max(b, a + 0.01), dur)
        if a >= dur or b <= a:
            continue
        if a > t + 1e-3:
            iv.append((t, a, ""))
        iv.append((a, b, w))
        t = b
    if t < dur - 1e-3:
        iv.append((t, dur, ""))
    out = ['File type = "ooTextFile"', 'Object class = "TextGrid"', "", "xmin = 0.0", f"xmax = {dur:.3f}",
           "tiers? <exists>", "size = 1", "item []:", "\titem [1]:", '\t\tclass = "IntervalTier"',
           '\t\tname = "words"', "\t\txmin = 0.0", f"\t\txmax = {dur:.3f}", f"\t\tintervals: size = {len(iv)}"]
    for i, (a, b, w) in enumerate(iv, 1):
        out += [f"\t\t\tintervals [{i}]:", f"\t\t\t\txmin = {a:.3f}", f"\t\t\t\txmax = {b:.3f}", f'\t\t\t\ttext = "{w}"']
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--model", default="large-v3-turbo", choices=list(MODELS))
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    spec = tomllib.loads(args.spec.read_text())
    data_dir, out_dir = Path(spec["data_dir"]).expanduser(), Path(spec["out_dir"]).expanduser()
    takes = json.loads((out_dir / "takes.json").read_text())
    (out_dir / "words").mkdir(parents=True, exist_ok=True)
    (out_dir / "textgrid").mkdir(parents=True, exist_ok=True)

    model = None
    for sp in spec["speaker"]:
        for lec in sp["lectures"]:
            stem = f"{sp['course']}_{Path(lec).stem}"
            wj = out_dir / "words" / f"{stem}.json"
            raw = data_dir / "raw" / sp["course"] / lec
            if args.force or not wj.exists() or wj.stat().st_mtime < raw.stat().st_mtime:
                if model is None:
                    from faster_whisper import WhisperModel
                    model = WhisperModel(MODELS[args.model], device=args.device, compute_type=args.compute_type,
                                         cpu_threads=args.threads)
                t0 = time.monotonic()
                words = transcribe(raw, model)
                wj.write_text(json.dumps({"model": args.model, "video": lec, "words": words}))
                print(f"[words] {stem}: {len(words)} words in {time.monotonic() - t0:.0f} s", flush=True)
            words = json.loads(wj.read_text())["words"]
            n = 0
            for t in takes:
                if t["speaker"] != sp["id"] or t["lecture"] != lec:
                    continue
                inside = [(w["w"], w["a"] - t["start"], w["b"] - t["start"]) for w in words
                          if t["start"] <= w["a"] < t["end"]]
                (out_dir / "textgrid" / f"{t['take']}.TextGrid").write_text(textgrid(inside, t["end"] - t["start"]))
                n += 1
            print(f"[textgrid] {stem}: {n} takes", flush=True)


if __name__ == "__main__":
    main()
