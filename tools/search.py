#!/usr/bin/env python3
"""Run beam search, import its verified result, then run terminal-state chaining."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from . import records


def run_beam(command, output):
    run_workers([(command, output)])


def run_workers(commands):
    """Run isolated solvers, forwarding Ctrl+C so they emit their best decks."""
    children = []
    log_threads = []
    log_lock = threading.Lock()
    interrupted = False

    def relay_log(stream, worker):
        with stream:
            for line in stream:
                with log_lock:
                    sys.stderr.write(f'[worker {worker}] {line.decode(errors="replace")}')
                    sys.stderr.flush()

    def stop(signum, _frame):
        nonlocal interrupted
        interrupted = True
        for _, child in children:
            try:
                if child.poll() is None:
                    if os.name == 'posix':
                        child.send_signal(signum)
                    elif signum != signal.SIGINT:
                        child.terminate()
            except ProcessLookupError:
                pass

    previous = signal.signal(signal.SIGINT, stop)
    try:
        for command, output in commands:
            if interrupted and children:
                break
            with output.open('wb') as stream:
                child = subprocess.Popen(command, stdout=stream,
                                         stderr=subprocess.PIPE if len(commands) > 1 else None,
                                         start_new_session=(os.name == 'posix'))
            children.append((command, child))
            if child.stderr is not None:
                reader = threading.Thread(target=relay_log, args=(child.stderr, len(children)))
                reader.start()
                log_threads.append(reader)
            if interrupted:
                stop(signal.SIGINT, None)

        if len(children) == 1:
            command, child = children[0]
            code = child.wait()
            if code:
                raise subprocess.CalledProcessError(code, command)
            return 1

        pending = children.copy()
        while pending:
            for command, child in pending:
                code = child.poll()
                if code:
                    raise subprocess.CalledProcessError(code, command)
            pending = [(command, child) for command, child in pending if child.returncode is None]
            if pending:
                time.sleep(0.05)
        return len(children)
    finally:
        try:
            if any(child.poll() is None for _, child in children):
                stop(signal.SIGTERM, None)
                deadline = time.monotonic() + 5
                for _, child in children:
                    try:
                        child.wait(timeout=max(0, deadline - time.monotonic()))
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
            for reader in log_threads:
                reader.join()
        finally:
            signal.signal(signal.SIGINT, previous)


def parallel_beam(command, checkpoint, directory, args):
    """Divide the round budget across seeds and publish the best verified result."""
    jobs = args.jobs if args.forever else min(args.jobs, args.rounds)
    commands, checkpoints = [], []
    incumbent = records.read_candidate(checkpoint) if checkpoint.exists() else None
    if incumbent is not None and len(incumbent) != args.n:
        raise ValueError('checkpoint has the wrong number of cards')
    for index in range(jobs):
        private = directory / f'checkpoint-{index}.txt'
        output = directory / f'result-{index}.txt'
        worker = command.copy()
        seed = (args.seed + index) % (1 << 64)
        worker[worker.index('--seed') + 1] = str(seed)
        worker[worker.index('--checkpoint') + 1] = str(private)
        rounds = 'forever'
        if not args.forever:
            share, extra = divmod(args.rounds, jobs)
            rounds = str(share + (index < extra))
            worker[worker.index('--rounds') + 1] = rounds
        if index and args.interval_swaps:
            worker.remove('--interval-swaps')
        if incumbent is not None:
            shutil.copyfile(checkpoint, private)
        commands.append((worker, output))
        checkpoints.append(private)
        print(f'Worker {index + 1}/{jobs}: N={args.n}, seed={seed}, rounds={rounds}.', flush=True)

    best = incumbent
    best_score = records.score(best) if best is not None else -1

    def consider(path):
        nonlocal best, best_score
        deck = records.read_candidate(path)
        if len(deck) != args.n:
            raise ValueError(f'{path}: solver returned a deck of the wrong size')
        score = records.score(deck)
        if score > best_score:
            best, best_score = deck, score

    try:
        completed = run_workers(commands)
        for _, output in commands[:completed]:
            consider(output)
    except (OSError, ValueError, subprocess.CalledProcessError):
        # Keep progress from other workers if one solver or its output fails.
        for path in checkpoints:
            try:
                consider(path)
            except (OSError, ValueError):
                continue
        raise
    finally:
        if best is not None and best != incumbent:
            temporary = checkpoint.with_name(checkpoint.name + '.tmp')
            temporary.write_text(' '.join(map(str, best)) + '\n', encoding='ascii')
            temporary.replace(checkpoint)
    print(f'Parallel beam: N={args.n}, score={best_score}, workers={completed}.', flush=True)
    return best


def import_and_chain(path, deck, chain_executable, depths=(), wide_chain=False):
    """Commit a beam result, a chaining pass, or both under the same lock."""
    with records.update_lock(path):
        verified = {} if chain_executable is not None else None
        table = records.read_table(path, verified=verified)
        if deck is not None:
            before = table.copy()
            _, actual = records.offer(table, deck)
            changed = sum(table[n][0] > before[n][0] for n in table)
            if changed:
                records.write_table(path, table)
            print(f'Beam: N={len(deck)}, score={actual}; {changed} record(s) updated (including lift).', flush=True)
        if chain_executable is None:
            return

        # Never redirect to the source table. A failed, interrupted or invalid
        # chaining run leaves the already-verified beam update intact.
        print('Chaining: searching all sizes N=1..512.', flush=True)
        with tempfile.TemporaryDirectory(prefix='topswops-chain-') as directory:
            candidate = Path(directory) / 'chained.tsv'
            with candidate.open('wb') as stream:
                command = [str(chain_executable), str(path), *map(str, depths)]
                if wide_chain:
                    command.append('--wide-chain')
                subprocess.run(command, stdout=stream, check=True)
            improved = records.read_table(candidate, verified=verified)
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
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('n', nargs='?', type=int, choices=range(1, records.MAX_N + 1), metavar='N',
                        help='target deck size, 1..512')
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument('--beam-only', action='store_true', help='search N and save improvements without chaining')
    phase.add_argument('--chain-only', action='store_true', help='run and save one all-size chaining pass without N')
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument('--rounds', type=positive, default=160, help='number of heuristic search rounds')
    duration.add_argument('--forever', action='store_true', help='run heuristic rounds until interrupted')
    parser.add_argument('--beam-width', type=positive, default=1800, help='maximum candidates retained per beam layer')
    parser.add_argument('--jobs', type=positive, default=1, help='parallel solver processes sharing the round budget')
    parser.add_argument('--diverse-beam', action='store_true',
                        help='reserve a quarter of beam slots across bands of legal reverse flip lengths')
    parser.add_argument('--nodes', type=positive, default=12000, help='node budget for a non-beam round')
    parser.add_argument('--seed', type=int, default=1, help='unsigned 64-bit seed for the heuristic search')
    parser.add_argument('--chain-depth', type=int, choices=range(3, 10), default=6,
                        help='maximum cards added per exhaustive chain for N <= 72')
    parser.add_argument('--large-chain-depth', type=int, choices=range(3, 10), default=4,
                        help='maximum cards added per exhaustive chain for N > 72')
    parser.add_argument('--wide-chain', action='store_true',
                        help='retain up to 12 terminal layouts and try more tail patterns across sizes')
    parser.add_argument('--interval-swaps', action='store_true', help='try exchanging labels across long intervals before the beam search (N <= 72)')
    parser.add_argument('--initial', type=Path, help='text file containing an additional starting permutation')
    parser.add_argument('--checkpoint', type=Path, help='keep a user-managed checkpoint instead of the automatic one')
    parser.add_argument('--records', type=Path, default=records.ROOT / 'records.tsv',
                        help='record table to read and update')
    suffix = '.exe' if os.name == 'nt' else ''
    parser.add_argument('--solver', type=Path, default=records.ROOT / 'work' / 'bin' / ('topswops' + suffix),
                        help='heuristic solver executable')
    parser.add_argument('--chain', type=Path, default=records.ROOT / 'work' / 'bin' / ('chain_seeds' + suffix),
                        help='all-size chaining executable')
    args = parser.parse_args()
    if args.chain_only and args.n is not None:
        parser.error('omit N with --chain-only')
    if args.n is None and not args.chain_only:
        parser.error('provide N or --chain-only')
    if args.chain_only and (args.jobs != 1 or args.diverse_beam):
        parser.error('--jobs and --diverse-beam apply to the beam search')
    path = args.records.resolve()
    automatic = args.checkpoint is None
    checkpoint = None
    try:
        if not 0 <= args.seed < 2**64:
            raise ValueError('seed must be an unsigned 64-bit integer')
        if not path.is_file():
            raise ValueError(f'record table not found: {path}')
        chain = None if args.beam_only else args.chain.resolve()
        if chain is not None and not chain.is_file():
            raise ValueError(f'executable not found: {chain} (see README)')
        depths = (args.chain_depth, args.large_chain_depth)
        if args.chain_only:
            import_and_chain(path, None, chain, depths, wide_chain=args.wide_chain)
            return 0

        if not args.solver.is_file():
            raise ValueError(f'executable not found: {args.solver} (see README)')
        checkpoint = (args.checkpoint or default_checkpoint(path, args.n)).resolve()
        for target in (checkpoint, Path(str(checkpoint) + '.tmp')):
            if target.resolve() in (path, Path(str(path) + '.lock')) or (target.exists() and target.samefile(path)):
                raise ValueError('checkpoint must not overwrite the record table or its lock')
        if automatic:
            checkpoint.parent.mkdir(parents=True, exist_ok=True)
        command = [str(args.solver.resolve()), str(args.n), '--records', str(path),
                   '--checkpoint', str(checkpoint), '--beam-width', str(args.beam_width),
                   '--nodes', str(args.nodes), '--seed', str(args.seed)]
        command += ['--forever'] if args.forever else ['--rounds', str(args.rounds)]
        if args.diverse_beam:
            command.append('--diverse-beam')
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
                if args.jobs == 1:
                    output = Path(directory) / 'result.txt'
                    run_beam(command, output)
                    deck = records.read_candidate(output)
                    if len(deck) != args.n:
                        raise ValueError('solver returned a deck of the wrong size')
                else:
                    deck = parallel_beam(command, checkpoint, Path(directory), args)
                import_and_chain(path, deck, chain, depths, wide_chain=args.wide_chain)
            if automatic:
                checkpoint.unlink(missing_ok=True)
                Path(str(checkpoint) + '.tmp').unlink(missing_ok=True)
                print('Temporary checkpoint removed; verified records retained.', flush=True)
    except KeyboardInterrupt:
        print('Interrupted. Verified results are retained.', file=sys.stderr)
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        detail = f' Checkpoint: {checkpoint}' if checkpoint is not None else ''
        print(f'error: {error}.{detail}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
