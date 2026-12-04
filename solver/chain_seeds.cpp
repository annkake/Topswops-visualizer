// Generate improved Topswops seeds using terminal-state chaining.
// Build: g++ -O3 -std=c++17 -Wall -Wextra -Wpedantic chain_seeds.cpp -o chain_seeds
// The eight-card template is from Morales & Sudborough, TCS 411 (2010),
// DOI: 10.1016/j.tcs.2010.08.011. The terminal-state generalization and
// greedy two-track search below are a separate heuristic construction.
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using Deck = std::vector<int>;
using Score = std::uint64_t;
constexpr int MAX_N = 512;
constexpr Score MAX_SAFE_SCORE = (Score{1} << 53) - 1;

struct Run {
    Score score = 0;
    Deck terminal;
};
struct Record {
    Score score = 0;
    Deck deck;
    Deck terminal;
};

Deck identity(int n) {
    Deck deck(n);
    std::iota(deck.begin(), deck.end(), 1);
    return deck;
}

void validate(const Deck& deck, int n) {
    if (n < 1 || n > MAX_N || deck.size() != static_cast<std::size_t>(n))
        throw std::runtime_error("invalid deck length");
    std::vector<bool> seen(n + 1);
    for (int value : deck) {
        if (value < 1 || value > n || seen[value])
            throw std::runtime_error("invalid permutation");
        seen[value] = true;
    }
}

Run simulate(Deck deck) {
    Score score = 0;
    while (deck.front() != 1) {
        std::reverse(deck.begin(), deck.begin() + deck.front());
        if (score == MAX_SAFE_SCORE)
            throw std::overflow_error("score exceeds record format's exact integer range");
        ++score;
    }
    return {score, std::move(deck)};
}

Score add_scores(Score a, Score b) {
    if (a > MAX_SAFE_SCORE - b) throw std::overflow_error("score overflow");
    return a + b;
}

std::vector<Record> read_records(const std::string& path) {
    std::ifstream input(path);
    if (!input) throw std::runtime_error("cannot open input records");
    std::vector<Record> records(MAX_N + 1);
    std::string line;
    while (std::getline(input, line)) {
        if (line.empty() || line.front() == '#') continue;
        std::istringstream row(line);
        int n;
        Score claimed;
        if (!(row >> n >> claimed) || n < 1 || n > MAX_N ||
            !records[n].deck.empty() || claimed > MAX_SAFE_SCORE)
            throw std::runtime_error("invalid record header or duplicate N");
        Deck deck(n);
        for (int& value : deck)
            if (!(row >> value)) throw std::runtime_error("missing card");
        std::string extra;
        if (row >> extra) throw std::runtime_error("unexpected extra token");
        validate(deck, n);
        auto run = simulate(deck);
        if (run.score != claimed) throw std::runtime_error("record score mismatch at N=" + std::to_string(n));
        records[n] = {claimed, std::move(deck), std::move(run.terminal)};
    }
    if (input.bad()) throw std::runtime_error("record read failed");
    for (int n = 1; n <= MAX_N; ++n)
        if (records[n].deck.empty()) throw std::runtime_error("missing N=" + std::to_string(n));
    return records;
}

Deck lift(Deck deck) {
    deck.push_back(static_cast<int>(deck.size()) + 1);
    std::reverse(deck.begin(), deck.end());
    return deck;
}

// Paper template, valid as a permutation for n >= 10. The paper's
// identity-termination guarantee is used only for n >= 18, n = 2 mod 8.
Deck sigma(int n) {
    Deck deck{n};
    for (int i = 2; i <= n - 8; ++i) deck.push_back(i);
    for (int value : {n-5, n-6, n-2, n-7, 1, n-3, n-1, n-4})
        deck.push_back(value);
    return deck;
}

