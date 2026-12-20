"""K1trackConfig: the [task] section of the k1track family (∇PO's TrackingConfig plus the K1 data and the observation
variant)."""

from dataclasses import dataclass

from nablapo.config.schema import opt
from nablapo.tasks.tracking.config import ONOFF, TrackingConfig

OBS = ("native", "obs122")


@dataclass(frozen=True)
class K1trackConfig(TrackingConfig):
    # "tracking" and "tree" are accepted only so the inherited ∇Mimic configs (base = nablapo:...) pass the type
    # check on their way through; the K1 configs set k1track / forest, and the task refuses tree.
    family: str = opt("k1track", "task family", choices=("k1track", "tracking"))
    dataset: str = opt("beat2", "motion dataset", choices=("beat2", "lafan1"), bitwise=True)
    model_dir: str = opt("", "directory written by tools/nabla/export_k1.py (empty: $K1_NABLA_MODEL)")
    data_file: str = opt("", "training references from tools/nabla/export_motions.py (empty: $K1_NABLA_TRAIN)")
    eval_file: str = opt("", "references of the evaluator inside and after training, e.g. heldout-val (empty: "
                             "$K1_NABLA_EVAL)")
    clip_every: int = opt(1, "keep every n-th clip of data_file (pilots: a spread-out subset of speakers)", min=1,
                          bitwise=True)
    max_clips: int = opt(0, "keep at most this many clips after clip_every (0: all)", min=0, bitwise=True)
    obs: str = opt("native", "policy input: native = ∇Mimic's (10 frames of proprioception history, 10 future "
                             "reference frames of joints, gravity, root velocities and height, anchor orientation); "
                             "obs122 = our deployable tracker's (no history; the current reference frame's joint "
                             "angles and velocities; anchor orientation; the same proprioception)", choices=OBS,
                   bitwise=True)
    engine: str = opt("forest", "NablaEngine's engine: the K1 needs forest (the tree engine is built for the G1: "
                                "torso_link, unlimited servos)", choices=("forest", "tree"), bitwise=True)
    # y1r48dhc's physics and randomization that ∇PO's tracking env lacks (booster_mjlab tasks/tracking/
    # tracking_env_cfg.py, config/k1/env_cfgs.py, robots/booster_k1/{torque_speed,k1_constants}.py). Training only:
    # the evaluation env (eval_mode, eval_env) runs nominal (torque-speed limits stay: they are the motors).
    torque_speed: str = opt("on", "the K1 motors' torque-speed limits (NablaEngine motor curves)", choices=ONOFF,
                            bitwise=True)
    push: str = opt("on", "pushes: every push_interval seconds a uniform kick to the trunk velocity (world frame, "
                          "mjlab push_by_setting_velocity)", choices=ONOFF, bitwise=True)
    push_interval: tuple[float, ...] = opt((1.5, 4.0), "seconds between pushes (uniform)", bitwise=True)
    push_lin: tuple[float, ...] = opt((0.14, 0.14, 0.1), "half-widths of the linear kick x, y, z (m/s)", bitwise=True)
    push_ang: tuple[float, ...] = opt((0.26, 0.26, 0.39), "half-widths of the angular kick roll, pitch, yaw (rad/s)",
                                      bitwise=True)
    pd_gains: str = opt("on", "per-episode scale of each joint's kp and kd (separately)", choices=ONOFF, bitwise=True)
    pd_gain_range: tuple[float, ...] = opt((0.8, 1.2), "uniform range of the kp / kd scales", bitwise=True)
    inertia: str = opt("on", "per-episode mass and centre-of-mass change of every body (mjlab pseudo_inertia with "
                             "alpha and t: mass and inertia x exp(2 alpha), centre of mass + t in the body frame)",
                       choices=ONOFF, bitwise=True)
    inertia_alpha: float = opt(0.05, "half-width of alpha (every body)", min=0.0, bitwise=True)
    inertia_t_trunk: float = opt(0.05, "half-width of the Trunk's centre-of-mass shift per axis (m)", min=0.0,
                                 bitwise=True)
    inertia_t_limbs: float = opt(0.025, "half-width of the other bodies' centre-of-mass shift per axis (m)", min=0.0,
                                 bitwise=True)
    delay: str = opt("on", "actuator command delay: every 5 ms physics substep the servo target is the one of "
                           "delay_lag substeps ago (uniform, resampled every substep unless held with delay_hold); the "
                           "engine then runs one substep per call", choices=ONOFF, bitwise=True)
    delay_lag: tuple[int, ...] = opt((2, 8), "lag range in physics substeps (10-40 ms)", bitwise=True)
    delay_hold: float = opt(0.3, "probability of keeping the previous substep's lag", min=0.0, max=1.0, bitwise=True)
    ref_body_dtype: str = opt("float32", "storage of the tracked bodies' reference tables (positions, orientations, "
                                         "velocities) on the GPU, read back as float32: float16 halves them (train-ab: "
                                         "3.8 -> 1.9 GB; ~1 mm at 2 m, ~1e-3 rad), which the full run needs on 16 GB "
                                         "next to the engine's ~7 GB", choices=("float32", "float16"), bitwise=True)
    kinematics: str = opt("mjx", "where the body poses and velocities of the reward come from: mjx = MJX from the "
                                 "engine's qpos / qvel (differentiable JAX); engine = the engine's kinematics outputs, "
                                 "whose CUDA kernels (nablaengine 1.0.5, g1_engine/kinematics.py) read at most 3 "
                                 "children per body with a stride of 3, so on the K1 (Trunk: 5 children) their "
                                 "gradients are wrong; refused for such models", choices=("mjx", "engine"),
                          bitwise=True)
