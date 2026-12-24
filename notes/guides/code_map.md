# Code map and tool details

Every module and tool, **one per line, so `grep <name>` here gives you its line**. `CLAUDE.md` keeps the short version.
Keep it current when modules or tools change: one bullet per file, state (what is in use, what is running) in `CLAUDE.md`, not here.

Sections: Tracking task · Scripts · Deploy · Gesture generator · Motion vocabulary · Presenter body · Speech loop · Character ·
Presentation mode · ∇Mimic · BEAT2 data pipeline · Presenter video · Eval / live / robot tools · Tests · Data outside the repo · Tasks and commands

## Tracking task: `src/booster_mjlab/tasks/tracking/`
- `tracking_env_cfg.py`: K1 changes on mjlab's base cfg. Rewards / obs / terminations live in `mjlab.tasks.tracking.tracking_env_cfg` in `.venv`
- `multi_motion_command.py`: `MultiMotionCommand`, many clips per policy + sampling safety harness (per-clip cap, quarantine, `flagged_clips.json`)
- `runner.py`: `K1MotionTrackingRunner`, skips mjlab's motion-bundled ONNX export above 1 GiB
- `config/k1/`: `env_cfgs.py`, `rl_cfg.py`; tasks `...-K1`, `...-K1-No-State-Estimation`, `...-No-State-Estimation-History10`

## Scripts: `src/booster_mjlab/scripts/` (entry points in `pyproject.toml`)
- `train`, `play`, `upload-motion`, `combine-motions`, `visualize-motions`, `export-tracking-policy`
- `eval-tracking`: N rollouts per clip, pass / fail + errors; `--nabla-policy` for ∇Mimic checkpoints; guide `eval-guide.md`
- `sim2sim`: plain MuJoCo, robot-style loop; `--obs-delay-steps`, `--push`, `--video` + `--video-azimuth`, `--kinematic` reference playback, drift report

## Deploy: `src/booster_mjlab/deploy/` (numpy + onnxruntime, robot-agnostic; checked against mjlab by `tests/test_deploy.py`)
- `policy.py`: `TrackingPolicy` (`policy.onnx` + metadata, 1 thread)
- `observation.py`: `build_observation`, `ObservationHistory`
- `reference.py`: `Reference` (lead-in / end hold / heading)
- `shared_reference.py`: the live 50 Hz reference between two processes (`/dev/shm/k1_gesture_reference`); `booster_deploy` has a copy
- `nabla_observation.py`: robot-side observation for ∇PO policies

## Gesture generator: `src/booster_mjlab/gesture/` (`uv run gesture <cmd>`, `cli.py`)
- `audio.py`: 50 fps speech features
- `motion.py`: trunk-frame hand features, `cut_units`
- `sync.py`: does a take's audio line up with its motion
- `library.py`: builds the gesture library
- `analysis.py`: does speech audio predict hand motion
- `generate.py`: reply → K1 reference (retrieval, Viterbi, stitch, foot lock, QC); `TRACKER_RUN` = the default tracker
- `stream.py`: `MotionStream`, the same incrementally
- `serve.py`: per-reply service
- `live.py`: real-time tracker in MuJoCo + HTTP `/begin` `/piece` `/end` `/style`
- `live_video.py`: film a `gesture live` run afterwards
- `context.py`: context gestures (tags, rate rules, moods, head / arm-size modulation)
- `named.py` + `named_gestures.json`: named gestures (`mine` / `named-pick`)
- `context_check.py`: did the context tags land
- Outputs: `logs/gesture/{replies,conversations,live,named,vocab}/`

