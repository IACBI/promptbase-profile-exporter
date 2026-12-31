# Web UI

A small built-in web interface for running exports from the browser. Its form
covers the export options of the [command line](cli.md): kind (prompts,
bundles, or apps), layout (one file per catalog, or one Markdown file per
prompt), mode, format
(including the searchable HTML catalog), sort, filters (among them minimum
sales and rating), limit, extra fields, timestamped filenames, partial
exports, and CSV formula protection. It adds a **Preview matches** button, which
lists what a run would select without writing anything, and a download link for
each file it writes.

It can also compare the export with a catalog you already have: enter the
catalog's path in "Compare with existing catalog" (a JSON, CSV, TXT, Markdown,
HTML, or NDJSON file inside the folder the server runs in, with a mode other than
`split`), and the result page shows the same added / removed / changed report
as `--compare`. Tick "Comparison catalog is a protected CSV" when that catalog
was written with CSV formula protection; this is independent of whether the
new export is protected. The comparison is taken before any file is written,
so it is accurate even when the export overwrites that catalog. Rewriting a catalog in
place (`--update-file`), several profiles per run, and the command-line preview
flags (`--dry-run`, `--list-domains`, `--list-types`) are command-line only; the
form has its own **Preview matches** button instead (see below). Like the rest
of the tool, it needs nothing beyond the Python standard library.

## Starting it

```bash
pb-web                                  # or: promptbase-export-web
python -m promptbase_exporter.web       # without installing the package
```

Then open <http://127.0.0.1:8765/>. Stop the server with `Ctrl+C`.

