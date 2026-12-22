import { experiments } from './experiments.js?v=ts1024';
import { baseline, seminarTable } from './seminar.js?v=ts1024';
import { fetchSeminar, fetchShared, mergeRecords, publicEnabled, canSend, sendCandidate, getReceipt } from './shared.js?v=ts1024';
import { MAX_CARDS, MAIN_MAX, countFixedPoints, flip, parsePermutation, simulate, isFixedPoint } from './simulation.js?v=ts1024';
import { loadRecords, assessOptimality, buildRecordSeries, EXACT_MAXIMA } from './records.js?v=ts1024';
import { buildBars, drawChart, drawRecordsChart, nearestRecordN, validRange, ratioLabel } from './charts.js?v=ts1024';

const $ = id => document.getElementById(id);
const format = n => n.toLocaleString('ja-JP');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const COMPACT_DECK_THRESHOLD = 50;
let records = null;
let recordSeries = null;
let initial = [], deck = [], history = null, step = 0;
let task = null, playing = false, frame = 0, nodes = new Map(), chartCache = null, recordsHoverN = null;

let searchWorker = null, searchBest = null;

function stopSearch() {
  searchWorker?.terminate();
  searchWorker = null;
  $('searchStart').textContent = '探索開始';
}

function startSearch() {
  if (searchWorker) {
    stopSearch();
    $('searchInfo').textContent = '探索を停止しました。' + (searchBest ? '改善候補を適用できます。' : '');
    return;
  }
  if (!history) return;
  try {
    const worker = new Worker(new URL('./search-worker.mjs?v=ts1024', import.meta.url), { type: 'module' });
    searchWorker = worker;
    $('searchStart').textContent = '停止';
    $('searchInfo').textContent = '探索中…';
    worker.onmessage = ({ data }) => {
      if (searchWorker !== worker) return;
      if (data.deck) searchBest = data.deck;
      $('searchApply').disabled = !searchBest;
      $('searchInfo').textContent = `${format(data.rounds)} ラウンド・探索最高 ${format(data.score)} 手` +
        (data.done ? '（確定最大値）' : '');
      if (data.done) stopSearch();
    };
    worker.onerror = () => {
      if (searchWorker !== worker) return;
      stopSearch();
      $('searchInfo').textContent = '探索を実行できませんでした。ワーカーの配置を確認してください。';
    };
    const deck = searchBest ?? initial;
    const smaller = [];
    for (let d = 1; d <= (deck.length <= 72 ? 5 : 3); ++d) {
      if (deck.length > MAIN_MAX && deck.length - d <= MAIN_MAX) break;
      const row = records?.get(deck.length - d);
      if (row) smaller.push(row.deck);
    }
    worker.postMessage({ deck, smaller, seed: crypto.getRandomValues(new Uint32Array(1))[0] });
  } catch (error) {
    stopSearch();
    $('searchInfo').textContent = '探索を開始できませんでした。';
    console.error(error);
  }
}
$('searchStart').addEventListener('click', startSearch);
$('searchApply').addEventListener('click', () => { if (searchBest) void loadDeck(searchBest); });

function status(state, label, detail) {
  $('optimalityStatus').dataset.state = state;
  $('optimalityStatus').textContent = label;
  // Routine explanations are not displayed; real errors stay visible.
  $('optimalityStatus').title = detail;
  $('optimalityDetail').textContent = state === 'error' ? detail : '';
  $('optimalityDetail').hidden = state !== 'error';
}

function recordsScaleMode() {
  return $('recordsScale').value === 'linear' ? 'linear' : 'log';
}

let rangeStart = 1, rangeEnd = MAX_CARDS;
const visibleRecords = () => recordSeries?.slice(rangeStart - 1, rangeEnd);
const normalized = () => $('recordsMetric').value === 'ratio';

