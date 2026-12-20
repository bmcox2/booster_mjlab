"""K1trackConfig: the [task] section of the k1track family (∇PO's TrackingConfig plus the K1 data and the observation
variant)."""

from dataclasses import dataclass

from nablapo.config.schema import opt
from nablapo.tasks.tracking.config import TrackingConfig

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
    kinematics: str = opt("mjx", "where the body poses and velocities of the reward come from: mjx = MJX from the "
                                 "engine's qpos / qvel (differentiable JAX); engine = the engine's kinematics outputs, "
                                 "whose CUDA kernels (nablaengine 1.0.5, g1_engine/kinematics.py) read at most 3 "
                                 "children per body with a stride of 3, so on the K1 (Trunk: 5 children) their "
                                 "gradients are wrong; refused for such models", choices=("mjx", "engine"),
                          bitwise=True)
