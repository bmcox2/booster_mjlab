"""Pretrained word vectors as a small lookup table (motion-vocabulary plan, M2: words for the selector).

Source: GloVe 6B 300-d (Pennington et al. 2014; Wikipedia + Gigaword, lowercase, 400k words), as shipped by
``sentence-transformers/average_word_embeddings_glove.6B.300d`` on Hugging Face: a safetensors matrix + a JSON vocabulary
(no pickles). ``build`` keeps the first ``n_words`` (GloVe orders words by frequency) in float16 -> one ``.npz``
(50k words x 300 = 30 MB), read with numpy alone (robot-friendly). A phrase's vector = the mean of its known words'
vectors; unknown words are skipped.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import numpy as np

WORDVEC = Path.home() / "robotics/data/wordvec"
SOURCE = WORDVEC / "glove6B300_st/0_WordEmbeddings"
TABLE = WORDVEC / "glove300_50k.npz"
_TOKEN = re.compile(r"[a-z0-9']+")


def build(n_words: int = 50_000, source: Path = SOURCE, out: Path = TABLE) -> Path:
    tok = json.loads((source / "whitespacetokenizer_config.json").read_text())
    vocab, stop = tok["vocab"], sorted(tok.get("stop_words", []))
    with open(source / "model.safetensors", "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        head = json.loads(f.read(n))["emb_layer.weight"]
        assert head["dtype"] == "F32"
        rows, dim = head["shape"]
        f.seek(8 + n + head["data_offsets"][0])
        keep = min(n_words + 1, rows)  # row 0 is the padding token
        mat = np.frombuffer(f.read(keep * dim * 4), dtype="<f4").reshape(keep, dim)
    words = np.array(vocab[1:keep])
    np.savez(out, words=words, vectors=mat[1:keep].astype(np.float16), stop_words=np.array(stop), source="GloVe 6B 300d (sentence-transformers)")
    print(f"[wordvec] {len(words)} words x {dim} -> {out} ({out.stat().st_size / 1e6:.0f} MB)")
    return out


class WordVectors:
    def __init__(self, path: Path = TABLE):
        z = np.load(path)
        self.vectors = z["vectors"].astype(np.float32)
        self.index = {str(w): i for i, w in enumerate(z["words"])}
        self.dim = self.vectors.shape[1]
        self.stop = {str(w) for w in z["stop_words"]} if "stop_words" in z.files else set()

    def tokens(self, text: str) -> list[str]:
        return _TOKEN.findall(text.lower())

    def mean(self, text: str, content_only: bool = False) -> tuple[np.ndarray, int]:
        """(mean vector of the known words, how many were known); zeros if none. ``content_only``: skip stop words
        (the source's English stop list: "the", "and", "it", ...)."""
        ids = [self.index[t] for t in self.tokens(text) if t in self.index and not (content_only and t in self.stop)]
        if not ids:
            return np.zeros(self.dim, np.float32), 0
        return self.vectors[ids].mean(0), len(ids)
