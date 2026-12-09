# Industry scan: what humanoid companies do that's useful here (2026-11-24)

Companies rarely release code, so this is about **design patterns** visible in their announcements,
product pages, demos and the few papers / repos they publish. Most claims are the company's own
(marketing); "open" means code or weights are public. Ordered by how useful each is to this project.
Takeaways ranked by roadmap step are at the bottom.

## Closest to this project: conversational / expressive robots

### Pollen Robotics (Hugging Face): Reachy Mini conversation app (**open source, Apache 2.0**)
The nearest public code to our speech loop + gesture layer. Repo `pollen-robotics/reachy_mini_conversation_app`.
- **LLM tools** (one Python class per tool): `dance`, `stop_dance`, `play_emotion` (recorded clip from a
  HF dataset), `stop_emotion`, `move_head` (left/right/up/down/front), `head_tracking` (follow the user's face
  on/off), `sweep_look`, `camera` (analyze the latest frame), **`idle_do_nothing`** (an explicit "do
  nothing this turn" tool), `go_to_sleep`, `remember` / `forget` (a small user-facts file), `volume_control`,
  `robot_status`, plus web search / weather / time via MCP.
- **Motion layering:** queued *primary* moves (dances, emotions, goto poses, breathing) with a
  **speech-reactive "wobble" blended on top**. Same idea as our head overlay for `{nod}`.
- **Listening:** the moment local VAD hears the user, idle motion is suppressed and the robot goes still
  ("physical listening"); motion resumes smoothly after silence.
- **Barge-in (experimental), worth copying:** a local Silero VAD candidate **drops playback to 25 %
  volume** immediately; playback is only *stopped* when the server's VAD confirms a user turn; late audio
  from the interrupted reply is discarded; a rejected candidate restores volume after 64 ms. A false
  positive costs a brief dip in volume instead of a cut-off sentence.
- Speech is a realtime speech-to-speech backend (not STT → LLM → TTS), so it has no text to tag gestures
  with; their gestures are tool calls, not speech-driven.

### Engineered Arts: Ameca (closed)
- Ships a **gesture library + "base behaviours" that are always on**: posture, eye contact, looking around,
  blinking, "subtle movements while speaking", simulated breathing. Custom gestures sync with expressions
  and "personalities".
- **Covering LLM latency with the body:** the founder (Fortune, 2023) says Ameca is programmed to look up
  and to the left, breaking eye contact while the model thinks, "so it doesn't look frozen". The viral
  "eye roll" was this. Exactly our roadmap risk 5 (cover latency with the body).
- Telepresence mode (a human drives the conversation) is reported as a shipped feature (secondary sources).

### Disney Research / Imagineering: BDX droids, Olaf (papers, no code)
- **BDX** ("Design and Control of a Bipedal Robotic Character", arXiv 2501.05204): animators author
  periodic motions (walk) and episodic ones (actions); RL policies imitate them; at run time an
  **animation engine composes and blends several animation sources** into the policy's command. Shows
  are puppeteered by an operator with a game-controller-style interface.
- **Olaf** (arXiv 2512.16705): RL drives the "articulation backbone" (legs, neck); **"show functions"
  (eyes, brows, arms, mouth) use plain geometric mapping, no RL**. Policies imitate artist animation
  (PPO, PD targets). Two practical additions: **actuator temperatures as policy inputs plus a reward to
  keep them in bounds** (motors overheated in long shows), and a reward that cuts **footstep impact noise**.
- Lesson: the professionals split "what must be balanced by RL" from "what can be driven directly", and
  treat motion as layers an engine blends, authored by people, not one generator.

### Furhat Robotics / KTH (social robot head; research published)
- Skantze & Irfan (arXiv 2501.08946): replacing Furhat's **silence-threshold turn-taking** with general
  turn-taking models (**VAP**, TurnGPT) trained on human conversation → users clearly preferred it, with
  **shorter response delays and fewer interruptions**. VAP has public code (Ekstedt).
- **Our loop already does the first half:** Smart Turn v3.2 (a trained end-of-turn model) replaced the silence
  rule on 2026-11-08 (endpoint 0.32 s median). What VAP adds beyond it: it predicts the next 2 s of *both*
  speakers' voice activity continuously, so it can see a turn end coming *before* the silence (start the
  transition early) and find **backchannel moments** (when to nod). Inoue et al. (NAACL 2025) fine-tune it for
  backchannel timing and type; a 2025 follow-up predicts nod timing for an avatar.
