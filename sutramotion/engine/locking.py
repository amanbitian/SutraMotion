from __future__ import annotations

import errno
import os
from contextlib import contextmanager
from pathlib import Path
from time import sleep

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def file_lock(path: Path, *, blocking: bool = True):
    """Hold an exclusive advisory lock while the file descriptor is open."""
    with path.open("a+b") as stream:
        fd = stream.fileno()
        if os.name == "nt":
            while True:
                try:
                    stream.seek(0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                        raise
                    if not blocking:
                        raise BlockingIOError(exc.errno, "file is already locked", path) from exc
                    sleep(.05)
        else:
            flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(fd, flags)
        yield fd
