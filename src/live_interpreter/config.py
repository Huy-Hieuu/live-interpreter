"""Configuration: one TOML file shared by the client and the engine.

Precedence, lowest first: built-in defaults, the configuration file, command-line overrides.
Secrets never live in the file; it names the environment variables that hold them.
"""

from __future__ import annotations

import copy
import os
import re
import sys
import tomllib
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

APP_NAME = "live-interpreter"
CONFIG_ENV = "LI_CONFIG"
SECRET_KEYS = {"api_key", "token", "key", "secret", "password"}
_SECRET_ENV_NAMES = {"LI_ENGINE_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"}


def redact(text: str) -> str:
    """Remove configured secret values and credentials from diagnostic text."""
    names = _SECRET_ENV_NAMES | {
        name for name in os.environ if re.search(r"(?:KEY|TOKEN|SECRET|PASSWORD)$", name, re.I)
    }
    values = {os.environ[name] for name in names if os.environ.get(name)}
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "[redacted]").replace(quote(value, safe=""), "[redacted]")
    text = re.sub(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)[^\r\n\"'}]+", r"\1[redacted]", text)
    text = re.sub(
        r"(?i)([?&](?:api[_-]?key|token|key|secret|password)=)[^&\s\"']+", r"\1[redacted]", text
    )
    text = re.sub(r"(://)[^/@\s]+@", r"\1[redacted]@", text)
    return re.sub(r"\bsk-[A-Za-z0-9_-]{16,}", "[redacted]", text)


def redact_data(value: Any) -> Any:
    """Redact strings before serialization so JSON escaping cannot conceal a key."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {
            redact(k) if isinstance(k, str) else k: (
                "[redacted]"
                if isinstance(k, str) and k.lower() in SECRET_KEYS | {"authorization"}
                else redact_data(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact_data(item) for item in value]
    return value


def _load_dotenv(path: Path, *, warn_permissions: bool = False) -> None:
    if not path.exists():
        return
    if warn_permissions and path.stat().st_mode & 0o044:
        warnings.warn(
            f"{path}: .env is readable by group or others; run chmod 600 on this file",
            UserWarning,
            stacklevel=2,
        )
    try:
        contents = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ConfigError(
            f"{path}: unable to read .env as UTF-8; check file access and encoding"
        ) from None
    for number, line in enumerate(contents.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ConfigError(f"{path}:{number}: expected NAME=value in .env")
        if value.startswith(("'", '"')):
            end = value.find(value[0], 1)
            if end < 0 or (
                value[end + 1 :].strip() and not value[end + 1 :].lstrip().startswith("#")
            ):
                raise ConfigError(f"{path}:{number}: invalid quoted .env value")
            value = value[1:end]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        _SECRET_ENV_NAMES.add(name)
        os.environ.setdefault(name, value)


def _check_secrets(table: dict[str, Any], where: str) -> None:
    for key, value in table.items():
        if key.lower() in SECRET_KEYS:
            raise ConfigError(
                f"{where}: literal secrets are forbidden; use api_key_env / token_env "
                "to name an environment variable and put its value in the .env file"
            )
        if key in {"api_key_env", "token_env"} and isinstance(value, str):
            _SECRET_ENV_NAMES.add(value)
        if isinstance(value, dict):
            _check_secrets(value, f"{where}.{key}")


class ConfigError(ValueError):
    """The configuration is invalid; the message names the file and the key."""

    def __init__(self, message: str) -> None:
        super().__init__(redact(message))


def default_config_path() -> Path:
    if env := os.environ.get(CONFIG_ENV):
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / APP_NAME / "config.toml"


def default_data_dir() -> Path:
    """The per-user application data directory."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / APP_NAME


FAST_MODEL = "anthropic/claude-haiku-5-5"
# 0.2 s slower. With suggestions at every turn the fast one missed 7 of 39 moments of the invented
# meetings and once stated a wrong delivery date; this one missed none.
CAREFUL_MODEL = "anthropic/claude-sonnet-5-5"


