from __future__ import annotations

import argparse
import ipaddress
import math
import os
import re
import socket
import sys
import threading
import urllib.parse
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from . import __version__
from .client import PromptBaseError, fetch_prompts
from .console import make_output_safe
from .dates import parse_datetime_ms
from .diffing import (
    CATALOG_SUFFIXES,
    CatalogDiff,
    compare_catalogs,
    format_diff_report,
    load_catalog,
)
from .formatting import (
    EXPORT_FORMATS,
    SORT_OPTIONS,
    count_rendered_records,
    escape_html,
    export_path,
    filter_records,
    format_records,
    parse_csv_option,
    parse_extra_fields,
    sorted_newest_to_oldest,
    write_rendered,
)
from .layout import LAYOUTS, count_files, folder_name, unique_names, write_markdown_files
from .models import EXTRA_FIELDS, ITEM_TYPE_PLURALS, ITEM_TYPES, Profile, PromptRecord
from .pipeline import Selection, split_modes, without_description
from .theme import FONT_STACK, MONO_STACK, SYSTEM_THEME, THEMES, theme_css
from .web_style import WEB_STYLE

WEB_MODES = ("split", "all", "text", "image")
PRICE_FILTERS = ("all", "free", "paid")
DEFAULT_OUTPUT_DIR = "exports"
MAX_FORM_BYTES = 20_000
# Connections served at once. Each one gets a thread; past this many, new connections
# are closed without a response, so slow clients cannot exhaust the process.
MAX_HANDLER_THREADS = 32
# Remembers the chosen theme between visits; it holds nothing else.
THEME_COOKIE = "promptbase_exporter_theme"

# Files the /download endpoint is allowed to serve, mapped to their content
# type. Restricting to export extensions keeps the endpoint from being used to
# read arbitrary files even inside the working directory.
DOWNLOAD_CONTENT_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".ndjson": "application/x-ndjson; charset=utf-8",
}

# Names that export_path actually produces:
# "<username>_<mode>_<prompts|bundles|apps>[_YYYYMMDD_HHMMSS].<ext>". The /download endpoint
# only serves files matching this, so it cannot disclose unrelated
# supported-extension files (e.g. a stray secrets.json) in the working
# directory, even when the server is exposed with --host 0.0.0.0.
_EXPORT_FILENAME_RE = re.compile(
    r"^[A-Za-z0-9_.-]+_(?:all|text|image)_(?:prompts|bundles|apps)(?:_\d{8}_\d{6})?"
    r"\.(?:txt|md|json|csv|html|ndjson)$"
)


# ThreadingHTTPServer handles requests concurrently. Two exports of the same
# profile write the same filenames, so the compare/write/validate phase is
# serialized; the slow network fetch before it still runs in parallel.
_EXPORT_LOCK = threading.Lock()


class WebInputError(ValueError):
    """Raised when a submitted web export request is invalid."""


@dataclass(frozen=True)
class ExportRequest:
    profile_input: str
    mode: str = "split"
    output_dir: Path = Path(DEFAULT_OUTPUT_DIR)
    export_format: str = "txt"
    sort: str = "newest"
    domain: str = ""
    prompt_type: str = ""
    price_filter: str = "all"
    min_price: float | None = None
    max_price: float | None = None
    limit: int | None = None
    since: str = ""
    until: str = ""
    since_created: int | None = None
    until_created: int | None = None
    timestamp_filenames: bool = False
    allow_missing_descriptions: bool = False
    min_sales: int | None = None
    min_rating: float | None = None
    csv_safe: bool = False
    compare_csv_safe: bool = False
    compare_file: str = ""
    compare_path: Path | None = None
    extra_fields: tuple[str, ...] = ()
    item_type: str = "prompt"
    layout: str = "catalog"

    def selection(self) -> Selection:
        """The record selection this request asks for."""
        # build_request_config already parses since/until to validate them; reuse
        # those values and only parse here when a request was constructed directly.
        since_created = self.since_created
        if since_created is None and self.since:
            since_created = parse_datetime_ms(self.since, end_of_day=False)
        until_created = self.until_created
        if until_created is None and self.until:
            until_created = parse_datetime_ms(self.until, end_of_day=True)
        return Selection(
            domains=frozenset(parse_csv_option(self.domain)),
            prompt_types=frozenset(parse_csv_option(self.prompt_type)),
            price=self.price_filter,
            min_price=self.min_price,
            max_price=self.max_price,
            since_created=since_created,
            until_created=until_created,
            min_sales=self.min_sales,
            min_rating=self.min_rating,
            sort=self.sort,
            limit=self.limit,
            mode=self.mode,
        )


@dataclass(frozen=True)
class ExportedFile:
    mode: str
    path: Path
    count: int


@dataclass(frozen=True)
class WebExportResult:
    username: str
    total_records: int
    selected_records: int
    text_records: int
    image_records: int
    other_records: int
    files: tuple[ExportedFile, ...]
    diff: CatalogDiff | None = None
    item_type: str = "prompt"


# How many matching records the preview lists; the counts above it cover them all.
PREVIEW_ROWS = 100


@dataclass(frozen=True)
class PreviewRow:
    title: str
    url: str
    domain: str
    prompt_type: str
    price: float
    views: int
    sales: int
    created: str


@dataclass(frozen=True)
class WebPreview:
    """What a request would export, without writing anything."""

    username: str
    item_type: str
    total_records: int
    selected_records: int
    text_records: int
    image_records: int
    other_records: int
    without_description: int
    rows: tuple[PreviewRow, ...]


class FetchPrompts(Protocol):
    def __call__(
        self,
        profile_input: str,
        extra_fields: Sequence[str] = (),
        item_type: str = "prompt",
    ) -> tuple[Profile, list[PromptRecord]]: ...


# Counts the records of rendered catalog text, before anything is written.
CountRenderedRecords = Callable[[str, str], int]
# Writes rendered catalog text to a path: write_rendered, or a stand-in in tests.
WriteRendered = Callable[..., Path]
# Writes one Markdown file per record into a folder and returns the folder.
FilesWriter = Callable[..., Path]


def default_request() -> ExportRequest:
    return ExportRequest(profile_input="")


# The options each select offers, by form field name.
_SELECT_OPTIONS: dict[str, Sequence[str]] = {
    "item_type": ITEM_TYPES,
    "layout": LAYOUTS,
    "mode": WEB_MODES,
    "format": EXPORT_FORMATS,
    "sort": SORT_OPTIONS,
    "price_filter": PRICE_FILTERS,
    "theme": THEMES,
}
_CHECKBOXES = (
    "timestamp_filenames",
    "allow_missing_descriptions",
    "csv_safe",
    "compare_csv_safe",
)


