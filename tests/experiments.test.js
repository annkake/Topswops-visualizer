import test from 'node:test';
import assert from 'node:assert/strict';
test('two machines, independent sums, time and prime filters, paging',async t=>{
  class Elem {
    constructor(text='',value=''){this.value=value;this.textContent=text;this.children=[];this.attrs={};}
    setAttribute(k,v){this.attrs[k]=v;}
    append(...a){this.children.push(...a);}
    replaceChildren(...a){this.children=[...a];}
    querySelector(){return new Elem();}
    get parentElement(){return this;}
  }
  const elements={};
  const $=id=>elements[id]??=new Elem();
  const old=globalThis.setInterval;
  globalThis.document={hidden:false,getElementById:$,createElement:()=>new Elem(),createElementNS:()=>new Elem()};
  globalThis.Option=Elem;
  globalThis.setInterval=()=>0;
  const now=Math.floor(Date.now()/1000);
  const events=[{id:1,pc:'lab',n:23,ts:now-4000,before:100,score:108,method:'mutate-path',root:'mutate-path',depth:0},
    {id:2,pc:'home',n:513,ts:now-100,before:110,score:125,method:'project',root:'mutate-path',depth:1}];
  globalThis.fetch=async url=>Response.json(url.endsWith('sessions')?{runs:[{run:'test'}]}:
    {events:url.includes('since=2')?[]:events,beats:[]});
  const {experiments}=await import('../web/experiments.js');
  globalThis.setInterval=old;
  experiments(true);
  await new Promise(resolve=>setTimeout(resolve,30));
  await $('exNow').onclick();
  assert.equal($('exSummary').children[0].children[0].textContent,'+23 手');
  assert.equal($('exMethods').children[1].children[4].textContent,'15');
  $('exRange').value='prime';$('exRange').onchange();
  assert.equal($('exN').children[0].children.find(x=>x.attrs.points).attrs.points.split(' ').length,17);
  $('exFrom').value=new Date((now-300)*1000).toISOString();$('exFrom').onchange();
  assert.equal($('exSummary').children[0].children[0].textContent,'+15 手');
  experiments(false);
});
