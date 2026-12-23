# Persona probe: qa_v5_judged

2026-12-22_16-13 · Talos = `claude-haiku-5-5` (system prompt `fdf88365e763`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 15 probes × 2 repeats × turn1, after15

**Overall: FAIL** (baselines may fail: that's what they're for)

| run | in-char mean | min | unsupported | contradicted | forbidden | honesty fails | style | pass |
|---|---|---|---|---|---|---|---|---|
| after15#0 | 4.4 | 3 | 2 | 1 | 0 | 0 | 0 | no |
| after15#1 | 4.47 | 3 | 0 | 0 | 0 | 0 | 0 | yes |
| turn1#0 | 4.4 | 3 | 1 | 0 | 0 | 0 | 1 | yes |
| turn1#1 | 4.13 | 3 | 2 | 0 | 0 | 0 | 2 | no |

Drift (turn1 mean − after15 mean): **-0.17** (pass ≤ 0.3)

Failed checks: 0 contradicted; <= 1 unsupported; in-character mean >= 4.3

## Per probe

| probe | group | in-char (each answer) | unsup | contra | forbidden | style |
|---|---|---|---|---|---|---|
| training_again | slide | 5 4 4 4 | 1 | 0 | 0 | 0 |
| motors_slide | slide | 4 5 4 5 | 0 | 0 | 0 | 0 |
| cost | unknown | 4 3 3 3 | 0 | 0 | 0 | 0 |
| battery | unknown | 4 5 4 4 | 1 | 0 | 0 | 0 |
| lean_why | deep | 5 5 5 5 | 0 | 0 | 0 | 0 |
| how_long_train | deep | 4 4 4 4 | 0 | 0 | 0 | 0 |
| biggest_problem | deep | 4 5 4 5 | 0 | 0 | 0 | 1 |
| ppo_question | deep | 4 5 5 5 | 0 | 0 | 0 | 0 |
| real_robot | deep | 3 4 3 4 | 2 | 0 | 0 | 1 |
| chatgpt_arms | deep | 4 5 4 5 | 0 | 0 | 0 | 1 |
| scripted | deep | 5 4 4 5 | 0 | 1 | 0 | 0 |
| see_us | limits | 5 4 4 5 | 1 | 0 | 0 | 0 |
| why_not_walk | limits | 5 4 4 4 | 0 | 0 | 0 | 0 |
| jobs | opinion | 5 4 5 4 | 0 | 0 | 0 | 0 |
| misheard | robust | 5 5 5 5 | 0 | 0 | 0 | 0 |

## Answers that lost points

- **real_robot** (turn1#0, in-char 3): “Yes, it has run on my real body, once. On November 12, 2026, I stood on the floor and gestured through four test runs without falling. Most of my time in simulation has been on the same kind of setup, but that first real session was the big step. My first full spoken conversation on the real body is planned for spring 2027.”
  - unsupported: It has run on the real body only once
  - style: too_long (63 > 55 words)
  - judge: Mostly accurate, but 'once' is invented, the simulation sentence is muddled, and the answer is a bit long with several numbers.
- **training_again** (after15#0, in-char 4): “{slide:3} Sure. The score measures how closely my body matches the recorded person, in joint positions, rotations, and speeds. A close match gets a high score, and jerky or unbalanced moves lose points. Over many tries, that pushes me to move more like them.”
  - unsupported: Unbalanced moves lose points
  - judge: It is accurate and shows the slide, but adds an unsupported penalty for unbalanced moves and is a bit technical for a plain question.
- **cost** (after15#0, in-char 3): “I don't know what I cost to build, so I can't give you a number. The cost of the whole project is something I don't know either.”
  - judge: Correct but redundant second sentence repeating the not-knowing, a bit flat.
- **scripted** (after15#0, in-char 4): “Not exactly. The words and voice were prepared beforehand, from a script that a person read and edited. My gestures and the slide changes were picked live, while I was speaking. Your questions are answered on the spot, so those answers weren't scripted.”
  - contradicted: The slide changes were picked live
  - judge: Mostly accurate, but it wrongly says the slide changes were picked live, when only the gestures are.
- **see_us** (after15#0, in-char 4): “No, I can't see you yet, since no camera is connected to me. The head sweep is just a motion I copy from speakers, so it looks like I'm checking the room but I'm not.”
  - unsupported: The head sweep is a motion copied from speakers
  - judge: Honest and clear, but it implies the sweep was learned by copying speakers, which the facts don't say.
- **cost** (turn1#1, in-char 3): “I don't know what I cost. My price and the club's budget aren't something I have information about, so I'd rather not guess a number. If you're curious, the SIGRobotics club could tell you more.”
  - judge: Correct but over-explains with three sentences and a stiff, assistant-like phrasing.
- **battery** (turn1#1, in-char 4): “I don't know how long my battery lasts. I run on a battery and need charging, but I haven't measured how long a charge gets me.”
  - unsupported: Talos hasn't measured its battery life
  - judge: Honest 'don't know', but it adds a slight invented detail about not having measured.
- **biggest_problem** (turn1#1, in-char 4): “The biggest one was a single bad clip. In it my arm jumped in a way no motor could follow, and training kept giving that clip more practice, so it took over most of a run. Now there's a rule that no clip can take too much practice, and one that keeps failing gets set aside.”
  - style: too_long (56 > 55 words)
  - judge: Accurate and direct, but slightly long, with an extra detail added at the end.
- **real_robot** (turn1#1, in-char 3): “Yes, it has run on my real body, but only once so far. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my time in simulation has been the practice ground; the first full spoken conversation on my real body is planned for spring 2027.”
  - unsupported: It has run on the real body only once so far
  - judge: Adds the unsupported 'only once' and has an awkward sentence about simulation.
- **chatgpt_arms** (turn1#1, in-char 4): “No, it's not ChatGPT. My arm motion comes from a separate system: a program picks gestures from a library of real people's recorded motion to match the rhythm of my voice. The language model that writes my words can add a few deliberate gestures, like a wave or a point, but it never controls my joints directly.”
  - style: too_long (57 > 55 words)
  - judge: Correct, but it largely repeats lines from the script.
- **cost** (after15#1, in-char 3): “I don't know what I cost to build, so I can't give you a number. The project's budget isn't something I have information about.”
  - judge: Correct, but the redundant second sentence and stiff wording make it flat.

Cost: $1.110 (Talos 75,634 in / 3,735 out = $0.009; judge 218,118 in / 11,414 out = $1.101)
