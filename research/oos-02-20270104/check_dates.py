"""Offline, read-only date and protocol guard for a DRAFT; never registers or runs models."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
UTC = timezone.utc
BJT = timezone(timedelta(hours=8))
DAY = timedelta(days=1)
BAR = timedelta(minutes=5)
MINUTE = timedelta(minutes=1)

# Deliberately pin original statistical requirements independently of schedule.json.
MINIMA = dict(complete_days=25, price_coverage=.999, common_valid=.98,
              events_per_venue=100, alerts_per_model_per_venue=150,
              risk_candidates_per_venue=200, risk_hits_per_venue=40,
              risk_group_minimum=50, f1_delta_min=.01, f1_ci_lower_strictly_above=0,
              net_ci_lower_strictly_above_bp=-2, recall_delta_min=0,
              rr_min=1.5, rr_ci_lower_strictly_above=1, bss_ci_lower_strictly_above=0,
              adjusted_risk_coef_strictly_above=0, valid_reps_min=9900,
              calibration_slope_min=.8)
MAXIMA = dict(false_alarm_delta_max=.02, ece_max=.05,
              calibration_slope_max=1.2, calibration_intercept_abs_max=.2,
              receipt_limit_ms=60000)
EQUAL = dict(risk_threshold=.32, calibration_quantile=.98, cooldown_bars=6,
             bootstrap_reps=10000, bootstrap_seed=181702, primary_block_days=7,
             sensitivity_block_days=3, ci_each_two_sided=.9875,
             readiness_bars_each_venue=288, readiness_receipts_each_venue=864,
             readiness_each_recovery_path=288)

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def parse(v):
    # Only explicit UTC or UTC+00:00 for machine schedule; no naive or local timestamps.
    require(isinstance(v, str) and (v.endswith('Z') or v.endswith('+00:00')),
            'timestamp must explicitly be UTC')
    d = datetime.fromisoformat(v.replace('Z', '+00:00'))
    require(d.utcoffset() == timedelta(0), 'timestamp must be UTC')
    return d

def fmt(d):
    return {'utc': d.isoformat(), 'beijing': d.astimezone(BJT).isoformat()}

def midnight(d):
    return (d.hour, d.minute, d.second, d.microsecond) == (0, 0, 0, 0)

def whole_days(start, end):
    require(midnight(start) and midnight(end) and end > start, 'positive whole UTC days required')
    return (end-start).days

def evaluate(s, as_of):
    require(s['status'] == 'DRAFT_NOT_PREREGISTERED' and s['research_only'] is True,
            'this checker accepts only a non-activated research draft')
    require(s['experiment_id'] == 'OOS-02-20270104-R1', 'new experiment required; no rescheduling in place')
    l, c, g = s['legacy'], s['candidate'], s['gates']
    for k, v in MINIMA.items():
        require(type(g[k]) in (int,float) and g[k] >= v, f'weakened gate: {k}')
    for k, v in MAXIMA.items():
        require(type(g[k]) in (int,float) and 0 <= g[k] <= v, f'weakened gate: {k}')
    for k, v in EQUAL.items():
        require(type(g[k]) in (int,float) and g[k] == v, f'changed fixed gate: {k}')
    require(g['calibration_slope_min'] <= g['calibration_slope_max'], 'reversed slope gate')
    old_start, old_end, old_deadline = map(parse, (l['start'],l['expiry'],l['registration_deadline']))
    a, b, last = map(parse, (l['rr03_start'],l['rr03_end'],l['rr03_last_deadline']))
    require((old_start, old_end, old_deadline, a,b,last) == tuple(map(parse, (
        '2026-12-19T00:00:00Z','2027-01-15T00:00:00Z','2026-12-19T00:00:00Z',
        '2026-12-18T10:10:00Z','2026-12-19T10:10:00Z','2026-12-19T10:11:00Z'))),
        'legacy source timestamps altered')
    require(b-a == DAY and last == b+MINUTE and l['binance_preflight_http'] == 451,
            'legacy RR-03 facts altered')
    latest = old_end - g['complete_days']*DAY
    starts = [old_start+i*DAY for i in range(4)]
    p = {k:parse(c[k]) for k in ['archive_exclusive_end','readiness_start','readiness_end',
         'readiness_last_deadline','quality_review_deadline','registration_deadline','start','end',
         'final_receipt_deadline']}
    expected = dict(archive_exclusive_end='2026-12-16T00:00:00Z',
                    readiness_start='2026-12-29T00:00:00Z',
                    readiness_end='2026-12-30T00:00:00Z',
                    readiness_last_deadline='2026-12-30T00:01:00Z',
                    quality_review_deadline='2027-01-02T00:00:00Z',
                    registration_deadline='2027-01-03T00:00:00Z',
                    start='2027-01-04T00:00:00Z',end='2027-02-08T00:00:00Z',
                    final_receipt_deadline='2027-02-08T00:01:00Z')
    require(p == {k:parse(v) for k,v in expected.items()}, 'dates changed: separate reviewed version required')
    require(p['archive_exclusive_end'] < p['readiness_start'] < p['readiness_end']
            < p['readiness_last_deadline'] < p['quality_review_deadline']
            < p['registration_deadline'] < p['start'] < p['end'] < p['final_receipt_deadline'],
            'invalid date order')
    require(whole_days(p['readiness_start'],p['readiness_end'])==1 and
            p['readiness_last_deadline']==p['readiness_end']+MINUTE, 'readiness duration')
    require(p['registration_deadline'] <= p['start']-DAY, 'registration lead less than 24h')
    n = whole_days(p['start'],p['end'])
    require(n==c['days']==35 and n>=g['complete_days'], 'inadequate or altered cohort')
    require(p['final_receipt_deadline']==p['end']+MINUTE, 'last receipt deadline')
    require(c['venue_set']==['bn','okx'] and c['mode']=='full' and c['source_fold']==365
            and c['new_bank_seed']==20270104, 'frozen proposed design changed')
    require(as_of.tzinfo is not None and as_of.utcoffset()==timedelta(0), 'as_of must be UTC')
    if as_of >= p['registration_deadline']:
        state='DRAFT_DEADLINE_PASSED_NEW_VERSION_REQUIRED'
    elif as_of >= p['quality_review_deadline']:
        state='DRAFT_REVIEW_DEADLINE_PASSED_NEW_VERSION_REQUIRED'
    elif as_of <= p['readiness_last_deadline']:
        state='DRAFT_AWAIT_READINESS_AND_REVIEW'
    else:
        state='DRAFT_AWAIT_VERIFIED_EVIDENCE_AND_CONFIRMATION'
    return {
        'as_of':fmt(as_of), 'time_check':'PASS', 'activation_allowed':False,
        'state':state,
        'legacy':{'conflict_minutes':int((last-old_deadline).total_seconds()/60),
                  'latest_start_for_minimum_days':fmt(latest),
                  'whole_utc_day_options':[{'start':fmt(x),'max_days':whole_days(x,old_end)} for x in starts],
                  'status':'BLOCKED_NO_VERIFIED_DUAL_FULL_READINESS'},
        'candidate':{k:fmt(v) for k,v in p.items()} | {
            'calendar_days':n,'expected_5m_bars':n*288,'trimmed_scoring_bars':n*288-24,
            'registration_buffer_hours':(p['start']-p['registration_deadline']).total_seconds()/3600,
            'missing_complete_days_budget':n-g['complete_days'],
            'status':'DRAFT_ONLY_NOT_REGISTERED'},
        'missing_proof':['final RR-03 audit (not sufficient alone)',
                         'lawful access and fixed full UTC day dual-venue full-input readiness',
                         'new model, provenance and independent replay manifest',
                         'trusted external registration timestamp and receipt',
                         'explicit user confirmation for this task'],
        'notes':['No market requests, file writes, registration, model inference or remote changes.',
                 'Passing date arithmetic cannot authorize activation; no evidence verification implemented.',
                 'Original measurement expiry is never extended. Deadline equality is too late.']
    }

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--schedule',type=Path,default=HERE/'schedule.json')
    ap.add_argument('--as-of',help='explicit UTC time for offline audit only; defaults to actual UTC clock')
    a=ap.parse_args()
    try:
        out=evaluate(json.loads(a.schedule.read_text()),parse(a.as_of) if a.as_of else datetime.now(UTC))
    except (ValueError,KeyError,TypeError,OSError) as e:
        ap.exit(2,f'CHECK FAILED: {e}\n')
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
