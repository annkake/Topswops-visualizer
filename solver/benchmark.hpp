#pragma once

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <ios>
#include <optional>
#include <ostream>
#include <stdexcept>
#include <string_view>
#include <vector>

#ifdef __linux__
#include <sys/resource.h>
#endif

struct Benchmark {
    using Count = std::uint64_t;
    using Clock = std::chrono::steady_clock;
    using Time = Clock::time_point;

    struct Stop { const char* reason; Time when; };
    struct Event { double time_ms; Count generated_nodes, score; };

    std::optional<Count> time_limit_ms, node_limit;
    Time start = Clock::now();
    Count generated_nodes = 0, expanded_nodes = 0, forced_flips = 0;
    Count duplicate_nodes = 0, beam_prunes = 0, depth_cache_misses = 0;
    Count forward_prunes = 0;
    bool record_start = false;
    std::vector<Event> history{{0, 0, 0}};
    Time finished, ready_to_write;
    const char* stop_reason = "exhausted";

    Benchmark(std::optional<Count> time, std::optional<Count> nodes) : time_limit_ms(time), node_limit(nodes) {}

    double elapsed(Time time) const {
        return std::chrono::duration<double, std::milli>(time - start).count();
    }
    Time check_time() const {
        const auto now = Clock::now();
        if (time_limit_ms && elapsed(now) >= *time_limit_ms) throw Stop{"time_limit", now};
        return now;
    }
    void check_nodes() const {
        if (node_limit && generated_nodes >= *node_limit) throw Stop{"node_limit", Clock::now()};
    }
    void generate() {
        check_nodes();
        if (time_limit_ms) check_time();
        ++generated_nodes;
    }
    void forced_flip() {
        if ((forced_flips++ % 64) == 0 && time_limit_ms) check_time();
    }
    void finish(const Stop& stop) {
        stop_reason = stop.reason;
        // The last admitted child can still be replayed up to the deadline.
        if (std::string_view(stop.reason) == "time_limit" && node_limit && generated_nodes == *node_limit)
            stop_reason = "node_limit";
        finished = stop.when;
    }
    void write(std::ostream& out, int n, Count seed, Count score, Count size_prunes, Count label_prunes,
               Count depth_prunes, Count memo_hits, std::size_t cache_size) const {
        out << std::setprecision(16)
            << "{\n  \"schema_version\": 1,\n  \"n\": " << n << ",\n  \"seed\": " << seed
            << ",\n  \"initial_score\": " << history.front().score << ",\n  \"best_score\": " << score
            << ",\n  \"budget_type\": \"" << (time_limit_ms ? (node_limit ? "time_and_nodes" : "time") : "nodes")
            << "\",\n  \"time_limit_ms\": ";
        if (time_limit_ms) out << *time_limit_ms;
        else out << "null";
        out << ",\n  \"max_generated_nodes\": ";
        if (node_limit) out << *node_limit;
        else out << "null";
        out << ",\n  \"search_elapsed_ms\": " << elapsed(finished)
            << ",\n  \"cleanup_elapsed_ms\": " << std::chrono::duration<double, std::milli>(ready_to_write - finished).count()
            << ",\n  \"stop_reason\": \"" << stop_reason << "\",\n  \"status\": \""
            << (std::string_view(stop_reason) == "interrupted" ? "interrupted" : "ok") << '"'
            << ",\n  \"stats\": {"
            << "\n    \"generated_nodes\": " << generated_nodes
            << ",\n    \"expanded_nodes\": " << expanded_nodes
            << ",\n    \"forced_flips\": " << forced_flips
            << ",\n    \"duplicate_nodes\": " << duplicate_nodes
            << ",\n    \"size_prunes\": " << size_prunes
            << ",\n    \"label_prunes\": " << label_prunes
            << ",\n    \"depth_prunes\": " << depth_prunes
            << ",\n    \"depth_cache_hits\": " << memo_hits
            << ",\n    \"depth_cache_misses\": " << depth_cache_misses
            << ",\n    \"depth_cache_states\": " << cache_size
            << ",\n    \"forward_prunes\": " << forward_prunes
            << ",\n    \"beam_prunes\": " << beam_prunes
            << "\n  },\n  \"peak_rss_kib\": ";
#ifdef __linux__
        rusage usage{};
        if (getrusage(RUSAGE_SELF, &usage) == 0) out << usage.ru_maxrss;
        else out << "null";
#else
        out << "null";
#endif
        out << ",\n  \"history\": [";
        for (std::size_t i = 0; i < history.size(); ++i) {
            const auto& event = history[i];
            out << (i ? "," : "") << "\n    {\"time_ms\": " << event.time_ms
                << ", \"generated_nodes\": " << event.generated_nodes << ", \"score\": " << event.score << "}";
        }
        out << "\n  ],\n  \"best_permutation_path\": \"best.txt\"";
    }
};

