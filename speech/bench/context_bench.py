"""Does the LLM tag its replies sensibly? (notes/plans/context_gesture_plan.md checks C1.4, C1.5, M2.2)

Replays the recorded turns (and EXTRA: prompts that call for a mood, a joke, a greeting...) through the
configured LLM twice: with the context prompt (tags) and without it, alternating, so network changes hit
both equally. Measures: tags per reply, which tags, moods, unknown tags, anything in braces left in the
spoken text, tags that don't sit before a word, and the first speakable piece with vs without tags.

    uv run python bench/context_bench.py              # all recorded turns + EXTRA
    uv run python bench/context_bench.py --limit 30   # first 30 recorded turns + EXTRA

Writes runs/_bench/context_bench.json and context_bench.md (every tagged reply, for you to mark each
tag fits / doesn't fit).
"""

import argparse
import json
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

from speech.config import SPEECH_DIR, load_config
from speech.context import extract
from speech.llm import make_model, provider_settings

sys.path.insert(0, str(Path(__file__).parent))
from llm_compare import recorded_turns, run_one  # noqa: E402

EXTRA = [
    "Hi! I'm new to the club.", "Good morning, Talos!", "Okay, I have to go now. See you later!",
    "Tell me a joke.", "Do you know any robot jokes?", "Tell me something funny about computers.",
    "My grandma passed away yesterday.", "I failed my exam today.", "I'm feeling kind of lonely this week.",
    "I just got an internship at a robotics company!", "We won the competition!",
    "Should I learn Python or C plus plus first?", "Can you see me right now?", "Are you able to walk?",
    "How big is the universe?",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    cfg = load_config()
    llm_cfg = cfg["llm"]
    if not cfg.get("context", {}).get("enabled"):
        raise SystemExit("[context] enabled = false in config.toml: nothing to test")
    with_tags = llm_cfg["system_prompt"]
    without = with_tags[: with_tags.rindex(cfg["context"]["prompt"].strip())].rstrip()
    settings = provider_settings(llm_cfg, llm_cfg["provider"])
    models = {"tags": make_model({**settings, "system_prompt": with_tags}),
              "plain": make_model({**settings, "system_prompt": without})}
    for m in models.values():
        m.reply(m.build_messages([], "Hi!"))  # warm the connection
    turns = recorded_turns(with_tags, args.limit)
    turns += [{"turn": f"extra_{i:02d}", "user": u, "messages": [{"role": "system", "content": with_tags},
                                                                    {"role": "user", "content": u}]}
              for i, u in enumerate(EXTRA)]
    print(f"{len(turns)} turns x 2 ({settings['model']})")
    rows = []
    for i, t in enumerate(turns):
        row = {"turn": t["turn"], "user": t["user"]}
        order = ["tags", "plain"] if i % 2 == 0 else ["plain", "tags"]
        for label in order:
            sys_prompt = with_tags if label == "tags" else without
            msgs = [{"role": "system", "content": sys_prompt}] + [m for m in t["messages"][1:]]
            row[label] = run_one(models[label], msgs, cfg["stream"])
        r = row["tags"]
        if "error" not in r:
            raw = r.get("tagged_text") or r["text"]
            clean, tags = extract(raw)
            n = len(clean.split())
            r["clean"], r["tags"] = clean, tags
            r["braces_left"] = "{" in clean or "}" in clean
            r["tag_after_last_word"] = sum(t_["word"] >= n for t_ in tags if not t_["tag"].startswith("mood:"))
        rows.append(row)
        tg = " ".join(f"{x['tag']}" for x in r.get("tags", []))
        print(f"{i + 1:3d}/{len(turns)} {t['user'][:45]!r:48s} {tg}")

    ok = [r for r in rows if "error" not in r["tags"] and "error" not in r["plain"]]
    tags = [x for r in ok for x in r["tags"]["tags"]]
    per = [len([x for x in r["tags"]["tags"] if not x["tag"].startswith("mood:")]) for r in ok]
    fp = {k: [r[k]["first_piece_seconds"] for r in ok] for k in ("tags", "plain")}
    summary = {
        "turns": len(rows), "errors": len(rows) - len(ok), "model": settings["model"],
        "replies_with_any_tag": sum(bool(r["tags"]["tags"]) for r in ok),
        "gesture_tags_per_reply_mean": statistics.mean(per) if per else 0,
        "gesture_tags_max_in_a_reply": max(per) if per else 0,
        "tag_counts": dict(Counter(x["tag"] for x in tags)),
        "unknown_tags": [x["tag"] for x in tags if "dropped" in x],
        "braces_left_in_spoken_text": sum(r["tags"]["braces_left"] for r in ok),
        "tags_after_last_word": sum(r["tags"]["tag_after_last_word"] for r in ok),
        "first_piece_s_median": {k: statistics.median(v) for k, v in fp.items()},
        "first_piece_s_p90": {k: sorted(v)[int(0.9 * (len(v) - 1))] for k, v in fp.items()},
        "words_median": {k: statistics.median(r[k]["words"] for r in ok) for k in ("tags", "plain")},
        "cost_usd": sum(r[k].get("cost_usd", 0) for r in ok for k in ("tags", "plain")),
    }
    out = SPEECH_DIR / "runs" / "_bench"
    out.mkdir(parents=True, exist_ok=True)
    (out / "context_bench.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1, ensure_ascii=False))
    lines = ["# Context tags: grade each tag", "",
             "For every reply with tags: put an x in [x] if the tag fits, leave [ ] if it doesn't. "
             "Target (plan C1.5): >= 80% fit. Replies without tags are listed at the end (did one need a tag?).", ""]
    tagged = [r for r in ok if r["tags"]["tags"]]
    random.Random(0).shuffle(tagged)
    for r in tagged:
        lines.append(f"**You:** {r['user']}  ")
        lines.append(f"**Talos:** {r['tags']['tagged_text'] if 'tagged_text' in r['tags'] else r['tags']['text']}  ")
        lines += [f"- [ ] `{x['tag']}`" for x in r["tags"]["tags"]] + [""]
    lines += ["## Replies without tags", ""] + [f"- {r['user'][:60]} -> {r['tags']['text'][:100]}" for r in ok if not r["tags"]["tags"]]
    (out / "context_bench.md").write_text("\n".join(lines))
    print(json.dumps(summary, indent=1))
    print(f"-> {out / 'context_bench.md'} (grade it), {out / 'context_bench.json'}")


if __name__ == "__main__":
    main()
