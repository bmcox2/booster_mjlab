"""∇PO (∇Mimic) policies in our tools (booster_mjlab.nabla, deploy/nabla_observation.py; nablamimic_plan.md phase 5).

- the torch actor computes nablapo's NumPy reference forward (``nablapo/policy/load.py``, copied below as _np_act);
- light checkpoints and release directories load to the same weights;
- the reference features follow ∇PO's conventions (gravity, heading frame, column-by-column anchor orientation);
- the deploy-side NumPy observation equals the one the mjlab adapter builds inside eval-tracking (needs
  logs/motions/waves_2clip.npz, like test_deploy.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import torch

from booster_mjlab.nabla import reference as R
from booster_mjlab.nabla.policy import FlatObsActor, NablaActor, load_actor

MOTION = Path(__file__).resolve().parents[1] / "logs" / "motions" / "waves_2clip.npz"
NU = 22
HIST_DIM, GOAL_DIM = 10 * (3 * NU + 6), 10 * 54 + 6


def _spec(hidden=(16, 8), latent=4, tail=6, q0=None, scale=None, names=None, variant="native"):
    names = names or [f"j{i}" for i in range(NU)]
    q0 = np.zeros(NU) if q0 is None else q0
    scale = np.full(NU, 0.3) if scale is None else scale
    return {
        "format": "nablapo.policy/1", "task": {"name": "k1track", "obs": variant},
        "robot": {"joint_names": list(names), "default_pose": [float(v) for v in q0], "kp": [20.0] * NU,
                  "kd": [2.0] * NU},
        "observation": {"history_len": 10 if variant == "native" else 1,
                        "hist_dim": HIST_DIM if variant == "native" else 3 * NU + 6,
                        "goal_dim": GOAL_DIM if variant == "native" else 2 * NU + 6, "decoder_tail": tail,
                        "history": [], "goal": [{"name": "ref_frames", "dim": 540}, {"name": "anchor_ori", "dim": 6}]},
        "network": {"family": "enc_dec", "hidden": list(hidden), "latent": latent, "decoder_tail": tail,
                    "activation": "silu", "norm": "ln1p", "input_norm": False},
        "control": {"dt": 0.02, "action_mode": "absolute", "action_origin": [float(v) for v in q0],
                    "action_scale": [float(v) for v in scale], "control_range": [[-3.0] * NU, [3.0] * NU]},
    }


def _params(spec, seed=0):
    rng = np.random.default_rng(seed)
    net = spec["network"]
    hid, lat, tail = net["hidden"], net["latent"], net["decoder_tail"]
    hd, gd = spec["observation"]["hist_dim"], spec["observation"]["goal_dim"]
    p = {}
    for part, sizes in (("enc", [gd - tail, *hid, lat]), ("dec", [lat + hd + tail, *hid, NU])):
        for i, (a, b) in enumerate(zip(sizes[:-1], sizes[1:])):
            p[f"{part}/{i}/w"] = rng.normal(0, 1 / np.sqrt(a), (a, b)).astype(np.float32)
            p[f"{part}/{i}/b"] = rng.normal(0, 0.1, b).astype(np.float32)
            if i < len(sizes) - 2:
                p[f"{part}/{i}/g"] = rng.uniform(0.5, 1.5, b).astype(np.float32)
                p[f"{part}/{i}/beta"] = rng.normal(0, 0.1, b).astype(np.float32)
    return p


def _np_act(spec, p, h, g):
    """nablapo.policy.load.Policy.act (enc_dec, silu, ln1p), as released with nablapo 0.1.0."""
    def mlp(part, x):
        n = len({k.split("/")[1] for k in p if k.startswith(part + "/")})
        for i in range(n - 1):
            y = x @ p[f"{part}/{i}/w"] + p[f"{part}/{i}/b"]
            mu = y.mean(-1, keepdims=True)
            var = np.maximum(np.square(y).mean(-1, keepdims=True) - np.square(mu), 0.0)
            y = (y - mu) / np.sqrt(var + 1e-5) * p[f"{part}/{i}/g"] + p[f"{part}/{i}/beta"]
            x = y / (1.0 + np.exp(-y))
        return x @ p[f"{part}/{n - 1}/w"] + p[f"{part}/{n - 1}/b"]
    k = spec["network"]["decoder_tail"]
    z = np.tanh(mlp("enc", g[..., :-k]))
    return mlp("dec", np.concatenate([z, h, g[..., -k:]], -1))


def _write_release(tmp: Path, spec, p) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    np.savez(tmp / "actor.npz", **p)
    (tmp / "policy_spec.json").write_text(json.dumps(spec))
    return tmp


def _write_light_checkpoint(run: Path, spec, p) -> Path:
    (run / "ckpt").mkdir(parents=True, exist_ok=True)
    (run / "policy_spec.json").write_text(json.dumps(spec))
    names = {"w": 0, "b": 1, "g": 2, "beta": 3}
    arrays = {}
    for k, v in p.items():
        part, i, nm = k.split("/")
        arrays[f"actor/['{part}'][{i}][{names[nm]}]"] = v
    arrays["__meta__"] = np.array(json.dumps({"format": "nablapo.ckpt/1", "update": 7, "wall_s": 1.5, "actor": "ema"}))
    path = run / "ckpt" / "actor_000007.npz"
    np.savez(path, **arrays)
    return path


def test_actor_matches_nablapo_numpy(tmp_path):
    spec = _spec()
    p = _params(spec)
    rng = np.random.default_rng(1)
    h = rng.normal(size=(5, HIST_DIM)).astype(np.float32)
    g = rng.normal(size=(5, GOAL_DIM)).astype(np.float32)
    want = _np_act(spec, p, h, g)
    for af in (load_actor(_write_release(tmp_path / "rel", spec, p)),
               load_actor(_write_light_checkpoint(tmp_path / "run", spec, p))):
        actor = NablaActor(af).eval()
        with torch.no_grad():
            got = actor(torch.from_numpy(h), torch.from_numpy(g)).numpy()
            flat = FlatObsActor(actor)(torch.from_numpy(np.concatenate([h, g], 1))).numpy()
        np.testing.assert_allclose(got, want, atol=2e-5)
        np.testing.assert_allclose(flat, want, atol=2e-5)
    assert load_actor(tmp_path / "run" / "ckpt" / "actor_000007.npz").meta["update"] == 7


def test_reference_feature_conventions():
    yaw = 0.7
    q_yaw = np.array([np.cos(yaw / 2), 0, 0, np.sin(yaw / 2)])
    T = 4
    pos = np.stack([np.array([0.1 * t, 0.0, 0.5]) for t in range(T)])  # moving +x in the world at 5 m/s
    quat = np.tile(q_yaw, (T, 1))
    jp, jv = np.zeros((T, NU)), np.ones((T, NU))
    f = R.clip_features(jp, jv, pos, quat, [T], q0=np.zeros(NU), dt=0.02)
    assert f.shape == (T, 54)
    np.testing.assert_allclose(f[:, 22:44], 0.2)  # joint velocity scale
    np.testing.assert_allclose(f[:, 44:47], np.tile([0, 0, -1.0], (T, 1)), atol=1e-6)  # gravity: yaw only
    np.testing.assert_allclose(f[:, 47:50], 0.0, atol=1e-6)  # no rotation
    # World +x velocity seen from a frame turned by +yaw: (cos, -sin) x 5 m/s.
    np.testing.assert_allclose(f[:, 50:53], np.tile([5 * np.cos(yaw), -5 * np.sin(yaw), 0], (T, 1)), atol=1e-5)
    np.testing.assert_allclose(f[:, 53], 0.5)
    # Anchor orientation: columns 0 and 1 of R(robot)^T R(ref), column by column.
    rng = np.random.default_rng(0)
    a, b = rng.normal(size=4), rng.normal(size=4)
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    m = R.quat_to_mat(a).T @ R.quat_to_mat(b)
    np.testing.assert_allclose(R.anchor_ori(a, b), np.concatenate([m[:, 0], m[:, 1]]), atol=1e-6)
    np.testing.assert_array_equal(R.last_frames([2, 3]), [1, 1, 4, 4, 4])


@pytest.mark.skipif(not MOTION.exists(), reason=f"needs {MOTION}")
def test_deploy_observation_matches_mjlab_adapter(tmp_path):
    import booster_mjlab.tasks  # noqa: F401
    from mjlab.envs import ManagerBasedRlEnv
    from mjlab.tasks.registry import load_env_cfg

    from booster_mjlab.deploy.nabla_observation import NablaObservation
    from booster_mjlab.deploy.observation import RobotState
    from booster_mjlab.nabla.mjlab_obs import NablaMjlabPolicy

    cfg = load_env_cfg("Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation", play=True)
    cfg.scene.num_envs = 2
    cfg.commands["motion"].motion_file = str(MOTION)
    env = ManagerBasedRlEnv(cfg=cfg, device="cpu")
    try:
        robot = env.scene["robot"]
        cmd = env.command_manager.get_term("motion")
        names = list(robot.joint_names)
        term = env.action_manager.get_term("joint_pos")
        scale = term.scale[0].numpy() if isinstance(term.scale, torch.Tensor) else np.full(NU, term.scale)
        q0 = robot.data.default_joint_pos[0].numpy()
        spec = _spec(q0=q0, scale=scale, names=names)
        p = _params(spec, seed=3)
        for k in [k for k in p if k.startswith("dec/") and k.endswith("/w")][-1:]:
            p[k] *= 0.05  # small actions: the robot stays up for the few steps tested
        af = load_actor(_write_release(tmp_path / "rel", spec, p))
        policy = NablaMjlabPolicy(NablaActor(af), spec, env, cmd, "cpu")

        # The same network as an ONNX file through the deploy loader (tools/nabla/to_onnx.py does this for real).
        import subprocess
        import sys
        out = tmp_path / "onnx"
        subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "tools" / "nabla" / "to_onnx.py"),
                        str(tmp_path / "rel"), "--out", str(out)], check=True, capture_output=True)
        from booster_mjlab.deploy.policy import TrackingPolicy
        tp = TrackingPolicy(out / "policy.onnx")
        # Fixed shapes, like mjlab's export: booster_deploy's ONNX runner returns its first output forever when the
        # output shape isn't fixed (found 2026-12-20 on the fake robot).
        assert tp.session.get_inputs()[0].shape == [1, HIST_DIM + GOAL_DIM]
        assert tp.session.get_outputs()[0].shape == [1, NU]
        m = cmd.motion
        k = cmd.motion_anchor_body_index
        feats = R.clip_features(m.joint_pos.numpy(), m.joint_vel.numpy(), m.body_pos_w[:, k].numpy(),
                                m.body_quat_w[:, k].numpy(), cmd.clip_lengths.numpy(), q0=q0, dt=env.step_dt)
        last = R.last_frames(cmd.clip_lengths.numpy())

        def state(i):
            return RobotState(joint_pos=robot.data.joint_pos_biased[i].numpy(), joint_vel=robot.data.joint_vel[i].numpy(),
                              trunk_quat=robot.data.root_link_quat_w[i].numpy(),
                              gyro=robot.data.root_link_ang_vel_b[i].numpy())

        with torch.inference_mode():
            env.reset()
            policy.reset()
            deploy = []
            for i in range(env.num_envs):
                d = NablaObservation(tp, feats, m.body_quat_w[:, k].numpy(), last)
                d.reset(state(i))
                deploy.append(d)
            for step in range(6):
                hist = policy.hist.reshape(env.num_envs, -1).numpy()
                goal = policy.goal().numpy()
                for i in range(env.num_envs):
                    x = deploy[i](robot.data.root_link_quat_w[i].numpy(), int(cmd.time_steps[i]))
                    np.testing.assert_allclose(x, np.concatenate([hist[i], goal[i]]), atol=1e-5,
                                               err_msg=f"step {step} env {i}")
                    np.testing.assert_allclose(tp.act(x), policy.actor(torch.from_numpy(hist[i:i + 1]),
                                               torch.from_numpy(goal[i:i + 1]))[0].numpy(), atol=1e-4)
                actions = policy()
                raw = [tp.act(deploy[i](robot.data.root_link_quat_w[i].numpy(), int(cmd.time_steps[i])))
                       for i in range(env.num_envs)]
                _, _, terminated, truncated, _ = env.step(actions)
                dones = terminated | truncated
                assert not dones.any()
                policy.after_step(dones)
                for i in range(env.num_envs):
                    deploy[i].push(state(i), raw[i])
    finally:
        env.close()


@pytest.mark.skipif(not MOTION.exists(), reason=f"needs {MOTION}")
def test_obs122_actor_matches_mjlab_adapter(tmp_path):
    """Arm B: the ONNX network (Obs122Actor) fed mjlab's own 122-input observation = the eval adapter's actions."""
    import booster_mjlab.tasks  # noqa: F401
    from mjlab.envs import ManagerBasedRlEnv
    from mjlab.tasks.registry import load_env_cfg

    from booster_mjlab.nabla.mjlab_obs import NablaMjlabPolicy
    from booster_mjlab.nabla.policy import OBS122_TERMS, Obs122Actor

    cfg = load_env_cfg("Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation", play=True)
    cfg.scene.num_envs = 2
    cfg.commands["motion"].motion_file = str(MOTION)
    env = ManagerBasedRlEnv(cfg=cfg, device="cpu")
    try:
        mgr = env.observation_manager
        assert list(mgr.active_terms["actor"]) == [n for n, _ in OBS122_TERMS]
        robot = env.scene["robot"]
        term = env.action_manager.get_term("joint_pos")
        scale = term.scale[0].numpy() if isinstance(term.scale, torch.Tensor) else np.full(NU, term.scale)
        q0 = robot.data.default_joint_pos[0].numpy()
        spec = _spec(q0=q0, scale=scale, names=list(robot.joint_names), variant="obs122")
        spec["control"]["control_range"] = [(q0 - 0.3).tolist(), (q0 + 0.3).tolist()]  # tight, so the clip is exercised
        p = _params(spec, seed=5)
        last_w = [k for k in p if k.startswith("dec/") and k.endswith("/w")][-1]
        p[last_w] *= 3.0  # actions past the tight setpoint range on some joints
        af = load_actor(_write_release(tmp_path / "rel", spec, p))
        adapter = NablaMjlabPolicy(NablaActor(af), spec, env, env.command_manager.get_term("motion"), "cpu")
        onnx_net = Obs122Actor(NablaActor(af), spec).eval()
        clipped = 0
        with torch.inference_mode():
            env.reset()
            adapter.reset()
            for step in range(6):
                obs122 = mgr.compute_group("actor")
                want = adapter()
                got = onnx_net(obs122)
                np.testing.assert_allclose(got.numpy(), want.numpy(), atol=2e-5, err_msg=f"step {step}")
                clipped += int(((got - onnx_net.actor(*onnx_net.split(obs122))).abs() > 1e-6).sum())
                _, _, terminated, truncated, _ = env.step(want)
                adapter.after_step(terminated | truncated)
        assert clipped > 0, "the setpoint clip never applied: the test doesn't cover it"
    finally:
        env.close()
