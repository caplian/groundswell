"""What differs between Linux and Windows, kept in one place: an exclusive lock on an open file, whether a command
started earlier still runs, and how to ask it to stop as Ctrl-C would."""
import os
import signal
import subprocess
import sys
import time

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import ctypes
    import msvcrt
else:
    import fcntl

_FAR = 0x7FFFFFFE       # Windows locks bytes, not files: this one lies beyond any real file, so no read or write meets it


def lock(fh, wait: bool = True) -> None:
    """An exclusive lock on the open file, held until unlock or until the file is closed. BlockingIOError when another
    open file holds it and `wait` is False."""
    if not WINDOWS:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return
    fd = fh.fileno()
    while True:
        os.lseek(fd, _FAR, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if not wait:
                raise BlockingIOError("the file is locked by another") from None
            time.sleep(0.05)


def unlock(fh) -> None:
    if not WINDOWS:
        fcntl.flock(fh, fcntl.LOCK_UN)
        return
    os.lseek(fh.fileno(), _FAR, os.SEEK_SET)
    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def detached() -> dict:
    """The arguments that start a command apart from this one: closing this one, or Ctrl-C here, does not stop it."""
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}


def still_runs(pid: int, marker: str) -> bool:
    """Whether process `pid` still runs and is the command we started. On Linux its command line holds `marker`; on
    Windows another process's command line is not there to read, so it is enough that it is a Python process."""
    if not WINDOWS:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                return marker.encode() in fh.read().split(b"\0")
        except OSError:
            return False
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)                   # the right to ask only whether it runs and what it is
    if not h:
        return False
    h = ctypes.c_void_p(h)
    try:
        code, size = ctypes.c_ulong(), ctypes.c_ulong(1024)
        if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:        # 259: still running
            return False
        name = ctypes.create_unicode_buffer(1024)
        return bool(k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))) \
            and os.path.basename(name.value).lower().startswith("python")
    finally:
        k.CloseHandle(h)


def interrupt(pid: int) -> None:
    """Ask the command to stop as Ctrl-C in its terminal would. On Windows a command started apart hears only Ctrl-Break,
    which the command line treats the same way."""
    os.kill(pid, signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)
