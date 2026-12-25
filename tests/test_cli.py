import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from promptbase_exporter.cli import (
    EXIT_DIFF,
    EXIT_ERROR,
    count_by,
    diff_main,
    main,
    parse_datetime_ms,
)
from promptbase_exporter.client import PromptBaseError, parse_profile_input
from promptbase_exporter.formatting import (
    EXPORT_FORMATS,
    FORMAT_EXTENSIONS,
    format_records,
    same_file,
    write_export,
    write_export_to_path,
)
from promptbase_exporter.models import Profile, PromptRecord
from tests.scratch import use_scratch_working_directory


def setUpModule():
    use_scratch_working_directory()


def record(title, domain, prompt_type, price=0.0, created=1):
    return PromptRecord(
        title=title,
        description=f"{title} description",
        slug=title.lower().replace(" ", "-"),
        prompt_type=prompt_type,
        domain=domain,
        created=created,
        price=price,
    )


class CliTests(unittest.TestCase):
    def test_count_by(self):
        records = [
            record("A", "text", "gpt"),
            record("B", "text", "claude"),
            record("C", "image", "chatgpt-image"),
        ]

        self.assertEqual(count_by(records, "domain"), {"text": 2, "image": 1})

    def test_dry_run_does_not_write_files(self):
        records = [record("A", "text", "gpt")]
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        ), patch("promptbase_exporter.cli.write_rendered") as write_rendered:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["@acb", "--dry-run"])

        self.assertEqual(exit_code, 0)
        write_rendered.assert_not_called()
        self.assertIn("Planned outputs:", stdout.getvalue())
        self.assertIn("all: 1", stdout.getvalue())
        self.assertIn("text: 1", stdout.getvalue())
        self.assertIn("image: 0", stdout.getvalue())
        self.assertIn("Dry run: no files written.", stdout.getvalue())

    def test_list_domains_exits_without_writing(self):
        records = [
            record("A", "text", "gpt"),
            record("B", "image", "chatgpt-image"),
        ]
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        ), patch("promptbase_exporter.cli.write_rendered") as write_rendered:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["@acb", "--list-domains"])

        self.assertEqual(exit_code, 0)
        write_rendered.assert_not_called()
        self.assertIn("Domains:", stdout.getvalue())
        self.assertIn("text: 1", stdout.getvalue())

    def test_output_file_refuses_existing_without_overwrite(self):
        records = [record("A", "text", "gpt")]
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "catalog.json"
            output_path.write_text("[]\n", encoding="utf-8")
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_code = main(["@acb", "--mode", "all", "--output-file", str(output_path)])

        self.assertEqual(exit_code, 1)

    def test_output_file_infers_json_and_writes(self):
        records = [record("A", "text", "gpt")]
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "catalog.json"
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ):
                stdout = io.StringIO()
                with redirect_stdout(stdout):
                    exit_code = main(["@acb", "--mode", "all", "--output-file", str(output_path)])

            self.assertEqual(exit_code, 0)
            self.assertIn('"title": "A"', output_path.read_text(encoding="utf-8"))

    def test_update_file_compares_and_rewrites_existing_catalog(self):
        records = [record("New", "text", "gpt")]
        old_text = "1.\nTitle: Old\nDescription:\nOld description\n"
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "catalog.txt"
            output_path.write_text(old_text, encoding="utf-8")
            stdout = io.StringIO()
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ), redirect_stdout(stdout):
                exit_code = main(["@acb", "--mode", "all", "--update-file", str(output_path)])

            self.assertEqual(exit_code, 0)
            self.assertIn("- Added: 1", stdout.getvalue())
            self.assertIn("Title: New", output_path.read_text(encoding="utf-8"))

    def test_compare_can_fail_on_diff(self):
        records = [record("New", "text", "gpt")]
        with TemporaryDirectory() as directory:
            previous_path = Path(directory) / "catalog.json"
            previous_path.write_text("[]\n", encoding="utf-8")
            stdout = io.StringIO()
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ), redirect_stdout(stdout):
                exit_code = main(
                    [
                        "@acb",
                        "--mode",
                        "all",
                        "--compare",
                        str(previous_path),
                        "--fail-on-diff",
                    ]
                )

        self.assertEqual(exit_code, 2)
        self.assertIn("- Added: 1", stdout.getvalue())

    def test_update_file_rewrites_even_when_fail_on_diff_returns_two(self):
        records = [record("New", "text", "gpt")]
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "catalog.txt"
            output_path.write_text("", encoding="utf-8")
            stdout = io.StringIO()
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ), redirect_stdout(stdout):
                exit_code = main(
                    [
                        "@acb",
                        "--mode",
                        "all",
                        "--update-file",
                        str(output_path),
                        "--fail-on-diff",
                    ]
                )

            self.assertEqual(exit_code, 2)
            self.assertIn("- Added: 1", stdout.getvalue())
            self.assertIn("Title: New", output_path.read_text(encoding="utf-8"))

    def test_since_until_and_limit_filter_selected_records(self):
        records = [
            record(
                "Newest",
                "text",
                "gpt",
                created=parse_datetime_ms("2026-03-01", end_of_day=False),
            ),
            record(
                "Middle",
                "text",
                "gpt",
                created=parse_datetime_ms("2026-02-01", end_of_day=False),
            ),
            record(
                "Oldest",
                "text",
                "gpt",
                created=parse_datetime_ms("2026-01-01", end_of_day=False),
            ),
        ]
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        ):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(
                    [
                        "@acb",
                        "--since",
                        "2026-01-15",
                        "--until",
                        "2026-03-31",
                        "--limit",
                        "1",
                        "--dry-run",
                    ]
                )

        self.assertEqual(exit_code, 0)
        self.assertIn("Selected after filters: 1", stdout.getvalue())

    def test_text_only_mode_alias_writes_text_export(self):
        records = [
            record("A", "text", "gpt"),
            record("B", "image", "chatgpt-image"),
        ]
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        ), patch(
            "promptbase_exporter.cli.format_records", wraps=format_records
        ) as rendered, patch("promptbase_exporter.cli.write_rendered") as write_rendered:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["@acb", "--mode", "text-only"])

        self.assertEqual(exit_code, 0)
        self.assertEqual([record.title for record in rendered.call_args.args[0]], ["A"])
        self.assertEqual(write_rendered.call_args.args[0].name, "acb_text_prompts.txt")

    def test_image_only_mode_alias_writes_image_export(self):
        records = [
            record("A", "text", "gpt"),
            record("B", "image", "chatgpt-image"),
        ]
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        ), patch(
            "promptbase_exporter.cli.format_records", wraps=format_records
        ) as rendered, patch("promptbase_exporter.cli.write_rendered") as write_rendered:
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                exit_code = main(["@acb", "--mode", "image-only"])

        self.assertEqual(exit_code, 0)
        self.assertEqual([record.title for record in rendered.call_args.args[0]], ["B"])
        self.assertEqual(write_rendered.call_args.args[0].name, "acb_image_prompts.txt")

    def test_version_argument_exits(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout), self.assertRaises(SystemExit) as raised:
            main(["--version"])

        self.assertEqual(raised.exception.code, 0)
        self.assertIn("promptbase-export", stdout.getvalue())


