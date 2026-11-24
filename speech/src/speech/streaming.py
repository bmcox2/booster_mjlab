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


class Chunker:
    """Feed it text as it arrives; it returns pieces that are ready to be voiced."""

    def __init__(self, first_min_words: int, min_words: int, max_words: int):
        self.first_min_words, self.min_words, self.max_words = first_min_words, min_words, max_words
        self.buffer = ""
        self.count = 0  # chunks emitted so far

    def _min(self) -> int:
        return self.first_min_words if self.count == 0 else self.min_words

    def feed(self, piece: str) -> list[str]:
        self.buffer += piece
        out = []
        while True:
            cut = None
            for m in BOUNDARY.finditer(self.buffer):  # context tags ({wave}) aren't words
                if context.words_without_tags(self.buffer[:m.end()]) >= self._min():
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

    def __init__(self, device: int, sample_rate: int, block: int = 480):  # 480 = 20 ms at 24 kHz
        self.sample_rate = sample_rate
        self.chunks: collections.deque = collections.deque()
        self.done = threading.Event()
        self.latency = 0.0
        # Barge-in (speech/bargein.py): how loud each block was when it reached the speaker, (time, rms), for the
        # echo estimate; and, when `recording` is a list, the blocks themselves (duplex.wav). Not reset by begin().
        self.levels: collections.deque = collections.deque(maxlen=500)  # 10 s of 20 ms blocks
        self.recording: list | None = None
        self.begin()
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
        # Barge-in (notes/barge_in_plan.md): volume, and stopping part-way.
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
                 cancel=None) -> tuple[dict, np.ndarray, dict]:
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
    gets "cancel", the LLM stream is closed and pieces not yet voiced are dropped. reply["text"] is then only
    what was heard, ending in "..." ("" if nothing played; the full text is in reply["full_text"]), and
    tts_info has "interrupted_at_s" (seconds into the reply audio, None if nothing played) and "heard_text".
    """
    def cancelled() -> bool:
        return cancel is not None and cancel.is_set()

    chunk_queue: queue.Queue = queue.Queue()
    chunks: list[dict] = []
    errors: list[BaseException] = []
    latency = player.latency if player is not None else 0.0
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
                audio, trimmed = trim_silence(audio, sample_rate)
                # The natural pause goes at the END of this piece: it plays while the next piece
                # is still being voiced, which hides that wait (at the start of the next piece it
                # would only play after the wait, making the pause longer).
                pause = pause_after(text, chunk_cfg)
                audio = np.concatenate([audio, np.zeros(int(pause * sample_rate), np.float32)])
                info = {**info, "words": [{**w, "start": round(max(0.0, w["start"] - trimmed), 3),
                                           "end": round(max(0.0, w["end"] - trimmed), 3)}
                                          for w in info["words"]],
                        "trimmed_s": round(trimmed, 3), "pause_s": pause}
                tags = context.timed(tags, text, info["words"])
                ready = time.monotonic()
                if index == 0:
                    timer.mark("tts_first_audio", ready)
                chunks.append({"index": index, "text": text, "audio": audio, "info": info,
                               "ready": ready, "start_sample": position, "tags": tags})
                position += len(audio)
                if player is not None:
                    player.add(audio, index)
                    # Pieces play back to back, so this one starts when the previous ends (or now).
                    play_time = max(ready, free_at)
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
        gaps, measured = player.underrun_s, True
        emit("end", {"played": [None if s is None else s + latency for s in starts]})
        if player.started_at:
            timer.mark("playback_start", min(player.started_at.values()))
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
        cut_s = None if cut_sample is None or not player.started_at else cut_sample / sample_rate
        heard = heard_text(chunks, cut_s, sample_rate) if cut_s else ""
        interrupted = {"reason": cancel.reason, "interrupted_at_s": None if cut_s is None else round(cut_s, 3),
                       "heard_text": heard}
        # The history keeps what the person heard, so the LLM knows where it was cut off (the system
        # prompt explains the "..."); nothing heard = an empty reply, which the history leaves out.
        reply.update(full_text=reply["text"], text=heard + "..." if heard else "", interrupted=interrupted)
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
