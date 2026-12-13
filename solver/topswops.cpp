// Topswops solver, C++17. Build: g++ -O3 -std=c++17 topswops.cpp -o topswops
// The seed decks include AZsPCs contest data and reconstructions from those runs.
// Source: https://azspcs.com/Contest/Cards/FinalReport
// Lazy forward / backward assignment: https://benchaffin.com/topswops/topswops.html
#include <algorithm>
#include <array>
#include <set>
#include <cstring>
#include <charconv>
#include <cmath>
#include <csignal>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <numeric>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <type_traits>
#include <vector>
#include <utility>
#include <unordered_map>
#include <unordered_set>

#include "benchmark.hpp"

using Deck = std::vector<int>;
using Count = std::uint64_t;
namespace fs = std::filesystem;
static volatile std::sig_atomic_t interrupted = 0;
void interrupt(int) { interrupted = 1; }

// A contiguous run using only flips 2..m is realizable on m cards: in
// its starting prefix replace labels above m by the missing labels. None
// of those replacements can affect any flip within the run.
constexpr Count exact_maxima[] = {
    0, 0, 1, 2, 4, 7, 10, 16, 22, 30, 38, 51, 65, 80, 101, 113, 139, 159, 191, 221, 249, 282
};

constexpr Count unbounded = std::numeric_limits<Count>::max();
constexpr int bound_limit = 93;

constexpr Count add_bound(Count a, Count b) {
    return a > unbounded - b ? unbounded : a + b;
}

struct MoveBounds {
    std::array<Count, bound_limit + 1> by_size{}, by_labels{};
    std::array<std::array<Count, bound_limit + 1>, bound_limit + 1> by_both{};

    constexpr MoveBounds() {
        by_labels[1] = 1;
        for (int k = 2; k <= bound_limit; ++k)
            by_labels[k] = add_bound(1, add_bound(by_labels[k - 1], by_labels[k - 2]));
        for (int m = 1; m <= bound_limit; ++m) {
            // Without a flip of m the interval fits in m-1 cards. Otherwise
            // both sides fit in m-1, and a nonempty right side after the
            // flip lets the left side continue by at least one move there.
            const Count size_bound = m <= 21 ? exact_maxima[m] : add_bound(by_size[m - 1], by_size[m - 1]);
            for (int k = 1; k < m; ++k) {
                // The largest flip appears once. If a move follows it, that
                // move's label was untouched before it and is absent on the
                // left. The right cannot reuse the largest label.
                const Count split = k == 1 ? 1
                    : add_bound(1, add_bound(by_both[m - 1][k - 2], by_both[m - 1][k - 1]));
                by_both[m][k] = std::min(size_bound, split);
            }
            by_size[m] = m <= 21 ? size_bound : by_both[m][m - 1];
        }
    }

    Count size(int m) const { return m <= bound_limit ? by_size[m] : unbounded; }
    Count interval(int m, int labels) const {
        if (m <= bound_limit) return by_both[m][labels];
        return labels <= bound_limit ? by_labels[labels] : unbounded;
    }
    int first_unprunable_label_count(int m, Count gap) const {
        // Each row is nondecreasing in its label budget.
        const auto& row = m <= bound_limit ? by_both[m] : by_labels;
        const auto end = row.begin() + (m <= bound_limit ? m : bound_limit + 1);
        return static_cast<int>(std::partition_point(row.begin(), end, [gap](Count bound) {
            return bound != unbounded && bound <= gap;
        }) - row.begin());
    }
};

constexpr MoveBounds move_bounds;

bool fits_gap(Count bound, Count gap) {
    return bound != unbounded && bound <= gap;
}

bool cannot_improve(Count score, int active, Count incumbent) {
    return score <= incumbent && fits_gap(move_bounds.size(active), incumbent - score);
}

// Unassigned slots can be 1 or any remaining label. Once [0,m) is
// closed under every possible flip, fixed largest cards at its end stay put.
template<class Card>
bool prune_forward(const std::vector<Card>& cards, const Deck& free, Count steps, Count incumbent) {
    if (free.empty() || steps > incumbent) return false;
    const int largest_free = *std::max_element(free.begin(), free.end());
    if (!cannot_improve(steps, largest_free, incumbent)) return false;
    int m = largest_free;
    for (int i = 0; i < m; ++i) m = std::max(m, static_cast<int>(cards[i]));
    while (m > largest_free && cards[m - 1] == m) --m;
    return cannot_improve(steps, m, incumbent);
}

Count number(const std::string& s) {
    Count v = 0;
    const auto end = s.data() + s.size();
    auto r = std::from_chars(s.data(), end, v);
    if (r.ec != std::errc{} || r.ptr != end) throw std::runtime_error("invalid integer: " + s);
    return v;
}
void validate(const Deck& p, int n) {
    if (static_cast<int>(p.size()) != n) throw std::runtime_error("wrong number of cards");
    std::vector<bool> seen(n + 1);
    for (int k : p) {
        if (k < 1 || k > n || seen[k]) throw std::runtime_error("expected a permutation of 1..N");
        seen[k] = true;
    }
}
void flip(Deck& p, int k) { std::reverse(p.begin(), p.begin() + k); }
Count score(Deck p) {
    Count t = 0;
    while (p.front() != 1) { flip(p, p.front()); ++t; }
    return t;
}
void write_deck(std::ostream& out, const Deck& p) {
    for (size_t i = 0; i < p.size(); ++i) out << (i ? " " : "") << p[i];
    out << '\n';
}
Deck read_deck(const fs::path& path, int n) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot read " + path.string());
    Deck p;
    std::string token;
    while (in >> token) {
        auto value = number(token);
        if (value == 0 || value > static_cast<Count>(n)) throw std::runtime_error("card outside 1..N");
        if (p.size() >= static_cast<std::size_t>(n)) throw std::runtime_error("too many cards");
        p.push_back(static_cast<int>(value));
    }
    validate(p, n);
    return p;
}
// The public table contains N, score and a space-separated permutation per row.
Deck read_record(const fs::path& path, int n, bool required = true) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot read record table: " + path.string());
    std::string line;
    Deck result;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream row(line);
        std::string size_text, score_text, token;
        if (!(row >> size_text >> score_text)) throw std::runtime_error("invalid record row");
        if (number(size_text) != static_cast<Count>(n)) continue;
        if (!result.empty()) throw std::runtime_error("duplicate record for N");
        while (row >> token) {
            const Count value = number(token);
            if (value == 0 || value > static_cast<Count>(n) || result.size() >= static_cast<std::size_t>(n))
                throw std::runtime_error("invalid record permutation");
            result.push_back(static_cast<int>(value));
        }
        validate(result, n);
        if (score(result) != number(score_text)) throw std::runtime_error("record score mismatch");
    }
    if (result.empty() && required) throw std::runtime_error("no record for requested N");
    return result;
}
// Repeatedly append the next maximum and reverse the whole deck.
// After each lift the first legal move restores the preceding deck plus its new tail.
Deck lift(const Deck& base, int n) {
    const int m = static_cast<int>(base.size());
    Deck result;
    result.reserve(n);
    for (int k = n; k > m; k -= 2) result.push_back(k);
    if ((n - m) % 2) result.insert(result.end(), base.rbegin(), base.rend());
    else result.insert(result.end(), base.begin(), base.end());
    for (std::int64_t k = m + 1LL + (n - m) % 2; k <= n; k += 2)
        result.push_back(static_cast<int>(k));
    return result;
}
struct Result { Deck deck; Count length = 0; };

Deck last_moves(const Result& run, Count count) {
    if (count > run.length) throw std::runtime_error("--keep-suffix exceeds the reference score");
    Deck p = run.deck, moves;
    for (Count t = 0; t < run.length; ++t) {
        const int k = p.front();
        if (t >= run.length - count) moves.push_back(k);
        flip(p, k);
    }
    return moves;
}

