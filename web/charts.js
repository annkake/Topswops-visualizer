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

export const PHI = (1 + Math.sqrt(5)) / 2;

export function validRange(left, right, max) {
  return Number.isInteger(left) && Number.isInteger(right) && 1 <= left && left <= right && right <= max;
}

export function ratioLabel(value) {
  return value.toLocaleString('ja-JP', { maximumSignificantDigits: 8 });
}

/** Asymptotic comparison curves, not exact pointwise bounds. */
export function referenceScores(n, normalized = false) {
  const divisor = normalized ? n * n : 1;
  return { quadratic: n * n / divisor, exponential: PHI ** n / divisor };
}

export function plotRecord({ n, score, exact }, normalized) {
  const value = normalized ? score / (n * n) : score;
  return { n, value, exact, ...referenceScores(n, normalized) };
}

export function recordAxisMaximum(series, full = false, normalized = false) {
  return series.reduce((max, point) => {
    const { value, quadratic, exponential } = plotRecord(point, normalized);
    return Math.max(max, value, quadratic, full ? exponential : 0);
  }, 1);
}

export function recordTicks(max, logarithmic, min = 0) {
  // Equal screen spacing also works for a narrow range and tiny positive ratios.
  const a = logarithmic ? Math.log1p(min) : min;
  const b = logarithmic ? Math.log1p(max) : max;
  return Array.from({ length: 5 }, (_, i) => {
    if (i === 0) return min;
    if (i === 4) return max;
    const t = a + (b - a) * i / 4;
    return logarithmic ? Math.expm1(t) : t;
  });
}

function axisLabel(value, step) {
  if (value === 0) return '0';
  if (value >= 1e7 || value < 0.0001) {
    return value.toExponential(Math.min(8, Math.max(1, Math.ceil(Math.log10(value / step)) + 1)));
  }
  const decimals = Math.min(10, Math.max(0, 1 - Math.floor(Math.log10(step))));
  return value.toLocaleString('ja-JP', { maximumFractionDigits: decimals });
}

function recordFrame(width) {
  const left = width < 480 ? 78 : 106;
  const right = width < 480 ? 21 : 24;
  return { left, right, top: 22, bottom: 40, plotWidth: Math.max(1, width - left - right) };
}

export function nearestRecordN(series, clientX, canvas) {
  if (!series?.length) return null;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const { left, plotWidth } = recordFrame(Math.round(rect.width));
  const ratio = Math.max(0, Math.min(1, (clientX - rect.left - left) / plotWidth));
  return series[Math.round(ratio * (series.length - 1))].n;
}

export function recordDomain(points, { full, zoom, normalized }) {
  // In a zoomed window the record itself determines the scale. Otherwise N²
  // would compress the seminar's first few improvements into a single pixel.
  let low = Infinity, high = 0;
  for (const p of points) {
    low = Math.min(low, p.value);
    high = Math.max(high, p.value, zoom && !full ? 0 : p.quadratic, full ? p.exponential : 0);
  }
  if (!zoom || full) return [0, high];
  if (high === 0) return [0, 1];
  const pad = (high - low || high) * 0.08;
  return normalized ? [Math.max(0, low - pad), high + pad]
    : [Math.max(0, Math.floor(low - pad)), Math.ceil(high + pad)];
}

