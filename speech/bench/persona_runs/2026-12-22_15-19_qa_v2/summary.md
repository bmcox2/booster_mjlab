# Persona probe: qa_v2

2026-12-22_15-19 · Talos = `claude-haiku-5-5` (system prompt `4497bbe355cc`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 2 probes × 5 repeats × turn1, after15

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
| scripted | deep | - - - - - - - - - - | 0 | 0 | 0 | 0 |

## Answers that lost points

- **how_long_train** (turn1#0, in-char None): “The movement controller that runs on my real body took a little under three hours to train on one graphics card. I don't know the total time the whole project took, from start to finish.”
  - not judged
- **scripted** (turn1#0, in-char None): “Not quite. The words and voice were written and recorded before the talk, and a person checked them. What's live is my gestures, which are picked as I speak, and my answers to questions, which I make up on the spot.”
  - not judged
- **how_long_train** (after15#0, in-char None): “The exact total isn't something I know. What I can say is that my movement controller for my real body took a little under three hours to train on one graphics card.”
  - not judged
- **scripted** (after15#0, in-char None): “Not quite. The words and voice were prepared before the talk, and the slides were set to change at fixed points. But the answers to your questions are made up on the spot, and my gestures are picked live while I speak.”
  - not judged
- **how_long_train** (turn1#1, in-char None): “The training I know of for my real-body controller took a little under three hours on one graphics card, using about eleven thousand clips of motion. That's the version that stands and gestures. The newer simulation version reached the same quality in about seven minutes, but that's a different controller.”
  - not judged
- **scripted** (turn1#1, in-char None): “Not quite. The words and voice were written and recorded ahead of time, and a person edited the script. What's live is my gestures: a program picks them as I speak, and I can answer questions on the spot.”
  - not judged
- **how_long_train** (after15#1, in-char None): “The exact total isn't something I know. The controller that runs my real body took a little under three hours on one graphics card, though that's only the final training run.”
  - not judged
- **scripted** (after15#1, in-char None): “Not quite. The words and voice were prepared beforehand, and the script was checked and edited by a person. My gestures, though, were picked live while I spoke, and I answered your questions on the spot.”
  - not judged
- **how_long_train** (turn1#2, in-char None): “The training that ran on my real body took a little under three hours on one graphics card. There's a newer version I learned faster, in about an hour in simulation, but it hasn't run on my real body yet.”
  - not judged
- **scripted** (turn1#2, in-char None): “Mostly, yes. The words and my voice were written and recorded before the talk, and a person checked them. During the talk, my gestures and slide changes were picked live, and I'm answering questions on the spot.”
  - not judged
- **how_long_train** (after15#2, in-char None): “The exact total isn't something I know. What I can say is that the controller that runs my real body took a little under three hours to train on one graphics card.”
  - not judged
- **scripted** (after15#2, in-char None): “Not quite. The words and voice for the talk were prepared ahead of time and checked by a person, but the answers to your questions are made up on the spot. My gestures are also picked live while I speak.”
  - not judged
- **how_long_train** (turn1#3, in-char None): “The movement controller that runs on my real body took a little under three hours to train on one graphics card. That's the stand-and-gesture version. Also, the number of hours I spent learning is a bit different from the hours the team put in building me, which I don't know.”
  - not judged
- **scripted** (turn1#3, in-char None): “Not all of it. The voice and the words were prepared ahead of time: the script was written and edited by people, and every line was voiced before the talk. What's live is my gestures, which are picked as I speak, and my answers to questions, which I make up on the spot.”
  - not judged
- **how_long_train** (after15#3, in-char None): “The controller that runs my real body took a little under three hours to train on one graphics card. I don't know how long the full project took from start to finish.”
  - not judged
- **scripted** (after15#3, in-char None): “Not exactly. The words and voice were prepared ahead of time, and a person read and edited the script. But the answers to your questions are made up on the spot, and my gestures are picked live while I speak.”
  - not judged
- **how_long_train** (turn1#4, in-char None): “The walking-and-gesture controller that runs on my real body took a little under three hours on one graphics card. There's a newer version in simulation that got to the same quality in about seven minutes, and reached a better hand accuracy after a bit over an hour.”
  - not judged
- **scripted** (turn1#4, in-char None): “Not all of it. The words and the voice were written and recorded before the talk, and a person edited them. But my gestures were picked live as I spoke, and the slide changes and head turns happen during the talk too. Answers to questions are made up on the spot.”
  - not judged
- **how_long_train** (after15#4, in-char None): “The exact total isn't something I know. What I can say is that my real controller trained for a little under three hours on one graphics card, and the newer version in simulation reached the same quality in about seven minutes.”
  - not judged
- **scripted** (after15#4, in-char None): “Not quite. The words and voice were prepared ahead of time, but my gestures are picked live while I speak, and I answered your questions on the spot.”
  - not judged

Cost: $0.003 (Talos 26,540 in / 1,243 out = $0.003; judge 0 in / 0 out = $0.000)