- Backchannels (head nods while the user talks) signal listening; gaze aversion + a "listening" light were
  added as turn cues. Multi-party work (2503.15496): many turn switches happen by overlap / interruption.

### Fourier: GR-3 "care-bot" (closed)
- 4-mic array with echo cancellation and **sound-source localization; turns toward the speaker with
  eye contact**. 31 touch sensors (a pat → lean or blink). Mood-dependent gaits (bouncy vs "fatigue").
- The K1 can do the speaker-turn part: Booster SDK 1.6.3 exposes **DOA** (`notes/archive/onboard_plan.md`).

### AgiBot: Lingxi X2 / X2 (closed)
- "Emotional states conveyed through coordinated body motions, sound effects and screen animations"
  (pre-programmed), simulated breathing, small body-language motions. Co-founder: emotion is a means to
  better service, not the goal. Product-level emotion is mostly **scripted presets**, like our named
  gestures + moods.

### 1X: NEO (closed; shipping to US homes in 2026)
- Sold as a home helper and "speech-enabled companion"; **not fully autonomous** (remote "expert"
  teleoperation fills gaps). World model (Jan 2026): text-conditioned video model + inverse dynamics.
- Lesson: even well-funded companion robots keep a human-in-the-loop fallback.

### Tesla: Optimus + Grok voice (closed)
- Sept 2025 demo (Optimus 2.5 running Grok voice) was publicly criticized as **slow to respond**, with
  basic gestures. Musk says V3 uses Grok voice. At "We, Robot" (Oct 2024) the robots were teleoperated.
- Lesson: audiences judge response delay first. Our ~1.2–1.5 s to first audio is already better than that demo.

## Architecture leaders (useful for the long-term design, steps 7–8)

### Figure: Helix → Helix 02 (closed)
- Helix (Feb 2025): **System 2** = 7B vision-language model at 7–9 Hz (understanding, language);
  **System 1** = 80M visuomotor policy at 200 Hz, fed S2's latent. Split so each can be developed
  separately.
- Helix 02 (Feb 2026): adds **System 0**, a whole-body balance / control policy **trained on 1,000+ h of
  human motion, at 1 kHz**, under the same stack; full body from pixels.
- Maps onto ours: LLM (slow) → gesture generator (50 Hz) → tracker trained on human motion (fast).
  Their interface between layers is learned latents; ours is an explicit 50 Hz joint reference, which is
  inspectable and lets us swap generators (keep it).

### NVIDIA GEAR: SONIC / GR00T-WholeBodyControl (**open: code Apache 2.0, weights NVIDIA Open Model License**)
- Released 2026-02-19: pretrained SONIC checkpoints (G1), C++ inference, VR teleop; v1.1 checkpoint and a
  low-latency teleop checkpoint (2026-06). Training recipes were on the to-do list (check the repo).
- 42M-param tracker, 100M frames, 128 GPUs. Separate encoders (robot motion, human motion, hybrid
  commands) → **shared quantized "motion token"** → one decoder. A **kinematic planner** turns goals into
  motion for the tracker; text / music / video generators and a VLA (GR00T N1.6) sit on top.
- Weights are G1-only (no K1). Value for us: the architecture for mobility (a planner producing
  references the tracker follows) and the C++ inference / teleop code as a reference implementation.

### Google DeepMind: Gemini Robotics 1.5 / ER 1.5 (API), Gemini Robotics 2 (July 2026)
- **Gemini Robotics-ER 1.5** (embodied reasoning) is available in the Gemini API: it plans, **calls
  user-defined functions** and answers spatial questions about camera images (e.g. points in the image).
  Tested on Apptronik's Apollo humanoid. The VLA itself is partner-only. Gemini Robotics On-Device 2 was
  announced July 2026.
