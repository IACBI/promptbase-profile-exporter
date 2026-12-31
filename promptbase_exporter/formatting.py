from __future__ import annotations

import contextlib
import csv
import html
import io
import json
import os
import re
import shutil
import stat
import sys
import uuid
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from .console import printable
from .models import EXTRA_FIELDS, ITEM_TYPE_PLURALS, ITEM_TYPES, PromptRecord, ms_to_iso_or_none
from .theme import FONT_STACK, THEMES, theme_css

EXPORT_FORMATS = ("txt", "markdown", "json", "csv", "html", "ndjson")
SORT_OPTIONS = (
    "newest",
    "oldest",
    "title",
    "price",
    "views",
    "sales",
    "downloads",
    "favorites",
    "rating",
)
# CSV column order; must list exactly the keys record_to_dict produces.
RECORD_FIELDS = (
    "title",
    "description",
    "slug",
    "url",
    "type",
    "domain",
    "created",
    "created_iso",
    "price",
    "discount",
    "views",
    "sales",
    "downloads",
    "favorites",
    "rating",
    "reviews",
)
# The output columns behind each extra field, in the order they are written.
EXTRA_FIELD_COLUMNS = {
    "tags": ("tags",),
    "engine": ("engine",),
    "nsfw": ("nsfw",),
    "featured": ("featured",),
    "updated": ("updated", "updated_iso"),
    "last_sale": ("last_sale", "last_sale_iso"),
    "unique_sales": ("unique_sales",),
}
assert tuple(EXTRA_FIELD_COLUMNS) == EXTRA_FIELDS  # noqa: S101 - import-time table check
FORMAT_EXTENSIONS = {
    "txt": "txt",
    "markdown": "md",
    "json": "json",
    "csv": "csv",
    "html": "html",
    "ndjson": "ndjson",
}
# Characters that str.splitlines() (and many line readers) treat as a line
# break although JSON leaves them raw inside a string. An NDJSON record must
# stay on one physical line, so these are written as \u escapes.
_NDJSON_LINE_BREAKS = {
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
    "\u0085": "\\u0085",
}
# Spreadsheet apps evaluate a cell that starts with one of these as a formula
# (CSV/formula injection). --csv-safe prefixes such text cells with "'".
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
# Where the system's list separator is ";", Excel splits our comma CSV on ";" and at the
# line breaks inside a quoted cell, so a cell can also start after one of those, past any
# space or quote. The formula character is optional only to keep the match linear: a run
# that leads to none is consumed once instead of being retried from each of its characters.
_CSV_INNER_CELL_START = re.compile(r"""([;\r\n][\s"']*)([=+\-@])?""")
# A --csv-safe CSV starts with a UTF-8 byte order mark so Excel, the target of
# that mode, opens it as UTF-8. It is not a safe-mode marker: any tool may save
# a CSV with a BOM, so readers strip it from every CSV and learn about safe
# mode only from the caller (--csv-safe).
UTF8_BOM = "\ufeff"
# The HTML export embeds the full records as JSON in this element so the
# catalog can be loaded back for --compare/--update-file.
HTML_DATA_ELEMENT_ID = "promptbase-catalog-data"
_HTML_DATA_START = f'<script type="application/json" id="{HTML_DATA_ELEMENT_ID}">'


def parse_csv_option(value: str | None) -> set[str]:
    if not value:
        return set()
    return {part.strip().lower() for part in value.split(",") if part.strip()}


def parse_extra_fields(value: str | None) -> tuple[str, ...]:
    """Parse a comma-separated ``--extra-fields`` value into canonical order.

    ``all`` selects every extra field; ``-`` and ``_`` are interchangeable.
    """
    requested = {name.replace("-", "_") for name in parse_csv_option(value)}
    if "all" in requested:
        return EXTRA_FIELDS
    unknown = sorted(requested - set(EXTRA_FIELDS))
    if unknown:
        raise ValueError(
            f"unknown extra field(s): {', '.join(unknown)}. "
            f"Use all or any of: {', '.join(EXTRA_FIELDS)}"
        )
    return tuple(name for name in EXTRA_FIELDS if name in requested)


def filter_records(records: list[PromptRecord], mode: str) -> list[PromptRecord]:
    if mode == "all":
        return list(records)
    if mode == "text":
        return [record for record in records if record.is_text]
    if mode == "image":
        return [record for record in records if record.is_image]
    raise ValueError(f"Unsupported mode: {mode}")


