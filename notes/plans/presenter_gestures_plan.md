# Track G: presenter gestures, learned from people presenting

**Status (2026-12-24):** G1 done (12 speakers picked). G2 pipeline built, pilot `presenter-v1` done, `presenter-v2` paused with 6 of 12 speakers through GVHMR (no club PC access); K1 clips built for 4 (1,854 of 1,950 pass, 238 min). G2b started (board label), G3–G6 not started.
To-do list: `log.md` "Next" → "Track G now". Handoff at the end of this file.

Part of step 9: goal, exit criteria (E6, E9), decisions (D10, D11) and risks are in `plans/presentation_plan.md`; this was its "Track G"
section until 2026-12-22, and code comments that say "presentation_plan.md G2" mean the G2 below. Tools: `guides/code_map.md` "Presenter video".
**[me]** = Claude builds it, **[you]** = needs Boston.

## G1. Collect presenter video from openly licensed sources (week 1–2) [me], picks [you]
- **Sources, in order:**
  1. **MIT OpenCourseWare** (CC BY-NC-SA 4.0): pick courses where lecturers use **slides** and walk the front of the room
     (seminar-style and intro courses; avoid all-chalkboard ones: writing on a board with your back to the room is a
     different behavior). Download from OCW's own download links / the Internet Archive, not by scraping YouTube.
  2. Other university open-course collections under a Creative Commons license that allows derivatives (e.g. Yale Open
     Courses), each license checked and written down.
  3. Creative Commons talk videos on Wikimedia Commons / the Internet Archive (conference and meetup talks), CC BY or
     CC BY-SA.
  - **Not:** TED / TEDx (terms forbid datasets and training), regular YouTube channels (standard license; YouTube's terms
    forbid downloading), anything marked "all rights reserved".
  - `tools/presenter_sources.toml`: one row per video with URL, license, course, speaker id, and the reason it was
    picked. The license list goes in the README credits.
- **Shortlist (done 2026-12-11):** 66 courses checked from sampled frames → 12 strong, 19 maybe in
  `tools/presenter_sources.toml`; picking page `logs/gesture/presenter/shortlist/index.html`. Second opinion from
  Gemini watching 6 × 3-min clips per course: `tools/presenter_gemini_review.py` (`clips` → `review` → `rank`, prompt
  `tools/prompts/presenter_review.md`, output `logs/gesture/presenter/gemini/ranking.md`). The Internet Archive copies
  are **360p only** (Stanford 480p), so medium framings beat tiny full-body wide shots.
- **Picks for `presenter-v2` (2026-12-20; Boston: start with 10–12 speakers, check the videos later):** how many speakers
  is enough depends on the use. The tracker needs range of motion more than people (BEAT2 already has 30), the test
  needs 2–3 unseen speakers, G3 stats ~8–10, a learned generator / paper 15–30. So **12 speakers: 9 train × 6 lectures
  + 3 held out**, **capped at 75 min of kept shots per speaker** (spec `max_kept_min`; shots with GVHMR results
  first, then one per lecture in turn; ~halves the GPU time), ≥ 15 speakers later only for the paper angle.
  Train: Zelenski (CS106B, pilot + 4), Gensler (15.S12), Guttag (6.0002), Bell (6.0001 lectures 1–5, 8), Grossman
  (3.091), Gruber (14.01), Smith (Yale PLSC 114), Lo (15.401), Dryja (MAS.S62). Held out: **all of 15.S50** (poker;
  three different speakers, lectures 2, 4–5, 7), so no held-out footage can leak. Who teaches which lecture was checked
  from frames (6.0001: Guttag teaches 6, 10–12; MAS.S62: Narula / guests 1, 4, 7, 8, 24). Left out for now: STS.050 /
  15.031J (several unnamed speakers), 15.S21 (tight close-ups), 24.900 (too small; track S only), 6.849 (pointing
  only). Contact sheets `logs/gesture/presenter/sheets/<course>.png` (15 frames / course). Spec
  `tools/datasets/presenter_v2.toml`; download `tools/presenter_fetch.py`, shot filter `tools/presenter_shots_all.py`,
  GVHMR per speaker `tools/presenter_hmr_queue.py`, all three started by `logs/gesture/presenter/v2/run.sh`.