const std::vector<Deck>& seed_decks() {
    static const std::vector<Deck> seeds = {
    {1},
    {3, 1, 2},
    {3, 1, 4, 5, 2},
    {4, 7, 6, 2, 1, 5, 3},
    {4, 9, 11, 6, 10, 7, 8, 2, 1, 3, 5},
    {2, 9, 4, 5, 11, 12, 10, 1, 8, 13, 3, 6, 7},
    {2, 10, 15, 11, 7, 14, 5, 16, 6, 4, 17, 13, 1, 3, 8, 9, 12},
    {12, 1, 18, 11, 3, 14, 2, 6, 8, 16, 5, 4, 15, 10, 13, 17, 19, 7, 9},
    {14, 10, 22, 7, 8, 11, 19, 17, 15, 6, 16, 23, 20, 9, 2, 21, 3, 1, 5, 4, 12, 18, 13},
    {8, 3, 4, 14, 11, 16, 18, 7, 21, 9, 15, 20, 22, 5, 12, 6, 10, 2, 25, 27, 17, 13, 26, 28, 1, 29, 19, 24, 23},
    {16, 13, 17, 14, 26, 28, 20, 30, 1, 8, 31, 27, 23, 2, 22, 10, 7, 12, 25, 6, 11, 15, 21, 4, 5, 3, 24, 18, 19, 9, 29},
    {3, 18, 4, 7, 19, 16, 12, 14, 21, 15, 13, 6, 2, 20, 9, 26, 28, 5, 10, 8, 22, 27, 32, 25, 23, 30, 11, 31, 36, 1, 24, 17, 34, 37, 33, 29, 35},
    {25, 37, 39, 38, 29, 30, 27, 4, 3, 28, 5, 12, 6, 11, 18, 22, 14, 15, 8, 17, 21, 20, 2, 16, 13, 40, 34, 32, 7, 23, 10, 9, 26, 35, 31, 24, 19, 33, 1, 36},
    {4, 39, 23, 16, 18, 38, 15, 10, 28, 29, 32, 34, 30, 13, 33, 3, 5, 12, 14, 27, 31, 41, 21, 35, 11, 6, 9, 8, 17, 20, 2, 36, 26, 22, 40, 19, 1, 7, 24, 37, 25},
    {11, 20, 23, 15, 27, 21, 16, 13, 12, 17, 2, 9, 25, 30, 26, 14, 10, 22, 24, 5, 19, 4, 3, 28, 7, 18, 8, 6, 33, 34, 38, 42, 41, 37, 39, 32, 29, 31, 36, 43, 35, 1, 40},
    {13, 8, 12, 22, 24, 3, 17, 9, 23, 26, 38, 30, 7, 5, 28, 25, 20, 15, 21, 14, 18, 4, 16, 2, 41, 1, 36, 43, 46, 35, 34, 27, 19, 6, 11, 42, 32, 10, 33, 31, 29, 47, 37, 45, 39, 40, 44},
    {50, 48, 44, 40, 39, 45, 37, 47, 29, 31, 33, 10, 32, 42, 11, 6, 19, 27, 34, 35, 46, 43, 36, 1, 41, 2, 16, 4, 18, 14, 21, 15, 20, 25, 28, 5, 7, 30, 38, 26, 23, 9, 17, 3, 24, 22, 12, 8, 13, 49},
    {22, 24, 6, 9, 11, 2, 40, 8, 20, 4, 42, 33, 14, 17, 47, 45, 16, 26, 25, 32, 21, 12, 5, 44, 15, 48, 10, 23, 28, 31, 39, 38, 30, 27, 7, 50, 51, 3, 34, 29, 19, 37, 18, 35, 13, 49, 41, 1, 36, 43, 46},
    {12, 8, 14, 19, 9, 2, 22, 15, 17, 13, 16, 3, 6, 5, 11, 4, 7, 21, 10, 26, 24, 20, 27, 18, 28, 34, 23, 25, 32, 33, 29, 41, 30, 31, 40, 38, 44, 39, 49, 43, 35, 37, 36, 51, 42, 53, 1, 52, 50, 45, 46, 48, 47},
    {35, 37, 1, 57, 53, 46, 54, 36, 24, 33, 20, 22, 43, 31, 15, 27, 25, 9, 6, 14, 48, 55, 17, 38, 34, 21, 11, 28, 23, 2, 12, 41, 30, 4, 42, 45, 8, 40, 50, 47, 52, 19, 5, 29, 39, 10, 16, 26, 7, 44, 3, 32, 18, 13, 49, 56, 51},
    {13, 58, 56, 1, 57, 59, 55, 49, 18, 46, 51, 41, 23, 25, 39, 32, 5, 20, 14, 33, 30, 47, 40, 27, 8, 37, 9, 48, 36, 16, 43, 54, 50, 44, 22, 3, 26, 34, 31, 2, 11, 24, 15, 21, 29, 35, 52, 42, 19, 6, 28, 38, 4, 12, 45, 10, 17, 7, 53},
    {35, 37, 59, 57, 53, 46, 54, 36, 24, 33, 20, 22, 43, 31, 15, 27, 25, 9, 6, 14, 48, 55, 17, 38, 34, 21, 11, 28, 23, 2, 12, 41, 30, 4, 42, 45, 8, 40, 50, 47, 52, 19, 5, 29, 39, 10, 16, 26, 7, 44, 3, 32, 18, 13, 49, 60, 51, 1, 56, 58},
    {24, 10, 55, 48, 27, 5, 50, 54, 39, 2, 7, 43, 11, 30, 36, 25, 29, 53, 57, 51, 60, 32, 44, 28, 26, 23, 20, 41, 9, 6, 14, 49, 13, 4, 19, 52, 3, 21, 42, 33, 22, 45, 15, 31, 46, 58, 56, 1, 47, 18, 40, 8, 12, 16, 17, 38, 34, 59, 61, 37, 35},
    {11, 43, 39, 10, 16, 18, 48, 7, 29, 14, 13, 38, 6, 60, 58, 55, 49, 52, 51, 15, 31, 24, 34, 19, 3, 17, 25, 36, 4, 12, 20, 57, 50, 42, 32, 28, 21, 9, 23, 33, 30, 45, 26, 27, 22, 41, 8, 2, 40, 5, 35, 44, 46, 37, 47, 64, 54, 61, 53, 67, 59, 66, 1, 63, 62, 56, 65},
    {3, 18, 6, 16, 12, 17, 25, 15, 2, 9, 24, 31, 27, 19, 32, 30, 14, 11, 8, 34, 37, 43, 50, 56, 21, 46, 54, 47, 26, 10, 23, 35, 38, 42, 33, 13, 20, 4, 36, 29, 22, 5, 7, 48, 39, 44, 28, 40, 57, 41, 55, 62, 58, 53, 49, 59, 51, 52, 45, 70, 65, 67, 60, 63, 64, 69, 61, 71, 66, 1, 68},
    {11, 13, 6, 23, 47, 16, 57, 51, 31, 54, 15, 45, 35, 17, 3, 43, 46, 34, 2, 62, 29, 4, 37, 21, 52, 56, 60, 39, 14, 38, 24, 8, 10, 19, 30, 40, 22, 49, 5, 28, 48, 41, 12, 58, 61, 25, 55, 33, 63, 44, 26, 7, 36, 9, 20, 59, 1, 71, 64, 73, 67, 53, 42, 68, 32, 50, 18, 72, 66, 69, 65, 27, 70},
    {4, 17, 7, 14, 13, 15, 16, 28, 20, 36, 5, 25, 30, 9, 11, 2, 3, 31, 26, 6, 18, 32, 19, 34, 27, 41, 38, 35, 39, 33, 37, 45, 46, 51, 47, 44, 22, 12, 23, 21, 29, 10, 24, 8, 40, 43, 42, 53, 61, 68, 60, 57, 56, 58, 48, 52, 55, 50, 49, 54, 59, 75, 67, 79, 66, 1, 76, 64, 62, 71, 65, 63, 74, 78, 77, 72, 70, 69, 73},
    {8, 52, 18, 19, 25, 62, 34, 49, 43, 27, 22, 66, 40, 17, 51, 41, 55, 24, 42, 16, 7, 5, 36, 9, 35, 50, 30, 63, 69, 32, 12, 47, 78, 83, 45, 54, 64, 3, 10, 59, 48, 13, 68, 75, 82, 80, 72, 76, 29, 31, 2, 26, 4, 37, 33, 53, 46, 44, 21, 38, 74, 70, 11, 65, 15, 20, 58, 56, 23, 39, 57, 6, 28, 14, 67, 71, 61, 60, 77, 73, 1, 79, 81},
    {10, 31, 56, 51, 30, 73, 25, 32, 8, 27, 34, 57, 20, 45, 50, 23, 6, 39, 15, 7, 47, 53, 49, 13, 44, 24, 41, 48, 46, 40, 17, 2, 16, 36, 58, 43, 18, 71, 66, 3, 9, 74, 79, 38, 42, 33, 14, 35, 5, 59, 11, 54, 65, 64, 29, 28, 19, 4, 26, 69, 60, 37, 1, 88, 22, 55, 52, 62, 85, 83, 76, 77, 72, 70, 81, 87, 84, 80, 12, 75, 67, 61, 63, 21, 68, 78, 89, 86, 82},
    {42, 3, 39, 10, 12, 29, 20, 64, 60, 68, 65, 59, 61, 66, 57, 58, 56, 78, 70, 74, 67, 71, 54, 55, 53, 62, 40, 52, 35, 45, 32, 25, 37, 26, 2, 77, 80, 82, 72, 79, 73, 13, 6, 27, 5, 36, 4, 44, 47, 41, 22, 18, 33, 11, 48, 51, 14, 21, 24, 46, 31, 63, 49, 16, 43, 9, 50, 34, 30, 19, 38, 7, 8, 23, 15, 17, 28, 83, 76, 86, 69, 75, 89, 81, 97, 85, 92, 93, 96, 87, 90, 91, 94, 1, 84, 88, 95},
    {44, 40, 1, 35, 43, 36, 31, 29, 32, 39, 37, 41, 42, 38, 34, 33, 6, 8, 18, 7, 28, 3, 4, 19, 5, 24, 22, 10, 14, 26, 30, 25, 9, 2, 17, 12, 13, 16, 21, 27, 15, 23, 20, 11},
    {16, 26, 18, 19, 20, 17, 45, 2, 40, 1, 35, 43, 22, 5, 24, 11, 4, 21, 12, 15, 23, 30, 14, 9, 13, 3, 10, 8, 6, 33, 34, 38, 42, 41, 37, 39, 32, 29, 31, 36, 44, 27, 28, 7, 25},
    {16, 22, 43, 38, 18, 14, 34, 2, 46, 21, 31, 33, 3, 30, 8, 28, 26, 12, 4, 19, 9, 13, 5, 15, 17, 11, 25, 6, 45, 29, 20, 36, 23, 7, 44, 40, 1, 35, 42, 41, 37, 39, 32, 24, 27, 10},
    {4, 12, 19, 2, 26, 31, 22, 28, 25, 11, 5, 23, 38, 15, 21, 42, 32, 10, 33, 46, 43, 36, 29, 47, 37, 45, 39, 1, 41, 24, 40, 8, 18, 3, 7, 6, 9, 14, 17, 13, 44, 48, 16, 30, 34, 27, 35, 20},
    {12, 6, 4, 2, 40, 35, 8, 7, 49, 24, 26, 18, 25, 11, 17, 32, 10, 9, 3, 13, 38, 37, 47, 29, 31, 28, 14, 21, 15, 33, 5, 23, 16, 20, 46, 43, 45, 39, 42, 22, 44, 48, 19, 36, 1, 41, 30, 34, 27},
    {5, 24, 7, 28, 3, 19, 4, 18, 8, 6, 33, 34, 38, 42, 41, 37, 39, 32, 29, 31, 36, 43, 35, 44, 22, 15, 23, 20, 12, 2, 17, 47, 49, 13, 16, 21, 27, 10, 14, 26, 30, 25, 9, 11, 40, 50, 45, 1, 46, 48},
    {16, 4, 15, 39, 45, 33, 26, 30, 25, 8, 42, 32, 21, 23, 27, 10, 29, 47, 37, 38, 36, 43, 14, 13, 40, 19, 7, 12, 17, 31, 34, 6, 18, 11, 3, 20, 51, 41, 24, 5, 44, 50, 49, 46, 35, 2, 9, 22, 28, 1, 48},
    {16, 4, 15, 39, 45, 33, 26, 30, 25, 8, 42, 32, 21, 23, 27, 10, 29, 47, 37, 38, 36, 43, 14, 13, 40, 19, 7, 12, 17, 31, 34, 6, 18, 11, 3, 20, 51, 41, 24, 5, 44, 50, 49, 46, 35, 2, 9, 22, 28, 52, 48, 1},
    {54, 47, 48, 46, 45, 50, 52, 1, 53, 42, 51, 36, 37, 35, 43, 49, 39, 44, 38, 40, 31, 30, 41, 29, 33, 32, 25, 23, 34, 28, 18, 27, 20, 24, 26, 10, 21, 7, 4, 11, 5, 6, 3, 16, 13, 17, 15, 22, 2, 9, 19, 14, 8, 12},
    {4, 35, 19, 27, 32, 42, 9, 50, 51, 36, 43, 49, 52, 53, 1, 55, 44, 40, 26, 39, 45, 25, 2, 6, 30, 10, 5, 34, 23, 8, 16, 21, 14, 17, 46, 37, 47, 12, 28, 22, 38, 13, 18, 15, 7, 3, 11, 29, 31, 33, 54, 41, 24, 20, 48},
    {53, 50, 48, 55, 56, 51, 44, 40, 39, 45, 37, 47, 29, 31, 33, 10, 32, 42, 11, 6, 19, 27, 34, 35, 46, 43, 36, 54, 41, 2, 16, 4, 18, 14, 21, 15, 20, 25, 28, 5, 7, 30, 38, 26, 23, 9, 17, 3, 24, 22, 12, 8, 13, 49, 52, 1},
    {25, 21, 34, 38, 2, 46, 54, 36, 24, 33, 20, 50, 40, 22, 7, 49, 13, 12, 23, 10, 4, 30, 41, 14, 39, 44, 48, 32, 3, 53, 57, 1, 42, 5, 29, 28, 56, 47, 27, 6, 8, 45, 35, 37, 18, 11, 9, 52, 55, 17, 26, 16, 19, 43, 31, 15, 51},
    {9, 25, 49, 51, 58, 11, 20, 4, 44, 6, 3, 31, 26, 27, 7, 22, 48, 55, 17, 1, 57, 53, 46, 54, 36, 56, 47, 52, 21, 38, 34, 45, 23, 12, 42, 5, 19, 43, 30, 41, 14, 33, 24, 15, 16, 10, 50, 40, 8, 13, 18, 32, 39, 29, 37, 35, 28, 2},
    {16, 7, 25, 24, 9, 27, 3, 42, 39, 32, 29, 31, 36, 43, 23, 18, 4, 2, 20, 14, 45, 50, 40, 15, 22, 11, 26, 21, 13, 28, 12, 49, 47, 37, 41, 30, 17, 6, 8, 5, 44, 35, 38, 34, 33, 10, 19, 1, 46, 48},
    {29, 13, 45, 59, 65, 56, 6, 33, 36, 22, 51, 9, 35, 19, 12, 62, 39, 21, 10, 40, 53, 63, 54, 32, 66, 64, 49, 55, 17, 26, 2, 46, 7, 42, 8, 52, 43, 34, 23, 50, 57, 14, 28, 69, 18, 48, 20, 31, 30, 67, 5, 4, 61, 58, 16, 47, 60, 41, 25, 75, 74, 38, 3, 72, 70, 24, 68, 27, 11, 73, 76, 15, 37, 44, 78, 71, 88, 80, 84, 77, 86, 83, 81, 82, 87, 79, 89, 1, 85},
    {20, 24, 7, 25, 40, 26, 39, 28, 19, 21, 18, 44, 30, 5, 46, 3, 10, 33, 22, 4, 8, 38, 14, 15, 12, 61, 58, 35, 41, 32, 11, 45, 34, 17, 36, 42, 49, 47, 52, 43, 2, 27, 16, 23, 13, 62, 1, 71, 64, 56, 6, 57, 48, 37, 9, 63, 31, 50, 60, 55, 59, 53, 68, 66, 73, 67, 69, 72, 54, 65, 51, 29, 70},
    {5, 34, 6, 36, 31, 33, 18, 19, 24, 27, 4, 37, 43, 50, 56, 9, 32, 17, 25, 26, 30, 2, 15, 28, 13, 46, 54, 47, 8, 20, 3, 16, 12, 7, 10, 14, 21, 11, 42, 38, 35, 23, 22, 48, 39, 44, 29, 40, 57, 41, 55, 62, 58, 53, 49, 59, 51, 52, 45, 70, 65, 67, 60, 63, 64, 69, 61, 71, 66, 1, 68},
    {4, 54, 7, 25, 28, 17, 35, 42, 15, 31, 46, 51, 1, 56, 58, 21, 47, 2, 37, 9, 3, 12, 49, 43, 19, 50, 36, 30, 8, 38, 23, 33, 13, 24, 20, 41, 16, 27, 45, 39, 11, 6, 52, 14, 29, 34, 10, 55, 22, 40, 44, 60, 32, 48, 18, 5, 59, 26, 61, 57, 53},
    {12, 28, 13, 21, 26, 11, 15, 22, 2, 4, 20, 18, 23, 9, 24, 7, 27, 3, 16, 14, 25, 5, 8, 6, 17, 30, 19, 10, 33, 34, 38, 42, 41, 37, 39, 32, 29, 31, 36, 43, 35, 1, 40},
    {3, 4, 10, 20, 7, 21, 19, 15, 14, 8, 16, 13, 5, 2, 9, 12, 18, 17, 1, 11, 6},
    {2, 8, 11, 6, 19, 17, 13, 7, 18, 3, 9, 20, 15, 1, 12, 4, 10, 14, 5, 16},
    {12, 15, 11, 1, 10, 17, 19, 2, 5, 8, 9, 4, 18, 13, 16, 7, 3, 14, 6},
    {6, 14, 9, 2, 15, 8, 1, 3, 4, 12, 18, 5, 10, 13, 16, 17, 11, 7},
    {8, 15, 17, 13, 9, 4, 6, 3, 2, 12, 16, 14, 11, 5, 10, 1, 7},
    {9, 12, 6, 7, 2, 14, 8, 1, 11, 13, 5, 4, 15, 16, 10, 3},
    {2, 9, 4, 11, 7, 1, 13, 5, 3, 14, 12, 15, 8, 10, 6},
    {2, 4, 9, 3, 11, 1, 8, 13, 6, 5, 10, 14, 12, 7},
    {2, 6, 1, 10, 11, 8, 12, 3, 4, 7, 9, 5},
    {5, 9, 1, 8, 6, 2, 10, 4, 7, 3},
    {6, 1, 5, 9, 7, 2, 8, 3, 4},
    {6, 1, 5, 7, 8, 3, 2, 4},
    {3, 1, 4, 6, 7, 5, 2},
    {3, 6, 5, 1, 4, 2},
    {2, 4, 1, 3},
    {16, 14, 6, 43, 19, 21, 32, 42, 11, 13, 18, 8, 40, 51, 41, 24, 37, 47, 23, 27, 10, 33, 45, 20, 5, 44, 50, 49, 46, 35, 2, 9, 22, 28, 1, 48, 52, 36, 38, 3, 4, 17, 12, 7, 26, 39, 15, 29, 31, 25, 30, 34},
    {53, 50, 48, 55, 1, 51, 44, 40, 39, 45, 37, 47, 29, 31, 33, 10, 32, 42, 11, 6, 19, 27, 34, 35, 46, 43, 36, 54, 41, 2, 16, 4, 18, 14, 21, 15, 20, 25, 28, 5, 7, 30, 38, 26, 23, 9, 17, 3, 24, 22, 12, 8, 13, 49, 52},
    {8, 15, 11, 26, 21, 17, 23, 18, 6, 3, 27, 9, 24, 12, 31, 36, 43, 7, 5, 16, 30, 13, 37, 41, 45, 50, 40, 49, 47, 28, 20, 29, 32, 39, 42, 4, 22, 2, 14, 25, 44, 35, 38, 34, 33, 10, 19, 1, 46, 48},
    {23, 29, 32, 39, 7, 49, 47, 15, 26, 22, 16, 4, 20, 18, 5, 6, 24, 37, 41, 40, 50, 45, 12, 27, 2, 3, 25, 11, 21, 31, 36, 43, 17, 30, 8, 14, 13, 9, 28, 42, 44, 35, 38, 34, 33, 10, 19, 1, 46, 48},
    };
    return seeds;
}