def filter_records_by_metadata(
    records: list[PromptRecord],
    *,
    domains: set[str] | None = None,
    prompt_types: set[str] | None = None,
    free_only: bool = False,
    paid_only: bool = False,
    min_price: float | None = None,
    max_price: float | None = None,
    since_created: int | None = None,
    until_created: int | None = None,
    min_sales: int | None = None,
    min_rating: float | None = None,
) -> list[PromptRecord]:
    filtered = list(records)
    if domains:
        filtered = [record for record in filtered if record.domain.lower() in domains]
    if prompt_types:
        filtered = [
            record for record in filtered if record.prompt_type.lower() in prompt_types
        ]
    if free_only:
        filtered = [record for record in filtered if record.is_free]
    if paid_only:
        filtered = [record for record in filtered if not record.is_free]
    if min_price is not None:
        filtered = [record for record in filtered if record.price >= min_price]
    if max_price is not None:
        filtered = [record for record in filtered if record.price <= max_price]
    if since_created is not None:
        filtered = [record for record in filtered if record.created >= since_created]
    if until_created is not None:
        filtered = [record for record in filtered if record.created <= until_created]
    if min_sales is not None:
        filtered = [record for record in filtered if record.sales >= min_sales]
    if min_rating is not None:
        filtered = [record for record in filtered if record.rating >= min_rating]
    return filtered


def sort_records(records: list[PromptRecord], sort_by: str) -> list[PromptRecord]:
    if sort_by == "newest":
        return sorted(records, key=lambda record: (record.created, record.slug), reverse=True)
    if sort_by == "oldest":
        return sorted(records, key=lambda record: (record.created, record.slug))
    if sort_by == "title":
        return sorted(records, key=lambda record: record.title.casefold())
    if sort_by == "price":
        return sorted(records, key=lambda record: (record.price, record.created), reverse=True)
    if sort_by in {"views", "sales", "downloads", "favorites", "rating"}:
        return sorted(
            records,
            key=lambda record: (getattr(record, sort_by), record.created),
            reverse=True,
        )
    raise ValueError(f"Unsupported sort option: {sort_by}")


def format_records_as_text(records: list[PromptRecord]) -> str:
    parts: list[str] = []
    for index, record in enumerate(records, 1):
        description = record.description.replace("\r\n", "\n").replace("\r", "\n")
        parts.append(
            f"{index}.\n"
            f"Title: {_single_line(record.title)}\n"
            f"Description:\n"
            f"{description.strip()}\n"
        )
    return "\n".join(parts)


def markdown_heading(item_type: str) -> str:
    """The first line of a Markdown catalog of ``item_type``."""
    return f"# PromptBase {item_type.capitalize()} Export"


# The only title line a Markdown catalog may carry before its first record.
MARKDOWN_HEADINGS = frozenset(markdown_heading(item_type) for item_type in ITEM_TYPES)


def format_records_as_markdown(
    records: list[PromptRecord],
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> str:
    parts = [markdown_heading(item_type), ""]
    for index, record in enumerate(records, 1):
        description = record.description.replace("\r\n", "\n").replace("\r", "\n")
        parts.extend(
            [
                f"## {index}. {_single_line(record.title)}",
                "",
                f"- URL: {record.url}",
                # Empty stays empty: a placeholder word would be ambiguous with
                # a real value of the same spelling when the catalog is diffed.
                f"- Domain: {_single_line(record.domain)}".rstrip(),
                f"- Type: {_single_line(record.prompt_type)}".rstrip(),
                f"- Price: {record.price:g}",
                f"- Created: {record.created_iso or 'unknown'}",
                f"- Views: {record.views}",
                f"- Sales: {record.sales}",
                *_markdown_extra_lines(record, extra_fields),
                "",
                description.strip(),
                "",
            ]
        )
    return "\n".join(parts).rstrip() + "\n"


def _markdown_extra_lines(record: PromptRecord, extra_fields: Sequence[str]) -> list[str]:
    if not extra_fields:
        return []
    values = record_to_dict(record, extra_fields)
    labels = {
        "tags": "Tags",
        "engine": "Engine",
        "nsfw": "NSFW",
        "featured": "Featured",
        "updated_iso": "Updated",
        "last_sale_iso": "Last sale",
        "unique_sales": "Unique sales",
    }
    lines = []
    for key, label in labels.items():
        if key in values:
            # Empty stays empty, like Domain and Type above.
            lines.append(f"- {label}: {_single_line(_cell_text(values[key]))}".rstrip())
    return lines


# The last two are where GitHub would start a link from bare text: "://" and "www.".
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]<>&|~!#]|:(?=//)|(?<=\bwww)\.)", re.IGNORECASE)


def escape_markdown(text: object) -> str:
    """Remote text made safe for one Markdown line or table cell.

    Whitespace, newlines included, collapses to single spaces, so a title cannot
    start a heading or a new block. Backslash-escaping ``<`` and ``&`` keeps it from
    becoming raw HTML (``<!--`` would hide everything after it on GitHub), and the
    brackets keep it from becoming a link, in renderers that allow either. A bare web
    address is escaped too, but a renderer may still link it, and GitHub links an e-mail
    address or a mention however it is escaped; such a link shows its real target.
    """
    return _MARKDOWN_SPECIAL.sub(r"\\\1", printable(text))


