import { countFixedPoints, isFixedPoint, flip, generateDeck, parsePermutation, simulate } from './simulation.js';
import { assessOptimality } from './optimality.js';
import { buildChartBars, drawChart, markerColumn } from './charts.js';

const byId = id => document.getElementById(id);
const format = value => value.toLocaleString('ja-JP');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const ui = Object.fromEntries([
  'deck', 'chart', 'fixedChart', 'fixedRead', 'fixedScale', 'next', 'stepRead', 'seek', 'first', 'prev', 'nextStep',
  'last', 'play', 'speed', 'cancelCalc', 'total', 'endTick', 'error', 'status',
  'optimalityStatus', 'optimalityDetail', 'progress', 'perm', 'nInput', 'nStat', 'copy', 'demo', 'genForm', 'manualForm',
].map(id => [id, byId(id)]));

// A new calculation invalidates the previous task. Only completed histories
// are available for playback; cancelled calculations release their history.
let initialDeck = [];
let currentDeck = [];
let history = null;
let step = 0;
let calculation = null;
let playing = false;
let animationFrame = 0;
let cardNodes = new Map();
let chartCache = null;

function stopPlayback() {
  playing = false;
  cancelAnimationFrame(animationFrame);
  ui.play.textContent = history?.length && step === history.length ? '↻ 再生' : '▶ 再生';
}

function renderDeck(animate) {
  const previousPositions = new Map();
  if (animate && !reducedMotion.matches) {
    for (const node of ui.deck.children) {
      for (const animation of node.getAnimations()) animation.cancel();
      previousPositions.set(node, node.getBoundingClientRect());
    }
  }
  const k = currentDeck[0];
  const finished = k === 1;
  const fragment = document.createDocumentFragment();
  currentDeck.forEach((value, index) => {
    let node = cardNodes.get(value);
    if (!node) {
      node = document.createElement('div');
      node.setAttribute('role', 'listitem');
      node.textContent = String(value);
      cardNodes.set(value, node);
    }
    node.className = 'card';
    node.classList.toggle('lead', index === 0);
    node.classList.toggle('done', finished && index === 0);
    const inPrefix = !finished && index < k;
    const fixed = isFixedPoint(value, index);
    node.classList.toggle('prefix', inPrefix);
    node.classList.toggle('fixed', fixed);
    node.setAttribute('aria-label', `${index + 1}枚目、${value}${inPrefix ? '、反転範囲' : ''}${fixed ? '、固定点' : ''}`);
    fragment.append(node);
  });
  ui.deck.replaceChildren(fragment);
  for (const node of ui.deck.children) {
    const before = previousPositions.get(node);
    if (!before) continue;
    const now = node.getBoundingClientRect();
    const dx = before.left - now.left;
    const dy = before.top - now.top;
    if (dx || dy) {
      node.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }],
        { duration: 175, easing: 'ease-out' });
    }
  }
  ui.deck.parentElement.classList.toggle('finished', finished);
  const number = document.createElement('b');
  number.textContent = String(k);
  ui.next.replaceChildren(finished ? '先頭が ' : '次は先頭 ', number,
    finished ? ' ・終了' : ' 枚を反転');
}

const CHART_COLORS = {
  flips: { past: '#789c84', future: '#b3c5ae' },
  fixed: { past: '#3973a6', future: '#91b8da' },
};

function renderChart() {
  const width = Math.round(ui.chart.getBoundingClientRect().width);
  if (!width) return;
  if (history && (chartCache?.width !== width || chartCache?.history !== history)) {
    const bars = buildChartBars(history, width);
    const fixedScale = bars.fixed.reduce((max, count) => Math.max(max, count), 1);
    chartCache = { width, history, ...bars, fixedScale };
  }
  const marker = markerColumn(step, history?.length ?? 0, width);
  drawChart(ui.chart, history ? chartCache.flips : null, marker, initialDeck.length, CHART_COLORS.flips);
  const fixedScale = history ? chartCache.fixedScale : 0;
  ui.fixedScale.textContent = history ? `（0〜${format(fixedScale)}枚）` : '';
  drawChart(ui.fixedChart, history ? chartCache.fixed : null, marker, fixedScale, CHART_COLORS.fixed);
}

