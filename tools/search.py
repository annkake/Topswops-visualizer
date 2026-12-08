#!/usr/bin/env python3
"""Run beam search, import its verified result, then run terminal-state chaining."""
import argparse
from contextlib import ExitStack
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
    if not run_workers([(command, output)]):
        raise KeyboardInterrupt


def run_workers(commands, jobs=None, on_success=None):
    """Run isolated solvers, forwarding Ctrl+C so they emit their best decks."""
    limit = len(commands) if jobs is None else jobs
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
        pending = []
        while pending or (not interrupted and len(children) < len(commands)):
            for command, child in pending:
                code = child.poll()
                if code:
                    raise subprocess.CalledProcessError(code, command)
                if code == 0 and not interrupted and on_success is not None:
                    on_success(command)
            pending = [(command, child) for command, child in pending if child.returncode is None]
            while not interrupted and len(pending) < limit and len(children) < len(commands):
                command, output = commands[len(children)]
                with output.open('wb') as stream:
                    child = subprocess.Popen(command, stdout=stream,
                                             stderr=subprocess.PIPE if len(commands) > 1 else None,
                                             start_new_session=(os.name == 'posix'))
                children.append((command, child))
                pending.append((command, child))
                worker = len(children)
                if jobs is not None:
                    print(f'Worker {worker}/{len(commands)}: N={command[1]} started.', flush=True)
                if child.stderr is not None:
                    reader = threading.Thread(target=relay_log, args=(child.stderr, worker))
                    reader.start()
                    log_threads.append(reader)
                if interrupted:
                    stop(signal.SIGINT, None)
            if len(commands) == 1 and pending:
                command, child = pending[0]
                code = child.wait()
                if code:
                    raise subprocess.CalledProcessError(code, command)
                if not interrupted and on_success is not None:
                    on_success(command)
                return 1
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


def parallel_beam(command, checkpoint, directory, args, n):
    """Divide the round budget across seeds and publish the best verified result."""
    jobs = args.jobs if args.forever else min(args.jobs, args.rounds)
    commands, checkpoints = [], []
    incumbent = records.read_candidate(checkpoint) if checkpoint.exists() else None
    if incumbent is not None and len(incumbent) != n:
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
        print(f'Worker {index + 1}/{jobs}: N={n}, seed={seed}, rounds={rounds}.', flush=True)

    best = incumbent
    best_score = records.score(best) if best is not None else -1

    def consider(path):
        nonlocal best, best_score
        deck = records.read_candidate(path)
        if len(deck) != n:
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
    if best is None:
        raise KeyboardInterrupt
    print(f'Parallel beam: N={n}, score={best_score}, workers={completed}.', flush=True)
    return best


def import_and_chain(path, decks, chain_executable, depths=(), wide_chain=False):
    """Commit beam results and an optional chaining pass under the same lock."""
    with records.update_lock(path):
        verified = {} if chain_executable is not None else None
        table = records.read_table(path, verified=verified)
        messages = []
        updated = False
        for deck in sorted(decks, key=len):
            before = table.copy()
            _, actual = records.offer(table, deck)
            changed = sum(table[n][0] > before[n][0] for n in table)
            updated |= bool(changed)
            messages.append(f'Beam: N={len(deck)}, score={actual}; {changed} record(s) updated (including lift).')
        if updated:
            records.write_table(path, table)
        for message in messages:
            print(message, flush=True)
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


def deck_size(value):
    n = int(value)
    if not 1 <= n <= records.MAX_N:
        raise argparse.ArgumentTypeError(f'N must be 1..{records.MAX_N}')
    return n


def beam_command(args, path, n, checkpoint):
    command = [str(args.solver.resolve()), str(n), '--records', str(path),
               '--checkpoint', str(checkpoint), '--beam-width', str(args.beam_width),
               '--nodes', str(args.nodes), '--seed', str(args.seed)]
    command += ['--forever'] if args.forever else ['--rounds', str(args.rounds)]
    if args.diverse_beam:
        command.append('--diverse-beam')
    if args.bound_stats:
        command.append('--bound-stats')
    if args.interval_swaps:
        command.append('--interval-swaps')
    if args.initial:
        command += ['--initial', str(args.initial.resolve())]
    return command


