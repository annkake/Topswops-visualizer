// Keep the archived full passes and add a bounded donor pass using their
// existing segment projection and short-tail extension.
#include <string_view>

#define main topswops_chain_main
#include "chain_seeds.cpp"
#undef main

int main(int argc, char** argv) {
    if (argc < 4 || std::string_view(argv[2]) != "--quick") return topswops_chain_main(argc, argv);
    try {
        std::ifstream in(argv[1]);
        if (!in) throw std::runtime_error("cannot read campaign table");
        std::vector<Record> best(MAX_N + 1);
        std::vector<Score> published(MAX_N + 1);
        for (std::string line; std::getline(in, line);) {
            if (line.empty() || line.front() == '#') continue;
            std::istringstream row(line);
            int n = 0;
            Score score = 0;
            if (!(row >> n >> score) || n < 1 || n > MAX_N || !best[n].deck.empty() || score > MAX_SAFE_SCORE)
                throw std::runtime_error("invalid campaign table");
            Deck deck(n);
            for (int& value : deck)
                if (!(row >> value)) throw std::runtime_error("missing card in campaign table");
            validate(deck, n);
            best[n] = {score, std::move(deck), {}};
            published[n] = score;
        }
        for (int n = 1; n <= MAX_N; ++n)
            if (best[n].deck.empty()) throw std::runtime_error("missing campaign table row");
        for (int i = 3; i < argc; ++i) {
            const int m = std::stoi(argv[i]);
            if (m < 1 || m > MAX_N) throw std::runtime_error("invalid donor size");
            auto base = best[m];
            const auto run = simulate(base.deck);
            if (run.score != base.score) throw std::runtime_error("donor score mismatch");
            base.terminal = run.terminal;
            if (m > 21) project_segments(base, best);
            for (int d = 1; d <= 4 && m + d <= MAX_N; ++d) {
                const int n = m + d;
                Deck ending = base.terminal;
                ending.resize(n);
                for (int first = m + 1; first <= n; ++first) {
                    ending[0] = first;
                    ending[m] = 1;
                    int pos = m + 1;
                    for (int k = m + 1; k <= n; ++k)
                        if (k != first) ending[pos++] = k;
                    do {
                        auto continuation = simulate(ending);
                        const auto total = add_scores(base.score, continuation.score);
                        if (total > best[n].score)
                            best[n] = {total, chain(base, ending), std::move(continuation.terminal)};
                    } while (std::next_permutation(ending.begin() + m, ending.end()));
                }
            }
            for (int n = 22; n <= MAX_N; ++n) {
                if (best[n].score <= published[n]) continue;
                validate(best[n].deck, n);
                if (simulate(best[n].deck).score != best[n].score)
                    throw std::runtime_error("quick chain score mismatch");
                std::cout << n << '\t' << best[n].score << '\t';
                for (int j = 0; j < n; ++j) std::cout << (j ? " " : "") << best[n].deck[j];
                std::cout << '\n';
                published[n] = best[n].score;
            }
            std::cout.flush();
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