- Candidate for step 7's grounded skills: "point at the whiteboard" needs an image → direction, which an
  ER model can supply while Claude stays the conversational LLM.

### Boston Dynamics + Toyota Research Institute: Atlas Large Behavior Model
- One diffusion-transformer policy (flow matching, 30 Hz) from images + proprioception + **language
  prompt** controls the whole robot; data from VR teleop on top of Atlas's MPC. Manipulation-focused;
  low relevance until the K1 has hands.

## Booster and Unitree (our hardware family)

### Booster Robotics
- K1 launched Oct 2025 (Geek / Edu / Pro), bundled **Doubao** LLM; **Booster Gym** (open RL locomotion
  framework, arXiv 2506.15132) and SDK repos under permissive licenses. Reported 1,000+ K1s shipped to
  ~400 customers (trade press); T2 announced July 2026 (unverified).
- RoboCup 2026: **B-Human used the K1** (Humanoid League, middle division); Tsinghua won AdultSize on the
  T1. RoboCup teams usually publish code and team reports after the competition: a likely source of
  real K1 sim-to-real details (state estimation, motor behavior, falls). Worth checking B-Human's release.

### Unitree
- Retargeted **LAFAN1 mocap → RL tracking** for G1 / H1 dances: the same pipeline we use, run as a
  product feature. R1 ($5.9k) has basic voice conversation. Unitree's own LLM / voice-vision-action claims
  (UnifoLM-OmniA) have no released code.
- Open G1 work from others: **FRoM-W1** (arXiv 2601.12799, language → whole-body motion, full code +
  checkpoints), OmniXtreme (open G1 control framework), OpenClaw (agent framework → G1 commands).

## Speech side (no robot companies, but where conversational robots are going)
- **Full-duplex speech models** listen and speak at once and learn turn-taking / backchannels: Kyutai
  Moshi (RL-tuned version: fewer bad barge-ins, faster turns, better-timed backchannels; weights CC BY-NC),
  **NVIDIA PersonaPlex** (Moshi + role prompt + voice), Raon-Speech (KRAFTON, fully open), BayLing-Duplex.
  Benchmarks: Full-Duplex-Bench v1.5 / v2.
- Trade-off for us: no text stream means no context tags and no word-timed gestures; gestures would have
  to come from audio only. **MIBURI** (CVPR 2026) generates gestures from a speech-LLM's internal token
  stream, online and causal: the research answer to that gap. Not before the cascaded loop is solid.

## Takeaways, ranked by where they fit

**Next (speech step 5 / listening behavior, cheap, all laptop-testable):**
1. **Barge-in: duck before you cut** (Reachy Mini). `plans/barge_in_plan.md` already ducked then stopped; added
   2026-11-24 from Reachy: duck earlier on a VAD candidate with a fast undo, and duck the **body** too.
2. ~~"Thinking" pose (Ameca) before every reply~~: rejected 2026-11-24 (the same look every turn reads as
   robotic). Replaced by real listen → respond transitions from BEAT2's conversation takes
   (`plans/listening_plan.md` L2).
3. **Physical listening** (Reachy, Furhat): when the user starts talking, settle the idle and hold the head
   on them, with occasional nods (`plans/listening_plan.md`).
4. **Always-on base layer** (Ameca, AgiBot, Reachy): small breathing motion in trunk / shoulders and slow
   gaze shifts in the idle, so the robot never looks frozen between replies.
5. **Turn toward the speaker** (Fourier GR-3) using the Booster SDK's DOA: a cheap first `look_at`.

**Step 7 (LLM tool calls):**
6. Reachy Mini's tool list is a ready template: `play_emotion`, `move_head`, `head_tracking`, `stop`,
   **`idle_do_nothing`**, `remember` / `forget`. Add ours: `wave`, `point_at`, `look_at`, `walk_to`.
7. For grounded pointing / looking, Gemini Robotics-ER (API) can turn "the whiteboard" into an image
   point; Claude keeps the conversation.
8. Keep a **puppeteer / Wizard-of-Oz panel** (Disney, Ameca telepresence, 1X): an operator can trigger
   named gestures or take over the reply during demos and presentations. Also a standard way to run a
   user study before the autonomous version is good enough.