@dataclass(frozen=True)
class FormState:
    """What the form shows, by form field name.

    The values are unescaped and may be exactly what a client sent, so ``render_form``
    escapes each one.
    """

    values: Mapping[str, str]
    checked: frozenset[str] = frozenset()
    extra_fields: tuple[str, ...] = ()

    @classmethod
    def from_request(
        cls, request: ExportRequest, *, theme: str = SYSTEM_THEME
    ) -> FormState:
        flags = {
            "timestamp_filenames": request.timestamp_filenames,
            "allow_missing_descriptions": request.allow_missing_descriptions,
            "csv_safe": request.csv_safe,
            "compare_csv_safe": request.compare_csv_safe,
        }
        return cls(
            values={
                "profile": request.profile_input,
                "item_type": request.item_type,
                "layout": request.layout,
                "mode": request.mode,
                "format": request.export_format,
                "sort": request.sort,
                "price_filter": request.price_filter,
                "domain": request.domain,
                "prompt_type": request.prompt_type,
                "min_price": _format_optional_float(request.min_price),
                "max_price": _format_optional_float(request.max_price),
                "since": request.since,
                "until": request.until,
                "min_sales": _format_optional_int(request.min_sales),
                "min_rating": _format_optional_float(request.min_rating),
                "limit": _format_optional_int(request.limit),
                "output_dir": _shown_path(request.output_dir),
                "compare_file": request.compare_file,
                "theme": theme,
            },
            checked=frozenset(name for name, ticked in flags.items() if ticked),
            extra_fields=request.extra_fields,
        )

    @classmethod
    def from_form(cls, form_data: Mapping[str, str | Sequence[str]]) -> FormState:
        """The submitted form as it was typed, valid or not."""
        defaults = cls.from_request(default_request()).values
        values = {
            name: _single_value(form_data, name, default) for name, default in defaults.items()
        }
        for name, options in _SELECT_OPTIONS.items():
            if values[name] not in options:
                values[name] = defaults[name]
        submitted_extras = parse_csv_option(_submitted_extra_fields(form_data))
        return cls(
            values=values,
            checked=frozenset(
                name for name in _CHECKBOXES if _as_bool(_single_value(form_data, name))
            ),
            extra_fields=tuple(name for name in EXTRA_FIELDS if name in submitted_extras),
        )


def build_request_config(
    form_data: Mapping[str, str | Sequence[str]],
    *,
    exposed: bool = False,
) -> ExportRequest:
    """Build and validate an export request from web form data.

    ``exposed`` says the server listens beyond loopback, where the comparison
    catalog must be one of the exporter's own files (see ``_resolve_compare_path``).
    """
    profile_input = _single_value(form_data, "profile").strip()
    if not profile_input:
        raise WebInputError("Profile is required.")

    mode = _single_value(form_data, "mode", "split")
    if mode not in WEB_MODES:
        raise WebInputError(f"Unsupported mode: {mode}.")

    export_format = _single_value(form_data, "format", "txt")
    if export_format not in EXPORT_FORMATS:
        raise WebInputError(f"Unsupported format: {export_format}.")

    item_type = _single_value(form_data, "item_type", "prompt")
    if item_type not in ITEM_TYPES:
        raise WebInputError(f"Unsupported item type: {item_type}.")

    layout = _single_value(form_data, "layout", "catalog")
    if layout not in LAYOUTS:
        raise WebInputError(f"Unsupported layout: {layout}.")

    sort = _single_value(form_data, "sort", "newest")
    if sort not in SORT_OPTIONS:
        raise WebInputError(f"Unsupported sort option: {sort}.")

    price_filter = _single_value(form_data, "price_filter", "all")
    if price_filter not in PRICE_FILTERS:
        raise WebInputError(f"Unsupported price filter: {price_filter}.")

    min_price = _parse_optional_float(form_data, "min_price", "Minimum price")
    max_price = _parse_optional_float(form_data, "max_price", "Maximum price")
    min_sales = _parse_optional_int(form_data, "min_sales", "Minimum sales", minimum=0)
    min_rating = _parse_optional_float(form_data, "min_rating", "Minimum rating")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise WebInputError("Minimum price cannot be greater than maximum price.")
    limit = _parse_optional_int(form_data, "limit", "Limit", minimum=1)
    since = _single_value(form_data, "since").strip()
    until = _single_value(form_data, "until").strip()
    since_created = _parse_optional_date(since, "since", end_of_day=False)
    until_created = _parse_optional_date(until, "until", end_of_day=True)
    if (
        since_created is not None
        and until_created is not None
        and since_created > until_created
    ):
        raise WebInputError("Since date cannot be later than until date.")

    output_dir = _single_value(form_data, "output_dir", DEFAULT_OUTPUT_DIR).strip()
    if not output_dir:
        output_dir = DEFAULT_OUTPUT_DIR

    csv_safe = _as_bool(_single_value(form_data, "csv_safe"))
    if csv_safe and export_format != "csv":
        raise WebInputError("CSV formula protection requires the csv format.")

    if layout == "files" and export_format != "markdown":
        raise WebInputError("The files layout writes Markdown: choose the markdown format.")

    compare_file = _single_value(form_data, "compare_file").strip()
    if layout == "files" and compare_file:
        raise WebInputError("The files layout writes a folder, so it cannot be compared.")
    compare_path = (
        _resolve_compare_path(compare_file, mode, exposed=exposed) if compare_file else None
    )
    try:
        extra_fields = parse_extra_fields(_submitted_extra_fields(form_data))
    except ValueError as exc:
        raise WebInputError(f"Extra fields: {exc}.") from exc
    if extra_fields and export_format == "txt":
        raise WebInputError("Extra fields need the markdown, json, ndjson, csv, or html format.")
    compare_csv_safe = _as_bool(_single_value(form_data, "compare_csv_safe"))
    if compare_csv_safe and (compare_path is None or compare_path.suffix.lower() != ".csv"):
        raise WebInputError("The protected-catalog option needs a CSV comparison catalog.")

    return ExportRequest(
        profile_input=profile_input,
        mode=mode,
        output_dir=_resolve_output_dir(output_dir),
        export_format=export_format,
        sort=sort,
        domain=_single_value(form_data, "domain").strip(),
        prompt_type=_single_value(form_data, "prompt_type").strip(),
        price_filter=price_filter,
        min_price=min_price,
        max_price=max_price,
        limit=limit,
        since=since,
        until=until,
        since_created=since_created,
        until_created=until_created,
        timestamp_filenames=_as_bool(_single_value(form_data, "timestamp_filenames")),
        allow_missing_descriptions=_as_bool(
            _single_value(form_data, "allow_missing_descriptions")
        ),
        min_sales=min_sales,
        min_rating=min_rating,
        csv_safe=csv_safe,
        compare_csv_safe=compare_csv_safe,
        compare_file=compare_file,
        compare_path=compare_path,
        extra_fields=extra_fields,
        item_type=item_type,
        layout=layout,
    )


