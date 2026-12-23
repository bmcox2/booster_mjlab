"""Load config.toml and .env so every stage reads the same settings."""

import os
import tomllib
from pathlib import Path

from dotenv import load_dotenv

# speech/ folder (this file is speech/src/speech/config.py, so go up 3 levels).
SPEECH_DIR = Path(__file__).resolve().parents[2]
RUNS_DIR = SPEECH_DIR / "runs"


def latest_turn() -> Path:
    """The most recent runs/<session>/turn_NN folder (so stages can run on 'the last recording')."""
    turns = sorted(RUNS_DIR.glob("*/turn_*"))
    turns = [t for t in turns if not t.parent.name.startswith("_")]  # skip test folders like _setup_check
    if not turns:
        raise SystemExit(f"No recordings in {RUNS_DIR}. Record one first: uv run python -m speech.audio")
    return turns[-1]


def _merge(base: dict, over: dict) -> dict:
    """``over`` laid on ``base``, table by table (a key in ``over`` replaces the same key in ``base``)."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(mode: str | None = None) -> dict:
    """Read speech/config.toml into a dict, and put .env's keys (GROQ_API_KEY) in the environment.

    mode: a character mode (character/modes/<mode>.md) instead of [character] mode.

    With SPEECH_PROFILE=<name> set, config.<name>.toml is laid on top: it lists only what differs
    (config.robot.toml: the K1's mic and speaker, no local models; tools/robot_conversation.sh sets it)."""
    load_dotenv(SPEECH_DIR / ".env")
    with open(SPEECH_DIR / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    profile = os.environ.get("SPEECH_PROFILE", "")
    if profile:
        with open(SPEECH_DIR / f"config.{profile}.toml", "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
        cfg["profile"] = profile
    ctx = cfg.get("context", {})
    # Context gestures (notes/plans/context_gesture_plan.md): the tag vocabulary is part of the system prompt.
    tags = ctx["prompt"] if ctx.get("enabled") and ctx.get("prompt") else ""
    if "character" in cfg and "llm" in cfg:
        # Character card + facts + mode rules + tags (speech/src/speech/character.py, presentation_plan.md C1).
        from speech.character import apply_voice, assemble
        if mode:
            cfg["character"]["mode"] = mode
        cfg["llm"]["system_prompt"], card = assemble(cfg["character"], SPEECH_DIR, tags)
        apply_voice(cfg.setdefault("tts", {}), card.get("voice", {}))
        if card["mode"].get("turn_reminder"):
            cfg["llm"]["turn_reminder"] = card["mode"]["turn_reminder"]
        cfg["character"]["settings"] = card
    elif tags and "llm" in cfg:
        cfg["llm"]["system_prompt"] = cfg["llm"]["system_prompt"].rstrip() + "\n\n" + tags.strip()
    return cfg