function setRange(left, right) {
  const error = $('rangeError');
  error.hidden = validRange(left, right, MAX_CARDS);
  if (!error.hidden) {
    error.textContent = left > right
      ? '開始Nは終了N以下にしてください。'
      : `1〜${MAX_CARDS}の整数を入力してください。`;
    return;
  }
  rangeStart = left;
  rangeEnd = right;
  $('recordsFrom').value = left;
  $('recordsTo').value = right;
  recordsHoverN = null;
  renderRecordsOverview();
}

function recordFocusN() {
  const n = recordsHoverN ?? (initial.length || Number($('nInput').value));
  return Number.isInteger(n) && n >= rangeStart && n <= rangeEnd ? n : rangeStart;
}

function renderRecordSummary() {
  const n = recordFocusN();
  const record = records?.get(n);
  $('recordsFocusN').textContent = record ? `N = ${n}` : 'N = —';
  $('recordsFocusScore').textContent = record ? `${format(record.score)} 手` : '—';
  $('recordsRatio').hidden = !record || !normalized();
  if (record && normalized()) $('recordsRatio').textContent = `スコア ÷ N² = ${ratioLabel(record.score / (n * n))}`;
}

function updateChartLabels() {
  const ratio = normalized();
  const range = rangeStart === rangeEnd ? String(rangeStart) : `${rangeStart}〜${rangeEnd}`;
  const score = ratio ? '登録最高スコア ÷ N²' : '登録最高スコア';
  $('scoreLegend').textContent = score;
  $('squareLegend').textContent = ratio ? '1（N² ÷ N²）' : 'N²（下界オーダー）';
  $('phiLegend').textContent = ratio ? 'φᴺ ÷ N²' : 'φᴺ（上界オーダー）';
  $('recordsChart').setAttribute('aria-label', `横軸はN = ${range}、縦軸は${score}（${recordsScaleMode() === 'log' ? '対数' : '線形'}）。オレンジは表示中のN、黒は選択位置。`);
  const note = `表示中　N = ${range}　｜　グラフをクリックすると、そのNの順列を開きます。`;
  if ($('rangeReadout').textContent !== note) $('rangeReadout').textContent = note;
  for (const [id, a, b] of [['rangeAll', 1, MAX_CARDS], ['rangeMain', 1, MAIN_MAX], ['rangeSeminar', MAIN_MAX + 1, MAX_CARDS]]) {
    $(id).setAttribute('aria-pressed', String(rangeStart === a && rangeEnd === b));
  }
}

function renderRecordsOverview() {
  if ($('recordsPanel').hidden) return;
  const errorArea = $('recordsChartError');
  try {
    updateChartLabels();
    renderRecordSummary();
    if (!recordSeries) return;
    const result = drawRecordsChart($('recordsChart'), visibleRecords(), {
      normalized: normalized(),
      zoom: rangeStart !== 1 || rangeEnd !== MAX_CARDS,
      selectedN: initial.length || null,
      focusN: recordFocusN(),
      scaleMode: recordsScaleMode(),
      full: $('recordsExtent').value === 'full',
    });
    if (!result) {
      errorArea.textContent = 'グラフを描画できませんでした。順列の生成・再生は利用できます。';
      errorArea.hidden = false;
      return;
    }
    errorArea.hidden = true;
  } catch (error) {
    errorArea.textContent = 'グラフを描画できませんでした。順列の生成・再生は利用できます。';
    errorArea.hidden = false;
    console.error('Records chart failed:', error);
  }
}

function showOptimality() {
  const record = records?.get(initial.length);
  // A registered witness that was just replayed must match its advertised score.
  if (record && initial.every((v, i) => v === record.deck[i]) && history.length !== record.score) {
    status('error', '記録データのエラー', '登録順列の実測スコアと登録スコアが一致しません。');
    return;
  }
  const result = assessOptimality(initial, history.length, record);
  status(result.state, result.label, result.reason);
}

function stop() {
  playing = false;
  cancelAnimationFrame(frame);
  $('play').textContent = history?.length && step === history.length ? '↻ 再生' : '▶ 再生';
}

