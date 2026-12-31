from __future__ import annotations

import http.client
import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from . import __version__
from .console import _CONTROL_CHARACTERS, printable
from .formatting import _storable
from .models import EXTRA_FIELDS, ITEM_TYPES, Profile, PromptRecord

T = TypeVar("T")

FIRESTORE_RUN_QUERY = (
    "https://firestore.googleapis.com/v1/projects/"
    "promptbase/databases/(default)/documents:runQuery"
)

# Identify the tool honestly rather than posing as a browser, so the operator
# of the public endpoint can see (and contact) what is making these requests.
# Google APIs document that a gzip response needs "gzip" in the User-Agent as
# well as Accept-Encoding: gzip, hence the "(gzip)" suffix.
USER_AGENT = (
    f"promptbase-profile-exporter/{__version__} "
    "(+https://github.com/IACBI/promptbase-profile-exporter) (gzip)"
)

TRANSIENT_HTTP_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
DEFAULT_PAGE_SIZE = 300
MAX_PAGES = 100
MAX_RETRIES = 3
# A server's Retry-After is honoured up to this many seconds; a longer one is cut
# short, so a hostile or misconfigured value cannot stall the run for hours.
MAX_RETRY_AFTER_SECONDS = 30
# Seconds to wait for a connection or for the next bytes of a response.
REQUEST_TIMEOUT_SECONDS = 90
# Far above a real page (300 records with descriptions is a few MB), but a bound,
# so a broken or hostile response cannot exhaust memory, compressed or not.
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
# Small pause between successive pages of a paginated query. Single-page
# fetches (the common case) never wait; multi-page fetches stay polite to the
# public Firestore endpoint and reduce the chance of hitting rate limits.
PAGE_DELAY_SECONDS = 0.2
SCHEMA_DRIFT_MISSING_RATIO = 0.8
PROMPT_ITEM_SCHEMA_FIELDS = {"slug", "title", "created", "domain", "type"}
# Apps have no model type: PromptBase sends an empty "type" today, and an app
# without one is not schema drift.
ITEM_SCHEMA_FIELDS = {
    "prompt": PROMPT_ITEM_SCHEMA_FIELDS,
    "bundle": PROMPT_ITEM_SCHEMA_FIELDS,
    "app": PROMPT_ITEM_SCHEMA_FIELDS - {"type"},
}
PROMPT_DETAIL_SCHEMA_FIELDS = {"slug", "description"}
# Fields requested from each collection (a Firestore projection). Documents
# carry many more, including large ones such as example outputs, so asking for
# only what fetch_prompts reads makes the responses over an order of magnitude
# smaller. Every field read below, and every schema-drift and cursor field,
# must be listed here or it will silently come back missing.
PROMPT_ITEM_FIELDS = (
    "slug",
    "title",
    "type",
    "domain",
    "created",
    "price",
    "discount",
    "views",
    "sales",
    "downloads",
    "favorites",
    "rating",
    "numReviews",
)
PROMPT_DETAIL_FIELDS = ("slug", "description", "created")
# The Firestore field behind each optional record field. Requested fields are
# added to the projection, so a default export still downloads only the fields
# above.
EXTRA_FIELD_SOURCES = {
    "tags": "tags",
    "engine": "engine",
    "nsfw": "nsfw",
    "featured": "featured",
    "updated": "updated",
    "last_sale": "lastSale",
    "unique_sales": "uniqueSales",
}
assert tuple(EXTRA_FIELD_SOURCES) == EXTRA_FIELDS  # noqa: S101 - import-time table check
# The public collection that holds each kind's description. They all carry
# slug, description, and created, and are joined to Items by slug (verified:
# every Bundles and AppDetails document matches exactly one Items document).
DETAIL_COLLECTIONS = {
    "prompt": "PromptDetails",
    "bundle": "Bundles",
    "app": "AppDetails",
}
assert tuple(DETAIL_COLLECTIONS) == ITEM_TYPES  # noqa: S101 - import-time table check


class PromptBaseError(RuntimeError):
    """Raised when PromptBase public data cannot be resolved."""


