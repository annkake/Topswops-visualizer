import test from 'node:test';
import assert from 'node:assert/strict';
import { Optimizer, score } from '../web/optimizer.mjs';
import { simulate } from '../web/simulation.js';

test('branching from a zero-move deck reaches the known 6-card maximum', async () => {
  const initial = [1, 2, 3, 4, 5, 6];
  const search = new Optimizer(initial, 37);
  let last = 0;
  for (let i = 0; i < 20 && last < 10; ++i) {
    search.advance();
    assert.ok(search.best.score >= last);
    last = search.best.score;
    assert.equal((await simulate(search.best.deck)).length, last);
  }
  assert.equal(last, 10);
  assert.deepEqual(initial, [1, 2, 3, 4, 5, 6]);
});

test('chaining returns the same best score as replaying every assignment', async () => {
  const base = [3, 1, 4, 5, 2];
  const search = new Optimizer([1, 2, 3, 4, 5, 6, 7, 8], 1, [base]);
  let highest = 0;
  function permute(fixed, free) {
    if (!free.length) {
      const deck = base.map(k => k === 1 ? fixed[0] : k).concat(fixed.slice(1));
      highest = Math.max(highest, score(deck));
    }
    for (const x of free) permute([...fixed, x], free.filter(k => k !== x));
  }
  permute([], [1, 6, 7, 8]);
  search.advance();
  assert.equal(search.best.score, highest);
  assert.equal((await simulate(search.best.deck)).length, highest);
});

test('one-card and maximum-size input remain valid', () => {
  const tiny = new Optimizer([1]);
  tiny.advance();
  assert.equal(tiny.best.score, 0);
  const deck = Array.from({ length: 512 }, (_, i) => i + 1);
  const large = new Optimizer(deck, 0, [deck.slice(0, -1)]);
  large.advance();
  assert.equal(score(large.best.deck), large.best.score);
  assert.ok(large.best.score > 0);
});
