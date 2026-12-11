"""Add identity-only entry and measurement hooks to two pinned historical solvers."""

from textwrap import dedent, indent


REVISIONS = {
    "legacy-f682990": "f68299009a89968136520caf3fcb63cf5f73542e",
    "legacy-499c7f1": "499c7f1e5910525f45f02c07df00b0d250ee6647",
}
SOURCE = "solver/topswops.cpp"


def replace(source, anchor, replacement, count=1):
    if source.count(anchor) != count:
        raise ValueError(f"historical solver anchor mismatch: {anchor!r}")
    return source.replace(anchor, replacement)


def insert_before(source, anchor, addition, count=1):
    return replace(source, anchor, addition + anchor, count)


def instrument(source, revision):
    early = revision == REVISIONS["legacy-f682990"]
    if revision not in REVISIONS.values():
        raise ValueError(f"unsupported historical revision: {revision}")
    core, separator, main = source.partition("int main(")
    if not separator:
        raise ValueError("historical main missing")
    # Copy only the historical heuristic loop from main. Its original input and
    # starting-seed initialization are bypassed by the benchmark entry.
    begin = main.index("            Result walk = solver.best;")
    end = main.index("\n        }\n", begin)
    rounds = dedent(main[begin:end])
    rounds = replace(rounds, "!interrupted && (forever || r < rounds); ++r) {",
                     "!interrupted; ++r) {\n    legacy_metrics->check_nodes();\n    legacy_poll();")
    begin = core.index("const std::vector<Deck> seeds = {")
    end = core.index("class Solver {", begin)
    core = core[:begin] + '#include "legacy.hpp"\n\n' + core[end:]
    begin = core.index("    void offer(")
    end = core.index("\n    }", begin)
    core = core[:begin] + '''    void offer(const Deck& p, Count length) {
        if (length > best.length) best = legacy_verified(p, n, length);''' + core[end:]
    if not early:
        begin = core.index("    void flush_best() {")
        end = core.index("\n    }", begin)
        core = core[:begin] + "    void flush_best() {" + core[end:]

    core = replace(core, "        for (Count i = 0; i < cut; ++i) flip(p, p.front());", """
        for (Count i = 0; i < cut; ++i) {
            legacy_metrics->forced_flip();
            flip(p, p.front());
        }""".lstrip("\n"))
    core = insert_before(core, "            flip(p, p.front());\n            ++steps;",
                         "            legacy_metrics->forced_flip();\n")
    core = insert_before(core, "            moves.push_back(", "            legacy_metrics->forced_flip();\n", count=2)
    core = insert_before(core, "            int k = f.moves[f.next++];", "            legacy_metrics->generate();\n")
    core = insert_before(core, "            Deck choices;\n", "            ++legacy_metrics->expanded_nodes;\n")
    core = insert_before(core, "        if (!exact) --budget;", "        legacy_poll();\n")
    core = insert_before(core, "        if (!exact) std::shuffle(free.begin(),", "        ++legacy_metrics->expanded_nodes;\n")
    core = insert_before(core, "            std::copy(scratch.begin()+n", "            legacy_metrics->generate();\n")
    core = replace(core, "            do { flip(scratch, scratch.front()); ++length; } while (scratch.front() > 0);",
                   """            do {
                legacy_metrics->forced_flip();
                flip(scratch, scratch.front());
                ++length;
            } while (scratch.front() > 0);""")
    for line in ("            for (const Node& parent_node : layer) {", "            for (const auto& node : layer) {"):
        core = replace(core, line, line + "\n                legacy_poll();\n                ++legacy_metrics->expanded_nodes;")
    core = insert_before(core, "                    Deck q = parent_node.cards;", "                    legacy_metrics->generate();\n")
    core = insert_before(core, "                    Node child = node;", "                    legacy_metrics->generate();\n")
    core = replace(core, "                    if (!seen.insert(std::move(key)).second) continue;", """                    if (!seen.insert(std::move(key)).second) {
                        ++legacy_metrics->duplicate_nodes;
                        continue;
                    }""", count=2)
    reference_ops = ["flip(reference, moves[cut - depth]);"]
    if early:
        reference_ops.append("undo(reference, moves[cut - depth]);")
    else:
        core = insert_before(core, "                undo(reference, moves[cut - depth]);",
                             "                legacy_metrics->forced_flip();\n")
    for operation in reference_ops:
        anchor = f"            if (depth <= cut) {operation}"
        core = replace(core, anchor, f"""            if (depth <= cut) {{
                legacy_metrics->forced_flip();
                {operation}
            }}""")
    if early:
        for anchor in ("        while (q.front() != 1) {", "        while (q[0] != 1) {"):
            core = replace(core, anchor, anchor + "\n            legacy_metrics->forced_flip();")
        core = replace(core, "            if (next.size() > width) {",
                       "            if (next.size() > width) {\n                legacy_metrics->beam_prunes += next.size() - width;",
                       count=2)
        configure = """        const auto unlimited = std::numeric_limits<Count>::max();
        if (options.diverse_beam || options.pivot_limit != unlimited || options.beam_extra_depth != unlimited)
            throw std::runtime_error("this historical revision only supports default pivot/depth and diversity");"""
        pivot = ""
    else:
        for pad in (" " * 16, " " * 20):
            core = insert_before(core, f"\n{pad}const int k = state.front();", f"\n{pad}legacy_metrics->forced_flip();")
        core = insert_before(core, "        const auto reserve = diverse_beam", "        legacy_metrics->beam_prunes += candidates.size() - width;\n")
        configure = """        solver.diverse_beam = options.diverse_beam;
        solver.beam_extra_depth = options.beam_extra_depth;"""
        pivot = "        const auto pivot_limit = options.pivot_limit;\n"
    pad, count = (" " * 16, 2) if early else (" " * 8, 1)
    core = replace(core, pad + "auto better = [](const Node& a, const Node& b) { return a.rank > b.rank; };",
                   indent("""unsigned comparisons = 0;
auto better = [&](const Node& a, const Node& b) {
    if (comparisons++ % 1024 == 0) legacy_poll();
    return a.rank > b.rank;
};""", pad), count)
    configure_solver = "Solver&" if early else "Solver& solver"
    return core + f'''
int main(int argc, char** argv) {{
    auto configure = []({configure_solver}, const LegacyOptions& options) {{
{configure}
    }};
    auto search = [](Solver& solver, const std::vector<Result>& starts, const LegacyOptions& options) {{
        const int n = solver.n;
        const auto nodes = options.nodes, beam_width = options.beam_width;
{pivot}{indent(rounds, "        ")}
    }};
    return legacy_main<Solver>(argc, argv, configure, search);
}}
'''
