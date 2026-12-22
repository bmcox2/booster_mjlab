"""presenter_words: which parts of a lecture get transcribed, and when a cached words file is still good."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import presenter_words as pw  # noqa: E402


def T(a, b):
    return dict(take="x", start=a, end=b)


def test_spans_are_padded_joined_and_start_at_zero():
    assert pw.padded_spans([T(100, 110), T(5, 12), T(125, 130)], 10) == [(0.0, 22), (90, 140)]


def test_covered():
    assert pw.covered([T(5, 12)], {"words": []})  # old whole-lecture file
    assert pw.covered([T(5, 12)], {"spans": [[0, 22]]})
    assert not pw.covered([T(5, 12), T(30, 40)], {"spans": [[0, 22]]})


def test_takes_are_the_shots_with_a_wav(tmp_path):
    (tmp_path / "shots/C1").mkdir(parents=True)
    (tmp_path / "audio").mkdir()
    shots = [dict(shot=f"s{i:03d}", start=10.0 * i, end=10.0 * i + 6) for i in range(3)]
    (tmp_path / "shots/C1/L07.json").write_text(json.dumps(dict(shots=shots)))
    (tmp_path / "audio/199_test_L07_s001.wav").touch()
    got = pw.lecture_takes(dict(id="199_test", course="C1"), "C1-lecture07.mp4", tmp_path, tmp_path)
    assert got == [dict(take="199_test_L07_s001", start=10.0, end=16.0)]


def test_word_times_count_from_the_lecture_start():
    class W:
        word, start, end, probability = " Hello,", 1.0, 1.5, 0.9

    class S:
        words = [W]

    class Tok:
        def get_vocab(self):
            return {"10": 7, "ten": 8, "<|0.00|>": 9}

    class M:
        hf_tokenizer = Tok()

        def transcribe(self, audio, **kw):
            assert kw["suppress_tokens"] == [-1, 7]  # digits blocked, words and timestamps not
            assert len(audio) == 20 * pw.SR
            return [S], None

    assert pw.transcribe(np.zeros(100 * pw.SR), [(30, 50)], M(), 1) == [dict(w="hello", a=31.0, b=31.5, p=0.9)]
