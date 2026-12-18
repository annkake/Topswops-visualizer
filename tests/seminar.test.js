import test from 'node:test';
import assert from 'node:assert/strict';
import { baseline, seedScore, seminarTable } from '../web/seminar.js';
import { parsePermutation, simulate, bundledReferenceScore } from '../web/simulation.js';
import { parseRecords, buildRecordSeries } from '../web/records.js';
import { readFileSync } from 'node:fs';
import { canSend, fetchSeminar, sendCandidate, getReceipt } from '../web/shared.js';
import { SEMINAR_API } from '../web/shared-config.js';
const data={ok:true,min_n:513,max_n:1024,seed_score:seedScore,records:[]};

test('all seminar seeds and boundary replay',async()=>{
  const main=parseRecords(readFileSync(new URL('../records.tsv',import.meta.url),'utf8'));
  const series=buildRecordSeries(new Map([...main,...baseline]));
  assert.equal(series.length,1024);
  for(const [n,{deck,score}] of baseline){
    assert.deepEqual(deck,Array.from({length:n},(_,i)=>i+1));
    assert.equal(deck.length,n);
    assert.equal(score,0);
    assert.equal(bundledReferenceScore(n),0);
    assert.equal((await simulate(deck)).length,0);
  }
  for(const n of [513,1024]){
    const row=baseline.get(n);
    const deck=parsePermutation(row.deck.join(', '));
    assert.equal((await simulate(deck)).length,row.score);
    assert.equal(canSend(n,row.score+1,row.score),true);
  }
});

test('a seminar record affects only its N, cannot override main',()=>{
  const row={n:514,score:1,permutation:[2,1,...baseline.get(514).deck.slice(2)]};
  const table=seminarTable({...data,records:[row]});
  assert.equal(table.get(514).score,1);
  assert.equal(table.get(515).score,0);
  for(const records of [[row,row],[{...row,n:512}],[{...row,score:0}],[{...row,permutation:[1,1]}]])
    assert.throws(()=>seminarTable({...data,records}));
});

test('seminar posts and receipts stay on seminar server',async t=>{
  const old=globalThis.fetch;
  t.after(()=>{globalThis.fetch=old;delete globalThis.document;delete globalThis.turnstile;});
  const id='a'.repeat(64),p=baseline.get(1024).deck;
  globalThis.document={getElementById:()=>({})};
  globalThis.turnstile={render(_,o){assert.equal(o.action,'topswops_seminar');o.callback('ok');return 1;},execute(){},remove(){}};
  globalThis.fetch=async(url,opt)=>{
    assert.equal(new URL(url).origin,SEMINAR_API);
    if(url.endsWith('/records'))return Response.json(data);
    if(opt.method==='POST')assert.deepEqual(JSON.parse(opt.body),{permutation:p,turnstile_token:'ok'});
    return Response.json({n:1024,id,state:'pending'});
  };
  assert.equal(seminarTable(await fetchSeminar()).size,512);
  assert.equal((await sendCandidate(p)).id,id);
  assert.equal((await getReceipt(id,1024)).state,'pending');
});
