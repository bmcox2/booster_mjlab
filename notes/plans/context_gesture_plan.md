# Context Gestures: Plan

**Note 2026-12-08:** "Thursday" below means the robot session planned for 2026-11-19, which never happened; read
"before / after Thursday" as "before / after the first live conversation on the robot".

Written 2026-11-13. Replaces the sketch in `plans/gesture_plan.md` step 8 ("Context layer") and details step 2 of
`archive/onboard_plan.md` (Mon 11-16 – Wed 11-18). Sim and laptop first; the robot only receives what passed sim.

**Goal:** today the K1's gestures follow only the *sound* of its voice (beats from loudness and accents). Add three
kinds of context that come from *what* it says:

| Layer | Example | Scope | Who decides | What changes in the motion |
|---|---|---|---|---|
| **1. Named gestures** | wave on "hi", point at the listener on "you", arms wide on "huge" | one word | LLM tag | a specific library unit is placed on that word |
| **2. Emphasis** | the punch line of a joke hits harder | one word / phrase | LLM tag | bigger, sharper stroke landing on the stressed word, a beat of stillness before it |
| **3. Mood** | sad news: slower, lower, smaller; good news: livelier | whole reply | LLM tag | retrieval prefers units from emotional BEAT2 takes; speed, size and head pose shift |

**Principle (unchanged from 2026-11-11): sparse, on top of the beats, never instead of them.** A missing context
gesture looks fine; a wrong or constant one looks robotic (a mime acting out every noun). When unsure, add nothing.
**The LLM never produces motion.** It only marks *which* word and *which* label; the generator owns timing, motion
and safety, and may drop any tag.

**Done when:** in sim, a scripted conversation with all three layers on (a joke, a greeting and goodbye, a sad
story, a question at the listener) plays with 0 falls (pushes + 40 ms delay), tags never spoken, every kept named
gesture's stroke within 0.15 s of its word, and you prefer it over beats-only in a blind side-by-side. Before
Thursday only layers 1–2 are required; layer 3 is after Thursday unless 1–2 finish early.

**Status 2026-11-13 (evening): built and tested in sim, waiting on your review.** All of part A (C0–C4) and mood
(M1–M2) are built; results under each step. Your turn:
1. Grade the tagged replies: `speech/runs/_bench/context_bench.md` (C1.5).
2. Pick the named-gesture variants from `logs/gesture/named/*.mp4` (C3.2; `point:you` may need a phone video).
3. Watch `logs/gesture/context_compare/{1_beats_only,2_sparse,3_dense}.mp4` and pick a rate (C2.4, C4.3).
4. Silent mood videos `logs/gesture/context_moods/{neutral,happy,sad}.mp4`: can you (and 3–5 others) tell them apart? (M3)
5. A live test with the mic (`notes/guides/live_test_script.md`, context section).

