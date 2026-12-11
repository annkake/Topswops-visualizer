// Audit the production predicate against every completion of partial decks.
// A partial layout is formed by hiding the labels in a subset (always hide 1).
#define main topswops_cli_main
#include "../solver/topswops.cpp"
#undef main

int main() {
    Count pruned = 0;
    for (int n = 2; n <= 7; ++n) {
        Deck deck(n);
        std::iota(deck.begin(), deck.end(), 1);
        do {
            const Count remaining = score(deck);
            for (int mask = 1; mask < (1 << n); mask += 2) {
                Deck cards = deck, free;
                for (int i = 0; i < n; ++i) {
                    if (mask & (1 << (deck[i] - 1))) {
                        if (deck[i] != 1) free.push_back(deck[i]);
                        cards[i] = -1 - i;
                    }
                }
                if (cards.front() >= 0 || free.empty()) continue;
                constexpr Count prefix = 19;
                if (prune_forward(cards, free, prefix, prefix + remaining - 1)) return 1;
                pruned += prune_forward(cards, free, prefix, prefix + exact_maxima[n]);
            }
        } while (std::next_permutation(deck.begin(), deck.end()));
    }
    return pruned ? 0 : 1;
}
