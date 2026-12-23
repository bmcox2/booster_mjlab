# Next phase: Talos the presenter (spring 2027) → Talos the companion (ongoing)

Written 2026-12-08 (end of fall semester, no robot access until spring). **Status (2026-12-22):** tracks P + C mostly built and track G running (`plans/presentation_plan.md`, `plans/presenter_gestures_plan.md`); W2 done (`plans/nablamimic_plan.md`); V, W1 and W3 not started.
Research behind it: `research/vision_walking_personality_2026-12.md` (report + ∇Mimic addendum; raw notes in
`research/raw_2026-12/`). Earlier ideas list (tutor / presenter / class / companion compared): `log.md` 2026-12-08.

Who: **[me]** = Claude builds it, **[you]** = needs you (writing the deck, watching, judging), **[robot]** = needs robot time.

## Why
The semester goal is met in sim: a full spoken conversation with gestures, end to end (robot run of the whole loop still pending; no robot access until spring). You chose the next big pieces: **vision, walking, personality**. The first goal is a **presenter**: Talos gives a talk from a **PowerPoint** deck, and the first topic is **how Talos itself was made**. The long-term goal is a movie-style **companion**. A research study is out for now.

Research done 2026-12-08: five researchers plus a report (`Eyes first, legs later, character throughout`, written assuming a tutor; most of it carries over). Facts from it that shape this plan:
- **The head camera is not a RealSense.** The robot reports `Camera: BoosterMipi`, a passive stereo module: 544×488, 105°×94°, ~5 px per degree. Fine for faces and hands at 1–3 m, can't read fine print. The ROS 2 topic names are unknown.
- **The Orin NX may have 8 GB.** So: small detectors (YOLO-pose with TensorRT) on the robot; anything smarter in the cloud.
- **Booster's walker drives 20 joints, arms included.** Two shortcuts to gesture while it walks are unconfirmed (SDK `weight` blending, undocumented `UpperBodyCustomControl`). Handing control over to Walking mode is documented.
- **Persona:** LLM personas stay stable on task-like talk (a talk is task-like) and drift in emotional chat (the companion).
- **Illinois BIPA:** no face recognition or voiceprints without signed consent first.
- **∇Mimic** (SAI Lab, UC Davis, Apache-2.0) trains tracking in minutes via differentiable simulation. It's G1-only so far. ∇PO has a joystick + motion-tracking task. Its engine is its own MuJoCo reimplementation, with JAX/PyTorch interfaces.

**The showcase (spring 2027):** a 5–10 minute talk on the real K1, "How I was made". Talos:
- advances the slides itself;
- speaks from the speaker notes in its own words, in persona;
- looks around the audience and turns to the screen when it refers to it, pointing at it;
- notices a raised hand and takes questions;
- walks a few steps across the "stage".

---

## Track P: Presentation mode (the core; laptop only)
**Detailed plan for P + C (roadmap step 9): `plans/presentation_plan.md` (2026-12-11).** It changes four things here: the talk is a rehearsed script written by the LLM (Q&A stays live), slides change by timed tags instead of tool calls, C4 memory moves to the companion track, and **turning + walking between stage marks (track S) and presenter gestures learned from openly licensed lecture videos (track G, own file `plans/presenter_gestures_plan.md`) are now part of step 9**. Track W below keeps the velocity-command walk + gesture policy.

How it fits the existing loop: a new mode in the speech loop (`speech/`), using the same STT → LLM → TTS → gesture path. The LLM gets slide tools.

