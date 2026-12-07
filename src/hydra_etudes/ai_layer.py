"""Text -> ProjectInput, read by the provider of config/ai.yaml. Never imported by the engine.

rules (default): text_rules.py, no AI and no network. gemini, ollama, anthropic: a model only reads
input values in the text, the sentences it writes are ignored. A provider that fails, has no key or
gives unusable values is replaced by the rules, and the result says so. Missing values are the
demo defaults, listed as assumptions for the user to confirm before any run.

`ask` is the one entry to a model for the reservoir assistant (assistant.py): a JSON object answer
from the provider, with the provider and the model that answered. Ollama: the model of the config,
or the first installed of `models_preference` when it is missing (never a coder model, never a
`:cloud` model not listed in `cloud_models_allowed`), with a visible notice.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from http.client import HTTPException
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import ValidationError

from hydra_etudes import text_rules
from hydra_etudes import ui_data as ui
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput

if TYPE_CHECKING:
    from anthropic import Anthropic

RULES = "rules"
KEYS = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}  # environment only
TOOL_NAME = "record_project"
LEVELS = {"ground_level_m", "critical_user_level_m"}  # same datum: one alone means little
log = logging.getLogger(__name__)


class ParsedRequest(NamedTuple):
    project: ProjectInput
    assumptions: list[str]  # fields absent from the text: demo defaults ("hypothèses retenues")
    warnings: list[str]  # French
    provider: str = RULES  # the one that really read the text
    notice: str | None = None  # French: why the chosen provider was not used
    model: str | None = None  # model that read the text (None = rules)


class Reply(NamedTuple):
    """Answer of `ask`: the JSON object and who answered it."""

    data: dict[str, Any]
    provider: str
    model: str | None
    notice: str | None = None  # French: model replaced by another installed one
    elapsed_s: float = 0.0


class AiError(Exception):
    """French messages for the user, with the HTTP status the Studio API answers."""

    def __init__(self, messages: list[str], status: int) -> None:
        super().__init__(" ".join(messages))
        self.messages, self.status = messages, status


def provider_label(provider: str) -> str:
    return load_config("ui_fr")["ai"]["providers"].get(provider, provider)


def answered_by(provider: str, model: str | None) -> str:
    """« ollama · llama3 », or « règles intégrées »: shown on every answer of the assistant."""
    texts = load_config("ui_fr")["ai"]
    if provider == RULES or not model:
        return texts["answered_by_rules"] if provider == RULES else provider_label(provider)
    return texts["answered_by"].format(provider=provider, model=model)


def _error(name: str, status: int, provider: str = "", **values: Any) -> AiError:
    text = load_config("ui_fr")["ai"]["errors"][name]
    values |= {"service": provider_label(provider), "variable": KEYS.get(provider, "")}
    return AiError([text.format(**values)], status)


def _key(provider: str) -> str:
    """Key of the provider. It goes in one HTTP header and nowhere else."""
    key = os.environ.get(KEYS[provider], "").strip()
    if not key:
        raise _error("no_key", 503, provider)
    if not (key.isascii() and key.isprintable()):  # would fail while writing the HTTP header
        raise _error("bad_key", 502, provider)
    return key


def configured() -> str:
    return load_config("ai")["provider"]


def unavailable(provider: str) -> str | None:
    """French reason why this provider cannot be used, known before any call."""
    if provider != RULES and provider not in READERS:
        return _error("unknown_provider", 503, provider).messages[0]
    try:
        if provider in KEYS:
            _key(provider)
    except AiError as exc:
        return exc.messages[0]
    return None


def status() -> dict[str, str | None]:
    """Provider that will read the next text, for the text box, and its model."""
    chosen = configured()
    reason = unavailable(chosen)
    model, model_notice = None, None
    if not reason:
        try:
            model, model_notice = model_for(chosen)
        except AiError as exc:
            reason = exc.messages[0]
    used = RULES if reason else chosen
    return {
        "provider": used,
        "provider_label": provider_label(used),
        "model": model if not reason else None,
        "answered_by": answered_by(used, model if not reason else None),
        "hint": load_config("ui_fr")["ai"]["hints"][used],
        "notice": _fallback(reason) if reason else model_notice,
    }


def _fallback(reason: str) -> str:
    return load_config("ui_fr")["ai"]["fallback"].format(reason=reason)


# --------------------------------------------------------------------------- #
# Providers: text -> fields found
# --------------------------------------------------------------------------- #


def _properties() -> dict[str, dict[str, Any]]:
    """Fields of ProjectInput. No bounds: ProjectInput checks them afterwards."""
    kept = ("type", "enum", "description")
    return {
        name: {k: prop[k] for k in kept if k in prop}
        for name, prop in ProjectInput.model_json_schema()["properties"].items()
    }


def _prompt(answer: str) -> str:
    cfg = load_config("ai")
    return f"{cfg['system_prompt']}\n{cfg[answer]}"


class _NoRedirect(HTTPRedirectHandler):
    """A redirect would send the key to another address."""

    def redirect_request(self, *args: Any, **kw: Any) -> None:
        return None


def _post(url: str, body: Mapping[str, Any], headers: Mapping[str, str]) -> Any:
    """JSON answer of a POST. Replaced in the tests: no test uses the network."""
    request = Request(
        url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers}
    )
    with build_opener(_NoRedirect).open(request, timeout=load_config("ai")["timeout_s"]) as r:
        return json.loads(r.read())


def _get(url: str, timeout_s: float) -> Any:
    """JSON answer of a GET (list of the Ollama models). Replaced in the tests."""
    with build_opener(_NoRedirect).open(Request(url), timeout=timeout_s) as r:
        return json.loads(r.read())


# --------------------------------------------------------------------------- #
# Model of each provider; Ollama: installed models, preference order, exclusions
# --------------------------------------------------------------------------- #


def _same_model(a: str, b: str) -> bool:
    """`llama3` is `llama3:latest`."""
    return a.removesuffix(":latest") == b.removesuffix(":latest")


def model_allowed(name: str, cfg: Mapping[str, Any] | None = None) -> bool:
    """Never a coder model; a `:cloud` model (data sent outside the PC) only if listed by the
    owner in `cloud_models_allowed`."""
    cfg = load_config("ai")["ollama"] if cfg is None else cfg
    low = name.lower()
    if any(part in low for part in cfg["excluded_name_parts"]):
        return False
    if low.endswith(cfg["cloud_suffix"]):
        return any(_same_model(name, m) for m in cfg.get("cloud_models_allowed") or [])
    return True


def choose_model(
    installed: list[str], cfg: Mapping[str, Any] | None = None
) -> tuple[str | None, str | None]:
    """(model, French notice). The configured model if installed and allowed, else the first
    installed and allowed of `models_preference` (notice), else None (the rules take over)."""
    cfg = load_config("ai")["ollama"] if cfg is None else cfg
    wanted = cfg["model"]

    def found(name: str) -> str | None:
        if not model_allowed(name, cfg):
            return None
        return next((m for m in installed if _same_model(m, name)), None)

    if found(wanted):
        return wanted, None
    texts = load_config("ui_fr")["ai"]
    for name in cfg["models_preference"]:
        if found(name):
            return name, texts["model_replaced"].format(wanted=wanted, model=name)
    return None, texts["errors"]["no_model"].format(models=", ".join(cfg["models_preference"]))


def installed_models() -> list[str]:
    """Names of the models installed in Ollama (GET /api/tags). Raises OSError / ValueError."""
    cfg = load_config("ai")["ollama"]
    answer = _get(cfg["url"].rstrip("/") + cfg["tags_path"], cfg["tags_timeout_s"])
    return [str(m["name"]) for m in answer["models"]]


def model_for(provider: str) -> tuple[str | None, str | None]:
    """(model that will answer, French notice). Ollama: the list of the installed models decides
    (unreadable list: the configured model, the call itself then says if Ollama is down); no
    allowed model installed = AiError."""
    if provider == RULES:
        return None, None
    cfg = load_config("ai")[provider]
    if provider != "ollama":
        return cfg["model"], None
    try:
        installed = installed_models()
    except (OSError, HTTPException, ValueError, LookupError, TypeError) as exc:
        log.warning("ollama: list of models not read (%s)", type(exc).__name__)
        return cfg["model"], None
    model, notice = choose_model(installed, cfg)
    if model is None:
        raise AiError([f"{provider_label(provider)} : {notice}"], 503)
    return model, notice


def _ask_json(
    provider: str, url: str, body: Mapping[str, Any], headers: Mapping[str, str],
    text_of: Callable[[Any], str],
) -> dict[str, Any]:  # fmt: skip
    """Call a REST provider. Answers and headers are never logged, only the HTTP code."""
    try:
        found = json.loads(text_of(_post(url, body, headers)))
    except HTTPError as exc:
        log.warning("%s: HTTP %s", provider, exc.code)
        if exc.code in (401, 403):
            raise _error("bad_key", 502, provider) from None
        if exc.code == 429 or exc.code >= 500:
            raise _error("busy", 503, provider) from None
        raise _error("refused", 502, provider, code=exc.code) from None
    except (ValueError, LookupError, TypeError, AttributeError):  # not the expected JSON
        raise _error("not_understood", 502, provider) from None
    except (OSError, HTTPException):  # no connection, timeout, answer cut
        raise _error("not_running" if provider == "ollama" else "offline", 503, provider) from None
    if not isinstance(found, dict):
        raise _error("not_understood", 502, provider)
    return found


def _schema(properties: Mapping[str, Any], required: list[str]) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": dict(properties)}
    if required:
        schema["required"] = list(required)
    return schema


def _ask_gemini(
    system: str, user: str, properties: Mapping[str, Any], required: list[str], model: str,
    client: Any = None,
) -> dict[str, Any]:  # fmt: skip
    key, cfg = _key("gemini"), load_config("ai")["gemini"]
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _schema(properties, required),
        },
    }

    def text_of(answer: Any) -> str:
        parts = answer["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    url = cfg["url"].format(model=model)
    return _ask_json("gemini", url, body, {"X-goog-api-key": key}, text_of)


def _ask_ollama(
    system: str, user: str, properties: Mapping[str, Any], required: list[str], model: str,
    client: Any = None,
) -> dict[str, Any]:  # fmt: skip
    cfg = load_config("ai")["ollama"]
    body: dict[str, Any] = {
        "model": model,
        "stream": False,
        "options": {"temperature": cfg.get("temperature", 0)},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if cfg.get("json_output", True):  # JSON mode: the answer follows the schema
        body["format"] = _schema(properties, required)
    url = cfg["url"].rstrip("/") + cfg.get("chat_path", "")
    return _ask_json("ollama", url, body, {}, lambda a: a["message"]["content"])


def _read_gemini(text: str, model: str | None = None) -> dict[str, Any]:
    model = model or load_config("ai")["gemini"]["model"]
    return _ask_gemini(_prompt("answer_json"), text, _properties(), [], model)


def _read_ollama(text: str, model: str | None = None) -> dict[str, Any]:
    model = model or load_config("ai")["ollama"]["model"]
    return _ask_ollama(_prompt("answer_json"), text, _properties(), [], model)


def make_client() -> Anthropic:
    key = _key("anthropic")
    from anthropic import Anthropic  # slow import, useless without a key

    cfg = load_config("ai")
    return Anthropic(
        api_key=key, timeout=cfg["timeout_s"], max_retries=cfg["anthropic"]["max_retries"]
    )


def project_tool() -> dict[str, Any]:
    """Tool with the ProjectInput schema, every field optional.

    Strict tools accept no bounds (`gt`, `min_length`).
    """
    return {
        "name": TOOL_NAME,
        "description": load_config("ai")["tool_description"],
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": _properties(),
            "required": [],
            "additionalProperties": False,
        },
    }


def _read_anthropic(
    text: str, client: Anthropic | None = None, model: str | None = None
) -> dict[str, Any]:
    """Input of the tool call: the only part of the answer that is used."""
    return _call_anthropic(_prompt("answer_tool"), text, project_tool(), model, client)


def _ask_anthropic(
    system: str, user: str, properties: Mapping[str, Any], required: list[str], model: str,
    client: Anthropic | None = None,
) -> dict[str, Any]:  # fmt: skip
    cfg = load_config("ai")
    tool = {
        "name": TOOL_NAME,
        "description": cfg["assistant"]["tool_description"],
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": dict(properties),
            "required": list(required),
            "additionalProperties": False,
        },
    }
    return _call_anthropic(f"{system}\n{cfg['answer_tool']}", user, tool, model, client)


def _call_anthropic(
    system: str, user: str, tool: Mapping[str, Any], model: str | None,
    client: Anthropic | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Input of the tool call: the only part of the answer that is used."""
    client = client or make_client()
    import anthropic

    cfg = load_config("ai")["anthropic"]
    try:
        answer = client.messages.create(
            model=model or cfg["model"],
            max_tokens=cfg["max_tokens"],
            output_config={"effort": cfg["effort"]},
            system=system,
            tools=[tool],
            # this model refuses a forced tool: the prompt asks for the call
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": user}],
        )
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        raise _error("bad_key", 502, "anthropic") from exc
    except anthropic.RateLimitError as exc:
        raise _error("busy", 503, "anthropic") from exc
    except anthropic.APIStatusError as exc:
        log.warning("Claude API: HTTP %s, request %s", exc.status_code, exc.request_id)
        if exc.status_code >= 500:
            raise _error("busy", 503, "anthropic") from exc
        raise _error("refused", 502, "anthropic", code=exc.status_code) from exc
    except anthropic.APIConnectionError as exc:  # timeout included
        raise _error("offline", 503, "anthropic") from exc
    except anthropic.AnthropicError as exc:  # unreadable answer
        raise _error("not_understood", 502, "anthropic") from exc
    # else cut (max_tokens), refused, only a sentence, or a web page sent by a proxy (str)
    stop_reason = getattr(answer, "stop_reason", None)
    if stop_reason == "tool_use":
        for block in answer.content:
            if block.type == "tool_use" and block.name == tool["name"]:
                return dict(block.input)
    log.warning("Claude API: no tool call, stop reason %s", stop_reason)
    raise _error("not_understood", 502, "anthropic")


