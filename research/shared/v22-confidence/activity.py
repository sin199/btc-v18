"""Read-only, cursor-based GitHub publication evidence for V22-09 and V22-10."""
from datetime import datetime
import json
import re
import subprocess
from urllib.parse import parse_qs, urlencode, urlsplit


API = "https://api.github.com/repos/sin199/btc-v18/activity"
REFS = {"refs/heads/research/v22-live-25c8726", "refs/heads/research/v22-depth-25c8726"}
FIELDS = ("after", "before", "activity_type", "ref", "id", "timestamp")


def default(url):
    """One public GET. No credentials, curl config, redirects or retries."""
    query = parse_qs(urlsplit(url).query)
    if (url.partition("?")[0] != API or len(query.get("ref", [])) != 1
            or query["ref"][0] not in REFS):
        raise ValueError("unexpected GitHub endpoint or branch")
    result = subprocess.run(
        ["curl", "-q", "-sS", "--globoff", "--max-time", "20",
         "-w", "\n%{http_code}\n%header{link}", url], capture_output=True,
    )
    body, status, link = result.stdout.rsplit(b"\n", 2)
    if status in (b"401", b"403", b"451"):
        raise PermissionError(f"GitHub activity denied (HTTP {int(status)})")
    result.check_returncode()
    return int(status), body, link.decode("ascii")


def _next(link, ref):
    """Extract only an opaque cursor. Never request the Link URL itself."""
    targets = []
    for target, params in re.findall(r"<([^<>]+)>([^<]*)", link):
        rel = re.search(r';\s*rel\s*=\s*(?:"([^"]*)"|([^;,\s]+))', params, re.I)
        if rel and "next" in (rel[1] or rel[2] or "").lower().split():
            targets.append(target)
    if not targets:
        return None
    if len(targets) != 1:
        raise ValueError("ambiguous GitHub next page")
    parts = urlsplit(targets[0])
    if (parts.scheme != "https" or parts.netloc != "api.github.com"
            or (parts.path != urlsplit(API).path
                and not re.fullmatch(r"/repositories/[0-9]+/activity", parts.path))):
        raise ValueError("unexpected GitHub activity link")
    params = parse_qs(parts.query, keep_blank_values=True, errors="strict")
    if params.get("ref", [ref]) != [ref]:
        raise ValueError("unexpected branch in next page")
    cursors = [(name, value) for name in ("after", "before") for value in params.get(name, [])]
    if len(cursors) != 1 or not cursors[0][1]:
        raise ValueError("missing or ambiguous GitHub cursor")
    return cursors[0]


def verify(ref, expected, page_size=100, getter=default):
    """Check every requested event field. The caller checks the slot deadlines.

    expected maps commit SHA to at least after, before, activity_type and ref.
    getter(url) returns (HTTP status, JSON bytes or text, Link header or "").
    Returned items include only the six public evidence fields.
    """
    if ref not in REFS or type(page_size) is not int or not 1 <= page_size <= 100:
        raise ValueError("unexpected branch or page size")
    for sha, want in expected.items():
        if (not isinstance(want, dict) or not re.fullmatch("[0-9a-f]{40}", sha)
                or want.get("after") != sha or want.get("ref") != ref
                or not re.fullmatch("[0-9a-f]{40}", want.get("before", ""))
                or want.get("activity_type") not in ("push", "branch_creation")):
            raise ValueError(f"incomplete or inconsistent expected event for {sha}")

    found, ids, cursors = {}, set(), set()
    cursor = None
    pages = 0
    while len(found) < len(expected):
        query = dict(ref=ref, per_page=page_size)
        if cursor is not None:
            query[cursor[0]] = cursor[1]
        status, body, link = getter(API + "?" + urlencode(query))
        pages += 1
        if status in (401, 403, 451):
            raise PermissionError(f"GitHub activity denied (HTTP {status})")
        if status != 200:
            raise OSError(f"GitHub activity unavailable (HTTP {status})")
        events = json.loads(body)
        if not isinstance(events, list):
            raise ValueError("expected GitHub activity list")
        for event in events:
            if not isinstance(event, dict) or event.get("ref") != ref:
                raise ValueError("malformed event or unexpected branch")
            receipt = event.get("id")
            if type(receipt) is not int or receipt <= 0 or receipt in ids:
                raise ValueError("invalid or repeated GitHub activity ID")
            ids.add(receipt)
            sha = event.get("after")
            if sha not in expected:
                continue
            if sha in found:
                raise ValueError(f"duplicate publication for {sha}")
            for key, value in expected[sha].items():
                if (key not in event or type(event[key]) is not type(value)
                        or event[key] != value):
                    raise ValueError(f"GitHub {key} mismatch for {sha}")
            ts = event.get("timestamp")
            if not isinstance(ts, str) or datetime.fromisoformat(ts).tzinfo is None:
                raise ValueError(f"missing or ambiguous publication time for {sha}")
            found[sha] = {key: event[key] for key in FIELDS}
        if len(found) == len(expected):
            break
        cursor = _next(link, ref)
        if not events or cursor is None:
            raise ValueError(f"missing GitHub evidence for {sorted(expected.keys() - found.keys())}")
        if cursor in cursors:
            raise ValueError("repeated GitHub activity cursor")
        cursors.add(cursor)
    return dict(pages=pages, checked=len(found), items=found)
