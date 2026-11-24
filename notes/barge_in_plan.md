# Barge-in: talking over the robot stops it

Step 5 of `speech_plan.md`, written 2026-11-24. **Status: B1 done 2026-11-24** (tests pass; sim replay of an
interrupted reply clean: idle 0.23 s after the cut, no falls; live headset test passed). **B2 built 2026-11-24** (`speech/duplex.py`, `bargein.py`, `bench/bargein_bench.py`;
21 speech tests; bench on synthetic recordings clean); left: your 28 recordings on the laptop speakers (B2 check). Replaces that step's short task list with a build plan for the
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

**From Reachy Mini's conversation app (added 2026-11-24, `industry.md`).** Pollen's open-source app does the same
duck → confirm → stop, with two differences we adopt:
1. **Duck earlier, undo faster.** They duck (to 25 %) on the first VAD *candidate*, not after 300 ms, and restore
   the volume after 64 ms of silence if it wasn't speech. A false duck costs a short dip; a false stop costs a
   sentence. So the duck can fire early and often; only the stop needs to be strict. B3 tunes `min_speech_ms`
   (the duck time) separately from `confirm_ms`, trying 100 / 200 / 300 ms, and counts false ducks per reply.
2. **The body ducks too ("physical listening").** When their robot hears a possible interruption, its idle and
   moves go still until the decision. Ours: on a duck, the arm gestures shrink toward the calm pose and the head
   holds, through the existing `Modulation` (`gesture/context.py`, the same arm-gain knob moods use); unduck
   restores them; stop hands over to `/cancel` as before. The person sees the robot react to them within
   ~0.2 s, before the voice stops: the first piece of the listening work (`listening_plan.md`).

## Settings (new `[bargein]` table in `speech/config.toml`; robot overrides in `config.robot.toml`)

