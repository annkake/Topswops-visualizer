from itertools import permutations
from pathlib import Path
import subprocess
import tempfile
import unittest


SOLVER = Path(__file__).resolve().parents[1] / 'work' / 'bin' / 'topswops'


def flips(deck):
    deck = list(deck)
    moves = []
    while deck[0] != 1:
        k = deck[0]
        moves.append(k)
        deck[:k] = reversed(deck[:k])
    return tuple(moves)


@unittest.skipUnless(SOLVER.is_file(), 'build the C++ solver with make')
class FixedSuffixTests(unittest.TestCase):
    def test_conditional_maximum_matches_all_eight_card_permutations(self):
        reference = (3, 1, 4, 5, 7, 8, 6, 2)
        moves = flips(reference)
        all_runs = [flips(p) for p in permutations(range(1, 9))]
        with tempfile.TemporaryDirectory() as directory:
            initial = Path(directory) / 'initial.txt'
            initial.write_text(' '.join(map(str, reference)))
            for count in (0, 1, 4, len(moves)):
                with self.subTest(count=count):
                    suffix = moves[len(moves) - count:]
                    expected = max(len(run) for run in all_runs if run[len(run) - count:] == suffix)
                    result = subprocess.run([SOLVER, '8', '--initial', initial, '--keep-suffix', str(count)],
                                            cwd=directory, text=True, capture_output=True, check=True)
                    deck = tuple(map(int, result.stdout.split()))
                    self.assertEqual(sorted(deck), list(range(1, 9)))
                    run = flips(deck)
                    self.assertEqual(len(run), expected)
                    self.assertEqual(run[len(run) - count:], suffix)
                    self.assertIn(f'optimal with the last {count} moves fixed: {expected}', result.stderr)

    def test_incompatible_checkpoint_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            initial = Path(directory) / 'initial.txt'
            initial.write_text('3 1 4 5 7 8 6 2')
            checkpoint = Path(directory) / 'saved.txt'
            previous = '1 2 3 4 5 6 7 8'
            checkpoint.write_text(previous)
            result = subprocess.run([SOLVER, '8', '--initial', initial, '--keep-suffix', '4',
                                     '--checkpoint', checkpoint], cwd=directory, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('checkpoint does not share', result.stderr)
            self.assertEqual(checkpoint.read_text(), previous)

    def test_memoized_upper_bound_preserves_conditional_optimum(self):
        reference = (3, 5, 4, 2, 7, 6, 1)
        suffix = flips(reference)[-3:]
        expected = max(len(run) for p in permutations(range(1, 8))
                       if (run := flips(p))[-3:] == suffix)
        with tempfile.TemporaryDirectory() as directory:
            initial = Path(directory) / 'initial.txt'
            initial.write_text(' '.join(map(str, reference)))
            result = subprocess.run([SOLVER, '7', '--initial', initial, '--keep-suffix', '3', '--bound-stats'],
                                    cwd=directory, text=True, capture_output=True, check=True)
        run = flips(tuple(map(int, result.stdout.split())))
        self.assertEqual((len(run), run[-3:]), (expected, suffix))
        self.assertRegex(result.stderr, r'exact=[1-9]\d* memo hits=[1-9]\d*')
