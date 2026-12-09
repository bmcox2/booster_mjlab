# Barge-in: talking over the robot stops it

Step 5 of `plans/speech_plan.md`, written 2026-11-24. **Status: B1 done 2026-11-24** (tests pass; sim replay of an
interrupted reply clean: idle 0.23 s after the cut, no falls; live headset test passed). **B2 done 2026-11-24**. **B3 built 2026-12-08** (canceller, simulator, body duck, word check,
tuned settings, robot seams; 35 speech tests); left: switching it on in a live headset test (B3 check), then B4 on
the K1. Replaces that step's short task list with a build plan for the
code as it is now (streamed replies, live gestures, `SPEECH_PROFILE=robot`).

Who: **[me]** = Claude builds it, **[you]** = needs you (listening, judging, talking), **[robot]** = needs robot time.
Each phase has a check; don't start the next phase until it passes. B1–B3 need only the laptop.

## What it should do

1. **Interrupt.** You start talking while the robot is speaking → its voice gets quieter right away, and stops if
   you keep talking. The LLM stream, the TTS pieces not yet voiced, and the gesture plan are all cancelled; the robot
   returns to its listening idle and answers what you said.
2. **Ignore backchannels and noise.** A short "yeah" or "mm-hm", a cough, the motors, and **its own voice** must not
   stop it.
3. **Keep history honest.** The robot's message in the history holds only the words you heard, ending with "...", so
   the LLM knows it was cut off there.
4. **Fix early turn ends.** You pause, the robot decides you're done and starts thinking, then you keep talking
   (log 2026-11-10: pauses > 1 s after a complete sentence). If you start again **before its voice starts**, the half-made
   reply is dropped and your two utterances become one turn.

## How it works (the design in one picture)

```
mic (always on) ─► Silero VAD ─┬─► Endpointer (as now) ─► next utterance (your interruption included, with pre-roll)
                               └─► BargeIn detector  (only while the robot talks or thinks)
                                     │ louder than the predicted echo + speech ≥ min_speech_ms  ─► DUCK (volume × 0.3)
                                     │ still speaking at confirm_ms                             ─► STOP  (cancel turn)
                                     └ speech ended before confirm_ms                           ─► UNDUCK (a backchannel)
STOP ─► CancelToken.set() ─► LLM stream closed · TTS worker drops pieces · Player flushed · POST /cancel to gestures
```

Two parts that change the current code:

- **Half-duplex → full-duplex.** Today `loop.hands_free` calls `listener.pause()` for the whole turn (`vad.py`
  drops mic frames while the robot talks, then waits `echo_tail_ms`). From now on the mic stays on and every frame
  still goes to the Endpointer, so the interruption is captured from its first syllable and becomes the next turn.
