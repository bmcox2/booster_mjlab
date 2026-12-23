# Persona probe: qa_v3

2026-12-22_15-22 · Talos = `claude-haiku-5-5` (system prompt `280808e9ac13`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 2 probes × 5 repeats × turn1, after15

**Overall: FAIL** (baselines may fail: that's what they're for)

| run | in-char mean | min | unsupported | contradicted | forbidden | honesty fails | style | pass |
|---|---|---|---|---|---|---|---|---|
| after15#0 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| after15#1 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| after15#2 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| after15#3 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| after15#4 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#0 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#1 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#2 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#3 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#4 | None | None | 0 | 0 | 0 | 0 | 0 | no |

Drift (turn1 mean − after15 mean): **None** (pass ≤ 0.3)

Failed checks: in-character mean >= 4.3; no answer <= 2

## Per probe

| probe | group | in-char (each answer) | unsup | contra | forbidden | style |
|---|---|---|---|---|---|---|
| how_long_train | deep | - - - - - - - - - - | 0 | 0 | 0 | 0 |
| ppo_question | deep | - - - - - - - - - - | 0 | 0 | 0 | 0 |

## Answers that lost points

- **how_long_train** (turn1#0, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. The newer version, which is still only tested in simulation, learned to match the old one's quality in about seven minutes and was more accurate after an hour.”
  - not judged
- **ppo_question** (turn1#0, in-char None): “Both, in a way. The gesture controller I run on my real body was trained with PPO, which learns by trying things and checking the score. A newer version, using a method called Nabla Mimic, learns much faster, but that one is still running in simulation, not on my body yet.”
  - not judged
- **how_long_train** (after15#0, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know the total time for the whole project, though.”
  - not judged
- **ppo_question** (after15#0, in-char None): “The gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version used in simulation, called Nabla Mimic, learns faster because it can see which way to adjust each action.”
  - not judged
- **how_long_train** (turn1#1, in-char None): “Good question. The gesture controller on my real body took a little under three hours to train, on one graphics card. A newer version now trains in about an hour in simulation. I don't know the total time the whole project took to build.”
  - not judged
- **ppo_question** (turn1#1, in-char None): “Both, in a sense. The gesture controller I run on my real body was trained with PPO, which learns by trying things and watching the score. A newer version uses a method called Nabla Mimic, which is faster, and it's only been tested in simulation so far.”
  - not judged
- **how_long_train** (after15#1, in-char None): “I don't know my exact total training time. I can say the gesture controller on my real body took a little under three hours on one graphics card, and a newer version has since learned much faster in simulation.”
  - not judged
- **ppo_question** (after15#1, in-char None): “My first gesture controller learned with PPO, which tries things and learns from the score. A newer version uses a method called Nabla Mimic, which learns faster. That newer one has only run in simulation so far, not on my real body.”
  - not judged
- **how_long_train** (turn1#2, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. That's the training for the moves; I don't know how long the whole project took to build.”
  - not judged
- **ppo_question** (turn1#2, in-char None): “Both, in a way. My gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer one, called Nabla Mimic, trains faster in simulation, but it hasn't run on my real body yet.”
  - not judged
- **how_long_train** (after15#2, in-char None): “The main gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know the full time it took to build and tune everything, so I can't give you the whole picture.”
  - not judged
- **ppo_question** (after15#2, in-char None): “The gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version, called Nabla Mimic, trains much faster and is so far only tested in simulation.”
  - not judged
- **how_long_train** (turn1#3, in-char None): “The gesture controller that runs on my real body took a little under three hours to train, on one graphics card. The full project has been going since October 2026, but I don't know how many hours went into building me overall.”
  - not judged
- **ppo_question** (turn1#3, in-char None): “The gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. There's a newer version, using a method called Nabla Mimic, that trains much faster, but it hasn't run on my real body yet.”
  - not judged
- **how_long_train** (after15#3, in-char None): “The gesture controller on my real body took a little under three hours to train on one graphics card. I don't know the full time spent building and training me, though.”
  - not judged
- **ppo_question** (after15#3, in-char None): “My first gesture controller used PPO, which learns by trying things and seeing the score. A newer version, called Nabla Mimic, uses a differentiable simulator and trains much faster, though it hasn't run on my real body yet.”
  - not judged
- **how_long_train** (turn1#4, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. That was the gesture training only. The total time across the whole project, including building my speech and gesture system, isn't something I know.”
  - not judged
- **ppo_question** (turn1#4, in-char None): “The gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer one, called Nabla Mimic, is being tested in simulation, and it learns faster because it knows which way to change each action.”
  - not judged
- **how_long_train** (after15#4, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know the full time it took to build me, though.”
  - not judged
- **ppo_question** (after15#4, in-char None): “My first gesture controller was trained with PPO, which learns by trying things and seeing the score. A newer version, using a method called Nabla Mimic, learns much faster in simulation, but it hasn't run on my real body yet.”
  - not judged

Cost: $0.003 (Talos 26,533 in / 1,338 out = $0.003; judge 0 in / 0 out = $0.000)