## Motion vocabulary: also in `gesture/` (`uv run vocab`, `vocab_cli.py`; plan `plans/motion_tokens_plan.md`)
- `descriptors.py`: unit shape vectors + readable descriptors
- `units_file.py`: units file, mmap clip pack, identity check
- `stream_replay.py`: a session through `MotionStream` on a virtual clock
- `evaluate.py`: E1, gesture selectors on held-out speakers (`uv run vocab eval [--set heldout-val]`)
- `textgrid.py`, `labels.py`: word timings; words / emotion / sem per unit
- `wordvec.py`, `probe.py` (+ `probe_regress.py`, `word_check.py`): GloVe lookup, words probe
- `quality.py`: V4 gate, foot-lock sweep
- `clusters.py`: motion words, review grids
- `rating.py` / `rating_metrics.py`: E2 videos per round; trunk sway, jitter, contrast vs ratings
- `persona.py`: speakers like an anchor
- `named_pool.py`: V9 candidates from v1
- **Data:** `library_v1.npz` (19 speakers, 58,158 units, 22.3 h) + sidecars `_descriptors` / `_labels` / `_quality` (keeps 83.8%, also drops trunk jumps) / `_clusters_k512` (candidate). Not used by the robot
- **E2 round 1 (2026-11-16):** v0 rated best on speech fit, v1 calm presets lose → v0 stays. Page https://claude.ai/artifact/GgPfzfdpGHcmvKhMkejdvT, `tools/rating_summary.py`. Stage 2 (learned selector) closed 2026-11-15
- **E2 round 2 ready to rate** (2026-11-17): https://claude.ai/artifact/B5qhZUheSjttyP25XRgYxi, `logs/gesture/rating/e2r2/` (v0 · v0 + smoother joins · + low-pass · v1 persona Solomon / Miranda / Hailing · real)

## Presenter body (C2 in `plans/presentation_plan.md`)
- `src/booster_mjlab/gesture/stage.py`: stage model, gaze sweep, pointing pose, styles; `POST /style`
- `tools/presenter_body_check.py`: falls, aim
- `tools/presenter_rating_clips.py`: E6 clips

## Speech loop: `speech/` (**own uv project**; `speech/README.md`)
Run `cd speech && uv run python -m speech.loop --hands-free`. Settings `speech/config.toml` (robot: `config.robot.toml`), keys `speech/.env`, per-turn files `speech/runs/` (the last two gitignored). Offline: `uv run --offline`. Modules in `speech/src/speech/`:
- `gesture.py`: client for `gesture live`; `[gesture]` in config
- `context.py`: context tags, stripped before TTS, sent timed with each piece
- `cancel.py`: barge-in token
- `duplex.py`: always-on mic loop
- `bargein.py`: detector, word check, recordings
- `echo.py`: WebRTC canceller via `livekit`, echo simulator
- `mic.py` / `booster_audio.py` / `streaming.SdkOutput`: sound card or Booster SDK mic + speaker
- `bench/context_session.py`: scripted session for sim replays; `bench/context_bench.py`: tagging quality
- `bench/bargein_bench.py`: replay, `--words`, `--sim-*`; `bench/bargein_sweep.py`: settings grid
- `bench/echo_probe.py`: robot acoustics; B4 needs you ≥ +5 dB over the robot's voice at the mic
- **Barge-in state** (`[bargein]` in `config.toml`): on for the laptop (always-on mic, echo canceller in-process, word check, no volume dip), robot half-duplex until B4 (a settings-only recipe on the K1). Plan `plans/barge_in_plan.md`, test script `guides/barge_in_test_script.md`

## Character: `speech/character/` (C1 / P5 in `plans/presentation_plan.md`)
- `talos.md`: the card, `+++` voice / body settings + prompt
- `talos_facts.md`: self-knowledge; `talos_facts_deep.md`: more of it, loaded only for Q&A
- `modes/<mode>.md`: rules + `turn_reminder` (`conversation`, `presenter`, `qa`)
- `speech/src/speech/character.py`: assembles them into `[llm] system_prompt` (`uv run python -m speech.character` prints it); prompt caching `[llm.anthropic] cache`
- `speech/bench/persona_probe.py`: persona probe (`persona_probes.toml`, `persona_filler.json`; `--no-judge`, `--baseline`, `--set`; Q&A: `--mode qa --deck deck/test`; runs in `bench/persona_runs/`)

