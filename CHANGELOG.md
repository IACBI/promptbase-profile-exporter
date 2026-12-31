# Changelog

All notable changes to this project will be documented in this file.

## Unreleased

## 0.16.0 - 2026-12-31

### Added

- Themes: `daylight`, `sage`, `midnight`, `graphite`, and `lamplight`, or `system` to follow
  your light or dark setting. The web UI and the HTML catalog have a menu for them. The
  catalog remembers your choice in the browser; the web UI keeps it, when you preview or
  export, in a cookie that holds only the theme name.
- The web UI says "Reading PromptBase" after you press **Preview matches** or **Export**, for
  up to 30 seconds.

### Changed

- The web UI has a new layout. The fields every run needs come first; filters, output
  options, and the comparison fold away and open by themselves when something in them is
  set. On a wide window the results sit beside the form instead of pushing it off the page,
  and a long preview scrolls inside its own table.
- The HTML catalog keeps its search box in view and says next to it how many prompts match.
  **If you keep an HTML catalog under version control, expect the whole file to change on its
  next export**; `--compare` and `--update-file` still read older ones.
- The `pb-history` HTML reports and the project site use the same colours and type, and a
  report gives its snapshot times as `2026-12-31 12:00 UTC`.
- With `--mode text` or `--mode image`, everything is about prompts of that kind: `--limit 10`
  gives ten of them, the summary and the web preview count only them, and a prompt of the
  other kind without a description no longer stops the export. If the profile has none of
  that kind, the run ends with an error instead of writing an empty catalog.
- A CSV catalog with broken quoting or a repeated column name is refused with an error. It used
  to load with wrong values.
- `--since` and `--until`, also in the web form and the Action, refuse a date written without
  separators, such as `20261231`, on every Python version. Python 3.10 already refused it.

### Fixed

- Filtering an HTML catalog of several thousand prompts no longer freezes the page for seconds,
  and a search no longer matches across two fields.
- A very long word in a title wraps on a phone in the HTML catalog.
- A profile whose username has no Latin letter, digit, dot, or hyphen is exported as
  `profile_all_prompts.json` and so on. The name was left out before, and the web UI's
  download link for such a file did not work.
- The Markdown report of `pb-history` escapes the username in its heading.
- `pb-history` compares a percentage alert exactly, so a change right at the threshold counts,
  and its report no longer slows down with the square of the number of profiles.
- Reading a large TXT catalog without the expected header takes time in proportion to its size.
- `pb-convert` reads a deeply nested tag cell as plain text instead of stopping with a traceback.

### Security

- The web UI's one-file-per-prompt layout refuses a catalog folder that is a link to somewhere
  outside the working directory.
- A username with a line break or another control character is refused, so it cannot add lines
  to a catalog or a workflow log.
- The GitHub Action runs its own Python steps in isolated mode, so a file in the checked-out
  repository cannot take the place of a standard library module.

## 0.15.3 - 2026-12-25

### Changed

- Docs: the README says that Python 3.10, past its end of life since October 2026, still
  works until a future minor release, and that a catalog is checked before it is written.
  The workflow examples in `docs/github-action.md` pin the current action releases.
- `--dry-run` now makes the comparison and the read-back check of a real run: with `--compare`
  or `--update-file` it prints the report and exits with `2` under `--fail-on-diff`, and it
  fails where the real run would. It still writes nothing, a `--diff-output` report included.
- `--update-file` warns when the catalog has extra fields that `--extra-fields` does not name,
  since the rewrite drops them.
- A profile is read the same way in every form: percent-encoded URLs are decoded,
  `/profile/acb`, `profile/acb?x=1` and `profile/acb/prompts` work, and one profile given in
  several forms is exported once.
- Docs: `docs/cli.md` and `docs/github-action.md` say that a usage error also exits with `2`,
  and how to tell it from a changed catalog.
- `--csv-safe` also protects a `=`, `+`, `-`, or `@` that follows a `;` or a line break inside
  a cell. Excel splits a CSV there where the system's list separator is `;`, so such text
  could still run as a formula. Bullet lines that start with `-` gain an apostrophe in a safe
  CSV; reading it back as safe restores them. **If you keep a safe catalog up to date, pass
  `--compare-csv-safe` (Action: `compare-csv-safe`) too**: without it, prompts with such
  lines now compare as changed on every run, and `--update-file` warns about it.
