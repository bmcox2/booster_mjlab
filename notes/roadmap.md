# Roadmap: A Conversational, Gesturing K1

**2026-12-08 (later): next big goal chosen.** The stationary conversation (first big goal) works end to end in sim.
Next: **vision, walking, personality**, aimed first at a **presenter** (spring 2027 showcase: Talos gives a 5–10 min
talk from a PowerPoint deck about how it was made, drives its slides, looks around the audience, points at the
screen, takes questions, walks a few steps) and long-term at a **companion**. Plan: `plans/presenter_plan.md` (tracks P
presentation, C character, V vision, W walking; steps 9–12 below). Research: `research/vision_walking_personality_2026-12.md`.
Steps 6 and 7 still come first on the robot; step 7's tool calls become the presenter's slide / point / look tools.

**2026-12-08:** the robot sessions planned for 11-19 never happened, and there will be no robot access for a while.
Step 6 (live conversation on the robot, all onboard: `archive/onboard_plan.md`, `plans/robot_session_plan.md`) is ready and waits
for the next robot time; until then the work is laptop + sim. Step 4's history experiment is closed (no history);
step 5's barge-in is built through B3 on the laptop (`plans/barge_in_plan.md`; B4 is on the robot).

**2026-11-13:** step 1 done (4 floor runs 2026-11-12, no falls). Step 6 was pulled forward to Thursday 2026-11-19
(that session didn't happen, see above).

Updated 2026-11-10, after a review against 2025–2026 work (`archive/log_2026-11.md` 2026-11-10, reading list in
`reference/papers.md`): steps re-ordered so the gesture generator comes before more speech work. Previous
version 2026-10-20 (in git). `reference/proposal.md` is the approved plan; the speech/LLM layer below is its
planned extension (tell the lead before changing it).

Priority: a **working system first** (experience, resume); a paper is a bonus. The likely paper
angle is a K1-native streaming generator (outputs K1 joints directly, trained on the ~29 h of
retargeted BEAT2 with audio). Plan without hands.

## Vision

- **First big goal:** a stationary K1 that holds a spoken conversation on the real
  robot, gesturing in sync with its own speech. **Done in sim** (2026-12); the robot run waits for robot access.
- **Second big goal (chosen 2026-12-08): the presenter.** Talos presents from a PowerPoint deck (first talk: how it
  was made): drives the slides, says the speaker notes in its own words, spreads its gaze over the audience, points
  at the screen, takes questions when a hand goes up, walks a few steps. Needs vision, walking and a character
  (`plans/presenter_plan.md`).
- **Long term:** a movie-style companion. The LLM handles the conversation *and* calls robot skills beyond gestures
  (walk to, look at, point, wave); it remembers people, notices them, walks up to them.
- Set aside: the one-on-one tutor (researched 2026-12-08, the first pick before presenter), a learning-gain study.

## Architecture (planned)

Layered; **the LLM never controls joints directly**, it calls skills (the SayCan / Code as
Policies pattern).

```
mic array ─► speech-to-text ─┐
camera ─► person location ───┼─► LLM (conversation + tool calls) ─► TTS audio ─► speaker
                             │        │ tool calls: walk_to, look_at, point_at, wave
                             │        ▼
                             │   gesture generator (TTS audio + text → SMPL-X; e.g. EMAGE)
                             │        ▼
                             │   GMR retarget + ground_clip ─► K1 reference ─► tracker policy ─► joints
                             └─► locomotion: Booster's built-in controller via SDK (at first)
```

| Layer | Status | Where it runs |
|---|---|---|
| 1. Perception: mics → STT; camera → person location | not started | robot / laptop |
| 2. LLM: conversation + skill tool calls | not started | off-robot (cloud API or club GPU over Wi-Fi) |
| 3. TTS: streamed speech audio | not started | off-robot or robot |
| 4. Gesture generator: TTS audio (+ text) → K1 reference | not started. **v0: retrieval** from the K1 BEAT2 clip library; EMAGE only as an offline smoke test (it needs the whole utterance) | club GPU |
| 5. Retargeting: SMPL-X → K1 joints | **exists** (GMR + torso IK + `ground_clip`, offline) | stays offline: builds the library / training data, not in the runtime path |
| 6. Tracker policy | **trained in sim** (`1de2pner`) | onboard |
| 7. Locomotion | Booster's controller via SDK | onboard |

- Beat gestures come from the audio (generator); semantic gestures (point, wave) come from LLM
  tags or a named gesture library (the AMASS waves/points are kept for this).
- **The stable contract is a 50 Hz K1 reference stream** (22 joint positions + velocities, trunk
  orientation; later a root velocity command for walking). Anything may produce it: retrieval, a
  neural generator, the semantic gesture library, a locomotion planner. Version the policy's
  observation layout (hands will change it). SONIC (arXiv 2511.07820) is built this way.
- **Stationary lower body:** the generator supplies arms, head and trunk tilt; the legs follow a
  fixed standing reference. This removes most of what breaks with generated motion (foot
  skating, root height, foot clearance; GenTrack, arXiv 2608.01410). RoboGesture (2608.28693)
  goes further and leaves the legs to the robot's own standing controller.

## Where things stand (2026-10-20)

- **Tracker trained on full BEAT2:** 19 training speakers, ~29 h (Tier A standing + Tier B
  foot shifts). Winner **`1de2pner` `model_5999.pt`** (A+B). On 6 held-out speakers
  (Ayana, Kieks, Li, Nidal, Stewart, Yingqing): **194/194 clips, 0 falls, hands 3.46 cm**.
  Training speakers' unseen takes (val): 466/474 clips, hands 4.43 cm. Details: `archive/log_2026-10.md` 10-19.
- Lesson that keeps holding: most failures are **bad data** (retarget glitches, impossible
  poses), not RL. The sampling safety harness quarantines such clips during training.
- Slice 0 (one Scott clip, video with audio): done except the sync check and the write-up.
- **Not yet touched the physical K1.** Real-world behavior is the biggest unknown.

## Tracker exit criteria ("done in sim")

Real "done" only after hardware deployment.

| # | Criterion | Status |
|---|---|---|
| 1 | Held-out speakers: zero falls, tracking error close to training | **Essentially met** (194/194, held-out hands below val). Left: fix or drop the 3 Solomon val clips that fail in every run + `lawrence_0_12_12_t26-38` (start-of-clip), final longer run chosen by `heldout-val`, score the `test` sets once |
| 2 | Robust under domain randomization (mass, friction, motor strength, latency, noise, pushes) | Training already randomizes friction, PD gains, body mass/inertia, encoder bias, pushes, actuator delay. Left: eval with `--push` and ranges *beyond* training; add observation latency/noise if missing |
| 3 | Sim2sim: plain MuJoCo at the real control rate, deploy observation pipeline | Not started. **Needs a policy-only ONNX export** (obs → actions, reference streamed in): `K1MotionTrackingRunner` skips mjlab's export for big sets because it bundles the whole dataset |
| 4 | Handles imperfect / generated motion (gate before connecting the generator) | Not started. EMAGE output → GMR → `eval-tracking`; expect jitter, foot sliding, impossible poses |
| 5 | Clean transitions: start, idle hold, clip-to-clip blending, return to idle | Not started; **probably the biggest tracker item left**. In training a finished clip teleports the robot to a new start, so it has never practiced idle → gesture → idle. Likely needs stitched clips with idle stretches |
| 6 | Smooth output, no jitter | Not measured. Add an action-rate / jerk metric to `eval-tracking` |
| 7 | Checkpoint frozen, config reproducible, eval numbers logged | Deployment candidate `y1r48dhc` (No-State-Estimation); final run pending (after rows 8–9 and the hardware questions) |
| 8 | Observation history (added 2026-11-10) | Experiment: actor `history_length` 10 vs `y1r48dhc`. A mjlab-based study (arXiv 2607.19903) found no history raised base errors 38–50%. **Closed 2026-12-08: history 10 lost at 6k (`goldj8jt`) and 10k (`1wejgf1h`)**: heldout-val hands 4.21 / 4.60 vs 3.82 cm, val 5.75 / 5.36 vs 4.57. No history in the final run; `deploy/` keeps one frame |
| 9 | Continuous operation (added 2026-11-10) | **Met in sim 2026-11-11** (`gesture conversation`, `y1r48dhc`): 10.1-min conversation, no fall (plain + 3 with pushes and 40 ms delay), drift 8 cm plain / 17 cm with pushes, heading within 8°. Position creeps ~0.5–1 cm/min (no position sensing): consider a foot-slip penalty in the final run; measure on the robot |

## Steps (re-ordered 2026-11-10)

| # | Step | Done when |
|---|---|---|
| 1 | **Hardware, canned clips** (**done 2026-11-12**: 4 floor runs, no falls, handover to Walking) | Dry run passes `check_dry_run.py`; one clip on the gantry, then the floor, `/low_state` + `/joint_ctrl` recorded. Also answer: SDK arms + head while Booster's controller holds the legs? K1 mics with motors running; laptop ↔ robot round trip; compute module |
| 2 | **Generated-motion smoke test** (~1 day; **deferred 2026-11-11** to `plans/gesture_plan.md` step 5, as an extra comparison) | EMAGE offline on ~5 TTS replies → GMR → `ground_clip` → `eval-tracking` + `sim2sim`; failure causes listed |
| 3 | **Retrieval generator v0 in sim** (done 2026-11-11, incl. streaming; context gestures next); plan: `plans/gesture_plan.md` | TTS WAV → 50 Hz K1 reference (matched BEAT2 clips, crossfades, idle, fixed legs); a `speech.loop` reply plays as a dubbed `sim2sim` video, synced within ~100 ms on stressed words; 2-minute continuous run, no fall |
| 4 | **Final tracker run** (after 1–3) | Exit criteria rows 1–9 met in sim: history if it wins, idle + stitched clips in training, fixed lower-body option |
| 5 | **Speech loop streaming** (`plans/speech_plan.md` step 4; steps 1–3 done) | First audio < 1 s median on the test set |
| 6 | **Live conversation on the robot** (all onboard; `archive/onboard_plan.md`, runbook `plans/robot_session_plan.md`): built and rehearsed on the simulated robot, **waits for robot access** (the 2026-11-19 target passed without a session) | 5-minute conversation, no fall, no manual restarts |
| 7 | **LLM tool calls:** look_at, wave, point (barge-in once the K1 audio allows it) | The LLM triggers a wave or point at the right word |
| 7b | **Listening + turn transitions** (`plans/listening_plan.md`, 2026-11-24): listening idle from BEAT2 conversation silences, real listen → respond onsets in the thinking gap, nods, head turned to the speaker (DOA); later, listener motion chosen from the other person's speech (dyadic data) | Each piece preferred in a blind A/B; head within ~15° of the speaker |
| 8 | **Motion vocabulary + learned selector** (`plans/motion_tokens_plan.md`, chosen 2026-11-14: all 19 training speakers, motion words, a model picks the next one from real clips); a generator of new motion (option D) later | Stage 1 replaces library v0; the selector beats stage 1 in a blind viewer comparison |
| 9 | **Presentation mode + character + stage movement + presenter gestures** (detailed plan `plans/presentation_plan.md`, revised 2026-12-11: turning / walking between marks and gestures learned from openly licensed lecture videos added; `plans/presenter_plan.md` tracks P, C; laptop, from winter break 2026-27): deck pipeline (`.pptx` → text, notes, slide PNGs), slide viewer, talk controller with slide tools, Q&A, self-knowledge file; character card incl. body persona + voice, presenter style preset, persona probe suite, memory v1 | In sim, a full talk from the deck with no one touching it, then Q&A, within ±20% of the planned time; probe suite stable |
| 10 | **Vision** (track V): frame source (webcam now, K1 `BoosterMipi` stereo camera later), YOLO-pose people, gaze controller → head offsets (audience mode), screen position, hand raise → Q&A, questioner from DOA + face | Webcam + MuJoCo: gaze spread over 2–3 people, turns to the screen on cue, Q&A on a raised hand; `sim2sim` tracking unchanged with gaze offsets |
| 11 | **Walking** (track W): Booster Walking-mode handover for the showcase; own walk + gesture policy (∇Mimic spike first, else mjlab PPO from `2wagxxko`) on the club PC | `sim2sim`: walks at ≤ 0.3 m/s from velocity commands while tracking heldout-val gestures, no falls, upper-body error ≤ ~1.5× `y1r48dhc` |
| 12 | **Presenter on the robot** (spring 2027) after step 6 and the probe list (camera topics, RAM, SDK walking shortcuts, DOA, head limits) | The "How I was made" talk on the real K1, then the companion track (`plans/presenter_plan.md`, last section) |

Deferred: more Tier B / data cleanup beyond known bad clips, a speech framework switch (Pipecat /
LiveKit), barge-in before the K1 mic check.

## Key risks (ranked 2026-11-10)

1. **No hardware contact yet.** Ankle gains, latency and the final run all depend on it.
   Sim-to-real is where most humanoid projects stall.
2. **No live generator.** EMAGE needs the whole utterance. Streaming BEAT2 models exist
   (LiveGesture 2604.10927, GestureFAR 2609.21576, RoboGesture 2608.28693) but no code was found
   for any. Retrieval v0 avoids the dependency and becomes the baseline.
3. **Continuous operation untested** (exit criterion 9): minutes of idle → gesture → idle, drift,
   heading. No listening behaviour (gaze, nods); BEAT2 is mostly talking.
4. **No observation history** in the policy (exit criterion 8).
5. **Latency is mostly speech** (TTS 82% of the wait; RoboGesture reports the same). Cover it
   with the body: an immediate head turn or posture shift when the user stops talking.
6. **Robot audio:** the K1 hears its own voice and motors; barge-in may fail there.
7. **Foot shifts:** not needed with a fixed lower-body reference; keep Tier B in training for
   robustness, stop investing in it.
8. **No wrists or hands:** palm orientation and hand shape are lost. Judge gestures by watching
   them (viewer ratings later); hand error in cm doesn't measure "natural".
- Later: **walking + gesturing at once** is its own research problem (ExBody2); routes are
  Booster's walk controller with arms overridden, a tracker with a velocity command, or a
  whole-body tracker fed by a planner. Not settled in the field.

## Open questions / to-dos

- **Can Booster's SDK command arms + head while its own standing/walking controller runs the
  legs?** If yes, that's a much simpler v1 fallback and the likely first mobility route.
- Network delay from the club GPU (generator, TTS) to the robot.
- **Hands-on time with the K1, before the final tracker run:** which compute variant the club
  has (QCS8550 / Orin NX 8 GB / AGX Orin 32 GB), SDK joint control, how a custom policy
  coexists with Booster's controller. These decide criteria 2, 3 and 7.
- **Ankle model** (standard vs `-Parallel`): decide with the lead before the final run; it
  picks the robot model the final checkpoint trains on.
- Confirm on the club's unit: 6-mic array + torso speaker, ~80 min battery, whether Booster's
  Doubao LLM integration is installed. Hands are being built by the hardware group (none yet).
- Tell the lead: milestone 1 changed to "tracks real conversational motion" (done in sim), and
  the speech/LLM layer is the planned extension. Then update `reference/proposal.md`.
- Reading list: `reference/papers.md` ("Next reading").

## K1 constraints

22 DoF: head 2 (yaw, pitch), each arm 4 (shoulder ×3, elbow), each leg 6. No wrists, no waist,
no hands yet. Gesture expressiveness comes from shoulders, elbows and head gaze.