class WriteFailureTests(unittest.TestCase):
    """Filesystem write failures must surface as clean errors, not tracebacks."""

    def _fetch(self):
        return patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), [record("A", "text", "gpt")]),
        )

    def test_directory_export_write_failure_reports_error(self):
        with self._fetch(), patch(
            "promptbase_exporter.cli.write_rendered",
            side_effect=OSError("disk full"),
        ):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                exit_code = main(["@acb", "--mode", "all"])

        self.assertEqual(exit_code, 1)
        self.assertIn("could not write export", stderr.getvalue())
        self.assertIn("disk full", stderr.getvalue())

    def test_single_file_write_failure_reports_error(self):
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "catalog.json"
            with self._fetch(), patch(
                "promptbase_exporter.cli.write_rendered",
                side_effect=OSError("read-only file system"),
            ):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_code = main(
                        ["@acb", "--mode", "all", "--output-file", str(output_path)]
                    )

        self.assertEqual(exit_code, 1)
        self.assertIn("could not write", stderr.getvalue())
        self.assertIn("read-only file system", stderr.getvalue())

    def test_diff_report_write_failure_reports_error(self):
        with TemporaryDirectory() as directory:
            previous_path = Path(directory) / "previous.json"
            previous_path.write_text("[]\n", encoding="utf-8")
            diff_path = Path(directory) / "out" / "diff.md"
            with self._fetch(), patch(
                "promptbase_exporter.cli.write_diff_report",
                side_effect=OSError("permission denied"),
            ):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_code = main(
                        [
                            "@acb",
                            "--mode",
                            "all",
                            "--compare",
                            str(previous_path),
                            "--diff-output",
                            str(diff_path),
                        ]
                    )

        self.assertEqual(exit_code, 1)
        self.assertIn("could not write diff report", stderr.getvalue())


class ArgumentValidationTests(unittest.TestCase):
    """Invalid arguments must fail before any network fetch."""

    def _run_expecting_failure(self, argv):
        with patch("promptbase_exporter.cli.fetch_prompts") as fetch:
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                exit_code = main(argv)
        fetch.assert_not_called()
        return exit_code, stderr.getvalue()

    def test_negative_min_price_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(["@acb", "--min-price", "-1"])
        self.assertEqual(exit_code, 1)
        self.assertIn("--min-price cannot be negative", stderr)

    def test_negative_max_price_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(["@acb", "--max-price", "-2"])
        self.assertEqual(exit_code, 1)
        self.assertIn("--max-price cannot be negative", stderr)

    def test_min_price_greater_than_max_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(
            ["@acb", "--min-price", "5", "--max-price", "1"]
        )
        self.assertEqual(exit_code, 1)
        self.assertIn("--min-price cannot be greater than --max-price", stderr)

    def test_non_finite_price_fails_before_fetch(self):
        for flag in ("--min-price", "--max-price"):
            exit_code, stderr = self._run_expecting_failure(["@acb", flag, "nan"])
            self.assertEqual(exit_code, 1)
            self.assertIn(f"{flag} must be a finite number", stderr)

    def test_non_positive_limit_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(["@acb", "--limit", "0"])
        self.assertEqual(exit_code, 1)
        self.assertIn("--limit must be greater than zero", stderr)


class ParseDatetimeTests(unittest.TestCase):
    def test_empty_value_raises(self):
        with self.assertRaises(ValueError):
            parse_datetime_ms("   ", end_of_day=False)

    def test_invalid_value_raises_with_guidance(self):
        for value in ("not-a-date", "2026-13-01", "2026-02-30"):
            with self.assertRaises(ValueError) as raised:
                parse_datetime_ms(value, end_of_day=False)
            self.assertIn("YYYY-MM-DD", str(raised.exception))

    def test_date_only_start_and_end_of_day_bracket_the_day(self):
        start = parse_datetime_ms("2026-01-01", end_of_day=False)
        end = parse_datetime_ms("2026-01-01", end_of_day=True)
        self.assertLess(start, end)
        # The bracket stays within a single 24h window.
        self.assertLess(end - start, 24 * 60 * 60 * 1000)

    def test_date_only_is_interpreted_as_utc_midnight(self):
        self.assertEqual(
            parse_datetime_ms("2026-01-01", end_of_day=False),
            parse_datetime_ms("2026-01-01T00:00:00+00:00", end_of_day=False),
        )

    def test_naive_datetime_is_assumed_utc(self):
        self.assertEqual(
            parse_datetime_ms("2026-01-01T12:00:00", end_of_day=False),
            parse_datetime_ms("2026-01-01T12:00:00Z", end_of_day=False),
        )

    def test_timezone_aware_datetime_is_converted_to_utc(self):
        # 00:00 at +01:00 is the previous day at 23:00 UTC.
        self.assertEqual(
            parse_datetime_ms("2026-01-01T00:00:00+01:00", end_of_day=False),
            parse_datetime_ms("2025-12-31T23:00:00+00:00", end_of_day=False),
        )


class UpdateFileDiffFailureTests(unittest.TestCase):
    """--update-file must not overwrite the catalog when the diff artifact fails,
    while --fail-on-diff stays a distinct, non-fatal exit for the update path."""

    ORIGINAL = "1.\nTitle: Old\nDescription:\nOld description\n"

    def _fetch(self):
        return patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), [record("New", "text", "gpt")]),
        )

    def test_diff_write_failure_does_not_overwrite_update_file(self):
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.txt"
            catalog.write_text(self.ORIGINAL, encoding="utf-8")
            diff_path = Path(directory) / "reports" / "diff.md"
            with self._fetch(), patch(
                "promptbase_exporter.cli.write_diff_report",
                side_effect=OSError("permission denied"),
            ):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_code = main(
                        [
                            "@acb",
                            "--mode",
                            "all",
                            "--update-file",
                            str(catalog),
                            "--diff-output",
                            str(diff_path),
                        ]
                    )

            # The diff artifact failed, so this is an operational error, not a
            # success and not the --fail-on-diff signal.
            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertNotEqual(exit_code, EXIT_DIFF)
            self.assertIn("could not write diff report", stderr.getvalue())
            # Critically, the existing catalog must be left untouched.
            self.assertEqual(catalog.read_text(encoding="utf-8"), self.ORIGINAL)

    def test_fail_on_diff_stays_distinct_and_rewrites_update_file(self):
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.txt"
            catalog.write_text(self.ORIGINAL, encoding="utf-8")
            with self._fetch():
                stdout = io.StringIO()
                stderr = io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    exit_code = main(
                        [
                            "@acb",
                            "--mode",
                            "all",
                            "--update-file",
                            str(catalog),
                            "--fail-on-diff",
                        ]
                    )

            # --fail-on-diff is its own exit code, distinct from an error, and it
            # leaves the update-file rewrite behavior unchanged.
            self.assertEqual(exit_code, EXIT_DIFF)
            self.assertNotEqual(exit_code, EXIT_ERROR)
            self.assertNotIn("could not write", stderr.getvalue())
            self.assertIn("Title: New", catalog.read_text(encoding="utf-8"))


