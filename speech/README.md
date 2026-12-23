# speech/: the K1's conversation loop (laptop)

mic → speech-to-text → LLM → text-to-speech → speaker. Plan and steps: `../notes/plans/speech_plan.md`;
measurements: `../notes/reference/speech_bench.md`. Own uv project/venv (separate from mjlab).

## Setup
```
cd speech
uv sync
echo 'GROQ_API_KEY=<key from console.groq.com>' > .env   # gitignored
```
Audio devices are chosen in Ubuntu Settings → Sound (`config.toml` uses `pipewire` = the system choice).

## Run (from `speech/`)
| Command | What it does | Reads → writes (in `runs/<session>/turn_NN/`) |
|---|---|---|
| `uv run python -m speech.loop` | Whole conversation, push-to-talk (Enter / Enter, `q` to quit) | everything below |
| `uv run python -m speech.audio` | Record + play back (`--play FILE`, `--devices`) | mic → `input.wav` |
| `uv run python -m speech.stt [TURN]` | Speech-to-text (faster-whisper) | `input.wav` → `transcript.json` |
| `uv run python -m speech.llm [TURN]` | Reply (`[llm]` in `config.toml`: Claude, Groq as fallback) | `transcript.json` → `request.json`, `reply.json` |
| `uv run python -m speech.tts [TURN]` | Text-to-speech + play (`--no-play`, `--engine kokoro\|orpheus\|elevenlabs\|cartesia`) | `reply.json` → `reply.wav`, `tts.json` (word times) |
| `uv run python -m speech.voices [NAMES]` | Compare voices (`--engine orpheus\|cartesia`, `--list` for Cartesia) | → `runs/_voices/<engine>_<voice>.wav` |
| `uv run python bench/tts_compare.py` | TTS engines: first-piece speed + samples; `--listen-only` = blind test | `runs/_bench/tts_compare.json` |
| `uv run python -m speech.loop --hands-free` | Conversation without Enter presses (VAD ends your turn after `[vad] silence_ms`); **Enter while the robot talks interrupts it** (`[bargein] key`, `notes/plans/barge_in_plan.md`); with `[bargein] shadow` (default on the laptop) the mic stays on and each turn records `duplex.wav` + `bargein.json` (`speech/duplex.py`; replay with `bench/bargein_bench.py`) | same files + `vad` info in `timing.json` |
| `uv run python -m speech.vad [--testset] [--silence-ms N]` | Live speech detector (saves each utterance), or replay the test set to see cut sentences | → `runs/_vad/<time>/utt_NN.wav/.json` |
| `uv run python -m speech.latency [--mode testset] [--last N]` | Median / p90 time per stage, per setup | `runs/latency.jsonl` |
| `uv run python -m speech.testset record [--only ID]` | Record the fixed test set (12 scripts) | → `testset/<id>.wav`, `testset/testset.json` |
| `uv run python -m speech.testset run [--set stt.provider=local ...]` | Replay the test set through the pipeline (no mic/speaker), score transcripts | → `runs/_testset/<time>/<id>/`, `runs/latency.jsonl` |
| `uv run --offline python -m speech.present.run deck/<name>` | Give a talk (deck → `present.deck`, script → `present.write`, voice → `present.rehearse`); press Start on the console it prints. `--now`, `--from N`, `--engine kokoro`, `--mute`, `--no-questions`, `--lan` | `script.md`, `tts_cache/` → `runs/<session>/` + `talk.jsonl`, `talk.json` |

`TURN` defaults to the most recent turn. Models, voice and provider: `config.toml`.
Every turn also writes `timing.json` (events on one clock, 0 = you stopped talking) and a line in `runs/latency.jsonl`.
Streaming (`[stream]` in `config.toml`, on by default): the reply is cut into pieces at commas / sentence ends and each piece is voiced and played while the rest is still being made (`streaming.py`); `tts.json` lists every piece with when it was ready and when it played. Set `enabled = false` for the old one-stage-at-a-time loop.
Speech-to-text: Groq Whisper by default, local faster-whisper as automatic fallback (`[stt]` in `config.toml`).
`testset/*.wav` is your voice and is gitignored (the repo is public); `testset/testset.json` holds the correct transcripts.

## K1 motion for each reply (gesture service)

With `[gesture] enabled = true` (config.toml), the loop sends its replies to a gesture service in the
main repo. It never delays the conversation; without a service you get one warning and no motion.
Two services, same address; the loop asks which one is running:

- **`uv run gesture live`** (step 7): the K1 gestures **live in a MuJoCo window** while it talks. Each
  piece of the reply is sent the moment it is voiced, with the time it will play, so its motion can
  start before its audio. Timing per piece: `logs/gesture/live/<time>/pieces.jsonl`.
- **`uv run gesture serve`** (step 6): no window; after each reply its motion is written to
  `runs/<session>/turn_NN/gesture/`.

```
# terminal 1, main repo (~/projects/booster-mjlab): keep it running (a window with the robot opens)
uv run gesture live
# terminal 2, speech/
uv run python -m speech.loop --hands-free
# afterwards, main repo: a film of exactly what the robot did live, with both voices
uv run gesture live-video --run logs/gesture/live/<time>
```

Or all of it in one command from the main repo: `tools/live_test.sh` (service + loop + video when you
press Ctrl-C: it films the live run; `--offline` for `gesture serve` and its replay video), with the standard lines in `notes/guides/live_test_script.md`.

No microphone at hand: `uv run gesture live --replay-session speech/runs/<session> --replay-audio`
re-sends a recorded session's pieces with their recorded timing and plays the replies.

## Context gestures (tags in the reply)

With `[context] enabled = true` (`config.toml`), the LLM may mark words with silent tags in curly braces:
`{mood:happy}` / `{mood:sad}` at the start of a reply, `{emph}` before the key word (a punch line), and
`{wave}` (quick), `{wave:long}`, `{point:you}`, `{point:me}`, `{big}`, `{arms_up}`, `{nod}`, `{shake}` before the word
they go with. A turn Whisper was unsure about (`confidence` below `[stt] unclear_logprob`) reaches the LLM as
`[unclear] <text>`, and the robot asks you to repeat. The loop strips them
before TTS (`src/speech/context.py`), times each one to its word, and sends them to `gesture live` with the piece;
the gesture side decides what actually plays (rate rules). `reply.json` keeps both `text` (spoken, and what later
turns see) and `tagged_text`. Plan: `../notes/plans/context_gesture_plan.md`.

```bash
uv run python bench/context_bench.py                 # how the LLM tags the recorded turns (+ a sheet to grade)
uv run python bench/context_session.py               # a scripted test session -> runs/_context/ctx_script
cd .. && uv run gesture live --replay-session speech/runs/_context/ctx_script   # watch it in sim
```

## Gotchas
- Bluetooth headsets: using their mic switches them to call mode (HFP); AirPods were silent in it. Use the laptop mic.
- `faster-whisper` 1.2.1 needs `av<16` (pinned).
- A `VIRTUAL_ENV` warning means the mjlab venv is active; harmless (`deactivate` to silence).
