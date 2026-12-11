#pragma once

// Included after Solver, like comparison.hpp.
Deck extend_chain_deck(Deck start, const Deck& tail) {
    *std::find(start.begin(), start.end(), 1) = tail.front();
    start.insert(start.end(), tail.begin() + 1, tail.end());
    return start;
}

void offer_chain(Solver& solver, Deck deck, Count score) {
    for (int k = static_cast<int>(deck.size()) + 1; k <= solver.n; ++k) deck.push_back(k);
    solver.offer(deck, score);
}

// Extend a generated run without replaying its prefix for each tail proposal.
// Both the starting and terminal decks are represented on the active prefix.
void grow_chain(Solver& solver) {
    Benchmark& bench = *solver.benchmark;
    Deck start{1}, terminal{1};
    Count total = 0;
    while (static_cast<int>(start.size()) < solver.n) {
        const int m = static_cast<int>(start.size());
        const int d = std::min(4, solver.n - m);
        Deck labels{1};
        for (int k = m + 1; k <= m + d; ++k) labels.push_back(k);
        Deck winner, end;
        Count longest = 0;
        // Enumerate every one- and two-card extension, sample larger blocks.
        const int trials = d == 1 ? 1 : d == 2 ? 4 : 32;
        ++bench.expanded_nodes;
        for (int t = 0; t < trials; ++t) {
            bench.generate();
            if (d <= 2) {
                labels[0] = m + 1 + (d == 2 ? t / 2 : 0);
                labels[1] = 1;
                if (d == 2) {
                    labels[2] = m + 2 - t / 2;
                    if (t % 2) std::swap(labels[1], labels[2]);
                }
            } else {
                std::shuffle(labels.begin(), labels.end(), solver.rng);
                if (labels.front() == 1) std::swap(labels.front(), labels[1 + solver.index(d)]);
            }
            Deck state = terminal;
            state.front() = labels.front();
            state.insert(state.end(), labels.begin() + 1, labels.end());
            Count steps = 0;
            while (state.front() != 1) {
                if (interrupted) throw Benchmark::Stop{"interrupted", Benchmark::Clock::now()};
                bench.forced_flip();
                flip(state, state.front());
                ++steps;
            }
            if (steps > longest) {
                longest = steps;
                winner = labels;
                end = std::move(state);
                if (total + longest > solver.best.length) {
                    offer_chain(solver, extend_chain_deck(start, winner), total + longest);
                }
            }
        }
        start = extend_chain_deck(std::move(start), winner);
        terminal = std::move(end);
        total += longest;
    }
}

// Terminal-state beam for the four extension operations in RESEARCH.md §5.2.
// Only equal terminal layouts at equal size admit exact score dominance.
void terminal_chain(Solver& solver, std::size_t width) {
    struct Chain { Deck start, end; Count score; };
    std::array<std::vector<Chain>, 4> layers;
    layers[1].push_back({{1}, {1}, 0});
    Benchmark& bench = *solver.benchmark;
    for (int m = 1; m < solver.n; ++m) {
        auto& layer = layers[m % 4];
        const std::array<Deck, 4> tails{{
            {m + 3, 1, m + 2, m + 1}, {m + 3, m + 2, 1, m + 1},
            {m + 2, 1, m + 1}, {m + 1, 1}
        }};
        for (const auto& parent : layer) {
            ++bench.expanded_nodes;
            for (const auto& tail : tails) {
                const int size = m + static_cast<int>(tail.size()) - 1;
                if (size > solver.n) continue;
                bench.generate();
                Deck end = parent.end;
                end.front() = tail.front();
                end.insert(end.end(), tail.begin() + 1, tail.end());
                Count score = parent.score;
                while (end.front() != 1) {
                    if (interrupted) throw Benchmark::Stop{"interrupted", Benchmark::Clock::now()};
                    bench.forced_flip();
                    flip(end, end.front());
                    ++score;
                }
                auto& pool = layers[size % 4];
                auto same = std::find_if(pool.begin(), pool.end(), [&](const Chain& x) { return x.end == end; });
                if (same != pool.end()) {
                    ++bench.duplicate_nodes;
                    if (same->score >= score) continue;
                } else if (pool.size() == width) {
                    ++bench.beam_prunes;
                    same = std::min_element(pool.begin(), pool.end(),
                        [](const Chain& a, const Chain& b) { return a.score < b.score; });
                    if (same->score >= score) continue;
                }
                Deck start = extend_chain_deck(parent.start, tail);
                // Limit repeated full replays of intermediate padded decks.
                if (score > solver.best.length &&
                    (size == solver.n || score - solver.best.length > solver.best.length / 16)) {
                    offer_chain(solver, start, score);
                }
                Chain child{std::move(start), std::move(end), score};
                if (same == pool.end()) pool.push_back(std::move(child));
                else *same = std::move(child);
            }
        }
        layer.clear();
    }
}