def _fetch_selection(
    request: ExportRequest,
    fetcher: FetchPrompts,
) -> tuple[Profile, list[PromptRecord], list[PromptRecord]]:
    """Fetch a profile and apply a request's selection; the steps export and preview share."""
    profile, records = fetcher(
        request.profile_input,
        extra_fields=request.extra_fields,
        item_type=request.item_type,
    )
    kind = ITEM_TYPE_PLURALS[request.item_type]
    if not records:
        raise WebInputError(f"No approved {kind} found for @{profile.username}.")
    if not sorted_newest_to_oldest(records):
        raise WebInputError(f"The {request.item_type} records are not sorted newest to oldest.")

    selected_records = request.selection().apply(records)
    if not selected_records:
        raise WebInputError(f"No {kind} matched the selected filters.")
    return profile, records, selected_records


def run_preview(
    request: ExportRequest,
    *,
    fetcher: FetchPrompts = fetch_prompts,
) -> WebPreview:
    """List what an export request would select, writing nothing."""
    profile, records, selected_records = _fetch_selection(request, fetcher)
    # An export checks both kinds for descriptions, whichever of them it writes.
    missing_count = len(without_description(selected_records))
    if request.mode != "split":
        selected_records = filter_records(selected_records, request.mode)
    image_count = len(filter_records(selected_records, "image"))
    text_count = len(filter_records(selected_records, "text"))
    return WebPreview(
        username=profile.username,
        item_type=request.item_type,
        total_records=len(records),
        selected_records=len(selected_records),
        text_records=text_count,
        image_records=image_count,
        other_records=len(selected_records) - image_count - text_count,
        without_description=missing_count,
        rows=tuple(
            PreviewRow(
                title=" ".join(record.title.split()),
                url=record.url,
                domain=record.domain,
                prompt_type=record.prompt_type,
                price=record.price,
                views=record.views,
                sales=record.sales,
                created=record.created_iso[:10],
            )
            for record in selected_records[:PREVIEW_ROWS]
        ),
    )


def run_export(
    request: ExportRequest,
    *,
    fetcher: FetchPrompts = fetch_prompts,
    writer: WriteRendered = write_rendered,
    counter: CountRenderedRecords = count_rendered_records,
    files_writer: FilesWriter = write_markdown_files,
) -> WebExportResult:
    """Fetch, filter, sort, check, and then write the exports for one web request.

    Nothing is written until every selected mode has rendered and passed its check, so
    a failed check leaves the files that were there before untouched.
    """
    profile, records, selected_records = _fetch_selection(request, fetcher)

    missing_descriptions = without_description(selected_records)
    if missing_descriptions and not request.allow_missing_descriptions:
        raise WebInputError(
            "Missing descriptions for "
            f"{len(missing_descriptions)} {request.item_type}(s). "
            "Enable partial exports to write these records."
        )

    modes = split_modes(request.mode)
    timestamp = (
        datetime.now().strftime("%Y%m%d_%H%M%S")
        if request.timestamp_filenames
        else None
    )

    exported_files: list[ExportedFile] = []
    diff: CatalogDiff | None = None
    with _EXPORT_LOCK:
        # Compare before writing: the export may overwrite the very catalog
        # being compared against.
        if request.compare_path is not None:
            try:
                previous = load_catalog(
                    request.compare_path, csv_safe=request.compare_csv_safe
                )
            except OSError as exc:
                raise WebInputError(
                    f"Could not load comparison catalog: {_describe_os_error(exc)}"
                ) from exc
            except ValueError as exc:
                raise WebInputError(f"Could not load comparison catalog: {exc}") from exc
            diff = compare_catalogs(previous, filter_records(selected_records, modes[0]))
        if request.layout == "files":
            folders = {
                mode: request.output_dir
                / folder_name(profile.username, mode, request.item_type, timestamp)
                for mode in modes
            }
            # The output directory was confined when the form was read, but a link in the
            # place of the catalog's own folder would still lead out of it.
            if any(folder.exists() and _confine_to_cwd(folder) is None
                   for folder in folders.values()):
                raise WebInputError(
                    "The catalog folder is a link that leaves the server's working directory."
                )
            for mode in modes:
                filtered = filter_records(selected_records, mode)
                folder = files_writer(
                    request.output_dir,
                    profile.username,
                    mode,
                    filtered,
                    extra_fields=request.extra_fields,
                    item_type=request.item_type,
                    timestamp=timestamp,
                )
                present = count_files(folder, unique_names(filtered))
                if present != len(filtered):
                    raise WebInputError(
                        f"Validation failed for {_shown_path(folder)}: "
                        f"expected {len(filtered)}, wrote {present}."
                    )
                exported_files.append(ExportedFile(mode=mode, path=folder, count=present))
        else:
            pending: list[tuple[str, Path, str, int]] = []
            for mode in modes:
                filtered = filter_records(selected_records, mode)
                output_path = export_path(
                    request.output_dir,
                    profile.username,
                    mode,
                    request.export_format,
                    timestamp,
                    request.item_type,
                )
                content = format_records(
                    filtered,
                    request.export_format,
                    csv_safe=request.csv_safe,
                    extra_fields=request.extra_fields,
                    item_type=request.item_type,
                )
                try:
                    written_count = counter(content, request.export_format)
                except ValueError as exc:
                    raise WebInputError(
                        f"Validation failed for {_shown_path(output_path)}: {exc}"
                    ) from exc
                if written_count != len(filtered):
                    raise WebInputError(
                        f"Validation failed for {_shown_path(output_path)}: "
                        f"expected {len(filtered)}, found {written_count}."
                    )
                pending.append((mode, output_path, content, written_count))
            for mode, output_path, content, written_count in pending:
                writer(output_path, content, overwrite=True)
                exported_files.append(
                    ExportedFile(mode=mode, path=output_path, count=written_count)
                )

    image_count = len(filter_records(selected_records, "image"))
    text_count = len(filter_records(selected_records, "text"))
    return WebExportResult(
        username=profile.username,
        total_records=len(records),
        selected_records=len(selected_records),
        text_records=text_count,
        image_records=image_count,
        other_records=len(selected_records) - image_count - text_count,
        files=tuple(exported_files),
        diff=diff,
        item_type=request.item_type,
    )


# The style of the page, after the palettes of ``theme.py``. The page has no script, so its
# Content-Security-Policy can refuse every one: the theme menu works through ``:has()``.
_STYLE = (
    theme_css(lambda name: f':root:has(#theme option[value="{name}"]:checked)')
    + f":root {{ --sans: {FONT_STACK}; --mono: {MONO_STACK}; }}"
    + WEB_STYLE
)

