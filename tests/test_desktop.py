"""The child here is a local stdin/trace probe. It never imports a game client."""

import json
import sys
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest

from paimonvox import desktop

START = {
    "mode": "observe",
    "goal": "Find the gate",
    "executor": "http://127.0.0.1:8000/v1",
    "process": "Example.exe",
    "profile": "layout.json",
    "endpoint": "https://example.org/v1/chat/completions",
    "model": "vision",
    "stream": True,
    "planner": "manual",
}


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("PAIMONVOX_API_KEY", "dummy-secret")
    monkeypatch.setenv("PAIMONVOX_PLANNER_ENDPOINT", START["endpoint"])
    monkeypatch.setenv("MODEL_API_KEY", "test-executor-key")
    monkeypatch.setenv("MODEL_API_URL", START["executor"])
    # A stand-in for python -m paimonvox. Close of stdin is the only stop signal.
    (tmp_path / "paimonvox.py").write_text(
        """import json, os, sys
from pathlib import Path
args = sys.argv[1:]
assert not Path(args[args.index("--trace") + 1]).exists()
assert os.getenv("PAIMONVOX_API_KEY") == ("dummy-secret" if "--endpoint" in args else "")
assert os.getenv("MODEL_API_KEY") == "test-executor-key"
Path("argv.json").write_text(json.dumps(args))
print("do not forward raw output", flush=True)
if "fail" in args:
    sys.exit(2)
trace = Path(args[args.index("--trace") + 1])
with trace.open("w") as output:
    output.write(json.dumps({"event":"observation","at_ms":20,"observation":3,
        "raw_output":"not public","image":"not public"}) + "\\n")
    output.flush()
    sys.stdin.read()
    output.write('{"event":"exit","at_ms":30}\\n')
Path("clean-stop").touch()
""",
        encoding="utf-8",
    )
    with desktop._Server(0) as srv:
        srv.client = True
        srv.windows = True
        thread = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        yield srv
        srv.shutdown()
        thread.join()


def call(server, path="/api/state", data=None, **headers):
    conn = HTTPConnection(*server.server_address, timeout=3)
    if data is None:
        method, body = "GET", None
    else:
        method, body = "POST", json.dumps(data)
        headers.setdefault("Origin", f"http://127.0.0.1:{server.server_port}")
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("X-PaimonVox", "1")
    try:
        conn.request(method, path, body, headers)
        with conn.getresponse() as response:
            return response.status, json.loads(response.read())
    finally:
        conn.close()


def wait_until(condition):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("Expected the child to change state")


def test_installed_console_includes_all_local_resources(server):
    conn = HTTPConnection(*server.server_address, timeout=3)
    for path, (name, mime) in desktop._ASSETS.items():
        conn.request("GET", path)
        with conn.getresponse() as response:
            assert response.status == 200
            assert response.headers.get_content_type() == mime
            body = response.read()
            assert body and body == (desktop._WEB / name).read_bytes()
    conn.close()


def test_fixed_child_logs_metadata_and_stops_on_stdin_close(server):
    assert server.server_address[0] == "127.0.0.1"
    assert call(server) == (
        200,
        {
            "running": False,
            "windows": True,
            "client": True,
            "events": [],
            "error": "",
            "status": "idle",
        },
    )
    assert call(server, "/api/start", START)[1]["running"]
    assert call(server, "/api/start", START)[0] == 409
    wait_until(lambda: call(server)[1]["events"])
    state = call(server)[1]
    assert state["events"] == [{"event": "observation", "at_ms": 20, "observation": 3}]
    assert "secret" not in str(state)
    args = json.loads(Path("argv.json").read_text())
    assert args[:2] == ["observe", "--trace"]
    assert args[3:] == [
        "--",
        "--game",
        "genshin_impact_cn",
        "--instruction",
        "Find the gate",
        "--model-api-url",
        START["executor"],
        "--process-name",
        "Example.exe",
        "--stop-on-stdin-close",
        "--no-execution-log",
        "--stream-actions",
    ]
    assert call(server, "/api/stop", {})[0] == 200
    wait_until(lambda: not call(server)[1]["running"])
    assert Path("clean-stop").exists()
    assert call(server)[1]["events"][-1]["event"] == "exit"


def test_heartbeat_expiry_requests_graceful_shutdown(server, monkeypatch):
    monkeypatch.setattr(desktop, "_HEARTBEAT", 0.2)
    assert call(server, "/api/start", START)[0] == 200
    wait_until(lambda: Path("clean-stop").exists())
    wait_until(lambda: not call(server)[1]["running"])
    assert "heartbeat" in call(server)[1]["error"].lower()


