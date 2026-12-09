# Listening and the listen → respond transition

Written 2026-11-24. **Status: research direction, not scheduled.** First pieces after barge-in
(`plans/barge_in_plan.md`, whose body duck is the first listening behavior). Replaces the "Listening reactions" item in
`plans/gesture_plan.md` step 8 (its levels 1–3 are L3 and L2 here).

Who: **[me]** = Claude builds it, **[you]** = needs you (watching, judging), **[robot]** = needs robot time.

## Why

Every gesture so far is for the robot's own speech. But most of a conversation is the robot **listening**, and
the moments people notice most are the **switches**: you stop, it starts; it stops, you start. Today the robot
plays a generic calm idle while you talk, then the reply's gestures start when its voice starts. Companies that
sell conversational robots put a lot of work exactly here (`reference/industry.md`): always-on breathing and gaze (Ameca,
AgiBot), going still when the user speaks (Reachy Mini), turning to the speaker (Fourier GR-3), nods timed by a
turn-taking model (Furhat / KTH).

**Rule from the context-gesture work, which applies even more here: a missing reaction looks fine; a wrong or
constant one looks robotic.** A canned "thinking" look before every reply is constant, so it's out. Real
behavior varies with the situation (people look away at the start of a turn more often when the answer needs
thought: Kendon 1967 on gaze at turn starts; later work links gaze aversion to how hard the question is).

## What we have already

- **BEAT2 conversation takes** (`additional` split, session 1): only the actor was recorded, the partner was
  remote, so **the silences are real listening** and the speech onsets after them are **real listen → respond
  transitions**, with full-body motion and word timings. Counted 2026-11-24 over the 154 takes:

  | | |
  |---|---|
  | Conversation audio | 26 h |
  | Silences ≥ 1 s (listening) | 3.3 h |
  | Speech onsets after ≥ 1 / 2 / 4 s of silence | 4,071 / 1,468 / 739 |
  | Most onsets after ≥ 2 s | Miranda 223 (our idle persona), Ayana 172 (held out), Scott 172, Lawrence 171, Carla 171 |

  Not in BEAT2: what the partner said, so it can't teach *what to react to*, only *how people move* while
  listening and when starting to talk.
- **Machinery:** `Modulation` (arm gain, head offsets, nods / shakes) in `gesture/context.py`; idle player and
  stitching in `stream.py`; Silero VAD + Smart Turn in the speech loop; after barge-in B2, the mic stays on and
  each turn records `duplex.wav` (mic + robot voice, 2 channels).

## Phases

### L0. Measure what people do (laptop, 1 session) [me]
On the BEAT2 conversation takes (training speakers; held-out ones for checking):
1. **Listening vs talking:** hand speed, trunk sway, head yaw / pitch range and speed during silences ≥ 2 s vs
   speech. Is listening just "smaller talking", or different (more head, fewer arms)?
2. **The transition window**, −2 s … +1 s around each speech onset after ≥ 2 s of silence: when does motion start
   relative to the first word (gestures often begin a little before speech)? Head pitch / yaw at the onset
   (looking away, up, down)? How varied is it between onsets of one speaker?
3. Videos: 20 random onsets from 4 speakers, side by side with their audio (`live_video` style), for **[you]**
   to watch: does it look like "starting to answer"?

**Check:** a one-page summary in `log.md` with the numbers; your call on whether real transitions look different
from what our robot does now (idle → reply start).

### L1. Listening idle from real listening (laptop + sim, 1–2 sessions) [me]
Build the idle library from BEAT2 **listening** segments (silences ≥ 2 s, passing the V4 quality gate) instead of
low-motion windows of talking. Persona as now (Miranda first). Keep the body duck from barge-in.
**Check:** 10-minute sim conversation, no falls; **[you]** blind A/B: old idle vs listening idle while a voice
talks to the robot.

### L2. Transitions from real onsets (laptop + sim, 1–2 sessions) [me]
In the gap between your turn ending and the robot's voice starting (~1.2–1.5 s), play the **first second of a
real onset unit** (from the 1,468), joined to the reply's first unit. Varied by construction: it's whatever that
person did, sometimes a glance away, sometimes a breath and a shoulder lift, sometimes almost nothing. Choose the
onset by fit to the reply (a long or hard reply → onsets followed by long turns; a short "yes" → short ones) and
by the same retrieval costs as replies.
**Check:** **[you]** blind A/B on 10 replies: idle → reply (now) vs onset → reply. Keep only if preferred.

### L3. Backchannel nods while you talk (laptop, then robot)
`plans/gesture_plan.md` step 8, level 1: small head-pitch nods at your phrase ends, rate-limited. Start with the rule
(pauses from the VAD). Later, if the rule feels mechanical, a learned timing model: **VAP** (Voice Activity
Projection, Ekstedt & Skantze; open code), fine-tuned for backchannels by Inoue et al. (NAACL 2025, "Yeah, Un,
Oh") and extended to **nod timing and type** for an avatar (2025). VAP takes 2-channel audio (user + robot), which
is what `duplex.wav` records.

### L4. Turn toward the speaker (robot, 1 session)
When you start talking, the head (yaw, then a little pitch) turns toward the sound direction from the Booster
SDK's DOA (`notes/archive/onboard_plan.md`), smoothed, holds while you talk; trunk and feet stay. Only while the robot is
silent (its own voice confuses DOA). **[robot]** first: log DOA vs where you stand at 5 positions, motors on.
Later the camera (face direction) refines it; then it's the `look_at` skill (roadmap step 7).
**Check:** the head ends within ~15° of you at all 5 positions; no turn on the robot's own voice or motor noise.

### L5. Research: react to *what the other person says* (next semester)
Your idea: the same retrieval idea as the speaker gestures, flipped, so the robot's listening motion is chosen
from **the other person's** speech. This needs data where both people are recorded:

| Dataset | What | Notes |
|---|---|---|
| **Seamless Interaction** (Meta FAIR, 2025, arXiv 2506.22554) | 4,000+ h face-to-face, 4,000+ people, both sides' audio + video; dyadic models that generate active listening, react to visual cues (mutual gaze, smile mirroring) | Code `facebookresearch/seamless_interaction`, data on Hugging Face. Check: body format (3D joints or video only?) and license |
| Audio2Photoreal (Meta, 2024, arXiv 2401.01885) | Dyadic, full body, multi-view studio | Smaller; check release |
| CANDOR | Large video corpus of conversations | Video only: needs pose estimation (GVHMR) → GMR |

Open questions, the reasons this is research:
- **Delay:** reacting to a word takes hearing + deciding + moving. Listeners are partly *predictive* (VAP predicts
  2 s ahead), and nods / posture don't need to be word-exact, so ~300 ms may be fine. Measure in L3.
- **Vision:** much listener behavior answers the speaker's face and body (smile mirroring, gaze). Audio first;
  the K1's head camera later.
- **Possible paper angle:** listener + transition behavior on a humanoid is much less studied than speaker
  gestures, and BEAT2's conversation takes + a dyadic set + the K1 make a concrete system. Check the literature
  before committing (start from SynerGest, arXiv 2610.24031, which evaluates on Seamless Interaction).

## Order

Barge-in B1–B3 (with the body duck) → L0 → L1 → L2 → L3 (rule) → L4 at the next robot session → L5 next
semester. L0–L2 need only the laptop and the data already on disk.
