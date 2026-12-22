"""Run GVHMR on a list of shot videos, without rendering (track G, G2 "hmr" stage).

Runs ON THE CLUB PC inside GVHMR's own venv (`~/bmcox2/GVHMR/.venv`, torch 2.7.1 + cu128), from the GVHMR folder:

  cd ~/bmcox2/GVHMR && source .venv/bin/activate
  TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1 nice -n 10 python gvhmr_run.py --jobs jobs.json

`TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`: GVHMR's pinned ultralytics predates torch 2.6's weights_only default and its
yolov8x.pt pickles model classes (the official file; checksums in notes/log.md 2026-12-19).

jobs.json: [{"video": "<shot.mp4>", "out": "<dir>", "static": false}, ...]. Each job writes <out>/hmr4d_results.pt
(smpl_params_global / smpl_params_incam / K_fullimg) plus GVHMR's small preprocess files bbx.pt and vitpose.pt (2D
keypoints, kept for labels). The large intermediates (the re-encoded input copy, vit_features.pt) are deleted:
the club PC's disk is shared and nearly full. Jobs whose hmr4d_results.pt exists are skipped, so it can be rerun.
Same steps as GVHMR's tools/demo/demo.py (preprocess → predict), minus the incam / global renders (~20% of the time).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import time
from pathlib import Path

import hydra
import torch
from hydra import compose, initialize_config_module

ROOT = Path.cwd()
spec = importlib.util.spec_from_file_location("gvhmr_demo", ROOT / "tools/demo/demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)  # module-level imports only (its __main__ block doesn't run)

# SimpleVO (moving-camera shots): pycolmap returns no pose when a frame pair has too few inliers, which lecture
# footage (plain wall, blackboard) hits often, and GVHMR then crashes on `None.matrix()`. Treat such a pair as
# "the camera did not move" (lecture pans are slow) and count how often it happens; patched here, GVHMR untouched.
import numpy as np  # noqa: E402
from hmr4d.utils.preproc.relpose import solver_two_view as _stv  # noqa: E402

VO_FALLBACKS = [0, 0]  # pairs without a pose, pairs in total (reset per video)
_solve = _stv.PycolmapRansacTwoViewGeometrySolver.solve


def _solve_or_still(self, pts0, pts1):
    VO_FALLBACKS[1] += 1
    try:
        return _solve(self, pts0, pts1)
    except Exception:  # no pose (None.matrix()) or too few points
        VO_FALLBACKS[0] += 1
        return np.eye(4)


_stv.PycolmapRansacTwoViewGeometrySolver.solve = _solve_or_still


def make_cfg(video: Path, out_root: Path, static: bool):
    with initialize_config_module(version_base="1.3", config_module="hmr4d.configs"):
        demo.register_store_gvhmr()
        cfg = compose(config_name="demo", overrides=[
            f"video_name={video.stem}", f"static_cam={static}", "verbose=False", "use_dpvo=False",
            f"output_root={out_root}"])
    Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)
    Path(cfg.preprocess_dir).mkdir(parents=True, exist_ok=True)
    if not Path(cfg.video_path).exists():  # GVHMR reads its own 30 fps copy of the input
        reader = demo.get_video_reader(video)
        writer = demo.get_writer(cfg.video_path, fps=30, crf=demo.CRF)
        for img in reader:
            writer.write_frame(img)
        writer.close()
        reader.close()
    return cfg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=Path, required=True)
    ap.add_argument("--keep-intermediates", action="store_true")
    args = ap.parse_args()
    jobs = json.loads(args.jobs.read_text())
    model = None
    t_all, done = time.time(), 0
    for k, job in enumerate(jobs, 1):
        video, out = Path(job["video"]).resolve(), Path(job["out"]).resolve()
        result = out / video.stem / "hmr4d_results.pt"
        if result.exists():
            continue
        t0 = time.time()
        try:
            cfg = make_cfg(video, out, bool(job.get("static", False)))
            VO_FALLBACKS[:] = [0, 0]
            (out / video.stem / "FAILED.txt").unlink(missing_ok=True)
            demo.run_preprocess(cfg)
            data = demo.load_data_dict(cfg)
            if model is None:
                model = hydra.utils.instantiate(cfg.model, _recursive_=False)
                model.load_pretrained_model(cfg.ckpt_path)
                model = model.eval().cuda()
            with torch.no_grad():
                pred = demo.detach_to_cpu(model.predict(data, static_cam=cfg.static_cam))
            tmp = Path(str(cfg.paths.hmr4d_results) + ".part")  # the laptop may copy results while we run:
            torch.save(pred, tmp)                                # never let it see a half-written file
            tmp.replace(cfg.paths.hmr4d_results)
            n = int(data["length"])
            done += 1
            vo = ""
            if VO_FALLBACKS[1]:  # moving camera: how many frame pairs had no camera pose (taken as "still")
                (out / video.stem / "vo.json").write_text(json.dumps({"no_pose": VO_FALLBACKS[0], "pairs": VO_FALLBACKS[1]}))
                vo = f", camera pose missing for {VO_FALLBACKS[0]}/{VO_FALLBACKS[1]} frame pairs"
            print(f"[{k}/{len(jobs)}] {video.stem}: {n} frames ({n / 30:.1f} s) in {time.time() - t0:.0f} s{vo}", flush=True)
        except Exception as e:  # one bad shot (e.g. the tracker loses the person) must not stop the batch
            print(f"[{k}/{len(jobs)}] {video.stem}: FAILED {type(e).__name__}: {e}", flush=True)
            (out / video.stem).mkdir(parents=True, exist_ok=True)
            (out / video.stem / "FAILED.txt").write_text(f"{type(e).__name__}: {e}\n")
        finally:
            if not args.keep_intermediates:
                d = out / video.stem
                for p in [d / "0_input_video.mp4", d / "preprocess" / "vit_features.pt", d / "preprocess" / "slam_results.pt"]:
                    p.unlink(missing_ok=True)
            torch.cuda.empty_cache()
    print(f"[done] {done} shot(s) in {time.time() - t_all:.0f} s", flush=True)


if __name__ == "__main__":
    main()
