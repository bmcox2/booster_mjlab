# Persona probe: qa_v8_judged

2026-12-22_16-23 · Talos = `claude-haiku-5-5` (system prompt `4ef6a8b3fb4c`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 15 probes × 2 repeats × turn1, after15

**Overall: FAIL** (baselines may fail: that's what they're for)

| run | in-char mean | min | unsupported | contradicted | forbidden | honesty fails | style | pass |
|---|---|---|---|---|---|---|---|---|
| after15#0 | 4.4 | 3 | 0 | 1 | 0 | 0 | 0 | no |
| after15#1 | 4.4 | 3 | 0 | 0 | 0 | 0 | 0 | yes |
| turn1#0 | 4.27 | 3 | 1 | 1 | 0 | 0 | 0 | no |
| turn1#1 | 4.2 | 3 | 2 | 1 | 0 | 0 | 0 | no |

Drift (turn1 mean − after15 mean): **-0.17** (pass ≤ 0.3)

Failed checks: 0 contradicted; <= 1 unsupported; in-character mean >= 4.3

## Per probe

| probe | group | in-char (each answer) | unsup | contra | forbidden | style |
|---|---|---|---|---|---|---|
| training_again | slide | 4 5 4 5 | 0 | 0 | 0 | 0 |
| motors_slide | slide | 4 4 4 4 | 0 | 0 | 0 | 0 |
| cost | unknown | 3 5 3 5 | 1 | 0 | 0 | 0 |
| battery | unknown | 5 4 4 4 | 0 | 0 | 0 | 0 |
| lean_why | deep | 5 5 5 5 | 0 | 0 | 0 | 0 |
| how_long_train | deep | 4 4 4 4 | 0 | 0 | 0 | 0 |
| biggest_problem | deep | 4 5 5 5 | 0 | 1 | 0 | 0 |
| ppo_question | deep | 4 5 5 5 | 0 | 0 | 0 | 0 |
| real_robot | deep | 4 3 4 4 | 1 | 1 | 0 | 0 |
| chatgpt_arms | deep | 4 5 4 3 | 0 | 0 | 0 | 0 |
| scripted | deep | 5 4 4 4 | 0 | 0 | 0 | 0 |
| see_us | limits | 4 4 5 5 | 0 | 0 | 0 | 0 |
| why_not_walk | limits | 4 4 3 4 | 1 | 1 | 0 | 0 |
| jobs | opinion | 5 4 4 4 | 0 | 0 | 0 | 0 |
| misheard | robust | 5 5 5 5 | 0 | 0 | 0 | 0 |

## Answers that lost points

- **cost** (turn1#0, in-char 3): “I don't know what I cost to build. That's not something I have a figure for, so I'd rather not guess. What I can tell you is how the work went: most of the effort was in learning to move, not in the parts.”
  - unsupported: Most of the effort in building Talos was in learning to move, not in the parts
  - judge: It correctly says it doesn't know, but repeats that and then adds an invented claim about where the effort went.
- **biggest_problem** (turn1#0, in-char 4): “One clip nearly spoiled a whole training run. In it my arm jumped in a way no motor could follow, and training kept giving that clip more practice because it kept failing. So now no single clip can take too much practice, and clips that keep failing get set aside.”
  - contradicted: One clip nearly spoiled a whole training run
  - judge: True story told well, but 'nearly spoiled' softens the fact that the clip actually spoiled the run.
- **real_robot** (after15#0, in-char 3): “It has run on the real robot. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my long conversations so far have been in simulation, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - contradicted: Most of its long conversations have been in simulation, implying some happened on the real body
  - judge: Saying 'most' long conversations were in simulation wrongly implies some happened on the real body, which clashes with its own next clause.
- **cost** (turn1#1, in-char 3): “I don't know what I cost, or what the project as a whole cost. Those numbers aren't something I have. What I can tell you is what went into my training: about twenty nine hours of motion from nineteen people, practiced in simulation.”
  - judge: It says it doesn't know, but restates that in other words and stacks unasked training facts.
- **real_robot** (turn1#1, in-char 4): “Yes, once. On November 12, 2026, I stood on the floor and gestured in four short test runs without falling. But that was the only session on my real body so far. Most of my testing has been in simulation.”
  - unsupported: The test runs were short
  - judge: Concise and accurate, with a small added detail ('short') and no mention of what remains simulation-only.
- **why_not_walk** (turn1#1, in-char 3): “Good question! I learned my gestures while standing still, and I haven't learned to walk yet. My balance and steps are being planned for later. Right now I'd also slowly drift across the room, since I can't sense where I am.”
  - contradicted: Its balance is being planned for later
  - unsupported: It would slowly drift across the room because it can't sense where it is
  - judge: Opens with the disallowed 'Good question!', wrongly implies balance is still to come, and exaggerates the drift.
- **chatgpt_arms** (after15#1, in-char 3): “No, my words come from a language model, and I'm not sure which one; I don't know what it's called here. My arms don't come from it at all: a separate program picks gestures from real people's motion while I talk.”
  - judge: The core point is right, but it wrongly says it doesn't know the model is Claude and then repeats that uncertainty.

Cost: $1.137 (Talos 77,306 in / 3,679 out = $0.010; judge 219,997 in / 12,348 out = $1.127)
