"""Stage 3 of the speech loop: the LLM (large language model). transcript.json -> reply.json

Run it (from the speech/ folder):
    uv run python -m speech.llm                         # reply to the most recent transcript
    uv run python -m speech.llm runs/<session>/turn_02  # reply to a specific turn

Two kinds of provider, picked by [llm] provider in config.toml (one [llm.<name>] table each):
    api = "anthropic"  Claude, through Anthropic's own SDK (ClaudeModel)
    api = "openai"     the "OpenAI-compatible" chat API many providers accept: Groq, Gemini, a local
                       Ollama (ChatModel). Switching among them = base_url, api_key_env and model.
[llm] fallback names a second table that answers when the provider fails before saying anything
(no internet, outage, rate limit), so a turn never goes silent because of one service.

A chat request is a list of messages, each with a role:
    system    - standing instructions ("you are a robot, answer in 1-3 spoken sentences")
    user      - what the person said
    assistant - what the model answered before
The model has no memory between requests. "Conversation history" = we resend the earlier turns
of this session every time.
"""

import argparse
import json
import os
import re
import time
from pathlib import Path

import anthropic
import openai
from openai import OpenAI

from speech.config import latest_turn, load_config

SENTENCE_END = re.compile(r"[.!?](\s|$)")

# gpt-oss writes dashes despite the prompt ("Got it—just a chat"). Spoken, a dash is a short pause,
# like a comma; as text, "it—just" would count as one word for word timing. Per character, so it
# works on streamed pieces. Non-breaking hyphens ("full‑body") become plain ones.
SPEAKABLE = str.maketrans({"\u2014": ", ", "\u2013": ", ", "\u2011": "-", "\u2018": "'", "\u2019": "'"})


def speakable(piece: str) -> str:
    return re.sub(r" *, +", ", ", piece.translate(SPEAKABLE))