def defaults() -> dict[str, Any]:
    return {
        "client": {"endpoints": ["local"], "data_dir": str(default_data_dir())},
        "endpoints": {"local": {"managed": True, "profile": "mac"}},
        "capture": {"source": "system", "mic": False},
        "captions": {"lines": 3, "show_original": False, "show_mic": False},
        "engine": {"host": "127.0.0.1", "port": 8765, "token_env": "LI_ENGINE_TOKEN"},
        "debug": {"log_text": False},
        "hotkeys": {
            "help": "ctrl+option+h",
            "asked": "ctrl+option+w",
            "say": "ctrl+option+e",
            "dismiss": "ctrl+option+x",
        },
        "copilot": {"enabled": False, "model": "local", "notes": "", "requests_per_hour": 400},
        # The app for live calls: which model suggests, and which one translates
        "live": {"suggest": "claude", "translate": "claude-relay"},
        "models": {
            "claude": {
                "kind": "command",
                "command": ["omp", "--mode", "rpc", "--thinking", "off", "--model", CAREFUL_MODEL]
                + ["--system-prompt", "{system_file}", "--no-tools", "--no-session"]
                + ["--no-skills", "--no-rules", "--no-context-files", "--no-extensions"],
                "recipient": "Anthropic",
                "hosts": ["api.anthropic.com"],
            },
            "claude-relay": {
                "kind": "relay",
                "command": ["omp", "auth-gateway", "stdio"],
                "model": FAST_MODEL,
                "recipient": "Anthropic",
                "hosts": ["api.anthropic.com"],
            },
            "local": {
                "kind": "openai",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "gemma4:e2b",
                "reasoning_effort": "none",
            },
        },
        "profiles": {
            "fake": {"asr": {"adapter": "fake"}, "mt": {"adapter": "fake"}},
            "mac": {
                "asr": {
                    "adapter": "parakeet-mlx",
                    "model": "mlx-community/parakeet-tdt-0.6b-v2",
                    "step_ms": 1000,
                },
                "mt": {
                    "adapter": "openai",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "gemma4:e2b",
                    "reasoning_effort": "none",
                    "timeout_ms": 3000,
                },
            },
            "gpu": {
                "asr": {
                    "adapter": "faster-whisper",
                    "model": "large-v3",
                    "device": "cuda",
                    "compute_type": "float16",
                    "step_ms": 500,
                },
                "mt": {
                    "adapter": "openai",
                    "base_url": "http://127.0.0.1:8000/v1",
                    "model": "google/gemma-4-26B-A4B-it",
                    "timeout_ms": 1500,
                },
            },
        },
    }


@dataclass(frozen=True)
class AdapterSpec:
    """A model adapter chosen by name, with its adapter-specific options."""

    adapter: str
    options: Mapping[str, Any]

    def describe(self) -> str:
        model = self.options.get("model")
        return redact(f"{self.adapter}:{model}" if model else self.adapter)


@dataclass(frozen=True)
class Profile:
    name: str
    asr: AdapterSpec
    mt: AdapterSpec | None


def secret(env_name: str | None) -> str | None:
    """The value of the environment variable that holds a secret; None when unset or empty."""
    if env_name:
        _SECRET_ENV_NAMES.add(env_name)
        return os.environ.get(env_name) or None
    return None


@dataclass(frozen=True)
class Endpoint:
    name: str
    url: str | None
    managed: bool
    profile: str | None
    token_env: str | None


@dataclass(frozen=True)
class EngineConfig:
    host: str
    port: int
    token_env: str | None


@dataclass(frozen=True)
class LiveConfig:
    """Names of [models.<name>] tables for the app."""

    suggest: str
    translate: str


@dataclass(frozen=True)
class CopilotConfig:
    enabled: bool
    model: str  # names a table of `models`
    notes: str  # names a folder in `contexts` of the data directory, or empty
    requests_per_hour: int


@dataclass(frozen=True)
class Config:
    endpoints: list[Endpoint]  # in order of preference
    profiles: dict[str, Profile]
    source: str
    mic: bool
    caption_lines: int
    show_original: bool
    show_mic: bool
    engine: EngineConfig
    data_dir: Path
    log_text: bool  # debug only: session text in the engine log
    copilot: CopilotConfig
    hotkeys: dict[str, str]  # of the copilot: action and keys such as ctrl+option+h
    live: LiveConfig
    models: dict[str, dict[str, Any]]  # checked when used, so a mistake never stops captions
    raw: dict[str, Any]  # the merged, validated tables, for `li config show`


