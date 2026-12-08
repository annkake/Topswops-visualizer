"""Search a shard of deck sizes and save transferable candidate permutations."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess

from . import records
from .search import deck_size, positive, run_workers


def search_limits(n):
    # The visualizer uses this inverse beam width. Shrink the DFS budget
    # separately because a node can replay a long continuation.
    width = max(8, min(128, 6000 // n))
    for upper, nodes, pivot, extra_depth in (
        (63, 1800 + n, 400, 256), (127, 1024, 240, 128),
        (255, 512, 160, 64), (383, 192, 120, 48), (512, 64, 96, 32),
    ):
        if n <= upper:
            return width, nodes, pivot, extra_depth


def shard_arg(value):
    try:
        index, count = map(int, value.split('/'))
        if 1 <= index <= count:
            return index, count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError('expected shard I/K with 1 <= I <= K')


def run(args, sizes, directory):
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / 'out'
    out.mkdir(exist_ok=True)
    markers = directory / 'done'
    markers.mkdir(exist_ok=True)

    with records.update_lock(directory / 'sweep'):
        snapshot = directory / 'records.tsv'
        manifest = directory / 'plan.json'
        config = {
            'profile': 1,
            'rounds': args.rounds,
            'seed': args.seed,
            'tasks': [[n, *search_limits(n)] for n in sizes],
        }
        if manifest.exists():
            config['records_sha256'] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
            if json.loads(manifest.read_text()) != config:
                raise ValueError(f'sweep settings changed for {directory}; choose a new --batch')
        else:
            if not snapshot.exists():
                with snapshot.with_suffix('.tmp').open('wb') as stream:
                    with args.records.open('rb') as source:
                        shutil.copyfileobj(source, stream)
                snapshot.with_suffix('.tmp').replace(snapshot)
            config['records_sha256'] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
            temporary = manifest.with_suffix('.tmp')
            temporary.write_text(json.dumps(config, indent=2) + '\n')
            temporary.replace(manifest)

        print(f'Input SHA-256: {config["records_sha256"]}', flush=True)
        solver = records.ROOT / 'work/bin/topswops'
        commands = []
        for n in sizes:
            candidate = out / f'N{n:03d}.txt'
            marker = markers / str(n)
            if marker.exists() and candidate.is_file():
                continue
            marker.unlink(missing_ok=True)
            width, nodes, pivot, extra_depth = search_limits(n)
            command = [str(solver), str(n), '--records', str(snapshot),
                       '--checkpoint', str(candidate), '--rounds', str(args.rounds),
                       '--seed', str(args.seed), '--beam-width', str(width),
                       '--nodes', str(nodes), '--pivot-limit', str(pivot),
                       '--beam-extra-depth', str(extra_depth), '--diverse-beam', '--round-checkpoint']
            commands.append((command, Path(os.devnull)))

        print(f'{directory}: {len(commands)} pending / {len(sizes)} sizes, jobs={args.jobs}.', flush=True)
        if not commands:
            return
        subprocess.run(['make', 'work/bin/topswops'], cwd=records.ROOT, check=True)

        finished = len(sizes) - len(commands)

        def mark_success(command):
            nonlocal finished
            n = int(command[1])
            candidate = out / f'N{n:03d}.txt'
            if len(records.read_candidate(candidate)) != n:
                raise ValueError(f'{candidate}: wrong deck size')
            (markers / str(n)).touch()
            finished += 1
            print(f'N={n} complete ({finished}/{len(sizes)}). Candidate: {candidate}', flush=True)

        run_workers(commands, jobs=args.jobs, on_success=mark_success)
        print(f'{finished}/{len(sizes)} sizes complete. Candidates: {out}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--machine', default=socket.gethostname(), help='name used in the output directory')
    parser.add_argument('--batch', default='01', help='identifier for a set of run settings')
    parser.add_argument('--shard', type=shard_arg, default=(1, 1), metavar='I/K', help='1-based shard number and total shards')
    parser.add_argument('--jobs', type=positive, default=4, help='maximum simultaneous sizes')
    parser.add_argument('--rounds', type=positive, default=10000, help='search rounds per N')
    parser.add_argument('--seed', type=int, default=17, help='solver seed for each N')
    parser.add_argument('--min-n', type=deck_size, default=22, help='inclusive lower size')
    parser.add_argument('--max-n', type=deck_size, default=512, help='inclusive upper size')
    parser.add_argument('--records', type=Path, default=records.ROOT / 'records.tsv', help='input table copied on the first run')
    parser.add_argument('--plan', action='store_true', help='list assigned sizes and budgets')
    args = parser.parse_args()
    if args.min_n > args.max_n:
        parser.error('--min-n must be at most --max-n')
    if not 0 <= args.seed < 2**64:
        parser.error('--seed must be an unsigned 64-bit integer')
    if not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name) for name in (args.machine, args.batch)):
        parser.error('--machine and --batch must be simple names')

    index, count = args.shard
    sizes = list(range(args.min_n + index - 1, args.max_n + 1, count))[::-1]
    if args.plan:
        print('N\tbeam_width\tnodes\tpivot_limit\tbeam_extra_depth\trounds\tseed')
        for n in sizes:
            print(n, *search_limits(n), args.rounds, args.seed, sep='\t')
        return 0

    try:
        directory = records.ROOT / 'work/runs' / f'{args.machine}-{args.batch}'
        run(args, sizes, directory)
    except KeyboardInterrupt:
        print('Interrupted. Solver checkpoints remain available.')
        return 130
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'error: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
