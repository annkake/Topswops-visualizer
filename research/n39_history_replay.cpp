// Follow a known improving prefix through the production wildcard beam.
#define main topswops_cli_main
#include "../solver/topswops.cpp"
#undef main

struct WitnessState {
    Deck cards;
    std::uint64_t free;
    int largest;

    // Use the same equivalence as the solver's per-layer duplicate key.
    template<class Node>
    bool matches(const Node& node) const {
        const auto mask = (std::uint64_t{1} << largest) - 1;
        if (node.largest != largest || ((node.free ^ free) & mask)) return false;
        for (int i = 0; i < largest; ++i)
            if (std::min<int>(node.cards[i], largest + 1) != std::min(cards[i], largest + 1)) return false;
        return true;
    }
};

std::vector<Deck> trajectory(Deck p) {
    std::vector<Deck> states{p};
    while (p.front() != 1) {
        flip(p, p.front());
        states.push_back(p);
    }
    return states;
}

int main() {
    constexpr int n = 39;
    const auto old = trajectory(read_deck("research/data/n39-1339.txt", n));
    const auto improved = trajectory(read_deck("research/data/n39-1347.txt", n));
    if (old.size() != 1340 || improved.size() != 1348) throw std::logic_error("unexpected scores");
    std::size_t common = 0;
    while (common < old.size() && old[old.size() - 1 - common] == improved[improved.size() - 1 - common])
        ++common;
    const auto join = improved.size() - common;
    if (join != 114 || improved[join - 1][0] != 5)
        throw std::logic_error("unexpected record trajectories");
    const Result anchor{improved[join - 1], common};
    std::vector<WitnessState> witness(join - 1);
    auto bit = [](int k) { return std::uint64_t{1} << (k - 1); };
    auto free = bit(n + 1) - 1;
    for (std::size_t i = improved.size(); i-- > 0;) {
        free &= ~bit(improved[i][0]);
        if (i >= witness.size()) continue;
        Deck p = improved[i];
        for (int& v : p) if (free & bit(v)) v = 0;
        int m = n;
        while (m > 1 && p[m - 1] != m && !(p[m - 1] == 0 && (free & bit(m)))) --m;
        witness[i] = {std::move(p), free, m};
    }
    std::cout << "width,seed,selection,last_retained_depth,reachable_1347_path\n";
    for (int width : {128, 1800}) for (int seed = 0; seed < 16; ++seed) for (bool history : {false, true}) {
        Solver solver(n, seed, {});
        solver.best = {old.front(), old.size() - 1};
        solver.diverse_beam = true;
        solver.tuning.history_beam = history;
        Count retained = 0;
        solver.wildcard_beam(anchor, 0, width, [&](Count depth, const auto& layer) {
            const auto& target = witness.at(witness.size() - depth);
            const bool present = std::any_of(layer.begin(), layer.end(),
                                             [&](const auto& node) { return target.matches(node); });
            if (present) retained = depth;
            // After retaining the penultimate state the final move will be generated,
            // even though the terminal child has no successors and is never retained.
            return present && depth + 1 < witness.size();
        });
        std::cout << width << ',' << seed << ',' << (history ? "history" : "band") << ','
                  << retained << ',' << (retained + 1 == witness.size()) << '\n';
    }
}
