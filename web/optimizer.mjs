// The worker and command-line runner share this search. Deck indices are zero-based.
import { validateDeck } from './simulation.js?v=20261205-search1';

function reverse(p, k) {
  for (let i = 0, j = k - 1; i < j; ++i, --j) {
    const v = p[i]; p[i] = p[j]; p[j] = v;
  }
}

export function score(deck) {
  const p = deck.slice();
  let count = 0;
  while (p[0] !== 1) { reverse(p, p[0]); ++count; }
  return count;
}

// Keep distinct paths even if their exact scores are temporarily below the incumbent.
// Twenty-four flips remove many superficially different versions of the same start.
function pathKey(deck) {
  const p = deck.slice();
  for (let t = 0; t < 24 && p[0] !== 1; ++t) reverse(p, p[0]);
  return p.join(',');
}

export class Optimizer {
  constructor(initial, seed = 1, smaller = []) {
    validateDeck(initial);
    this.best = { deck: Array.from(initial), score: score(initial) };
    this.rounds = 0;
    this.seed = seed >>> 0;
    this.archive = new Map();
    this.smaller = smaller.filter(deck => deck.length < initial.length && initial.length - deck.length <= 5).slice();
  }
  random(n) {
    this.seed = (Math.imul(this.seed, 1664525) + 1013904223) >>> 0;
    return Math.floor(this.seed * n / 4294967296);
  }
  // The prefix from the smaller record is identical until 1 first reaches the
  // front. Enumerate tails there and reconstruct only the winning initial deck.
  extend(base) {
    validateDeck(base);
    const n = this.best.deck.length, m = base.length;
    const end = Uint16Array.from(base);
    let prefix = 0;
    while (end[0] !== 1) { reverse(end, end[0]); ++prefix; }
    const work = new Uint16Array(n), state = new Uint16Array(n);
    state.set(end);
    let result = null;
    const enumerate = pos => {
      if (pos < n) {
        for (let i = pos; i < n; ++i) {
          [state[pos], state[i]] = [state[i], state[pos]];
          enumerate(pos + 1);
          [state[pos], state[i]] = [state[i], state[pos]];
        }
        return;
      }
      work.set(state);
      let steps = prefix;
      while (work[0] !== 1) { reverse(work, work[0]); ++steps; }
      if (!result || steps > result.score) {
        const deck = Array.from(base);
        deck[deck.indexOf(1)] = state[0];
        deck.push(...state.subarray(m));
        result = { deck, score: steps };
      }
    };
    for (let first = m + 1; first <= n; ++first) {
      state[0] = first;
      state[m] = 1;
      let j = m + 1;
      for (let k = m + 1; k <= n; ++k) if (k !== first) state[j++] = k;
      enumerate(m);
    }
    return result;
  }
  advance() {
    if (this.best.deck.length < 2) return;
    const alternatives = [...this.archive.values()];
    const parent = alternatives.length && this.rounds % 3 === 2
      ? alternatives[this.random(alternatives.length)] : this.best;
    ++this.rounds;
    const candidate = this.smaller.length ? this.extend(this.smaller.shift())
      : this.rounds % 2 ? this.backward(parent) : this.forward(parent);
    if (!candidate) return;
    if (candidate.score > this.best.score) {
      validateDeck(candidate.deck);
      if (score(candidate.deck) !== candidate.score) throw new Error('候補の検算に失敗しました。');
      this.best = candidate;
    }
    if (candidate.score < this.best.score - Math.max(24, this.best.score * 0.08)) return;
    const key = pathKey(candidate.deck);
    if ((this.archive.get(key)?.score ?? -1) < candidate.score) this.archive.set(key, candidate);
    if (this.archive.size > 16) {
      let worst, min = Infinity;
      for (const [id, value] of this.archive) {
        if (value.score < min) { min = value.score; worst = id; }
      }
      this.archive.delete(worst);
    }
  }
  forward(parent) {
    const n = parent.deck.length;
    const p = Int16Array.from(parent.deck, (_, i) => -i - 1);
    const original = new Array(n).fill(0), used = new Uint8Array(n + 1);
    let keep = Math.max(0, n - 3 - this.random(13)), steps = 0;
    for (;;) {
      if (p[0] < 0) {
        const i = -1 - p[0], v = parent.deck[i];
        if (!keep || v === 1) break;
        --keep; original[i] = p[0] = v; used[v] = 1;
      }
      reverse(p, p[0]); ++steps;
    }
    const free = [];
    for (let v = 2; v <= n; ++v) if (!used[v]) free.push(v);
    // Shuffling once per round keeps the DFS branch order reproducible.
    for (let i = free.length - 1; i > 0; --i) {
      const j = this.random(i + 1);
      [free[i], free[j]] = [free[j], free[i]];
    }
    let remaining = 1800 + n, result = null;
    const scratch = [];
    function dfs(state, depth, t) {
      if (remaining-- <= 0) return;
      const pos = -1 - state[0];
      if (!depth) {
        if (!result || t > result.score) {
          original[pos] = 1;
          result = { deck: original.slice(), score: t };
        }
        return;
      }
      const next = scratch[depth] ??= new Int16Array(n);
      for (let j = 0; j < depth && remaining > 0; ++j) {
        const k = free[j];
        [free[j], free[depth - 1]] = [free[depth - 1], free[j]];
        next.set(state); original[pos] = next[0] = k;
        let s = t;
        do { reverse(next, next[0]); ++s; } while (next[0] > 0);
        dfs(next, depth - 1, s);
        [free[j], free[depth - 1]] = [free[depth - 1], free[j]];
      }
    }
    dfs(p, free.length, steps);
    return result;
  }
  backward(parent) {
    const n = parent.deck.length;
    const cut = this.random(1 + Math.min(parent.score, this.rounds % 5 ? 90 : 400));
    const reference = Uint16Array.from(parent.deck), moves = [];
    for (let t = 0; t < cut; ++t) { moves.push(reference[0]); reverse(reference, reference[0]); }
    const width = Math.max(8, Math.min(128, Math.floor(6000 / n)));
    let layer = [reference.slice()], result = null;
    for (let depth = 1; layer.length || depth <= cut; ++depth) {
      if (depth > 1 && depth <= cut) layer.push(reference.slice());
      if (depth <= cut) reverse(reference, moves[cut - depth]);
      const next = [], seen = new Set();
      for (const state of layer) {
        for (let k = 2; k <= n; ++k) {
          if (state[k - 1] !== k) continue;
          const q = state.slice(); reverse(q, k);
          const s = parent.score - cut + depth;
          if (!result || s > result.score) result = { deck: Array.from(q), score: s };
          let m = n;
          while (m > 1 && q[m - 1] !== m) --m;
          if (m === 1) continue;
          // Reverse moves cannot reach beyond m. Values larger than m have
          // identical future behavior; their order stays in q for replay.
          let key = '', fixed = 0, diagonal = 0;
          for (let i = 0; i < m; ++i) {
            key += String.fromCharCode(q[i] <= m ? q[i] : 0);
            if (q[i] === i + 1 && i) ++fixed;
            if (q[i] === m - i) ++diagonal;
          }
          if (seen.has(key)) continue;
          seen.add(key);
          next.push({ q, rank: 15 * m + 100 * fixed + 20 * diagonal + this.random(300) });
        }
      }
      next.sort((a, b) => b.rank - a.rank);
      layer = next.slice(0, width).map(node => node.q);
    }
    return result;
  }
}
