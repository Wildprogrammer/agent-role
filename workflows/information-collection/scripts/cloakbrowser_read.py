"""Render one scoped public page with a locally provisioned CloakBrowser."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import math
import os
from pathlib import Path
import sys
from time import monotonic
from typing import get_args, get_origin, get_type_hints
from urllib.parse import urljoin, urlsplit

from routing import RouteImplementation, Scope, normalize_url


REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 5
MAX_TEXT_CHARS = 60_000


DEFAULT_HUMANIZE = True
DEFAULT_HUMAN_PRESET = "default"
VALID_HUMAN_PRESETS = {"default", "careful"}


class CollectionError(RuntimeError):
    pass


def _parse_human_config(raw: str | None) -> dict[str, object] | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CollectionError("Use a valid JSON object for --human-config.") from exc
    if not isinstance(parsed, dict):
        raise CollectionError("Use a JSON object for --human-config.")
    return parsed


def _is_finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_human_config(preset: str, overrides: dict[str, object] | None) -> None:
    try:
        from cloakbrowser.human.config import HumanConfigOverrides, resolve_config
    except ImportError:
        raise CollectionError(
            "The installed CloakBrowser runtime cannot validate humanization settings. "
            "Use a compatible runtime or run with --no-humanize and omit humanization overrides."
        ) from None

    field_types = get_type_hints(HumanConfigOverrides)
    for field, value in (overrides or {}).items():
        expected = field_types.get(field)
        if expected is None:
            raise CollectionError("Unknown field in --human-config.")
        if expected in (int, bool):
            valid = type(value) is expected
        elif expected is float:
            valid = _is_finite_number(value)
        elif get_origin(expected) is tuple and get_args(expected) == (float, float):
            valid = (
                isinstance(value, (list, tuple))
                and len(value) == 2
                and all(_is_finite_number(item) for item in value)
            )
        else:
            raise CollectionError(f"Unsupported configuration type for {field!r}.")
        if not valid:
            raise CollectionError(f"Invalid --human-config value for {field!r}.")

    try:
        resolve_config(preset, overrides)
    except (TypeError, ValueError):
        raise CollectionError("The installed CloakBrowser rejected the configuration.") from None


def _launch_installed_browser(
    *,
    humanize: bool = DEFAULT_HUMANIZE,
    human_preset: str = DEFAULT_HUMAN_PRESET,
    human_config: dict[str, object] | None = None,
):
    binary_path = Path(os.environ.get("CLOAKBROWSER_BINARY_PATH", ""))
    if not binary_path.is_absolute() or not binary_path.is_file():
        raise CollectionError("Set CLOAKBROWSER_BINARY_PATH to the installed executable.")
    if human_preset not in VALID_HUMAN_PRESETS:
        raise CollectionError("Use 'default' or 'careful' for --human-preset.")
    try:
        from cloakbrowser import launch
    except ImportError:
        raise CollectionError("The CloakBrowser Python runtime is unavailable.") from None
    options: dict[str, object] = {
        "headless": False,
        "stealth_args": False,
        "timeout": 10_000,
    }
    if humanize or human_config is not None or human_preset != DEFAULT_HUMAN_PRESET:
        _validate_human_config(human_preset, human_config)
        options.update(humanize=humanize, human_preset=human_preset)
    if human_config is not None:
        options["human_config"] = human_config
    return launch(**options)


def read_page(
    scope: Scope,
    url: str,
    selector: str = "body",
    *,
    humanize: bool = DEFAULT_HUMANIZE,
    human_preset: str = DEFAULT_HUMAN_PRESET,
    human_config: dict[str, object] | None = None,
) -> dict[str, object]:
    if urlsplit(url).username is not None or not scope.allows_candidate(url):
        raise CollectionError("The candidate URL is outside the approved scope.")
    current_url = normalize_url(url)
    if (
        humanize is DEFAULT_HUMANIZE
        and human_preset == DEFAULT_HUMAN_PRESET
        and human_config is None
    ):
        browser = _launch_installed_browser()
    else:
        browser = _launch_installed_browser(
            humanize=humanize,
            human_preset=human_preset,
            human_config=human_config,
        )
    try:
        from playwright.sync_api import Error as BrowserError

        context = browser.new_context(accept_downloads=False, service_workers="block")
        page = context.new_page()
        context.route("**/*", lambda route: route.abort())  # Other pages, including popups.
        context.route_web_socket("**/*", lambda socket: socket.close())
        deadline = monotonic() + 30
        document_requested = False
        redirect_location = None
        document_error = None

        def remaining_ms() -> int:
            return max(1, int((deadline - monotonic()) * 1000))

        def route_request(route) -> None:
            nonlocal document_requested, redirect_location, document_error
            request = route.request
            if (
                request.method not in {"GET", "HEAD"}
                or not request.url.startswith(("http://", "https://"))
                or not scope.allows_redirect(request.url)
            ):
                route.abort()
                return
            navigation = request.is_navigation_request()
            if navigation:
                if document_requested or request.frame != page.main_frame or (
                    normalize_url(request.url) != current_url
                ):
                    route.abort()
                    return
                document_requested = True
            try:
                response = route.fetch(max_redirects=0, timeout=min(10_000, remaining_ms()))
            except BrowserError:
                if navigation:
                    document_error = "The page request failed or timed out."
                route.abort()
                return

            try:
                if navigation and response.status in REDIRECT_CODES:
                    redirect_location = response.headers.get("location")
                    if not redirect_location:
                        document_error = "The redirect did not include a destination."
                    # The next explicit navigation validates scope before following it.
                    route.fulfill(status=200, content_type="text/html", body="<html></html>")
                elif navigation and response.headers.get("cf-mitigated", "").lower() == "challenge":
                    document_error = "The source requires access verification."
                    route.abort()
                elif navigation and not 200 <= response.status < 300:
                    document_error = f"The source did not return a readable page (HTTP {response.status})."
                    route.abort()
                elif response.status in REDIRECT_CODES:
                    route.abort()  # Resource redirects are separate from page redirects.
                else:
                    route.fulfill(response=response)
            finally:
                response.dispose()

        page.route("**/*", route_request)
        for hop in range(MAX_REDIRECTS + 1):
            document_requested = False
            redirect_location = None
            try:
                page.goto(current_url, wait_until="domcontentloaded", timeout=remaining_ms())
            except BrowserError:
                raise CollectionError(document_error or "The page did not load.") from None
            if document_error:
                raise CollectionError(document_error)
            if redirect_location is None:
                break
            target = urljoin(current_url, redirect_location)
            if urlsplit(target).username is not None or not scope.allows_redirect(target):
                raise CollectionError("The redirect is outside the approved scope.")
            if hop == MAX_REDIRECTS:
                raise CollectionError("The source exceeded the redirect limit.")
            current_url = normalize_url(target)

        try:
            text = page.locator(selector).first.inner_text(timeout=remaining_ms()).strip()
            title = page.title()
        except BrowserError:
            raise CollectionError("The requested content did not render.") from None
        if normalize_url(page.url) != current_url:
            raise CollectionError("The page changed its URL during collection.")
        if not text:
            raise CollectionError("The rendered page did not contain the requested text.")
        return {
            "implementation": RouteImplementation.CLOAKBROWSER.value,
            "url": normalize_url(url),
            "final_url": current_url,
            "collected_at": datetime.now(UTC).isoformat(),
            "title": title,
            "text": text[:MAX_TEXT_CHARS],
            "truncated": len(text) > MAX_TEXT_CHARS,
        }
    finally:
        browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Candidate HTTP(S) URL")
    parser.add_argument("--start-url", help="Approved start URL, if different from the candidate")
    parser.add_argument("--follow-same-domain", action="store_true")
    parser.add_argument("--selector", default="body", help="Optional content selector")
    parser.add_argument(
        "--no-humanize",
        dest="humanize",
        action="store_false",
        default=DEFAULT_HUMANIZE,
        help="Disable CloakBrowser humanize behavior (enabled by default)",
    )
    parser.add_argument(
        "--human-preset",
        choices=sorted(VALID_HUMAN_PRESETS),
        default=DEFAULT_HUMAN_PRESET,
        help="CloakBrowser humanize preset ('default' or 'careful')",
    )
    parser.add_argument(
        "--human-config",
        default=None,
        help="Optional JSON object overriding CloakBrowser human_config fields",
    )
    args = parser.parse_args()
    try:
        start_url = args.start_url or args.url
        if urlsplit(start_url).username is not None:
            raise CollectionError("Use a URL without embedded credentials.")
        human_config = _parse_human_config(args.human_config)
        result = read_page(
            Scope(start_url, args.follow_same_domain),
            args.url,
            args.selector,
            humanize=args.humanize,
            human_preset=args.human_preset,
            human_config=human_config,
        )
    except CollectionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except ValueError:
        print("Use a valid HTTP(S) URL within the approved scope.", file=sys.stderr)
        return 1
    except Exception:
        print("The browser runtime could not complete the collection.", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
