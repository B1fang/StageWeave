"""Layer 2b — discrete-event simulation of the *real* scheduling engine.

The engine, policies, ledgers and state store run unchanged; only time and
execution are virtual:

* :class:`VirtualClock` is passed to ``Scheduler(clock=...)``;
* :class:`SimRuntime` implements the Runtime interface (``launch``/``collect``)
  and completes a Task when the clock reaches ``start + duration``, where the
  duration comes from a caller-supplied cost model ``duration(task, placement)``.

A driver alternates ``scheduler.tick()`` with :meth:`SimRuntime.advance`,
which jumps the clock to the next completion.  Application control work
(e.g. an adapter's Select) is modelled by the driver advancing the clock
explicitly.  Nothing here knows any application.
"""
from __future__ import annotations

import heapq
import itertools


class VirtualClock:
    def __init__(self, start: float = 0.0):
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance_to(self, t: float):
        if t < self.now - 1e-9:
            raise ValueError(f'clock cannot go back: {t} < {self.now}')
        self.now = max(self.now, float(t))

    def sleep(self, seconds: float):
        self.advance_to(self.now + max(0.0, float(seconds)))


class SimRuntime:
    """Runtime whose Tasks take ``duration(task, placement)`` virtual seconds.

    ``placement`` is the ledger's ``reservation.runtime_arg`` (a ``Placement``
    for ``NodeLedger``).  ``fail(task, attempt)`` may return True to make an
    attempt fail.  Every attempt is recorded in :attr:`records`.
    """

    def __init__(self, clock: VirtualClock, duration, fail=None):
        self.clock = clock
        self.duration = duration
        self.fail = fail
        self._events = []                    # (end, seq, task_id)
        self._seq = itertools.count()
        self.records = []

    def launch(self, task, attempt, placement):
        start = self.clock()
        seconds = float(self.duration(task, placement))
        if seconds < 0:
            raise ValueError(f'negative duration for {task.id}')
        end = start + seconds
        record = {'task_id': task.id, 'attempt': attempt, 'start': start, 'end': end,
                  'seconds': seconds, 'attrs': dict(task.attrs or {}), 'scope': task.scope,
                  'placement': {n: (r.cpus, r.memory_mib, r.dcus)
                                for n, r in getattr(placement, 'resources_by_node', {}).items()}}
        self.records.append(record)
        heapq.heappush(self._events, (end, next(self._seq), task.id))
        return {'task': task, 'attempt': attempt, 'started': start, 'end': end, 'record': record}

    def collect(self, handle, validate):
        if self.clock() + 1e-9 < handle['end']:
            return None
        failed = bool(self.fail and self.fail(handle['task'], handle['attempt']))
        handle['record']['failed'] = failed
        return (1, False) if failed else (0, bool(validate(handle['task'])))

    def next_completion(self):
        while self._events and self._events[0][0] < self.clock() - 1e-9:
            heapq.heappop(self._events)
        return self._events[0][0] if self._events else None

    def advance(self) -> bool:
        """Jump to the next completion; False when nothing is running."""
        t = self.next_completion()
        if t is None:
            return False
        self.clock.advance_to(t)
        while self._events and self._events[0][0] <= self.clock() + 1e-9:
            heapq.heappop(self._events)
        return True


__all__ = ['SimRuntime', 'VirtualClock']
