"""Put a finished ∇PO K1 run on W&B next to our mjlab trackers (notes/plans/nablamimic_plan.md).

∇PO writes its run to a folder on the club PC (log.jsonl, configs, checkpoints); nothing goes to W&B. This makes one
W&B run in project ``mjlab`` (so ``sim2sim --wandb-run-path`` finds ``policy.onnx`` like for y1r48dhc):

- the training curves: every scalar of log.jsonl against the update number (plus ``wall_min``), ∇PO's own heldout-val
  evaluations as ``eval/*``;
- the summary: our referee's results (eval-tracking JSONs: clips passing, rollouts, hand / body / joint errors,
  self-contact; sim2sim batch JSONs: clips without a fall per delay, hands), training minutes and updates;
- files: policy.onnx (tools/nabla/to_onnx.py), actor.npz + policy_spec.json (∇PO release), the final light checkpoint,
  config.json / config.resolved.toml / run.jsonl / log.jsonl;
- lineage: uses the training set artifact, so eval-tracking --wandb-run-path finds the motion it trained on.

    uv run python tools/nabla/wandb_upload.py ~/robotics/data/nabla/runs/full_obs122_dr_1219 \\
        --onnx-dir logs/nabla/full_obs122_dr_1219_actor_011238 --name "12-19 nabla-k1-obs122" \\
        --eval logs/eval/nabla_full_obs122_dr_1219_actor_011238_*.json --sim2sim logs/eval/sim2sim/full_obs122_*.json \\
        --note "..." --tags keep
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import wandb

ENTITY = "bmcox2-university-of-illinois-urbana-champaign"
TRAIN_SET = f"{ENTITY}/motion_upload/beat2-full-torso-train-ab:v0"


def referee_summary(path: Path) -> dict:
    d = json.loads(path.read_text())
    c = d["clips"]
    w = {k: s["clip_seconds"] for k, s in c.items()}
    total = sum(w.values())
    avg = lambda key: sum(c[k][key] * w[k] for k in c) / total  # noqa: E731
    motion = d["motion"].replace(":", "_")
    tag = f"{motion}{'_push' if 'push' in path.stem.split(motion)[-1] else ''}"
    return {
        f"referee/{tag}/clips_passing": sum(s["passed"] for s in c.values()),
        f"referee/{tag}/clips": len(c),
        f"referee/{tag}/rollout_success": sum(s["successes"] for s in c.values()) / sum(s["rollouts"] for s in c.values()),
        f"referee/{tag}/hand_cm": avg("hand_err_cm_mean"),
        f"referee/{tag}/body_cm": avg("body_err_cm_mean"),
        f"referee/{tag}/arm_joint_deg": avg("arm_joint_err_deg_mean"),
        f"referee/{tag}/head_joint_deg": avg("head_joint_err_deg_mean"),
        f"referee/{tag}/leg_joint_deg": avg("leg_joint_err_deg_mean"),
        f"referee/{tag}/self_contact_frac": sum(s.get("self_collision_frac_mean", 0.0) for s in c.values()) / len(c),
    }


def sim2sim_summary(path: Path) -> dict:
    out = {}
    for k, s in json.loads(path.read_text())["summary"].items():
        out[f"sim2sim/{k}/clips_no_fall"] = s["clips"] - s["clips_with_a_fall"]
        out[f"sim2sim/{k}/clips"] = s["clips"]
        out[f"sim2sim/{k}/hand_cm"] = s["hands_cm_mean"]
        out[f"sim2sim/{k}/heading_deg"] = s["heading_deg_mean"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", type=Path, help="local copy of the ∇PO run folder")
    ap.add_argument("--onnx-dir", type=Path, required=True, help="tools/nabla/to_onnx.py output")
    ap.add_argument("--name", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--tags", nargs="*", default=[])
    ap.add_argument("--eval", nargs="*", type=Path, default=[])
    ap.add_argument("--sim2sim", nargs="*", type=Path, default=[])
    ap.add_argument("--club-path", default=None, help="where the run lives on the club PC (stored in the config)")
    a = ap.parse_args()

    run_dir = a.run.expanduser()
    spec = json.loads((run_dir / "policy_spec.json").read_text())
    cfg = json.loads((run_dir / "config.json").read_text())
    variant = spec["task"]["obs"]
    meta = json.loads((a.onnx_dir / "checkpoint_meta.json").read_text())
    run = wandb.init(entity=ENTITY, project="mjlab", name=a.name, notes=a.note, job_type="nablamimic",
                     tags=["nablamimic", "tracking", "beat2", f"nabla-{variant}", *a.tags],
                     config={"nabla": cfg, "policy_spec": spec, "club_path": a.club_path or str(run_dir),
                             "task_equivalent": "Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation",
                             "final_checkpoint": meta})
    run.use_artifact(TRAIN_SET)

    # Training curves: one W&B step per update; ∇PO's evaluations join the step they ran at.
    steps: dict[int, dict] = {}
    for line in (run_dir / "log.jsonl").read_text().splitlines():
        d = json.loads(line)
        if "eval" in d:
            row = steps.setdefault(int(d["eval"]), {})
            for k, v in d.items():
                if k != "eval" and isinstance(v, (int, float)) and math.isfinite(v):
                    row[f"eval/{k}"] = v
        elif "update" in d:
            row = steps.setdefault(int(d["update"]), {})
            for k, v in d.items():
                if k != "update" and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                    row[k] = v
            if "wall_s" in d:
                row["wall_min"] = d["wall_s"] / 60
    for step in sorted(steps):
        run.log(steps[step], step=step)

    summary = {"updates": meta.get("update"), "train_minutes": meta.get("wall_s", 0) / 60, "gpu": "RTX 5070 Ti",
               "observation": variant}
    for p in a.eval:
        summary.update(referee_summary(p))
    for p in a.sim2sim:
        summary.update(sim2sim_summary(p))
    run.summary.update(summary)

    for f in ("policy.onnx", "actor.npz", "policy_spec.json", "checkpoint_meta.json"):
        run.save(str(a.onnx_dir / f), base_path=str(a.onnx_dir), policy="now")
    for f in ("config.json", "config.resolved.toml", "run.jsonl", "log.jsonl", "eval_k1_heldout_val.json"):
        if (run_dir / f).exists():
            run.save(str(run_dir / f), base_path=str(run_dir), policy="now")
    final = sorted((run_dir / "ckpt").glob("actor_*.npz"))[-1]
    run.save(str(final), base_path=str(run_dir), policy="now")
    print(f"[wandb] {run.path} ({run.url}); summary: " + ", ".join(f"{k}={v:.3g}" if isinstance(v, float) else f"{k}={v}"
                                                                  for k, v in summary.items() if "hand" in k or "clips_passing" in k))
    run.finish()


if __name__ == "__main__":
    main()
