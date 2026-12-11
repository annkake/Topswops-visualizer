"""Independent Topswops replay and permutation validation."""

import argparse
import math
import time
from pathlib import Path


def read_permutation(path, n):
    with Path(path).open("rb") as source:
        max_bytes = 16 * n
        data = source.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("permutation file exceeds size limit")
    tokens = data.split()
    if len(tokens) != n or any(not token.isdigit() for token in tokens):
        raise ValueError(f"expected {n} integer cards")
    return [int(token) for token in tokens]


def verify(deck, n, expected_score=None, timeout_seconds=5):
    deadline = time.monotonic() + timeout_seconds
    if (not 1 <= n <= 1000 or len(deck) != n or any(type(card) is not int for card in deck) or
            sorted(deck) != list(range(1, n + 1))):
        raise ValueError(f"expected a permutation of 1..{n}")
    state = list(deck)
    steps = 0
    while (k := state[0]) != 1:
        if steps % 256 == 0 and time.monotonic() >= deadline:
            raise TimeoutError("permutation verification timed out")
        if expected_score is not None and steps >= expected_score:
            raise ValueError(f"replayed score exceeds {expected_score}")
        state[:k] = state[k - 1::-1]
        steps += 1
    if time.monotonic() >= deadline:
        raise TimeoutError("permutation verification timed out")
    if expected_score is not None and steps != expected_score:
        raise ValueError(f"replayed score {steps} differs from {expected_score}")
    return steps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("n", type=int)
    parser.add_argument("permutation", type=Path)
    parser.add_argument("--score", type=int)
    parser.add_argument("--timeout-seconds", type=float, default=5)
    args = parser.parse_args()
    if not 1 <= args.n <= 1000 or not math.isfinite(args.timeout_seconds) or args.timeout_seconds <= 0:
        parser.error("N must be 1..1000 and timeout must be positive and finite")
    try:
        print(verify(read_permutation(args.permutation, args.n), args.n, args.score, args.timeout_seconds))
    except (ValueError, OSError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
