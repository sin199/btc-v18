"""Synthetic dates only; does not touch the legacy experiment, market or registration."""
import copy
import json
import unittest
from pathlib import Path
from check_dates import evaluate, parse, load_schedule

class DateTests(unittest.TestCase):
    def setUp(self):
        self.s=json.loads(Path(__file__).with_name('schedule.json').read_text())
    def check(self,when='2026-12-18T15:20:00Z'):
        r=evaluate(self.s,parse(when))
        self.assertFalse(r['activation_allowed'])
        return r
    def test_original_conflict(self):
        r=self.check()['legacy']
        self.assertEqual(r['conflict_minutes'],611)
        self.assertEqual(r['latest_start_for_minimum_days']['utc'],'2026-12-21T00:00:00+00:00')
        self.assertEqual([x['max_days'] for x in r['whole_utc_day_options']],[27,26,25,24])
    def test_new_cohort(self):
        c=self.check()['candidate']
        self.assertEqual((c['calendar_days'],c['expected_5m_bars'],c['trimmed_scoring_bars']),(35,10080,10056))
        self.assertEqual(c['registration_buffer_hours'],24)
    def test_readiness_final_second(self):
        self.assertEqual(self.check('2026-12-30T00:01:00Z')['state'],'DRAFT_AWAIT_READINESS_AND_REVIEW')
    def test_after_readiness_requires_evidence(self):
        self.assertEqual(self.check('2026-12-30T00:01:01Z')['state'],'DRAFT_AWAIT_VERIFIED_EVIDENCE_AND_CONFIRMATION')
    def test_review_equality_missed(self):
        self.assertIn('REVIEW_DEADLINE_PASSED',self.check('2027-01-02T00:00:00Z')['state'])
    def test_registration_equality_missed(self):
        self.assertIn('DEADLINE_PASSED',self.check('2027-01-03T00:00:00Z')['state'])
    def test_expired_no_roll(self):
        self.assertIn('NEW_VERSION_REQUIRED',self.check('2027-02-09T00:00:00Z')['state'])
    def test_no_local_or_naive_times(self):
        for bad in ['2027-01-04T08:00:00+08:00','2027-01-04T00:00:00']:
            with self.subTest(bad=bad),self.assertRaises(ValueError):parse(bad)
    def test_no_legacy_expiry_change(self):
        self.s['legacy']['expiry']='2027-02-08T00:00:00Z'
        with self.assertRaises(ValueError):self.check()
    def test_no_shift(self):
        self.s['candidate']['start']='2027-01-05T00:00:00Z'
        with self.assertRaises(ValueError):self.check()
    def test_no_weakening(self):
        orig=copy.deepcopy(self.s)
        for field,value in [('complete_days',24),('price_coverage',.998),('common_valid',.97),
                            ('f1_delta_min',.009),('net_ci_lower_strictly_above_bp',-3),
                            ('rr_min',1.49),('ece_max',.051),('valid_reps_min',9899),
                            ('ci_each_two_sided',.95),('receipt_limit_ms',60001),
                            ('readiness_bars_each_venue',287)]:
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.s=copy.deepcopy(orig);self.s['gates'][field]=value;self.check()
    def test_no_single_venue(self):
        self.s['candidate']['venue_set']=['okx']
        with self.assertRaises(ValueError):self.check()
    def test_no_price_fallback(self):
        self.s['candidate']['mode']='price'
        with self.assertRaises(ValueError):self.check()
    def test_no_status_flip(self):
        self.s['status']='ACTIVE'
        with self.assertRaises(ValueError):self.check()
    def test_no_silent_bank_change(self):
        self.s['candidate']['new_bank_seed']=181865
        with self.assertRaises(ValueError):self.check()

    def test_source_anchors(self):
        original=copy.deepcopy(self.s)
        for key in ('lab_base','rr03_snapshot'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.s=copy.deepcopy(original);self.s[key]='0'*40;self.check()

    def test_counts_and_ranges(self):
        original=copy.deepcopy(self.s)
        for key,value in [('complete_days',25.5),('complete_days',26),('price_coverage',1.1),
                          ('price_coverage',float('inf')),('valid_reps_min',10001),('receipt_limit_ms',0)]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.s=copy.deepcopy(original);self.s['gates'][key]=value;self.check()

    def test_exact_type_and_keys(self):
        original=copy.deepcopy(self.s)
        for key in ('days','new_bank_seed','source_fold'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.s=copy.deepcopy(original);self.s['candidate'][key]=float(self.s['candidate'][key]);self.check()
        self.s=copy.deepcopy(original);self.s['gates']['unknown']=123
        with self.assertRaises(ValueError):self.check()

    def test_duplicate_and_nonfinite_json_rejected(self):
        for source in ['{"x": 1,"x": 2}', '{"x": NaN}', '{"x": Infinity}']:
            with self.subTest(source=source),self.assertRaises(ValueError):load_schedule(source)

    def test_evidence_not_verified_and_missing_budgets(self):
        result=self.check()
        self.assertEqual(result['evidence_check'],'NOT_PERFORMED')
        self.assertEqual(result['candidate']['max_missing_price_rows_in_trimmed_cohort'],10)
        self.assertEqual(result['candidate']['max_missing_common_rows_in_trimmed_cohort'],201)


if __name__=='__main__':
    unittest.main(verbosity=2)
