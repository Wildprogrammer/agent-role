from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path

import httpx
import pytest

from agent_workflow_hub.xiaozhi_hermes_bridge import hermes_webui_gateway as webui
from agent_workflow_hub.xiaozhi_hermes_bridge.desktop_gateway import DesktopGatewayError


@pytest.fixture
def backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    password_file = tmp_path / "webui-password"
    password_file.write_text("example-password\n", encoding="utf-8")
    sessions = {
        "example-session": {"session_id": "example-session", "profile": "assistant"},
        "other-session": {"session_id": "other-session", "profile": "other"},
        "readonly-session": {"session_id": "readonly-session", "profile": "assistant", "read_only": True},
    }
    submissions = []

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["Origin"] == "http://127.0.0.1:8787"
        if path == "/api/auth/login":
            assert json.loads(request.content) == {"password": "example-password"}
            return httpx.Response(200, json={"ok": True}, headers={"Set-Cookie": "auth=fixture; Path=/"})
        assert "auth=fixture" in request.headers["Cookie"]
        if path == "/":
            return httpx.Response(200, text='csrfToken: "example-csrf-token"')
        assert request.headers["X-Hermes-CSRF-Token"] == "example-csrf-token"
        if path == "/api/profile/switch":
            assert json.loads(request.content) == {"name": "assistant"}
            return httpx.Response(200, json={"ok": True})
        if path == "/api/profile/active":
            return httpx.Response(200, json={"name": "assistant"})
        if path == "/api/sessions":
            return httpx.Response(200, json={"sessions": list(sessions.values())})
        if path == "/api/session":
            return httpx.Response(200, json={"session": sessions[request.url.params["session_id"]]})
        if path == "/api/chat/start":
            submissions.append(json.loads(request.content))
            return httpx.Response(200, json={"stream_id": "example-stream"})
        if path == "/api/chat/stream":
            assert request.url.params["stream_id"] == "example-stream"
            return httpx.Response(200, text=(
                'event: token\ndata: {"text":"partial"}\n\n'
                'event: done\ndata: {"session":{"session_id":"example-session",\n'
                'data: "messages":[{"role":"user","content":"example request"},'
                '{"role":"assistant","content":"example reply"}]}}\n\n'
            ))
        raise AssertionError(f"Unexpected route: {path}")

    original_client = httpx.Client
    monkeypatch.setattr(webui.httpx, "Client", lambda **kwargs: original_client(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    gateway = webui.HermesWebUiGateway(
        origin="http://127.0.0.1:8787", password_file=password_file,
        state_dir=tmp_path / "receipts", timeout=10,
    )
    return gateway, submissions


def test_hermes_webui_lists_and_continues_a_session_in_the_selected_profile(backend):
    gateway, submissions = backend
    assert [row["id"] for row in gateway.list_sessions("assistant")] == ["example-session"]
    result = gateway.send_to_session(
        profile="assistant", stored_session_id="example-session", text="example request",
    )
    assert result.status == "completed" and result.text == "example reply"
    assert len(submissions) == 1 and submissions[0]["session_id"] == "example-session"


@pytest.mark.parametrize("session_id", ["other-session", "readonly-session"])
def test_hermes_webui_refuses_to_submit_to_a_session_outside_the_writable_profile(backend, session_id):
    gateway, submissions = backend
    with pytest.raises(DesktopGatewayError, match="writable Profile"):
        gateway.send_to_session(profile="assistant", stored_session_id=session_id, text="example request")
    assert submissions == []


def test_hermes_webui_only_cancels_a_stream_for_the_given_operation(backend, monkeypatch):
    gateway, _ = backend
    operation_id = "1" * 32
    cancel_calls = []
    gateway._record_stream(gateway._receipt_path("assistant", "example-session", operation_id), "example-stream")
    monkeypatch.setattr(gateway, "_session", lambda *args: {"active_stream_id": "example-stream"})
    original = gateway._request

    def request(client, method, path, **kwargs):
        if path == "/api/chat/cancel":
            cancel_calls.append(kwargs["params"]["stream_id"])
            return {"cancelled": True}
        return original(client, method, path, **kwargs)

    monkeypatch.setattr(gateway, "_request", request)
    assert gateway.cancel_session(profile="assistant", stored_session_id="example-session", operation_id="2" * 32) == "idle"
    assert gateway.cancel_session(profile="assistant", stored_session_id="example-session", operation_id=operation_id) == "requested"
    assert cancel_calls == ["example-stream"]


def test_hermes_webui_does_not_submit_after_a_partial_upload(backend, monkeypatch):
    gateway, submissions = backend
    first = object()

    def upload(client, sid, attachment):
        if attachment is first:
            return {"name": "example.txt"}
        raise DesktopGatewayError("second attachment rejected")

    monkeypatch.setattr(gateway, "_upload", upload)
    with pytest.raises(DesktopGatewayError) as error:
        gateway.send_to_session(
            profile="assistant", stored_session_id="example-session", text="example request",
            attachments=(first, object()),
        )
    assert error.value.outcome_unknown
    assert submissions == []


@pytest.mark.parametrize("body", ['event: done\ndata: []\n\n', 'event: stream_end\ndata: {}\n\n'])
def test_hermes_webui_keeps_unconfirmed_streams_unknown(backend, body):
    gateway, _ = backend
    class StreamClient:
        def stream(self, method, path, **kwargs):
            request = httpx.Request(method, gateway.origin + path)
            return nullcontext(httpx.Response(200, text=body, request=request))

    with pytest.raises(DesktopGatewayError) as error:
        gateway._reply(StreamClient(), "example-session", "example-stream", None)
        assert error.value.outcome_unknown
