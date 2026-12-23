"""speech/src/speech/character.py (presentation_plan.md C1): card + facts + mode + tags, voices, prompt caching."""

from types import SimpleNamespace

from speech import character
from speech.config import SPEECH_DIR, load_config
from speech.llm import ClaudeModel


def test_clean_text():
    text = "<!-- a note\nover lines -->\nOne line \\\ncontinued.\n\n\n\nNext."
    assert character.clean_text(text) == "One line continued.\n\nNext."


def test_clean_text_keeps_line_breaks_after_inline_notes():
    text = "- one. <!-- source -->\n- two \\\ncontinued. <!-- src -->\n<!-- own line -->\n- three"
    assert character.clean_text(text) == "- one.\n- two continued.\n- three"


def test_read_card_front_matter(tmp_path):
    card = tmp_path / "c.md"
    card.write_text('+++\nname = "X"\n[voice]\nkokoro = "v"\n+++\nYou are X.\n<!-- note -->\n')
    settings, text = character.read_card(card)
    assert settings == {"name": "X", "voice": {"kokoro": "v"}} and text == "You are X."


def _tree(tmp_path, facts: bool):
    (tmp_path / "character" / "modes").mkdir(parents=True)
    (tmp_path / "character" / "card.md").write_text("+++\n+++\nCARD")
    (tmp_path / "character" / "modes" / "conversation.md").write_text("<!-- x -->\nRULES")
    if facts:
        (tmp_path / "character" / "facts.md").write_text("FACTS")
    return {"card": "character/card.md", "mode": "conversation", "facts": "character/facts.md"}


def test_assemble_order_and_optional_facts(tmp_path):
    cfg = _tree(tmp_path, facts=False)
    assert character.assemble(cfg, tmp_path, "TAGS")[0] == "CARD\n\nRULES\n\nTAGS"
    (tmp_path / "character" / "facts.md").write_text("FACTS")
    assert character.assemble(cfg, tmp_path, "TAGS")[0] == "CARD\n\nFACTS\n\nRULES\n\nTAGS"
    assert character.assemble(cfg, tmp_path, "")[0] == "CARD\n\nFACTS\n\nRULES"


def test_apply_voice():
    tts = {"voice": "old", "cartesia": {"voice": "a"}, "orpheus": {"voice": "b"}}
    character.apply_voice(tts, {"kokoro": "k", "cartesia": "c", "elevenlabs": "e"})
    assert tts == {"voice": "k", "cartesia": {"voice": "c"}, "orpheus": {"voice": "b"}}  # no elevenlabs table: skipped


def test_load_config_uses_the_card():
    cfg = load_config()
    prompt = cfg["llm"]["system_prompt"]
    assert prompt.startswith("You are Talos")
    assert prompt.rstrip().endswith(cfg["context"]["prompt"].strip())  # tags last (bench/context_bench.py cuts them)
    assert "<!--" not in prompt and "+++" not in prompt and "\\\n" not in prompt
    card, _ = character.read_card(SPEECH_DIR / cfg["character"]["card"])
    assert cfg["tts"]["cartesia"]["voice"] == card["voice"]["cartesia"]