## Presentation mode: `speech/src/speech/present/` (P1–P4 in `plans/presentation_plan.md`)
All run from `speech/` as `uv run python -m speech.present.<module>`. `python-pptx` is in the `present-build` group (not on the robot).
- `deck.py` (P1): `deck build deck/<name>`, `talk.pptx` + `talk.pdf` → `deck.json` + `slides/NN.png` + `media/`; read it with `load_deck()`
- `viewer.py` + `static/` (P2): `viewer deck/<name> [--lan]` → slides `:8770/`, operator page `:8770/console`; `SlideServer` for the talk controller, `TalkLog` = `talk.jsonl`
- `write.py` (P3a): `write deck/<name> [--slide N --hint "..."]`, Opus → `script.md`, rules in `character/modes/presenter.md`
- `rehearse.py` (P3a): `rehearse deck/<name> [--engine kokoro] [--listen N]` → `rehearsal.md` / `.json`, `tts_cache/`
- `script.py`: `script.md` format, checks
- `voice.py`: `CachedTTS`
- `run.py` + `talk.py` (P3b): `run deck/<name>` (use `uv run --offline`); `Talk` = the state machine, `Router` = slide tags → viewer, rest → body, `ScriptedModel` = the script in the LLM's place
- `qa.py` (P4): questions with barge-in, listen + `Pipeline.run_turn` with the talk in the prompt; prompt `character/modes/qa.md` + `talos_facts_deep.md`, limits `[present.qa]`
- `claude.py`: one Opus JSON question
- `testdeck.py`: 5-slide test deck → `speech/deck/test/`

