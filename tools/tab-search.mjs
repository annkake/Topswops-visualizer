import { readFileSync } from 'node:fs';
import { Optimizer } from '../web/optimizer.mjs';
import { parsePermutation } from '../web/simulation.js?v=20261205-search1';
import { EXACT_MAXIMA } from '../web/records.js?v=20261205-search1';

// node tools/tab-search.mjs initial.txt [rounds] [seed]
const [file, rounds = '100', seed = '1'] = process.argv.slice(2);
if (!file || ![rounds, seed].every(x => /^\d+$/.test(x) && Number.isSafeInteger(Number(x)))) {
  throw new Error('usage: node tools/tab-search.mjs initial.txt [rounds] [seed]');
}
const search = new Optimizer(parsePermutation(readFileSync(file, 'utf8')), Number(seed));
for (let i = 0; i < Number(rounds) && search.best.score !== EXACT_MAXIMA[search.best.deck.length - 1]; ++i) search.advance();
console.error('score =', search.best.score, 'rounds =', search.rounds);
console.log(search.best.deck.join(' '));
