import test from 'node:test';
import assert from 'node:assert/strict';
import { flip, countFixedPoints, simulate, generateDeck } from '../web/simulation.js';
import { buildChartBars, columnRange, markerColumn } from '../web/charts.js';

// Independent, straightforward reference implementation.
const referenceCount = deck => [...deck].filter((value, i) => value === i + 1).length;

function* permutations(values) {
  if (!values.length) { yield []; return; }
  for (let i = 0; i < values.length; i++) {
    for (const tail of permutations(values.filter((_, j) => j !== i))) {
      yield [values[i], ...tail];
    }
  }
}

test('fixed-point delta agrees with full recount for every prefix of permutations up to N=7', () => {
  for (let n = 1; n <= 7; n++) {
    for (const initial of permutations(Array.from({ length: n }, (_, i) => i + 1))) {
      assert.equal(countFixedPoints(initial), referenceCount(initial));
      for (let k = 1; k <= n; k++) {
        const deck = initial.slice();
        const delta = flip(deck, k);
        assert.deepEqual(deck, [...initial.slice(0, k).reverse(), ...initial.slice(k)]);
        assert.equal(referenceCount(initial) + delta, referenceCount(deck));
        assert.equal(flip(deck, k), -delta || 0);
      }
    }
  }
});

test('known seven-move example includes both endpoints and matches reference', async () => {
  const deck = [3, 1, 4, 5, 2];
  const history = await simulate(deck);
  const counts = [];
  while (true) {
    counts.push(referenceCount(deck));
    if (deck[0] === 1) break;
    deck.splice(0, deck[0], ...deck.slice(0, deck[0]).reverse());
  }
  assert.equal(counts.length, 8);
  assert.deepEqual(Array.from({length: 8}, (_, i) => history.fixedCountAt(i)), counts);
  const bars = buildChartBars(history, 8);
  assert.deepEqual([...bars.fixed], counts);
  assert.equal(bars.flips[7], 0);
});

test('fixed-point maxima agree with reference across checkpoint boundaries', async () => {
  // N=512 generated history ends before 16384; synthetic long-history coverage
  // is in simulation.test.js. This test verifies every real state independently.
  const history = await simulate(generateDeck(512));
  const deck = generateDeck(512);
  const counts = [referenceCount(deck)];
  for (let i = 0; i < history.length; i++) {
    flip(deck, history.moveAt(i));
    counts.push(referenceCount(deck));
    assert.equal(history.fixedCountAt(i + 1), counts[i + 1]);
  }
  for (let start = 0; start < counts.length; start += 131) {
    const end = Math.min(start + 799, counts.length);
    assert.equal(history.maxFixedCountInRange(start, end), Math.max(...counts.slice(start, end)));
  }
  for (const width of [1, 17, 257, 900]) {
    const bars = buildChartBars(history, width);
    for (let x = 0; x < width; x++) {
      const [start, end] = columnRange(x, history.length, width);
      assert.equal(bars.fixed[x], Math.max(...counts.slice(start, end)));
    }
  }
});

test('timeline bins cover every state and agree with the playback marker', () => {
  for (const total of [0, 1, 7, 10, 255, 256, 257, 15423]) {
    for (const width of [1, 2, 7, 8, 57, 900]) {
      for (let step = 0; step <= total; step++) {
        const [start, end] = columnRange(markerColumn(step, total, width), total, width);
        assert.ok(start <= step && step < end, `step=${step} total=${total} width=${width}`);
      }
    }
  }
});

test('zero-move decks show fixed points but no flips', async () => {
  for (const deck of [[1], [1, 3, 2], [1, 2, 3]]) {
    const history = await simulate(deck);
    const bars = buildChartBars(history, 30);
    assert.ok(bars.flips.every(k => k === 0));
    assert.ok(bars.fixed.every(k => k === referenceCount(deck)));
  }
});
