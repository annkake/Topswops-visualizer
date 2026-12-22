import { parseRecords, EXACT_MAXIMA, MAIN_MAX } from './records.js?v=ts1024';
import { MAX_CARDS, validateDeck } from './simulation.js?v=ts1024';
import { API, SEMINAR_API, TURNSTILE_SITE_KEY } from './shared-config.js?v=ts1024';
import { challengeToken } from './challenge.js?v=ts1024';

async function call(path, data, api = API) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const options = { signal: controller.signal, cache: 'no-store', redirect: 'error', credentials: 'omit' };
    if (data !== undefined) Object.assign(options, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    });
    const response = await fetch(api + path, options);
    if (response.status === 429) throw new Error('利用上限に達しました。時間をおいて再試行してください。');
    if (response.status === 403) throw new Error('投稿が許可されませんでした。公開ページで再認証してください。');
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const code = /^[A-Z_]{2,32}$/.test(body.error) ? body.error : 'UNKNOWN';
      throw new Error('共有APIの応答エラー（HTTP ' + response.status + ' / ' + code + '）');
    }
    return await response.json();
  } catch (error) {
    if (controller.signal.aborted || error instanceof TypeError)
      throw new Error('通信を確認できませんでした。再取得してからお試しください。');
    throw error;
  } finally { clearTimeout(timer); }
}

let snapshot;
function validateRows(rows) {
  const lines = rows.map(({ n, score, permutation }) => {
    if (!Number.isSafeInteger(n) || !Number.isSafeInteger(score) || !Array.isArray(permutation))
      throw new Error('共有記録の形式が不正です。');
    validateDeck(permutation);
    return [n, score, permutation.join(' ')].join('\t');
  });
  return parseRecords(lines.join('\n'), false);
}

function checkCursor(cursor) {
  if (!Number.isSafeInteger(cursor) || cursor < 0) throw new Error('更新位置が不正です。');
}

async function fullSnapshot() {
  const { records, cursor, dataset } = await call('/records');
  checkCursor(cursor);
  if (typeof dataset !== 'string' || !dataset || records.length !== MAIN_MAX)
    throw new Error('共有記録が不完全です。');
  const reset = !!snapshot && snapshot.dataset !== dataset;
  snapshot = { records: validateRows(records), cursor, dataset };
  return { ...snapshot, reset };
}

export async function fetchShared() {
  if (!snapshot) return fullSnapshot();
  let { cursor, dataset, records } = snapshot;
  const changes = new Map();
  for (let batch = 0; batch < 4; batch++) {
    const page = await call('/updates?since=' + cursor + '&dataset=' + encodeURIComponent(dataset));
    if (page.reset || (batch === 3 && page.more)) return fullSnapshot();
    checkCursor(page.cursor);
    if (page.cursor < cursor || !Array.isArray(page.updates)) throw new Error('差分が不正です。');
    for (const row of page.updates) {
      if (!records.has(row.n) || !Number.isSafeInteger(row.score)) throw new Error('差分の値が不正です。');
      if (row.score > (changes.get(row.n) ?? records.get(row.n)).score) changes.set(row.n, row);
    }
    cursor = page.cursor;
    if (!page.more) break;
  }
  // Validate the whole table after all pages, including lifts spanning page boundaries.
  if (changes.size) records = validateRows(Array.from(records, ([n, row]) =>
    changes.get(n) ?? { n, score: row.score, permutation: row.deck }));
  snapshot = { records, cursor, dataset };
  return { ...snapshot, reset: false };
}

export function mergeRecords(previous, fresh) {
  const result = new Map(previous);
  for (const [n, row] of fresh) {
    if (!result.has(n) || result.get(n).score < row.score) result.set(n, row);
  }
  return result;
}

export async function publicEnabled(dataset) {
  const h = await call('/health');
  return Boolean(TURNSTILE_SITE_KEY) && h.ok === true && h.public_submissions === true && h.dataset === dataset;
}

export function canSend(n, score, reference) {
  return n > EXACT_MAXIMA.length && n <= MAX_CARDS && Number.isSafeInteger(score) &&
    Number.isSafeInteger(reference) && score > reference;
}

function receipt(value) {
  if (!/^[a-f0-9]{64}$/.test(value.id) || !Number.isSafeInteger(value.n) ||
      !['pending', 'running', 'review', 'done', 'rejected', 'deferred'].includes(value.state) ||
      (value.state === 'done' && !Number.isSafeInteger(value.score)))
    throw new Error('受付結果を確認できませんでした。');
  return value;
}

export async function sendCandidate(deck) {
  const permutation = validateDeck(deck.slice());
  if (permutation.length <= EXACT_MAXIMA.length) throw new Error('対象は22枚以上の順列です。');
  const seminar = permutation.length > MAIN_MAX;
  const token = await challengeToken(seminar);
  return receipt(await call('/submit', { permutation, turnstile_token: token }, seminar ? SEMINAR_API : API));
}

export async function getReceipt(id, n = 0) {
  const result = receipt(await call('/submission?id=' + encodeURIComponent(id), undefined, n > MAIN_MAX ? SEMINAR_API : API));
  if (id !== result.id || (n && n !== result.n)) throw new Error('受付番号が一致しません。');
  return result;
}

let high;
export async function fetchSeminar() {
  if (high?.dataset) {
    const p = await call('/updates?since=' + high.cursor + '&dataset=' + encodeURIComponent(high.dataset), undefined, SEMINAR_API);
    if (!p.reset && p.cursor >= high.cursor && Array.isArray(p.updates)) {
      const rows = new Map(high.records.map(x => [x.n, x]));
      for (const x of p.updates) rows.set(x.n, x);
      high = { ...high, ...p, records: [...rows.values()] };
      return high;
    }
  }
  high = await call('/records', undefined, SEMINAR_API);
  return high;
}
