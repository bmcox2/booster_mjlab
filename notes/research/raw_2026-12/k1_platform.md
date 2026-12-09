# K1 platform: vision and walking (research notes)

Note: plan mode was active, so these notes are in this plan file and not at the requested scratchpad path
(`/tmp/claude-1000/s/785428110345/scratchpad/research_notes/K1 vision walking and personality/k1_platform.md`).
Copy them there when edits are allowed.

Source key: "Manual V1.0" = Booster's K1 Instruction Manual V1.0 (Feishu wiki, printed 25.07.25, covers firmware below V1.6), mirrored as a PDF at
https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf. The V1.6+ manual
(https://booster.feishu.cn/wiki/E3q5wF5SnitXZgkY18Uc8odBnXb) redirects to a Feishu login for automated fetches and could not be read.
"Project log" = this repo's `notes/archive/log_2026-11.md` (2026-11-12 robot session, first-hand probe of the club's K1).

## 1. Which camera does the K1 have, and how do developers get frames?

### Takeaway
The stock K1 almost certainly does **not** carry an Intel RealSense. Early K1s (Manual V1.0) shipped a **Stereolabs ZED** with the ZED ROS 2 wrapper autostarted; 2026 units are described as a **D-Robotics wide-angle stereo module (544×488, 105°×94° FOV)**. The club's own K1 reports `Camera: BoosterMipi`, which matches the MIPI stereo module. The `head_realsense_rgb_link` in the MuJoCo model is most likely a leftover name. Frames come in over ROS 2. Official topic names for the new camera were not found.

