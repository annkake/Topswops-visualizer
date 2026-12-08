// Generate improved Topswops seeds using terminal-state chaining.
// Build: g++ -O3 -std=c++17 -Wall -Wextra -Wpedantic chain_seeds.cpp -o chain_seeds
// The eight-card template is from Morales & Sudborough, TCS 411 (2010),
// DOI: 10.1016/j.tcs.2010.08.011. The terminal-state generalization and
// greedy two-track search below are a separate heuristic construction.
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <map>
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

// Between two flips longer than k, all moves take place inside the first k
// slots. The card that next reaches the front can become 1. Other labels that
// did not control a flip can be filled in to obtain a k-card permutation.
void project_segments(const Record& source, std::vector<Record>& best) {
    struct Span { int maximum; Score first; };
    struct Window { Score first = 0, length = 0; int stop = 1; };
    const int size = static_cast<int>(source.deck.size());
    // Each entry is the earliest start still open for that maximum. A
    // larger flip closes it; an equal flip carries its start forward.
    std::vector<Span> stack;
    stack.reserve(size);
    std::vector<Window> windows(size);
    Deck state = source.deck;
    for (Score step = 0; ; ++step) {
        const int front = state.front();
        const int limit = front == 1 ? size + 1 : front;
        Score first = step;
        while (!stack.empty() && stack.back().maximum <= limit) {
            auto span = stack.back();
            stack.pop_back();
            first = span.first;
            const int k = span.maximum;
            if (k < limit && k < size && step - first > best[k].score &&
                step - first > windows[k].length)
                windows[k] = {first, step - first, front};
        }
        if (front == 1) break;
        stack.push_back({front, first});
        std::reverse(state.begin(), state.begin() + front);
    }

    std::vector<int> sizes;
    for (int k = 2; k < size; ++k)
        if (windows[k].length) sizes.push_back(k);
    std::sort(sizes.begin(), sizes.end(), [&](int a, int b) {
        return windows[a].first < windows[b].first;
    });
    state = source.deck;
    Score step = 0;
    for (int k : sizes) {
        const auto window = windows[k];
        while (step < window.first) {
            std::reverse(state.begin(), state.begin() + state.front());
            ++step;
        }
        Deck deck(state.begin(), state.begin() + k);
        std::vector<bool> used(k + 1);
        for (int& v : deck) {
            if (v == window.stop) v = 1;
            else if (v == 1 || v > k) v = 0;
            used[v] = true;
        }
        int missing = 2;
        for (int& v : deck) {
            if (v) continue;
            while (missing <= k && used[missing]) ++missing;
            v = missing++;
        }
        validate(deck, k);
        auto run = simulate(deck);
        if (run.score != window.length) throw std::logic_error("segment projection score mismatch");
        best[k] = {run.score, std::move(deck), std::move(run.terminal)};
    }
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

// Change the size by inserting a card at any rank and position, or deleting
// one card and closing the gap in the labels. Sample intermediate states too:
// a rank change can create a long continuation after the original opening.
void try_rank_changes(const Record& donor, int n, Record& best) {
    const int m = static_cast<int>(donor.deck.size());
    const int window = static_cast<int>(std::min<Score>(donor.score, 160));
    Deck state = donor.deck, candidate(n);
    auto evaluate = [&] {
        auto run = simulate(candidate);
        if (run.score + 12 >= best.score)
            grow_start(candidate, run.score, run.terminal, best, 192);
    };
    for (int step = 0; step <= window; ++step) {
        if (step < 4 || step % 12 == 0) {
            if (n > m) {
                for (int rank = 1; rank <= n; ++rank) {
                    candidate[0] = rank;
                    for (int i = 0; i < m; ++i) candidate[i + 1] = state[i] + (state[i] >= rank);
                    evaluate();
                    for (int pos = 1; pos < n; ++pos) {
                        std::swap(candidate[pos], candidate[pos - 1]);
                        evaluate();
                    }
                }
            } else {
                for (int removed : state) {
                    int pos = 0;
                    for (int value : state)
                        if (value != removed) candidate[pos++] = value - (value > removed);
                    evaluate();
                }
            }
        }
        if (state.front() == 1) break;
        std::reverse(state.begin(), state.begin() + state.front());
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

// Rank a tail by the number of moves it actually contributed in its donor.
// If 1 lies in the new tail, the first flip longer than the old deck is
// exactly the point where the run of the old deck would have stopped.
constexpr int band_size = 64;
constexpr int band_count = (MAX_N + band_size - 1) / band_size;
using PatternList = std::vector<Deck>;
using PatternBands = std::vector<std::vector<PatternList>>;

PatternBands collect_patterns(const std::vector<Record>& records, bool wide, int transfer_depth = 48) {
    using Gains = std::map<Deck, double>;
    std::vector<std::vector<Gains>> gains(band_count, std::vector<Gains>(transfer_depth + 1));
    for (int n = 2; n <= MAX_N; ++n) {
        const Record& donor = records[n];
        const int depth = std::min(transfer_depth, n - 1);
        Deck deck = donor.deck;
        std::vector<Deck> starts;
        // Keep the early positions after stripping any prepended reverse moves.
        for (int t = 0; t < 16 && deck.front() != 1; ++t) {
            starts.push_back(deck);
            std::reverse(deck.begin(), deck.begin() + deck.front());
        }
        Score step = starts.size();
        starts.push_back(deck);
        std::vector<Score> exit(depth + 1, donor.score);
        int unresolved = depth;
        while (unresolved && deck.front() != 1) {
            while (unresolved && deck.front() > n - unresolved) exit[unresolved--] = step;
            std::reverse(deck.begin(), deck.begin() + deck.front());
            ++step;
        }
        // Visit the skipped positions backwards to maintain each next exit.
        for (int t = static_cast<int>(starts.size()) - 1; t >= 0; --t) {
            const Deck& start = starts[t];
            int min_label = n + 1, sum = 0;
            bool has_one = false;
            for (int d = 1; d <= depth; ++d) {
                const int m = n - d, value = start[m];
                if (start.front() > m) exit[d] = t;
                if (value == 1) has_one = true;
                else min_label = std::min(min_label, value);
                sum += value;
                if (!has_one || min_label <= m) continue;
                Deck pattern{1 + d * (m + 1 + n) / 2 - sum - m};
                for (int j = m; j < n; ++j) pattern.push_back(start[j] == 1 ? 0 : start[j] - m);
                auto& peak = gains[(n-1) / band_size][d][pattern];
                peak = std::max(peak, static_cast<double>(donor.score - exit[d]) / n);
            }
        }
    }
    const std::size_t local_count = wide ? 8 : 4;
    const std::size_t shared_count = wide ? 3 : 1;
    PatternBands result(band_count, std::vector<PatternList>(transfer_depth + 1));
    for (int d = 1; d <= transfer_depth; ++d) {
        std::set<Deck> champions;
        for (int band = 0; band < band_count; ++band) {
            const auto& observed = gains[band][d];
            std::vector<std::pair<Deck, double>> ranked(observed.begin(), observed.end());
            std::stable_sort(ranked.begin(), ranked.end(), [](const auto& a, const auto& b) { return a.second > b.second; });
            for (std::size_t i = 0; i < std::min(shared_count, ranked.size()); ++i)
                champions.insert(ranked[i].first);
            for (std::size_t i = 0; i < std::min(local_count, ranked.size()); ++i)
                result[band][d].push_back(std::move(ranked[i].first));
        }
        for (auto& band : result) {
            auto& patterns = band[d];
            patterns.insert(patterns.end(), champions.begin(), champions.end());
            std::sort(patterns.begin(), patterns.end());
            patterns.erase(std::unique(patterns.begin(), patterns.end()), patterns.end());
        }
    }
    return result;
}

// In a partially simulated tail, 0 marks the former 1, and -j marks
// appended slot j. Flips can only touch the prefix exposed so far.
Deck complete_tail(Deck state, int m, const Deck& pattern) {
    auto label = [&](int slot) { return pattern[slot] ? m + pattern[slot] : 1; };
    for (int& card : state)
        if (card <= 0) card = label(-card);
    for (int slot = static_cast<int>(state.size()) - m + 1; slot < static_cast<int>(pattern.size()); ++slot)
        state.push_back(label(slot));
    return state;
}

using TailGroup = std::vector<const Deck*>;

// Patterns offering the same value at the next unread slot share every
// flip up to the following unread slot, even across different deck sizes.
template<class Accept>
void replay_tails(const Deck& state, int m, Score score, const TailGroup& tails, const Accept& accept) {
    if (tails.size() == 1) {
        const Deck& pattern = *tails.front();
        auto run = simulate(complete_tail(state, m, pattern));
        accept(pattern, add_scores(score, run.score), std::move(run.terminal));
        return;
    }
    const int slot = -state.front();
    std::map<int, TailGroup> branches;
    for (const Deck* pattern : tails) {
        const int offset = (*pattern)[slot];
        if (offset) branches[offset].push_back(pattern);
        else accept(*pattern, score, complete_tail(state, m, *pattern));
    }
    for (const auto& [offset, group] : branches) {
        Deck next = state;
        const int flip = m + offset;
        for (int pos = static_cast<int>(next.size()) + 1; pos <= flip; ++pos)
            next.push_back(m - pos);
        next.front() = flip;
        Score moves = 0;
        while (next.front() > 0) {
            std::reverse(next.begin(), next.begin() + next.front());
            moves = add_scores(moves, 1);
        }
        replay_tails(next, m, add_scores(score, moves), group, accept);
    }
}

// Future tails depend only on the terminal layout and the accumulated score.
template<class MakeDeck>
void admit_terminal(std::vector<Record>& pool, std::size_t width, Score score, Deck terminal, MakeDeck make_deck) {
    if (pool.size() == width && score <= pool.back().score) return;
    auto same = std::find_if(pool.begin(), pool.end(), [&](const Record& r) { return r.terminal == terminal; });
    if (same != pool.end()) {
        if (score <= same->score) return;
        pool.erase(same);
    } else if (pool.size() == width) {
        pool.pop_back();
    }
    auto at = std::upper_bound(pool.begin(), pool.end(), score,
                               [](Score s, const Record& r) { return s > r.score; });
    pool.insert(at, {score, make_deck(), std::move(terminal)});
}

void transfer_tails(const PatternBands& patterns, std::vector<Record>& best, std::size_t width) {
    std::vector<std::vector<Record>> pools(MAX_N + 1);
    for (int n = 1; n <= MAX_N; ++n) pools[n].push_back(best[n]);
    for (int m = 1; m < MAX_N; ++m) {
        best[m] = pools[m].front();
        TailGroup tails;
        const int depth = std::min(MAX_N - m, static_cast<int>(patterns.front().size()) - 1);
        for (int d = 1; d <= depth; ++d)
            for (const Deck& pattern : patterns[(m + d - 1) / band_size][d])
                tails.push_back(&pattern);

        for (const Record& base : pools[m]) {
            Deck terminal = base.terminal;
            terminal.push_back(m + 1);
            admit_terminal(pools[m + 1], width, add_scores(base.score, 1), std::move(terminal),
                           [&] { return lift(base.deck); });

            Deck state = base.terminal;
            state.front() = 0;
            replay_tails(state, m, base.score, tails, [&](const Deck& pattern, Score score, Deck end) {
                const int n = m + static_cast<int>(pattern.size()) - 1;
                admit_terminal(pools[n], width, score, std::move(end),
                               [&] { return chain(base, complete_tail(state, m, pattern)); });
            });
        }
        pools[m].clear();
    }
    best[MAX_N] = pools[MAX_N].front();
}

std::vector<Record> improve(const std::vector<Record>& original, int small_depth, int large_depth, bool wide) {
    auto best = original;
    for (int n = MAX_N; n > 21; --n) project_segments(original[n], best);
    transfer_tails(collect_patterns(original, wide), best, wide ? 12 : 4);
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
        if (best[n].terminal == id) sorted[n] = best[n];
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
        if (n >= 22 && n <= 63) {
            try_rank_changes(best[n - 1], n, best[n]);
            try_rank_changes(original[n + 1], n, best[n]);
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
        const bool long_tails = argc == 3 && std::string(argv[2]) == "--long-tails";
        const bool wide = argc > 1 && std::string(argv[argc - 1]) == "--wide-chain";
        if (wide || long_tails) --argc;
        if (argc < 2 || argc > 4) {
            std::cerr << "Usage: chain_seeds INPUT.tsv [depth_for_N_up_to_72 [depth_for_larger_N]] [--wide-chain] > OUTPUT.tsv\n"
                         "       chain_seeds INPUT.tsv --long-tails > OUTPUT.tsv\n";
            return 2;
        }
        auto depth = [](const char* arg) {
            std::string value(arg);
            if (value.size() != 1 || value[0] < '3' || value[0] > '9')
                throw std::runtime_error("extension depth must be an integer from 3 to 9");
            return value[0] - '0';
        };
        int small_depth = argc >= 3 ? depth(argv[2]) : 6;
        int large_depth = argc >= 4 ? depth(argv[3]) : 4;
        const auto original = read_records(argv[1]);
        auto best = original;
        if (long_tails) transfer_tails(collect_patterns(original, true, 80), best, 16);
        else best = improve(original, small_depth, large_depth, wide);
        // The input was replayed when read. Replay each changed permutation.
        int changed = 0;
        for (int n = 1; n <= MAX_N; ++n) {
            validate(best[n].deck, n);
            const auto replay = best[n].deck == original[n].deck
                ? Run{original[n].score, original[n].terminal}
                : simulate(best[n].deck);
            if (replay.score != best[n].score || replay.terminal != best[n].terminal || best[n].score < original[n].score)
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
