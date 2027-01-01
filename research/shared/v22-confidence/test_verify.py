"""Exercise the publication clock with synthetic archived events."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from verify import Addition, ENTRY, EXIT, STUDIES, publication_evidence


class PublicationClock(unittest.TestCase):
    def test_receipt_cutoff_and_local_metadata(self):
        for number, study in STUDIES.items():
            with self.subTest(study=number), TemporaryDirectory() as tmp:
                path = Path(tmp)
                utc = study.begin
                prefix = f"records/{utc[:10]}/{utc[11:13]}"
                (path/prefix).mkdir(parents=True)
                f = f"{prefix}/forecast.json"
                p = f"{prefix}/proof.json"
                i = f"{prefix}/input.json.gz"
                c = f"{prefix}/" + ("close.json.gz" if number == "10" else "close.json")
                old, new = "a"*40, "b"*40
                tracked = {i:Addition(new, old, 2), f:Addition(new, old, 2),
                           p:Addition("c"*40, new, 0), c:Addition("c"*40, new, 0)}
                raw = [{"end_ns": (study.first+100)*1_000_000}]
                if number == "10":
                    raw = dict(early=[], late=[], bars=raw)
                (path/i).write_bytes(gzip.compress(json.dumps(raw).encode(), mtime=0))
                request = {"end_ns": (study.first+EXIT)*1_000_000}
                if number == "10":
                    (path/c).write_bytes(gzip.compress(json.dumps([request]).encode(), mtime=0))
                else:
                    (path/c).write_text(json.dumps(dict(prior=[], request=request)))
                event = dict(ref=study.ref, id=1, activity_type="push", after=new, before=old, timestamp=utc)
                (path/p).write_text(json.dumps(dict(event=event, commit=new)))
                row = dict(utc=utc, pushed=utc, sha=new, state="SCORED")

                # Limit this test to a single hour without changing the real grid.
                with patch.object(type(study), "grid", new_callable=unittest.mock.PropertyMock,
                                  return_value=range(study.first, study.first+1)), \
                        patch("verify.git", return_value="0"*40):
                    report = publication_evidence(path, study, [row], tracked, study.first+EXIT, 17, False)
                    self.assertEqual(report["verified_timely"], 1)
                    self.assertEqual(report["entry_lead_seconds"], [ENTRY/1000]*2)
                    with self.assertRaisesRegex(ValueError, "after snapshot"):
                        publication_evidence(path, study, [row], tracked, study.first+EXIT-1, 17, False)
                    with self.assertRaisesRegex(ValueError, "ancestry"):
                        publication_evidence(path, study, [row],
                                             tracked | {p:Addition("d"*40, old, 5)},
                                             study.first+EXIT, 17, False)
                    with self.assertRaisesRegex(ValueError, "split"):
                        publication_evidence(path, study, [row],
                                             tracked | {i:Addition(old, old, 3)},
                                             study.first+EXIT, 17, False)
