import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_repo_hygiene.py"


def git_repo(root: Path, files: dict[str, bytes]) -> Path:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    # -f: the repository's own .gitignore is not in play here, but a global one might be.
    subprocess.run(["git", "-C", str(root), "add", "-f", "."], check=True)
    return root


def run_check(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), str(root)], capture_output=True, text=True)


def test_clean_repository_passes(tmp_path: Path) -> None:
    result = run_check(git_repo(tmp_path, {"README.md": b"hello\n", "src/a.py": b"x = 1\n"}))
    assert result.returncode == 0, result.stderr


def test_audio_file_fails_and_is_named(tmp_path: Path) -> None:
    result = run_check(git_repo(tmp_path, {"README.md": b"hi\n", "samples/talk.wav": b"RIFF"}))
    assert result.returncode == 1
    assert "samples/talk.wav: audio file" in result.stderr


def test_session_data_and_large_files_fail(tmp_path: Path) -> None:
    root = git_repo(
        tmp_path,
        {
            "sessions/20261219-140502-k3fq/session.json": b"{}",
            "backup/journal.jsonl": b"{}\n",
            "big.txt": b"x" * (1024 * 1024 + 1),
        },
    )
    result = run_check(root)
    assert result.returncode == 1
    assert "sessions/20261219-140502-k3fq/session.json: session data" in result.stderr
    assert "backup/journal.jsonl: session data" in result.stderr
    assert "big.txt: 1048577 bytes" in result.stderr


def test_real_repository_passes() -> None:
    result = run_check(SCRIPT.parents[1])
    assert result.returncode == 0, result.stderr
