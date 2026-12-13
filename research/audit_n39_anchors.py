"""Check alternative large fixed-point anchors of the campaign's N=39 start."""
from collections import Counter
from functools import lru_cache
from pathlib import Path

from tools.records import EXACT, validate_deck


def can_extend(cards, free, required, limit):
    """Return True/False for reachability, or None when the state budget runs out."""
    class BudgetReached(Exception):
        pass

    visited = 0

    @lru_cache(maxsize=None)
    def search(state, available, need):
        nonlocal visited
        if need == 0:
            return True
        visited += 1
        if visited > limit:
            raise BudgetReached
        moves = [i for i, value in enumerate(state, 1)
                 if i >= 2 and (value == i or (value == 0 and available & (1 << i)))]
        # Slots beyond the largest possible inverse move cannot change. The
        # inverse chain read forwards is a run of flips inside that prefix.
        largest = max(moves, default=1)
        if largest <= len(EXACT) and EXACT[largest - 1] < need:
            return False
        for k in moves:
            # Assign the kth slot if blank, then flip it to the front.
            child = (k,) + state[:k - 1][::-1] + state[k:]
            if search(child, available & ~(1 << k), need - 1):
                return True
        return False

    try:
        return search(cards, sum(1 << k for k in free), required)
    except BudgetReached:
        return None
    finally:
        search.cache_clear()


def main():
    path = Path(__file__).resolve().parents[1] / "work/record-30h/start.tsv"
    fields = next(line for line in path.read_text().splitlines() if line.startswith("39\t")).split("\t")
    states = [tuple(map(int, fields[2].split()))]
    validate_deck(states[0], 39)
    while states[-1][0] != 1:
        p = states[-1]
        k = p[0]
        states.append(p[:k][::-1] + p[k:])
    assert len(states) - 1 == int(fields[1])
    last_use = {p[0]: t for t, p in enumerate(states)}
    counts = Counter()
    for t, p in enumerate(states[:161]):
        for k in range(26, 40):
            if p[k - 1] != k or (t and k == states[t - 1][0]):
                continue
            free = {j for j in range(2, 40) if j != k and last_use.get(j, -1) < t}
            child = p[:k][::-1] + p[k:]
            symbolic = tuple(0 if value in free else value for value in child)
            verdict = can_extend(symbolic, free, t, 100_000)
            counts[verdict] += 1
            if verdict is not False:
                print(t, k, "budget reached" if verdict is None else "improvement reachable")
    print("excluded", counts[False], "inconclusive", counts[None], "reachable", counts[True])


if __name__ == "__main__":
    main()