function renderDeck(animate) {
  const area = $('deck'), positions = new Map();
  // Avoid hundreds of per-card layout reads and animations in dense mode.
  if (animate && deck.length <= COMPACT_DECK_THRESHOLD && !reducedMotion.matches) {
    for (const node of area.children) {
      for (const animation of node.getAnimations()) animation.cancel();
      positions.set(node, node.getBoundingClientRect());
    }
  }
  const k = deck[0], finished = k === 1, fragment = document.createDocumentFragment();
  deck.forEach((value, i) => {
    let node = nodes.get(value);
    if (!node) {
      node = document.createElement('div');
      node.setAttribute('role', 'listitem');
      node.textContent = String(value);
      nodes.set(value, node);
    }
    const prefix = !finished && i < k, fixed = isFixedPoint(value, i);
    node.className = 'card';
    node.classList.toggle('lead', i === 0);
    node.classList.toggle('done', finished && i === 0);
    node.classList.toggle('prefix', prefix);
    node.classList.toggle('fixed', fixed);
    node.setAttribute('aria-label', `${i + 1}枚目、${value}${prefix ? '、反転範囲' : ''}${fixed ? '、固定点' : ''}`);
    fragment.append(node);
  });
  area.replaceChildren(fragment);
  for (const node of area.children) {
    const before = positions.get(node);
    if (!before) continue;
    const now = node.getBoundingClientRect(), dx = before.left - now.left, dy = before.top - now.top;
    if (dx || dy) node.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }], { duration: 175, easing: 'ease-out' });
  }
  area.closest('.board').classList.toggle('finished', finished);
  if (k === undefined) { $('next').textContent = '準備中'; return; }
  const number = document.createElement('b');
  number.textContent = String(k);
  $('next').replaceChildren(finished ? '先頭が ' : '次は先頭 ', number, finished ? ' ・終了' : ' 枚を反転');
}

function renderCharts() {
  const width = Math.round($('chart').getBoundingClientRect().width);
  if (!width) return;
  if (history && (chartCache?.history !== history || chartCache.width !== width)) {
    chartCache = { history, width, ...buildBars(history, width) };
  }
  const total = history?.length ?? 0;
  const bars = history ? chartCache : null;
  $('fixedScale').textContent = bars ? `（0〜${format(bars.fixedScale)}枚）` : '';
  drawChart($('chart'), bars?.flips, step, total, initial.length, ['#789c84', '#b3c5ae']);
  drawChart($('fixedChart'), bars?.fixed, step, total, bars?.fixedScale, ['#3973a6', '#91b8da']);
}

function render(animate = false) {
  renderDeck(animate);
  $('stepRead').textContent = format(step);
  $('fixedRead').textContent = deck.length ? format(history ? history.fixedAt(step) : countFixedPoints(deck)) : '—';
  $('seek').value = String(step);
  $('seek').setAttribute('aria-valuetext', history ? `${step}手目、全${history.length}手` : '再生不可');
  $('first').disabled = $('prev').disabled = !history || step === 0;
  $('last').disabled = $('nextStep').disabled = !history || step === history.length;
  $('play').disabled = $('seek').disabled = !history?.length;
  if (!playing) stop();
  renderCharts();
}

function seek(target, animate = false) {
  if (!history) return;
  target = Math.max(0, Math.min(history.length, target));
  if (target === step) return;
  if (target === step - 1) flip(deck, history.moveAt(target));
  else if (target === step + 1) flip(deck, history.moveAt(step));
  else deck = history.deckAt(target);
  step = target;
  if (step === history.length) stop();
  render(animate);
}

function jump(target, animate = false) { stop(); seek(target, animate); }
function togglePlayback() {
  if (!history?.length) return;
  if (playing) { stop(); return; }
  if (step === history.length) seek(0);
  playing = true;
  $('play').textContent = 'Ⅱ 停止';
  let previous = performance.now(), fractional = 0;
  function tick(now) {
    if (!playing) return;
    const speed = Number($('speed').value);
    fractional += Math.min(250, now - previous) * speed / 1000;
    previous = now;
    const count = Math.floor(fractional);
    if (count) { fractional -= count; seek(step + count, count === 1 && speed <= 4); }
    if (playing) frame = requestAnimationFrame(tick);
  }
  frame = requestAnimationFrame(tick);
}