struct RecordSettings {
    int beam_percent = -1, forward_percent = -1, fixed_weight = -1;
    bool forward_bound = false;
    bool all_fixed_points = false, history_beam = false;
    std::string cut_policy = "global";
};

struct CutIncumbent {
    Count cut;
    Result start, best;
    Count visits = 0, subrecord_parent_uses = 0;
};

class Solver {
public:
    RecordSettings tuning;
    int n;
    std::mt19937_64 rng;
    fs::path checkpoint;
    Result best;
    std::vector<CutIncumbent> cuts;
    Count budget = 0;
    bool exact = false;
    bool diverse_beam = false;
    bool compact_forward = false;
    bool round_checkpoint = false;
    Count beam_extra_depth = std::numeric_limits<Count>::max();
    Benchmark* benchmark = nullptr;

    Solver(int size, Count seed, fs::path save) : n(size), rng(seed), checkpoint(std::move(save)) {}
    int index(int size) { return std::uniform_int_distribution<int>(0, size - 1)(rng); }
    void offer(const Deck& p, Count length) {
        if (!best.deck.empty() && length <= best.length) return;
        if (benchmark) {
            // Verify before adoption so an interrupted replay cannot replace the incumbent.
            validate(p, n);
            Result verified{p, length};
            Deck state = p;
            Count steps = 0;
            while (state.front() != 1) {
                if (steps % 64 == 0) check_deadline();
                flip(state, state.front());
                ++steps;
            }
            if (steps != length) throw std::logic_error("score verification failed");
            const auto now = benchmark->check_time();
            best = std::move(verified);
            benchmark->history.push_back({benchmark->elapsed(now), benchmark->generated_nodes, length});
            return;
        }
        best = {p, length};
        if (!round_checkpoint) flush_best();
    }
    void flush_best() {
        if (benchmark) return;
        if (best.deck.empty() || best.length == saved_length) return;
        validate(best.deck, n);
        if (score(best.deck) != best.length) throw std::logic_error("score verification failed");
        if (!checkpoint.empty()) {
            auto temp = checkpoint;
            temp += ".tmp";
            std::ofstream out(temp);
            out.exceptions(std::ios::badbit | std::ios::failbit);
            write_deck(out, best.deck);
            out.close();
            fs::rename(temp, checkpoint);
        }
        saved_length = best.length;
        std::cerr << "best = " << best.length << '\n';
    }

    // Between two flips longer than n, the top n positions form a closed deck.
    // Preserve every label read during that interval; its other slots can be
    // filled with the unused labels of 1..n in any order.
    Deck project(Deck large) {
        Deck start, best_start;
        std::vector<bool> used(n + 1), best_used;
        Count length = 0, longest = 0;
        while (true) {
            int k = large.front();
            if (k == 1 || k > n) {
                if (length > longest) {
                    longest = length;
                    best_start = start;
                    best_used = used;
                }
                if (k == 1) break;
                length = 0;
            } else {
                if (length == 0) {
                    start.assign(large.begin(), large.begin() + n);
                    std::fill(used.begin(), used.end(), false);
                }
                used[k] = true;
                ++length;
            }
            flip(large, k);
        }
        if (best_start.empty()) return {};
        Deck free;
        for (int k = 1; k <= n; ++k) if (!best_used[k]) free.push_back(k);
        std::shuffle(free.begin(), free.end(), rng);
        for (int& k : best_start) if (k > n || !best_used[k]) {
            k = free.back();
            free.pop_back();
        }
        return best_start;
    }

    // Blank cards carry the negative of their original 1-based index. Assign only
    // when a blank reaches the top; all completions share the preceding moves.
    // 1 may always be deferred: choosing any remaining k > 1 adds at least a move.
    Result forward(const Deck& parent, int keep, Count* fixed_steps = nullptr) {
        if (compact_forward) return forward_with_cards<std::int16_t>(parent, keep, fixed_steps);
        return forward_with_cards<int>(parent, keep, fixed_steps);
    }

