// Select exactly the campaign's parent and use the archived normal-mode search.
#define main topswops_zip_main
#include "topswops.cpp"
#undef main

int main(int argc, char** argv) {
    try {
        if (argc != 10) throw std::runtime_error("expected N, method, parent, checkpoint, seed, width, state, proof nodes, proof interval");
        const int n = static_cast<int>(number(argv[1]));
        const std::string_view method = argv[2];
        if (method != "A" && method != "R" && method != "C" && method != "F")
            throw std::runtime_error("unknown campaign method");
        auto deck = read_deck(argv[3], n);
        const auto seed = number(argv[5]), width = number(argv[6]);
        std::signal(SIGINT, interrupt);
        std::signal(SIGTERM, interrupt);
        Solver solver(n, seed, argv[4]);
        solver.tuning.flat_beam = true;
        solver.tuning.all_fixed_points = true;
        solver.tuning.learning_search = method == "C" || method == "F";
        if (solver.tuning.learning_search) solver.learning_state_path = argv[7];
        solver.tuning.proof_nodes = number(argv[8]);
        solver.tuning.proof_every = number(argv[9]);
        solver.tuning.proof_horizon = 120;
        solver.tuning.proof_cache_limit = method == "F" ? 10000 : 0;
        solver.best = {deck, score(deck)};
        const std::vector<Result> starts{solver.best};
        run_heuristic(solver, starts, 0, true, 12000, width, 120, Algorithm::fixed_point_beam);
        solver.flush_best();
        solver.print_bound_stats(std::cerr);
        std::cerr << "score = " << solver.best.length << '\n';
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 1;
    }
}