# Allowed keys per section, with their types; `None` marks a table of named tables.
SCHEMA: dict[str, dict[str, type] | None] = {
    "client": {"endpoints": list, "data_dir": str},
    "endpoints": None,
    "capture": {"source": str, "mic": bool},
    "captions": {"lines": int, "show_original": bool, "show_mic": bool},
    "engine": {"host": str, "port": int, "token_env": str},
    "debug": {"log_text": bool},
    "copilot": {"enabled": bool, "model": str, "notes": str, "requests_per_hour": int},
    "hotkeys": {"help": str, "asked": str, "say": str, "dismiss": str},
    "live": {"suggest": str, "translate": str},
    "models": None,
    "profiles": None,
}
ENDPOINT_KEYS: dict[str, type] = {
    "url": str,
    "managed": bool,
    "profile": str,
    "token_env": str,
}
TYPE_NAMES = {
    str: "a string",
    bool: "a boolean",
    int: "an integer",
    list: "a list",
    dict: "a table",
}


def load_config(path: Path | None = None, overrides: Mapping[str, Any] | None = None) -> Config:
    """Load the configuration from `path` (default location when None) and apply overrides.

    `overrides` maps dotted keys such as `capture.mic` to values from the command line.
    """
    explicit = path is not None
    path = path or default_config_path()
    dotenv = path.parent / ".env"
    _load_dotenv(dotenv, warn_permissions=True)
    if dotenv.resolve() != (Path.cwd() / ".env").resolve():
        _load_dotenv(Path.cwd() / ".env")
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: invalid TOML: {exc}") from exc
    elif explicit:
        raise ConfigError(f"{path}: configuration file not found")
    _check_secrets(data, str(path))
    raw = merge(defaults(), data, str(path))
    for key, value in (overrides or {}).items():
        section, _, name = key.partition(".")
        if SCHEMA.get(section) is None or not name:
            raise ConfigError(f"command line: unknown setting {key!r}")
        raw[section][name] = value
    return build(raw, str(path))


def merge(base: dict[str, Any], data: dict[str, Any], where: str) -> dict[str, Any]:
    """Merge the file over the defaults; a named endpoint or profile replaces the default one."""
    merged = copy.deepcopy(base)
    for section, table in data.items():
        if section not in SCHEMA:
            raise ConfigError(f"{where}: unknown section [{section}]")
        if not isinstance(table, dict):
            raise ConfigError(f"{where}: [{section}] must be a table")
        merged[section].update(table)
    return merged


def _check(where: str, value: Any, expected: type) -> Any:
    # bool is an int in Python, but not in TOML.
    if not isinstance(value, expected) or (expected is not bool and isinstance(value, bool)):
        raise ConfigError(f"{where} must be {TYPE_NAMES[expected]}, got {value!r}")
    return value


def _check_keys(where: str, table: dict[str, Any], keys: Mapping[str, Any]) -> None:
    for key in table:
        if key not in keys:
            raise ConfigError(f"{where}: unknown key {key!r}; allowed: {', '.join(keys)}")


def _adapter(where: str, value: Any) -> AdapterSpec:
    table = _check(where, value, dict)
    adapter = table.get("adapter")
    if not isinstance(adapter, str) or not adapter:
        raise ConfigError(f"{where}.adapter must be a non-empty string")
    return AdapterSpec(adapter, {k: v for k, v in table.items() if k != "adapter"})


