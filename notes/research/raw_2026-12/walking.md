# Walking while gesturing on the Booster K1: velocity-commanded locomotion + upper-body reference, natural gait, social navigation

> NOTE TO COORDINATOR: this session was in plan mode, so these notes could only be written to this plan file. They are meant for
> `/tmp/claude-1000/s/785428110345/scratchpad/research_notes/K1 vision walking and personality/walking.md` (copy verbatim).
>
> Source-confidence convention: items marked **[verified]** were read in this session (abstract, HTML, README or model card).
> Items marked **[prior knowledge]** come from the researcher's background knowledge with a URL not re-opened in this session:
> treat them as likely but re-check before quoting numbers or licenses.

## 1. Decoupled / whole-body policies taking a velocity command plus upper-body targets

### Takeaway
There are two families. (a) **Decoupled velocity controllers**: an RL leg policy that observes a velocity command plus the current or commanded arm pose, with arms on PD or IK (HOMIE, AMO, FALCON, HugWBC, ULC, Mobile-TeleVision). (b) **General motion trackers**: one policy tracks a whole-body reference; locomotion comes from a root-velocity / kinematic-planner reference (ExBody/ExBody2, OmniH2O, HOVER, BeyondMimic, GMT, TWIST, SONIC). For the K1 the most important finds are that **FALCON's public repo already has Booster T1 training commands**, **Booster's own `booster_train` ports BeyondMimic to the K1 (Isaac Lab)**, and a community **SONIC-K1** tracker for the 22-DoF K1 exists (weights CC BY-NC). Nothing found is a ready velocity + gesture controller for the K1 in mjlab.

### Cited Findings

