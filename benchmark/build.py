"""Build the reference solver and record the actual compiler invocation."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from common import atomic_text, digest, write_json
from legacy import REVISIONS, SOURCE, instrument


def main():
    binary = Path(sys.argv[1]).resolve()
    compiler = sys.argv[2:]
    root = Path(__file__).resolve().parent.parent
    revision = REVISIONS.get(binary.name)
    header = "solver/benchmark.hpp"
    with tempfile.TemporaryDirectory(dir=binary.parent) as target:
        temporary_binary = Path(target) / binary.name
        if revision:
            original = subprocess.check_output(["git", "show", f"{revision}:{SOURCE}"], cwd=root)
            code = instrument(original.decode(), revision)
            generated = Path(target) / f"{binary.name}.cpp"
            generated.write_text(code, encoding="utf-8")
            command = [*compiler, "-I", "solver", "-I", "benchmark/solvers", str(generated), "-o", str(temporary_binary)]
            sources = {path: digest(root / path) for path in (header, "benchmark/solvers/legacy.hpp", "benchmark/legacy.py")}
            sources[f"{revision}:{SOURCE}"] = hashlib.sha256(original).hexdigest()
            sources[str(binary.with_suffix(".cpp").relative_to(root))] = digest(generated)
        else:
            command = [*compiler, SOURCE, "-o", str(temporary_binary)]
            sources = {path: digest(root / path) for path in (SOURCE, header, "solver/comparison.hpp", "solver/terminal_chain.hpp")}
        subprocess.run(command, cwd=root, check=True)
        info = {
            "argv": command,
            "cwd": str(root),
            "compiler": subprocess.check_output([compiler[0], "--version"], text=True).strip(),
            "git_commit": revision or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
            "sources_sha256": sources,
            "binary_sha256": digest(temporary_binary),
        }
        if revision:
            atomic_text(binary.with_suffix(".cpp"), lambda out: out.write(code))
        os.replace(temporary_binary, binary)
        write_json(binary.with_suffix(".build.json"), info)


if __name__ == "__main__":
    main()
