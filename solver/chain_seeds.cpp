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
#include <random>
#include <set>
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

// Every fixed point k >= 2 permits a legal preceding move of length k.
// Grow the beginning too, keeping the terminal state of the chosen chain.
void grow_start(Deck deck, Score score, const Deck& terminal, Record& best, int budget) {
    const int n = static_cast<int>(deck.size());
    if (score > best.score) best = {score, deck, terminal};
    auto dfs = [&](auto&& self, Score length, int skip) -> void {
        if (--budget < 0) return;
        for (int k = 2; k <= n && budget > 0; ++k) {
            if (k == skip || deck[k - 1] != k) continue;
            std::reverse(deck.begin(), deck.begin() + k);
            const Score next = add_scores(length, 1);
            if (next > best.score) best = {next, deck, terminal};
            self(self, next, 0);
            std::reverse(deck.begin(), deck.begin() + k);
        }
    };
    int last = 0;
    for (int t = 0; t < 12 && budget > 0; ++t) {
        dfs(dfs, score - t, last);
        last = deck[0];
        if (last == 1) break;
        std::reverse(deck.begin(), deck.begin() + last);
    }
}

// Preserve the early flips of an m-card run while extending it to n cards.
// Negative slots encode their original positions. A new label is chosen only
// when a slot reaches the front, so sibling branches share all forced flips.
void explore_prefix(const Record& base, int n, int release, Record& best) {
    const int m = static_cast<int>(base.deck.size());
    Deck state(n), initial(n);
    for (int i = 0; i < n; ++i) state[i] = -1 - i;
    std::vector<bool> used(n + 1);
    int keep = m - release;
    Score steps = 0;
    while (true) {
        if (state[0] < 0) {
            const int slot = -1 - state[0];
            if (keep == 0 || slot >= m || base.deck[slot] == 1) break;
            const int k = base.deck[slot];
            state[0] = initial[slot] = k;
            used[k] = true;
            --keep;
        }
        std::reverse(state.begin(), state.begin() + state[0]);
        ++steps;
    }
    Deck free;
    for (int k = 2; k <= n; ++k) if (!used[k]) free.push_back(k);
    // A base may stop before reading all m labels. In that case the chosen
    // prefix would leave more unconstrained slots than the enumeration budget.
    if (free.size() >= 9) return;
    std::vector<Deck> scratch(free.size(), Deck(n));
    auto dfs = [&](auto&& self, const Deck& current, int count, Score prefix) -> void {
        const int slot = -1 - current[0];
        if (count == 0) {
            if (prefix > best.score) {
                initial[slot] = 1;
                best = {prefix, initial, simulate(initial).terminal};
            }
            return;
        }
        auto& next = scratch[count - 1];
        for (int i = 0; i < count; ++i) {
            std::swap(free[i], free[count - 1]);
            next = current;
            next[0] = initial[slot] = free[count - 1];
            Score total = prefix;
            do {
                std::reverse(next.begin(), next.begin() + next[0]);
                ++total;
            } while (next[0] > 0);
            self(self, next, count - 1, total);
            std::swap(free[i], free[count - 1]);
        }
    };
    dfs(dfs, state, static_cast<int>(free.size()), steps);
}

// Search longer tails by exchanging two entries of successful shorter-size
// patterns. Store labels relative to the base size so they transfer across N.
// Zero denotes the original 1. All evaluations start at the cached terminal.
struct TailCandidate {
    Deck pattern;
    Score gain;
};

