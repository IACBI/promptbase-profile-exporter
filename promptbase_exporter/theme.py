"""Colour themes shared by every HTML page the exporter produces.

The web UI, the HTML catalog, and the ``pb-history`` reports take their colours from
the palettes here, so a theme looks the same wherever it is used. The contrast of each
palette is checked by ``tests/test_theme.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Palette:
    """One theme. Every field but ``scheme`` becomes a CSS custom property."""

    scheme: str
    bg: str
    panel: str
    text: str
    muted: str
    line: str
    field: str
    link: str
    button: str
    on_button: str
    mark: str
    danger: str

    def css(self) -> str:
        properties = "".join(
            f" --{item.name.replace('_', '-')}: {getattr(self, item.name)};"
            for item in fields(self)
            if item.name != "scheme"
        )
        return f"color-scheme: {self.scheme};{properties}"


PALETTES: dict[str, Palette] = {
    "daylight": Palette(
        scheme="light", bg="#f6f7f4", panel="#ffffff", text="#1b2a41", muted="#56627a",
        line="#d9dde4", field="#7b879b", link="#0b6e78", button="#1b2a41",
        on_button="#ffffff", mark="#f2d649", danger="#a8322f",
    ),
    "sage": Palette(
        scheme="light", bg="#e9eee6", panel="#f8faf5", text="#24332a", muted="#526257",
        line="#cfd9cc", field="#73857a", link="#28664a", button="#2f6b4c",
        on_button="#ffffff", mark="#dcea9c", danger="#9c372f",
    ),
    "midnight": Palette(
        scheme="dark", bg="#101b30", panel="#17243d", text="#e6eaf0", muted="#a3afc2",
        line="#2c3b57", field="#7486a6", link="#6fd3da", button="#f2d649",
        on_button="#1b2a41", mark="#1b2a41", danger="#ff9b93",
    ),
    "graphite": Palette(
        scheme="dark", bg="#1b1c1e", panel="#242629", text="#e2e3e1", muted="#a9acac",
        line="#3a3d41", field="#7c8187", link="#9cc3ea", button="#9cc3ea",
        on_button="#14202c", mark="#14202c", danger="#f2a09a",
    ),
    "lamplight": Palette(
        scheme="dark", bg="#1f1815", panel="#2a211c", text="#eee1d3", muted="#bfab99",
        line="#453629", field="#92795f", link="#e9b06c", button="#e3a458",
        on_button="#2a1a0c", mark="#2a1a0c", danger="#f59c86",
    ),
}

# Follows the light or dark setting of the reader's system.
SYSTEM_THEME = "system"
THEMES = (SYSTEM_THEME, *PALETTES)
SYSTEM_LIGHT = "daylight"
SYSTEM_DARK = "midnight"

FONT_STACK = (
    'system-ui, -apple-system, "Segoe UI", Roboto, Ubuntu, "DejaVu Sans", sans-serif'
)
MONO_STACK = (
    'ui-monospace, "Cascadia Code", "SF Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace'
)


def theme_css(selector: Callable[[str], str] | None = None) -> str:
    """The palettes as CSS: the system pair, then each named theme.

    ``selector`` gives the selector under which a named theme applies. Without it the
    page only follows the system.
    """
    rules = [
        f":root {{ {PALETTES[SYSTEM_LIGHT].css()} }}",
        f"@media (prefers-color-scheme: dark) {{ :root {{ {PALETTES[SYSTEM_DARK].css()} }} }}",
    ]
    if selector is not None:
        rules += [f"{selector(name)} {{ {palette.css()} }}" for name, palette in PALETTES.items()]
    return "\n".join(rules) + "\n"
