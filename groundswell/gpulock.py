"""The shared GPU lock: every job that calls the local model holds it for its whole
life (live runs, offline rewrites, a replay with the real writer), so two never run beside each other. /run is cleared
at boot and is root's: when the file cannot be opened for appending, a read-only handle takes the same flock.

After a reboot the shared file is missing until root creates it. So our jobs always take a second lock first, in this
user's own runtime folder, and then the shared one; they go on with the user lock alone only when the shared file is
missing and this user cannot create it. Either one held by another job refuses."""
import contextlib
import os
import stat
import tempfile

from . import portable

# Windows has no /run: there one file in the temporary folder is the lock, and it is this user's own
PATH = os.path.join(tempfile.gettempdir(), "groundswell-gpu.lock") if portable.WINDOWS else "/run/lock/odysseus-gpu.lock"
_held = []


class LockUnavailable(RuntimeError):
    pass


class LockMissing(LockUnavailable):
    """The lock file does not exist and this user cannot create it."""


def user_path() -> str:
    """This user's own lock file, at a fixed place (not the environment's: two shells must agree on it); "" when the
    runtime folder is not there, not ours, or open to others."""
    if portable.WINDOWS:
        return ""
    folder = f"/run/user/{os.getuid()}"
    try:
        st = os.stat(folder)
    except OSError:
        return ""
    ours = stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700
    return os.path.join(folder, "odysseus-gpu.lock") if ours else ""


def _take(path: str):
    """The open, locked files for a job on `path`: for the shared lock also the user lock, taken first."""
    if path != PATH:
        return [_take_one(path)]
    user = user_path()
    got = [_take_one(user)] if user else []
    try:
        got.append(_take_one(path))
    except LockMissing:
        if not got:
            raise
    except LockUnavailable:
        _release(got)
        raise
    return got


def _release(files) -> None:
    for f in reversed(files):
        portable.unlock(f)
        f.close()


def _take_one(path: str):
    try:
        f = open(path, "a", encoding="ascii")
    except PermissionError:
        try:
            f = open(path, "r", encoding="ascii")
        except FileNotFoundError:
            raise LockMissing(f"{path} does not exist and this user cannot create it (/run is cleared at boot): "
                              f"ask root to run 'touch {path}'") from None
    except FileNotFoundError:
        raise LockUnavailable(f"{path}: its folder is missing") from None
    try:
        portable.lock(f, wait=False)
    except BlockingIOError:
        f.close()
        raise LockUnavailable("another GPU job holds the GPU lock") from None
    return f


def hold(path: str = PATH) -> None:
    """Take the lock for the life of this process, or raise LockUnavailable with the reason."""
    _held.extend(_take(path))           # kept open: the lock lasts until the process ends


@contextlib.contextmanager
def held(path: str = PATH):
    """The lock for the `with` block only (a run inside a longer-lived process), released at its end."""
    files = _take(path)
    try:
        yield [f.name for f in files]           # which lock files: for the run record
    finally:
        _release(files)
