#!/usr/bin/env python3
"""Verify and update the public Topswops record table (standard library only)."""
import argparse
from array import array
from contextlib import contextmanager
from pathlib import Path
import os
import tempfile
import sys

ROOT = Path(__file__).resolve().parent.parent
MAX_N = 512
MAX_SCORE = 2**53 - 1  # JS exact integer range; not a simulation step limit.
EXACT = (0, 1, 2, 4, 7, 10, 16, 22, 30, 38, 51, 65, 80, 101, 113, 139, 159, 191, 221, 249, 282)
HEADER = '# N\tscore\tpermutation (1-based, space separated)\n'


def validate_deck(deck, n):
    if not 1 <= n <= MAX_N or len(deck) != n or set(deck) != set(range(1, n + 1)):
        raise ValueError(f'N={n}: expected a permutation of 1..N')


def replay(deck):
    # Card labels fit in unsigned shorts. Copy a reversed prefix directly
    # from the compact array, with a single slice instead of two list copies.
    deck = array('H', deck)
    steps = 0
    while deck[0] != 1:
        k = deck[0]
        deck[:k] = deck[k - 1::-1]
        steps += 1
    return steps, tuple(deck)


def score(deck):
    return replay(deck)[0]


def lift(deck):
    return (len(deck) + 1, *reversed(deck))


def validate_score(n, value):
    if not 0 <= value <= MAX_SCORE:
        raise ValueError(f'N={n}: score outside safe integer range')
    if n <= len(EXACT) and value != EXACT[n - 1]:
        raise ValueError(f'N={n}: record must equal verified maximum {EXACT[n - 1]}')


def read_table(path, *, verified=None):
    """Validate the table, optionally reusing exact rows verified by this caller."""
    records = {}
    with path.open(encoding='ascii') as stream:
        for line_no, line in enumerate(stream, 1):
            if line.startswith('#') or not line.strip():
                continue
            try:
                n_text, s_text, p_text = line.rstrip('\n').split('\t')
                n, value = int(n_text), int(s_text)
                deck = tuple(map(int, p_text.split()))
                validate_deck(deck, n)
                validate_score(n, value)
                if n in records:
                    raise ValueError('duplicate N')
                records[n] = (value, deck)
            except ValueError as error:
                raise ValueError(f'{path}:{line_no}: {error}') from error
    if set(records) != set(range(1, MAX_N + 1)):
        raise ValueError('record table must contain every N from 1 to 512')
    # A chain reaches the smaller deck's verified terminal after exactly its
    # recorded number of moves. Replay only the new suffix if the whole prefix
    # satisfies this identity. All other permutations receive a complete replay.
    terminals = {}
    ones = {n: deck.index(1) for n, (_, deck) in records.items()}
    for n in range(1, MAX_N + 1):
        value, deck = records[n]
        row = (value, deck)
        cached = verified.get(n) if verified is not None else None
        previous = records.get(n - 1)
        if cached is not None and cached[0] == row:
            actual, terminal = value, cached[1]
        elif previous and deck == lift(previous[1]):
            actual = previous[0] + 1
            terminal = (*terminals[n - 1], n)
        else:
            start, prefix = deck, 0
            # A few reverse moves may have been prepended to a chain. Peel
            # those moves and test the exact prefix before using a shortcut.
            for skipped in range(33):
                # The long-tail search can attach up to 80 cards in one chain.
                for m in range(n - 1, max(0, n - 81), -1):
                    base_score, base = records[m]
                    slot = ones[m]
                    first = start[slot]
                    if (first == 1 or first > m) and start[:slot] == base[:slot] and start[slot + 1:m] == base[slot + 1:]:
                        start = (first, *terminals[m][1:], *start[m:])
                        prefix += base_score
                        break
                else:
                    k = start[0]
                    if k != 1 and skipped < 32:
                        start = start[:k][::-1] + start[k:]
                        prefix += 1
                        continue
                break
            tail, terminal = replay(start)
            actual = prefix + tail
        terminals[n] = terminal
        if actual != value:
            raise ValueError(f'N={n}: score {value} != actual {actual}')
        if previous and value < previous[0] + 1:
            raise ValueError(f'N={n}: record is weaker than the preceding lifted record')
        if verified is not None:
            verified[n] = (row, terminal)
    return records


def propagate(records, n):
    for size in range(n + 1, MAX_N + 1):
        previous_score, previous_deck = records[size - 1]
        candidate = previous_score + 1
        if candidate > records[size][0]:
            validate_score(size, candidate)
            records[size] = (candidate, lift(previous_deck))


def offer(records, deck):
    n = len(deck)
    validate_deck(deck, n)
    actual = score(deck)
    if n <= len(EXACT) and actual > EXACT[n - 1]:
        raise ValueError('candidate contradicts exact maximum')
    if actual <= records[n][0]:
        return False, actual
    validate_score(n, actual)
    records[n] = (actual, deck)
    propagate(records, n)
    return True, actual


def write_table(path, records):
    # Atomic replacement avoids exposing a partially written record table.
    fd, temp = tempfile.mkstemp(prefix='.records-', dir=path.parent, text=True)
    try:
        with os.fdopen(fd, 'w', encoding='ascii', newline='\n') as stream:
            stream.write(HEADER)
            for n, (value, deck) in sorted(records.items()):
                stream.write(f'{n}\t{value}\t' + ' '.join(map(str, deck)) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextmanager
def update_lock(path):
    lock = path.with_name(path.name + '.lock')
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def read_candidate(path):
    # Checkpoints are small plain-text permutations, not executable code.
    with path.open('rb') as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError(f'{path}: candidate exceeds 4096 bytes')
    deck = tuple(map(int, raw.decode('ascii').split()))
    validate_deck(deck, len(deck))
    return deck


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=Path, default=ROOT / 'records.tsv')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('check')
    importer = commands.add_parser('import', help='merge one or more solver checkpoint/output files')
    importer.add_argument('files', type=Path, nargs='+')
    show = commands.add_parser('show')
    show.add_argument('n', type=int)
    args = parser.parse_args()
    try:
        if args.command == 'import':
            with update_lock(args.records):
                table = read_table(args.records)
                before = table.copy()
                for file in args.files:
                    deck = read_candidate(file)
                    improved, actual = offer(table, deck)
                    print(f'{file}: N={len(deck)} score={actual} ({"updated" if improved else "unchanged"})')
                changed = sum(table[n] != before[n] for n in table)
                if changed:
                    write_table(args.records, table)
                print(f'{changed} record(s) updated')
        else:
            table = read_table(args.records)
            if args.command == 'check':
                print(f'OK: {len(table)} verified records')
            else:
                if args.n not in table:
                    raise ValueError('N must be 1..512')
                value, deck = table[args.n]
                print(' '.join(map(str, deck)))
                print(f'N={args.n} score={value}', file=sys.stderr)
    except (OSError, ValueError) as error:
        parser.exit(1, f'error: {error}\n')


if __name__ == '__main__':
    main()