function render(animate = false) {
  renderDeck(animate);
  ui.stepRead.textContent = format(step);
  const fixedCount = history ? history.fixedCountAt(step) : countFixedPoints(currentDeck);
  ui.fixedRead.textContent = format(fixedCount);
  ui.seek.value = String(step);
  ui.seek.setAttribute('aria-valuetext', history ? `${step}手目、全${history.length}手、固定点${fixedCount}枚` : '再生不可');
  ui.first.disabled = ui.prev.disabled = !history || step === 0;
  ui.last.disabled = ui.nextStep.disabled = !history || step === history.length;
  ui.play.disabled = ui.seek.disabled = !history?.length;
  if (!playing) stopPlayback();
  renderChart();
}

function seek(target, animate = false) {
  if (!history) return;
  target = Math.max(0, Math.min(history.length, target));
  if (target === step) return;
  if (target === step - 1) flip(currentDeck, history.moveAt(target));
  else if (target === step + 1) flip(currentDeck, history.moveAt(step));
  else currentDeck = history.deckAt(target);
  step = target;
  if (step === history.length) stopPlayback();
  render(animate);
}

function jump(target, animate = false) {
  stopPlayback();
  seek(target, animate);
  ui.status.textContent = `${step}手目、先頭は${currentDeck[0]}`;
}

function togglePlayback() {
  if (!history?.length) return;
  if (playing) {
    stopPlayback();
    return;
  }
  if (step === history.length) seek(0);
  playing = true;
  ui.play.textContent = 'Ⅱ 停止';
  let previousTime = performance.now();
  let accumulated = 0;
  function tick(now) {
    if (!playing) return;
    const speed = Number(ui.speed.value);
    accumulated += Math.min(250, now - previousTime) * speed / 1000;
    previousTime = now;
    const count = Math.floor(accumulated);
    if (count) {
      accumulated -= count;
      seek(step + count, count === 1 && speed <= 4);
    }
    if (playing) animationFrame = requestAnimationFrame(tick);
  }
  animationFrame = requestAnimationFrame(tick);
}

function setOptimalityStatus(state, label, detail) {
  ui.optimalityStatus.dataset.state = state;
  ui.optimalityStatus.textContent = label;
  ui.optimalityDetail.textContent = detail;
}

function renderOptimality() {
  const score = history.length;
  const { status, reason, exact, reference } = assessOptimality(initialDeck, score);
  const labels = {
    optimal: '最適解',
    nonoptimal: '最適解ではない',
    unknown: '最適性未確定',
    inconsistent: '判定エラー',
  };
  const gap = reference - score;
  const comparison = gap > 0 ? `（あと${format(gap)}手で同点）`
    : gap < 0 ? `（${format(-gap)}手上回る）` : '（同点）';
  const benchmark = `${exact ? '確定最大値' : '収録例の最高スコア'}：${format(reference)}手${comparison}。`;
  let explanation = '';
  if (reason === 'fixed-point') {
    explanation = '初期順列に2番目以降の固定点があり、1手長い順列を構成できます。';
  } else if (reason === 'above-exact') {
    explanation = '確定値と矛盾しています。計算結果・参照データを確認してください。';
  } else if (!exact) {
    explanation = '真の最大値は未確定。収録例は世界記録を保証しません。';
  }
  setOptimalityStatus(status, labels[status], benchmark + explanation);
}

function showCalculationControls(active) {
  ui.cancelCalc.hidden = ui.progress.hidden = !active;
}

function cancelCalculation() {
  if (!calculation) return;
  calculation.abort();
  calculation = null;
  showCalculationControls(false);
  ui.total.textContent = ui.endTick.textContent = '—';
  setOptimalityStatus('pending', '未判定', '計算がキャンセルされました。');
  ui.error.textContent = ui.status.textContent = '計算をキャンセルしました。順列を指定して再計算できます。';
  render();
}

