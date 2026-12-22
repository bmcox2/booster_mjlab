# Talos: a humanoid robot that talks with its hands

**Co-speech gesture generation and RL motion tracking on the Booster K1.** You talk to the robot; it answers out
loud and gestures along with its own voice the way people do, with beats on the stressed words, a wave hello, a
shrug, a point. Every gesture comes from real human motion, retargeted to the robot and played by a reinforcement-learning
controller that keeps a 0.95 m, 22-joint humanoid balanced on its feet.

<table>
  <tr>
    <td align="center" width="56%">
      <img src="docs/media/k1_intro.webp" alt="The real Booster K1 gesturing while it introduces itself" width="340"><br>
      <b>On the real K1</b> (2026-11-12): gestures generated from its own speech,
      <i>"Hi everyone, I'm K1. I'm learning to talk with my hands…"</i>
    </td>
    <td align="center" width="44%">
      <img src="docs/media/sim_live.webp" alt="The K1 in simulation gesturing live during a spoken conversation" width="260"><br>
      <b>In simulation, live</b>: a spoken conversation, motion streamed at 50 Hz while the reply is still being generated.
    </td>
  </tr>
</table>

## Highlights

- **One RL policy tracks thousands of human gestures.** Trained on **10,776 clips (28.8 h)** of motion capture from
  the BEAT2 co-speech dataset, retargeted to the K1. On speakers it never saw in training it plays **193 of 194
  clips without falling**, with hands **3.8 cm** from the target on average.
- **Retrained in minutes with simulator gradients.** The same tracker trained with [∇Mimic](https://arxiv.org/abs/2610.41654)
  (policy gradients through a differentiable simulator) matches the PPO policy's quality after **~7 minutes** instead of
  ~2.8 hours on the same GPU, and ends with hands **1.6 cm** from the target (193 of 194 held-out clips; all 194
  played from standing in plain MuJoCo with 40 ms sensor delay and pushes). Same inputs, so it drops into the robot code.
- **It runs on the real robot.** The deployable policy uses only the K1's onboard sensors (no motion capture, no
  state estimator). First hardware session: **4 floor runs, no falls**.
- **Gestures generated from speech, live.** A retrieval generator picks real motion from a **7.8 h, 20,500-unit**
  gesture library to match the rhythm of the robot's voice, stitches it smoothly, and streams it to the controller
  **before the audio plays**. Context tags from the LLM add waves, points, emphasis and mood.
- **A real conversation loop.** Speech-to-text → LLM → streamed text-to-speech, with the first audio **~1.2–1.5 s**
  after you stop talking. You can interrupt it mid-sentence (echo cancelling + a word check: **9/9 interruptions
  caught, 0 false stops** in a headset test).
- **Tested like it matters.** A 10-minute simulated conversation with no falls; sim-to-sim checks in plain MuJoCo
  with pushes and sensor delay; a blind rating study of gesture versions with human raters.

## How it works

```mermaid
flowchart LR
    mic([Microphone]) --> stt[Speech to text<br/>Groq Whisper]
    stt --> llm[LLM<br/>Claude Haiku<br/>+ gesture tags]
    llm --> tts[Text to speech<br/>Cartesia, streamed]
    tts --> spk([Speaker])
    tts -- audio + timing --> gen[Gesture generator<br/>retrieval + Viterbi<br/>+ stitching]
    lib[(Gesture library<br/>7.8 h of BEAT2 motion<br/>retargeted to K1)] --> gen
    gen -- 50 Hz joint reference --> pol[RL tracking policy<br/>PPO, ONNX]
    pol -- 22 joint targets --> k1([Booster K1])
```

The language model never controls joints. It writes the words (and optional tags like `{wave}` or `{point:you}`);
everything in the 50 Hz reference stream is built from motion a human actually performed.

