import { Optimizer } from './optimizer.mjs?v=seminar2';
import { EXACT_MAXIMA } from './records.js?v=seminar2';

self.onmessage = ({ data }) => {
  const search = new Optimizer(data.deck, data.seed, data.smaller);
  const ceiling = EXACT_MAXIMA[data.deck.length - 1];
  let lastSent = search.best.score, lastTime = performance.now();
  const send = done => {
    self.postMessage({ rounds: search.rounds, score: search.best.score, done,
      deck: search.best.score > lastSent ? search.best.deck : null });
    lastSent = search.best.score;
    lastTime = performance.now();
  };
  while (search.best.score !== ceiling) {
    search.advance();
    if (search.best.score > lastSent || performance.now() - lastTime > 500) send(false);
  }
  send(true);
};