def beam_result(output, n):
    deck = records.read_candidate(output)
    if len(deck) != n:
        raise ValueError(f'solver for N={n} returned a deck of the wrong size')
    return deck


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('sizes', nargs='*', type=deck_size, metavar='N',
                        help='one or more distinct target deck sizes, 1..512')
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument('--beam-only', action='store_true', help='search N and save improvements without chaining')
    phase.add_argument('--chain-only', action='store_true', help='run and save one all-size chaining pass without N')
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument('--rounds', type=positive, default=160, help='heuristic search rounds per size')
    duration.add_argument('--forever', action='store_true', help='run heuristic rounds until interrupted')
    parser.add_argument('--beam-width', type=positive, default=1800, help='maximum candidates retained per beam layer')
    parser.add_argument('--jobs', type=positive, default=1,
                        help='maximum concurrent solvers; for one N, divide its rounds among them')
    parser.add_argument('--diverse-beam', action='store_true',
                        help='reserve a quarter of beam slots across bands of legal reverse flip lengths')
    parser.add_argument('--bound-stats', action='store_true',
                        help='show the reverse-search pruning and memoization counts')
    parser.add_argument('--nodes', type=positive, default=12000, help='node budget for a non-beam round')
    parser.add_argument('--seed', type=int, default=1, help='unsigned 64-bit seed for the heuristic search')
    parser.add_argument('--chain-depth', type=int, choices=range(3, 10), default=6,
                        help='maximum cards added per exhaustive chain for N <= 72')
    parser.add_argument('--large-chain-depth', type=int, choices=range(3, 10), default=4,
                        help='maximum cards added per exhaustive chain for N > 72')
    parser.add_argument('--wide-chain', action='store_true',
                        help='retain up to 12 terminal layouts and try more tail patterns across sizes')
    parser.add_argument('--interval-swaps', action='store_true', help='try exchanging labels across long intervals before the beam search (N <= 72)')
    parser.add_argument('--initial', type=Path, help='additional starting permutation file for one N')
    parser.add_argument('--checkpoint', type=Path, help='keep a user-managed checkpoint file for one N')
    parser.add_argument('--records', type=Path, default=records.ROOT / 'records.tsv',
                        help='record table to read and update')
    suffix = '.exe' if os.name == 'nt' else ''
    parser.add_argument('--solver', type=Path, default=records.ROOT / 'work' / 'bin' / ('topswops' + suffix),
                        help='heuristic solver executable')
    parser.add_argument('--chain', type=Path, default=records.ROOT / 'work' / 'bin' / ('chain_seeds' + suffix),
                        help='all-size chaining executable')
    args = parser.parse_intermixed_args()
    if args.chain_only and args.sizes:
        parser.error('omit N with --chain-only')
    if not args.sizes and not args.chain_only:
        parser.error('provide N or --chain-only')
    if args.chain_only and (args.jobs != 1 or args.diverse_beam or args.bound_stats):
        parser.error('--jobs, --diverse-beam and --bound-stats apply to the beam search')
    if len(set(args.sizes)) != len(args.sizes):
        parser.error('each N may be specified only once')
    if len(args.sizes) > 1:
        if args.initial or args.checkpoint:
            parser.error('--initial and --checkpoint require a single N')
        if args.forever and args.jobs < len(args.sizes):
            parser.error('--forever requires enough --jobs to start all requested sizes')
    path = args.records.resolve()
    automatic = args.checkpoint is None
    checkpoints = []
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
            import_and_chain(path, (), chain, depths, wide_chain=args.wide_chain)
            return 0

        if not args.solver.is_file():
            raise ValueError(f'executable not found: {args.solver} (see README)')
        if args.interval_swaps and max(args.sizes) > 72:
            raise ValueError('--interval-swaps supports N <= 72')
        occupied = {path, Path(str(path) + '.lock')}
        for n in args.sizes:
            checkpoint = (args.checkpoint or default_checkpoint(path, n)).resolve()
            for target in (checkpoint, Path(str(checkpoint) + '.tmp')):
                resolved = target.resolve()
                if resolved in occupied or (target.exists() and target.samefile(path)):
                    raise ValueError(f'conflicting checkpoint path: {target}')
                occupied.add(resolved)
            if automatic:
                checkpoint.parent.mkdir(parents=True, exist_ok=True)
            checkpoints.append(checkpoint)
        # Keep each solver's progress available for retry if any task fails.
        with ExitStack() as locks:
            for checkpoint in checkpoints:
                locks.enter_context(records.update_lock(checkpoint))
            with tempfile.TemporaryDirectory(prefix='topswops-beam-') as directory:
                directory = Path(directory)
                tasks = [(beam_command(args, path, n, checkpoint), directory / f'N{n}.txt')
                         for n, checkpoint in zip(args.sizes, checkpoints)]
                if len(tasks) == 1:
                    command, output = tasks[0]
                    n = args.sizes[0]
                    if args.jobs == 1:
                        run_beam(command, output)
                        deck = beam_result(output, n)
                    else:
                        deck = parallel_beam(command, checkpoints[0], directory, args, n)
                    decks = [deck]
                else:
                    completed = run_workers(tasks, jobs=args.jobs)
                    if not completed:
                        raise KeyboardInterrupt
                    decks = [beam_result(output, n)
                             for n, (_, output) in zip(args.sizes, tasks[:completed])]
                import_and_chain(path, decks, chain, depths, wide_chain=args.wide_chain)
            if automatic:
                for checkpoint in checkpoints[:len(decks)]:
                    checkpoint.unlink(missing_ok=True)
                    Path(str(checkpoint) + '.tmp').unlink(missing_ok=True)
                print('Temporary checkpoints cleared for saved results.', flush=True)
    except KeyboardInterrupt:
        print('Interrupted. Verified results are retained.', file=sys.stderr)
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        detail = ''
        if checkpoints:
            location = checkpoints[0] if len(checkpoints) == 1 else checkpoints[0].parent
            detail = f' Checkpoint location: {location}'
        print(f'error: {error}.{detail}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