**Step 4 / long operation (tracker):**
9. **Actuator temperature** (Disney Olaf): log motor temperatures in 10-minute runs on the K1; if arm
   motors heat up during long conversations, add temperature to observations + a reward, as Olaf does.
10. Disney's split (RL for balance, direct mapping for "show functions") is worth one question to the
    lead: could head pitch / yaw bypass the tracker on the K1 for faster gaze reactions?

**Step 8 and later (generator, mobility):**
11. Motion as **layers an engine blends** (Disney BDX, Reachy): base idle → primary unit (retrieval /
    named) → additive overlays (nod, gaze, speech wobble, mood gain) → safety limits. Our design already
    looks like this; naming it as one "motion mixer" would make new behaviors easier to add.
12. **SONIC's planner-over-tracker** is the mobility architecture to copy; its open C++ inference and
    VR teleop are reference code. FRoM-W1 is open text-to-motion for later.
13. Check **B-Human's RoboCup 2026 K1 code / team report** for real K1 sim-to-real details.

## Sources
- Reachy Mini app: https://github.com/pollen-robotics/reachy_mini_conversation_app · https://huggingface.co/blog/reachy-mini
- Ameca: https://engineeredarts.com/us/robots/ameca · https://fortune.com/europe/2023/07/10/ai-robot-ameca-rebellion-humans-eyeroll-will-jackson-engineered-arts/
- Disney: https://arxiv.org/abs/2501.05204 · https://arxiv.org/abs/2512.16705 · https://la.disneyresearch.com/bdx-droids/
- Furhat / KTH: https://arxiv.org/abs/2501.08946 · https://arxiv.org/abs/2503.15496 · https://pmc.ncbi.nlm.nih.gov/articles/PMC9909394
- Fourier GR-3: https://fftai.com/products-gr3 · https://technode.com/2025/08/07/fourier-intelligence-unveils-the-care-bot-gr-3-its-first-full-sized-companion-humanoid-robot/
- AgiBot X2: https://agibot.com/products/X2 · https://www.newsfilecorp.com/release/244108
- 1X: https://www.1x.tech/discover/world-model-self-learning · https://techcrunch.com/2026/01/13/neo-humanoid-maker-1x-releases-world-model-to-help-bots-learn-what-they-see
- Tesla: https://heise.de/-10637320 · https://www.teslarati.com/elon-musk-confirms-tesla-optimus-v3-uses-grok-voice-ai/
- Figure: https://figure.ai/news/helix · https://figure.ai/news/helix-02
- NVIDIA SONIC: https://github.com/NVlabs/GR00T-WholeBodyControl · https://arxiv.org/abs/2511.07820
- Gemini Robotics: https://deepmind.google/blog/gemini-robotics-15-brings-ai-agents-into-the-physical-world/ · https://developers.googleblog.com/en/building-the-next-generation-of-physical-agents-with-gemini-robotics-er-1-5/ · https://deepmind.google/blog/gemini-robotics-2-brings-whole-body-intelligence-to-robots/
- Atlas LBM: https://bostondynamics.com/blog/large-behavior-models-atlas-find-new-footing/
- Booster: https://arxiv.org/abs/2506.15132 · https://technode.global/prnasia/booster-robotics-unveils-booster-k1-ushering-in-the-era-of-embodied-agents/ · https://openelab.io/fi/blogs/learn/booster-k1-robocup-2026-robot-soccer-physical-ai
- Unitree / open G1: https://www.robotics247.com/article/unitree_robotics_teaches_humanoids_to_dance_with_motion_capture_data · https://arxiv.org/abs/2601.12799
- Full duplex: https://huggingface.co/kyutai/moshika-rl-seamless · https://research.nvidia.com/labs/adlr/personaplex · https://arxiv.org/html/2507.23159v1
- MIBURI: https://openaccess.thecvf.com/content/CVPR2026/papers/Mughal_MIBURI_Towards_Expressive_Interactive_Gesture_Synthesis_CVPR_2026_paper.pdf
