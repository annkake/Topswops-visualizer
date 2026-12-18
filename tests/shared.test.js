import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRecords } from '../web/records.js';
import { fetchShared, mergeRecords, canSend, publicEnabled, sendCandidate, getReceipt } from '../web/shared.js';
import { API, TURNSTILE_SITE_KEY } from '../web/shared-config.js';
const base = parseRecords(readFileSync(new URL('../records.tsv', import.meta.url), 'utf8'));
const records = Array.from(base, ([n, r]) => ({ n, score: r.score, permutation: r.deck }));

test('submit only improvements within the supported range', () => {
  for (const args of [[21, 300, 282], [1025, 41, 40], [22, 1, 1], [22, 0, 1], [22, 5, undefined]])
    assert.equal(canSend(...args), false);
  assert.ok(canSend(22, 300, 299));
  assert.ok(canSend(512, 41, 40));
});

test('snapshot, deltas, invalid data, reset, challenge, receipt and rate limit', async t => {
  const old = globalThis.fetch;
  t.after(() => { globalThis.fetch = old; delete globalThis.document; delete globalThis.turnstile; });
  const id = 'f'.repeat(64);
  const p = records.at(-1);
  let mode = 'delta', dataset = 'v1', calls = 0, removed = 0, callback;
  globalThis.document = { getElementById: () => ({}) };
  globalThis.turnstile = {
    render(el, opts) {
      assert.equal(opts.sitekey, TURNSTILE_SITE_KEY);
      assert.equal(opts.action, 'topswops_submit');
      callback = opts.callback;
      return 'w';
    },
    execute() { callback('test'); },
    remove() { removed++; },
  };
  globalThis.fetch = async (url, options) => {
    const u = new URL(url);
    assert.equal(u.origin, API);
    assert.equal(options.credentials, 'omit');
    if (u.pathname === '/health') return Response.json({ ok: true, public_submissions: true, dataset });
    if (u.pathname === '/records') return Response.json({ records, cursor: 512, dataset });
    if (u.pathname === '/updates') {
      if (mode === 'reset') return Response.json({ reset: true });
      if (mode === 'bad') return Response.json({ cursor: 514, updates: [{ ...p, permutation: [2, 2], score: p.score + 3 }] });
      return Response.json({ cursor: 513, updates: [{ ...p, score: p.score + 1 }] });
    }
    if (u.pathname === '/submit') {
      calls++;
      assert.equal(options.method, 'POST');
      assert.deepEqual(JSON.parse(options.body), { permutation: p.permutation, turnstile_token: 'test' });
      if (mode === 'limited') return new Response('', { status: 429 });
      return Response.json({ id, state: 'pending', n: 512 });
    }
    assert.equal(u.pathname, '/submission');
    assert.equal(u.searchParams.get('id'), id);
    return Response.json({ id, n: 512, state: 'done', score: p.score });
  };
  assert.equal((await fetchShared()).records.size, 512);
  assert.equal(await publicEnabled('v1'), true);
  assert.equal(await publicEnabled('other'), false);
  const delta = await fetchShared();
  assert.equal(mergeRecords(base, delta.records).get(512).score, p.score + 1);
  mode = 'bad';
  await assert.rejects(fetchShared);
  mode = 'reset'; dataset = 'v2';
  const fresh = await fetchShared();
  assert.equal(fresh.reset, true);
  assert.equal(fresh.records.get(512).score, p.score);
  assert.equal(calls, 0);
  await assert.rejects(() => sendCandidate([1, 1]));
  assert.equal((await sendCandidate(p.permutation)).state, 'pending');
  assert.equal((await getReceipt(id)).score, p.score);
  mode = 'limited';
  await assert.rejects(() => sendCandidate(p.permutation), /上限/);
  assert.equal(removed, 2);
  assert.equal(calls, 2);
});
