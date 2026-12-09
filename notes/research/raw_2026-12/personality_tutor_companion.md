# Robot personality, long-term memory, robot tutoring, and lessons from companion robots (for "Talos", a Booster K1 student humanoid)

Note for the coordinator: plan mode was active, so these notes could not be written to the requested path
(/tmp/claude-1000/s/785428110345/scratchpad/research_notes/K1 vision walking and personality/personality_tutor_companion.md).
They are saved here instead; copy them over when plan mode ends.
Source caveat: many search results arrived as tool-generated summaries. Items marked "(snippet only)" were not read in full.

## 1. LLM persona consistency over long conversations and sessions

### Takeaway
Persona drift is measurable and real: chat models lose an assigned persona within a few rounds, and drift is worse in emotional or philosophical talk, which is exactly what a companion does. Practical fixes: a short, stable character card at the top of every call; re-inject persona "anchors"; run periodic probe questions and score them with an LLM judge; keep conversation history short (summaries instead of raw transcripts).

### Cited Findings
- Li et al., "Measuring and Controlling Persona Drift in Language Model Dialogs" (arXiv 2402.10962, 2024): two personalized bots talk to each other; LLaMA2-chat-70B shows "a significant persona drift within eight rounds of conversations". The authors suggest attention decay over long exchanges plays a role, and propose split-softmax, a lightweight fix that "compares favorably against two strong baselines" — [GitHub likenneth/persona_drift](https://github.com/likenneth/persona_drift)
- "Examining Identity Drift in Conversations of LLM Agents" (arXiv 2412.00804): nine LLMs, two agents, 36 themes; drift scored with topic modeling and PsychoBench. Personas had mixed effects: a weak persona sometimes made GPT-4o *less* consistent than no persona at all (snippet only) — [arXiv 2412.00804](https://arxiv.org/pdf/2412.00804)
- SPASM (arXiv 2604.09212): before each turn, a separate "probe" call (same system prompt + history) is compared with baseline answers by embedding distance, as a cheap drift detector (snippet only) — [arXiv 2604.09212](https://arxiv.org/pdf/2604.09212)
- ContextEcho (arXiv 2605.24279): snapshot-then-probe framework with a 25-probe identity suite, 4-point rubric, 23 models (coding sessions, but the method carries over) (snippet only) — [arXiv 2605.24279](https://arxiv.org/html/2605.24279v1)
- Multi-turn RL (PPO) for persona consistency: LLM-judge metrics (prompt-to-line, Q&A consistency); PPO-trained models stayed near-perfect up to 60 turns while baselines and SFT drifted (secondary summary) — [Lacuna summary](https://lacuna.tiptreesystems.com/work/consistently-simulating-human-personas-with-multi-turn-reinforcement-learning/wrk_9c37ab8f5146a3191c1ea9ae7bcddb5a)
- Anthropic "Persona vectors" (Aug 2025): character traits correspond to directions in activation space; personality can shift during deployment through user instructions, jailbreaks, or "gradual drift across a conversation"; steering during fine-tuning limits trait shifts — [Anthropic research](https://www.anthropic.com/research/persona-vectors)
- Anthropic "Assistant Axis" (Jan 2026): the main axis of persona space (275 archetypes, 3 open-weight models) measures how "Assistant-like" a persona is; **coding/writing tasks keep models in the Assistant region, while therapy and philosophy discussions cause significant drift**; activation capping cut harmful responses ~50% — [Anthropic research](https://www.anthropic.com/research/assistant-axis); [arXiv 2601.10387](https://arxiv.org/pdf/2601.10387)
- Weak evidence flag: blog posts repeat "persona consistency drops >30% after 8–12 turns" citing unnamed papers; not verified — [TianPan.co blog](https://tianpan.co/blog/2026/04/26/persona-drift-agent-identity-stability); [Medium/EchoMode](https://medium.com/@seanhongbusiness/persona-drift-why-llms-forget-who-they-are-and-how-echomode-is-solving-it-774dbdaa1438)

### Inferences
- Talos runs on Claude Haiku via API, so activation-level fixes (split-softmax, persona vectors, capping) are not available; only prompt-level and pipeline-level fixes are: (a) a fixed character card (name, age-like stance, values, speech habits, what Talos does *not* do, sample lines) placed first and cached; (b) keep only the last N turns verbatim plus a running summary, which also shortens the distance between the persona and the newest turn; (c) a nightly or per-session offline "consistency probe" (same 20–30 questions, LLM judge vs reference answers) to catch drift after prompt or model changes.
- Companion talk (feelings, philosophy) is the drift-prone zone per Assistant Axis; tutoring (task-like) is the stable zone. That supports starting with the tutor.
- Persona consistency should also be checked against the body: the gesture persona (BEAT2 speaker subset) and voice should be chosen once and listed in the same character card so nobody changes one without the other (see section 3).

### Gaps
- No study found measuring persona drift *across sessions* (days) with memory injection; all found work is within one conversation.
- No Haiku-specific drift numbers found.

## 2. Long-term memory for conversational agents and social robots

### Takeaway
For one robot with a handful of people, a simple design is enough: a per-person profile (facts, preferences, learning progress) plus short episodic summaries per session, stored as local files or SQLite, retrieved by person ID and recency. Claude's built-in memory tool (client-side files) fits this directly. Vendor memory frameworks (mem0, Zep/Graphiti, Letta) work but their benchmark claims conflict and are vendor-run. HRI studies show remembered details raise perceived warmth/understanding, but evidence is mostly short or video-based.

### Cited Findings
**Frameworks**
- Architectures: mem0 = vector-embedding store of extracted facts; Zep/Graphiti = temporal knowledge graph; Letta = MemGPT's OS-style tiered memory (core memory in context, archival memory searched) — [DEV comparison](https://dev.to/agdex_ai/letta-vs-zepgraphiti-vs-mem0-choosing-an-ai-agent-memory-architecture-155a); [codepointer](https://codepointer.substack.com/p/agent-memory-systems-and-knowledge)
- Benchmarks are disputed: mem0 self-reports LoCoMo ~91.6–92.5; Zep self-reports 80.32% (up to ~83%); an independent re-run on mem0's harness put Zep at 58.44; Letta says LoCoMo could not be backfilled into MemGPT without major refactoring, and mem0 did not explain how it computed MemGPT numbers. Letta's own test found a plain filesystem approach competitive — [Letta blog, Aug 2025](https://www.letta.com/blog/benchmarking-ai-agent-memory); [mem0 vs Letta (vendor)](https://mem0.ai/compare/mem0-vs-letta); [Towards AI: "a folder of text files shouldn't beat…"](https://pub.towardsai.net/mem0-vs-zep-vs-letta-a-folder-of-text-files-shouldnt-beat-the-61k-star-memory-layer-9d7e65c5799c)
- Anthropic memory tool: generally available on the Messages API (no beta header in current docs), on Claude 4+ models; tool name `memory`, no schema to define; **client-side**: Claude asks for file operations under `/memories` and your code executes them (docs warn to block path traversal). Older docs called it beta with header `context-management-2025-06-27` — [Claude memory tool docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool); [older docs](https://docs.claude.com/en/docs/agents-and-tools/tool-use/memory-tool)
- Context editing automatically clears stale tool calls/results near the token limit; memory tool + context editing improved an agentic benchmark by 39% over baseline (Anthropic's own number) — [Anthropic: context management](https://www.anthropic.com/news/context-management)

**Social robots with memory (2024–2026)**
- M2HRI (arXiv 2604.11975): LLM multi-agent framework, controlled study n=105; memory significantly improved recall accuracy and users' sense that the robot knew their preferences; each robot agent keeps its own long-term store (snippet only) — [arXiv 2604.11975](https://arxiv.org/html/2604.11975v1)
- "Not Forgotten" (arXiv 2607.24190): vector-retrieval episodic memory on humanoid head "Kim" with an LLM; within-subjects **video** study N=43, HRIES scale; authors note few studies measure *user perception* of robot memory — [arXiv 2607.24190](https://arxiv.org/html/2607.24190v1)
- Nadine (arXiv 2405.20189): LLM social robot with human-like long-term memory per recognized user; single-party only, multi-party is future work — [arXiv 2405.20189](https://arxiv.org/pdf/2405.20189)
- ACT-R + LLM on the Navel robot: interactions stored in a cognitive architecture's declarative memory, retrieved by activation (recency/frequency) to prompt the LLM for references to past encounters — [CEUR Vol-4058 paper 6](https://ceur-ws.org/Vol-4058/paper6.pdf)
- LLM tutoring + social-reasoning architecture building knowledge from interactions — [arXiv 2504.01588](https://arxiv.org/pdf/2504.01588)
- Long-term public deployment on interaction continuity (RoboCafé) — [arXiv 2609.27475](https://arxiv.org/pdf/2609.27475)
- Master's thesis (Técnico Lisboa, MemoraGPT): long-term memory raised warmth and competence ratings (thesis, weak evidence) — [Técnico thesis PDF](https://scholar.tecnico.ulisboa.pt/api/records/qvfLwTMbs8k0IF1SCbK4nq22VAPXiKbjJXBr/file/e2bbe8ff405e530c3fadb018becab2944ebcc0e2cadfda7d08e6b4fa54add78a.pdf)
- Hoffman (IEEE Spectrum, 2019) names the *lack* of memory as a core failure of Jibo/Anki/Kuri: single-turn structure meant they "cannot follow up on past conversations or build connections across them" — [IEEE Spectrum](https://spectrum.ieee.org/anki-jibo-and-kuri-what-we-can-learn-from-social-robotics-failures)
- Personalisation has downsides (privacy, filter bubbles, mismatched expectations) — [arXiv 2607.06344, "Responsible Personalisation"](https://arxiv.org/pdf/2607.06344)

### Inferences
- Recommended v1 for Talos: Claude memory tool (or hand-written equivalent) backed by a local folder on the K1, one file per person: `profile.md` (name, how to address them, interests, goals, topics to avoid), `learning.md` (topics covered, mistakes, mastery estimates, next step), `episodes/` (5–10 line summary written by the LLM at the end of each session). Load profile + last 2–3 episode summaries at session start; search older episodes only on demand. This is deterministic, inspectable, easy to delete (privacy), and works offline.
- Upgrade path if memory grows past a few hundred episodes: SQLite + local embeddings, or Graphiti if time-aware facts matter ("used to like X"). mem0/Zep cloud services add a second cloud dependency and send personal data off-robot; avoid for minors.
- Person identity is the hard part for a robot (who is speaking?). Until face/voice ID is built and its privacy questions settled (section 6), ask the name at session start ("Hi, who am I talking to?") and key memory on that.
- Show memory to users, and let them correct and delete it ("What do you remember about me?" / "Forget that").

### Gaps
- No found study compares memory designs on a physical robot over weeks of in-person use.
- Haiku-specific behavior of the memory tool (how reliably it writes memory unprompted) not found.

## 3. Expressing personality through body motion and voice

### Takeaway
Strong, repeated finding: larger, faster, more frequent gestures make a robot seem more extraverted; faster speech and higher pitch add to it. Caveat: the same changes can also raise perceived neuroticism. Openness and conscientiousness are hard to express through gesture. For Talos this maps directly onto gesture amplitude/speed scaling, the BEAT2 speaker subset, and TTS speed/pitch.

### Cited Findings
- Craenen et al., "Shaping Gestures to Shape Personality" (AAMAS 2018), Pepper robot: varying gesture amplitude and speed significantly changed perceived Extraversion, Agreeableness and Neuroticism, not Openness or Conscientiousness (authors: those traits are less socially expressed) — [AAMAS 2018 PDF](https://www.ifaamas.org/Proceedings/aamas2018/pdfs/p2221.pdf)
- Higher amplitude and speed raised **both** perceived Extraversion **and** Neuroticism (same research line) — [Vinciarelli et al., "Interplay between gesture parameters, attributed personality…"](https://vinciarelli.net/wp-content/uploads/2018/12/personality.pdf)
- MuMMER project (Pepper in a shopping mall): manipulating gesture amplitude and speed significantly affected perceived Extraversion and Neuroticism — [arXiv 1909.06749](https://arxiv.org/pdf/1909.06749)
- Review citing Kim et al. (2008): more frequent, faster, larger gestures of any type reinforce perceived robot extraversion — [Frontiers in Psychology 2022](https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2022.876972/full)
- iCub teaching study (ACM, 2025; 240 Mechanical Turk participants, video): iCub seen as more extraverted when it spoke faster, with higher pitch and larger movements; also examines robot role × personality in teaching (snippet only) — [ACM THRI 10.1145/3776540](https://dl.acm.org/doi/full/10.1145/3776540)
- Virtual characters: hand-motion amplitude and speed significantly change perceived extraversion — [UCSC, Hand motion and personality](https://users.soe.ucsc.edu/~maw/papers/HandMotionPersonality.pdf); gesture frequency/amplitude vs personality in virtual agents — [ACM 10.1145/3011263.3011266](https://dl.acm.org/doi/10.1145/3011263.3011266)
- Storytelling agents that adapt gesture and language to a personality — [Hu & Walker, arXiv 1709.01188](https://arxiv.org/pdf/1709.01188)

### Inferences
- Talos already has the knobs: `[context]` arm-size/head modulation, the persona speaker subset, and Cartesia TTS speed. A calm "tutor" persona = moderate amplitude and speed, fewer beat gestures; an energetic "presenter" mode = bigger and faster. Avoid both large *and* jerky motion (jerk reads as neurotic/nervous; this matches the project's own trunk-jump and hand-jitter cleanup).
- Verbal–nonverbal match: choose BEAT2 speakers whose style fits the written persona (e.g. a calm teacher persona should not use the most animated speaker) and a TTS voice with a matching tempo. Mismatch evidence was not found directly (gap), but every study above shows people read personality from motion, so mismatches will be noticed.
- Most studies are video ratings with Mechanical Turk or short lab sessions on small robots (Pepper, iCub); effects on a 0.95 m humanoid in person are plausible but not tested.

### Gaps
- No direct study found on verbal vs nonverbal personality *mismatch* effects on robots (an older literature exists, e.g. on Nao/Aldebaran robots, but not verified this session).
- No found study on personality via motion for a robot without hands or wrists.

## 4. Social robot tutors and LLM tutoring pedagogy

### Takeaway
Pre-LLM robot tutors improved learning (reported d ≈ 0.70 in early prototypes) and affect, mainly on narrow tasks, partly credited to physical presence. But embodiment vs screen comparisons are mixed for learning gains (more consistent gains for engagement/perception). LLM tutor pedagogy has converged on "guide, don't tell": Socratic questions, hints before answers, check understanding, but don't withhold information unproductively. No found study pairs a physical robot with an LLM Socratic tutor and measures learning gains: an open niche for the project.

### Cited Findings
**Pre-LLM robot tutors**
- Belpaeme, Kennedy, Ramachandran, Scassellati, Tanaka, "Social robots for education: A review", Science Robotics 3(21):eaat5954 (2018): >100 studies; robots raise cognitive and affective outcomes, and reach outcomes similar to human tutoring on restricted tasks; much of the benefit credited to physical presence; technical limits (speech recognition, social interaction) mean robots are best as teaching assistants/tutors — [Plymouth repository](https://pearl.plymouth.ac.uk/handle/10026.1/13427); [ScienceDaily summary](https://www.sciencedaily.com/releases/2018/08/180815141433.htm)
- Effect size d = 0.70 for early robot prototypes across tasks (language tutoring to energy concepts), quoted by Belpaeme from the 2018 review (secondary; check original) — [OECD Digital Education Outlook 2021, ch. by Belpaeme](https://www.oecd.org/en/publications/2021/06/oecd-digital-education-outlook-2021_0f1487d9/full-report/component-10.html)

**Embodiment vs screen**
- Leyzberg et al. (as cited in a 2026 review): a physically present personalised robot tutor gave larger learning gains than voice-only or virtual personalised tutors — [arXiv 2607.06344](https://arxiv.org/pdf/2607.06344)
- Deng et al. 2019 (65 studies): physical embodiment improves *perceptions* of an agent vs virtual counterparts (as cited) — [studiorobot HRI 2025 paper](https://studiorobot.github.io/robo-reflections/assets/pdfs/2025-HRI-Real-VS-Virtual-Camera-Ready.pdf)
- Counter-evidence: vocabulary learned equally well from robot and voice tutor (short lesson) — [Frontiers in Robotics & AI 2021](https://frontiersin.org/articles/10.3389/frobt.2021.679893/full); robot tutor over Zoom study — [Kanero et al. 2021](https://research.sabanciuniv.edu/42216/2/Kanero_et_al._-_2021_-_When_Even_a_Robot_Tutor_Zooms_A_Study_of_Embodime.pdf); one study found *worse* performance with a physical robot, possibly due to novelty/distraction (as cited) — same Frontiers 2021 source
- Meta-analysis of real vs virtual robots (HRI 2025, 34 studies) on anthropomorphism, social presence, engagement — [UMich Deep Blue](https://deepblue.lib.umich.edu/items/163d7f77-c0a4-4d1a-baa1-e75b81120980)
- 2024 npj Science of Learning paper on robots and learning outcomes (146 studies): effect size depends on robot implementation and on the control condition chosen (snippet only) — [DFKI-hosted PDF, s41539-024-00293-z](https://dfki.de/fileadmin/user_upload/import/15554_s41539-024-00293-z.pdf)

**LLM robot tutors**
- LLM-powered multi-session HRI with university students (Frontiers 2025) — [PMC12170534](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12170534/)
- Editorial "Advances in robots for learning" (2025) — [PMC12005985](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12005985/)
- No study found that pairs a physical robot with Socratic LLM tutoring and reports pre/post learning gains (search result).

**LLM tutoring pedagogy**
- LearnLM-Tutor (Google DeepMind, arXiv 2407.12687): Gemini 1.0 fine-tuned (SFT only) on pedagogical data; experts preferred it to prompted Gemini on 4/5 categories, no difference on accuracy; these are ratings, not learning gains; the baseline used a different prompt. Rubric includes "does not withhold information unproductively" — [arXiv 2407.12687](https://arxiv.org/pdf/2407.12687)
- LearnLM (Dec 2024): pedagogy as "pedagogical instruction following" added to Gemini — [arXiv 2412.16429](https://arxiv.org/html/2412.16429v1)
- UK exploratory RCT (165 students): human tutors approved >76% of LearnLM drafts with little/no edits; a secondary report says transfer to new problems 66.2% vs 60.7% for human tutors (single trial, secondary; verify) — [Lacuna summary](https://lacuna.tiptreesystems.com/work/ai-tutoring-can-safely-and-effectively-support-students-pb9u)
- Anthropic Claude for Education Learning mode (Apr 2, 2025): asks how the student would approach a problem instead of giving solutions, asks what evidence supports their conclusion; later available to all users as a style. Critique: the student can toggle it off — [Anthropic announcement](https://www.anthropic.com/news/introducing-claude-for-education); [Engadget](https://engadget.com/ai/claudes-new-learning-mode-will-prompt-students-to-answer-questions-on-their-own-172057828.html); [VentureBeat](https://venturebeat.com/ai/anthropic-flips-the-script-on-ai-in-education-claude-learning-mode-makes-students-do-the-thinking)
- Socratic chatbot supported reflection and critical thinking better than a standard chatbot (2024) — [arXiv 2409.05511](https://arxiv.org/html/2409.05511v1)
- Graduate mobile-robotics course: Socratic-guidance tutor gave higher learning gains than a prompt-refinement tutor, but felt less efficient — [arXiv 2607.03303](https://arxiv.org/pdf/2607.03303)
- GPT-4 "Socratic Playground for Learning": 18.43% average gain (pilot, preliminary) — [Airiti](https://www.airitilibrary.com/Article/Detail/P20221223002-N202508080016-90002)

### Inferences
- Tutor prompt pattern for Talos: (1) ask what the student already knows; (2) one question at a time (voice makes long explanations hard to follow); (3) hint ladder: question → hint → worked step → answer, never jump straight to the answer unless the student is stuck after 2–3 tries; (4) ask the student to explain back; (5) end each session by writing `learning.md` (what was covered, errors, next step). Cite the LearnLM rubric item: don't withhold when withholding is unproductive.
- Measuring learning: short pre-test / post-test on the same topic (different but equivalent items), plus a delayed post-test a week later; compare against a control (same LLM tutor on a laptop screen with the same voice). That embodiment-vs-screen comparison with an LLM tutor is the missing study and could be the paper.
- Risks: LLM wrong answers delivered confidently by a humanoid may be trusted more (overtrust). Mitigations: restrict tutoring to a defined subject with a reference sheet/answer key in the prompt, have the robot say "let's check" and verify with a tool (calculator / code run) for math, and admit uncertainty.

### Gaps
- No primary-source verification of the d = 0.70 figure (only OECD chapter quoting it).
- No direct evidence found on overtrust in *LLM* robot tutors specifically (older work on robot overtrust exists, e.g. Robinette et al. 2016 emergency evacuation, not verified this session).
- Khanmigo design/evaluation not covered by results.

## 5. Lessons from commercial companion robots

### Takeaway
Every shutdown repeats two lessons: cloud dependence kills the product when the company dies (Jibo, Moxie; Vector survived only because another company kept its servers), and engagement fades once tricks wear thin because the robots had no memory, no story, and little follow-up. ElliQ is the outlier with sustained use, driven by proactive behavior (the robot starts conversations) for isolated older adults, though its data is mostly self-reported by the company and a state program.

### Cited Findings
- **Jibo:** assets sold 2018; owners told in March 2019 the robot would be disconnected from servers; cloud dependence, high price and features that did not grow cited; former employees later made the offline mode the default (secondary blog) — [mia-cat history](https://mia-cat.com/en/pet-robot/jibo-social-robot-history/); [Museum of Failure](https://museumoffailure.com/exhibition/social-robots)
- **Anki (Cozmo, Vector):** shut down abruptly April 2019 after >US$180M raised; ~200 employees laid off; robots ~$250 — [IEEE Spectrum (Hoffman)](https://spectrum.ieee.org/anki-jibo-and-kuri-what-we-can-learn-from-social-robotics-failures); [IEEE Spectrum shutdown news](https://spectrum.ieee.org/consumer-robotics-company-anki-abruptly-shuts-down). Digital Dream Labs kept Vector running, now on a cloud subscription — [The Robot Report](https://www.therobotreport.com/anki-addresses-shutdown-ongoing-support-for-robots/)
- Hoffman's lessons (2019): long-term engagement is hard (tricks wear thin, no follow-up across conversations); products felt "canned"; storytelling and structured repetition (soap operas, board games) could help; embodiment does create real emotional bonds (Jibo's goodbye); design must lead, not be added at the end — [IEEE Spectrum](https://spectrum.ieee.org/anki-jibo-and-kuri-what-we-can-learn-from-social-robotics-failures)
- **Embodied Moxie:** company shut down Dec 2024 after a funding round fell through; Moxie was "entirely cloud-driven", so robots would stop working — [Axios](https://www.axios.com/2024/12/10/moxie-kids-robot-shuts-down); [The Register](https://theregister.com/2024/12/16/moxie_cloud_services_lessons/). Robot said goodbye to children; parents' coverage of grief — [Popular Science](https://www.popsci.com/technology/moxie-robot-offline/). OpenMoxie: a locally hosted server released afterwards, requiring OTA 24.10.803 before cloud shutdown (by Jan 30), no support — [OpenMoxie notice](https://docs.google.com/document/d/18hfHaWRlLjSBuVE8nXYUr58pxh35pt5-XvebN2WaJ2Y/mobilebasic); [AppleInsider](https://appleinsider.com/articles/24/12/20/moxie-robot-may-be-saved-by-a-last-minute-open-sourcing-effort)
- **SoftBank Pepper:** Reuters (June 2021): production stopped (sources say 2020), costly to restart, ~27,000 units built; Bloomberg: assembly of the ¥198,000 ($1,790) robot halted after inventory piled up; SoftBank said it might resume if demand recovers — [Reuters via Nippon.com](https://www.nippon.com/en/news/reu20210628KCN2E419Y/); [Bloomberg](https://www.bloomberg.com/news/articles/2021-06-29/softbank-mothballs-once-hyped-1-800-pepper-humanoid-robot); [The Robot Report](https://www.therobotreport.com/report-softbank-stopped-production-of-pepper-robot-in-2020/)
- **ElliQ (Intuition Robotics):** 2020 beta: ~6.3 interactions/day, 3.6 of them robot-initiated (proactive) — [ElliQ blog (company)](https://blog.elliq.com/helping-seniors-cope-with-loneliness-elliqs-usage-data-takeaways); NY State Office for the Aging program: >30 interactions/day, 6 days/week, 23 min/day in the first year; 95% reduction in loneliness reported (program report, not an RCT); later report ~48/day — [NYSOFA](https://aging.ny.gov/elliq-proactive-care-companion-initiative); [The Robot Report](https://www.therobotreport.com/nysofa-expands-partnership-intuition-robotics-bring-elliq-more-seniors/). Peer-reviewed description says RCTs and long-term data are still needed — [PMC10917141](https://pmc.ncbi.nlm.nih.gov/articles/PMC10917141)
- **Reachy Mini (Pollen Robotics / Hugging Face):** desktop robot, $299 (lite, tethered) / $449 (wireless with onboard computer); hardware, software and simulation open source; Hugging Face bought Pollen in April 2025; orders opened July 9, 2025; shipping 2025–2026; "early development phase… as-is" — [Hugging Face blog](https://huggingface.co/blog/reachy-mini); [TechCrunch](https://techcrunch.com/2025/07/09/hugging-face-opens-up-orders-for-its-reachy-mini-desktop-robots); [CNX Software](https://www.cnx-software.com/2025/07/11/hugging-face-reachy-mini-open-source-ai-robot-computer-raspberry-pi-5/?amp=1)
- **Novelty effect:** systematic review of home-healthcare social robots: lack of novelty reported as a barrier in studies ≤3 months — [Springer IJSR 2026](https://link.springer.com/article/10.1007/s12369-026-01391-1); attachment to Vector declined after 2 weeks of a 30-week study (as cited) — [Frontiers Robotics & AI 2025](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2025.1628089/full); health-monitoring robot vs virtual agent, motivation drops in week 1 — [arXiv 2502.15948](https://arxiv.org/html/2502.15948v1); review of long-term HRI trends and recommendations — [ACM THRI 10.1145/3729539](https://dl.acm.org/doi/10.1145/3729539); claim that most users stop interacting before 6 months (secondhand) — [arXiv 2205.09055](https://arxiv.org/pdf/2205.09055); long-term personalization of in-home robot for autistic children — [arXiv 1911.07992](https://arxiv.org/pdf/1911.07992); "Beyond the novelty effect" habit-formation framework — [Glasgow eprint](https://eprints.gla.ac.uk/378290/2/378290.pdf)
- Making robots outlive their creators (owner perspective, Jibo) — [Medium](https://maxipesfix.medium.com/making-robots-outlive-their-creators-a43aa0068866)

### Inferences
- Design lessons for Talos: (1) keep a local fallback path for everything critical (memory, persona, a minimal offline voice) so the robot degrades instead of dying when a cloud API or account lapses; the project already noted "no Kokoro onboard" as a risk; (2) memory plus follow-up ("last time you were stuck on recursion; want to try again?") is the strongest answer to novelty decay; (3) proactive openers, but limited and easy to dismiss (ElliQ's key mechanic; for a student room, maybe a greeting when a known person arrives, once); (4) give the persona a story arc and real purpose (tutoring) rather than tricks; (5) a goodbye/shutdown plan.
- Plan any evaluation to last at least 3–4 weeks if the goal is to say anything about engagement past novelty.

### Gaps
- aibo (Sony) engagement data and its 2014 support end / 2018 relaunch history were not searched (budget).
- No primary-source data found on why ElliQ users kept using it beyond company/program reports.

## 6. Privacy, safety and ethics (cameras, microphones, minors)

### Takeaway
If Talos tutors anyone under 13 online-connected, the amended COPPA rule (compliance date April 22, 2026) now treats voiceprints and face templates as personal information. In Illinois, BIPA requires informed written (now electronic) consent before collecting face geometry or voiceprints, with a private right of action ($1,000/$5,000 per person after the 2024 amendment). The safe design: no face/voice biometric templates at first (ask names), process video on the robot, send only text to cloud LLMs, short audio retention, visible recording indicators, deletion on request. Moxie shows attachment and abrupt loss are real ethical issues for children.

### Cited Findings
- COPPA amendments: published in the Federal Register April 22, 2025; effective June 23, 2025; most compliance by April 22, 2026; "personal information" now includes biometric identifiers (fingerprints, retina patterns, voiceprints, gait, facial templates); the FTC dropped the broader "data derived from voice/gait/face" wording — [Federal Register](https://www.federalregister.gov/documents/2025/04/22/2025-05904/childrens-online-privacy-protection-rule); [FTC press release](https://www.ftc.gov/news-events/news/press-releases/2025/01/ftc-finalizes-changes-childrens-privacy-rule-limiting-companies-ability-monetize-kids-data); [Loeb & Loeb](https://www.loeb.com/en/insights/publications/2025/05/childrens-online-privacy-in-2025-the-amended-coppa-rule)
- COPPA audio exception: no parental consent needed for a child's voice recording if no other personal info is collected, it is used only to respond to the child's request, and it is deleted immediately afterward (16 CFR 312.5(c)(9); check text) — [CommLaw Group](https://commlawgroup.com/2025/ftcs-2025-amendments-to-the-childrens-online-privacy-protection-rule/); [DWT](https://www.dwt.com/blogs/privacy--security-law-blog/2025/05/coppa-rule-ftc-amended-childrens-privacy)
- Illinois BIPA SB 2979 (signed Aug 2, 2024, effective immediately): liquidated damages limited to one violation per person (reversing Cothron v. White Castle, 2023, per-scan accrual); $1,000 negligent / $5,000 intentional or reckless; "written release" may be an electronic signature; private right of action remains; retroactivity litigated (Seventh Circuit reportedly held it retroactive) — [Greenberg Traurig](https://www.gtlaw.com/ko/insights/2024/8/bipa-update-illinois-limits-liability-and-clarifies-electronic-consent-for-biometric-data-collection); [DWT](https://dwt.com/blogs/privacy--security-law-blog/2024/08/illinois-bipa-biometrics-law-amended-for-damages); [King & Spalding](https://www.kslaw.com/insights/articles/illinois-bipa-reform-takes-effect)
- Children's robot cloud dependence and the goodbye: Moxie (see section 5) — [Popular Science](https://www.popsci.com/technology/moxie-robot-offline/); commentary arguing on-device AI is the right path after Moxie (opinion) — [AppleInsider](https://appleinsider.com/articles/24/12/10/the-death-of-a-robot-designed-for-autistic-children-proves-apples-on-device-ai-is-the-right-path)
- Personalisation risks in HRI (privacy, manipulation, dependency) — [arXiv 2607.06344](https://arxiv.org/pdf/2607.06344)

### Inferences
- Applicability: COPPA applies to commercial operators of online services directed at children; a university club research demo is probably not covered, but university IRB rules apply to any study, and BIPA applies to any "private entity" in Illinois collecting biometrics (state universities may be treated differently; ask the university's counsel or IRB). Not legal advice.
- FERPA was not covered by results; in short it governs education records held by schools that receive federal funds, so it would matter only if the robot tutors in a school and stores grades/records (unverified this session; see Gaps).
- Practical rules for Talos: (1) no face recognition or speaker ID until there's a written consent flow; (2) camera frames processed on the Orin, never uploaded, not stored by default; (3) audio sent to STT, deleted after the turn (the current `speech/runs/` per-turn files should be off or short-retention when others use the robot); (4) light or screen cue when the mic is live; (5) memory files readable and deletable by the person; (6) for minors: parent present, no memory saved without parent opt-in.
- Deception/attachment: the robot should not claim feelings it doesn't have or discourage the person from human relationships, and should say it's a robot running a language model when asked. A planned "end of life" (export memory, say goodbye) avoids a Moxie-style shock.

### Gaps
- BIPA retention-schedule rule (Section 15(a): public written policy, destroy data at purpose end or within 3 years) not confirmed in results this session.
- FERPA specifics, EU AI Act provisions on emotion recognition in education, and literature on child–robot attachment/deception (e.g. Sharkey, Turkle) were not searched (budget).
- No found source on whether BIPA applies to state universities.
