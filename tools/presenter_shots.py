"""Find the usable shots in a lecture video (track G, G2 "shots" stage; notes/plans/presentation_plan.md).

A usable shot: one continuous camera shot (no cut, no zoom) of at least --min-s seconds in which one main person
is visible and large enough for 3D pose estimation (box height >= --min-h of the frame) and nobody else of similar
size is in view. Slow pans are kept (GVHMR estimates the camera's rotation) but marked, so static shots can use
GVHMR's static-camera mode. Each shot is labeled with its framing from the 2D keypoints:
  full   = ankles visible in most samples        (walking / stance statistics can use it)
  knees  = knees visible, ankles mostly not       (gestures; legs come from the standing reference)
  upper  = cut above the knees                    (gestures only)

Method: PySceneDetect's content detector for cuts → YOLO11s-pose + ByteTrack on --fps samples per second →
camera motion between samples from ORB matches outside the person boxes (similarity transform: scale = zoom,
shift = pan) → runs of good samples inside a scene, split at zooms, short gaps bridged.

Runs in its own CPU environment (ultralytics + scenedetect, CPU torch):
  ~/robotics/envs/presenter-shots/bin/python tools/presenter_shots.py <video.mp4> --out <shots.json> [--sheet <png>]
Speed on the laptop CPU: ~85 ms per sample (yolo11s-pose), so ~17 min per 50-min lecture at 4 fps.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

MODEL_DIR = Path.home() / "robotics/data/presenter/models"
KNEES, ANKLES = (13, 14), (15, 16)  # COCO-17 keypoint indices
TORSO = (5, 6, 11, 12)  # shoulders + hips: a real person in view, not an arm at the frame edge


def scene_cuts(video: Path) -> list[tuple[float, float]]:
    """[start, end) seconds of each camera shot (PySceneDetect content detector)."""
    from scenedetect import ContentDetector, detect
    scenes = detect(str(video), ContentDetector(threshold=27.0, min_scene_len=15))
    if not scenes:  # one shot, no cut
        cap = cv2.VideoCapture(str(video))
        n, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
        return [(0.0, n / fps)]
    return [(a.get_seconds(), b.get_seconds()) for a, b in scenes]


def camera_motion(prev_gray, gray, masks) -> tuple[float, float]:
    """(log scale, shift in px) of the background between two frames; person boxes masked out."""
    mask = np.full(gray.shape, 255, np.uint8)
    for x0, y0, x1, y1 in masks:
        mask[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = 0
    orb = cv2.ORB_create(500)
    k1, d1 = orb.detectAndCompute(prev_gray, mask)
    k2, d2 = orb.detectAndCompute(gray, mask)
    if d1 is None or d2 is None or len(k1) < 20 or len(k2) < 20:
        return 0.0, 0.0
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(matches) < 15:
        return 0.0, 0.0
    p1 = np.float32([k1[m.queryIdx].pt for m in matches])
    p2 = np.float32([k2[m.trainIdx].pt for m in matches])
    M, inl = cv2.estimateAffinePartial2D(p1, p2, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if M is None or inl is None or inl.sum() < 12:
        return 0.0, 0.0
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    return float(np.log(scale)), float(np.hypot(M[0, 2], M[1, 2]))


def sample(video: Path, scenes, args) -> list[dict]:
    """One record per sampled frame: scene index, main person box + keypoint confidences, camera motion."""
    from ultralytics import YOLO
    model = YOLO(str(MODEL_DIR / args.model))
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, int(round(fps / args.fps)))
    starts = [int(round(a * fps)) for a, _ in scenes]
    scene_of = np.zeros(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) + 1, int)
    for i, s in enumerate(starts):
        scene_of[s:] = i
    recs, prev, prev_scene, i, t0 = [], None, -1, 0, time.time()
    while True:
        if i % step:
            if not cap.grab():
                break
            i += 1
            continue
        ok, frame = cap.read()
        if not ok:
            break
        sc = int(scene_of[min(i, len(scene_of) - 1)])
        r = model.track(frame, persist=sc == prev_scene, verbose=False, tracker="bytetrack.yaml", classes=[0])[0]
        boxes = r.boxes.xyxy.numpy() if len(r.boxes) else np.zeros((0, 4))
        heights = boxes[:, 3] - boxes[:, 1] if len(boxes) else np.zeros(0)
        rec = dict(t=i / fps, scene=sc, n=len(boxes), h=0.0, second_h=0.0, torso=0.0, knee=0.0, ankle=0.0, box=None, zoom=0.0, shift=0.0)
        if len(boxes):
            order = np.argsort(-heights)
            m = order[0]
            conf = r.keypoints.conf.numpy()[m] if r.keypoints is not None and r.keypoints.conf is not None else np.zeros(17)
            rec.update(h=float(heights[m] / H), second_h=float(heights[order[1]] / H) if len(order) > 1 else 0.0,
                       torso=float(conf[list(TORSO)].min()), knee=float(conf[list(KNEES)].min()), ankle=float(conf[list(ANKLES)].min()),
                       box=[round(float(v), 1) for v in boxes[m]],
                       id=int(r.boxes.id[m]) if r.boxes.id is not None else -1)
        gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (W // 2, H // 2))
        if prev is not None and sc == prev_scene:
            rec["zoom"], rec["shift"] = camera_motion(prev, gray, boxes / 2)
        prev, prev_scene = gray, sc
        recs.append(rec)
        if len(recs) % 2000 == 0:
            print(f"  {video.name}: {i / fps / 60:.1f} min in {time.time() - t0:.0f} s", flush=True)
        i += 1
    return recs


def shots_from(recs: list[dict], scenes, args) -> list[dict]:
    dt = 1.0 / args.fps
    good = np.array([r["h"] >= args.min_h and r["torso"] >= 0.5 and r["second_h"] < args.other_frac * r["h"] for r in recs])
    # a zoom is a sustained scale change: single-sample spikes on low-texture backgrounds (chalkboards) alternate
    # in sign and cancel, so sum log-scale over a 1 s window (within a scene) before thresholding
    win = max(1, int(round(args.fps)))
    zs = np.array([r["zoom"] for r in recs])
    sc = np.array([r["scene"] for r in recs])
    zoom = np.zeros(len(recs), bool)
    for k in range(len(recs)):
        j = slice(max(0, k - win + 1), k + 1)
        zoom[k] = abs(zs[j][sc[j] == sc[k]].sum()) > args.zoom_per_s
    # bridge single-sample dropouts (a missed detection), never across scenes or zooms
    for k in range(1, len(recs) - 1):
        if not good[k] and good[k - 1] and good[k + 1] and recs[k - 1]["scene"] == recs[k + 1]["scene"] and not zoom[k]:
            good[k] = True
    shots, k = [], 0
    while k < len(recs):
        if not good[k]:
            k += 1
            continue
        j = k + 1
        while j < len(recs) and good[j] and not zoom[j] and recs[j]["scene"] == recs[k]["scene"]:
            j += 1
        seg = recs[k:j]
        a, b = seg[0]["t"] + args.trim_s, seg[-1]["t"] + dt - args.trim_s
        if b - a >= args.min_s:
            ankle = np.mean([r["ankle"] >= 0.5 for r in seg])
            knee = np.mean([r["knee"] >= 0.5 for r in seg])
            framing = "full" if ankle >= 0.7 else "knees" if knee >= 0.7 else "upper"
            pan = float(np.sum([r["shift"] for r in seg[1:]]) * 2 / (b - a))  # px/s at full resolution
            shots.append(dict(start=round(a, 2), end=round(b, 2), dur=round(b - a, 2), framing=framing,
                              ankle_frac=round(float(ankle), 2), knee_frac=round(float(knee), 2),
                              person_h=round(float(np.median([r["h"] for r in seg])), 2),
                              pan_px_s=round(pan, 1), static=pan < args.static_px_s, scene=seg[0]["scene"],
                              mid_box=seg[len(seg) // 2]["box"]))
        k = j
    for i, s in enumerate(shots):
        s["shot"] = f"s{i:03d}"
    return shots


def contact_sheet(video: Path, shots: list[dict], path: Path, cols: int = 6) -> None:
    cap = cv2.VideoCapture(str(video))
    tiles = []
    for s in shots:
        cap.set(cv2.CAP_PROP_POS_MSEC, (s["start"] + s["end"]) / 2 * 1000)
        ok, f = cap.read()
        if not ok:
            continue
        if s["mid_box"]:
            x0, y0, x1, y1 = map(int, s["mid_box"])
            cv2.rectangle(f, (x0, y0), (x1, y1), (0, 255, 0), 2)
        f = cv2.resize(f, (320, int(320 * f.shape[0] / f.shape[1])))
        cv2.putText(f, f"{s['shot']} {s['dur']:.0f}s {s['framing']}{'' if s['static'] else ' pan'}", (5, 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        tiles.append(f)
    if not tiles:
        return
    h, w = tiles[0].shape[:2]
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.zeros((rows * h, cols * w, 3), np.uint8)
    for i, t in enumerate(tiles):
        sheet[(i // cols) * h:(i // cols) * h + t.shape[0], (i % cols) * w:(i % cols) * w + w] = t[:, :w]
    cv2.imwrite(str(path), sheet)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="shots.json")
    ap.add_argument("--sheet", type=Path, help="contact sheet image (one tile per kept shot)")
    ap.add_argument("--model", default="yolo11s-pose.pt")
    ap.add_argument("--fps", type=float, default=4.0, help="samples per second")
    ap.add_argument("--min-s", type=float, default=5.0, help="shortest kept shot, s")
    ap.add_argument("--min-h", type=float, default=0.35, help="main person's box height / frame height")
    ap.add_argument("--other-frac", type=float, default=0.6, help="drop samples with a 2nd person this big vs the main one")
    ap.add_argument("--zoom-per-s", type=float, default=0.04, help="|log scale| change within 1 s counted as a zoom")
    ap.add_argument("--static-px-s", type=float, default=3.0, help="mean pan below this (px/s) = static camera")
    ap.add_argument("--trim-s", type=float, default=0.25, help="trimmed off both ends of each shot")
    args = ap.parse_args()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    scenes = scene_cuts(args.video)
    print(f"[scenes] {args.video.name}: {len(scenes)} camera shots ({time.time() - t0:.0f} s)", flush=True)
    recs = sample(args.video, scenes, args)
    shots = shots_from(recs, scenes, args)
    total = recs[-1]["t"] if recs else 0.0
    kept = sum(s["dur"] for s in shots)
    by = {f: round(sum(s["dur"] for s in shots if s["framing"] == f) / 60, 1) for f in ("full", "knees", "upper")}
    summary = dict(video=str(args.video), minutes=round(total / 60, 1), kept_minutes=round(kept / 60, 1),
                   kept_frac=round(kept / max(total, 1e-9), 3), minutes_by_framing=by, n_shots=len(shots),
                   n_scenes=len(scenes), seconds=round(time.time() - t0), params={k: v for k, v in vars(args).items()
                   if k not in ("video", "out", "sheet")} | {"model": args.model})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dict(summary=summary, shots=shots, scenes=scenes,
                                        samples=[{k: r[k] for k in ("t", "scene", "h", "torso", "knee", "ankle", "zoom", "shift")}
                                                 for r in recs]), indent=None))
    if args.sheet:
        contact_sheet(args.video, shots, args.sheet)
    print(f"[shots] {args.video.name}: kept {kept / 60:.1f} of {total / 60:.1f} min ({len(shots)} shots; "
          f"full {by['full']} / knees {by['knees']} / upper {by['upper']} min) in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