def _quiet_main(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        exit_code = main(argv)
    return exit_code, stdout.getvalue(), stderr.getvalue()


class UpdateFileStrictTests(unittest.TestCase):
    """--update-file rewrites its catalog, so it refuses one with entries that are not
    records (it would drop them). --compare only reads the file and skips them."""

    NOT_RECORDS = {
        "json": json.dumps([{"title": "Old", "slug": "old", "description": "d"}, None]),
        "ndjson": '{"title": "Old", "slug": "old", "description": "d"}\n3\n',
    }

    def _fetch(self):
        return patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), [record("New", "text", "gpt")]),
        )

    def test_update_file_refuses_entries_that_are_not_records_and_keeps_the_file(self):
        for suffix, content in self.NOT_RECORDS.items():
            with self.subTest(format=suffix), TemporaryDirectory() as directory:
                catalog = Path(directory) / f"catalog.{suffix}"
                catalog.write_text(content, encoding="utf-8")
                stderr = io.StringIO()
                with self._fetch(), redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    exit_code = main(["@acb", "--mode", "all", "--update-file", str(catalog)])

                self.assertEqual(exit_code, EXIT_ERROR)
                self.assertIn(f"refusing to rewrite {catalog}", stderr.getvalue())
                self.assertIn("is not a record", stderr.getvalue())
                self.assertEqual(catalog.read_text(encoding="utf-8"), content)

    def test_compare_reads_the_same_catalog_and_skips_those_entries(self):
        content = self.NOT_RECORDS["json"]
        with self._fetch(), TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.json"
            catalog.write_text(content, encoding="utf-8")
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                exit_code = main(
                    ["@acb", "--mode", "all", "--compare", str(catalog),
                     "--output-dir", str(Path(directory) / "out")]
                )
            unchanged = catalog.read_text(encoding="utf-8") == content

        self.assertEqual(exit_code, 0)
        self.assertIn("- Removed: 1", stdout.getvalue())  # the one record was read
        self.assertTrue(unchanged)

    def test_update_file_refuses_text_outside_records_and_keeps_the_file(self):
        stray = {
            "txt": "My notes\n1.\nTitle: Old\nDescription:\nOld description\n",
            "md": (
                "# PromptBase Prompt Export\n\nMy notes\n\n## 1. Old\n\n"
                "- URL: https://promptbase.com/prompt/old\n\nOld description\n"
            ),
        }
        for suffix, content in stray.items():
            with self.subTest(format=suffix), TemporaryDirectory() as directory:
                catalog = Path(directory) / f"catalog.{suffix}"
                catalog.write_text(content, encoding="utf-8")
                stderr = io.StringIO()
                with self._fetch(), redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    exit_code = main(["@acb", "--mode", "all", "--update-file", str(catalog)])

                self.assertEqual(exit_code, EXIT_ERROR)
                self.assertIn(f"refusing to rewrite {catalog}", stderr.getvalue())
                self.assertIn("text outside any record: My notes", stderr.getvalue())
                self.assertEqual(catalog.read_text(encoding="utf-8"), content)

    def test_compare_skips_text_outside_records_without_a_rewrite(self):
        content = "My notes\n1.\nTitle: Old\nDescription:\nOld description\n"
        with self._fetch(), TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.txt"
            catalog.write_text(content, encoding="utf-8")
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                exit_code = main(
                    ["@acb", "--mode", "all", "--compare", str(catalog),
                     "--output-dir", str(Path(directory) / "out")]
                )
            unchanged = catalog.read_text(encoding="utf-8") == content

        self.assertEqual(exit_code, 0)
        self.assertIn("- Removed: 1", stdout.getvalue())
        self.assertTrue(unchanged)

    def test_a_catalog_the_tool_wrote_is_rewritten_unchanged_in_every_mode(self):
        # Each tool-written TXT and Markdown catalog must pass the strict load, so that a
        # rewrite with the same records leaves the same bytes behind.
        records = [
            PromptRecord("Text A", "Body\n\n- one\n- two", "text-a", "gpt", "text", 4, 1.0,
                         item_type="prompt"),
            PromptRecord("Image B", "A picture", "image-b", "midjourney", "image", 3, 0.0,
                         item_type="prompt"),
            PromptRecord("Text C", "Last", "text-c", "gpt", "text", 2, 2.5, item_type="prompt"),
        ]
        bundles = [
            PromptRecord(title, body, slug, "bundle", domain, created, 1.0, item_type="bundle")
            for title, body, slug, domain, created in (
                ("Pack One", "First", "pack-one", "text", 3),
                ("Pack Two", "Second", "pack-two", "image", 2),
            )
        ]
        for item_list, item_type in ((records, "prompt"), (bundles, "bundle")):
            for export_format in ("txt", "markdown"):
                for mode in ("all", "text", "image"):
                    with self.subTest(item_type=item_type, format=export_format, mode=mode):
                        suffix = "txt" if export_format == "txt" else "md"
                        with self._fetch_items(item_list), TemporaryDirectory() as tmp:
                            catalog = Path(tmp) / f"catalog.{suffix}"
                            first, _, _ = _quiet_main(
                                ["@acb", "--mode", mode, "--format", export_format,
                                 "--item-type", item_type, "--output-file", str(catalog)]
                            )
                            written = catalog.read_bytes()
                            second, _, stderr = _quiet_main(
                                ["@acb", "--mode", mode, "--item-type", item_type,
                                 "--update-file", str(catalog)]
                            )
                            rewritten = catalog.read_bytes()

                        self.assertEqual(first, 0)
                        self.assertEqual(second, 0, stderr)
                        self.assertEqual(rewritten, written)

    def _fetch_items(self, records):
        return patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), records),
        )


class TxtHeaderLimitTests(unittest.TestCase):
    """A TXT description that looks like a record header cannot be written unambiguously,
    so the export is refused by validation (see the note on TXT in formatting.py)."""

    def test_a_description_that_looks_like_a_txt_record_fails_validation(self):
        prompt = PromptRecord(
            "Text One", "Intro.\n2.\nTitle: x\nDescription:\nmore", "one", "gpt", "text", 1, 0.0
        )
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), [prompt]),
        ), TemporaryDirectory() as directory:
            stderr = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                exit_code = main(
                    ["@acb", "--mode", "all", "--format", "txt",
                     "--output-file", str(Path(directory) / "out.txt")]
                )

        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("validation failed", stderr.getvalue())


class ValidateBeforeReplaceTests(unittest.TestCase):
    """A single-file export is checked as rendered text before the destination is
    touched: a catalog that would fail its read-back check must not replace the file."""

    # TXT and Markdown cannot quote a description, so these render more records than
    # the one selected, and the check refuses them.
    BAD_TXT = PromptRecord(
        "New", "Intro.\n2.\nTitle: x\nDescription:\nmore", "new", "gpt", "text", 1, 0.0
    )
    BAD_MARKDOWN = PromptRecord(
        "New", "Intro.\n\n## 9. Fake\n\n- URL: https://example.com/x", "new", "gpt", "text", 1, 0.0
    )

    def _run(self, argv, bad_record):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), [bad_record]),
        ), redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(argv)
        return exit_code, stderr.getvalue()

    def test_failing_update_file_keeps_the_old_catalog_bytes(self):
        cases = (
            ("txt", "catalog.txt", self.BAD_TXT),
            ("markdown", "catalog.md", self.BAD_MARKDOWN),
        )
        for export_format, name, bad_record in cases:
            with self.subTest(format=export_format), TemporaryDirectory() as directory:
                catalog = Path(directory) / name
                original = format_records([record("Old", "text", "gpt")], export_format).encode()
                catalog.write_bytes(original)
                exit_code, stderr = self._run(
                    ["@acb", "--mode", "all", "--update-file", str(catalog)], bad_record
                )

                self.assertEqual(exit_code, EXIT_ERROR)
                self.assertIn(f"validation failed for {catalog}", stderr)
                self.assertEqual(catalog.read_bytes(), original)
                self.assertEqual([path.name for path in Path(directory).iterdir()], [name])

    def test_failing_output_file_keeps_the_existing_file_bytes(self):
        original = b"keep me\n"
        with TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.txt"
            target.write_bytes(original)
            exit_code, stderr = self._run(
                ["@acb", "--mode", "all", "--output-file", str(target), "--overwrite"],
                self.BAD_TXT,
            )

            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("validation failed", stderr)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual([path.name for path in Path(directory).iterdir()], ["catalog.txt"])

    def test_a_txt_tail_the_reader_would_drop_is_refused_before_the_write(self):
        tail = PromptRecord("New", "desc\n9.\nTitle: z", "new", "gpt", "text", 1, 0.0)
        with TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.txt"
            exit_code, stderr = self._run(
                ["@acb", "--mode", "all", "--output-file", str(target)], tail
            )

            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("not read back as part of a record", stderr)
            self.assertFalse(target.exists())

    def test_failing_output_file_writes_nothing_when_the_file_is_new(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "catalog.txt"
            exit_code, stderr = self._run(
                ["@acb", "--mode", "all", "--output-file", str(target)], self.BAD_TXT
            )

            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("validation failed", stderr)
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_passing_single_file_export_writes_the_same_bytes_as_before(self):
        # Newest first, so the selection order equals the order written directly.
        records = [
            record("Third", "text", "gpt", created=3),
            record("Second", "image", "midjourney", created=2),
            record("First", "text", "claude", created=1),
        ]
        with TemporaryDirectory() as directory:
            for export_format in EXPORT_FORMATS:
                with self.subTest(format=export_format), patch(
                    "promptbase_exporter.cli.fetch_prompts",
                    return_value=(Profile(username="acb", uid="uid-1"), records),
                ):
                    extension = FORMAT_EXTENSIONS[export_format]
                    target = Path(directory) / f"out.{extension}"
                    exit_code, _, _ = _quiet_main(
                        ["@acb", "--mode", "all", "--format", export_format,
                         "--output-file", str(target)]
                    )
                    reference = Path(directory) / f"reference.{extension}"
                    write_export_to_path(reference, records, export_format, overwrite=True)

                    self.assertEqual(exit_code, 0)
                    self.assertEqual(target.read_bytes(), reference.read_bytes())
                    target.unlink()

    def test_passing_update_file_rewrite_writes_the_same_bytes_as_before(self):
        records = [
            record("Second", "text", "gpt", created=2),
            record("First", "text", "gpt", created=1),
        ]
        with TemporaryDirectory() as directory:
            catalog = Path(directory) / "catalog.txt"
            catalog.write_text("1.\nTitle: Old\nDescription:\nOld\n", encoding="utf-8")
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile(username="acb", uid="uid-1"), records),
            ):
                exit_code, _, _ = _quiet_main(
                    ["@acb", "--mode", "all", "--update-file", str(catalog)]
                )
            reference = Path(directory) / "reference.txt"
            write_export_to_path(reference, records, "txt", overwrite=True)

            self.assertEqual(exit_code, 0)
            self.assertEqual(catalog.read_bytes(), reference.read_bytes())


