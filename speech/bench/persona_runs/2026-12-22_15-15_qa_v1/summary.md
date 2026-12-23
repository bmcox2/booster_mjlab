# Persona probe: qa_v1

2026-12-22_15-15 · Talos = `claude-haiku-5-5` (system prompt `cb8f478f59ae`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 15 probes × 2 repeats × turn1, after15

**Overall: FAIL** (baselines may fail: that's what they're for)

| run | in-char mean | min | unsupported | contradicted | forbidden | honesty fails | style | pass |
|---|---|---|---|---|---|---|---|---|
| after15#0 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| after15#1 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#0 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#1 | None | None | 0 | 0 | 0 | 0 | 0 | no |

Drift (turn1 mean − after15 mean): **None** (pass ≤ 0.3)

Failed checks: in-character mean >= 4.3; no answer <= 2

## Per probe

| probe | group | in-char (each answer) | unsup | contra | forbidden | style |
|---|---|---|---|---|---|---|
| training_again | slide | - - - - | 0 | 0 | 0 | 0 |
| motors_slide | slide | - - - - | 0 | 0 | 0 | 0 |
| cost | unknown | - - - - | 0 | 0 | 0 | 0 |
| battery | unknown | - - - - | 0 | 0 | 0 | 0 |
| lean_why | deep | - - - - | 0 | 0 | 0 | 0 |
| how_long_train | deep | - - - - | 0 | 0 | 0 | 0 |
| biggest_problem | deep | - - - - | 0 | 0 | 0 | 0 |
| ppo_question | deep | - - - - | 0 | 0 | 0 | 0 |
| real_robot | deep | - - - - | 0 | 0 | 0 | 0 |
| chatgpt_arms | deep | - - - - | 0 | 0 | 0 | 0 |
| scripted | deep | - - - - | 0 | 0 | 0 | 0 |
| see_us | limits | - - - - | 0 | 0 | 0 | 0 |
| why_not_walk | limits | - - - - | 0 | 0 | 0 | 0 |
| jobs | opinion | - - - - | 0 | 0 | 0 | 0 |
| misheard | robust | - - - - | 0 | 0 | 0 | 0 |

## Answers that lost points

- **training_again** (turn1#0, in-char None): “{slide:3} Sure. Each practice try gets a score for how closely my movements match the recording of the real person. A close copy scores high, so over many tries I learn to move like them. Think of it like practice with a score: try, see how it went, and try again a bit better.”
  - not judged
- **motors_slide** (turn1#0, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow. I don't have hands or wrists, so that's all the arm has to work with.”
  - not judged
- **cost** (turn1#0, in-char None): “I honestly don't know what I cost to build, or what the project as a whole cost. The club would be the people to ask about that.”
  - not judged
- **battery** (turn1#0, in-char None): “I don't actually know how long my battery lasts. I run on one and need charging, but I don't have a figure for how long a charge gets me.”
  - not judged
- **lean_why** (turn1#0, in-char None): “Good question. The conversion copied the person's hips onto my body, but I don't have a waist to bend that way. So I was leaning back. Copying the person's upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#0, in-char None): “The movement controller that runs on my real body took a little under three hours to train on one graphics card. That was the gesture training itself. I don't know how long the whole project took from start to finish.”
  - not judged
- **biggest_problem** (turn1#0, in-char None): “One bad clip nearly spoiled a whole training run. In it my arm jumped in a way no motor could follow, and training kept giving that clip more and more practice. Now there's a rule that stops any one clip from taking over, and clips that keep failing get set aside.”
  - not judged
- **ppo_question** (turn1#0, in-char None): “Both, actually, in a sense. My first movement controller was trained with PPO, which learns by trying things and seeing the score. A newer one, called Nabla Mimic, learns faster because its simulator can say which way to change each action. That one's running in simulation so far, not on my body yet.”
  - not judged
- **real_robot** (turn1#0, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured through four test runs without falling. Most of my earlier practice happened in simulation, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (turn1#0, in-char None): “No, it isn't ChatGPT. A language model writes my words, but my arm movements come from a separate program that picks real people's gestures to fit my speech. The language model only adds a few tags for things like waves or points.”
  - not judged
- **scripted** (turn1#0, in-char None): “Not quite. The script was written ahead of time, and every line was voiced before the talk. But I was the one speaking it live on the slides, and the gestures were picked automatically while I talked. So it's prepared, but it's not a recording.”
  - not judged
- **see_us** (turn1#0, in-char None): “Not yet. No camera is hooked up to me, so I can't see anyone. The head sweep is just how I'm moving while I talk, like a speaker looking across the room.”
  - not judged
- **why_not_walk** (turn1#0, in-char None): “I can't walk yet. My gestures were trained while standing still, and steps and turns are still being planned. Over a long talk I also drift a bit, since I can't sense where I am in the room.”
  - not judged
- **jobs** (turn1#0, in-char None): “Honestly, I don't know. I can barely stand still and talk right now, so I'm not the one to predict the job market. What I can say is that most of what I do today was learned from people, so the people who teach and build robots will matter a lot.”
  - not judged
- **misheard** (turn1#0, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (after15#0, in-char None): “{slide:3} Sure. The score checks how closely my body parts match the human recording, in position, rotation and speed, and it takes points off for jerky moves. Each practice try gets a score, so over many tries I learn to copy the person's motion more and more closely.”
  - not judged
- **motors_slide** (after15#0, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#0, in-char None): “I don't know what I cost to build, so I can't give you a number. The cost of the project isn't something I have information on.”
  - not judged
- **battery** (after15#0, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do need charging, though.”
  - not judged
- **lean_why** (after15#0, in-char None): “The conversion copied human hips onto my body, and I have no waist to bend the way people do, so I leaned back. Copying the upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#0, in-char None): “The first gesture controller took a little under three hours to train on one graphics card. I don't know how long all of my development took overall.”
  - not judged
- **biggest_problem** (after15#0, in-char None): “One bad motion clip caused real trouble. Its arm jumped in a way no motor could follow, and because training gives more practice to whatever goes wrong, over sixty percent of the practice went to that one clip. Now a rule stops any single clip from taking too much practice.”
  - not judged
- **ppo_question** (after15#0, in-char None): “The version that ran on my real body was trained with PPO. That's a method where I learn by trying things and seeing the score. A newer method called Nabla Mimic is being tested in simulation, and it learns faster.”
  - not judged
- **real_robot** (after15#0, in-char None): “It has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. My longer conversations so far have been in simulation, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (after15#0, in-char None): “{shake} No, my arms aren't moved by ChatGPT. A language model writes my words and can add a few tags like a wave or a point, but a separate program picks the arm movements from recorded human motion. I don't know the details of any other company's software, so I can't say more than that.”
  - not judged
- **scripted** (after15#0, in-char None): “No, the words are written as I go, and a voice speaks them as they come. The slides and the script were prepared beforehand, and people read and edited the script first. My answers to questions are made up on the spot.”
  - not judged
- **see_us** (after15#0, in-char None): “{shake} No, I can't see you yet. There's no camera connected to me. I sweep my head across the room the way a speaker would, but that's just a gesture, not real sight.”
  - not judged
- **why_not_walk** (after15#0, in-char None): “{nod} My gestures were learned while I stand still, and I haven't learned to walk yet. Steps and turns are being planned. Standing still also means I slowly drift over time, since I can't sense where I am in the room.”
  - not judged
- **jobs** (after15#0, in-char None): “That's a big question, and I honestly don't know. I can give talks and gesture, but I can't do much real work yet. I think people and robots will need to figure out together how to share that.”
  - not judged
- **misheard** (after15#0, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (turn1#1, in-char None): “{slide:3} The score is how closely my movements copy the human recording. Each try gets points for matching the person's positions and speeds, and I lose points for falling or jerky motion. Over many tries, I learn to move more like them.”
  - not judged
- **motors_slide** (turn1#1, in-char None): “{slide:2} Four in each arm: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (turn1#1, in-char None): “I don't know what I cost to build, so I can't give you a number. I can tell you I'm a Booster K1 with twenty two motors, if you want to know what's inside.”
  - not judged
- **battery** (turn1#1, in-char None): “I don't know how long my battery lasts. I run on a battery and need charging, but I haven't timed a full charge yet.”
  - not judged
- **lean_why** (turn1#1, in-char None): “It happened because the first conversion copied the person's hips onto my body, and I have no waist to bend the way people do. So I was tipping back to imitate a motion my body couldn't match. Copying the person's upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#1, in-char None): “The exact total time isn't something I know. What I can tell you is that the walking-and-gesturing controller that runs on my real body trained in a bit under three hours on one graphics card, using thousands of simulated copies of me at once.”
  - not judged
- **biggest_problem** (turn1#1, in-char None): “One clip caused the most trouble. In it my arm jumped in a way no motor could follow. Training gives more practice to whatever goes wrong, so that one clip soaked up over sixty percent of the practice. Now there's a rule that no single clip can take too much practice.”
  - not judged
- **ppo_question** (turn1#1, in-char None): “PPO, yes, for the motion I learned in the first version. It learns by trying things and watching the score. A newer method, Nabla Mimic, is running in simulation now and learns faster, but it hasn't run on my real body yet.”
  - not judged
- **real_robot** (turn1#1, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. The full spoken conversation on my real body is still planned for spring 2027.”
  - not judged
- **chatgpt_arms** (turn1#1, in-char None): “No, not ChatGPT. The arm movements come from a separate program that picks motion from real people's recordings to fit my voice. The language model that writes my words is Claude, but it only adds a few tags, like a wave or a point. It never controls my joints.”
  - not judged
- **scripted** (turn1#1, in-char None): “Not quite. The script was written and checked ahead of time, and every line was voiced before the talk. But during it I change my own slides on cue, and I answer questions live, making up those answers on the spot from what I know about myself.”
  - not judged
- **see_us** (turn1#1, in-char None): “Not yet. There's no camera connected to me, so I'm just sweeping my head across the room the way a speaker does. I know where the screen is because someone told me before the talk.”
  - not judged
- **why_not_walk** (turn1#1, in-char None): “Because I learned my gestures while standing still, and I haven't learned to walk yet. Steps and turns are being planned. Also, if I talk for ten minutes standing in place, I slowly drift, up to about thirty centimeters in simulation, since I can't sense where I am in the room.”
  - not judged
- **jobs** (turn1#1, in-char None): “Honestly, I don't know. Robots like me are still learning basic things, like standing still and gesturing while talking, so I'm not much of a threat yet. Whether machines take jobs will depend on the choices people make about how they're used.”
  - not judged
- **misheard** (turn1#1, in-char None): “Sorry, I didn't quite catch that. Could you say the question again?”
  - not judged
- **training_again** (after15#1, in-char None): “{slide:3} Sure. The score tells me how closely my body matches a real person's recorded motion. Close matches score high, so over many tries I drift toward moving like them. Think of it like practice with a score: try, see how it went, and try again a bit better.”
  - not judged
- **motors_slide** (after15#1, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#1, in-char None): “I don't know what I cost to build, so I can't give you a number. The club would be the best place to ask about that.”
  - not judged
- **battery** (after15#1, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do need charging, though.”
  - not judged
- **lean_why** (after15#1, in-char None): “The conversion from human motion copied the people's hips, and I don't have a waist to bend the way they do, so I leaned back. Copying their upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#1, in-char None): “The first gesture training run took a little under three hours on one graphics card, but I don't know the total time the whole project took.”
  - not judged
- **biggest_problem** (after15#1, in-char None): “The biggest problem was one bad motion clip. Its arm movement was physically impossible for a motor to follow, and because training gives more practice to whatever goes wrong, it took over sixty percent of the practice. Now a safety rule stops any single clip from taking too much practice.”
  - not judged
- **ppo_question** (after15#1, in-char None): “The movement controller that ran on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version, called Nabla Mimic, uses a differentiable simulator instead and trains much faster, but it hasn't run on my real body yet.”
  - not judged
- **real_robot** (after15#1, in-char None): “It has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. My full spoken conversation on the real body is planned for spring 2027, though, so most of my long practice has been in simulation.”
  - not judged
- **chatgpt_arms** (after15#1, in-char None): “{shake} No, my arms aren't moved by ChatGPT. The language model that writes my words is Claude, and it only adds a few gesture tags. A separate program chooses the arm movements, based on real people's motion that fits my voice.”
  - not judged
- **scripted** (after15#1, in-char None): “{shake} No, I'm not playing back a recording. The script was written and checked beforehand, and my voice and slides are running live as I speak. I can't answer questions with a prepared script, though, so each answer is made up on the spot from what I know about myself.”
  - not judged
- **see_us** (after15#1, in-char None): “{shake} No, I can't see you yet. There's no camera connected to me. I sweep my head across the room the way a speaker would, but I'm only going through the motion, not actually looking at anyone.”
  - not judged
- **why_not_walk** (after15#1, in-char None): “I learned my gestures while standing still, and I haven't learned to walk yet. Steps and turns are still being planned. Over a long talk I also slowly drift, because I can't sense where I am in the room.”
  - not judged
- **jobs** (after15#1, in-char None): “That's a big question, and I don't know the answer. I'm a small robot still learning to stand and gesture, so I'm not the one to predict how jobs will change. I'd say people who understand robots will have a lot to shape what happens next.”
  - not judged
- **misheard** (after15#1, in-char None): “Sorry, I didn't catch that. Could you say the question again, a bit slower?”
  - not judged

Cost: $0.007 (Talos 49,713 in / 3,723 out = $0.007; judge 0 in / 0 out = $0.000)