**Update 2026-11-14 (after Boston's first live test, `archive/log_2026-11.md`):** `{wave}` is now a quick ~2 s wave and `{wave:long}`
the full one; new `{arms_up}` (asked-for "hands up"); tags on the first 5 words of a reply start at pre-start with
a measured voice delay; misheard turns (Whisper confidence < -0.65) make the robot ask to repeat; shorter replies.

## What others do (research, 2026-11-13)

| System | How context is chosen | Timing | Merge with beats | Lesson for us |
|---|---|---|---|---|
| **Anchor paper** (arXiv 2512.17183, Unitree G1) | LLM reads the transcript, retrieves gestures from SeG (a mocap library of 200+ semantic gestures) | "simple stroke phase alignment" (not described) | fused in a token latent space (not described) | Same split as ours: rhythm from audio, meaning from an LLM + library. Their own future work: *timing and frequency* of semantic gestures, and prosody. No prompt, no rate rules, no emotion. |
| **Semantic Gesticulator** (SIGGRAPH 2024, arXiv 2405.09814) | Fine-tuned GPT-3.5 **repeats the transcript and inserts the gesture name inline at the trigger word** | trigger word's midpoint, **snapped to the nearest beat**, placed so the gesture appears **slightly ahead** of the word | gesture's motion tokens replace the beat tokens, with a half-cosine weight ramp | Inline tags at the trigger word are the proven format. Zero-shot prompting gave invalid labels (56.7% accuracy), few-shot 92.8%, fine-tuned 97.8%: **give examples and a closed list**. They note the model sometimes adds too many gestures. |
| **Torshizi et al.** (AAMAS 2025, arXiv 2503.14408) | GPT-4 picks a gesture + its phrase from a closed list of 7 "intents" (Container, Progress, ...) | stroke on the phrase's first word, via TTS word marks | none (the animation system) | Intent list + annotated examples worked best. Without them, GPT-4 **over-produced self-pointing on "I / we / our"**. 88% of the speaker's real gestures fell on the *new information* of the sentence (the "rheme"). Short queries ~1.1–1.2 s: the tags must come out of the reply stream itself, not a second LLM call. |
| **ReSIn-HR** (arXiv 2601.17287, NAO) | Speech emotion recognition gives valence / arousal; the LLM writes keyframes with style words ("slow, medium amplitude") | keyframes spread over the predicted speech length | none | Mood → motion *style* is enough to be noticed (user ratings 4.2 vs 3.4 / 7 for emotional fit). LLM-written keyframes: too slow and unsafe for us; we keep library motion. |
| **Xu, Broekens, Hindriks** (RO-MAN 2013, NAO; from abstracts, PDF host was down) | mood sets parameters of *ongoing* behaviour (waving, pointing) instead of interrupting it | n/a | n/a | Mood should **modulate** gestures, not add "emotion gestures". Most important parameters: **amplitude, hand height, head up/down, speed**. Speed and head height go with arousal (energy). |
| **BEAT / BEAT2** (arXiv 2203.05297; our training data) | Human-annotated: per gesture a type (beat / deictic / iconic / metaphoric), relevance score and trigger word; per take an emotion | n/a | n/a | Gives us the **rate**, **trigger words** and **emotional motion** from our own library speakers (below). |

What nobody has published: rate / cooldown rules, emphasis control, and an emotion → motion mapping for a humanoid
on a tracking policy. Those we set from our data and the viewer test.

## What our data says (measured 2026-11-13)

**Emotion labels:** in BEAT, the emotion is fixed by the take number. Checked against BEAT v1's per-take label files
(`haiyangliu0/BEAT` on Hugging Face) for Wayne, Lawrence and Miranda; identical for all three:

| Takes `*_0_N_N` | 1–64 | 65–72 | 73–80 | 81–86 | 87–94 | 95–102 | 103–110 | 111–118 | `*_1_*` (conversation) |
|---|---|---|---|---|---|---|---|---|---|
| Emotion | neutral | happiness | anger | sadness | contempt | surprise | fear | disgust | neutral |

So no download is needed: emotion = a function of the take name. (BEAT2's readme lists emotion labels, but the
BEAT2 repo has no emotion folder.)

**Library v0 minutes per emotion** (the 3 library speakers): neutral 100 + conversation 264; happiness 3.4 (Miranda) /
9.5 total; sadness 4.9 / 16.7; anger 4.2 / 11.0; surprise 5.7 / 15.0. Thin per speaker (Miranda happy ≈ 150 units),
enough to *bias* retrieval, not to replace it.

**Do emotional takes move differently? Yes, the same way for all three speakers** (mean total hand speed, m/s):

| | Wayne | Lawrence | Miranda | vs neutral |
|---|---|---|---|---|
| neutral | 0.31 | 0.43 | 0.34 | 1 |
| happy | 0.44 | 0.59 | 0.49 | **×1.4** |
| sad | 0.23 | 0.38 | 0.24 | **×0.7–0.9**, hands 2–17 cm lower |
| anger | 0.66 | 0.58 | 0.46 | ×1.3–2.1, hands reach further |

This matches Xu et al.: mood shows up as speed, amplitude and hand height.

**Semantic annotations** (BEAT2 `sem/`, 1.5 MB, one tab-separated file per take: `label start end duration score
word`, e.g. `04_deictic_h 4.035 4.702 0.667 0.4 for me`). Downloaded for the 382 takes of the library speakers
(scratch copy; step C0 stores it properly):
- **5.9 semantic gestures per minute** (deictic + iconic + metaphoric), **11.8% of talking time**, median 1.0 s.
  The rest is beats. This is the natural-speech ceiling for our rate; the K1 can show only part of it (no hands).
- Deictic (pointing) 842: on **I / my / me 262**, on **you / your 36** (BEAT takes are mostly monologues, so few
  points at a listener).
- Iconic 1,790 (top words: one, go, first, big, two, back, huge, long). Metaphoric 1,581 (not, no, more, why, never,
  all, however, everything). Counting needs fingers; size ("big", "huge", "all") and negation ("not", "never") don't.

## Design

### Tag format (one syntax for all three layers)

The LLM writes tags **in curly braces, right before the word they belong to**. Square brackets stay free for
Orpheus' own vocal directions (`[cheerful]`, `[whisper]`, Groq docs), so the two can never be confused.

```
{mood:happy} Oh, {wave} hi there! I'm Talos.
Why did the robot cross the road? Because it was {emph} programmed to.
{mood:sad} I'm sorry, that sounds really hard. Losing a pet is {emph} rough.
Honestly, {point:you} you should try building one. It's a {big} huge project, but fun.
```

| Tag | Layer | Meaning | Motion (K1: no wrists, no hands) | Source |
|---|---|---|---|---|
| `{mood:happy}` `{mood:sad}` (`excited`, `calm` later) | 3 | the whole reply; first token only | style shift (below) | BEAT2 emotional takes |
| `{emph}` | 2 | the next word is the key word: punch line, key point | bigger, sharper stroke on the word | existing beat units |
| `{wave}` | 1 | greeting / goodbye | one arm up, side to side | AMASS `wave_000508`, `wave_001104` (tracked in Oct.) |
| `{point:you}` | 1 | addressing the listener ("you should...") | arm forward toward the listener | BEAT2 deictic on "you"; else phone video |
| `{point:me}` | 1 | stressed self-reference ("*I* built...") | hand toward the chest | BEAT2 deictic on I / me / my (262) |
| `{big}` | 1 | size or amount: big, huge, everything, all | both arms spread | BEAT2 iconic / metaphoric on those words |
| `{nod}` / `{shake}` | 1 | yes / no, agree / disagree | head only: pitch dips / yaw ±10° | made in code (head overlay) |
| `{wave:long}` (2026-11-14) | 1 | asked to wave, waving goodbye | the full wave (3-4 s); `{wave}` is now the quick one (~2 s) | AMASS waves |
| `{arms_up}` (2026-11-14) | 1 | asked to raise arms / hands up, celebrating | both arms up high | library, by motion (no BEAT trigger word) |

Left out on purpose: counting, shapes, "think" (hand to chin), shrug: unreadable without fingers or wrists. Add
later only if a viewer can name them in a silent video.

### Where things happen

```
LLM stream ─► tag parser (speech/) ─► clean text ─► TTS ─► word times
   │             │ tags: {name, word index}                     │
   │             ▼                                              ▼
   │        /begin {mood, early tags}     /piece {audio, words, tags: [{tag, word}]}
   │                         ▼                       ▼
   └─ history without tags   gesture live: rate rules ─► place named units / emphasis / mood in the timeline
```

- **Speech side** (`speech/src/speech/`): parse tags out of the stream (hold back a partial `{...` at a chunk end,
  like the `<think>` hold-back in `llm.py`), keep the word index each tag belongs to, send clean text to TTS, attach
  `tags` to `/begin` and `/piece`. Tags are **removed from the history** sent back to the LLM (keeps it from copying
  its own patterns; the generator enforces rates anyway). Each turn writes `tags.json` (raw text, tags, word times).
- **Generator side** (`src/booster_mjlab/gesture/stream.py`, `generate.py`): rate rules, then each layer below.
  P1 on the robot is unchanged: it still reads the 50 Hz reference.

### Layer 1: named gestures

- Each named gesture has **2–4 variants** (units) with a marked **stroke frame** (the apex: where the meaning
  lands) and its arm side.
- Placement: the stroke lands **at the word's start, up to ~0.15 s before** (Semantic Gesticulator places it
  slightly ahead; people's strokes start with or just before the word they go with: McNeill). Then snap it to the
  nearest audio accent within ±0.15 s (the beat; also corrects Orpheus' estimated word times, 55 ms median error).
- Merge: the segments covering [stroke − preparation, stroke + retraction] are re-cut around the named unit and
  **forced** to it (its variants are the only candidates); the Viterbi search picks the beat units around it with the
  usual transition cost, and the existing crossfades (≤ 2 rad/s per joint) join them. No new blending code.
- Head gestures (`nod`, `shake`) are **added** to the head joints of whatever unit is playing (a smooth 0.4–0.6 s
  bump, clamped to the head's range). The head is light, so the legs don't need to react.
- If the stroke can't be reached in time (tag in the first words of piece 0, no lookahead), use `/begin`: tags in
  the first words start with the pre-start gesture (a greeting wave can start before the voice). Otherwise drop it.

### Layer 2: emphasis

What makes a stroke read as emphatic: it is **bigger and faster**, lands **exactly on the stressed syllable**, and
has **contrast** around it (a held or calm moment before, a short hold after). The generator already has every
piece (activity target, stroke-end timing cost, accent detection); emphasis turns them up for one word:
- Find the word's strongest audio accent (fallback: word start + 30%).
- For the segment containing it: activity target **+1 sd**, stroke-timing weight **×4** with the accent as the only
  target, and a preference for units with large hand reach (peak hand distance from the trunk).
- The segment before: activity **−0.5 sd** (the wind-up reads as calm). The one after: prefer a slow start (hold).
- An optional **amplitude gain** of ~1.15 on the arm joints for ±0.4 s around the stroke (see "Amplitude gain").
- A small head dip (pitch, ~4°, 0.3 s) on the accent: a head beat is a strong emphasis cue.
- The TTS doesn't know about the punch line, so its accent may be weak there; the tag is what makes it land. For
  jokes, the LLM may put a comma before the punch line (the chunker already adds a short pause after commas).

### Layer 3: mood

One mood per reply, from the `{mood:...}` tag at its start (no tag = neutral). It sets five knobs, starting values
from the library measurements above, tuned in step M3:

| Knob | happy | sad | How |
|---|---|---|---|
| Retrieval bias | units from happiness takes | units from sadness takes | cost −`w_mood` for matching takes (soft: neutral units still win when they fit much better) |
| Activity target | +0.5 sd | −0.7 sd | the existing intensity target (`candidates()` in `generate.py`) |
| Speed | prefer stretch ≤ 1 (faster) | prefer stretch ≥ 1 (slower) | shift the preferred time-stretch inside ±15% |
| Amplitude gain | 1.1 | 0.85 | arm joints, see below |
| Head pitch offset | ~3° up | ~5° down | added to head pitch, eased in |

- **Ramps:** mood eases in over ~1 s at the reply start, stays through the reply, then decays back to neutral over
  ~5 s of listening (people don't snap back). The listening idle keeps the head offset while it decays.
- **Only happy and sad first.** They are the clearest in the data and in conversation. `excited` (happy, stronger) and
  `calm` come after the viewer test; anger, contempt, disgust, fear are not moods a friendly club robot should
  show.
- **Optional voice match:** pass `[cheerful]` / `[warm]` / `[sad]` to Orpheus for the same reply (Groq: "more
  directions give a more acted performance"). Only if you like it in a listening test; Kokoro (fallback) can't.

### Amplitude gain (used by layers 2 and 3)

`q' = q_rest + g · (q − q_rest)` on the 8 arm joints, where `q_rest` is the persona's calm idle pose and `g` is
smoothed in time (no steps). `g < 1` pulls the arms toward rest (always safe); `g > 1` pushes them out, so clamp to
joint limits and check self-collision in Gate 1. Velocities are recomputed from the new positions (as everywhere
in the stream). Legs and trunk are untouched, so balance is not affected beyond the arms' extra momentum.

### Rate rules (in the generator, never trusted to the LLM)

Natural speech in our library: 5.9 semantic gestures per minute, ~one per 25 words. Starting rules:
- ≤ 1 named gesture per sentence, ≤ 2 per reply; `{emph}` ≤ 1 per reply.
- Same gesture again only after 10 s (`wave` 60 s, except a goodbye; `point:me` 20 s: the self-pointing trap).
- At most one mood change per reply.
- A tag that breaks a rule is dropped and logged (`dropped: cooldown`); beats continue.
- A config switch `[context] enabled = false` turns everything off in one line (the Thursday escape hatch).

## Steps

Who: **[me]** = Claude builds it, **[you]** = needs you (judging, filming), **[robot]** = needs robot time.
Each step has a check; don't start the next step of the same part until the check passes. **Part A is the
Mon–Wed track B of `archive/onboard_plan.md`**; if the runtime (track A) needs the time, cut from the end of part A.

### Part A: before Thursday (layers 1–2)

#### C0. Data: semantic annotations into the library (Sat or Mon, ~1 h)

1. **[me]** Download `sem/` for all English takes (1.5 MB) to `~/robotics/data/BEAT2/beat_english_v2.0.0/sem/`.
2. **[me]** ~~Rebuild the library with emotion and sem columns~~ Not needed: the library already stores each
   clip's take and start time, so `Units` derives each unit's emotion from the take number at load time
   (`context.take_emotion`), and the mining tool reads `sem/` directly (`context.load_sem`).

**Done 2026-11-13:** 1,620 `sem/` files downloaded; `Units.emotion`, `Units.reach` (hand reach, for emphasis),
`Units.named` (named-gesture units, excluded from beat retrieval). Unit tests `tests/test_gesture_context.py`.

#### C1. Tags through the speech loop (Mon 11-16)

1. **[me]** `speech/src/speech/tags.py`: streaming parser (`feed(piece) -> (clean_text, tags)`), holds back a partial
   `{...`; unknown tag names are dropped and logged; never lets a `{` or `}` reach TTS.
2. **[me]** Map each tag to its word: word index in the cleaned piece text → that word's start / end from
   `tts.json` (Kokoro, Cartesia and estimated Orpheus times all give a word list; match by order, normalised text).
3. **[me]** `/begin` gets `mood` and tags in its early words; `/piece` gets `tags: [{tag, word, start, end}]`.
   `gesture live` accepts and logs them (no motion change yet). History sent to the LLM is tag-free.
4. **[me]** System prompt (`speech/config.toml`): the vocabulary as a table with one-line meanings, **6–8 example
   replies** with tags (both papers: a closed list plus examples beats a bare instruction), "most sentences have
   no tag", "tags are silent markers for your body; never write them inside a word". Keep the rule against
   *describing* gestures in words.
   - **Check:** replay the 90 recorded turns (`speech/bench/llm_compare.py` inputs) through the new prompt: no tag
     ever spoken or left in `reply.json`'s clean text; every tag lands on a word time; first speakable piece not
     slower than now (bench it); tag counts per reply printed.
5. **[you]** Read 30 tagged replies (printout from the bench): mark each tag *fits / doesn't fit*.
   - **Check:** ≥ 80% fit; if over-tagged, cut examples down or add "no tag" examples first.

**Built 2026-11-13** (`speech/src/speech/context.py`, `streaming.py`, `[context]` in `config.toml`; 7 tests in
`speech/tests/test_context.py`). Bench (`speech/bench/context_bench.py`, Claude Haiku 5.5, each turn with and
without the tag prompt): 182 turns, **0 braces ever reach TTS, 0 unknown tags, 0 tags after the last word**, first
speakable piece 0.82 s median with tags vs 0.86 without (p90 1.02 vs 1.30): no cost. 0.5 gesture tags per reply, max 2.
First prompt put `{mood:happy}` on 40% of replies (its own greeting example had one); after narrowing the rule and
the examples (75-turn rerun): happy 16%, sad 4%; jokes and good news happy (+ `{emph}` on the punch line), loss /
failure / loneliness sad, greetings a wave and no mood. **Your grading sheet:** `speech/runs/_bench/context_bench.md`
(the 75-turn run). Cost of both runs: $0.08.

#### C2. Emphasis (Mon–Tue)

1. **[me]** In `MotionStream.speak()`: for an `{emph}` word, the accent search, activity +1 sd, timing weight ×4,
   reach preference, calm wind-up segment, slow-start segment after (Layer 2 above).
2. **[me]** Amplitude gain function (shared with mood), smoothed; head dip on the accent.
3. **[me]** `uv run gesture context-check <session>`: per tag, where the stroke actually landed vs the word / accent,
   kept vs dropped and why, peak hand speed in the emphasis window vs the reply's median.
   - **Check:** on 10 replayed joke / key-point replies, the strongest stroke of the reply lands within 0.15 s of the
     tagged accent in ≥ 8; emphasis-window peak hand speed ≥ 1.3× the reply median; 0 falls in `sim2sim` with
     pushes + 40 ms delay.
4. **[you]** Watch 3 dubbed jokes: no emphasis / emphasis without gain / with gain. Pick.

**Built 2026-11-13** (`stream.MotionStream.speak`, `gesture context-check`). Scripted session (`speech/bench/context_session.py`,
8 turns, Kokoro voice) replayed with pushes + 40 ms delay: both emphases kept, the chosen unit's stroke end
**0.00-0.06 s** from the accent (4/4 incl. the dense run), hands 1.3-4.5x the reply's median speed just before it;
0 falls. Not achieved: a visible *hold* after the stroke (speed after = 1.0-1.2x the stroke's; the next unit starts
lively despite the calmer target). Judge it in the videos (`logs/gesture/context_compare/`) before building more.

#### C3. Named gestures (Tue)

1. **[me]** `uv run gesture mine --tag point:me`: library windows from `sem` rows (deictic on I / me / my, deictic
   on you, iconic or metaphoric on big / huge / all / everything), ranked by a motion check (point:me: a hand
   ends near the chest centre; point:you: a hand ends forward of the trunk at chest height; big: both hands wide).
   Renders the top 20 per tag as short videos (`logs/gesture/named/<tag>/`).
2. **[you]** Watch them; pick 2–4 per tag that read clearly **on the K1** (no hands!). Mark the stroke frame if
   the auto-detected one looks wrong. If `point:you` has nothing good: film 3–4 takes on a phone → GVHMR → GMR →
   `ground_clip` (this pipeline exists for exactly this).
3. **[me]** `named_gestures.json`: tag → variants (clip, frames, stroke frame, side). Waves from the AMASS clips.
   Head overlay for `nod` / `shake`.
4. **[me]** Forced placement in the search (Layer 1 above), plus the `/begin` path for early tags.
   - **Check:** every variant 0 falls in `sim2sim` alone and inside a reply (pushes + 40 ms delay); Gate 1 clean;
     `context-check`: stroke within 0.15 s of its word for ≥ 90% of kept tags.

**Built 2026-11-13** (`uv run gesture mine`, `named-pick`; `named_gestures.json`). Candidates from `sem/` on the 3
library speakers: point:me 104, point:you 15 (mostly Lawrence: BEAT takes are monologues), big 42, plus the 3 AMASS
waves (relabelled 29.93 -> 30 fps copies in `~/robotics/data/gesture/named/`). Review grids:
`logs/gesture/named/{point_me,point_you,big,wave}.mp4` (numbered; "STROKE" marks the stroke frame). By eye:
**big** reads clearly (arms wide), **wave** clearly (right hand up), **point:me** mostly (hand to chest),
**point:you** is unclear from the front camera. The file holds the top 3 per tag (different takes) until you pick.
In the replays every kept named gesture's stroke sits 0.10 s before its word, and the motion's own peak is within
0.02 s of the plan (one point:you +0.36 s, one point:me +0.18 s: crossfades); 0 falls in 3 replays (sparse, dense,
pushes). A greeting `{wave}` on the first word starts at `/begin` (before the voice).
Candidates whose head / arm joints exceed **7 rad/s** are skipped (`--max-joint-speed`): the first ranking put two
`big` variants at 10-11 rad/s on top (mocap spikes; the tracker survived them in sim, but a showcase gesture
shouldn't be the fastest motion in the library). After the cap: point:me 83, point:you 13, big 38 candidates.

#### C4. Rate rules + escape hatch (Tue–Wed)

1. **[me]** Rules from "Rate rules" above, in one place (`gesture/context.py`), with drop reasons in the log;
   `[context] enabled` switch in `speech/config.toml` (off = no tags in the prompt, generator ignores any).
2. **[me]** Scripted test conversation `notes/guides/live_test_script.md` section "context": greeting, a joke, a "you
   should" line, a "huge" line, a yes/no question, goodbye.
3. **[you]** Live test in the sim window (`tools/live_test.sh`) with the script; then watch 3 dubbed versions of the
   same session: **no context / sparse (rules as above) / dense (rules ×2)**. Pick the rate.
   - **Check:** nothing spoken wrong, no falls, response time not worse than the last live test, your rate pick in
     `log.md`.
4. **[me]** Decide what ships Thursday: only layers whose checks passed; otherwise `enabled = false`.

**Built 2026-11-13:** rules in `context.RateLimiter` (per reply, per piece, cooldowns; `rate_scale`); switches:
`[context] enabled` (speech side: no tags in the prompt) and `gesture live --context.no-enabled` (generator ignores
tags). Script section added to `guides/live_test_script.md`. Comparison videos, same audio and seed, 40 ms delay, no pushes:
`logs/gesture/context_compare/{1_beats_only,2_sparse,3_dense}.mp4` (sparse: 9 tags kept of 9; dense, rules x2:
17 of 24).

### Part B: after Thursday (mood, then polish)

#### M1. Mood in the generator (1–2 sessions)

1. **[me]** `{mood:happy|sad}` → the five knobs (Layer 3 table), ramps in and out, decay over listening.
2. **[me]** Mood stats in `context-check`: mean hand speed, hand height and head pitch per reply vs neutral.
   - **Check:** a happy reply's hand speed ≥ 1.2× the same reply rendered neutral, sad ≤ 0.85×; sad hands lower;
     0 falls with pushes + delay; no visible pop at the mood ramp.

**Built 2026-11-13 (ahead of plan):** `MOODS` in `context.py` (happy, sad on; excited, calm defined but off), retrieval
bias + activity + speed + arm gain + head pitch, 1 s ramp in, 5 s fade while listening. Different replies per mood
(scripted session, sparse run): hand speed happy 0.68-0.78, neutral 0.51-0.54, sad 0.15-0.35 m/s; sad hands lower and
head down. **Same replies, mood forced** (`--context.force-mood`, tag-free session, 8 replies each, 0 falls):

| Mood | Hand speed (m/s) | vs neutral | Hand height (m) | Head pitch (rad, + down) |
|---|---|---|---|---|
| neutral | 0.53 | 1 | -0.07 | +0.00 |
| happy | 0.81 | **x1.53** | -0.08 | -0.09 |
| sad | 0.16 | **x0.29** | -0.16 | +0.06 |

Check passed (happy >= 1.2x, sad <= 0.85x, sad hands lower). Silent videos: `logs/gesture/context_moods/`.

#### M2. Mood in the prompt (1 session)

1. **[me]** Prompt: `{mood:...}` only when the reply clearly is happy (good news, a joke, excitement) or sad
   (bad news, sympathy); most replies have none. Examples for each.
2. **[me]** Bench over the recorded turns + 15 written emotional prompts ("my dog died", "I got the internship").
   - **Check:** **[you]** ≥ 80% of mood tags fit; no mood on plain small talk.

**Done with C1 (2026-11-13):** mood is part of the same prompt; see the C1 result above. Left: your grading.

#### M3. Can people see the mood? (1 session) [you]

1. **[me]** The same 6 replies rendered neutral / happy / sad, **silent** videos (no voice to give it away).
2. **[you]** + 3–5 club members: "happy, sad or neutral?" for each (shuffled). This is Xu et al.'s recognition test.
   - **Check:** above chance (33%) for happy and sad, ideally ≥ 60%. If not, raise gain and head offset first
     (Xu: spatial extent and head height mattered most), then the retrieval bias.
3. **[you]** Optional: Orpheus voice directions for mood, listen to 5 pairs, keep or drop.

#### M4. Viewer test (with `plans/gesture_plan.md` step 5)

1. **[me]** Blind pairs on the same replies: beats only vs + context (all layers), context sparse vs dense.
2. **[you]** 5+ viewers, 10+ pairs each; shuffled order.
   - **Check:** + context preferred ≥ 60%; final rate and gain values in `log.md`.

#### M5. Later (notes only)

- **More vocabulary** from the `sem` mining: negation sweep on "not / never" (hand sweep sideways), "together"
  (hands converge), `excited` / `calm` moods. Each one: viewer names it in a silent video, or it doesn't go in.
- **The user's mood:** ReSIn-HR reads the user's emotion from their voice; ours could come from the LLM's reading of
  the transcript first (free), audio emotion later.
- **Listening reactions** (`plans/gesture_plan.md` step 8): nods while the user talks and a reaction tag in the thinking
  gap use the same tag and head-overlay machinery.
- **Hands:** when the hardware group's hands arrive, iconic gestures (shapes, counting) become possible; the tag
  format doesn't change.
- **Tool calls** (roadmap step 7): `look_at`, `point` at a real direction (DOA from the mic array) reuse the named
  gesture placement.

## Pitfalls

- **Over-tagging.** Both papers saw it (Torshizi: self-pointing on every "I"). Rules live in the generator, not the
  prompt, and the C1.5 / M2 checks count it.
- **Tags split across stream pieces** (`{poi` + `nt:you}`): hold back like `<think>`. A leaked brace is spoken by
  Kokoro and may confuse Orpheus.
- **Word matching**: TTS engines tokenise differently ("don't", numbers, punctuation). Match by order and normalised
  text, log any mismatch, drop the tag rather than place it on the wrong word.
- **First-piece lateness**: a tag in the first ~0.5 s of the reply can't get a preparation phase from the audio
  stream; only `/begin` can save it.
- **Amplitude gain > 1** can reach joint limits or the body; clamp, Gate 1, and test on the gantry before the floor.
- **Mood data is thin per speaker** (Miranda: 3.4 min happy). If retrieval bias pulls in odd units, lower `w_mood`
  and lean on gain / speed / head instead.
- **The `need_cut`, `habit` and `nogesture` labels** in `sem/` are not gestures; skip them when mining.

## Learn

- **Gesture types (McNeill):** *beat* (rhythm, no meaning: what we have now), *deictic* (pointing), *iconic* (shows
  a shape or action), *metaphoric* (shows an idea as if it were an object), *emblem* (fixed meaning, like a wave or
  thumbs up). Our named gestures are deictics, emblems and a few iconics.
- **Stroke / apex:** the meaningful peak of a gesture (preparation → stroke → hold → retraction); timing it to the
  word is what makes a gesture belong to the speech.
- **Valence and arousal:** two axes for emotion: pleasant ↔ unpleasant and calm ↔ energetic (Russell's circumplex).
  Speed tracks arousal more than valence; that's why happy and angry both move fast.
- **Why style knobs and not new motion:** every frame still comes from motion the tracker has practised (the
  retrieval argument in `plans/gesture_plan.md`); gain and head offsets stay small so the reference stays in the
  tracker's training distribution.

## Sources (checked 2026-11-13 unless noted)

- Anchor paper: Zhang, *Semantic Co-Speech Gesture Synthesis and Real-Time Control for Humanoid Robots*, [arXiv 2512.17183](https://arxiv.org/abs/2512.17183)
- Zhang, Zeyi et al., *Semantic Gesticulator*, SIGGRAPH 2024, [arXiv 2405.09814](https://arxiv.org/abs/2405.09814) (Table 3 numbers from a summary of its appendix: verify in the PDF before citing)
- Torshizi, Hensel, Shapiro, Marsella, *Large Language Models for Virtual Human Gesture Selection*, AAMAS 2025, [arXiv 2503.14408](https://arxiv.org/abs/2503.14408)
- Chen, Bian, *Real-Time Synchronized Interaction Framework for Emotion-Aware Humanoid Robots* (ReSIn-HR), [arXiv 2601.17287](https://arxiv.org/abs/2601.17287)
- Xu, Broekens, Hindriks, Neerincx, *Mood Expression through Parameterized Functional Behavior of Robots*, RO-MAN 2013 (abstracts and search snippets only; [PDF](https://ii.tudelft.nl/~joostb/files/Xu%20et%20al%202013a.pdf) host refused connections)
- BEAT: Liu et al., [arXiv 2203.05297](https://arxiv.org/abs/2203.05297); BEAT2 files: [H-Liu1997/BEAT2](https://huggingface.co/datasets/H-Liu1997/BEAT2) (`beat_english_v2.0.0/sem/`); per-take emotion: [H-Liu1997/BEAT](https://huggingface.co/datasets/H-Liu1997/BEAT) (`beat_english_v0.2.1/<speaker>/*.csv`)
- Orpheus vocal directions on Groq: [console.groq.com/docs/text-to-speech/orpheus](https://console.groq.com/docs/text-to-speech/orpheus)
- Background, from memory (not re-checked): McNeill, *Hand and Mind* (1992); Russell, *A circumplex model of affect* (1980); gesture apex aligned with pitch accent (Leonard & Cummins 2011)