    template<class Card>
    Result forward_with_cards(const Deck& parent, int keep, Count* fixed_steps) {
        std::vector<Card> p(n);
        Deck initial(n, 0), free;
        std::vector<bool> fixed(n + 1);
        for (int i = 0; i < n; ++i) p[i] = -i - 1;
        Count steps = 0;
        while (true) {
            if (p.front() < 0) {
                int pos = -1 - p.front();
                if (keep == 0 || parent[pos] == 1) break;
                initial[pos] = p.front() = parent[pos];
                fixed[parent[pos]] = true;
                --keep;
            }
            if (benchmark) benchmark->forced_flip();
            std::reverse(p.begin(), p.begin() + p.front());
            ++steps;
        }
        if (fixed_steps) *fixed_steps = steps;
        for (int k = 2; k <= n; ++k) if (!fixed[k]) free.push_back(k);
        Result result;
#if defined(__GNUC__) || defined(__clang__)
        if (exact && n <= 63) {
            SmallDeck packed{};
            std::copy(p.begin(), p.end(), packed.begin());
            std::uint64_t mask = 0;
            for (int k : free) mask |= std::uint64_t{1} << k;
            exact_small(packed, initial, mask, steps, result);
            return result;
        }
#endif
        if (tuning.forward_bound && benchmark) benchmark->generate(); // root may prune immediately
        // Each depth owns its scratch space throughout this search.
        std::vector<std::vector<Card>> buffers(free.size());
        forward_dfs(p, initial, free, steps, result, buffers);
        return result;
    }

    // Explore legal predecessors of a chosen point on the trajectory. Values
    // never read in the retained suffix can be reassigned. A predecessor using
    // k exists exactly when position k can contain k before the backward flip.
    Result backward(const Deck& start, Count cut, bool exhaustive = false) {
        Deck p = start;
        for (Count i = 0; i < cut; ++i) {
            if (benchmark) benchmark->forced_flip();
            flip(p, p.front());
        }
        std::vector<std::uint8_t> fixed(n + 1);
        fixed[1] = true;
        const auto& trace = suffix_trace(start, p, cut);
        const Count suffix = trace.end - cut;
        for (int k = 2; k <= n; ++k) fixed[k] = trace.last_use[k] > cut;
        for (int& x : p) if (!fixed[x]) x = 0;
        struct Frame { Deck moves; size_t next; int entered; bool assigned; int active; };
        std::vector<Frame> stack;
        Result result;
        auto legal = [&](int k) { return p[k - 1] == k || (p[k - 1] == 0 && !fixed[k]); };
        auto frame = [&](int entered, bool assigned, Count length, int active) {
            Deck choices;
            while (active > 1 && !legal(active)) --active;
            // Heuristic callers can use a local winner as the next starting
            // point even when it falls short of the global record.
            const Count incumbent = exhaustive ? best.length : result.length;
            if (active == 1 || prune_reverse(p, active, length, incumbent, [&](int k) { return !fixed[k]; }))
                return Frame{std::move(choices), 0, entered, assigned, active};
            if (benchmark) ++benchmark->expanded_nodes;
            for (int k = 2; k <= active; ++k)
                if (legal(k)) choices.push_back(k);
            if (!exhaustive) {
                std::shuffle(choices.begin(), choices.end(), rng);
                if (choices.size() > 1 && index(3) != 0) {
                    auto smallest = std::min_element(choices.begin(), choices.end());
                    std::iter_swap(smallest, choices.begin());
                }
            }
            return Frame{std::move(choices), 0, entered, assigned, active};
        };
        stack.push_back(frame(0, false, suffix, n));
        while (!stack.empty() && (exhaustive || budget) && !interrupted) {
            check_deadline();
            Frame& f = stack.back();
            if (f.next == f.moves.size()) {
                if (f.entered) {
                    flip(p, f.entered);
                    if (f.assigned) { fixed[f.entered] = false; p[f.entered-1] = 0; }
                }
                stack.pop_back();
                continue;
            }
            if (benchmark) benchmark->generate();
            int k = f.moves[f.next++];
            bool assign = p[k-1] == 0;
            if (assign) { p[k-1] = k; fixed[k] = true; }
            flip(p, k);
            if (!exhaustive) --budget;
            Count length = suffix + stack.size();
            if (result.deck.empty() || length > result.length) {
                Deck complete = p;
                int v = 1;
                for (int& x : complete) if (x == 0) {
                    while (fixed[v]) ++v;
                    x = v++;
                }
                result = {std::move(complete), length};
                offer(result.deck, length);
            }
            if (benchmark) benchmark->check_nodes();
            stack.push_back(frame(k, assign, length, f.active));
        }
        return result;
    }

    // Explore many predecessors at the same depth. The reference history is
    // injected at every layer, so later pruning cannot discard every route
    // that follows the parent's long, already verified suffix.
    void reverse_beam(const Result& parent, Count cut, std::size_t width, Result* local = nullptr) {
        const Result& incumbent = local ? *local : best;
        struct Node { Deck cards; std::int64_t rank; int largest; };
        struct Hash {
            std::size_t operator()(const Deck& p) const noexcept {
                std::size_t h = 0;
                for (int v : p) h = h * 1000003u + static_cast<unsigned>(v + 1);
                return h;
            }
        };
        Deck reference = parent.deck;
        Deck moves;
        for (Count i = 0; i < cut; ++i) {
            if (benchmark) benchmark->forced_flip();
            moves.push_back(reference.front());
            flip(reference, reference.front());
        }
        const Count suffix = parent.length - cut;
        const int weight = 5 + index(46), noise = 50 + index(800);
        std::vector<Node> layer{{reference, 0, n}};
        for (Count depth = 1; !interrupted && (!layer.empty() || depth <= cut) &&
             (depth <= cut || depth - cut <= beam_extra_depth); ++depth) {
            check_deadline();
            if (depth > 1 && depth <= cut) layer.push_back({reference, 0, n});
            if (depth <= cut) {
                if (benchmark) benchmark->forced_flip();
                flip(reference, moves[cut - depth]);
            }
            std::unordered_set<Deck, Hash> seen;
            std::vector<Node> next;
            for (const Node& parent_node : layer) {
                if (interrupted) return;
                check_deadline();
                if (benchmark) ++benchmark->expanded_nodes;
                for (int k = 2; k <= parent_node.largest; ++k) {
                    if (parent_node.cards[k - 1] != k) continue;
                    if (benchmark) benchmark->generate();
                    Deck q = parent_node.cards;
                    flip(q, k);
                    offer_reverse(q, suffix + depth, local);
                    if (benchmark) benchmark->check_nodes();

                    // No later reverse move can touch positions beyond the
                    // largest current fixed point. Values above it are also
                    // interchangeable for the rest of this reverse search.
                    int largest = parent_node.largest;
                    while (largest > 1 && q[largest - 1] != largest) --largest;
                    if (largest == 1 ||
                        prune_reverse(q, largest, suffix + depth, incumbent.length, [](int) { return false; })) continue;
                    Deck key(q.begin(), q.begin() + largest);
                    int fixed = 0, opposite = 0;
                    for (int i = 0; i < largest; ++i) {
                        if (key[i] > largest) key[i] = 0;
                        if (i > 0 && q[i] == i + 1) ++fixed;
                        if (q[i] == largest - i) ++opposite;
                    }
                    if (!seen.insert(std::move(key)).second) {
                        if (benchmark) ++benchmark->duplicate_nodes;
                        continue;
                    }
                    auto rank = std::int64_t(weight) * largest + (tuning.fixed_weight < 0 ? 105 : tuning.fixed_weight) * fixed
                              + 20LL * opposite + index(noise);
                    next.push_back({std::move(q), rank, largest});
                }
            }
            retain_beam(next, width);
            layer.swap(next);
        }
    }

    // A suffix reads only some of the card labels. Leave every other label
    // unassigned until a backward move needs it at its matching position.
    // The same symbolic state represents every completion of its zero slots.
    // The optional layer observer lets the research replay follow a known path.
    template<class Observe = std::nullptr_t>
    void wildcard_beam(const Result& parent, Count cut, std::size_t width, Observe observe = nullptr,
                       Result* local = nullptr) {
        const Result& incumbent = local ? *local : best;
        using Mask = std::uint64_t;
        struct Node {
            std::array<unsigned char, 64> cards{};
            Mask free = 0;
            Mask choices = 0;
            int largest = 1;
            int rank = 0;
        };
        const auto bit = [](int k) { return Mask{1} << (k - 1); };
        Deck pivot = parent.deck, moves;
        for (Count i = 0; i < cut; ++i) {
            if (benchmark) benchmark->forced_flip();
            moves.push_back(pivot[0]);
            flip(pivot, pivot[0]);
        }
        Mask available = 0;
        const auto& trace = suffix_trace(parent.deck, pivot, cut);
        // 1 terminates the protected suffix and is always assigned.
        for (int k = 2; k <= n; ++k)
            if (trace.last_use[k] <= cut) available |= bit(k);
        Node reference;
        reference.free = available;
        for (int i = 0; i < n; ++i)
            if (!(available & bit(pivot[i]))) reference.cards[i] = static_cast<unsigned char>(pivot[i]);
        auto undo = [&](Node& node, int k) {
            if (node.cards[k - 1] == 0) {
                node.cards[k - 1] = static_cast<unsigned char>(k);
                node.free &= ~bit(k);
            }
            std::reverse(node.cards.begin(), node.cards.begin() + k);
        };
        auto allowed = [&](const Node& node, int k) {
            int v = node.cards[k - 1];
            return v == k || (v == 0 && (node.free & bit(k)));
        };
        auto update_reference_choices = [&](Node& node) {
            node.choices = 0;
            node.largest = 1;
            for (int k = 2; k <= n; ++k) {
                if (allowed(node, k)) {
                    node.choices |= bit(k);
                    node.largest = k;
                }
            }
        };
        update_reference_choices(reference);
        const int weight = 8 + index(28), noise = 80 + index(450);
        std::vector<Node> layer{reference};
        for (Count depth = 1; !interrupted && (!layer.empty() || depth <= cut) &&
             (depth <= cut || depth - cut <= beam_extra_depth); ++depth) {
            check_deadline();
            if (depth > 1 && depth <= cut) layer.push_back(reference);
            if (depth <= cut) {
                if (benchmark) benchmark->forced_flip();
                undo(reference, moves[cut - depth]);
                update_reference_choices(reference);
            }
            std::vector<Node> next;
            std::unordered_set<std::string> seen;
            const auto steps = parent.length - cut + depth;
            for (const auto& node : layer) {
                check_deadline();
                if (benchmark) ++benchmark->expanded_nodes;
                for (Mask choices = node.choices; choices; choices &= choices - 1) {
#if defined(__GNUC__) || defined(__clang__)
                    const int k = __builtin_ctzll(choices) + 1;
#else
                    int k = 2;
                    while (!(choices & bit(k))) ++k;
#endif
                    if (benchmark) benchmark->generate();
                    Node child = node;
                    undo(child, k);
                    if (steps > incumbent.length) {
                        Deck full(child.cards.begin(), child.cards.begin() + n);
                        int unused = 1;
                        for (int& v : full) if (v == 0) {
                            while (!(child.free & bit(unused))) ++unused;
                            v = unused++;
                        }
                        offer_reverse(full, steps, local);
                    }
                    if (benchmark) benchmark->check_nodes();
                    // Positions above the largest allowed move stay untouched;
                    // the set of unassigned labels can only shrink.
                    int m = node.largest;
                    while (m > 1 && !allowed(child, m)) --m;
                    if (m == 1 ||
                        prune_reverse(child.cards, m, steps, incumbent.length,
                                      [&](int k) { return child.free & bit(k); })) continue;
                    // Slots beyond m can never move. Inside it, known labels
                    // above m are equivalent blockers, distinct from blank 0.
                    const Mask active_free = child.free & ((Mask{1} << m) - 1);
                    std::string key(sizeof(active_free) + m, '\0');
                    std::memcpy(key.data(), &active_free, sizeof(active_free));
                    int fixed = 0, diagonal = 0, options = 0;
                    Mask next_choices = 0;
                    for (int i = 0; i < m; ++i) {
                        int v = child.cards[i];
                        key[sizeof(active_free) + i] = static_cast<char>(v > m ? 64 : v);
                        const bool is_fixed = i > 0 && v == i + 1;
                        const bool can_assign = i > 0 && v == 0 && (active_free & bit(i + 1));
                        fixed += is_fixed;
                        diagonal += v == m - i;
                        options += can_assign;
                        if (is_fixed || can_assign) next_choices |= bit(i + 1);
                    }
                    if (!seen.insert(std::move(key)).second) {
                        if (benchmark) ++benchmark->duplicate_nodes;
                        continue;
                    }
                    child.choices = next_choices;
                    child.largest = m;
                    child.rank = weight * m + (tuning.fixed_weight < 0 ? 102 : tuning.fixed_weight) * fixed + 21 * diagonal + 52 * options + index(noise);
                    next.push_back(child);
                }
                if (interrupted) return;
            }
            retain_beam(next, width);
            if constexpr (!std::is_same_v<Observe, std::nullptr_t>) {
                if (!observe(depth, next)) return;
            }
            layer.swap(next);
        }
    }

