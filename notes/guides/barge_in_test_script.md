# Barge-in test script

A ~15-minute headset session for testing barge-in (`notes/plans/barge_in_plan.md`, B3). 28 lines in four parts.

## Before you start

1. **Headset:** use one that plugs in by wire or a USB dongle, not Bluetooth. Bluetooth adds 150–300 ms of
   changing delay once its mic is on.
2. **Settings → Sound:** pick the headset under both **Output** and **Input**.
3. **Terminal 1** (repo folder):

   ```
   uv run gesture live
   ```

4. **Terminal 2:**

   ```
   cd speech && uv run python -m speech.loop --hands-free
   ```

   It should print `barge-in on`. If it says `shadow`, it only logs and won't stop when you talk over it.

5. **Don't press Enter in terminal 2.** Enter interrupts the robot.

## Part A: stay quiet (lines 1–10)

Say the line, then say nothing until about 2 s after the robot stops talking.

| # | You say |
|---|---|
| 1 | "Hi, what's your name?" |
| 2 | "How tall are you?" |
| 3 | "Where does your name come from?" |
| 4 | "Who built you?" |
| 5 | "What's your favorite thing about robotics?" |
| 6 | "Can you wave?" |
| 7 | "What can't you do yet?" |
| 8 | "Do you like talking to people?" |
| 9 | "What's a fun fact about humanoid robots?" |
| 10 | "Thanks, that's interesting." |

**Expect:** it never stops by itself.

## Part B: talk over it (lines 11–20)

Ask for the story. At the moment shown, say the cut-in line, then stop talking.

| # | You ask | When to cut in | Cut-in line |
|---|---|---|---|
| 11 | "Tell me a story about a robot learning to dance." | ~1 s in | "Wait, hold on a second." |
| 12 | "Tell me a story about a lighthouse keeper." | ~5 s in, mid-sentence | "Sorry, can I ask you something about that?" |
| 13 | "Tell me a story about a lost dog." | ~5 s in, **quietly** | "Wait…" |
| 14 | "Tell me a story about a trip to the moon." | ~8 s in | "Actually, never mind, let's talk about something else." |
| 15 | "Tell me a story about a dragon who can't fly." | ~3 s in, **short** | "Stop." |
| 16 | "Explain how a robot keeps its balance." | ~5 s in | "Hang on, what do you mean by that?" |
| 17 | "Tell me a story about a chess-playing robot." | near the end | "Okay, okay, I get it." |
| 18 | "Tell me a story about a haunted house." | ~4 s in, **long** | "Wait, wait, that reminds me of something that happened to me last year, can I tell you about it?" |
| 19 | "Explain what reinforcement learning is." | ~6 s in | "Hmm, I don't think that's right." |
| 20 | "Tell me a story about a pirate." | ~2 s in | "Excuse me, quick question." |

**Expect:** the voice stops about half a second after you start (a moment later on the short ones). It then
answers what you said, and doesn't repeat or finish the story it was telling.

## Part C: backchannels only (lines 21–25)

Ask, then say only the one short sound about halfway through, and nothing else.

| # | You ask | Halfway through, say only |
|---|---|---|
| 21 | "Tell me a story about a clever fox." | "Mm-hm." |
| 22 | "Tell me a story about a snowman." | "Yeah." |
| 23 | "Explain how airplanes fly." | "Right." |
| 24 | "Tell me a story about a time traveler." | "Oh, nice." |
| 25 | "Tell me a story about a small town baker." | "Uh-huh." |

**Expect:** it keeps talking at the same volume and finishes the story properly ("Oh, nice" may stop it: that's
two words).

## Part D: pause mid-thought (lines 26–28)

Pause about 1.5 s where the dots are (count "one Mississippi"), then keep going.

| # | You say |
|---|---|
| 26 | "I was thinking about… … getting a dog, what breed would you pick?" |
| 27 | "Can you tell me… … what the weather is like on Mars?" |
| 28 | "My favorite movie is… … probably Interstellar, have you heard of it?" |

**Expect:** it answers your whole sentence, not just the first half.

## When you're done

1. Ctrl+C in terminal 2. It prints `saved N turns in runs/<session>`: send that session name.
2. Ctrl+C in terminal 1.

If something goes off-script (it mishears you, you cut in at the wrong moment), keep going and note the line number.

## Scoring (for the bench)

`speech/bench/bargein_sweep.py` scores a session by these parts. Its default turn numbers follow the
2026-12-08 session: a cut-in that lands after a reply becomes its own turn and shifts the numbering, so check the
turn numbers in `speech/runs/<session>/` first and pass `--a / --b / --c`.
