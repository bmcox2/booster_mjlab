"""Track G fixes of 2026-12-24: stuck arms, fast arm swaps, board label, turn check."""
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation as R

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import clip_qc  # noqa: E402
import presenter_labels as pl  # noqa: E402
from ik_paths import best_path, max_step  # noqa: E402


def test_best_path_leaves_the_stuck_pass():
    q = np.zeros((2, 10, 1))
    q[0, :5] = 1.5  # pass 0 is stuck for 5 frames, then right
    err = np.full((2, 10), 0.6)
    err[0, :5] = 3.0
    assert max_step(q[best_path(q, err), np.arange(10)]) == 0


def test_best_path_avoids_a_jump_between_equal_fits():
    q = np.zeros((2, 10, 1))
    q[0, :5] = 1.5
    assert max_step(q[best_path(q, np.full((2, 10), 0.6)), np.arange(10)]) == 0


def test_facing_and_activity():
    # GVHMR's camera frame has y down: a person upright and facing the camera is turned 180 deg about x
    front = R.from_euler("x", 180, degrees=True)
    back = R.from_euler("y", 180, degrees=True) * front
    ang = np.abs(pl.facing_deg(np.stack([front.as_rotvec(), back.as_rotvec()])))
    assert ang == pytest.approx([0, 180], abs=1e-6)
    assert [pl.activity(x) for x in (0.0, 0.3, 0.9)] == ["audience", "turns", "board"]


@pytest.mark.parametrize("k1,human,bad", [(6.4, 8.0, False), (6.4, None, True), (10.0, 1.6, True), (16.0, 16.0, True), (5.0, 0.5, False)])
def test_a_real_turn_passes(k1, human, bad):
    lim = clip_qc.LIMITS
    real = min(lim["root_turn_human"] * (human or 0.0), lim["root_turn_max_deg"])
    assert (k1 > max(lim["root_turn_deg"], real)) == bad


def test_fast_swap_is_slowed_and_the_hand_stays():
    pc = pytest.importorskip("presenter_clean")
    from ground_clip import DEFAULT_GMR_XML, DEFAULT_ROBOT_XML, Grounder
    ik = pc.ArmIK(Grounder(DEFAULT_GMR_XML, DEFAULT_ROBOT_XML))
    n, dof = 60, np.zeros((60, 22))
    cols = ik.arm["left"]["cols"]
    s = np.clip((np.arange(n) - 28) / 3, 0, 1)
    dof[:, cols] = np.array([-0.2, -0.25, -0.1, -1.6]) + s[:, None] * np.array([-1.2, 0.0, 1.2, 0.0])  # pitch and yaw trade
    motion = dict(fps=30, dof_pos=dof, root_pos=np.zeros((n, 3)), root_rot=np.tile([0.0, 0, 0, 1], (n, 1)))
    out, info = pc.fix_swaps(motion, ik, pc.CleanCfg())
    assert len(info) == 1 and max_step(out["dof_pos"]) <= 0.25 + 1e-6 < max_step(dof)
    assert np.allclose(out["dof_pos"][:10], dof[:10]) and np.allclose(out["dof_pos"][-10:], dof[-10:])