def _cell_text(value: object) -> str:
    """Plain text for a record value: lists joined, booleans as true/false, None empty."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


# A description can be longer than the csv module's default 128 KiB field limit, and
# every CSV the exporter writes must read back. The limit is process-wide; 2**31 - 1
# because it is a C long, which is 32 bits on Windows.
csv.field_size_limit(max(csv.field_size_limit(), 2**31 - 1))


def csv_rows(text: str) -> Iterator[dict[str, str]]:
    """The rows of a CSV catalog, without a leading BOM (Excel adds one).

    A malformed file raises ValueError, as every other catalog reader does, and so does
    one without a ``title`` column, which every version of the exporter has written.
    ``strict`` is what refuses a quoted cell that never ends, as in a truncated file.
    """
    # Without the BOM stripped, the first column name would read as "\ufefftitle".
    reader = csv.DictReader(io.StringIO(text.removeprefix(UTF8_BOM)), strict=True)
    try:
        if reader.fieldnames and "title" not in reader.fieldnames:
            raise ValueError(
                "the CSV header has no title column, so this is not a PromptBase catalog, "
                "or it was saved with a separator other than a comma"
            )
        if len(set(reader.fieldnames or ())) != len(reader.fieldnames or ()):
            raise ValueError("the CSV header names a column twice")
        for row in reader:
            if None in row:
                # DictReader files the surplus of a row longer than the header
                # under None; it belongs to no column, so the row is malformed.
                raise ValueError(f"CSV line {reader.line_num} has more fields than the header")
            yield row
    except csv.Error as exc:
        raise ValueError(f"CSV line {reader.line_num}: {exc}") from None


def _single_line(value: str) -> str:
    # TXT and Markdown keep the title and the metadata fields on one line; an embedded
    # line break would split the record and break both validation and diff parsing.
    return " ".join(value.split())


def record_to_dict(
    record: PromptRecord,
    extra_fields: Sequence[str] = (),
) -> dict[str, object]:
    data: dict[str, object] = {
        "title": record.title,
        "description": record.description,
        "slug": record.slug,
        "url": record.url,
        "type": record.prompt_type,
        "domain": record.domain,
        "created": record.created,
        "created_iso": record.created_iso,
        "price": record.price,
        "discount": record.discount,
        "views": record.views,
        "sales": record.sales,
        "downloads": record.downloads,
        "favorites": record.favorites,
        "rating": record.rating,
        "reviews": record.reviews,
    }
    if record.item_type != "prompt":
        # A prompt catalog keeps its original columns; the other kinds say
        # what they are, since their slugs are only unique within a kind.
        data["item_type"] = record.item_type
    if extra_fields:
        for name in EXTRA_FIELDS:  # canonical order, whatever order was requested
            if name in extra_fields:
                data.update(_extra_values(record, name))
    return data


def _extra_values(record: PromptRecord, name: str) -> dict[str, object]:
    if name == "tags":
        return {"tags": list(record.tags)}
    if name == "updated":
        return {"updated": record.updated, "updated_iso": ms_to_iso_or_none(record.updated)}
    if name == "last_sale":
        return {
            "last_sale": record.last_sale,
            "last_sale_iso": ms_to_iso_or_none(record.last_sale),
        }
    return {name: getattr(record, name)}  # engine, nsfw, featured, unique_sales


def format_records_as_json(
    records: list[PromptRecord],
    extra_fields: Sequence[str] = (),
) -> str:
    data = [record_to_dict(record, extra_fields) for record in records]
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def format_records_as_ndjson(
    records: list[PromptRecord],
    extra_fields: Sequence[str] = (),
) -> str:
    """One compact JSON object per line (newline-delimited JSON), no enclosing array.

    Unlike a JSON array it can be read and written one record at a time, which
    suits ``jq -c``, ``pandas.read_json(lines=True)``, and warehouse loaders.
    """
    lines = []
    for record in records:
        line = json.dumps(
            record_to_dict(record, extra_fields), ensure_ascii=False, separators=(",", ":")
        )
        for character, escape in _NDJSON_LINE_BREAKS.items():
            line = line.replace(character, escape)
        lines.append(line + "\n")
    return "".join(lines)


def load_ndjson_catalog_data(text: str, *, strict: bool = False) -> list[object]:
    """Parse NDJSON text into its records; blank lines are ignored.

    Splits on newline characters only, never ``splitlines()``. A line that is not valid
    JSON raises ValueError naming the line; one that is valid but not an object
    does too when ``strict`` is set, and is skipped otherwise.
    """
    records: list[object] = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"line {number} is not valid JSON: {exc}") from exc
        if isinstance(item, dict):
            records.append(item)
        elif strict:
            raise ValueError(f"line {number} is not a record")
    return records


def format_records_as_csv(
    records: list[PromptRecord],
    *,
    safe: bool = False,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> str:
    columns = RECORD_FIELDS + (() if item_type == "prompt" else ("item_type",)) + tuple(
        column
        for name in EXTRA_FIELDS
        if name in extra_fields
        for column in EXTRA_FIELD_COLUMNS[name]
    )
    rows = [_csv_row(record_to_dict(record, extra_fields)) for record in records]
    if safe:
        rows = [
            {key: csv_escape_formula(value) for key, value in row.items()} for row in rows
        ]
    text = _csv_lines(columns, rows)
    return UTF8_BOM + text if safe else text


def _csv_lines(columns: Sequence[str], rows: Sequence[dict[str, object]]) -> str:
    """Rows as CSV text with ``\\n`` between them.

    The writer quotes a cell only if it holds a character of its line terminator, and
    some Python versions (3.10, 3.11, 3.13) do not otherwise quote a bare ``\\r``, which a
    reader then takes as the end of the row. So each row is written with ``\\r\\n``, which
    quotes both, and the terminator is swapped for ``\\n`` afterwards; a line break inside
    a quoted cell is left alone.
    """
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\r\n")
    lines: list[str] = []
    for row in (None, *rows):
        buffer.seek(0)
        buffer.truncate()
        if row is None:
            writer.writeheader()
        else:
            writer.writerow(row)
        lines.append(buffer.getvalue().removesuffix("\r\n"))
    return "\n".join(lines) + "\n"


def _csv_row(row: dict[str, object]) -> dict[str, object]:
    """Flatten the values a CSV cell cannot hold as-is (lists, booleans, None)."""
    return {
        key: _csv_list_cell(value)
        if isinstance(value, (list, tuple))
        else _cell_text(value)
        if isinstance(value, bool) or value is None
        else value
        for key, value in row.items()
    }


def _csv_list_cell(values: Sequence[object]) -> str:
    """Tags as ``a, b, c``, or as a JSON array if a tag contains a comma.

    The joined form is easy to read and to split, but a comma inside a tag
    would make it ambiguous. JSON text (which a reader recognises by its
    brackets) keeps such a cell exactly reversible.
    """
    joined = _cell_text(list(values))
    # A reader takes a [..] cell for the JSON form, so a lone tag "[a]" needs it too.
    looks_like_json = joined.strip().startswith("[") and joined.strip().endswith("]")
    if looks_like_json or any("," in str(value) for value in values):
        return json.dumps([str(value) for value in values], ensure_ascii=False)
    return joined


def csv_escape_formula(value: object) -> object:
    """Neutralise what a spreadsheet would run as a formula in a text cell with ``'``.

    The apostrophe goes in front of the cell, and in front of a formula character that
    follows a ``;`` or a line break inside it.

    Only strings are touched: numeric cells such as prices are written by the
    exporter itself and cannot carry a formula. A value that already starts
    with apostrophes before a formula character gets one more, so the escape
    stays reversible for text that genuinely begins with ``'=``.
    """
    if not isinstance(value, str):
        return value
    value = _CSV_INNER_CELL_START.sub(
        lambda match: f"{match[1]}'{match[2]}" if match[2] else match[0], value
    )
    if value.lstrip("'").startswith(CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def csv_unescape_formula(value: str) -> str:
    """Reverse :func:`csv_escape_formula` for a value known to be escaped."""
    if value.startswith("'") and value.lstrip("'").startswith(CSV_FORMULA_PREFIXES):
        value = value[1:]
    return _CSV_INNER_CELL_START.sub(
        lambda match: match[1].removesuffix("'") + match[2] if match[2] else match[0], value
    )


_HTML_PAGE_STYLE = """
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scroll-padding-top: 7.5rem; }
body { margin: 0; background: var(--bg); color: var(--text); font: 1rem/1.6 var(--sans); }
main { max-width: 56rem; margin: 0 auto; padding: 1.5rem 1.25rem 3rem; }
h1 { margin: 0; font-size: 1.625rem; line-height: 1.25; letter-spacing: -0.015em; }
a { color: var(--link); text-underline-offset: 0.18em; }
:focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }
.top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 0.75rem 1.5rem; }
.theme { display: flex; align-items: center; gap: 0.6rem; color: var(--muted); }
.theme[hidden] { display: none; }
.tools { position: sticky; top: 0; z-index: 1; display: flex; flex-wrap: wrap;
  align-items: center; gap: 0.5rem 1rem; padding: 1rem 0; background: var(--bg); }