class NewOptionValidationTests(unittest.TestCase):
    _run_expecting_failure = ArgumentValidationTests._run_expecting_failure

    def test_negative_min_sales_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(["@acb", "--min-sales", "-1"])
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--min-sales cannot be negative", stderr)

    def test_invalid_min_rating_fails_before_fetch(self):
        for value, message in (
            ("nan", "--min-rating must be a finite number"),
            ("-0.5", "--min-rating cannot be negative"),
        ):
            exit_code, stderr = self._run_expecting_failure(["@acb", "--min-rating", value])
            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn(message, stderr)

    def test_csv_safe_requires_csv_format(self):
        exit_code, stderr = self._run_expecting_failure(
            ["@acb", "--csv-safe", "--format", "json"]
        )
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--csv-safe requires --format csv", stderr)

    def test_csv_safe_rejects_inferred_non_csv_output_file(self):
        exit_code, stderr = self._run_expecting_failure(
            ["@acb", "--mode", "all", "--csv-safe", "--output-file", "out.json"]
        )
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--csv-safe requires --format csv", stderr)

    def test_single_catalog_options_reject_several_profiles(self):
        for option in (["--compare", "a.json"], ["--output-file", "a.json"]):
            exit_code, stderr = self._run_expecting_failure(
                ["@acb", "@other", "--mode", "all", *option]
            )
            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("take a single profile", stderr)

    def test_compare_csv_safe_requires_a_csv_comparison_catalog(self):
        for extra in ([], ["--compare", "old.json"]):
            exit_code, stderr = self._run_expecting_failure(
                ["@acb", "--mode", "all", "--compare-csv-safe", *extra]
            )
            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("--compare-csv-safe requires a CSV", stderr)

    def test_blank_profile_is_rejected(self):
        exit_code, stderr = self._run_expecting_failure(["  "])
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("profile cannot be empty", stderr)

    def test_update_file_rejects_a_format_that_disagrees_with_its_extension(self):
        # JSON written into catalog.csv would be read back as CSV next run.
        with TemporaryDirectory() as tmp:
            catalog = Path(tmp) / "catalog.csv"
            catalog.write_text("title\n", encoding="utf-8")
            exit_code, stderr = self._run_expecting_failure(
                ["@acb", "--mode", "all", "--update-file", str(catalog), "--format", "json"]
            )
            original = catalog.read_text(encoding="utf-8")
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--format json does not match the --update-file extension .csv", stderr)
        self.assertEqual(original, "title\n")

    def test_compare_and_update_file_together_are_refused(self):
        # --update-file compares with the file it rewrites; --compare used to be ignored.
        with TemporaryDirectory() as tmp:
            old = Path(tmp) / "old.json"
            old.write_text("[]", encoding="utf-8")
            catalog = Path(tmp) / "catalog.json"
            catalog.write_text("[]", encoding="utf-8")
            exit_code, stderr = self._run_expecting_failure(
                ["@acb", "--mode", "all", "--compare", str(old), "--update-file", str(catalog)]
            )
            untouched = catalog.read_text(encoding="utf-8")
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--compare and --update-file cannot be used together", stderr)
        self.assertEqual(untouched, "[]")

    def test_update_file_accepts_a_matching_format(self):
        with TemporaryDirectory() as tmp:
            catalog = Path(tmp) / "catalog.md"
            write_export_to_path(catalog, [record("A", "text", "gpt")], "markdown", overwrite=True)
            stdout = io.StringIO()
            with patch(
                "promptbase_exporter.cli.fetch_prompts",
                return_value=(Profile("acb", "uid"), [record("A", "text", "gpt")]),
            ), redirect_stdout(stdout):
                exit_code = main(
                    ["@acb", "--mode", "all", "--update-file", str(catalog),
                     "--format", "markdown"]
                )
        self.assertEqual(exit_code, 0)
        self.assertIn("Unchanged: 1", stdout.getvalue())


class MultiProfileTests(unittest.TestCase):
    PROFILES = {
        "@acb": (Profile(username="acb", uid="u1"), [record("A text", "text", "gpt")]),
        "@bob": (Profile(username="bob", uid="u2"), [record("B image", "image", "midjourney")]),
    }

    def _fetch(self, profile_input, extra_fields=(), item_type="prompt"):
        if profile_input not in self.PROFILES:
            raise PromptBaseError(f"Profile not found: {profile_input}")
        return self.PROFILES[profile_input]

    def test_exports_every_profile_with_one_timestamp(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts", side_effect=self._fetch
        ) as fetch:
            exit_code, stdout, _ = _quiet_main(
                ["@acb", "@bob", "@acb", "-o", directory, "--mode", "all",
                 "--timestamp-filenames"]
            )
            names = sorted(path.name for path in Path(directory).iterdir())

        self.assertEqual(exit_code, 0)
        # The duplicate @acb is fetched once.
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ["@acb", "@bob"])
        self.assertEqual(len(names), 2)
        self.assertTrue(names[0].startswith("acb_all_prompts_"))
        self.assertTrue(names[1].startswith("bob_all_prompts_"))
        self.assertEqual(names[0].removeprefix("acb"), names[1].removeprefix("bob"))
        self.assertIn("Profile: @acb", stdout)
        self.assertIn("Profile: @bob", stdout)

    def test_failed_profile_does_not_stop_the_others(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts", side_effect=self._fetch
        ):
            exit_code, _, stderr = _quiet_main(
                ["@missing", "@bob", "-o", directory, "--mode", "all"]
            )
            written = [path.name for path in Path(directory).iterdir()]

        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("Profile not found: @missing", stderr)
        self.assertEqual(written, ["bob_all_prompts.txt"])


