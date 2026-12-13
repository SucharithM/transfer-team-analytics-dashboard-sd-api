"""Read the shared values needed by renderers that cannot consume CSS directly."""

import colorsys
import re
from pathlib import Path


STYLESHEET = Path(__file__).with_name("styles.css").read_text(encoding="utf-8")
_css = re.sub(r"/\*.*?\*/", "", STYLESHEET, flags=re.DOTALL)
_root = re.search(r":root\s*\{([^}]+)\}", _css).group(1)
_TOKENS = dict(re.findall(r"--([\w-]+)\s*:\s*([^;]+);", _root))


def value(name: str, _seen: tuple[str, ...] = ()) -> str:
    """Resolve literal values and var(--token) aliases from the first :root block."""
    if name in _seen:
        raise ValueError(f"Circular theme reference: {' -> '.join((*_seen, name))}")
    if name not in _TOKENS:
        raise ValueError(f"Missing theme token: --{name}")
    return re.sub(
        r"var\(--([\w-]+)\)",
        lambda match: value(match[1], (*_seen, name)),
        _TOKENS[name],
    ).strip()


def number(name: str) -> float:
    """Plotly and native widgets need unitless numbers rather than CSS lengths."""
    return float(value(name))


def integers(name: str) -> tuple[int, ...]:
    """Read native padding pairs and workbook column widths."""
    return tuple(map(int, value(name).split()))


def margin(name: str) -> dict[str, int]:
    """Translate CSS margin order to Plotly's named sides."""
    return dict(zip(("t", "r", "b", "l"), integers(name), strict=True))


def excel_color(name: str) -> str:
    """Excel accepts RGB hex values without CSS's leading #."""
    color = value(name)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError(f"Workbook theme token --{name} must be a six-digit hex color")
    return color[1:].upper()


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError(f"Expected a six-digit hex color, got {color!r}")
    return (
        int(color[1:3], 16) / 255.0,
        int(color[3:5], 16) / 255.0,
        int(color[5:7], 16) / 255.0,
    )


def _hls_to_hex(hue: float, lightness: float, saturation: float) -> str:
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return (
        f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"
    )


def _contrast_against_white(color: str) -> float:
    rgb = _hex_to_rgb(color)
    luminance = sum(
        weight * (channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4)
        for weight, channel in zip((0.2126, 0.7152, 0.0722), rgb)
    )
    return 1.05 / (luminance + 0.05)


def _max_lightness_for_contrast(hue: float, saturation: float, min_contrast: float) -> float:
    low, high = 0.0, 1.0
    for _ in range(24):
        mid = (low + high) / 2.0
        if _contrast_against_white(_hls_to_hex(hue, mid, saturation)) >= min_contrast:
            low = mid
        else:
            high = mid
    return low


def generate_shades(
    base_color: str,
    count: int,
    *,
    min_white_contrast: float = 3.0,
) -> tuple[str, ...]:
    """Generate count WCAG-bounded tonal shades from darkest to lightest around base_color."""
    if count <= 0:
        return ()
    red, green, blue = _hex_to_rgb(base_color)
    if count == 1:
        return (base_color.lower(),)

    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    hue_degrees = hue * 360.0
    warm = hue_degrees < 120.0 or hue_degrees > 300.0
    spread = 0.45 + 0.55 * min(1.0, (count - 2) / 4.0)

    def _hue_sat(u: float) -> tuple[float, float]:
        if saturation < 0.15:
            return hue, saturation
        drift = (6.0 if warm else -6.0) * spread * u
        adjusted_hue = ((hue_degrees + drift) % 360.0) / 360.0
        lift = (0.06 if u < 0 else 0.04) * abs(u) * spread
        adjusted_sat = min(0.85, max(0.0, saturation + lift))
        return adjusted_hue, adjusted_sat

    base_contrast = _contrast_against_white(base_color)
    target_contrast = (
        min_white_contrast
        if base_contrast >= min_white_contrast
        else max(2.1, base_contrast * 0.88)
    )
    light_hue, light_sat = _hue_sat(1.0)
    max_safe_l = min(
        0.72,
        _max_lightness_for_contrast(light_hue, light_sat, target_contrast),
    )
    min_safe_l = max(0.22, lightness - 0.24)
    half_span = (max_safe_l - min_safe_l) * 0.5 * spread
    low_l = max(min_safe_l, min(lightness - half_span, max_safe_l - 2.0 * half_span))
    high_l = min(max_safe_l, low_l + 2.0 * half_span)

    shades: list[str] = []
    for index in range(count):
        t = index / (count - 1)
        u = (t - 0.5) * 2.0
        step_hue, step_sat = _hue_sat(u)
        step_l = low_l + (high_l - low_l) * t
        step_l = min(step_l, _max_lightness_for_contrast(step_hue, step_sat, target_contrast))
        shades.append(_hls_to_hex(step_hue, step_l, step_sat))
    return tuple(shades)