function calculationControls(active) { $('cancelCalc').hidden = $('progress').hidden = !active; }
function cancel() {
  if (!task) return;
  task.abort(); task = null;
  calculationControls(false);
  $('total').textContent = $('endTick').textContent = '—';
  $('error').textContent = '計算をキャンセルしました。';
  status('pending', '未判定', '計算がキャンセルされました。');
  render();
}

async function loadDeck(values) {
  stopSearch(); searchBest = null;
  $('searchStart').disabled = $('searchApply').disabled = true;
  $('searchInfo').textContent = '表示中の初期順列から長い手順を探します。';
  task?.abort();
  const controller = new AbortController();
  task = controller;
  stop();
  initial = values.slice(); deck = values.slice(); step = 0;
  const compact = initial.length > COMPACT_DECK_THRESHOLD;
  $('deckViewport').classList.toggle('compact', compact);
  history = null; chartCache = null; nodes = new Map();
  $('perm').value = initial.join(' ');
  updateSharedButton();
  $('nInput').value = String(initial.length);
  $('nStat').textContent = format(initial.length);
  $('total').textContent = $('endTick').textContent = '…';
  $('seek').max = '0'; $('error').textContent = '';
  $('copy').textContent = '初期列をコピー';
  $('progress').textContent = '反転履歴を計算中…';
  status('pending', '計算中', '計算終了後に判定します。');
  calculationControls(true); render();
  // A new sequence always starts with the first card visible.
  $('deckViewport').scrollTop = 0;
  renderRecordsOverview();
  try {
    const result = await simulate(initial, {
      signal: controller.signal,
      onProgress: count => { if (task === controller) $('progress').textContent = `計算中：${format(count)}手`; },
    });
    if (task !== controller) return;
    history = result;
    const solved = history.length === EXACT_MAXIMA[initial.length - 1];
    $('searchStart').disabled = solved;
    if (solved) $('searchInfo').textContent = '確定最大値に達しています。';
    $('total').textContent = $('endTick').textContent = format(history.length);
    $('seek').max = String(history.length);
    showOptimality();
    $('status').textContent = `${initial.length}枚、全${history.length}手`;
  } catch (error) {
    if (task !== controller) return;
    history = null;
    $('total').textContent = $('endTick').textContent = '—';
    $('error').textContent = '計算を完了できませんでした。';
    status('error', '未判定', '計算を完了できませんでした。');
    console.error(error);
  } finally {
    if (task === controller) { task = null; calculationControls(false); render(); updateSharedButton(); }
  }
}

