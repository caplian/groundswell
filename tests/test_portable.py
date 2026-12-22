"""The pieces that differ between Linux and Windows do the same thing on both."""
import subprocess
import sys
import time

import pytest

from groundswell import portable


def test_a_lock_is_one_holder_at_a_time_and_ends_with_unlock_or_close(tmp_path):
    p = tmp_path / "lock"
    one, two = open(p, "a", encoding="ascii"), open(p, "a", encoding="ascii")
    portable.lock(one, wait=False)
    with pytest.raises(BlockingIOError):
        portable.lock(two, wait=False)
    one.write("the holder still writes\n")
    one.flush()
    portable.unlock(one)
    portable.lock(two, wait=False)
    two.close()                                 # closing ends it too
    portable.lock(one, wait=False)
    one.close()
    assert p.read_text(encoding="ascii") == "the holder still writes\n"


def test_a_command_started_apart_is_seen_running_and_stops_when_asked(tmp_path):
    marker = str(tmp_path / "this-run")
    child = subprocess.Popen([sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)", marker],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **portable.detached())
    try:
        assert child.stdout.readline().strip() == b"up"
        assert portable.still_runs(child.pid, marker)
        portable.interrupt(child.pid)
        child.wait(timeout=20)
        assert child.returncode != 0
        for _ in range(50):                     # the system takes a moment to forget it
            if not portable.still_runs(child.pid, marker):
                break
            time.sleep(0.1)
        assert not portable.still_runs(child.pid, marker)
    finally:
        if child.poll() is None:
            child.kill()
        child.stdout.close()


def test_a_process_that_never_was_does_not_run():
    assert not portable.still_runs(2 ** 22 + 12345, "nothing")