.summary { margin: 0; color: var(--muted); font-variant-numeric: tabular-nums; }
input[type=search] { flex: 1 1 16rem; min-width: 0; }
input, select { min-height: 2.75rem; padding: 0.5rem 0.75rem; font: inherit;
  color: var(--text); background: var(--panel); border: 1px solid var(--field);
  border-radius: 7px; }
::placeholder { color: var(--muted); opacity: 1; }
ol { list-style: none; margin: 0; padding: 0; background: var(--panel);
  border: 1px solid var(--line); border-radius: 12px; }
.prompt { padding: 1.5rem; border-bottom: 1px solid var(--line); overflow-wrap: anywhere;
  content-visibility: auto; contain-intrinsic-size: auto 20rem; }
/* Not list items: with content-visibility, their counters make layout time quadratic. */
.prompt:not([hidden]) { display: block; }
.prompt:last-child { border-bottom: 0; }
.prompt h2 { margin: 0; font-size: 1.1875rem; line-height: 1.35; }
.facts { margin: 0.3rem 0 0.85rem; color: var(--muted); font-size: 0.875rem; }
.description { max-width: 72ch; white-space: pre-wrap; }
@media (max-width: 40rem) { main { padding: 1rem 0.75rem 2rem; }
  .prompt { padding: 1.15rem 1rem; } }
