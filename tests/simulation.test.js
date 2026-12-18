import test from 'node:test';
import assert from 'node:assert/strict';
import { flip, generateDeck, parsePermutation, simulate, SimulationHistory } from '../web/simulation.js';
import { SEEDS } from '../web/seeds.js';

test('permutation validation and input length boundary', () => {
  assert.deepEqual(parsePermutation('3, 1、2'), [3, 1, 2]);
  assert.deepEqual(parsePermutation('1'.padEnd(8192)), [1]);
  for (const bad of ['', '1 1', '0', '2', '1e0', '<script>', '1'.padEnd(8193)]) {
    assert.throws(() => parsePermutation(bad));
  }
  assert.throws(() => parsePermutation(Array.from({ length: 1025 }, (_, i) => i + 1).join(' ')));
  for (const n of [0, 1025, 1.5, NaN]) assert.throws(() => generateDeck(n));
});

test('all candidate scores and permutations match the rules', async () => {
  for (const seed of SEEDS) {
    assert.deepEqual(parsePermutation(seed.deck.join(' ')), seed.deck);
    assert.equal((await simulate(seed.deck)).length, seed.score);
  }
});

test('generation, playback, checkpoints, and chart ranges', async () => {
  for (const [n, score] of [[1, 0], [2, 1], [5, 7], [50, 2859], [512, 15423]]) {
    const initial = generateDeck(n);
    const history = await simulate(initial);
    assert.equal(history.length, score);
    const deck = initial.slice();
    const moves = [];
    for (let i = 0; i < score; i++) {
      if (i % 127 === 0) assert.deepEqual([...history.deckAt(i)], deck);
      const k = deck[0];
      moves.push(k);
      assert.equal(history.moveAt(i), k);
      assert.equal(history.fixedCountAt(i), deck.filter((value, index) => value === index + 1).length);
      flip(deck, k);
    }
    assert.equal(deck[0], 1);
    assert.deepEqual([...history.deckAt(score)], deck);
    assert.equal(history.fixedCountAt(score), deck.filter((value, index) => value === index + 1).length);
    for (let start = 0; start < score; start += 137) {
      const end = Math.min(start + 611, score);
      assert.equal(history.maxInRange(start, end), Math.max(...moves.slice(start, end)));
    }
  }
});

test('history supports more than one million entries', () => {
  // Synthetic move log tests the storage boundary, not a valid long Topswops run.
  const history = new SimulationHistory([2, 1]);
  const deck = [1, 2];
  for (let i = 0; i < 1_000_001; i++) history.append(2, deck);
  assert.equal(history.length, 1_000_001);
  assert.equal(history.moveAt(1_000_000), 2);
  assert.equal(history.maxInRange(999_999, 1_000_001), 2);
  assert.equal(history.fixedCountAt(0), 0);
  assert.equal(history.fixedCountAt(1_000_001), 2);
  assert.equal(history.maxFixedCountInRange(999_999, 1_000_002), 2);
});

test('an aborted simulation rejects', async () => {
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(simulate(generateDeck(512), { signal: controller.signal }), { name: 'AbortError' });
});
