"""Offline prototype. All participating roles must share a private per-user directory."""
import errno
import os
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class RoleBusy(RuntimeError):
    pass


@contextmanager
def hold_role(directory, source):
    """Acquire before startup. Exit only after input release and worker shutdown."""
    if source not in ("windows", "mac"):
        raise ValueError("unknown input source")
    # Never unlink the lock file. A second inode would allow concurrent owners.
    path = Path(directory) / "dedge-session.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        try:
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                raise RoleBusy("disconnect the active session first") from exc
            raise
        yield
    finally:
        os.close(fd)
