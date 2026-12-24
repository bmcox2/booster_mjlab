# CLAUDE.md

Read at the start of every session. Keep it **current, not historical** and **short** (it's loaded into every session and subagent: put details in `notes/` and link them).
**To pick up a task:** its plan's status + `## Handoff` (end of the file), then only the section you need; big files by `grep` / `awk` (to-do list: `awk '/^## Next/,0' notes/log.md`).
History → `notes/log.md`; to-do → "Next" at the bottom of `notes/log.md`; milestones → `notes/milestones.md`; full code map + tool details → `notes/guides/code_map.md`.

## Who / what
- Owner: Boston Cox (UIUC CS junior), SIGRobotics club, Booster K1 humanoid. New to RL, mjlab, WandB and Linux tooling: explain plainly, tie RL ideas back to DeepMimic, give concise step-by-step answers.
- Project: **co-speech gesture tracking on the Booster K1** → a K1 that holds a spoken conversation and gestures in sync; later an LLM companion that calls skills (walk_to, look_at, point, wave). Working system first; a paper is a bonus.
- Anchor paper: arXiv 2512.17183 (semantic co-speech gestures, Unitree G1); background DeepMimic (1804.02717). Notes: `notes/reference/papers.md`.
- K1: ~0.95 m, 22 DoF; head 2, arms 4 each (shoulder ×3, elbow), legs 6 each. **No wrists, no waist, no hands** (plan without them).

## Current focus (2026-12-24)
**Next big goal: the presenter** (`notes/plans/presenter_plan.md`): Talos gives a talk from a PowerPoint deck about how it was made (slides, gaze, pointing, Q&A, a few steps); long-term a companion. Per track:
- **P presentation + C character:** `notes/plans/presentation_plan.md`. Done: 9.0, C3a, C1, P5, P1–P3b, C2. P4 Q&A built, open: E3 (spoken questions), E4 in-character score
- **G presenter gestures from lecture video:** `notes/plans/presenter_gestures_plan.md`. `presenter-v2` (12 speakers, 9 train + 3 held out, 75 kept min each): GVHMR done for 6, **stopped 12-24: the club PC account expired** (Boston asks the admin; don't start the queue before). K1 clips built for 4 speakers: 1,854 of 1,950 pass, 238 min. Pilot `presenter-v1`: 212 clips
- **W walking:** `notes/plans/nablamimic_plan.md`. W2 done: ∇Mimic is the training engine. Next W3 walk + gesture, merged with track **S** (turns / walks on stage)
- **V vision** (webcam now): not started; research `notes/research/vision_walking_personality_2026-12.md`

**No new mjlab GPU training**; mjlab stays the referee (`eval-tracking --nabla-policy`, `sim2sim`).

**No robot access until spring 2027: laptop + sim only.** At the next robot time follow `notes/plans/robot_session_plan.md` (8 stages, probe → floor; stage 9 = the ∇Mimic tracker `rx07jnc3`), then barge-in B4. On the K1: P1 `deploy.py --task k1_gesture_live` (`booster_deploy`) ← 50 Hz frames over `/dev/shm/k1_gesture_reference` ← P2 `gesture live --robot` ← P3 speech loop; all started by `tools/robot_conversation.sh` (tmux `conv`).

Stack (the LLM never controls joints): mics → STT → LLM (+ tools) → TTS → gesture generator → **50 Hz K1 reference stream** (the stable contract; legs on a fixed standing reference) → **RL tracker**. GMR offline only. Locomotion via Booster's SDK at first. Roadmap steps 1–12: `notes/roadmap.md`.

## What to use now
| Thing | Current | Notes |
|---|---|---|
| **Default tracker** (since 2026-12-22) | ∇Mimic Arm B, W&B **`rx07jnc3`** (same 122 inputs): `gesture live`, `render` and the presenter tools use it (`TRACKER_RUN` in `gesture/generate.py`) | Heldout-val 193/194, hands 1.56 cm; can point. **Not yet run on the real K1** |
| Robot-proven tracker | W&B **`y1r48dhc`** (task `Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation`, 122 inputs) | Held-out-val 193/194, hands 3.82 cm; 4 floor runs on the K1, no falls |
| Sim-only tracker | `1de2pner` `model_5999.pt` (task `Mjlab-Tracking-Flat-Booster-K1`) | 194/194, 3.46 cm; **can't deploy** (observes anchor pos + lin vel) |
| Training default | **∇Mimic** (no new mjlab GPU training; gate passed 2026-12-20: Arm B = our 122 inputs, heldout-val 193/194, hands 1.56 vs `y1r48dhc`'s 3.82 cm, its quality in ~7 min vs 169) | `nabla/` (own project), `notes/plans/nablamimic_plan.md`; Arm B = W&B **`rx07jnc3`** (`policy.onnx` drops into `booster_deploy` as `checkpoints/nabla_obs122.onnx`; fake-robot rehearsals pass; robot: `robot_session_plan.md` stage 9); ONNX exports need fixed shapes (`booster_deploy` runner bug) |
| Training data | `beat2-full-torso-train-ab:v0` (10,776 clips, 28.8 h) | Eval `heldout-val:v0` (194, main), `val:v1`; `test` / `heldout-*` `:v2` scored once at the end. Local `~/robotics/data/beat2_full_torso/combined/` |
| Retarget config | `tools/ik_configs/smplx_to_k1_torso.json` | GMR's stock config leans the K1 back |
| Gesture library | `~/robotics/data/gesture/library_v0.npz` (Wayne, Lawrence, Miranda) | Idle persona `9_miranda`; robot needs `uv run gesture clip-pack` → `clips_v0/` |
| Context gestures | `[context]` in `speech/config.toml`; `src/booster_mjlab/gesture/named_gestures.json` (**provisional**) | `notes/plans/context_gesture_plan.md` |
| Motion vocabulary | `library_v1.npz` + sidecars, `uv run vocab`; **v0 stays** (E2 round 1); round 2 ready to rate | Not used by the robot. Details + rating pages: `notes/guides/code_map.md` |
| Character | `speech/character/` card `talos.md` + facts `talos_facts.md` (approved 2026-12-21; keep current at milestones) + `modes/conversation.md`, via `[character]` in `speech/config.toml` | Persona probe `speech/bench/persona_probe.py` (~$1 judged, ~1 cent `--no-judge`); best `22-17_length_final` (in-char 4.4 / 4.3, 0 contradicted) |
| Speech | Groq Whisper → **Claude Haiku 5.5** (Groq fallback) → **Cartesia `sonic-3.6`** (fallback Kokoro laptop / Orpheus robot) | First audio ~1.2–1.5 s. **No Kokoro onboard**, so the cloud TTS must not run out (**Cartesia free credit used up 2026-12-21**, 20k characters a month; Orpheus free tier 100/day). Robot: `SPEECH_PROFILE=robot` |
| Give a talk | `uv run gesture live` + `cd speech && uv run --offline python -m speech.present.run deck/<name>` (deck → `write` → `rehearse` first; same `--engine`) | `presentation_plan.md` P1–P3b; saved in `speech/runs/<time>/` |
| Barge-in | `[bargein]` in `speech/config.toml`: on for the laptop; robot half-duplex until B4 | `notes/plans/barge_in_plan.md` |
| Presenter video (G) | `tools/presenter_batch.py --spec tools/datasets/presenter_v2.toml` → `~/robotics/data/presenter/build_v2/` (paused, see Current focus; `bash logs/gesture/presenter/v2/run.sh` = fetch → shot filter → GVHMR queue, detached, resumable; rerun after a laptop reboot) | `presenter_hmr_queue.py --batch 2` = two speakers per club PC run, room check before each (`gvhmr_queue.sh`), survives VPN drops; `--speakers`, `--redo-from <stage>`, **never `--force` on a build that symlinks another**. `run.sh` also starts `laptop_build_governor.sh` (Performance ↔ Balanced by temperature); off campus it needs the VPN. Plan: `notes/plans/presenter_gestures_plan.md` |
| Robot deploy | `~/projects/booster_deploy` (local branch `gesture-tracking`, **not pushed**), tasks `k1_gesture_tracking` / `k1_gesture_live` | `tools/robot_probe.sh`, `robot_install.sh`, `robot_audio.sh`; details `notes/guides/code_map.md` |

K1 hardware: Orin NX, Ubuntu 22.04, hostname `robot`. Head camera `BoosterMipi` (passive stereo 544×488, **not a RealSense**). Speaker C-Media USB card 0 (very loud: `amixer -c 0 set PCM 60%` first). Mic iFlytek USB card 1 (drops off USB under motion: `cat /proc/asound/cards`). Booster SDK 1.6.3 has an audio API (`notes/archive/onboard_plan.md`). Ctrl-C in `deploy.py` hands over to Walking.

## Repo
- Standalone repo (since 2026-12-08). `origin` = bmcox2/booster_mjlab (**public**; `README.md` is the showcase page, media `docs/media/`), `upstream` = IntelligentRoboticsLab (fetch only). **Work and commit on `gesture-tracking`** (default); `main` matches upstream. Never open PRs to upstream.
- Never commit `logs/`, `wandb/`, `data/`, `artifacts/`, `secrets/`, checkpoints or datasets. Robot password in gitignored `secrets/k1_access.md`.
- mjlab is pinned in `pyproject.toml`: never edit it; subclass or override in `src/booster_mjlab/`.
- Commands in `.claude/commands/`: `/log-session` (every session, then push), `/handoff` (save state to the plan before `/clear`), `/analyze-run` (WandB charts). Agent `reader` (Haiku, `.claude/agents/reader.md`) reads big files / logs / charts and returns only the answer.
- `notes/README.md` is the notes index (plans, guides, reference, research, reports, archive). `notes/reports/beat2-full-qc.md` is 800 KB: grep it, don't read it.

## Code map (short; full version `notes/guides/code_map.md`: one line per file, grep it)
- `src/booster_mjlab/tasks/tracking/`: K1 tracking task (`tracking_env_cfg.py`; rewards / obs live in mjlab's `tracking_env_cfg` in `.venv`), `multi_motion_command.py` (many clips + safety harness), `runner.py`, `config/k1/`.
- `src/booster_mjlab/deploy/`: numpy + onnxruntime policy, observations, `Reference`; checked by `tests/test_deploy.py`.
- `src/booster_mjlab/gesture/` (`uv run gesture`, `uv run vocab`): generator (retrieval → Viterbi → stitch), streaming, live service, context gestures, motion vocabulary.
- `speech/`: **own uv project** (`cd speech && uv run python -m speech.loop --hands-free`); keys `speech/.env`; tests `cd speech && uv run --with pytest pytest tests -q`.
- `nabla/` + `tools/nabla/`: ∇Mimic port (own project, `nabla/README.md`).
- `src/booster_mjlab/scripts/`: `train`, `play`, `eval-tracking`, `sim2sim`, `export-tracking-policy`, `upload-motion`, `combine-motions`.
- `tools/`: BEAT2 data pipeline (`beat2_batch.py`; `gmr_retarget.py` **runs with `~/projects/GMR/.venv/bin/python`**), presenter video pipeline, eval / live / robot scripts.
- Tests: `uv run --with pytest pytest tests/ -q` (CPU). Data outside the repo: `~/robotics/data/`, GMR `~/projects/GMR`, `~/projects/booster_assets`.

## Commands
```
E=bmcox2-university-of-illinois-urbana-champaign
uv run train <TASK> --registry-name $E/motion_upload/<artifact> --env.scene.num-envs 4096 2>&1 | tee logs/train_<name>.txt
uv run play <TASK> --wandb-run-path $E/mjlab/<run-id>
uv run eval-tracking --wandb-run-path $E/mjlab/<run-id> [--task <TASK>] [--push] [--checkpoint-name model_N.pt]
uv run sim2sim --wandb-run-path $E/mjlab/<run-id> --motion-file <npz> --clip <name>   # from standing, like the robot
uv run combine-motions <artifact> ... --artifact-name <name>
uv run python tools/beat2_batch.py --spec tools/datasets/beat2_full.toml [--stages segment] [--no-upload]
uv run gesture live [--replay-session speech/runs/<session> --replay-audio]
tools/live_test.sh
```

## Environment gotchas
- **WandB entity is the team** `bmcox2-university-of-illinois-urbana-champaign` (`WANDB_ENTITY` in `~/.bashrc`). Runs named `MM-DD what-it-is`, tagged, one-line result note; the `current` alias moves to the dataset version in use.
- **Resume training:** `--agent.resume True --wandb-run-path $E/mjlab/<run> --wandb-checkpoint-name model_N.pt`, or it silently starts from scratch. `--agent.max-iterations` counts *additional* iterations.
- **Club GPU PC** (`ssh booster@10.193.169.55`, campus / VPN, RTX 5070 Ti; shared): `source ~/bmcox2/.wandb_env` in every shell (no `wandb login`). Check `nvidia-smi`, **`free -g`** and others' tmux first; source builds `MAX_JOBS=2` under `nice` (a big build hung it 2026-12-11); long jobs in `tmux`. ∇Mimic: `~/bmcox2/nabla/` (env `NablaMimic/.venv`; `nvcc` at `/usr/local/cuda-12.8/bin`). GVHMR: `~/bmcox2/GVHMR` (`TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1`).
- **The K1:** `ssh k1` (IllinoisNet DHCP, may change) or `ssh k1-cable` (laptop Ethernet static `192.168.10.10/24`). No RTC battery: if offline, `sudo date -s @<laptop epoch>`.
- **Laptop** (XPS 15, RTX 4070 8 GB, Ubuntu 24.04): the dGPU drops out / `nvidia-smi` breaks after kernel updates → `notes/guides/laptop_gpu.md`. Stop if the GPU stays > ~87 °C. Prefer the club GPU.
- **Videos from VS Code's terminal:** `xdg-open` → VLC crashes (snap). Use Files, `ffplay`, or `env -u GTK_PATH -u GTK_EXE_PREFIX -u GIO_MODULE_DIR -u LOCPATH vlc <file>`.
- **Long command output** (training logs, batch runs): write to a file and `tail` / `grep` it, or hand it to the `reader` agent; don't paste it into the chat.