_ICON = (
    '<svg class="icon" viewBox="0 0 16 16" aria-hidden="true">'
    '<rect width="16" height="16" rx="3"/>'
    '<path d="M4 5h8"/><path d="M4 8h8"/><path d="M4 11h5"/></svg>'
)
_FAVICON = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E"
    "%3Crect width='16' height='16' rx='3' fill='%231b2a41'/%3E%3Cpath d='M4 5h8M4 8h8M4 11h5' "
    "stroke='%23f2d649' stroke-width='1.6'/%3E%3C/svg%3E"
)

# The form's folding sections, with the fields that open one when they are filled in.
_SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "filters": (
        "price_filter", "min_price", "max_price", "domain", "prompt_type",
        "since", "until", "min_sales", "min_rating", "limit",
    ),
    "output": (
        "layout", "output_dir", "extra_fields", "timestamp_filenames",
        "allow_missing_descriptions", "csv_safe",
    ),
    "compare": ("compare_file", "compare_csv_safe"),
}


def _count_changed(state: FormState, section: str) -> int:
    """How many fields of a section differ from the empty form."""
    defaults = FormState.from_request(default_request()).values
    return sum(
        name in state.checked
        or (name == "extra_fields" and bool(state.extra_fields))
        or state.values.get(name, "") != defaults.get(name, "")
        for name in _SECTION_FIELDS[section]
    )


def _section_open(state: FormState, section: str, title: str) -> str:
    """The opening tags of a section: unfolded, and counted, when something in it is set."""
    changed = _count_changed(state, section)
    count = f' <span class="count">{changed} set</span>' if changed else ""
    return f"<details{' open' if changed else ''}><summary>{title}{count}</summary>"


def render_form(
    form: FormState | ExportRequest | None = None,
    *,
    result: WebExportResult | None = None,
    preview: WebPreview | None = None,
    error: str | None = None,
) -> str:
    """Render the local web UI as a complete HTML document."""
    state = form if isinstance(form, FormState) else FormState.from_request(
        form or default_request()
    )

    def value(name: str) -> str:
        return escape_html(state.values[name])

    def select(name: str) -> str:
        return render_select(name, _SELECT_OPTIONS[name], state.values[name])

    def checked(name: str) -> str:
        return _checked(name in state.checked)

    # A screen reader announces the title when the page loads, so it leads with the outcome.
    outcome = ""
    status_block = ""
    if preview:
        outcome = "Preview - "
        status_block = _render_preview(preview)
    elif error:
        outcome = "Error - "
        status_block = (
            '<section class="notice error"><h2>Error</h2>'
            f"<p>{escape_html(error)}</p></section>"
        )
    elif result:
        outcome = "Export complete - "
        rows = "\n".join(_render_file_row(item) for item in result.files)
        kind = ITEM_TYPE_PLURALS[result.item_type]
        status_block = f"""
        <section class="notice success">
          <h2>Export complete</h2>
          <p>
            @{escape_html(result.username)}: {result.selected_records} selected from
            {result.total_records} {kind}. Text: {result.text_records},
            image: {result.image_records}, other: {result.other_records}.
          </p>
          <div class="tablewrap"><table>
            <thead>
              <tr><th>Mode</th><th>{kind.capitalize()}</th><th>File</th><th>Download</th></tr>
            </thead>
            <tbody>{rows}</tbody>
          </table></div>
          {_render_diff(result.diff)}
        </section>
        """

    main_class = ' class="with-outcome"' if status_block else ""
    # Straight to the first field on an empty form; with an outcome above, reading comes first.
    autofocus = "" if status_block else " autofocus"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{outcome}PromptBase Profile Exporter</title>
  <link rel="icon" href="{_FAVICON}">
  <style>{_STYLE}</style>
</head>
<body>
  <header class="top">
    <div class="brand">{_ICON}<h1>PromptBase Profile Exporter</h1></div>
    <div class="theme">
      <label for="theme">Theme</label>
      {select("theme").replace("<select", '<select form="export-form"', 1)}
    </div>
  </header>
  <main{main_class}>
    {status_block}
    <form id="export-form" method="post" action="/export">
      <div class="fields">
        <div class="grid basics">
          <div class="full">
            <label for="profile">PromptBase profile</label>
            <input id="profile" name="profile" value="{value("profile")}"
              placeholder="e.g. @acb" aria-describedby="profile-hint" autocomplete="off"
              autocapitalize="none" spellcheck="false" required{autofocus}>
            <p class="hint" id="profile-hint">A username, an @name, or a profile address.</p>
          </div>
          <div>
            <label for="item_type">Kind</label>
            {select("item_type")}
          </div>
          <div>
            <label for="mode">Mode</label>
            {select("mode")}
          </div>
          <div>
            <label for="format">Format</label>
            {select("format")}
          </div>
          <div>
            <label for="sort">Sort</label>
            {select("sort")}
          </div>
        </div>
        {_section_open(state, "filters", "Filters")}
          <div class="grid">
            <div>
              <label for="price_filter">Price</label>
              {select("price_filter")}
            </div>
            <div>
              <label for="limit">Limit</label>
              <input id="limit" name="limit" inputmode="numeric"
                value="{value("limit")}" placeholder="e.g. 50">
            </div>
            <div>
              <label for="min_price">Minimum price</label>
              <input id="min_price" name="min_price" inputmode="decimal"
                value="{value("min_price")}" placeholder="e.g. 0">
            </div>
            <div>
              <label for="max_price">Maximum price</label>
              <input id="max_price" name="max_price" inputmode="decimal"
                value="{value("max_price")}" placeholder="e.g. 10">
            </div>
            <div>
              <label for="domain">Domain filter</label>
              <input id="domain" name="domain" value="{value("domain")}"
                placeholder="e.g. text,image">
            </div>
            <div>
              <label for="prompt_type">Type filter</label>
              <input id="prompt_type" name="prompt_type" value="{value("prompt_type")}"
                placeholder="e.g. gpt,claude">
            </div>
            <div>
              <label for="since">Since</label>
              <input id="since" name="since" value="{value("since")}" placeholder="e.g. 2026-01-01">
            </div>
            <div>
              <label for="until">Until</label>
              <input id="until" name="until" value="{value("until")}" placeholder="e.g. 2026-12-31">
            </div>
            <div>
              <label for="min_sales">Minimum sales</label>
              <input id="min_sales" name="min_sales" inputmode="numeric"
                value="{value("min_sales")}" placeholder="e.g. 0">
            </div>
            <div>
              <label for="min_rating">Minimum rating</label>
              <input id="min_rating" name="min_rating" inputmode="decimal"
                value="{value("min_rating")}" placeholder="e.g. 4.5">
            </div>
          </div>
        </details>
        {_section_open(state, "output", "Output options")}
          <div class="grid">
            <div>
              <label for="layout">Layout</label>
              {select("layout")}
            </div>
            <div>
              <label for="output_dir">Output directory</label>
              <input id="output_dir" name="output_dir" value="{value("output_dir")}">
            </div>
            <p class="hint full">The files layout writes one Markdown file per listing and needs
              the markdown format.</p>
            <fieldset class="full">
              <legend>Extra fields (not for txt)</legend>
              <div class="checks">
                {_render_extra_field_checkboxes(state.extra_fields)}
              </div>
            </fieldset>
            <div class="full stack">
              <label class="checkline">
                <input type="checkbox" name="timestamp_filenames" value="1"
                  {checked("timestamp_filenames")}>
                Timestamp filenames
              </label>
              <label class="checkline">
                <input type="checkbox" name="allow_missing_descriptions" value="1"
                  {checked("allow_missing_descriptions")}>
                Allow partial exports
              </label>
              <label class="checkline">
                <input type="checkbox" name="csv_safe" value="1"
                  {checked("csv_safe")}>
                CSV formula protection
              </label>
            </div>
          </div>
        </details>
        {_section_open(state, "compare", "Compare")}
          <div class="grid">
            <div class="full">
              <label for="compare_file">Compare with existing catalog (optional)</label>
              <input id="compare_file" name="compare_file" value="{value("compare_file")}"
                placeholder="e.g. exports/acb_all_prompts.json">
              <p class="hint">Shows what was added, removed, or changed. Needs a mode other
                than split.</p>
            </div>
            <label class="checkline full">
              <input type="checkbox" name="compare_csv_safe" value="1"
                {checked("compare_csv_safe")}>
              Comparison catalog is a protected CSV
            </label>
          </div>
        </details>
      </div>
      <div class="actions">
        <span class="working">{_ICON}Reading PromptBase</span>
        <button type="submit" name="action" value="preview" class="secondary">
          Preview matches
        </button>
        <button type="submit" name="action" value="export">Export</button>
      </div>
    </form>
  </main>
