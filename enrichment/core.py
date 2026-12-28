"""Shared pieces: errors, the cache and the budget."""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from . import settings as S

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.getenv("LEAD_CACHE_DIR", ROOT / ".cache"))


class SetupError(Exception):
    """Something the user must fix, such as a missing or rejected key."""


class PageError(Exception):
    """A page that could not be read."""

    def __init__(self, reason, final=False, refused=False):
        super().__init__(reason)
        self.refused = refused              # True: the site does not let us in
        self.final = final or refused       # True: trying again would not help


def _file(kind, key):
    folder = CACHE / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")


def cached(kind, key):
    f = _file(kind, key)
    if not f.exists() or time.time() - f.stat().st_mtime > S.CACHE_DAYS * 86400:
        return None
    try:
        return json.loads(f.read_text("utf-8"))
    except json.JSONDecodeError:
        return None


def store(kind, key, value):
    _file(kind, key).write_text(json.dumps(value, ensure_ascii=False), "utf-8")


class Budget:
    """Counts searches and pages, and protects what later steps need."""

    ORDER = list(S.STEP_LIMITS)

    def __init__(self):
        self.searches = self.pages = self.failed = self.credits = 0
        self.cost = 0.0
        self.by_step = {}
        self._lock = threading.Lock()

    def _kept_back(self, step, which):
        """What later steps still have a right to."""
        later = self.ORDER[self.ORDER.index(step) + 1:]
        return sum(max(0, S.RESERVE.get(x, (0, 0))[which] - self.by_step.get(x, [0, 0])[which]) for x in later)

    def _allowed(self, step, which, used, total):
        return (self.by_step.get(step, [0, 0])[which] < S.STEP_LIMITS[step][which]
                and used < total - self._kept_back(step, which))

    def can_search(self, step):
        return self._allowed(step, 0, self.searches, S.MAX_SEARCHES)

    def can_open(self, step):
        return self.failed < S.MAX_FAILED_PAGES and self._allowed(step, 1, self.pages, S.MAX_PAGES)

    def room(self, step, waiting):
        """How many more pages may start, when some are still loading."""
        if self.failed + 2 * waiting >= S.MAX_FAILED_PAGES:     # each page may fail twice
            return 0
        return max(0, min(S.STEP_LIMITS[step][1] - self.by_step.get(step, [0, 0])[1],
                          S.MAX_PAGES - self._kept_back(step, 1) - self.pages) - waiting)

    def spend(self, dollars, credits=0):
        with self._lock:                    # several searches and readings may finish together
            self.cost += dollars
            self.credits += credits

    def searched(self, step):
        self.searches += 1
        self.by_step.setdefault(step, [0, 0])[0] += 1

    def opened(self, step):
        self.pages += 1
        self.by_step.setdefault(step, [0, 0])[1] += 1
