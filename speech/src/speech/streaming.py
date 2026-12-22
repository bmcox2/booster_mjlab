"""Step 4: streaming. Start speaking the first words while the rest of the reply is still being
written (LLM) and voiced (TTS).

Three parts run at the same time:
    LLM stream  (main thread)   reply text arrives a few words at a time -> Chunker
    Chunker                     cuts the text into speakable pieces ("chunks") at commas and
                                sentence ends, once a piece has enough words
    TTS worker  (second thread) voices chunk 1, then chunk 2, ... and hands each to the Player
    Player      (audio thread)  one speaker stream that plays chunks back to back

The catch: chunk 2 must be voiced before chunk 1 finishes playing, or there is a silent gap
(an "underrun": the speaker ran out of audio). Kokoro on this CPU needs ~0.3 s + ~0.4 s per second
of speech, so very short first chunks ("Sure!") cause gaps; hence the minimum word counts.

Every chunk's text, position in the reply audio, and the moment it actually started playing are
saved in tts.json. Gestures will later be scheduled on those same times (speech_plan step 7).
"""

import collections
import queue
import re
import threading
import time

import numpy as np
import sounddevice as sd

from speech import context

# A place where speech can pause: sentence end or comma/semicolon/colon, followed by a space.
# (Requiring the space means "3.5" or "e.g.x" never split, and we wait for the next token.)
BOUNDARY = re.compile(r"[.!?,;:](?=\s)")
HARD_BREAK = "\f"  # ends a piece right here, however short (a talk's script lines: speech/present/script.py)


class Chunker:
    """Feed it text as it arrives; it returns pieces that are ready to be voiced."""

    def __init__(self, first_min_words: int, min_words: int, max_words: int):
        self.first_min_words, self.min_words, self.max_words = first_min_words, min_words, max_words
        self.buffer = ""
        self.count = 0  # chunks emitted so far

    def _min(self) -> int:
        return self.first_min_words if self.count == 0 else self.min_words

    def feed(self, piece: str) -> list[str]:
        *lines, piece = piece.split(HARD_BREAK)
        out = [chunk for line in lines for chunk in self._feed(line) + self.flush()]
        return out + self._feed(piece)

    def _feed(self, piece: str) -> list[str]:
        self.buffer += piece
        out = []
        while True:
            cut = None
            for m in BOUNDARY.finditer(self.buffer):  # context tags ({wave}) aren't words
                head = self.buffer[:m.end()]
                if head.count("[") > head.count("]"):
                    continue  # never cut inside [...] (a marker or a voice direction must stay whole)
                if context.words_without_tags(head) >= self._min():
                    cut = m.end()
                    break
            if cut is None and context.words_without_tags(self.buffer) > self.max_words:
                # No pause point in a long stretch: cut before the last (maybe unfinished) word.
                cut = self.buffer.rstrip().rfind(" ")
            if not cut or cut <= 0:
                return out
            chunk, self.buffer = self.buffer[:cut].strip(), self.buffer[cut:]
            if chunk:
                out.append(chunk)
                self.count += 1

    def flush(self) -> list[str]:
        """The reply is complete: whatever is left is the last chunk."""
        rest, self.buffer = self.buffer.strip(), ""
        if rest:
            self.count += 1
            return [rest]
        return []


