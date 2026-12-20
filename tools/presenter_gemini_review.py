"""Gemini check-over and ranking of the presenter video shortlist (track G, notes/plans/presentation_plan.md).

Three steps (each skips work already done, so it can be rerun after an interruption):

  clips   cut short clips from 3 lectures per course with ffmpeg (no full downloads)
  review  send each course's clips + tools/prompts/presenter_review.md to Gemini, save its JSON verdict
  rank    combine the verdicts into ranking.md and gemini_scores.js (shown on the picking page)

Run with the Gemini SDK added on the fly (it is not a project dependency):

  uv run --with google-genai python tools/presenter_gemini_review.py clips  [--courses ID ...] [--tier strong maybe]
  uv run --with google-genai python tools/presenter_gemini_review.py review [--dry-run] [--model gemini-4-hydrogen]
  uv run --with google-genai python tools/presenter_gemini_review.py rank

API key: GEMINI_API_KEY in the environment, or a line GEMINI_API_KEY=... in secrets/gemini.env (gitignored).
Outputs go to logs/gesture/presenter/gemini/ (never committed: the clips are other people's videos).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCES = REPO / "tools/presenter_sources.toml"
PROMPT = REPO / "tools/prompts/presenter_review.md"
OUT = REPO / "logs/gesture/presenter/gemini"

# USD per 1M tokens (input, output), Gemini API Standard tier, checked 2026-12-11. Video counts as input.
PRICES = {
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00),
    "gemini-3.8-flash": (0.75, 3.75),  # rises to 1.50 / 7.50 on 2027-01-01
}

SCORE_KEYS = ["visibility", "free_standing", "gesture_amount", "gesture_variety", "gesture_clarity",
              "screen_pointing", "stage_movement", "audience_gaze", "robot_fit", "pose_tracking_ease"]
# Composite score used for the ranking (weights sum to 1). Visibility and free hands come first:
# without them the pose pipeline gets nothing usable, however good the speaker is.
WEIGHTS = {"visibility": 0.18, "free_standing": 0.14, "gesture_amount": 0.12, "gesture_variety": 0.08,
           "gesture_clarity": 0.12, "screen_pointing": 0.10, "stage_movement": 0.08, "audience_gaze": 0.04,
           "robot_fit": 0.08, "pose_tracking_ease": 0.06}
# Role leaderboards: which courses to mine for what.
ROLES = {"gestures": ["gesture_amount", "gesture_clarity", "gesture_variety", "visibility"],
         "stage (walking, turning)": ["stage_movement", "visibility", "free_standing", "pose_tracking_ease"],
         "screen pointing": ["screen_pointing", "visibility", "free_standing"]}

PCT = {"type": "integer", "minimum": 0, "maximum": 100}
SCORE = {"type": "integer", "minimum": 1, "maximum": 5}
SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {"type": "array", "items": {"type": "object", "properties": {
            "clip": {"type": "string", "description": "clip label as given"},
            "presenter_visible_pct": PCT, "standing_pct": PCT, "hands_free_pct": PCT,
            "board_writing_pct": PCT, "slides_on_screen_pct": PCT,
            "framing": {"type": "string", "enum": ["full_body", "knees_up", "thighs_up", "waist_up", "too_small", "mixed"]},
            "camera": {"type": "string", "enum": ["static", "slow_pan_or_zoom", "frequent_cuts"]},
            "usable_segments": {"type": "array", "items": {"type": "object", "properties": {
                "start": {"type": "string", "description": "mm:ss from clip start"},
                "end": {"type": "string", "description": "mm:ss from clip start"},
                "what": {"type": "string", "description": "e.g. 'beat gestures facing audience', 'turns and points at slide'"},
            }, "required": ["start", "end", "what"]}},
            "notes": {"type": "string"},
        }, "required": ["clip", "presenter_visible_pct", "standing_pct", "hands_free_pct", "board_writing_pct",
                        "slides_on_screen_pct", "framing", "camera", "usable_segments", "notes"]}},
        "speakers": {"type": "array", "items": {"type": "object", "properties": {
            "label": {"type": "string"}, "clips": {"type": "array", "items": {"type": "string"}},
            "overall": {"type": "integer", "minimum": 1, "maximum": 10}, "note": {"type": "string"},
        }, "required": ["label", "clips", "overall", "note"]}},
        "scores": {"type": "object", "properties": {k: SCORE for k in SCORE_KEYS}, "required": SCORE_KEYS},
        "gesture_types_seen": {"type": "array", "items": {"type": "string"}},
        "style_summary": {"type": "string", "description": "2-3 sentences on how this presenter moves"},
        "best_uses": {"type": "array", "items": {"type": "string", "enum": [
            "gesture_library", "stage_movement", "screen_pointing", "audience_gaze", "none"]}},
        "usable_minutes_per_hour": {"type": "integer", "minimum": 0, "maximum": 60,
                                    "description": "estimated minutes per lecture hour that pass all the 'good video' conditions"},
        "concerns": {"type": "array", "items": {"type": "string"}},
        "overall": {"type": "integer", "minimum": 1, "maximum": 10},
        "verdict": {"type": "string", "enum": ["strong", "maybe", "no"]},
    },
    "required": ["clips", "speakers", "scores", "gesture_types_seen", "style_summary", "best_uses",
                 "usable_minutes_per_hour", "concerns", "overall", "verdict"],
}


# ---------------------------------------------------------------- sources and lecture files

def load_sources(courses=None, tiers=None):
    src = tomllib.loads(SOURCES.read_text())["source"]
    if courses:
        src = [s for s in src if s["id"] in courses]
        missing = set(courses) - {s["id"] for s in src}
        if missing:
            sys.exit(f"not in {SOURCES.name}: {sorted(missing)}")
    elif tiers:
        src = [s for s in src if s["tier"] in tiers]
    return src


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "presenter-shortlist/0.1"})
    return urllib.request.urlopen(req, timeout=60).read()


def lecture_urls(s, n):
    """n lecture video URLs spread over the course (skips exercises, recitations, problem sets)."""
    if "archive.org" in s["files"]:
        ident = s["files"].rstrip("/").split("/")[-1]
        meta = json.loads(_get(f"https://archive.org/metadata/{ident}"))
        names = sorted(f["name"] for f in meta["files"] if f["name"].lower().endswith(".mp4"))
        lec = [x for x in names if not re.search(r"exercise|recitation|_ps|problem|intro", x, re.I)] or names
        base = f"https://archive.org/download/{ident}/"
        lec = [base + urllib.parse.quote(x) for x in lec]
    else:  # Stanford Engineering Everywhere
        page = _get(f"https://see.stanford.edu/Course/{s['id']}").decode("utf8", "replace")
        lec = ["https://see.stanford.edu" + p
               for p in sorted(set(re.findall(r"/videos/courses/see/[^\"']+?\.mp4", page)))]
    if not lec:
        raise RuntimeError("no lecture videos found")
    # skip the first and last lecture (often admin / review); spread the rest evenly
    inner = lec[1:-1] if len(lec) > 4 else lec
    idx = sorted({round(i * (len(inner) - 1) / max(n - 1, 1)) for i in range(n)})
    return [inner[i] for i in idx]


def duration(url):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", url],
                       capture_output=True, text=True, timeout=120)
    return float(r.stdout.strip())


def cut(url, start, length, dst):
    tmp = dst.with_suffix(".part.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.0f}", "-i", url, "-t", f"{length:.0f}",
                    "-c", "copy", "-movflags", "+faststart", str(tmp)], check=True, timeout=900)
    tmp.rename(dst)


def make_clips(s, args):
    d = OUT / "clips" / s["id"]
    index = d / "clips.json"
    if index.exists():
        return f"{s['id']}: clips already cut"
    d.mkdir(parents=True, exist_ok=True)
    clips = []
    for li, url in enumerate(lecture_urls(s, args.lectures), 1):
        dur = duration(url)
        length = min(args.clip_seconds, dur / (args.clips_per_lecture + 1))
        for ci in range(args.clips_per_lecture):
            # spread the clips over the middle 80% of the lecture
            start = dur * (0.1 + 0.8 * (ci + 0.5) / args.clips_per_lecture) - length / 2
            label = f"L{li}{'abcdefgh'[ci]}"
            dst = d / f"{label}.mp4"
            if not dst.exists():
                cut(url, start, length, dst)
            clips.append({"label": label, "file": dst.name, "url": url, "start_s": round(start, 1),
                          "length_s": round(length, 1), "lecture": Path(urllib.parse.unquote(url)).name})
    index.write_text(json.dumps(clips, indent=1))
    return f"{s['id']}: {len(clips)} clips"


def cmd_clips(args):
    src = load_sources(args.courses, args.tier)
    with cf.ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(make_clips, s, args): s["id"] for s in src}
        for f in cf.as_completed(futs):
            try:
                print(f.result(), flush=True)
            except Exception as e:  # keep going; rerun to retry
                print(f"{futs[f]}: FAILED {e!r:.300}", flush=True)


# ---------------------------------------------------------------- Gemini review

def client():
    from google import genai
    key = os.environ.get("GEMINI_API_KEY")
    env = REPO / "secrets/gemini.env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        sys.exit("No Gemini key: set GEMINI_API_KEY or put GEMINI_API_KEY=... in secrets/gemini.env")
    return genai.Client(api_key=key)


def fmt_s(x):
    return f"{int(x // 60)}:{int(x % 60):02d}"


def build_prompt(s, clips):
    lines = [f"- **{c['label']}**: lecture file `{c['lecture']}`, from {fmt_s(c['start_s'])} to "
             f"{fmt_s(c['start_s'] + c['length_s'])} of that lecture" for c in clips]
    return (PROMPT.read_text().replace("{n_clips}", str(len(clips))).replace("{title}", s["title"])
            .replace("{clip_list}", "\n".join(lines)))


def estimate_tokens(clips, fps, per_frame=258, audio_per_s=32):
    """Upper-end estimate (older docs: 258 tokens per frame; newer models list 70 at default resolution)."""
    secs = sum(c["length_s"] for c in clips)
    return int(secs * (fps * per_frame + audio_per_s)) + 3000


class DailyQuota(RuntimeError):
    """The free tier's requests-per-day limit is used up: retrying won't help until it resets."""


STOP = threading.Event()  # set on DailyQuota so queued courses don't start


def review_one(cl, s, args):
    from google.genai import types
    if STOP.is_set():
        raise DailyQuota("skipped: daily quota already used up")
    d = OUT / "clips" / s["id"]
    out = OUT / "reviews" / f"{s['id']}.json"
    clips = json.loads((d / "clips.json").read_text())[: args.max_clips]
    uploaded = []
    try:
        for c in clips:
            f = cl.files.upload(file=str(d / c["file"]))
            while f.state is None or f.state.name == "PROCESSING":
                time.sleep(3)
                f = cl.files.get(name=f.name)
            if f.state.name != "ACTIVE":
                raise RuntimeError(f"upload of {c['file']} ended in state {f.state.name}")
            uploaded.append(f)
        parts = []
        for c, f in zip(clips, uploaded):
            parts.append(types.Part(text=f"Clip {c['label']}:"))
            parts.append(types.Part(file_data=types.FileData(file_uri=f.uri, mime_type=f.mime_type),
                                    video_metadata=types.VideoMetadata(fps=args.fps)))
        parts.append(types.Part(text=build_prompt(s, clips)))
        cfg = types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=SCHEMA)
        if args.media_resolution:
            cfg.media_resolution = getattr(types.MediaResolution, f"MEDIA_RESOLUTION_{args.media_resolution.upper()}")
        r, verdict, last = None, None, None
        for attempt in range(args.tries):
            try:
                r = cl.models.generate_content(model=args.model, contents=[types.Content(role="user", parts=parts)],
                                               config=cfg)
                verdict = json.loads(r.text)
                break
            except Exception as e:  # rate limits (429), overloads, a rare malformed reply
                if "PerDay" in str(e):
                    STOP.set()
                    m = re.search(r"retry in ((?:\d+h)?(?:\d+m)?\d+)(?:\.\d+)?s", str(e))
                    raise DailyQuota(f"daily quota used up{', resets in ' + m.group(1) + 's' if m else ''}") from None
                last = e
                if attempt == args.tries - 1:
                    break
                # every try counts against the free tier's 20 requests/day: wait minutes when the model is
                # overloaded (503), not seconds
                busy = "503" in str(e) or "UNAVAILABLE" in str(e)
                wait = 180 * (attempt + 1) if busy else 20 * (attempt + 1)
                print(f"{s['id']}: try {attempt + 1} failed ({'model busy' if busy else type(e).__name__}), "
                      f"waiting {wait} s", flush=True)
                time.sleep(wait)
        if verdict is None:
            raise RuntimeError(f"gave up after {args.tries} tries: {last!r:.300}")
        u = r.usage_metadata
        tin, tout = (u.prompt_token_count or 0), (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
        pin, pout = PRICES.get(args.model, (0, 0))
        rec = {"course": s["id"], "model": args.model, "fps": args.fps, "media_resolution": args.media_resolution,
               "reviewed": time.strftime("%Y-%m-%d %H:%M"), "clips": clips,
               "usage": {"input_tokens": tin, "output_tokens": tout,
                         "usd_est": round(tin / 1e6 * pin + tout / 1e6 * pout, 4)},
               "verdict": verdict}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rec, indent=1))
        return f"{s['id']}: overall {verdict['overall']}/10, {verdict['verdict']}  ({tin:,} in / {tout:,} out, ~${rec['usage']['usd_est']})"
    finally:
        for f in uploaded:
            try:
                cl.files.delete(name=f.name)
            except Exception:
                pass


def cmd_review(args):
    src = load_sources(args.courses, args.tier)
    todo, total_est = [], 0
    for s in src:
        idx = OUT / "clips" / s["id"] / "clips.json"
        if not idx.exists():
            print(f"{s['id']}: no clips yet (run 'clips' first), skipped")
            continue
        if (OUT / "reviews" / f"{s['id']}.json").exists() and not args.redo:
            continue
        clips = json.loads(idx.read_text())[: args.max_clips]
        total_est += estimate_tokens(clips, args.fps)
        todo.append(s)
    pin, _ = PRICES.get(args.model, (0, 0))
    print(f"{len(todo)} courses to review with {args.model} at {args.fps} fps: about {total_est / 1e6:.1f}M input "
          f"tokens at most (~${total_est / 1e6 * pin:.0f} on the paid tier; newer models count fewer tokens per frame, "
          f"so likely well under that)")
    if args.dry_run or not todo:
        return
    cl = client()
    with cf.ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(review_one, cl, s, args): s["id"] for s in todo}
        quota_msg = None
        for f in cf.as_completed(futs):
            try:
                print(f.result(), flush=True)
            except DailyQuota as e:
                quota_msg = quota_msg or str(e)
            except Exception as e:
                print(f"{futs[f]}: FAILED {e!r:.300}", flush=True)
    if quota_msg:
        left = sum(not (OUT / "reviews" / f"{s['id']}.json").exists() for s in todo)
        print(f"Stopped: {quota_msg}. {left} courses left; run 'review' again after the reset (finished ones are skipped).")


# ---------------------------------------------------------------- ranking

def cmd_rank(args):
    src = {s["id"]: s for s in load_sources()}
    rows = []
    for p in sorted((OUT / "reviews").glob("*.json")):
        rec = json.loads(p.read_text())
        v, s = rec["verdict"], src.get(rec["course"], {})
        sc = v["scores"]
        comp = sum(WEIGHTS[k] * sc[k] for k in SCORE_KEYS)  # 1..5
        rows.append({"id": rec["course"], "title": s.get("title", rec["course"]), "my_tier": s.get("tier", "?"),
                     "hours": s.get("hours_est", 0), "v": v, "comp": comp, "usd": rec["usage"]["usd_est"]})
    if not rows:
        sys.exit("no reviews yet")
    rows.sort(key=lambda r: (-r["comp"], -r["v"]["overall"]))
    L = ["# Presenter shortlist: Gemini review", "",
         f"{len(rows)} courses, model {json.loads(next((OUT / 'reviews').glob('*.json')).read_text())['model']}, "
         f"total ~${sum(r['usd'] for r in rows):.2f}. Composite = weighted 1–5 scores (weights in "
         "`tools/presenter_gemini_review.py`). 'Usable h' = course hours × Gemini's usable minutes per hour.", "",
         "| # | Course | Composite | Gemini /10 | Gemini says | My tier | Usable h | Best for |",
         "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        v = r["v"]
        flag = " ⚠" if v["verdict"] != r["my_tier"] else ""
        L.append(f"| {i} | {r['title']} (`{r['id']}`) | {r['comp']:.2f} | {v['overall']} | {v['verdict']}{flag} | "
                 f"{r['my_tier']} | {r['hours'] * v['usable_minutes_per_hour'] / 60:.1f} | {', '.join(v['best_uses'])} |")
    L += ["", "⚠ = Gemini's verdict differs from the frame-based tier: worth a look.", ""]
    for role, keys in ROLES.items():
        top = sorted(rows, key=lambda r: -sum(r["v"]["scores"][k] for k in keys))[:8]
        L += [f"## Top for {role}", ""]
        L += [f"{i}. {r['title']}: " + ", ".join(f"{k} {r['v']['scores'][k]}" for k in keys) for i, r in enumerate(top, 1)]
        L.append("")
    L += ["## Per course", ""]
    for r in rows:
        v = r["v"]
        L += [f"### {r['title']} (`{r['id']}`)", "", v["style_summary"], "",
              "Scores: " + ", ".join(f"{k} {v['scores'][k]}" for k in SCORE_KEYS), "",
              "Gestures seen: " + ", ".join(v["gesture_types_seen"])]
        if v["concerns"]:
            L.append("Concerns: " + "; ".join(v["concerns"]))
        for sp in v["speakers"]:
            L.append(f"- Speaker **{sp['label']}** ({', '.join(sp['clips'])}): {sp['overall']}/10, {sp['note']}")
        for c in v["clips"]:
            segs = "; ".join(f"{x['start']}–{x['end']} {x['what']}" for x in c["usable_segments"]) or "none"
            L.append(f"- {c['clip']}: {c['framing']}, {c['camera']}, visible {c['presenter_visible_pct']}%, standing "
                     f"{c['standing_pct']}%, hands free {c['hands_free_pct']}%, board {c['board_writing_pct']}%. Good: {segs}")
        L.append("")
    (OUT / "ranking.md").write_text("\n".join(L))
    # for the picking page (logs/gesture/presenter/shortlist/index.html loads ../gemini/gemini_scores.js)
    js = {r["id"]: {"rank": i, "comp": round(r["comp"], 2), "overall": r["v"]["overall"], "verdict": r["v"]["verdict"],
                    "summary": r["v"]["style_summary"], "uses": r["v"]["best_uses"]} for i, r in enumerate(rows, 1)}
    (OUT / "gemini_scores.js").write_text("window.GEMINI = " + json.dumps(js, indent=1) + ";\n")
    print(f"wrote {OUT / 'ranking.md'} and gemini_scores.js ({len(rows)} courses)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("clips", "review", "rank"):
        p = sub.add_parser(name)
        if name == "rank":
            continue
        p.add_argument("--courses", nargs="+", help="course ids (default: all in the chosen tiers)")
        p.add_argument("--tier", nargs="+", default=["strong", "maybe"])
        p.add_argument("--workers", type=int, default=4 if name == "clips" else 2)
        if name == "clips":
            p.add_argument("--lectures", type=int, default=3)
            p.add_argument("--clips-per-lecture", type=int, default=2)
            p.add_argument("--clip-seconds", type=float, default=180)
        else:
            p.add_argument("--model", default="gemini-4-hydrogen")
            p.add_argument("--fps", type=float, default=1.0, help="frames per second Gemini samples (gestures: 1-2)")
            p.add_argument("--media-resolution", choices=["low", "medium", "high"], default=None)
            p.add_argument("--max-clips", type=int, default=10, help="Gemini takes at most 10 videos per request")
            p.add_argument("--dry-run", action="store_true", help="only print the token / cost estimate")
            p.add_argument("--redo", action="store_true", help="review again even if a review exists")
            p.add_argument("--tries", type=int, default=2, help="requests per course at most (each counts against the daily quota)")
    args = ap.parse_args()
    {"clips": cmd_clips, "review": cmd_review, "rank": cmd_rank}[args.cmd](args)


if __name__ == "__main__":
    main()
