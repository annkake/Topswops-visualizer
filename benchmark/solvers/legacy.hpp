#pragma once

// The generated historical translation units include this after the original Result.
#include "benchmark.hpp"

static Benchmark* legacy_metrics;

void legacy_poll() {
    if (interrupted) throw Benchmark::Stop{"interrupted", Benchmark::Clock::now()};
    if (legacy_metrics->time_limit_ms) legacy_metrics->check_time();
}

Result legacy_verified(const Deck& deck, int n, Count length) {
    validate(deck, n);
    Result verified{deck, length};
    Deck state = deck;
    Count steps = 0;
    while (state.front() != 1) {
        if (steps % 64 == 0) legacy_poll();
        flip(state, state.front());
        ++steps;
    }
    if (steps != length) throw std::logic_error("score verification failed");
    const auto now = legacy_metrics->check_time();
    legacy_metrics->history.push_back({legacy_metrics->elapsed(now), legacy_metrics->generated_nodes, length});
    return verified;
}

struct LegacyOptions {
    Count beam_width = 0, nodes = 12000, seed = 1;
    Count pivot_limit = std::numeric_limits<Count>::max(), beam_extra_depth = pivot_limit;
    std::optional<Count> time, generated;
    fs::path metrics;
    bool diverse_beam = false;
};

template<class Solver, class Configure, class Search>
int legacy_main(int argc, char** argv, Configure configure, Search search) {
    try {
        if (argc < 2) throw std::runtime_error("expected N");
        const auto size = number(argv[1]);
        if (size == 0 || size > 1000) throw std::runtime_error("expected N in 1..1000");
        LegacyOptions options;
        bool benchmark = false, initial_only = false;
        for (int i = 2; i < argc; ++i) {
            const std::string_view arg = argv[i];
            auto get = [&]() {
                if (++i == argc) throw std::runtime_error("missing benchmark option value");
                return argv[i];
            };
            if (arg == "--benchmark") benchmark = true;
            else if (arg == "--initial-only") initial_only = true;
            else if (arg == "--metrics-json") options.metrics = get();
            else if (arg == "--seed") options.seed = number(get());
            else if (arg == "--beam-width") options.beam_width = number(get());
            else if (arg == "--nodes") options.nodes = number(get());
            else if (arg == "--pivot-limit") options.pivot_limit = number(get());
            else if (arg == "--beam-extra-depth") options.beam_extra_depth = number(get());
            else if (arg == "--max-generated-nodes") options.generated = number(get());
            else if (arg == "--time-limit-ms") options.time = number(get());
            else if (arg == "--diverse-beam") options.diverse_beam = true;
            else if (arg != "--algorithm" || std::string_view(get()) != "hybrid")
                throw std::runtime_error("unsupported historical solver argument: " + std::string(arg));
        }
        if (!benchmark || !initial_only || options.metrics.filename().empty() || !options.nodes ||
            (!options.time && !options.generated) || (options.time && !*options.time))
            throw std::runtime_error("expected benchmark mode, --initial-only, output and valid budget");
        check_benchmark_output(options.metrics);
        std::signal(SIGINT, interrupt);
        std::signal(SIGTERM, interrupt);
        const int n = static_cast<int>(size);
        Benchmark measurement(options.time, options.generated);
        legacy_metrics = &measurement;
        Solver solver(n, options.seed, {});
        configure(solver, options);
        Deck identity(n);
        std::iota(identity.begin(), identity.end(), 1);
        solver.best = {identity, 0};
        const std::vector<Result> starts{{std::move(identity), 0}};
        try {
            measurement.check_nodes();
            measurement.check_time();
            if (n > 1) search(solver, starts, options);
            measurement.finished = Benchmark::Clock::now();
            if (interrupted) measurement.stop_reason = "interrupted";
        } catch (const Benchmark::Stop& stop) {
            measurement.finish(stop);
        }
        measurement.ready_to_write = Benchmark::Clock::now();
        publish_benchmark(options.metrics, [&](std::ostream& out) { write_deck(out, solver.best.deck); },
            [&](std::ostream& out) {
                measurement.write(out, n, options.seed, solver.best.length, 0, 0, 0, 0, 0);
                write_benchmark_config(out, "hybrid", options.beam_width, options.pivot_limit,
                                       options.beam_extra_depth, options.nodes, options.diverse_beam);
            });
        write_deck(std::cout, solver.best.deck);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "error: " << error.what() << '\n';
        return 1;
    }
}
