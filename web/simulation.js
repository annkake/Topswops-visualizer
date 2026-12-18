import { SEEDS } from './seeds.js';

export const MAIN_MAX = 512;
export const MAX_CARDS = 1024;
export const MAX_INPUT_LENGTH = 8192;
const STRIDE = 256;
const CHUNK_SIZE = 16384;

export const isFixedPoint = (value, index) => value === index + 1;
export function countFixedPoints(deck) {
  let count = 0;
  for (let i = 0; i < deck.length; i++) count += Number(isFixedPoint(deck[i], i));
  return count;
}

export function validateDeck(deck) {
  const n = deck.length;
  if (!n || n > MAX_CARDS || deck.some(v => !Number.isInteger(v) || v < 1 || v > n) || new Set(deck).size !== n) {
    throw new Error('1〜枚数の各整数を1回ずつ入力してください（1〜1024枚）。');
  }
  return deck;
}
export function parsePermutation(input) {
  if (input.length > MAX_INPUT_LENGTH) throw new Error('入力は8,192文字以内にしてください。');
  const tokens = input.trim().split(/[\s,、，]+/u);
  if (tokens.some(token => !/^\d+$/u.test(token))) throw new Error('整数を空白またはカンマで区切ってください。');
  return validateDeck(tokens.map(Number));
}

/** Select the bundled seed with the highest score after lifting to n cards. */
function bestSeedForSize(n) {
  if (!Number.isInteger(n) || n < 1 || n > MAX_CARDS) {
    throw new Error('カード枚数は1〜1024の整数を指定してください。');
  }
  let best = SEEDS[0];
  for (const seed of SEEDS) {
    if (seed.deck.length <= n && seed.score - seed.deck.length > best.score - best.deck.length) {
      best = seed;
    }
  }
  return best;
}

/** Achievable score, not a claim about the global record. */
export function bundledReferenceScore(n) {
  if (Number.isInteger(n) && n > MAIN_MAX && n <= MAX_CARDS) return 0;
  const seed = bestSeedForSize(n);
  return seed.score + n - seed.deck.length;
}

/** Use identity for seminar sizes and lift a bundled seed for the main table. */
export function generateDeck(n) {
  if (Number.isInteger(n) && n > MAIN_MAX && n <= MAX_CARDS) return Array.from({ length: n }, (_, i) => i + 1);
  const deck = bestSeedForSize(n).deck.slice();
  for (let k = deck.length + 1; k <= n; k++) {
    deck.push(k);
    flip(deck, k);
  }
  return deck;
}

/** Reverse a prefix and return the change in fixed-point count. */
export function flip(deck, k) {
  let delta = 0;
  for (let i = 0, j = k - 1; i < j; i++, j--) {
    const a = deck[i], b = deck[j];
    delta += Number(isFixedPoint(b, i)) + Number(isFixedPoint(a, j))
      - Number(isFixedPoint(a, i)) - Number(isFixedPoint(b, j));
    deck[i] = b;
    deck[j] = a;
  }
  return delta;
}

/** Append-only compact series with block maxima for chart aggregation. */
class Series {
  #chunks = [];
  #maxima = [];
  #length = 0;
  get length() { return this.#length; }
  append(value) {
    const offset = this.#length % CHUNK_SIZE;
    if (offset === 0) this.#chunks.push(new Uint16Array(CHUNK_SIZE));
    this.#chunks.at(-1)[offset] = value;
    const block = Math.floor(this.#length / STRIDE);
    this.#maxima[block] = Math.max(this.#maxima[block] ?? 0, value);
    this.#length++;
  }
  at(i) { return this.#chunks[Math.floor(i / CHUNK_SIZE)][i % CHUNK_SIZE]; }
  max(start, end) {
    let value = 0;
    while (start < end) {
      if (start % STRIDE === 0 && start + STRIDE <= end) {
        value = Math.max(value, this.#maxima[start / STRIDE]);
        start += STRIDE;
      } else value = Math.max(value, this.at(start++));
    }
    return value;
  }
}

export class SimulationHistory {
  #moves = new Series();
  #fixed = new Series();
  #snapshots;
  constructor(deck) {
    this.#snapshots = [Uint16Array.from(deck)];
    this.#fixed.append(countFixedPoints(deck));
  }
  get length() { return this.#moves.length; }
  append(k, deck, fixedCount = countFixedPoints(deck)) {
    this.#moves.append(k);
    this.#fixed.append(fixedCount);
    if (this.length % STRIDE === 0) this.#snapshots.push(Uint16Array.from(deck));
  }
  moveAt(i) { return this.#moves.at(i); }
  fixedAt(i) { return this.#fixed.at(i); }
  maxFlips(start, end) { return this.#moves.max(start, end); }
  maxFixed(start, end) { return this.#fixed.max(start, end); }
  fixedCountAt(i) { return this.fixedAt(i); }
  maxInRange(start, end) { return this.maxFlips(start, end); }
  maxFixedCountInRange(start, end) { return this.maxFixed(start, end); }
  deckAt(step) {
    const block = Math.floor(step / STRIDE);
    const deck = this.#snapshots[block].slice();
    for (let i = block * STRIDE; i < step; i++) flip(deck, this.moveAt(i));
    return deck;
  }
}

/** No fixed move-count limit; yield periodically and support cancellation. */
export async function simulate(initial, { signal, onProgress = () => {} } = {}) {
  validateDeck(initial);
  const deck = Uint16Array.from(initial);
  const history = new SimulationHistory(deck);
  let fixed = history.fixedAt(0);
  while (deck[0] !== 1) {
    signal?.throwIfAborted();
    const deadline = performance.now() + 12;
    do {
      const k = deck[0];
      fixed += flip(deck, k);
      history.append(k, deck, fixed);
    } while (deck[0] !== 1 && performance.now() < deadline);
    if (deck[0] !== 1) {
      onProgress(history.length);
      await new Promise(resolve => setTimeout(resolve, 0));
    }
  }
  signal?.throwIfAborted();
  return history;
}
