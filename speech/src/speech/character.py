"""Talos's character: the system prompt assembled from parts, plus the voice settings (presentation_plan.md C1).

    speech/character/talos.md            the card: +++ TOML settings +++ (voice, body), then who Talos is
    speech/character/talos_facts.md      what Talos may say about itself (P5; skipped while it doesn't exist)
    speech/character/modes/<mode>.md     the rules of one mode: conversation, presenter (the script writer), qa (P4);
                                         its +++ block may set turn_reminder (a line said after every user message)
                                         and facts (more facts files, only for this mode)
    config.toml [context] prompt         the gesture-tag vocabulary (last, so bench/context_bench.py can cut it off)

load_config() calls assemble() when config.toml has a [character] table and puts the result in [llm] system_prompt,
so everything that reads system_prompt keeps working. The whole system prompt is stable for a session, so it is cached
(speech/src/speech/llm.py ClaudeModel: one cache breakpoint on it, one moving with the conversation).

Text conventions in the .md files: `<!-- ... -->` is a note for people (removed); a backslash at the end of a line
joins it with the next, like config.toml's strings, so the files stay readable at 120 columns.

    uv run python -m speech.character            # print the assembled system prompt + its size
    uv run python -m speech.character --mode conversation --out /tmp/system.txt
"""

import argparse
import re
import tomllib
from pathlib import Path

COMMENT_LINE = re.compile(r"^[ \t]*<!--.*?-->[ \t]*\n", re.S | re.M)  # a note on its own line(s): drop the line too
COMMENT = re.compile(r"[ \t]*<!--.*?-->", re.S)  # a note after text: keep the line break
FRONT = re.compile(r"\A\+\+\+\n(.*?)^\+\+\+\n", re.S | re.M)


def clean_text(text: str) -> str:
    """Remove <!-- --> notes, join backslash-continued lines, squeeze blank lines."""
    text = COMMENT.sub("", COMMENT_LINE.sub("", text)).replace("\\\n", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read_card(path: Path) -> tuple[dict, str]:
    """The card's settings (TOML between +++ lines; {} if none) and its prompt text."""
    raw = path.read_text()
    m = FRONT.match(raw)
    settings = tomllib.loads(m.group(1)) if m else {}
    return settings, clean_text(raw[m.end():] if m else raw)


def assemble(char_cfg: dict, base: Path, context_prompt: str = "") -> tuple[str, dict]:
    """System prompt = card -> facts (if the file exists) -> mode rules -> gesture tags. Returns (prompt, settings):
    the card's settings, with the mode file's own (+++ block, e.g. turn_reminder) under "mode".

    char_cfg is config.toml's [character] table: card, mode, facts (paths relative to base = the speech/ folder)."""
    settings, card = read_card(base / char_cfg["card"])
    mode_settings, mode_text = read_card(base / "character" / "modes" / f"{char_cfg.get('mode', 'conversation')}.md")
    parts = [card, *(clean_text(f.read_text()) for f in facts_files(char_cfg, base, mode_settings)), mode_text]
    settings = {**settings, "mode": mode_settings}
    if context_prompt.strip():
        parts.append(context_prompt.strip())
    return "\n\n".join(parts), settings


def facts_files(char_cfg: dict, base: Path, mode_settings: dict) -> list[Path]:
    """The facts files a mode uses: config.toml's, then the mode's own (those that exist)."""
    names = [char_cfg.get("facts"), *mode_settings.get("facts", [])]
    return [base / f for f in names if f and (base / f).exists()]


def apply_voice(tts_cfg: dict, voice: dict) -> None:
    """Lay the card's [voice] over config.toml's [tts] tables (Kokoro's voice is [tts] voice itself)."""
    if "kokoro" in voice:
        tts_cfg["voice"] = voice["kokoro"]
    for engine in ("cartesia", "orpheus", "elevenlabs"):
        if engine in voice and engine in tts_cfg:
            tts_cfg[engine]["voice"] = voice[engine]


def main() -> None:
    from speech.config import SPEECH_DIR, load_config

    ap = argparse.ArgumentParser(description="Print the assembled system prompt.")
    ap.add_argument("--mode", help="override [character] mode")
    ap.add_argument("--out", type=Path, help="write it to this file (for bench/persona_probe.py --system-file)")
    args = ap.parse_args()
    cfg = load_config()
    if "character" not in cfg:
        raise SystemExit("config.toml has no [character] table")
    char_cfg = {**cfg["character"], **({"mode": args.mode} if args.mode else {})}
    ctx = cfg.get("context", {})
    prompt, _ = assemble(char_cfg, SPEECH_DIR, ctx.get("prompt", "") if ctx.get("enabled") else "")
    if args.out:
        args.out.write_text(prompt + "\n")
        print(f"wrote {args.out}")
    else:
        print(prompt)
    print(f"\n[{len(prompt):,} characters, ~{len(prompt) // 4:,} tokens; card {char_cfg['card']}, mode "
          f"{char_cfg.get('mode', 'conversation')}, facts {'yes' if (SPEECH_DIR / char_cfg.get('facts', '-')).exists() else 'not yet'}]")


if __name__ == "__main__":
    main()
