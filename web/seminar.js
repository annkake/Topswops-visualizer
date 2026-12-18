import { generateDeck, validateDeck, MAX_CARDS } from './simulation.js?v=seminar2';
import { MAIN_MAX } from './records.js?v=seminar2';

// Every seminar size starts independently at the identity permutation.
export const seedScore = 0;
export const baseline = new Map();
for (let n = MAIN_MAX + 1; n <= MAX_CARDS; n++) {
  baseline.set(n, Object.freeze({ deck: Object.freeze(generateDeck(n)), score: seedScore }));
}

export function seminarTable(data) {
  if (data.ok !== true || data.seed_score !== seedScore || data.min_n !== MAIN_MAX + 1 ||
      data.max_n !== MAX_CARDS || !Array.isArray(data.records) || data.records.length > baseline.size)
    throw new Error('ゼミ用記録の取得に失敗しました。');
  const table = new Map(baseline);
  for (const { n, score, permutation } of data.records) {
    if (!baseline.has(n) || table.get(n) !== baseline.get(n) || !Number.isSafeInteger(score) ||
        score <= baseline.get(n).score || score > 20000000 ||
        !Array.isArray(permutation) || permutation.length !== n) throw new Error('ゼミ用記録が不正です。');
    table.set(n, Object.freeze({ score, deck: Object.freeze(validateDeck(permutation)) }));
  }
  return table;
}
