/** Map a state to the same horizontal coordinate in both charts. */
export function markerColumn(step, total, width) {
  return total === 0 ? 0 : Math.round(step * (width - 1) / total);
}

/**
 * Assign states to their nearest pixel column, including states 0 and T.
 * When there are more pixels than states, repeat the nearest state.
 * Aggregating by maximum preserves peaks in long histories.
 */
export function columnRange(column, total, width) {
  if (width === 1) return [0, total + 1];
  const scale = total / (width - 1);
  const start = Math.max(0, Math.min(total, Math.ceil((column - 0.5) * scale)));
  const end = Math.min(total + 1, Math.ceil((column + 0.5) * scale));
  if (end > start) return [start, end];
  const nearest = Math.round(column * scale);
  return [nearest, nearest + 1];
}

/** Both series use the same state axis, from state 0 to state T. */
export function buildBars(history, width) {
  const flips = new Uint16Array(width);
  const fixed = new Uint16Array(width);
  const total = history.length;
  for (let x = 0; x < width; x++) {
    const [start, end] = columnRange(x, total, width);
    flips[x] = history.maxFlips(start, Math.min(end, total));
    fixed[x] = history.maxFixed(start, end);
  }
  return { flips, fixed, fixedScale: fixed.reduce((m, x) => Math.max(m, x), 1) };
}

export { buildBars as buildChartBars };