@media print { .tools input, .theme { display: none; } .tools { position: static; }
  .prompt { content-visibility: visible; } }
"""
_HTML_STYLE = (
    theme_css(lambda name: f':root[data-theme="{name}"]')
    + f":root {{ --sans: {FONT_STACK}; }}"
    + _HTML_PAGE_STYLE
)

# Plain DOM filtering over already-rendered, already-escaped markup: no record
# data is ever inserted as HTML, so a hostile description cannot inject script.
# It runs in the head so a remembered theme applies before the page is first painted.
_HTML_SCRIPT = """
(function () {
  var root = document.documentElement;
  var key = "promptbase-exporter-theme";
  var saved = null;
  // Storage can be refused, for example for a page opened from disk.
  try { saved = localStorage.getItem(key); } catch (error) {}
  if (saved) { root.setAttribute("data-theme", saved); }

  document.addEventListener("DOMContentLoaded", function () {
    var theme = document.getElementById("theme");
    theme.parentNode.hidden = false;
    if (saved) { theme.value = saved; }
    if (theme.selectedIndex < 0) { theme.value = "system"; }
    theme.addEventListener("change", function () {
      root.setAttribute("data-theme", theme.value);
      try { localStorage.setItem(key, theme.value); } catch (error) {}
    });

    var box = document.getElementById("filter");
    var summary = document.getElementById("summary");
    var noun = summary.getAttribute("data-noun");
    var items = Array.prototype.slice.call(document.querySelectorAll("li.prompt"));
    var list = document.getElementById("prompts");
    var total = items.length;
    var texts = null;
    box.hidden = false;
    function filter() {
      var needle = box.value.trim().toLowerCase();
      var shown = 0;
      texts = texts || items.map(function (item) {
        var parts = Array.prototype.slice.call(item.firstElementChild.children);
        return parts.map(function (part) { return part.textContent; }).join("\\n").toLowerCase();
      });
      items.forEach(function (item, index) {
        var hit = !needle || texts[index].indexOf(needle) !== -1;
        if (item.hidden === hit) { item.hidden = !hit; }
        if (hit) { shown += 1; }
      });
      list.hidden = !shown;
      summary.textContent = needle ? shown + " of " + total + " " + noun : total + " " + noun;
    }
    box.addEventListener("input", filter);
    // A browser can restore what was typed before a reload.
    if (box.value) { filter(); }
  });
})();
"""


def format_records_as_html(
    records: list[PromptRecord],
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> str:
    """Render a self-contained, searchable HTML catalog.

    Every record value is HTML-escaped. The full records are also embedded as
    JSON (with ``<`` escaped so no value can close the script element) so the
    file can be loaded back by the diff tooling.
    """
    items: list[str] = []
    rows: list[dict[str, object]] = []
    for record in records:
        values = record_to_dict(record, extra_fields)
        rows.append(values)
        description = record.description.replace("\r\n", "\n").replace("\r", "\n").strip()
        facts = " · ".join(
            [
                record.domain or "unknown",
                record.prompt_type or "unknown",
                f"price {record.price:g}",
                record.created_iso[:10] if record.created_iso else "unknown date",
                f"{record.views} views",
                f"{record.sales} sales",
                *_html_extra_facts(values),
            ]
        )
        items.append(
            '<li class="prompt"><article>'
            f'<h2><a href="{escape_html(record.url)}">'
            f"{escape_html(_single_line(record.title))}</a></h2>"
            f'<p class="facts">{escape_html(facts)}</p>'
            f'<div class="description">{escape_html(description)}</div>'
            "</article></li>"
        )
    data = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    count = len(records)
    noun = ITEM_TYPE_PLURALS[item_type]
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>PromptBase {item_type.capitalize()} Export</title>\n"
        f"<style>{_HTML_STYLE}</style>\n<script>{_HTML_SCRIPT}</script>\n"
        "</head>\n<body>\n<main>\n"
        f'<div class="top"><h1>PromptBase {item_type.capitalize()} Export</h1>\n'
        '<label class="theme" hidden>Theme <select id="theme">'
        + "".join(f"<option>{name}</option>" for name in THEMES)
        + "</select></label></div>\n"
        f'<div class="tools"><input type="search" id="filter" placeholder="Filter {noun}" '
        f'aria-label="Filter {noun}" hidden>\n'
        f'<p class="summary" id="summary" role="status" data-noun="{noun}">{count} {noun}</p>'
        "</div>\n"
        '<ol id="prompts">\n' + "\n".join(items) + "\n</ol>\n</main>\n"
        f'<script type="application/json" id="{HTML_DATA_ELEMENT_ID}">{data}</script>\n'
        "</body>\n</html>\n"
    )


def _html_extra_facts(values: Mapping[str, object]) -> list[str]:
    """The requested extra fields of one record (``record_to_dict``) for its facts line."""
    facts = []
    if values.get("engine"):
        facts.append(f"engine {values['engine']}")
    if values.get("tags"):
        facts.append(f"tags {_cell_text(values['tags'])}")
    # A recorded false or zero is a value, not an absence: show it, so a
    # requested flag is never indistinguishable from one that was not requested.
    if "nsfw" in values:
        facts.append(f"nsfw {_cell_text(values['nsfw'])}")
    if "featured" in values:
        facts.append(f"featured {_cell_text(values['featured'])}")
    if values.get("updated_iso"):
        facts.append(f"updated {str(values['updated_iso'])[:10]}")
    if values.get("last_sale_iso"):
        facts.append(f"last sale {str(values['last_sale_iso'])[:10]}")
    if "unique_sales" in values:
        facts.append(f"{values['unique_sales']} unique sales")
    return facts


def load_html_catalog_data(text: str) -> list[object]:
    """Return the records embedded in an HTML export by :func:`format_records_as_html`."""
    # The writer escapes every "<" inside the JSON, so the first "</script>" after
    # the opening tag is its end.
    start = text.find(_HTML_DATA_START)
    end = text.find("</script>", start + len(_HTML_DATA_START)) if start >= 0 else -1
    if end < 0:
        raise ValueError("HTML catalog has no embedded PromptBase catalog data.")
    data = json.loads(text[start + len(_HTML_DATA_START) : end])
    if not isinstance(data, list):
        raise ValueError("HTML catalog data must be a list of records.")
    return data


def escape_html(value: object) -> str:
    """``value`` as text that is safe in HTML, quotes included, for text and attributes."""
    return html.escape(str(value), quote=True)


def format_records(
    records: list[PromptRecord],
    export_format: str,
    *,
    csv_safe: bool = False,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> str:
    if export_format == "txt":
        if extra_fields:
            # TXT holds only a title and a description; dropping the fields
            # silently would hide the mistake.
            raise ValueError("The txt format cannot hold extra fields.")
        return format_records_as_text(records)
    if export_format == "markdown":
        return format_records_as_markdown(records, extra_fields, item_type)
    if export_format == "json":
        return format_records_as_json(records, extra_fields)
    if export_format == "csv":
        return format_records_as_csv(
            records, safe=csv_safe, extra_fields=extra_fields, item_type=item_type
        )
    if export_format == "html":
        return format_records_as_html(records, extra_fields, item_type)
    if export_format == "ndjson":
        return format_records_as_ndjson(records, extra_fields)
    raise ValueError(f"Unsupported export format: {export_format}")


def _safe_username(username: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", username).strip("_") or "profile"


def expected_filename(
    username: str,
    mode: str,
    export_format: str = "txt",
    item_type: str = "prompt",
) -> str:
    extension = FORMAT_EXTENSIONS[export_format]
    kind = ITEM_TYPE_PLURALS[item_type]
    return f"{_safe_username(username)}_{mode}_{kind}.{extension}"


def expected_timestamped_filename(
    username: str,
    mode: str,
    export_format: str,
    timestamp: str | None,
    item_type: str = "prompt",
) -> str:
    if not timestamp:
        return expected_filename(username, mode, export_format, item_type)
    extension = FORMAT_EXTENSIONS[export_format]
    kind = ITEM_TYPE_PLURALS[item_type]
    return f"{_safe_username(username)}_{mode}_{kind}_{timestamp}.{extension}"


def export_path(
    output_dir: Path,
    username: str,
    mode: str,
    export_format: str,
    timestamp: str | None = None,
    item_type: str = "prompt",
) -> Path:
    """Where the directory export of ``mode`` goes. Nothing is created or written."""
    return output_dir / expected_timestamped_filename(
        username,
        mode,
        export_format,
        timestamp,
        item_type,
    )


def write_export(
    output_dir: Path,
    username: str,
    mode: str,
    records: list[PromptRecord],
    export_format: str,
    timestamp: str | None = None,
    overwrite: bool = True,
    *,
    csv_safe: bool = False,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> Path:
    output_path = export_path(output_dir, username, mode, export_format, timestamp, item_type)
    write_export_to_path(
        output_path,
        records,
        export_format,
        overwrite=overwrite,
        csv_safe=csv_safe,
        extra_fields=extra_fields,
        item_type=item_type,
    )
    return output_path


def write_export_to_path(
    output_path: Path,
    records: list[PromptRecord],
    export_format: str,
    *,
    overwrite: bool,
    csv_safe: bool = False,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> Path:
    content = format_records(
        records,
        export_format,
        csv_safe=csv_safe,
        extra_fields=extra_fields,
        item_type=item_type,
    )
    return write_rendered(output_path, content, overwrite=overwrite)


def write_rendered(output_path: Path, content: str, *, overwrite: bool) -> Path:
    """Write an already rendered catalog: atomically, or with ``overwrite`` off, only
    as a new file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        # Exclusive create: no window between an existence check and the write.
        try:
            handle = output_path.open("xb")
        except FileExistsError:
            raise FileExistsError(f"Output file already exists: {output_path}") from None
        created = os.fstat(handle.fileno())
        try:
            with handle:
                handle.write(_encoded(content))
        except BaseException:
            # A truncated leftover would make every retry fail with "already
            # exists". Remove it only if the path is still the file created
            # above, not one another writer has since swapped in.
            try:
                if os.path.samestat(created, os.stat(output_path)):
                    output_path.unlink()
            except FileNotFoundError:
                pass
            raise
        return output_path
    _atomic_write_text(output_path, content)
    return output_path


