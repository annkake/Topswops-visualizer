import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRecords, buildRecordSeries, EXACT_MAXIMA } from '../web/records.js';
import { drawRecordsChart, plotRecord, ratioLabel, recordDomain, validRange, nearestRecordN, referenceScores, recordAxisMaximum, recordTicks, PHI } from '../web/charts.js';

const text = readFileSync(new URL('../records.tsv', import.meta.url), 'utf8');
const table = parseRecords(text);

function fakeCanvas(width = 640, height = 240) {
  return {
    getBoundingClientRect() { return { left: 100, top: 50, width, height }; },
  };
}

test('record series covers all N in order', () => {
  const series = buildRecordSeries(table);
  assert.equal(series.length, 512);
  assert.deepEqual(series[0], { n: 1, score: 0, exact: true });
  assert.equal(series[20].score, EXACT_MAXIMA[20]);
  assert.equal(series[21].n, 22);
  assert.equal(series.at(-1).n, 512);
  assert.equal(series.at(-1).score, table.get(512).score);
});

test('nearestRecordN maps pointer x positions to valid N values', () => {
  const series = buildRecordSeries(table);
  const canvas = fakeCanvas();
  assert.equal(nearestRecordN(series, 100, canvas), 1);
  assert.equal(nearestRecordN(series, 100 + 640, canvas), 512);
  const middle = nearestRecordN(series, 100 + 106 + (640 - 106 - 24) / 2, canvas);
  assert.equal(middle, 257);
  assert.equal(nearestRecordN(series, 100 - 1000, canvas), 1);
  assert.equal(nearestRecordN(series, 100 + 9999, canvas), 512);
});


test('reference curves and plot range remain finite through N=512', () => {
  const series = buildRecordSeries(table);
  assert.equal(referenceScores(512).quadratic, 262144);
  assert.equal(referenceScores(1).exponential, PHI);
  assert.ok(Number.isFinite(referenceScores(512).exponential));
  assert.ok(recordAxisMaximum(series, true) > recordAxisMaximum(series));
  for (const full of [false, true]) for (const log of [false, true]) {
    const max = recordAxisMaximum(series, full);
    const ticks = recordTicks(max, log);
    assert.equal(ticks[0], 0);
    assert.equal(ticks.at(-1), max);
    assert.ok(ticks.every((v, i) => Number.isFinite(v) && (!i || v > ticks[i - 1])));
  }
});

test('inclusive N range, singleton and invalid input', () => {
  assert.ok(validRange(1, 1024, 1024));
  assert.ok(validRange(89, 89, 1024));
  for (const [l, r] of [[0,1], [89,88], [513,1025], [NaN,70], [3.5,15], [5,6.5]]) {
    assert.equal(validRange(l, r, 1024), false);
  }
  const range = buildRecordSeries(table).slice(21, 100);
  assert.equal(nearestRecordN(range, 206, fakeCanvas()), 22);
  assert.equal(nearestRecordN(range, 461, fakeCanvas()), 61);
  assert.equal(nearestRecordN(range, 716, fakeCanvas()), 100);
  assert.equal(nearestRecordN([range[67]], 100, fakeCanvas()), 89);
});

test('normalization applies to the score and both reference curves without changing source data', () => {
  const p = Object.freeze({ n: 89, score: 11840 });
  assert.equal(plotRecord(p, false).value, 11840);
  const point = plotRecord(p, true);
  assert.equal(point.value, 11840 / 89 ** 2);
  assert.equal(point.quadratic, 1);
  assert.equal(point.exponential, PHI ** 89 / 89 ** 2);
  assert.equal(ratioLabel(0), '0');
  assert.notEqual(ratioLabel(1 / 1024 ** 2), '0');
});

test('focused window isolates small improvements, even beside a zero', () => {
  const series = [0, 1].map((score, i) => plotRecord({ n: 513 + i, score }, true));
  const [lo, hi] = recordDomain(series, { normalized: true, zoom: true });
  assert.equal(lo, 0);
  assert.ok(hi > series[1].value && hi < 0.00001);
  const log = recordTicks(hi, true, lo);
  assert.ok(log.every((v, i) => !i || v > log[i - 1]));
  assert.deepEqual(recordDomain([series[0]], { zoom: true }), [0, 1]);
});

test('canvas uses the actual range at desktop and phone widths, with finite coordinates', t => {
  const old = globalThis.window;
  globalThis.window = { devicePixelRatio: 2 };
  t.after(() => { if (old === undefined) delete globalThis.window; else globalThis.window = old; });
  for (const width of [254, 375, 900]) for (const normalized of [false, true]) {
    for (const full of [false, true]) for (const scaleMode of ['log', 'linear']) {
      for (const [l, r] of [[1,1024],[89,89],[510,514],[513,1024],[1023,1024]]) {
        const labels = [], arcs = [];
        const context = new Proxy({}, { get: (_, key) => (...args) => {
          if (key === 'fillText') labels.push(args.shift());
          if (key === 'arc') arcs.push(args[0]);
          if (key === 'setLineDash') return;
          assert.ok(args.every(Number.isFinite), key);
          if (key === 'moveTo' || key === 'lineTo') assert.ok(args[1] >= -1 && args[1] <= 241);
        }});
        const canvas = { ...fakeCanvas(width), getContext: () => context };
        const series = Array.from({ length: r-l+1 }, (_, i) => ({
          n: i+l, score: table.get(i+l)?.score ?? Number(i+l === 513), exact: i+l <= 21
        }));
        const result = drawRecordsChart(canvas, series, {
          normalized, full, scaleMode, selectedN: 50, focusN: r, zoom: l !== 1 || r !== 1024
        });
        assert.ok(result.maxScore > result.minScore);
        assert.equal(new Set(labels.slice(0, 5)).size, 5);
        assert.equal(labels[5], String(l));
        assert.equal(labels.at(-1), String(r));
        assert.equal(new Set(labels.slice(5)).size, labels.length - 5);
        assert.equal(nearestRecordN(series, 100 + arcs.at(-1), canvas), r);
      }
    }
  }
});