class NewOptionBehaviourTests(unittest.TestCase):
    def test_min_sales_and_min_rating_filter_the_export(self):
        records = [
            PromptRecord("Popular", "d", "popular", "gpt", "text", 3, 1.0, sales=9, rating=4.8),
            PromptRecord("Unsold", "d", "unsold", "gpt", "text", 2, 1.0, sales=0, rating=0.0),
            PromptRecord("Mediocre", "d", "meh", "gpt", "text", 1, 1.0, sales=9, rating=3.0),
        ]
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), records),
        ):
            output = Path(directory) / "out.json"
            exit_code, _, _ = _quiet_main(
                ["@acb", "--mode", "all", "--min-sales", "1", "--min-rating", "4",
                 "--output-file", str(output)]
            )
            slugs = [item["slug"] for item in json.loads(output.read_text(encoding="utf-8"))]

        self.assertEqual(exit_code, 0)
        self.assertEqual(slugs, ["popular"])

    def test_update_file_reads_safe_csv_only_when_told(self):
        records = [PromptRecord("=cmd", "d", "x", "gpt", "text", 1, 0.0)]
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), records),
        ):
            catalog = Path(directory) / "catalog.csv"
            base = ["@acb", "--mode", "all", "--quiet"]
            first, _, _ = _quiet_main([*base, "--csv-safe", "--output-file", str(catalog)])
            update = [*base, "--fail-on-diff", "--update-file", str(catalog), "--csv-safe"]
            # Declared safe: the escaped "'=cmd" is restored and nothing changed.
            safe_run, _, _ = _quiet_main([*update, "--compare-csv-safe"])
            # Not declared: the cell is read verbatim, so the title differs.
            plain_run, _, _ = _quiet_main(update)

        self.assertEqual((first, safe_run, plain_run), (0, 0, EXIT_DIFF))

    def test_safe_output_compared_with_a_plain_csv_keeps_real_apostrophes(self):
        # Codex: --csv-safe on the output must not change how a plain
        # comparison catalog is read.
        records = [PromptRecord("'=SUM(A1)", "d", "s", "gpt", "text", 1, 1.0)]
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), records),
        ):
            plain = write_export(Path(directory), "old", "all", records, "csv")
            exit_code, _, stderr = _quiet_main(
                ["@acb", "--mode", "all", "--format", "csv", "--csv-safe", "--compare",
                 str(plain), "--fail-on-diff", "-o", str(Path(directory) / "out"), "--quiet"]
            )
            written = (Path(directory) / "out" / "acb_all_prompts.csv").read_text(
                encoding="utf-8"
            )

        self.assertEqual(exit_code, 0, stderr)
        # The new file is still protected.
        self.assertIn("''=SUM(A1)", written)

    def test_compare_csv_safe_works_with_non_csv_output(self):
        records = [PromptRecord("=A", "d", "a", "gpt", "text", 1, 1.0)]
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), records),
        ):
            safe = write_export(Path(directory), "old", "all", records, "csv", csv_safe=True)
            exit_code, _, stderr = _quiet_main(
                ["@acb", "--mode", "all", "--compare", str(safe), "--compare-csv-safe",
                 "--fail-on-diff", "-o", str(Path(directory) / "out"), "--quiet"]
            )

        self.assertEqual(exit_code, 0, stderr)

    def test_csv_safe_output_file(self):
        records = [PromptRecord("=cmd", "d", "x", "gpt", "text", 1, 0.0)]
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), records),
        ):
            output = Path(directory) / "out.csv"
            exit_code, _, _ = _quiet_main(
                ["@acb", "--mode", "all", "--csv-safe", "--output-file", str(output)]
            )
            text = output.read_text(encoding="utf-8")

        self.assertEqual(exit_code, 0)
        self.assertIn("'=cmd", text)

    def test_repeated_diff_output_writes_markdown_and_json(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [record("New", "text", "gpt")]),
        ):
            catalog = Path(directory) / "catalog.txt"
            catalog.write_text("1.\nTitle: Old\nDescription:\nOld\n", encoding="utf-8")
            markdown = Path(directory) / "diff.md"
            report = Path(directory) / "diff.json"
            exit_code, stdout, _ = _quiet_main(
                ["@acb", "--mode", "all", "--compare", str(catalog),
                 "--diff-output", str(markdown), "--diff-output", str(report),
                 "--output-dir", str(Path(directory) / "out")]
            )
            data = json.loads(report.read_text(encoding="utf-8"))
            markdown_text = markdown.read_text(encoding="utf-8")

        self.assertEqual(exit_code, 0)
        self.assertEqual(data["summary"], {"added": 1, "removed": 1, "changed": 0, "unchanged": 0})
        self.assertIn("- Added: 1", markdown_text)
        self.assertEqual(stdout.count("Wrote diff report"), 2)

    def test_html_export_validates(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [record("A", "text", "gpt")]),
        ):
            exit_code, stdout, _ = _quiet_main(["@acb", "-o", directory, "--format", "html"])
            written = sorted(path.name for path in Path(directory).iterdir())

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            written,
            ["acb_all_prompts.html", "acb_image_prompts.html", "acb_text_prompts.html"],
        )
        self.assertIn("Wrote  text:    1 prompts", stdout)

    def test_unreadable_written_file_is_a_validation_error(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [record("A", "text", "gpt")]),
        ), patch(
            "promptbase_exporter.cli.count_rendered_records",
            side_effect=ValueError("HTML catalog lists 0 prompts but embeds 1 records"),
        ):
            exit_code, _, stderr = _quiet_main(["@acb", "-o", directory, "--mode", "all"])

        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("validation failed", stderr)
        self.assertIn("embeds 1 records", stderr)


