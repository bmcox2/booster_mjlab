"""A ∇PO actor as a torch module.

∇PO writes the policy two ways:

- a light checkpoint ``<run>/ckpt/actor_NNNNNN.npz`` every ``run.ckpt_every`` updates: arrays named
  ``actor/['enc'][i][j]`` (j = 0 weight, 1 bias, 2 norm gain, 3 norm bias) plus ``__meta__`` (update, wall_s, which
  actor: "ema" or "live"); the run's ``policy_spec.json`` sits two folders up;
- a release directory (``nablapo-export-policy``): ``actor.npz`` with flat names ``enc/i/w|b|g|beta`` and
  ``policy_spec.json`` (format ``nablapo.policy/1``).

``load_actor`` reads either. ``NablaActor`` is the same network as nablapo's NumPy reference
(``nablapo/policy/load.py``, ``Policy.act``): hidden layers ``x @ w + b`` → norm (ln1p / ln / rms, before the
activation) → elu / silu, linear last layer. enc_dec actors: ``z = tanh(enc(goal[:-tail]))``,
``action = dec([z, history, goal[-tail:]])``. Training ran the matrix products in bf16 ("bf16x"); ``precision="fp32"``
(the default, what an ONNX file runs) computes them in float32.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn

FORMAT = "nablapo.policy/1"
_PARTS = ("w", "b", "g", "beta")
_CKPT_KEY = re.compile(r"^actor/\['(\w+)'\]\[(\d+)\](?:\[(\d+)\])?$")


@dataclass
class ActorFile:
    spec: dict
    params: dict[str, np.ndarray]  # flat release names: enc/0/w, ..., obs_norm/mean
    meta: dict  # update, wall_s, actor ("ema" / "live"); {} for a release without it
    source: Path


def _flat_from_checkpoint(arrays: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    out = {}
    for k, v in arrays.items():
        if k == "__meta__":
            continue
        m = _CKPT_KEY.match(k)
        if m is None:
            raise ValueError(f"unexpected array {k!r} in a ∇PO light checkpoint")
        part, i, j = m.group(1), int(m.group(2)), m.group(3)
        if part == "obs_norm":
            out[f"obs_norm/{('mean', 'var')[i]}"] = v
        else:
            out[f"{part}/{i}/{_PARTS[int(j)]}"] = v
    return out


def load_actor(path: str | Path) -> ActorFile:
    """A light checkpoint ``actor_NNNNNN.npz`` (spec from ``../../policy_spec.json``, or ``../policy_spec.json``) or a
    release directory / its ``actor.npz``."""
    path = Path(path).expanduser()
    if path.is_dir():
        path = path / "actor.npz"
    spec_path = next((p / "policy_spec.json" for p in (path.parent, path.parent.parent)
                      if (p / "policy_spec.json").exists()), None)
    if spec_path is None:
        raise FileNotFoundError(f"no policy_spec.json next to {path} or in its run directory")
    spec = json.loads(spec_path.read_text())
    if spec.get("format") != FORMAT:
        raise ValueError(f"{spec_path} is not a {FORMAT} policy: {spec.get('format')!r}")
    with np.load(path, allow_pickle=False) as z:
        arrays = {k: z[k] for k in z.files}
    meta = {}
    if "__meta__" in arrays:
        raw = arrays["__meta__"]
        meta = json.loads(raw.tobytes().decode() if raw.dtype == np.uint8 else str(raw))
    params = _flat_from_checkpoint(arrays) if any(k.startswith("actor/") for k in arrays) else arrays
    return ActorFile(spec, {k: np.asarray(v, np.float32) for k, v in params.items()}, meta, path)


class _Mlp(nn.Module):
    def __init__(self, params: dict[str, np.ndarray], part: str, activation: str, norm: str, precision: str):
        super().__init__()
        n = len({k.split("/")[1] for k in params if k.startswith(part + "/")})
        if n == 0:
            raise ValueError(f"no {part}/ layers in the actor")
        self.n, self.norm, self.precision = n, norm, precision
        self.act = nn.SiLU() if activation == "silu" else nn.ELU()
        for i in range(n):
            for nm in _PARTS:
                key = f"{part}/{i}/{nm}"
                if key in params:
                    self.register_buffer(f"{nm}{i}", torch.from_numpy(params[key].copy()))

    def _linear(self, x, i):
        w, b = getattr(self, f"w{i}"), getattr(self, f"b{i}")
        if self.precision == "bf16x":  # bf16 operands and product, float32 bias (nablapo nets/mlp.py _linear)
            return (x.to(torch.bfloat16) @ w.to(torch.bfloat16)).float() + b
        return x @ w + b

    def _normalize(self, h, g, beta, eps=1e-5):
        if self.norm == "rms":
            return h * torch.rsqrt(h.square().mean(-1, keepdim=True) + eps) * g + beta
        mu = h.mean(-1, keepdim=True)
        if self.norm == "ln1p":
            var = torch.clamp(h.square().mean(-1, keepdim=True) - mu.square(), min=0.0)
        else:
            var = (h - mu).square().mean(-1, keepdim=True)
        return (h - mu) * torch.rsqrt(var + eps) * g + beta

    def forward(self, x):
        for i in range(self.n):
            h = self._linear(x, i)
            if i < self.n - 1:
                if hasattr(self, f"g{i}") and self.norm != "none":
                    h = self._normalize(h, getattr(self, f"g{i}"), getattr(self, f"beta{i}"))
                h = self.act(h)
            x = h
        return x


class NablaActor(nn.Module):
    """``forward(history, goal) -> action`` (history = the flattened (H, proprio) rows, oldest first)."""

    def __init__(self, actor: ActorFile, precision: str = "fp32"):
        super().__init__()
        net, obs = actor.spec["network"], actor.spec["observation"]
        if precision not in ("fp32", "bf16x"):
            raise ValueError(f"precision {precision!r}: fp32 or bf16x")
        self.family = net["family"]
        if self.family not in ("enc_dec", "mlp"):
            raise ValueError(f"unsupported network family {self.family!r}")
        act, norm = net.get("activation", "elu"), net.get("norm", "none")
        self.hist_dim, self.goal_dim = int(obs["hist_dim"]), int(obs["goal_dim"])
        self.tail = int(net.get("decoder_tail", 0))
        p = actor.params
        if self.family == "mlp":
            self.net = _Mlp(p, "net", act, norm, precision)
        else:
            self.enc = _Mlp(p, "enc", act, norm, precision)
            self.dec = _Mlp(p, "dec", act, norm, precision)
        self.input_norm = bool(net.get("input_norm"))
        if self.input_norm:
            self.register_buffer("obs_mean", torch.from_numpy(p["obs_norm/mean"].copy()))
            self.register_buffer("obs_var", torch.from_numpy(p["obs_norm/var"].copy()))
            self.norm_eps = float(net.get("input_norm_eps", 1e-8))
        if self.family == "mlp" and (net.get("output") == "tanh" or actor.spec.get("control", {}).get("output") == "tanh"):
            raise ValueError("tanh-output mlp actors are not supported")

    def forward(self, history: torch.Tensor, goal: torch.Tensor) -> torch.Tensor:
        h, g = history, goal
        if self.input_norm:
            x = torch.clamp((torch.cat([h, g], -1) - self.obs_mean) / torch.sqrt(self.obs_var + self.norm_eps),
                            -10.0, 10.0)
            h, g = x[..., : self.hist_dim], x[..., self.hist_dim :]
        if self.family == "mlp":
            return self.net(torch.cat([h, g], -1))
        k = self.tail
        z = torch.tanh(self.enc(g[..., :-k] if k else g))
        parts = [z, h] + ([g[..., -k:]] if k else [])
        return self.dec(torch.cat(parts, -1))


class FlatObsActor(nn.Module):
    """One input vector ``[history, goal]`` → action: the ONNX file's network (TrackingPolicy feeds one vector)."""

    def __init__(self, actor: NablaActor):
        super().__init__()
        self.actor = actor

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        return self.actor(obs[..., : self.actor.hist_dim], obs[..., self.actor.hist_dim :])


