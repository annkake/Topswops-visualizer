import { bundledReferenceScore, isFixedPoint } from './simulation.js';

// Exact maxima f(n), indexed by n - 1 (OEIS A000375).
// N = 18, 19: Kimura et al. (2021), https://arxiv.org/abs/2103.08346
// N = 20, 21: Chaffin (2026-04-14), https://benchaffin.com/topswops/topswops.html
// References checked on 2026-12-04. Extend only with verified exact results.
const EXACT_MAXIMA = Object.freeze([
  0, 1, 2, 4, 7, 10, 16, 22, 30, 38, 51,
  65, 80, 101, 113, 139, 159, 191, 221, 249, 282,
]);

/** Classify the completed score of a valid initial permutation. */
export function assessOptimality(initialDeck, score) {
  const n = initialDeck.length;
  const exact = n <= EXACT_MAXIMA.length;
  const reference = exact ? EXACT_MAXIMA[n - 1] : bundledReferenceScore(n);
  const result = (status, reason) => ({ status, reason, exact, reference });

  if (exact) {
    if (score === reference) return result('optimal', 'exact-match');
    if (score < reference) return result('nonoptimal', 'better-example');
    // A disagreement with the verified table must not be reported as optimal.
    return result('inconsistent', 'above-exact');
  }
  if (score < reference) return result('nonoptimal', 'better-example');

  // If a_i = i for i >= 2, reversing the first i cards gives a predecessor
  // that takes exactly one additional move to terminate. Thus this initial
  // permutation cannot maximize the score, even when f(n) is unknown.
  if (initialDeck.some((value, index) => index > 0 && isFixedPoint(value, index))) {
    return result('nonoptimal', 'fixed-point');
  }
  return result('unknown', score === reference ? 'reference-match' : 'above-reference');
}
