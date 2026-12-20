"""The k1track task on CPU (JAX + MJX, no NablaEngine): registry and configs, reference library vs the env's own
kinematics, observation sizes, a short physics rollout.

Needs the K1 export and a reference file (paths default to the laptop's; override with the env variables):
    K1_NABLA_MODEL=~/robotics/data/nabla/k1  K1_NABLA_EVAL=~/robotics/data/nabla/motions/heldout-val.npz
    cd nabla && pytest tests -q
"""

import os
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import pytest

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
MODEL = Path(os.environ.get("K1_NABLA_MODEL", "~/robotics/data/nabla/k1")).expanduser()
REFS = Path(os.environ.get("K1_NABLA_EVAL", "~/robotics/data/nabla/motions/heldout-val.npz")).expanduser()

pytestmark = pytest.mark.skipif(not (MODEL / "k1_nabla.json").exists() or not REFS.exists(),
                                reason="no K1 export / reference file (tools/nabla/export_k1.py, export_motions.py)")


@pytest.fixture(autouse=True)
def paths(monkeypatch):
    monkeypatch.setenv("K1_NABLA_MODEL", str(MODEL))
    monkeypatch.setenv("K1_NABLA_TRAIN", str(REFS))
    monkeypatch.setenv("K1_NABLA_EVAL", str(REFS))


def make_task(obs="native", clips=3):
    from nablapo.config.loader import resolve
    from nablapo.tasks import registry
    cfg = resolve(CONFIGS / f"k1_{obs}.toml", overrides=[f"task.max_clips={clips}", "task.clip_every=40"]).config
    return registry.get(cfg.task.family)(cfg.task)


def test_registry_configs_protocol():
    from nablapo.config.loader import resolve
    from nablapo.eval.runner import load_protocol
    from nablapo.tasks import registry
    assert "k1track" in registry.names()
    for obs in ("native", "obs122"):
        c = resolve(CONFIGS / f"k1_{obs}.toml").config
        assert (c.task.family, c.task.obs, c.task.engine, c.task.residual_action) == ("k1track", obs, "forest", False)
    p = load_protocol(str(CONFIGS / "eval" / "k1_heldout_val.toml"))
    assert p["family"] == "tracking" and p["physics"] == "engine"


def test_engine_kinematics_refused():
    """NablaEngine 1.0.5's kinematics outputs read at most 3 children per body (stride 3): on the K1 (Trunk: 5) their
    gradients were wrong and the 2026-12-19 pilot diverged. The configs default to MJX kinematics, and asking for the
    engine's is refused before any CUDA build."""
    from booster_nabla.k1track import model as k1
    from booster_nabla.k1track.task import max_children
    from nablapo.config.loader import resolve
    for obs in ("native", "obs122"):
        assert resolve(CONFIGS / f"k1_{obs}.toml").config.task.kinematics == "mjx"
    m, _ = k1.build_model(MODEL, 10)
    assert max_children(m) == 5
    task = make_task("native")
    task.cfg = __import__("dataclasses").replace(task.cfg, physics="engine", kinematics="engine")

    class FakeEnv:
        pass
    env = FakeEnv()
    env.m, env.torso_id = m, m.body("Trunk").id
    with pytest.raises(ValueError, match="children"):
        task.attach_physics(env, (8,), train=True)


@pytest.mark.parametrize("obs", ["native", "obs122"])
def test_goal_on_the_fly_matches_table(obs):
    """goal_ref computes the goal features from ref_qpos / ref_qvel (no goal_feat table on the GPU): the same numbers
    as goal_features' numpy table, the current and next frames held at the clip end."""
    from booster_nabla.k1track.env import goal_features
    task = make_task(obs)
    lib = task.library()
    env = task.make_env(lib, eval_mode=True)
    assert "goal_feat" not in env.tables()
    table = goal_features(lib, env._q0_np, obs)
    frames = np.r_[0, 1, 37, env.n_frames - 3, env.n_frames - 1]
    for f in frames:
        idx = np.minimum(f + np.arange(env.future_n), np.asarray(lib.last)[f])
        np.testing.assert_allclose(np.asarray(env.goal_ref(jnp.int32(f))), table[idx].reshape(-1), atol=2e-5)