class Player:
    """One output stream for the whole session. Chunks added with add() play back to back.

    The audio callback runs on the sound card's thread every few ms: it copies samples, notes
    when each chunk started, and counts silence while waiting for a chunk that isn't ready.
    """

    def __init__(self, device: int | None, sample_rate: int, block: int = 480,  # 480 = 20 ms at 24 kHz
                 audio_cfg: dict | None = None):
        """audio_cfg: the [audio] table; speaker_output = "sounddevice" (a sound card, `device`) or "booster_sdk"
        (the K1's Booster SDK PCM stream player, SdkOutput below) or "silent" (no sound, real timing: headless runs)."""
        self.sample_rate = sample_rate
        self.chunks: collections.deque = collections.deque()
        self.done = threading.Event()
        self.latency = 0.0
        # Barge-in (speech/bargein.py): how loud each block was when it reached the speaker, (time, rms), for the
        # echo estimate; and, when `recording` is a list, the blocks themselves (duplex.wav). Not reset by begin().
        self.levels: collections.deque = collections.deque(maxlen=500)  # 10 s of 20 ms blocks
        self.recording: list | None = None
        # Echo cancelling (speech/echo.py): when a deque, every block (time it reaches the speaker, samples) goes here
        # too, for the reader (duplex.py) to feed the canceller in time order. Never reset.
        self.reference: collections.deque | None = None
        self.begin()
        if (audio_cfg or {}).get("speaker_output", "sounddevice") == "booster_sdk":
            self.stream = SdkOutput(audio_cfg, sample_rate, block, self._callback)
            self.latency = self.stream.latency
            return
        if (audio_cfg or {}).get("speaker_output") == "silent":
            self.stream = SilentOutput(sample_rate, block, self._callback)
            return
        self.stream = sd.OutputStream(samplerate=sample_rate, channels=1, dtype="float32",
                                      blocksize=block, device=device, callback=self._callback)
        self.stream.start()
        self.latency = float(self.stream.latency)  # buffer -> speaker, seconds

    def begin(self) -> None:
        """Reset for a new reply."""
        self.chunks.clear()
        self.current, self.pos, self.index = None, 0, -1
        self.started_at = {}     # chunk index -> monotonic time its first sample was handed out
        self.ended_at = None
        self.underrun_s = 0.0    # silence in the middle of the reply (chunk not ready in time)
        self.finished = False    # no more chunks will come
        # Barge-in (notes/plans/barge_in_plan.md): volume, and stopping part-way.
        self.gain = self.gain_target = 1.0
        self.played = 0          # samples of the reply handed to the speaker (silence between pieces not counted)
        self.cancel_at = None    # time.monotonic() when cancel() was called
        self.cut_sample = None   # set when the cut is done: reply samples played, the fade-out included
        self.done.clear()

    def add(self, audio: np.ndarray, index: int) -> None:
        self.chunks.append((index, audio))

    def finish(self) -> None:
        self.finished = True
        if not self.started_at and not self.chunks:  # nothing was ever added
            self.done.set()

    def wait(self) -> None:
        self.done.wait()

    def set_gain(self, gain: float) -> None:
        """Volume factor for the rest of the reply (ramped over one block, so it doesn't click)."""
        self.gain_target = float(gain)

    def cancel(self) -> None:
        """Stop the reply now: the next block fades out (20 ms), everything queued is dropped."""
        if self.cancel_at is None:
            self.cancel_at = time.monotonic()

    def _callback(self, outdata, frames, time_info, status):
        self._fill(outdata, frames)
        out = outdata[:, 0]
        at = time.monotonic() + self.latency  # when this block reaches the speaker (about)
        self.levels.append((at, float(np.sqrt(np.mean(out * out)))))
        if self.recording is not None:
            self.recording.append((at, out.copy()))
        if self.reference is not None:
            self.reference.append((at, out.copy()))

    def _fill(self, outdata, frames):
        out = outdata[:, 0]
        if self.cut_sample is not None:  # cancelled: silent until the next reply's begin()
            out[:] = 0.0
            return
        cutting = self.cancel_at is not None
        filled = 0
        now = time.monotonic()
        while filled < frames:
            if self.current is None:
                if not self.chunks:
                    break
                self.index, self.current = self.chunks.popleft()
                self.pos = 0
                self.started_at[self.index] = now + filled / self.sample_rate
            n = min(frames - filled, len(self.current) - self.pos)
            out[filled:filled + n] = self.current[self.pos:self.pos + n]
            filled += n
            self.pos += n
            if self.pos >= len(self.current):
                self.current = None
        out[filled:] = 0.0
        self.played += filled
        target = 0.0 if cutting else self.gain_target
        if self.gain != 1.0 or target != 1.0:
            out *= np.linspace(self.gain, target, frames, dtype=np.float32)
            self.gain = target
        if cutting:
            self.chunks.clear()
            self.current = None
            self.cut_sample = self.played
            self.ended_at = now + frames / self.sample_rate
            self.done.set()
            return
        if filled < frames and self.started_at and not self.done.is_set():
            if self.finished and not self.chunks and self.current is None:
                self.ended_at = now + filled / self.sample_rate
                self.done.set()
            else:
                self.underrun_s += (frames - filled) / self.sample_rate

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