1. **Deck pipeline:** `.pptx` → `python-pptx` gives slide titles, text and speaker notes → LibreOffice headless exports one PNG per slide → `deck.json` (text, notes, image path, optional time budget per slide). You write the deck in PowerPoint or Google Slides and export a `.pptx`. Live PowerPoint control is skipped: it doesn't run on Linux and is fragile.
2. **Slide viewer:** a full-screen browser page on the laptop or TV driving the projector, showing the PNGs. A tiny HTTP/WebSocket server with `/slide/<n>`, the same pattern as `gesture live`'s HTTP endpoints. The robot (or the laptop in sim) calls it over the network.
3. **Talk controller:** a per-slide state machine.
   - The LLM gets the slide's notes as an outline, plus the slide image (the vision input already researched).
   - It says the points in persona with context tags, then calls `next_slide`.
   - A time budget per slide; tools `next_slide`, `go_to_slide(n)`, `point_at_screen`, `look_at_audience`.
4. **Q&A mode:** after the last slide, or when a hand goes up (Track V), Talos switches to normal conversation. The context is the deck plus the self-knowledge file, and it can `go_to_slide` to answer. Barge-in (B3) already works for interruptions.
5. **Self-knowledge file:** a curated, checked fact sheet about Talos built from `CLAUDE.md`, `notes/log.md` and the roadmap: tracker, data, gesture generator, speech stack, milestones. This keeps the LLM from making up its own history. Loaded with the presentation.
6. **The "How I was made" deck:** you write it (I draft an outline and the notes from the log). It's also the first rehearsal material.

Done when: in sim, `gesture live` + speech loop + viewer give a full talk from the deck without anyone touching it, with Q&A afterwards, and the timing stays within ±20%.

## Track C: Character (personality; laptop only, quick)
1. **Character card v1** at the top of every call (prompt-cached): name, stance, values, speech habits + sample lines, what it doesn't do, an honesty line. It also names the **body persona** (BEAT2 speaker subset, arm-size setting) and the **voice** (Cartesia voice + speed), so words, body and voice stay one character. Starting point: the existing `system_prompt` in `speech/config.toml`.
2. **Presenter style knobs:** larger, faster gestures read as more extraverted, which suits an audience; avoid jerky motion, which reads as nervous. Implemented as a "presenter" preset over the existing `[context]` arm-size / head modulation.
3. **Persona probe suite:** 20–30 fixed questions, run after any prompt or model change, scored by an LLM judge. Lives in `speech/bench/`.
4. **Memory v1** (needed mainly for the companion, cheap to start): per-person `profile.md` + `episodes/` via Claude's memory tool, keyed by a **spoken name**, with "what do you remember" / "forget that". Stored locally.

Done when: the probe suite passes before and after a 30-turn session; a blind check that the presenter preset reads as "more energetic, not nervous".

## Track V: Vision (laptop webcam now, K1 camera in spring)
1. **Frame source interface:** webcam now. The K1 camera plugs in later; its ROS 2 topic is found at the first robot session, and HULKs' and B-Human's open K1 code are references for reading it. Test on 544×488 frames from day one, so what we build matches what the robot sees.
2. **People:** YOLO11n/26n-pose (GPU on the laptop; TensorRT on the Orin later) + ByteTrack IDs. Face position from the keypoints.
3. **Gaze controller → head offsets in the 50 Hz stream:**
   - low layer: deadband 2–3°, quick head jumps over ~10°, smooth following, clamped to ±45° yaw, each detection stamped with the head angles at capture time;
   - high layer, **audience mode**: rest 2–4 s on one person, move between people, look at the screen when the talk refers to the slide, look at the questioner during Q&A.
4. **Screen position:** calibrated once (a fixed yaw/pitch from where Talos stands), no vision needed. Used by `point_at_screen` and by gaze.
5. **Hand raise** (wrist above shoulder, held ~1 s, only while the head is still) → triggers Q&A. **Questioner** = a raised hand, or mic direction (DOA) matched to a face, off while Talos speaks.
6. **Safety check:** `sim2sim` with sustained gaze offsets (±35° yaw) to confirm `y1r48dhc` still tracks them. It learned from BEAT2 head motion. Reduce the gesture head amplitude while gaze is active.

