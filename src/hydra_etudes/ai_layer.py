"""Text -> ProjectInput with the Claude API (tool use). Never imported by the engine.

The model only reads input values in the text. Missing values are the demo defaults, listed
as assumptions for the user to confirm before any run. The text written by the model is ignored.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Any, NamedTuple

from pydantic import ValidationError

from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput

if TYPE_CHECKING:
    from anthropic import Anthropic

KEY_VARIABLE = "ANTHROPIC_API_KEY"
TOOL_NAME = "record_project"
LEVELS = {"ground_level_m", "critical_user_level_m"}  # same datum: one alone means little
log = logging.getLogger(__name__)


class ParsedRequest(NamedTuple):
    project: ProjectInput
    assumptions: list[str]  # fields absent from the text: demo defaults ("hypothèses retenues")
    warnings: list[str]  # French


class AiError(Exception):
    """French messages for the user, with the HTTP status the Studio API answers."""

    def __init__(self, messages: list[str], status: int) -> None:
        super().__init__(" ".join(messages))
        self.messages, self.status = messages, status


def _error(name: str, status: int, **values: Any) -> AiError:
    return AiError([load_config("ui_fr")["ai"]["errors"][name].format(**values)], status)


def _key() -> str:
    return os.environ.get(KEY_VARIABLE, "").strip()


def unavailable() -> str | None:
    """French reason why the text box cannot be used, None when a key is set."""
    return None if _key() else load_config("ui_fr")["ai"]["errors"]["no_key"]


def make_client() -> Anthropic:
    key = _key()
    if not key:
        raise _error("no_key", 503)
    if not (key.isascii() and key.isprintable()):  # would fail while writing the HTTP header
        raise _error("bad_key", 502)
    from anthropic import Anthropic  # slow import, useless without a key

    cfg = load_config("ai")
    return Anthropic(api_key=key, timeout=cfg["timeout_s"], max_retries=cfg["max_retries"])


def project_tool() -> dict[str, Any]:
    """Tool with the ProjectInput schema, every field optional.

    Strict tools accept no bounds (`gt`, `min_length`): ProjectInput checks them afterwards.
    """
    schema = ProjectInput.model_json_schema()
    kept = ("type", "enum", "description")
    return {
        "name": TOOL_NAME,
        "description": load_config("ai")["tool_description"],
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                name: {k: prop[k] for k in kept if k in prop}
                for name, prop in schema["properties"].items()
            },
            "required": [],
            "additionalProperties": False,
        },
    }


def _ask(text: str, client: Anthropic) -> dict[str, Any]:
    """Input of the tool call: the only part of the answer that is used."""
    import anthropic

    cfg = load_config("ai")
    try:
        answer = client.messages.create(
            model=cfg["model"],
            max_tokens=cfg["max_tokens"],
            output_config={"effort": cfg["effort"]},
            system=cfg["system_prompt"],
            tools=[project_tool()],
            # this model refuses a forced tool: the prompt asks for the call
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": text}],
        )
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        raise _error("bad_key", 502) from exc
    except anthropic.RateLimitError as exc:
        raise _error("busy", 503) from exc
    except anthropic.APIStatusError as exc:
        log.warning("Claude API: HTTP %s, request %s", exc.status_code, exc.request_id)
        if exc.status_code >= 500:
            raise _error("busy", 503) from exc
        raise _error("refused", 502, code=exc.status_code) from exc
    except anthropic.APIConnectionError as exc:  # timeout included
        raise _error("offline", 503) from exc
    except anthropic.AnthropicError as exc:  # unreadable answer
        raise _error("not_understood", 502) from exc
    # else cut (max_tokens), refused, only a sentence, or a web page sent by a proxy (str)
    stop_reason = getattr(answer, "stop_reason", None)
    if stop_reason == "tool_use":
        for block in answer.content:
            if block.type == "tool_use" and block.name == TOOL_NAME:
                return dict(block.input)
    log.warning("Claude API: no tool call, stop reason %s", stop_reason)
    raise _error("not_understood", 502)


def parse_request(text: str, client: Anthropic | None = None) -> ParsedRequest:
    """Read the project described by `text`; nothing is run. Raises AiError (French)."""
    text, limit = text.strip(), load_config("ai")["max_text_chars"]
    if not text:
        raise _error("empty", 422)
    if len(text) > limit:
        raise _error("too_long", 422, limit=limit)
    found = {k: v for k, v in _ask(text, client or make_client()).items() if v not in (None, "")}
    if not found:
        raise _error("nothing_found", 422)

    cfg = load_config("ui_fr")
    demo, texts = cfg["demo_project"], cfg["ai"]
    assumptions = [name for name in demo if name not in found]
    try:
        project = ProjectInput(**{**demo, **found})
    except ValidationError as exc:
        messages = [texts["errors"]["invalid"], *ui.input_errors(exc)]
        levels = [n for n in assumptions if n in {*LEVELS, "tower_height_m"}]
        if levels and any(not e["loc"] for e in exc.errors()):  # levels that do not fit together
            used = ", ".join(f"{cfg['fields'][n]} = {ui.input_text(n, demo[n])}" for n in levels)
            messages.append(texts["errors"]["default_used"].format(values=used))
        raise AiError(messages, 422) from exc
    warnings = []
    if len(LEVELS & set(assumptions)) == 1:
        warnings.append(texts["warnings"]["one_level"])
    if project.support_type == "columns":
        warnings.append(texts["warnings"]["columns"])
    return ParsedRequest(project, assumptions, warnings)
