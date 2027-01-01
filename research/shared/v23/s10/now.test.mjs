import test from "node:test";
import assert from "node:assert/strict";
import {currentMove} from "./now.mjs";

const step = 300000, asOf = 1798720200000;
function bars(hour, quarter, range = 4) {
  const close = 50000;
  return Array.from({length:13}, (_, i) => {
    const price = close/(1 + (i === 0 ? hour : i === 9 ? quarter : 0)/10000);
    const half = price*range/20000;
    return {t:asOf - (12-i)*step, open:price, high:price+half, low:price-half,
      close:price, volume:42};
  });
}

test("收盘回看以 15 和 60 分钟前为基准，收盘时间有效至下一根", () => {
  const input = bars(78, -22);
  for (const at of [asOf, asOf+step-1]) {
    const m = currentMove(input, {asOf:at});
    assert.equal(m.t, asOf);
    assert.equal(m.close, 50000);
    assert.ok(Math.abs(m.hour - 78) < 1e-8);
    assert.ok(Math.abs(m.quarter + 22) < 1e-8);
    assert.match(m.note, /不预测未来方向/);
  }
  for (const at of [asOf-1, asOf+step, NaN, null, asOf+.5, String(asOf)])
    assert.throws(() => currentMove(input, {asOf:at}));
});

test("取后 12 根振幅，保护距离沿用 15–45 bp 和一位小数", () => {
  const input = bars(40, 9, 19.87);
  input[0].high = 500000;
  assert.equal(currentMove(input).limitBp, 19.9);
  assert.equal(currentMove(bars(10, 4, 1)).limitBp, 15);
  assert.equal(currentMove(bars(-110, -18, 60)).limitBp, 45);
  assert.equal(currentMove(bars(-80, -27, 60)).kind, "down");
});

test("强走势需一小时达到两倍保护距离且 15 分钟同向，小波动优先判为窄幅", () => {
  for (const [hour, quarter, kind, dir] of [
    [30, 2, "strong-up", 1], [-30, -2, "strong-down", -1],
    [29.99, 4, "up", 1], [30, 0, "up", 1], [0, -15, "down", -1],
    [0, 0, "range", 0], [14.99, -12, "range", 0],
    [83, -1, "pullback", 0], [-75, 23, "rebound", 0],
  ]) {
    const m = currentMove(bars(hour, quarter), {side:1});
    assert.equal(m.kind, kind);
    assert.equal(m.direction, dir);
    assert.equal(m.strong, kind.startsWith("strong-"));
    assert.ok(m.label.length);
    if (!dir) assert.equal(m.warning, "");
  }
});

test("W 只决定冲突提示，不能修改事实或行情", () => {
  for (const dir of [-1, 1]) {
    const input = Object.freeze(bars(40*dir, 12*dir).map(Object.freeze));
    const plain = currentMove(input);
    assert.deepEqual(plain, currentMove(input, {side:dir}));
    assert.ok(Object.isFrozen(plain));
    const conflict = currentMove(input, {side:-dir});
    assert.equal(conflict.against, true);
    assert.match(conflict.warning, /相反/);
    assert.deepEqual({...conflict, against:false, warning:""}, plain);
    assert.equal(currentMove(bars(19*dir, 8*dir), {side:-dir}).against, true);
  }
});

test("拒绝错序、错所、错约、坏行情、错误方向及空洞", () => {
  for (const bad of [null, [], new Array(13), bars(20, 9).slice(1), bars(20, 9).reverse()])
    assert.throws(() => currentMove(bad));
  for (const side of [2, null, "1", NaN])
    assert.throws(() => currentMove(bars(20, 9), {side}));
  for (const patch of [{t:asOf}, {t:asOf-7*step+1}, {close:NaN}, {low:0},
    {high:Infinity}, {volume:0}, {volume:"1"}, {open:60000}, {close:40000},
    {venue:"bn"}, {symbol:"BTCUSDT"}]) {
    const input = bars(40, 16);
    Object.assign(input[5], patch);
    assert.throws(() => currentMove(input));
  }
});