class SdkOutput:
    """The K1's Booster SDK PCM stream player as the Player's speaker ([audio] speaker_output = "booster_sdk").
    UNTESTED until the robot (notes/plans/barge_in_plan.md B4): Booster's echo-cancelled mic (naec) may only remove the robot's
    voice when the voice goes through Booster's own player. Written from the SDK 1.6.3 example
    (PlayerInitOptions + kPcmStream, PushPcmStream).

    The SDK takes pushed bytes instead of calling us, so a thread calls the Player's own fill function every block and
    pushes the result, staying `ahead_s` ahead of real time so the SDK never runs dry. Everything the Player does (timing,
    volume, cuts, the echo reference) is unchanged. latency = ahead_s + the SDK's own delay ([audio]
    sdk_output_latency_ms, a guess until bench/echo_probe.py measures the real speaker -> mic delay)."""

    def __init__(self, cfg: dict, rate: int, block: int, fill) -> None:
        import booster_robotics_sdk_python as br

        from speech.booster_audio import manager

        self.rate, self.block, self.fill = rate, block, fill
        self.ahead_s = cfg.get("sdk_output_ahead_ms", 60) / 1000
        self.latency = self.ahead_s + cfg.get("sdk_output_latency_ms", 100) / 1000
        self.player = manager(cfg).CreatePlayer()
        opts = br.PlayerInitOptions()
        opts.source_type = br.AudioSourceType.kPcmStream
        opts.source_uri = "pcm_stream"
        opts.sample_rate_hz, opts.channels, opts.bits_per_sample = rate, 1, 16
        self.player.Init(opts)
        self.player.Start()
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True, name="sdk-speaker")
        self.thread.start()

    def _run(self) -> None:
        buf = np.zeros((self.block, 1), np.float32)
        t_next = time.monotonic()
        while self.running:
            self.fill(buf, self.block, None, None)
            pcm = (np.clip(buf[:, 0], -1.0, 1.0) * 32767).astype("<i2")
            self.player.PushPcmStream(pcm.tobytes())
            t_next += self.block / self.rate
            wait = t_next - self.ahead_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.5:  # fell far behind (a stall): start again from now instead of rushing
                t_next = time.monotonic()

    def stop(self) -> None:
        self.running = False
        self.thread.join(timeout=1)
        self.player.Stop()

    def close(self) -> None:
        self.player.Destroy()


class SilentOutput:
    """A speaker that makes no sound but takes the audio at its real speed ([audio] speaker_output = "silent")."""

    latency = 0.0

    def __init__(self, rate: int, block: int, fill) -> None:
        self.rate, self.block, self.fill = rate, block, fill
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="silent-speaker")
        self.thread.start()

    def _run(self) -> None:
        buf = np.zeros((self.block, 1), np.float32)
        t_next = time.monotonic()
        while not self.stopped.is_set():
            self.fill(buf, self.block, None, None)
            t_next += self.block / self.rate
            self.stopped.wait(max(0.0, t_next - time.monotonic()))

    def stop(self) -> None:
        self.stopped.set()
        self.thread.join(timeout=1)

    def close(self) -> None:
        pass


def trim_silence(audio: np.ndarray, sample_rate: int, threshold: float = 0.01,
                 keep_before: float = 0.02, keep_after: float = 0.04) -> tuple[np.ndarray, float]:
    """Kokoro pads every piece with ~0.25 s of silence before and ~0.45 s after the voice, so two
    pieces back to back had a 0.7 s pause. Cut that padding (we add natural pauses ourselves).
    Returns (trimmed audio, seconds removed from the start)."""
    frame = int(0.01 * sample_rate)  # 10 ms
    n = len(audio) // frame
    if n == 0:
        return audio, 0.0
    loudness = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1))
    voiced = np.nonzero(loudness > threshold)[0]
    if len(voiced) == 0:
        return audio, 0.0
    start = max(0, voiced[0] * frame - int(keep_before * sample_rate))
    end = min(len(audio), (voiced[-1] + 1) * frame + int(keep_after * sample_rate))
    return audio[start:end], start / sample_rate


def pause_after(text: str, cfg: dict) -> float:
    """How long to pause after a piece, from how it ends (like a person breathing)."""
    end = text.rstrip()[-1:]
    if end in ".!?":
        return cfg.get("sentence_pause_ms", 300) / 1000
    if end in ",;:":
        return cfg.get("clause_pause_ms", 150) / 1000
    return 0.05


