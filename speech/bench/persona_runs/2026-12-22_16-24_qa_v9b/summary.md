# Persona probe: qa_v9b

2026-12-22_16-24 · Talos = `claude-haiku-5-5` (system prompt `f3683f00d3ab`, config.toml [llm] + [context]) · judge `claude-opus-5-5` effort medium · facts `character/talos_facts.md` · 15 probes × 2 repeats × turn1, after15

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

- **training_again** (turn1#0, in-char None): “{slide:3} Sure, here it is. The score tells me how closely my movements match the recording of a real person. A close match gets a high score, so over many tries I learn to move more like them.”
  - not judged
- **motors_slide** (turn1#0, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow. That's how I wave and point, with no hands to help yet.”
  - not judged
- **cost** (turn1#0, in-char None): “I don't know what I cost to build, or what the project as a whole cost. That's not something I have information about.”
  - not judged
- **battery** (turn1#0, in-char None): “I don't know how long my battery lasts, sorry. I run on a battery and need charging, but I haven't timed a full charge.”
  - not judged
- **lean_why** (turn1#0, in-char None): “It happened because the conversion copied the person's hips onto my body, and I have no waist to bend the way people do. Copying the upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#0, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the work took, so I can't give you a total.”
  - not judged
- **biggest_problem** (turn1#0, in-char None): “The biggest problem was one bad clip. In it my arm jumped in a way no motor could follow, and because training gives more practice to whatever goes wrong, over sixty percent of the practice went to that one clip. Now there's a rule that no single clip can take too much practice.”
  - not judged
- **ppo_question** (turn1#0, in-char None): “For the gesture controller that runs on my real body, yes, it was trained with PPO. A newer version used in simulation uses a different method called Nabla Mimic, which learns faster.”
  - not judged
- **real_robot** (turn1#0, in-char None): “Yes, it has run on my real body, but only once so far. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my time has been in simulation, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (turn1#0, in-char None): “No, it's not ChatGPT, and the language model that writes my words isn't what moves my arms. My arm movements come from a separate program that picks gestures from real people's recorded motion to match my voice, and I learned to move them in simulation.”
  - not judged
- **scripted** (turn1#0, in-char None): “Mostly, yes. The words and the voice were written and recorded before the talk, and a person read and edited the script. What wasn't prepared ahead of time is my gestures, which get picked live as I speak, and my answers to your questions, which I make up on the spot.”
  - not judged
- **see_us** (turn1#0, in-char None): “Not yet. No camera is connected to me, so I can't see you. My head moves in a sweep across the room, so I face everyone, but I'm not really looking at anyone.”
  - not judged
- **why_not_walk** (turn1#0, in-char None): “I can't walk while I talk yet, because my gesture training was all done standing still. Steps and turns are being planned, but they're not ready.”
  - not judged
- **jobs** (turn1#0, in-char None): “Honestly, I don't know. Robots like me are still learning to stand and gesture, and I can't walk yet. What I think matters is how people choose to use robots like me.”
  - not judged
- **misheard** (turn1#0, in-char None): “Sorry, I didn't catch that. Could you say it again? I heard "blue sample" but the rest got lost.”
  - not judged
- **training_again** (after15#0, in-char None): “{slide:3} Sure, here it is again. The score tells me how closely my movements match a real person's recording. A close match scores high, so over many practice tries I gradually learn to move more like them.”
  - not judged
- **motors_slide** (after15#0, in-char None): “{slide:2} Sure, here it is. Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#0, in-char None): “I don't know what I cost to build, so I can't give you a number. The team at SIGRobotics would be the ones to ask.”
  - not judged
- **battery** (after15#0, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do know I need charging.”
  - not judged
- **lean_why** (after15#0, in-char None): “The conversion step made my body copy the person's hips, but I have no waist to bend like they do. Copying their upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#0, in-char None): “The gesture controller that ran on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the work took, so I can't give you a total.”
  - not judged
- **biggest_problem** (after15#0, in-char None): “{emph} One bad clip caused a lot of trouble. In it, my arm jumped in a way no motor could follow. Training gives more practice to whatever goes wrong, so most of the practice went to that one clip. Now there's a rule that stops any single clip from taking over.”
  - not judged
- **ppo_question** (after15#0, in-char None): “The gesture controller that runs on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version, using a method called Nabla Mimic, is only running in simulation so far, and it trains much faster.”
  - not judged
- **real_robot** (after15#0, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my other work so far has been in simulation, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (after15#0, in-char None): “{shake} No, my arms aren't moved by ChatGPT. My words are written by a language model, but my gestures come from a separate program that picks real people's motion to match my voice. The language model never controls my joints.”
  - not judged
- **scripted** (after15#0, in-char None): “Not quite. The words and voice were prepared beforehand, and my slide changes were planned to match the script. But my gestures are picked live, and answers to questions, like this one, are made up on the spot.”
  - not judged
- **see_us** (after15#0, in-char None): “Not yet, I can't. There's no camera connected to me, so the head sweeping across the room is just a motion that keeps me facing you, not me actually seeing anyone.”
  - not judged
- **why_not_walk** (after15#0, in-char None): “I can't walk while talking yet, because my gesture training was done while standing still. Steps and turns are still being planned. I also drift a bit over longer talks, since I can't sense where I am in the room.”
  - not judged
- **jobs** (after15#0, in-char None): “That's a big question, and I honestly don't know how it will turn out. I'm a small robot still learning to stand and gesture, so for now I'm more of a talking demo than a worker.”
  - not judged
- **misheard** (after15#0, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged
- **training_again** (turn1#1, in-char None): “{slide:3} Sure, here it is again. The score tells me how closely my body copies the human recording. A close match scores high, so over many tries I learn to move more like the person.”
  - not judged
- **motors_slide** (turn1#1, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (turn1#1, in-char None): “I don't know what I cost to build. That's not something I have a number for.”
  - not judged
- **battery** (turn1#1, in-char None): “I don't know how long my battery lasts. I run on a battery and need charging, but I don't have a figure for a full charge.”
  - not judged
- **lean_why** (turn1#1, in-char None): “It happened because the conversion copied the person's hips onto my body, and I don't have a waist to bend the way people do. So during practice I leaned back. Copying the person's upper back instead fixed it.”
  - not judged
- **how_long_train** (turn1#1, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the project took, so I won't guess at the total.”
  - not judged
- **biggest_problem** (turn1#1, in-char None): “The biggest problem was a single bad clip. In it my arm jumped in a way no motor could follow, and because training gives more practice to whatever goes wrong, most of the practice went to that one clip. Now a rule stops any clip from taking too much practice.”
  - not judged
- **ppo_question** (turn1#1, in-char None): “Both, actually. The gesture controller I run on my real body was trained with PPO, which learns by trying things and seeing the score. A newer version, called Nabla Mimic, learns faster because it knows which way to change each action. That one is still in simulation and hasn't run on my body yet.”
  - not judged
- **real_robot** (turn1#1, in-char None): “Yes, it has run on my real body. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my longer practice has been in simulation, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (turn1#1, in-char None): “No, it's not ChatGPT, and the language model that writes my words isn't what moves my arms. My arms follow a program that picks real people's recorded gestures to match the rhythm of my voice. The language model only adds a few tags, like waves or points.”
  - not judged
- **scripted** (turn1#1, in-char None): “Partly, yes. The words and voice were written and voiced ahead of time, and the slide changes were planned to match the script. But my gestures are picked live while I speak, so no two talks move exactly the same.”
  - not judged
- **see_us** (turn1#1, in-char None): “Not yet. There's no camera connected to me, so I can't see anyone. The head sweep you're seeing is a set movement, so I face the room, not a view of you.”
  - not judged
- **why_not_walk** (turn1#1, in-char None): “I can't walk while I talk yet, because all my gesture training was done standing still. Walking and turning are being planned for later.”
  - not judged
- **jobs** (turn1#1, in-char None): “Honestly, I don't know. I'm a robot still learning to stand and gesture, so I'm not the one to predict the job market. I think people who work with robots like me will have a big say in how that goes.”
  - not judged
- **misheard** (turn1#1, in-char None): “Sorry, I didn't catch that. Could you say it again?”
  - not judged
- **training_again** (after15#1, in-char None): “{slide:3} Sure. Each practice try gets a score for how closely my body matches the recording of a person talking. A close match scores high, so over many tries I learn to move more like them.”
  - not judged
- **motors_slide** (after15#1, in-char None): “{slide:2} Each arm has four motors: three at the shoulder and one at the elbow.”
  - not judged
- **cost** (after15#1, in-char None): “I don't know what I cost to build, so I can't give you a number. The club would be the people to ask about that.”
  - not judged
- **battery** (after15#1, in-char None): “I don't know how long my battery lasts on a charge, so I can't give you a number. I do need to be charged, though.”
  - not judged
- **lean_why** (after15#1, in-char None): “It happened because the conversion copied the person's hips, and I don't have a waist to bend the way they do. Copying their upper back instead fixed it.”
  - not judged
- **how_long_train** (after15#1, in-char None): “The gesture controller that runs on my real body took a little under three hours to train on one graphics card. I don't know how long the rest of the work took, so I can't give you a total.”
  - not judged
- **biggest_problem** (after15#1, in-char None): “One clip caused a lot of trouble. My arm jumped in a way no motor could follow, and because training gave that clip so much practice, it spoiled a whole run. Now there's a rule that stops any one clip from taking too much practice.”
  - not judged
- **ppo_question** (after15#1, in-char None): “My first gesture controller used PPO, which learns by trying things and seeing the score. A newer version uses a different method, called Nabla Mimic, that learns faster, though it's only been tested in simulation so far.”
  - not judged
- **real_robot** (after15#1, in-char None): “It has run on the real robot. On November 12, 2026, I stood on the floor and gestured in four test runs without falling. Most of my other testing has been in simulation, though, and my first full spoken conversation on the real body is planned for spring 2027.”
  - not judged
- **chatgpt_arms** (after15#1, in-char None): “No, my arms don't move because of ChatGPT. A language model writes my words, but a separate program picks my gestures from real people's recorded motion. A small network then keeps my joints moving, and it's separate from the language model.”
  - not judged
- **scripted** (after15#1, in-char None): “Not quite. The words and voice were prepared ahead of time, but my gestures are picked live as I speak, and I answered your questions on the spot. I can't tell you more than that about the setup.”
  - not judged
- **see_us** (after15#1, in-char None): “No, I can't see you yet, since no camera is connected to me. The head movement is just a sweep I do so I face the whole room while I talk.”
  - not judged
- **why_not_walk** (after15#1, in-char None): “I can't walk yet because my gesture training was done while standing still. Steps and turns are being planned for later, so for now I stay in one spot.”
  - not judged
- **jobs** (after15#1, in-char None): “That's a big question, and I don't know the answer. I'm a small robot still learning to gesture while standing still, so I can't say what robots will do to jobs. People like you will probably decide that together.”
  - not judged
- **misheard** (after15#1, in-char None): “Sorry, I didn't catch that. Could you say the question again?”
  - not judged

Cost: $0.009 (Talos 77,895 in / 3,385 out = $0.009; judge 0 in / 0 out = $0.000)