</body>
</html>
"""


def _render_extra_field_checkboxes(selected: Sequence[str]) -> str:
    return "\n".join(
        f'<label><input type="checkbox" name="extra_fields" value="{escape_html(name)}" '
        f'{_checked(name in selected)}> {escape_html(name)}</label>'
        for name in EXTRA_FIELDS
    )


def _render_preview(preview: WebPreview) -> str:
    kind = ITEM_TYPE_PLURALS[preview.item_type]
    rows = "\n".join(
        "<tr>"
        f'<td><a href="{escape_html(row.url)}" target="_blank" '
        'rel="noopener noreferrer">'
        f"{escape_html(row.title)}</a></td>"
        f"<td>{escape_html(row.domain)}</td><td>{escape_html(row.prompt_type)}</td>"
        f"<td>{escape_html(f'{row.price:g}')}</td><td>{row.views}</td><td>{row.sales}</td>"
        f"<td>{escape_html(row.created)}</td>"
        "</tr>"
        for row in preview.rows
    )
    note = ""
    if preview.selected_records > len(preview.rows):
        note = f"<p>Showing the first {len(preview.rows)} of {preview.selected_records}.</p>"
    warning = ""
    if preview.without_description:
        warning = (
            f"<p>{preview.without_description} of these have no description: an export "
            "stops unless partial exports are allowed.</p>"
        )
    return f"""
        <section class="notice success preview">
          <h2>Preview</h2>
          <p>
            @{escape_html(preview.username)}: {preview.selected_records} selected from
            {preview.total_records} {kind}. Text: {preview.text_records},
            image: {preview.image_records}, other: {preview.other_records}.
            Nothing has been written.
          </p>
          {warning}
          <div class="tablewrap"><table>
            <thead>
              <tr><th>Title</th><th>Domain</th><th>Type</th><th>Price</th><th>Views</th>
                <th>Sales</th><th>Created</th></tr>
            </thead>
            <tbody>{rows}</tbody>
          </table></div>
          {note}
        </section>
        """


def _render_diff(diff: CatalogDiff | None) -> str:
    if diff is None:
        return ""
    return f"<h3>Comparison</h3><pre>{escape_html(format_diff_report(diff))}</pre>"


def _render_file_row(item: ExportedFile) -> str:
    href = _download_href(item.path)
    if href is None:
        download_cell = "<td>—</td>"
    else:
        download_cell = f'<td><a href="{escape_html(href)}" download>Download</a></td>'
    return (
        "<tr>"
        f"<td>{escape_html(item.mode)}</td>"
        f"<td>{item.count}</td>"
        f"<td><code>{escape_html(_shown_path(item.path))}</code></td>"
        f"{download_cell}"
        "</tr>"
    )


def render_select(name: str, options: Sequence[str], selected: str) -> str:
    items = []
    for option in options:
        selected_attr = " selected" if option == selected else ""
        items.append(
            f'<option value="{escape_html(option)}"{selected_attr}>{escape_html(option)}</option>'
        )
    return (
        f'<select id="{escape_html(name)}" name="{escape_html(name)}">\n'
        + "\n".join(items)
        + "\n</select>"
    )


# Errors meaning the client closed or reset the connection mid-response. Only these are
# swallowed when writing a response; any other OSError is a real fault and propagates.
_CLIENT_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class PromptBaseWebHandler(BaseHTTPRequestHandler):
    server_version = f"PromptBaseProfileExporter/{__version__}"
    # Socket timeout for reading the request: a client that opens a connection
    # and stalls would otherwise pin a server thread indefinitely.
    timeout = 60

    def do_GET(self) -> None:
        # A client that disconnects while a response is written is not a server error:
        # there is no one left to answer, so the connection is closed without a traceback.
        try:
            self._route_get()
        except _CLIENT_DISCONNECT_ERRORS:
            self.close_connection = True

    def _route_get(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/healthz":
            self._send_text("ok\n")
            return
        if path in {"", "/"}:
            state = FormState.from_request(default_request(), theme=self._remembered_theme())
            self._send_html(render_form(state))
            return
        if path == "/download":
            self._handle_download()
            return
        if path == "/export":
            # The address a result page leaves in the address bar.
            self._send("See /\n", "text/plain; charset=utf-8", status=303, location="/")
            return
        self._send_text("not found\n", status=404)

    def _handle_download(self) -> None:
        """Serve a previously generated export file as an attachment.

        Confined to export files inside the server's working directory so the
        endpoint cannot be turned into an arbitrary file read. A DNS-rebinding
        guard rejects requests whose Host header does not name this server.
        """
        host_header = (self.headers.get("Host") or "").strip()
        if host_header and not self._host_header_allowed(host_header):
            self._send_text("Host header not recognized.\n", status=403)
            return

        query = urllib.parse.urlparse(self.path).query
        requested = (urllib.parse.parse_qs(query).get("file") or [""])[0]
        if not requested:
            self._send_text("missing file parameter\n", status=400)
            return

        candidate = _confine_to_cwd(requested)
        if candidate is None or not candidate.is_file():
            self._send_text("not found\n", status=404)
            return
        # Only serve files this tool actually exports, not any supported-
        # extension file that happens to be in the working directory.
        if not _EXPORT_FILENAME_RE.fullmatch(candidate.name):
            self._send_text("not found\n", status=404)
            return
        content_type = DOWNLOAD_CONTENT_TYPES[candidate.suffix.lower()]
        # Opened before the response is sent, so a missing or unreadable file is a 404
        # here rather than an exception out of the request handler.
        try:
            source = candidate.open("rb")
        except OSError:
            self._send_text("not found\n", status=404)
            return
        # Streamed from the open file in chunks, not read into memory; the length is
        # taken from that same handle, so Content-Length matches what is sent.
        with source:
            size = os.fstat(source.fileno()).st_size
            self._send_download(source, size, candidate.name, content_type)

    def do_POST(self) -> None:
        try:
            self._route_post()
        except _CLIENT_DISCONNECT_ERRORS:  # as in do_GET
            self.close_connection = True

    def _route_post(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path != "/export":
            self._discard_body()
            self._send_text("not found\n", status=404)
            return

        # /export performs outbound fetches and (except for a preview) writes files, so
        # reject cross-origin (CSRF) and rebound-DNS requests before doing any work.
        rejection = self._reject_unsafe_request()
        if rejection is not None:
            self._discard_body()
            self._send_text(f"{rejection}\n", status=403)
            return

        # Only the page is built in the try: the send happens after it, so a client
        # that disconnects while the response is written is not reported as a server
        # error and is not sent a second response.
        state: FormState | None = None
        status = 200
        try:
            form = self._read_form()
            state = FormState.from_form(form)
            request = build_request_config(form, exposed=self._exposed())
            if _single_value(form, "action", "export") == "preview":
                page = render_form(state, preview=run_preview(request))
            else:
                page = render_form(state, result=run_export(request))
        except WebInputError as exc:
            status, page = 400, render_form(state, error=str(exc))
        except PromptBaseError as exc:
            status, page = 502, render_form(state, error=str(exc))
        except OSError as exc:
            status, page = 500, render_form(
                state, error=f"Could not write export: {_describe_os_error(exc)}"
            )
        except Exception as exc:  # pragma: no cover - last-resort web boundary
            # The type only: an arbitrary message could carry server paths.
            status, page = 500, render_form(
                state, error=f"Unexpected error ({type(exc).__name__})."
            )

        # The theme is a form field, so it travels with a run; the cookie brings it back on
        # the next visit. Its value is one of THEMES, never text from the client.
        self._send_html(page, status=status, theme=state.values["theme"] if state else None)

    def _remembered_theme(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == THEME_COOKIE and value in THEMES:
                return value
        return SYSTEM_THEME

    def _exposed(self) -> bool:
        address = self.server.server_address
        host = address[0] if isinstance(address, tuple) else ""
        return not _is_loopback(str(host))

    def _expected_authorities(self) -> set[str]:
        """Host:port authorities this server answers to by name.

        IP literals on a wildcard bind are not listed; ``_host_header_allowed``
        accepts them, since the server may be reached at any local address.
        """
        server_address = self.server.server_address
        assert isinstance(server_address, tuple)  # noqa: S101 - type narrowing
        host, port = server_address[0], server_address[1]
        names: set[str] = set()
        if host not in WILDCARD_HOSTS:
            names.add(_url_host(host))
        if host in WILDCARD_HOSTS or host in {"127.0.0.1", "::1"}:
            names |= _LOOPBACK_NAMES
        authorities = set(names)
        authorities |= {f"{name}:{port}" for name in names}
        return authorities

    def _host_header_allowed(self, host_header: str) -> bool:
        """Whether a Host header value (``name`` or ``name:port``) names this server."""
        return host_header in self._expected_authorities() or self._wildcard_ip_host(
            host_header
        )

    def _wildcard_ip_host(self, authority: str) -> bool:
        """On a wildcard bind, any IP literal on the bound port is this server.

        Names are never accepted here: a DNS name is what DNS rebinding needs.
        """
        server_address = self.server.server_address
        assert isinstance(server_address, tuple)  # noqa: S101 - type narrowing
        if server_address[0] not in WILDCARD_HOSTS:
            return False
        parsed = _split_authority(authority)
        if parsed is None:
            return False
        name, port = parsed
        if port is not None and port != str(server_address[1]):
            return False
        try:
            ipaddress.ip_address(name)
        except ValueError:
            return False
        return True

    def _origin_allowed(self, origin: str) -> bool:
        """Whether ``origin`` is the very authority the request was addressed to.

        The Host header has been validated by then. A page on another port of this host
        is another site, and so is ``null``, which sandboxed frames send.
        """
        host_header = (self.headers.get("Host") or "").strip()
        return bool(host_header) and origin in {
            f"http://{host_header}", f"https://{host_header}"
        }

    def _reject_unsafe_request(self) -> str | None:
        """Return an error string if the request is cross-origin or rebound.

        Defends /export against CSRF (a page the user visits auto-submitting
        a form to localhost) and DNS rebinding (a hostile domain re-pointed
        at 127.0.0.1). Returns ``None`` when the request is safe to process.
        """
        # DNS-rebinding guard: the Host header must name this server.
        host_header = (self.headers.get("Host") or "").strip()
        if host_header and not self._host_header_allowed(host_header):
            return "Host header not recognized."

        # CSRF guard: trust Sec-Fetch-Site when modern browsers send it,
        # otherwise require the Origin to match. Non-browser clients (no
        # Origin, no Sec-Fetch-Site, no ambient credentials) are allowed.
        fetch_site = self.headers.get("Sec-Fetch-Site")
        if fetch_site is not None:
            if fetch_site not in {"same-origin", "none"}:
                return "Cross-origin requests are not allowed."
            return None

        origin = self.headers.get("Origin")
        if origin is not None and not self._origin_allowed(origin):
            return "Cross-origin requests are not allowed."
        return None

    def _discard_body(self) -> None:
        """Read the body of a request that is about to be refused.

        Closing a socket with unread data resets the connection on Windows, and the
        client can lose the response. A failed read (a stalled client hits ``timeout``)
        changes nothing: the refusal is sent either way.
        """
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return
        if 0 < length <= MAX_FORM_BYTES:
            try:
                self.rfile.read(length)
            except OSError:
                self.close_connection = True

    def _read_form(self) -> Mapping[str, list[str]]:
        try:
            content_length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise WebInputError("Invalid Content-Length header.") from exc
        # A negative length would make rfile.read() block until the client
        # closes the connection, bypassing the size cap below.
        if content_length < 0:
            raise WebInputError("Invalid Content-Length header.")
        if content_length > MAX_FORM_BYTES:
            raise WebInputError("Submitted form is too large.")
        body = self.rfile.read(content_length).decode("utf-8", errors="replace")
        return urllib.parse.parse_qs(body, keep_blank_values=True)

    def _send_html(self, body: str, *, status: int = 200, theme: str | None = None) -> None:
        self._send(body, "text/html; charset=utf-8", status=status, theme=theme)

    def _send_text(self, body: str, *, status: int = 200) -> None:
        self._send(body, "text/plain; charset=utf-8", status=status)

    def _send_download(
        self, source: BinaryIO, size: int, filename: str, content_type: str
    ) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("X-Content-Type-Options", "nosniff")
        # Force a download rather than inline rendering; the quoted filename
        # keeps any unusual characters from breaking the header.
        disposition = f'attachment; filename="{_content_disposition_name(filename)}"'
        self.send_header("Content-Disposition", disposition)
        # HTML exports are served too; should a browser ever render one
        # inline, a sandbox keeps its script from running on this origin.
        self.send_header("Content-Security-Policy", "sandbox")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        # Never more than the advertised length, even if the file grew since fstat. If it
        # shrank, the body is short, so the connection is dropped rather than left to
        # misframe the next request.
        remaining = size
        while remaining > 0:
            chunk = source.read(min(remaining, 64 * 1024))
            if not chunk:
                self.close_connection = True
                return
            self.wfile.write(chunk)
            remaining -= len(chunk)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """The server's own errors (501 for an unsupported method, 400 for a bad request
        line) as plain text with the same security headers as every other response."""
        reason = message or self.responses.get(code, ("Error",))[0]
        self.close_connection = True
        self._send_text(f"{code} {reason}\n", status=code)

    def _send(
        self,
        body: str,
        content_type: str,
        *,
        status: int,
        location: str | None = None,
        theme: str | None = None,
    ) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if location is not None:
            self.send_header("Location", location)
        if theme is not None:
            self.send_header(
                "Set-Cookie",
                f"{THEME_COOKIE}={theme}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict",
            )
        self.send_header("X-Content-Type-Options", "nosniff")
        # The UI uses only inline CSS, a data: icon, and a same-origin form; deny
        # everything else so a future markup mistake cannot load active content.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
            "form-action 'self'; base-uri 'none'",
        )
        self.send_header("X-Frame-Options", "DENY")
        # Not no-referrer: under it browsers send "Origin: null" with the page's own form,
        # which the cross-origin guard refuses. Other sites still get no referrer.
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":  # a HEAD response has headers only
            self.wfile.write(data)


# An empty host is deliberately absent: socket.bind treats "" as INADDR_ANY,
# i.e. every interface, which is exactly the exposure the warning is for.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Bind addresses that mean every interface ("" is socket.bind's spelling of INADDR_ANY).
WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::"})
_LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "[::1]"})


def _is_loopback(host: str) -> bool:
    """Whether ``host`` is a loopback address: all of 127.0.0.0/8, ::1, or localhost."""
    if host.lower() in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _warn_if_exposed(host: str) -> None:
    """Warn when binding somewhere other than loopback.

    The /export endpoint is unauthenticated, writes files, and makes outbound
    requests. On a non-loopback bind it becomes reachable by other hosts, so
    make the exposure explicit rather than silent.
    """
    if _is_loopback(host):
        return
    print(
        f"WARNING: binding to {host!r} exposes the unauthenticated web UI "
        "(which writes files and fetches remote data) to other hosts. "
        "Only do this on a trusted network.",
        file=sys.stderr,
    )


class _BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """A ThreadingHTTPServer that serves at most ``MAX_HANDLER_THREADS`` connections.

    A connection that arrives while every slot is taken is closed without a response.
    Refusing rather than waiting keeps the accept loop from blocking, so shutdown stays
    prompt even when slow clients hold every slot.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._slots = threading.BoundedSemaphore(MAX_HANDLER_THREADS)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class _IPv6HTTPServer(_BoundedThreadingHTTPServer):
    address_family = socket.AF_INET6