function submit(event, getDeck) {
  event.preventDefault();
  try { void loadDeck(getDeck()); }
  catch (error) { $('error').textContent = error.message; }
}
$('genForm').addEventListener('submit', event => submit(event, () => {
  const record = records?.get(Number($('nInput').value));
  if (!record) throw new Error('指定されたNの記録を読み込めませんでした。');
  return record.deck;
}));
$('manualForm').addEventListener('submit', event => submit(event, () => parsePermutation($('perm').value)));
$('demo').addEventListener('click', () => void loadDeck([3, 1, 4, 5, 2]));
$('cancelCalc').addEventListener('click', cancel);
$('first').addEventListener('click', () => jump(0));
$('prev').addEventListener('click', () => jump(step - 1, true));
$('nextStep').addEventListener('click', () => jump(step + 1, true));
$('last').addEventListener('click', () => { if (history) jump(history.length); });
$('play').addEventListener('click', togglePlayback);
$('seek').addEventListener('input', () => jump(Number($('seek').value)));
$('copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(initial.join(' ')); $('copy').textContent = 'コピーしました'; }
  catch { $('copy').textContent = 'コピーできませんでした'; }
});
window.addEventListener('resize', () => { renderCharts(); renderRecordsOverview(); });
$('recordsRange').addEventListener('submit', event => {
  event.preventDefault();
  setRange($('recordsFrom').valueAsNumber, $('recordsTo').valueAsNumber);
});
$('recordsRange').addEventListener('input', () => { $('rangeError').hidden = true; });
$('rangeAll').addEventListener('click', () => setRange(1, MAX_CARDS));
$('rangeMain').addEventListener('click', () => setRange(1, MAIN_MAX));
$('rangeSeminar').addEventListener('click', () => setRange(MAIN_MAX + 1, MAX_CARDS));
$('recordsMetric').addEventListener('change', renderRecordsOverview);
$('recordsExtent').addEventListener('change', () => {
  if ($('recordsExtent').value === 'full') $('recordsScale').value = 'log';
  renderRecordsOverview();
});
$('recordsScale').addEventListener('change', renderRecordsOverview);
$('nInput').addEventListener('input', renderRecordsOverview);
$('recordsChart').addEventListener('pointermove', event => {
  if (!recordSeries) return;
  const n = nearestRecordN(visibleRecords(), event.clientX, $('recordsChart'));
  if (n !== recordsHoverN) { recordsHoverN = n; renderRecordsOverview(); }
});
$('recordsChart').addEventListener('pointerleave', () => {
  if (recordsHoverN !== null) { recordsHoverN = null; renderRecordsOverview(); }
});
$('recordsChart').addEventListener('click', event => {
  const n = nearestRecordN(visibleRecords(), event.clientX, $('recordsChart'));
  if (!n || !records?.has(n)) return;
  activateView('sim', true);
  void loadDeck(records.get(n).deck);
});
document.addEventListener('keydown', event => {
  if ($('simPanel').hidden || !history || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey || event.target.closest('input,textarea,select,button,a,summary,#deckViewport')) return;
  if (event.code === 'ArrowLeft') { event.preventDefault(); jump(step - 1, true); }
  if (event.code === 'ArrowRight') { event.preventDefault(); jump(step + 1, true); }
  if (event.code === 'Space') { event.preventDefault(); togglePlayback(); }
});

async function refreshRecords() {
  const retry = $('retryRecords');
  const loadStatus = $('recordsLoadStatus');
  $('recordLoad').hidden = false;
  retry.disabled = true;
  retry.hidden = true;
  loadStatus.hidden = false;
  loadStatus.textContent = '記録ファイルを読み込み中…';
  try {
    staticRecords = await loadRecords();
    records = allRecords();
    updateSharedButton();
  } catch (error) {
    if (cloudRecords) { $('recordLoad').hidden = true; return; }
    const recordsError = error.message;
    loadStatus.textContent = `記録取得エラー：${recordsError} 正しい records.tsv を配置して再取得してください。`;
    retry.hidden = false;
    retry.disabled = false;
    if (history) showOptimality();
    else if (!task && !initial.length) status('error', '記録読み込み失敗', recordsError);
    renderRecordsOverview();
    console.error('Records load failed:', error);
    return;
  }
  // Generation depends on validated data, not successful chart rendering.
  recordSeries = buildRecordSeries(records);
  $('generate').disabled = false;
  loadStatus.hidden = true;
  $('recordLoad').hidden = true;
  retry.disabled = false;
  renderRecordsOverview();
  if (!initial.length) await loadDeck(records.get(Number($('nInput').value))?.deck ?? records.get(50).deck);
  else if (history) showOptimality();
}

// The two views share simulation state, but only the active panel is visible.
function activateView(view, focusTab = false) {
  const showRecords = view === 'records';
  if (view !== 'sim') stop();
  experiments(view === 'experiments');
  recordsHoverN = null;
  for (const [name, active] of [['sim', view === 'sim'], ['records', showRecords], ['experiments', view === 'experiments']]) {
    const tab = $(name + 'Tab');
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
    $(name + 'Panel').hidden = !active;
    if (active && focusTab) tab.focus({ preventScroll: true });
  }
  if (showRecords) renderRecordsOverview();
  else if (view === 'sim') renderCharts();
}