def test_float16_reference_bodies():
    """task.ref_body_dtype = float16 (the full run): the tracking errors and the anchor-relative pose agree with the
    float32 tables to the storage rounding (errors as distances / angles: < 2 mm, < 3 mrad, < 0.02 per s)."""
    import dataclasses
    task = make_task("native")
    lib = task.library()
    e32 = task.make_env(lib, eval_mode=True)
    task.cfg = dataclasses.replace(task.cfg, ref_body_dtype="float16")
    e16 = task.make_env(lib, eval_mode=True)
    assert e16.ref_body_pos.dtype == jnp.float16 and e32.ref_body_pos.dtype == jnp.float32
    for f in (3, 40, e32.n_frames - 10):
        s = e32.reset(jax.random.PRNGKey(f), jnp.int32(f))
        for g in (f, f + 6):  # the robot on frame f, measured against frame f and against frame f + 6
            a, b = e32.tracking_errors(s.dx, g), e16.tracking_errors(s.dx, g)
            for k in a:
                tol = 0.02 if k.endswith("vel") else 3e-3
                assert abs(float(jnp.sqrt(a[k])) - float(jnp.sqrt(b[k]))) < tol, (k, g, a[k], b[k])
            np.testing.assert_allclose(np.asarray(e32._anchor_rel(s.dx, g)), np.asarray(e16._anchor_rel(s.dx, g)),
                                       atol=3e-3)


@pytest.fixture(scope="module")
def native():
    import os as _os
    _os.environ.setdefault("K1_NABLA_MODEL", str(MODEL))
    _os.environ.setdefault("K1_NABLA_TRAIN", str(REFS))
    task = make_task("native")
    lib = task.library()
    return task, lib, task.make_env(lib, eval_mode=True)


def test_reference_matches_env_kinematics(native):
    """A robot placed exactly on the reference has zero tracking error and earns the maximum reward: the library's
    body tables and the env's kinematics agree (body order, quaternion convention, velocity point)."""
    task, lib, env = native
    for frame in (0, int(lib.starts[1]) + 100, env.n_frames - 3):
        s = env.reset(jax.random.PRNGKey(0), jnp.int32(frame))
        err = env.tracking_errors(s.dx, s.index)
        worst = max(float(v) for v in err.values())
        assert worst < 1e-6, err
        total, terms = env.reward(s, s, jnp.zeros(env.nu))
        tracked = sum(float(terms[k]) for k in ("body_pos", "body_ori", "body_lin_vel", "body_ang_vel", "root_pos",
                                                 "root_ori"))
        assert abs(tracked - env.max_reward) < 1e-6


def test_observation_sizes():
    for obs, hist, goal in (("native", (10, 72), 10 * 54 + 6), ("obs122", (1, 72), 44 + 6)):
        task = make_task(obs, clips=2)
        env = task.make_env(task.library(), eval_mode=True)
        s = env.reset(jax.random.PRNGKey(0), jnp.int32(5))
        h, g = env.policy_obs(s, jax.random.PRNGKey(1))
        assert s.hist.shape == hist and g.shape == (goal,), (obs, s.hist.shape, g.shape)
        if obs == "obs122":
            assert h.size + g.size == 122  # the same input width as y1r48dhc
        assert env.critic_obs(s).shape == (env.critic_dim,)
        assert sum(seg.dim for seg in env.obs.goal) == g.size  # the layout the networks are built from
        assert sum(seg.dim for seg in env.obs.history) == s.hist.shape[1] and env.obs.history_len == hist[0]


