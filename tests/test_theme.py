import re
import unittest
from pathlib import Path

from promptbase_exporter.formatting import format_records_as_html
from promptbase_exporter.theme import (
    PALETTES,
    SYSTEM_DARK,
    SYSTEM_LIGHT,
    SYSTEM_THEME,
    THEMES,
    theme_css,
)
from tests.contrast import contrast

SITE = Path(__file__).resolve().parent.parent / "site" / "index.html"


class PaletteTests(unittest.TestCase):
    def test_every_theme_is_readable_on_the_page_and_on_a_panel(self):
        minimums = {"text": 7.0, "muted": 4.5, "link": 4.5, "danger": 4.5, "field": 3.0}
        for theme, palette in PALETTES.items():
            for surface in ("bg", "panel"):
                for name, minimum in minimums.items():
                    with self.subTest(theme=theme, surface=surface, colour=name):
                        ratio = contrast(getattr(palette, name), getattr(palette, surface))
                        self.assertGreaterEqual(ratio, minimum)
            with self.subTest(theme=theme, colour="button"):
                self.assertGreaterEqual(contrast(palette.on_button, palette.button), 4.5)
                self.assertGreaterEqual(contrast(palette.mark, palette.button), 3.0)

    def test_the_system_theme_pairs_a_light_and_a_dark_palette(self):
        self.assertEqual(PALETTES[SYSTEM_LIGHT].scheme, "light")
        self.assertEqual(PALETTES[SYSTEM_DARK].scheme, "dark")
        self.assertEqual(THEMES[0], SYSTEM_THEME)
        self.assertNotIn(SYSTEM_THEME, PALETTES)

    def test_named_themes_are_written_only_where_they_can_be_chosen(self):
        self.assertEqual(theme_css().count("--bg:"), 2)
        css = theme_css(lambda name: f".{name}")
        self.assertEqual(css.count("--bg:"), 2 + len(PALETTES))
        for name in PALETTES:
            self.assertIn(f"\n.{name} {{ color-scheme:", css)


class CatalogThemeTests(unittest.TestCase):
    def test_the_catalog_offers_every_theme_and_styles_each(self):
        page = format_records_as_html([])
        menu = re.search(r'<select id="theme">(.*?)</select>', page)[1]
        self.assertEqual(re.findall(r"<option>(\w+)</option>", menu), list(THEMES))
        for name in PALETTES:
            self.assertIn(f':root[data-theme="{name}"] {{', page)

    def test_the_menu_stays_hidden_without_scripts(self):
        self.assertIn('<label class="theme" hidden>', format_records_as_html([]))


class SiteTests(unittest.TestCase):
    def test_the_landing_page_uses_the_system_palettes(self):
        names = {"ink": "text", "paper": "bg", "surface": "panel", "muted": "muted",
                 "rule": "line", "link": "link"}
        blocks = re.findall(r":root \{([^}]*--ink:[^}]*)\}", SITE.read_text(encoding="utf-8"))
        self.assertEqual(len(blocks), 2)
        for block, theme in zip(blocks, (SYSTEM_LIGHT, SYSTEM_DARK), strict=True):
            colours = dict(re.findall(r"--([\w-]+): (#\w{6});", block))
            for site_name, name in names.items():
                with self.subTest(theme=theme, colour=site_name):
                    self.assertEqual(colours[site_name], getattr(PALETTES[theme], name))


if __name__ == "__main__":
    unittest.main()