def _make_server(host: str, port: int) -> ThreadingHTTPServer:
    # ThreadingHTTPServer is IPv4-only; binding "::1" on it fails to resolve.
    if ":" not in host:
        return _BoundedThreadingHTTPServer((host, port), PromptBaseWebHandler)
    return _IPv6HTTPServer(_ipv6_bind_address(host, port), PromptBaseWebHandler)


def _ipv6_bind_address(host: str, port: int) -> tuple[Any, ...]:
    """Return the full IPv6 sockaddr for ``host``, keeping any ``%scope``.

    socket.bind() with a (host, port) pair resets the scope id to 0, so a
    link-local literal such as ``fe80::1%eth0`` would fail to bind.
    """
    info = socket.getaddrinfo(
        host, port, socket.AF_INET6, socket.SOCK_STREAM, 0, socket.AI_NUMERICHOST
    )
    # (address, port, flowinfo, scope_id) for AF_INET6.
    return tuple(info[0][4])


def _url_host(host: str) -> str:
    """Return ``host`` as it appears in a URL or Host header (IPv6 bracketed)."""
    return f"[{host}]" if ":" in host else host


def _split_authority(authority: str) -> tuple[str, str | None] | None:
    """Split a Host header value into ``(name, port)``; ``port`` is ``None`` when absent.

    An IPv6 literal must be bracketed, as browsers always send it; ``None`` means the
    value is malformed.
    """
    if authority.startswith("["):
        name, bracket, rest = authority[1:].partition("]")
        if not bracket or (rest and not rest.startswith(":")):
            return None
        return name, (rest[1:] if rest else None)
    name, colon, port = authority.partition(":")
    if ":" in port:  # an unbracketed IPv6 literal
        return None
    return name, (port if colon else None)


