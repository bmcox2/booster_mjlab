# Motion Vocabulary + Learned Selector ("motion tokens"): Plan

Written 2026-11-14. Roadmap step 8 (`roadmap.md`), the version Boston chose (option C, after the discussion that
day): **a learned model that picks the next motion like an LLM picks the next word, but only from real
library motion**, so the tracker never sees a pose it hasn't practised. Starts **after the robot day (Thu
2026-11-19)**; only background data downloads may start earlier (they touch nothing the robot runs).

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

**Done when:** stage 1 replaces library v0 (gate 1); stage 2 is either adopted (gate 2 passed) or written up with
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
| Runtime budget (Orin) | First published frames ≤ 50 ms after a piece arrives (today 30–50 ms laptop); piece planning ≤ 250 ms; startup ≤ 20 s; planner RAM ≤ 1 GB | Today: 0.24 s max per piece and 5.2 s startup on the laptop at 20.5k units |

## What we know (2026-11-14)

- `train-a`: 19 speakers, 23.1 h, 899 takes (Miranda 3.15 h, Sophie 3.04, Solomon 2.60, Lawrence 2.56, Wayne 2.30,
  Carla 1.66, then 13 speakers with 0.05–0.94 h each). Library v0 = Wayne + Lawrence + Miranda, 7.8 h, 20.5k units.
- On disk: audio for 391 takes (1.4 GB), TextGrids (word timings) for 17, `sem/` for all 1,620. Missing: audio
  for ~500 train-a takes (~4–5 GB), TextGrids for ~880. Laptop: 86 GB free.
- `Units(library_v0)` loads in 5.2 s on the laptop (a Python loop over units + full-frame arrays converted to
  float64): ~17 s laptop / ~40 s Orin at 66k units unless precomputed.
- Per-unit costs in `candidates()` are vectorized over all units, so search time grows slowly with the pool;
  **measure before optimizing** (V7).
- Already built and reusable: unit cutting, audio features, jaw sync gate, Viterbi + transition cost, foot lock,
  context tags, `gesture mine` (sem-based candidates), `context-check`, clip pack, robot install.
- Prior art for this exact hybrid (codebook + matching real clips): QPGesture (CVPR 2023, quantization +
  phase-guided motion matching): **from memory, check the paper in step M0.**

## Parallel tracks

Work runs in four tracks; arrows are the only real dependencies.

```
Track D (data, background):   V1 downloads ──► V2 library v1 ──► V4 quality gate ──► V5 clusters ─┐
Track R (runtime, laptop):    V6 units file + lazy clips (on v0 first) ─► V7 measure (v0, then v1) ┤
Track E (evaluation):         E1 metrics + baselines (on v0) ─► E2 rating page ────────────────────┤
Track M (model, laptop→GPU):  M0 read ─► M1 tokenizer + M2 inputs (pilot on v0) ─► M3 pilot train ─┤
                                                                                                    ▼
                                    V8 persona / variety + V9 named gestures v1 ─► GATE 1 (stage 1 ships)
                                                                                                    ▼
                                              M3 full train (v1 tokens) ─► M4 decode ─► M5 ─► GATE 2
```

- **Started 2026-11-14** (Boston: start now, the robot path untouched until Thursday): V1 done, V3 / V6 / V7 / E1 built
  on v0 (`log.md` 2026-11-14). New code is reached through `uv run vocab` until it folds into `gesture`.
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
   Add per unit: the **words** spoken in its audio window (from the TextGrid, shifted by the 0.44 s hand lead),
   the take's **emotion**, the **sem** label overlapping it.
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

1. **[me]** `tools/planner_bench.py`: replays a recorded session through the planner without physics; reports
   startup, peak RAM, per-piece planning (median / max), time to first published frames.
2. **[me]** Run it on the laptop and **on the K1** (`--robot`, P2 only; ~5 min of robot time, no motors), for v0 and v1.
3. **[me]** Only if over budget: restrict the per-segment search to the best few clusters first (cluster
   centroids scored, then units inside them).
   - **Check:** v1 on the K1 within the runtime budget in "Decisions".