- A CSV without a `title` column (another program's file, or a catalog Excel saved with `;`)
  is refused by `--compare`, `--update-file`, and `pb-diff` instead of comparing as unchanged
  or being overwritten. `--update-file` also refuses JSON, NDJSON, and HTML records with
  neither a title nor a slug.
- `pb-convert` stops at text or tags of the wrong type instead of converting them to text or
  dropping them.
- Comparing catalogs is about twice as fast or better and uses less than half the memory when
  listings have their own slugs.
- Bare `https://` and `www.` addresses in titles are escaped in Markdown reports.
- The web UI keeps everything you typed when a run fails: a mistyped price or date no longer
  resets the form. Number errors name the field by its label.
- Web UI preview links open in a new tab, and the page title says what happened ("Error",
  "Preview", "Export complete").
- The web UI's dark-theme accent and error colours, and its field borders and placeholders in
  both themes, have enough contrast to read.

### Fixed

- `--diff-output` can no longer replace a catalog: a path that is also the compared, updated,
  or exported file, an input of `pb-diff`, or another report is refused.
- An error PromptBase reports inside a successful response is retried or reported. It used to
  be skipped, which could leave a catalog short and make `--update-file` remove prompts.
- More network failures (no route to host, malformed HTTP) and out-of-range numbers are
  reported as errors instead of a traceback that stopped the remaining profiles.
- A broken character (a lone surrogate) in a listing no longer crashes `pb-history` or shows
  up as a change on every `--update-file` run.
- A listing title can no longer form a GitHub Actions `##[command]` in the log, nor a listed
  type or domain a `::command`.
- Two usernames that lead to the same file name (`foo` and `foo_`) no longer overwrite each
  other's export in one run; the second is an error.
- `--diff-output .` is an error instead of a traceback, "Use --overwrite" is suggested only
  when the output file itself exists, and a failed check before writing says "found N" instead
  of "wrote N".
- `pb-convert` reports a missing `title`, `description`, or `slug` column instead of writing
  an empty value and a URL without a slug.
- `pb-history report` and `compare` refuse to write their output over the `--db` file.
- `pb-history` shows a rating change without floating-point noise (`+0.05`, not
  `+0.04999999999999982`), and rounds the oldest snapshot's age down in the "no snapshot is N
  days older" error.
- A counter too large for the history file is an error for that profile only; the other
  profiles are still recorded.
- A TXT export whose description would run into the next record is refused instead of being
  written and reported as changed on every later run.
- `pb-diff` and `--compare` no longer lose the first record of a TXT catalog saved with a
  byte order mark, or read an extra Markdown record from a description that holds `- URL:`
  without a space.
- A diff report shows a cleared price as `(empty)`.
- On Windows, a failed write over a read-only file no longer leaves a hidden `.tmp` file
  behind.
- Docs: `pb-convert` reads NDJSON too, and a renamed profile starts a separate history.
- The web UI's form works when the page is opened on a non-loopback address
  (`--host 192.168.1.5` or a wildcard bind); every submit used to be refused with
  "Cross-origin requests are not allowed."
- The web UI refuses a form submitted from a page on another port of the same host by a
  browser that sends no `Sec-Fetch-Site`.
- Opening `/export` directly, for example from a restored tab, goes back to the form instead
  of showing "not found".
- A form of normal size that the web UI refuses gets its error response on Windows, where
  the connection was sometimes reset instead.
- The web UI's error for an unsupported comparison catalog, and its docs, list NDJSON among
  the readable formats.

## 0.15.2 - 2026-11-02

### Changed

- Docs: the Markdown formats keep titles and descriptions verbatim, raw HTML included; `docs/cli.md` and `SECURITY.md` now say so and what to do in renderers that allow it.
- A 429 or 503 response's `Retry-After` (in seconds, up to 30) now sets the wait before the
  retry when it is longer than the built-in backoff.
- Docs: `docs/web-ui.md` says the web UI's 60-second request timeout applies to each read,
  not to the whole request.

### Fixed

- A PromptBase response whose document has the wrong shape (for example a non-numeric
  `integerValue`, or a field map that is not an object) is reported as an error instead of
  crashing the CLI and `pb-history` with a traceback, or the web UI with an unexpected error.
- A CSV export with a description over 131,072 characters is checked and read back instead
  of failing with a `csv` traceback; a CSV the `csv` module cannot parse is now a clean error
  in `--compare`, `--update-file`, `pb-diff`, and `pb-convert`.
- A catalog with a number too large for a float (a JSON price of 400 digits), or JSON nested
  too deeply to parse, is reported as an error by `pb-diff`, `pb-convert`, and `--compare`
  instead of crashing.
- A line break in a listing's domain or type no longer splits its Markdown record: the
  value is written on one line, as the title already was, so the catalog reads back intact.
- `pb-history` reports a hand-edited snapshot time without a UTC offset as an error, and
  writes a non-finite stored number as `inf`/`nan`, instead of crashing.

## 0.15.1 - 2026-10-15

### Changed

- An export is rendered and checked before anything is written, in the CLI and the web UI.
  A failing check (for example a TXT description that holds a record-header line) leaves
  existing exports and the `--update-file` catalog untouched; before, the broken file
  replaced them and the command then failed. `--layout files` still checks after writing.
- `--update-file` refuses to rewrite a catalog it would have to change by dropping data:
  entries that are not records, or, in a TXT or Markdown catalog, stray text outside its
  records. `--compare` still skips them.
- A profile given as a full URL must be on promptbase.com or www.promptbase.com; a URL on
  another host used to be accepted using only its path.
- `pb-diff` and `--compare` pair listings that share a title in near-linear time
  (2,000 same-title records: 44 s before, 0.03 s now). Which records are paired is unchanged.
- `pb-convert` and `pb-diff` read a listing's kind from its URL by one shared rule; a
  `www.promptbase.com` bundle URL is now converted as a bundle, not as a prompt.
- The web UI streams downloads instead of reading the file into memory and serves at most
  32 connections at once. On a bind that is not loopback it accepts requests addressed by an
  IP literal, never by a DNS name other than the loopback names. `--host ""` is now a
  wildcard bind.

### Fixed

- The web UI no longer prints a traceback, or sends a second response, when a client
  disconnects during a response, including a download.
- A TXT catalog whose record has a blank title no longer merges that record into the next
  one when it is read back. A TXT description ending in a record-header-like line used to be
  truncated silently; that export is now refused. Such a description cannot be written to TXT
  (see docs/cli.md).
- A TLS connection cut while reading a response is retried like other dropped connections,
  instead of failing after one attempt.
- `pb-convert` no longer truncates a fractional JSON count (`12.7` became `12`), and refuses
  `Infinity` and `NaN` values instead of crashing or writing invalid JSON.
- `pb-history report --profile` with an invalid profile reports an error instead of a
  traceback.
- A deeply nested `--config` file is reported as a configuration error, not a traceback.

## 0.15.0 - 2026-10-01

### Changed

- `pb-history` reports no longer slow down as the history grows. Every report used to
  add up every listing of every snapshot for the trend chart; each snapshot now
  stores its totals when it is taken. With 30,000 listings and 40 snapshots the
  report took 2.2 s and now takes 0.46 s, the same at any history length (the totals
  alone: 1.6 s, now 1 ms).
- **History format 2.** A file written by 0.14.3 or earlier is still read as it is,
  and its reports are unchanged. The first `pb-history snapshot` into it upgrades it
  in one transaction (0.4 s for 40 snapshots of 30,000 listings), so two scheduled
  runs at once are safe. Afterwards 0.14.3 and earlier refuse the file as a newer
  format; keep one version of the tool per history file.

## 0.14.3 - 2026-10-01

### Added

- A project site on GitHub Pages, https://iacbi.github.io/promptbase-profile-exporter/,
  with a searchable catalog and a trends page rebuilt every day from a public profile
  by the dashboard recipe in docs/github-action.md.

### Changed

- `--layout files` leaves a file alone when it already holds exactly the new text,
  and writes the others several at a time. On Windows, re-exporting 5,000 prompts
  after one change took 8.5 s and now takes 0.9 s, and a first export went from
  6.4 s to 4.4 s. Unchanged files keep their modification time.
- `pb-convert` renders the catalog once and checks it in memory instead of writing
  and re-reading a scratch copy. Converting 30,000 prompts to HTML took 5.4 s and
  now takes 1.7 s (CSV 3.2 s to 1.9 s, NDJSON 2.2 s to 1.4 s), with identical output.
- Faster writing and reading of large catalogs, with byte-identical files:
  - The writers encode once and skip work for extra fields nobody asked for, so the
    HTML writer is about 30% faster.
  - Reading back an HTML catalog (`--compare`, validation) is twice as fast.
  - Reading a TXT catalog is about three times as fast.

### Security

- Release files are built with a hash-pinned setuptools (`python -m build
  --no-isolation`); the build used to fetch whatever setuptools PyPI served at
  release time, and the result was then attested.
- The Action no longer upgrades pip from PyPI before installing the exporter.
- `--layout files` names a prompt whose slug starts with a Windows device name and a
  dot (`con.x`) `con_.x`, not `con.x_`: Windows before 11 opens the device for both.
- Titles printed to the terminal and written into diff and `pb-history` reports drop
  bidirectional control characters, which can make text display in another order
  than it reads.
- A diff report (`--diff-output`) is written atomically and replaces a symbolic link
  at its path instead of writing through it.

## 0.14.2 - 2026-10-01

### Changed

- Comparing catalogs (`--compare`, `--update-file`, `pb-diff`) is about 16x faster on
  large catalogs: text that is already equal is no longer normalised. A 30,000-prompt
  comparison took 7.7 s and now takes 0.5 s, with an identical report.

### Fixed

- `pb-history` writes numbers in full: a gain of 2,000,100 views read `+2.0001e+06`
  in the Markdown and HTML reports, and no digit of a small price is rounded away.
- Two first `pb-history snapshot` runs at the same time on a new file (two
  scheduled jobs) no longer fail: the check and the creation of the file's tables
  run under one write lock. Five of six concurrent runs used to stop with an error.
- A `pb-history` HTML report keeps titles on one line and drops control characters,
  as the Markdown report already did; a history file with an unreadable snapshot
  time is an error, not a traceback.
- `--since` or `--until` with an offset that moves the time past year 1 or 9999
  (`0001-01-01T00:00:00+05:00`) is now an invalid date: the command line stopped
  with an `OverflowError` traceback and the web UI answered with an error 500.
- `--compare` together with `--update-file` is refused. `--update-file` compares with
  the file it rewrites, so the other catalog was ignored without a word.
- A response that is not UTF-8 (from a proxy or a captive portal, say) is retried
  and then reported like any unreadable response, not a traceback; an infinite
  or NaN number in PromptBase's data (a count, price, or rating) is reported as bad
  data instead of a crash or an invalid `Infinity` in a JSON export.
- `@` (or `@@`) alone is an empty profile, not a query for a user with no name.
- A `--config` file saved with a byte order mark is read (Windows Notepad adds one),
  and an option on the command line now replaces one from the file that it excludes
  (`--paid-only` over `free_only`, `--verbose` over `quiet`), as "the command line
  wins" promised; argparse used to stop with a usage error.
- A description that starts with a bulleted list is read back from a Markdown
  catalog. Its "- item" lines were taken for more metadata, so the description came
  back empty and `--compare` or `--update-file` reported a change that never
  happened.
- A TXT export of a listing with an empty title passes its post-write check; the
  count required at least one character after "Title:" and the export failed.
- A text holding a lone surrogate (valid in JSON, not in UTF-8) is written with
  U+FFFD in its place; every writer used to fail after building the whole catalog.
- A CSV tag that itself looks like a JSON list (`["a"]`) is written in the JSON form,
  so it reads back as written; `pb-convert` turned it into `a`.

### Security

- The web UI no longer shows the server's absolute paths: the output directory and
  the written files are shown relative to the working directory, and a failed write
  reports the reason and the relative file instead of the full OS error. The same
  holds for a written file that fails its check and an unreadable comparison catalog.
- Errors the HTTP server produces itself (501 for an unsupported method such as PUT
  or OPTIONS, 400 for a malformed request) now carry the same security headers as
  every other response.

## 0.14.1 - 2026-10-01

### Fixed

- Found by the new fuzzing:
  - A CSV catalog with a row longer than its header is now an error that names the
    line. With `--compare-csv-safe` or `--from-csv-safe` it used to end in an
    `AttributeError` traceback, and without them the surplus values were silently
    kept under no column.
  - A profile written as a malformed URL, such as `https://[x/profile/acb` (an
    unclosed `[` reads as an IPv6 address), is now the usual "not a valid profile
    URL" error; `pb` and `pb-history` used to stop with a traceback.
  - Records that have neither a slug nor a title (a hand-edited CSV, say), or that
    repeat a slug, are paired with an identical record first, so a catalog compared
    with itself no longer reports them as both added and removed.
- A time stored as epoch milliseconds is now converted by counting from the epoch,
  not with `fromtimestamp`, which depends on the platform: a catalog holding a time
  outside years 1 to 9999 (a corrupt or hand-edited file) made every writer, and so
  `pb-convert`, stop with an `OverflowError`, and on Windows any time before 1970
  failed. Such a time is now unknown, like a missing one. For every real time the
  text is unchanged (checked on all 4,826 timestamps of two live profiles and
  200,000 random ones). Found by the weekly-length Atheris run.

### Changed

- Development only: the code that reads catalogs, config files, and remote text is
  fuzzed with Atheris (coverage-guided) in a new `fuzz` workflow: catalog loaders
  in every format, `pb-convert`'s record reader and every writer, the text
  sanitizers, profile and alert parsing, comparisons, and config files, each with
  the guarantees it must keep. A seeded smoke mode runs the same checks without
  Atheris, and the test suite runs it briefly.
### Security

- The web UI no longer expands `~` in the output directory field. Expanding it ran
  a path operation on the submitted text before the working-directory check (on
  POSIX, `~name` looks up another account), and it pointed at the server user's
  home, which the check then refused anyway, so nothing could escape. Now `~` is
  an ordinary folder name inside the working directory, as in the comparison
  catalog field. Reported by CodeQL (`py/path-injection`).

## 0.14.0 - 2026-10-01

### Added

- `pb-history compare` lines up every profile in a history file (or the ones named
  with `--profile`) from its latest snapshot: listings, total views, sales,
  favorites, and reviews, average rating, median price, share of free listings,
  and sales per listing. `--days N` adds per-day growth, and `n/a` marks a profile
  whose history is shorter. Markdown, JSON, or HTML.
- `pb-history report --alert RULE` flags the listings that moved enough to act on:
  a counter's gain (`sales+1`, `views+50%`) or an event (`new`, `removed`, `price`).
  The hits come first in the Markdown, HTML, and JSON report, and the command exits
  with `2` when any rule fires, so a scheduled workflow can open an issue or send
  a message.

### Fixed

- A comparison no longer depends on the order of the records. A new listing that
  shared an existing listing's title, if it came first, used to be reported as a
  change to that listing, and the unchanged original as added. Now every slug match
  is made before any title match, a title only pairs records when one side has no
  slug (a TXT catalog), and each old record is paired once; two old TXT records
  with the same title used to leave one of them unmatched. Records that share a
  title are paired with an identical old record first, so reordering them is not
  reported as a change. Neither live profile
  checked (@acb, @emanema) has repeated titles today; property tests found it.

### Changed

- The GitHub Action guide shows how to publish a dashboard on GitHub Pages every
  day: the trends report, the searchable catalog, and an index linking them. Its
  build step was run as written, with and without an earlier snapshot, and the
  pages were checked in a browser (the catalog's search works, nothing is loaded
  from other sites).
- A profile's listings and their descriptions are fetched at the same time instead
  of one after the other, at most two connections at once. Fetching @emanema's
  2,683 prompts went from 29.4 to 18.3 seconds (median of 3 live runs, same records
  either way); a small profile like @acb is not measurably faster.
- Development only: every tool CI installs is pinned by hash and installed with
  `--require-hashes` (`requirements-dev.txt` for the checks,
  `requirements-release.txt` for building), and the exporter is installed with
  `--no-deps`, since it has no dependencies. `scripts/lock_requirements.py` rebuilds
  the files, resolving the dependencies for each Python version CI uses. The
  OpenSSF Scorecard counted these installs as unpinned.
- Each release also carries its signed Sigstore bundle
  (`promptbase_profile_exporter-X.Y.Z.sigstore.json`), so a download can be verified
  against that file with `gh attestation verify --bundle`.

- Development only: property tests compare random catalogs that were changed in
  known ways (new listings, some reusing a title; removals; edits; counter moves;
  re-wrapped text; TXT catalogs with repeated titles) and require the diff to
  report exactly those changes, count each record once, and mirror when the sides
  are swapped.
- Development only: CodeQL scans the Python code and the GitHub Actions workflows
  (security-extended queries) on every pull request, on `main`, and weekly; the
  OpenSSF Scorecard grades the repository's supply-chain practices weekly and
  feeds the new README badge.

## 0.13.0 - 2026-10-01

### Added

- Each release now carries a wheel and an sdist, built by a GitHub Actions workflow
  from the release tag with a signed build provenance attestation;
  `gh attestation verify` checks a downloaded file (see SECURITY.md). There is
  still no PyPI package.

### Deprecated

- Python 3.10 reaches end of life on 31 October 2026 (PEP 619). This is the last
  release line that supports it: the first release after that date will need
  Python 3.11 or newer, which also makes `--config` TOML files work everywhere.

### Security

- Text from PromptBase can no longer change how a report renders. Titles and values
  in a Markdown diff report (`--diff-output report.md`, and the Action's run summary)
  are escaped, so a title cannot add links or headings or hide the rest of the
  report behind `<!--`. Titles printed to the terminal or a CI log are kept on one
  line with control characters removed, so a title cannot fake extra log lines, a
  GitHub Actions workflow command (`::error::`), or a terminal escape sequence.
- Responses from PromptBase are capped at 64 MiB, compressed or not (a real page is
  well under 1 MiB), and a response or document nested too deeply is a clean error
  instead of a traceback.
- On a web server bound beyond loopback, the comparison catalog must be named like
  an export, as downloads already were, so another machine cannot read values from
  other JSON or CSV files in the working directory or probe which files exist.
- The Action passes profiles after `--`, so a profile value that starts with `-`
  is never read as an option, and writes its artifact path output in the delimited
  form, so a newline in a path input cannot add another output.

### Fixed

- A server that keeps returning the same page (a cursor that does not advance) now
  stops the fetch after the second request with a clear error; it used to repeat
  the query up to the 100-page safety limit first.
- Comparisons keep listing kinds apart: a prompt and an app are no longer paired
  because they share a slug or, more often, a title. Comparing @acb's prompts with
  its apps used to report 132 "changed" listings; it now reports 243 removed and 211
  added. A TXT catalog, which records no kind, still matches by title.
- An app is no longer required to carry a `type` field: apps have no model type, so
  a future response without one is not reported as schema drift.
- In a `pb-history` Markdown report, a slug containing backticks can no longer end
  its code span early.
- `pb-web --open` on a server bound to `::` opens `http://[::1]:port/`.
- In the Action, a cut-off run summary now points to the full report in the step's
  log and the `diff-output` input; it used to point to a temporary file that is
  deleted when the job ends.

### Changed

- The pinned `actions/checkout` (v7.0.1) and `actions/setup-python` (v7.0.0) are
  updated in the Action, the workflows, and the documentation examples.
- Development only: resilience tests run the client against a real local HTTP
  server that answers with 5xx and 4xx errors, drops the connection before or in
  the middle of a body, truncates a compressed body, responds after the timeout,
  and pages with and without a working cursor.
- Development only: CI installs exact versions of its tools from
  `requirements-dev.txt` (Dependabot updates them), checks out without keeping the
  token in `.git/config`, and every test job, Windows and macOS included, is now
  required before a pull request can merge.
- The GitHub Action guide shows a scheduled `pb-history` workflow that keeps the
  history in the Actions cache and posts each report to the run's summary page;
  its commands were run as written from a clean install of v0.12.1. The nightly
  canary now also records two live `pb-history` snapshots and reports on them.
- Documentation only: the README (both languages) now lists `pb-history`, the web UI's
  Preview button and `--open`, `--config`, and `ndjson` where it had not; the CLI guide's
  contents list is complete; the coverage floor is stated as 85% everywhere.

## 0.12.1 - 2026-09-30

### Fixed

- A CSV catalog is now read with its line breaks intact: a description or title
  with `\r\n` or `\r` inside a quoted cell used to come back as `\n`, so `pb-convert`
  wrote a different catalog than a direct export. (Comparisons were not affected:
  they already treat every line break alike. An earlier version of this note said
  they were.) None of the profiles checked live (`@acb`, `@emanema`) has such a
  value today; it was found by the new round-trip fuzz test.
- A CSV export now quotes a cell that contains a lone carriage return on every
  supported Python. Python 3.10, 3.11, and 3.13 left it unquoted, so a reader took
  it as the end of the row; the same fuzz test failed there in CI. Output is
  otherwise byte for byte what it was.

### Changed

- Development only: a seeded fuzz test writes random records full of hostile
  characters (quotes, separators, Unicode line breaks, emoji, formula prefixes) in
  every lossless format and requires them to read back exactly; ruff now also
  checks bugbear, comprehension, simplify, ruff-specific, and security rules; the
  coverage gate is 85% (it was 70%, and the suite is at 93%).

## 0.12.0 - 2026-09-30

### Added

- `pb-history` (`promptbase-history`, or `python -m promptbase_exporter.history`)
  keeps snapshots of a profile's views, sales, downloads, favorites, reviews,
  rating, and price in a SQLite file, and reports what moved: `pb-history snapshot
  @acb --db history.sqlite` on a schedule, then `pb-history report --db
  history.sqlite` for the totals before and after, the top movers by a chosen
  counter, new and removed listings, and price changes, as Markdown, JSON, or a
  self-contained HTML page with trend charts (`--since DATE` or `--days N` pick the
  baseline). It uses the standard library's `sqlite3` only, stores values through
  parameterised queries, versions its file, and refuses a file that is not its own.
- The web UI has a **Preview matches** button: it applies your filters, sort, and
  limit and lists what an export would select (the counts, the text and image
  split, how many have no description, and a table of the first 100 with links),
  without writing anything. It is the first button, so Enter in a text field
  previews rather than exports, and it passes the same cross-origin and Host
  checks as an export. `pb-web --open` opens the page in your browser once the
  server is listening.

### Fixed

- In the web UI, the export result table now names the kind it exported ("Bundles",
  "Apps") instead of always saying "Prompts", and a table that is wider than a
  phone screen scrolls inside its own box instead of making the whole page scroll
  sideways.

## 0.11.0 - 2026-09-30

### Added

- `--config FILE` reads options from a `.json` or `.toml` file (TOML needs
  Python 3.11 or newer), with the long option names as keys plus `profiles`, so
  a recurring export is one short command. The file's entries become command-line
  arguments in front of the real ones, so they go through the same validation and
  anything typed on the command line overrides them. A problem in the file stops
  the run before anything is fetched and names the file. The `profile` argument
  is now optional when the file lists `profiles`; with neither, the usual usage
  error (exit code 2) is shown. Profiles and options may now alternate on the
  command line (`pb @a --mode all @b`), which used to be rejected.
- A new `ndjson` format (`--format ndjson`, `.ndjson`; `.jsonl` is accepted on
  input and inferred from `--output-file`): one compact JSON object per line
  with the JSON format's fields and no enclosing array, for `jq -c`,
  `pandas.read_json(lines=True)`, and warehouse loaders. U+2028, U+2029, and
  U+0085, which `str.splitlines()` treats as line breaks, are escaped so a
  record is always one physical line. It works with `--compare`,
  `--update-file`, `pb-diff`, `pb-convert`, the web UI, and the Action, and
  each line of a written file is checked.
- `--layout files` (Action input `layout`) writes one Markdown file per prompt
  instead of one file per catalog, into a folder per catalog
  (`exports/acb_all_prompts/<slug>.md`), for note tools that index front matter.
  The YAML front matter holds the record's fields as JSON scalars, which are valid
  YAML, so every string is quoted and a title such as `yes` or `2026-01-01` is never
  read back as a boolean or a date. File names are the slug made safe (no path
  separators or leading dots, Windows device names suffixed) and, when it had to
  change, carries a digest of the original slug, so a prompt's file never depends on
  which other prompts a run selects; nothing is ever deleted. U+0085, the
  U+007F to U+009F controls, U+2028, U+2029, and U+FEFF are escaped in the front
  matter so a YAML reader reads every value back exactly. It needs Markdown and
  cannot be combined with `--output-file`, `--compare`, or `--update-file`. The web
  UI has a "Layout" list for it.

## 0.10.0 - 2026-09-30

### Added

- `--extra-fields` (Action input `extra-fields`, a checkbox group in the web
  UI) adds `tags`, `engine`, `nsfw`, `featured`, `updated`, `last_sale`, and
  `unique_sales` to the markdown, JSON, CSV, and HTML exports. Only the fields
  you ask for are requested from PromptBase, so a default export is
  byte-identical to before and asking for all of them adds about 8 KB to a
  243-prompt download. A time PromptBase does not record is `null` (empty in
  CSV) rather than a zero, and `txt`, which cannot hold them, is an error. In
  CSV the tags are joined with `, `, or written as a JSON array if a tag
  contains a comma, so the cell can always be read back.
- `--item-type` (Action input `item-type`, a "Kind" list in the web UI) exports
  a profile's `bundle`s or `app`s as well as its `prompt`s (the default).
  Bundles and apps take their descriptions from PromptBase's public `Bundles`
  and `AppDetails` records, are written to `<user>_<mode>_bundles.<ext>` and
  `..._apps.<ext>` so they never overwrite a prompt catalog, link to
  `promptbase.com/bundle/<slug>` and `/app/<slug>`, and carry an `item_type`
  column; a prompt catalog keeps its original columns. Apps mirror the
  profile's prompts, are free, and have no `type`. Skills are not supported.
  The HTML catalog's markup gained a `data-noun` attribute so its heading and
  search count name the right kind.
- `pb-convert` (`promptbase-convert`, or `python -m promptbase_exporter.convert`)
  rewrites a saved catalog in another format without fetching anything. Its
  result is the file a direct export would have written, byte for byte, extra
  fields and bundle or app catalogs included. It reads JSON, CSV, and HTML
  catalogs and refuses TXT and Markdown, which lack columns and would need
  invented values; it stops on a missing column, an empty number, or an
  unreadable value instead of guessing (a boolean where a number belongs, an
  entry that is not a record, or an extra field missing from some records
  included), checks the result in a scratch file before it replaces anything,
  and never overwrites its source. `--csv-safe` and `--from-csv-safe` cover
  protected CSVs.
- With `compare` or `update-file`, the GitHub Action now shows the diff report
  on the workflow run's summary page (`step-summary`, on by default, `false`
  turns it off). A report over 900 KB is cut, with a note to use `diff-json`;
  the summary is still written when `fail-on-diff` fails the step. The Action
  docs gain a recipe that opens a pull request when the catalog changes.

### Fixed

- The commands no longer crash with a `UnicodeEncodeError` when their output is
  redirected to a pipe or a log file on Windows and a message names a prompt
  title (or a path) that the console's legacy code page cannot encode, such as
  one with an emoji. Such characters are printed as `?`; catalogs are still
  written as UTF-8.

## 0.9.3 - 2026-09-30

### Changed

- Exports download far less data. Queries ask Firestore for only the fields the
  exporter reads and accept a gzip-compressed response, so a 243-prompt
  profile transfers about 100 KB instead of 3.8 MB and fetches roughly a third
  faster. The exported catalogs are unchanged.
- A profile URL copied without its scheme, such as
  `promptbase.com/profile/acb`, is now accepted instead of being looked up as
  a username.

### Fixed

- `--update-file` rejects a `--format` that does not match the file's
  extension. Previously `--update-file catalog.csv --format json` wrote JSON
  into `catalog.csv`, which every later run then failed to read as CSV.
- The web UI starts on an IPv6 address such as `--host ::1`, including a
  scoped link-local one such as `fe80::1%eth0`; it used to fail to bind.
  Requests addressed to `[::1]:port` pass the Host/Origin checks.
- A write that fails part-way under `--output-file` without `--overwrite` no
  longer leaves a truncated file behind that blocks the retry with "already
  exists".
- A JSON diff report stays valid JSON when a compared catalog holds a
  non-finite price such as `nan`: the value is reported as `null` rather than
  a bare `NaN`.

## 0.9.2 - 2026-09-30

### Fixed

- A CSV that merely starts with a UTF-8 BOM, such as one saved by Excel, is no
  longer treated as a `--csv-safe` catalog. 0.9.1 used the BOM as the safe-mode
  marker and stripped a real leading apostrophe (`'=SUM(A1)` read as
  `=SUM(A1)`). Nothing inside a CSV can reliably mark safe mode, so reading
  one is now declared per input, independently of how the new file is
  written: `--compare-csv-safe` (Action: `compare-csv-safe`) for the
  `--compare` / `--update-file` catalog, `--previous-csv-safe` and
  `--current-csv-safe` for `pb-diff`, and a "Comparison catalog is a protected
  CSV" option in the web UI. A safe export can therefore be compared with a
  plain CSV and vice versa. Without these flags every CSV is read verbatim;
  refreshing a 0.9.x safe catalog now takes
  `--update-file x.csv --csv-safe --compare-csv-safe`. A BOM is still written
  in safe mode for Excel and is stripped from every CSV that is read, so a CSV
  re-saved by Excel keeps its `title` column.
- The Markdown writer leaves an empty type or domain empty instead of writing
  `unknown`, so a real type or domain named `unknown` survives a Markdown
  round trip. A Markdown catalog written by 0.9.1 or earlier reads an old
  `unknown` placeholder literally, which shows once as a change for prompts
  with an empty type or domain until the catalog is rewritten.

## 0.9.1 - 2026-09-30

### Fixed

- Comparing a CSV catalog no longer misreads text that genuinely starts with
  an apostrophe before `=`, `+`, `-`, or `@` (such as `'=SUM(A1)`), which 0.9.0
  reported as changed on every run. A `--csv-safe` file now starts with a UTF-8
  BOM (which Excel also needs to detect UTF-8); only such a file has its
  escaping undone, and exactly, while a plain CSV is read verbatim. The escape
  is now reversible (`'=x` becomes `''=x`). A safe CSV written by 0.9.0 has no
  BOM and is read as plain, so its escaped cells show as changed once until
  it is rewritten.
- `--compare`, `--update-file`, and `pb-diff` again report `type`, `domain`,
  or `price` values that were cleared in the newer catalog. 0.9.0 skipped any
  field that was empty on either side; now a field is skipped only when the
  older catalog has no value or the newer catalog's format (TXT) does not
  store it. Markdown's `unknown` placeholder for an empty type or domain is
  read as empty, so Markdown and JSON exports of the same prompts compare
  equal.
- The GitHub Action no longer needs Bash 4: it parses `profile-url` with a
  read loop instead of `mapfile`, which the Bash 3.2 on macOS runners lacks.
  CI now runs the action on macOS and its export step under `/bin/bash` 3.2.

## 0.9.0 - 2026-09-30

### Added

- HTML export (`--format html`): one self-contained, searchable catalog page
  that works offline and in light or dark mode. Every value is HTML-escaped,
  and the page embeds the full records as JSON, so HTML catalogs work with
  `--compare`, `--update-file`, and `pb-diff`.
- `pb-diff` (`promptbase-diff`, `python -m promptbase_exporter.diff`): compare
  two saved catalogs without fetching anything, across formats, with the same
  `--diff-output`, `--fail-on-diff`, and exit codes as the main command.
- Several profiles per run: `pb @acb @other ...` exports each profile, shares
  one timestamp, reports a failing profile without stopping the others, and
  exits with `1` if any failed.
- `--min-sales` and `--min-rating` filters, in the CLI, web UI, and Action.
- `--csv-safe`: prefix CSV text cells that start with `=`, `+`, `-`, or `@`
  with an apostrophe so spreadsheet apps do not run them as formulas (CSV
  injection). Catalog loading strips the prefix again, so safe and plain
  catalogs compare equal.
- JSON diff reports: `--diff-output` writes JSON for a `.json` path and can be
  repeated to write Markdown and JSON together. The Markdown report now shows
  the old and new value of each changed field.
- Web UI: an optional "Compare with existing catalog" field that shows the
  diff report on the result page, plus minimum sales, minimum rating, and CSV
  formula protection fields.
- GitHub Action: `output-file`, `overwrite`, `update-file`, `csv-safe`,
  `dry-run`, `min-sales`, and `min-rating` inputs; `profile-url` accepts
  several profiles; new `exit-code`, `has-changes`, `added`, `removed`,
  `changed`, `unchanged`, and `diff-json` outputs. CI now runs the action end
  to end against live data, and tests Python 3.14.

### Changed

- Requests to PromptBase now identify the tool
  (`promptbase-profile-exporter/<version>`) instead of posing as a desktop
  Chrome browser.
- The Action's `format` input defaults to empty, so `output-file` and
  `update-file` infer the format from the file extension as the CLI does.
  Leaving it empty still means `txt` for directory exports.
- `--limit` help and docs spell out that the limit applies before `--mode`
  splits prompts into text and image files.
- A diff no longer reports a field as changed when the new catalog lacks it
  (for example comparing a JSON catalog against a TXT one).
- `SECURITY.md` lists 0.9.x as supported and covers the comparison field and
  exported-file injection; `CONTRIBUTING.md` reflects Python 3.14 and the new
  modules.
- Reorganize the documentation. The README is now a concise English and
  Türkçe guide; the full command-line reference, the web UI guide with its
  security model, and the GitHub Action guide live in `docs/`. The Action
  examples pin `@v0.8.0` and `actions/checkout@v7` instead of `@main` and
  `@v4`.
- Refresh `CONTRIBUTING.md`, `SECURITY.md` (supported versions and the private
  vulnerability-reporting link), `RELEASE.md` (the protected-branch flow), and
  the issue and pull request templates.
- Use the ASCII author name `A.C.B` in `pyproject.toml` and `LICENSE`, and add
  documentation, changelog, and `Typing :: Typed` metadata to the package.

### Fixed

- Failed HTTP responses from PromptBase are closed instead of leaking their
  socket until garbage collection.
- Web UI: two exports of the same profile running at once can no longer
  interleave their writes; the compare/write/validate step is serialized.
  Downloads carry `Content-Security-Policy: sandbox`, so a downloaded HTML
  export can never run script on the UI's origin.
- `--compare` and `--update-file` against a CSV catalog no longer report every
  free or whole-number price as changed. CSV stores `2.0` as the text `2.0`,
  which was compared against `2`, so `--fail-on-diff` always exited with 2.
- A prompt title containing a line break no longer breaks TXT and Markdown
  exports; the title is written on one line, and post-write validation and
  diff parsing count the record correctly.
- Rewriting a catalog (`--update-file`, `--output-file --overwrite`, and
  directory exports) is now atomic: the new file is written beside the old one
  and swapped in, so a failed write can no longer leave a truncated catalog.
  `--output-file` without `--overwrite` creates the file exclusively.
- `--min-price`/`--max-price` and the web UI price fields reject `nan` and
  `inf`, which previously passed validation and silently filtered out every
  prompt.
- Web UI: starting the server with an empty `--host ""` now prints the
  non-loopback exposure warning; an empty host binds every interface.
- Web UI: a connection that stalls while sending its request is closed after
  60 seconds instead of holding a server thread indefinitely, and a failure to
  write the export is reported as a clear error.
- A malformed PromptBase response (not a list of rows, or a row without a
  document name) now fails with a clear error instead of a Python traceback.

## 0.8.0 - 2026-09-28

### Fixed

- Resolve profiles whose PromptBase profile document has no `username` field
  (for example `@emanema` and `@dreamydesigns`), which previously failed with
  "Profile not found" even though the profile and its prompts are public. The
  owner uid is now recovered from any prompt/app/bundle the profile owns when
  the profile document itself lacks the username.
- Web UI: check that `/download` and output-directory paths stay inside the
  working directory before resolving them. On Windows, resolving a UNC path
  such as `//host/share/...` connects to that host over SMB, so any web page
  could make the local server send the user's NTLM credentials to a server of
  its choosing through a `/download` link.
- Web UI: reject a negative or non-numeric `Content-Length` on `POST /export`
  with a 400. A negative value previously bypassed the form-size cap and made
  the request thread block until the client disconnected, and a non-numeric
  one produced a 500. An output directory containing a NUL byte is now also
  rejected with a 400 instead of failing later as a 500.
- Retry PromptBase queries when the connection drops while waiting for or
  reading the response (`RemoteDisconnected`, `IncompleteRead`,
  `ConnectionResetError`). These previously escaped the retry loop and crashed
  the CLI with a traceback instead of retrying or reporting a clean error.
- Build the wheel reliably when a generated `exports/` directory is present.
  setuptools' flat-layout auto-discovery treated `exports/` as a second
  top-level package and aborted with `Multiple top-level packages discovered`,
  breaking `pip install .` / `uv tool install .` from a working tree that had
  already produced exports. The package list is now declared explicitly.

### Added

- Add short `pb` and `pb-web` console-script aliases for `promptbase-export`
  and `promptbase-export-web`. The long names are unchanged, so existing
  scripts and the GitHub Action keep working; the aliases just make the tool
  pleasant to install and run with `uv tool install .` (then `pb @acb`).
- Add a `/download` link for each generated file in the web UI. The endpoint
  only serves files inside the server's working directory whose names match the
  exporter's own pattern, so it cannot read arbitrary paths or unrelated
  supported-extension files (such as a stray `secrets.json`) even when exposed
  with `--host 0.0.0.0`.

### Changed

- Pause briefly between successive pages of a paginated PromptBase query so
  large-profile fetches stay polite and avoid rate limits; single-page fetches
  never wait.

### Removed

- Drop the PyPI publish workflow. The tool is used by cloning the repository or
  pinning the GitHub Action to a release tag, so it no longer ships a failing
  publish job; see `RELEASE.md` for how to re-add PyPI distribution later.

### Internal

- Type-check the package with `mypy` and measure coverage in CI; add dedicated
  tests for date parsing and the web download endpoint.
- Add a Dependabot config that keeps the pinned GitHub Actions up to date.

## 0.7.0 - 2026-06-01

### Added

- Type hints are shipped with the package (a `py.typed` marker), so mypy and other
  checkers use them in projects that import the exporter.
- Python 3.13 is supported and tested.

### Fixed

- Stop the Markdown export validation check from over-counting prompts whose
  descriptions contain `## N.` heading lines, which previously failed valid
  exports with a spurious record-count error.
- Do not overwrite the existing catalog during an `--update-file` run when the
  requested `--diff-output` report cannot be written; the run now aborts with
  exit code 1 and leaves the catalog untouched.
- Return HTTP 400 (not 500) for invalid `since`/`until` dates in the web UI.

### Changed

- Date parsing lives in its own module, shared by the command line and the web UI,
  instead of the web UI importing it from the command-line module.
- Report file-write failures (directory exports, single-file exports, and diff
  reports) as clear `error:` messages with exit code 1 instead of raw
  tracebacks.
- Validate `--min-price` and `--max-price` before fetching, so invalid values
  fail immediately without a network call.

### Security

- Confine web UI exports to the server's working directory; reject absolute
  paths and `..` traversal in the output directory field.
- Reject cross-origin (CSRF) and rebound-DNS requests on `POST /export` via
  `Host` and `Origin`/`Sec-Fetch-Site` checks.
- Add `Content-Security-Policy`, `X-Frame-Options`, and `Referrer-Policy`
  headers to web responses.
- Warn when the web server binds to a non-loopback host.
- Pin GitHub Actions to commit SHAs and scope the test workflow token to
  `contents: read`.

### Documentation

- Document the CLI exit codes (`0` success, `1` error, `2` catalog drift) and
  the local web UI security model in the README.

### Internal

- Remove the unused offset-pagination path in the Firestore client.
- Add test coverage for the network retry path, date parsing, argument
  validation, and file-write failure handling.

## 0.6.0

- Add catalog comparison with `--compare`, `--diff-output`, and `--fail-on-diff`.
- Add `--update-file` for controlled in-place catalog refreshes.
- Add `--output-file` and `--overwrite` for exact single-file exports.
- Add `--limit`, `--since`, and `--until` filters.
- Add schema drift checks for PromptBase public data fields.
- Add a local web UI through `python -m promptbase_exporter.web` and `promptbase-export-web`.
- Add a composite GitHub Action with artifact upload support.
- Add Ruff lint configuration and CI lint checks.

## 0.5.0

- Add `--sort` with newest, oldest, title, price, views, sales, downloads, favorites, and rating options.
- Add richer JSON/CSV metadata: `created_iso`, `discount`, `views`, `sales`, `downloads`, `favorites`, `rating`, and `reviews`.
- Add `text-only` and `image-only` aliases for `--mode`.
- Show planned per-mode output counts during `--dry-run`.
- Add PyPI publish workflow scaffold.
- Add package build checks to CI.
- Modernize package license metadata for current setuptools builds.

## 0.4.0

- Add `--version`.
- Add `--dry-run`.
- Add `--list-domains` and `--list-types`.
- Add GitHub Actions package installation smoke checks.
- Add contributor and security documentation.

## 0.3.0

- Add metadata filters: `--domain`, `--type`, `--free-only`, `--paid-only`, `--min-price`, and `--max-price`.
- Add timestamped filenames with `--timestamp-filenames`.
- Add `--quiet` and `--verbose`.
- Include `price` in JSON and CSV exports.
- Add GitHub issue and pull request templates.

## 0.2.0

- Add Firestore pagination.
- Add retry/backoff for transient network and PromptBase errors.
- Add Markdown, JSON, and CSV export formats.
- Add `.gitattributes`.

## 0.1.0

- Initial CLI exporter.
- Export all, text-only, and image-only PromptBase prompt catalogs.
- Support TXT output.