def test_short_rollout_holds_reference(native):
    """0.5 s of MJX physics (CPU) commanding the reference joint angles from a reference state: finite, not
    terminated (the PD servos, contacts and setpoint mapping work on the K1)."""
    from mujoco import mjx
    task, lib, env = native
    frame = int(lib.starts[1]) + 50
    s = env.reset(jax.random.PRNGKey(0), jnp.int32(frame))
    mx = env.model_for(s.xi)
    step = jax.jit(mjx.step)
    dx = s.dx
    for t in range(25):
        f = min(frame + t + 1, int(lib.last[frame]))
        a = (env.ref_qpos[f, 7:] - env.q0) / env.action_scale  # absolute actions: q_sp = q0 + scale * a
        dx = dx.replace(ctrl=env.ctrl_of(a, jnp.int32(f)))
        for _ in range(4):
            dx = step(mx, dx)
    assert bool(jnp.all(jnp.isfinite(dx.qpos)))
    dz = abs(float(dx.qpos[2] - env.ref_qpos[frame + 25, 2]))
    assert dz < env.cfg.term_height, dz
    print(f"trunk height error after 0.5 s: {dz * 100:.1f} cm")


def test_mirror_maps(native):
    from booster_nabla.k1track import model as k1
    _, _, env = native
    perm, sign = k1.mirror_maps(env.m)
    names = k1.joint_names(env.m)
    assert names[perm[names.index("Left_Knee_Pitch")]] == "Right_Knee_Pitch"
    assert names[perm[names.index("Head_Yaw")]] == "Head_Yaw" and sign[names.index("Head_Yaw")] == -1
    assert np.all(perm[perm] == np.arange(len(perm)))