def test_nonzero_exit_hides_stdout(server):
    assert call(server, "/api/start", dict(START, goal="fail"))[0] == 200
    wait_until(lambda: not call(server)[1]["running"])
    state = call(server)[1]
    assert state["status"] == "error"
    assert "2" in state["error"]
    assert "raw output" not in str(state)


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://example.org"},
        {"Host": "localhost"},
        {"X-PaimonVox": ""},
        {"Content-Type": "text/plain"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_rejects_cross_origin_writes_and_simple_forms(server, headers):
    assert call(server, "/api/start", START, **headers)[0] == 403
    assert not call(server)[1]["running"]


def test_no_file_browser_and_no_cross_origin_state(server):
    assert call(server, "/../pyproject.toml")[0] == 404
    assert call(server, "/api/state?profile=.env")[0] == 404
    assert call(server, Host="attacker.invalid")[0] == 403
    assert call(server, Origin="https://example.org")[0] == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": "--help"},
        {"stream": "true"},
        {"executor": "http://8.8.8.8/v1"},
        {"process": "--config"},
        {"goal": "--execution-data-path"},
        {"api_key": "bad"},
        {"executor": "https://user@host/v1"},
        {"executor": "https://host/?key=abc"},
        {"planner": "remote", "mode": "assist", "endpoint": "file:///chat/completions"},
        {"profile": "../../.env", "mode": "assist"},
        {"profile": "//host/test.json", "mode": "assist"},
    ],
)
def test_rejects_unsupported_configuration_before_start(server, changes):
    assert call(server, "/api/start", dict(START, **changes))[0] == 400
    assert not call(server)[1]["running"]


def test_assist_requires_windows_and_desktop_client(server):
    server.windows = False
    assert call(server, "/api/start", dict(START, mode="assist"))[0] == 503
    server.windows = True
    server.client = False
    assert call(server, "/api/start", START)[0] == 503


@pytest.mark.parametrize("planner", ["remote", "manual"])
def test_assist_limits_planner_data_to_explicit_remote_mode(server, planner):
    data = dict(START, mode="assist", planner=planner, stream=False)
    assert call(server, "/api/start", data)[0] == 200
    wait_until(lambda: call(server)[1]["events"])
    args = json.loads(Path("argv.json").read_text())
    assert args[0] == "assist"
    expected = ["--profile", "layout.json"]
    if planner == "remote":
        expected += ["--endpoint", data["endpoint"], "--model", "vision", "--goal", data["goal"]]
    assert args[3 : args.index("--")] == expected
    assert "--stream-actions" not in args
    assert "dummy-secret" not in str(args)
    assert sys.executable not in args


def test_shutdown_closes_stdin_and_removes_trace(server):
    assert call(server, "/api/start", START)[0] == 200
    wait_until(lambda: call(server)[1]["events"])
    server.shutdown()
    server.server_close()
    assert Path("clean-stop").exists()
    assert not server.trace.exists()


def test_whitespace_cannot_bypass_platform_check(server):
    server.windows = False
    status, _ = call(server, "/api/start", dict(START, mode=" assist "))
    assert status in (400, 503)
    assert not call(server)[1]["running"]


@pytest.mark.parametrize(
    "path, mime", [("/", "text/html"), ("/style.css", "text/css"), ("/app.js", "text/javascript")]
)
def test_serves_only_known_local_assets(server, monkeypatch, tmp_path, path, mime):
    monkeypatch.setattr(desktop, "_WEB", tmp_path)
    (tmp_path / (path[1:] or "index.html")).write_bytes(b"body")
    conn = HTTPConnection(*server.server_address, timeout=3)
    try:
        conn.request("GET", path)
        with conn.getresponse() as response:
            assert response.status == 200
            assert response.headers.get_content_type() == mime
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            assert response.read() == b"body"
    finally:
        conn.close()


@pytest.mark.parametrize(
    "change",
    [
        {
            "mode": "assist",
            "planner": "remote",
            "endpoint": "https://another.example/v1/chat/completions",
        },
        {"executor": "https://different.example"},
    ],
)
def test_environment_keys_remain_bound_to_their_endpoints(server, change):
    status, data = call(server, "/api/start", dict(START, **change))
    assert status == 400
    assert "key" in data["error"].lower()
    assert "dummy-secret" not in str(data)
    assert not call(server)[1]["running"]


def test_replay_is_an_in_memory_audit_not_a_file_reader(server):
    events = [
        {"event": "hud", "at_ms": 20},
        {"event": "move", "at_ms": 45},
        {"event": "confirm", "at_ms": 51, "batch": 3, "choice": 7, "target": "1"},
    ]
    body = {"text": "\n".join(json.dumps(row) for row in events)}
    assert call(server, "/api/replay", body) == (
        200,
        {
            "events": 3,
            "recovery_ms": [25],
            "violations": [{"reason": "stale", "at_ms": 51, "batch": 3, "choice": 7}],
        },
    )
    assert call(server, "/api/replay", body, Origin="https://example.org")[0] == 403
    assert call(server, "/api/replay", {"path": "paimonvox.py"})[0] == 400
    assert call(server, "/api/replay", {"text": "bad input"})[0] == 400
    assert call(server, "/api/replay", {"text": "{}" * 2**21})[0] == 400
    assert not server.trace.exists()