class _FakeStream:
    def __init__(self, text=("Hi.",)):
        self.text_stream = iter(text)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        usage = SimpleNamespace(input_tokens=10, output_tokens=2, cache_read_input_tokens=1500,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(usage=usage, stop_reason="end_turn")


def _sent_params(cache: bool) -> tuple[dict, dict]:
    model = ClaudeModel.__new__(ClaudeModel)  # no API key needed
    model.cfg = {"model": "claude-haiku-5-5", "provider": "anthropic", "max_tokens": 400, "cache": cache}
    model.usage = model.stop_reason = None
    sent = {}

    def stream(**params):
        sent.update(params)
        return _FakeStream()

    model.client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    result = model.reply([{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}])
    return sent, result


def test_claude_model_caches_system_and_conversation():
    sent, result = _sent_params(cache=True)
    assert sent["system"] == [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert result["usage"]["cache_read_input_tokens"] == 1500
    sent, _ = _sent_params(cache=False)
    assert sent["system"] == "SYS" and "cache_control" not in sent


def test_load_config_sets_the_turn_reminder():
    cfg = load_config()
    assert cfg["llm"]["turn_reminder"].startswith("At most 20 words")
    assert "turn_reminder" not in cfg["llm"]["system_prompt"]  # the +++ block isn't part of the prompt


def test_turn_reminder_ends_the_messages_and_caches_the_user_turn():
    model = ClaudeModel.__new__(ClaudeModel)
    model.cfg = {"model": "m", "provider": "anthropic", "system_prompt": "SYS", "turn_reminder": "SHORT", "cache": True}
    model.usage = model.stop_reason = None
    msgs = model.build_messages([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}], "hi")
    assert msgs[-2:] == [{"role": "user", "content": "hi"}, {"role": "system", "content": "SHORT"}]
    sent = {}

    def stream(**params):
        sent.update(params)
        return _FakeStream()

    model.client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    model.reply(msgs)
    assert sent["messages"][-1] == {"role": "system", "content": "SHORT"}
    assert sent["messages"][-2]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert msgs[-2] == {"role": "user", "content": "hi"}  # the caller's list isn't changed


def test_empty_reply_nudge_merges_into_the_reminder():
    model = ClaudeModel.__new__(ClaudeModel)
    model.cfg = {"model": "m", "provider": "anthropic"}
    model.usage = model.stop_reason = None
    calls = []

    def stream(**params):
        calls.append(params["messages"])
        return _FakeStream([] if len(calls) == 1 else ["Okay."])

    model.client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    result = model.reply([{"role": "system", "content": "SYS"}, {"role": "user", "content": "hm"},
                          {"role": "system", "content": "SHORT"}])
    assert result["text"] == "Okay." and result["retried_empty"]
    assert [m["role"] for m in calls[1]] == ["user", "system"]  # still one system message at the end
    assert calls[1][-1]["content"].startswith("SHORT ") and "Never stay silent" in calls[1][-1]["content"]


def test_a_mode_can_bring_its_own_facts(tmp_path):
    cfg = {**_tree(tmp_path, facts=True), "mode": "qa"}
    (tmp_path / "character" / "deep.md").write_text("DEEP")
    (tmp_path / "character" / "modes" / "qa.md").write_text('+++\nfacts = ["character/deep.md", "gone.md"]\n+++\nASK')
    assert character.assemble(cfg, tmp_path, "TAGS")[0] == "CARD\n\nFACTS\n\nDEEP\n\nASK\n\nTAGS"


def test_qa_mode():
    cfg = load_config(mode="qa")
    prompt = cfg["llm"]["system_prompt"]
    assert "taking their questions" in prompt and "More about you" in prompt and "<!--" not in prompt
    assert "More about you" not in load_config()["llm"]["system_prompt"]  # conversations stay short
    mode = cfg["character"]["settings"]["mode"]
    assert cfg["llm"]["turn_reminder"] == mode["turn_reminder"]
    assert "slide 3 (\"Body\")" in mode["aside_reminder"].format(n=3, title="Body")


def test_prewarm_writes_the_cache_entry_the_next_question_reads():
    model = ClaudeModel.__new__(ClaudeModel)
    model.cfg = {"model": "claude-haiku-5-5", "provider": "anthropic", "max_tokens": 400, "cache": True, "effort": "low",
                 "thinking": "disabled", "system_prompt": "SYSTEM"}
    sent = []

    def stream(**params):
        sent.append(params)
        return _FakeStream()

    def create(**params):
        sent.append(params)
        return SimpleNamespace(usage=SimpleNamespace(cache_read_input_tokens=0, cache_creation_input_tokens=5000))

    model.client = SimpleNamespace(messages=SimpleNamespace(stream=stream, create=create))
    assert model.prewarm()["cache_creation_input_tokens"] == 5000
    model.reply(model.build_messages([], "Hi"))
    warm, real = sent
    assert warm["max_tokens"] == 0 and "cache_control" not in warm  # not on the placeholder message
    assert all(warm[k] == real[k] for k in ("model", "system", "output_config", "thinking"))
