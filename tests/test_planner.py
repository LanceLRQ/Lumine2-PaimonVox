"""A loopback server exercises the same transport as a configured model."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from paimonvox.planner import Planner, Reply


@pytest.fixture
def service():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.calls.append((self.path, self.headers, payload))
            server.started.set()
            server.release.wait(3)
            slow = len(server.calls) == 1 and server.drip
            if slow == "headers":
                try:
                    for byte in b"HTTP/1.0 200 OK\r\n":
                        self.wfile.write(bytes([byte]))
                        time.sleep(0.025)
                except ConnectionError:
                    return
                return
            self.send_response(server.status)
            if server.status == 307:
                self.send_header("Location", "/redirected")
            self.end_headers()
            try:
                if slow == "body":
                    for _ in range(14):
                        self.wfile.write(b" ")
                        time.sleep(0.025)
                self.wfile.write(server.body)
            except ConnectionError:  # Client timed out before the response.
                pass

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        server.status = 200
        server.drip = None
        server.calls = []
        server.body = completion('{"target":"lower"}')
        server.started = threading.Event()
        server.release = threading.Event()
        server.release.set()
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        yield server
        server.release.set()
        server.shutdown()
        thread.join()


def completion(content, **fields):
    return json.dumps({"choices": [{"message": {"content": content, **fields}}]}).encode()


@pytest.fixture
def planner(service):
    client = Planner(service.url, "test-vision", api_key="dummy")
    yield client
    client.close()


def receive(client):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        reply = client.poll()
        if reply is not None:
            return reply
        time.sleep(0.005)
    pytest.fail("No response from planner")


def test_chat_request_sends_only_ordered_options_goal_and_one_crop(service, planner):
    planner.submit(7, "Which exit?", ("upper", "lower"), b"abc")
    assert receive(planner) == Reply(7, "lower", None)
    assert planner.poll() is None
    [(path, headers, payload)] = service.calls
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer dummy"
    assert headers["Content-Type"] == "application/json"
    assert payload["model"] == "test-vision"
    assert "chat_template_kwargs" not in payload
    text, crop = payload["messages"][-1]["content"]
    assert "Which exit?" in text["text"]
    assert text["text"].index("upper") < text["text"].index("lower")
    assert crop == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,YWJj"}}


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"choices":[]}',
        b"[]",
        completion("lower"),
        completion('{"target":1}'),
        completion('{"target":"upper","target":"lower"}'),
        completion('[["target","lower"]]'),
        completion('{"target":"missing"}'),
        completion('{"target":"lower","click":true}'),
        completion('{"target":"lower"}', refusal="I cannot answer"),
    ],
)
def test_malformed_or_untrusted_reply_never_authorizes_a_target(service, planner, body):
    service.body = body
    planner.submit(2, "Choose", ("lower",), b"abc")
    assert receive(planner) == Reply(2, None, "invalid_response")


def test_explicit_abstention_and_no_key(service):
    service.body = completion('{"target":null}')
    client = Planner(service.url, "another-model")
    try:
        client.submit(4, "Choose", ("only",), b"abc")
        assert receive(client) == Reply(4, None, None)
        assert "Authorization" not in service.calls[0][1]
    finally:
        client.close()


@pytest.mark.parametrize("status", [307, 401, 503])
def test_http_error_never_follows_redirect_or_echoes_key(service, planner, status):
    service.status = status
    service.body = b"dummy reflected in error"
    planner.submit(9, "Choose", ("lower",), b"abc")
    assert receive(planner) == Reply(9, None, f"http_{status}")
    assert len(service.calls) == 1


def test_superseded_work_is_not_sent(service, planner):
    service.release.clear()
    planner.submit(1, "first", ("lower",), b"abc")
    assert service.started.wait(2)
    planner.submit(2, "superseded", ("lower",), b"abc")
    planner.submit(3, "latest", ("lower",), b"abc")
    assert planner.poll() is None
    service.release.set()
    assert receive(planner) == Reply(1, "lower", None)
    assert receive(planner) == Reply(3, "lower", None)
    assert len(service.calls) == 2


def test_timeout_is_reported_without_waiting_for_server(service):
    service.release.clear()
    client = Planner(service.url, "slow", timeout=0.1)
    try:
        client.submit(11, "Choose", ("lower",), b"abc")
        assert receive(client) == Reply(11, None, "timeout")
    finally:
        client.close()


def test_close_drops_pending_work_and_does_not_wait_for_server(service, planner):
    service.release.clear()
    planner.submit(1, "first", ("lower",), b"abc")
    assert service.started.wait(2)
    planner.submit(2, "discard", ("lower",), b"abc")
    done = threading.Event()
    worker = threading.Thread(target=lambda: (planner.close(), done.set()), daemon=True)
    worker.start()
    assert done.wait(1)
    with pytest.raises(RuntimeError):
        planner.submit(3, "closed", ("lower",), b"abc")
    service.release.set()
    assert planner.poll() is None


@pytest.mark.parametrize(
    "url",
    [
        "file:///chat/completions",
        "https://test/v1",
        "http://secret@host/chat/completions",
        "http://host:bad/chat/completions",
        "https://host/chat/completions?key=dummy",
    ],
)
def test_invalid_endpoints_are_rejected_before_collecting_an_image(url):
    with pytest.raises(ValueError):
        Planner(url, "test")


@pytest.mark.parametrize("candidates", [(), ("",), ("a", "a"), (" ",), (1,)])
def test_ambiguous_ids_fail_before_submission(planner, candidates):
    with pytest.raises(ValueError):
        planner.submit(1, "Choose", candidates, b"abc")


def test_worker_recovers_after_malformed_response(service, planner):
    service.body = b"bad output"
    planner.submit(5, "Choose", ("lower",), b"abc")
    assert receive(planner) == Reply(5, None, "invalid_response")
    service.body = completion('{"target":"lower"}')
    planner.submit(6, "New choice", ("lower",), b"abc")
    assert receive(planner) == Reply(6, "lower", None)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_timeout_must_be_positive_and_finite(service, timeout):
    with pytest.raises(ValueError):
        Planner(service.url, "test", timeout=timeout)


def test_cancel_pending_forgets_unsent_crop_without_closing_client(service, planner):
    service.release.clear()
    planner.submit(1, "started", ("lower",), b"first")
    assert service.started.wait(2)
    planner.submit(2, "obsolete", ("lower",), b"old")
    planner.cancel_pending()
    service.release.set()
    assert receive(planner) == Reply(1, "lower", None)
    planner.submit(3, "new", ("lower",), b"current")
    assert receive(planner) == Reply(3, "lower", None)
    assert len(service.calls) == 2


@pytest.mark.parametrize("phase", ["headers", "body"])
def test_dripping_response_cannot_block_the_next_request(service, phase):
    service.drip = phase
    client = Planner(service.url, "slow", timeout=0.1)
    try:
        started = time.monotonic()
        client.submit(1, "old", ("lower",), b"first")
        assert service.started.wait(1)
        assert receive(client) == Reply(1, None, "timeout")
        client.submit(2, "new", ("lower",), b"current")
        assert receive(client) == Reply(2, "lower", None)
        assert time.monotonic() - started < 0.3
    finally:
        client.close()


@pytest.mark.parametrize("phase", ["headers", "body"])
def test_timer_expiry_is_reported_even_before_the_next_clock_tick(service, monkeypatch, phase):
    # The network deadline timer can fire before the platform clock advances.
    monkeypatch.setattr("paimonvox.planner.time", SimpleNamespace(monotonic=lambda: 0.0))
    service.drip = phase
    client = Planner(service.url, "slow", timeout=0.1)
    try:
        client.submit(1, "old", ("lower",), b"first")
        assert receive(client) == Reply(1, None, "timeout")
    finally:
        client.close()


def test_cancel_while_connecting_does_not_send_an_obsolete_image(service, planner, monkeypatch):
    from http.client import HTTPConnection

    connected, release = threading.Event(), threading.Event()
    connect = HTTPConnection.connect

    def delay_first_send(client):
        connect(client)
        connected.set()
        release.wait(2)

    monkeypatch.setattr(HTTPConnection, "connect", delay_first_send)
    planner.submit(1, "obsolete", ("lower",), b"old")
    assert connected.wait(1)
    planner.cancel_pending()
    planner.submit(2, "next", ("lower",), b"new")
    release.set()
    assert receive(planner) == Reply(2, "lower", None)
    assert len(service.calls) == 1
