# Vision-language models and multimodal conversational architectures for a small social humanoid tutor (Booster K1)

Note on versions: researched 2026-12-08. Model names below (Claude Haiku 5.5, Gemini 3.8 Flash, Gemini 4 Live, gpt-realtime-2.1, Gemini Robotics-ER 2) are what current official pages list; they change fast, so re-check before building.

## 1. Cloud VLMs for robot "look" tools (Claude, Gemini, GPT) and when to send a frame

### Takeaway
A single downsized camera frame is cheap and fast enough to send on demand: Claude bills `ceil(w/28) x ceil(h/28)` tokens per image (a 1000x1000 frame = 1,296 tokens, about $1.30 per 1,000 images at $1/M input), and Gemini Flash-class input is $0.25-0.75/M. The cheapest pattern that fits the current cascaded loop is a `look()` tool that grabs one frame per call (plus maybe a low-rate cached snapshot), not continuous video.

### Cited Findings
- Claude image cost: an image costs `ceil(width/28) x ceil(height/28)` visual tokens (28x28 px patches) — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Resolution tiers: Claude 4.7 and later = "high-resolution" tier, max long edge 2,576 px / 4,784 tokens; other models = standard, 1,568 px / 1,568 tokens. Larger images are downscaled automatically — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Token examples: 200x200 = 64 tokens; 1000x1000 = 1,296; 1092x1092 = 1,521; 1920x1080 = 2,691 tokens on the high-res tier (1,560 on standard after downscale to 1456x819); 3840x2160 = 4,784 on high-res — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Cost examples from the docs: 1000x1000 image about $1.30 per 1,000 images at $1/M (Haiku 4.5); about $5.18 per 1,000 at Opus 5.5's $4/M; 4K about $19.14 per 1,000. High-res tier can use up to about 3x the tokens of standard; Anthropic recommends downsampling when the extra fidelity isn't needed and resizing before upload "to minimize latency" — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Claude Haiku 5.5 is listed among models supporting vision — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Limits: max 8000x8000 px; above 20 images in one request (including images re-sent from earlier turns and in tool_result blocks) a stricter per-image limit applies (keep each side <= 3,000 px); 10 MB per image (base64). Multi-turn: base64 images are re-sent every turn, increasing request size and latency; use the Files API (`file_id`) to keep payloads small — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Claude returns absolute pixel coordinates relative to the resized image; coordinate/localization outputs are "approximate"; may err on images under 200 px; won't identify people by name — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Images can be returned inside `tool_result` content (computer-use style), i.e. the "look" tool can return a frame directly to the model — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Gemini prices (standard tier, per 1M tokens): `gemini-3.8-flash` $0.75 in / $3.75 out through 2026-12-31, doubling to $1.50 / $7.50 from 2027-01-01; `gemini-3.5-flash-lite` $0.30 in (text/image/video/audio) / $2.50 out; `gemini-3.1-flash-lite` $0.25 in (text/image/video) / $1.50 out; `gemini-3.1-pro-preview` $2 / $12. Batch/Flex roughly half — [Gemini API pricing](https://aistudio.google.com/docs/pricing)
- Latency: no clean like-for-like TTFT for Haiku 5.5 vs Gemini 3.8 Flash. Artificial Analysis comparison pages show very long TTFT at high/xhigh reasoning (e.g. Haiku 5.5 xhigh 87 s, Gemini 3.8 Flash 24 s), which is irrelevant for a no-thinking voice loop — [Artificial Analysis](https://artificialanalysis.ai/models/comparisons/claude-haiku-5-5-xhigh-vs-gemini-3-8-flash-low). Requesty gateway reported claude-haiku-5-5 median TTFT 2.21 s -> 1.76 s in one November week (gateway-measured, mixed workloads) — [Requesty](https://www.requesty.ai/data/weekly/2026-w46/speed-up). The project's own bench (first LLM piece 0.85 s for Haiku 5.5) is more relevant than these.
- OpenAI: `gpt-realtime-2.1` image input $5.00/M (cached $0.50); `gpt-realtime-2.1-mini` image input $0.80/M (cached $0.08) — [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

### Inferences
- A 640x480 RealSense frame costs about 23 x 18 = 414 tokens on Claude (about $0.0004 at $1/M); a 1280x720 frame about 46 x 26 = 1,196 tokens. Cost is negligible for on-demand use; latency (upload + extra prefill) is the real cost, so resize to the smallest size that still reads the target (crop to the desk/page rather than send full frames).
- Three frame-sending patterns, best fit first for this robot:
  1. On-demand tool call (`look(target="desk"|"student"|"board")`): the LLM decides; one frame returned in `tool_result`; adds one extra LLM round trip (likely ~1 s) only on turns that need vision. Best match for the existing cascaded Claude loop and for tutoring ("let me look at your work").
  2. Event / periodic snapshot: a cheap local trigger (page changed, student points, long silence) attaches a fresh frame or a cached short caption to the next user turn. Avoids the extra round trip; frames must be pruned from history (re-sent images cost tokens and latency every turn; >20 images trigger stricter limits).
  3. Continuous video (Gemini Live / Robotics-ER streaming, 1 fps): needed only for "proactive" behaviors (speak when something changes); ties you to a speech-to-speech API (see section 6).
- Prompt caching and Files API help when the same worksheet photo is discussed over many turns.

### Gaps
- No vendor-published per-image latency numbers for Claude, Gemini or GPT; measure on the robot's network (resize + JPEG + upload from the Orin NX over Wi-Fi).
- Gemini per-image token count for 3.x Flash not stated on the pricing page (the only per-image figure given is 560 tokens for Gemini 3 Pro Image). Gemini uses a `media_resolution` setting to control tokens per frame — [Live API capabilities](https://aistudio.google.com/docs/live-api/capabilities)

## 2. Gemini Robotics-ER (1.5 -> 2) for pointing, look_at / point_at

### Takeaway
Gemini Robotics-ER is the most directly useful cloud model for `look_at` / `point_at`: it returns JSON 2D points `{"point": [y, x], "label": ...}` normalized 0-1000, supports function calling, and now has a Live-API streaming variant. ER 1.5 and 1.6 are superseded; the current models are `gemini-robotics-er-2-preview` and `gemini-robotics-er-2-streaming-preview`.

### Cited Findings
- History: ER 1.5 launched as `gemini-robotics-er-1.5-preview` with precise 2D points for objects/parts, thinking for complex pointing/bounding-box queries, and task planning with tool calls (robot API, grasp model) — [Google Developers Blog](https://developers.googleblog.com/en/building-the-next-generation-of-physical-agents-with-gemini-robotics-er-15/); [Gemini Robotics 1.5 tech report, arXiv 2510.03342](https://arxiv.org/pdf/2510.03342v3)
- Current: `gemini-robotics-er-2-preview` (built on Gemini 3.5 Flash; better spatial reasoning, video moment finding, progress classification, multi-step tool use) and `gemini-robotics-er-2-streaming-preview` (continuous audio + video through the Live API, low-latency function calling). ER 1.6 deprecated 2026-08-31 — [Gemini Robotics-ER docs](https://aistudio.google.com/docs/robotics-overview?hl=en)
- Point format: JSON array of `{"point": [y, x], "label": "..."}`, `[y, x]` order, normalized to 0-1000. Bounding boxes and trajectories also listed; 3D points not mentioned on the overview page — [Gemini Robotics-ER docs](https://aistudio.google.com/docs/robotics-overview?hl=en)
- Thinking: examples use `thinking_level: "high"`; docs recommend `medium` for latency/accuracy balance; high-res inputs and high thinking raise latency; no latency numbers given — [Gemini Robotics-ER docs](https://aistudio.google.com/docs/robotics-overview?hl=en)
- Pricing: ER 2 preview $1.00/M input, $5.00/M output through 2026-12-31, roughly doubling 2027-01-01; batch half; streaming same rates; free tier exists. Limits 131,072 input / 65,536 output tokens; streaming endpoint has no code execution or context caching — [Gemini Robotics-ER docs](https://aistudio.google.com/docs/robotics-overview?hl=en)
- Docs advice: crop/zoom small objects, query several times and average for high-precision points, and don't operate near people who haven't been told / consented to data collection — [Gemini Robotics-ER docs](https://aistudio.google.com/docs/robotics-overview?hl=en)

### Inferences
- `point_at("the red book")` flow: grab RGB + aligned depth from the RealSense -> ER 2 returns `[y, x]` in 0-1000 -> scale to pixels -> read depth at that pixel -> deproject with camera intrinsics -> transform to the K1 trunk frame with head yaw/pitch -> head IK for `look_at`, arm IK (shoulder x3 + elbow, no wrist/hand) for `point_at`. The 3D part is done locally with depth, so the model only needs to give 2D.
- Use ER as a tool behind Claude (Claude decides "point at the third equation", calls `locate(description)` which calls ER) rather than replacing the conversation LLM; keeps the gesture-tag pipeline unchanged.
- Claude can also return pixel coordinates (approximate) — a fallback if one vendor is preferred, but Google explicitly trains ER for pointing.

### Gaps
- No published pointing-accuracy or latency numbers for ER 2 were found in this pass; ER 1.5 benchmark figures are in the tech report but were not extracted.

## 3. On-device small VLMs on Jetson Orin NX (8/16 GB)

### Takeaway
Hard numbers for small VLMs on Orin NX are sparse; the evidence suggests ~2-4B VLMs run at roughly tens of tokens/s with sub-second to few-second answers, adequate for captions / "is the student at the desk?" checks but well below cloud models in reading handwriting. On the K1 the Orin NX is already busy with the 50 Hz tracker, gesture planner and speech, so on-device VLM is worth it mainly for always-on cheap perception (presence, face/gaze, page-changed detection), privacy, or offline fallback.

### Cited Findings
- NVIDIA TensorRT Edge-LLM (doc updated 2026-12-04) lists Jetson Orin NX 16GB and Orin Nano 8GB as platforms (from v0.8-v0.11.1), batch 1, visual engine capped at `--max-image-tokens 2048` on these devices, INT4 weights recommended; supported VLM families include Qwen3-VL, Qwen3.5/3.6, Qwen2.5-VL, Gemma 4, Nemotron 3 Nano Omni. Actual numbers are only in the interactive explorer (not extractable) — [TensorRT Edge-LLM benchmarks](https://nvidia.github.io/TensorRT-Edge-LLM/latest/user_guide/performance/performance-benchmarks.html)
- Qwen2.5-VL-7B on AGX Thor: 59.2 tok/s decode, batch 1, NVFP4 (Thor, not Orin; indicates the class) — [TensorRT Edge-LLM benchmarks](https://nvidia.github.io/TensorRT-Edge-LLM/0.11.1/user_guide/performance/performance-benchmarks.html)
- Qwen2.5-VL-3B on AGX Orin 64GB: a user got ~30 tok/s with vLLM (w4a16, concurrency 8); NVIDIA staff reported 225.65 tok/s output throughput (aggregate) on the same device — configurations differ — [NVIDIA forum](https://forums.developer.nvidia.com/t/the-token-speed-of-qwen-2-5-vl-3b-model-is-very-lower-on-jeston-agx-orin/345073)
- VILA 1.5-3B on Orin about 7 fps for live VLM (frame rate, AGX-class) — [NVIDIA forum](https://forums.developer.nvidia.com/t/vlm-refresh-rate/315785/4)
- Jetson AI Lab Orin Nano tutorial: Qwen 3.5 2B on Ollama ~20 tok/s generation, ~580 tok/s prompt processing — [Jetson AI Lab OpenClaw tutorial](https://www.jetson-ai-lab.com/tutorials/openclaw/)
- Community llama.cpp benchmark: Cosmos-Reason2-2B VLM ~38 tok/s decode on Orin Nano Super 8GB (MAXN_SUPER) — [hokwangchoi/jetson-orin-nano-benchmarks](https://github.com/hokwangchoi/jetson-orin-nano-benchmarks)
- Qwen3-VL-2B on Orin Nano Super: forum thread aiming at 2 queries/s; NVIDIA pointed to a vLLM container; no result posted — [NVIDIA forum](https://forums.developer.nvidia.com/t/performance-inquiry-optimizing-qwen3-vl-2b-inference-for-2-qps-target-on-orin-nano-super/359639)
- A 2026 small-VLM quantization paper excluded Orin Nano because VLM inference hit out-of-memory consistently; experiments ran on NX and AGX only — [arXiv 2607.08029](https://arxiv.org/pdf/2607.08029)
- SmolVLM-256M-based VLA policy (LiteVLA-Edge): 150.5 ms mean (~6.6 Hz) on AGX Orin — [arXiv 2603.03380](https://arxiv.org/html/2603.03380)
- Edge vs cloud on a Unitree G1 (L4 edge GPU, not Jetson): LLaMA-3.2-11B-Vision 4-bit 1,600 ms edge vs 1,685 ms cloud; Qwen2-VL-2B under half the cloud latency but much lower accuracy (Robo2VLM 28% vs 41%); text generation >85% of end-to-end latency — [arXiv 2601.14921](https://arxiv.org/html/2601.14921v1)

### Inferences
- Model shortlist for the K1's Orin NX: Qwen3-VL-2B/4B (INT4, TensorRT Edge-LLM or llama.cpp), SmolVLM-256M/500M, Moondream 2 (small, detect/point API), Florence-2 (OCR, detection, captioning; not chat). Expect the 8 GB Orin NX to be tight once the tracker + gesture library (mmap) + speech run; 16 GB is more realistic.
- Generation time dominates latency (per the G1 paper), so on-device VLMs should output short structured answers ("student_present": true, "looking_at": "page") rather than prose.
- On-device is worth it for: continuous cheap signals at 1-5 Hz (presence, head pose, page motion), privacy (frames of children/home never leave the robot), and offline fallback. Cloud is worth it for: reading handwriting/math, grading, rich scene questions.
- Simpler non-VLM tools likely cover most continuous needs: face detection + head pose (MediaPipe-class) for attention, frame differencing for "page changed".

### Gaps
- No verified Orin NX (8 or 16 GB) tok/s or time-to-first-token numbers for Qwen3-VL, SmolVLM, Moondream, Florence-2 or PaliGemma; the old Jetson AI Lab NanoLLM/Live-LLaVA benchmark page now 404s. Need a local bench on the K1.
- Power/thermal interplay with the RL tracker on the shared Orin NX not documented anywhere.

## 4. Tutor-specific vision: handwriting, math worksheets, whiteboards, textbooks; camera placement

### Takeaway
Frontier VLMs read clean text and printed pages well, but reading and judging real student handwritten math is still weak: in 2025-26 studies the best models scored ~0.65-0.67 balanced accuracy on detecting errors in handwritten solutions, and all 11 tested VLMs did worse on student work that contains mistakes and tended to assume the work is correct. A tutor robot should treat VLM grading as a hint, ask the student to explain, and get a close, well-lit, top-down photo.

### Cited Findings
- FERMAT (ACL 2025): 2,244 handwritten solutions (609 problems, grades 7-12). Best scores: error detection 0.65 balanced accuracy GPT-4o (0.67 Gemini-1.5-Pro with OCR step); error localization 0.45 GPT-4o, 0.56 Gemini-1.5-Pro with OCR; error correction 0.77 Gemini-1.5-Pro. Accuracy rises as visual complexity drops, largest gains when models get LaTeX text instead of handwriting images — [FERMAT, arXiv 2501.07244](https://arxiv.org/html/2501.07244v2)
- DrawEduMath follow-up (March 2026): 2,030 images of real K-12 students' handwritten/drawn math (ASSISTments, ~85% from Title I schools); 11 VLMs (GPT-5, Claude Sonnet 4.5, Gemini 2.5 Pro, etc.). All models worse at describing work that contains errors; gap persists after digitally redrawing images (so not just handwriting noise); 29-35% of wrong answers on erroneous work matched the majority answer for correct work (models assume correctness); some yes/no correctness judgments barely above chance — [Lucy et al., arXiv 2603.00925](https://arxiv.org/html/2603.00925v1)
- CHECK-MAT/EGE: 122 scanned handwritten Russian exam solutions with expert grades; benchmark for grading to fixed criteria — [arXiv 2507.22958](https://arxiv.org/html/2507.22958v1)
- PINK (EMNLP 2026): multi-line handwritten math OCR; VLMs over-correct student mistakes, hiding the errors assessment needs to see — [ACL Anthology 2026.emnlp-main.476](https://aclanthology.org/2026.emnlp-main.476.pdf)
- Indonesian primary-school study: VLM handwriting recognition errors propagate into LLM grading — [arXiv 2506.04822](https://arxiv.org/html/2506.04822v2)
- Anthropic guidance: keep text legible and not too small, avoid heavy JPEG compression (hurts text), pre-crop/resize since downscaling can make text unreadable — [Anthropic vision docs](https://platform.claude.com/docs/en/build-with-claude/vision)
- Closest robot analog: a Furhat robot with a VLM giving feedback on students' drawings in an L2 task — [IWSDS 2026](https://aclanthology.org/2026.iwsds-1.25.pdf)

### Inferences
- Over-correction / "assume correct" bias is the key tutoring risk: ask the VLM to transcribe exactly first ("copy every symbol as written, do not fix errors"), then reason on the transcript in a second step; and have the robot ask the student to talk through steps before declaring an error.
- Camera placement for a 0.95 m K1: the head camera at ~0.85-0.9 m looking down at a desk sees the page obliquely and from far away; handwriting at that distance and angle will be small and keystoned. Options: tilt the head pitch down and crop the page region; ask the student to hold the page up to the camera ("show me"); perspective-correct (detect page quad, warp); or use a separate top-down document camera / the student's phone photo for grading-quality images. The RealSense RGB resolution (typically up to 1920x1080) should be used at full res then cropped, not downscaled whole.
- Whiteboards/textbooks: printed text is the easy case; the hard case is messy handwriting with errors.

### Gaps
- No study found that measures VLM handwriting accuracy as a function of camera distance/angle, or from a robot head camera specifically.
- No benchmark numbers for the newest models (Claude 5.x, Gemini 3.x) on FERMAT/DrawEduMath were extracted.

## 5. Engagement / confusion / affect detection in tutoring: what is reliable

### Takeaway
Inferring emotions from faces is scientifically weak (Barrett et al. 2019), and the best classroom face-based detectors reach only moderate AUCs (confusion 0.65, boredom 0.61, engagement 0.68). Behavioral signals are more robust: off-task (AUC 0.82), presence, gaze/head direction toward the work, response latency, and what the student says. A tutor should use these as soft hints and ask ("does that make sense?") rather than act on inferred emotions.

### Cited Findings
- Barrett et al. 2019 (Psychological Science in the Public Interest 20(1):1-68): facial configurations are not reliably, specifically or universally diagnostic of emotion; criteria are reliability, specificity, generalizability, validity; the paper flags educational practice as affected — [APS summary](https://www.psychologicalscience.org/publications/emotional-expressions-reconsidered-challenges-to-inferring-emotion-from-human-facial-movements.html); [PMC full text](https://pmc.ncbi.nlm.nih.gov/articles/PMC6640856)
- Coverage: such systems may detect facial movements but not their psychological meaning — [Waisman Center](https://www.waisman.wisc.edu/2019/07/24/emotion-detection-applications-built-on-outdated-science-report-warns/)
- Bosch, D'Mello et al. (ACM TiiS 2016), video-based detectors in real classrooms, student-level cross-validation: boredom AUC .610, confusion .649, delight .867, engagement .679, frustration .631, off-task .816. Occlusion, movement, lighting hurt face features; combining with interaction logs helps — [Bosch et al. TiiS PDF](https://learninganalytics.upenn.edu/ryanbaker/bosch-pp-tiis15.pdf); [IJCAI 2016](https://ijcai.org/proceedings/2016/615)
- Boredom and confusion are common in learning sessions; basic emotions (anger, fear) are rare — [Bosch et al. TiiS PDF](https://learninganalytics.upenn.edu/ryanbaker/bosch-pp-tiis15.pdf)
- Gemini Live's "affective dialog" (emotion-aware voice responses) exists only on Gemini 2.5 Flash Live and was removed from Gemini 3.8/4 Live — [Live API capabilities](https://aistudio.google.com/docs/live-api/capabilities)

### Inferences
- Robust, cheap signals for a K1 tutor: student present / face toward page vs away (head pose), time since last speech or last pen motion, hesitation and fillers in the STT transcript ("um", "I don't know"), wrong answers, and explicit statements. These map to concrete actions (wait, prompt, offer hint, re-explain).
- Use the LLM for verbal cues (it already sees the transcript); add a small local head-pose signal; skip emotion classifiers. Asking is more natural and matches the project's "what a person would do" principle.
- Ethically and practically, avoid labeling a child's emotions from their face; tell students/parents what the camera does (Google ER docs also ask for consent around people).

### Gaps
- Did not retrieve primary sources for AutoTutor's affect-sensitive versions, Affectiva-style commercial accuracy, or recent (2024-26) VLM-based engagement detection studies; in-the-wild FER accuracy numbers (e.g., AffectNet ~60-65% 8-class) not verified in this pass.

## 6. Speech-to-speech / full-duplex multimodal models vs the cascaded STT -> LLM -> TTS pipeline

### Takeaway
Realtime speech-to-speech APIs (Gemini 4 Live, gpt-realtime-2.1) now have lower first-audio latency than the K1's cascade (reported 0.39-1.2 s vs ~1.2-1.5 s), native tool calling and 1 fps video, but they expose only an approximate transcript of the speech (not aligned to audio, no word timestamps), which breaks word-timed gesture tags. For a robot that needs words timed to gestures, the cascade (or a hybrid where a realtime model handles listening/turn-taking and a text LLM + TTS with timestamps handles the reply) remains the better fit.

### Cited Findings
- Gemini Live models: `gemini-4-live`, `gemini-3.8-live`, `gemini-3.8-live-extended-thinking`, `gemini-3.1-flash-live-preview`, `gemini-2.5-flash-native-audio-preview-12-2025`. Audio-only sessions 15 min, audio+video sessions 2 min (extendable with session management). Video: JPEG/PNG frames, max 1 fps, `media_resolution` sets tokens per frame. Native audio models output audio only; text comes via `output_audio_transcription`; word-level timestamps not mentioned. Tool calls: Gemini 4 Live supports BLOCKING and NON_BLOCKING (only NON_BLOCKING at higher thinking levels). Proactive video (speak only when something warrants it) on Gemini 4 Live only — [Live API capabilities](https://aistudio.google.com/docs/live-api/capabilities)
- Gemini Live pricing: `gemini-3.8-live` / `gemini-4-live`: text in $0.75/M; audio in $3.00/M (~$0.005/min); image/video in $1.00/M (~$0.002/min); audio out $12/M (~$0.018/min) — [Gemini API pricing](https://aistudio.google.com/docs/pricing)
- Gemini 4 Live (released 2026-12-02, preview): initial audio latency 0.39 s per Artificial Analysis Big Bench Audio, vs 1.18 s for Gemini 3.8 Live; OpenAI flagship realtime (2.1 High) 1.21 s, mini 0.81 s; ~$0.023/min combined active audio vs ~$0.066-0.11/min for OpenAI's flagship. Secondary source; no Google primary latency figure found — [VentureBeat](https://venturebeat.com/ai/google-unveils-gemini-4-live-and-live-translate-undercutting-elevenlabs-and-flagship-openai-voice-models-by-3x)
- Developer reports for earlier Gemini Live (2.5/3.1) show multi-second real-world delays (2.2-3.8 s processing, 5-6 s perceived; 6-12 s first turn in some LiveKit setups) and latency growth over long sessions — [Google AI forum](https://discuss.ai.google.dev/t/live-api-5-6-second-response-latency/123254); [LiveKit community](https://community.livekit.io/t/title-6-12s-latency-on-the-first-model-response-after-a-pre-recorded-greeting-even-with-early-session-initialization-gemini-3-1-flash-live/1431); [Google AI forum](https://discuss.ai.google.dev/t/gemini-live-api-native-audio-response-latency-gradually-increases-during-long-sessions/115508)
- OpenAI Realtime: image input via `input_image` (base64 data URL) in `conversation.item.create`; no video input documented; transcript streamed via `response.output_audio_transcript.delta`, but "the model does not precisely align transcript and audio"; function calling via `session.tools`; semantic VAD; interruption via `conversation.item.truncate` (WebRTC truncates automatically); sessions max 60 min — [OpenAI realtime conversations guide](https://developers.openai.com/api/docs/guides/realtime-conversations)
- OpenAI realtime pricing is per token (image $5/M flagship, $0.80/M mini); per-minute is derived; `gpt-live-1.1` is a separate per-minute product ($0.05/min active, $0.02/min standby) — [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
- Full-Duplex-Bench-v3 (April 2026; 100 real disfluent recordings, tool-use tasks): Pass@1 GPT-Realtime 0.600, Gemini Live 3.1 0.540, Gemini Live 2.5 0.490, cascaded (Whisper -> GPT-4o -> OpenAI TTS) 0.450, Grok 0.430, Ultravox 0.410. Mean first-word latency: Gemini Live 3.1 3.95 s, GPT-Realtime 6.36 s, cascaded 8.78 s (task completion 10.12 s). Cascade always responded (100% turn-take) but self-corrections hurt it most (0.176 vs 0.588 GPT-Realtime), blamed on ASR errors. Gemini 3.1 often ran tools silently ("silent worker"). Note: these latencies include tool calls and disfluent multi-clause requests, so they are much larger than simple chit-chat latency — [FDB-v3, arXiv 2604.04847](https://arxiv.org/html/2604.04847v1)
- Qwen3-Omni (open weights, Apache 2.0, 30B-A3B MoE; text/image/audio/video in, text+speech out; Thinker-Talker): theoretical cold-start first-packet latency 234 ms; Qwen3.5-Omni report (April 2026) succeeds it — [arXiv 2509.17765](https://arxiv.org/abs/2509.17765); [GitHub QwenLM/Qwen3-Omni](https://github.com/QwenLM/Qwen3-Omni); [Qwen3.5-Omni, arXiv 2604.15804](https://arxiv.org/abs/2604.15804)
- Moshi: full-duplex, models user speech and its own text + speech streams in parallel; reported ~160-200 ms latency (authors' figures); a speech-to-speech model like Moshi has no text interface to hook tools into (community PersonaPlex tool-calling fork) — [speech-to-speech review](https://itzsid.github.io/speech-to-speech-review); [PersonaPlex tool calling](https://huggingface.co/abhinavpgagi/personaplex-tool-calling); Moshi paper [arXiv 2410.00037](https://arxiv.org/abs/2410.00037)
- Hybrids: KAME injects a text LLM's response in real time into a speech-to-speech model to get knowledge without full cascade latency (authors' claim) — [arXiv 2510.02327](https://arxiv.org/html/2510.02327v1); Meta reports a speech-in/speech-out LM with integrated low-latency tool calls — [arXiv 2510.02044](https://arxiv.org/html/2510.02044v1); DuplexOmni (2026) listens, sees, thinks and speaks full-duplex — [HF papers 2606.09186](https://huggingface.co/papers/2606.09186.md)

### Inferences
- Pros of S2S (Gemini 4 Live / gpt-realtime): lower first-audio latency, built-in barge-in / turn-taking (overlaps with the project's barge-in work B1-B4), native video at 1 fps, better robustness to disfluency/self-corrections, fewer vendors.
- Cons for the K1: (a) gesture timing: the transcript is not aligned to audio and comes as text deltas, so word-timed gesture tags would need forced alignment of output audio on the robot (or approximate timing from transcript deltas); the cascade with Cartesia gives text before audio and controllable chunks; (b) control: voice, persona, and the "LLM never controls joints" contract stay simpler with text; (c) Gemini audio+video sessions are capped at 2 min without session management; (d) real-world latency reports for Live APIs vary widely; (e) affective dialog was removed from newer Gemini Live models.
- A practical hybrid for later: keep the cascade for replies (text -> gesture tags -> TTS with timestamps), and add vision as a `look()` tool (Claude) plus `locate()` (Robotics-ER 2). Re-evaluate S2S if Gemini 4 Live / gpt-realtime expose word-timed transcripts; an experiment could run forced alignment on S2S output audio to drive gestures.
- On-device full-duplex (Moshi 7B, Qwen3-Omni 30B-A3B) is not realistic on an Orin NX that also runs the tracker.

### Gaps
- No vendor doc found confirming word-level timestamps for S2S output audio (Gemini or OpenAI); Cartesia's timestamp support was out of scope here.
- Gemini 4 Live latency (0.39 s) is from a secondary article citing Artificial Analysis; not verified on a primary page.
- No head-to-head study of S2S vs cascade for embodied robots with gestures.
