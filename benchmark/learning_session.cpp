// Measurement driver for the state-file experiment. Uses the release's
// scheduler, state I/O and benchmark clock without changing the ZIP source.
#define main topswops_release_main
#include "topswops.cpp"
#undef main

int main(int argc, char** argv) {
    try {
        if (argc != 7) throw std::runtime_error("expected N, seed, width, ms, initial and state-in");
        const int n = static_cast<int>(number(argv[1]));
        const Count seed = number(argv[2]), width = number(argv[3]), ms = number(argv[4]);
        const auto initial = read_deck(argv[5], n);
        const Count initial_score = score(initial);
        std::signal(SIGINT, interrupt);
        std::signal(SIGTERM, interrupt);
        constexpr Count pivot = 1500, nodes = 12000;
        Solver solver(n, seed, {});
        solver.best = {initial, initial_score};
        solver.tuning.learning_search = true;
        solver.tuning.all_fixed_points = true;
        solver.tuning.flat_beam = true;
        solver.tuning.proof_nodes = 20000;
        solver.tuning.proof_horizon = pivot;
        const auto before_load = Benchmark::Clock::now();
        if (std::string_view(argv[6]) != "-") {
            solver.learning_state_path = argv[6];
            solver.load_learning_state(pivot);
        }
        const auto after_load = Benchmark::Clock::now();
        Benchmark measurement{ms, std::nullopt};
        measurement.record_start = true;
        measurement.history.front().score = initial_score;
        solver.benchmark = &measurement;
        measurement.finished = measurement.ready_to_write = measurement.start;
        {
            std::ofstream out("loaded.json");
            out.exceptions(std::ios::badbit | std::ios::failbit);
            solver.write_metrics(out, seed, width, pivot, nodes, "fixed-point-beam");
        }

        measurement.start = Benchmark::Clock::now();
        try {
            while (!interrupted) {
                measurement.check_time();
                if (!solver.learning_round(pivot, static_cast<std::size_t>(width))) break;
            }
            if (interrupted) measurement.stop_reason = "interrupted";
            measurement.finished = Benchmark::Clock::now();
        } catch (const Benchmark::Stop& stop) {
            measurement.finish(stop);
        }
        solver.learning_state_path = "state.bin";
        const auto before_save = Benchmark::Clock::now();
        solver.save_learning_state();
        const auto after_save = Benchmark::Clock::now();
        measurement.ready_to_write = after_save;
        publish_benchmark("metrics.json", [&](std::ostream& out) { write_deck(out, solver.best.deck); },
            [&](std::ostream& out) { solver.write_metrics(out, seed, width, pivot, nodes, "fixed-point-beam"); });
        {
            std::ofstream out("lifecycle.json");
            out.exceptions(std::ios::badbit | std::ios::failbit);
            using Milliseconds = std::chrono::duration<double, std::milli>;
            out << "{\"load_ms\": " << Milliseconds(after_load - before_load).count()
                << ", \"save_ms\": " << Milliseconds(after_save - before_save).count() << "}\n";
        }
        write_deck(std::cout, solver.best.deck);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
