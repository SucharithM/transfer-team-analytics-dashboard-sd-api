"""Trusted offline asset loading, script registration, and CSP generation."""

from __future__ import annotations

import base64
from collections.abc import Iterable
import hashlib
import html
import json
from pathlib import Path
import re

PACKAGE_ROOT = Path(__file__).resolve().parent

# Explicit package-relative offline JavaScript assets in runtime execution order.
# Packaging parses this literal tuple without importing the dashboard.
SCRIPT_ASSETS: tuple[str, ...] = (
    "scripts/chart-runtime.js",
    "scripts/tooltips.js",
    "scripts/risk.js",
    "scripts/drilldowns.js",
    "scripts/navigation.js",
    "scripts/categories.js",
    "scripts/trends.js",
    "scripts/chart-data.js",
    "scripts/responsive.js",
    "scripts/observations.js",
    "scripts/print.js",
)

_SCRIPT_TAG_RE = re.compile(
    r"<script\b[^>]*>(.*?)</script(?=[\t\n\f\r />])[^>]*>",
    re.DOTALL | re.IGNORECASE,
)
_CLOSING_SCRIPT_RE = re.compile(r"</script(?=[\t\n\f\r />])", re.IGNORECASE)


def load_script_asset(
    rel_path: str,
    *,
    package_root: Path | None = None,
) -> str:
    """Load one explicitly registered UTF-8 JavaScript asset relative to the package."""
    if rel_path not in SCRIPT_ASSETS:
        raise ValueError(f"Unregistered dashboard script asset: {rel_path}")
    root = (package_root or PACKAGE_ROOT).resolve()
    asset_path = (root / rel_path).resolve()
    if not asset_path.is_relative_to(root):
        raise ValueError(f"Script asset escapes package root: {rel_path}")
    if not asset_path.is_file():
        raise FileNotFoundError(f"Missing required dashboard script asset: {rel_path}")
    content = asset_path.read_text(encoding="utf-8")
    if _CLOSING_SCRIPT_RE.search(content):
        raise ValueError(f"Script asset contains closing script tag: {rel_path}")
    return content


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

    def register_script_asset(
        self,
        rel_path: str,
        *,
        package_root: Path | None = None,
    ) -> str:
        body = load_script_asset(rel_path, package_root=package_root)
        return self.register_inline_script(body)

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