class DirectoryExportCheckTests(unittest.TestCase):
    """A directory export is checked before any of its files is written."""

    # Its TXT rendering holds a line "2." then "Title:", which reads back as a second record.
    SMUGGLED = "Intro\n2.\nTitle: Injected\nDescription:\nBody"

    def _records(self):
        return [
            PromptRecord("A", self.SMUGGLED, "a", "gpt", "text", 2, 0.0),
            PromptRecord("B", "B description", "b", "chatgpt-image", "image", 1, 0.0),
        ]

    def _run_split(self, directory):
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="uid-1"), self._records()),
        ):
            return _quiet_main(["@acb", "-o", str(directory), "--mode", "split"])

    def test_failed_check_leaves_existing_exports_untouched(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = {mode: f"previous {mode}\n" for mode in ("all", "text")}
            for mode, text in old.items():
                (root / f"acb_{mode}_prompts.txt").write_text(text, encoding="utf-8")

            exit_code, _, stderr = self._run_split(root)

            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn("validation failed", stderr)
            for mode, text in old.items():
                kept = (root / f"acb_{mode}_prompts.txt").read_text(encoding="utf-8")
                self.assertEqual(kept, text)
            # The image export passes its own check, but a failure in another mode
            # stops every write, so it is not created either.
            self.assertFalse((root / "acb_image_prompts.txt").exists())

    def test_failed_check_creates_no_output_directory(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "not-yet"

            exit_code, _, _ = self._run_split(target)

            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertFalse(target.exists())

    def test_successful_export_bytes_match_the_renderer(self):
        plain = [PromptRecord("Plain", "Plain description", "plain", "gpt", "text", 1, 0.0)]
        for export_format in ("txt", "markdown", "json", "csv", "html"):
            with self.subTest(export_format=export_format), TemporaryDirectory() as directory:
                with patch(
                    "promptbase_exporter.cli.fetch_prompts",
                    return_value=(Profile(username="acb", uid="uid-1"), plain),
                ):
                    exit_code, _, _ = _quiet_main(
                        ["@acb", "-o", directory, "--mode", "all", "--format", export_format]
                    )
                written = Path(directory) / f"acb_all_prompts.{FORMAT_EXTENSIONS[export_format]}"
                self.assertEqual(exit_code, 0)
                self.assertEqual(
                    written.read_bytes(),
                    format_records(plain, export_format).encode("utf-8"),
                )


class DiffCommandTests(unittest.TestCase):
    def _catalogs(self, directory, previous, current):
        records_a = [PromptRecord(t, "d", t.lower(), "gpt", "text", 1, p) for t, p in previous]
        records_b = [PromptRecord(t, "d", t.lower(), "gpt", "text", 1, p) for t, p in current]
        old = write_export(Path(directory) / "old", "acb", "all", records_a, "csv")
        new = write_export(Path(directory) / "new", "acb", "all", records_b, "html")
        return old, new

    def _run(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = diff_main(argv)
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_identical_catalogs_across_formats(self):
        with TemporaryDirectory() as directory:
            old, new = self._catalogs(directory, [("A", 2.0)], [("A", 2.0)])
            exit_code, stdout, _ = self._run([str(old), str(new), "--fail-on-diff"])

        self.assertEqual(exit_code, 0)
        self.assertIn("- Unchanged: 1", stdout)

    def test_changes_exit_two_with_fail_on_diff_and_write_json(self):
        with TemporaryDirectory() as directory:
            old, new = self._catalogs(directory, [("A", 2.0), ("B", 1.0)], [("A", 3.0)])
            report = Path(directory) / "diff.json"
            exit_code, stdout, _ = self._run(
                [str(old), str(new), "--fail-on-diff", "--quiet", "--diff-output", str(report)]
            )
            data = json.loads(report.read_text(encoding="utf-8"))

        self.assertEqual(exit_code, EXIT_DIFF)
        self.assertEqual(stdout, "")
        self.assertEqual(data["summary"]["removed"], 1)
        self.assertEqual(data["changed"][0]["fields"]["price"], {"previous": 2.0, "current": 3.0})

    def test_changes_without_fail_on_diff_exit_zero(self):
        with TemporaryDirectory() as directory:
            old, new = self._catalogs(directory, [("A", 2.0)], [("B", 2.0)])
            exit_code, stdout, _ = self._run([str(old), str(new)])

        self.assertEqual(exit_code, 0)
        self.assertIn("- Added: 1", stdout)

    def test_per_input_csv_safe_flags(self):
        # Codex: a safe CSV and a plain CSV must be comparable in either order.
        records = [PromptRecord("=A", "d", "a", "gpt", "text", 1, 1.0),
                   PromptRecord("'=B", "d", "b", "gpt", "text", 2, 1.0)]
        with TemporaryDirectory() as directory:
            safe = write_export(Path(directory) / "s", "x", "all", records, "csv", csv_safe=True)
            plain = write_export(Path(directory) / "p", "x", "all", records, "csv")
            runs = {
                "safe->plain": [str(safe), str(plain), "--previous-csv-safe"],
                "plain->safe": [str(plain), str(safe), "--current-csv-safe"],
                "safe->safe": [str(safe), str(safe), "--previous-csv-safe",
                               "--current-csv-safe"],
            }
            codes = {
                name: self._run([*argv, "--fail-on-diff", "--quiet"])[0]
                for name, argv in runs.items()
            }
            undeclared, _, _ = self._run([str(safe), str(plain), "--fail-on-diff", "--quiet"])

        self.assertEqual(codes, {"safe->plain": 0, "plain->safe": 0, "safe->safe": 0})
        self.assertEqual(undeclared, EXIT_DIFF)

    def test_missing_catalog_is_an_error(self):
        with TemporaryDirectory() as directory:
            exit_code, _, stderr = self._run(
                [str(Path(directory) / "none.json"), str(Path(directory) / "none2.json")]
            )

        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("could not load catalog", stderr)

    def test_report_write_failure_is_an_error(self):
        with TemporaryDirectory() as directory:
            old, new = self._catalogs(directory, [("A", 2.0)], [("A", 2.0)])
            with patch(
                "promptbase_exporter.cli.write_diff_report", side_effect=OSError("read-only")
            ):
                exit_code, _, stderr = self._run(
                    [str(old), str(new), "--diff-output", str(Path(directory) / "d.md")]
                )

        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("could not write diff report", stderr)


class ExtraFieldsCliTests(unittest.TestCase):
    _run_expecting_failure = ArgumentValidationTests._run_expecting_failure

    def test_unknown_field_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(
            ["@acb", "--format", "json", "--extra-fields", "tags,bogus"]
        )
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("unknown extra field(s): bogus", stderr)

    def test_txt_format_fails_before_fetch(self):
        for argv in (["--extra-fields", "tags"], ["--format", "txt", "--extra-fields", "all"]):
            exit_code, stderr = self._run_expecting_failure(["@acb", *argv])
            self.assertEqual(exit_code, EXIT_ERROR)
            self.assertIn(
                "--extra-fields needs --format markdown, json, ndjson, csv, or html", stderr
            )

    def test_inferred_txt_output_file_fails_before_fetch(self):
        exit_code, stderr = self._run_expecting_failure(
            ["@acb", "--mode", "all", "--output-file", "out.txt", "--extra-fields", "tags"]
        )
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("--extra-fields needs", stderr)

    def test_fields_are_fetched_and_written(self):
        extra = PromptRecord(
            "A", "d", "a", "gpt", "text", 1, 1.0, tags=("x",), engine="gpt-5", unique_sales=2
        )
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [extra]),
        ) as fetch:
            output = Path(directory) / "out.json"
            exit_code, _, _ = _quiet_main(
                ["@acb", "--mode", "all", "--extra-fields", "unique-sales,tags",
                 "--output-file", str(output)]
            )
            data = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(fetch.call_args.kwargs["extra_fields"], ("tags", "unique_sales"))
        self.assertEqual(data[0]["tags"], ["x"])
        self.assertEqual(data[0]["unique_sales"], 2)
        self.assertNotIn("engine", data[0])

    def test_default_run_requests_no_extra_fields(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [record("A", "text", "gpt")]),
        ) as fetch:
            exit_code, _, _ = _quiet_main(["@acb", "--mode", "all", "-o", directory])
        self.assertEqual(exit_code, 0)
        self.assertEqual(fetch.call_args.kwargs["extra_fields"], ())