## ∇Mimic (`plans/nablamimic_plan.md`; how to run: `nabla/README.md`)
- `nabla/`: **own project** (Python 3.12, `nablapo[jax]==0.1.0`), ∇PO task family `k1track` via entry point (no ∇PO fork), configs `k1_native` / `k1_obs122` (all of `y1r48dhc`'s randomization on by default), CPU tests
- `tools/nabla/export_k1.py`: the deployable task's K1 → MJCF with explicit contact pairs + JSON; `--check` vs mjlab → `~/robotics/data/nabla/k1/`
- `tools/nabla/export_motions.py`: combined npz → qpos / qvel references → `~/robotics/data/nabla/motions/`
- `tools/nabla/to_onnx.py`: → `policy.onnx` for `TrackingPolicy`
- `src/booster_mjlab/nabla/`: ∇PO actor in torch; `eval-tracking --nabla-policy <run>/ckpt/actor_N.npz` rebuilds its observation from mjlab state
- Laptop ∇PO source + CPU venv: `~/projects/nabla/` (`.venv-cpu`)

## BEAT2 data pipeline: `tools/`
- `beat2_batch.py`: the whole pipeline, spec → segments → GMR → `ground_clip` → Gate 1 QC → combined files → leakage check → upload; cached, `--workers`. Spec `tools/datasets/beat2_full.toml` (held-out speakers, `[qc] exclude_clips`)
- `beat2_segments.py`: Tier A still / Tier B `_shift` clips
- `beat2_to_gmr.py`: BEAT2 SMPL-X → the npz GMR reads
- `gmr_retarget.py`: **run with `~/projects/GMR/.venv/bin/python`**
- `ground_clip.py`: ground + flatten feet; run on every GMR clip
- `clip_qc.py`: Gate 1, `LIMITS`
- `upload_combined.py`: upload an already-combined npz
- `beat2_fetch.py`: BEAT2 audio + TextGrids for train-a / val / held-out, checksummed
- `beat2_jaw_gate.py`: jaw sync per take, cached
- Own motions: `docs/motion_preparation.md`, GMR `.pkl` / BeyondMimic `.csv` → upload

## Presenter video (track G, `plans/presenter_gestures_plan.md`): `tools/`
- `presenter_batch.py`: the pipeline, cut → hmr on the club PC → takes → segment → convert → retarget → **clean** → ground → qc → combine. `--spec`, `--redo-from <stage>`, `--speakers`, spec `max_kept_min` → `select_shots`, `max_shot_s` → `presenter_split.py` (long shots → pieces `s003p00`, for GVHMR's RAM; also used by `presenter_words.py`); **never `--force` on a build that symlinks another**
- `presenter_fetch.py`: downloads a spec's lectures, renamed `<course>-lectureNN.mp4`, `SHA256SUMS` + `SOURCES.tsv`
- `presenter_shots.py`: shot filter (venv `~/robotics/envs/presenter-shots`); `presenter_shots_all.py`: over a spec, waits for downloads
- `presenter_hmr_queue.py`: GVHMR two speakers per run as shot lists finish, `--batch`
- `gvhmr_run.py` + `gvhmr_queue.sh`: run on the club PC (`~/bmcox2/GVHMR`, `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`); room check before each speaker
- `presenter_clean.py`: clean stage, fast arm swaps smoothed, head level (`head_offset`), fixed stance + pivots, hand contacts from the skinned SMPL-X mesh → arm IK; `CleanCfg`
- `presenter_words.py`: Whisper on the kept shots ± 10 s, beam 1 → TextGrid (speech venv); `--speakers`, `--lectures L25`
- `presenter_labels.py`: board / turns / audience per clip → `<out_dir>/labels.json` (run by the qc stage)
- `gmr_retarget.py --search` (spec `ik_search = true`): retries clips with stuck or jumping arms, `ik_paths.py` picks the path
- `presenter_sidebyside.py`: lecture | reference | tracker videos; `--policy <onnx>` when W&B is down
- `presenter_gemini_review.py`: Gemini ranking of `tools/presenter_sources.toml` (free tier 20/day; 15/31, loop stopped)
- `laptop_build_governor.sh`: power profile by temperature, can use Performance too (`LEVELS`, `TOP_*` limits; presets in `run.sh` below)
- **v2** (12 speakers): `bash logs/gesture/presenter/v2/run.sh` → `~/robotics/data/presenter/build_v2/`, spec `tools/datasets/presenter_v2.toml`
- **v1** (pilot): spec `tools/datasets/presenter_v1.toml` → `~/robotics/data/presenter/build_v1/` (`combined/presenter-v1-train.npz`, 212 clips, not uploaded; reuses `build_v0`'s cut / hmr / takes / smplx by symlink)
- Contact sheets `logs/gesture/presenter/sheets/`, picking page `logs/gesture/presenter/shortlist/index.html`

## Eval / live / robot tools: `tools/`
- `eval_summary.py`: eval JSONs → per tier / speaker table
- `gesture_sync_check.py`: audio-motion sync of BEAT2 clips on the K1
- `live_test.sh`: gesture service + speech loop + film, script in `notes/guides/live_test_script.md`
- `planner_bench.py`: gesture planner startup / RAM / per-piece and first-frame times on a recorded session (V7)
- `export_deploy_clip.py`: clip + `--audio` for `booster_deploy`
- `make_deploy_golden.py`: golden file keeping `booster_deploy`'s torch port equal to `deploy/`; rerun when deploy code changes
- `robot_probe.sh`: look first
- `robot_install.sh [--keys]`: → `~/gesture_conv` on the K1
- `robot_conversation.sh`: start the onboard conversation
- `robot_audio.sh`: USB mic / speaker as ALSA plug devices `k1_mic` / `k1_speaker`
- **`~/projects/booster_deploy`** (club repo, local branch `gesture-tracking`, **not pushed**): tasks `k1_gesture_tracking` (clip) and `k1_gesture_live` (live reference), guide `docs/k1_gesture_deploy.md` there
  - `scripts/sync_to_robot.sh [--check]` → `~/booster_deploy_gesture` on the K1; runs write `logs/run_*.npz` (`scripts/check_run.py`)
  - `scripts/fake_robot.py`: rehearses on a simulated K1

## Tests
- Main repo: `uv run --with pytest pytest tests/ -q` (CPU; `test_multi_motion.py` needs `logs/motions/waves_2clip.npz`). Faster: `uv run --with pytest --with pytest-xdist pytest tests -q -n 5` (~200 s)
- Speech: `cd speech && uv run --with pytest pytest tests -q`. Faster: `uv run --offline --with pytest --with pytest-xdist --with pytest-timeout pytest tests -q -n 6 --timeout 40` (~25 s)
- Files are named after what they test: `tests/test_nabla.py`, `test_presenter_{batch,hmr_queue,clean,split,words,fixes}.py`, `test_gesture_stage.py`; `speech/tests/test_{deck,viewer,script,talk,qa}.py`

## Data outside the repo
- `~/robotics/data/`: BEAT2 incl. `wave16k/` audio (mixed int16 / float32) and `textgrid/` word timings for every train-a / val / held-out take; AMASS, HumanML3D; build caches
- GMR `~/projects/GMR`, `booster_assets` at `~/projects/booster_assets`

## Tasks and commands
- `Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation` (deployable), `Mjlab-Tracking-Flat-Booster-K1` (sim-only), `...-No-State-Estimation-History10` (closed experiment), `Mjlab-Velocity-Flat-Amp-DA-Muon-Booster-K1` (velocity baseline `2wagxxko`)
- `uv run upload-motion --input-file <clip.pkl> --entity $E`
- K1 by IP: `booster@10.193.195.162` (IllinoisNet DHCP), cable `192.168.10.102`. Orin NX memory 8 or 16 GB: check `free -h`