class ThinkFilter:
    """Drop <think>...</think> blocks from streamed text. qwen3.8-27b sometimes starts its reply
    with an (empty) "thinking" block, which the voice would read out. Pieces can split a tag
    ("<thi" + "nk>"), so a possible partial tag at the end is held back until the next piece."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buffer, self.inside = "", False

    def feed(self, piece: str) -> str:
        self.buffer += piece
        out = ""
        while True:
            if self.inside:
                i = self.buffer.find(self.CLOSE)
                if i < 0:
                    self.buffer = self.buffer[-(len(self.CLOSE) - 1):]
                    return out
                self.buffer, self.inside = self.buffer[i + len(self.CLOSE):], False
                continue
            i = self.buffer.find(self.OPEN)
            if i >= 0:
                out += self.buffer[:i]
                self.buffer, self.inside = self.buffer[i + len(self.OPEN):], True
                continue
            hold = max((k for k in range(1, len(self.OPEN)) if self.buffer.endswith(self.OPEN[:k])),
                       default=0)
            out += self.buffer[:len(self.buffer) - hold]
            self.buffer = self.buffer[len(self.buffer) - hold:]
            return out

    def flush(self) -> str:
        out = "" if self.inside else self.buffer
        self.buffer = ""
        return out


class StreamingModel:
    """What every provider shares: the message list, streaming text out piece by piece, timing, and
    what to do when the model says nothing. Subclasses only implement _stream(messages)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.usage: dict | None = None
        self.stop_reason: str | None = None

    def build_messages(self, history: list[dict], user_text: str) -> list[dict]:
        messages = ([{"role": "system", "content": self.cfg["system_prompt"]}]
                    + history + [{"role": "user", "content": user_text}])
        if self.cfg.get("turn_reminder"):
            # The mode's one-line reminder (e.g. reply length), right after what the person said: models follow
            # the most recent instruction best. Not kept in the history (that is rebuilt from the turns).
            messages.append({"role": "system", "content": self.cfg["turn_reminder"]})
        return messages

    NUDGE = {"role": "system", "content": "Always say something short out loud in reply, "
                                          "even just a brief reaction. Never stay silent."}
    FALLBACK_TEXT = "Mm-hm."  # said if the model stays silent twice

    def _stream(self, messages: list[dict]):
        """Yield the reply's text as it arrives; set self.usage (and self.stop_reason) at the end."""
        raise NotImplementedError

    def reply(self, messages: list[dict], on_text=None, _start: float | None = None, cancel=None) -> dict:
        """Send messages, stream the answer back piece by piece, return text + timing.

        Streaming = the server sends the answer a few words at a time as it writes it, instead of
        all at once at the end. "First token" is when the first piece arrives; that number matters
        most for a talking robot, because speech can start then (step 4 of the plan).
        on_text(piece) is called for each piece (here: to print it as it arrives).
        cancel (speech.cancel.CancelToken): when set, stop reading and close the connection (checked as
        each piece arrives); the result then has "cancelled": True and no retry happens.
        """
        start = _start if _start is not None else time.monotonic()  # a retry keeps the first start
        first_token_seconds = first_sentence_seconds = None
        pieces = []
        self.usage = self.stop_reason = None
        thinking = ThinkFilter()
        cancelled = False
        stream = self._stream(messages)
        try:
            for raw in stream:
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    break
                piece = speakable(thinking.feed(raw))
                if not pieces and not piece.strip():
                    continue  # nothing speakable yet (thinking block, leading newlines)
                if first_token_seconds is None:
                    first_token_seconds = time.monotonic() - start
                pieces.append(piece)
                if first_sentence_seconds is None and SENTENCE_END.search("".join(pieces)):
                    first_sentence_seconds = time.monotonic() - start
                if on_text:
                    on_text(piece)
        finally:
            stream.close()  # closes the HTTP stream now (not when garbage-collected) if we stopped early
        if cancelled:
            return {"text": "".join(pieces).strip(), "cancelled": True,
                    "first_token_seconds": round(first_token_seconds or 0.0, 3),
                    "first_sentence_seconds": round(first_sentence_seconds or 0.0, 3),
                    "total_seconds": round(time.monotonic() - start, 3),
                    "usage": None, "provider": self.cfg["provider"], "model": self.cfg["model"]}
        tail = speakable(thinking.flush())
        if tail and (pieces or tail.strip()):
            pieces.append(tail)
            if on_text:
                on_text(tail)

        if not "".join(pieces).strip() and _start is not None:
            # Silent twice: say a short acknowledgement rather than nothing.
            if on_text:
                on_text(self.FALLBACK_TEXT)
            pieces = [self.FALLBACK_TEXT]
            first_token_seconds = first_sentence_seconds = time.monotonic() - start
        if not "".join(pieces).strip() and _start is None:
            # Seen 2026-11-11 with qwen3.8-27b: after a statement that needs no answer, it sometimes
            # ends its reply at once (1 token, no text) and the robot just stays silent. Ask once
            # more with a nudge; timings then count from the first attempt.
            if messages[-1]["role"] == "system":  # one system message at the end: merge the nudge into it
                nudged = messages[:-1] + [{"role": "system",
                                           "content": messages[-1]["content"] + " " + self.NUDGE["content"]}]
            else:
                nudged = messages + [self.NUDGE]
            retry = self.reply(nudged, on_text, _start=start, cancel=cancel)
            return {**retry, "retried_empty": True}

        result = {
            "text": "".join(pieces).strip(),
            "first_token_seconds": round(first_token_seconds or 0.0, 3),
            # when the first full sentence had arrived (streamed speech could start then)
            "first_sentence_seconds": round(first_sentence_seconds or time.monotonic() - start, 3),
            "total_seconds": round(time.monotonic() - start, 3),
            "usage": self.usage,  # tokens = word pieces; providers limit and bill by tokens
            "provider": self.cfg["provider"],
            "model": self.cfg["model"],
        }
        if self.stop_reason not in (None, "end_turn", "stop"):
            result["stop_reason"] = self.stop_reason  # e.g. max_tokens, refusal: worth a look
        return result


class ChatModel(StreamingModel):
    """Any provider with the OpenAI-compatible chat API (Groq here)."""

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.client = OpenAI(base_url=cfg["base_url"], api_key=os.environ[cfg["api_key_env"]])

    def _stream(self, messages: list[dict]):
        extra = {}
        if "reasoning_effort" in self.cfg:
            extra["reasoning_effort"] = self.cfg["reasoning_effort"]
        if "max_tokens" in self.cfg:  # without it Groq assumes a long reply and can refuse on the free tier
            extra["max_tokens"] = int(self.cfg["max_tokens"])
        stream = self.client.chat.completions.create(
            model=self.cfg["model"], messages=messages, stream=True,
            stream_options={"include_usage": True}, **extra)
        try:
            for chunk in stream:
                if chunk.usage:  # the last chunk carries the token counts
                    self.usage = chunk.usage.model_dump()
                if chunk.choices:
                    if chunk.choices[0].finish_reason:
                        self.stop_reason = chunk.choices[0].finish_reason
                    if chunk.choices[0].delta.content:
                        yield chunk.choices[0].delta.content
        finally:
            stream.close()  # stopped early (barge-in): drop the connection instead of reading the rest


