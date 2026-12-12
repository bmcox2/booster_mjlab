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
