# Motion Vocabulary + Learned Selector ("motion tokens"): Plan

**Note 2026-12-08:** "Thursday" below means the robot session planned for 2026-11-19, which never happened; read
"after Thursday" as "now" (laptop and sim work) or, for robot deployment, "after the first live conversation on
the robot".

Written 2026-11-14. Roadmap step 8 (`roadmap.md`), the version Boston chose (option C, after the discussion that
day): **a learned model that picks the next motion like an LLM picks the next word, but only from real
library motion**, so the tracker never sees a pose it hasn't practised. Started 2026-11-14; robot deployment of
the results comes later (Boston, 2026-11-14), so nothing here changes what the robot runs until a gate says so.

**Revised 2026-11-14 after step 1** (numbers in `archive/log_2026-11.md` that day): (1) the words probe (M2) moves up to right after V2
as **stage 2's go / no-go**: real people's strokes hit accents only at chance and audio predicts motion weakly
(r ~ 0.2), so a learned selector stands or falls on words; (2) V7 targets what was measured (clip loading, foot lock,
the foot-lock models' RAM), not search over many units (2-9 ms); (3) E1 measures through `MotionStream` (what the
robot runs), with fixed descriptor scaling and repeat-based diversity; (4) the rating page (E2) is built early and is
**the main evidence at both gates**, the numbers are guards.

**Revised 2026-11-16 after E2 round 1** (`archive/log_2026-11.md` that day: 3 raters × 12 held-out-test clips): v0 fits the speech
best (3.56 vs real 3.36, v1 calm 2.94, v1 calm + continuations 3.00) and v1 is no more natural (2.69 / 2.92 vs v0 2.78,
real 3.53), so **gate 1 is not passed and v0 stays the robot's generator**. Changes:
1. **v0 is the base to improve, not only the thing to replace.** Its strength is timing (rest, then a clear gesture on
   the stressed word); its weakness is naturalness, and the notes on it are all glitches at joins (jerks, "spazzes",
   hands clicking). First fix to try: v0 + smoother joins (`w_transition=2` + continuations), **without**
   `activity_bias`. Improvements reach the robot as `GenCfg` settings on v0 (after Thursday), not as a library swap.
2. **The goal of stage 1 changes from "match real statistics" to "v0's style with more variety".** The calm preset
   matched real hand speed and FD and lost on fit: it flattened the rest / gesture contrast. Presets are tuned on
   ratings from now on; E1 numbers stay guards only.
3. **v1 isn't ruled out: only v1 + calm was tested.** The torso side-to-side twitch notes were almost all v1, likely
   joins between speakers with different trunk lean and stance. Next v1 = a persona list (a few speakers who stand
   and gesture like Miranda) + continuations, no calm. v1's case is variety (v0 reuses ~56% of units in a session;
   all 3 raters said "some" repeats), which 12-second clips barely test.
4. **V9 (named gestures from 19 speakers) feeds v0 directly**, independent of gate 1.
5. **E2 round 2** (below, E1–E2 item 4) decides; it comes after Thursday.

