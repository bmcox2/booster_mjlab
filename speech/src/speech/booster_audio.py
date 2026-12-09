"""The Booster SDK's audio manager, shared by the mic (speech/mic.py) and the speaker (streaming.SdkOutput).

One AudioManager per process: the SDK's channel is initialised once ([audio] sdk_net_if). UNTESTED until the robot
(notes/plans/barge_in_plan.md B4); written from booster_robotics_sdk_python 1.6.3's python_example/sdk_pybind_audio_example.py.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_manager = None


def manager(cfg: dict):
    """The process's AudioManager (created on first use)."""
    global _manager
    with _lock:
        if _manager is None:
            import booster_robotics_sdk_python as br

            br.ChannelFactory.Instance().Init(0, cfg.get("sdk_net_if", "127.0.0.1"))
            m = br.AudioManager()
            m.Init()
            _manager = m
        return _manager


def reset() -> None:
    """Forget the manager (tests)."""
    global _manager
    with _lock:
        _manager = None
