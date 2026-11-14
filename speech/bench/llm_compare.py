"""Replay recorded conversation turns through several LLMs and compare speed, length, cut-offs, cost.

Each recorded turn's request.json holds exactly what was sent (history + what the person said); the
system prompt is swapped for today's. Candidates take turns on every request, so network changes hit
them equally. "First piece" is when the streaming chunker could hand the first words to TTS (the
number that decides when the robot starts talking).

    uv run python bench/llm_compare.py                                   # [llm] provider vs fallback
    uv run python bench/llm_compare.py -c anthropic -c groq \
        -c anthropic:model=claude-sonnet-5-5,thinking=between_tools      # add a candidate
    uv run python bench/llm_compare.py --limit 20                        # first 20 turns only

Writes runs/_bench/llm_compare.json (every reply) and llm_compare_pairs.md (replies side by side,
labels hidden; the key is at the bottom) for a blind read.
"""

import argparse
import json
import random
import statistics
import time
from pathlib import Path

from speech.config import SPEECH_DIR, load_config
from speech.llm import make_model, provider_settings
from speech.streaming import Chunker

# $ per million tokens (input, output), list prices 2026-11. Groq runs on the free tier here.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0),
          "claude-fable-5-2": (8.0, 40.0)}


def parse_candidate(spec: str, llm_cfg: dict) -> tuple[str, dict]:
    """'anthropic' or 'anthropic:model=claude-sonnet-5-5,thinking=between_tools' -> (label, settings)."""
    name, _, overrides = spec.partition(":")
    settings = provider_settings(llm_cfg, name)
    for item in filter(None, overrides.split(",")):
        key, _, value = item.partition("=")
        if value == "":
            settings.pop(key, None)  # "thinking=" removes the key
        else:
            settings[key] = value
    label = settings["model"] + "".join(f" {k}={settings.get(k)}" for k in ("effort", "thinking", "reasoning_effort")
                                        if k in settings)
    return label, settings


def recorded_turns(system_prompt: str, limit: int | None) -> list[dict]:
    turns = []
    for request in sorted(SPEECH_DIR.glob("runs/2026-*/turn_*/request.json")):
        messages = json.loads(request.read_text())["messages"]
        if messages and messages[0]["role"] == "system":
            messages = [{"role": "system", "content": system_prompt}] + messages[1:]
        turns.append({"turn": str(request.parent.relative_to(SPEECH_DIR)), "messages": messages,
                      "user": messages[-1]["content"]})
    return turns[:limit] if limit else turns


def run_one(model, messages: list[dict], stream_cfg: dict) -> dict:
    chunker = Chunker(stream_cfg["first_min_words"], stream_cfg["min_words"], stream_cfg["max_words"])
    start = time.monotonic()
    first_piece = []

    def on_text(piece):
        if not first_piece and chunker.feed(piece):
            first_piece.append(time.monotonic() - start)

    try:
        r = model.reply(messages, on_text)
    except Exception as e:  # noqa: BLE001  (record the failure, keep benchmarking)
        return {"error": f"{type(e).__name__}: {e}"[:300]}
    r["first_piece_seconds"] = round(first_piece[0] if first_piece else r["total_seconds"], 3)
    r["words"] = len(r["text"].split())
    r["cut_off"] = not r["text"].rstrip().endswith((".", "!", "?", '"'))
    usage = r.get("usage") or {}
    price = PRICES.get(r["model"])
    if price:
        r["cost_usd"] = (usage.get("input_tokens", 0) * price[0] + usage.get("output_tokens", 0) * price[1]) / 1e6
    return r


def pct(values: list[float], q: float) -> float:
    return sorted(values)[min(len(values) - 1, int(q * len(values)))]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("-c", "--candidate", action="append",
                        help="[llm.<name>] table, optionally :key=value,... overrides (repeatable)")
    parser.add_argument("--limit", type=int, help="only the first N recorded turns")
    args = parser.parse_args()

    cfg = load_config()
    llm_cfg = cfg["llm"]
    specs = args.candidate or [llm_cfg["provider"]] + ([llm_cfg["fallback"]] if llm_cfg.get("fallback") else [])
    candidates = [parse_candidate(s, llm_cfg) for s in specs]
    models = {label: make_model(settings) for label, settings in candidates}
    turns = recorded_turns(llm_cfg["system_prompt"], args.limit)
    print(f"{len(turns)} recorded turns x {len(models)} models")

    for label, model in models.items():  # warm-up: open each connection once, not counted
        model.reply(model.build_messages([], "Hi!"))

    results = []
    for i, t in enumerate(turns):
        row = {"turn": t["turn"], "user": t["user"], "replies": {}}
        order = list(models)
        random.shuffle(order)  # nobody always goes first
        for label in order:
            row["replies"][label] = run_one(models[label], t["messages"], cfg["stream"])
        results.append(row)
        short = " | ".join(f"{row['replies'][label].get('first_piece_seconds', 'ERR')}" for label in models)
        print(f"{i + 1:3d}/{len(turns)}  first piece {short}  {t['user'][:50]!r}")

    out_dir = SPEECH_DIR / "runs" / "_bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "llm_compare.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))

    print(f"\n{'model':58s} {'first piece med/p90':>20s} {'total med':>10s} {'words':>6s} {'cut':>4s} "
          f"{'err':>4s} {'$/10 turns':>10s}")
    for label in models:
        ok = [r["replies"][label] for r in results if "error" not in r["replies"][label]]
        errors = len(results) - len(ok)
        if not ok:
            print(f"{label:58s} all failed")
            continue
        fp = [r["first_piece_seconds"] for r in ok]
        cost = [r.get("cost_usd", 0.0) for r in ok]
        print(f"{label:58s} {statistics.median(fp):9.2f} / {pct(fp, 0.9):5.2f} s "
              f"{statistics.median(r['total_seconds'] for r in ok):9.2f}s "
              f"{statistics.median(r['words'] for r in ok):6.0f} {sum(r['cut_off'] for r in ok):4d} {errors:4d} "
              f"{10 * statistics.mean(cost):10.4f}")

    # Blind side-by-side read: labels shuffled per turn, key at the end.
    lines, key = ["# LLM replies side by side (labels hidden)\n"], []
    for i, row in enumerate(results, 1):
        labels = list(row["replies"])
        random.shuffle(labels)
        lines.append(f"## {i}. {row['user']}\n")
        for letter, label in zip("ABCDEFG", labels):
            lines.append(f"- **{letter}:** {row['replies'][label].get('text', '(error)')}")
        key.append(f"{i}: " + ", ".join(f"{letter}={label}" for letter, label in zip("ABCDEFG", labels)))
        lines.append("")
    lines += ["\n---\n\n<details><summary>Key</summary>\n", *key, "\n</details>"]
    (out_dir / "llm_compare_pairs.md").write_text("\n".join(lines))
    print(f"\nsaved {out_dir / 'llm_compare.json'} and {out_dir / 'llm_compare_pairs.md'}")


if __name__ == "__main__":
    main()