_SURROGATE = re.compile("[\ud800-\udfff]")


def _storable(content: str) -> str:
    """``content`` with any lone surrogate replaced by U+FFFD.

    JSON text may carry ``"\\ud800"``, which decodes to a string UTF-8 cannot
    encode, and the write would fail after the whole catalog was built.
    """
    return _SURROGATE.sub("\ufffd", content)


def same_file(first: Path, second: Path) -> bool:
    """Whether two paths name one file, by a link or another spelling too.

    Neither has to exist yet. Where one does not, letter case is ignored on Windows and
    macOS, whose volumes ignore it unless set up otherwise.
    """
    try:
        return first.samefile(second)
    except (OSError, ValueError):
        return _path_key(first) == _path_key(second)


def _path_key(path: Path) -> str:
    key = os.path.normcase(os.path.abspath(path))
    # normcase() changes nothing on macOS.
    return key.casefold() if sys.platform == "darwin" else key


def _atomic_write_text(path: Path, content: str) -> None:
    _atomic_write_bytes(path, _encoded(content))


def _encoded(content: str) -> bytes:
    """``content`` as UTF-8; a lone surrogate, which UTF-8 cannot hold, becomes U+FFFD."""
    try:
        return content.encode("utf-8")
    except UnicodeEncodeError:
        return _storable(content).encode("utf-8")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    # Write beside the target and swap it in, so a failed write (disk full,
    # interrupted run) never leaves a truncated catalog: --update-file
    # rewrites what may be the user's only copy.
    # Not tempfile.mkstemp: it creates the file 0600, which os.replace would
    # carry over to the catalog. Exclusive create keeps the umask default.
    temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp_path.open("xb") as handle:
            handle.write(data)
        if path.exists():
            shutil.copymode(path, temp_path)
        os.replace(temp_path, path)
    except BaseException:
        # A read-only target makes the swap fail on Windows, and copymode has by then
        # made the temp file read-only too, which Windows refuses to delete.
        with contextlib.suppress(OSError):
            temp_path.chmod(stat.S_IWRITE)
        with contextlib.suppress(OSError):
            temp_path.unlink()
        raise


