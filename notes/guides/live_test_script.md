# Standard live test: conversation script

Say the same lines every time, so runs can be compared (speech latency, turn-taking, gestures).
About 3 minutes. Run it with `tools/live_test.sh`, then watch the video it prints.

Speak normally, then stop and wait for the reply before the next line. *Italics* are instructions.

| # | Say | What it tests |
|---|---|---|
| 1 | "Hi, can you hear me okay?" | Greeting; a short, friendly reply |
| 2 | "What's your name?" | Very short reply: gestures should stay small |
| 3 | "Can you explain how a robot keeps its balance?" | A longer explanation: beat gestures over several sentences |
| 4 | "So I was thinking... *(pause 1 s)* ...about getting a dog." | Pause mid-sentence: should **not** cut you off |
| 5 | "Tell me a joke." | Setup and punch line: emphasis on the punch line |
| 6 | "Guess what, I got an A on my robotics exam!" | Excitement in, excitement out (later: a reaction) |
| 7 | "What should I wear to a job interview?" | A list of things (later: context gestures) |
| 8 | "Where would you put a couch in a small room?" | Spatial words (later: pointing) |
| 9 | "Yes." | One-word turn: end-of-turn on very short input |
| 10 | "Okay, thanks. Talk to you later." | Goodbye; ends in listening idle |

**After the run, note:**
- Cut-offs (it answered while you were still talking): which line?
- Long waits before a reply: which line?
- Gestures in the video: natural, too big, too still, wrong moment?
- Anything odd in the voice or the reply text.

Write them in `notes/log.md` under the date, with the session folder name.

## Context gestures (`notes/plans/context_gesture_plan.md`, step C4)

With `[context] enabled = true` in `speech/config.toml`, the standard lines already call for most tags (1 wave,
5 emphasis on the punch line, 6 happy mood, 10 wave). Add these after line 10 (about 1 more minute):

| # | Say | Tag it should get |
|---|---|---|
| 11 | "My dog died last week." | `{mood:sad}`, maybe `{emph}` on the key word |
| 12 | "Should I join the robotics club?" | `{nod}` on "yes", maybe `{point:you}` on "you" |
| 13 | "Can you see me?" | `{shake}` on "no", maybe `{point:me}` |
| 14 | "How big is the universe?" | `{big}` on "huge" / "enormous" |

**After the run, also note:** tags that look wrong (gesture on the wrong word, wrong gesture), a gesture you
expected that didn't happen, a mood that didn't fit. What the robot did with each tag is in
`logs/gesture/live/<time>/tags.jsonl`; `uv run gesture context-check --run logs/gesture/live/<time>` summarizes it.