// q must begin with [x, terminal(p)[1], ..., terminal(p)[m-1]], x > m.
// Its remaining entries are 1 and the unused new cards. Replace 1 in p
// with x and append q's tail; the resulting run reaches q after S(p) moves.
Deck chain(const Record& base, const Deck& q) {
    const auto m = base.deck.size();
    if (q.size() <= m || q.front() <= static_cast<int>(m) ||
        !std::equal(base.terminal.begin() + 1, base.terminal.end(), q.begin() + 1))
        throw std::logic_error("incompatible chaining state");
    Deck deck = base.deck;
    *std::find(deck.begin(), deck.end(), 1) = q.front();
    deck.insert(deck.end(), q.begin() + m, q.end());
    return deck;
}

std::vector<Record> improve(const std::vector<Record>& original) {
    auto best = original;
    // Separate pool for runs ending at the identity; these are useful
    // chaining material even if their current scores are lower.
    std::vector<Record> sorted(MAX_N + 1);
    for (int n = 1; n <= MAX_N; ++n) {
        const auto id = identity(n);
        sorted[n] = {0, id, id};
        if (original[n].terminal == id) sorted[n] = original[n];
        auto offer = [&](Deck deck, Score score, const Deck& terminal) {
            if (score > best[n].score) best[n] = {score, deck, terminal};
            if (terminal == id && score > sorted[n].score)
                sorted[n] = {score, std::move(deck), terminal};
        };
        auto extend = [&](const Record& base, const Deck& q) {
            auto next = simulate(q);
            const auto total = add_scores(base.score, next.score);
            if (total > best[n].score || (next.terminal == id && total > sorted[n].score))
                offer(chain(base, q), total, next.terminal);
        };

        // One-card lift, preserving the previous baseline.
        if (n > 1) {
            for (const Record* base : {&best[n-1], &sorted[n-1]}) {
                Deck terminal = base->terminal;
                terminal.push_back(n);
                offer(lift(base->deck), add_scores(base->score, 1), terminal);
            }
        }
        // Original paper's standalone construction.
        if (n >= 18 && n % 8 == 2) {
            auto q = sigma(n);
            auto run = simulate(q);
            offer(std::move(q), run.score, run.terminal);
        }
        // Adapt the paper's eight-card tail to the actual terminal state.
        if (n >= 10) {
            for (const Record* base : {&best[n-8], &sorted[n-8]}) {
                auto q = sigma(n);
                std::copy(base->terminal.begin() + 1, base->terminal.end(), q.begin() + 1);
                extend(*base, q);
            }
        }
        // Exhaustively try all 3 * 3! = 18 legal arrangements of the
        // new three cards and the relocated 1. No random seed required.
        if (n >= 4) {
            for (const Record* base : {&best[n-3], &sorted[n-3]}) {
                Deck tail{1, n-2, n-1, n};
                do {
                    if (tail.front() == 1) continue;
                    Deck q = base->terminal;
                    q.front() = tail.front();
                    q.insert(q.end(), tail.begin() + 1, tail.end());
                    extend(*base, q);
                } while (std::next_permutation(tail.begin(), tail.end()));
            }
        }
    }
    return best;
}

int main(int argc, char** argv) {
    try {
        if (argc != 2) {
            std::cerr << "Usage: chain_seeds INPUT.tsv > OUTPUT.tsv\n";
            return 2;
        }
        const auto original = read_records(argv[1]);
        const auto best = improve(original);
        // Independently replay every selected result before emitting any rows.
        int changed = 0;
        for (int n = 1; n <= MAX_N; ++n) {
            validate(best[n].deck, n);
            if (simulate(best[n].deck).score != best[n].score || best[n].score < original[n].score)
                throw std::logic_error("output verification failed at N=" + std::to_string(n));
            changed += best[n].score > original[n].score;
        }
        std::cout << "# N\tscore\tpermutation (1-based, space separated)\n";
        for (int n = 1; n <= MAX_N; ++n) {
            std::cout << n << '\t' << best[n].score << '\t';
            for (int i = 0; i < n; ++i) std::cout << (i ? " " : "") << best[n].deck[i];
            std::cout << '\n';
        }
        if (!std::cout) throw std::runtime_error("output write failed");
        std::cerr << changed << " improved records; all 512 output scores verified.\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 1;
    }
}
