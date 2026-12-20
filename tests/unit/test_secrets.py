import asyncio
import json
import os
import subprocess
import traceback
import urllib.error
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from live_interpreter.cli import main
from live_interpreter.client.session import TranscriptRecorder
from live_interpreter.client.transcript.journal import SessionWriter
from live_interpreter.client.transcript.model import SessionInfo
from live_interpreter.config import ConfigError, load_config, redact, redact_data, secret
from live_interpreter.engine.adapters import mt_openai
from live_interpreter.engine.log import log
from live_interpreter.engine.ports import TranslatorUnavailable
from live_interpreter.eval.translation_cases import CaseResult
from live_interpreter.protocol import EngineInfo, Final, Translation


@pytest.fixture
def dotenv_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    config_dir, cwd = tmp_path / "xdg" / "live-interpreter", tmp_path / "cwd"
    config_dir.mkdir(parents=True)
    cwd.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_dir.parent))
    monkeypatch.delenv("LI_CONFIG", raising=False)
    monkeypatch.chdir(cwd)
    for name in ("DOTENV_ONLY", "DOTENV_CWD", "DOTENV_BOTH", "DOTENV_REAL", "DOTENV_EMPTY"):
        monkeypatch.delenv(name, raising=False)
    return config_dir, cwd


def test_dotenv_precedence_and_literal_parser(
    dotenv_dirs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir, cwd = dotenv_dirs
    path = config_dir / ".env"
    path.write_text(
        "# comment\n\nexport DOTENV_ONLY = '$(echo untouched) # literal' # comment\n"
        'DOTENV_BOTH="from config"\nDOTENV_REAL=from-file\nDOTENV_EMPTY=from-file\n'
    )
    path.chmod(0o600)
    (cwd / ".env").write_text("DOTENV_CWD=from-cwd # comment\nDOTENV_BOTH=from-cwd\n")
    monkeypatch.setenv("DOTENV_REAL", "from-process")
    monkeypatch.setenv("DOTENV_EMPTY", "")
    load_config()
    assert secret("DOTENV_ONLY") == "$(echo untouched) # literal"
    assert secret("DOTENV_BOTH") == "from config"
    assert secret("DOTENV_CWD") == "from-cwd"
    assert secret("DOTENV_REAL") == "from-process"
    assert os.environ["DOTENV_EMPTY"] == ""


def test_dotenv_uses_selected_config_directory(
    dotenv_dirs: tuple[Path, Path], tmp_path: Path
) -> None:
    selected = tmp_path / "selected"
    selected.mkdir()
    path = selected / "custom.toml"
    path.write_text("")
    env = selected / ".env"
    env.write_text("DOTENV_ONLY=selected-file\n")
    env.chmod(0o600)
    load_config(path)
    assert secret("DOTENV_ONLY") == "selected-file"


def test_dotenv_warns_about_permissions(dotenv_dirs: tuple[Path, Path]) -> None:
    config_dir, _ = dotenv_dirs
    path = config_dir / ".env"
    path.touch(mode=0o600)
    path.chmod(0o644)
    with pytest.warns(UserWarning, match="chmod 600"):
        load_config()


@pytest.mark.parametrize(
    "line", ["no equals", "BAD-NAME=value", 'NAME="unclosed', "NAME='x' extra"]
)
def test_invalid_dotenv_does_not_echo_value(dotenv_dirs: tuple[Path, Path], line: str) -> None:
    _, cwd = dotenv_dirs
    (cwd / ".env").write_text(line)
    with pytest.raises(ConfigError) as exc:
        load_config()
    assert line not in str(exc.value)
    assert ".env:1:" in str(exc.value)


@pytest.mark.parametrize(
    "table", ["engine", "profiles.cloud", "profiles.cloud.mt", "endpoints.remote"]
)
@pytest.mark.parametrize("name", ["api_key", "token", "key", "secret", "password", "API_KEY"])
def test_literal_secrets_are_rejected_without_echo(tmp_path: Path, table: str, name: str) -> None:
    path = tmp_path / "config.toml"
    value = "example-sensitive-config-value"
    path.write_text(f'[{table}]\n{name} = "{value}"\n')
    with pytest.raises(ConfigError) as exc:
        load_config(path)
    message = str(exc.value)
    assert value not in message
    assert "literal secrets are forbidden" in message
    assert "api_key_env / token_env" in message and ".env" in message


def test_doctor_and_config_show_never_echo_set_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    value = "example-doctor-private-value"
    # An arbitrary configured env name must be recognized, too.
    monkeypatch.setenv("CLOUD_CREDENTIAL", value)
    path = tmp_path / "config.toml"
    path.write_text(
        '[endpoints.local]\nmanaged = true\nprofile = "cloud"\n'
        '[profiles.cloud]\nasr = { adapter = "fake" }\n'
        f'mt = {{ adapter = "openai", base_url = "https://host/v1?key={value}", '
        'model = "m", api_key_env = "CLOUD_CREDENTIAL" }\n'
    )
    with patch.object(mt_openai, "served_models", return_value=None):
        assert main(["--config", str(path), "doctor"]) == 1
    assert main(["--config", str(path), "config", "show"]) == 0
    captured = capsys.readouterr()
    assert value not in captured.out + captured.err
    assert "[redacted]" in captured.out
    assert 'api_key_env = "CLOUD_CREDENTIAL"' in captured.out


@pytest.mark.parametrize("kind", ["http", "url", "connection"])
def test_failed_request_never_echoes_key_or_authorization(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    value = "example-request-private-value"
    monkeypatch.setenv("OPENAI_API_KEY", value)
    reason = f"Authorization: Bearer {value}"
    error = {
        "http": urllib.error.HTTPError("https://host/", 401, reason, Message(), None),
        "url": urllib.error.URLError(reason),
        "connection": ConnectionError(reason),
    }[kind]
    translator = mt_openai.load_translator(
        {"base_url": "https://host/v1", "model": "m", "api_key_env": "OPENAI_API_KEY"}
    )
    with (
        patch.object(mt_openai._opener, "open", side_effect=error),
        pytest.raises((urllib.error.HTTPError, TranslatorUnavailable)) as exc,
    ):
        asyncio.run(translator.translate("Hello", []))
    formatted = "".join(traceback.format_exception(exc.value))
    assert value not in formatted and "Bearer" not in formatted
    assert "401" in formatted if kind == "http" else "connection failed" in formatted


def test_redaction_covers_headers_urls_and_escaped_serialization(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    value = 'example-quote-"-private-value'
    monkeypatch.setenv("OPENAI_API_KEY", value)
    text = f"failed: {value}; Authorization: Bearer unregistered-value"
    data = {
        "engine": {"mt": text},
        "headers": {"Authorization": "Bearer unknown-header"},
        "url": "https://user:pass@host/v1?api_key=unknown-value",
    }
    safe = json.dumps(redact_data(data))
    assert value not in json.loads(safe)["engine"]["mt"]
    assert "unknown-value" not in safe and "user:pass" not in safe
    assert "unknown-header" not in safe
    assert "unregistered-value" not in safe
    assert redact("Authorization: Bearer standalone-value") == "Authorization: [redacted]"
    log("request_failed", **data)
    logged = capsys.readouterr().err
    assert json.loads(logged)["engine"]["mt"] == json.loads(safe)["engine"]["mt"]


def test_transcript_metadata_and_errors_mask_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = "example-session-private-value"
    monkeypatch.setenv("LI_ENGINE_TOKEN", value)
    now = datetime.now(UTC)
    writer = SessionWriter(tmp_path, SessionInfo("test", "Test", now))
    recorder = TranscriptRecorder(writer)
    recorder.on_engine(
        0, "local", EngineInfo(version="1", profile="fake", asr="fake", mt=value, mt_available=True)
    )
    recorder.on_event(
        "system", Final(seg=1, start_ms=0, end_ms=100, text="Hello", committed_ms=100)
    )
    recorder.on_event("system", Translation(seg=1, error=f"Authorization: Bearer {value}"))
    directory = writer.finish(now)
    assert directory
    for path in directory.iterdir():
        assert value not in path.read_text()


def test_env_example_is_trackable_and_secret_files_are_ignored() -> None:
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "check-ignore",
            "--no-index",
            ".env",
            ".env.local",
            ".env.example",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.splitlines() == [".env", ".env.local"]
    assert (root / ".env.example").read_text().splitlines() == [
        "LI_ENGINE_TOKEN=",
        "OPENAI_API_KEY=",
        "ANTHROPIC_API_KEY=",
    ]


def test_eval_report_never_saves_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    value = 'example-eval-"-private-value'
    monkeypatch.setenv("OPENAI_API_KEY", value)
    path, out = tmp_path / "config.toml", tmp_path / "report.json"
    path.write_text("")
    results = [CaseResult("example", ("Hello",), [value], [f"Authorization: Bearer {value}"])]
    with patch(
        "live_interpreter.eval.translation_cases.run_cases", AsyncMock(return_value=results)
    ):
        assert (
            main(["--config", str(path), "eval", "cases", "--profile", "fake", "--out", str(out)])
            == 1
        )
    report = json.loads(out.read_text())
    assert value not in report["cases"][0]["outputs"][0]
    assert "[redacted]" in report["cases"][0]["outputs"][0]
    captured = capsys.readouterr()
    assert value not in captured.out + captured.err


def test_invalid_dotenv_encoding_does_not_echo_bytes(dotenv_dirs: tuple[Path, Path]) -> None:
    _, cwd = dotenv_dirs
    (cwd / ".env").write_bytes(b"invalid-private-byte-" + bytes([255]))
    with pytest.raises(ConfigError, match="unable to read .env as UTF-8") as exc:
        load_config()
    assert "private-byte" not in "".join(traceback.format_exception(exc.value))
