"""Build a timing-only derivative of the frozen Learning Search source."""

from pathlib import Path
import subprocess
import tempfile

from .common import digest, read_json, write_json
from .improved_compare import FLAGS


TIMER = """// Measure a whole proof probe or record replay, including budget stops.
struct LearningPhaseTimer {
    using Clock = Benchmark::Clock;
    double* target;
    const double* nested;
    Clock::time_point started;
    double nested_before;

    LearningPhaseTimer(double* total, const double* inner = nullptr)
        : target(total), nested(inner), started(total ? Clock::now() : Clock::time_point{}),
          nested_before(inner ? *inner : 0.0) {}

    void finish(Clock::time_point stopped) {
        if (!target) return;
        const double wall = std::chrono::duration<double, std::milli>(stopped - started).count();
        *target += std::max(0.0, wall - (nested ? *nested - nested_before : 0.0));
        target = nullptr;
    }
    ~LearningPhaseTimer() { if (target) finish(Clock::now()); }
};

"""


def timed_source(text):
    def before(anchor, addition):
        nonlocal text
        if text.count(anchor) != 1:
            raise ValueError("solver archive differs from the supported timing instrumentation")
        text = text.replace(anchor, addition + anchor, 1)

    before("class Solver {", TIMER)
    before("    Benchmark* benchmark = nullptr;", """    double proof_elapsed_ms = 0.0;
    double internal_verification_elapsed_ms = 0.0;
""")
    before("            // Verify before adoption so an interrupted replay cannot replace the incumbent.",
           "            LearningPhaseTimer replay(&internal_verification_elapsed_ms);\n")
    before("            best = std::move(verified);", "            replay.finish(now);\n")
    before("        if (n<=63) return probe_suffix(parent,cut);",
           "        LearningPhaseTimer proof(benchmark ? &proof_elapsed_ms : nullptr, &internal_verification_elapsed_ms);\n")
    before('        if (tuning.proof_nodes || tuning.reachable_bound || tuning.split_bound || tuning.adaptive_cuts || tuning.flat_beam) {',
           r'''        out << ",\n  \"proof_elapsed_ms\": " << proof_elapsed_ms
            << ",\n  \"internal_verification_elapsed_ms\": " << internal_verification_elapsed_ms
            << ",\n  \"search_other_elapsed_ms\": "
            << std::max(0.0, benchmark->elapsed(benchmark->finished) - proof_elapsed_ms - internal_verification_elapsed_ms);
''')
    return text


def build_timed(binaries):
    original = binaries / "learning"
    version = "learning-timed"
    dest = binaries / version
    source = timed_source((original / "topswops.cpp").read_text(encoding="utf-8"))
    if dest.exists():
        info = read_json(dest / "topswops.build.json")
        if ((dest / "topswops.cpp").read_text(encoding="utf-8") != source
                or digest(dest / "topswops") != info["binary_sha256"]):
            raise ValueError("timed source or binary changed; use a fresh --out")
        return version
    with tempfile.TemporaryDirectory(dir=binaries) as tmp:
        stage = Path(tmp) / version
        stage.mkdir()
        (stage / "topswops.cpp").write_text(source, encoding="utf-8")
        command = ["g++", *FLAGS, "-I", str(original), "topswops.cpp", "-o", "topswops"]
        subprocess.run(command, cwd=stage, check=True)
        metadata = read_json(original / "topswops.build.json")
        write_json(stage / "topswops.build.json", {
            **metadata, "argv": command, "binary_sha256": digest(stage / "topswops"),
            "compiler": subprocess.check_output(["g++", "--version"], text=True).strip(),
            "original_source_sha256": metadata["sources_sha256"]["topswops.cpp"],
            "sources_sha256": {**metadata["sources_sha256"], "topswops.cpp": digest(stage / "topswops.cpp")},
        })
        stage.rename(dest)
    return version
