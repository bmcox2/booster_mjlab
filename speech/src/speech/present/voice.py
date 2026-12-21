"""The talk's voice, from files (presentation_plan.md P3a / P3b): each line is voiced once and kept in tts_cache/.

CachedTTS has TextToSpeech's `synthesize`, so stream_reply can't tell the difference. The key is the text plus every
voice setting (engine, model, voice...): change one and the line is voiced again. Lines voiced by the fallback engine
are never kept: they would sit in the talk with another voice.
"""

import hashlib
import json
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from speech.tts import SAMPLE_RATE, TextToSpeech

NOT_VOICE = {"timeout_s", "api_key_env"}  # engine settings that don't change the sound


class CachedTTS:
    def __init__(self, folder: Path, tts_cfg: dict, tts=None):
        """`tts`: what voices the missing lines (default: TextToSpeech, only made when a line is missing)."""
        self.folder, self.cfg = Path(folder), tts_cfg
        self.engine = tts_cfg.get("engine", "kokoro")
        self._tts, self._lock = tts, threading.Lock()
        self.hits = self.misses = 0
        settings = ({"voice": tts_cfg.get("voice")} if self.engine == "kokoro" else
                    {k: v for k, v in tts_cfg.get(self.engine, {}).items() if k not in NOT_VOICE})
        self._settings = json.dumps({"engine": self.engine, **settings}, sort_keys=True)

    def path(self, text: str) -> Path:
        return self.folder / f"{hashlib.sha256(f'{self._settings}\n{text}'.encode()).hexdigest()[:20]}.wav"

    def has(self, text: str) -> bool:
        return self.path(text).is_file() and self.path(text).with_suffix(".json").is_file()

    def synthesize(self, text: str, voice: str | None = None) -> tuple[np.ndarray, dict]:
        wav = self.path(text)
        if voice is None and self.has(text):
            pcm, _ = sf.read(wav, dtype="int16")
            with self._lock:
                self.hits += 1
            return pcm.astype(np.float32) / 32768, {**json.loads(wav.with_suffix(".json").read_text()),
                                                    "synthesize_seconds": 0.0, "cached": True}
        with self._lock:
            self.misses += 1
            if self._tts is None:
                self._tts = TextToSpeech(self.cfg)
        audio, info = self._tts.synthesize(text, voice)
        if voice is None and info.get("engine", self.engine) == self.engine and len(audio):
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = wav.with_name(f".{wav.stem}_{threading.get_ident()}.wav")
            sf.write(tmp, np.clip(np.round(audio * 32768), -32768, 32767).astype(np.int16), SAMPLE_RATE, subtype="PCM_16")
            wav.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False))
            tmp.rename(wav)  # last: a half-written pair never counts as cached
        return audio, info