    // A transposition cannot affect flips until one of the exchanged labels
    // reaches the front. Look for long intervals between two such events.
    void interval_swaps(const Result& parent, std::size_t width) {
        const auto length = parent.length;
        if (length > 16000) {
            std::cerr << "interval swaps skipped: reference exceeds 16000 moves\n";
            return;
        }
        std::vector<Deck> states{parent.deck};
        for (Count t = 0; t < length; ++t) {
            Deck q = states.back();
            flip(q, q.front());
            states.push_back(std::move(q));
        }
        std::vector<Count> begin(n + 1, 0);
        std::vector<Result> seeds;
        const Count threshold = parent.length / 3;
        for (Count end = 0; end <= length && !interrupted; ++end) {
            const auto& last = states[end];
            int a = last[0];
            for (int b = 1; b <= n; ++b) {
                if (a == b) continue;
                const auto start = std::max(begin[a], begin[b]);
                if (end - start < threshold) continue;
                Deck suffix = last;
                std::iter_swap(suffix.begin(), std::find(suffix.begin(), suffix.end(), b));
                const Count value = end - start + score(suffix);
                if (value + 300 < best.length) continue;
                Deck init = states[start];
                std::iter_swap(std::find(init.begin(), init.end(), a), std::find(init.begin(), init.end(), b));
                offer(init, value);
                seeds.push_back({std::move(init), value});
            }
            begin[a] = end + 1;
        }
        std::sort(seeds.begin(), seeds.end(), [](const Result& a, const Result& b) {
            if (a.length != b.length) return a.length > b.length;
            return a.deck < b.deck;
        });
        std::size_t kept = 0;
        std::set<Deck> seen;
        for (auto& candidate : seeds) {
            if (interrupted || kept >= 48) break;
            auto marker = candidate.deck;
            for (int t = 0; t < 40 && marker[0] != 1; ++t) flip(marker, marker[0]);
            if (!seen.insert(std::move(marker)).second) continue;
            ++kept;
            for (Count pivot : {0u, 21u, 88u, 233u}) {
                auto cut = std::min(candidate.length, pivot);
                if (n <= 63) wildcard_beam(candidate, cut, width);
                else reverse_beam(candidate, cut, width);
            }
        }
    }

    void initialize_cuts(Count pivot_limit) {
        const Count limit = std::min(best.length, pivot_limit);
        if (limit == 0) {
            cuts.push_back({0, best, best});
            return;
        }
        const Count count = std::min<Count>(8, limit);
        Count lower = 0, t = 0;
        Deck state = best.deck;
        for (Count i = 0; i < count; ++i) {
            const Count upper = lower + limit / count + (i < limit % count);
            const Count cut = std::uniform_int_distribution<Count>(lower + 1, upper)(rng);
            while (t < cut) {
                if (interrupted) return;
                if (benchmark) benchmark->forced_flip();
                flip(state, state.front());
                ++t;
            }
            Result start{state, best.length - cut};
            cuts.push_back({cut, start, start});
            lower = upper;
        }
    }

    // Choose a concrete fixed point on the parent's trajectory. Reversing
    // there produces a new predecessor with exactly the same remaining run.
    void fixed_point_beam(const Result& parent, Count horizon, std::size_t width, Result* local = nullptr) {
        Deck state = parent.deck;
        Result anchor;
        Count seen = 0;
        int previous = 1;
        const int low = tuning.all_fixed_points ? 2 : std::max(2, n - n / 3);
        for (Count cut = 0; cut <= horizon && !interrupted; ++cut) {
            check_deadline();
            for (int k = low; k <= n; ++k) {
                if (state[k - 1] != k || k == previous) continue;
                // Reservoir sampling over (cut,k), excluding the old prefix.
                if (std::uniform_int_distribution<Count>(1, ++seen)(rng) == 1) {
                    anchor = {state, parent.length - cut + 1};
                    flip(anchor.deck, k);
                }
            }
            if (cut == horizon) break;
            previous = state.front();
            if (benchmark) benchmark->forced_flip();
            flip(state, previous);
        }
        if (interrupted) return;
        if (benchmark) benchmark->generate();
        if (anchor.deck.empty()) anchor = parent;
        else offer_reverse(anchor.deck, anchor.length, local);
        if (n <= 63) wildcard_beam(anchor, 0, width, nullptr, local);
        else reverse_beam(anchor, 0, width, local);
    }

    void print_bound_stats(std::ostream& stream) const {
        stream << "reverse bounds: size=" << size_prunes << " labels=" << label_prunes
               << " exact=" << depth_prunes << " memo hits=" << memo_hits
               << " memo states=" << depth_cache.size() << '\n';
    }

    void write_metrics(std::ostream& out, Count seed, Count beam_width, Count pivot_limit, Count round_nodes,
                       const std::string& algorithm) const {
        benchmark->write(out, n, seed, best.length, size_prunes, label_prunes, depth_prunes, memo_hits, depth_cache.size());
        if (tuning.cut_policy != "global") {
            out << ",\n  \"cuts\": [";
            for (std::size_t i = 0; i < cuts.size(); ++i) {
                const auto& cut = cuts[i];
                out << (i ? ", " : "") << "{\"cut\": " << cut.cut << ", \"start_score\": " << cut.start.length
                    << ", \"best_score\": " << cut.best.length << ", \"visits\": " << cut.visits
                    << ", \"subrecord_parent_uses\": " << cut.subrecord_parent_uses << ", \"best_permutation\": [";
                for (int j = 0; j < n; ++j) out << (j ? ", " : "") << cut.best.deck[j];
                out << "]}";
            }
            out << "]";
        }
        write_benchmark_config(out, algorithm, beam_width, pivot_limit, beam_extra_depth, round_nodes,
                               diverse_beam, compact_forward, benchmark->record_start, tuning.beam_percent,
                               tuning.forward_percent, tuning.fixed_weight, tuning.forward_bound,
                               tuning.all_fixed_points, tuning.history_beam, tuning.cut_policy);
    }

private:
    void offer_reverse(const Deck& deck, Count length, Result* local) {
        offer(deck, length);
        if (local && length > local->length) *local = {deck, length};
    }

    void check_deadline() const {
        if (!benchmark) return;
        if (interrupted) throw Benchmark::Stop{"interrupted", Benchmark::Clock::now()};
        if (benchmark->time_limit_ms) benchmark->check_time();
    }
    static constexpr int exact_depth_limit = 9;
    using ReversePrefix = std::array<std::uint8_t, exact_depth_limit>;
    std::unordered_map<std::uint64_t, std::uint8_t> depth_cache;
    Count size_prunes = 0, label_prunes = 0, depth_prunes = 0, memo_hits = 0;

    int reverse_depth(const ReversePrefix& p, int active, unsigned free) {
        check_deadline();
        auto legal = [&](int k) { return p[k - 1] == k || (p[k - 1] == 0 && (free & (1u << k))); };
        while (active > 1 && !legal(active)) --active;
        if (active == 1) return 0;
        free &= (1u << (active + 1)) - 1;

        // Unassigned slots (0) and blocked cards (1 or > active) differ.
        // Include both the active length and the unused labels in the key.
        std::uint64_t key = static_cast<std::uint64_t>((free << 4) | active) << (4 * exact_depth_limit);
        for (int i = 0; i < active; ++i)
            key |= static_cast<std::uint64_t>(p[i] > active ? 1u : p[i]) << (4 * i);
        if (const auto entry = depth_cache.find(key); entry != depth_cache.end()) {
            ++memo_hits;
            return entry->second;
        }
        if (benchmark) ++benchmark->depth_cache_misses;
        int longest = 0;
        for (int k = 2; k <= active; ++k) {
            if (!legal(k)) continue;
            auto next = p;
            next[k - 1] = k;
            std::reverse(next.begin(), next.begin() + k);
            longest = std::max(longest, 1 + reverse_depth(next, active, free & ~(1u << k)));
        }
        if (depth_cache.size() < (1u << 17)) depth_cache.emplace(key, longest);
        return longest;
    }