@dataclass
class Control:
    """Action → joint setpoints, as the ∇PO task applied them: clip(origin + scale * action, lo, hi)."""

    joint_names: list[str]
    origin: np.ndarray
    scale: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    dt: float

    @classmethod
    def from_spec(cls, spec: dict) -> Control:
        c = spec["control"]
        if c.get("action_mode", "absolute") != "absolute":
            raise ValueError(f"action_mode {c.get('action_mode')!r}: only absolute actions are supported "
                             "(residual actions need the next reference frame as the origin)")
        n = len(spec["robot"]["joint_names"])
        lo, hi = c.get("control_range") or ([-np.inf] * n, [np.inf] * n)
        f = lambda v: np.broadcast_to(np.asarray(v, np.float64), (n,)).copy()  # noqa: E731
        return cls(list(spec["robot"]["joint_names"]), f(c["action_origin"]), f(c["action_scale"]), f(lo), f(hi),
                   float(c.get("dt", 0.02)))


# y1r48dhc's 122 inputs (Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation, deploy/observation.py), in its order.
OBS122_TERMS = (("command", 44), ("motion_anchor_ori_b", 6), ("base_ang_vel", 3), ("joint_pos", 22),
                ("joint_vel", 22), ("actions", 22), ("projected_gravity", 3))
