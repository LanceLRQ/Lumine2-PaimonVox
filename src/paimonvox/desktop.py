"""Loopback-only control window for one Lumine client process."""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from .replay import audit

_HEARTBEAT = 15.0
_WEB = Path(__file__).with_name("web")
_ASSETS = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/calibration.js": ("calibration.js", "text/javascript"),
}
_FIELDS = {
    "event",
    "at_ms",
    "batch",
    "choice",
    "target",
    "status",
    "observation",
    "frame_id",
    "observed_ms",
    "stream",
    "reason",
    "kind",
    "slice",
    "request_id",
    "key",
    "epoch",
}


def _endpoint(value):
    try:
        url = urlsplit(value)
        if (
            not url.hostname
            or url.port == 0
            or url.username is not None
            or any(c in value for c in "?#\\")
            or any(c.isspace() for c in value)
        ):
            raise ValueError
        if url.scheme == "https":
            return
        if url.scheme == "http":
            if url.hostname == "localhost":
                return
            address = ip_address(url.hostname)
            if address.is_loopback or (
                address.is_private
                and not address.is_reserved
                and not address.is_link_local
                and not address.is_unspecified
            ):
                return
    except ValueError:
        pass
    raise ValueError("Use HTTPS or a local HTTP address without credentials, query or fragment.")


def _command(data, trace):
    fields = {"mode", "goal", "executor", "process", "profile", "endpoint", "model", "planner"}
    if data.keys() - fields - {"stream"} or type(data.get("stream")) is not bool:
        raise ValueError("Invalid launch options.")
    values = {}
    for key in fields:
        value = data.get(key, "")
        if not isinstance(value, str) or not value.isprintable():
            raise ValueError("Invalid configuration text.")
        if key in ("mode", "planner") and value != value.strip():
            raise ValueError("Invalid mode or planner.")
        values[key] = value.strip()
        if values[key].startswith("-"):
            raise ValueError("Command-line options are not accepted.")
    mode, planner = values["mode"], values["planner"]
    if mode not in ("observe", "assist") or planner not in ("manual", "remote"):
        raise ValueError("Unknown mode or planner.")
    if not values["goal"] or not re.fullmatch(r"[\w .()-]+\.exe", values["process"], re.IGNORECASE):
        raise ValueError("Enter a goal and a game executable name ending in .exe.")
    _endpoint(values["executor"])
    cmd = [sys.executable, "-m", "paimonvox", mode, "--trace", str(trace)]
    if mode == "assist":
        profile = values["profile"]
        if not profile.lower().endswith(".json") or profile.replace("\\", "/").startswith("//"):
            raise ValueError("Select a local JSON calibration profile.")
        cmd += ["--profile", profile]
        if planner == "remote":
            _endpoint(values["endpoint"])
            if not values["endpoint"].endswith("/chat/completions") or not values["model"]:
                raise ValueError("Enter a full /chat/completions URL and a planner model.")
            cmd += [
                "--endpoint",
                values["endpoint"],
                "--model",
                values["model"],
                "--goal",
                values["goal"],
            ]
    cmd += [
        "--",
        "--game",
        "genshin_impact_cn",
        "--instruction",
        values["goal"],
        "--model-api-url",
        values["executor"],
        "--process-name",
        values["process"],
        "--stop-on-stdin-close",
        "--no-execution-log",
    ]
    if data["stream"]:
        cmd.append("--stream-actions")
    # Bind inherited credentials to the addresses selected outside the browser.
    # Empty values also prevent the client loading keys from a local .env file.
    env = os.environ.copy()
    if mode != "assist" or planner != "remote":
        env["PAIMONVOX_API_KEY"] = ""
    if env.setdefault("PAIMONVOX_API_KEY", "") and values["endpoint"] != env.get(
        "PAIMONVOX_PLANNER_ENDPOINT"
    ):
        raise ValueError("Planner key requires a matching PAIMONVOX_PLANNER_ENDPOINT.")
    bound = env.get("MODEL_API_URL") or env.get("MODEL_BASE_URL")
    if env.setdefault("MODEL_API_KEY", "") and values["executor"] != bound:
        raise ValueError("Executor key requires a matching MODEL_API_URL or MODEL_BASE_URL.")
    return cmd, env