    template<class Cards, class IsFree>
    bool prune_reverse(const Cards& p, int active, Count length, Count incumbent, IsFree is_free) {
        if (length >= incumbent) return false;
        const Count gap = incumbent - length;
        if (fits_gap(move_bounds.size(active), gap)) {
            ++size_prunes;
            return true;
        }

        // Positions beyond the largest legal inverse flip cannot change.
        // Inside it, only known labels and a completion of the blank slots
        // can act as flip lengths in the reversed interval.
        const int first_unprunable = active > 21
            ? move_bounds.first_unprunable_label_count(active, gap) : active;
        int labels = 0, blanks = 0;
        for (int i = 0; i < active; ++i) {
            const int card = p[i];
            labels += card > 1 && card <= active;
            blanks += card == 0;
            if (labels >= first_unprunable) return false;
        }
        if (blanks) {
            for (int k = 2; k <= active && blanks; ++k) {
                if (is_free(k)) {
                    ++labels;
                    --blanks;
                }
            }
        }
        if (fits_gap(move_bounds.interval(active, labels), gap)) {
            ++label_prunes;
            return true;
        }
        if (active > exact_depth_limit) return false;
        ReversePrefix prefix{};
        unsigned free = 0;
        for (int i = 0; i < active; ++i)
            prefix[i] = p[i] > active ? 1 : p[i];
        for (int k = 2; k <= active; ++k)
            if (is_free(k)) free |= 1u << k;
        if (static_cast<Count>(reverse_depth(prefix, active, free)) > gap) return false;
        ++depth_prunes;
        return true;
    }

    Count saved_length = std::numeric_limits<Count>::max();

    struct SuffixTrace {
        Deck start;
        std::vector<Count> last_use;
        Count first;
        Count end;
    };
    std::vector<SuffixTrace> traces;

    // A label is read in the protected suffix iff its last use follows cut.
    // Keep four recent parents, extending a trace only for an earlier cut.
    const SuffixTrace& suffix_trace(const Deck& start, const Deck& pivot, Count cut) {
        auto found = std::find_if(traces.begin(), traces.end(),
                                  [&](const SuffixTrace& trace) { return trace.start == start; });
        if (found == traces.end()) {
            if (traces.size() == 4) traces.erase(traces.begin());
            Deck state = pivot;
            std::vector<Count> last_use(n + 1);
            Count step = cut;
            while (state.front() != 1) {
                if (benchmark) benchmark->forced_flip();
                const int k = state.front();
                last_use[k] = ++step;
                flip(state, k);
            }
            traces.push_back({start, std::move(last_use), cut, step});
        } else {
            std::rotate(found, found + 1, traces.end());
            auto& trace = traces.back();
            if (cut < trace.first) {
                Deck state = pivot;
                for (Count step = cut; step < trace.first;) {
                    if (benchmark) benchmark->forced_flip();
                    const int k = state.front();
                    trace.last_use[k] = std::max(trace.last_use[k], ++step);
                    flip(state, k);
                }
                trace.first = cut;
            }
        }
        return traces.back();
    }

    template<class Node>
    void retain_beam(std::vector<Node>& candidates, std::size_t width) const {
        if (candidates.size() <= width) return;
        if (benchmark) benchmark->beam_prunes += candidates.size() - width;
        auto select = [&](auto first, auto middle, auto last) {
            if (benchmark && benchmark->time_limit_ms) {
                unsigned comparisons = 0;
                std::nth_element(first, middle, last, [&](const Node& a, const Node& b) {
                    if ((comparisons++ % 1024) == 0) benchmark->check_time();
                    return a.rank > b.rank;
                });
            } else {
                std::nth_element(first, middle, last, [](const Node& a, const Node& b) { return a.rank > b.rank; });
            }
        };
        const auto reserve = (diverse_beam || tuning.history_beam) ? width / 4 : 0;
        const auto elite = width - reserve;
        select(candidates.begin(), candidates.begin() + elite, candidates.end());
        if (!reserve) {
            candidates.resize(width);
            return;
        }
        if (tuning.history_beam) {
            // After undoing k, the old top (the preceding inverse move) is
            // in slot k. Both moves can thus be read from the resulting deck.
            auto history = [](const Node& node) {
                const int k = node.cards[0];
                return (std::uint64_t{static_cast<unsigned>(node.cards[k - 1])} << 32)
                     | static_cast<unsigned>(k);
            };
            auto first = candidates.begin() + elite;
            std::size_t comparisons = 0;
            std::sort(first, candidates.end(), [&](const Node& a, const Node& b) {
                if ((++comparisons % 1024) == 0) check_deadline();
                return a.rank > b.rank;
            });
            std::unordered_set<std::uint64_t> represented;
            for (auto it = candidates.begin(); it != first; ++it) represented.insert(history(*it));
            auto kept = first;
            for (auto it = first; it != candidates.end() && kept != candidates.begin() + width; ++it) {
                check_deadline();
                if (represented.insert(history(*it)).second) std::iter_swap(kept++, it);
            }
            // If every history already has a representative, fill by rank.
            if (kept != candidates.begin() + width) select(kept, candidates.begin() + width, candidates.end());
            candidates.resize(width);
            return;
        }
        // Keep the best three quarters overall. Split the remaining slots
        // among bands of the largest legal inverse flip.
        std::array<std::vector<Node>, 8> bands;
        for (auto it = candidates.begin() + elite; it != candidates.end(); ++it) {
            check_deadline();
            auto band = static_cast<Count>(it->largest - 1) * bands.size() / n;
            bands[band].push_back(std::move(*it));
        }
        candidates.resize(elite);
        std::size_t occupied = std::count_if(bands.begin(), bands.end(), [](const auto& band) { return !band.empty(); });
        std::vector<Node> remaining;
        for (auto& band : bands) {
            if (band.empty()) continue;
            const auto quota = (width - candidates.size()) / occupied--;
            const auto keep = std::min(quota, band.size());
            if (keep < band.size())
                select(band.begin(), band.begin() + keep, band.end());
            for (std::size_t i = 0; i < band.size(); ++i) {
                check_deadline();
                (i < keep ? candidates : remaining).push_back(std::move(band[i]));
            }
        }
        const auto missing = width - candidates.size();
        if (missing) {
            select(remaining.begin(), remaining.begin() + missing, remaining.end());
            for (std::size_t i = 0; i < missing; ++i) candidates.push_back(std::move(remaining[i]));
        }
    }

#if defined(__GNUC__) || defined(__clang__)
    // A negative byte identifies an unresolved original position. One bit per
    // remaining value makes each exact branch independent without allocation.
    using SmallDeck = std::array<std::int8_t, 64>;
    // If every unassigned label and every reachable known card fit in the
    // first m positions, every completion plays entirely inside that prefix.
    // Use only a proven smaller maximum (OEIS A000375), never a record score.
    bool bounded_prefix(const SmallDeck& cards, std::uint64_t choices, Count steps) const {
        int m = 63 - __builtin_clzll(choices); // choices is nonzero; 1 is also free.
        const int limit = std::min(21, n - 1);
        if (m > limit || !cannot_improve(steps, m, best.length)) return false;
        for (int i = 0; i < m; ++i) {
            m = std::max(m, static_cast<int>(cards[i]));
            if (m > limit) return false;
        }
        return cannot_improve(steps, m, best.length);
    }

    void exact_small(const SmallDeck& cards, Deck& initial, std::uint64_t choices,
                     Count steps, Result& result) {
        if (interrupted) return;
        int pos = -1 - cards[0];
        if (!choices) {
            if (result.deck.empty() || steps > result.length) {
                initial[pos] = 1;
                result = {initial, steps};
                offer(initial, steps);
                initial[pos] = 0;
            }
            return;
        }
        if (bounded_prefix(cards, choices, steps)) return;
        for (auto rest = choices; rest && !interrupted; rest &= rest - 1) {
            const auto bit = rest & -rest;
            const int k = __builtin_ctzll(bit);
            initial[pos] = k;
            auto next = cards;
            next[0] = static_cast<std::int8_t>(k);
            Count length = steps;
            do {
                int left = 0, right = next[0];
                while (right - left >= 8) {
                    // Overlapping end blocks agree on every shared output byte.
                    std::uint64_t a, b;
                    std::memcpy(&a, next.data() + left, 8);
                    std::memcpy(&b, next.data() + right - 8, 8);
                    a = __builtin_bswap64(a);
                    b = __builtin_bswap64(b);
                    std::memcpy(next.data() + right - 8, &a, 8);
                    std::memcpy(next.data() + left, &b, 8);
                    left += 8;
                    right -= 8;
                }
                if (left < right) std::reverse(next.begin() + left, next.begin() + right);
                ++length;
            } while (next[0] > 0);
            exact_small(next, initial, choices ^ bit, length, result);
        }
        initial[pos] = 0;
    }
#endif
    template<class Card>
    void forward_dfs(const std::vector<Card>& p, Deck& initial, Deck& free, Count steps, Result& result,
                     std::vector<std::vector<Card>>& buffers) {
        if (interrupted || (!exact && budget == 0)) return;
        check_deadline();
        if (!exact) --budget;
        if (tuning.forward_bound && prune_forward(p, free, steps, best.length)) {
            if (benchmark) ++benchmark->forward_prunes;
            return;
        }
        const int pos = -1 - p.front();
        if (free.empty()) {
            initial[pos] = 1;
            if (result.deck.empty() || steps > result.length) {
                result = {initial, steps};
                offer(initial, steps);
            }
            initial[pos] = 0;
            return;
        }
        // Copy only at a decision. Known prefixes need no further branching.
        if (benchmark) ++benchmark->expanded_nodes;
        if (!exact) std::shuffle(free.begin(), free.end(), rng);
        // Child calls may shuffle their own choices. Save this layer's order
        // in reusable storage immediately after the deck.
        auto& scratch = buffers[free.size()-1];
        scratch.resize(n + free.size());
        std::copy(free.begin(), free.end(), scratch.begin()+n);
        for (size_t i = 0; i < free.size(); ++i) {
            if (benchmark) benchmark->generate();
            std::copy(scratch.begin()+n, scratch.end(), free.begin());
            int k = free[i];
            free[i] = free.back();
            free.pop_back();
            initial[pos] = k;
            std::copy_n(p.begin(), n, scratch.begin());
            scratch.front() = k;
            Count length = steps;
            do {
                if (benchmark) benchmark->forced_flip();
                std::reverse(scratch.begin(), scratch.begin() + scratch.front());
                ++length;
            } while (scratch.front() > 0);
            forward_dfs(scratch, initial, free, length, result, buffers);
            free.push_back(k);
            initial[pos] = 0;
            if (interrupted || (!exact && budget == 0)) break;
        }
    }
};

#include "comparison.hpp"

#include "terminal_chain.hpp"

enum class Algorithm {
    hybrid, fixed_point_beam, reverse_beam, wildcard_beam, forward_dfs, backward_dfs, forward_led, forward_focused, chain_dfs, terminal_dfs,
    random, hill_climb, annealing, simple_beam
};

Algorithm parse_algorithm(const std::string& name) {
    if (name == "fixed-point-beam") return Algorithm::fixed_point_beam;
    if (name == "hybrid") return Algorithm::hybrid;
    if (name == "reverse-beam") return Algorithm::reverse_beam;
    if (name == "wildcard-beam") return Algorithm::wildcard_beam;
    if (name == "forward-dfs") return Algorithm::forward_dfs;
    if (name == "backward-dfs") return Algorithm::backward_dfs;
    if (name == "forward-led") return Algorithm::forward_led;
    if (name == "terminal-dfs") return Algorithm::terminal_dfs;
    if (name == "chain-dfs") return Algorithm::chain_dfs;
    if (name == "forward-focused") return Algorithm::forward_focused;
    if (name == "random") return Algorithm::random;
    if (name == "hill-climb") return Algorithm::hill_climb;
    if (name == "annealing") return Algorithm::annealing;
    if (name == "simple-beam") return Algorithm::simple_beam;
    throw std::runtime_error("unknown algorithm: " + name);
}

