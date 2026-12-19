// Sidecar only. A valid V16 frame owns the official direction and state.
const V16Stages = (() => {
  const Q = 900000
  const labels = ['等待共振', '趋势萌芽', '趋势形成', '趋势确认']

  function read(r, bars, trigger) {
    if (!r || !r.a || !r.h || bars.length !== 9) return null
    const {t, c, a, d, h, live, why, ended} = r
    const b = bars[8], before = bars.slice(0, 8)
    if (t % Q || b.c !== c || bars.some((x,i) => x.t !== t-(9-i)*Q) ||
        h.t !== t-t%(4*Q) || a.t !== t-t%(16*Q) || (d && d.t !== t-t%(96*Q)) ||
        ![h.ema,h.c,h.perp,h.spot,a.adx].every(Number.isFinite)) return null

    const bias = Math.sign(h.c-h.ema)
    const aligned = bias*h.spot > 0 && bias*h.perp > 0
    const side = live?.s || (aligned ? bias : 0)
    const tested = side || bias
    const fired = trigger(b, before, tested, h.ema)
    const level = live ? 3 : !aligned ? 0 : fired ? 2 : 1
    return {
      t, c, level, side, bias, official: live?.s || 0, phase: live?.phase || '',
      since: live?.t || null, ended: ended?.end === t, why, fired,
      barrier: tested > 0 ? Math.max(...before.map(x=>x.h)) :
               tested < 0 ? Math.min(...before.map(x=>x.l)) : null,
      hour: h.c, ema: h.ema, spot: h.spot, perp: h.perp,
      adx: a.adx, prev: a.prev, stack: a.s, di: a.di,
      band: a.open ? a.mid : 0, day: d?.strong ?? null,
      close4: a.c, averages: [a.fast, a.medium, a.slow]
    }
  }
  return {labels, read}
})()
