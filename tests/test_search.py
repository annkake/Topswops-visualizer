import subprocess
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


if __name__ == '__main__':
    unittest.main()