bool beam_only(Algorithm algorithm) {
    return algorithm == Algorithm::fixed_point_beam || algorithm == Algorithm::reverse_beam || algorithm == Algorithm::wildcard_beam;
}

void run_heuristic(Solver& solver, const std::vector<Result>& starts, Count rounds, bool forever,
                   Count nodes, Count beam_width, Count pivot_limit, Algorithm algorithm = Algorithm::hybrid) {
    const int n = solver.n;
    Result walk = solver.best;
    if (algorithm == Algorithm::fixed_point_beam && solver.tuning.cut_policy != "global")
        solver.initialize_cuts(pivot_limit);
    for (Count r = 0; !interrupted && (solver.benchmark || forever || r < rounds); ++r) {
        if (solver.benchmark) {
            solver.benchmark->check_nodes();
            solver.benchmark->check_time();
        }
        if (beam_only(algorithm) || (algorithm == Algorithm::hybrid && beam_width &&
            (solver.tuning.beam_percent < 0 ? r % 2 == 0 : solver.index(100) < solver.tuning.beam_percent))) {
            // Copy the parent because improvements replace solver.best.
            CutIncumbent* cut = nullptr;
            Result parent;
            if (!solver.cuts.empty()) {
                cut = &solver.cuts[r % solver.cuts.size()];
                parent = solver.tuning.cut_policy == "carry" ? cut->best : cut->start;
                ++cut->visits;
                if (parent.length > cut->start.length && parent.length < solver.best.length)
                    ++cut->subrecord_parent_uses;
            } else if (r % 12 == 10) parent = starts[solver.index(static_cast<int>(starts.size()))];
            else parent = solver.best;
            Count horizon = std::min(parent.length, pivot_limit);
            // Keep the original suffix's flip sequence on every visit.
            if (cut) horizon = std::min(horizon, parent.length - cut->start.length);
            switch (solver.index(4)) {
                case 0: horizon = std::min<Count>(horizon, 120); break;
                case 1: horizon = std::min<Count>(horizon, 400); break;
                case 2: horizon = std::min<Count>(horizon, 1500); break;
            }
            if (algorithm == Algorithm::fixed_point_beam) {
                solver.fixed_point_beam(parent, horizon, static_cast<std::size_t>(beam_width),
                                        cut ? &cut->best : nullptr);
                solver.flush_best();
                continue;
            }
            auto pivot = std::uniform_int_distribution<Count>(0, horizon)(solver.rng);
            if (algorithm == Algorithm::wildcard_beam || (algorithm == Algorithm::hybrid && n <= 63 && r % 4 == 0))
                solver.wildcard_beam(parent, pivot, static_cast<std::size_t>(beam_width));
            else
                solver.reverse_beam(parent, pivot, static_cast<std::size_t>(beam_width));
            solver.flush_best();
            continue;
        }
        if (algorithm == Algorithm::terminal_dfs && r <= 1) {
            terminal_chain(solver, r == 0 ? 1 : 6);
            walk = solver.best;
            continue;
        }
        if ((algorithm == Algorithm::chain_dfs || algorithm == Algorithm::terminal_dfs) && r % 16 == 0) {
            grow_chain(solver);
            walk = solver.best;
            continue;
        }
        solver.budget = nodes;
        int source = solver.index(6);
        Result parent = source < 3 ? solver.best : walk;
        if (algorithm == Algorithm::forward_focused) {
            if (r % 32 == 0) parent = starts[(r / 32) % starts.size()];
        } else if (r % 8 == 0) parent = starts[(r / 8) % starts.size()];
        else if (source == 5) parent = starts[solver.index(static_cast<int>(starts.size()))];
        Result candidate;
        const bool forward_led = (algorithm == Algorithm::forward_led || algorithm == Algorithm::forward_focused ||
                                  algorithm == Algorithm::chain_dfs || algorithm == Algorithm::terminal_dfs) &&
            r % 8 != 7;
        if (algorithm == Algorithm::forward_dfs || forward_led ||
            (algorithm == Algorithm::hybrid && (solver.tuning.forward_percent < 0 ? solver.index(2) == 0
                : solver.index(100) < solver.tuning.forward_percent))) {
            int free = std::min(n, 3 + solver.index(17));
            if (solver.index(8) == 0) free = 1 + solver.index(n);
            candidate = solver.forward(parent.deck, n - free);
        } else {
            Count limit = std::min(parent.length, pivot_limit);
            int mode = solver.index(4);
            if (mode == 0) limit = std::min<Count>(limit, 20);
            if (mode == 1) limit = std::min<Count>(limit, 160);
            Count cut = std::uniform_int_distribution<Count>(0, limit)(solver.rng);
            candidate = solver.backward(parent.deck, cut);
        }
        if (!candidate.deck.empty() && (candidate.length >= walk.length || solver.index(10) == 0))
            walk = std::move(candidate);
        if (r % 24 == 23) walk = solver.best;
        solver.flush_best();
    }
}

void run_benchmark(int n, Count seed, Count nodes, Count beam_width, Count pivot_limit,
                   Count beam_extra_depth, bool diverse_beam, bool compact_forward, std::optional<Count> time_limit,
                   std::optional<Count> node_limit, const fs::path& metrics, const std::string& algorithm_name,
                   const fs::path& record_start, RecordSettings tuning) {
    check_benchmark_output(metrics);

    const auto algorithm = parse_algorithm(algorithm_name);
    if (compact_forward && algorithm != Algorithm::hybrid && algorithm != Algorithm::forward_dfs &&
        algorithm != Algorithm::forward_led && algorithm != Algorithm::forward_focused)
        throw std::runtime_error("--compact-forward requires an algorithm with forward DFS");
    const bool is_beam = beam_only(algorithm) || algorithm == Algorithm::simple_beam;
    if (is_beam && !beam_width) throw std::runtime_error("beam mode requires --beam-width > 0");
    Deck initial(n);
    std::iota(initial.begin(), initial.end(), 1);
    if (!record_start.empty()) initial = read_deck(record_start, n);
    const Count initial_score = record_start.empty() ? 0 : score(initial);
    Benchmark benchmark{time_limit, node_limit};
    benchmark.record_start = !record_start.empty();
    benchmark.history.front().score = initial_score;
    Solver solver(n, seed, {});
    solver.benchmark = &benchmark;
    solver.beam_extra_depth = beam_extra_depth;
    solver.diverse_beam = diverse_beam;
    solver.compact_forward = compact_forward;
    solver.tuning = tuning;
    solver.best = {initial, initial_score};
    const std::vector<Result> starts{{std::move(initial), initial_score}};
    try {
        benchmark.check_nodes();
        benchmark.check_time();
        // With an empty trajectory and no extra beam depth there is no legal layer to visit.
        if (n > 1 && !(is_beam && !beam_extra_depth)) {
            switch (algorithm) {
                case Algorithm::random:
                    comparison::local_search(solver, starts.front().deck, comparison::Method::random);
                    break;
                case Algorithm::hill_climb:
                    comparison::local_search(solver, starts.front().deck, comparison::Method::hill_climb);
                    break;
                case Algorithm::annealing:
                    comparison::local_search(solver, starts.front().deck, comparison::Method::annealing);
                    break;
                case Algorithm::simple_beam:
                    comparison::simple_beam(solver, starts.front().deck, static_cast<std::size_t>(beam_width));
                    break;
                default:
                    run_heuristic(solver, starts, 0, false, nodes, beam_width, pivot_limit, algorithm);
                    break;
            }
        }
        if (interrupted) benchmark.stop_reason = "interrupted";
        benchmark.finished = Benchmark::Clock::now();
    } catch (const Benchmark::Stop& stop) {
        benchmark.finish(stop);
    }
    benchmark.ready_to_write = Benchmark::Clock::now();

    publish_benchmark(metrics, [&](std::ostream& out) { write_deck(out, solver.best.deck); },
        [&](std::ostream& out) {
            solver.write_metrics(out, seed, beam_width, pivot_limit, nodes, algorithm_name);
        });
    write_deck(std::cout, solver.best.deck);
    std::cerr << "score = " << solver.best.length << ", stop = " << benchmark.stop_reason << '\n';
}

