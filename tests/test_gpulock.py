"""The shared GPU lock: held for the process, a second holder refused, a missing file named, a read-only file used."""
import os
import subprocess
import sys

import pytest

from groundswell import gpulock

HOLD = ("import sys; sys.path.insert(0, {root!r}); from groundswell import gpulock\n"
        "try:\n    gpulock.hold({path!r}); print('held')\nexcept gpulock.LockUnavailable as e:\n    print('refused', e)")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def other(path):
    return subprocess.run([sys.executable, "-c", HOLD.format(root=ROOT, path=path)], capture_output=True,
                          text=True).stdout


def test_held_for_the_process_and_a_second_holder_is_refused(tmp_path):
    p = str(tmp_path / "gpu.lock")
    open(p, "w").close()
    assert other(p).startswith("held")           # nobody holds it: another process takes it
    gpulock.hold(p)
    assert "another GPU job holds the GPU lock" in other(p)


def test_a_read_only_lock_file_is_shared(tmp_path):
    p = str(tmp_path / "ro.lock")
    open(p, "w").close()
    os.chmod(p, 0o444)
    if os.access(p, os.W_OK):
        pytest.skip("running as root: every file is writable")
    gpulock.hold(p)
    assert "another GPU job holds" in other(p)


def test_a_missing_file_is_named(tmp_path):
    with pytest.raises(gpulock.LockUnavailable, match="its folder is missing"):
        gpulock.hold(str(tmp_path / "no" / "gpu.lock"))


def both(tmp_path, monkeypatch, shared=True, user=True):
    """The default path with both lock files in a test folder (never the real ones)."""
    s, u = str(tmp_path / "shared.lock"), str(tmp_path / "user.lock")
    monkeypatch.setattr(gpulock, "PATH", s)
    monkeypatch.setattr(gpulock, "user_path", lambda: u if user else "")
    one = gpulock._take_one

    def take(path):
        if path == s and not shared:
            raise gpulock.LockMissing("missing")
        return one(path)
    monkeypatch.setattr(gpulock, "_take_one", take)
    return s, u


def test_a_job_takes_the_user_lock_and_the_shared_one(tmp_path, monkeypatch):
    s, u = both(tmp_path, monkeypatch)
    with gpulock.held(s) as files:
        assert files == [u, s] and "refused" in other(s) and "refused" in other(u)
    assert other(s).startswith("held") and other(u).startswith("held")


def test_the_user_lock_alone_only_when_the_shared_file_is_missing(tmp_path, monkeypatch):
    s, u = both(tmp_path, monkeypatch, shared=False)
    with gpulock.held(s) as files:
        assert files == [u] and "refused" in other(u)
        with pytest.raises(gpulock.LockUnavailable, match="another GPU job"):
            gpulock._take(s)                                 # a second job of ours is still refused
    monkeypatch.setattr(gpulock, "user_path", lambda: "")
    with pytest.raises(gpulock.LockMissing):
        gpulock._take(s)


def test_a_shared_lock_held_elsewhere_refuses_and_frees_the_user_lock(tmp_path, monkeypatch):
    s, u = both(tmp_path, monkeypatch)
    f = gpulock._take_one(s)
    with pytest.raises(gpulock.LockUnavailable, match="another GPU job"):
        gpulock._take(s)
    assert other(u).startswith("held")
    gpulock._release([f])


def test_the_user_lock_is_at_a_fixed_place(monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/elsewhere")
    if os.name != "posix":                  # no runtime folder there: the one lock file is the user's own
        assert gpulock.user_path() == ""
        return
    assert gpulock.user_path() in ("", f"/run/user/{os.getuid()}/odysseus-gpu.lock")
