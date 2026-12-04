import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRecords, buildRecordSeries, EXACT_MAXIMA } from '../web/records.js';
import { nearestRecordN, referenceScores, recordAxisMaximum, recordTicks, PHI } from '../web/charts.js';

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