void search_tails(const Record& base, int n, std::vector<Deck>& memory, const std::vector<Deck>& shorter,
                  std::mt19937& rng, Record& best, Record& sorted) {
    int m = static_cast<int>(base.deck.size()), d = n - m;
    Deck state = base.terminal;
    state.resize(n);
    std::vector<TailCandidate> population;
    std::set<Deck> tested;
    auto assess = [&](Deck pattern) {
        if (pattern[0] == 0 || !tested.insert(pattern).second) return;
        state[0] = m + pattern[0];
        for (int j = 1; j <= d; ++j)
            state[m + j - 1] = pattern[j] == 0 ? 1 : m + pattern[j];
        auto run = simulate(state);
        auto total = add_scores(base.score, run.score);
        if (total > best.score || (total > sorted.score && std::is_sorted(run.terminal.begin(), run.terminal.end()))) {
            Record candidate{total, chain(base, state), run.terminal};
            if (total > best.score) best = candidate;
            if (total > sorted.score && std::is_sorted(run.terminal.begin(), run.terminal.end())) sorted = std::move(candidate);
        }
        constexpr std::size_t width = 7;
        if (population.size() == width && population.back().gain >= run.score) return;
        population.push_back({std::move(pattern), run.score});
        std::stable_sort(population.begin(), population.end(), [](const auto& a, const auto& b) { return a.gain > b.gain; });
        if (population.size() > width) population.pop_back();
    };
    for (const auto& pattern : memory) assess(pattern);
    // Insert one new card into every slot of promising (d-1)-card tails.
    for (const auto& pattern : shorter) {
        for (int pos = 0; pos <= d; ++pos) {
            Deck longer = pattern;
            longer.insert(longer.begin() + pos, d);
            assess(std::move(longer));
        }
    }
    Deck order(d + 1);
    std::iota(order.begin(), order.end(), 0);
    std::swap(order.front(), order.back());
    assess(order);
    const int attempts = n <= 72 ? 720 : 128;
    for (int i = 0; i < attempts; ++i) {
        if (i % 7 == 0) {
            std::shuffle(order.begin(), order.end(), rng);
        } else {
            order = population[rng() % population.size()].pattern;
            for (int j = 0; j <= i % 3; ++j)
                std::swap(order[rng() % order.size()], order[rng() % order.size()]);
        }
        assess(order);
    }
    memory.clear();
    for (auto& candidate : population) memory.push_back(std::move(candidate.pattern));
}

std::vector<Record> improve(const std::vector<Record>& original, int small_depth, int large_depth) {
    auto best = original;
    std::mt19937 rng(42871);
    constexpr int largest_tail = 16;
    std::vector<std::vector<Deck>> best_patterns(largest_tail + 1), sorted_patterns(largest_tail + 1);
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
            if (n >= 22 && n <= 72 && total + 25 >= best[n].score)
                grow_start(chain(base, q), total, next.terminal, best[n], 256);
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
        // Preserve the complete base run. Only simulate from its terminal state.
        // With d additional cards there are d * d! nontrivial assignments:
        // choose the replacement for 1, then permute the remaining d tail cards.
        const int extensions = n <= 72 ? small_depth : large_depth;
        for (int d = 1; d <= extensions && d < n; ++d) {
            const int m = n - d;
            for (const Record* base : {&best[m], &sorted[m]}) {
                if (base == &sorted[m] && sorted[m].deck == best[m].deck) continue;
                Deck q = base->terminal;
                q.resize(n);
                for (int first = m + 1; first <= n; ++first) {
                    q[0] = first;
                    q[m] = 1;
                    int pos = m + 1;
                    for (int k = m + 1; k <= n; ++k)
                        if (k != first) q[pos++] = k;
                    do {
                        extend(*base, q);
                    } while (std::next_permutation(q.begin() + m, q.end()));
                }
            }
        }
        for (int d = extensions + 1; d <= largest_tail && d < n; ++d) {
            search_tails(best[n-d], n, best_patterns[d], best_patterns[d-1], rng, best[n], sorted[n]);
            search_tails(sorted[n-d], n, sorted_patterns[d], sorted_patterns[d-1], rng, best[n], sorted[n]);
        }
        // For the target range, also allow a few of the base cards to change.
        // Protect progressively shorter prefixes of the same-size incumbent.
        if (n >= 22 && n <= 72) {
            for (int d = std::min(6, small_depth - 1); d >= 0; --d) {
                const int release = std::min(n - d, small_depth + 1 - d);
                Record base = best[n - d];
                explore_prefix(base, n, release, best[n]);
            }
            if (best[n].terminal == id && best[n].score > sorted[n].score)
                sorted[n] = best[n];
        }
        // A full pass also polishes the selected table row, including lifts.
        if (n >= 22) {
            const auto selected = best[n];
            grow_start(selected.deck, selected.score, selected.terminal, best[n], 3000);
            if (best[n].terminal == id && best[n].score > sorted[n].score)
                sorted[n] = best[n];
        }
    }
    return best;
}

int main(int argc, char** argv) {
    try {
        if (argc < 2 || argc > 4) {
            std::cerr << "Usage: chain_seeds INPUT.tsv [depth_for_N_up_to_72 [depth_for_larger_N]] > OUTPUT.tsv\n";
            return 2;
        }
        const auto original = read_records(argv[1]);
        auto depth = [](const char* arg) {
            std::string value(arg);
            if (value.size() != 1 || value[0] < '3' || value[0] > '9')
                throw std::runtime_error("extension depth must be an integer from 3 to 9");
            return value[0] - '0';
        };
        int small_depth = argc >= 3 ? depth(argv[2]) : 6;
        int large_depth = argc >= 4 ? depth(argv[3]) : 4;
        const auto best = improve(original, small_depth, large_depth);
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
