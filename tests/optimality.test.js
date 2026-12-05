import test from 'node:test';
import assert from 'node:assert/strict';
import { assessOptimality } from '../web/optimality.js';
import { bundledReferenceScore, generateDeck, simulate, flip } from '../web/simulation.js';

test('generated decks match all exact maxima from 1 to 21', async () => {
  for (let n = 1; n <= 21; n++) {
    const deck = generateDeck(n);
    const score = (await simulate(deck)).length;
    assert.equal(assessOptimality(deck, score).status, 'optimal');
    assert.equal(assessOptimality(deck, score).exact, true);
  }
});

test('exact maxima and contradictions', () => {
  const deck = generateDeck(5);
  assert.equal(assessOptimality(deck, 6).status, 'nonoptimal');
  assert.equal(assessOptimality(deck, 7).status, 'optimal');
  assert.equal(assessOptimality(deck, 8).status, 'inconsistent');
  assert.equal(assessOptimality(generateDeck(20), 249).status, 'optimal');
  assert.equal(assessOptimality(generateDeck(21), 282).status, 'optimal');
});

test('reference is an achievable score, not an exact maximum', async () => {
  for (const n of [22, 23, 50, 97, 512]) {
    const deck = generateDeck(n);
    const score = (await simulate(deck)).length;
    assert.equal(bundledReferenceScore(n), score);
    const result = assessOptimality(deck, score);
    assert.equal(result.exact, false);
    assert.equal(result.reference, score);
    assert.notEqual(result.status, 'optimal');
    assert.equal(assessOptimality(deck, score - 1).status, 'nonoptimal');
  }
});

test('unknown maximum and a fixed-point certificate', async () => {
  const n = 22;
  const score = bundledReferenceScore(n);
  const derangement = Array.from({ length: n }, (_, i) => (i + 1) % n + 1);
  // Synthetic scores exercise the comparison branches without asserting records.
  assert.equal(assessOptimality(derangement, score).status, 'unknown');
  assert.equal(assessOptimality(derangement, score + 1).reason, 'above-reference');
  const deck = [...generateDeck(n - 1), n];
  const actual = (await simulate(deck)).length;
  const predecessor = deck.slice();
  flip(predecessor, n);
  assert.equal((await simulate(predecessor)).length, actual + 1);
  assert.equal(assessOptimality(deck, score).reason, 'fixed-point');
  assert.equal(assessOptimality(deck, score + 1).status, 'nonoptimal');
});