- **Filter** (`tools/presenter_shots.py`, automatic): scene cuts (PySceneDetect) → person detection + 2D pose
  (YOLO-pose, which step 10 needs anyway) → keep shots that are **≥ 5 s long, show one main person ≥ ~40% of the
  frame height, with no zoom or cut**. Slow panning is fine (GVHMR estimates the camera's rotation); zooms are not.
  Shots are **labeled, not dropped**, for framing (full body / knees up / upper body) and posture (G2b): upper-body shots
  still feed the gesture library, only full-body shots feed the walking and stance numbers. Output: a shot list + a
  contact sheet per video for a quick look.
- **How much:** expect only ~5–15% of lecture footage to pass. Goal: **≥ 5 h of usable presenter motion from ≥ 15
  speakers**. For scale, library v0 is 7.8 h from 3 speakers. That means looking through roughly 50–100 h of
  candidate video, which the filter does on the club PC; downloads are the slow part.
- [you] Pick from a shortlist of ~40 courses/talks I prepare (2-minute look each): "does this person present the way I
  want Talos to?" Speaker style is a choice, like the BEAT2 persona.
- Privacy: these are public lecture recordings under open licenses; we extract body motion only, no faces, and never
  republish video. The raw videos stay on the club PC / laptop like the other datasets (`data/` is never committed).

## G2. Video → K1 motion (1–2 sessions) [me]
**Pipeline (planned 2026-12-11):** one batch tool `tools/presenter_batch.py` + spec `tools/datasets/presenter_v0.toml`,
built like `beat2_batch.py` (cached stages, `--stages`, `--workers`, `build.json` stamp); data in
`~/robotics/data/presenter/` on the club PC (the laptop GPU is down, and GVHMR + Whisper need one).

| Stage | What |
|---|---|
| fetch | whole lectures (archive.org / SEE), checksums, license per file |
| shots | PySceneDetect + YOLO11-pose / ByteTrack at 10 fps: shots ≥ 5 s, one main person ≥ ~35% of frame height, no cut or zoom; framing label from 2D keypoint visibility; contact sheets |
| hmr | GVHMR per shot (`tools/gvhmr_run.py`; static-camera mode for static shots) |
| convert | GVHMR → AMASS-style npz (`tools/gvhmr_to_smplx.py`): betas padded to 16, neutral, Y-up → Z-up, **resampled to exactly 30 fps** (GMR's `int(src/30)` frame skip mislabels 29.97 / 25 fps) |
| segment | tiers from the ankle signals as in `beat2_segments`: A still, B foot shifts, new **W** walks / turns (full-framing shots only, for track S); `segments.json` in the BEAT2 schema |
| retarget | `gmr_retarget.py` + `smplx_to_k1_torso.json`, unchanged |
| clean | **built 2026-12-19 (`tools/presenter_clean.py`, spec `[clean]`, between retarget and ground):** tiers A / B get one fixed standing stance under GVHMR's trunk (heading, lean, sway kept; not `foot_lock`, which removes real turns); a turn past ±25° of hip twist becomes a **pivot** (two quick steps, turning-side foot first); hip roll kept off its 0.38 rad limit; her **hand contacts** (hands together, hand on a thigh / the torso) from the skinned SMPL-X mesh → K1 end ball onto the matching surface by arm IK (1.2 cm gap for self-collision). Left: 6 Hz low-pass on head + arms; W keeps GVHMR's legs |
| qc | `clip_qc` with video limits in the spec's `[qc]`, calibrated on the pilot |
| audio + words | 16 kHz wav per take; faster-whisper large-v3 word timestamps → TextGrid files, so `textgrid.py` / `labels.py` work unchanged |
| labels | pose-based posture / hand resting / facing away / framing per clip (G2b); Gemini for props later |
| combine | `presenter-v0-train` / `-heldout` (2–3 speakers held out, speaker-based leakage check), W&B artifacts |

Naming fits the code that parses BEAT2 names: speakers `101_zelenski` (numeric prefix ≥ 101), one take per kept shot
`101_zelenski_L07_s012`, clips `zelenski_L07_s012_t34-44[_shift|_walk]`. Library side: `library.py` gets configurable
source paths and an optional jaw check (`--no-jaw-gate`: the video's audio is in sync and GVHMR has no jaw);
`labels.py` takes its TextGrid folder from the cfg; `GenCfg.mode` filters units in `generate.candidates` and
`MotionStream._allowed` from a `<library>_modes.npz` sidecar.
Order: club PC setup (GVHMR on the Blackwell RTX 5070 Ti needs torch ≥ 2.7 / cu128, not its pinned cu121) → tools →
**pilot: 2 lectures of one course, picked after the Gemini ranking** (current bet CS106B) → calibrate QC → scale to
the picks → artifacts + library.

- **GVHMR** on the club PC (its own venv, like GMR; non-commercial research license) on each kept shot → SMPL-X motion in world coordinates → GMR with
  `smplx_to_k1_torso.json` → `ground_clip` → Gate 1 QC. Same pipeline as BEAT2 after the SMPL-X step.
- Monocular motion is noisier than mocap: foot sliding, depth errors in the arms, jitter. Add a cleanup step (foot
  contact detection + lock, the 6 Hz low-pass from E2 round 2) and check a sample in `visualize-motions` next to the
  video (side-by-side render, [you] watch 10 clips). Optional pipeline check: one fixed-camera recording of your own
  talk, where you can tell at once whether the extracted motion matches what you did.
- Audio → 16 kHz + Whisper word times (the same features `gesture` uses for BEAT2), so the clips drop into the library
  tools unchanged.
- **Tracker check:** `eval-tracking` on the standing parts with `y1r48dhc`. If the clips fail where BEAT2 passes, the
  cleanup isn't good enough yet.

**Pilot result (2026-12-19, CS106B lectures 25 + 26; details in `log.md`):** shot filter kept 36 of 100 min (124
shots), GVHMR 124/124 at 4.4 s GPU per video second, 236 clips → 196 pass Gate 1 (83%, 21.5 min), `y1r48dhc`
192/196 (hands 6.0 cm vs 3.8 on BEAT2: presenter motion has a wider range). Tools: `presenter_shots.py`,
`presenter_batch.py` + `datasets/presenter_v0.toml`, `gvhmr_run.py`, `presenter_words.py`, `presenter_sidebyside.py`.
Boston's watch review → next: leg cleanup on tiers A / B (near falls come from GVHMR's legs in the reference), a
hand-contact pass after GMR (hands together / on the thigh), reach scaling, labels for self-adaptors.
**Clean stage (2026-12-19, `presenter-v1`):** fixed stance + pivots and hand contacts → 212/236 pass Gate 1 (ground-IK
flags 18 → 4), feet stop sliding (median travel 9–18 → 0 cm), sim2sim heading error on the 10 review clips 5–28° → 2–10°.
#9's short reach turned out to be the tracker's (the reference reaches fully), so reach scaling is dropped; training on
presenter clips is the fix.

**Review of `presenter-v2` so far (2026-12-24, Boston; Zelenski, Gensler, Guttag, Gruber, 1,950 clips):** 12 videos in `build_v2/sidebyside/`
(`presenter_sidebyside.py --set review --policy logs/sim2sim/rx07jnc3/policy.onnx`), no falls, gestures right in 11. First build: 1,748 clips pass Gate 1
(90%); **after the fixes 1,854 (95%, 238 min; 221 min facing the audience)**. Old clips: `build_v2/before_fix_1224/`.
- **Fixed: arm teleports and arms stuck behind the back** (one cause: GMR's IK keeps a wrong start pose): `gmr_retarget.py --search`, spec `ik_search`
- **Fixed: fast arm swaps** near the pose where shoulder pitch and elbow yaw turn the same axis: `presenter_clean.fix_swaps`; limit now 0.4 rad per frame
- **Fixed: looks down** (12-16° per speaker): spec `[clean] head_level`, values kept in `build_v2/head_offsets.json`
- **Fixed: real turns rejected:** Gate 1 allows 1.25x the person's own turn, up to 10° per frame
- **Labelled: board writing** (117 clips, mostly Gruber): `build_v2/labels.json`, `tools/presenter_labels.py`. Library: `audience` clips only; tracker: all
- **Open: laptop use** (`guttag_L02_s035`; rejected here by the lean only) needs a label (Gemini)
- **Open: hands behind the back** (`guttag_L02_s028`) come out at the sides, GVHMR can't see them: needs 2D wrist visibility (`vitpose.pt` isn't on the laptop)
- **By design: steps are lost** (`gruber_L21_s014`, `guttag_L02_s035`): tiers A / B stand on a fixed stance; steps come from track S

## G2b. Labels: keep everything, mark what each stretch is (1 session) [me], spot-check [you]
Nothing is thrown away for being "not the default presenter": a speaker holding a clicker, resting a hand on the desk
or sitting on it is still real presenting, and may be a mode we want. Every G2 segment gets labels, and the modes
below pick from them at run time.
- **Labels per segment** (a sidecar file next to the library, like `library_v1`'s `_labels`):
  `posture` (standing / walking / leaning on something / sitting on a desk / seated), `hands` (both free / right busy /
  left busy / both busy) with `busy_with` (clicker, mic, chalk, papers, pointer, pocket), `support` (none / hand on desk
  or lectern, which hand), `activity` (talking to the audience / turned to the screen or pointing / writing on a board /
  listening to a question), `framing` (full / knees up / upper body: says which joints can be trusted), plus speaker
  and course.
- **Where labels come from:** the pose for what geometry shows (sitting from hip and knee angles and pelvis height,
  walking from root speed, a hand resting from a wrist held still at one height while the other arm moves, framing
  from which 2D joints were visible); **Gemini** for what pose can't see (the object in the hand, what the hand rests
  on, slides vs board, a pause for a question), run on the kept shots only, at low frame rate without audio, so it
  stays cheap. Its timestamped segments from the G1 review are the first test set. **[you]** label 30 random
  segments by eye; ≥ 85% agreement per label → trust it, otherwise fix that detector.
- **Modes** (a `[present] mode` setting, later switchable per slide from the script):

  | Mode | Units used | Needs on the K1 | When |
  |---|---|---|---|
  | `free` (default) | standing, both hands free; plus upper-body motion from seated stretches that passes a trunk check (below) | nothing new | now |
  | `clicker` | adds one-hand-busy units: the busy arm stays near a holding pose, the free arm does the gesturing | nothing (no hand: the arm just holds the pose); a clicker-like prop on the forearm is optional, for looks | now |
  | `desk` | adds hand-on-desk / leaning units when the robot stands at a surface | a surface at K1 scale, and a tracker trained with that surface in the sim | later, if wanted |
  | `seated` | sitting units, legs on a seated reference | a sit-down / stand-up skill and a seated tracker | later, its own project |

- **What the physics allows (why desk and seated are "later"):**
  - *Scale:* a person rests a hand on a desk at hip height (~75 cm); retargeted to the 0.95 m K1, the hand lands
    where a **~40 cm** table would be. A normal desk is at the K1's chest. So desk mode needs a K1-height table, or
    re-aiming the hand to the real desk height (an IK target), decided when it's wanted.
  - *Contact:* today's tracker has no desk in the sim. A hand resting lightly in the right place works; actually
    leaning on it pushes back with a force the tracker never trained for. Leaning means a tracker variant with a
    table in the scene (random height and position), about the size of S3.
  - *Sitting:* the K1 can't climb onto a desk or sit cross-legged (leg range). Sitting on a K1-height stool needs a
    whole-body sit / stand skill plus a seated tracker: a project the size of track S, for the companion more than
    the talk.
  - *Seated stretches still help now:* the generator puts the legs on the standing reference anyway, so the arms and
    head from a seated speaker can drive a standing K1. Keep those units in `free` unless the trunk leans more than
    ~10° away from standing (sitting people hunch over their knees), which would look wrong on a standing robot.
- **Separate or together?** Both, depending on the part:
  - *Retrieval library (G4):* one library, labels as filters and weights. "Separate" is just a filter, with no
    retraining, so a new mode is a config change.
  - *Numbers (G3):* computed per label: walking and stance only from full-framing shots, gesture rates split by
    free / clicker.
  - *Tracker:* trained on everything the standing robot does (the clicker arm pose needs nothing new). Desk and
    seated are separate tracker tasks, with the props in the sim, only when those modes are wanted.
  - *A learned generator later (the paper angle):* train on all of it with the labels as inputs, like a style token,
    so it learns rhythm from all the data and the label switches the mode. Separate models per mode would each have
    too little data.

## G3. What presenters do differently (1 session) [me]
Measured on the G2 presenter motion vs BEAT2 (`gesture/analysis.py` already computes most of it): arm amplitude and speed, gesture rate,
hold durations, two-handed vs one-handed, how often and where (sentence start / key word / slide change) they point,
turn and walk, how far and how fast, how long they face the screen, head-yaw spread over the audience. Output:
`logs/gesture/presenter/stats.md`, and the numbers go into the blocking rules (D11), the style preset (C2.1) and the
gaze dwell times (C2.3).

## G4. Presenter library (1 session) [me]
Cut G2's motion into units (`cut_units`) → `library_presenter.npz` (upper body; legs stay on the standing reference
except during moves), each unit carrying its G2b labels; the active mode filters and weights them. Two ways to use it, compared in G6: **presenter only**, or **presenter + BEAT2 v0** with presenter
units preferred. Check the retrieval still matches rhythm on held-out presenter audio (E1-style eval).

## G5. Presenter gesture vocabulary (1 session) [me], veto pass [you]
Mine the recordings for the gestures that make a talk: **point at the slide** (near arm; re-aimed per stage), **open
toward the audience** ("so what does this mean?"), **enumerate** ("first… second…"), **contrast** (one side, then the
other), **sweep** (the whole picture). They become named-gesture variants in `named_gestures.json` with tags
(`{point:screen}`, `{enum:1}`…`{enum:3}`, `{contrast:a}` / `{contrast:b}`, `{sweep}`), found like V9 (word cues from
Whisper + motion shape) and vetted by you watching candidates. Read SIG-Chat first: its intent labels and its
"angle to target" metric are the right test for screen pointing.

## G6. Does it look like a presenter? (1 session) [you] rating
6 slide clips of the real script, rendered with `live_video` + slides side by side: BEAT2 v0, presenter library,
presenter library + blocking + G5 gestures. 3 raters, blind, random order: "looks like someone giving a talk", "natural",
"nervous". E9 passes when the full version wins on the first without losing on the other two.

Later, the paper angle: a generator *trained* on presenter + BEAT2 data that takes the stage context (screen direction,
slide changes, blocking) as input, like SIG-Chat's targets. Retrieval first; it needs the same data anyway.

## Handoff
Updated: 2026-12-24 (afternoon).
- **Stopped, waiting for access:** the club PC hung ~05:55 on 12-24 (ping yes, logins hang); at 12:12 it answered "Your account has expired; please contact
  your system administrator". Boston asks its admin about the account and whether the job may go on (someone also killed it with `sudo pkill` on 12-22 16:12).
  The hang may be ours: GVHMR holds a whole shot in RAM (from memory of its code, not checked there) and Smith's lists had shots of 20 and 35 min
- **Laptop queue stopped** (12-24, it retried the login every 5 min). **Don't start `run.sh` / `presenter_hmr_queue.py` before the access is back**
- **Done 12-24:** `max_shot_s = 120` in the spec: longer shots become pieces `s003p00`, ... (`tools/presenter_split.py`; whole ones with a result stay whole).
  Cut + word timings redone for the last six speakers: 742 takes, 322 min (63 pieces from 16 shots). `107_smith_L05_s003.mp4` had been cut short (12 of
  35 min; the only one of 2,196), cuts are now written under a temporary name first
- **First thing when the access is back:** check `pgrep -af gvhmr` there and **stop our old `gvhmr_queue.sh` runs if they are still going: their job lists
  have the unsplit shots**. Also delete the videos of the 16 unsplit shots in `~/bmcox2/presenter_hmr/videos/` (disk 99% full). Then on the laptop
  `uv run python tools/presenter_hmr_queue.py --spec tools/datasets/presenter_v2.toml --batch 2 --max-tries 300 --retry-min 5`: copies back what had
  finished (a long shot finished whole is used whole; it stops once and retries by itself), sends the rest. Left: ≤ 322 min of video, ~19 h at Gruber's speed
  (3.5 s per video second), ~33 h at the earlier average (6.1)
- Faster GVHMR, not built: half precision, no flipped second keypoint pass, reuse our person boxes; guess 1.5-2x, compare on finished shots first
- **After a laptop reboot (only with club PC access):** `bash logs/gesture/presenter/v2/run.sh` (skips finished work). It doesn't start `presenter_words.py`: that is `words.sh` in the same folder
- **K1 clips for Zelenski, Gensler, Guttag, Gruber are built** (12-24, `logs/gesture/presenter/v2/build4.sh`, up to qc) and reused by the full run. Bell (9 shots
  out of GPU memory) and Grossman (1 failed) wait for the club PC. Possible now: [you] watch the new videos, first G3 stats, more labels
- **Next:** when GVHMR has finished and the results are back,
  `uv run python tools/presenter_batch.py --spec tools/datasets/presenter_v2.toml` over all speakers