# Hosts whose profile URLs are accepted. urlsplit().hostname is already lowercased.
PROMPTBASE_HOSTS = frozenset({"promptbase.com", "www.promptbase.com"})


def parse_profile_input(profile_input: str) -> str:
    """Return a PromptBase username from a URL, path, username, or @username."""
    username = _username(profile_input)
    if not username:
        # "@" or "profile/" alone would otherwise query PromptBase for "".
        raise PromptBaseError("Profile input is empty.")
    return username


def _username(profile_input: str) -> str:
    raw = profile_input.strip()
    if not raw:
        raise PromptBaseError("Profile input is empty.")

    raw = raw.rstrip("/")
    # A URL copied without its scheme ("promptbase.com/profile/acb") would
    # otherwise be taken as the username itself.
    if raw.lower().startswith(("promptbase.com/", "www.promptbase.com/")):
        raw = f"https://{raw}"
    elif raw.lstrip("/").lower().startswith("profile/"):
        raw = f"https://promptbase.com/{raw.lstrip('/')}"
    try:
        # Not urlparse: it cuts "foo;bar" to "foo", another profile.
        parsed = urllib.parse.urlsplit(raw)
    except ValueError as exc:  # e.g. an unclosed "[" read as an IPv6 address
        raise PromptBaseError(f"Not a valid profile URL: {exc}.") from None

    if parsed.scheme and parsed.netloc:
        # Compare the parsed hostname, not a substring: "promptbase.com.evil.example"
        # and "https://promptbase.com@evil.example" must both be refused.
        host = parsed.hostname or ""
        if host not in PROMPTBASE_HOSTS:
            raise PromptBaseError(
                f"Profile URL must be on promptbase.com, not {host or 'an empty host'!r}."
            )
        path_parts = [part for part in parsed.path.split("/") if part]
        if len(path_parts) >= 2 and path_parts[0].lower() == "profile":
            return _checked_username(
                urllib.parse.unquote(path_parts[1]).strip().lstrip("@"), "Profile URL"
            )
        raise PromptBaseError(
            "Expected a PromptBase profile URL like "
            "https://promptbase.com/profile/username."
        )

    return _checked_username(raw.lstrip("@"), "Profile")


def _checked_username(username: str, source: str) -> str:
    """``username``, refused if it would put a line break in every message naming it."""
    if _CONTROL_CHARACTERS.search(username) or len(username.splitlines()) > 1:
        raise PromptBaseError(f"{source} has a control character in the username.")
    return username


