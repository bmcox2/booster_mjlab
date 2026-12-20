"""End-to-end gradient check of a ∇PO tracking task: d(sum of rewards over H steps)/d(actions) from JAX (the engine's
VJP plus the env's reward code) against central differences, per world along a random action direction.

  python grad_e2e.py CONFIG [--set k=v ...] [--envs 64] [--horizons 1 4 16] [--eps 0.01 0.03]

Run it on the K1 config and on the G1 one (nablapo's lafan1_tracking.toml) as the control: on the G1, training works.
Prints per horizon and eps: the median relative error, the share of worlds where the signs agree, and the
correlation of the two across worlds; also per reward term at H = 1.
"""

import argparse

import jax
import jax.numpy as jnp
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--set", nargs="+", default=[])
    ap.add_argument("--envs", type=int, default=64)
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 4, 16])
    ap.add_argument("--eps", type=float, nargs="+", default=[0.01, 0.03])
    ap.add_argument("--noise", type=float, default=0.3, help="action noise around the reference-holding action")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    from nablapo.config import resolve
    from nablapo.tasks import registry
    res = resolve(a.config, list(a.set))
    task = registry.get(res.config.task.family)(res.config.task)
    B = a.envs
    built = task.build({"batch_sizes": (B,)})
    env = built.env
    print(f"task {res.config.task.family}: nu {env.nu}, frames {env.n_frames}, residual {env.cfg.residual_action}")

    rng = np.random.default_rng(a.seed)
    hmax = max(a.horizons)
    ok = np.nonzero(np.asarray(env.ref_last) - np.arange(env.n_frames) > hmax + 2)[0]
    frames = jnp.asarray(rng.choice(ok, B, replace=False), jnp.int32)
    keys = jax.random.split(jax.random.PRNGKey(a.seed), B)
    s0 = jax.jit(jax.vmap(env.reset))(keys, frames)

    # actions that hold the reference (absolute: (ref joints - q0) / scale; residual: 0) plus noise
    idx = jnp.minimum(frames[None, :] + 1 + jnp.arange(hmax)[:, None], env.ref_last[frames][None, :])
    if env.cfg.residual_action:
        hold = jnp.zeros((hmax, B, env.nu))
    else:
        hold = (env.ref_qpos[idx, 7:] - env.q0) / env.action_scale
    a0 = hold + a.noise * jnp.asarray(rng.standard_normal(hold.shape), jnp.float32)

    def rollout(acts):
        s, tot, terms = s0, jnp.zeros(B), None
        for t in range(acts.shape[0]):
            s2 = env.batch_step(s, acts[t])
            r, tm = jax.vmap(env.reward)(s, s2, acts[t])
            tot = tot + r
            if terms is None:
                terms = tm
            s = s2
        return tot, terms

    for H in a.horizons:
        f = jax.jit(lambda x: rollout(x)[0])
        x0 = a0[:H]
        g = jax.jit(jax.grad(lambda x: f(x).sum()))(x0)
        d = jnp.asarray(rng.standard_normal(x0.shape), jnp.float32)
        d = d / jnp.sqrt(jnp.sum(d ** 2, axis=(0, 2), keepdims=True))
        an = np.asarray(jnp.sum(g * d, axis=(0, 2)))
        for eps in a.eps:
            fd = np.asarray((f(x0 + eps * d) - f(x0 - eps * d)) / (2 * eps))
            rel = np.abs(fd - an) / np.maximum(np.maximum(np.abs(fd), np.abs(an)), 1e-9)
            same = np.mean(np.sign(fd) == np.sign(an))
            cor = np.corrcoef(fd, an)[0, 1]
            print(f"H={H:3d} eps={eps:.3f}: rel median {np.median(rel):.3g} p90 {np.quantile(rel, 0.9):.3g}, "
                  f"sign agree {same:.2f}, corr {cor:.3f}, |an| median {np.median(np.abs(an)):.3g}, "
                  f"|fd| median {np.median(np.abs(fd)):.3g}, nonfinite {int((~np.isfinite(an)).sum())}")

    # per term at H = 1
    x0 = a0[:1]
    d = jnp.asarray(rng.standard_normal(x0.shape), jnp.float32)
    d = d / jnp.sqrt(jnp.sum(d ** 2, axis=(0, 2), keepdims=True))
    names = list(jax.jit(lambda x: rollout(x)[1])(x0).keys())
    eps = a.eps[0]
    for n in names:
        fn = jax.jit(lambda x, n=n: rollout(x)[1][n])
        g = jax.grad(lambda x: fn(x).sum())(x0)
        an = np.asarray(jnp.sum(g * d, axis=(0, 2)))
        fd = np.asarray((fn(x0 + eps * d) - fn(x0 - eps * d)) / (2 * eps))
        same = np.mean(np.sign(fd) == np.sign(an))
        cor = np.corrcoef(fd, an)[0, 1] if np.std(fd) > 0 and np.std(an) > 0 else float("nan")
        print(f"  term {n:14s}: sign agree {same:.2f}, corr {cor:.3f}, |an| {np.median(np.abs(an)):.3g}, "
              f"|fd| {np.median(np.abs(fd)):.3g}")


if __name__ == "__main__":
    main()