# motion_anchor_ori_b stores columns 0-1 of the rotation row by row (r00 r01 r10 r11 r20 r21); ∇PO column by column.
ROW_TO_COLUMN = (0, 2, 4, 1, 3, 5)


class Obs122Actor(nn.Module):
    """An Arm B (``obs = "obs122"``) actor behind y1r48dhc's exact input: ``forward(obs122) -> action``.

    Inside: ∇PO's history row [joint_pos, joint_vel x 0.2, base_ang_vel x 0.5, projected_gravity, actions] and goal
    [command joints - default pose, command velocities x 0.2, anchor orientation column by column]; then ∇PO's setpoint
    clip, returned as the action that reaches it ((clip(q0 + s a) - q0) / s). So an mjlab-style consumer
    (target = default + scale * action; last action = this output) applies exactly what the policy trained with, and
    ``actions`` in the next input is ∇PO's previous applied action.
    """

    def __init__(self, actor: NablaActor, spec: dict):
        super().__init__()
        if spec.get("task", {}).get("obs") != "obs122":
            raise ValueError(f"not an obs122 policy: {spec.get('task')}")
        nu = len(spec["robot"]["joint_names"])
        if nu != 22 or actor.hist_dim != 3 * nu + 6 or actor.goal_dim != 2 * nu + 6:
            raise ValueError(f"unexpected sizes: {nu} joints, history {actor.hist_dim}, goal {actor.goal_dim}")
        self.actor = actor
        ctl = Control.from_spec(spec)
        f = lambda v: torch.tensor(np.asarray(v), dtype=torch.float32)  # noqa: E731
        self.register_buffer("q0", f(spec["robot"]["default_pose"]))
        self.register_buffer("origin", f(ctl.origin))
        self.register_buffer("scale", f(ctl.scale))
        self.register_buffer("lo", f(ctl.lo))
        self.register_buffer("hi", f(ctl.hi))
        self.register_buffer("perm", torch.tensor(ROW_TO_COLUMN))
        self.nu = nu

    def split(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """obs122 -> (∇PO history row, ∇PO goal)."""
        n = self.nu
        cmd_q, cmd_v = x[..., :n], x[..., n : 2 * n]
        ori = x[..., 2 * n : 2 * n + 6]
        o = 2 * n + 6
        ang, jp = x[..., o : o + 3], x[..., o + 3 : o + 3 + n]
        jv, act = x[..., o + 3 + n : o + 3 + 2 * n], x[..., o + 3 + 2 * n : o + 3 + 3 * n]
        grav = x[..., o + 3 + 3 * n : o + 6 + 3 * n]
        hist = torch.cat([jp, jv * 0.2, ang * 0.5, grav, act], -1)
        goal = torch.cat([cmd_q - self.q0, cmd_v * 0.2, ori[..., self.perm]], -1)
        return hist, goal

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        a = self.actor(*self.split(obs))
        target = torch.minimum(torch.maximum(self.origin + self.scale * a, self.lo), self.hi)
        return (target - self.origin) / self.scale
