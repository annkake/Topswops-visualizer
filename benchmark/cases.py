import hashlib
from pathlib import Path

if __package__:
    from .common import integer, keys, read_json
else:
    from common import integer, keys, read_json


PRESETS = Path(__file__).with_name("presets.json")


def generate(n_values, repeats, master_seed, split):
    cases = []
    for n in n_values:
        for repeat in range(repeats):
            key = f"topswops-case-v1:{master_seed}:{split}:{n}:{repeat}".encode()
            seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
            cases.append({"case_id": f"n{n}-r{repeat}", "n": n, "repeat_id": repeat, "seed": seed})
    return cases


def load_preset(path, name, master_seed, time_override=None, node_override=None):
    data = read_json(path)
    keys(data, {"standard_n", "presets"}, "preset file")
    presets = data.get("presets")
    if not isinstance(presets, dict) or name not in presets:
        raise ValueError(f"unknown preset: {name}")
    preset = presets[name]
    keys(preset, {"n", "repeats", "time_limit_ms", "max_generated_nodes"}, "preset")
    sizes = data.get("standard_n") if preset.get("n") == "standard" else preset.get("n")
    if not isinstance(sizes, list) or not sizes:
        raise ValueError("preset N must be a nonempty list or 'standard'")
    sizes = [integer(n, "N", 1, 1000) for n in sizes]
    if len(set(sizes)) != len(sizes):
        raise ValueError("preset N must be unique")
    repeats = integer(preset.get("repeats"), "repeats", 1)
    time_ms = preset.get("time_limit_ms") if time_override is None else time_override
    nodes = preset.get("max_generated_nodes") if node_override is None else node_override
    if node_override is not None and time_override is None:
        time_ms = None
    if time_ms is not None:
        integer(time_ms, "time_limit_ms", 1)
    if nodes is not None:
        integer(nodes, "max_generated_nodes")
    if time_ms is None and nodes is None:
        raise ValueError("preset must set at least one budget")
    return {"time_limit_ms": time_ms, "max_generated_nodes": nodes}, generate(sizes, repeats, master_seed, name)
