"""What each presenter clip shows (track G, G2b): labels next to the motion, nothing is dropped. So far:

activity  "board" = the person's back is to the camera (= the class) for more than half of the clip: writing on or reading
          from the board. "turns" = for 10-50% of it. "audience" = the rest. From GVHMR's in-camera pelvis angle.

presenter_batch.py's `labels` stage writes <out_dir>/labels.json: {clip: {"activity", "away_frac", "human_turn_deg"}}.
The gesture library takes "audience" clips; the tracker can train on all (the turns are good motion).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation as R

AWAY_DEG = 90.0
BOARD_FRAC, TURNS_FRAC = 0.5, 0.1


def facing_deg(global_orient: np.ndarray) -> np.ndarray:
    """Per frame: how far the pelvis faces away from the camera (0 = at it, +-180 = back to it), from GVHMR's in-camera
    SMPL orientation (camera x right, y down, z forward)."""
    f = R.from_rotvec(global_orient).apply([0, 0, 1])
    return np.degrees(np.arctan2(f[:, 0], -f[:, 2]))


def activity(away_frac: float) -> str:
    return "board" if away_frac > BOARD_FRAC else "turns" if away_frac > TURNS_FRAC else "audience"


def label_take(job: tuple[Path, list[tuple[str, float, float, Path]]]) -> dict[str, dict]:
    """(hmr4d_results.pt, [(clip, start s, end s, smplx npz)]) -> labels per clip."""
    import torch
    torch.set_num_threads(1)
    pt, clips = job
    go = torch.load(pt, map_location="cpu", weights_only=True)["smpl_params_incam"]["global_orient"].numpy()
    ang, out = np.abs(facing_deg(go)), {}
    for name, a, b, smplx in clips:
        # the take is 30 fps; GVHMR's frames are the video's (25-30 fps) -> index by the share of the take
        n_take = len(np.load(pt.parents[2] / "takes" / f"{pt.parent.name}.npz")["trans"])
        i, j = (round(x * 30 / n_take * len(ang)) for x in (a, b))
        away = float((ang[i:max(j, i + 1)] > AWAY_DEG).mean())
        r = R.from_rotvec(np.load(smplx)["root_orient"])
        out[name] = dict(activity=activity(away), away_frac=round(away, 3),
                         human_turn_deg=round(float(np.degrees((r[1:] * r[:-1].inv()).magnitude()).max()), 2))
    return out
