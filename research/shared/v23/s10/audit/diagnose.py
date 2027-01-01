"""Recount W from frozen evidence and replay the released heads on recent bars."""
import csv
import gzip
import io
from collections import Counter, defaultdict
from pathlib import Path
import subprocess
import sys

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else Path(__file__).resolve().parents[2]
REPLAY = r"""
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {direction} from './supervised/live/direction.mjs';
import {predictD6} from './supervised/live/d6.mjs';
import {predictLocal} from './supervised/live/local.mjs';
import {contextFor,guardLocal} from './supervised/live/guard.mjs';
import {createTracker,compare} from './t9/trend.mjs';
const out=[];
for (const venue of ['bn','okx']) {
  const [m1,m6,ml]=['forward/weights','d6/weights','d6/local_weights'].map(
    dir=>JSON.parse(readFileSync(dir+'/'+venue+'.json','utf8')));
  const raw=gunzipSync(readFileSync('d8/flow/inputs/'+venue+'.csv.gz')).toString();
  if (!raw.startsWith('t,open,high,low,close,volume,')) throw Error('input schema');
  const rows=raw.trim().split('\n').slice(1).map(line=>{
    const [t,open,high,low,close,volume]=line.split(',').map(Number);
    return {venue,t,open,high,low,close,volume};
  });
  for (let i=288;i<288+4169;i++) {
    const bars=rows.slice(i-288,i+1),{t,close:price}=rows[i];
    const p=direction(venue,bars,t,m1);
    p.d6=predictD6(venue,bars,t,m6);
    p.local=predictLocal(venue,bars,t,ml);
    p.context=contextFor(bars);
    const g=guardLocal(p,{venue,t,price});
    const track=createTracker(venue);
    let event;
    for (const b of bars) event=track(b,t);
    for (const [j,h] of [30,45,60].entries()) {
      const {g2,w}=compare(g.shown[j],event);
      out.push([venue,t,h,g2,w,p.d6.scores[j],p.d6.cuts[j],p.directions[j]].join(','));
    }
  }
}
process.stdout.write(out.join('\n'));
"""


def read(name):
    with gzip.open(ROOT / name, 'rt', encoding='utf8') as stream:
        for r in csv.DictReader(stream):
            if r['period'] in ('90d', 'recent'):
                yield (r['period'], r['venue'], int(r['h']), int(r['t'])), r


def replay():
    result = subprocess.check_output(['node', '--input-type=module', '-e', REPLAY], cwd=ROOT, text=True)
    data = {}
    for venue, t, h, g2, w, score, cut, d1 in csv.reader(io.StringIO(result)):
        key = ('recent', venue, int(h), int(t))
        assert key not in data
        data[key] = (int(g2), int(w), float(score), float(cut), int(d1))
    assert len(data) == 25014
    return data