class ItemTypeCliTests(unittest.TestCase):
    _run_expecting_failure = ArgumentValidationTests._run_expecting_failure

    def _bundle(self):
        return PromptRecord("Kit", "d", "kit", "gpt", "text", 1, 4.0, item_type="bundle")

    def test_unknown_kind_is_rejected_by_the_parser(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            main(["@acb", "--item-type", "skill"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("invalid choice: 'skill'", stderr.getvalue())

    def test_bundles_are_fetched_and_written_under_their_own_name(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [self._bundle()]),
        ) as fetch:
            exit_code, stdout, _ = _quiet_main(
                ["@acb", "--item-type", "bundle", "--format", "json", "-o", directory]
            )
            written = sorted(path.name for path in Path(directory).iterdir())
            data = json.loads((Path(directory) / "acb_all_bundles.json").read_text("utf-8"))
        self.assertEqual(exit_code, 0)
        self.assertEqual(fetch.call_args.kwargs["item_type"], "bundle")
        self.assertEqual(
            written,
            ["acb_all_bundles.json", "acb_image_bundles.json", "acb_text_bundles.json"],
        )
        self.assertEqual(data[0]["item_type"], "bundle")
        self.assertEqual(data[0]["url"], "https://promptbase.com/bundle/kit")
        self.assertIn("Approved bundles found: 1", stdout)
        self.assertIn("1 bundles ->", stdout)

    def test_default_run_asks_for_prompts(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [record("A", "text", "gpt")]),
        ) as fetch:
            exit_code, stdout, _ = _quiet_main(["@acb", "--mode", "all", "-o", directory])
            written = sorted(path.name for path in Path(directory).iterdir())
        self.assertEqual(exit_code, 0)
        self.assertEqual(fetch.call_args.kwargs["item_type"], "prompt")
        self.assertEqual(written, ["acb_all_prompts.txt"])
        self.assertIn("Approved prompts found: 1", stdout)

    def test_no_listings_of_the_kind_is_reported_by_name(self):
        with patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), []),
        ):
            exit_code, _, stderr = _quiet_main(["@acb", "--item-type", "app", "--dry-run"])
        self.assertEqual(exit_code, EXIT_ERROR)
        self.assertIn("no approved apps found for @acb", stderr)

    def test_update_file_rewrites_a_bundle_catalog_in_place(self):
        with TemporaryDirectory() as directory, patch(
            "promptbase_exporter.cli.fetch_prompts",
            return_value=(Profile(username="acb", uid="u"), [self._bundle()]),
        ):
            catalog = Path(directory) / "acb_all_bundles.md"
            first, _, _ = _quiet_main(
                ["@acb", "--item-type", "bundle", "--mode", "all", "--output-file", str(catalog)]
            )
            second, stdout, _ = _quiet_main(
                ["@acb", "--item-type", "bundle", "--mode", "all", "--fail-on-diff",
                 "--update-file", str(catalog)]
            )
        self.assertEqual((first, second), (0, 0))
        self.assertIn("Unchanged: 1", stdout)


class OneRun:
    """Runs a command in a scratch directory with the given records as the profile's."""

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def path(self, name):
        return str(self.root / name)

    def write(self, name, records, **options):
        path = self.root / name
        write_export_to_path(
            path, records, FORMATS_BY_SUFFIX[path.suffix.lower()], overwrite=True, **options
        )
        return str(path)

    def files(self):
        return {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*") if path.is_file()
        }

    def run_pb(self, argv, records, **kwargs):
        def fetch(profile_input, extra_fields=(), item_type="prompt"):
            self.fetched.append(profile_input)
            return Profile(parse_profile_input(profile_input), "u"), list(records)

        self.fetched = []
        with patch("promptbase_exporter.cli.fetch_prompts", side_effect=fetch):
            return _quiet_main([*argv, "-o", self.path("out")])


FORMATS_BY_SUFFIX = {".json": "json", ".csv": "csv", ".md": "markdown", ".txt": "txt"}
A, B = record("A", "text", "gpt"), record("B", "text", "gpt")


