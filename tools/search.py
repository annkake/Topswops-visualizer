#!/usr/bin/env python3
"""Run beam search, import its verified result, then run terminal-state chaining."""
import argparse
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

from . import records


def run_beam(command, output):
    """Allow the C++ solver to finish and emit its best deck on Ctrl+C."""
    child = None
    interrupted = False

    def stop(signum, _frame):
        nonlocal interrupted
        interrupted = True
        if os.name == 'posix' and child is not None and child.poll() is None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    previous = signal.signal(signal.SIGINT, stop)
    try:
        with output.open('wb') as stream:
            child = subprocess.Popen(command, stdout=stream,
                                     start_new_session=(os.name == 'posix'))
            if interrupted and os.name == 'posix':
                stop(signal.SIGINT, None)
            code = child.wait()
        if code != 0:
            raise subprocess.CalledProcessError(code, command)
    finally:
        signal.signal(signal.SIGINT, previous)


def import_and_chain(path, deck, chain_executable, depths=(), wide_chain=False):
    """Serialize updates. Preserve the beam improvement even if chaining fails."""
    with records.update_lock(path):
        table = records.read_table(path)
        before = table.copy()
        _, actual = records.offer(table, deck)
        changed = sum(table[n][0] > before[n][0] for n in table)
        if changed:
            records.write_table(path, table)
        print(f'Beam: N={len(deck)}, score={actual}; {changed} record(s) updated (including lift).', flush=True)

        # Never redirect to the source table. A failed, interrupted or invalid
        # chaining run leaves the already-verified beam update intact.
        with tempfile.TemporaryDirectory(prefix='topswops-chain-') as directory:
            candidate = Path(directory) / 'chained.tsv'
            with candidate.open('wb') as stream:
                command = [str(chain_executable), str(path), *map(str, depths)]
                if wide_chain:
                    command.append('--wide-chain')
                subprocess.run(command, stdout=stream, check=True)
            improved = records.read_table(candidate)
            if any(improved[n][0] < table[n][0] for n in table):
                raise ValueError('chaining would decrease an existing record')
            # Keep the incumbent deck on ties to minimize unnecessary changes.
            for n in table:
                if improved[n][0] == table[n][0]:
                    improved[n] = table[n]
            changed = sum(improved[n][0] > table[n][0] for n in table)
            if changed:
                records.write_table(path, improved)
            print(f'Chaining: {changed} record(s) updated. All {len(table)} records verified.', flush=True)


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def default_checkpoint(path, n):
    # Isolate experimental record tables and avoid collisions across N.
    key = hashlib.sha256(os.fsencode(path.resolve())).hexdigest()[:24]
    return records.ROOT / 'work' / 'checkpoints' / key / f'N{n}.txt'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('n', type=int, choices=range(1, records.MAX_N + 1), metavar='N')
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument('--rounds', type=positive, default=160)
    duration.add_argument('--forever', action='store_true')
    parser.add_argument('--beam-width', type=positive, default=1800)
    parser.add_argument('--nodes', type=positive, default=12000)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--chain-depth', type=int, choices=range(3, 10), default=6,
                        help='maximum cards added per exhaustive chain for N <= 72 (default 6)')
    parser.add_argument('--large-chain-depth', type=int, choices=range(3, 10), default=4,
                        help='maximum cards added per exhaustive chain for N > 72 (default 4)')
    parser.add_argument('--wide-chain', action='store_true',
                        help='retain up to 12 terminal layouts and try more tail patterns across sizes')
    parser.add_argument('--interval-swaps', action='store_true', help='try exchanging labels across long intervals before the beam search (N <= 72)')
    parser.add_argument('--initial', type=Path)
    parser.add_argument('--checkpoint', type=Path, help='keep a user-managed checkpoint instead of the automatic one')
    parser.add_argument('--records', type=Path, default=records.ROOT / 'records.tsv')
    suffix = '.exe' if os.name == 'nt' else ''
    parser.add_argument('--solver', type=Path, default=records.ROOT / 'work' / 'bin' / ('topswops' + suffix))
    parser.add_argument('--chain', type=Path, default=records.ROOT / 'work' / 'bin' / ('chain_seeds' + suffix))
    args = parser.parse_args()
    path = args.records.resolve()
    automatic = args.checkpoint is None
    checkpoint = (args.checkpoint or default_checkpoint(path, args.n)).resolve()
    try:
        if not 0 <= args.seed < 2**64:
            raise ValueError('seed must be an unsigned 64-bit integer')
        for executable in (args.solver, args.chain):
            if not executable.is_file():
                raise ValueError(f'executable not found: {executable} (see README)')
        if not path.is_file():
            raise ValueError(f'record table not found: {path}')
        for target in (checkpoint, Path(str(checkpoint) + '.tmp')):
            if target.resolve() in (path, Path(str(path) + '.lock')) or (target.exists() and target.samefile(path)):
                raise ValueError('checkpoint must not overwrite the record table or its lock')
        if automatic:
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
        command = [str(args.solver.resolve()), str(args.n), '--records', str(path),
                   '--checkpoint', str(checkpoint), '--beam-width', str(args.beam_width),
                   '--nodes', str(args.nodes), '--seed', str(args.seed)]
        command += ['--forever'] if args.forever else ['--rounds', str(args.rounds)]
        if args.interval_swaps:
            if args.n > 72:
                raise ValueError('--interval-swaps supports N <= 72')
            command.append('--interval-swaps')
        if args.initial:
            command += ['--initial', str(args.initial.resolve())]
        # The checkpoint (including its .tmp) has exactly one writer at a time.
        # A failed run keeps its checkpoint for automatic recovery on the next run.
        with records.update_lock(checkpoint):
            with tempfile.TemporaryDirectory(prefix='topswops-beam-') as directory:
                output = Path(directory) / 'result.txt'
                run_beam(command, output)
                deck = records.read_candidate(output)
                if len(deck) != args.n:
                    raise ValueError('solver returned a deck of the wrong size')
                import_and_chain(path, deck, args.chain.resolve(), (args.chain_depth, args.large_chain_depth),
                                 wide_chain=args.wide_chain)
            if automatic:
                checkpoint.unlink(missing_ok=True)
                Path(str(checkpoint) + '.tmp').unlink(missing_ok=True)
                print('Temporary checkpoint removed; verified records retained.', flush=True)
    except KeyboardInterrupt:
        print('Interrupted. Verified records and the checkpoint are retained.', file=sys.stderr)
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f'error: {error}. Checkpoint: {checkpoint}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
