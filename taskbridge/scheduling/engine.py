"""The single scheduling engine.

One implementation of the Task lifecycle (collect -> finish -> plan ->
reserve -> begin -> launch -> journal), parameterized by three plug-ins:

* ``ledger``  – resource model (:mod:`taskbridge.ledger`)
* ``policy``  – Ready-Task ordering/selection (:mod:`taskbridge.policy`)
* ``runtime`` – Step execution (``launch``/``collect``)

Policies are therefore interchangeable over every ledger/runtime pair, and
every policy shares identical failure, rollback and journal semantics.
"""
from __future__ import annotations

from dataclasses import asdict
import json
import time
from pathlib import Path

from .policy import PolicyContext, make_policy


class Scheduler:
    def __init__(self, manager, runtime, ledger, policy, validate, journal, *,
                 graph=None, max_retries=0, predictor=None, clock=time.time):
        # ``clock`` is the only time source (journal timestamps, measured run
        # times); a simulator passes a virtual clock to run the real engine.
        self.clock = clock
        self.manager = manager
        self.runtime = runtime
        self.ledger = ledger
        self.policy = make_policy(policy, predictor=predictor) if not hasattr(policy, 'plan') else policy
        self.validate = validate
        self.graph = graph
        self.max_retries = int(max_retries)
        self.active = {}
        self.epoch = 0
        self.journal = Path(journal)
        self.journal.parent.mkdir(parents=True, exist_ok=True)

    # -- compatibility accessors -------------------------------------------
    @property
    def predictor(self):
        return getattr(self.policy, 'predictor', None)

    @property
    def last_estimates(self):
        return getattr(self.policy, 'last_estimates', {})

    @property
    def capacity(self):
        return self.ledger.capacity

    def free(self):
        return self.ledger.free()

    # -- journal ------------------------------------------------------------
    def emit(self, kind, **values):
        with self.journal.open('a') as f:
            f.write(json.dumps({'time': self.clock(), 'kind': kind, **values}, sort_keys=True) + '\n')
            f.flush()

    # -- context ------------------------------------------------------------
    def _scopes(self, tasks):
        scopes = {}
        for t in tasks:
            scopes.setdefault(t['scope'], {'depends_on': [], 'state': 'known', 'dependents': []})
        if self.graph is not None:
            for row in self.graph.db.execute('SELECT id,depends_on,state FROM future_scopes'):
                deps = json.loads(row[1])
                scopes[row[0]] = {'depends_on': deps, 'state': row[2], 'dependents': []}
                for d in deps:
                    scopes.setdefault(d, {'depends_on': [], 'state': 'known', 'dependents': []})
            for sid, info in scopes.items():
                for d in info['depends_on']:
                    scopes[d]['dependents'].append(sid)
        return scopes

    def _context(self):
        tasks = self.manager.task_rows()
        return PolicyContext(self.epoch, tasks, self._scopes(tasks), self.ledger.free_total(),
                             self.ledger.capacity, self.ledger.request_total)

    # -- lifecycle ------------------------------------------------------------
    def _collect(self):
        completed = []
        for key, handle in list(self.active.items()):
            result = self.runtime.collect(handle, self.validate)
            if result is None:
                continue
            now = self.clock()
            actual = max(0.0, now - handle.get('started', now))
            choice = handle.get('choice')
            self.policy.observe(handle['task'], actual, choice)
            self.manager.finish(key, handle['attempt'], *result)
            released = self.ledger.release(key)
            del self.active[key]
            est = choice.estimate if choice is not None else None
            extra = self.ledger.finish_fields(released) if hasattr(self.ledger, 'finish_fields') else {}
            self.emit('task_finished', task_id=key, attempt=handle['attempt'],
                      exit_code=result[0], validated=result[1], actual_s=actual,
                      predicted_s=est.seconds if est is not None else None, **extra)
            completed.append({'task_id': key, 'exit_code': result[0],
                              'validated': result[1], 'actual_s': actual})
            if result != (0, True):
                if self.manager.task_attempt(key) <= self.max_retries:
                    self.manager.retry(key)
                    self.emit('task_retry', task_id=key, attempt=handle['attempt'])
                else:
                    raise RuntimeError('task failed: ' + key)
        return completed

    def tick(self):
        completed = self._collect()
        order = {key: i for i, key in enumerate(self.manager.registration_order())}
        ready = sorted(self.manager.ready_tasks(), key=lambda t: order[t.id])
        ctx = self._context()
        plan = self.policy.plan(ready, ctx)
        free_before = self.ledger.snapshot()
        # Phase 1: decide the batch from one ledger view (auditable before any
        # Step starts).  Phase 2 re-reserves the same Tasks one at a time and
        # launches them; ledgers are deterministic, so phase 2 reproduces
        # phase 1 exactly and per-Task before/after records are accurate.
        trial, skipped = [], list(plan.skipped)
        for choice in plan.choices:
            reservation = self.ledger.reserve(choice.task)
            if reservation is None:
                skipped.append({'task_id': choice.task.id, 'reason': 'resource_not_fit'})
                continue
            trial.append((choice, reservation))
        for _, reservation in reversed(trial):
            self.ledger.release(reservation.task_id)
        selected = [c.task.id for c, _ in trial]
        launched = []
        for choice, planned in trial:
            task = choice.task
            before = self.ledger.snapshot()
            reservation = self.ledger.reserve(task)
            if reservation is None or reservation.runtime_arg != planned.runtime_arg:
                raise AssertionError('ledger is not deterministic for ' + task.id)
            attempt = self.manager.begin(task.id)
            try:
                handle = self.runtime.launch(task, attempt, reservation.runtime_arg)
            except Exception:
                self.ledger.release(task.id)
                self.manager.finish(task.id, attempt, 1, False)
                raise
            handle['choice'] = choice
            handle['started'] = handle.get('manifest', {}).get('started', handle.get('started', self.clock()))
            handle.setdefault('task', task)
            handle.setdefault('attempt', attempt)
            self.active[task.id] = handle
            after = self.ledger.snapshot()
            est = choice.estimate
            fields = self.ledger.start_fields(before, after, reservation, selected, sorted(self.active))
            if est is not None:
                fields.update(predicted_s=est.seconds, prediction_source=est.source,
                              cold_start=est.cold_start)
            self.emit('task_started', task_id=task.id, attempt=attempt,
                      policy=self.policy.name, **fields)
            launched.append({'task_id': task.id, 'resources': asdict(reservation.total),
                             'eta_s': est.seconds if est is not None else None,
                             'reason': choice.reason})
        self.epoch += 1
        ranked = plan.ranked if plan.ranked is not None else plan.choices
        self.emit('scheduling_epoch', epoch=self.epoch, policy=self.policy.name,
                  dag_version=self._dag_version(),
                  ready=[c.task.id for c in ranked],
                  estimates={c.task.id: asdict(c.estimate) for c in ranked if c.estimate is not None},
                  priorities={c.task.id: {'score': c.score, 'reason': c.reason} for c in ranked},
                  resources={'before': free_before, 'after': self.ledger.snapshot()},
                  selected=selected, skipped=skipped, completed=completed, launch=launched)
        graph = self.manager.graph_rows()
        graph['resources'] = self.ledger.snapshot()
        self.emit('graph_snapshot', graph=graph)

    def _dag_version(self):
        if self.graph is None:
            return None
        row = self.graph.db.execute("SELECT value FROM graph_meta WHERE key='version'").fetchone()
        return int(row[0]) if row else None
