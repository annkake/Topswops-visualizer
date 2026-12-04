import { SEEDS } from './seeds.js';

export const MAX_CARDS = 512;
export const MAX_INPUT_LENGTH = 4096;
const CHECKPOINT_INTERVAL = 256;
const MOVE_CHUNK_SIZE = 16384;

/** A fixed point uses the mathematical, one-based position. */
export function isFixedPoint(value, index) {
  return value === index + 1;
}

export function countFixedPoints(deck) {
  let count = 0;
  for (let i = 0; i < deck.length; i++) {
    if (isFixedPoint(deck[i], i)) count++;
  }
  return count;
}

/** Reverse the first k cards in place; return the change in fixed-point count. */
export function flip(deck, k) {
  let delta = 0;
  for (let left = 0, right = k - 1; left < right; left++, right--) {
    const a = deck[left];
    const b = deck[right];
    delta += Number(isFixedPoint(b, left)) + Number(isFixedPoint(a, right))
      - Number(isFixedPoint(a, left)) - Number(isFixedPoint(b, right));
    deck[left] = b;
    deck[right] = a;
  }
  return delta;
}

export function parsePermutation(input) {
  if (input.length > MAX_INPUT_LENGTH) {
    throw new Error('入力は4,096文字以内にしてください。');
  }
  const tokens = input.trim().split(/[\s,、，]+/u);
  if (tokens.some(token => !/^\d+$/u.test(token))) {
    throw new Error('整数を空白またはカンマで区切ってください。');
  }
  const deck = tokens.map(Number);
  const n = deck.length;
  if (n > MAX_CARDS || deck.some(k => k < 1 || k > n) || new Set(deck).size !== n) {
    throw new Error('1〜枚数の各整数を1回ずつ入力してください（1〜512枚）。');
  }
  return deck;
}

/** Select the bundled seed with the highest score after lifting to n cards. */
function bestSeedForSize(n) {
  if (!Number.isInteger(n) || n < 1 || n > MAX_CARDS) {
    throw new Error('カード枚数は1〜512の整数を指定してください。');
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
  const seed = bestSeedForSize(n);
  return seed.score + n - seed.deck.length;
}

/** Lift a bundled seed by appending and reversing one card at a time. */
export function generateDeck(n) {
  const deck = bestSeedForSize(n).deck.slice();
  for (let k = deck.length + 1; k <= n; k++) {
    deck.push(k);
    flip(deck, k);
  }
  return deck;
}

/** Compact append-only series with block maxima for chart aggregation. */
class HistorySeries {
  #chunks = [];
  #blockMaxima = [];
  #length = 0;

  get length() { return this.#length; }

  append(value) {
    const offset = this.#length % MOVE_CHUNK_SIZE;
    if (offset === 0) this.#chunks.push(new Uint16Array(MOVE_CHUNK_SIZE));
    this.#chunks[this.#chunks.length - 1][offset] = value;
    const block = Math.floor(this.#length / CHECKPOINT_INTERVAL);
    this.#blockMaxima[block] = Math.max(this.#blockMaxima[block] ?? 0, value);
    this.#length++;
  }

  at(index) {
    return this.#chunks[Math.floor(index / MOVE_CHUNK_SIZE)][index % MOVE_CHUNK_SIZE];
  }

  /** Maximum over the half-open interval [start, end). */
  maxInRange(start, end) {
    let max = 0;
    while (start < end) {
      if (start % CHECKPOINT_INTERVAL === 0 && start + CHECKPOINT_INTERVAL <= end) {
        max = Math.max(max, this.#blockMaxima[start / CHECKPOINT_INTERVAL]);
        start += CHECKPOINT_INTERVAL;
      } else {
        max = Math.max(max, this.at(start++));
      }
    }
    return max;
  }
}

/**
 * Moves are indexed 0..T-1; fixed-point counts are indexed 0..T.
 * Both use compact 16-bit storage. Deck snapshots every 256 moves allow
 * random access. No fixed move-count limit is imposed.
 */
export class SimulationHistory {
  #moves = new HistorySeries();
  #fixedCounts = new HistorySeries();
  #checkpoints;

  constructor(initialDeck) {
    this.#checkpoints = [Uint16Array.from(initialDeck)];
    this.#fixedCounts.append(countFixedPoints(initialDeck));
  }

  get length() { return this.#moves.length; }

  append(k, deckAfterFlip, fixedCount = countFixedPoints(deckAfterFlip)) {
    this.#moves.append(k);
    this.#fixedCounts.append(fixedCount);
    if (this.length % CHECKPOINT_INTERVAL === 0) {
      this.#checkpoints.push(Uint16Array.from(deckAfterFlip));
    }
  }

  moveAt(index) { return this.#moves.at(index); }

  fixedCountAt(step) { return this.#fixedCounts.at(step); }

  deckAt(step) {
    const block = Math.floor(step / CHECKPOINT_INTERVAL);
    const deck = this.#checkpoints[block].slice();
    for (let i = block * CHECKPOINT_INTERVAL; i < step; i++) flip(deck, this.moveAt(i));
    return deck;
  }

  maxInRange(start, end) { return this.#moves.maxInRange(start, end); }

  maxFixedCountInRange(start, end) { return this.#fixedCounts.maxInRange(start, end); }
}

/** Yield to the browser regularly so progress and cancellation stay responsive. */
export async function simulate(initialDeck, { signal, onProgress = () => {} } = {}) {
  const deck = Uint16Array.from(initialDeck);
  const history = new SimulationHistory(deck);
  let fixedCount = history.fixedCountAt(0);
  while (deck[0] !== 1) {
    signal?.throwIfAborted();
    const deadline = performance.now() + 12;
    do {
      const k = deck[0];
      fixedCount += flip(deck, k);
      history.append(k, deck, fixedCount);
    } while (deck[0] !== 1 && performance.now() < deadline);
    if (deck[0] !== 1) {
      onProgress(history.length);
      await new Promise(resolve => setTimeout(resolve, 0));
    }
  }
  signal?.throwIfAborted();
  return history;
}