| Option | Default | Description |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Address to bind, IPv4 or IPv6 (for example `::1`). `0.0.0.0`, `::`, or `""` listens on every interface. Keep the loopback default unless you have a reason not to; see [Security model](#security-model). |
| `--port` | `8765` | Port to listen on. |
| `--open` | off | Open the page in your default browser once the server is listening. |
| `--version` | | Print the version and exit. |

Files are written relative to the directory you start the server in; the
"Output directory" field defaults to `exports`.

The result page is the answer to the submitted form, with the form below it as you
filled it in; on a wide window the two sit side by side. That includes a run that failed: a mistyped price or date gives an error
naming the field, and nothing else has to be entered again. Loading `/export` directly,
for example from a restored tab, takes you back to the empty form.

The fields every run needs are at the top. Filters, output options, and the comparison
are folded below it, and a section with something set in it opens by itself and says how
many fields are set.

## Themes

The menu at the top right changes the colours of the page at once:

| Theme | Look |
| --- | --- |
| `system` | `daylight` or `midnight`, whichever your system asks for. The default. |
| `daylight` | Light, navy on near-white |
| `sage` | Light, soft green with less glare |
| `midnight` | Dark, navy with a yellow accent |
| `graphite` | Dark, neutral grey |
| `lamplight` | Dark, warm, with little blue for the evening |

Text, links, and field borders meet the WCAG AA contrast minimums in every theme. To keep
a theme, preview or export with it: the server then stores it in a cookie
(`promptbase_exporter_theme`) that holds the theme name and nothing else. The
[HTML catalog](cli.md#output-formats) offers the same themes.

After you press **Preview matches** or **Export**, the form says "Reading PromptBase" until
the answer arrives, for 30 seconds at most; a longer run carries on after that. A run
started with Enter shows only your browser's own loading sign. If your system asks for
reduced motion, that message and everything else on the page stays still.

## Previewing before you export

**Preview matches** applies your filters, sort, and limit and lists what an export
would select, without writing anything: how many records matched, the split into
text and image, and a table of the first 100 (title, domain, type, price, views,
sales, created) with a link to each prompt on PromptBase. It also says how many of
the matches have no description, because an export stops on those unless "Allow
partial exports" is on. Use it to check a filter before you write files.

Preview is the first button, so pressing Enter in a text field previews rather
than exports. It makes the same outbound request as an export and passes the same
cross-origin and Host checks; only the file writing is skipped. Tables that are
wider than the window scroll inside their own box instead of widening the page.

## Security model

The web UI is built for **one person on their own machine**. It has no login,
so its protections focus on stopping other websites and other machines from
using it:

- **Loopback by default.** The server listens on `127.0.0.1` only. Binding to
  another address, such as `--host 0.0.0.0` or an empty `--host ""` (which
  also means every interface), prints a warning, because the
  export endpoint fetches remote data and writes files for anyone who can
  reach it. Only do that on a network you trust.
- **Host names are checked.** The `Host` header must name the server, which is
  what stops DNS rebinding. A loopback bind (`127.0.0.1`, `::1`) answers only to
  `127.0.0.1`, `localhost`, and `[::1]`. A server bound to a specific address
  (for example `--host 192.168.1.5`) answers to that address and nothing else. A
  wildcard bind (`0.0.0.0`, `::`, or `""`) answers to any IP address on its port,
  so another machine on your network can open `http://192.168.1.5:8765/`. A
  wildcard bind also answers to `127.0.0.1`, `localhost`, and `[::1]`, but to no
  other DNS name, because a rebinding attack needs one.
  IPv6 literals must be bracketed, as browsers send them.
- **Cross-site requests are rejected.** `POST /export` checks the `Host`
  header and the browser's `Origin`/`Sec-Fetch-Site` headers, so a web page
  you visit cannot submit exports in the background (CSRF), and a hostile
  domain re-pointed at your machine is refused (DNS rebinding). An `Origin`
  must be exactly the address the request was sent to, so a page on another
  port of the same machine is refused too, and so is `Origin: null`, which
  sandboxed frames send.
- **Writes stay in the working directory.** The output directory must be
  inside the folder the server was started in; a path that leads out of it,
  absolute or through `..`, is rejected, and so is a link that does. With the files
  layout the same goes for the catalog's own folder. Paths are checked before they touch the
  filesystem, so a network path such as `//host/share` is refused without the
  server ever contacting that host. `~` is not expanded: `~/exports` is a
  folder named `~` inside the working directory, not your home directory.
- **Comparisons read inside the working directory only.** The comparison
  catalog path gets the same containment check as the output directory, must
  have a catalog extension, and is only read, never written. The page shows
  just the diff report (titles, slugs, and changed values). On a server bound
  beyond loopback (for example `--host 0.0.0.0`), the catalog must also be named like an
  export, as for downloads, so another machine cannot read values from any JSON
  or CSV file here or probe which files exist.
- **Downloads serve exports only.** `GET /download` returns a file only if it
  sits inside the working directory *and* its name matches the exporter's own
  pattern, `<username>_<mode>_<prompts|bundles|apps>[_timestamp].{txt,md,json,csv,html,ndjson}`. It
  cannot be used to read other files, not even a stray `secrets.json` next to
  your exports. Downloads are always sent as attachments with
  `Content-Security-Policy: sandbox`, so an HTML export can never run script
  on the UI's origin. The file is streamed to the browser in chunks rather than
  loaded into memory first.
- **Hardened responses.** Pages contain no script and are served with a strict Content
  Security Policy that allows none, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and
  `Referrer-Policy: same-origin`, error responses from the HTTP server itself
  (an unsupported method, a malformed request) included. That policy sends
  other sites no referrer; a stricter `no-referrer` would also make the browser
  send `Origin: null` with this page's own form, which the check above refuses.
  Paths on a page are shown relative to the working directory, never where the
  server lives. Oversized or malformed form submissions are
  rejected, and a connection that sends nothing for 60 seconds while sending its
  request is closed. The limit is per read, not per request: a client that keeps
  trickling bytes holds its connection, which the cap below bounds.
- **Bounded connections.** The server serves at most 32 connections at once. A
  connection that arrives while all 32 are busy is closed without a response, so
  retry shortly. A slow client therefore cannot start an unlimited number of
  threads.
- **One export writes at a time.** Requests are handled in parallel, but the
  compare-check-write step is serialized, so two exports of the same profile
  cannot interleave their writes to the same files.

The command line is not subject to these limits: it runs as you and writes
wherever you point it.

Found a way around one of these protections? Please report it privately as
described in [SECURITY.md](../SECURITY.md).