READERS: dict[str, Callable[..., dict[str, Any]]] = {
    "gemini": _read_gemini,
    "ollama": _read_ollama,
    "anthropic": _read_anthropic,
}
ASKERS: dict[str, Callable[..., dict[str, Any]]] = {
    "gemini": _ask_gemini,
    "ollama": _ask_ollama,
    "anthropic": _ask_anthropic,
}


def ask(
    provider: str, system: str, user: str, properties: Mapping[str, Any],
    required: list[str] | tuple[str, ...] = (), client: Any = None,
) -> Reply:  # fmt: skip
    """One question to a model: a JSON object with these properties. Never the rules (the caller
    has its own rules answer). Raises AiError (French) on any failure: no key, no model,
    not running, timeout, answer that is not the JSON object."""
    if provider == RULES or provider not in ASKERS:
        raise _error("unknown_provider", 503, provider)
    reason = unavailable(provider)
    if reason:
        raise AiError([reason], 503)
    model, notice = model_for(provider)
    t0 = time.perf_counter()
    data = ASKERS[provider](system, user, properties, list(required), model, client)
    return Reply(data, provider, model, notice, time.perf_counter() - t0)


def fallback_notice(provider: str, exc: AiError) -> str:
    """Visible notice when the rules answer instead of `provider`."""
    reason = " ".join(exc.messages)
    if provider_label(provider) not in reason:
        reason = f"{provider_label(provider)} : {reason}"
    return _fallback(reason)


