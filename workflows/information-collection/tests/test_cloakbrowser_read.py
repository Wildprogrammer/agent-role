from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from threading import Thread
from types import SimpleNamespace
from typing import TypedDict

import pytest


SCRIPTS_DIRECTORY = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIRECTORY))

import cloakbrowser_read
from routing import Scope


@pytest.fixture
def source():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path in {"/start", "/outside"}:
                self.send_response(302)
                target = "/article"
                if self.path == "/outside":
                    target = f"http://localhost:{self.server.server_port}/must-not-be-requested"
                self.send_header("Location", target)
                self.end_headers()
                return
            self.send_response(403 if self.path == "/denied" else 200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            if self.path == "/challenge":
                self.send_header("cf-mitigated", "challenge")
            self.end_headers()
            if self.path == "/article":
                self.wfile.write(b"""<title>Public article</title><script>
                    fetch('/write', {method: 'POST'}).catch(() => {});
                    fetch('/data').then(res => res.text()).then(text => {
                        const article = document.createElement('main');
                        article.textContent = text;
                        document.body.append(article);
                    });
                    </script><body></body>""")
            else:
                self.wfile.write(b"Public page text")

        def do_POST(self):
            requests.append(self.path)
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def test_missing_local_binary_stops_without_installing(monkeypatch):
    monkeypatch.delenv("CLOAKBROWSER_BINARY_PATH", raising=False)
    with pytest.raises(cloakbrowser_read.CollectionError, match="CLOAKBROWSER_BINARY_PATH"):
        cloakbrowser_read._launch_installed_browser()


@pytest.fixture
def cloakbrowser_launch_double(monkeypatch, tmp_path):
    class ConfigOverrides(TypedDict, total=False):
        scalar: float
        count: int
        enabled: bool
        pair: tuple[float, float]

    launches = []

    def launch(**options):
        launches.append(options)
        return options

    binary_path = tmp_path / "chrome.exe"
    binary_path.touch()
    monkeypatch.setenv("CLOAKBROWSER_BINARY_PATH", str(binary_path))
    monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch=launch))
    config = SimpleNamespace(HumanConfigOverrides=ConfigOverrides, resolve_config=lambda *_: None)
    monkeypatch.setitem(sys.modules, "cloakbrowser.human.config", config)
    return launches, config


def test_launch_uses_the_cloakbrowser_wrapper_in_headed_mode(cloakbrowser_launch_double):
    assert cloakbrowser_read._launch_installed_browser() == {
        "headless": False,
        "stealth_args": False,
        "timeout": 10_000,
        "humanize": True,
        "human_preset": "default",
    }

    assert cloakbrowser_read._launch_installed_browser(
        humanize=True,
        human_preset="careful",
        human_config={"scalar": 1},
    ) == {
        "headless": False,
        "stealth_args": False,
        "timeout": 10_000,
        "humanize": True,
        "human_preset": "careful",
        "human_config": {"scalar": 1},
    }


def test_opt_out_uses_legacy_launcher_without_humanization_support(cloakbrowser_launch_double, monkeypatch):
    launches = []

    def launch(*, headless, stealth_args, timeout):
        launches.append((headless, stealth_args, timeout))
        return "legacy browser"

    monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch=launch))
    monkeypatch.setitem(sys.modules, "cloakbrowser.human.config", None)

    with pytest.raises(cloakbrowser_read.CollectionError, match="--no-humanize"):
        cloakbrowser_read._launch_installed_browser()
    assert launches == []

    assert cloakbrowser_read._launch_installed_browser(humanize=False) == "legacy browser"
    assert launches == [(False, False, 10_000)]


@pytest.mark.parametrize(
    "overrides",
    [
        {"unknown": 1},
        {"scalar": "invalid"},
        {"scalar": float("inf")},
        {"count": True},
        {"enabled": 1},
        {"pair": [1.0]},
    ],
)
def test_rejects_invalid_config_before_browser_launch(cloakbrowser_launch_double, overrides):
    launches, _ = cloakbrowser_launch_double
    with pytest.raises(cloakbrowser_read.CollectionError, match="--human-config"):
        cloakbrowser_read._launch_installed_browser(human_config=overrides)
    assert launches == []


def test_rejects_upstream_config_error_before_browser_launch(cloakbrowser_launch_double):
    launches, config = cloakbrowser_launch_double

    def reject_config(*_):
        raise ValueError("unsupported preset")

    config.resolve_config = reject_config
    with pytest.raises(cloakbrowser_read.CollectionError, match="rejected the configuration"):
        cloakbrowser_read._launch_installed_browser()
    assert launches == []


def test_parse_human_config_validates_json_object():
    assert cloakbrowser_read._parse_human_config(None) is None
    assert cloakbrowser_read._parse_human_config('{"typing_delay": 180}') == {"typing_delay": 180}
    with pytest.raises(cloakbrowser_read.CollectionError, match="valid JSON"):
        cloakbrowser_read._parse_human_config("{invalid")
    with pytest.raises(cloakbrowser_read.CollectionError, match="JSON object"):
        cloakbrowser_read._parse_human_config("[1, 2]")


def test_scoped_navigation_and_rendering_with_chromium(source, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    base_url, requests = source
    with playwright.sync_playwright() as runtime:
        if not Path(runtime.chromium.executable_path).is_file():
            pytest.skip("A local Playwright Chromium executable is unavailable")
        monkeypatch.setattr(
            cloakbrowser_read, "_launch_installed_browser",
            lambda: runtime.chromium.launch(executable_path=runtime.chromium.executable_path),
        )
        start = base_url + "/start"
        result = cloakbrowser_read.read_page(Scope(start), start, "main")
        assert result["final_url"] == base_url + "/article"
        assert result["title"] == "Public article"
        assert result["text"] == "Public page text"
        assert "/write" not in requests

        outside = base_url + "/outside"
        with pytest.raises(cloakbrowser_read.CollectionError, match="redirect.*outside"):
            cloakbrowser_read.read_page(Scope(outside), outside)
        assert "/must-not-be-requested" not in requests

        denied = base_url + "/denied"
        with pytest.raises(cloakbrowser_read.CollectionError, match="HTTP 403"):
            cloakbrowser_read.read_page(Scope(denied), denied)

        challenge = base_url + "/challenge"
        with pytest.raises(cloakbrowser_read.CollectionError, match="access verification"):
            cloakbrowser_read.read_page(Scope(challenge), challenge)