### V8. Variety and persona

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
   - **Check:** ≥ 10 variants per tag where the data has them; `context-check` numbers no worse than 2026-11-14.

### E1–E2. Evaluation harness (develop on v0 in parallel)

1. **[me]** `gesture eval`: on **held-out speakers' audio + transcripts** (their real K1 motion as the reference),
   for any selector: beat consistency (strong accents hit by a stroke end; v0: 84%), diversity (distinct clusters
   per minute, repeats), a Fréchet distance between generated and real motion-descriptor distributions (the
   "FGD" idea, on our descriptors), semantic hits (a semantic-type gesture near BEAT's labelled semantic words),
   and runtime. Baselines: random retrieval, v0 retrieval, real mocap.
2. **[me]** A rating page (a private claude.ai artifact, with storage): pairs of dubbed videos, order shuffled,
   "which fits the speech better?", results saved for the gates. Videos rendered by `gesture live-video`.
   - **Check:** baselines computed for v0; the page works with 3 test pairs.

### GATE 1: does stage 1 replace v0?

- **[me]** E1 numbers v1 vs v0; 10-minute replays (pushes + delay): 0 falls; runtime within budget on the K1.
- **[you]** + 3–5 people on the rating page: v1 vs v0, 10+ pairs each.
- **Ship if:** no falls, within budget, viewers don't prefer v0 (≥ 50% v1), diversity up. Then `library_v1` /
  units file / clip pack become the defaults (`CLAUDE.md`, `robot_install.sh`).

## Stage 2: the learned selector

### M0. Read first (one session, any time)

1. **[me]** QPGesture (check the citation), Semantic Gesticulator's generator, the anchor paper's Motion-GPT: how
   they tokenize, condition on audio / text, and decode; anything that changes M1–M4. Notes in `papers.md`.

### M1. Tokenizer and dataset (pilot on v0, full on v1)

1. **[me]** `gesture/tokens.py`: every clip of the training takes → a sequence of steps, one per unit:
   (cluster id, duration, audio features of its window, the words in it and in the next window, emotion, speaker).
   Clip boundaries end sequences. Also the `val` takes (validation) and held-out speakers (evaluation, units
   assigned to the nearest cluster).
2. **[me]** Optional: Tier B clips as extra training sequences (their units never enter the vocabulary).
3. **[me]** Write one compact dataset file (~100 MB) to copy to the club GPU.
   - **Check:** step counts per split; cluster frequencies; a baseline "always the most common next cluster"
     accuracy, to beat.

### M2. Inputs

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

- **Keep if:** viewers prefer it ≥ 60% over stage 1 (with enough pairs that 60% isn't noise), no falls, within budget.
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

## Learn

- **Clustering (k-means):** grouping similar items by repeatedly assigning each to its nearest group centre and
  moving the centres; the "motion words" come from this.
- **Tokens and perplexity:** like an LLM, the model outputs a probability for every word in its vocabulary;
  perplexity is how many words it is "choosing between" on average (lower = more sure, and right).
- **Conditioning and dropout of a condition:** training sometimes without the speaker input teaches the model an
  "any speaker" mode, the same trick image models use for guidance.
- **Why a real-clip vocabulary keeps the robot safe:** the model only chooses among motions the tracker trained on
  (the retrieval argument in `gesture_plan.md`); option D would generate new poses, the GenTrack risk.
- **Train / val / test discipline:** decisions on val; held-out speakers once, at the gates.

## Sources

- Earlier decisions and numbers: `gesture_plan.md` (retrieval v0, audio→motion r ≈ 0.2, accent hits 84%),
  `context_gesture_plan.md`, `log.md` 2026-11-13 / 11-14
- Semantic Gesticulator (arXiv 2405.09814): RVQ tokens + GPT generator + LLM retrieval; anchor paper (arXiv 2512.17183):
  Motion-GPT over RVQ tokens; GenTrack (arXiv 2608.01410): why generated motion is risky for trackers
- QPGesture (Yang et al., CVPR 2023): from memory, to check in M0