**Decoupled / velocity-plus-arms controllers**
- **HOMIE** (RSS 2025, arXiv 2502.13013): exoskeleton-cockpit teleop plus a loco-manipulation policy trained in a decoupled pipeline (upper-body policy, lower-body policy, delta-command policy); RL drives legs, PD drives waist yaw and arms; height 0.30–0.75 m, yaw ±2.62 rad. Official code OpenHomie is under a **non-commercial license**; its 2026 news says a "homie v2" RL policy lives in NVlabs GR00T-WholeBodyControl and recommends SONIC instead. **[verified]** — [OpenHomie GitHub](https://github.com/InternRobotics/OpenHomie); [ULC comparison, arXiv 2507.06905](https://arxiv.org/html/2507.06905)
- **FALCON** (L4DC 2026 oral, arXiv 2505.06776): dual-agent RL, lower-body locomotion agent + upper-body manipulation agent trained jointly, adaptive force curriculum on the upper body; arm targets rely on mocap data. **Repo includes training commands for Unitree G1 and Booster T1.** **[verified]** — [LeCAR-Lab/FALCON](https://github.com/LeCAR-Lab/FALCON); [ULC, arXiv 2507.06905](https://arxiv.org/html/2507.06905). License of the repo not checked.
- **AMO** (RSS 2025, arXiv 2505.03738): hierarchical, trajectory optimization + RL control legs and waist, PD on arms; height 0.35–0.75 m, yaw ±2.62, pitch −0.52 to 1.57 rad; a motion adaptation module handles out-of-distribution commands; strongest velocity tracking among ULC's baselines but torso degrades under command jumps. **[verified via ULC]** — [arXiv 2505.03738](https://arxiv.org/abs/2505.03738); [ULC](https://arxiv.org/html/2507.06905). Code release/license **not checked** (G1).
- **HugWBC** (arXiv 2502.03206): one policy with task commands v_x, v_y, ω and behavior commands gait frequency (1.5–3.5 Hz), foot swing height (0.10–0.35 m), body height, body pitch, waist yaw; walking/jumping/standing in one policy. **Upper-body intervention training**: an indicator I(t) flips with p = 0.005/step; intervention targets are uniform noise in action space, re-sampled every 90 steps and linearly interpolated over the first 2/3 of the interval; a noise curriculum blends intervention and policy action, the blend α rising by 0.01 when velocity tracking is good; upper-body regularization rewards are masked during intervention; ablation compares uniform noise vs filtered AMASS targets vs none. Unitree H1 (19 DoF), IsaacGym, ~16 h on one RTX 4090; real-robot pitch/waist errors slightly above sim. Code/license not stated on the paper page. **[verified]** — [HugWBC arXiv HTML v3](https://arxiv.org/html/2502.03206v3); [project](https://hugwbc.github.io)
- **ULC** (arXiv 2507.06905): single policy tracking root velocity, root height (0.30–0.75 m), torso yaw/roll/pitch and both arms' joint positions; actions = PD targets ×0.25 plus a residual arm term. Tricks: sequential skill acquisition with an adaptive curriculum (velocity → height → torso + arms), **quintic interpolation of arm targets over 1.0 s**, **stochastic command delay (p = 0.5)**, random wrist mass 0–2 kg, a **center-of-mass tracking reward**. Removing the residual arm term hurt arm error the most. Unitree G1 (3-DoF waist). Code "available on the project website". ULC rates HOMIE/FALCON as moderate because they are decoupled and AMO/ULC best. **[verified]** — [ULC arXiv HTML](https://arxiv.org/html/2507.06905); [project](https://hellod035.github.io/ULC)
- **Mobile-TeleVision** (arXiv 2412.07773): upper body via IK + retargeting; **PMP (Predictive Motion Priors)**, a CVAE over upper-body motion, and the RL locomotion policy is conditioned on that upper-body motion representation (i.e., legs know what the arms are about to do). No code link on the abstract page. **[verified]** — [arXiv 2412.07773](https://arxiv.org/abs/2412.07773)
- NVIDIA's "Decoupled WBC" used with GR00T N1.5/N1.6: RL lower body, IK upper body, documented in GR00T-WholeBodyControl. **[verified]** — [GR00T-WholeBodyControl README](https://raw.githubusercontent.com/NVlabs/GR00T-WholeBodyControl/main/README.md)

**General motion trackers (locomotion via the reference)**
- **ExBody2** (arXiv 2412.13196): teacher–student whole-body tracking; curates the dataset to balance feasibility and diversity, stresses upper-body diversity for stability. ULC notes teacher–student can leave a teacher–student gap. **[verified]** — [ExBody2](https://arxiv.org/html/2412.13196v1)
- **ExBody** (RSS 2024, arXiv 2402.16796): the original "legs follow a root velocity command, upper body imitates mocap" design, Unitree H1, code at chengxuxin/expressive-humanoid. **[prior knowledge]** — [arXiv 2402.16796](https://arxiv.org/abs/2402.16796); [GitHub](https://github.com/chengxuxin/expressive-humanoid)
- **OmniH2O** (arXiv 2406.08858): mocap-based whole-body teleop/learning; ULC notes that training on big mocap sets can dilute learning of extreme motions. **[verified citation]** — [arXiv 2406.08858](https://arxiv.org/abs/2406.08858). Code at LeCAR-Lab/human2humanoid **[prior knowledge]**.
- **HOVER** (arXiv 2410.21229): one policy with a masked multi-mode command space (root velocity/height, joint angles, keypoints), distilled from a tracking teacher; NVlabs/HOVER on GitHub. **[prior knowledge for details]** — [arXiv 2410.21229](https://arxiv.org/abs/2410.21229)
- **SONIC / GEAR-SONIC** (arXiv 2511.07820): released 2026-02-19 with training code, C++/TensorRT deploy (`gear_sonic_deploy`), three **Unitree-G1-only** checkpoints, VR (PICO) teleop; a **kinematic planner** lets you pick a style (run, stealth, injured, kneeling, crawling) and steer with keyboard/gamepad with speed/height control, and the tracker follows it. Training needs Isaac Lab; data is Bones-SEED (G1-retargeted). **Code Apache-2.0; weights NVIDIA Open Model License (commercial use with attribution).** Sources disagree on whether full training code/dataset was out at first release. **[verified]** — [README](https://raw.githubusercontent.com/NVlabs/GR00T-WholeBodyControl/main/README.md); [HF model card](https://huggingface.co/nvidia/GEAR-SONIC); [arXiv 2511.07820](https://arxiv.org/html/2511.07820v2)
- **SONIC-K1** (community, ATR Lab): SONIC's universal-token tracker re-trained from scratch for the **22-DoF Booster K1** with PPO in Isaac Lab; 9,991 Bones-SEED clips retargeted to K1 with UMR (1,985 held out); K1 changes: joint maps, a head-tracking term, mass and push randomization. Policy input 1,220 values (10 future reference frames of joint pos/vel + anchor orientation + 720-value proprio history); 22 actions at 50 Hz, 200 Hz physics. 96.6% success at 40 ms simulated latency in MuJoCo; "tested on a real K1" but real videos/metrics pending. **No velocity-command interface.** Code Apache-2.0, **weights CC BY-NC 4.0**, robot model BSD-3. **[verified]** — [HF sonic-k1](https://huggingface.co/Kyry10/sonic-k1); code [github.com/Kyk0/sonic-k1](https://github.com/Kyk0/sonic-k1)
- **BeyondMimic** (arXiv 2508.08241): the tracking recipe mjlab's tracking task reproduces; Booster's **`booster_train`** adapts BeyondMimic motion tracking to the **K1** in Isaac Lab. **[verified for booster_train via search snippet; BeyondMimic ID prior knowledge]** — [BoosterRobotics/booster_train](https://github.com/BoosterRobotics/booster_train); [arXiv 2508.08241](https://arxiv.org/abs/2508.08241)
- **GMT** (General Motion Tracking, arXiv 2506.14770), **TWIST** (arXiv 2505.02833), **TWIST2**, **UniTracker**: general trackers / teleop systems on G1; GMT adds adaptive sampling + a mixture-of-experts. **[prior knowledge, not re-checked; TWIST2/UniTracker IDs not confirmed]** — [GMT](https://arxiv.org/abs/2506.14770); [TWIST](https://arxiv.org/abs/2505.02833)

**mjlab / Booster ecosystem**
- mjlab technical report (arXiv 2601.22074) ships reference velocity-tracking and motion-imitation tasks (e.g. `Mjlab-Velocity-Flat-Unitree-G1`). **[verified via search]** — [arXiv 2601.22074](https://arxiv.org/html/2601.22074)
- Unitree publishes `unitree_rl_mjlab`; IntelligentRoboticsLab/booster_mjlab is an mjlab integration for the K1 (the project's upstream). No public repo found combining mjlab + K1 + velocity-with-upper-body. **[verified via search]** — [unitree_rl_mjlab](https://github.com/unitreerobotics/unitree_rl_mjlab); [trendshift listing](https://trendshift.io/repositories/320019)
- **Booster Gym** (arXiv 2506.15132): Booster's open IsaacGym pipeline for the **T1**: DR over environment, robot (link mass, CoM) and actuators, observation noise, parallel-linkage (ankle) handling; zero-shot omnidirectional walking, push recovery, terrain; joint trajectories compared Isaac Gym vs MuJoCo vs real. **[verified]** — [arXiv 2506.15132](https://arxiv.org/html/2506.15132v1); [booster_gym](https://github.com/BoosterRobotics/booster_gym)
- "Learning Sim-to-Real Humanoid Locomotion in 15 Minutes" (arXiv 2512.01996): Booster T1, FastSAC/FastTD3 + strong DR. **[verified via search]** — [arXiv 2512.01996](https://arxiv.org/html/2512.01996v1)

### Inferences
- **Cheapest path in mjlab (reuses both existing tasks):** an ExBody/HugWBC-style task: the existing AMP velocity task for the legs (12 leg DoF + head maybe), observing the velocity command **plus the arm reference** (current + a few future frames, as Mobile-TeleVision/SONIC do); arms driven to the gesture reference (either policy-tracked with DeepMimic arm rewards, or PD-set "intervention" like HugWBC). Sample arm targets during training from the **BEAT2 gesture library** (in-distribution) mixed with HugWBC-style uniform noise for robustness; mask arm-regularization rewards while arms are overridden.
- **Alternative path:** extend the existing tracker (`y1r48dhc`) by compositing references: walking-mocap legs/root (AMASS/LAFAN1 via GMR, or a kinematic planner) + BEAT2 upper body, then train the same DeepMimic tracker on the composites. Precise, but needs a lower-body reference generator at runtime (SONIC's planner solves exactly this, but G1-only).
- K1 has **no waist**, so unlike G1 baselines (ULC, AMO, HOMIE use waist DoF to compensate) all arm-induced CoM/yaw disturbance must be absorbed by the legs; ULC's CoM-tracking reward and Mobile-TeleVision's "legs see the upcoming arm motion" are the most transferable ideas.
- FALCON's T1 support is the closest code to the K1 for a decoupled dual-agent design (Isaac-based; porting to mjlab means re-implementing rewards/curriculum, not importing).

### Gaps
- Licenses for FALCON, AMO, HOVER, GMT, TWIST/TWIST2, ExBody2 code not verified this session.
- No public result found on any decoupled velocity + arm policy running on a K1 or in mjlab.
- SONIC-K1 real-robot evidence is unpublished (pending videos).

## 2. Natural / stylized gait

### Takeaway
AMP (adversarial motion prior from mocap) remains the standard way to get human-like gait without hand-tuned gait rewards; Disney's characters (BDX, Olaf) instead imitate **artist-made gait cycles** with a heavily imitation-weighted reward plus thermal/impact terms, and Disney-style "Cosmo" uses AMP on an odd-mass small humanoid. Mocap walking for the K1 can come from AMASS/LAFAN1 via GMR.

### Cited Findings
- **Olaf** (Disney, arXiv 2512.16705): PPO, separate walking and standing policies; reward heavily weighted to imitating artist animation cycles (characteristic heel-toe walk); reward also includes **actuator thermal modeling** and **impact reduction**; big heavy head, small feet; legs/neck learned, show functions (arms, eyes, mouth) classically controlled (sources differ on exact split). **[verified]** — [arXiv 2512.16705](https://arxiv.org/html/2512.16705v1)
- **Cosmo / "Learning to Walk in Costume"** (arXiv 2509.05581): AMP + tailored DR + special rewards for an entertainment humanoid with a head of 16% of total mass and movement-restricting shells; stable standing and walking on hardware; no code. **[verified]** — [arXiv 2509.05581](https://arxiv.org/abs/2509.05581)
- **AMP** (Peng et al., arXiv 2104.02180): discriminator on state transitions vs mocap gives a style reward added to the task reward. **[prior knowledge]** — [arXiv 2104.02180](https://arxiv.org/abs/2104.02180)
- **Disney BDX** ("Design and Control of a Bipedal Robotic Character", RSS 2024, arXiv 2501.05204): separate RL policies per animation mode (walk, standing), conditioned on show/animation commands layered on top. **[prior knowledge]** — [arXiv 2501.05204](https://arxiv.org/abs/2501.05204)
- **HugWBC** gives explicit gait-frequency and swing-height commands (1.5–3.5 Hz, 0.10–0.35 m), an alternative to style via data. **[verified]** — [HugWBC](https://arxiv.org/html/2502.03206v3)
- **EMoG: Emotion-Modulated Gait Generation for Expressive Humanoid Locomotion** (arXiv 2609.14432) and **"Do You Have Freestyle? Expressive Humanoid Locomotion via Audio Control"** exist (titles only seen). **[title only]** — [EMoG](https://arxiv.org/pdf/2609.14432)
- Data: AMASS (non-commercial research license) and LAFAN1 (Ubisoft, CC BY-NC-ND 4.0) are the usual walking-mocap sources; GMR ("Retargeting Matters", arXiv 2510.02252) retargets them. **[prior knowledge]** — [LAFAN1](https://github.com/ubisoft/ubisoft-laforge-animation-dataset); [GMR](https://github.com/YanjieZe/GMR)

### Inferences
- Arm swing vs gesturing: give the AMP discriminator **legs + root only** (exclude arms) when arms follow gestures, so the style prior does not fight the gesture; when idle, either let a second AMP term include arms (natural counter-swing) or play a small swing from the gesture library. Masking arm terms is the same idea as HugWBC masking upper-body regularization during intervention.
- With no waist, K1 arm swing is the only counter-rotation for leg yaw moment; walking with arms held in a gesture may need slower gait / shorter steps (inference, not tested).
- Olaf's thermal reward is directly relevant to long conversational sessions on small motors.

### Gaps
- No source found that trains a small humanoid (~1 m) with AMP on adult human walking and reports naturalness ratings; scale mismatch (adult stride on 0.95 m robot) handled only via retargeting.

## 3. Gesturing while walking specifically

### Takeaway
No paper found that does co-speech gestures **during** RL walking on a real humanoid. Closest: SocialHumanoid (speech + affect → full-body motion, tracked by a whole-body controller, no locomotion stated), Mobile-TeleVision (legs conditioned on predicted upper-body motion), and HugWBC/ULC training tricks for arbitrary upper-body targets during locomotion.

### Cited Findings
- **SocialHumanoid** (arXiv 2609.33311): full-body motion from response speech + affect label in one forward pass per window, chained by motion-history conditioning, converted online to robot references and tracked by a whole-body controller; introduces AffectMoCap (4 h, 2 actors, speech + body + hands + emotion); real-robot long-horizon runs; abstract does not mention walking; project rex0191.github.io/SocialHumanoid. **[verified]** — [arXiv 2609.33311](https://arxiv.org/abs/2609.33311)
- Related co-speech-on-humanoid titles: WaveSync (arXiv 2606.16600), PhysDrift (arXiv 2606.19935); contents not read. **[title only]** — [WaveSync](https://arxiv.org/pdf/2606.16600); [PhysDrift](https://arxiv.org/pdf/2606.19935)
- Disturbance handling during locomotion: HugWBC random-target intervention with interpolation + α curriculum keyed to velocity tracking; ULC quintic arm interpolation over 1 s, random command delay, wrist-mass randomization, CoM reward, staged curriculum; supernumerary-limb paper uses a 4-phase arm-pose curriculum toward a forward reach. **[verified]** — [HugWBC](https://arxiv.org/html/2502.03206v3); [ULC](https://arxiv.org/html/2507.06905); [arXiv 2512.00077](https://arxiv.org/pdf/2512.00077)
- Mobile-TeleVision: locomotion policy conditioned on a CVAE upper-body motion prior (anticipation). **[verified]** — [arXiv 2412.07773](https://arxiv.org/abs/2412.07773)

### Inferences
- The project's streaming gesture generator already produces future frames, so the locomotion policy can observe the next ~0.2–0.5 s of arm targets (cheap version of PMP).
- Curriculum: start with standing + gestures (already solved), then add velocity with arms on library gestures, ramp gesture amplitude/speed when velocity tracking is good (HugWBC α rule).
- A semantic split is natural for a tutor: big iconic gestures while standing, smaller beat gestures while walking (product choice, not from literature).

### Gaps
- No real-robot evidence on how much BEAT2-scale arm motion destabilizes a 0.95 m walker.

## 4. Social navigation and approaching people

### Takeaway
Hall's zones (personal 0.45–1.2 m, social 1.2–3.6 m) still apply to small robots: people approached a 58 cm NAO to ~48 cm, i.e., human-sized personal space, not robot-scaled. Open stacks: ROS2 social layers (Ginés et al., social_navigation2), Nav2CAN with F-formation costmaps, ROS1 social_navigation_layers; CrowdNav / Social Force for learned/model-based crowd motion.

### Cited Findings
- Lehmann et al. 2020, NAO (58 cm) at eye level, 40 participants: mean approach distance **48 cm**, inside the human personal zone (45–120 cm) but outside a size-scaled zone (16–42 cm); robot gazed at people entering personal space and **leaned back** when they entered intimate space; lean-back often read as "unfriendly". **[verified]** — [arXiv 2009.01818](https://arxiv.org/abs/2009.01818)
- HRI approach work studies distance, direction and speed; people are more lenient with a norm-violating robot than a person; uncomfortable robot noise increases distance (maskable with background music); a 2025 paper argues proxemics models ignore speed, appearance, approach direction. **[verified via search snippets]** — [Aalborg study](https://vbn.aau.dk/files/406026348/3385121.pdf); [arXiv 2503.14931](https://www.arxiv.org/pdf/2503.14931)
- Ginés et al. (arXiv 2009.04770): open-source ROS2 Nav2 people filter + social layer with proxemic zones adapted to context / joint activity; code IntelligentRoboticsLabs/social_navigation2. **[verified]** — [arXiv 2009.04770](https://www.arxiv.org/pdf/2009.04770)
- Nav2CAN (Aalborg, IST 2023): Nav2 costmap plugins for social proxemics and **interaction proxemics for F-formations**, RGB-D; code release unconfirmed. **[verified]** — [Nav2CAN paper](https://vbn.aau.dk/ws/files/561057816/Nav2CAN_conference_paper.pdf)
- ROS1 `social_navigation_layers` (ProxemicLayer, PassingLayer), no ROS2 listing. **[verified]** — [ROS index](https://index.ros.org/p/social_navigation_layers/)
- CrowdNav (attention-based crowd RL, Chen et al. 2019) and Helbing's Social Force Model are the usual learned / model-based baselines. **[prior knowledge]** — [CrowdNav](https://github.com/vita-epfl/CrowdNav); [SFM arXiv cond-mat/9805244](https://arxiv.org/abs/cond-mat/9805244)

### Inferences
- Target stand-off for talking with a standing adult: ~1.0–1.2 m (edge of personal/social zone), stop farther (~1.5 m) for a seated student; the 0.95 m K1 looks up, so slightly more distance also eases head pitch (inference).
- Turning to face a speaker: head yaw first (fast, cheap), then body turn-in-place via angular-velocity command if the speaker stays > ~30–45° off-axis; this mirrors human gaze → head → body ordering (inference; no K1-specific study found). The K1 SDK's mic DOA can drive it.
- Approach from front-left/right at walking speed slowing near the goal is the commonly reported preference (Dautenhahn/Walters line of work) — **[prior knowledge, not verified this session]**.
- For a first version, a simple planner (goal pose = speaker position minus stand-off along the line of sight, velocity commands to the walking policy) is enough; Nav2 layers matter only once there are obstacles/crowds.

### Gaps
- No study found on proxemics for ~1 m humanoids specifically while they talk/gesture; F-formation joining by small humanoids not found.

## 5. Sim-to-real risks for small-humanoid walking and mitigations

### Takeaway
Main risks: actuator/latency mismatch, parallel-linkage ankles, contact/foot slip, mass/CoM errors, sensor noise, and motor heating over long sessions. Mitigations with evidence: broad DR (mass/CoM, actuators, observation noise), latency/command-delay randomization, push randomization, thermal and impact rewards, and checking joint trajectories in a second simulator.

### Cited Findings
- Booster Gym (T1): DR over environment, robot (link mass, CoM) and actuators, observation noise, explicit handling of parallel structures; zero-shot transfer; cross-sim (Isaac Gym vs MuJoCo vs real) joint comparisons. **[verified]** — [arXiv 2506.15132](https://arxiv.org/html/2506.15132v1)
- SONIC-K1: K1-specific randomized mass and pushes; evaluated with real-robot torque limits and latency in MuJoCo (96.6% at 40 ms). **[verified]** — [HF sonic-k1](https://huggingface.co/Kyry10/sonic-k1)
- ULC: stochastic command delay (p = 0.5), random end-effector mass 0–2 kg. **[verified]** — [ULC](https://arxiv.org/html/2507.06905)
- Olaf: thermal modeling and impact-reduction reward terms for hardware longevity. **[verified]** — [arXiv 2512.16705](https://arxiv.org/html/2512.16705v1)
- HugWBC: real errors slightly above sim, attributed to sensor noise and hardware wear. **[verified]** — [HugWBC](https://arxiv.org/html/2502.03206v3)
- Fast off-policy (FastSAC/FastTD3) + strong DR got T1 walking sim-to-real in ~15 min of training. **[verified via search]** — [arXiv 2512.01996](https://arxiv.org/html/2512.01996v1)

### Inferences
- The project already has the right levers (mjlab DR, `sim2sim` with obs delay and pushes); for walking add: foot friction/restitution randomization, ankle linkage model checks, arm-target randomization during walking, and a motor-temperature watch (Olaf-style penalty or just duty-cycle limits) for 10-minute tutoring sessions.
- Actuator networks are not used by any of the K1/T1 works found (all use DR + PD); likely unnecessary initially.

### Gaps
- No public K1-specific walking sim-to-real study (only T1 and the K1 tracker); K1 motor thermal limits not found.