class ClaudeModel(StreamingModel):
    """Claude through Anthropic's SDK. Differences from the chat API above: the system prompt is a
    separate field (not the first message); `effort` sets how hard the model thinks; thinking can be
    turned off on Haiku 5.5 (effort low/medium/high only) but not on Opus 5.5 or Fable 5.2."""

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        # One quick retry, then give up so the fallback provider can answer instead of a long wait.
        self.client = anthropic.Anthropic(api_key=os.environ[cfg["api_key_env"]], max_retries=1,
                                          timeout=anthropic.Timeout(20.0, connect=3.0))

    def prewarm(self) -> dict | None:
        """Put the system prompt in the prompt cache without asking anything (max_tokens = 0: nothing is written or
        billed as output), so the next real request reads it. An entry lives 5 minutes, longer each time it is read.
        Same system block, effort and thinking as _stream: anything else would be another cache entry."""
        if not self.cfg.get("cache"):
            return None
        params = {}
        if "effort" in self.cfg:
            params["output_config"] = {"effort": self.cfg["effort"]}
        if "thinking" in self.cfg:
            params["thinking"] = {"type": self.cfg["thinking"]}
        system = [{"type": "text", "text": self.cfg["system_prompt"], "cache_control": {"type": "ephemeral"}}]
        usage = self.client.messages.create(model=self.cfg["model"], max_tokens=0, system=system,
                                            messages=[{"role": "user", "content": "warmup"}], **params).usage
        return {"cache_read_input_tokens": usage.cache_read_input_tokens or 0,
                "cache_creation_input_tokens": usage.cache_creation_input_tokens or 0}

    def _stream(self, messages: list[dict]):
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else None
        params = {"model": self.cfg["model"], "max_tokens": int(self.cfg.get("max_tokens", 1024)),
                  "messages": messages[1:] if system is not None else messages}
        if system is not None:
            params["system"] = system
            if self.cfg.get("cache"):
                # Prompt caching (presentation_plan.md C1): a breakpoint on the system prompt (stable all session),
                # plus the automatic one that moves with the conversation, so each turn reuses the turns before it.
                params["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if self.cfg.get("cache"):
            params["cache_control"] = {"type": "ephemeral"}
            msgs = params["messages"]
            if len(msgs) >= 2 and msgs[-1]["role"] == "system" and msgs[-2]["role"] == "user" \
                    and isinstance(msgs[-2]["content"], str):
                # A turn reminder ends the request but isn't kept in the history, so the automatic breakpoint (on
                # the reminder) would never be reused: also mark what the person said, which the next turn repeats.
                params["messages"] = msgs[:-2] + [
                    {"role": "user", "content": [{"type": "text", "text": msgs[-2]["content"],
                                                  "cache_control": {"type": "ephemeral"}}]}, msgs[-1]]
        if "effort" in self.cfg:
            params["output_config"] = {"effort": self.cfg["effort"]}
        if "thinking" in self.cfg:
            params["thinking"] = {"type": self.cfg["thinking"]}
        # A later "system" message (the NUDGE) stays in messages: Claude accepts a system message
        # after the user's, as the last entry.
        with self.client.messages.stream(**params) as stream:
            yield from stream.text_stream
            final = stream.get_final_message()
        self.usage = {"input_tokens": final.usage.input_tokens, "output_tokens": final.usage.output_tokens,
                      "cache_read_input_tokens": final.usage.cache_read_input_tokens or 0,
                      "cache_creation_input_tokens": final.usage.cache_creation_input_tokens or 0}
        self.stop_reason = final.stop_reason


PROVIDER_ERRORS = (anthropic.APIError, openai.APIError)


def provider_settings(llm_cfg: dict, name: str) -> dict:
    """[llm]'s shared keys (system_prompt, max_tokens) + the [llm.<name>] table + provider = name."""
    shared = {k: v for k, v in llm_cfg.items() if not isinstance(v, dict) and k not in ("provider", "fallback")}
    return {**shared, **llm_cfg[name], "provider": name}


def make_model(settings: dict) -> StreamingModel:
    return ClaudeModel(settings) if settings.get("api") == "anthropic" else ChatModel(settings)


class LLM:
    """The configured provider, with the fallback provider behind it. Same interface as a model."""

    def __init__(self, llm_cfg: dict):
        self.primary = make_model(provider_settings(llm_cfg, llm_cfg["provider"]))
        name = llm_cfg.get("fallback", "")
        self.backup = make_model(provider_settings(llm_cfg, name)) if name else None
        self.cfg = self.primary.cfg

    def build_messages(self, history: list[dict], user_text: str) -> list[dict]:
        return self.primary.build_messages(history, user_text)

    def warm_up(self) -> None:
        """One tiny request at start, so the first real turn doesn't pay for opening the connection
        (~0.5 s extra for Claude). A failure here only means the first turn may use the fallback."""
        try:
            self.primary.reply(self.primary.build_messages([], "Hi"))
        except PROVIDER_ERRORS as e:
            print(f"[llm] {self.primary.cfg['provider']} warm-up failed ({type(e).__name__}); "
                  "turns will fall back until it works")

    def prewarm(self) -> dict | None:
        """ClaudeModel.prewarm(); None if the provider has no such cache or can't be reached."""
        try:
            return self.primary.prewarm() if isinstance(self.primary, ClaudeModel) else None
        except PROVIDER_ERRORS as e:
            print(f"[llm] couldn't warm the prompt cache ({type(e).__name__})")
            return None

    def reply(self, messages: list[dict], on_text=None, cancel=None) -> dict:
        said = []

        def tracked(piece):
            said.append(piece)
            if on_text:
                on_text(piece)

        try:
            return self.primary.reply(messages, tracked, cancel=cancel)
        except PROVIDER_ERRORS as e:
            if said or self.backup is None or (cancel is not None and cancel.is_set()):
                raise  # half a reply was already spoken: a second voice mid-sentence is worse
            print(f"[llm] {self.primary.cfg['provider']} failed ({type(e).__name__}: {e}); "
                  f"answering with {self.backup.cfg['provider']}")
            result = self.backup.reply(messages, on_text, cancel=cancel)
            return {**result, "fell_back_from": self.primary.cfg["provider"], "error": str(e)[:300]}


SENTENCE_STOP = re.compile(r"[.!?](?=\s|$)")


def whole_sentences(full: str, heard: str) -> str:
    """An interrupted reply as the history keeps it: the reply up to the end of the sentence the cut fell in (or, if
    the LLM hadn't finished that sentence yet, up to the last whole one). Never a broken sentence: 2026-12-08, history
    entries ending mid-sentence or in "..." made the model end its later stories the same way ("One night, she...")."""
    m = SENTENCE_STOP.search(full, max(0, len(heard) - 1))
    if m:
        return full[:m.end()]
    ends = [m.end() for m in SENTENCE_STOP.finditer(full)]
    return full[:ends[-1]] if ends else heard  # (rare: cut inside a first sentence the LLM hadn't finished)


def interrupted_note(heard: str) -> str:
    """Put in front of what the person said next: where they cut the robot off (the system prompt explains it)."""
    return f'[interrupted: they heard only up to "...{" ".join(heard.split()[-8:])}"] '


def _session(turn: Path) -> tuple[list[dict], str]:
    history, note = [], ""
    for earlier in sorted(turn.parent.glob("turn_*")):
        if earlier.name >= turn.name:
            break
        transcript, reply = earlier / "transcript.json", earlier / "reply.json"
        if not (transcript.exists() and reply.exists()):
            continue
        r = json.loads(reply.read_text())
        if not r["text"]:  # empty replies are left out: they teach the model that silence is an answer
            continue        # (and one cut before its voice started was merged into the next turn)
        history.append({"role": "user", "content": note + json.loads(transcript.read_text())["text"]})
        history.append({"role": "assistant", "content": r["text"]})
        heard = (r.get("interrupted") or {}).get("heard_text")
        note = interrupted_note(heard) if heard else ""
    return history, note


def session_history(turn: Path) -> list[dict]:
    """Earlier turns of the same session, as user/assistant messages. After an interrupted reply, the person's next
    message starts with interrupted_note()."""
    return _session(turn)[0]


def pending_note(turn: Path) -> str:
    """interrupted_note() for this turn's message if the last reply before it was cut off, else ""."""
    return _session(turn)[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Reply to a turn's transcript.json; save reply.json.")
    parser.add_argument("turn", nargs="?", type=Path, help="turn folder (default: most recent)")
    args = parser.parse_args()
    turn = args.turn or latest_turn()

    transcript = turn / "transcript.json"
    if not transcript.exists():
        raise SystemExit(f"No {transcript}. Run speech-to-text first: uv run python -m speech.stt")
    user_text = json.loads(transcript.read_text())["text"]

    model = LLM(load_config()["llm"])
    messages = model.build_messages(session_history(turn), user_text)
    # request.json = exactly what was sent, so you can see (and later replay) the full prompt.
    (turn / "request.json").write_text(json.dumps(
        {"model": model.cfg["model"], "messages": messages}, indent=2, ensure_ascii=False))

    print(f'you: "{user_text}"')
    print("robot: ", end="", flush=True)
    result = model.reply(messages, on_text=lambda piece: print(piece, end="", flush=True))
    print()

    (turn / "reply.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"first words after {result['first_token_seconds']:.2f} s, "
          f"full reply after {result['total_seconds']:.2f} s ({result['model']} on {result['provider']})")
    print(f"saved {turn / 'request.json'} and {turn / 'reply.json'}")


if __name__ == "__main__":
    main()