inline void write_benchmark_config(std::ostream& out, std::string_view algorithm, Benchmark::Count beam_width,
                                   Benchmark::Count pivot_limit, Benchmark::Count beam_extra_depth,
                                   Benchmark::Count round_nodes, bool diverse_beam, bool compact_forward = false,
                                   bool record_start = false, int beam_percent = -1, int forward_percent = -1,
                                   int fixed_weight = -1, bool forward_bound = false,
                                   bool all_fixed_points = false, bool history_beam = false,
                                   std::string_view cut_policy = "global") {
    out << ",\n  \"config\": {\"algorithm\": \"" << algorithm << "\", \"initial_only\": " << (record_start ? "false" : "true") << ", \"beam_width\": " << beam_width
        << ", \"pivot_limit\": " << pivot_limit << ", \"beam_extra_depth\": " << beam_extra_depth
        << ", \"dfs_round_nodes\": " << round_nodes
        << ", \"diverse_beam\": " << (diverse_beam ? "true" : "false");
    if (beam_percent >= 0) out << ", \"beam_percent\": " << beam_percent;
    if (forward_percent >= 0) out << ", \"forward_percent\": " << forward_percent;
    if (fixed_weight >= 0) out << ", \"fixed_weight\": " << fixed_weight;
    if (forward_bound) out << ", \"forward_bound\": true";
    if (all_fixed_points) out << ", \"all_fixed_points\": true";
    if (history_beam) out << ", \"history_beam\": true";
    if (cut_policy != "global") out << ", \"cut_policy\": \"" << cut_policy << "\"";
    if (compact_forward) out << ", \"compact_forward\": true";
    out << "}\n}\n";
}

inline void check_benchmark_output(const std::filesystem::path& metrics) {
    namespace fs = std::filesystem;
    const auto best = metrics.parent_path() / "best.txt";
    if (metrics.filename() == "records.tsv" || metrics == best ||
        fs::exists(fs::symlink_status(metrics)) || fs::exists(fs::symlink_status(best)))
        throw std::runtime_error("benchmark requires new output paths for metrics and best.txt");
}

template<class WriteDeck, class WriteMetrics>
void publish_benchmark(const std::filesystem::path& metrics, WriteDeck write_deck, WriteMetrics write_metrics) {
    namespace fs = std::filesystem;
    const auto temp = metrics.parent_path() / ".topswops-output";
    if (!fs::create_directory(temp)) throw std::runtime_error("cannot reserve benchmark output directory");
    try {
        auto write = [&](const fs::path& path, auto writer) {
            const auto partial = temp / path.filename();
            std::ofstream out(partial);
            out.exceptions(std::ios::failbit | std::ios::badbit);
            writer(out);
            out.close();
            // The output paths may appear while the solver runs. Publish without replacing them.
            fs::create_hard_link(partial, path);
        };
        write(metrics.parent_path() / "best.txt", write_deck);
        write(metrics, write_metrics);
    } catch (...) {
        fs::remove_all(temp);
        throw;
    }
    fs::remove_all(temp);
}