def browser_url(host: str, port: int) -> str:
    """The address to open for a server bound to ``host``.

    Binding to every interface ("", 0.0.0.0, or ::) is reached through loopback.
    """
    reachable = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://{_url_host(reachable)}:{port}/"


def serve(host: str = "127.0.0.1", port: int = 8765, *, open_browser: bool = False) -> None:
    _warn_if_exposed(host)
    with _make_server(host, port) as server:
        # The port actually bound: --port 0 asks the system for a free one.
        bound_port = int(server.server_address[1])
        print(f"Serving PromptBase Profile Exporter at http://{_url_host(host)}:{bound_port}/")
        if open_browser:
            # The socket is already listening, so the page loads as soon as the browser
            # asks. Opened on its own thread: a browser that blocks until it exits (a
            # terminal browser set in $BROWSER) would otherwise keep the server from
            # ever starting to answer it.
            url = browser_url(host, bound_port)
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.serve_forever()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="promptbase-export-web",
        description="Start the local PromptBase Profile Exporter web UI.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open the page in your browser.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    make_output_safe()
    args = parser.parse_args(argv)

    try:
        serve(args.host, args.port, open_browser=args.open)
    except KeyboardInterrupt:
        print("\nServer stopped.", file=sys.stderr)
    return 0


def _parse_optional_date(value: str, name: str, *, end_of_day: bool) -> int | None:
    """Parse an optional ISO date, surfacing bad input as a 400, not a 500."""
    if not value:
        return None
    try:
        return parse_datetime_ms(value, end_of_day=end_of_day)
    except ValueError as exc:
        raise WebInputError(f"{name.title()} date is invalid: {exc}") from exc