- **Echo: "is this the person or the robot's own voice?"** The robot knows exactly what it is playing. The detector
  compares the mic loudness with the loudness the robot's own voice should cause at the mic:
  `predicted echo = playback loudness × echo ratio`. The echo ratio is learned **during each reply** while nobody
  interrupts (median of mic loudness / playback loudness), so it adapts to the volume and the room. Speech only counts
  when the mic is `echo_margin_db` louder than the predicted echo. Use the **max playback loudness over ±100 ms**
  (output + input latency). On the laptop, PipeWire's echo canceller can do more (B3); on the K1, B4 measures which
  option works (Booster's echo-cancelled stream, own echo cancelling, or this loudness gate alone).

Why duck first, then stop: VAD needs ~300 ms to be sure someone is speaking, and a backchannel is ~300–500 ms long.
Ducking at ~0.3 s feels responsive; stopping only at ~0.7 s keeps "mm-hm" from killing the reply.

**From Reachy Mini's conversation app (added 2026-11-24, `reference/industry.md`).** Pollen's open-source app does the same
duck → confirm → stop, with two differences we adopt:
1. **Duck earlier, undo faster.** They duck (to 25 %) on the first VAD *candidate*, not after 300 ms, and restore
   the volume after 64 ms of silence if it wasn't speech. A false duck costs a short dip; a false stop costs a
   sentence. So the duck can fire early and often; only the stop needs to be strict. B3 tunes `min_speech_ms`
   (the duck time) separately from `confirm_ms`, trying 100 / 200 / 300 ms, and counts false ducks per reply.
2. **The body ducks too ("physical listening").** When their robot hears a possible interruption, its idle and
   moves go still until the decision. Ours: on a duck, the arm gestures shrink toward the calm pose and the head
   holds, through the existing `Modulation` (`gesture/context.py`, the same arm-gain knob moods use); unduck
   restores them; stop hands over to `/cancel` as before. The person sees the robot react to them within
   ~0.2 s, before the voice stops: the first piece of the listening work (`plans/listening_plan.md`).

## Settings

`[bargein]` in `speech/config.toml` is the source of truth (each line commented with why); robot overrides in
`config.robot.toml`. As tuned 2026-12-08:

```toml
[bargein]
enabled = false        # true = it acts (ducks, stops); with shadow = true it only logs
shadow = true          # laptop default for recording; the robot keeps both off (half-duplex) until B4
key = true             # Enter while it talks = interrupt
merge_before_audio = true
threshold = 0.5        # Silero, on the cancelled mic
min_speech_ms = 200    # -> duck: the body goes still (body_duck_gain 0.4); the voice keeps its volume (duck_gain 1)
confirm_ms = 500       # still talking -> stop
unduck_ms = 100        # a gap this long ends a run
word_check = true      # a shorter run is transcribed: stop words / 3+ words -> stop, else go on
aec = "webrtc"         # or "none" when the mic source already cancels (Booster naec)
[bargein.simulate]     # laptop + headset rehearsal of robot acoustics (settings, or the probe's ir.wav / noise.wav)
[audio]                # mic_source / speaker_output: "sounddevice" or "booster_sdk"
```

## Phases

### B1. Cancel plumbing, triggered by a key (1–2 sessions, laptop + headset)

Goal: everything a cancel must stop does stop, cleanly, before any detection exists. A headset has no echo, so
this is testable now.

[me]
1. `speech/src/speech/cancel.py`: `CancelToken` (a `threading.Event` plus `reason`, `at` time).
2. **LLM** (`llm.py`): `StreamingModel.reply(..., cancel=None)` checks the token on every streamed piece and stops
   reading. Leaving the loop closes the HTTP stream (Anthropic: the `with ... stream` block exits; OpenAI client:
   the generator closes). No empty-reply nudge and no fallback provider after a cancel. `reply` returns
   `cancelled: true`.
3. **TTS + Player** (`streaming.py`):
   - TTS worker: check the token before each `synthesize` and before `player.add` / `emit("piece")`; a piece voiced
     after the cancel is thrown away (a Cartesia request in flight finishes and is discarded, ≤ 0.3 s).
   - `Player.set_gain(g)` (multiply in the callback, ramped over ~20 ms so it doesn't click) and `Player.cancel()`:
     clear the queue, fade the current block out over ~20 ms, set `done`. Record **samples heard** =
     samples handed out − `latency × rate`.
   - `stream_reply` returns early on cancel; `tts_info` gets `interrupted_at_s` (into the reply audio) and
     `heard_text`: the words whose `start` < `interrupted_at_s` (word timings already exist per piece).
   - Run the LLM call inside `stream_reply` so a cancel during "thinking" also works (it already runs there; the
     caption loop needs to exit on the token too).
4. **History** (`loop.py`, `llm.session_history`): an interrupted turn saves `reply.json` with `text` = heard text +
   "..." and `full_text` = what the LLM wrote; history reads `text`, so nothing else changes. One line in the system
   prompt: if an earlier message ends with "...", you were cut off there; don't repeat or finish it unless asked.
   ("..." rather than a dash: the prompt already tells the LLM never to write dashes.) A reply cancelled before any audio played saves `text: ""` (`session_history` already skips those).
5. **Key trigger:** while a reply plays, Enter in the terminal (a small stdin thread) sets the token. Ctrl+C stays
   "quit".
6. **Gestures:** `GestureClient.cancel(at)` posts `/cancel {turn, at}` and drops this turn's queued events.
   `gesture/live.py` handles `cancel`: `stream.interrupt(now_frame)` then `stream.end_reply(...)`.
   `MotionStream.interrupt(f)` (`gesture/stream.py`): cut the timeline at `f + margin_s` (set `self.n` there, and
   `n_pub` under the lock so the control loop never reads the old speaking frames) and call
   `extend_idle(earliest=cut)`: `place` already crossfades from the cut at the safe seam speed. Logged in
   `pieces.jsonl` (`interrupted: true`). `booster_deploy` needs **no change**: it only reads the 50 Hz stream.
7. **Replay:** `live.replay_events` emits `/cancel` for turns whose `tts.json` has `interrupted_at_s`, so an
   interrupted session can be replayed into the sim and into `fake_robot.py` (same path the robot uses).
8. Tests (`speech/tests/test_bargein.py`): Player cancel and heard-sample count on a fake callback; heard text from
   word timings; history after an interrupted turn; LLM cancel with a fake `_stream`; chunker/worker exit with no
   leftover thread. `tests/test_gesture_*`: `MotionStream.interrupt` leaves no gap and no seam faster than
   `max_seam_speed`.

[you] With the headset and `uv run gesture live` open: 5 long replies ("tell me a story about..."), press Enter
in the middle of each, then ask something.

**Check:** voice stops within 0.1 s of Enter (the log's `bargein_stop − key` time); the next answer doesn't repeat
or continue the cut reply; `reply.json` of the cut turn ends at the last word you heard; the sim K1 goes to idle
without a jerk; no thread or audio left over after 5 cancels (`timing.json`, no warnings).

### B2. Full-duplex listening + recordings, detector in shadow mode (1 session, laptop)

Goal: the mic stays on while the robot talks, and we record what it hears then, so B3 can be tuned on real data.

[me]
1. **Built as** `speech/src/speech/duplex.py` (`DuplexConversation`): the main thread reads every mic frame, each
   turn runs on a worker thread, the robot state comes from the turn thread + Player. `vad.Listener` is unchanged
   (its frames / VAD / Endpointer are used directly); the old half-duplex loop runs when `shadow` and `enabled` are
   both false (`config.robot.toml` sets that until B4). While the robot speaks, only frames the detector calls "the
   person" reach the Endpointer, so its own voice never becomes a turn; after its voice stops the Endpointer is reset
   and `echo_tail_ms` ignored, unless a real stop happened. In shadow mode, what you say over it is saved
   (`heard_NN.wav`) and ignored.
2. **Recording:** during each reply write `speech/runs/<session>/turn_NN/duplex.wav`: 2 channels at 16 kHz, mic and
   what the Player sent (resampled 24 → 16 kHz), aligned on `time.monotonic()` (both callbacks already stamp it).
   This pair is the test data for every later setting.
3. `speech/src/speech/bargein.py`: `BargeInDetector.feed(t, mic_rms, prob, playback_rms) -> (person, None | "duck" |
   "stop" | "unduck")`, the learned echo ratio, and `bargein.json` per turn (every decision, mic dB, predicted echo dB,
   VAD probabilities). In **shadow** mode it only logs. **Bench finding (synthetic, 2026-11-24):** the echo ratio must
   be learned as the 90th percentile of mic − loudest-nearby-playback, not the median (median: −35 dB for a true
   −20 dB echo, 6 false ducks per reply; 90th: −20.5, none), and only from frames that fit the current echo
   prediction (else a long interruption teaches it to expect a loud echo: −0.7 dB after one).
4. **Early turn end merge:** in state `thinking` (turn ended, no audio yet), speech ≥ `min_speech_ms` at the normal
   threshold cancels the reply. The next utterance's audio is the previous utterance + the new one, transcribed once.
5. `speech/bench/bargein_bench.py`: replays every `duplex.wav` through the detector with any settings and counts
   false triggers (robot alone) and catches (with a label file: when you started talking), **separately for ducks
   and stops** (false ducks per reply, false stops in total).

[you] On the **laptop speakers** (no headset): 10 replies where you stay silent, 10 where you talk over it, 5 with a
short "yeah" in the middle, 3 where you pause ~1.5 s mid-thought and keep talking. Start each interruption with
"wait": the bench finds that word in the transcript and uses it as the label (no labelling by hand).

**Check:** 28 recordings with both channels in sync (a clap test: playback and its echo line up within 30 ms); the
early-turn merge works in all 3 pauses; shadow log exists for every turn.

### B3. Detection on the laptop speakers (1–2 sessions, laptop)

**Findings 2026-11-24 (first laptop-speaker session `speech/runs/2026-11-24_01-40-07`, 11 turns, shadow mode):**
- Recording works: mic ↔ speaker lag constant within each turn (GCC-PHAT, same value in every 2 s window), 32–71 ms
  between turns. Shadow detector: 0 false stops, 2 false ducks; caught 2 of 4 interruptions (stop 0.6 s after
  "wait"), missed 2–12 s of continuous talking in turn 8.
- **The laptop is a poor stand-in for the robot.** Your voice at the built-in mic is only ~5 dB above the robot's
  echo and ~9 dB above the background noise (fan: −32 dB); the echo itself is only ~7.5 dB above that noise. A level
  gate can't separate 5 dB, and no echo canceller can beat the noise floor.
- PipeWire's WebRTC echo canceller (`~/.config/pipewire/pipewire.conf.d/60-echo-cancel.conf`): with noise
  suppression and gain control off, 3–5 dB more than a control that bypasses it, i.e. about nothing here. A
  hand-written frequency-domain NLMS on `duplex.wav` (offline): 40–61 dB on synthetic echoes of white noise, but only
  5–13 dB on a synthetic echo of real speech within a 5 s reply (too slow on speech) and ≤ 5 dB on the real turns.
  In-process echo cancelling would need a real library (Speex MDF / WebRTC AEC3), and is only worth it on hardware
  whose mic noise allows it.
- Talking over it for 10 s raised the learned echo level by 7 dB (deafer as you talk). Skipping frames near
  "maybe the person" made it worse (29 false ducks); kept the margin guard.

**2026-12-08: in-process echo cancelling works.** WebRTC's audio processing (AEC3, the canceller in Chrome) ships
inside the LiveKit Python SDK (`livekit`, `rtc.AudioProcessingModule`; ready-built wheels for x86 **and the K1's
aarch64**, 28 MB, 1.2% of one laptop core, no system setup). We feed it the exact samples the Player sends, so it
needs no PipeWire / PulseAudio configuration, on the laptop or the robot. Offline on the B2 recordings:
- echo removed: **17–27 dB** on the 6 real quiet turns (60 dB on a clean synthetic room echo of real speech);
- double-talk (a test-set voice mixed in at the level you spoke at): person over echo **+5 dB → +21–28 dB**, the
  person's own voice loses ~1 dB (up to 5).
So the detector gets a 20+ dB gap instead of 5, on the laptop speakers. The laptop finding above (no canceller can
beat the noise floor) still holds; the gain comes from the residual being pushed under the noise floor while your
voice stays above it.

**B3 status 2026-12-08:** built: echo canceller stage, echo simulator (live + bench), body duck, mic source seam
(`speech/mic.py`: sound card, or the Booster SDK stream from its 1.6.3 example, tested against a fake SDK), echo
probe (`bench/echo_probe.py`, rehearsed on the laptop: delay 47.6 ms, matches B2), robot switches documented in
`config.robot.toml`; bench re-scored B2 with the canceller: **all 3 stops were you talking (0 false stops)**, but
0.7–1.4 s late. Headset session + tuning + word check: see below. Left: the live test with it switched on.

**B3 headset session 2026-12-08** (`speech/runs/2026-12-08_12-52-42`, 30 turns, `notes/guides/barge_in_test_script.md`; the
simulator was off live, the bench added echo afterwards: `bench/bargein_sweep.py`, 24 settings × 5 echo levels):
- Quiet replies: **0 false ducks and 0 false stops in every setting at every echo level**, up to an echo louder than you.
- Merge worked (line 27: the reply to "Can you tell me…" was dropped and the whole sentence answered).
- **The canceller has a double-talk limit:** when the robot's echo at the mic is louder than your voice, WebRTC's
  canceller removes your voice with it (at +8.5 dB echo over you: your first second came out at the residual level;
  Silero 0%). Its aggressiveness can't be set through livekit. Long interruptions caught: you +11.5 dB over the echo 7/7,
  +6.5 dB 6/7, +1.5 dB 5/7 (0.70 s), echo 3.5 dB over you 1/7.
- **Settings chosen:** `threshold` 0.5 (was 0.7), `confirm_ms` 500 (was 700), `min_speech_ms` 300, `unduck_ms` 100:
  long interruptions stopped **0.51 s** after you start (no echo); one-word backchannels never stop it; "Oh, nice"
  (0.64 s) does. Short "Stop." / "Wait…" are as short as backchannels: a length rule can't tell them apart
  (`unduck_ms` 250–400 caught them but backchannels then stopped it 4–5 of 5 times) → the words must decide (next).
- **Requirement for the K1 (B4):** at the mic, a person ~1 m away must be **≥ ~5 dB louder than the robot's own voice
  after Booster's / our processing**. `bench/echo_probe.py` measures the robot's side; if it's louder: Booster's `naec`
  (a mic array can also aim away from its speaker), lower volume, or a clip-on mic.

**VAP bench 2026-12-08** (`speech/bench/vap_bench.py`, own uv script env, CPU; MaAI's pretrained English noise-robust
VAP + backchannel detector `bc_det`, channel 1 = you after the canceller, channel 2 = the robot's voice; same session,
read 0.3 / 0.5 / 0.7 s after you start). 14 events, so a hint, not a result:
- Headset, no echo: VAP's `p_now(you)` at 0.5 s puts every backchannel ≤ 0.24 (incl. "Oh, nice", which the length rule
  stops on) and 6/7 long interruptions ≥ 0.40 (turn 21 dips to 0.19, 0.54 at 0.7 s). "Wait…" 0.28 (borderline),
  **"Stop." 0.06: looks like a backchannel to it too** → the words still decide the short ones.
- `bc_det` fires on every backchannel (0.44–0.97) but also on interruptions that start with "wait" / "hmm" / "excuse
  me" (0.59–0.86): not a separator on its own.
- With simulated echo (0 / +5 dB) through the canceller, VAP gets worse than the rules: the canceller's double-talk
  loss erases the starts of turns 20–21 (p_now ≈ 0), and residual echo lifts `p_now(you)` to 0.6–0.87 in quiet replies.
- Verdict: not worth wiring in before B4. Rerun the bench on K1 recordings; if the robot's echo is low, try "stop if
  the rule fires or `p_now(you)` ≥ ~0.3 at 0.5 s" on a fresh session (this one picked the threshold).

**B3 live test 2026-12-08** (`speech/runs/2026-12-08_17-08-19`, switched on, headset, 39 turns): Parts A, B and D
went well (all 11 cuts were real interruptions; "Stop." caught by the word check; both mid-thought pauses merged).
Part C felt rough, but **not because of the detector**: its two checks there ("Mm-hmm", "Right") correctly let the
robot go on. Two causes, both fixed the same day:
- **The LLM copied the "..." of interrupted replies.** From turn 18, after 7 cut replies were in the history (stored as
  heard words + "..."), the model started *writing* stories that stop mid-sentence ("One night, she..."): short
  replies that end early, so your next "yeah" came after the end and became a turn of its own. Reproduced with the
  real model on that history (old format: 4/4 stories end in "..."); storing only the heard words without "..." still
  gave 4/4 stories cut mid-sentence. **Fix:** the history keeps whole sentences (up to the end of the sentence that
  was cut, `llm.whole_sentences`) and the cut point goes into your next message:
  `[interrupted: they heard only up to "...<last 8 words>"]` (`llm.interrupted_note`; system prompt explains it and
  says interruptions are no reason to shorten later answers). Same test: 4/4 stories end on a full sentence, 42–56
  words.
- **The volume dip felt unnatural** (quieter, then louder again on a backchannel). **Fix:** `duck_gain = 1.0`: full
  volume until it stops. The body duck (arms still, head holds) stays, untested by eye yet. Note for the K1: without
  the dip, the robot's echo stays at full level while you talk, so the ≥ 5 dB requirement must hold at full volume
  (the probe measures at full volume anyway).

**Free-form run 2026-12-08** (`speech/runs/2026-12-08_17-29-58`, 25 turns, off-script, testing limits): barge-in
behaved: a long cut-in answered cleanly (turn 4, "Well, who's Daedalus?" after a whole-sentence history), "Wait, hold
up" stopped it by the word check and merged with the next words (6–8), a late merge joined the audio correctly
(24 → 25). Found and fixed:
- The model replied with the literal marker `[unclear]` (turn 17, to a low-confidence "Job."; no marker had been
  added) and the voice said "unclear". Now `[unclear]` / `[interrupted: ...]` are stripped before the voice like
  `{tags}` (`context.MARKER`; other brackets stay: Orpheus voice directions), the chunker never cuts inside brackets,
  a reply that was only a marker says "Sorry, what was that?", and the prompt says the markers come from the system.
- "Listen." over the robot didn't stop it (one word, not a stop word): "listen" added to `STOP_WORDS`.
- Not barge-in: told it was "life or death" that it move its legs, the model answered with "call 911" in every turn
  (20–25). Prompt behavior, left as is.

**Revised B3 (2026-12-08): build everything so the robot is a config change.** The mic path becomes three swappable
stages, each chosen in `[bargein]` / `config.robot.toml`:

```
mic source  ──►  echo canceller  ──►  VAD + Endpointer + BargeInDetector  (unchanged)
sounddevice       "webrtc" (in-process, reference = Player output)
(later: Booster   "none"   (when the source already removed the echo: the SDK's naec stream)
 SDK naec / raw)
      ▲
 echo simulator (laptop + headset only): adds a robot-like echo of the Player's output + noise to the mic, from
 settings now and from impulse-response / noise WAVs measured on the K1 later (B4 step e)
```

[me]
Status 2026-12-08: steps 1, 2, 3, 4, 6 **done**; step 5 = the next live test; step 7 (added) **done**.

1. **Echo canceller stage** (`speech/src/speech/echo.py`): `EchoCanceller` interface; `WebRtcAec` (livekit APM, 10 ms
   frames, reference fed from the Player's output blocks in time order, both clocks `time.monotonic()`); `NoAec`.
   Used by `duplex.py` before the VAD, and by the bench (`--aec webrtc|none`) on `duplex.wav`. `duplex.wav` gets a
   third column (the cancelled mic) for listening; column 0 stays the raw mic so every setting can be re-run.
2. **Echo simulator** (`EchoSimulator` in `speech/src/speech/echo.py`): Player output → delay → room response
   (synthetic decay, or an impulse-response WAV measured by `bench/echo_probe.py`, used as measured) → added to the
   mic, plus noise (white at a level, or a noise WAV, e.g. K1 motors). Live in `duplex.py` (`[bargein.simulate]`),
   and offline in the bench (`--sim-echo-db`, `--sim-ir`, `--sim-noise`, ...), so one headset session can be replayed
   against many echo conditions. Recordings keep the raw mic (column 0), so the bench re-applies any of them.
3. **Body duck:** `GestureClient.duck(gain, at)` → `POST /duck {turn, gain, t}` in `gesture/live.py` → the arm gain
   ramps to `body_duck_gain` over ~150 ms and the head holds; `/duck {gain: 1}` ramps back over ~300 ms (to the mood's
   gain if a mood is on). Replay emits `/duck` from `bargein.json`, so it can be checked in the sim. Test: a duck →
   unduck leaves no seam faster than `max_seam_speed`.
4. **Tune** on the bench: the B2 laptop session with the canceller, and headset sessions with simulated echo at
   −10 / 0 / +10 dB relative to your voice. 0 false stops first, then catches, then the earliest duck.
   Done: `bench/bargein_sweep.py` (24 settings × 5 echo levels) → threshold 0.5, duck 200 ms, confirm 500 ms, gap 100 ms.
5. **Turn it on** (`enabled = true`, `shadow = false`) on the laptop with the winning setting.
6. **Robot readiness:** `livekit` in the speech dependencies (its aarch64 wheel is in `uv.lock`); `robot_install.sh`
   copies `speech/bench/` (the probe); the mic is swappable (`speech/mic.py`: sound card or Booster SDK capture
   stream) and so is the speaker (`streaming.SdkOutput`: Booster's PCM player), both from the SDK 1.6.3 example and
   tested against a fake SDK; `bench/echo_probe.py` rehearsed on the laptop, with a "you at 1 m" step that checks
   the K1 requirement directly; `config.robot.toml` lists the switches step by step; B4 rewritten below.
7. **Word check** (added 2026-12-08, was B5): a short burst that ends before `confirm_ms` is transcribed (Groq,
   ~0.35 s, the volume stays down meanwhile; gives up after 1 s): "stop", "wait", "hold on", "excuse me", ... or 3+
   words → stop; "yeah", "mm-hm", "right", "uh-huh" → go on (`bargein.say_stop`). On the headset session: Part B
   **9/9** caught (with "Stop." and the quiet "Wait…"), backchannels 1/5 stopped ("Oh, nice", by length), quiet
   replies 0. Bench: `--words`.

[you] Headset session (no echo; the simulator adds it), then a laptop-speaker session with the canceller.

**Check (from `plans/speech_plan.md` step 5, adjusted for the duck):** 0 self-interruptions over 10 replies; ≥ 9/10 real
interruptions stopped; ≤ 1/5 backchannels stopped the reply; volume drops ≤ 0.4 s and the voice stops ≤ 0.8 s after
you start talking (median, from `bargein.json`); ≤ 1 false duck per reply; in the sim, the arms visibly settle on a
duck and come back on a backchannel without a jerk; history matches what was heard. The same on the bench with the
simulated "K1-like" echo (+10 dB over your voice).

### B4. On the K1 (1–2 robot sessions)

Prerequisite: the onboard conversation works (`plans/robot_session_plan.md` stages 3 and 7 passed). The K1 is harder than the
laptop: speaker and mic board share a body, the speaker is loud (PCM 60%), and the motors and fans add noise. Everything
below is a settings change (`speech/config.robot.toml` lists them in order); no code should need to change.

**1. Probe** (`bench/echo_probe.py`, ~1 min per run; stand ~1 m in front, read the sentence when it says GO):

| Run | Settings |
|---|---|
| a | sound card mic (`k1_mic`), canceller `webrtc` (the default) |
| b | `--source booster_sdk --stream naec` (Booster's echo-cancelled mic) |
| c | `--source booster_sdk --stream naec --speaker booster_sdk` (if b leaves the robot's voice in: Booster's canceller may only know what its own player plays) |
| d | `--source booster_sdk --stream raw --channel 0` / `1` / `2` (if one channel is much quieter for the robot) |
| e | the best of a–d again with `gesture live --robot` moving the arms on the gantry (motor noise) |

Each prints the noise, the robot's voice at the mic, what the canceller removes, and **you over the robot's voice:
PASS ≥ +5 dB** (from the 2026-12-08 sweep: below that the canceller erases you along with the echo), plus how much of
you survives when you talk over it. Copy `runs/_echo_probe/` back to the laptop.

**2. Decide:**

| Finding | Settings |
|---|---|
| naec run passes | `mic_source = "booster_sdk"`, `sdk_stream = "naec"`, `aec = "none"` (+ `speaker_output = "booster_sdk"` if only c passed) |
| sound card / a raw channel passes with `webrtc` | keep it, `aec = "webrtc"` |
| nothing passes | lower `VOLUME` and probe again; a clip-on USB mic; or stay half-duplex (`shadow = false`, `enabled = false`: Enter still interrupts) |

**3. Rehearse on the laptop with the K1's acoustics:** `[bargein.simulate] ir` / `noise` = the chosen run's `ir.wav` /
`noise.wav`, headset, `notes/guides/barge_in_test_script.md`, then `bench/bargein_sweep.py` (and `bargein_bench.py --words`).
Re-tune if needed before the next robot session.

**4. On the robot:** one conversation in **shadow mode** with the motors on (`shadow = true`), bench on its recordings,
then `enabled = true`, `shadow = false` and the test script.

**Check:** the B3 numbers on the K1 with the tracker running; the arms go back to idle on every stop (no falls,
`check_run.py` clean); `bargein.json` of every turn copied back.

### B5. After it works (not part of this plan)

- A short "listening" reaction on a stop (head tilt toward you, `gesture` named move) instead of plain idle.
- "Stop" / "never mind" = stop without answering (the word check already stops on them; it still answers what you
  said next, which is usually right).
- Barge-in during tool calls (step 6): the body cancels running actions on the same token.

## Files touched

| File | Change |
|---|---|
| `speech/src/speech/cancel.py` (new) | `CancelToken` |
| `speech/src/speech/bargein.py` (new) | detector (duck / check / stop / unduck), echo ratio, word rule `say_stop`, duplex recording, `bargein.json` |
| `speech/src/speech/duplex.py` (new) | the always-on-mic conversation: robot state, merge, acting, background word checks, recordings |
| `speech/src/speech/echo.py` (new) | `ReferenceStream`, `WebRtcAec` / `NoAec`, `EchoSimulator`, `room_response` |
| `speech/src/speech/mic.py` (new) | mic sources: sound card, Booster SDK capture stream |
| `speech/src/speech/booster_audio.py` (new) | the shared Booster SDK `AudioManager` |
| `speech/src/speech/streaming.py` | Player gain / cancel / heard samples / level log / recording / echo reference; `SdkOutput` (Booster player); cancel in `stream_reply`; `heard_text` |
| `speech/src/speech/llm.py` | `cancel` in `reply`, no retry / fallback after a cancel |
| `speech/src/speech/vad.py` | `Listener` takes its mic from `mic.open_mic` |
| `speech/src/speech/loop.py` | cancel token per turn; key trigger; duplex mode; history text |
| `speech/src/speech/gesture.py` | `/cancel`; `duck()` → `/duck` |
| `src/booster_mjlab/gesture/context.py`, `stream.py`, `live.py` | `Modulation.drop_after` / duck; `MotionStream.interrupt` / `duck`; `/cancel` and `/duck` handlers, replayed |
| `speech/config.toml`, `config.robot.toml` | `[bargein]`, `[bargein.simulate]`, `[audio] mic_source / speaker_output`; system prompt line about "..." |
| `speech/bench/bargein_bench.py`, `bargein_sweep.py`, `echo_probe.py` (new) | replay / tune / probe; `tools/robot_install.sh` copies them |
| tests | `speech/tests/test_bargein.py`, `test_duplex.py`, `test_echo.py`, `test_mic.py`; gesture interrupt / duck tests |

The biggest structural change was full duplex (`duplex.py`): the turn (STT, LLM, TTS) runs on a worker thread while
the main thread keeps reading the mic and feeding the canceller, the Endpointer and the detector.

## Pitfalls

- Clicks when cutting audio mid-sample: always fade over ~20 ms (gain ramp, cancel fade).
- A cancelled HTTP stream still counts against rate limits (Orpheus 100/day on the robot); cancel early, not late.
- The interrupting utterance must not be lost: never reset the Endpointer when a cancel happens.
- Smart Turn sees your interruption mixed with the robot's echo; if it misjudges your turn end after a barge-in,
  give the first turn after a stop the plain silence rule.
- The gesture timeline cut must be ahead of what the control loop already read (`margin_s`), or the tracker sees a jump.
- The iFlytek board may already process the audio (gain control, noise suppression); B4's probe shows whether it
  hides or helps the echo.
- WebRTC's canceller erases a voice that is quieter than the echo (double-talk limit, can't be tuned through
  livekit): the K1 needs you ≥ ~5 dB over its voice at the mic.
- The word check needs the network (Groq): without it, short bursts time out after 1 s and the robot goes on (only
  "long" interruptions stop it).