export function drawChart(canvas, bars, step, total, scale, colors) {
  const rect = canvas.getBoundingClientRect();
  const width = Math.round(rect.width), height = Math.round(rect.height);
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  const pw = Math.max(1, Math.round(width * ratio)), ph = Math.max(1, Math.round(height * ratio));
  if (canvas.width !== pw || canvas.height !== ph) { canvas.width = pw; canvas.height = ph; }
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(pw / width, 0, 0, ph / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  if (!bars || !scale) return;
  const marker = markerColumn(step, total, width);
  for (let x = 0; x < width; x++) {
    const h = bars[Math.min(bars.length - 1, Math.floor(x / width * bars.length))] / scale * (height - 4);
    ctx.fillStyle = x < marker ? colors[0] : colors[1];
    ctx.fillRect(x, height - h, 1, h);
  }
  ctx.fillStyle = '#a0441d';
  ctx.fillRect(Math.min(marker, Math.max(0, width - 2)), 0, Math.min(2, width), height);
}

function setupCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  const width = Math.round(rect.width), height = Math.round(rect.height);
  if (!width || !height) return null;
  const ratio = window.devicePixelRatio || 1;
  const pw = Math.max(1, Math.round(width * ratio)), ph = Math.max(1, Math.round(height * ratio));
  if (canvas.width !== pw || canvas.height !== ph) { canvas.width = pw; canvas.height = ph; }
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.setTransform(pw / width, 0, 0, ph / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return { ctx, width, height };
}

const RECORD_MARGIN = { left: 106, right: 24, top: 22, bottom: 40 };
export const PHI = (1 + Math.sqrt(5)) / 2;

/** Asymptotic comparison curves, not exact pointwise bounds. */
export function referenceScores(n) {
  return { quadratic: n * n, exponential: PHI ** n };
}

export function recordAxisMaximum(series, full = false) {
  return series.reduce((max, { n, score }) => {
    const { quadratic, exponential } = referenceScores(n);
    return Math.max(max, score, quadratic, full ? exponential : 0);
  }, 1);
}

function axisLabel(value) {
  return value >= 1e7 ? value.toExponential(1) : Math.round(value).toLocaleString('ja-JP');
}

export function recordTicks(max, logarithmic) {
  if (!logarithmic) return Array.from({ length: 5 }, (_, i) => max * i / 4);
  const topPower = Math.floor(Math.log10(max + 1));
  const stride = Math.max(1, Math.ceil(topPower / 5));
  const ticks = [0];
  for (let power = stride; power <= topPower; power += stride) {
    const value = 10 ** power - 1;
    if (Math.log10(value + 1) / Math.log10(max + 1) < 0.90) ticks.push(value);
  }
  ticks.push(max);
  return ticks;
}

export function nearestRecordN(series, clientX, canvas) {
  if (!series?.length) return null;
  const rect = canvas.getBoundingClientRect();
  const width = Math.round(rect.width), height = Math.round(rect.height);
  if (!width || !height) return null;
  const margin = RECORD_MARGIN;
  const plotWidth = Math.max(1, width - margin.left - margin.right);
  const x = Math.max(margin.left, Math.min(width - margin.right, clientX - rect.left));
  const ratio = (x - margin.left) / plotWidth;
  const n = 1 + Math.round(ratio * (series.length - 1));
  return Math.max(1, Math.min(series.length, n));
}

export function drawRecordsChart(canvas, series, options = {}) {
  const surface = setupCanvas(canvas);
  if (!surface || !series?.length) return null;
  const { ctx, width, height } = surface;
  const scaleMode = options.scaleMode === 'linear' ? 'linear' : 'log';
  const selectedN = options.selectedN ?? null;
  const focusN = options.focusN ?? selectedN;
  const margin = RECORD_MARGIN;
  const plotWidth = Math.max(1, width - margin.left - margin.right);
  const plotHeight = Math.max(1, height - margin.top - margin.bottom);
  const maxScore = recordAxisMaximum(series, options.full === true);
  const xAt = n => margin.left + (series.length === 1 ? 0 : (n - 1) / (series.length - 1) * plotWidth);
  const yRatio = score => {
    if (!maxScore) return 0;
    if (scaleMode === 'linear') return score / maxScore;
    return Math.log10(score + 1) / Math.log10(maxScore + 1);
  };
  const yAt = score => margin.top + (1 - yRatio(score)) * plotHeight;

  ctx.strokeStyle = '#d6dcd2';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(margin.left, margin.top);
  ctx.lineTo(margin.left, height - margin.bottom);
  ctx.lineTo(width - margin.right, height - margin.bottom);
  ctx.stroke();

  ctx.fillStyle = '#586863';
  ctx.font = '15px system-ui, sans-serif';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  const ticks = recordTicks(maxScore, scaleMode === 'log');
  for (const value of ticks) {
    const y = yAt(value);
    ctx.strokeStyle = '#ebeee7';
    ctx.beginPath();
    ctx.moveTo(margin.left, y);
    ctx.lineTo(width - margin.right, y);
    ctx.stroke();
    ctx.fillStyle = '#586863';
    ctx.fillText(axisLabel(value), margin.left - 6, y);
  }

  const exactCount = series.filter(point => point.exact).length;
  if (exactCount > 0) {
    const left = xAt(1), right = xAt(exactCount);
    ctx.fillStyle = 'rgba(120, 156, 132, 0.10)';
    ctx.fillRect(left, margin.top, Math.max(1, right - left), plotHeight);
  }

  // Clip the reference curves to the chosen plotting region. In record-focus
  // mode the exponential curve quickly exits the plot; do not flatten it.
  ctx.save();
  ctx.beginPath();
  ctx.rect(margin.left, margin.top, plotWidth, plotHeight);
  ctx.clip();
  function drawSeries(getScore, color, dash) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.6;
    ctx.setLineDash(dash);
    ctx.beginPath();
    for (let i = 0; i < series.length; i++) {
      const point = series[i];
      const value = getScore(point);
      // Stop beyond the top boundary; avoid enormous canvas coordinates.
      const y = yAt(Math.min(value, maxScore * 2));
      if (i === 0) ctx.moveTo(xAt(point.n), y);
      else ctx.lineTo(xAt(point.n), y);
      if (value > maxScore) break;
    }
    ctx.stroke();
  }
  const recordScore = point => point.score;
  drawSeries(point => referenceScores(point.n).quadratic, '#25815e', [6, 4]);
  drawSeries(point => referenceScores(point.n).exponential, '#a05b26', [3, 4]);
  drawSeries(recordScore, '#3977c3', []);
  ctx.restore();

  const drawMarker = (n, radius, fillStyle, strokeStyle) => {
    if (!n || n < 1 || n > series.length) return;
    const point = series[n - 1];
    const x = xAt(point.n), y = yAt(point.score);
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = fillStyle;
    ctx.fill();
    ctx.strokeStyle = strokeStyle;
    ctx.lineWidth = 2;
    ctx.stroke();
  };

  if (selectedN) drawMarker(selectedN, 4.5, '#ff975b', '#8e3c16');
  if (focusN && focusN !== selectedN) drawMarker(focusN, 4, '#182e29', '#fffefa');

  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  ctx.fillStyle = '#586863';
  for (const n of (width < 420 ? [1, series.length / 2, series.length] : [1, ...[1,2,3,4].map(i => i * series.length / 4)])) {
    const x = xAt(n);
    ctx.beginPath();
    ctx.moveTo(x, height - margin.bottom);
    ctx.lineTo(x, height - margin.bottom + 4);
    ctx.strokeStyle = '#d6dcd2';
    ctx.stroke();
    ctx.fillText(String(n), x, height - margin.bottom + 6);
  }

  return { maxScore, scaleMode };
}
