import { MAIN_MAX, validateDeck, isFixedPoint } from './simulation.js?v=ts1024';

export { MAIN_MAX };

// Verified exact values through N=21, as reported in the previous release.
// Sources: https://oeis.org/A000375 and https://benchaffin.com/topswops/topswops.html
export const EXACT_MAXIMA = Object.freeze([0, 1, 2, 4, 7, 10, 16, 22, 30, 38, 51, 65, 80, 101, 113, 139, 159, 191, 221, 249, 282]);

export function parseRecords(text, checkLift = true) {
  const table = new Map();
  for (const line of text.split(/\r?\n/u)) {
    if (!line.trim() || line.startsWith('#')) continue;
    const fields = line.split('\t');
    if (fields.length !== 3 || !/^\d+$/u.test(fields[0]) || !/^\d+$/u.test(fields[1])) throw new Error('記録ファイルの形式が不正です。');
    const [n, score] = fields.slice(0, 2).map(Number);
    if (!Number.isSafeInteger(n) || n < 1 || n > MAIN_MAX || !Number.isSafeInteger(score) || score < 0 || table.has(n)) throw new Error('記録のNまたはスコアが不正です。');
    const tokens = fields[2].trim().split(/ +/u);
    if (tokens.some(token => !/^\d+$/u.test(token))) throw new Error('記録の順列が不正です。');
    const deck = validateDeck(tokens.map(Number));
    if (deck.length !== n || (n <= EXACT_MAXIMA.length && score !== EXACT_MAXIMA[n - 1])) throw new Error('記録が確定値またはNと矛盾しています。');
    table.set(n, Object.freeze({ score, deck: Object.freeze(deck) }));
  }
  if (table.size !== MAIN_MAX) throw new Error('記録ファイルに欠落があります。');
  if (checkLift) for (let n = 2; n <= MAIN_MAX; n++) {
    if (table.get(n).score < table.get(n - 1).score + 1) throw new Error('記録が持ち上げ下界と矛盾しています。');
  }
  return table;
}

export async function loadRecords() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(new URL('../records.tsv', import.meta.url), {
      cache: 'no-store', redirect: 'error', signal: controller.signal,
    });
    if (!response.ok) throw new Error(`records.tsv の取得に失敗しました（HTTP ${response.status}）。`);
    const text = await response.text();
    if (/^\s*<(?:!doctype|html)/iu.test(text)) throw new Error('records.tsv の代わりに HTML が返されました。公開先のファイル配置を確認してください。');
    return parseRecords(text.replace(/^\uFEFF/u, ''));
  } catch (error) {
    if (controller.signal.aborted) throw new Error('records.tsv の取得がタイムアウトしました。');
    if (error instanceof TypeError) throw new Error('records.tsv を取得できません。通信・公開先・リダイレクト設定を確認してください。', { cause: error });
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

export function assessOptimality(deck, score, record) {
  const exact = EXACT_MAXIMA[deck.length - 1];
  const reference = exact ?? record?.score;
  if (exact !== undefined) {
    if (score > exact) return { label: '判定エラー', state: 'error', reference, exact: true, reason: '確定最大値と矛盾しています。' };
    return { label: score === exact ? '最適解' : '最適解ではない', state: score === exact ? 'optimal' : 'nonoptimal', reference, exact: true, reason: '' };
  }
  if (deck.some((v, i) => i > 0 && isFixedPoint(v, i))) return { label: '最適解ではない', state: 'nonoptimal', reference, reason: '初期順列に2番目以降の固定点があり、1手長い順列を構成できます。' };
  if (reference !== undefined && score < reference) return { label: '最適解ではない', state: 'nonoptimal', reference, reason: '登録記録を下回っています。' };
  return { label: '最適性未確定', state: 'unknown', reference, reason: reference === undefined ? '記録を取得できませんでした。' : score > reference ? '登録記録を更新する候補です。数学的な最適性は未確定です。' : '登録記録と同点ですが、数学的な最適性は未確定です。' };
}

export function buildRecordSeries(table) {
  return Object.freeze(Array.from({ length: table.size }, (_, index) => {
    const n = index + 1;
    const record = table.get(n);
    return Object.freeze({ n, score: record.score, exact: n <= EXACT_MAXIMA.length });
  }));
}