### Cited Findings
- Manual V1.0: "The head has 2 DoFs ... It contains a depth camera and microphone array"; spec table lists Camera = "Depth Camera" — [Manual V1.0 PDF mirror](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Manual V1.0, "Visual Interface": "K1 adopts Zed as perception sensor. Zed ROS wrapper node will be launched automatically when robot is powered on. Info related to published topics and services can be found here https://www.stereolabs.com/docs/ros2/zed-node" — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Ruhrbot Devils HSL spec sheet (dated 2026-01-31, two unmodified K1s): "Vision: Wide Angle Stereo Camera Module - D-Robotics - Resolution: 544 * 488, FOV: 105° * 94°"; "Audio Input: Circular 6-microphone array (integrated in head)"; "IMU: 9-DoF IMU - HiPNUC HI13R4N"; "Storage: 512 GB NVMe SSD"; "Bus: CAN bus for actuators and sensors" — [Ruhrbot Devils specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_Ruhrbot_Devils-specs-697e834b1f8bd.pdf)
- Berlin United HSL spec (unmodified K1, data "taken from the documentation of the manufacturer", which is the V1.6+ Feishu manual): "Camera: Stereo RGB-D (passive)"; sensor types "not disclosed by the manufacturer" — [Berlin United specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_Berlin_United-specs-697e8f3f75422.pdf)
- HULKs HSL spec: "Sensors: 9-axis IMU, Microphone Array, Depth Camera" — [HULKs specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_HULKs-specs-697b8df814354.pdf)
- The club's K1 (probed 2026-11-12): `/opt/booster/perception_info.yaml` lists only `Camera: BoosterMipi` — Project log, `notes/archive/log_2026-11.md` ("Robot facts for the onboard work")
- HULKs' architecture figure shows "Depth Image" and "Booster low_state" on the ROS side, bridged to their zenoh framework, so depth images are published as ROS 2 data on the K1 — [HULKs TDP 2026](https://hsl.robocup.org/wp-content/uploads/2026/03/HULKs-tdp-697b8df814811.pdf)
- Manual V1.0: from v1.0.5.0, upgrades are command-line (`booster-cli upgrade`), and "the motion control board and the perception board must be upgraded individually" — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- A third-party Rust crate for Booster robots (`booster_sdk` 0.1.0, publisher not shown) lists a "video stream" subscription among its channels — [docs.rs booster_sdk loco.rs](https://docs.rs/crate/booster_sdk/0.1.0/source/src/client/loco.rs)

### Inferences
- The K1's camera changed during 2025: ZED at first (Manual V1.0, mid-2025), then a D-Robotics MIPI stereo module ("BoosterMipi") on current units. The club's robot is the newer kind. So the Stereolabs `zed-node` topic names in Manual V1.0 probably do **not** apply.
- The MuJoCo link name `head_realsense_rgb_link` likely comes from a T1/B1-era asset template. Don't size the vision plan around RealSense specs (D435i/D455 FOV, active IR depth).
- 544×488 per eye with a 105°×94° FOV is low resolution and wide-angle. It is fine for detecting a person or face at conversational range (1–3 m). It is weak for fine detail at a distance. "Passive" stereo means depth gets poor on textureless surfaces (plain walls) and in low light.
- The "perception board" and the internal `usb_eth0` (192.168.127.101) on the club's robot hint that the camera may sit on a separate D-Robotics perception board, not directly on the Orin. Unconfirmed. If true, frames reach the Orin over the internal network as ROS 2 topics, not as `/dev/video*`.
- First thing to do on the robot: `ros2 topic list | grep -i -E "image|camera|depth|stereo"`, `ros2 topic hz <topic>`, `ls /dev/video*`, `cat /opt/booster/perception_info.yaml`, and `ls /opt/booster/` for a perception service.

### Gaps
- Exact ROS 2 topic names, encodings, frame rates and depth range of the D-Robotics / "BoosterMipi" camera: not found. The V1.6+ manual (Feishu) needs a login.
- Whether a single RGB (non-depth) stream is exposed, and its latency.
- Whether the Geek / Edu / Pro variants differ in camera. Only compute was found to differ (see section 5). No source listed different cameras per variant.
- No official Booster vision examples (person tracking, detection) were found on GitHub.
- A search-engine summary of the HSL spec sheets quoted one unnamed team as "Intel Realsense D455 (current prototype), Zed 2i (for competition)" and another as "2 cameras (stock Booster K1, not ZED 2i)". The source PDFs were not identified or opened, so these are unverified. They read like team add-ons or prototypes, not the stock camera.

## 2. Booster SDK locomotion API: modes, Move, head, arms; arms while walking?

### Takeaway
The documented high-level RPC API covers mode changes, `Move(vx, vy, vyaw)`, `RotateHead(pitch, yaw)`, and canned arm actions (`WaveHand`, `Handshake`) that run **inside Walking mode**. Two mechanisms look relevant to "gesture while Booster walks", but **neither is documented well enough to rely on yet**:
1. the per-joint `weight` field in the low-level `MotorCmd`, documented as blending user commands with the internal controller's commands outside Custom mode;
2. an undocumented `UpperBodyCustomControl` RPC (API id 2030) seen in a third-party SDK port.

Both need testing on a stand.

### Cited Findings
- Modes, from Manual V1.0 `ChangeMode(RobotMode)` (>= v1.0.0): `kDamping = 0` (safety, highest priority), `kPrepare = 1` ("can enter the walking mode only after entering the preparation mode"), `kWalking = 2` (forward/backward/turn commands), `kCustom = 3` ("accepts user-defined joint instruction movements"). `GetMode` exists from v1.2.0.2 — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- `Move(float vx, float vy, float vyaw)` (>= v1.0.0): m/s and rad/s, forward / left / counter-clockwise positive. "There are different ranges for different gaits". "Adjustments are recommended" when |vx| > 0.5, |vy| > 0.5, |vyaw| > 1. Out-of-range values are clamped — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- `RotateHead(float pitch, float yaw)` (>= v1.0.0): pitch −0.3 to 1 rad (down positive), yaw −0.785 to 0.785 rad (left positive), "maximum speed of head rotation is 20 rad/s" — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- `WaveHand(HandAction)` (>= v1.0.2) "perform a wave action or stop waving in walk mode". `Handshake(HandAction)` (>= v1.0.6.0) also "in walk mode" (kHandOpen start / kHandClose stop). `GetFrameTransform(src, dst)` (>= v1.0.5.0) over kBody, kHead, kLeftHand, kRightHand, kLeftFoot, kRightFoot — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- RPC error codes: 100 timeout, 400 bad request, 500 internal, 501 refused, 502 "state transition failed" (illegal transition, or a previous one still in progress) — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Low level (DDS pub/sub): `rt/low_state` (IMU rpy / gyro / acc; `motor_state_parallel` and `motor_state_serial` with q, dq, ddq, tau_est). `rt/joint_ctrl` publishes `LowCmd{cmd_type: PARALLEL|SERIAL, motor_cmd[]}` with `MotorCmd{q, dq, tau, kp, kd, weight}`. Others: `rt/fall_down` (IS_READY / IS_FALLING / HAS_FALLEN / IS_GETTING_UP + `is_recovery_available`, >= v1.2.0.2), `rt/button_event`, `rt/remote_controller_state`, `rt/tf` (ROS 2 only) — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- **`weight` field**, quoted from Manual V1.0: "Weight, range [0, 1], specify the proportion of user set motor cmd is mixed with the original cmd sent by the internal controller, which is usually used for gradually move to a user custom motor state from internal controller controlled motor state. Weight 0 means fully controlled by internal controller, weight 1 means fully controlled by user sent cmds. This parameter is not working in custom mode, as in custom mode, internal controller will send no motor cmds." — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- **This conflicts** with the same manual's warning: "the low level publish interface will only take effect when the robot is in custom mode" — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- The club's `booster_deploy` (local fork, `~/projects/booster_deploy`, remote `anatulya/booster_deploy`) talks to Booster over ROS 2 (`booster_interface.msg` LowState / LowCmd / MotorCmd, `RpcService`). It uses Loco RPC ids `ChangeMode = 2000` and `GetStatus = 2018` with modes kDamping 0 / kWalking 2 / kCustom 3, sends `CMD_TYPE_SERIAL`, and sets every `motor_cmd[i].weight = 0.0` at construction — local file `booster_deploy/controllers/booster_robot_controller.py` (lines 22–30, 270–281)
- Third-party Rust port `booster_sdk` 0.1.0 lists more Loco APIs not in Manual V1.0: `UpperBodyCustomControl(start: bool)`, `EnterWbcGait` / `ExitWbcGait`, `MoveHandEndEffector` (+ `_with_aux`, `_v2`), `MoveDualHandEndEffector`, `SwitchHandEndEffectorControlMode`, `ResetOdometry`, `GetUp` / `LieDown` / `GetUpWithMode`, `VisualKick`, `Dance` / `WholeBodyDance`, `PlaySound`, `ZeroTorqueDrag`, `RecordTrajectory` / `ReplayTrajectory`, `Load/Activate/UnloadCustomTrainedTraj` — [docs.rs booster_sdk loco.rs](https://docs.rs/crate/booster_sdk/0.1.0/source/src/client/loco.rs)
- The same crate's type file gives `UpperBodyCustomControl` API id **2030** (`WholeBodyDance` 2029, `ResetOdometry` 2031) — [docs.rs booster_sdk b1.rs (via search)](https://docs.rs/crate/booster_sdk/0.1.0/source/src/types/b1.rs)
- Unofficial guides (roboticscenter.ai) claim arm joint control needs CUSTOM mode, which bypasses the walking controller and needs a lifting fixture. They also claim head control does not need CUSTOM mode. Their API names (`BoosterClient`, `send_head_command`) don't match the official SDK, so treat them as low-reliability — [roboticscenter.ai K1 wiki](https://www.roboticscenter.ai/wiki/booster-k1)
- The official SDK repo README covers only the B1 examples (`b1_loco_example_client`), Ubuntu 22.04 aarch64/x86_64, Fast-DDS, and Python via the separate `booster_robotics_sdk_python` package. It has no API reference — [BoosterRobotics/booster_robotics_sdk](https://github.com/BoosterRobotics/booster_robotics_sdk)

### Inferences
- **Path A (cheapest, already supported):** stay in Walking mode. Call `Move()` for walking and `RotateHead()` for gaze/person tracking. Head tracking in Walking mode looks officially supported, since `RotateHead` is a plain high-level call. Arms are then limited to Booster's canned WaveHand / Handshake.
- **Path B (blend):** stay in Walking mode and publish `rt/joint_ctrl` with `weight = 1` on arm (and head) joints only and `weight = 0` on legs. If this works as Manual V1.0's `weight` text says, the gesture policy (or the reference arm angles directly) drives the arms while Booster's walker drives the legs. Two risks. First, the "only takes effect in custom mode" note may win. Second, Booster's walking policy observes the arm joints (see section 3: its K1 walk policy covers arms), so arm motion it didn't expect could unsettle the gait. Test on the gantry first: in Walking mode, standing still, publish one arm joint with weight ramped 0→1.
- **Path C (UpperBodyCustomControl):** the name strongly suggests exactly "user controls the upper body while the locomotion controller keeps the legs". Its parameters and firmware/robot support (K1 vs T1) are undocumented. Check the installed Python SDK on the robot: `python3 -c "import booster_robotics_sdk_python as b; print([n for n in dir(b.B1LocoClient) if 'Upper' in n or 'Wbc' in n])"`.
- **Path D (own policy):** a walking + gesture policy run in Custom mode via `booster_deploy` (the ExBody2-style milestone in `notes/reference/papers.md`). This takes the most work, but it is the only path where one policy knows about both.

### Gaps
- Official documentation of `UpperBodyCustomControl`, `EnterWbcGait`, and whether `weight` blending works in Walking mode on K1 firmware v1.6+: not found (V1.6 manual login-walled).
- Per-gait speed ranges for `Move()`: the spec table's "Walking Speed" / "Turning Speed" cells are blank in Manual V1.0.
- Whether Booster's Walking controller tolerates arms held in non-default poses (e.g., carrying an object) was not documented.

## 3. Booster Gym / booster_train / booster_deploy: walking sim-to-real recipe

### Takeaway
Booster Gym (arXiv 2506.15132) is an Isaac Gym, **T1-only** legged-walking recipe: 47-dim proprioceptive actor, 12 leg actions, 50 Hz, standard domain randomization. K1 support moved to **booster_train** (Isaac Lab, BeyondMimic tracking for T2/T1/K1) and **booster_deploy**. booster_deploy already ships a **K1 walking task** whose policy controls **arms + legs (20 joints)**.

### Cited Findings
- Booster Gym validates only on the Booster T1. Actor obs: commands 3, gait cycle cos/sin 2, gravity 3, base angular velocity 3, joint pos 12, joint vel 12, previous action 12 (= 47). Critic adds mass, CoM, base lin vel, base height, push force/torque. Action = 12 joint position offsets from the default pose; PD with zero velocity target; policy at 50 Hz — [Booster Gym paper (HTML)](https://arxiv.org/html/2506.15132v1)
- Rewards include survival 0.025, xy velocity tracking 1.0, yaw 0.5, feet swing 3.0, base height −20, orientation −5, action rate −1.0, torque tiredness −1e-2, feet slip / yaw / roll / distance. DR: link mass and CoM, observation noise, joint stiffness / damping / friction, latency 0–20 ms, terrains, contact friction / compliance / restitution, kicks / pushes — [Booster Gym paper](https://arxiv.org/html/2506.15132v1)
- Real-robot results (T1): omnidirectional walking at the tested 0.5 m/s forward; grass, stone, soil, asphalt, concrete, tile, 10° slope; recovers from a 10 kg weight dropped from 1 m; round-trip command latency 9–12 ms; inference < 1 ms on the onboard CPU; JIT model; serial→parallel ankle conversion via transposed Jacobian — [Booster Gym paper](https://arxiv.org/html/2506.15132v1)
- booster_gym repo: "Out-of-the-Box Booster T1 Support". Its news banner says a new pipeline supports K1 via booster_train (Isaac Lab tasks), booster_deploy and booster_assets — [BoosterRobotics/booster_gym](https://github.com/BoosterRobotics/booster_gym)
- booster_train: Isaac Lab 2.3.2 / Isaac Sim 5.1.0, BeyondMimic motion tracking for T2, T1, K1. Policy 50 Hz (decimation 4, 5 ms physics). DR mentioned: joint command delay 0–8 physics steps (0–40 ms) per actuator group. Action scale `0.25 * effort_limit / Kp`. Deploy via booster_deploy. No K1 locomotion task documented on the README — [BoosterRobotics/booster_train](https://github.com/BoosterRobotics/booster_train)
- Local `booster_deploy` `tasks/locomotion/robots/k1/__init__.py`: `K1WalkTaskCfg` with checkpoint `robots/k1/models/k1_walk.pt`. Velocity limits vx forward 1.6 / backward 0.3 m/s, vy 0.3 m/s, vyaw 1.8 rad/s. Policy joints = 20 (both arms' 4 joints + both legs' 6, **no head**). Stiffness: head 4, arms 20, hips/knee 100, ankles 65. Effort limits: head 6, arms 14, legs 15–35 N·m. The `LocomotionPolicy` uses an observation history. There is also a `tasks/mjlab_velocity` task — local repo `~/projects/booster_deploy/tasks/`
- Booster's K1 URDF/MJCF and Isaac Sim USD are downloadable from the manual's "Resource Download" section, as is a K1 Webots simulation (`k1_webots_simulation.zip`, `booster-runner-full-webots-k1`) for SDK development — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)

### Inferences
- Booster's own K1 walk policy drives the arms too (arm swing). So "gesture while walking" on top of Booster's walker means overriding joints its policy believes it owns. That is a reason to expect some gait disturbance under Path B, and a reason Path D (train walk + upper-body tracking together, ExBody2-style) is cleaner long-term.
- Since the head is excluded from the walk policy, head-only control (gaze toward a person) while walking is the lowest-risk combination.
- The project already has an mjlab velocity baseline (`2wagxxko`) and `booster_deploy` has a `mjlab_velocity` task, so a K1 walk policy trained in mjlab has a deploy path.

### Gaps
- Booster's K1 walk-policy observation spec and training details (it's only a `.pt` in booster_deploy). No paper or README on it was found.
- No published K1-specific sim-to-real numbers from Booster.

## 4. RoboCup 2026 teams on the K1

### Takeaway
B-Human, HULKs, HTWK, Ruhrbot Devils, Berlin United and others moved from NAO to the K1 for the new Humanoid Soccer League. Common pattern: **RL walking adapted from Booster Gym / Booster's released policy** (B-Human reports up to 1.5 m/s), **YOLO-family detectors on the Orin GPU via TensorRT**, and **bridging into Booster's ROS 2 DDS interface**. No team report found discusses motor heating.

### Cited Findings
- B-Human TDP 2026: switched to Booster K1 and T1. "We adapted the reinforcement learning project Booster Gym ... to learn walking, kicking, and getting up for the Booster T1 and Booster K1". Added workarounds for IsaacGym bugs (floor friction, ball–sole collisions). "We reach up to 1.5 m/s walking speed and can kick a ball up to 1 m up with a velocity of up to 10 m/s". B-Human releases code yearly after RoboCup — [B-Human TDP 2026](https://hsl.robocup.org/wp-content/uploads/2026/03/B_Human-tdp-697c9beb6dc45.pdf); code at [bhuman/BHumanCodeRelease](https://github.com/bhuman/BHumanCodeRelease)
- Search summary (not opened directly): B-Human's 2025 code release "ran on the Booster T1 and ... also runs on the Booster K1, although the support is not complete yet", including early learned walks — [robocup-nao mailing list thread](https://lists.robocup.org/archives/list/robocup-nao@lists.robocup.org/thread/FCERESMMYSAE2Q6LXFGLJ3Y6VIHQELFM/)
- HULKs TDP 2026: interface to Booster's "ROS2 speaking Booster Nodes" through a custom ROS 2 ↔ zenoh bridge (CDR). YOLOv11 detector, CPU in simulation and TensorRT on the Jetson GPU on the robot, moving to a multi-head shared backbone (YOLOv11 vs YOLO26) "to reduce computational overhead". Walking first via "a reinforcement learning (RL) walking policy developed and released by Booster Robotics", own RL walk / kick / stand-up policies in training. MuJoCo simulator built on Booster's K1 model. At application time the robot could "detect the ball, maintain visual focus, and perform autonomous approach maneuvers". Code GPLv3 at github.com/hulks — [HULKs TDP 2026](https://hsl.robocup.org/wp-content/uploads/2026/03/HULKs-tdp-697b8df814811.pdf)
- HULKs organized RoHOW (Nov 2025), "a crucial first opportunity to exchange knowledge regarding the new robot platform" — [HULKs TDP 2026](https://hsl.robocup.org/wp-content/uploads/2026/03/HULKs-tdp-697b8df814811.pdf)
- From search snippets (PDFs not opened): HTWK Robots replace a "YOLO-based demonstration solution" with learning-based image analysis and train RL walking / dribbling / kicking. Ruhrbot Devils report "Initial RL walking policies have been successfully trained and transferred to the physical robot with zero-shot sim-to-real transfer". RO:BIT observed "instability during walking (sway and drift)" — [HTWK TDP](https://hsl.robocup.org/wp-content/uploads/2026/03/HTWK_Robots-tdp-697e37376feb4.pdf), [Ruhrbot Devils TDP](https://hsl.robocup.org/wp-content/uploads/2026/03/Ruhrbot_Devils-tdp-697f2cba80a1c.pdf), [RO:BIT TDP](https://hsl.robocup.org/wp-content/uploads/2026/03/RO_BIT-tdp-69807bf605896.pdf)
- Manual V1.0 lists "Joint Overheat Alert" and "Low Battery Alert" as auditory safety functions, and the robot "automatically enters damping mode in uncontrolled states" — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Search summary (secondary blog, dates inconsistent): B-Human used the K1 in the HSL Middle Division and won the final 6-0 vs HTWK — [openelab blog](https://openelab.io/es/blogs/learn/booster-k1-robocup-2026-robot-soccer-physical-ai). Treat as unverified.

### Inferences
- Real-time detection (YOLO-class, TensorRT FP16/INT8) on the K1's Orin GPU is what multiple experienced teams chose, so a person / face detector + head tracking is well within reach. The GPU is otherwise idle in this project (tracker is CPU ONNX).
- HULKs' zenoh bridge and B-Human's release are the most likely sources of working K1 ROS 2 camera-topic code once released. Check github.com/hulks for topic names.

### Gaps
- No team report on motor heating, fall rates, or camera topic names was found in the material read. The B-Human 2026 code release is not confirmed as published.
- Post-competition (July 2026) champion papers / code releases were not found in this search.

## 5. Jetson on the K1: memory, free compute, JetPack

### Takeaway
Sources conflict. Manual V1.0 lists **Orin NX 16 GB / 157 TOPS**, while 2026 team spec sheets (citing the newer manufacturer docs) list **Orin NX 8 GB / 117 TOPS**. A Pro-class K1 carries **AGX Orin 32 GB / 200 TOPS**. Check the club's unit with `free -h`. JetPack version and free compute were not found.

### Cited Findings
- Manual V1.0 spec table: "Processor: Jetson Orin NX 16GB, AI Performance 157TOPS". Battery 48 V 2 Ah, 50 min, charge ≤ 1 h. Walking noise ≤ 70 dB. −10 to 45 °C — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Berlin United (from the newer manufacturer manual): "Jetson Orin NX 8GB AI Performance 117TOPS; WIFI 6; Gigabit Ethernet; Bluetooth 5.2". Battery 48 V 2 Ah — [Berlin United specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_Berlin_United-specs-697e8f3f75422.pdf)
- HULKs: "NVIDIA Jetson Orin NX with 8 GB RAM" — [HULKs specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_HULKs-specs-697b8df814354.pdf)
- Ruhrbot Devils: one K1 with "Jetson Orin AGX 32GB ... 2048 CUDA cores, 200 TOPS" and one with "Orin NX 8GB ... 1024 CUDA cores, 117 TOPS". 512 GB NVMe. Battery 48 V @ 2 Ah (~30 min) or 5 Ah (~80 min) — [Ruhrbot Devils specs](https://hsl.robocup.org/wp-content/uploads/2026/03/mid_Ruhrbot_Devils-specs-697e834b1f8bd.pdf)
- Search summary of retailer pages: standard K1 Orin NX 8 GB 117 TOPS; Pro K1 AGX Orin 32 GB 200 TOPS; one retailer lists a 5 Ah battery with 80 min — [RobotShop K1 Professional](https://www.robotshop.com/products/booster-robotics-k1-professional-humanoid-robot), [RobotShop K1 Educational](https://www.robotshop.com/products/booster-robotics-k1-educational-humanoid-robot) (marketing)
- Manual V1.0: K1 software v1.2.0.2 (2025-05-30) was "First release version for K1". Version is shown by `cat /opt/booster/version.txt` — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- Booster services running on the club's K1 include `booster-audio`, `booster-rtc-speech`, `booster-lui`, `booster-agent-manager` — Project log, `notes/log.md`

### Inferences
- Early K1s (mid-2025) likely shipped 16 GB, and Booster moved to 8 GB for the 2026 / RoboCup batch. The club's unit could be either. The project already flags this in `notes/archive/onboard_plan.md` ("8 or 16 GB: datasheets disagree, check `free -h`").
- Ubuntu 22.04 on an Orin NX implies JetPack 6.x (L4T R36), but this is unconfirmed. Check with `cat /etc/nv_tegra_release` and `dpkg -l | grep nvidia-jetpack`.
- With 8 GB shared CPU/GPU memory, Booster's own services, the gesture planner (~1 GB), the tracker and a vision model must fit together. Measure with `tegrastats` while Booster's stack, P1–P3 and a test detector run.

### Gaps
- No source measured how much CPU/GPU/RAM Booster's stack uses at idle or while walking.
- JetPack / L4T / CUDA / TensorRT versions on K1 firmware v1.6+: not found.

## 6. Community resources

### Takeaway
Official docs live in Booster's Feishu wiki (login-walled to automated tools, readable in a browser). Code is on github.com/BoosterRobotics. The richest independent K1 material is the RoboCup HSL team papers and spec sheets (hsl.robocup.org) and the HULKs / B-Human repos. No official Discord or forum was found.

### Cited Findings
- Feishu K1 manual (firmware V1.6+): https://booster.feishu.cn/wiki/E3q5wF5SnitXZgkY18Uc8odBnXb. It says to update to the latest firmware so SDK functions match the manual — [search result for the Feishu manual](https://booster.feishu.cn/wiki/E3q5wF5SnitXZgkY18Uc8odBnXb)
- Manual V1.0 points to a "Development Guide on ROS2" sub-page, an Android app (booster_1.0.4.apk), and support via support@boosterrobotics.com — [Manual V1.0](https://funduinoshop.com/media/pdf/66/1f/7a/Booster-K1-Instruction-Manual-V1-0-Feishu-Docs.pdf)
- HSL 2026 team spec sheets and TDPs (dozens of K1 teams) are hosted at hsl.robocup.org/wp-content/uploads/2026/03/ — [B-Human TDP](https://hsl.robocup.org/wp-content/uploads/2026/03/B_Human-tdp-697c9beb6dc45.pdf), [HULKs TDP](https://hsl.robocup.org/wp-content/uploads/2026/03/HULKs-tdp-697b8df814811.pdf)
- roboticscenter.ai hosts K1 wiki / setup / teleop / community pages, but they look unofficial and contradict the official SDK names — [roboticscenter.ai K1](https://roboticscenter.ai/hardware/booster-k1)

### Inferences
- For camera topic names and arm-while-walking behavior, the fastest reliable sources are: (1) the robot itself (`ros2 topic list`, `dir()` on the installed SDK), (2) the V1.6 Feishu manual opened in a browser, (3) HULKs' open-source K1 bridge code.

### Gaps
- No Booster Discord / forum / GitHub issues about K1 camera access or arm control while walking were found in this search.