def infer_format_from_path(path: Path) -> str:
    extension = path.suffix.lower()
    if extension == ".txt":
        return "txt"
    if extension in {".md", ".markdown"}:
        return "markdown"
    if extension == ".json":
        return "json"
    if extension == ".csv":
        return "csv"
    if extension in {".html", ".htm"}:
        return "html"
    if extension in {".ndjson", ".jsonl"}:
        return "ndjson"
    raise ValueError(f"Cannot infer export format from extension: {path.suffix}")


# The TXT record layout, defined once: the check before a write counts records with
# scan_txt_catalog and the diff reader (diffing.load_catalog) parses with it, so the two
# always agree.
# Limitation: TXT has no way to escape a description, and that check refuses the export
# instead. A description holding a line such as "2." then "Title: x" then "Description:"
# reads as an extra record, so the count is too high. One whose tail is a line "9." then
# "Title: z" is cut short: in the last record the reader drops that tail, and in any other
# its title runs on into the next record. count_records_in_text refuses both. Fixing this
# needs an escape in the TXT format itself, which would change every TXT file.
# The gap after "Title:" is spaces and tabs only: with \s* a blank title ("Title: " followed
# by "Description:") let the lazy title run on into the next record.
_TXT_HEADER = re.compile(r"(?m)^\d+\.\s*\nTitle:[ \t]*(?P<title>(?s:.*?))\nDescription:\n")
_TXT_DESCRIPTION = "\nDescription:\n"
# Where a description ends: the start of anything that looks like the next record.
_TXT_BOUNDARY = re.compile(r"(?m)^\d+\.\s*\nTitle:")

