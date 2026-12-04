import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRecords, assessOptimality } from '../web/records.js';
import { simulate, flip, countFixedPoints, parsePermutation, SimulationHistory } from '../web/simulation.js';
import { buildBars } from '../web/charts.js';
const text = readFileSync(new URL('../records.tsv', import.meta.url), 'utf8');
const table = parseRecords(text);

test('all 512 entries parse; selected record scores agree with simulation', async () => {
  assert.equal(table.size, 512);
  for (const n of [...Array.from({length: 21}, (_, i) => i + 1), 22, 23, 50, 97, 512]) {
    const record = table.get(n);
    const history = await simulate(record.deck);
    assert.equal(history.length, record.score);
    const hasPredecessor = record.deck.some((v,i) => i > 0 && v === i + 1);
    assert.equal(assessOptimality(record.deck, history.length, record).state, n <= 21 ? 'optimal' : hasPredecessor ? 'nonoptimal' : 'unknown');
  }
});

test('reject malformed, duplicate, missing, contradictory and unsafe record data', () => {
  for (const bad of [text.replace('1\t0\t1\n', '1\t1\t1\n'), text + '1\t0\t1\n', text.replace(/^512\t.*$/m, ''), text.replace('1\t0\t1\n', '1\t0\t<script>\n'), text.replace(/^512\t\d+/m, '512\t9007199254740992')]) {
    assert.throws(() => parseRecords(bad));
  }
});

test('changing a registered reference changes classification without claiming proof', () => {
  const deck = table.get(50).deck;
  const score = table.get(50).score;
  assert.match(assessOptimality(deck, score, {score: score - 1}).reason, /更新する候補/);
  assert.equal(assessOptimality(deck, score, {score}).state, 'unknown');
  assert.equal(assessOptimality(deck, score, {score: score + 1}).state, 'nonoptimal');
  assert.equal(assessOptimality(deck, score, undefined).state, 'unknown');
});

test('fixed point certificate and exact contradictions', async () => {
  const deck = [...table.get(21).deck, 22];
  const original = (await simulate(deck)).length;
  const predecessor = deck.slice(); flip(predecessor, 22);
  assert.equal((await simulate(predecessor)).length, original + 1);
  assert.equal(assessOptimality(deck, original).state, 'nonoptimal');
  assert.equal(assessOptimality(table.get(5).deck, 8, table.get(5)).state, 'error');
});

test('fixed-point counts and checkpoint reconstruction match independent replay', async () => {
  const deck = [...table.get(97).deck];
  const history = await simulate(deck);
  const expected = d => d.filter((v,i) => v === i + 1).length;
  for (let i = 0; i <= history.length; i++) {
    assert.equal(history.fixedAt(i), expected(deck));
    if (i % 127 === 0 || i === history.length) assert.deepEqual([...history.deckAt(i)], deck);
    if (i < history.length) {
      assert.equal(history.moveAt(i), deck[0]);
      deck.splice(0, deck[0], ...deck.slice(0,deck[0]).reverse());
    }
  }
  const bars = buildBars(history, 512);
  assert.equal(bars.fixedScale, Math.max(...Array.from({length:history.length+1}, (_,i)=>history.fixedAt(i)),1));
  const zero = buildBars(await simulate([1,2,3]), 50);
  assert.ok(zero.fixed.every(v => v === 3));
  assert.ok(zero.flips.every(v => v === 0));
});

test('invalid input and abort are rejected', async () => {
  for (const bad of ['', '1 1', '0 1', '1e0', '<script>', '1'.padEnd(4097)]) assert.throws(() => parsePermutation(bad));
  assert.deepEqual(parsePermutation('1'.padEnd(4096)), [1]);
  const controller = new AbortController(); controller.abort();
  await assert.rejects(simulate([1], {signal:controller.signal}), {name:'AbortError'});
});

test('history has no one-million-entry cap', () => {
  const history = new SimulationHistory([2,1]);
  for(let i=0;i<1_000_001;i++) history.append(2,[1,2],2);
  assert.equal(history.length,1_000_001);
  assert.equal(history.fixedAt(1_000_001),2);
});
