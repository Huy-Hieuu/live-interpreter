"""Text models of the copilot against servers and commands on this Mac: kinds, recipients,
agreement, limits, failures and secrets."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from support import write_config

from live_interpreter.cli import main
from live_interpreter.client.copilot import consent
from live_interpreter.client.copilot.models import (
    AgreementNeeded,
    Gateway,
    LimitReached,
    ModelError,
    ModelRequest,
    SetupError,
    open_gateway,
)
from live_interpreter.client.copilot.models.factory import create_model
from live_interpreter.config import Config, load_config

SENT = "placeholder"
CALL = "The budget is secret-plum."
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_privacy.py"


class Server:
    """Both HTTP interfaces, with the connection kept open between requests.

    `mode`: `ok`, `stall` after the first word, `silent` (no answer), `error` (repeats the
    request, as some servers do), `cut`, or `drop` (closes the connection after an answer
    without saying so).
    """

    def __init__(self) -> None:
        self.mode = "ok"
        self.bodies: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.connections = 0
        self.context = 4096
        self.gone = threading.Event()  # a client closed the connection during an answer
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def setup(self) -> None:
                super().setup()
                server.connections += 1

            def chunk(self, data: dict[str, Any] | str) -> None:
                text = data if isinstance(data, str) else json.dumps(data)
                line = f"data: {text}\n\n".encode()
                self.wfile.write(f"{len(line):x}\r\n".encode() + line + b"\r\n")

            def do_GET(self) -> None:  # as Ollama tells which models are loaded
                loaded = [{"name": "x", "context_length": server.context}]
                data = json.dumps({"models": loaded}).encode()
                self.send_response(200 if self.path == "/api/ps" else 404)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.bodies.append(body)
                server.headers.append({k.lower(): v for k, v in self.headers.items()})
                if server.mode == "error":
                    data = json.dumps({"error": body}).encode()
                    self.send_response(529)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if server.mode == "silent":
                    self.wait_for_client()
                    return
                anthropic = self.path == "/v1/messages"
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for word in ("Yes, ", "we can."):
                    if anthropic:
                        delta = {"type": "text_delta", "text": word}
                        self.chunk({"type": "content_block_delta", "delta": delta})
                    else:
                        self.chunk({"choices": [{"delta": {"content": word}}]})
                    if server.mode == "stall":
                        self.wait_for_client()
                        return
                if server.mode != "cut":
                    if anthropic:
                        self.chunk({"type": "message_stop"})
                    else:
                        self.chunk({"choices": [{"delta": {}, "finish_reason": "stop"}]})
                        self.chunk("[DONE]")
                self.wfile.write(b"0\r\n\r\n")
                if server.mode == "drop":
                    self.close_connection = True

            def wait_for_client(self) -> None:
                self.connection.settimeout(5)
                if self.connection.recv(1) == b"":
                    server.gone.set()
                self.close_connection = True

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def server() -> Generator[Server]:
    server = Server()
    yield server
    server.http.shutdown()
    server.http.server_close()


def config(tmp_path: Path, table: str, copilot: str = "") -> Config:
    text = f'[copilot]\nmodel = "m"\n{copilot}[models.m]\n{table}'
    return load_config(write_config(tmp_path, text))


def tables(url: str) -> dict[str, str]:
    return {
        "openai": f'kind = "openai"\nbase_url = "{url}/v1"\nmodel = "x"\napi_key_env = "LI_T"\n',
        "anthropic": f'kind = "anthropic"\nbase_url = "{url}"\nmodel = "x"\napi_key_env = "LI_T"\n',
    }


@pytest.mark.parametrize("kind", ["openai", "anthropic"])
def test_http_kinds_stream_and_reuse_the_connection(
    kind: str, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)

    async def run() -> None:
        model = create_model(config(tmp_path, tables(server.url)[kind]))
        parts: list[str] = []
        for prompt in ("one", "two"):
            assert await model.ask(ModelRequest("rules", prompt), parts.append) == "Yes, we can."
        await model.aclose()
        assert parts == ["Yes, ", "we can."] * 2

    asyncio.run(run())
    assert server.connections == 1
    assert [body["messages"][-1]["content"] for body in server.bodies] == ["one", "two"]
    sent = server.headers[0].get("x-api-key") or server.headers[0]["authorization"]
    assert sent.removeprefix("Bearer ") == SENT


def test_notes_that_a_local_model_would_cut_are_named(
    server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)

    async def warm_up(characters: int) -> None:
        model = create_model(config(tmp_path, tables(server.url)["openai"]))
        await model.warm_up("x" * characters)
        await model.aclose()

    asyncio.run(warm_up(6000))
    with pytest.raises(SetupError, match="4096 tokens"):
        asyncio.run(warm_up(12_000))
    server.context = 16_384
    asyncio.run(warm_up(12_000))


@pytest.mark.parametrize("kind", ["openai", "anthropic"])
def test_an_idle_connection_that_the_server_closed_is_opened_again(
    kind: str, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)
    server.mode = "drop"

    async def run() -> None:
        model = create_model(config(tmp_path, tables(server.url)[kind]))
        for _ in range(3):
            assert await model.ask(ModelRequest("s", "p")) == "Yes, we can."
            await asyncio.sleep(0.05)
        await model.aclose()

    asyncio.run(run())
    assert server.connections == 3


@pytest.mark.parametrize("mode", ["stall", "silent"])
def test_cancelling_closes_the_request_at_the_server(
    mode: str, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)
    server.mode = mode

    async def run() -> None:
        gateway = Gateway(create_model(config(tmp_path, tables(server.url)["openai"])), 9)
        task = asyncio.create_task(gateway.ask(ModelRequest("s", "p")))
        while not server.bodies:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(server.gone.wait, 2)
        server.mode = "ok"
        assert await gateway.ask(ModelRequest("s", "p")) == "Yes, we can."
        report = gateway.report()
        assert (report["requests"], report["cancelled"], report["failed"]) == (2, 1, 0)

    asyncio.run(run())


@pytest.mark.parametrize("kind", ["openai", "anthropic"])
def test_failures_say_why_without_call_text_or_key(
    kind: str, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)

    async def failure(mode: str) -> str:
        server.mode = mode
        gateway = Gateway(create_model(config(tmp_path, tables(server.url)[kind])), 9)
        with pytest.raises(ModelError) as caught:
            await gateway.ask(ModelRequest(CALL, CALL + SENT, timeout_s=0.3))
        assert gateway.report()["failed"] == 1
        return str(caught.value)

    messages = {m: asyncio.run(failure(m)) for m in ("error", "cut", "silent")}
    server.http.shutdown()
    server.http.server_close()
    messages["down"] = asyncio.run(failure("ok"))
    assert "HTTP 529" in messages["error"]
    assert "broke off" in messages["cut"]
    assert "no answer within" in messages["silent"]
    assert "cannot reach 127.0.0.1" in messages["down"]
    assert not any(SENT in text or "secret-plum" in text for text in messages.values())


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('kind = "command"\ncommand = ["x", "{system}"]\n', "models.m.recipient is missing"),
        ('kind = "command"\ncommand = ["x"]\nrecipient = "local"\n', "{system_file}"),
        ('kind = "anthropic"\nmodel = "x"\napi_key_env = "LI_UNSET"\n', "LI_UNSET is not set"),
        ('kind = "openai"\nbase_url = "http://llm.example/v1"\nmodel = "x"\n', "must use https"),
        ('kind = "openai"\nmodel = "x"\n', "models.m.base_url is missing"),
        ('kind = "openai"\nmodel = 3\n', "models.m.model must be a string"),
        ('kind = "telepathy"\n', "models.m.kind must be one of"),
        ('kind = "openai"\nurl = "x"\n', "unknown key 'url'"),
    ],
)
def test_a_wrong_model_table_names_the_setting_and_leaves_the_rest_usable(
    table: str, message: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LI_UNSET", raising=False)
    loaded = config(tmp_path, table)  # captions can start: the file itself is accepted
    with pytest.raises(SetupError) as caught:
        open_gateway(loaded)
    assert message in str(caught.value)


def test_agreement_is_needed_once_per_recipient_and_never_for_this_mac(tmp_path: Path) -> None:
    def command(recipient: str) -> Config:
        text = f'kind = "command"\ncommand = ["x", "{{system}}"]\nrecipient = "{recipient}"\n'
        return config(tmp_path, text)

    first = command("Provider A")
    with pytest.raises(AgreementNeeded, match="Provider A"):
        open_gateway(first)
    consent.agree(first.data_dir, "Provider A")
    assert open_gateway(first).recipient == "Provider A"
    with pytest.raises(AgreementNeeded, match="Provider B"):
        open_gateway(command("Provider B"))
    assert open_gateway(command("local")).recipient is None
    (first.data_dir / consent.FILE).write_text("{ damaged")
    with pytest.raises(AgreementNeeded):
        open_gateway(first)


def test_recipients_are_named_from_the_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LI_T", SENT)

    def recipient(kind: str, url: str) -> str | None:
        return create_model(config(tmp_path, tables(url)[kind])).recipient

    assert recipient("anthropic", "https://api.anthropic.com") == "Anthropic"
    assert recipient("anthropic", "https://proxy.example") == "proxy.example"
    assert recipient("openai", "https://localhost.evil.example") == "localhost.evil.example"
    assert recipient("openai", "http://[::1]:8000") is None


def test_the_limit_stops_automatic_requests_only(server: Server, tmp_path: Path) -> None:
    now = 0.0
    table = f'kind = "openai"\nbase_url = "{server.url}/v1"\nmodel = "x"\n'

    async def run() -> None:
        nonlocal now
        gateway = Gateway(create_model(config(tmp_path, table)), 2, clock=lambda: now)
        request = ModelRequest("s", "p")
        await gateway.ask(request)
        now = 100.0
        await gateway.ask(request)
        with pytest.raises(LimitReached):
            await gateway.ask(request)
        assert await gateway.ask(request, by_user=True) == "Yes, we can."
        now = 3601.0  # the first request is an hour old, the other two are not
        with pytest.raises(LimitReached):
            await gateway.ask(request)
        now = 3701.0
        assert not gateway.limited()
        await gateway.aclose()

    asyncio.run(run())
    assert len(server.bodies) == 3


ECHO = """
import json, pathlib, sys
rules = pathlib.Path(sys.argv[1]).read_text()
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps({"type": "response", "id": m["id"], "success": True}), flush=True)
    if m["type"] == "prompt":
        delta = {"type": "text_delta", "delta": rules}
        print(json.dumps({"type": "message_update", "assistantMessageEvent": delta}))
        print(json.dumps({"type": "prompt_result", "id": m["id"]}), flush=True)