# ---------------------------------------------------------------- y1r48dhc's physics and randomization (CPU)
def test_delayed_ctrl_rule():
    """Substep k of a control step under lag L takes the target of substep 4t + k - L: this step's, the previous or
    the one before (mjlab's per-substep delay, targets held for a control step)."""
    from booster_nabla.k1track.env import delayed_ctrl
    t, c1, c2 = jnp.full(2, 3.0), jnp.full(2, 2.0), jnp.full(2, 1.0)
    for lag in range(2, 9):
        for k in range(4):
            want = {0: 3.0, -1: 2.0, -2: 1.0}[(k - lag) // 4]
            assert float(delayed_ctrl(k, lag, t, c1, c2)[0]) == want, (lag, k)


def test_motor_limits_match_booster_mjlab():
    """The engine's curves give booster_mjlab's limit peak * clamp((v_max - |v|) / (v_max - v_knee), 0, 1)."""
    from booster_nabla.k1track import model as k1
    from nablaengine.motor import limit
    m, meta = k1.build_model(MODEL, 10)
    table = k1.motor_limits(m, meta).table(m)
    ts = meta["torque_speed"]
    for i, (p, vmax, knee) in enumerate(zip(ts["peak"], ts["velocity_limit"], ts["knee_velocity"])):
        dof = int(m.jnt_dofadr[m.actuator_trnid[i, 0]])
        for v in (0.0, 0.5 * knee, knee + 0.5 * (vmax - knee), 0.999 * vmax, 1.5 * vmax):
            for sign in (1.0, -1.0):  # driving and braking
                f = np.zeros(m.nv)
                f[dof] = sign * 1e3
                qd = np.zeros(m.nv)
                qd[dof] = v
                got = abs(limit(table, f, qd)[0][dof])
                kn = min(knee, vmax - 0.01)  # the head's knee = its limit: the curve drops over 0.01 rad/s
                want = p * min(1.0, max(0.0, (vmax - v) / (vmax - kn)))
                assert abs(got - want) < 0.02 * p + 1e-4, (meta["joint_names"][i], v, sign, got, want)


@pytest.fixture(scope="module")
def train_env():
    os.environ.setdefault("K1_NABLA_MODEL", str(MODEL))
    os.environ.setdefault("K1_NABLA_TRAIN", str(REFS))
    task = make_task("native")
    lib = task.library()
    return task, lib, task.make_env(lib, eval_mode=False)


def test_sample_xi_ranges(train_env):
    task, lib, env = train_env
    xs = jax.vmap(env.sample_xi)(jax.random.split(jax.random.PRNGKey(3), 256))
    r = np.asarray(xs.kp / env.kp0)
    assert 0.8 <= r.min() < 0.85 and 1.15 < r.max() <= 1.2
    assert np.allclose(np.asarray(xs.kv / env.kv0).clip(0.8, 1.2), np.asarray(xs.kv / env.kv0))
    ms = np.asarray(xs.inertial[:, :, 0] / env.inertial0[None, :, 0])
    assert np.exp(-0.1) - 1e-6 <= ms.min() and ms.max() <= np.exp(0.1) + 1e-6
    np.testing.assert_allclose(np.asarray(xs.inertial[:, :, 1:4] / env.inertial0[None, :, 1:4]), ms[..., None] *
                               np.ones(3), rtol=1e-5)
    t = np.abs(np.asarray(xs.inertial[:, :, 4:]))
    trunk = env.inertial_bodies.index(env.torso_id)
    assert 0.04 < t[:, trunk].max() <= 0.05 and 0.02 < np.delete(t, trunk, 1).max() <= 0.025
    np.testing.assert_allclose(np.asarray(xs.com), np.asarray(xs.inertial[:, trunk, 4:]))
    ev = task.make_env(lib, eval_mode=True)
    # the same physics build as training (one per process), nominal values
    assert (ev.cfg.push, ev.cfg.pd_gains, ev.cfg.inertia, ev.cfg.delay) == ("on",) * 4
    assert not (ev.k1_push or ev.k1_pd or ev.k1_inertia or ev.k1_delay)
    x = ev.sample_xi(jax.random.PRNGKey(0))
    assert np.array_equal(np.asarray(x.kp), np.asarray(ev.kp0)) and np.array_equal(np.asarray(x.inertial),
                                                                                    np.asarray(ev.inertial0))


class FakePhysics:
    """Stands in for EnginePhysics (substeps=1, params): records every call's control and parameters, and moves
    nothing (qpos, qvel come back as they went in)."""

    def __init__(self, nu, nb):
        self.calls, self.nu, self.nb = [], nu, nb

    def rand_layout(self):
        return {"body_inertial": (0, 7 * self.nb)}

    def step(self, qpos, qvel, warm, ctrl, friction, com, rand):
        self.calls.append(dict(ctrl=np.asarray(ctrl), com=np.asarray(com), rand=np.asarray(rand),
                               qvel=np.asarray(qvel), qpos=np.asarray(qpos)))
        return qpos, qvel, warm


def test_randomized_step(train_env):
    """batch_step with delay, pushes and per-world parameters: every substep's target is one of the last three
    control steps' as delayed_ctrl says for some lag in 2..8 (the first step: its own), the parameters are the
    episode's, pushes kick the trunk velocity when due, and compact / restore keep the delay and push memory."""
    from booster_nabla.k1track.env import K1State
    task, lib, env = train_env
    B, nb = 4, len(env.inertial_bodies)
    fake = FakePhysics(env.nu, nb)
    env.physics, env.phys_substeps, env.phys_params = {B: fake}, 1, True
    frames = jnp.asarray([5, 9, 40, 70], jnp.int32)
    s = jax.vmap(env.reset)(jax.random.split(jax.random.PRNGKey(1), B), frames)
    s = s._replace(push_t=jnp.asarray([0.0, 0.02, 1.0, 1.0]))  # envs 0 now, 1 at the next step, 2 and 3 not
    targets, pushed = [], []
    for t in range(4):
        a = jax.random.normal(jax.random.PRNGKey(10 + t), (B, env.nu))
        targets.append(np.asarray(jax.vmap(env.ctrl_of)(a, s.index)))
        v0, pt0 = np.asarray(s.dx.qvel), np.asarray(s.push_t)
        s2 = env.batch_step(s, a)
        assert isinstance(s2, K1State)
        kick = fake.calls[-4]["qvel"] - v0
        pushed.append(np.abs(kick).max(1) > 0)
        assert np.array_equal(pushed[-1], pt0 <= 0), (t, pt0)
        assert np.all(np.abs(kick[:, :3]) <= np.asarray(env.cfg.push_lin) + 1e-6)
        s = s2
    assert pushed[0].tolist() == [True, False, False, False] and pushed[1].tolist() == [False, True, False, False]
    x = s.xi
    for t in range(4):
        for k in range(4):
            call = fake.calls[4 * t + k]
            q, qd = call["qpos"][:, 7:], call["qvel"][:, 6:]
            kp, kv, kp0, kv0 = (np.asarray(v) for v in (x.kp, x.kv, env.kp0, env.kv0))
            # undo gain_target: the delayed target the episode's gains act on
            c = q + (call["ctrl"] - q + (kv - kv0) / kp0 * qd) / (kp / kp0)
            for b in range(B):
                prev = [targets[max(t - d, 0)][b] for d in (0, 1, 2)]
                ok = [np.allclose(c[b], np.asarray(prev[(k - L) // 4 * -1]) if t else prev[0], atol=1e-4)
                      for L in range(2, 9)]
                assert any(ok), (t, k, b)
    r = fake.calls[-1]["rand"]
    np.testing.assert_allclose(r, np.asarray(x.inertial).reshape(B, -1))
    assert np.all(fake.calls[-1]["com"] == 0)  # the Trunk's shift goes through body_inertial, not twice
    back = jax.vmap(env.restore)(env.compact(s))
    for k in ("ctrl1", "ctrl2", "lag", "push_t", "index", "ep"):
        np.testing.assert_array_equal(np.asarray(getattr(back, k)), np.asarray(getattr(s, k)))
    np.testing.assert_array_equal(np.asarray(s.ctrl1), targets[-1])
    assert np.all((np.asarray(s.lag) >= 2) & (np.asarray(s.lag) <= 8))
    ev = task.eval_env(env)  # the trainer's probes: same physics, nothing randomized
    s = jax.vmap(ev.reset)(jax.random.split(jax.random.PRNGKey(2), B), frames)._replace(push_t=jnp.zeros(B))
    n = len(fake.calls)
    a = jnp.zeros((B, env.nu))
    ev.batch_step(s, a)
    tgt = np.asarray(jax.vmap(ev.ctrl_of)(a, s.index))
    assert all(np.allclose(c["ctrl"], tgt) for c in fake.calls[n:])
    assert np.allclose(fake.calls[n]["qvel"], np.asarray(s.dx.qvel))  # no push
    np.testing.assert_allclose(fake.calls[n]["rand"], np.tile(np.asarray(env.inertial0).reshape(1, -1), (B, 1)))


def test_gain_target_equals_scaled_servo(train_env):
    """kp0 (c' - q) - kv0 qd with c' = gain_target(c) equals kp (c - q) - kv qd."""
    _, _, env = train_env
    rng = np.random.default_rng(0)
    c, q, qd = (jnp.asarray(rng.standard_normal((3, env.nu)), jnp.float32) for _ in range(3))
    kp, kv = env.kp0 * 1.17, env.kv0 * 0.83
    c2 = env.gain_target(c, q, qd, kp, kv)
    np.testing.assert_allclose(np.asarray(env.kp0 * (c2 - q) - env.kv0 * qd), np.asarray(kp * (c - q) - kv * qd),
                               rtol=1e-4, atol=1e-4)


def test_hand_end_points(native):
    """The hand-end points sit off the hand links (the fused balls' sites) and are tracked like bodies."""
    from booster_nabla.k1track.env import BODIES
    _, lib, env = native
    for side in ("left", "right"):
        i, j = BODIES.index(f"{side}_hand_end"), BODIES.index(f"{side}_hand_link")
        assert int(env.body_ids[i]) == int(env.body_ids[j])
        d = np.linalg.norm(lib.body_pos[:, i] - lib.body_pos[:, j], axis=1)
        assert 0.05 < d.min() and np.ptp(d) < 1e-4, (d.min(), np.ptp(d))
