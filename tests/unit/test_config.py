import re
from pathlib import Path

import pytest

from live_interpreter.cli import main
from live_interpreter.client.copilot.models.factory import model_hosts
from live_interpreter.config import ConfigError, default_data_dir, load_config

DOCS = Path(__file__).resolve().parents[2] / "docs" / "configuration.md"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text)
    return path


def test_defaults_without_a_file(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, ""))
    assert [e.name for e in config.endpoints] == ["local"]
    assert config.endpoints[0].managed and config.endpoints[0].profile == "mac"
    assert config.profiles["mac"].asr.adapter == "parakeet-mlx"
    assert (config.source, config.mic, config.caption_lines, config.show_original) == (
        "system",
        False,
        3,
        False,
    )
    assert (config.engine.host, config.engine.port) == ("127.0.0.1", 8765)
    assert config.data_dir == default_data_dir()
    assert config.profiles["fake"].asr.adapter == "fake"


def test_missing_default_file_uses_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_CONFIG", str(tmp_path / "nothing.toml"))
    assert load_config().source == "system"


def test_explicit_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="configuration file not found"):
        load_config(tmp_path / "nothing.toml")


def test_override_order_defaults_then_file_then_command_line(tmp_path: Path) -> None:
    path = write(tmp_path, '[capture]\nmic = true\nsource = "app:Browser"\n')
    from_file = load_config(path)
    assert (from_file.mic, from_file.source, from_file.caption_lines) == (True, "app:Browser", 3)
    overridden = load_config(path, {"capture.mic": False})
    assert (overridden.mic, overridden.source) == (False, "app:Browser")


def test_named_tables_replace_and_extend_defaults(tmp_path: Path) -> None:
    config = load_config(
        write(
            tmp_path,
            '[client]\nendpoints = ["gpu", "local"]\n'
            '[endpoints.gpu]\nurl = "ws://127.0.0.1:9443"\ntoken_env = "MY_TOKEN"\n'
            '[profiles.small]\nasr = { adapter = "fake", load_ms = 500 }\n'
            '[endpoints.local]\nmanaged = true\nprofile = "small"\n',
        )
    )
    gpu, local = config.endpoints
    assert (gpu.url, gpu.token_env, local.profile) == ("ws://127.0.0.1:9443", "MY_TOKEN", "small")
    assert config.profiles["small"].asr.options == {"load_ms": 500}
    assert config.profiles["small"].mt is None
    assert "fake" in config.profiles


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[capture\n", "invalid TOML"),
        ("[audio]\nx = 1\n", r"unknown section \[audio\]"),
        ("[capture]\nmicrophone = true\n", "unknown key 'microphone'"),
        ('[capture]\nmic = "yes"\n', "capture.mic must be a boolean, got 'yes'"),
        ("[captions]\nlines = true\n", "captions.lines must be an integer"),
        ("[captions]\nlines = 0\n", "between 1 and 10"),
        ('[capture]\nsource = "app:"\n', "capture.source must be 'system' or 'app:<name>'"),
        ('[client]\nendpoints = ["gpu"]\n', "unknown endpoint 'gpu'"),
        ("[client]\nendpoints = []\n", "at least one endpoint"),
        ('[endpoints.gpu]\nurl = "http://x"\n', "must start with ws://"),
        ("[endpoints.gpu]\nmanaged = false\n", "give either url or managed = true"),
        ('[endpoints.local]\nmanaged = true\nprofile = "unknown"\n', "must name a profile"),
        ("[profiles.p]\nmt = { adapter = 'fake' }\n", "profiles.p.asr is missing"),
        ("[profiles.p]\nasr = { model = 'x' }\n", "profiles.p.asr.adapter must be"),
        ("[engine]\nport = 70000\n", "between 0 and 65535"),
    ],
)
def test_invalid_files_give_clear_errors(tmp_path: Path, text: str, error: str) -> None:
    path = write(tmp_path, text)
    with pytest.raises(ConfigError, match=error) as exc_info:
        load_config(path)
    assert str(path) in str(exc_info.value)


def test_unknown_command_line_setting() -> None:
    with pytest.raises(ConfigError, match="unknown setting 'profiles.x'"):
        load_config(None, {"profiles.x": 1})


def test_docs_example_loads(tmp_path: Path) -> None:
    example, *cloud_examples = re.findall(r"```toml\n(.*?)```", DOCS.read_text(), re.S)
    for cloud in cloud_examples:
        config = load_config(write(tmp_path, cloud))
        if "[models." in cloud:
            name = next(name for name in config.models if name != "local")
            assert model_hosts(config, name) == {"api.anthropic.com"}
            continue
        profiles = config.profiles
        profile = next(p for name, p in profiles.items() if name.startswith("cloud-"))
        assert profile.mt and profile.mt.options["api_key_env"] in {
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
        }
        assert "api_key" not in profile.mt.options
    config = load_config(write(tmp_path, example))
    assert [e.name for e in config.endpoints] == ["gpu", "local"]
    assert config.profiles["mac"].asr.options["step_ms"] == 1000
    assert config.data_dir == Path.home() / "Documents" / "live-interpreter"


def test_config_show_masks_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SECRET_TOKEN", "s3cr3t-value")
    path = write(tmp_path, '[endpoints.gpu]\nurl = "ws://h:1"\ntoken_env = "SECRET_TOKEN"\n')
    assert main(["--config", str(path), "config", "show"]) == 0
    out = capsys.readouterr().out
    assert "s3cr3t-value" not in out
    assert 'token_env = "SECRET_TOKEN"  # set, value hidden' in out
    assert '[endpoints.gpu]\nurl = "ws://h:1"' in out
    # The output is itself a valid configuration with the same result.
    assert load_config(write(tmp_path, out)).raw == load_config(path).raw


def test_config_show_reports_invalid_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(tmp_path, "[capture]\nmic = 1\n")
    assert main(["--config", str(path), "config", "show"]) == 2
    assert "capture.mic must be a boolean" in capsys.readouterr().err