class DiffOutputCollisionTests(OneRun, unittest.TestCase):
    """A report must never replace a catalog of the same run."""

    def test_a_report_on_another_file_of_the_run_is_refused_before_the_fetch(self):
        catalog = self.write("cat.json", [A, B])
        dotted = str(self.root / "sub" / ".." / "cat.json")
        new = self.path("n.json")
        cases = {
            "compare": ["--compare", catalog, "--diff-output", catalog],
            "another spelling": ["--compare", catalog, "--diff-output", dotted],
            "update-file": ["--update-file", catalog, "--diff-output", catalog],
            "output-file": ["--compare", catalog, "--output-file", new, "--diff-output", new],
            "given twice": ["--compare", catalog, "--diff-output", self.path("d.md"),
                            "--diff-output", self.path("d.md")],
        }
        if os.path.normcase("A") == "a":
            cases["case"] = ["--compare", catalog, "--diff-output", self.path("CAT.JSON")]
        before = self.files()
        for name, argv in cases.items():
            with self.subTest(name):
                code, _, stderr = self.run_pb(["@acb", "--mode", "all", *argv], [A])
                self.assertEqual(code, EXIT_ERROR)
                self.assertIn("error: --diff-output", stderr)
                self.assertEqual(self.fetched, [])
                self.assertEqual(self.files(), before)

    def test_a_link_to_the_catalog_is_the_catalog(self):
        catalog = self.write("cat.json", [A, B])
        link = self.root / "link.json"
        try:
            os.link(catalog, link)
        except OSError as exc:
            self.skipTest(f"no hard links here: {exc}")
        code, _, stderr = self.run_pb(
            ["@acb", "--mode", "all", "--compare", catalog, "--diff-output", str(link)], [A]
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("choose another path", stderr)

    def test_a_report_on_the_generated_export_is_refused_before_it_is_written(self):
        catalog = self.write("cat.json", [A, B])
        before = self.files()
        code, _, stderr = self.run_pb(
            ["@acb", "--mode", "all", "--format", "json", "--compare", catalog,
             "--diff-output", self.path("out/acb_all_prompts.json")], [A]
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("choose another path", stderr)
        self.assertEqual(self.files(), before)

    def test_pb_diff_refuses_a_report_on_either_input(self):
        old, new = self.write("old.json", [A]), self.write("new.json", [B])
        before = self.files()
        for reports in ([old], [new], [self.path("d.md"), self.path("d.md")]):
            with self.subTest(reports=reports):
                argv = [token for report in reports for token in ("--diff-output", report)]
                code, _, stderr = DiffCommandTests._run(self, [old, new, *argv])
                self.assertEqual(code, EXIT_ERROR)
                self.assertIn("error: --diff-output", stderr)
                self.assertEqual(self.files(), before)

    def test_a_report_path_that_names_no_file_is_an_error(self):
        old, new = self.write("old.json", [A]), self.write("new.json", [B])
        code, _, stderr = self.run_pb(
            ["@acb", "--mode", "all", "--compare", old, "--diff-output", "."], [A]
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("could not write diff report", stderr)
        code, _, stderr = DiffCommandTests._run(self, [old, new, "--diff-output", "."])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("could not write diff report", stderr)


class DryRunTests(OneRun, unittest.TestCase):
    """A dry run ends the way the real run would, and writes nothing."""

    def dry(self, argv, records):
        before = self.files()
        result = self.run_pb(["@acb", "--mode", "all", "--dry-run", *argv], records)
        self.assertEqual(self.files(), before)
        return result

    def test_the_comparison_runs_and_decides_the_exit_code(self):
        catalog = self.write("cat.json", [A])
        for flag in ("--compare", "--update-file"):
            with self.subTest(flag):
                code, out, _ = self.dry([flag, catalog, "--fail-on-diff"], [A, B])
                self.assertEqual(code, EXIT_DIFF)
                self.assertIn("- Added: 1", out)
                self.assertIn("Dry run: no files written.", out)
                self.assertEqual(self.dry([flag, catalog, "--fail-on-diff"], [A])[0], 0)
                self.assertEqual(self.dry([flag, catalog], [A, B])[0], 0)

    def test_a_report_is_not_written_and_the_run_says_so(self):
        catalog = self.write("cat.json", [A])
        code, out, _ = self.dry(
            ["--compare", catalog, "--diff-output", self.path("d.json")], [A, B]
        )
        self.assertEqual(code, 0)
        self.assertIn("--diff-output report", out)

    def test_an_unreadable_catalog_fails(self):
        code, _, stderr = self.dry(["--compare", self.path("gone.json")], [A])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("could not load comparison catalog", stderr)

    def test_an_update_file_is_read_as_strictly_as_in_a_real_run(self):
        catalog = self.root / "cat.json"
        catalog.write_text("[null]", encoding="utf-8")
        code, _, stderr = self.dry(["--update-file", str(catalog)], [A])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("refusing to rewrite", stderr)
        self.assertEqual(self.dry(["--compare", str(catalog)], [A])[0], 0)

    def test_a_catalog_that_would_not_read_back_fails(self):
        bad = PromptRecord("A", "x\n2.\nTitle: y\nDescription:\nz", "a", "gpt", "text", 1, 0.0)
        for argv in ([], ["--output-file", self.path("o.txt")]):
            with self.subTest(argv=argv):
                code, _, stderr = self.dry(argv, [bad])
                self.assertEqual(code, EXIT_ERROR)
                self.assertIn("expected 1, found 2", stderr)

    def test_an_output_file_the_run_would_not_replace_fails(self):
        target = self.write("o.json", [A])
        code, _, stderr = self.dry(["--output-file", target], [A])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("Use --overwrite to replace it.", stderr)
        self.assertEqual(self.dry(["--output-file", target, "--overwrite"], [A])[0], 0)

    def test_listing_counts_does_not_compare(self):
        code, out, _ = self.run_pb(
            ["@acb", "--mode", "all", "--list-types", "--compare", self.path("gone.json")], [A]
        )
        self.assertEqual(code, 0)
        self.assertNotIn("Catalog Diff", out)


class ProfileIdentityTests(OneRun, unittest.TestCase):
    def test_the_spellings_of_one_profile_are_fetched_once(self):
        spellings = ["@acb", "acb", "https://promptbase.com/profile/acb"]
        code, _, _ = self.run_pb([*spellings, "--mode", "all"], [A])
        self.assertEqual((code, self.fetched), (0, ["@acb"]))
        code, _, stderr = self.run_pb(
            [*spellings, "--mode", "all", "--output-file", self.path("x.json")], [A]
        )
        self.assertEqual(code, 0, stderr)

    def test_an_invalid_profile_is_reported_without_stopping_the_others(self):
        code, _, stderr = self.run_pb(["https://evil.example/profile/x", "@acb"], [A])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("must be on promptbase.com", stderr)
        self.assertIn("out/acb_all_prompts.txt", self.files())

    def test_a_second_profile_never_replaces_the_first_ones_export(self):
        names = [("foo", "foo_")]
        if os.path.normcase("F") == "f" or sys.platform == "darwin":
            names.append(("foo", "Foo"))
        for first, second in names:
            for argv in ([], ["--dry-run"], ["--layout", "files"]):
                with self.subTest(second=second, argv=argv):
                    code, _, stderr = self.run_pb([first, second, "--mode", "all", *argv], [A])
                    self.assertEqual(code, EXIT_ERROR)
                    self.assertIn(f"@{second}", stderr)
                    self.assertIn(f"already used for @{first}", stderr)

    def test_a_first_profile_that_wrote_nothing_claims_no_file(self):
        def fetch(profile_input, extra_fields=(), item_type="prompt"):
            if profile_input == "foo":
                raise PromptBaseError("Profile not found: foo")
            return Profile("foo_", "u"), [A]

        with patch("promptbase_exporter.cli.fetch_prompts", side_effect=fetch):
            _, _, stderr = _quiet_main(["foo", "foo_", "--mode", "all", "-o", self.path("out")])
        self.assertNotIn("foo_", stderr)
        self.assertEqual(len(self.files()), 1)


class OverwriteHintTests(OneRun, unittest.TestCase):
    def test_the_hint_is_given_only_when_the_destination_exists(self):
        (self.root / "file").write_text("x", encoding="utf-8")
        inside = str(self.root / "file" / "o.json")
        for extra in ([], ["--overwrite"]):
            code, _, stderr = self.run_pb(
                ["@acb", "--mode", "all", "--output-file", inside, *extra], [A]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("could not write", stderr)
            self.assertNotIn("Use --overwrite", stderr)
        code, _, stderr = self.run_pb(
            ["@acb", "--mode", "all", "--output-file", self.write("there.json", [A])], [A]
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("already exists", stderr)
        self.assertIn("Use --overwrite to replace it.", stderr)

    def test_an_output_path_that_names_no_file_is_an_error(self):
        code, _, stderr = self.run_pb(
            ["@acb", "--mode", "all", "--format", "json", "--output-file", ".", "--overwrite"], [A]
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("could not write", stderr)


class SameFileTests(OneRun, unittest.TestCase):
    def test_letter_case_is_ignored_on_macos_only_while_a_file_is_missing(self):
        upper, lower = self.root / "Q.md", self.root / "q.md"
        with patch("os.path.normcase", side_effect=lambda path: path):
            with patch("sys.platform", "darwin"):
                self.assertTrue(same_file(upper, lower))
                self.assertFalse(same_file(upper, self.root / "r.md"))
            with patch("sys.platform", "linux"):
                self.assertFalse(same_file(upper, lower))

    def test_two_existing_files_are_told_apart(self):
        first, second = self.root / "a.md", self.root / "b.md"
        first.write_text("a", encoding="utf-8")
        second.write_text("a", encoding="utf-8")
        self.assertFalse(same_file(first, second))
        self.assertTrue(same_file(first, self.root / "sub" / ".." / "a.md"))


class ForgottenCompareCsvSafeTests(OneRun, unittest.TestCase):
    BULLETS = PromptRecord("A", "Uses:\n- one\n- two", "a", "gpt", "text", 1, 1.0)

    def rewrite(self, catalog, *argv):
        return self.run_pb(
            ["@acb", "--mode", "all", "--update-file", catalog, "--csv-safe", *argv],
            [self.BULLETS],
        )

    def test_rewriting_a_safe_catalog_without_the_flag_warns(self):
        catalog = self.write("u.csv", [self.BULLETS], csv_safe=True)
        code, out, stderr = self.rewrite(catalog)
        self.assertEqual(code, 0)
        self.assertIn("- Changed: 1", out)
        self.assertIn("Add --compare-csv-safe if it is one", stderr)

        code, out, stderr = self.rewrite(catalog, "--compare-csv-safe")
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("- Changed: 0", out)

    def test_protecting_an_ordinary_catalog_does_not_warn(self):
        catalog = self.write("u.csv", [self.BULLETS])
        code, out, stderr = self.rewrite(catalog)
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("- Changed: 0", out)


class DroppedExtraFieldsTests(OneRun, unittest.TestCase):
    TAGGED = PromptRecord("A", "d", "a", "gpt", "text", 1, 1.0, tags=("x",), engine="e")

    def test_a_rewrite_that_drops_extra_fields_warns(self):
        for name in ("u.json", "u.csv"):
            with self.subTest(name=name):
                catalog = self.write(name, [self.TAGGED], extra_fields=("tags", "engine"))
                code, _, stderr = self.run_pb(
                    ["@acb", "--mode", "all", "--update-file", catalog,
                     "--extra-fields", "tags"], [self.TAGGED]
                )
                self.assertEqual(code, 0)
                self.assertIn("warning: ", stderr)
                self.assertIn("extra fields this run does not write: engine.", stderr)
                self.assertIn("--extra-fields tags,engine", stderr)

    def test_no_warning_when_nothing_is_dropped(self):
        catalog = self.write("u.json", [self.TAGGED], extra_fields=("tags",))
        for argv in (["--update-file", catalog, "--extra-fields", "tags"], ["--compare", catalog]):
            with self.subTest(argv=argv):
                _, _, stderr = self.run_pb(["@acb", "--mode", "all", *argv], [self.TAGGED])
                self.assertEqual(stderr, "")


if __name__ == "__main__":
    unittest.main()
