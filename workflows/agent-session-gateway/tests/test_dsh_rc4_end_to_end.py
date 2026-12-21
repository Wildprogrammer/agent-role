"""Opt-in bridge, binding and real DSH Web E2E with a loopback model."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import threading
import time
import zlib

import pytest

from agent_workflow_hub.xiaozhi_hermes_bridge.binding_store import BindingStore
from agent_workflow_hub.xiaozhi_hermes_bridge.contracts import BridgeAttachment, BridgeConfig
from agent_workflow_hub.xiaozhi_hermes_bridge.cli import _deepseek_gateway
from agent_workflow_hub.xiaozhi_hermes_bridge.shared_service import SharedConversationService


def test_rc4_bound_turn_with_binary_and_image(tmp_path):
    entry = os.environ.get("DSH_RC4_TEST_ENTRY")
    node = shutil.which("node")
    if not entry or not node:
        pytest.skip("Set DSH_RC4_TEST_ENTRY to the installed DSH 0.3.0-rc.4 CLI")
    manifest = Path(entry).parents[1] / "package.json"
    assert json.loads(manifest.read_text(encoding="utf-8"))["version"] == "0.3.0-rc.4"
    model_calls = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            if not self.path.endswith("/messages"):
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers["content-length"])))
            model_calls.append(payload)
            response = [
                {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "RC4 isolated reply"}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
                {"type": "message_stop"},
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in response:
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode("utf-8"))

        def log_message(self, _format, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as model:
        model_thread = threading.Thread(target=model.serve_forever, daemon=True)
        model_thread.start()
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith(("DSH_", "DEEPSEEK_", "NODE_OPTIONS"))
        }
        home = tmp_path / "home"
        environment.update(
            DSH_HOME=str(home),
            DEEPSEEK_BASE_URL=f"http://127.0.0.1:{model.server_port}/anthropic",
            DEEPSEEK_API_KEY="local-rc4-fixture-only",
        )
        process = subprocess.Popen(
            [node, entry, "web", "--host", "127.0.0.1", "--port", "0", "--no-open"],
            cwd=tmp_path,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            encoding="utf-8",
            errors="replace",
        )
        startup = []
        errors = []

        def drain():
            for line in process.stdout:
                match = re.search(r"dsh web: (http://127\.0\.0\.1:\d+)/\?token=([^\s&]+)", line)
                if match:
                    startup.append(match.groups())
                errors.extend(re.findall(r"\b(?:ERR_[A-Z_]+|MODULE_NOT_FOUND|EADDRINUSE)\b", line))

        threading.Thread(target=drain, daemon=True).start()
        try:
            deadline = time.monotonic() + 35
            while not startup and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            assert startup, (process.poll(), errors)
            origin, credential = startup[0]
            example = Path(__file__).parents[1] / "references" / "bridge-config.json.example"
            settings = json.loads(example.read_text(encoding="utf-8"))
            settings["dispatch_enabled"] = True
            settings["poll_interval_seconds"] = 1
            settings["deepseek_harness"].update(
                base_url=origin,
                dsh_home=str(home),
                dsh_cli_entry=entry,
                expected_version="0.3.0-rc.4",
                allowed_presets=["standard"],
            )
            config = BridgeConfig.from_mapping(settings)
            assert config.deepseek_harness is not None
            gateway = _deepseek_gateway(config, {config.deepseek_harness.launch_token_env: credential})
            assert gateway is not None
            destination = gateway.create_session(profile="standard", idempotency_key="rc4-e2e")
            store = BindingStore(tmp_path / "bindings.json")
            bridge = SharedConversationService(config, store, None, gateways={"deepseek-harness": gateway})
            binding = bridge.bind(device_id="test-xiaozhi", host="deepseek-harness", profile="standard",
                                  stored_session_id=destination.stored_session_id)
            before = store.path.read_bytes()

            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

            dimensions = struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)
            image = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", dimensions) + chunk(
                b"IDAT", zlib.compress((b"\0" + b"\x24\x60\xb0" * 64) * 64)
            ) + chunk(b"IEND", b"")
            attachments = []
            for name, media, kind, content in (
                ("bridge-note.txt", "text/plain", "text", b"DSH RC4 binary attachment fixture"),
                ("bridge-image.png", "image/png", "image", image),
            ):
                file = tmp_path / name
                file.write_bytes(content)
                attachments.append(BridgeAttachment(name, file, name, media, kind, len(content),
                                                    hashlib.sha256(content).hexdigest()))
            expected = {
                "device_id": binding.device_id,
                "confirmed": True,
                "expected_host": binding.host,
                "expected_profile": binding.profile,
                "expected_stored_session_id": binding.stored_session_id,
                "expected_revision": binding.revision,
            }
            text = bridge.send(text="RC4 fixture text-only", **expected)
            assert (text.status, text.text) == ("complete", "RC4 isolated reply"), text
            attached = bridge.send(text="RC4 fixture with attachments", attachments=tuple(attachments), **expected)
            assert (attached.status, attached.text) == ("complete", "RC4 isolated reply"), attached
            assert attached.stored_session_id == text.stored_session_id == binding.stored_session_id
            assert store.path.read_bytes() == before

            history = json.dumps(gateway._page(binding.stored_session_id, None), ensure_ascii=False)
            assert "bridge-note.txt" in history and "bridge-image.png" in history
            assert history.count("RC4 isolated reply") >= 2
            assert any("RC4 fixture text-only" in json.dumps(call["messages"]) for call in model_calls)
            attached_calls = [
                call for call in model_calls if "RC4 fixture with attachments" in json.dumps(call["messages"])
            ]
            assert any(
                block.get("type") == "image"
                for call in attached_calls
                for message in call["messages"]
                for block in message.get("content", [])
                if isinstance(block, dict)
            )
        finally:
            process.terminate()
            process.wait(timeout=8)
            model.shutdown()
            model_thread.join(timeout=5)