export function drawRecordsChart(canvas, series, options = {}) {
  const surface = setupCanvas(canvas);
  if (!surface || !series?.length) return null;
  const { ctx, width, height } = surface;
  const scaleMode = options.scaleMode === 'linear' ? 'linear' : 'log';
  const { selectedN, focusN = selectedN, normalized = false } = options;
  const { left, right, top, bottom, plotWidth } = recordFrame(width);
  const plotHeight = Math.max(1, height - top - bottom);
  const points = series.map(point => plotRecord(point, normalized));
  const [minScore, maxScore] = recordDomain(points, options);
  const first = points[0].n, last = points.at(-1).n;
  const xAt = n => left + (last === first ? 0.5 : (n - first) / (last - first)) * plotWidth;
  const log = scaleMode === 'log';
  const transform = log ? Math.log1p : x => x;
  const minY = transform(minScore), span = transform(maxScore) - minY;
  const yAt = score => top + (1 - (transform(score) - minY) / span) * plotHeight;

  ctx.strokeStyle = '#d6dcd2';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(left, top);
  ctx.lineTo(left, height - bottom);
  ctx.lineTo(width - right, height - bottom);
  ctx.stroke();

  ctx.font = (width < 480 ? '12px' : '15px') + ' system-ui, sans-serif';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  const ticks = recordTicks(maxScore, log, minScore);
  for (const [i, value] of ticks.entries()) {
    const step = i === 0 ? ticks[1] - value : value - ticks[i - 1];
    const y = yAt(value);
    ctx.strokeStyle = '#e3e9e1';
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(width - right, y);
    ctx.stroke();
    ctx.fillStyle = '#586863';
    ctx.fillText(axisLabel(value, step), left - 7, y, left - 8);
  }

  const exact = points.filter(p => p.exact);
  if (exact.length) {
    const x = first === last ? left : xAt(exact[0].n);
    ctx.fillStyle = 'rgba(120, 156, 132, 0.10)';
    ctx.fillRect(x, top, first === last ? plotWidth : Math.max(1, xAt(exact.at(-1).n) - x), plotHeight);
  }

  function dot(point, value, radius, fill, stroke) {
    if (value < minScore || value > maxScore) return;
    ctx.beginPath();
    ctx.arc(xAt(point.n), yAt(value), radius, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  function drawSeries(key, color, dash) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top - 1.5, plotWidth, plotHeight + 3);
    ctx.clip();
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.6;
    ctx.setLineDash(dash);
    ctx.beginPath();
    // Clip segments in axis space before passing coordinates to canvas.
    // In particular φ^N/N² can leave the plot and then enter it again.
    for (let i = 1; i < points.length; ++i) {
      const p = points[i - 1], q = points[i];
      const a = p[key], b = q[key];
      if (Math.min(a, b) > maxScore || Math.max(a, b) < minScore) continue;
      const x0 = xAt(p.n), x1 = xAt(q.n);
      const y0 = yAt(a), y1 = yAt(b);
      const clip = y => Math.min(top + plotHeight, Math.max(top, y));
      const edge = (x, y) => clip(y) === y ? x : x0 + (clip(y) - y0) / (y1 - y0) * (x1 - x0);
      if (i === 1 || a < minScore || a > maxScore) ctx.moveTo(edge(x0, y0), clip(y0));
      ctx.lineTo(edge(x1, y1), clip(y1));
    }
    ctx.stroke();
    ctx.restore();
    if (points.length === 1) dot(points[0], points[0][key], 3, color);
    else if (key === 'value' && plotWidth / (points.length - 1) >= 12) {
      for (const p of points) dot(p, p.value, 2.8, color);
    }
  }
  drawSeries('quadratic', '#25815e', [6, 4]);
  drawSeries('exponential', '#a05b26', [3, 4]);
  drawSeries('value', '#3977c3', []);
  const selected = points.find(p => p.n === selectedN);
  const focused = points.find(p => p.n === focusN);
  if (selected) dot(selected, selected.value, 4.5, '#ff975b', '#8e3c16');
  if (focused && focused !== selected) dot(focused, focused.value, 4, '#182e29', '#fffefa');

  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  ctx.fillStyle = '#586863';
  const intervals = Math.min(last - first, Math.max(1, Math.min(6, Math.floor(plotWidth / 56))));
  for (let i = 0; i <= intervals; ++i) {
    const n = intervals ? first + Math.round(i * (last - first) / intervals) : first;
    const x = xAt(n);
    ctx.beginPath();
    ctx.moveTo(x, height - bottom);
    ctx.lineTo(x, height - bottom + 4);
    ctx.strokeStyle = '#d6dcd2';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillText(String(n), x, height - bottom + 6);
  }
  return { minScore, maxScore, scaleMode };
}
