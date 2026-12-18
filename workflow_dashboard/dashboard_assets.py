"""Trusted offline asset loading, script registration, and CSP generation."""

from __future__ import annotations

import base64
from collections.abc import Iterable
import hashlib
import html
import json
import re

_SCRIPT_TAG_RE = re.compile(
    r"<script\b[^>]*>(.*?)</script(?=[\t\n\f\r />])[^>]*>",
    re.DOTALL | re.IGNORECASE,
)


def json_for_script(value: object) -> str:
    """Serialize JSON without allowing source values to close a script tag."""
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def extract_script_bodies(markup: str) -> list[str]:
    """Extract inline script bodies matching browser-accepted closing script tags."""
    return _SCRIPT_TAG_RE.findall(markup)


def script_hash(body: str) -> str:
    """Hash one inline script body with browser line-ending normalization."""
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def content_security_policy(script_bodies: Iterable[str]) -> str:
    """Build the standalone report CSP with deterministic deduplicated script hashes."""
    hashes = list(dict.fromkeys(script_hash(body) for body in script_bodies))
    return (
        "default-src 'none'; script-src "
        + " ".join(hashes)
        + "; style-src 'unsafe-inline'; img-src data: blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'none'"
    )


def content_security_policy_for_markup(markup: str) -> str:
    """Build a CSP header value from script tags in a trusted markup fragment."""
    return content_security_policy(extract_script_bodies(markup))


class ScriptRegistry:
    """Explicit collector for approved script bodies emitted by a dashboard render."""

    def __init__(self) -> None:
        self._bodies: list[str] = []

    @property
    def bodies(self) -> tuple[str, ...]:
        return tuple(self._bodies)

    def register_body(self, body: str) -> str:
        self._bodies.append(body)
        return body

    def register_inline_script(self, body: str) -> str:
        self.register_body(body)
        return f"<script>{body}</script>"

    def register_json_script(self, script_id: str, payload: object) -> str:
        serialized = json_for_script(payload)
        self.register_body(serialized)
        return (
            f'<script type="application/json" '
            f'id="{html.escape(script_id, quote=True)}">{serialized}</script>'
        )

    def register_fragment(self, fragment: str) -> str:
        """Record script bodies from a trusted Plotly or application script fragment."""
        for body in extract_script_bodies(fragment):
            self.register_body(body)
        return fragment

    def policy(self) -> str:
        return content_security_policy(self._bodies)
