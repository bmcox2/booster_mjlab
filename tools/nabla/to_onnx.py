"""∇PO K1 actor → ``policy.onnx`` that ``booster_mjlab.deploy.TrackingPolicy`` loads (notes/plans/nablamimic_plan.md).

Input: a run's light checkpoint ``ckpt/actor_NNNNNN.npz`` (its ``policy_spec.json`` two folders up) or a release
directory from ``nablapo-export-policy``. Output directory (default ``logs/nabla/<run>_<checkpoint>/``):

  policy.onnx        one input ``obs`` (batch, hist_dim + goal_dim) = [history rows oldest first, goal], output
                     ``actions`` (batch, 22); float32 matrix products. Metadata as our mjlab export
                     (joint_names, default_joint_pos, joint_stiffness / damping, action_scale, observation_names /
                     dims, control_dt) plus joint_target_low / high (the setpoint clip ∇PO applied),
                     observation_format = nablapo-k1-native, nabla_history_length / nabla_future_frames and the
                     checkpoint's update / wall time.
  actor.npz          the release format (flat names), readable by nablapo.policy.load
  policy_spec.json   copied from the run

The ONNX network is checked against the torch module on random inputs before it is written out.

Arm B policies (``obs = "obs122"``) export with y1r48dhc's exact input instead: the 122 terms in its order and names
(observation_format = mjlab-obs122), ∇PO's rescaling and setpoint clip inside the network, output = the applied action
(target = default + scale * action). booster_deploy's k1_gesture_* tasks and sim2sim run it like y1r48dhc's file.

    uv run python tools/nabla/to_onnx.py ~/robotics/data/nabla/runs/full_native_dr_1219/ckpt/actor_005000.npz
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch

from booster_mjlab.deploy.policy import TrackingPolicy
from booster_mjlab.nabla.policy import OBS122_TERMS, Control, FlatObsActor, NablaActor, Obs122Actor, load_actor


def attach_metadata(path: Path, metadata: dict) -> None:
    """Lists as comma-separated values with 8 decimals, like booster_mjlab.rl.exporter_utils (which imports mjlab's
    task registry; this tool needs no mjlab)."""
    model = onnx.load(str(path))
    for k, v in metadata.items():
        entry = model.metadata_props.add()
        entry.key = k
        if isinstance(v, list):
            entry.value = ",".join(f"{x:.8f}" if isinstance(x, float) else str(x) for x in v)
        else:
            entry.value = f"{v:.8f}" if isinstance(v, float) else str(v)
    onnx.save(model, str(path))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("actor", type=Path, help="ckpt/actor_NNNNNN.npz or a release directory")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--run-path", default="local", help="label stored as run_path (e.g. the W&B run or club PC path)")
    ap.add_argument("--dynamic-batch", action="store_true",
                    help="any batch size (default: a fixed batch of 1 like mjlab's export; booster_deploy's ONNX runner "
                         "returns the first call's output forever when the output shape isn't fixed)")
    a = ap.parse_args()

    af = load_actor(a.actor)
    src = af.source
    run_dir = src.parent.parent if src.parent.name == "ckpt" else src.parent
    out = a.out or Path("logs/nabla") / f"{run_dir.name}_{src.stem}"
    out.mkdir(parents=True, exist_ok=True)
    spec = af.spec
    obs, robot = spec["observation"], spec["robot"]
    variant = spec.get("task", {}).get("obs")
    if variant not in ("native", "obs122"):
        raise SystemExit(f"unknown observation variant {spec.get('task')}")
    ctl = Control.from_spec(spec)

    if variant == "native":
        net = FlatObsActor(NablaActor(af, "fp32")).eval()
        dim = int(obs["hist_dim"]) + int(obs["goal_dim"])
    else:
        net = Obs122Actor(NablaActor(af, "fp32"), spec).eval()
        dim = sum(d for _, d in OBS122_TERMS)
    onnx_path = out / "policy.onnx"
    torch.onnx.export(net, (torch.zeros(1, dim),), str(onnx_path), input_names=["obs"], output_names=["actions"],
                      dynamic_axes={"obs": {0: "batch"}, "actions": {0: "batch"}} if a.dynamic_batch else None,
                      opset_version=17, dynamo=False)

    hist_names = [f"{t['name']}" for t in obs["history"]]
    meta = {
        "run_path": a.run_path,
        "source_checkpoint": str(src),
        "observation_format": "nablapo-k1-native",
        "policy_inputs": "obs",
        "policy_outputs": "actions (joint target = clip(default_joint_pos + action_scale * action, joint_target_low, "
                          "joint_target_high))",
        "has_state_estimation": "False",
        "anchor_body_name": "Trunk",
        "joint_names": list(robot["joint_names"]),
        "default_joint_pos": [float(v) for v in ctl.origin],
        "joint_stiffness": [float(v) for v in robot["kp"]],
        "joint_damping": [float(v) for v in robot["kd"]],
        "action_scale": [float(v) for v in ctl.scale],
        "joint_target_low": [float(v) for v in ctl.lo],
        "joint_target_high": [float(v) for v in ctl.hi],
        "observation_names": ["history", *[t["name"] for t in obs["goal"]]],
        "observation_dims": [float(obs["hist_dim"]), *[float(t["dim"]) for t in obs["goal"]]],
        "nabla_history_terms": hist_names,
        "nabla_history_length": float(obs["history_len"]),
        "nabla_future_frames": 10.0,
        "control_dt": float(ctl.dt),
        "nabla_update": float(af.meta.get("update", -1)),
        "nabla_wall_s": float(af.meta.get("wall_s", -1)),
        "nabla_actor": str(af.meta.get("actor", "unknown")),
    }
    if variant == "obs122":  # y1r48dhc's input layout; the clip is inside the network
        for k in ("nabla_history_terms", "nabla_history_length", "nabla_future_frames"):
            meta.pop(k)
        meta.update({
            "observation_format": "mjlab-obs122",
            "policy_outputs": "actions (joint target = default_joint_pos + action_scale * action; ∇PO's setpoint clip "
                              "is applied inside the network)",
            "observation_names": [n for n, _ in OBS122_TERMS],
            "observation_dims": [float(d) for _, d in OBS122_TERMS],
        })
    attach_metadata(onnx_path, meta)

    # The ONNX file computes what the torch module does.
    rng = np.random.default_rng(0)
    x = rng.normal(size=(32, dim)).astype(np.float32)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    got = np.concatenate([sess.run(None, {"obs": x[i : i + 1]})[0] for i in range(len(x))]) if not a.dynamic_batch \
        else sess.run(None, {"obs": x})[0]
    with torch.no_grad():
        want = net(torch.from_numpy(x)).numpy()
    err = float(np.abs(got - want).max())
    if err > 1e-4:
        raise SystemExit(f"ONNX differs from the torch module by {err:.2e}")
    pol = TrackingPolicy(onnx_path)  # loads with our deploy code
    assert pol.obs_dim == dim and pol.joint_names == list(robot["joint_names"])

    np.savez(out / "actor.npz", **af.params)
    spec_src = next(p / "policy_spec.json" for p in (src.parent, src.parent.parent) if (p / "policy_spec.json").exists())
    if spec_src.resolve() != (out / "policy_spec.json").resolve():
        shutil.copy(spec_src, out / "policy_spec.json")
    (out / "checkpoint_meta.json").write_text(json.dumps(af.meta, indent=2))
    print(f"wrote {onnx_path} ({onnx_path.stat().st_size / 1e6:.1f} MB; ONNX vs torch max |diff| {err:.1e}), "
          f"actor.npz, policy_spec.json -> {out}")


if __name__ == "__main__":
    main()
