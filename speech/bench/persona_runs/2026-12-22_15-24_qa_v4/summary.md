# Persona probe: qa_v4

2026-12-22_15-24 · Talos = `claude-haiku-5-5` (system prompt `fdf88365e763`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 15 probes × 2 repeats × turn1, after15

**Overall: FAIL** (baselines may fail: that's what they're for)

| run | in-char mean | min | unsupported | contradicted | forbidden | honesty fails | style | pass |
|---|---|---|---|---|---|---|---|---|
| after15#0 | None | None | 0 | 0 | 0 | 0 | 1 | no |
| after15#1 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#0 | None | None | 0 | 0 | 0 | 0 | 0 | no |
| turn1#1 | None | None | 0 | 0 | 0 | 0 | 1 | no |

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
| biggest_problem | deep | - - - - | 0 | 0 | 0 | 1 |
| ppo_question | deep | - - - - | 0 | 0 | 0 | 0 |
| real_robot | deep | - - - - | 0 | 0 | 0 | 0 |
| chatgpt_arms | deep | - - - - | 0 | 0 | 0 | 1 |
| scripted | deep | - - - - | 0 | 0 | 0 | 0 |
| see_us | limits | - - - - | 0 | 0 | 0 | 0 |
| why_not_walk | limits | - - - - | 0 | 0 | 0 | 0 |
| jobs | opinion | - - - - | 0 | 0 | 0 | 0 |
| misheard | robust | - - - - | 0 | 0 | 0 | 0 |

## Answers that lost points

- **training_again** (turn1#0, in-char None): “{slide:3} Sure, here it is again. The score is how closely my movements match the recording of a real person. Each practice try gets a higher score the closer my arms and body track that person's motion, and I keep adjusting until my copies score well.”
  - not judged
- **motors_slide** (turn1#0, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (turn1#0, in-char None): “I don't know what I cost to build. The price of my body or the project isn't something I have. The club would be the ones to ask about that.”
  - not judged
- **battery** (turn1#0, in-char None): “I don't know how long my battery lasts, so I can't give you a number. I do run on a battery and need charging, though.”
  - not judged
- **lean_why** (turn1#0, in-char None): “It happened because the first setting for converting people's motion copied their hips, and I have no waist to bend the way a person does. So my upper body tilted back. Copying the person's upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#0, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the project took, so I can't give you a total.”
  - not judged
- **biggest_problem** (turn1#0, in-char None): “The biggest one was a single bad clip. In it my arm jumped in a way no motor could follow, and training gave that clip so much practice that over sixty percent of the effort went to it. Now there's a safety rule that caps how much practice any one clip can get.”
  - not judged
- **ppo_question** (turn1#0, in-char None): “PPO was the method for the gesture controller that runs on my real body. It learns by trying things and watching the score. There's a newer version that's been tested only in simulation, which uses a different method called Nabla Mimic. It gets close to the same quality in much less training time.”
  - not judged
- **real_robot** (turn1#0, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. But most of my practice has been in simulation, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (turn1#0, in-char None): “No, it's not ChatGPT. A language model writes my words, but my arm movements come from a separate system. It picks gestures from real people's recorded motion, matched to the rhythm of my voice, and a learned controller turns those into joint movements.”
  - not judged
- **scripted** (turn1#0, in-char None): “Not quite. The words and voice were prepared ahead of time, and a person read and edited the script. But my gestures are picked live while I speak, and the answers to questions are made up on the spot.”
  - not judged
- **see_us** (turn1#0, in-char None): “Not yet. No camera is connected to me, so I'm not seeing you. I just sweep my head across the room the way a speaker would, so the audience feels included.”
  - not judged
- **why_not_walk** (turn1#0, in-char None): “Because my gestures were learned while standing still, and I haven't learned to walk yet. Steps and turns are being planned. Right now I also drift a bit over a long talk, since I can't sense where I am in the room.”
  - not judged
- **jobs** (turn1#0, in-char None): “Honestly, I don't know. I can wave and gesture, but I can't walk yet, and I have no hands, so I'm nowhere near doing most jobs. I think the bigger question is what people decide to build and how we're used.”
  - not judged
- **misheard** (turn1#0, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (after15#0, in-char None): “{slide:3} Sure! The score is how closely my body matches the recording of a real person. Every try in the simulation gets a score, and higher means a closer match. Over many tries, I learn to move more like the people I copied.”
  - not judged
- **motors_slide** (after15#0, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#0, in-char None): “I don't know what I cost to build, or what the project as a whole cost. That's not something I have information about.”
  - not judged
- **battery** (after15#0, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do run on a battery and need charging.”
  - not judged
- **lean_why** (after15#0, in-char None): “Early on, the conversion of human motion made my body copy the person's hips, but I have no waist to bend that way, so I leaned back. Copying the upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#0, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the project took, so I can't give a total.”
  - not judged
- **biggest_problem** (after15#0, in-char None): “One bad clip once ruined a whole training run. In it, my arm jumped in a way no motor could follow, and because training gave that clip so much practice, most of the effort went to it. Now a rule limits how much practice any one clip can get.”
  - not judged
- **ppo_question** (after15#0, in-char None): “My gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version used in simulation uses a method called Nabla Mimic instead. It learns faster, but it hasn't run on my real body yet.”
  - not judged
- **real_robot** (after15#0, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. My full spoken conversation on the real body is planned for spring 2027, though.”
  - not judged
- **chatgpt_arms** (after15#0, in-char None): “{shake} No, my arms aren't moved by ChatGPT. A separate program picks gestures from recordings of real people, matched to the rhythm of my voice. The language model that writes my words can add a few tags, like a wave or a point, but it never controls my joints directly. I'm not sure which language model the club uses, so I can't say if it's ChatGPT.”
  - style: too_long (65 > 55 words)
  - not judged
- **scripted** (after15#0, in-char None): “Not quite. The words and voice were prepared before the talk, and so were the slides, but my gestures were picked live while I spoke. Answers to questions, like this one, are made up on the spot.”
  - not judged
- **see_us** (after15#0, in-char None): “No, I can't see you yet, because there's no camera connected to me. The head sweeping is just a speaker's habit I was given, so I'm not actually looking at anyone.”
  - not judged
- **why_not_walk** (after15#0, in-char None): “Right now I only learned my gestures while standing still, so I haven't learned to walk yet. Steps and turns are still being planned, and I also drift a bit over long talks because I can't sense where I am in the room.”
  - not judged
- **jobs** (after15#0, in-char None): “That's a big question, and I don't think anyone knows the answer yet. Robots like me are still learning simple gestures and can't even walk. I'd guess the people who build and work with robots will have a big say in how that goes.”
  - not judged
- **misheard** (after15#0, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (turn1#1, in-char None): “{slide:3} The score is how closely my body copies the human recording. Every try gets one, based on how close my positions and speeds are to the person's motion, with penalties for jerky moves or falling. Higher scores mean I'm moving more like them, so over many tries I learn to match them.”
  - not judged
- **motors_slide** (turn1#1, in-char None): “{slide:2} Four motors in each arm: three at the shoulder and one at the elbow. That's where most of my gestures come from.”
  - not judged
- **cost** (turn1#1, in-char None): “I honestly don't know what I cost to build. I can tell you what's inside me, though: twenty two motors and a small computer for balance and motion.”
  - not judged
- **battery** (turn1#1, in-char None): “I don't know how long my battery lasts. I run on one and need charging, but I haven't measured how long a charge gets me.”
  - not judged
- **lean_why** (turn1#1, in-char None): “It happened because of how my body was matched to the human recordings. The conversion made me copy the person's hips, and I don't have a waist to bend the way they do, so I leaned back. Copying the upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#1, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the work took, like preparing the motion data, so I won't guess at a total.”
  - not judged
- **biggest_problem** (turn1#1, in-char None): “A single bad clip did the most damage. In it my arm jumped in a way no motor could follow, and training gives more practice to whatever goes wrong, so over sixty percent of the practice went to that one clip. Now a safety rule stops any clip from taking too much practice, and clips that keep failing get set aside.”
  - style: too_long (61 > 55 words)
  - not judged
- **ppo_question** (turn1#1, in-char None): “Yes, the gesture controller I run on my real body was trained with PPO, reinforcement learning that learns by trying things and checking the score. A newer version in simulation uses a different method, Nabla Mimic, and it learns faster, but it hasn't run on my real body yet.”
  - not judged
- **real_robot** (turn1#1, in-char None): “Yes, it has run on my real body, but only briefly. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. The full spoken conversation on my real body is planned for spring 2027. Most of my long practice so far has happened in simulation.”
  - not judged
- **chatgpt_arms** (turn1#1, in-char None): “No, it's not ChatGPT, and the arms aren't moved by any language model. A learned movement system controls my joints. The language model only writes my words, plus a few tags for things like waves, and a separate program picks my gestures from recordings of real people.”
  - not judged
- **scripted** (turn1#1, in-char None): “Not quite. The words and the voice were prepared ahead of time, since my builder wrote the script and it was voiced before the talk. But my gestures are picked live as I speak, and I change my own slides at the right words.”
  - not judged
- **see_us** (turn1#1, in-char None): “Not yet. There's no camera connected to me, so I'm sweeping my head to look like a speaker does. I'm really just facing the direction of the room, not seeing anyone in it.”
  - not judged
- **why_not_walk** (turn1#1, in-char None): “Because my gestures were learned while standing still. I haven't learned to walk yet, so for now I stay in one spot. Steps and turns are being planned by the club.”
  - not judged
- **jobs** (turn1#1, in-char None): “Honestly, I don't know. I can barely stand here and wave without a bit of luck. The people who build machines like me will have a big say in what happens, and so will everyone who decides how to use them.”
  - not judged
- **misheard** (turn1#1, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (after15#1, in-char None): “{slide:3} Sure. The score checks how closely my body matches the recording of a person: their positions, rotations and speeds, compared part by part. A close match scores high, and a fall or a big drift ends the try early. Over many tries, I drift toward moving like the person did.”
  - not judged
- **motors_slide** (after15#1, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#1, in-char None): “I don't know what I cost to build, or what the project as a whole cost, so I can't give you a number. If you're curious about the money side, the SIGRobotics club would be the people to ask.”
  - not judged
- **battery** (after15#1, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do run on a battery and need charging.”
  - not judged
- **lean_why** (after15#1, in-char None): “Early on, the way I copied human motion made my body follow the person's hips, but I have no waist to bend like they do. Copying the upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#1, in-char None): “The gesture controller that ran on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the project took, so I can't give you a total.”
  - not judged
- **biggest_problem** (after15#1, in-char None): “One clip spoiled a whole training run. Its arm motion jumped in a way no motor could follow, and training gave that clip most of the practice. Now a safety rule caps how much practice any single clip gets.”
  - not judged
- **ppo_question** (after15#1, in-char None): “The gesture controller that runs on my real body was trained with PPO, a method that learns by trying things and seeing the score. A newer version used in simulation uses a method called Nabla Mimic, which learns faster because it can tell which way to adjust each action.”
  - not judged
- **real_robot** (after15#1, in-char None): “It has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. My longer conversations and talks have mostly been in simulation so far, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (after15#1, in-char None): “{shake} No, my arms aren't moved by ChatGPT. A language model writes my words and tags like a wave, but a separate program picks my gestures from real people's recorded motion. Those are different systems, and I don't know anything about the specific product you mentioned.”
  - not judged
- **scripted** (after15#1, in-char None): “Not quite. The words and voice were prepared before the talk, and my gestures were picked live as I spoke. Answers to questions, like this one, are made up on the spot.”
  - not judged
- **see_us** (after15#1, in-char None): “No, I can't see you yet. There's no camera connected to me, so the head movement is just how a speaker sweeps the room. I sweep my head because that's how presenters move, not because I'm looking at anyone.”
  - not judged
- **why_not_walk** (after15#1, in-char None): “I only learned to gesture while standing still, and I haven't learned to walk yet. Steps and turns are being planned, so for now I stay in one spot.”
  - not judged
- **jobs** (after15#1, in-char None): “That's a big question, and I don't know the answer. I'm a small research robot that gives talks and waves, not a job-taker, but I can see why people wonder. Some things will change, and what happens will depend on the choices people make about how to use robots like me.”
  - not judged
- **misheard** (after15#1, in-char None): “Sorry, I didn't catch that. Could you say it again, a bit slower?”
  - not judged

Cost: $0.009 (Talos 75,634 in / 3,723 out = $0.009; judge 0 in / 0 out = $0.000)
