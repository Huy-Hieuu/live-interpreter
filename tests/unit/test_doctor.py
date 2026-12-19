from pathlib import Path

import pytest
from support import LLMStub, free_port

from live_interpreter.cli import main
from live_interpreter.engine.adapters.mt_openai import START_HINT


def config(tmp_path: Path, url: str, model: str = "stub", asr: str = "fake") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        f'[client]\ndata_dir = "{tmp_path / "data"}"\n'
        '[endpoints.local]\nmanaged = true\nprofile = "llm"\n'
        f"[profiles.llm]\nasr = {{ adapter = '{asr}', model = 'm' }}\n"
        f"mt = {{ adapter = 'openai', base_url = '{url}', model = '{model}' }}\n"
    )
    return path


def doctor(path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(["--config", str(path), "doctor"])
    return code, capsys.readouterr().out


def test_ready_profile_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with LLMStub() as stub:
        code, out = doctor(config(tmp_path, stub.url), capsys)
    assert code == 0, out
    assert "FAIL" not in out
    assert "ok    translation model openai:stub" in out


def test_llm_server_down(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = doctor(config(tmp_path, f"http://127.0.0.1:{free_port()}/v1"), capsys)
    assert code == 1
    assert "FAIL  translation model openai:stub: the LLM server at" in out
    assert f"fix: {START_HINT}" in out


def test_translation_model_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with LLMStub() as stub:
        code, out = doctor(config(tmp_path, stub.url, model="other"), capsys)
    assert code == 1
    assert "FAIL  translation model openai:other: other is not on the LLM server" in out
    assert "fix: run li setup --profile llm" in out


def test_voice_activity_model_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    with LLMStub() as stub:
        code, out = doctor(config(tmp_path, stub.url, asr="mlx-whisper"), capsys)
    assert code == 1
    assert "FAIL  voice activity model Silero: not downloaded" in out
    assert "fix: run li setup --profile llm" in out


def test_remote_endpoint_down(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    url = f"ws://127.0.0.1:{free_port()}"
    path = tmp_path / "config.toml"
    path.write_text(
        f'[client]\ndata_dir = "{tmp_path / "data"}"\nendpoints = ["remote"]\n'
        f'[endpoints.remote]\nurl = "{url}"\n'
    )
    code, out = doctor(path, capsys)
    assert code == 1
    assert f"FAIL  endpoint remote at {url}: does not answer" in out
    assert "fix: start the engine there and check the URL" in out


def test_setup_pulls_a_missing_translation_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with LLMStub() as stub:
        path = config(tmp_path, stub.url, model="gemma")
        assert main(["--config", str(path), "setup", "--profile", "llm"]) == 0
        captured = capsys.readouterr()
        assert stub.models == ["stub", "gemma"]
        assert "llm translation ready: openai:gemma" in captured.out
        assert captured.err.count("gemma: pulling 1234") == 1
        assert doctor(path, capsys)[0] == 0


def test_setup_fails_when_the_llm_server_is_down(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = config(tmp_path, f"http://127.0.0.1:{free_port()}/v1")
    assert main(["--config", str(path), "setup", "--profile", "llm"]) == 1
    assert "does not answer; start the LLM server" in capsys.readouterr().err
