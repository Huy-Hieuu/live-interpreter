"""Builds the text model that a `[models.<name>]` table of the configuration describes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from live_interpreter.config import Config, secret

from .base import SetupError, TextModel
from .command import CommandModel
from .http import ANTHROPIC_URL, AnthropicModel, OpenAIModel
from .relay import RelayModel

# Keys per kind: True when the key is required.
KEYS: dict[str, dict[str, bool]] = {
    "openai": {"base_url": True, "model": True, "api_key_env": False, "reasoning_effort": False},
    "anthropic": {"model": True, "api_key_env": True, "base_url": False},
    "command": {"command": True, "recipient": True, "hosts": False},
    "relay": {"command": True, "model": True, "recipient": True, "hosts": False},
}
LISTS = {"command", "hosts"}
LOCAL = "local"  # as the recipient of a command that sends the text nowhere


def _options(config: Config, name: str) -> tuple[str, Mapping[str, Any]]:
    where = f"models.{name}"
    if name not in config.models:
        raise SetupError(f"copilot.model names {name!r}, but there is no [{where}] table")
    table = config.models[name]
    kind = table.get("kind")
    if not isinstance(kind, str) or kind not in KEYS:
        raise SetupError(f"{where}.kind must be one of {', '.join(KEYS)}")
    keys = KEYS[kind]
    for key, value in table.items():
        if key != "kind" and key not in keys:
            raise SetupError(f"{where}: unknown key {key!r}; allowed: {', '.join(keys)}")
        if key in LISTS:
            if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
                raise SetupError(f"{where}.{key} must be a list of strings")
        elif not isinstance(value, str):
            raise SetupError(f"{where}.{key} must be a string")
    for key, required in keys.items():
        if required and not table.get(key):
            hint = (
                f': say who receives the text, or "{LOCAL}" if it stays on this Mac'
                if key == "recipient"
                else ""
            )
            raise SetupError(f"{where}.{key} is missing{hint}")
    return kind, {key: value for key, value in table.items() if key != "kind"}


def create_model(config: Config, name: str | None = None) -> TextModel:
    """The named model, or the one of `copilot.model`. Raises SetupError."""
    name = name or config.copilot.model
    kind, options = _options(config, name)
    if kind == "relay":
        recipient = options["recipient"]
        return RelayModel(
            options["command"],
            options["model"],
            None if recipient.lower() == LOCAL else recipient,
        )
    if kind == "command":
        recipient = options["recipient"]
        try:
            return CommandModel(
                options["command"], None if recipient.lower() == LOCAL else recipient
            )
        except ValueError as exc:
            raise SetupError(f"models.{name}.command: {exc}") from None
    variable = options.get("api_key_env")
    key = secret(variable)
    if variable and not key:
        raise SetupError(
            f"the environment variable {variable} is not set; put the key there or in .env"
        )
    try:
        if kind == "anthropic":
            return AnthropicModel(options["model"], key, options.get("base_url", ANTHROPIC_URL))
        return OpenAIModel(
            options["base_url"], options["model"], key, options.get("reasoning_effort")
        )
    except SetupError as exc:
        raise SetupError(f"models.{name}: {exc}") from None


def model_hosts(config: Config, name: str | None = None) -> set[str]:
    """The hosts the model may contact, for the privacy check."""
    kind, options = _options(config, name or config.copilot.model)
    if kind in ("command", "relay"):
        return set(options.get("hosts", []))
    host = urlsplit(options.get("base_url", ANTHROPIC_URL)).hostname
    return {host} if host else set()