```toml
[bargein]
enabled = false        # true = talking over the robot interrupts it
shadow = true          # detect and log only, never duck or stop (first runs on a new machine)
key = true             # press Enter while it talks = interrupt (testing B1 without detection)
threshold = 0.7        # Silero probability that counts as speech while the robot talks (normal: 0.5)
min_speech_ms = 300    # this much speech -> duck (B3 tries 100 / 200 / 300: a false duck is cheap)
confirm_ms = 700       # still speaking this long after the start -> stop (backchannels are shorter)
duck_gain = 0.3        # volume while deciding
unduck_ms = 100        # silence after a candidate that wasn't confirmed -> volume back (Reachy: 64 ms)
body_duck_gain = 0.4   # arm gesture size while ducked (1 = unchanged, 0 = calm pose); head holds still
echo_margin_db = 6     # mic must be this much louder than the predicted echo
merge_before_audio = true   # you keep talking before its voice starts: drop the reply, merge your two utterances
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

**So:** the acting path (duck / unduck / stop, live) is tested with the **headset** (no echo), and the echo question
moves to the K1 (B4: Booster's echo-cancelled `naec` stream, a speaker channel in `raw`, the mic board's own
processing).

[me]
1. Tune on the B2 recordings with the bench: `threshold`, `min_speech_ms`, `confirm_ms`, `echo_margin_db`. Pick the
   setting with **0 false stops** first, then the most catches. Then the earliest `min_speech_ms` (duck) that
   keeps false ducks ≤ 1 per reply.
1b. **Body duck:** `GestureClient.duck(gain, at)` → `POST /duck {turn, gain, t}` in `gesture/live.py` →
   `Modulation.set_mood`-style ramp of the arm gain to `body_duck_gain` over ~150 ms and a head hold; `/duck
   {gain: 1}` ramps back over ~300 ms (to the mood's gain, not to 1, if a mood is on). Replay emits `/duck` from
   `bargein.json` so it can be checked in the sim. Test: a duck → unduck leaves no seam faster than
   `max_seam_speed`.
2. PipeWire echo canceller as the second option: a config file in `~/.config/pipewire/pipewire.conf.d/` loading
   `libpipewire-module-echo-cancel` (WebRTC). It adds an "Echo-Cancel Source" and "Echo-Cancel Sink"; both
   must be the GNOME default (Settings → Sound) so the speech loop's `pipewire` device uses them. Record B2's set again
   through it and compare on the bench (step-by-step instructions when we get there).
3. Turn on `enabled = true`, `shadow = false` with the winning setting.

[you] Live test on the laptop speakers, same 25 talks as B2.

**Check (from `speech_plan.md` step 5, adjusted for the duck):** 0 self-interruptions over 10 replies; ≥ 9/10 real
interruptions stopped; ≤ 1/5 backchannels stopped the reply; volume drops ≤ 0.4 s and the voice stops ≤ 0.8 s after
you start talking (median, from `bargein.json`); ≤ 1 false duck per reply; in the sim, the arms visibly settle on a
duck and come back on a backchannel without a jerk; history matches what was heard.

### B4. On the K1 (1–2 robot sessions)

Prerequisite: the onboard conversation works (`robot_session_plan.md` stages 3 and 7 passed). The K1 is harder than the
laptop: speaker and mic board share a body, the speaker is loud (PCM 60%), and the motors and fans add noise.

[me before the session] `tools/robot_echo_probe.sh` + `speech/bench/echo_probe.py`, 10 minutes, nothing moves except
step c:
- a. Play a recorded reply at session volume and record `k1_mic` at the same time (echo level, robot alone).
- b. Same, and you talk over it from 1 m ("stop, wait, I have a question").
- c. a + b again with `gesture live --robot` driving the arms on the gantry (motor noise).
- d. The Booster SDK capture (`AudioCaptureStream`): the `raw` 3-channel stream (is one channel the speaker signal?
  Booster's own echo canceller needs it) and the `naec` stream (does it exist; is the robot's voice gone from it?).
  Recordings copied back to the laptop for the bench.

**Decide from the probe** (the bench on the four recordings):

| Finding | Mic for the speech loop |
|---|---|
| `naec` works: your voice clear, robot voice ≥ 20 dB weaker | A new SDK mic source in `vad.Listener` (the SDK's callback instead of `sd.InputStream`) |
| `raw` has a speaker channel, no `naec` | Own echo cancelling with that channel as the reference (choose a WebRTC / Speex Python binding with an aarch64 wheel at that point) |
| Neither | Loudness gate only (B3's detector) with a higher `echo_margin_db`; lower volume a bit if needed |
| Gate alone fails (robot alone still triggers) | Keep `enabled = false` on the robot (half-duplex, as now) and use the key / a clip-on USB mic for demos |

Then on the robot: one conversation in **shadow mode** with the motors on (count would-be false stops in
`bargein.json`), and only then `shadow = false` and the B3 test list.

**Check:** the B3 numbers on the K1 with the tracker running; the arms go back to idle on every stop (no falls,
`check_run.py` clean); `bargein.json` of every turn copied back.

### B5. After it works (not part of this plan)

- A short "listening" reaction on a stop (head tilt toward you, `gesture` named move) instead of plain idle.
- Use the interruption's transcript: "stop" / "wait" / "never mind" = stop without answering.
- Barge-in during tool calls (step 6): the body cancels running actions on the same token.

## Files touched

| File | Change |
|---|---|
| `speech/src/speech/cancel.py` (new) | `CancelToken` |
| `speech/src/speech/bargein.py` (new) | detector, echo ratio, `bargein.json` |
| `speech/src/speech/streaming.py` | Player gain / cancel / heard samples; worker + caption loop stop on the token; `interrupted_at_s`, `heard_text` |
| `speech/src/speech/llm.py` | `cancel` in `reply`, no retry / fallback after a cancel |
| `speech/src/speech/vad.py` | always-on `Listener`, robot state, `duplex.wav` |
| `speech/src/speech/loop.py` | turn runs in a worker thread so the main thread keeps listening; key trigger; merge; history text |
| `speech/src/speech/gesture.py` | `cancel()` → `/cancel`; `duck(gain)` → `/duck` |
| `src/booster_mjlab/gesture/context.py` | `Modulation`: duck ramp on the arm gain + head hold |
| `speech/config.toml`, `config.robot.toml` | `[bargein]`; system prompt line about "..." |
| `src/booster_mjlab/gesture/live.py` | `/cancel` and `/duck` handlers; replay emits both |
| `src/booster_mjlab/gesture/stream.py` | `MotionStream.interrupt` |
| `speech/bench/bargein_bench.py`, `echo_probe.py`, `tools/robot_echo_probe.sh` (new) | tuning + K1 probe |
| tests | `speech/tests/test_bargein.py`, a `MotionStream.interrupt` test |

The biggest structural change is in `loop.py`: today one thread does listen → turn → listen. Full duplex needs the
turn (STT, LLM, TTS) on a worker thread while the main thread keeps reading the mic and feeding both the Endpointer
and the detector. Everything else is additions.

## Pitfalls

- Clicks when cutting audio mid-sample: always fade over ~20 ms (gain ramp, cancel fade).
- A cancelled HTTP stream still counts against rate limits (Orpheus 100/day on the robot); cancel early, not late.
- The interrupting utterance must not be lost: never reset the Endpointer when a cancel happens.
- Smart Turn sees your interruption mixed with the robot's echo; if it misjudges your turn end after a barge-in,
  give the first turn after a stop the plain silence rule.
- The gesture timeline cut must be ahead of what the control loop already read (`margin_s`), or the tracker sees a jump.
- The iFlytek board may already process the audio (gain control, noise suppression); B4's probe shows whether it
  hides or helps the echo.
