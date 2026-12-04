import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import records
import search


class SearchPipelineTests(unittest.TestCase):
    def baseline(self):
        table = {1: (0, (1,))}
        # A full table with known exact maxima is unnecessary for these
        # orchestration tests: the real record verifier is tested separately.
        return table

    def test_chain_failure_preserves_beam_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'records.tsv'
            path.write_text('original')
            before = self.baseline()
            def offer(table, deck):
                table[1] = (1, deck)
                return True, 1
            with patch.object(records, 'read_table', return_value=before), \
                 patch.object(records, 'offer', side_effect=offer), \
                 patch.object(records, 'write_table') as write, \
                 patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, ['chain'])):
                with self.assertRaises(subprocess.CalledProcessError):
                    search.import_and_chain(path, (1,), Path('chain'))
                write.assert_called_once_with(path, {1: (1, (1,))})
            self.assertFalse(Path(str(path) + '.lock').exists())

    def test_chain_decrease_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'records.tsv'
            path.write_text('original')
            with patch.object(records, 'read_table', side_effect=[{1: (5, (1,))}, {1: (4, (1,))}]), \
                 patch.object(records, 'offer', return_value=(False, 5)), \
                 patch.object(records, 'write_table') as write, \
                 patch.object(subprocess, 'run'):
                with self.assertRaisesRegex(ValueError, 'decrease'):
                    search.import_and_chain(path, (1,), Path('chain'))
                write.assert_not_called()
            self.assertFalse(Path(str(path) + '.lock').exists())


    def test_automatic_checkpoint_lifecycle(self):
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / 'records.tsv'
                path.write_text('original')
                solver = root / 'solver'
                solver.touch()
                chain = root / 'chain'
                chain.touch()
                def beam(command, output):
                    checkpoint = Path(command[command.index('--checkpoint') + 1])
                    checkpoint.write_text('2 1')
                    output.write_text('2 1')
                argv = ['search.py', '2', '--records', str(path), '--solver', str(solver), '--chain', str(chain)]
                with patch.object(records, 'ROOT', root), patch.object(sys, 'argv', argv), \
                     patch.object(search, 'run_beam', side_effect=beam), \
                     patch.object(search, 'import_and_chain', side_effect=ValueError('failed') if failure else None):
                    checkpoint = search.default_checkpoint(path, 2)
                    self.assertNotEqual(checkpoint, search.default_checkpoint(root / 'other.tsv', 2))
                    self.assertEqual(search.main(), int(failure))
                    self.assertEqual(checkpoint.exists(), failure)
                    self.assertFalse(Path(str(checkpoint) + '.lock').exists())

    def test_explicit_checkpoint_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, solver, chain, checkpoint = (root / name for name in ('records.tsv', 'solver', 'chain', 'custom.txt'))
            for f in (path, solver, chain): f.touch()
            def beam(command, output):
                checkpoint.write_text('2 1')
                output.write_text('2 1')
            argv = ['search.py', '2', '--records', str(path), '--solver', str(solver), '--chain', str(chain), '--checkpoint', str(checkpoint)]
            with patch.object(sys, 'argv', argv), patch.object(search, 'run_beam', side_effect=beam), patch.object(search, 'import_and_chain'):
                self.assertEqual(search.main(), 0)
            self.assertTrue(checkpoint.exists())


if __name__ == '__main__':
    unittest.main()