# --------------------------------------------------------------------------- #
# Fields found -> ProjectInput
# --------------------------------------------------------------------------- #


def parse_with(provider: str, text: str, *args: Any) -> ParsedRequest:
    """Read `text` with this provider only. Raises AiError (French)."""
    cfg = load_config("ui_fr")
    demo, texts = cfg["demo_project"], cfg["ai"]
    warnings = []
    model, model_notice = None, None
    if provider == RULES:
        found, ambiguous = text_rules.read(text)
        if ambiguous:
            names = ", ".join(cfg["fields"][n] for n in ambiguous)
            warnings.append(texts["warnings"]["ambiguous"].format(fields=names))
    else:
        model, model_notice = model_for(provider)
        answer = READERS[provider](text, *args, model=model)
        found = {k: v for k, v in answer.items() if v not in (None, "")}
    level = text_rules.seismic_level(text)
    if level:  # words, no number: the same DEMO table for every provider, never a model's guess
        found["seismic_ag_g"] = level[1]
        value = ui.input_text("seismic_ag_g", level[1])
        warnings.append(texts["warnings"]["seismic_words"].format(words=level[0], value=value))
    if not found:
        raise AiError([texts["errors"]["nothing_found"], *warnings], 422)

    # the column geometry is no assumption when the text says the support is not on columns
    no_columns = found.get("support_type", "columns") != "columns"
    column_fields = set(load_config("columns")["project_defaults"])  # ProjectInput, columns only
    assumptions = [
        name for name in demo if name not in found and not (no_columns and name in column_fields)
    ]
    try:
        project = ProjectInput(**{**demo, **found})
    except ValidationError as exc:
        messages = [texts["errors"]["invalid"], *ui.input_errors(exc)]
        levels = [n for n in assumptions if n in {*LEVELS, "tower_height_m"}]
        if levels and any(not e["loc"] for e in exc.errors()):  # levels that do not fit together
            used = ", ".join(f"{cfg['fields'][n]} = {ui.input_text(n, demo[n])}" for n in levels)
            messages.append(texts["errors"]["default_used"].format(values=used))
        raise AiError(messages, 422) from None
    if len(LEVELS & set(assumptions)) == 1:
        warnings.append(texts["warnings"]["one_level"])
    if project.support_type == "columns":
        warnings.append(texts["warnings"]["columns"])
    return ParsedRequest(project, assumptions, warnings, provider, model_notice, model)


def parse_request(text: str, provider: str | None = None) -> ParsedRequest:
    """Read the project described by `text` with the provider of config/ai.yaml, or with the rules
    when it cannot be used. Nothing is run. Raises AiError (French)."""
    text, limit = text.strip(), load_config("ai")["max_text_chars"]
    if not text:
        raise _error("empty", 422)
    if len(text) > limit:
        raise _error("too_long", 422, limit=limit)
    provider = provider or configured()
    if provider == RULES:
        return parse_with(RULES, text)
    reason = unavailable(provider)
    if reason is None:
        try:
            return parse_with(provider, text)
        except AiError as exc:
            notice = fallback_notice(provider, exc)
    else:
        notice = _fallback(reason)
    try:
        return parse_with(RULES, text)._replace(notice=notice)
    except AiError as exc:
        raise AiError([notice, *exc.messages], exc.status) from None