function installTabs() {
  const names = ['sim', 'records', 'experiments'];
  names.forEach((name, index) => {
    const tab = $(name + 'Tab');
    tab.addEventListener('click', () => activateView(name));
    tab.addEventListener('keydown', event => {
      const target = { ArrowLeft: (index + 2) % 3, ArrowRight: (index + 1) % 3, Home: 0, End: 2 }[event.key];
      if (target === undefined) return;
      event.preventDefault();
      activateView(names[target], true);
    });
  });
}

let staticRecords = null, cloudRecords = null, enabled = false, refreshing = false;
let sending = false, polling = false, pending = null, submitted = '';
let cloudStatus = '共有記録を取得中…';

let checkSize = 513;
let seminar = baseline, seminarEnabled = false, pendingN = 0;
let seminarStatus = 'N≥513の記録を取得中…';
function allRecords() {
  return mergeRecords(mergeRecords(staticRecords, cloudRecords ?? []), seminar);
}
async function refreshSeminar() {
  try {
    const data = await fetchSeminar();
    const wasBaseline = seminar===baseline;
    seminar = seminarTable(data);
    seminarEnabled = data.public_submissions === true;
    seminarStatus = !seminarEnabled ? 'N≥513の投稿停止中' :
      data.verifier_recent ? 'N≥513の投稿受付中・検算PC応答あり' : 'N≥513の投稿受付中・検算PCの応答待ち';
    if (records) {
      records = allRecords();
      if (wasBaseline && initial.length>512 && initial.every((v,i)=>v===i+1)
          && $('perm').value===initial.join(' ') && records.get(initial.length)?.score>0)
        void loadDeck(records.get(initial.length).deck);
      recordSeries = buildRecordSeries(records);
      renderRecordsOverview();
      if (history) showOptimality();
    }
  } catch {
    seminarEnabled = false;
    seminarStatus = seminar === baseline ? '大規模NのAPIに接続できません。初期解を表示中。' : 'N≥513の記録は前回取得分です。';
  }
  updateSharedButton();
}

function updateSharedButton() {
  const n = initial.length;
  const reference = records?.get(n)?.score;
  const edited = $('perm').value !== initial.join(' ');
  const ready = canSend(n, history?.length, reference);
  const same = submitted === initial.join(' ');
  const active = n > 512 ? seminarEnabled : enabled;
  $('sendShared').disabled = !active || sending || edited || same || !ready;
  $('sendShared').textContent = sending ? '認証・送信中…' : '新記録を送信';
  $('checkSeminar').disabled = sending || !records?.has(checkSize) || !(checkSize === 512 ? enabled : seminarEnabled);
  $('refreshShared').disabled = refreshing;
  $('refreshChart').disabled = refreshing;
  $('cloudState').textContent = cloudStatus + ' ／ ' + seminarStatus;
  const label = reference === undefined ? '' : 'N=' + n + ' の最高記録 ' + format(reference) + ' 手';
  let hint = n > 512 ? seminarStatus : cloudStatus;
  if (active) {
    if (edited) hint = '編集した順列を適用してください。';
    else if (n <= EXACT_MAXIMA.length) hint = '投稿対象は N=22〜1024 です。';
    else if (!history) hint = '計算が完了すると投稿可否を判定します。';
    else if (same) hint = 'この順列は送信済みです。';
    else if (ready) hint = '最高記録を ' + format(history.length - reference) + ' 手上回りました。';
    else hint = '最高記録を超えると送信できます。';
  }
  if (ready && initial.some((x,i) => x === i + 1)) hint += ' 固定点を解消し、延長した順列で検算します。';
  $('sharedReference').textContent = label;
  $('sharedStatus').textContent = active && n > 512 ? seminarStatus + '。' + hint : hint;
}

