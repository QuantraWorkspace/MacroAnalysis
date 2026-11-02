"""Exclusive file lock: real flock here, and the Windows branch against a stand-in msvcrt."""
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import file_lock


class FakeMsvcrt(types.ModuleType):
    LK_NBLCK = 2

    def __init__(self, failures=0):
        super().__init__('msvcrt')
        self.failures = failures
        self.calls = []

    def locking(self, fd, mode, nbytes):
        self.calls.append((mode, nbytes))
        if self.failures:
            self.failures -= 1
            raise PermissionError(13, 'Permission denied')


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'x.lock'


class PosixLock(Fixture):
    def test_second_holder_is_refused_until_the_first_closes(self):
        with self.path.open('a') as first:
            file_lock.lock_exclusive(first)
            with self.path.open('a') as second, self.assertRaises(BlockingIOError):
                file_lock.lock_exclusive(second, blocking=False)
        with self.path.open('a') as third:
            file_lock.lock_exclusive(third, blocking=False)


class WindowsLock(Fixture):
    def windows_module(self, fake):
        """Load file_lock's win32 branch without replacing the module the other scripts share."""
        spec = importlib.util.spec_from_file_location('file_lock_win', file_lock.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, msvcrt=fake):
            spec.loader.exec_module(module)
        return module

    def test_blocking_lock_retries_until_free_from_the_start_of_the_file(self):
        fake = FakeMsvcrt(failures=2)
        module = self.windows_module(fake)
        with self.path.open('a') as f, patch.object(module.time, 'sleep'):
            f.write('x')
            f.flush()
            module.lock_exclusive(f)
            self.assertEqual(f.tell(), 0)
        self.assertEqual(fake.calls, [(fake.LK_NBLCK, 1)] * 3)

    def test_non_blocking_lock_reports_the_same_error_as_flock(self):
        module = self.windows_module(FakeMsvcrt(failures=1))
        with self.path.open('a') as f, self.assertRaises(BlockingIOError):
            module.lock_exclusive(f, blocking=False)


if __name__ == '__main__':
    unittest.main()