class _Server(ThreadingHTTPServer):
    def __init__(self, port):
        self.lock = threading.Lock()
        self.windows = sys.platform == "win32"
        spec = find_spec("lumine2_client")
        self.client = bool(spec and spec.origin and Path(spec.origin).with_name("desktop").is_dir())
        self.temp = tempfile.TemporaryDirectory(prefix="paimonvox-", ignore_cleanup_errors=True)
        self.trace = Path(self.temp.name) / "events.jsonl"
        self.child = None
        self.closed = False
        self.error = ""
        self.events = deque(maxlen=80)
        self.offset = 0
        self.last_seen = time.monotonic()
        super().__init__(("127.0.0.1", port), _Handler)

    def _refresh(self):
        if not self.child:
            return
        code = self.child.poll()
        if self.trace.exists():
            with self.trace.open("rb") as stream:
                stream.seek(self.offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    self.offset = stream.tell()
                    try:
                        row = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    if isinstance(row, dict) and isinstance(row.get("event"), str):
                        self.events.append({k: v for k, v in row.items() if k in _FIELDS})
        if code is not None:
            self.stop()
            self.child = None
            if code and not self.error:
                self.error = (
                    f"Client exited with code {code}. Check the game, profile and model settings."
                )

    def stop(self):
        if self.child and not self.child.stdin.closed:
            self.child.stdin.close()

    def service_actions(self):
        with self.lock:
            self._refresh()
            if (
                self.child
                and not self.child.stdin.closed
                and time.monotonic() - self.last_seen > _HEARTBEAT
            ):
                self.error = "Browser heartbeat lost. Stopping the client."
                self.stop()

    def dispatch(self, route, data):
        with self.lock:
            self._refresh()
            if route == "/api/start":
                cmd, env = _command(data, self.trace)
                if self.closed or self.child:
                    return 409, {"error": "Wait for the current session to stop."}
                if not self.client or (data["mode"] == "assist" and not self.windows):
                    return 503, {"error": "Install the desktop client. Assist requires Windows."}
                self.trace.unlink(missing_ok=True)
                self.child = subprocess.Popen(
                    cmd,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.offset = 0
                self.events.clear()
                self.error = ""
            elif route == "/api/stop":
                self.stop()
            self.last_seen = time.monotonic()
            if self.child:
                status = "stopping" if self.child.stdin.closed else "running"
            else:
                status = "error" if self.error else "idle"
            return 200, {
                "running": self.child is not None,
                "windows": self.windows,
                "client": self.client,
                "events": list(self.events),
                "status": status,
                "error": self.error,
            }

    def server_close(self):
        super().server_close()
        with self.lock:
            self.closed = True
            self.stop()
            if self.child:
                try:
                    self.child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    print("Client still stopping. Use Ctrl+F12 in the game.", file=sys.stderr)
            self.temp.cleanup()


class _Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def _allowed(self):
        host = f"127.0.0.1:{self.server.server_port}"
        origin = "http://" + host
        if self.headers.get_all("Host") != [host] or self.headers.get("Sec-Fetch-Site") not in (
            None,
            "none",
            "same-origin",
        ):
            return False
        if self.command == "GET":
            return self.headers.get("Origin", origin) == origin
        return (
            self.headers.get_all("Origin") == [origin]
            and self.headers.get("X-PaimonVox") == "1"
            and self.headers.get_content_type() == "application/json"
        )

    def _send(self, status, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return self._send(403, {"error": "Local requests only."})
        if self.path == "/api/state":
            return self._send(*self.server.dispatch(self.path, None))
        if self.path not in _ASSETS:
            return self._send(404, {"error": "Not found."})
        name, mime = _ASSETS[self.path]
        self._send(200, (_WEB / name).read_bytes(), mime)

    def do_POST(self):
        if not self._allowed():
            return self._send(403, {"error": "Invalid origin or request headers."})
        if self.path not in ("/api/start", "/api/stop", "/api/replay"):
            return self._send(404, {"error": "Not found."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = 8 * 1024**2 if self.path == "/api/replay" else 16384
            if not 0 < size <= limit or "Transfer-Encoding" in self.headers:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise TypeError
        except (ValueError, TypeError, RecursionError):
            return self._send(400, {"error": "Invalid or oversized JSON request."})
        if self.path == "/api/replay":
            text = data.get("text")
            if (
                data.keys() != {"text"}
                or not isinstance(text, str)
                or len(text.encode(errors="replace")) > 4 * 1024**2
            ):
                return self._send(400, {"error": "Expected up to 4 MiB of JSONL text."})
            try:
                report = audit(text.splitlines())
            except (ValueError, RecursionError):
                return self._send(400, {"error": "Invalid event trace."})
            return self._send(200, report)
        try:
            reply = self.server.dispatch(self.path, data)
        except ValueError as exc:
            return self._send(400, {"error": str(exc)})
        except OSError:
            return self._send(503, {"error": "Cannot start the local client."})
        self._send(*reply)


def _open(url):
    if sys.platform == "win32":
        for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            if base := os.getenv(variable):
                edge = Path(base) / "Microsoft/Edge/Application/msedge.exe"
                if edge.is_file():
                    try:
                        subprocess.Popen([str(edge), "--app=" + url])
                        return
                    except OSError:
                        continue
    webbrowser.open(url)


def serve(port=0, open_browser=True):
    """Run a local desktop window until interrupted, stopping the child on exit."""
    with _Server(port) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"PaimonVox {url}", flush=True)
        if open_browser:
            threading.Thread(target=_open, args=(url,), daemon=True).start()
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
