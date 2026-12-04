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

export function buildChartBars(history, width) {
  const flips = new Uint16Array(width);
  const fixed = new Uint16Array(width);
  for (let x = 0; x < width; x++) {
    const [start, end] = columnRange(x, history.length, width);
    // The terminal state has no next move (flip length zero).
    flips[x] = history.maxInRange(start, Math.min(end, history.length));
    fixed[x] = history.maxFixedCountInRange(start, end);
  }
  return { flips, fixed };
}

export function drawChart(canvas, bars, marker, n, colors) {
  const { width: cssWidth, height: cssHeight } = canvas.getBoundingClientRect();
  const width = Math.round(cssWidth);
  const height = Math.round(cssHeight);
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  const pixelWidth = Math.max(1, Math.round(width * ratio));
  const pixelHeight = Math.max(1, Math.round(height * ratio));
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(pixelWidth / width, 0, 0, pixelHeight / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  if (!bars || !n) return;
  for (let x = 0; x < width; x++) {
    const barHeight = bars[x] / n * (height - 4);
    ctx.fillStyle = x < marker ? colors.past : colors.future;
    ctx.fillRect(x, height - barHeight, 1, barHeight);
  }
  ctx.fillStyle = '#a0441d';
  ctx.fillRect(Math.min(marker, Math.max(0, width - 2)), 0, Math.min(2, width), height);
}