def _shown_path(path: Path) -> str:
    """``path`` as the form takes it: relative to the working directory, which keeps
    where the server lives out of the page."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix() or "."
    except (OSError, ValueError):
        return path.name


def _describe_os_error(exc: OSError) -> str:
    """The reason and the file, relative to the working directory: on a server
    reachable from other hosts, the page must not show where the server lives."""
    reason = exc.strerror or type(exc).__name__
    if not exc.filename:
        return f"{reason}."
    name = Path(str(exc.filename))
    return f"{reason} ({_shown_path(name)})."


def _resolve_compare_path(raw: str, mode: str, *, exposed: bool = False) -> Path:
    """Validate a web-submitted comparison catalog: a readable file in the cwd.

    When the server is reachable from other hosts, the catalog must also be named
    like an export, as ``/download`` requires: otherwise another machine could read
    the titles and prices of any JSON or CSV file here through the diff, or probe
    which files exist.
    """
    if mode == "split":
        raise WebInputError("Comparing requires mode all, text, or image.")
    path = _confine_to_cwd(raw)
    if path is None:
        raise WebInputError(
            "Comparison catalog must be inside the server's working directory."
        )
    if path.suffix.lower() not in CATALOG_SUFFIXES:
        raise WebInputError(
            "Comparison catalog must be a JSON, CSV, TXT, Markdown, HTML, or NDJSON file."
        )
    if exposed and not _EXPORT_FILENAME_RE.fullmatch(path.name):
        raise WebInputError(
            "On a server reachable from other hosts, the comparison catalog must be a "
            "file this tool exported (for example acb_all_prompts.json)."
        )
    if not path.is_file():
        raise WebInputError("Comparison catalog not found.")
    return path


def _resolve_output_dir(raw: str) -> Path:
    """Confine a web-submitted output directory to the server's working tree.

    Unlike the CLI (which trusts the local user with arbitrary paths), the web
    form is reachable by any page the user's browser visits, so absolute paths
    and ``..`` traversal that would escape the working directory are rejected.
    ``~`` is not expanded: it would name the server user's home, and nothing from
    the form touches the filesystem before the containment check.
    """
    resolved = _confine_to_cwd(raw)
    if resolved is None:
        raise WebInputError(
            "Output directory must stay within the server's working directory."
        )
    return resolved


def _confine_to_cwd(raw: str | Path) -> Path | None:
    """Resolve ``raw`` inside the working directory, or ``None`` if it escapes.

    Containment is checked lexically before ``resolve()`` touches the
    filesystem: on Windows, resolving a UNC path such as ``//host/share/x``
    connects to that host over SMB, which would hand the user's NTLM
    credentials to any server a web page chose to name.
    """
    if "\0" in str(raw):
        return None
    base = Path.cwd().resolve()
    joined = base / raw
    if not Path(os.path.abspath(joined)).is_relative_to(base):
        return None
    resolved = joined.resolve()
    return resolved if resolved.is_relative_to(base) else None


def _single_value(
    data: Mapping[str, str | Sequence[str]],
    name: str,
    default: str = "",
) -> str:
    value = data.get(name, default)
    if isinstance(value, str):
        return value
    if not value:
        return default
    return str(value[0])


def _submitted_extra_fields(form_data: Mapping[str, str | Sequence[str]]) -> str:
    """The ticked extra fields as one comma-separated value."""
    submitted = form_data.get("extra_fields", "")
    return submitted if isinstance(submitted, str) else ",".join(submitted)


def _parse_optional_float(
    data: Mapping[str, str | Sequence[str]],
    name: str,
    label: str,
) -> float | None:
    raw = _single_value(data, name).strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise WebInputError(f"{label} must be a number.") from exc
    # float() accepts "nan" and "inf"; NaN compares false against every value
    # and would silently filter out all records.
    if not math.isfinite(value):
        raise WebInputError(f"{label} must be a number.")
    if value < 0:
        raise WebInputError(f"{label} cannot be negative.")
    return value


def _parse_optional_int(
    data: Mapping[str, str | Sequence[str]],
    name: str,
    label: str,
    *,
    minimum: int,
) -> int | None:
    raw = _single_value(data, name).strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise WebInputError(f"{label} must be an integer.") from exc
    if value < minimum:
        if minimum == 1:
            raise WebInputError(f"{label} must be greater than zero.")
        raise WebInputError(f"{label} cannot be less than {minimum}.")
    return value


def _as_bool(value: str) -> bool:
    return value.lower() in {"1", "true", "yes", "on"}


def _format_optional_float(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:g}"


def _format_optional_int(value: int | None) -> str:
    if value is None:
        return ""
    return str(value)


def _checked(value: bool) -> str:
    return "checked" if value else ""


def _content_disposition_name(filename: str) -> str:
    """Sanitize a filename for a quoted Content-Disposition header value."""
    cleaned = filename.replace("\\", "_").replace('"', "_")
    cleaned = cleaned.replace("\r", "").replace("\n", "")
    return cleaned or "export"


def _download_href(path: Path) -> str | None:
    """Build a /download link for a file inside the working directory.

    A folder (the files layout) has no download: it is on disk in the output
    directory, and /download serves single export files only.
    """
    if path.is_dir():
        return None
    try:
        relative = path.resolve().relative_to(Path.cwd().resolve())
    except ValueError:
        return None
    return "/download?file=" + urllib.parse.quote(relative.as_posix())


if __name__ == "__main__":
    raise SystemExit(main())