def finish_piece(text: str, audio: np.ndarray, info: dict, sample_rate: int, cfg: dict) -> tuple[np.ndarray, dict]:
    """A voiced piece as it will play: the engine's padding cut, word times moved to match, the natural pause added.

    The pause goes at the END of the piece: it plays while the next piece is still being voiced, which hides that wait
    (at the start of the next piece it would only play after the wait, making the pause longer)."""
    audio, trimmed = trim_silence(audio, sample_rate)
    pause = pause_after(text, cfg)
    audio = np.concatenate([audio, np.zeros(int(pause * sample_rate), np.float32)])
    return audio, {**info, "words": [{**w, "start": round(max(0.0, w["start"] - trimmed), 3),
                                      "end": round(max(0.0, w["end"] - trimmed), 3)} for w in info["words"]],
                   "trimmed_s": round(trimmed, 3), "pause_s": pause}


def simulate_playback(ready: list[float], durations: list[float]) -> tuple[list[float], float]:
    """Without a speaker (test-set replay): when would each chunk start, and how much silence
    would there be between chunks? ready = time each chunk's audio was ready."""
    starts, end, gaps = [], None, 0.0
    for r, d in zip(ready, durations):
        start = r if end is None else max(end, r)
        if end is not None:
            gaps += start - end
        starts.append(start)
        end = start + d
    return starts, gaps


FALLBACK_SPOKEN = "Sorry, what was that?"  # said when the reply had nothing speakable in it


def heard_text(chunks: list[dict], cut_s: float, sample_rate: int) -> str:
    """The words a listener heard before the reply was cut at ``cut_s`` (seconds into the reply audio).

    chunks: the voiced pieces in order, each with "text" (clean), "start_sample" and "info"["words"] (the TTS
    engine's word times, seconds into the piece). A word counts as heard if its middle played before the cut.
    Words are taken from the piece's text (not the engine's list, which splits punctuation and numbers)."""
    out = []
    for c in sorted(chunks, key=lambda c: c["index"]):
        start = c["start_sample"] / sample_rate
        if start >= cut_s:
            break
        words, engine = c["text"].split(), c["info"]["words"]
        if not engine:  # no word times: the piece counts only if it played to the end
            if start + len(c["audio"]) / sample_rate > cut_s:
                break
            out += words
            continue
        heard = True
        for w, k in zip(words, context.align(words, engine)):
            if k is not None:  # a word the engine didn't time keeps the previous word's answer
                heard = start + (engine[k]["start"] + engine[k]["end"]) / 2 < cut_s
            if not heard:
                return " ".join(out)
            out.append(w)
    return " ".join(out)


