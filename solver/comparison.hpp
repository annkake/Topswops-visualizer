#pragma once

// Included after Solver. These methods are benchmark-only reference algorithms.
namespace comparison {
enum class Method { random, hill_climb, annealing };

void poll(Solver& solver) {
    if (interrupted) throw Benchmark::Stop{"interrupted", Benchmark::Clock::now()};
    if (solver.benchmark->time_limit_ms) solver.benchmark->check_time();
}

Count replay(Solver& solver, const Deck& deck) {
    Deck state = deck;
    Count length = 0;
    while (state.front() != 1) {
        if (interrupted) poll(solver);
        solver.benchmark->forced_flip();
        flip(state, state.front());
        ++length;
    }
    return length;
}

void local_search(Solver& solver, const Deck& identity, Method method) {
    Deck current = identity;
    Count score = 0;
    const int epoch = 4 * solver.n;
    int age = 0;
    while (true) {
        poll(solver);
        solver.benchmark->generate();
        ++solver.benchmark->expanded_nodes;
        if (method == Method::random || age == epoch) {
            std::shuffle(current.begin(), current.end(), solver.rng);
            score = replay(solver, current);
            solver.offer(current, score);
            age = 0;
            continue;
        }

        const int a = solver.index(solver.n);
        int b = solver.index(solver.n - 1);
        if (b >= a) ++b;
        std::swap(current[a], current[b]);
        const Count candidate = replay(solver, current);
        solver.offer(current, candidate);
        bool accept = candidate > score;
        if (method == Method::annealing && !accept) {
            const double temperature = 1.0 + std::sqrt(solver.n) * (epoch - age) / epoch;
            const double probability = std::exp(-static_cast<double>(score - candidate) / temperature);
            accept = std::generate_canonical<double, 53>(solver.rng) < probability;
        }
        if (accept) {
            score = candidate;
            if (method == Method::hill_climb) age = -1;
        } else {
            std::swap(current[a], current[b]);
        }
        ++age;
    }
}

void simple_beam(Solver& solver, const Deck& identity, std::size_t width) {
    struct Node { Deck deck; int moves; Count tie; };
    const auto better = [](const Node& a, const Node& b) {
        return std::tie(a.moves, a.tie) > std::tie(b.moves, b.tie);
    };
    while (true) {
        std::vector<Node> layer{{identity, solver.n - 1, 0}};
        for (Count depth = 1; !layer.empty() && depth <= solver.beam_extra_depth; ++depth) {
            // A heap bounds memory to width even when a layer has many legal children.
            std::vector<Node> next;
            for (const auto& parent : layer) {
                poll(solver);
                ++solver.benchmark->expanded_nodes;
                for (int k = 2; k <= solver.n; ++k) {
                    if (parent.deck[k - 1] != k) continue;
                    solver.benchmark->generate();
                    Node child{parent.deck, 0, solver.rng()};
                    flip(child.deck, k);
                    solver.offer(child.deck, depth);
                    solver.benchmark->check_nodes();
                    for (int j = 2; j <= solver.n; ++j)
                        child.moves += child.deck[j - 1] == j;
                    if (child.moves == 0) continue;
                    if (next.size() == width) {
                        ++solver.benchmark->beam_prunes;
                        if (!better(child, next.front())) continue;
                        std::pop_heap(next.begin(), next.end(), better);
                        next.pop_back();
                    }
                    next.push_back(std::move(child));
                    std::push_heap(next.begin(), next.end(), better);
                }
            }
            layer.swap(next);
        }
    }
}
}
