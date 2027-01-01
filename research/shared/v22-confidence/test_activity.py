"""Synthetic API responses only. No HTTP, Git, filesystem or subprocess side effects."""
import json
import subprocess
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

import activity


LIVE = "refs/heads/research/v22-live-25c8726"
DEPTH = "refs/heads/research/v22-depth-25c8726"


def event(i, ref=LIVE):
    return dict(id=50_000+i, before=f"{i-1:040x}", after=f"{i:040x}", ref=ref,
                activity_type="branch_creation" if i == 1 else "push",
                timestamp="2026-12-21T03:58:42Z")


def expect(*items):
    return {v["after"]: v for v in items}


def page(items, link=""):
    return 200, json.dumps(items).encode(), link


def next_link(cursor):
    query = urlencode(dict(after=cursor, ignored="never-copy", per_page=98))
    return ('<https://api.github.com/repositories/123/activity?before=prev>; rel="prev", '
            f'<https://api.github.com/repositories/123/activity?{query}>; rel="next"')


class Activity(unittest.TestCase):
    def test_small_pages_seals_and_opaque_cursor(self):
        a, b, c = [event(i, DEPTH) for i in range(1, 4)]
        minimal = {k: a[k] for k in ("activity_type", "ref", "after", "before")}
        token = "next+/= &before=%3D#"
        get = Mock(side_effect=[page([c, b], next_link(token)),
                                page([a | {"actor": {"login": "omitted"}}], next_link("x"))])
        target = expect(minimal, c)
        out = activity.verify(DEPTH, target, page_size=2, getter=get)
        self.assertEqual(out, dict(checked=2, pages=2, items=expect(a, c)))
        self.assertEqual(target, expect(minimal, c))
        self.assertEqual(get.call_count, 2)
        for i, call in enumerate(get.call_args_list):
            url = call.args[0]
            self.assertEqual(url.partition("?")[0], activity.API)
            query = {"ref": [DEPTH], "per_page": ["2"]}
            if i:
                query["after"] = [token]
            self.assertEqual(parse_qs(urlsplit(url).query), query)

    def test_older_than_latest_hundred(self):
        events = [event(i) for i in range(101, 0, -1)]
        get = Mock(side_effect=[page(events[:100], next_link("older")), page(events[100:])])
        out = activity.verify(LIVE, expect(*events), getter=get)
        self.assertEqual((out["pages"], out["checked"]), (2, 101))

    def test_no_request_needed(self):
        get = Mock(side_effect=AssertionError("unexpected request"))
        self.assertEqual(activity.verify(LIVE, {}, getter=get), dict(checked=0, pages=0, items={}))
        for ref, size in (("refs/heads/main", 1), (LIVE, 0), (LIVE, 101), (LIVE, True)):
            with self.assertRaises(ValueError):
                activity.verify(ref, expect(event(1)), page_size=size, getter=get)
        for change in (dict(ref=DEPTH), dict(after="0"*40), dict(activity_type="force_push")):
            e = event(2)
            with self.assertRaises(ValueError):
                activity.verify(LIVE, {e["after"]: e | change}, getter=get)
        with self.assertRaises(ValueError):
            activity.verify(LIVE, {event(2)["after"]: {"ref": LIVE}}, getter=get)
        get.assert_not_called()

    def test_mismatched_receipts(self):
        a = event(3)
        changes = (dict(id=a["id"]+1), dict(before="1"*40), dict(after="2"*40),
                   dict(timestamp="2026-12-21T03:58:43Z"), dict(ref=DEPTH),
                   dict(activity_type="branch_creation"))
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                activity.verify(LIVE, expect(a), getter=Mock(return_value=page([a | change])))
        minimum = {k: a[k] for k in ("after", "before", "activity_type", "ref")}
        for change in (dict(id=None), dict(timestamp="2026-12-21T03:58:42")):
            with self.assertRaises(ValueError):
                activity.verify(LIVE, expect(minimum), getter=Mock(return_value=page([a | change])))

    def test_duplicate_page_cursor_id_or_publication(self):
        a, b, c = event(1), event(2), event(3)
        for responses in ([page([c], next_link("a")), page([c], next_link("b"))],
                          [page([c], next_link("a")), page([b], next_link("a"))],
                          [page([c], next_link("a")), page([a | {"id": c["id"]}])],
                          [page([a, a | {"id": 9999}])],
                          [page([b])], [page([])]):
            with self.assertRaises(ValueError):
                activity.verify(LIVE, expect(a), getter=Mock(side_effect=responses))

    def test_cursor_confusion_fails_closed(self):
        for link in ('<https://not-github.invalid/next?after=x>; rel="next"',
                     f'<{activity.API}?after=x&after=y>; rel="next"',
                     f'<{activity.API}?before=x&after=y>; rel="next"',
                     f'<{activity.API}?ref=other&after=x>; rel="next"',
                     f'<{activity.API}?page=2>; rel="next"',
                     next_link("x") + ", " + next_link("y")):
            get = Mock(return_value=page([event(3)], link))
            with self.assertRaises(ValueError):
                activity.verify(LIVE, expect(event(1)), getter=get)
            self.assertEqual(get.call_count, 1)

    def test_denial_stops_even_midway(self):
        for code in (401, 403, 451):
            get = Mock(side_effect=[page([event(2)], next_link("n")),
                                    (code, b"not JSON", next_link("no"))])
            with self.assertRaises(PermissionError):
                activity.verify(LIVE, expect(event(1)), getter=get)
            self.assertEqual(get.call_count, 2)
        get = Mock(return_value=(429, b"", ""))
        with self.assertRaises(OSError):
            activity.verify(LIVE, expect(event(1)), getter=get)
        self.assertEqual(get.call_count, 1)

    @patch("activity.subprocess.run")
    def test_transport_no_redirect_retry_or_login(self, run):
        with self.assertRaises(ValueError):
            activity.default("https://not-github.invalid/fake")
        run.assert_not_called()
        run.return_value = subprocess.CompletedProcess([], 0, stdout=b"denied\n403\n")
        with self.assertRaises(PermissionError):
            activity.verify(LIVE, expect(event(1)))
        self.assertEqual(run.call_count, 1)
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["curl", "-q"])
        self.assertTrue(args[-1].startswith(activity.API + "?"))
        self.assertFalse(set(args) & {"-L", "--location", "--retry", "-u", "--netrc", "-H"})


if __name__ == "__main__":
    unittest.main()