async function loadDeck(deck) {
  calculation?.abort();
  const controller = new AbortController();
  calculation = controller;
  stopPlayback();
  history = null;
  chartCache = null;
  initialDeck = deck.slice();
  currentDeck = deck.slice();
  step = 0;
  cardNodes = new Map();
  ui.perm.value = deck.join(' ');
  ui.nInput.value = String(deck.length);
  ui.nStat.textContent = format(deck.length);
  ui.total.textContent = ui.endTick.textContent = '…';
  setOptimalityStatus('pending', '計算中', '計算終了後に判定します。');
  ui.seek.max = '0';
  ui.error.textContent = '';
  ui.copy.textContent = '初期列をコピー';
  ui.progress.textContent = '反転履歴を計算中…';
  showCalculationControls(true);
  render();
  try {
    const result = await simulate(deck, {
      signal: controller.signal,
      onProgress: count => {
        if (calculation === controller) ui.progress.textContent = `計算中：${format(count)}手`;
      },
    });
    if (calculation !== controller) return;
    history = result;
    ui.total.textContent = ui.endTick.textContent = format(history.length);
    ui.seek.max = String(history.length);
    renderOptimality();
    ui.status.textContent = `${deck.length}枚、全${history.length}手`;
  } catch (error) {
    if (calculation !== controller) return;
    history = null;
    ui.total.textContent = ui.endTick.textContent = '—';
    setOptimalityStatus('pending', '未判定', '計算を完了できませんでした。');
    ui.error.textContent = ui.status.textContent = '計算を完了できませんでした。順列を変更して再試行してください。';
    console.error('Topswops simulation failed:', error);
  } finally {
    if (calculation === controller) {
      calculation = null;
      showCalculationControls(false);
      render();
    }
  }
}

async function copyInitialDeck() {
  const value = initialDeck.join(' ');
  try {
    if (!navigator.clipboard) throw new Error('Clipboard API unavailable');
    await navigator.clipboard.writeText(value);
    ui.copy.textContent = 'コピーしました';
  } catch {
    // Do not overwrite edits to the permutation field when copying fails.
    ui.copy.textContent = 'コピーできませんでした';
    ui.status.textContent = 'クリップボードへのアクセスが許可されていません。';
  }
}

function submitDeck(event, getDeck) {
  event.preventDefault();
  try {
    void loadDeck(getDeck());
  } catch (error) {
    ui.error.textContent = error.message;
  }
}

ui.genForm.addEventListener('submit', event => submitDeck(event, () => generateDeck(Number(ui.nInput.value))));
ui.manualForm.addEventListener('submit', event => submitDeck(event, () => parsePermutation(ui.perm.value)));
ui.cancelCalc.addEventListener('click', cancelCalculation);
ui.copy.addEventListener('click', copyInitialDeck);
ui.demo.addEventListener('click', () => void loadDeck([3, 1, 4, 5, 2]));
ui.first.addEventListener('click', () => jump(0));
ui.prev.addEventListener('click', () => jump(step - 1, true));
ui.nextStep.addEventListener('click', () => jump(step + 1, true));
ui.last.addEventListener('click', () => jump(history.length));
ui.play.addEventListener('click', togglePlayback);
ui.seek.addEventListener('input', () => jump(Number(ui.seek.value)));
window.addEventListener('resize', renderChart);
document.addEventListener('keydown', event => {
  if (!history || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey ||
      event.target.closest('input, textarea, select, button, a, summary')) return;
  switch (event.code) {
    case 'ArrowLeft': event.preventDefault(); jump(step - 1, true); break;
    case 'ArrowRight': event.preventDefault(); jump(step + 1, true); break;
    case 'Space': event.preventDefault(); togglePlayback(); break;
  }
});

void loadDeck(generateDeck(50));
