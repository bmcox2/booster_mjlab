"""The k1track task (host side): ∇PO's TrackingTask with the K1 model, our BEAT2 references, a held-out evaluation
library and the K1's policy specification."""

import dataclasses

import numpy as np
from nablapo import __version__
from nablapo.tasks.tracking.evaluate import TrackingEvaluator
from nablapo.tasks.tracking.task import TrackingTask

from . import model as k1
from . import motion
from .config import K1trackConfig
from .env import BODIES, K1trackEnv


def max_children(m):
    """The most child bodies of any body after the world (the K1: the Trunk's 5)."""
    return int(np.bincount(m.body_parentid[2:], minlength=m.nbody)[1:].max())


class K1trackTask(TrackingTask):
    name = "k1track"
    Config = K1trackConfig
    actor_family = "enc_dec"

    def _model(self):
        m, _ = k1.build_model(k1.model_dir(self.cfg.model_dir), self.cfg.solver_iterations)
        return m

    def library(self):
        cfg = self.cfg
        return motion.load(motion.data_file(cfg.data_file, "train"), self._model(), BODIES, cfg.clip_every,
                           cfg.max_clips)

    def eval_library(self):
        """Every clip of eval_file (e.g. heldout-val): the evaluator's library inside and after training. ∇PO's
        tracking evaluator rolls out all clips of its library at once, which the 10,776 training clips can't do."""
        return motion.load(motion.data_file(self.cfg.eval_file, "eval"), self._model(), BODIES)

    def make_env(self, lib=None, eval_mode=False):
        """A K1trackEnv; eval_mode: every DR term and noise off, and y1r48dhc's randomization too (pushes, gains,
        inertia, delay: nominal values; the torque-speed limits stay). The physics it builds is the training env's
        (the config's switches decide the build; NablaEngine allows one build per process), only the values differ."""
        cfg = self.cfg
        if eval_mode:
            off = {f.name: "off" for f in dataclasses.fields(cfg.dr) if not f.name.endswith("_range")}
            cfg = dataclasses.replace(cfg, dr=dataclasses.replace(cfg.dr, **off))
        env = K1trackEnv(lib if lib is not None else self.library(), cfg, k1.model_dir(cfg.model_dir))
        if eval_mode:
            env.k1_push = env.k1_pd = env.k1_inertia = env.k1_delay = False
        return env

    def eval_env(self, env):
        """The training env (tables and physics shared) with every randomization off: ∇PO's eval_env, and nominal
        gains / inertials, no pushes, no delay through the same physics."""
        e = super().eval_env(env)
        e.k1_push = e.k1_pd = e.k1_inertia = e.k1_delay = False
        return e

    def attach_physics(self, env, sizes, train=True):
        """∇PO's physics, with the K1's anchor (Trunk) as NablaEngine's COM-offset body (the body the com DR term
        moves). For a G1-class model (one free tree, one hinge per body) the engine takes capability.COM_BODY, the
        G1's "torso_link", whenever no name is given, and EnginePhysics passes none; the default is pointed at the
        Trunk while the physics is built, then restored."""
        if not (self.cfg.physics == "engine" and train):
            return super().attach_physics(env, sizes, train)
        from nablaengine.model import capability
        old = capability.COM_BODY
        capability.COM_BODY = env.m.body(env.torso_id).name
        try:
            if self.cfg.kinematics == "engine":
                if max_children(env.m) > 3:
                    raise ValueError(f"task.kinematics = engine: a body of this model has {max_children(env.m)} "
                                     "children, and the engine's kinematics kernels read at most 3 (wrong gradients); "
                                     "use task.kinematics = mjx")
                return super().attach_physics(env, sizes, train)
            return self._engine_without_kinematics(env, sizes)
        finally:
            capability.COM_BODY = old

    def _engine_without_kinematics(self, env, sizes):
        """nablapo.physics.engine.make with kinematics=False (the step returns (qpos', qvel', warm') and
        finish_physics computes the bodies with MJX from them), plus what the env's randomization needs: the K1's
        torque-speed curves (motor_limits), per-world body inertials (params), one physics substep per call when the
        command delay or the PD-gain scale is on (the target changes within a control step)."""
        import mujoco
        from nablaengine.jax_ffi import EnginePhysics
        from nablaengine.params import PhysicsParams
        from nablapo.physics import engine
        cfg = self.cfg
        engine.select(env.m, cfg.engine)
        env.m.opt.disableflags |= int(mujoco.mjtDisableBit.mjDSBL_SENSOR)
        kw = {}
        if cfg.torque_speed == "on":
            kw["motor_limits"] = k1.motor_limits(env.m, env.meta)
        # PD-gain scales are not engine parameters: NablaEngine 1.0.5 refuses per-world actuator gains together with
        # torque-speed limits; the env folds them into each substep's servo target instead (K1trackEnv.batch_step)
        fields, pkw = [], {}
        if cfg.inertia == "on":
            fields.append("body_inertial")
            pkw["inertial_bodies"] = env.inertial_bodies
        if fields:
            kw["params"] = PhysicsParams(fields=tuple(fields), **pkw)
        env.phys_substeps = 1 if "on" in (cfg.delay, cfg.pd_gains) else k1.SUBSTEPS
        env.phys_params = bool(fields)
        env.physics = {b: EnginePhysics(env.m, b, np.asarray(env.foot_pairs), env.torso_id, kinematics=False,
                                        use_model=True, clamp_kv=cfg.engine_clamp_kv, normal=cfg.engine_normal,
                                        clamp_soft=None, substeps=env.phys_substeps, **kw) for b in sizes}
        return {"backend": "engine", "kinematics": "mjx", "substeps_per_call": env.phys_substeps,
                "params": list(fields), "torque_speed": cfg.torque_speed, **engine.info(env.physics[sizes[0]])}

    def evaluator(self, protocol, ctx):
        """The tracking evaluator on the evaluation library (eval_file), whatever library ctx carries."""
        return TrackingEvaluator(self, protocol, ctx["actor_spec"], self.eval_library())

    def policy_spec(self, env):
        m = env.m
        meta = env.meta
        return {
            "task": {"name": self.name, "version": 1, "obs": self.cfg.obs},
            "robot": {"model": f"booster_k1@{meta.get('commit', '')}", "source_task": meta["task"],
                      "joint_names": k1.joint_names(m), "kp": np.asarray(env.kp).tolist(),
                      "kd": (-np.asarray(m.actuator_biasprm[:, 2])).tolist(), "effort_limit": env.effort.tolist(),
                      "default_pose": np.asarray(env.q0).tolist()},
            "control": {"dt": env.dt, "action_mode": "residual" if self.cfg.residual_action else "absolute",
                        "action_origin": np.asarray(env.action_origin).tolist(),
                        "action_scale": np.asarray(env.action_scale).tolist(),
                        "control_range": [np.asarray(env.ctrl_lo).tolist(), np.asarray(env.ctrl_hi).tolist()]},
            "library_version": __version__,
        }
