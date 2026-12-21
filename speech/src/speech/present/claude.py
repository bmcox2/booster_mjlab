"""One offline question to Claude Opus with a JSON answer (the script writer and its fact check, presentation_plan.md D8)."""

import json
import os

import anthropic

MODEL = "claude-opus-5-5"
PRICE = (4.0, 20.0)  # $ per million input / output tokens


class ClaudeError(Exception):
    """No usable answer; the message says why."""


def obj(**properties) -> dict:
    """A JSON schema object with every property required."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def ask_json(system: str, messages: list[dict], schema: dict, effort: str = "high", client=None) -> tuple[dict, float]:
    """-> (the answer, its cost in dollars). Streams, because a long answer at high effort can outlast a plain request."""
    if client is None:
        if not (os.environ.get("ANTHROPIC_API_KEY")):
            raise ClaudeError("no ANTHROPIC_API_KEY in speech/.env")
        client = anthropic.Anthropic()
    try:
        with client.beta.messages.stream(
            model=MODEL, max_tokens=64000, system=system, messages=messages,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",  # a wrongly refused request reruns elsewhere
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise ClaudeError("the ANTHROPIC_API_KEY in speech/.env isn't accepted") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeError("can't reach Claude: check the internet connection") from e
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"Claude answered with an error ({e.status_code}): {e.message}") from e
    if response.stop_reason != "end_turn":
        raise ClaudeError(f"Claude stopped early ({response.stop_reason})")
    usage = response.usage
    cost = (usage.input_tokens * PRICE[0] + usage.output_tokens * PRICE[1]) / 1e6
    return json.loads(next(b.text for b in response.content if b.type == "text")), cost
