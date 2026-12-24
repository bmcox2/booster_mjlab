"""Word timings for the presenter takes (track G, G2 "audio + words"): Whisper on the kept shots of each lecture, then one Praat
TextGrid per take (tier ``words``, times from the take's start) in the format BEAT2's ``textgrid/`` uses, so
``booster_mjlab.gesture.textgrid.read_words`` and the label tools read them unchanged.

Only the kept shots, each with `--pad` seconds around it (overlapping ones joined): Whisper does better with some of the
surrounding speech and a shot can start mid-word, but most of a lecture is never used (v2: 1136 of 3281 min). Beam 1 is
~1.6x faster than beam 5 for ~2 points less word agreement with the pilot's transcript (2026-12-22).
The shots come from <out_dir>/audio + the shot lists, not takes.json, which holds only the last run's --speakers.
Words are lower-case without punctuation, like BEAT2's. A word belongs to the take its start falls in.

Run with the speech project's venv (faster-whisper is installed there, the models are cached):
    speech/.venv/bin/python tools/presenter_words.py --spec tools/datasets/presenter_v0.toml [--speakers 101_zelenski] [--lectures L25]
Writes <out_dir>/words/<course>_<lecture>.json (the words + the `spans` transcribed; no `spans` = whole lecture) and <out_dir>/textgrid/<take>.TextGrid.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import tomllib
from pathlib import Path

from presenter_split import split_shot

SR = 16000
MODELS = {"large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
          "distil-large-v3": "Systran/faster-distil-whisper-large-v3"}


def clean(word: str) -> str:
    return re.sub(r"[^\w']+", "", word.lower()).strip("'")


def lecture_id(file: str) -> str:  # same as presenter_batch.lecture_id (not importable from the speech venv)
    return f"L{int(re.findall(r'(\d+)', Path(file).stem)[-1]):02d}"


def lecture_takes(sp: dict, lec: str, data_dir: Path, out_dir: Path, max_s: float | None = None) -> list[dict]:
    """The lecture's takes (kept shots, and the pieces of those longer than the spec's `max_shot_s`): those
    presenter_batch cut a wav for, with their times in the lecture."""
    lid = lecture_id(lec)
    shots = json.loads((data_dir / "shots" / sp["course"] / f"{lid}.json").read_text())["shots"]
    takes = []
    for shot in shots:
        ps = split_shot(shot, max_s)
        takes += [dict(take=f"{sp['id']}_{lid}_{s['shot']}", start=s["start"], end=s["end"])
                  for s in (ps if ps == [shot] else [shot, *ps])]
    return [t for t in takes if (out_dir / "audio" / f"{t['take']}.wav").exists()]


def padded_spans(takes: list[dict], pad: float) -> list[tuple[float, float]]:
    """[start, end] of every take widened by `pad` seconds each side, overlapping ones joined, in time order."""
    out: list[tuple[float, float]] = []
    for a, b in sorted((max(0.0, t["start"] - pad), t["end"] + pad) for t in takes):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def covered(takes: list[dict], cache: dict) -> bool:
    """Does a words file already hold every take? (Files from before 2026-12-22 have no spans: whole lectures.)"""
    spans = cache.get("spans")
    return spans is None or all(any(a <= t["start"] and t["end"] <= b for a, b in spans) for t in takes)


def digit_tokens(vocab: dict[str, int]) -> list[int]:
    """Text tokens with a digit in them: blocked, so Whisper spells numbers out ("ten", not "10"; the counting-gesture
    search needs the spoken words). Special tokens like <|0.00|> are timestamps and stay."""
    return sorted(i for t, i in vocab.items() if any(c in "0123456789" for c in t) and not t.startswith("<|"))


def transcribe(audio, spans: list[tuple[float, float]], model, beam: int) -> list[dict]:
    """Words of the 16 kHz lecture audio inside the spans, with times from the start of the lecture."""
    suppress = [-1, *digit_tokens(model.hf_tokenizer.get_vocab())]  # -1 = Whisper's own default list
    words = []
    for a, b in spans:
        segments, _ = model.transcribe(audio[int(a * SR):int(b * SR)], language="en", word_timestamps=True,
                                       vad_filter=True, beam_size=beam, condition_on_previous_text=False,
                                       suppress_tokens=suppress)
        for s in segments:
            for w in s.words or []:
                text = clean(w.word)
                if text:
                    words.append({"w": text, "a": round(a + w.start, 3), "b": round(a + w.end, 3),
                                  "p": round(w.probability, 3)})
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
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--pad", type=float, default=10.0, help="seconds of lecture audio kept on each side of a shot")
    ap.add_argument("--speakers", nargs="+", default=None, help="only these speaker ids")
    ap.add_argument("--lectures", nargs="+", default=None, help="only these lectures, e.g. L25")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    spec = tomllib.loads(args.spec.read_text())
    data_dir, out_dir = Path(spec["data_dir"]).expanduser(), Path(spec["out_dir"]).expanduser()
    for d in ("words", "textgrid"):
        (out_dir / d).mkdir(parents=True, exist_ok=True)
    unknown = set(args.speakers or []) - {sp["id"] for sp in spec["speaker"]}
    if unknown:
        ap.error(f"--speakers: not in the spec: {sorted(unknown)}")

    model = None
    for sp in spec["speaker"]:
        if args.speakers and sp["id"] not in args.speakers:
            continue
        for lec in sp["lectures"]:
            if args.lectures and lecture_id(lec) not in args.lectures:
                continue
            stem = f"{sp['course']}_{Path(lec).stem}"
            wj = out_dir / "words" / f"{stem}.json"
            raw = data_dir / "raw" / sp["course"] / lec
            takes = lecture_takes(sp, lec, data_dir, out_dir, spec.get("max_shot_s"))
            if not takes:
                print(f"[words] {stem}: no takes", flush=True)
                continue
            cache = json.loads(wj.read_text()) if wj.exists() and wj.stat().st_mtime >= raw.stat().st_mtime else None
            if args.force or cache is None or not covered(takes, cache):
                from faster_whisper.audio import decode_audio
                if model is None:
                    from faster_whisper import WhisperModel
                    model = WhisperModel(MODELS[args.model], device=args.device, compute_type=args.compute_type,
                                         cpu_threads=args.threads)
                t0 = time.monotonic()
                spans = padded_spans(takes, args.pad)
                cache = {"model": args.model, "beam": args.beam, "spelled_numbers": True, "video": lec, "spans": spans,
                         "words": transcribe(decode_audio(str(raw), sampling_rate=SR), spans, model, args.beam)}
                tmp = wj.with_suffix(".part")  # never leave a half-written file that looks finished
                tmp.write_text(json.dumps(cache))
                tmp.replace(wj)
                print(f"[words] {stem}: {len(cache['words'])} words from {sum(b - a for a, b in spans) / 60:.1f} min in "
                      f"{len(spans)} spans, {time.monotonic() - t0:.0f} s", flush=True)
            for t in takes:
                inside = [(w["w"], w["a"] - t["start"], w["b"] - t["start"]) for w in cache["words"]
                          if t["start"] <= w["a"] < t["end"]]
                (out_dir / "textgrid" / f"{t['take']}.TextGrid").write_text(textgrid(inside, t["end"] - t["start"]))
            print(f"[textgrid] {stem}: {len(takes)} takes", flush=True)


if __name__ == "__main__":
    main()