def recount():
    recent = replay()
    features, labels = {}, {}
    for k, r in read('confidence/features.csv.gz'):
        votes = int(r['g2']), int(r['w'])
        assert k not in features and votes[1] in (0, votes[0])
        if k[0] == 'recent':
            assert recent[k][:2] == votes, k
        features[k] = (*votes, float(r['hour']), float(r['quarter']))
    for k, r in read('t9/results/ledger.csv.gz'):
        if int(r['delay']) != 5:
            continue
        assert k not in labels and features[k][:2] == (int(r['g2']), int(r['w']))
        labels[k] = None
        if r['actual']:
            ret = (float(r['exit_px']) / float(r['entry']) - 1) * 10000
            actual = (ret > 0) - (ret < 0)
            assert actual == float(r['actual'])
            labels[k] = (actual, ret, float(r['w_net14'] or 0))
            if int(r['w']):
                assert r['w_net14']
    assert features.keys() == labels.keys() and len(labels) == 6*(25896+4169)

    stats, clock, groups = defaultdict(Counter), {}, defaultdict(list)
    for k in sorted(features):
        period, venue, h, t = k
        s = stats[period, h]
        g2, w, hour, quarter = features[k]
        s['slots'] += 1
        if not w:
            continue
        s['issued'] += 1
        # Choose before inspecting the outcome. Both directions share one clock.
        scope = (period, venue, h)
        spaced = t >= clock.get(scope, 0)
        if spaced:
            clock[scope] = t + h*60000
        if labels[k] is None:
            continue
        actual, ret, net = labels[k]
        hit = w == actual
        groups[period, venue, t].append((w, hit))
        s.update(n=1, hit=hit, net=net, gross=w*ret)
        s['correct_bp' if hit else 'wrong_bp'] += w*ret
        if period == 'recent':
            _, _, score, cut, d1 = recent[k]
            s['weak'] += abs(score) < cut
            if w == d1 and w*score >= cut:
                s.update(strong=1, strong_hit=hit, strong_net=net)
        # Archived hour and quarter are already multiplied by the sign of G2.
        if not hour:
            continue
        fade = w if hour < 0 else -w
        for tag, use in [('pair', True), ('spaced', spaced), ('big', abs(ret) >= 30),
                         ('prior', abs(hour) >= 2 and hour*quarter > 0)]:
            if use:
                s[tag] += 1
                s[tag+'_w'] += hit
                s[tag+'_fade'] += fade == actual
                s[tag+'_same'] += w == fade
                s[tag+'_net'] += net
                if tag == 'prior' and actual == -fade:
                    s.update(continued=1, continued_hit=hit)
    for (period, _, _), calls in groups.items():
        if len(calls) == 3:
            shared = stats[period, 'all']
            shared['n'] += 1
            if len({side for side, _ in calls}) == 1:
                shared.update(same=1, wrong=not any(hit for _, hit in calls))
    return stats


def report(stats):
    print('近期 JS 对照通过，25,014 个期限的 G2 和 W 各 0 个差异。')
    print()
    print('| 窗口 | 分钟 | 发出 / 时点 | 可判 | 命中 | 毛 bp | 净 bp |')
    print('|---|---:|---:|---:|---:|---:|---:|')
    for (p, h), s in stats.items():
        if h == 'all':
            continue
        n = s['n']
        print(f"| {p} | {h} | {s['issued']} / {s['slots']} | {n} | {s['hit']/n:.2%} | "
              f"{s['gross']/n:.2f} | {s['net']/n:.2f} |")
    print()
    for p in ('90d', 'recent'):
        a = stats[p, 30]
        print(f"{p} 30 分钟判对时平均毛 {a['correct_bp']/a['hit']:.2f} bp，"
              f"判错时 {a['wrong_bp']/(a['n']-a['hit']):.2f} bp。"
              f"prior 内事后延续前一小时方向时，判对 {a['continued_hit']} / {a['continued']}。")
        print()
        s = stats[p, 'all']
        print(f"{p} 三期均发出且可判 {s['n']} 组，同向 {s['same']} 组，"
              f"同向中三期全错 {s['wrong']} 组（{s['wrong']/s['same']:.2%}）。")
        print()
    print('| 窗口 | 分钟 | 配对口径 | 笔数 | 与反做同向 | W 命中 | 反做命中 | W 净 bp |')
    print('|---|---:|---|---:|---:|---:|---:|---:|')
    for (p, h), s in stats.items():
        if h == 'all':
            continue
        for tag in ('pair', 'spaced', 'prior', 'big'):
            n = s[tag]
            print(f"| {p} | {h} | {tag} | {n} | {s[tag+'_same']/n:.2%} | "
                  f"{s[tag+'_w']/n:.2%} | {s[tag+'_fade']/n:.2%} | {s[tag+'_net']/n:.2f} |")
    print()
    s = stats['recent', 30]
    print(f"近期 30 分钟，D6 强度低于其训练阈值 {s['weak']}/{s['n']}。三者同向且 D6 达标 "
          f"{s['strong']} 笔，命中 {s['strong_hit']/s['strong']:.2%}，净 {s['strong_net']/s['strong']:.2f} bp。")


if __name__ == '__main__':
    report(recount())