**2026-11-17, before round 2** (`archive/log_2026-11.md` that day, later; E1–E2 item 4 done): (1) the "side-to-side glitch" was one-frame
trunk jumps in Sophie's `_1_` takes: new gate rule `trunk_jump`, the gate keeps 83.8%; (2) v1 also swayed twice as much
as v0, and a persona list (Solomon, Miranda, Hailing: steady stance, hands not parked in front) brings it to v0's
level; (3) what tracked "fits the speech" in round 1 was hand speed p90 (+0.64) and little time with hands held in
front (−0.51), not a contrast ratio: those two are the E1 guards for presets now; (4) hand jitter is in the human
recordings (r 0.90 with the K1's), a 6 Hz low-pass of the arm joints removes 30% of it (`v0_lp`); (5) round 2 is
rendered and its page is up: `logs/gesture/rating/e2r2/`, https://claude.ai/artifact/B5qhZUheSjttyP25XRgYxi
(real · v0 · v0_smooth · v0_lp · v1_persona, 12 new clips); (6) V9 mining over 19 speakers done
(`logs/gesture/named/v1/`), waiting on the veto pass.

**Two stages, with a decision point in between:**
1. **Vocabulary (V-steps).** All 19 training speakers instead of 3 (23.1 h of standing motion, ~66k units
   instead of 20.5k). Describe every unit (descriptors), drop bad ones (quality gate), group them into a few
   hundred "motion words" (clusters), and make the robot-side files small and fast to load. Selection stays the
   current hand-written retrieval. Worth having even if stage 2 fails: variety, gesture styles, persona subsets,
   faster startup.
2. **Learned selector (M-steps).** A small transformer reads the words, the audio and the last few motion words,
   and predicts a probability for each motion word next. The planner turns that into candidates and still picks
   the specific real clip itself (smooth transition, no repeats, persona). Kept only if it wins a blind test
   against stage 1.

**Status of stage 2 (2026-11-14): shrinks, by the go / no-go rule.** The words probe on library v1 (`archive/log_2026-11.md`
2026-11-14 later): words beat shuffled words by 0.03 nats (linear and MLP), less than audio (0.06-0.07), and lose to
no words; the previous motion word carries most of what is predictable, mostly pose continuity that the transition
cost already uses. So M3-M5 wait. **Boston decides** between (a) accept: stage 1 + V8 variety / persona carry on, and
meaning keeps coming from the LLM's context tags; (b) first a cheap sequence-only test: motion words defined without
the start / end poses, then "does the previous word still predict the next?" (if yes, a small sequence model could
add rhythm and variety without words).

**Done when:** stage 1 beats today's v0 on the rating page (gate 1: v1, or v0 with new settings); stage 2 is either adopted (gate 2 passed) or written up with
its numbers as a baseline for the next-semester generator (option D).

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Speakers in the vocabulary | **All 19 training speakers**, Tier A (`train-a`, train split) | Boston: variety first. Tier A = feet planted, what foot lock needs |
| Personality | **Later, as a subset + a style input**: the planner filters candidates to a persona's speakers; the model takes a speaker token (or "any") | Boston: all the variety now, narrow to a personality later |
| Held-out speakers (6: Nidal, Ayana, Li, Yingqing, Stewart, Kieks) | **Out of the vocabulary and training**; used only for evaluation | Keeps the comparison honest (confirmed 2026-11-14, with the word lookup, Tier B and runtime budget rows) |
| What a token is | **A cluster of similar units** ("motion word"), not a single unit | Every unit is unique and appears once; a model can't learn 66k one-off classes |
| Words for the model | **Frozen pretrained word vectors from a lookup file** (no extra network on the robot); upgrade to a small ONNX sentence encoder only if words turn out to matter and the lookup is weak | Runs on the Orin with numpy; replies use words BEAT never had |
| Tier B (stepping) clips | **Not in the vocabulary.** Optionally tokenized as extra *training sequences* for the model (never played) | More sequence data without unsafe motion |
| Training compute | Club GPU (`sigrobotics`) for the model; everything else on the laptop CPU | Model is small; the club PC disk is nearly full, so only the tokenized dataset (~100 MB) goes there |
| Runtime budget (Orin) | First published frames ≤ 50 ms after a piece arrives; piece planning ≤ 250 ms; startup ≤ 20 s; planner RAM: **set once measured on the K1** (`free -h`; was ≤ 1 GB) | Laptop, v0, units file + mmap clip pack: first frames 40 / 75 ms (median / max), pieces 102 / 281 ms, startup 2.2 s, RAM ~0.85 GB, most of it the two foot-lock MuJoCo models (~415 MB each), not the units |
| Stage 2 go / no-go | **The words probe (M2), right after V2**: words + audio must predict the next motion word clearly better than audio alone on val, or stage 2 shrinks to variety / persona and M3–M5 wait | Real strokes are at chance on accents (E1), audio → motion r ~ 0.2 (`plans/gesture_plan.md`): if words don't carry signal, a model has little to learn |
| Gate evidence | **Viewer ratings (E2) decide; E1 numbers are guards** (falls, runtime, FD, repeats); **presets are tuned on ratings, not on E1** | Beat hits reward v0 (its timing cost optimizes them) and FD uses our own descriptors; E2 round 1 (2026-11-16): the preset closest to real on hand speed / FD rated worst on fit |
| Robot generator | **v0 stays** (decided 2026-11-16 by E2 round 1); improvements land as `GenCfg` settings on v0 first, a library swap only if v1 wins a round | v0 rated best on speech fit; its problems (join glitches) are settings, not the library |

## What we know (2026-11-14)

- `train-a`: 19 speakers, 23.1 h, 899 takes (Miranda 3.15 h, Sophie 3.04, Solomon 2.60, Lawrence 2.56, Wayne 2.30,
  Carla 1.66, then 13 speakers with 0.05–0.94 h each). Library v0 = Wayne + Lawrence + Miranda, 7.8 h, 20.5k units.
- On disk (V1, 2026-11-14): audio + TextGrids for all 1,128 train-a / val / held-out takes; `sem/` for all 1,620.
  Jaw gate: train-a 873/916 takes pass, val 65/70, held-out 133/142.
- `Units(library_v0)` builds in 5.3 s; the units file (V6) loads in 0.03 s with identical replays.
- Measured per piece (v0, laptop): features 8 ms, search 2-9 ms, stitch 1 ms (mmap clips; 58 ms with the `.npz`
  pack), foot lock 105 / 250 ms (median / max). Pool size barely matters; foot lock does.
- E1 baselines (held-out-val, 146 clips): beat hits real 20% (chance 20%; best 27% with strokes 0.22 s after the
  accent), v0 50% (chance 26%); FD vs real units: real split half 0.05, v0 0.47, random 3.37; hand speed real 0.24,
  v0 0.34 m/s.
- Already built and reusable: unit cutting, audio features, jaw sync gate, Viterbi + transition cost, foot lock,
  context tags, `gesture mine` (sem-based candidates), `context-check`, clip pack, robot install.
- Prior art for this exact hybrid (codebook + matching real clips): QPGesture (CVPR 2023, quantization +
  phase-guided motion matching): **from memory, check the paper in step M0.**

## Parallel tracks

Work runs in four tracks; arrows are the only real dependencies.

```
Track D (data, background):   V1 downloads ──► V2 library v1 + labels ──► V4 quality gate ──► V5 clusters ─┐
Track R (runtime, laptop):    V6 units file + lazy clips ─► V7 measure on the K1; foot lock + RAM ─────────┤
Track E (evaluation):         E1 baselines ─► E1 through MotionStream ─► E2 rating page ───────────────────┤
Track M (model, laptop→GPU):  M2 words probe (v0 now, v1 after V2) ══ GO / NO-GO ══► M0 ─► M1 ─► M3 pilot ─┤
                                                                                                    ▼
                                    V8 persona / variety + V9 named gestures v1 ─► GATE 1 (stage 1 ships)
                                                                                                    ▼
                                              M3 full train (v1 tokens) ─► M4 decode ─► M5 ─► GATE 2
```

- **Started 2026-11-14**: V1 done, V3 / V6 / V7 (laptop) / E1 built on v0 (`archive/log_2026-11.md` 2026-11-14). New code is
  reached through `uv run vocab` until it folds into `gesture`.
- R, E and M develop on **library v0** while V1–V5 run, then switch to v1 by changing one path. A pilot
  model on v0's 3 speakers shakes out the tokenizer, training loop and ONNX export before the full data exists.
- Your work runs alongside: cluster reviews (V5.4), the rating page (E2), the blind tests (gates).

Who: **[me]** = Claude builds it, **[you]** = needs you, **[gpu]** = club GPU run.

## Stage 1: the vocabulary

### V1. Data for all training speakers (background, can start before Thursday)

1. **[me]** `tools/beat2_fetch.py`: download `wave16k/<take>.wav` and `textgrid/<take>.TextGrid` for every take in
   `train-a`, the `val` set and the held-out sets (resumable, skips files present; checksums where the repo gives
   them). Same Hugging Face repo as `sem/`.
2. **[me]** Run the jaw sync gate (`gesture/sync.py`) on every new take; log failures per speaker.
   - **Check:** audio + TextGrid for ≥ 98% of train-a takes; jaw gate pass rate per speaker in `log.md` (v0: 298/310).

### V2. Library v1 (all 19 speakers)

1. **[me]** `gesture build-library --speakers <all 19> --out library_v1.npz` (cached per take; parallel workers).
   Per-unit labels in a sidecar file (`vocab unit-labels` -> `library_v1_labels.npz`, like the descriptors, so
   they change without rebuilding the library): the **words** spoken in its audio window (TextGrid, the unit's
   frames shifted by the 0.44 s hand lead), the take's **emotion**, the **sem** label overlapping it.
2. **[me]** `gesture report`: units per speaker, hours, unit lengths, emotion minutes, sem counts.
   - **Check:** ~60–70k units; per-speaker numbers in `log.md`; v0's three speakers give the same units as before
     (same code, same cache).

### V3. Unit descriptors (develop on v0 in parallel with V1–V2)

1. **[me]** `gesture/descriptors.py`: per unit, a **shape vector** for clustering: each hand's trunk-frame path
   resampled to 8 points (48 numbers), plus start / end arm pose; and **readable descriptors** for people and for
   context tags: duration, energy (mean / peak hand speed), size (hand reach), height, arms used (left / right /
   both), symmetry, held vs moving, stroke count.
2. **[me]** Normalize per descriptor (z-score over the library), weights documented.
   - **Check:** nearest neighbours of 10 random units, rendered side by side, look alike (`gesture neighbours`).

### V4. Quality gate

1. **[me]** Per unit, drop or flag: head / arm joint speed > 7 rad/s (as `gesture mine`); trunk over one leg
   (`side_shift`); leg IK onto a standard stance fails or needs leg speeds > ~3 rad/s (foot lock run offline per
   unit); clips the training safety harness quarantined (`flagged_clips.json` of the tracker's run, if any).
2. **[me]** Report drop reasons per speaker (a speaker losing most of their units is a retargeting problem to note,
   not to fix here).
   - **Check:** ≥ 85% of units kept; a 10-minute mixed-speaker conversation replay (`gesture live --replay-session`,
     pushes + 40 ms delay) with **0 falls** and foot-lock failures ≤ v0's.

### V5. Clusters = motion words

1. **[me]** k-means on the shape vectors (+ energy), for K in {256, 512, 1024}. Per K: within-cluster spread,
   smallest / largest cluster, units per speaker per cluster.
2. **[me]** Auto-name each cluster from its readable descriptors ("both arms, wide, fast, chest height") and render a
   grid of 6 members per cluster (`logs/gesture/vocab/k<K>/<id>.mp4`, same renderer as `gesture mine`).
3. **[me]** Pick K: the largest K whose clusters still look alike in the renders and have ≥ ~20 members
   (enough real variants per word).
4. **[you]** Skim 30 random cluster grids (2 minutes): "same kind of motion?" yes / no. If < 80% yes: change the
   shape vector (V3) before going on.
   - **Check:** ≥ 80% coherent; cluster sizes in `log.md`.

### V6. Robot-side units file and lazy clips (develop on v0 now, switch to v1 later)

1. **[me]** `gesture build-units`: everything `Units` and `MotionStream` need, precomputed per unit (poses, hands,
   twist, strokes, audio summary, activity, speaker, emotion, cluster, descriptors, clip index): **no frame-level
   arrays on the robot**. `Units` loads it directly; the frame-level library stays a laptop / build file.
2. **[me]** Clip pack v1 in float16, opened memory-mapped (`np.load(mmap_mode="r")`), so only clips in use reach RAM.
   - **Check:** on v0: identical replay output (same seed) from the units file vs the library; startup and RAM
     measured.

### V7. Runtime measurement (v0 now, v1 when ready)

1. **[me]** `tools/planner_bench.py` (done, laptop): replays a recorded session through the planner without physics;
   startup, peak RAM, per-piece planning (median / p95 / max, per stage), time to first published frames.
2. **[me]** v1 on the laptop: confirm search stays small at ~66k units.
3. **[me]** Foot lock (105 / 250 ms per piece, the largest cost) and the two foot-lock MuJoCo models (~415 MB each):
   find what holds the memory (meshes?) and whether a kinematics-only model does the same job.
4. **[me]** When the robot is available again: the bench **on the K1** (P2 only, no motors, ~5 min), v0 and v1;
   then set the RAM budget. (The search-within-clusters idea is dropped: search is 2-9 ms.)
   - **Check:** v1 on the K1 within the runtime budget in "Decisions".

### V8. Variety and persona

**Status 2026-11-15** (`archive/log_2026-11.md` that day, later): the extra hand speed comes from joins (crossfades between poses)
and from no absolute energy calibration, not from which units are picked. New `GenCfg` settings, off by default:
`activity_bias`, `continuations` / `w_continue` / `continue_stretch`, `w_usage`, `speakers`. Presets for v1 (E1 full
held-out-val): **calm** = `activity_bias=-0.6 w_transition=2` (hands 0.26 vs real 0.24, FD 0.16 vs 0.33) and **calm +
continuations** (`continuations=True w_continue=1 continue_stretch=0.3`: FD 0.15, joins 0.28 m/s, 40% real
continuations, hits 31%). E2 picks between them. The reuse penalty cuts reuse but costs realism: only if ratings flag
repeats. Item 3's per-cluster gap is replaced by continuations; item 1 is `GenCfg.speakers`.

**E2 round 1 (2026-11-16): both presets lose to v0 on fit** (−0.6 / −0.56) and tie on naturalness; continuations add
+0.2 natural over calm (within noise). Drop `activity_bias` (it removed the rest / gesture contrast people liked). Keep
continuations and `w_transition=2` as join smoothing, and try them **on v0** too. Item 1 (persona list) is now the
main v1 test: pick speakers close to Miranda by descriptors (stance, trunk lean, rest share, gesture size), then check
trunk sway (below) before rendering.

1. **[me]** `GenCfg.speaker` → `persona`: a list of speakers, or `all` (default, Boston's choice). Speaker-switch
   cost at transitions becomes a persona setting (0 for `all`; the pose / stance transition cost stays).
2. **[me]** Session stance for `all`: median stance over all kept units; foot-lock failures logged per speaker.
3. **[me]** Variety: reuse gap per cluster too (a motion word not twice within ~10 s), sampling among near-equal
   candidates.
   - **Check:** 10-minute replay: distinct clusters per minute and longest repeat vs v0; 0 falls.

### V9. Named gestures from the bigger pool

1. **[me]** `gesture mine` over all 19 speakers (point:you had 13 candidates from 3 speakers).
2. **[me]** Keep all quality-passed variants per tag, grouped into styles by cluster; the planner picks a variant by
   descriptors that match the moment (speech energy, mood, the last gesture) instead of a fixed top 3. Optional
   modifiers the LLM may add (`{wave:small}`, `{big:excited}`).
3. **[you]** Veto pass on the review grids (a [x] list, not picking).
4. **[me]** Since E2 round 1 (2026-11-16): the variants plug into **v0** as context gestures (`named_gestures.json`),
   whether or not v1 passes gate 1.
   - **Check:** ≥ 10 variants per tag where the data has them; `context-check` numbers no worse than 2026-11-14.

### E1–E2. Evaluation harness (develop on v0 in parallel)

1. **[me]** `vocab eval` (built 2026-11-14): **held-out speakers' audio + transcripts** (their real K1 motion as the
   reference); baselines real, v0 retrieval, random retrieval.
2. **[me]** Fixes after the first baselines:
   - selectors run **through `MotionStream`** (`stream_replay`: pieces, pre-start, running loudness
     normalization, foot lock), not `generate`; persona as a setting (`all` and the live persona);
   - **beat hits at each selector's best lag** (real strokes end ~0.2 s after the accent) next to lag 0;
   - **FD with frozen scaling**: one normalizer (fit on v0's units) saved and used for every library version;
   - **diversity from what was picked**: distinct units and motion words per minute, the share of picks repeating
     a pick from the last 60 s, the longest repeat; find out why random retrieval reused 50% of picks (a hub-unit
     effect of the transition cost, or a bug);
   - semantic hits once V2's sem labels exist.
3. **[me]** The rating page (a private claude.ai artifact, with storage): pairs of dubbed videos, order shuffled,
   "which fits the speech better?", results saved for the gates. Videos rendered by `gesture live-video`.
   Built as soon as E1 runs through `MotionStream`, so first ratings (v0 vs random vs real) calibrate it early.
   - **Check:** the page works with 3 test pairs; first ratings show real > v0 > random (else the page or the
     videos are not telling viewers apart).
   - **Built differently (2026-11-15/16):** 4 versions side by side per clip (`uv run vocab rating-clips` →
     `logs/gesture/rating/e2/`), 1–5 "looks natural" + "fits the speech", best pick, notes; private artifact "K1
     Gesture Ratings" (https://claude.ai/artifact/GgPfzfdpGHcmvKhMkejdvT), one DB doc per account with a session per
     rater ("Next person" button). Analysis: `tools/rating_summary.py <ratings.json> logs/gesture/rating/e2/key.json`
     (download the doc with ArtifactData `list ratings`). Round 1 done 2026-11-16 (`archive/log_2026-11.md`).
4. **[me]** Before round 2 (after Thursday):
   - **trunk sway per version** (trunk roll / lateral velocity, per clip, real / v0 / v1) on the round-1 clips: does
     v1 twitch more than v0 and real? Confirms the twitch cause before changing anything;
   - **rest / gesture contrast** in E1 (share of time with hands at rest, size of gestures after rest) and check it
     against round 1's fit scores: the first E1 number that may track what people like;
   - **hand jitter on the real retargeted clips** (jerk per clip): raters saw jitter in `real` too, so part of it is
     data / GMR IK, not the generator;
   - `rating-clips`: versions as an option (today the `VERSIONS` dict), a new output folder per round, and a new
     page (or a `round` field) so round-1 ratings stay intact.
5. **[you]** **E2 round 2**: v0 as is · v0 + smoother joins (`w_transition=2`, continuations; no `activity_bias`) ·
   v1 persona list + continuations · real; same 12 or new held-out-test clips; 4+ raters (round 1 CIs were ±0.6).

### GATE 1: does stage 1 replace v0?

- **[you]** + 3–5 people on the rating page: v1 vs v0, 10+ pairs each. **This decides.**
- **[me]** Guards: 10-minute replays (pushes + delay) with 0 falls; runtime within budget on the K1; FD not worse
  than v0; repeats down.
- **Round 1 (2026-11-16): not passed.** Natural / fit: real 3.53 / 3.36, v0 2.78 / 3.56, v1 calm 2.69 / 2.94, v1 calm
  + continuations 2.92 / 3.00; best picks 14 / 13 / 3 / 6 of 36. Round 2 (E1–E2 item 5) compares v0 with v0 + smoother
  joins and v1 persona.
- **Ship if:** viewers don't prefer v0 (≥ 50% v1) and every guard holds. Then `library_v1` /
  units file / clip pack become the defaults (`CLAUDE.md`, `robot_install.sh`).

## Stage 2: the learned selector

### M0. Read first (one session, any time)

1. **[me]** QPGesture (check the citation), Semantic Gesticulator's generator, the anchor paper's Motion-GPT: how
   they tokenize, condition on audio / text, and decode; anything that changes M1–M4. Notes in `reference/papers.md`.

### M1. Tokenizer and dataset (pilot on v0, full on v1)

1. **[me]** `gesture/tokens.py`: every clip of the training takes → a sequence of steps, one per unit:
   (cluster id, duration, audio features of its window, the words in it and in the next window, emotion, speaker).
   Clip boundaries end sequences. Also the `val` takes (validation) and held-out speakers (evaluation, units
   assigned to the nearest cluster).
2. **[me]** Optional: Tier B clips as extra training sequences (their units never enter the vocabulary).
3. **[me]** Write one compact dataset file (~100 MB) to copy to the club GPU.
   - **Check:** step counts per split; cluster frequencies; a baseline "always the most common next cluster"
     accuracy, to beat.

### M2. Inputs, and the words probe (moved up: stage 2's go / no-go)

0. **[me]** **Probe first** (pilot on v0 now, again on v1 after V2): does a simple model predict a unit's motion
   word (cluster) better from words + audio than from audio alone, on val takes? Logistic regression on averaged
   word vectors and the audio summary; log-loss and top-5 accuracy vs a frequency baseline. **No clear gain from
   words: stage 2 shrinks** (M3–M5 wait; stage 1 + variety / persona carry on). Clear gain: M0, M1, M3 go ahead.
1. **[me]** Words: a pretrained word-vector table (e.g. GloVe 100-d, cut to a ~50k-word vocabulary, a few MB),
   averaged per window; unknown words skipped. Audio: the existing per-window summary + a few frame features
   (loudness / onset contour resampled to 8 points). Emotion and speaker as learned embeddings; speaker dropped
   at random in training (so "any" works).
   - **Check:** a quick linear probe: do word vectors + audio predict the cluster better than audio alone on val?
     (Tells early whether words carry the signal we hope.)

### M3. Model and training [gpu]

1. **[me]** `gesture/selector_train.py` (main venv, torch): a causal transformer, ~4 layers, width 256, context
   ~16 steps; output: probabilities over K clusters (+ a duration bin). Cross-entropy, label smoothing, dropout,
   early stopping on val. Pilot on v0 tokens on the laptop GPU (or CPU) first.
2. **[gpu]** Full training on v1 tokens on the club GPU (hours); W&B project `gesture-selector`, run names
   `MM-DD what-it-is`.
3. **[me]** Export to ONNX; a numpy + onnxruntime wrapper like `deploy/TrackingPolicy`.
   - **Check:** val top-5 accuracy and perplexity beat the frequency baseline clearly; ONNX output equals torch.

### M4. Decoding in the planner

1. **[me]** Per segment, the model's probabilities become a cost term (−log p of the unit's cluster, weighted)
   inside the existing candidates + Viterbi; candidates come from the top clusters (sampling with a temperature
   for variety). The model's state (recent clusters) carries across pieces of a session.
2. **[me]** `--selector {retrieval,model}` on `gesture live` and the eval; mood → emotion input; persona → speaker
   input + subset; context tags still force named gestures.
   - **Check:** replays with 0 falls; planner runtime ≤ budget + 20 ms on the K1 (V7 bench).

### M5. Evaluation

1. **[me]** E1 on held-out speakers: model vs stage 1 vs real mocap.
2. **[you]** + viewers on the rating page: model vs stage 1, 10+ pairs each.

### GATE 2: keep the model?

- **Keep if:** viewers prefer it ≥ 60% over stage 1 (with enough pairs that 60% isn't noise); guards as gate 1.
- **Otherwise:** keep stage 1; write the numbers up (they are the baseline for option D next semester).

## Pitfalls

- **Mixed stances.** 19 people stand differently; foot lock holds one stance per session. Watch lock failures
  per speaker (V4, V8) and drop speakers or units that can't reach it.
- **Speaker imbalance.** Five speakers have ~2.3–3.2 h, thirteen under 1 h. Clusters and the model will lean to the
  big five; check units per speaker per cluster, weight sampling if needed.
- **Leakage.** Held-out speakers never enter the vocabulary, clusters (fit) or training; their units are only
  assigned to clusters for evaluation.
- **Words that BEAT never had.** TTS replies are about robots, the club, jokes; BEAT is reading and conversation
  topics. Word vectors generalize by meaning; check the probe (M2) on our own replies' words too.
- **Small data for a sequence model** (~60k steps). Keep the model small, regularize, and trust val, not train.
- **The robot can't show subtle differences** (no wrists / hands, ~4 cm tracking error): judge on the robot's
  rendered motion, not on human mocap.
- **Runtime creep.** Every new feature goes through the V7 bench on the K1, not just the laptop.
- **Metrics that reward the baseline.** v0's timing cost optimizes beat hits, so it beats real people on them; a
  learned selector that moves like people would lose on that number. Read numbers against real mocap and
  let viewers decide.

## Learn

- **Clustering (k-means):** grouping similar items by repeatedly assigning each to its nearest group centre and
  moving the centres; the "motion words" come from this.
- **Tokens and perplexity:** like an LLM, the model outputs a probability for every word in its vocabulary;
  perplexity is how many words it is "choosing between" on average (lower = more sure, and right).
- **Conditioning and dropout of a condition:** training sometimes without the speaker input teaches the model an
  "any speaker" mode, the same trick image models use for guidance.
- **Why a real-clip vocabulary keeps the robot safe:** the model only chooses among motions the tracker trained on
  (the retrieval argument in `plans/gesture_plan.md`); option D would generate new poses, the GenTrack risk.
- **Train / val / test discipline:** decisions on val; held-out speakers once, at the gates.

## Sources

- Earlier decisions and numbers: `plans/gesture_plan.md` (retrieval v0, audio→motion r ≈ 0.2, accent hits 84%),
  `plans/context_gesture_plan.md`, `archive/log_2026-11.md` 2026-11-13 / 11-14
- Semantic Gesticulator (arXiv 2405.09814): RVQ tokens + GPT generator + LLM retrieval; anchor paper (arXiv 2512.17183):
  Motion-GPT over RVQ tokens; GenTrack (arXiv 2608.01410): why generated motion is risky for trackers
- QPGesture (Yang et al., CVPR 2023): from memory, to check in M0