# Where a Markdown record starts: a "## N." heading whose next line block opens the
# metadata, so a bare "## N." line inside a description is not one. Shared with the diff
# reader for the same reason as the TXT layout.
MARKDOWN_RECORD_START = re.compile(r"(?m)^## \d+\. (?=.*\n\n- URL: )")


def parse_txt_catalog(text: str) -> list[dict[str, str]]:
    """The records of a TXT catalog as ``title`` and ``description`` dicts."""
    return scan_txt_catalog(text)[0]


def scan_txt_catalog(text: str) -> tuple[list[dict[str, str]], list[tuple[int, str]]]:
    """The records of a TXT catalog, and the non-blank text that no record holds.

    The second item lists ``(offset, text)`` pairs for the stretches the reader skips:
    text before the first record, and text after a record boundary that no record
    header starts. A record's body runs from its ``Description:`` line to the next
    numbered ``Title:`` line, so text there is part of that record and never listed.
    """
    # Find the header, then the next boundary, and slice between them; a lazy
    # description that tested for the next record at every character was three
    # times slower. Boundary matches cannot overlap (one holds no line that starts
    # with a digit), so searching from each header finds the same ones.
    records = []
    skipped: list[tuple[int, str]] = []
    position = 0
    cursor = 0  # where the last record's span ended
    # A header needs a "Description:" line, so none can start past the last one. Without
    # the bound, each "1." and "Title:" pair there would scan the rest of the text.
    last = text.rfind(_TXT_DESCRIPTION) + len(_TXT_DESCRIPTION)
    while (header := _TXT_HEADER.search(text, position, last)) is not None:
        skipped.append((cursor, text[cursor : header.start()]))
        boundary = _TXT_BOUNDARY.search(text, header.end())
        position = boundary.start() if boundary is not None else len(text)
        records.append(
            {
                "title": header.group("title").strip(),
                "description": text[header.end() : position].strip(),
            }
        )
        cursor = position
    skipped.append((cursor, text[cursor:]))
    return records, [(start, piece) for start, piece in skipped if piece.strip()]


def count_written_records(path: Path, export_format: str) -> int:
    return count_records_in_text(path.read_text(encoding="utf-8"), export_format)


def count_rendered_records(content: str, export_format: str) -> int:
    """How many records the file written from ``content`` would hold, counted before any write.

    The write stores ``_encoded(content)``, and a reader opens the file as UTF-8 with
    universal newlines; both are applied here, so the count is that of the file that
    would be written, and matches :func:`count_written_records` on it.
    """
    as_read = _encoded(content).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return count_records_in_text(as_read, export_format)


def _unreadable_txt_line(text: str, offset: int) -> ValueError:
    line = text.count("\n", 0, offset) + 1
    return ValueError(
        f"line {line} is not read back as part of a record "
        "(TXT cannot hold a line of a number and a period followed by a Title: line)"
    )


def count_records_in_text(text: str, export_format: str) -> int:
    """How many records a rendered catalog holds, read back the way a loader would."""
    if export_format == "txt":
        records, skipped = scan_txt_catalog(text)
        if skipped:
            # The reader would drop this text, so the record count alone would pass a file
            # that lost a description's tail. A description can hold such a line; TXT
            # cannot quote it, so the export must fail here rather than be written.
            offset, stray = skipped[0]
            raise _unreadable_txt_line(text, offset + len(stray) - len(stray.lstrip()))
        for record in records:
            # The writer puts every title on one line, so this one began in a description
            # and swallowed the start of the next record, leaving the count right.
            if "\n" in record["title"]:
                raise _unreadable_txt_line(text, text.index(record["title"]))
        return len(records)
    if export_format == "markdown":
        return len(MARKDOWN_RECORD_START.findall(text))
    if export_format == "json":
        return len(json.loads(text))
    if export_format == "csv":
        return sum(1 for _ in csv_rows(text))
    if export_format == "html":
        # Descriptions are HTML-escaped, so this marker only ever comes from
        # the writer itself. The rendered list and the embedded data must agree.
        rendered = text.count('<li class="prompt">')
        embedded = len(load_html_catalog_data(text))
        if rendered != embedded:
            raise ValueError(
                f"HTML catalog lists {rendered} prompts but embeds {embedded} records"
            )
        return rendered
    if export_format == "ndjson":
        return len(load_ndjson_catalog_data(text, strict=True))
    raise ValueError(f"Unsupported export format: {export_format}")


def sorted_newest_to_oldest(records: list[PromptRecord]) -> bool:
    return all(records[i].created >= records[i + 1].created for i in range(len(records) - 1))
