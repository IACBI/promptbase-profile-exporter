---
name: add-export-format
description: Add a new output/export format (like YAML or HTML) to promptbase-profile-exporter, wiring up the writer, pre-write validation, diff loading, extension inference, and docs. Use when adding or changing a supported export format.
---

# Add an export format end to end

Formats are referenced in several places that must agree, or pre-write
validation (`count_records_in_text`) will reject otherwise-valid exports. Use the
existing six formats (`txt`, `markdown`, `json`, `ndjson`, `csv`, `html`) as the
template.

## 1. Register the format — `promptbase_exporter/formatting.py`

- Add the name to `EXPORT_FORMATS`.
- Add its file extension to `FORMAT_EXTENSIONS` (e.g. `"yaml": "yaml"`).
- Write `format_records_as_<name>(records) -> str` and dispatch it from
  `format_records()`.
- Add a branch to `count_records_in_text()` that re-parses the rendered text and
  returns the record count. This must count exactly what the writer produced:
  `validate_rendered()` (`cli.py`), `run_export()` (`web.py`), and
  `convert_catalog()` compare it with the expected count and fail on a mismatch. For
  text-like formats, mirror the careful regex approach used for `txt`/`markdown`.
- Add a branch to `infer_format_from_path()` so `--output-file foo.<ext>` infers
  the format (an alias goes there too, as `.jsonl` does for `ndjson`).

## 2. Make it comparable — `promptbase_exporter/diffing.py`

- If the new format should be usable with `--compare`/`--update-file`, add a
  branch to `load_catalog()` that parses the file back into normalized record
  dicts (see `scan_txt_catalog` / `_parse_markdown_catalog` for structured
  text formats, and `load_ndjson_catalog_data` for a line-oriented one). JSON/CSV-like
  formats can reuse their stdlib parsers.
- Add the extension to `CATALOG_SUFFIXES` (`diffing.py`) and, if the format keeps
  every field, to `LOSSLESS_SUFFIXES` (`convert.py`).

## 3. Surface it everywhere

- `web.py`: the dropdown follows `EXPORT_FORMATS`, but add the extension to
  `DOWNLOAD_CONTENT_TYPES` and `_EXPORT_FILENAME_RE`, or `/download` answers 404
  for the new files.
- `action.yml` — mention the new value in the `format` input description.

## 4. Tests (required)

- `tests/test_formatting.py` — round-trip: render records, then
  `count_rendered_records` returns the right count; assert key fields appear.
- `tests/test_diffing.py` — if you added a `load_catalog` branch, cover it.
- Keep coverage >= 85%.

## 5. Docs (same change)

- `docs/cli.md` — Output formats section (with a sample) and the `-f/--format`
  row in the Options table.
- `README.md` — the tagline, Features, and Configuration lines that enumerate
  formats, in both the English and Türkçe sections.
- `docs/github-action.md` — the `format` input row.
- `CHANGELOG.md` — a bullet under `## Unreleased`.

## 6. Verify

```
python -m ruff check .
python -m mypy
python -m coverage run -m unittest discover -s tests
python -m promptbase_exporter @acb --mode all --format <name> --dry-run
```