def build(raw: dict[str, Any], path: str) -> Config:
    for section, keys in SCHEMA.items():
        table = raw[section]
        if keys is None:
            for name, entry in table.items():
                _check(f"{path}: [{section}.{name}]", entry, dict)
            continue
        _check_keys(f"{path}: [{section}]", table, keys)
        for key, expected in keys.items():
            _check(f"{path}: {section}.{key}", table[key], expected)

    profiles: dict[str, Profile] = {}
    for name, table in raw["profiles"].items():
        where = f"{path}: profiles.{name}"
        _check_keys(where, table, {"asr": dict, "mt": dict})
        if "asr" not in table:
            raise ConfigError(f"{where}.asr is missing")
        mt = _adapter(f"{where}.mt", table["mt"]) if "mt" in table else None
        profiles[name] = Profile(name, _adapter(f"{where}.asr", table["asr"]), mt)

    endpoints_by_name: dict[str, Endpoint] = {}
    for name, table in raw["endpoints"].items():
        where = f"{path}: endpoints.{name}"
        _check_keys(where, table, ENDPOINT_KEYS)
        for key, expected in ENDPOINT_KEYS.items():
            if key in table:
                _check(f"{where}.{key}", table[key], expected)
        url, managed, profile = table.get("url"), table.get("managed", False), table.get("profile")
        if managed == bool(url):
            raise ConfigError(f"{where}: give either url or managed = true")
        if url and not url.startswith(("ws://", "wss://")):
            raise ConfigError(f"{where}.url must start with ws:// or wss://, got {url!r}")
        if managed and profile not in profiles:
            known = ", ".join(profiles)
            raise ConfigError(f"{where}.profile must name a profile ({known}), got {profile!r}")
        endpoints_by_name[name] = Endpoint(name, url, managed, profile, table.get("token_env"))

    order = raw["client"]["endpoints"]
    if not order:
        raise ConfigError(f"{path}: client.endpoints must list at least one endpoint")
    for name in order:
        if not isinstance(name, str) or name not in endpoints_by_name:
            known = ", ".join(endpoints_by_name)
            raise ConfigError(f"{path}: client.endpoints names unknown endpoint {name!r} ({known})")

    source = raw["capture"]["source"]
    if source != "system" and not (source.startswith("app:") and source[4:]):
        expected = "'system' or 'app:<name>'"
        raise ConfigError(f"{path}: capture.source must be {expected}, got {source!r}")
    lines = raw["captions"]["lines"]
    if not 1 <= lines <= 10:
        raise ConfigError(f"{path}: captions.lines must be between 1 and 10, got {lines}")
    port = raw["engine"]["port"]
    if not 0 <= port <= 65535:
        raise ConfigError(f"{path}: engine.port must be between 0 and 65535, got {port}")

    if raw["copilot"]["requests_per_hour"] < 0:
        raise ConfigError(f"{path}: copilot.requests_per_hour must not be negative")

    engine = raw["engine"]
    return Config(
        endpoints=[endpoints_by_name[name] for name in order],
        profiles=profiles,
        source=source,
        mic=raw["capture"]["mic"],
        caption_lines=lines,
        show_original=raw["captions"]["show_original"],
        show_mic=raw["captions"]["show_mic"],
        engine=EngineConfig(engine["host"], port, engine.get("token_env") or None),
        data_dir=Path(raw["client"]["data_dir"]).expanduser(),
        log_text=raw["debug"]["log_text"],
        copilot=CopilotConfig(**raw["copilot"]),
        hotkeys=raw["hotkeys"],
        live=LiveConfig(**raw["live"]),
        models=raw["models"],
        raw=raw,
    )


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(v)}" for k, v in value.items()) + " }"
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _toml_table(header: str, table: dict[str, Any]) -> list[str]:
    lines = [f"[{header}]"]
    for key, value in table.items():
        line = f"{key} = {_toml_value(value)}"
        if key in {"token_env", "api_key_env"}:
            # Secrets are masked: only say whether the variable is set.
            line += "  # set, value hidden" if secret(value) else "  # not set"
        lines.append(line)
    return [*lines, ""]


def render_toml(config: Config) -> str:
    """The effective configuration as TOML, with secrets masked."""
    lines: list[str] = []
    raw = redact_data(config.raw)
    for section, keys in SCHEMA.items():
        table = raw[section]
        if keys is None:
            for name, entry in table.items():
                lines += _toml_table(f"{section}.{name}", entry)
        else:
            lines += _toml_table(section, table)
    return redact("\n".join(lines))
