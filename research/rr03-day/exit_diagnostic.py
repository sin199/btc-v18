"""Post-hoc CPython 3.12/Linux illustration, entirely separate from the observations.

A second Process.start() calls multiprocessing.process._cleanup(). Pause its
thread after a real waitpid returns but before Popen.poll stores the exit status.
No simulated wait result, no trading logic or network. This cannot establish
which scheduling sequence occurred during RR-03.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
from multiprocessing.connection import wait
import os
import threading
from unittest.mock import patch


def child():
    os._exit(61)


def empty():
    pass


def experiment():
    ctx = multiprocessing.get_context("spawn")
    first = ctx.Process(target=child)
    first.start()
    if not wait([first.sentinel], 10):
        raise TimeoutError("child did not exit")

    waitpid = os.waitpid
    origin = threading.get_ident()
    collected, resume = threading.Event(), threading.Event()
    observed = {}

    def delayed(pid, flags):
        result = waitpid(pid, flags)
        if result[0] == first.pid and threading.get_ident() != origin:
            observed["os_exit"] = os.waitstatus_to_exitcode(result[1])
            collected.set()
            if not resume.wait(10):
                raise TimeoutError("schedule did not resume")
        return result

    def another_start():
        other = ctx.Process(target=empty)
        other.start()
        other.join(10)
        if other.exitcode != 0:
            raise RuntimeError("unexpected second process status")

    with patch.object(os, "waitpid", delayed), ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(another_start)
        try:
            if not collected.wait(10):
                raise TimeoutError("no concurrent waitpid on this runtime")
            first.join(timeout=8)
            observed["intermediate_is_alive"] = first.is_alive()
            # The OS already reaped this PID. Never send a signal to it.
            first.join()
            observed["intermediate_exit"] = first.exitcode
        finally:
            resume.set()
        job.result()
    first.join()
    observed["final_exit"] = first.exitcode
    return observed


if __name__ == "__main__":
    print(json.dumps(experiment(), sort_keys=True))
