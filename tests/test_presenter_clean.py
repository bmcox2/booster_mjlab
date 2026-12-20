"""tools/presenter_clean.py: stance / pivot planning and contact masks (pure numpy, no models needed)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import presenter_clean as pc  # noqa: E402

FPS = 30.0


def test_no_pivot_within_twist():
    cfg = pc.CleanCfg()
    t = np.arange(150) / FPS
    yaw = np.radians(20) * np.sin(2 * np.pi * t / 3)  # 40 deg range < 2 x 25
    sigma, _, pivots = pc.plan_stance(yaw, FPS, cfg)
    assert pivots == []
    assert np.ptp(sigma["left"]) == 0 and np.ptp(sigma["right"]) == 0


def test_turn_becomes_one_pivot_left_foot_first():
    cfg = pc.CleanCfg()
    n = 180
    yaw = np.radians(np.r_[np.zeros(60), np.linspace(0, 90, 30), np.full(n - 90, 90)])  # 90 deg left turn
    sigma, psi, pivots = pc.plan_stance(yaw, FPS, cfg)
    assert len(pivots) == 1 and pivots[0]["first"] == "left" and pivots[0]["deg"] > 0
    # both feet end up turned, the left one starts first, each turns monotonically
    for s in ("left", "right"):
        assert np.all(np.diff(sigma[s]) >= -1e-9)
    started = {s: int(np.argmax(sigma[s] > sigma[s][0] + 1e-6)) for s in sigma}
    assert started["left"] < started["right"]
    # the trunk never twists past the limit (plus smoothing slack) against the mean stance
    twist = np.degrees(np.abs(psi - (sigma["left"] + sigma["right"]) / 2))
    assert twist.max() < cfg.twist_max_deg + 15


def test_contact_masks_hysteresis_and_min_duration():
    cfg = pc.CleanCfg()
    d = np.full(90, 0.10)
    d[10:40] = 0.02       # contact: enters below 2.5 cm
    d[25:27] = 0.04       # stays on between enter and exit distances
    d[60:63] = 0.01       # 0.1 s blip: shorter than min_contact_s, dropped
    on = pc.contact_masks(d, FPS, cfg)
    assert on[12:38].all()
    assert not on[55:70].any()
    assert not on[:5].any() and not on[45:55].any()


def test_toward_stops_at_target():
    c = np.zeros(2)
    assert np.allclose(pc._toward(np.array([0.05, 0.0]), c, 0.02), [0.03, 0.0])
    assert np.allclose(pc._toward(np.array([0.01, 0.0]), c, 0.02), [0.0, 0.0])