async function refreshCloud() {
  if (refreshing) return;
  refreshing = true;
  const extra = refreshSeminar();
  updateSharedButton();
  try {
    const fresh = await fetchShared();
    cloudRecords = fresh.records;
    records = allRecords();
    recordSeries = buildRecordSeries(records);
    $('generate').disabled = false;
    $('recordLoad').hidden = true;
    renderRecordsOverview();
    if (history) showOptimality();
    if (!initial.length) void loadDeck(records.get(Number($('nInput').value))?.deck ?? records.get(50).deck);
    if (fresh.reset && pendingN <= 512) { submitted = ''; pending = null; $('submissionStatus').textContent = ''; }
    const stamp = new Date().toLocaleTimeString('ja-JP');
    try {
      enabled = await publicEnabled(fresh.dataset);
      cloudStatus = '共有記録を取得 ' + stamp + (enabled ? ' ・ 投稿受付中' : ' ・ 投稿停止中');
    } catch {
      enabled = false;
      cloudStatus = '記録を取得しましたが、投稿の受付状態を確認できません。';
    }
  } catch {
    enabled = false;
    cloudStatus = cloudRecords ? '通信エラー。前回取得した記録を表示しています。' :
      staticRecords ? '共有記録に接続できません。保存版を表示しています。' : '共有記録を取得できません。';
  } finally { await extra; refreshing = false; updateSharedButton(); }
}

function showReceipt(result) {
  const states = {
    pending: '受付済み・検算待ち', running: '検算中', review: '別のPCでの検算待ち',
    done: '検算完了', deferred: '検算保留（管理者の確認待ち）', rejected: '却下されました',
  };
  $('submissionStatus').textContent = 'N=' + result.n + ' ' + states[result.state] +
    (result.score == null ? '' : '（' + format(result.score) + ' 手）');
  pendingN = result.n;
  pending = ['pending', 'running', 'review'].includes(result.state) ? result.id : null;
  if (!pending) void refreshCloud();
}

async function pollReceipt() {
  if (!pending || polling || sending) return;
  const id = pending;
  polling = true;
  try {
    const result = await getReceipt(id, pendingN);
    if (pending === id) showReceipt(result);
  } catch {
    if (pending === id) $('submissionStatus').textContent = '検算状況を再確認しています…';
  } finally { polling = false; }
}

$('perm').addEventListener('input', updateSharedButton);
for (const id of ['refreshShared', 'refreshChart']) {
  $(id).addEventListener('click', () => { void refreshCloud(); void pollReceipt(); });
}
$('checkSeminar').addEventListener('click', async () => {
  if ($('checkSeminar').disabled || $('checkSeminar').hidden) return;
  sending = true;
  updateSharedButton();
  $('submissionStatus').textContent = 'N='+checkSize+'の順列で検算を確認中…';
  try { showReceipt(await sendCandidate(records.get(checkSize).deck)); }
  catch (error) { $('submissionStatus').textContent = error.message; }
  finally { sending = false; updateSharedButton(); }
});
$('sendShared').addEventListener('click', async () => {
  if ($('sendShared').disabled) return;
  const candidate = initial.slice();
  sending = true;
  updateSharedButton();
  $('submissionStatus').textContent = 'N=' + candidate.length + ' の初期順列を認証して送信します。';
  try {
    const result = await sendCandidate(candidate);
    submitted = candidate.join(' ');
    showReceipt(result);
  } catch (error) {
    $('submissionStatus').textContent = error.message;
  } finally { sending = false; updateSharedButton(); }
});

export async function initialize() {
  installTabs();
  const params = new URLSearchParams(globalThis.location?.search);
  const requested = Number(params.get('n'));
  if (requested===512) checkSize=512;
  $('checkSeminar').textContent='検算テスト（N='+checkSize+'の登録順列）';
  $('checkSeminar').hidden = params.get('check') !== '1';
  if (Number.isInteger(requested) && requested >= 1 && requested <= 1024) $('nInput').value = String(requested);
  $('retryRecords').addEventListener('click', () => void refreshRecords());
  render();
  void refreshCloud();
  await refreshRecords();
  setInterval(() => { if (!document.hidden) void refreshCloud(); }, 60000);
  setInterval(() => { if (!document.hidden) void pollReceipt(); }, 15000);
}
