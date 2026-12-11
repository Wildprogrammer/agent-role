"""Continue a local Hermes WebUI session through its authenticated routes."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx

from .contracts import BridgeAttachment
from .desktop_gateway import (
    CompressionResult,
    CreatedSessionResult,
    DesktopGatewayError,
    GatewayBackendDescription,
    SharedTurnResult,
)


_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_PROFILE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_OPERATION_ID = re.compile(r"[a-f0-9]{32}")
_COMPLETE_EVENTS = {"done", "cancel", "apperror", "error", "stream_end"}


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise DesktopGatewayError("Hermes WebUI returned an invalid object")
    return value


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise DesktopGatewayError("Hermes WebUI returned an invalid identifier")
    return value


class HermesWebUiGateway:
    def __init__(self, *, origin: str, password_file: Path, state_dir: Path, timeout: int):
        try:
            parsed = urlsplit(origin)
            port = parsed.port
        except ValueError:
            raise DesktopGatewayError("Hermes WebUI requires a numeric loopback HTTP origin") from None
        if (
            parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.username or parsed.password or parsed.path or parsed.query
            or parsed.fragment or not port
        ):
            raise DesktopGatewayError("Hermes WebUI requires a numeric loopback HTTP origin")
        if not password_file.is_absolute() or not state_dir.is_absolute():
            raise DesktopGatewayError("Hermes WebUI credential and state paths must be absolute")
        self.origin = origin
        self.password_file = password_file
        self.state_dir = state_dir
        self.timeout = timeout

    def describe(self, profile: str) -> GatewayBackendDescription:
        with closing(self._client(profile)):
            pass
        return GatewayBackendDescription(
            host="127.0.0.1", port=urlsplit(self.origin).port,
            pid=None, transport="hermes-webui", credential_mode="webui-password-session",
        )

    def _request(self, client: httpx.Client, method: str, path: str, *, mutation: bool = False, **kwargs) -> dict:
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise DesktopGatewayError("Hermes WebUI request failed", outcome_unknown=mutation) from None
        if response.status_code != 200:
            raise DesktopGatewayError(
                f"Hermes WebUI rejected the request (HTTP {response.status_code})",
                outcome_unknown=mutation and response.status_code >= 500,
            )
        try:
            return _object(response.json())
        except (ValueError, DesktopGatewayError):
            raise DesktopGatewayError("Hermes WebUI response was invalid", outcome_unknown=mutation) from None

    def _client(self, profile: str) -> httpx.Client:
        if _PROFILE.fullmatch(profile) is None:
            raise DesktopGatewayError("Hermes WebUI Profile name is invalid")
        try:
            password = self.password_file.read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, UnicodeError):
            raise DesktopGatewayError("Hermes WebUI credential is unavailable") from None
        if not password.strip():
            raise DesktopGatewayError("Hermes WebUI credential is empty")
        client = httpx.Client(
            base_url=self.origin, timeout=httpx.Timeout(self.timeout, connect=5),
            headers={"Origin": self.origin}, follow_redirects=False, trust_env=False,
        )
        try:
            result = self._request(client, "POST", "/api/auth/login", json={"password": password})
            if result.get("ok") is not True or not client.cookies:
                raise DesktopGatewayError("Hermes WebUI login did not establish an authenticated session")
            page = client.get("/")
            match = re.search(r'\bcsrfToken:\s*"([A-Za-z0-9_-]{16,256})"', page.text)
            if page.status_code != 200 or not match:
                raise DesktopGatewayError("Hermes WebUI did not provide a CSRF token")
            client.headers["X-Hermes-CSRF-Token"] = match.group(1)
            self._request(client, "POST", "/api/profile/switch", json={"name": profile})
            active = self._request(client, "GET", "/api/profile/active")
            if active.get("name") != profile:
                raise DesktopGatewayError("Hermes WebUI did not select the requested Profile")
            return client
        except httpx.HTTPError:
            client.close()
            raise DesktopGatewayError("Hermes WebUI login failed") from None
        except BaseException:
            client.close()
            raise

    def list_sessions(self, profile: str, *, limit: int = 20) -> tuple[dict[str, object], ...]:
        with closing(self._client(profile)) as client:
            rows = self._request(client, "GET", "/api/sessions").get("sessions")
        if not isinstance(rows, list):
            raise DesktopGatewayError("Hermes WebUI session list is invalid")
        return tuple(
            {"id": row["session_id"], "title": str(row.get("title") or ""),
             "message_count": row.get("message_count"), "updated_at": row.get("updated_at")}
            for row in rows
            if isinstance(row, dict) and row.get("profile") == profile
            and not row.get("read_only") and not row.get("is_cli_session")
            and isinstance(row.get("session_id"), str) and _ID.fullmatch(row["session_id"])
        )[:limit]

    def _session(self, client: httpx.Client, profile: str, sid: str) -> dict:
        session = _object(self._request(client, "GET", "/api/session", params={
            "session_id": sid, "messages": 0,
        }).get("session"))
        if session.get("session_id") != sid or session.get("profile") != profile or session.get("read_only") or session.get("is_cli_session"):
            raise DesktopGatewayError("Hermes WebUI session does not belong to this writable Profile")
        return session

    def _receipt_path(self, profile: str, sid: str, operation_id: str) -> Path:
        if _OPERATION_ID.fullmatch(operation_id) is None:
            raise DesktopGatewayError("Hermes WebUI operation ID is invalid")
        key = hashlib.sha256(f"{profile}/{sid}/{operation_id}".encode()).hexdigest()
        return self.state_dir / key

    def _record_stream(self, receipt: Path, stream_id: str) -> None:
        try:
            self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.state_dir, delete=False, mode="w", encoding="ascii") as temporary:
                temporary.write(stream_id)
            Path(temporary.name).replace(receipt)
        except OSError:
            raise DesktopGatewayError("Hermes WebUI started a turn but could not record cancellation state", outcome_unknown=True) from None

    def _upload(self, client: httpx.Client, sid: str, attachment: BridgeAttachment) -> dict:
        try:
            with attachment.path.open("rb") as source:
                result = self._request(client, "POST", "/api/upload", mutation=True, data={"session_id": sid}, files={
                    "file": (attachment.name, source, attachment.media_type),
                })
        except OSError:
            raise DesktopGatewayError("Hermes WebUI attachment cannot be opened") from None
        if not isinstance(result.get("filename"), str) or not isinstance(result.get("path"), str) or result.get("size") != attachment.bytes:
            raise DesktopGatewayError("Hermes WebUI attachment receipt is invalid", outcome_unknown=True)
        return {"name": result["filename"], "path": result["path"], "mime": result.get("mime"),
                "size": result["size"], "is_image": result.get("is_image") is True}

    def send_to_session(self, *, profile: str, stored_session_id: str, text: str,
                        attachments: tuple[BridgeAttachment, ...] = (),
                        on_progress: Callable[[str], None] | None = None,
                        operation_id: str | None = None) -> SharedTurnResult:
        sid = _identifier(stored_session_id)
        receipt = self._receipt_path(profile, sid, operation_id) if operation_id is not None else None
        with closing(self._client(profile)) as client:
            session = self._session(client, profile, sid)
            if session.get("active_stream_id") or session.get("is_streaming"):
                raise DesktopGatewayError("Hermes WebUI session already has an active turn")
            files = []
            try:
                for attachment in attachments:
                    files.append(self._upload(client, sid, attachment))
                accepted = self._request(client, "POST", "/api/chat/start", mutation=True,
                                         json={"session_id": sid, "message": text, "profile": profile, "attachments": files})
            except DesktopGatewayError:
                if files:
                    raise DesktopGatewayError("Hermes WebUI already received attachments; reconcile before retrying", outcome_unknown=True) from None
                raise
            try:
                stream_id = _identifier(accepted.get("stream_id"))
            except DesktopGatewayError:
                raise DesktopGatewayError("Hermes WebUI did not confirm the submitted turn", outcome_unknown=True) from None
            if receipt is not None:
                self._record_stream(receipt, stream_id)
            result = self._reply(client, sid, stream_id, on_progress)
            if receipt is not None:
                try:
                    receipt.unlink(missing_ok=True)
                except OSError:
                    # This receipt can only address this operation's stream.
                    pass
            return result

    def _reply(self, client: httpx.Client, sid: str, stream_id: str,
               on_progress: Callable[[str], None] | None) -> SharedTurnResult:
        deadline = time.monotonic() + self.timeout
        tokens: list[str] = []
        published_chars = 0
        try:
            with client.stream("GET", "/api/chat/stream", params={"stream_id": stream_id}) as response:
                response.raise_for_status()
                event = ""
                frame: list[str] = []
                for line in response.iter_lines():
                    if time.monotonic() >= deadline:
                        break
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        frame.append(line[5:].removeprefix(" "))
                    elif not line:
                        if not frame or (event != "token" and event not in _COMPLETE_EVENTS):
                            frame.clear()
                            event = ""
                            continue
                        data = _object(json.loads("\n".join(frame)))
                        frame.clear()
                        if event == "token" and isinstance(data.get("text"), str):
                            chunk = data["text"]
                            tokens.append(chunk)
                            published_chars += len(chunk)
                            if on_progress and published_chars >= 64:
                                on_progress("".join(tokens))
                                published_chars = 0
                        elif event == "done":
                            result = _object(data.get("session"))
                            if result.get("session_id") != sid or data.get("status", "completed") != "completed":
                                raise DesktopGatewayError("Hermes WebUI completion did not match the bound turn", outcome_unknown=True)
                            messages = result.get("messages")
                            if not isinstance(messages, list):
                                break
                            for message in reversed(messages):
                                if not isinstance(message, dict) or message.get("role") == "user":
                                    break
                                text = message.get("content")
                                if message.get("role") == "assistant" and isinstance(text, str) and text.strip():
                                    return SharedTurnResult(sid, sid, "completed", text.strip())
                            break
                        elif event == "cancel":
                            return SharedTurnResult(sid, sid, "cancelled", "")
                        elif event in {"apperror", "error"}:
                            return SharedTurnResult(sid, sid, "failed", "", error_code="webui_turn_failed", error_message="Hermes WebUI reported a failed turn")
                        else:
                            break
                        event = ""
        except (httpx.HTTPError, OSError, ValueError, DesktopGatewayError):
            pass
        raise DesktopGatewayError("Hermes WebUI did not confirm the outcome of the submitted turn", outcome_unknown=True)

    def cancel_session(self, *, profile: str, stored_session_id: str, operation_id: str | None = None) -> str:
        sid = _identifier(stored_session_id)
        if operation_id is None:
            return "idle"
        try:
            stream_id = _identifier(self._receipt_path(profile, sid, operation_id).read_text(encoding="ascii"))
        except FileNotFoundError:
            return "idle"
        with closing(self._client(profile)) as client:
            session = self._session(client, profile, sid)
            if session.get("active_stream_id") != stream_id:
                return "idle"
            result = self._request(client, "GET", "/api/chat/cancel", params={"stream_id": stream_id}, mutation=True)
            return "requested" if result.get("cancelled") is True else "idle"

    def create_session(self, *, profile: str, idempotency_key: str) -> CreatedSessionResult:
        raise DesktopGatewayError("Create the session in Hermes WebUI before binding it in the Gateway")

    def compress_session(self, *, profile: str, stored_session_id: str) -> CompressionResult:
        raise DesktopGatewayError("Session compression is not enabled in this Hermes WebUI bridge")
