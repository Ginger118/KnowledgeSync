"""OS-owned advisory locks; the operating system releases them when a process exits."""
from contextlib import contextmanager
import errno
import os
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def file_lock(path, *, wait=True):
    with path.open("a+b") as handle:
        if os.name == "nt":
            # The CRT permits locking a byte beyond EOF, including on an empty file.
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    if not wait:
                        raise BlockingIOError("lock is busy") from exc
                    time.sleep(0.15)
        else:
            flags = fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(handle, flags)
        yield
