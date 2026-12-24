"""Stop a test run that eats memory. A test stuck in a loop that keeps adding to a list can fill a computer in
minutes, long before anyone looks, so conftest.py starts this watcher with every pytest run.

A normal run of everything, with coverage, peaks around 0.4 GB. The limit is 2 GB; SKYWAVE_TEST_MEMORY_GB changes it.

It watches from inside the process because macOS ignores the usual limits (ulimit -v, RLIMIT_AS). It can't step in
during one single call that never returns to Python (a giant multiplication, say). It watches this process only: it
doesn't count programs a test starts, and doesn't end them. A test that starts one should stop it itself.
"""
from __future__ import annotations

import os
import resource
import sys
import threading

LIMIT_GB = 2.0
EVERY = 0.25                                                   # seconds between looks


def limit_gb() -> float:
    return float(os.environ.get("SKYWAVE_TEST_MEMORY_GB") or LIMIT_GB)


def peak_gb() -> float:
    """The most real memory this process has held. A peak never drops when the system compresses or swaps."""
    if sys.platform == "darwin":
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9
    for line in open("/proc/self/status"):                     # Linux: ru_maxrss would start at the parent's peak
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024 / 1e9
    return 0.0


class Watcher(threading.Thread):
    def __init__(self, config):
        super().__init__(name="memory cap", daemon=True)
        self.config, self.limit, self.done = config, limit_gb(), threading.Event()

    def run(self) -> None:
        while not self.done.wait(EVERY):
            if peak_gb() > self.limit:
                self.give_up()

    def give_up(self) -> None:
        """End the whole run now: raising an error in the stuck test would leave its memory in use."""
        import faulthandler
        try:
            capture = self.config.pluginmanager.getplugin("capturemanager")
            if capture:
                capture.suspend_global_capture(in_=True)
            print(f"\n\nStopped: this test run used over {self.limit:g} GB of memory (a full run needs about 0.4)."
                  f"\nWhat it was doing:\n", file=sys.stderr, flush=True)
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        finally:
            os._exit(1)                                        # the same way pytest-timeout ends a run

    def stop(self) -> None:
        self.done.set()
        self.join()
