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


class RateSimRuntime:
    """Runtime whose Tasks progress at a rate that depends on what else runs.

    ``work(task, placement)`` is the Task's duration when it runs alone;
    ``slowdown(task, placement, others)`` (>= 1) is its current slowdown given
    the other running ``(task, placement)`` pairs.  Rates are recomputed
    whenever a Task starts or finishes, so co-location effects (memory
    bandwidth, shared nodes) are modelled as processor sharing.  Without a
    ``slowdown`` it behaves exactly like :class:`SimRuntime`.
    """

    def __init__(self, clock: VirtualClock, work, slowdown=None, fail=None):
        self.clock = clock
        self.work = work
        self.slowdown = slowdown
        self.fail = fail
        self.running = {}                    # task_id -> state
        self.records = []
        self._synced = clock()

    def _rate(self, tid):
        if self.slowdown is None:
            return 1.0
        st = self.running[tid]
        others = [(o['task'], o['placement']) for k, o in self.running.items()
                  if k != tid and o['end'] is None]
        factor = float(self.slowdown(st['task'], st['placement'], others))
        if factor < 1.0 - 1e-9:
            raise ValueError(f'slowdown must be >= 1 for {tid}')
        return 1.0 / factor

    def _sync(self):
        """Apply progress since the last change at the rates then in force."""
        now = self.clock()
        dt = now - self._synced
        finished = False
        if dt > 0:
            for st in self.running.values():
                if st['remaining'] > 0:
                    st['remaining'] = max(0.0, st['remaining'] - dt * st['rate'])
                    if st['remaining'] <= 1e-6 and st['end'] is None:
                        st['remaining'] = 0.0; st['end'] = now; finished = True
        self._synced = now
        if finished:            # a finished Task no longer slows the others
            self._rerate()

    def _rerate(self):
        for tid, st in self.running.items():
            st['rate'] = self._rate(tid) if st['remaining'] > 0 else 0.0
            st['slowdown'] = (1.0 / st['rate']) if st['rate'] > 0 else st.get('slowdown', 1.0)
            st['max_slowdown'] = max(st.get('max_slowdown', 1.0), st['slowdown'])

    def launch(self, task, attempt, placement):
        self._sync()
        alone = float(self.work(task, placement))
        if alone < 0:
            raise ValueError(f'negative work for {task.id}')
        record = {'task_id': task.id, 'attempt': attempt, 'start': self.clock(), 'end': None,
                  'alone_s': alone, 'attrs': dict(task.attrs or {}), 'scope': task.scope,
                  'placement': {n: (r.cpus, r.memory_mib, r.dcus)
                                for n, r in getattr(placement, 'resources_by_node', {}).items()}}
        self.records.append(record)
        self.running[task.id] = {'task': task, 'placement': placement, 'remaining': alone,
                                 'rate': 1.0, 'end': None if alone > 0 else self.clock(), 'record': record}
        self._rerate()
        return {'task': task, 'attempt': attempt, 'started': self.clock()}

    def collect(self, handle, validate):
        self._sync()
        st = self.running.get(handle['task'].id)
        if st is None or st['end'] is None:
            return None
        del self.running[handle['task'].id]
        self._rerate()
        rec = st['record']
        rec['end'] = st['end']; rec['seconds'] = st['end'] - rec['start']
        rec['max_slowdown'] = st.get('max_slowdown', 1.0)
        failed = bool(self.fail and self.fail(handle['task'], handle['attempt']))
        rec['failed'] = failed
        return (1, False) if failed else (0, bool(validate(handle['task'])))

    def next_completion(self):
        self._sync()
        times = [self.clock() + st['remaining'] / st['rate']
                 for st in self.running.values() if st['end'] is None and st['rate'] > 0]
        done = [st['end'] for st in self.running.values() if st['end'] is not None]
        if done:
            return self.clock()
        return min(times) if times else None

    def advance(self) -> bool:
        t = self.next_completion()
        if t is None:
            return False
        self.clock.advance_to(t)
        self._sync()
        return True


__all__ = ['RateSimRuntime', 'SimRuntime', 'VirtualClock']
