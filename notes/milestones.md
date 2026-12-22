# Milestones

One line per real milestone, oldest first. Details in `log.md` / `archive/log_YYYY-MM.md`. Moved out of `CLAUDE.md` on 2026-12-19 to keep it short; `/log-session` adds new lines here.

- 2026-10-15/16: single-clip waves tracked (`me9exatd`, `pqh0whw0`: 50/50, hands 1.5–1.7 cm); multi-clip tracking works (`8ku1opzv`).
- 2026-10-18: torso IK config fixes the lean-back; first general BEAT2 tracker `0j0flpxj` (10 s windows).
- 2026-10-19/21: full BEAT2 (A+B tiers) → `1de2pner`; safety harness; dataset rebuilt as `train-ab:v0`.
- 2026-10-28 – 11-05: deployable task, policy-only ONNX, `deploy/` + `sim2sim`, deploy audit → `y1r48dhc`.
- 2026-11-08 – 11-12: speech loop steps 1–4 (streamed, ~1.5 s response); gesture generator steps 1–4, 6, 7 (live streaming in sim, 10-min conversation without falls); cloud TTS.
- 2026-11-12: **first robot session**: 4 floor runs of the gesture tracker, no falls.
- 2026-11-13: plan for the onboard conversation (targeted 2026-11-19; that robot session never happened).
- 2026-11-13: onboard build part 1: LLM → Claude Haiku 5.5 (Groq fallback; bench: first piece 0.85 s vs Groq 0.38), `deploy/shared_reference.py`, `gesture live --robot`, booster_deploy `k1_gesture_live` (fake-robot rehearsal clean), speech without torch (`SPEECH_PROFILE=robot`), `tools/robot_install.sh` / `robot_conversation.sh`.
- 2026-11-14: motion vocabulary started: audio + TextGrids for all 1,128 train-a / val / held-out takes (jaw gate 95% of train-a), units file (identical replay; planner startup 21.8 → 2.2 s with the mmap clip pack), eval harness baselines.
- 2026-11-17: robot session ready: probe, memory-mapped clips, audio plug devices, replay mode, reader blip fix, `notes/plans/robot_session_plan.md`; rehearsals on the simulated robot clean.
- 2026-11-15/16: stage 2 closed (words add little beyond pose); E2 rating page round 1 (3 raters × 12 held-out clips): v0 beats the v1 presets on speech fit, v0 stays, plan revised.
- 2026-11-17: before round 2: v1's side-to-side glitch traced to trunk jumps in Sophie's `_1_` takes (new gate rule), hand jitter is in the recordings (6 Hz low-pass test), persona list, round-2 clips + page, V9 mining.
- 2026-12-08: barge-in B1–B3 on the laptop: talk over the robot to stop it (in-process WebRTC echo canceller, word check; 9/9 interruptions, 0 false stops on the headset test), robot-ready as settings (Booster SDK mic + speaker, echo probe).
- 2026-12-08: observation-history experiment closed: history 10 (`goldj8jt` 6k, `1wejgf1h` 10k) tracks hands worse than `y1r48dhc`; no history in the final run.
- 2026-12-08: next big goal chosen: vision, walking, personality → **presenter first** (talk from a PowerPoint deck about how Talos was made), companion long-term; research report + `notes/plans/presenter_plan.md`.
- 2026-12-08: notes reorganized (`notes/README.md` index); repo left the fork network, default branch `gesture-tracking`, showcase `README.md` with real-K1 + sim clips and paper credits.
- 2026-12-19: presenter video pilot: 2 CS106B lectures → shot filter → GVHMR → 196 K1 clips passing QC (83%); `y1r48dhc` follows 192/196 (hands 6.0 cm: wider motion range than BEAT2).
- 2026-12-19: track G clean stage (`presenter-v1`): fixed standing stance + pivots under GVHMR's trunk, hand contacts from the SMPL-X mesh → 212/236 clips pass QC, feet stop sliding, sim2sim heading error on the review clips 5–28° → 2–10°.
- 2026-12-19: Talos character card + self-knowledge file + persona probe (24 probes, Opus judge): in-character 3.7 → 4.4, contradicted claims 1–3 → 0 per run, over-length replies 56 → 8 of 96; prompt caching on.
- 2026-12-20: ∇Mimic (∇PO) passes the W2 gate on the K1: Arm B (`rx07jnc3`, our 122 inputs, same randomization) heldout-val 193/194, hands 1.56 vs `y1r48dhc`'s 3.82 cm, sim2sim with 40 ms delay + pushes 194/194, `y1r48dhc`'s quality in ~7 min vs 169; runs in `booster_deploy` unchanged (fake-robot rehearsals pass). ∇Mimic becomes the training engine.
- 2026-12-22: presentation mode P1–P3b: PowerPoint deck → script written by Claude Opus → voiced rehearsal → talk controller; Talos gives a whole 3-minute test talk by itself in sim, slides change within 18 ms of their word, 0 falls (also with pushes + 40 ms delay), pause / hand up / questions work.