**1. Data: human motion → robot motion.** BEAT2 speakers' full-body motion capture is retargeted to the K1 with
[GMR](https://github.com/YanjieZe/GMR) and a custom IK config (the stock one leaned the robot backwards), then
grounded, foot-flattened and filtered by automated quality gates. 28.8 h survive, split by speaker so evaluation
uses people the policy has never seen. `tools/beat2_batch.py`

**2. Tracking: a DeepMimic-style controller for thousands of clips.** PPO in
[mjlab](https://github.com/mujocolab/mjlab) (MuJoCo Warp, 4,096 parallel robots on one GPU) trains a policy that
follows any reference clip while keeping balance. A one-clip policy doesn't generalize (1/50 on a different wave),
so the policy samples from the whole library, with a safety harness that caps and quarantines clips the robot
physically can't follow. The deployable version observes only what the K1 can measure (122 inputs → 22 joint
targets at 50 Hz) and was checked against `booster_deploy` input by input before it touched hardware.
`src/booster_mjlab/tasks/tracking/`

**3. Gesture generation: matching motion to a voice.** Speech audio is turned into 50 fps features (loudness,
accents, pauses); the library is cut into gesture units; a Viterbi search picks units whose rhythm fits the reply and
that join smoothly, then the result is stitched with foot locking. It runs incrementally, so motion for each piece of
the reply is ready before that piece is heard. `src/booster_mjlab/gesture/`

**4. Speech.** A streaming loop with voice activity and end-of-turn detection, cloud STT / LLM / TTS with fallbacks,
and barge-in (an in-process WebRTC echo canceller so the robot doesn't hear itself as you). `speech/`

**5. On the robot.** Everything runs onboard the K1's Jetson Orin NX: the speech loop and the gesture generator
write frames to shared memory, and the controller in the club's `booster_deploy` reads them at 50 Hz. Rehearsed
end to end on a simulated robot.

## Status

| | |
|---|---|
| ✅ Gesture tracking on the real K1 | 4 floor runs, no falls (Nov 2026) |
| ✅ Speech-driven gestures, live, in simulation | 10-minute conversations without a fall |
| ✅ Spoken conversation with interruption | laptop; robot setup ready |
| ✅ Tracker trained with ∇Mimic, in simulation | hands 1.6 cm vs 3.8 cm, ~7 min vs ~2.8 h to PPO's quality; robot test next session |
| ⏳ Full conversation on the robot | built and rehearsed; waits for robot time (spring 2027) |
| ⏳ **Talos the presenter** | gives a whole talk by itself in simulation (slides, pauses, questions); next: looking and pointing at the screen. Goal: gives a talk from a PowerPoint deck about how it was made: drives the slides, looks around the audience, points at the screen, takes questions, walks a few steps |
| 🔭 Long term | a companion that remembers people and calls skills (walk to, look at, point, wave) |

Roadmap: [`notes/roadmap.md`](notes/roadmap.md) · next goal: [`notes/plans/presenter_plan.md`](notes/plans/presenter_plan.md)
· full lab notebook: [`notes/`](notes/README.md).

## Try it

Needs Linux and an NVIDIA GPU for training ([uv](https://docs.astral.sh/uv/) handles the Python environment).

```bash
git clone https://github.com/bmcox2/booster_mjlab.git && cd booster_mjlab
uv run list_envs                                       # sync the environment, list tasks

# Train the gesture tracker on a motion dataset from a W&B registry
uv run train Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation \
    --registry-name <entity>/motion_upload/<dataset> --env.scene.num-envs 4096

# Score a trained policy clip by clip, or replay it in plain MuJoCo from standing, like the real robot
uv run eval-tracking --wandb-run-path <entity>/mjlab/<run-id>
uv run sim2sim --wandb-run-path <entity>/mjlab/<run-id> --motion-file <clips.npz> --clip <name>

# The robot gesturing live in a MuJoCo window while you talk to it (needs the gesture library, see notes)
uv run gesture live
cd speech && uv run python -m speech.loop --hands-free
```

Building the dataset and gesture library from BEAT2: [`docs/motion_preparation.md`](docs/motion_preparation.md),
`tools/datasets/beat2_full.toml`. Speech setup (API keys, devices): [`speech/README.md`](speech/README.md).

## Repository map

| Path | What |
|---|---|
| `src/booster_mjlab/tasks/tracking/` | Tracking task, multi-clip sampling + safety harness, K1 configs |
| `src/booster_mjlab/gesture/` | Gesture generator: audio features, library, retrieval, streaming, live service |
| `src/booster_mjlab/deploy/` | Robot-side policy runner (numpy + onnxruntime), checked against the simulator |
| `speech/` | Conversation loop (own uv project) |
| `tools/` | Data pipeline (BEAT2 → K1), evaluation summaries, robot install / launch scripts |
| `notes/` | Plans, run log, guides, research ([index](notes/README.md)) |

## Background and credits

Built by **Boston Cox** (UIUC Computer Science) with SIGRobotics at the University of Illinois Urbana-Champaign.

### Code, data and hardware
- [**booster_mjlab**](https://github.com/IntelligentRoboticsLab/booster_mjlab) by the Intelligent Robotics Lab: the
  K1 model, velocity and AMP tasks this repo started from (its original README: [`docs/booster_mjlab.md`](docs/booster_mjlab.md)).
- [**mjlab**](https://github.com/mujocolab/mjlab) (GPU simulation + RL tasks) and [**rsl_rl**](https://github.com/leggedrobotics/rsl_rl) (PPO).
- [**GMR**](https://github.com/YanjieZe/GMR): human → robot motion retargeting.
- [**∇PO**](https://github.com/sailab-ai/NablaPO) and NablaEngine (SAI Lab): ∇Mimic's differentiable-physics policy
  training, which trains the newest tracker (K1 task in [`nabla/`](nabla/README.md)).
- [**BEAT2**](https://pantomatrix.github.io/EMAGE/): the co-speech motion capture, audio and transcripts behind both
  the tracker's training data and the gesture library.
- Speech: [Silero VAD](https://github.com/snakers4/silero-vad), [Smart Turn](https://github.com/pipecat-ai/smart-turn)
  (end of turn), the WebRTC echo canceller (through [LiveKit](https://github.com/livekit/python-sdks)).
- Robot: the [Booster Robotics](https://www.boosterobotics.com/) K1.

### Papers whose ideas went into it

**The overall design**
- Zhang, *Semantic Co-Speech Gesture Synthesis and Real-Time Control for Humanoid Robots*, 2025
  ([arXiv 2512.17183](https://arxiv.org/abs/2512.17183)). The blueprint: speech → gestures → retargeting → an RL
  tracking policy → a real humanoid (on the Unitree G1).

**Motion tracking**
- Peng et al., *DeepMimic*, SIGGRAPH 2018 ([arXiv 1804.02717](https://arxiv.org/abs/1804.02717)). RL that imitates a
  reference clip: the imitation reward, starting episodes at random points in the clip, ending them on a fall.
- Liao et al., *BeyondMimic*, 2025 ([arXiv 2508.08241](https://arxiv.org/abs/2508.08241)). The motion-tracking
  formulation and sim-to-real recipe behind mjlab's tracking task, which this tracker extends to thousands of clips.
- SAI Lab, *∇Mimic*, 2026 ([arXiv 2610.41654](https://arxiv.org/abs/2610.41654)). Motion tracking learned from
  exact simulator gradients instead of PPO; the K1 tracker trained this way beat the PPO one in a fraction of the time.
- Peng et al., *AMP: Adversarial Motion Priors*, SIGGRAPH 2021 ([arXiv 2104.02180](https://arxiv.org/abs/2104.02180)).
  The learned style reward in the walking (velocity) baseline.
- Amadio et al., *What Matters in Humanoid General Motion Tracking?*, 2026
  ([arXiv 2607.19903](https://arxiv.org/abs/2607.19903)). Prompted the observation-history experiment (tested at 6k
  and 10k iterations; it didn't help here, so the deployed policy has none).

**Motion data**
- Araujo et al., *Retargeting Matters: General Motion Retargeting for Humanoid Motion Tracking*, 2025
  ([arXiv 2510.02252](https://arxiv.org/abs/2510.02252)). GMR, the retargeter.
- Liu et al., *EMAGE*, CVPR 2024 ([arXiv 2401.00374](https://arxiv.org/abs/2401.00374)). The BEAT2 dataset.
- Liu et al., *BEAT*, ECCV 2022 ([arXiv 2203.05297](https://arxiv.org/abs/2203.05297)). Gesture-type annotations,
  trigger words and per-take emotion, used to pick named gestures and moods from real speakers.

**Gesture generation**
- Kovar, Gleicher and Pighin, *Motion Graphs*, SIGGRAPH 2002, and Clavet, *Motion Matching*, GDC 2016. Building new
  motion by stitching pieces of real motion: the basis of the retrieval generator.
- McNeill, *Hand and Mind*, 1992. Gesture phases (preparation, stroke, retraction), used to cut the library into
  gesture units.
- Ling et al., *GenTrack*, 2026 ([arXiv 2608.01410](https://arxiv.org/abs/2608.01410)). Why generated motion is risky
  for a tracker trained on motion capture; the reason the generator replays only real motion.

**Context gestures (what the robot says, not just how it sounds)**
- Zhang et al., *Semantic Gesticulator*, SIGGRAPH 2024 ([arXiv 2405.09814](https://arxiv.org/abs/2405.09814)). Gesture
  tags written inline at the trigger word, snapped to the nearest beat and placed slightly ahead of the word.
- Torshizi et al., *Large Language Models for Virtual Human Gesture Selection*, AAMAS 2025
  ([arXiv 2503.14408](https://arxiv.org/abs/2503.14408)). A closed list of gestures with examples in the prompt
  instead of a bare instruction.
- Chen et al., *Real-Time Synchronized Interaction Framework for Emotion-Aware Humanoid Robots*, 2026
  ([arXiv 2601.17287](https://arxiv.org/abs/2601.17287)). Mood shown through motion *style* (size, speed).

**Conversation**
- Ekstedt and Skantze, *Voice Activity Projection*, Interspeech 2022 ([arXiv 2205.09812](https://arxiv.org/abs/2205.09812)).
  Benchmarked as a learned way to tell a real interruption from "mm-hm" during barge-in.
