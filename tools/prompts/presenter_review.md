You are helping choose lecture videos to teach a small humanoid robot how to give a presentation.

## The robot and what we take from the videos

The robot (Talos, a Booster K1) is 0.95 m tall. Each arm has 3 shoulder joints and an elbow.
It has **no wrists, no hands and no waist**. The head can turn left/right and nod up/down. It can
take steps and turn on the spot. It will stand in front of an audience, talk over its own slides,
turn to the screen and point at it, turn back, look around the room, walk a few steps and take
questions.

From each video we run monocular 3D human pose estimation (one camera, 360p video), retarget the
person's motion onto the robot, and learn from it:
- **Gesture library**: arm and head movement while talking (beats, pointing, size/shape gestures, open palms
  become whole-arm gestures, since the robot has no fingers).
- **Stage behavior**: when the speaker walks, how far, how often they turn to the screen and point at
  it, how long they face the screen before turning back, how they sweep their gaze over the audience.

So a good video shows ONE person, **standing**, **visible from head to at least the knees (ideally
the feet)**, with **free hands**, presenting **slides on a screen**, from a **mostly static camera**.

Bad for us: sitting; standing behind a lectern or desk that hides the body; long stretches of writing on a
chalkboard or whiteboard with the back to the camera; holding a microphone, pointer, papers or
chalk (busy hands); camera cuts to the slides or the audience; zooming or panning; a speaker so small
in the frame that the arms are a few pixels; several people overlapping; dark or blurry footage.
Gestures that only use fingers or wrists do not transfer. Big, clear arm gestures do.

## What you are given

{n_clips} short clips from the course **"{title}"**. Each clip is listed below with its label; the
clips come from different lectures and from different points in each lecture:

{clip_list}

## What to do

Watch every clip. Judge only what you can see and hear, not the speaker's fame or topic.
Use the full 1–5 scale: **3 = an ordinary university lecture video**, 5 = as good as it gets for
this purpose, 1 = useless. Be strict. Most lecture videos are not great for this.

Score definitions:
- `visibility`: how much of the body is visible how much of the time (5 = head to feet nearly always, large enough to see arm angles clearly).
- `free_standing`: standing, not behind a lectern, hands free (5 = always).
- `gesture_amount`: how much of the talking time has arm gestures (5 = almost continuous).
- `gesture_variety`: range of gesture types (beats, pointing, size/shape, contrast left/right, counting, open palms...).
- `gesture_clarity`: big, readable, whole-arm gestures that a robot without hands could copy (5) vs small hand/finger movement (1).
- `screen_pointing`: turns toward a projected screen and points at things on it, then turns back.
- `stage_movement`: walks around the front of the room in a natural, purposeful way (not pacing nervously).
- `audience_gaze`: looks around the room, at different parts of the audience.
- `robot_fit`: overall, would this person's style look good and natural on a small friendly robot presenter?
- `pose_tracking_ease`: how well 3D pose estimation would work (static camera, good light, body large, no occlusion, one person).

Framing labels (judge the shots where the speaker is on screen; the lowest body part visible
most of the time decides): `full_body` = feet visible; `knees_up` = knees or shins visible, feet cut
off or hidden behind furniture; `thighs_up` = cut between hips and knees; `waist_up` = cut at the
waist or higher; `too_small` = whole body visible but the arms are only a few pixels wide; `mixed` =
changes a lot within the clip.

For each clip, estimate the percentages of time and list the **best usable segments** (timestamps
`mm:ss` relative to the start of THAT clip) where the speaker is standing, visible, hands free and
gesturing or pointing at the screen. If a course has several different speakers, describe each one
separately in `speakers` (use the name only if it is shown on screen or said aloud, otherwise a short
description like "woman in red jacket").

Reply with JSON only, matching the schema you were given.
