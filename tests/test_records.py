import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import records


class RecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = records.read_table(records.ROOT / 'records.tsv')

    def baseline(self):
        table = {n: self.original[n] for n in range(1, 22)}
        for n in range(22, 513):
            value, deck = table[n - 1]
            table[n] = (value + 1, records.lift(deck))
        return table

    def test_update_propagates_only_improvements(self):
        table = self.baseline()
        old = table.copy()
        actual = self.original[23]
        changed, score = records.offer(table, actual[1])
        self.assertTrue(changed)
        self.assertEqual(score, actual[0])
        self.assertEqual(table[23], actual)
        self.assertEqual(table[22], old[22])
        self.assertEqual(table[512][0], score + 512 - 23)
        self.assertEqual(records.score(table[512][1]), table[512][0])
        self.assertFalse(records.offer(table, old[23][1])[0])
        self.assertFalse(records.offer(table, actual[1])[0])

    def test_import_transaction_and_check(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'table.tsv'
            candidate = Path(directory) / 'good.txt'
            bad = Path(directory) / 'bad.txt'
            records.write_table(path, self.baseline())
            candidate.write_text(' '.join(map(str,self.original[23][1])))
            bad.write_text('1 1')
            before = path.read_bytes()
            args = [sys.executable, str(records.ROOT / 'records.py'), '--records', str(path), 'import', str(candidate)]
            result = subprocess.run(args + [str(bad)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), before)
            result = subprocess.run(args, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(records.read_table(path)[23], self.original[23])
            after = path.read_bytes()
            subprocess.run(args, check=True, capture_output=True)
            self.assertEqual(path.read_bytes(), after)

    def test_lock_and_score_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'table.tsv'
            records.write_table(path, self.baseline())
            with records.update_lock(path):
                with self.assertRaises(FileExistsError):
                    with records.update_lock(path): pass
            bad = self.baseline()
            bad[50] = (bad[50][0] + 1, bad[50][1])
            records.write_table(path, bad)
            with self.assertRaises(ValueError): records.read_table(path)

    def test_exact_maxima_and_invalid_decks(self):
        self.assertFalse(records.offer(self.original.copy(), (1,2,3,4,5))[0])
        with self.assertRaises(ValueError): records.offer(self.original.copy(), (1,1))
        with self.assertRaises(ValueError): records.validate_score(5, 8)

    def test_verification_cache_rejects_a_different_deck_with_the_same_score(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'table.tsv'
            table = self.baseline()
            records.write_table(path, table)
            verified = {}
            self.assertEqual(records.read_table(path, verified=verified), table)
            self.assertEqual(records.read_table(path, verified=verified), table)
            table[22] = (table[22][0], tuple(range(1, 23)))
            records.write_table(path, table)
            with self.assertRaisesRegex(ValueError, 'N=22: score'):
                records.read_table(path, verified=verified)


if __name__ == '__main__': unittest.main()
