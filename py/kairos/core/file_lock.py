"""Exclusive advisory lock on an open file: flock on POSIX, msvcrt on Windows. Released when the file closes."""
import sys
import time

POLL_SECONDS = .05

if sys.platform == 'win32':
    import msvcrt

    def lock_exclusive(file, blocking=True):
        file.seek(0)                                         # msvcrt locks from the current position
        while True:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except PermissionError:
                if not blocking:
                    raise BlockingIOError('File is locked.') from None
                time.sleep(POLL_SECONDS)
else:
    import fcntl

    def lock_exclusive(file, blocking=True):
        fcntl.flock(file, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