"""


def test_a_command_gets_the_notes_in_a_file_and_not_as_an_argument(tmp_path: Path) -> None:
    command = json.dumps([sys.executable, "-c", ECHO, "{system_file}"])
    loaded = config(tmp_path, f'kind = "command"\ncommand = {command}\nrecipient = "local"\n')

    async def run() -> str:
        gateway = open_gateway(loaded)
        try:
            return await gateway.ask(ModelRequest("notes: plum", "p"))
        finally:
            await gateway.aclose()

    assert asyncio.run(run()) == "notes: plum"


def test_check_sends_nothing_before_agreement(
    server: Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = f"import urllib.request; urllib.request.urlopen({server.url!r}, b'{{}}')"
    command = json.dumps([sys.executable, "-c", code, "{system_file}"])
    text = f'[models.m]\nkind = "command"\ncommand = {command}\nrecipient = "Provider A"\n'
    path = str(write_config(tmp_path, text))
    assert main(["--config", path, "copilot", "check", "--model", "m"]) == 1
    shown = capsys.readouterr()
    assert "sends the text of your calls and the notes you choose to Provider A" in shown.out
    assert "needs your agreement" in shown.err
    assert server.bodies == []


def test_check_reports_the_answer_and_its_times(
    server: Server, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = f'[models.m]\nkind = "openai"\nbase_url = "{server.url}/v1"\nmodel = "x"\n'
    path = str(write_config(tmp_path, text))
    assert main(["--config", path, "copilot", "check", "--model", "m"]) == 0
    out = capsys.readouterr().out
    assert "stays here" in out and "Answer: Yes, we can." in out and "First word after" in out


def test_the_privacy_check_allows_the_agreed_provider_only(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("check_privacy", SCRIPT)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    table = (
        'kind = "command"\ncommand = ["x", "{system}"]\nrecipient = "Provider A"\n'
        'hosts = ["192.0.2.7"]\n'
    )
    data = config(tmp_path, table, "enabled = true\n").data_dir
    path = tmp_path / "config.toml"
    assert script.copilot_hosts(path) == set()
    consent.agree(data, "Provider A")
    hosts = script.copilot_hosts(path)
    assert script.allowed("192.0.2.7:443", hosts)
    assert not script.allowed("192.0.2.8:443", hosts)
    config(tmp_path, table)  # off again
    assert script.copilot_hosts(path) == set()