def stream_reply(llm, tts, messages: list[dict], timer, chunk_cfg: dict, player: Player | None,
                 sample_rate: int, print_text: bool = True, on_event=None,
                 cancel=None, lead_in_s: float = 0.0) -> tuple[dict, np.ndarray, dict]:
    """Stream one reply: LLM -> chunks -> TTS worker -> player. Returns (reply, audio, tts_info).

    Marks on `timer`: llm_first_chunk, tts_first_audio, tts_done, and (with a player)
    playback_start, playback_end.

    on_event(kind, data): told as things happen, for live gestures (speech/gesture.py). Times are
    time.monotonic() at the speaker (buffer time + output latency).
        "begin": the first piece's text exists (not voiced yet)
        "piece": a piece was voiced and queued; "play_time" = when it will start playing
        "end":   the reply finished; "played" = when each piece really started

    Context tags (speech/context.py): the LLM's text may hold {tags}. They never reach TTS; each
    piece's tags go out with it, timed to their words ("tags"), and the reply's mood with "begin".
    reply["text"] is the clean text (what was said, and what later turns see as history);
    reply["tagged_text"] keeps the tags.

    cancel (speech.cancel.CancelToken, barge-in): when set, the speaker fades out at once, the gesture service
    gets "cancel", the LLM stream is closed and pieces not yet voiced are dropped. reply["text"] is then the reply
    up to the end of the sentence that was cut (llm.whole_sentences; "" if nothing played; what the LLM wrote is in
    reply["full_text"]), and
    tts_info has "interrupted_at_s" (seconds into the reply audio, None if nothing played) and "heard_text".

    lead_in_s: silence before the first piece, for replies whose audio is ready at once (a talk's script): time for the
    gesture service to start the motion before the voice. Every time reported is the voice's; the saved audio has no lead-in.
    """
    def cancelled() -> bool:
        return cancel is not None and cancel.is_set()

    chunk_queue: queue.Queue = queue.Queue()
    chunks: list[dict] = []
    errors: list[BaseException] = []
    latency = player.latency if player is not None else 0.0
    lead_samples = round(lead_in_s * sample_rate) if player is not None else 0
    reply_ctx: dict = {"mood": None}
    carry = context.TagCarry()

    def emit(kind: str, data: dict) -> None:
        if on_event is not None and player is not None:  # live gestures need real playback times
            try:
                on_event(kind, data)
            except Exception:  # gestures must never break the conversation
                pass

    def tts_worker():
        try:
            position = 0  # samples into the whole reply
            free_at = 0.0  # when the speaker finishes the pieces queued so far
            while (item := chunk_queue.get()) is not None:
                if cancelled():
                    continue  # drain the queue without voicing
                index, tagged = item
                text, tags = carry.take(tagged)
                audio, info = tts.synthesize(text)
                if cancelled():
                    continue  # voiced while the cut happened: thrown away
                audio, info = finish_piece(text, audio, info, sample_rate, chunk_cfg)
                tags = context.timed(tags, text, info["words"])
                ready = time.monotonic()
                if index == 0:
                    timer.mark("tts_first_audio", ready)
                chunks.append({"index": index, "text": text, "audio": audio, "info": info,
                               "ready": ready, "start_sample": position, "tags": tags})
                position += len(audio)
                if player is not None:
                    lead = lead_samples if index == 0 else 0
                    player.add(np.concatenate([np.zeros(lead, np.float32), audio]) if lead else audio, index)
                    # Pieces play back to back, so this one starts when the previous ends (or now).
                    play_time = max(ready, free_at) + lead / sample_rate
                    free_at = play_time + len(audio) / sample_rate
                    emit("piece", {"index": index, "text": text, "audio": audio, "sample_rate": sample_rate,
                                   "words": info["words"], "play_time": play_time + latency,
                                   "tags": [t for t in tags if "dropped" not in t], "mood": reply_ctx["mood"]})
            timer.mark("tts_done")
        except BaseException as e:  # surface errors from the thread instead of hanging
            errors.append(e)

    worker = threading.Thread(target=tts_worker, daemon=True)
    worker.start()
    if player is not None:
        player.begin()
    if cancel is not None:  # registered after begin(), which resets the player's cancel state
        if player is not None:
            cancel.on_set(lambda token: player.cancel())
        cancel.on_set(lambda token: emit("cancel", {"t": token.at, "reason": token.reason}))

    chunker = Chunker(chunk_cfg["first_min_words"], chunk_cfg["min_words"], chunk_cfg["max_words"])
    sent = 0
    held = ""  # a chunk that was only tags: it goes out with the next words

    def send(text_chunks):
        nonlocal sent, held
        for text in text_chunks:
            text = (held + " " + text).strip() if held else text
            if not context.strip(text):
                held = text
                continue
            held = ""
            if sent == 0:
                timer.mark("llm_first_chunk")
                clean, tags = context.extract(text)
                reply_ctx["mood"] = context.mood_of(tags)
                emit("begin", {"text": clean, "t": time.monotonic(), "mood": reply_ctx["mood"],
                               "tags": [t for t in tags if "dropped" not in t and not t["tag"].startswith("mood:")]})
            chunk_queue.put((sent, text))
            sent += 1

    # With a speaker, each piece is printed when it starts playing (like live captions);
    # without one (test-set replay), the text is printed as the LLM writes it.
    captions = print_text and player is not None
    if print_text:
        print("robot: ", end="", flush=True)

    def on_text(piece):
        if cancelled():
            return
        if print_text and not captions:
            print(piece, end="", flush=True)
        send(chunker.feed(piece))

    llm_start = time.monotonic()
    reply = llm.reply(messages, on_text=on_text, **({"cancel": cancel} if cancel is not None else {}))
    if print_text and not captions:
        print()
    if not cancelled():
        send(chunker.flush())
        if sent == 0 and context.MARKER.search(reply["text"]):  # it wrote only a note like "[unclear]"
            reply["text"] = FALLBACK_SPOKEN
            send([FALLBACK_SPOKEN])
    chunk_queue.put(None)
    timer.mark("llm_first_token", llm_start + reply["first_token_seconds"])
    timer.mark("llm_first_sentence", llm_start + reply["first_sentence_seconds"])
    timer.mark("llm_done", llm_start + reply["total_seconds"])

    if captions:  # print pieces as they start playing
        printed, deadline = 0, None
        while not errors and not cancelled():
            if printed < len(chunks) and printed in player.started_at:
                print(next(c["text"] for c in chunks if c["index"] == printed), end=" ", flush=True)
                printed += 1
                continue
            if not worker.is_alive():
                if printed >= len(chunks):
                    break
                if deadline is None:  # all voiced; give playback its length + 2 s, never hang
                    deadline = time.monotonic() + sum(len(c["audio"]) for c in chunks) / sample_rate + 2
                elif time.monotonic() > deadline:
                    break
            time.sleep(0.01)
    worker.join()
    if errors:
        raise errors[0]
    if player is not None:
        player.finish()
        player.wait()
    if captions:
        print(" [interrupted]" if cancelled() else "")

    # Put it together: the whole reply audio, plus where each chunk sits and when it played.
    audio = (np.concatenate([c["audio"] for c in chunks]) if chunks
             else np.zeros(0, dtype=np.float32))
    chunks.sort(key=lambda c: c["index"])
    durations = [len(c["audio"]) / sample_rate for c in chunks]
    if player is not None and (player.started_at or cancelled()):
        starts = [player.started_at.get(c["index"]) for c in chunks]
        if starts and starts[0] is not None:
            starts[0] += lead_samples / sample_rate
        gaps, measured = player.underrun_s, True
        emit("end", {"played": [None if s is None else s + latency for s in starts]})
        if player.started_at:
            timer.mark("playback_start", min(s for s in starts if s is not None))
            timer.mark("playback_end", player.ended_at or time.monotonic())
        timer.extra["output_latency_s"] = round(player.latency, 4)
    else:
        starts, gaps = simulate_playback([c["ready"] for c in chunks], durations)
        measured = False
    timer.extra.update(chunks=len(chunks), gaps_s=round(gaps, 3), gaps_measured=measured)

    words = []
    for c in chunks:
        offset = c["start_sample"] / sample_rate
        words += [{**w, "start": round(w["start"] + offset, 3), "end": round(w["end"] + offset, 3)}
                  for w in c["info"]["words"]]
    reply["tagged_text"] = reply["text"]
    reply["text"] = context.strip(reply["text"])
    if reply_ctx["mood"]:
        reply["mood"] = reply_ctx["mood"]
    interrupted = None
    if cancelled():
        cut_sample = getattr(player, "cut_sample", None) if player is not None else None
        cut_s = None if cut_sample is None or not player.started_at else (cut_sample - lead_samples) / sample_rate
        cut_s = None if cut_s is not None and lead_samples and cut_s <= 0 else cut_s  # cut before the voice began
        heard = heard_text(chunks, cut_s, sample_rate) if cut_s else ""
        interrupted = {"reason": cancel.reason, "interrupted_at_s": None if cut_s is None else round(cut_s, 3),
                       "heard_text": heard}
        # The history keeps whole sentences (up to the end of the one that was cut), and the person's next message
        # says where they cut in (llm.interrupted_note). Never a broken sentence or "...": the model copies those
        # into later replies (2026-12-08). Nothing heard = an empty reply, which the history leaves out.
        from speech.llm import whole_sentences
        reply.update(full_text=reply["text"], text=whole_sentences(reply["text"], heard) if heard else "",
                     interrupted=interrupted)
        timer.mark("cancel", cancel.at)
        if player is not None and player.ended_at is not None:
            timer.mark("playback_stop", player.ended_at + player.latency)  # the voice is silent at the speaker
    tts_info = {
        "text": reply["text"], "mood": reply_ctx["mood"], "voice": chunks[0]["info"]["voice"] if chunks else None,
        "sample_rate": sample_rate, "audio_seconds": round(len(audio) / sample_rate, 3),
        "streamed": True, "gaps_s": round(gaps, 3), "gaps_measured": measured,
        "chunks": [{"index": c["index"], "text": c["text"], "start_sample": c["start_sample"],
                    "audio_seconds": round(d, 3),
                    "synthesize_seconds": c["info"]["synthesize_seconds"],
                    "ready_s": round(c["ready"] - timer.t0, 3),
                    "played_s": round(s - timer.t0, 3) if s is not None else None,
                    "tags": c["tags"]}
                   for c, d, s in zip(chunks, durations, starts)],
        "words": words,
    }
    if interrupted:
        tts_info.update(interrupted)
    return reply, audio, tts_info