int main(int argc, char** argv) {
    try {
        Count size = 0, rounds = 160, nodes = 12000, seed = 1, beam_width = 0;
        bool forever = false, exact = false, supplied = false, exact_tail = false;
        bool swaps = false, keep_suffix = false, diverse_beam = false, round_checkpoint = false, bound_stats = false;
        Count tail_cards = 0, suffix_moves = 0;
        Count pivot_limit = std::numeric_limits<Count>::max(), beam_extra_depth = pivot_limit;
        fs::path checkpoint, initial, records_path, metrics, record_start;
    RecordSettings tuning;
        bool records_explicit = false, benchmark = false, initial_only = false, rounds_explicit = false;
        bool compact_forward = false;
        std::optional<Count> time_limit, node_limit;
        std::optional<std::string> algorithm;
        for (int i = 1; i < argc; ++i) {
            std::string arg = argv[i];
            auto value = [&]() -> std::string {
                if (++i >= argc) throw std::runtime_error("missing value for " + arg);
                return argv[i];
            };
            if (arg == "--rounds") { rounds = number(value()); rounds_explicit = true; }
            else if (arg == "--nodes") nodes = number(value());
            else if (arg == "--seed") seed = number(value());
            else if (arg == "--beam-width") beam_width = number(value());
            else if (arg == "--pivot-limit") pivot_limit = number(value());
            else if (arg == "--beam-extra-depth") beam_extra_depth = number(value());
            else if (arg == "--round-checkpoint") round_checkpoint = true;
            else if (arg == "--bound-stats") bound_stats = true;
            else if (arg == "--diverse-beam") diverse_beam = true;
            else if (arg == "--all-fixed-points") tuning.all_fixed_points = true;
            else if (arg == "--history-beam") tuning.history_beam = true;
            else if (arg == "--cut-policy") {
                tuning.cut_policy = value();
                if (tuning.cut_policy != "global" && tuning.cut_policy != "restart" && tuning.cut_policy != "carry")
                    throw std::runtime_error("--cut-policy requires global, restart or carry");
            }
            else if (arg == "--checkpoint") checkpoint = value();
            else if (arg == "--initial") initial = value();
            else if (arg == "--records") { records_path = value(); records_explicit = true; }
            else if (arg == "--forever") forever = true;
            else if (arg == "--interval-swaps") swaps = true;
            else if (arg == "--exact") exact = true;
            else if (arg == "--exact-tail") { exact_tail = true; tail_cards = number(value()); }
            else if (arg == "--keep-suffix") { keep_suffix = true; suffix_moves = number(value()); }
            else if (arg == "--record-start") record_start = value();
            else if (arg == "--forward-bound") tuning.forward_bound = true;
            else if (arg == "--beam-percent" || arg == "--forward-percent" || arg == "--fixed-weight") {
                const Count x = number(value());
                if (x > (arg == "--fixed-weight" ? 500u : 100u)) throw std::runtime_error("invalid " + arg);
                if (arg == "--beam-percent") tuning.beam_percent = x;
                else if (arg == "--forward-percent") tuning.forward_percent = x;
                else tuning.fixed_weight = x;
            }
            else if (arg == "--benchmark") benchmark = true;
            else if (arg == "--initial-only") initial_only = true;
            else if (arg == "--time-limit-ms") time_limit = number(value());
            else if (arg == "--max-generated-nodes") node_limit = number(value());
            else if (arg == "--metrics-json") metrics = value();
            else if (arg == "--algorithm") algorithm = value();
            else if (arg == "--compact-forward") compact_forward = true;
            else if (arg == "--help") {
                std::cout << "topswops [N] [--rounds R | --forever | --exact | --exact-tail H | --keep-suffix MOVES] [--nodes B] "
                             "[--seed S] [--interval-swaps] [--beam-width W] [--pivot-limit K] [--beam-extra-depth D] [--diverse-beam] "
                             "[--algorithm fixed-point-beam [--all-fixed-points] [--history-beam] [--cut-policy global|restart|carry]] [--checkpoint FILE] [--round-checkpoint] [--bound-stats] [--initial FILE] [--records FILE]\n"
                             "topswops N --benchmark (--initial-only | --record-start FILE) --metrics-json FILE\n"
                             "    [--time-limit-ms MS] [--max-generated-nodes B] (at least one budget)\n"
                             "    [--seed S] [--nodes B] [--beam-width W] [--pivot-limit K] [--beam-extra-depth D] [--diverse-beam]\n"
                             "    [--algorithm hybrid|fixed-point-beam|reverse-beam|wildcard-beam|forward-dfs|backward-dfs]\n"
                             "                forward-led|forward-focused|chain-dfs|terminal-dfs|random|hill-climb|annealing|simple-beam [--compact-forward]\n                [--beam-percent P --forward-percent P --fixed-weight W --forward-bound]\n"
                             "N may also be supplied on stdin. stdout: best permutation. stderr: scores.\n";
                return 0;
            } else if (!supplied) { size = number(arg); supplied = true; }
            else throw std::runtime_error("unknown option: " + arg);
        }
        if (!supplied) { std::string s; std::cin >> s; size = number(s); }
        if (size == 0 || size >= static_cast<Count>(std::numeric_limits<int>::max()))
            throw std::runtime_error("N must be a positive, representable deck size");
        if (swaps && (exact || exact_tail || keep_suffix || size > 72))
            throw std::runtime_error("--interval-swaps requires a heuristic search with N <= 72");
        if (exact_tail && (exact || forever || tail_cards == 0 || tail_cards > size))
            throw std::runtime_error("--exact-tail needs 1..N free cards and a finite, conditional search");
        if (keep_suffix && (exact || exact_tail || forever))
            throw std::runtime_error("--keep-suffix requires a finite conditional search");
        if (!nodes && !exact && !exact_tail && !keep_suffix) throw std::runtime_error("--nodes must be positive");
        if ((tuning.all_fixed_points || tuning.history_beam || tuning.cut_policy != "global") && algorithm != "fixed-point-beam")
            throw std::runtime_error("fixed-point options require --algorithm fixed-point-beam");
        if (tuning.cut_policy != "global" && (exact || exact_tail || keep_suffix))
            throw std::runtime_error("--cut-policy requires a heuristic search");
        const int n = static_cast<int>(size);
        std::signal(SIGINT, interrupt);
        std::signal(SIGTERM, interrupt);
        if (benchmark) {
            if (initial_only != record_start.empty() || metrics.filename().empty() || (!time_limit && !node_limit) ||
                (time_limit && !*time_limit))
                throw std::runtime_error("benchmark requires exactly one of --initial-only or --record-start FILE, --metrics-json and a valid budget");
            if (n > 1000 || exact || exact_tail || keep_suffix || swaps || forever ||
                rounds_explicit || round_checkpoint || !initial.empty() || !checkpoint.empty() || records_explicit)
                throw std::runtime_error("incompatible benchmark options (requires N <= 1000)");
            if (algorithm == "wildcard-beam" && n > 63) {
                std::cerr << "unsupported: wildcard-beam requires N <= 63\n";
                return 2;
            }
            run_benchmark(n, seed, nodes, beam_width, pivot_limit, beam_extra_depth, diverse_beam, compact_forward,
                          time_limit, node_limit, metrics, algorithm.value_or("hybrid"), record_start, tuning);
            return 0;
        }
        if (!record_start.empty() || initial_only || time_limit || node_limit || !metrics.empty() || (algorithm && *algorithm != "fixed-point-beam") || compact_forward)
            throw std::runtime_error("benchmark options require --benchmark");
        if (algorithm && !beam_width) throw std::runtime_error("fixed-point-beam requires --beam-width > 0");
        Solver solver(n, seed, checkpoint);
        solver.tuning = tuning;
        solver.diverse_beam = diverse_beam;
        solver.round_checkpoint = round_checkpoint;
        solver.beam_extra_depth = beam_extra_depth;
        Deck identity(n);
        std::iota(identity.begin(), identity.end(), 1);
        std::vector<Result> starts;
        auto add = [&](Deck p) {
            validate(p, n);
            Count s = score(p);
            starts.push_back({std::move(p), s});
        };
        // Read existing user data before writing a new incumbent to this path.
        Deck given;
        if (!initial.empty()) given = read_deck(initial, n);
        const bool resuming = !checkpoint.empty() && fs::exists(checkpoint);
        if (resuming) add(read_deck(checkpoint, n));
        if (!given.empty()) add(given);
        // The table is read-only during search. Import the checkpoint separately.
        if (!records_explicit && n <= 512 && fs::exists("records.tsv")) records_path = "records.tsv";
        if (!records_path.empty()) {
            if (!checkpoint.empty()) {
                auto temp = checkpoint;
                temp += ".tmp";
                const auto canonical = fs::weakly_canonical(records_path);
                if (fs::weakly_canonical(checkpoint) == canonical || fs::weakly_canonical(temp) == canonical)
                    throw std::runtime_error("checkpoint must not overwrite the record table");
            }
            add(read_record(records_path, n));
            // Project longer runs onto this size and extend shorter decks
            // to supply the inverse beam with alternative long suffixes.
            if (!exact && !exact_tail && !keep_suffix && (forever || rounds) && n <= 63) {
                for (int larger = n + 1; larger <= n + 8; ++larger) {
                    Deck donor = read_record(records_path, larger, false);
                    if (donor.empty()) continue;
                    Deck projected = solver.project(std::move(donor));
                    if (!projected.empty()) add(std::move(projected));
                }
                for (int d = 1; d <= 3 && d < n; ++d) {
                    const int m = n - d;
                    Deck base = read_record(records_path, m, false);
                    if (base.empty()) continue;
                    Deck free{1};
                    for (int k = m + 1; k <= n; ++k) free.push_back(k);
                    const auto slot = std::find(base.begin(), base.end(), 1) - base.begin();
                    do {
                        Deck candidate = base;
                        candidate[slot] = free.front();
                        candidate.insert(candidate.end(), free.begin() + 1, free.end());
                        add(std::move(candidate));
                    } while (std::next_permutation(free.begin(), free.end()));
                }
            }
        }
        const Deck* strongest_lift = nullptr;
        Count lift_score = 0;
        for (const Deck& base : seed_decks()) {
            int m = static_cast<int>(base.size());
            if (m > n) {
                if (!exact && !exact_tail && !keep_suffix && (forever || rounds > 0)) {
                    Deck projected = solver.project(base);
                    if (!projected.empty()) add(std::move(projected));
                }
                continue;
            }
            Deck padded = base;
            padded.insert(padded.end(), identity.begin() + m, identity.end());
            add(padded);
            // Lift by one card in one forced move. Plain padding is also kept
            // as a parent: the newly added cards remain available for regrowth.
            const Count guaranteed = starts.back().length + (n - m);
            if (!strongest_lift || guaranteed > lift_score) {
                strongest_lift = &base;
                lift_score = guaranteed;
            }
        }
        if (strongest_lift && static_cast<int>(strongest_lift->size()) < n) add(lift(*strongest_lift, n));
        if (starts.empty()) add(identity);
        if (keep_suffix && !given.empty()) {
            const Deck required = last_moves({given, score(given)}, suffix_moves);
            auto incompatible = [&](const Result& r) {
                return r.length < suffix_moves || last_moves(r, suffix_moves) != required;
            };
            if (resuming && incompatible(starts.front()))
                throw std::runtime_error("checkpoint does not share the requested suffix");
            starts.erase(std::remove_if(starts.begin(), starts.end(), incompatible), starts.end());
        }
        std::stable_sort(starts.begin(), starts.end(), [](const Result& a, const Result& b) {
            return a.length > b.length;
        });
        if (keep_suffix && suffix_moves > starts.front().length)
            throw std::runtime_error("--keep-suffix exceeds the reference score");
        solver.offer(starts.front().deck, starts.front().length);
        solver.flush_best();
        if (starts.size() > 36) starts.resize(36);
        if (!given.empty()) starts.push_back({given, score(given)});
        if (keep_suffix) {
            solver.backward(solver.best.deck, solver.best.length - suffix_moves, true);
            if (!interrupted) std::cerr << "optimal with the last " << suffix_moves
                                        << " moves fixed: " << solver.best.length << '\n';
        } else if (exact_tail) {
            solver.exact = true;
            const Deck parent = solver.best.deck;
            Count fixed_steps = 0;
            solver.forward(parent, n - static_cast<int>(tail_cards), &fixed_steps);
            if (!interrupted) std::cerr << "optimal with the first " << fixed_steps
                                        << " moves fixed: " << solver.best.length << '\n';
        } else if (exact) {
            solver.exact = true;
            solver.forward(identity, 0);
            if (!interrupted) std::cerr << "optimal (exhaustive search)\n";
        } else if (n > 1) {
            if (swaps) {
                const auto start = solver.best;
                solver.interval_swaps(start, beam_width ? static_cast<std::size_t>(beam_width) : 150);
                solver.flush_best();
            }
            run_heuristic(solver, starts, rounds, forever, nodes, beam_width, pivot_limit,
                          algorithm ? parse_algorithm(*algorithm) : Algorithm::hybrid);
        }
        solver.flush_best();
        write_deck(std::cout, solver.best.deck);
        if (bound_stats) solver.print_bound_stats(std::cerr);
        std::cerr << "score = " << solver.best.length << '\n';
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << '\n';
        return 1;
    }
    return 0;
}