Done when: in the MuJoCo window with the webcam, Talos spreads its gaze across 2–3 people, turns to the screen on cue, and starts Q&A when a hand goes up; `sim2sim` shows no drop in tracking.

## Track W: Walking (club PC over break, robot in spring)
1. **For the showcase, Path A:** stop the tracker → Booster Walking mode → `Move()` a few steps / turn to face → back to Custom mode. Rehearsed against `fake_robot.py`; timed and checked for wobble on the gantry in spring. Arms stay quiet while walking.
2. **∇Mimic spike (club PC, break):** detailed in `plans/nablamimic_plan.md` (2026-12-11: phases 0–6, two input variants, decision gate).
   1. Reproduce their G1 LAFAN1 result (minutes; Blackwell needs CUDA ≥ 12.8 `nvcc`).
   2. Load the K1 model into NablaEngine (its engine already lists the Booster T1).
   3. Train K1 tracking on our BEAT2 data (`train-ab:v0`) and compare against `y1r48dhc` **through our own `eval-tracking` / `sim2sim` (plain MuJoCo, deploy observations)**. That's the neutral referee: a policy must pass there to be trusted.
   4. If it matches, try ∇PO's joystick + tracking task with the reference limited to the upper body.
   - **Decision gate:** ∇Mimic matches `y1r48dhc` on heldout-val in `sim2sim` → it becomes the training engine for the walk-and-gesture policy (fast iterations for reward design). Otherwise use mjlab PPO.
3. **Walk + gesture policy (Path D), whichever engine wins:**
   - the legs follow a velocity command and also see the arm reference (current plus a few future frames, which the streaming generator already produces);
   - arm targets from the BEAT2 library mixed with random targets (HugWBC), eased in;
   - a center-of-mass reward (ULC). It matters on the K1: there's no waist, so the legs absorb all the arm motion;
   - AMP style on legs and root only. Starting point: `2wagxxko`.
   - `sim2sim` with pushes and delay.
4. **Spring:** test the SDK shortcuts on the gantry (blending, `UpperBodyCustomControl`), then the Path D policy on the gantry.

Done when (break): one policy in `sim2sim` walks from velocity commands at ≤ 0.3 m/s while tracking BEAT2 gestures, with no falls across heldout-val gesture clips, and upper-body error within ~1.5× `y1r48dhc` standing.

## First robot sessions (spring)
1. `plans/robot_session_plan.md`: the whole conversation on the K1 for the first time (re-run `robot_install.sh`), then barge-in B4.
2. The probe list from the research report: camera topics, resolution and latency, a reading test; `free -h` / `tegrastats` / JetPack; SDK `dir()` for `UpperBodyCustomControl`; a `weight` blending test on the gantry; Walking-mode handover time; real head limits; DOA accuracy with and without its own voice; motor temperatures over 10 minutes; frame upload time.
3. Camera into the frame source; TensorRT engine built on the Orin; gaze on the gantry, then the floor.
4. Presentation rehearsals on the robot → the showcase.

## Companion track (after the showcase, ongoing)
Several people at once (3D tracks, event-driven Light-ASD), memory follow-ups, proactive greetings (easy to dismiss), offline fallbacks (local TTS, persona and memory on the robot), opt-in face enrollment only after a written consent flow (BIPA), visual mapping + open-vocabulary objects, walking up to people (stop ~1–1.2 m away, turn gaze → head → body), and an engagement test over 3–4 weeks. Existing plans fold in: `plans/listening_plan.md` (L1–L4; L4 = gaze to the speaker), the motion vocabulary.

## Suggested order over break
1. Track C1–C3 (a few days, quick win).
2. Track P1–P5 (the core).
3. Track V1–V6 (the exciting part).
4. Track W2 → W3 in the background on the club PC from the start, since it takes longest; check in between other work.
5. Track P6, the deck, whenever it suits you.

You'll adjust the timing as you go; the order matters more than the dates.