def firestore_value(value: dict[str, Any]) -> Any:
    if "stringValue" in value:
        text = value["stringValue"]
        # Exports are written this way, so a comparison must see the same text.
        return _storable(text) if isinstance(text, str) else text
    if "integerValue" in value:
        return int(value["integerValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "booleanValue" in value:
        return bool(value["booleanValue"])
    if "nullValue" in value:
        return None
    if "arrayValue" in value:
        values = value.get("arrayValue", {}).get("values", [])
        return [firestore_value(item) for item in values]
    if "mapValue" in value:
        fields = value.get("mapValue", {}).get("fields", {})
        return {key: firestore_value(item) for key, item in fields.items()}
    return value


def field_filter(field_path: str, op: str, value: dict[str, Any]) -> dict[str, Any]:
    return {"field": {"fieldPath": field_path}, "op": op, "value": value}


def _run_query(
    collection: str,
    filters: list[dict[str, Any]],
    *,
    order_by: list[dict[str, Any]] | None = None,
    limit: int = 500,
    start_after: list[dict[str, Any]] | None = None,
    fields: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    if not filters:
        raise ValueError("At least one filter is required.")

    if len(filters) == 1:
        where: dict[str, Any] = {"fieldFilter": filters[0]}
    else:
        where = {
            "compositeFilter": {
                "op": "AND",
                "filters": [{"fieldFilter": item} for item in filters],
            }
        }

    structured_query: dict[str, Any] = {
        "from": [{"collectionId": collection}],
        "where": where,
        "limit": limit,
    }
    if fields:
        structured_query["select"] = {"fields": [{"fieldPath": field} for field in fields]}
    if order_by:
        structured_query["orderBy"] = order_by
    if start_after:
        structured_query["startAt"] = {"values": start_after, "before": False}

    request = urllib.request.Request(
        FIRESTORE_RUN_QUERY,
        data=json.dumps({"structuredQuery": structured_query}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            # JSON compresses well: gzip makes responses a few times smaller.
            "Accept-Encoding": "gzip",
        },
    )

    return documents_from_response(_open_json_with_retry(request))


def documents_from_response(rows: Any) -> list[dict[str, Any]]:
    """Decode a runQuery response body into plain documents, each with ``_doc_name``.

    Raises PromptBaseError, and nothing else, for a body of the wrong shape.
    """
    if not isinstance(rows, list):
        raise PromptBaseError("PromptBase query returned an unexpected response shape.")
    error = _row_error(rows)
    if error is not None:
        raise error

    docs: list[dict[str, Any]] = []
    for row in rows:
        document = row.get("document") if isinstance(row, dict) else None
        if not document:
            continue
        try:
            doc = {
                key: firestore_value(item)
                for key, item in document.get("fields", {}).items()
            }
            doc["_doc_name"] = document.get("name", "")
        except RecursionError:
            raise PromptBaseError("PromptBase returned a document nested too deeply.") from None
        # The decode trusts the response's shape; a document, field map, or value of
        # the wrong type (or an integerValue that is not a number) lands here, and
        # must reach the user as an error, not as a traceback.
        except (AttributeError, TypeError, ValueError) as exc:
            raise PromptBaseError(f"PromptBase returned a malformed document: {exc}") from None
        docs.append(doc)
    return docs


class _RowError(PromptBaseError):
    """A failure Firestore reports in a row of an HTTP 200 response."""

    def __init__(self, error: Any) -> None:
        code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message") if isinstance(error, dict) else error
        self.transient = isinstance(code, int) and code in TRANSIENT_HTTP_STATUS_CODES
        label = "an error" if code is None else f"error {printable(code)}"
        super().__init__(f"PromptBase reported {label}: {printable(message)}")


def _row_error(rows: Any) -> _RowError | None:
    """The first error row: without it, a query cut short would pass for a complete one."""
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and "error" in row:
            return _RowError(row["error"])
    return None


def _open_json_with_retry(request: urllib.request.Request) -> Any:
    last_error: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        delay = 0.8 * attempt
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                rows = _read_json(response)
            error = _row_error(rows)
            if error is None:
                return rows
            last_error = error
            if not error.transient or attempt == MAX_RETRIES:
                break
        except urllib.error.HTTPError as exc:
            # The error doubles as the open HTTP response; release its socket.
            exc.close()
            last_error = exc
            if exc.code not in TRANSIENT_HTTP_STATUS_CODES or attempt == MAX_RETRIES:
                break
            delay = max(delay, _retry_after_seconds(exc))
        # urlopen only wraps errors from sending the request in URLError; a
        # connection lost while awaiting or reading the response surfaces raw
        # (e.g. RemoteDisconnected, IncompleteRead, "no route to host").
        except (
            OSError,  # URLError, timeouts, and a TLS stream cut in the body included
            http.client.HTTPException,
            # Not JSON, not UTF-8 (e.g. from a proxy), or an integer of over 4,300 digits.
            ValueError,
            # A truncated or corrupt gzip body, the compressed IncompleteRead.
            EOFError,
            zlib.error,
        ) as exc:
            last_error = exc
            if attempt == MAX_RETRIES:
                break
        time.sleep(delay)
    raise PromptBaseError(f"PromptBase query failed: {last_error}") from last_error


def _retry_after_seconds(error: urllib.error.HTTPError) -> float:
    """The delay a 429/503 response asks for, capped; 0 if it names none.

    Only the delay-seconds form is read: Firestore sends that, and an HTTP date
    would depend on the local clock agreeing with the server's.
    """
    value = (error.headers.get("Retry-After") if error.headers else None) or ""
    value = value.strip()
    if not value.isascii() or not value.isdigit():
        return 0.0
    # Any value this long is over the cap; int() of 4,300+ digits raises ValueError.
    digits = value.lstrip("0") or "0"
    if len(digits) > len(str(MAX_RETRY_AFTER_SECONDS)):
        return float(MAX_RETRY_AFTER_SECONDS)
    return float(min(int(digits), MAX_RETRY_AFTER_SECONDS))


def _read_json(response: Any) -> Any:
    """Decode a JSON response body, gunzipping it if the server compressed it.

    Both the body and its decompressed form are capped at ``MAX_RESPONSE_BYTES``.
    """
    body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise PromptBaseError(_too_large())
    if (response.headers.get("Content-Encoding") or "").strip().lower() == "gzip":
        body = _gunzip(body)
    try:
        return json.loads(body)
    except RecursionError:
        raise PromptBaseError("PromptBase returned a response nested too deeply.") from None


def _gunzip(body: bytes) -> bytes:
    """Decompress every gzip member of ``body``, as ``gzip.decompress`` would, but stop
    once the output would exceed ``MAX_RESPONSE_BYTES``."""
    parts: list[bytes] = []
    size = 0
    remaining = body
    while remaining:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        part = decoder.decompress(remaining, MAX_RESPONSE_BYTES + 1 - size)
        size += len(part)
        if size > MAX_RESPONSE_BYTES or decoder.unconsumed_tail:
            raise PromptBaseError(_too_large())
        if not decoder.eof:
            # A truncated body: retried like the IncompleteRead it is.
            raise EOFError("compressed response ended early")
        parts.append(part)
        remaining = decoder.unused_data
    return b"".join(parts)


def _too_large() -> str:
    return f"PromptBase returned a response over {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB."


def _run_query_all(
    collection: str,
    filters: list[dict[str, Any]],
    *,
    order_by: list[dict[str, Any]],
    page_size: int = DEFAULT_PAGE_SIZE,
    fields: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    if not order_by:
        # Pagination relies on cursors built from the ordering key.
        raise ValueError("order_by is required for paginated queries.")
    docs: list[dict[str, Any]] = []
    start_after: list[dict[str, Any]] | None = None
    for _ in range(MAX_PAGES):
        page_docs = _run_query(
            collection,
            filters,
            order_by=order_by,
            limit=page_size,
            start_after=start_after,
            fields=fields,
        )
        docs.extend(page_docs)
        if len(page_docs) < page_size:
            return docs
        cursor = _cursor_values_for_doc(page_docs[-1], order_by)
        if cursor == start_after:
            # The same last document twice: paging would repeat until MAX_PAGES.
            raise PromptBaseError(f"{collection} query pagination did not advance.")
        start_after = cursor
        time.sleep(PAGE_DELAY_SECONDS)
    raise PromptBaseError(
        f"Query exceeded the pagination safety limit of {MAX_PAGES * page_size} records."
    )


def _order_by(field_path: str, direction: str) -> dict[str, Any]:
    return {"field": {"fieldPath": field_path}, "direction": direction}


def _cursor_values_for_doc(
    doc: dict[str, Any],
    order_by: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    for item in order_by:
        field_path = item.get("field", {}).get("fieldPath")
        if field_path == "__name__":
            doc_name = str(doc.get("_doc_name") or "")
            if not doc_name:
                raise PromptBaseError("Cannot paginate ordered query: document name is missing.")
            values.append({"referenceValue": doc_name})
            continue
        if field_path not in doc:
            raise PromptBaseError(
                f"Cannot paginate ordered query: field '{field_path}' is missing."
            )
        values.append(_firestore_cursor_value(doc[field_path]))
    return values


def _firestore_cursor_value(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"integerValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if value is None:
        return {"nullValue": None}
    return {"stringValue": str(value)}


def resolve_profile(profile_input: str) -> Profile:
    username = parse_profile_input(profile_input)

    # Preferred path: the profile document itself carries the username field
    # (for example @acb). Its document id is the owner uid.
    profile_docs = _run_query(
        "Items",
        [
            field_filter("username", "EQUAL", {"stringValue": username}),
            field_filter("itemType", "EQUAL", {"stringValue": "profile"}),
        ],
        limit=5,
    )
    uid = _distinct_uid_for_username(profile_docs, username)
    if uid:
        return Profile(username=username, uid=uid)

    # Fallback: PromptBase does not always store the username field on the
    # profile document (it can be absent, as for @emanema / @dreamydesigns), so
    # the profile-only query above returns nothing. Every prompt/app/bundle the
    # profile owns does carry the username alongside the same owner uid, so we
    # resolve the uid from any owned item instead.
    owned_docs = _run_query(
        "Items",
        [field_filter("username", "EQUAL", {"stringValue": username})],
        limit=10,
    )
    if not owned_docs:
        raise PromptBaseError(f"Profile not found: {username}")
    uid = _distinct_uid_for_username(owned_docs, username)
    if not uid:
        raise PromptBaseError(f"Profile UID could not be resolved: {username}")
    return Profile(username=username, uid=uid)


def _distinct_uid_for_username(docs: list[dict[str, Any]], username: str) -> str:
    """Return the single owner uid for an exact-username match, or "" if none.

    Raises if the documents disagree on which uid owns the username.
    """
    matching_docs = [doc for doc in docs if str(doc.get("username") or "").strip() == username]
    distinct_uids = sorted(
        {
            str(uid)
            for doc in matching_docs
            if (uid := doc.get("uid") or doc.get("id") or doc.get("itemId"))
        }
    )
    if len(distinct_uids) > 1:
        raise PromptBaseError(
            f"Ambiguous profile lookup for {username}: multiple profile UIDs matched."
        )
    return distinct_uids[0] if distinct_uids else ""


def fetch_prompt_items(
    profile: Profile,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> list[dict[str, Any]]:
    docs = _run_query_all(
        "Items",
        [
            field_filter("status", "EQUAL", {"stringValue": "approved"}),
            field_filter("uid", "EQUAL", {"stringValue": profile.uid}),
            field_filter("itemType", "EQUAL", {"stringValue": item_type}),
        ],
        order_by=[
            _order_by("created", "DESCENDING"),
            _order_by("__name__", "DESCENDING"),
        ],
        fields=PROMPT_ITEM_FIELDS + tuple(EXTRA_FIELD_SOURCES[name] for name in extra_fields),
    )
    _raise_if_schema_changed("Items", docs, ITEM_SCHEMA_FIELDS[item_type])

    seen_slugs: set[str] = set()
    prompts: list[dict[str, Any]] = []
    for doc in docs:
        slug = str(doc.get("slug") or "").strip()
        title = str(doc.get("title") or "").strip()
        if not slug or not title or slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        prompts.append(doc)
    return prompts


def fetch_prompt_details(
    profile: Profile,
    item_type: str = "prompt",
) -> dict[str, dict[str, Any]]:
    collection = DETAIL_COLLECTIONS[item_type]
    docs = _run_query_all(
        collection,
        [field_filter("uid", "EQUAL", {"stringValue": profile.uid})],
        order_by=[_order_by("__name__", "ASCENDING")],
        fields=PROMPT_DETAIL_FIELDS,
    )
    _raise_if_schema_changed(collection, docs, PROMPT_DETAIL_SCHEMA_FIELDS)

    by_slug: dict[str, dict[str, Any]] = {}
    for doc in docs:
        slug = str(doc.get("slug") or "").strip()
        if not slug:
            continue
        if slug not in by_slug or _int_field(doc, "created") >= _int_field(
            by_slug[slug], "created"
        ):
            by_slug[slug] = doc
    return by_slug


def _in_background(function: Callable[..., T], *args: Any) -> Callable[[], T]:
    """Start ``function(*args)`` on a daemon thread; the returned call waits for it.

    A daemon thread, not an executor: if the caller fails first, its error reaches
    the user at once, and the process can exit without waiting minutes for a peer
    query that is still retrying.
    """
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["value"] = function(*args)
        except BaseException as exc:  # handed to the caller by wait()
            outcome["error"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()

    def wait() -> T:
        while worker.is_alive():
            worker.join(0.1)  # short joins, so Ctrl-C is not held up
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]

    return wait


def fetch_prompts(
    profile_input: str,
    extra_fields: Sequence[str] = (),
    item_type: str = "prompt",
) -> tuple[Profile, list[PromptRecord]]:
    """Fetch a profile's approved listings of one kind (prompts by default).

    ``extra_fields`` names optional record fields (see ``models.EXTRA_FIELDS``)
    to download as well; the others keep their defaults. ``item_type`` is one
    of ``models.ITEM_TYPES``.
    """
    unknown = [name for name in extra_fields if name not in EXTRA_FIELD_SOURCES]
    if unknown:
        raise ValueError(f"Unknown extra field(s): {', '.join(unknown)}")
    if item_type not in ITEM_TYPES:
        raise ValueError(f"Unknown item type: {item_type}")
    profile = resolve_profile(profile_input)
    # The two collections are independent queries; fetching them side by side
    # nearly halves a large profile's fetch (measured: 19.6 s to 10.5 s for 2,683
    # prompts) and keeps at most two connections open.
    wait_for_details = _in_background(fetch_prompt_details, profile, item_type)
    items = fetch_prompt_items(profile, extra_fields, item_type)
    details_by_slug = wait_for_details()

    records: list[PromptRecord] = []
    for item in items:
        slug = str(item.get("slug") or "").strip()
        details = details_by_slug.get(slug, {})
        records.append(
            PromptRecord(
                title=str(item.get("title") or "").strip(),
                description=str(details.get("description") or "").strip(),
                slug=slug,
                prompt_type=str(item.get("type") or "").strip(),
                domain=str(item.get("domain") or "").strip().lower(),
                created=_int_field(item, "created"),
                price=_float_field(item, "price"),
                discount=_float_field(item, "discount"),
                views=_int_field(item, "views"),
                sales=_int_field(item, "sales"),
                downloads=_int_field(item, "downloads"),
                favorites=_int_field(item, "favorites"),
                rating=_float_field(item, "rating"),
                reviews=_int_field(item, "numReviews"),
                tags=_str_tuple_field(item, "tags"),
                engine=str(item.get("engine") or "").strip(),
                nsfw=bool(item.get("nsfw")),
                featured=bool(item.get("featured")),
                updated=_optional_int_field(item, "updated"),
                last_sale=_optional_int_field(item, "lastSale"),
                unique_sales=_int_field(item, "uniqueSales"),
                item_type=item_type,
            )
        )

    records.sort(key=lambda record: (record.created, record.slug), reverse=True)
    return profile, records


def _raise_if_schema_changed(
    collection: str,
    docs: list[dict[str, Any]],
    expected_fields: set[str],
) -> None:
    if not docs:
        return
    doc_count = len(docs)
    severely_missing = []
    for field in sorted(expected_fields):
        missing_count = sum(1 for doc in docs if field not in doc)
        if missing_count == doc_count or missing_count / doc_count >= SCHEMA_DRIFT_MISSING_RATIO:
            severely_missing.append(f"{field} ({missing_count}/{doc_count})")
    if severely_missing:
        missing = ", ".join(severely_missing)
        raise PromptBaseError(
            f"PromptBase public data schema changed for {collection}: "
            f"missing expected field(s) in most returned documents: {missing}"
        )


def _int_field(item: dict[str, Any], field: str) -> int:
    value = item.get(field)
    if value is None or value == "":
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:  # OverflowError: infinity
        raise PromptBaseError(
            f"Expected numeric PromptBase field '{field}', got {value!r}"
        ) from exc


def _optional_int_field(item: dict[str, Any], field: str) -> int | None:
    """An integer field, or None when PromptBase does not record it."""
    if item.get(field) is None or item.get(field) == "":
        return None
    return _int_field(item, field)


def _str_tuple_field(item: dict[str, Any], field: str) -> tuple[str, ...]:
    value = item.get(field)
    if not isinstance(value, list):
        return ()
    return tuple(str(tag).strip() for tag in value if str(tag).strip())


def _float_field(item: dict[str, Any], field: str) -> float:
    value = item.get(field)
    if value is None or value == "":
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:  # OverflowError: a huge integer
        raise PromptBaseError(
            f"Expected numeric PromptBase field '{field}', got {value!r}"
        ) from exc
    if not math.isfinite(number):
        # float() accepts "Infinity" and "NaN", which no price or rating can be, and
        # json.dumps would write them as literals that are not valid JSON.
        raise PromptBaseError(f"Expected a finite PromptBase field '{field}', got {value!r}")
    return number
