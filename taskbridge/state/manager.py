"""Durable Task/Scope state and the persistent event log (SQLite)."""
import json
import sqlite3

from ..model.task import TaskSpec, task_to_json


class DependencyManager:
    """Single-writer durable state. Completion means a validated attempt, not exit alone."""
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS scopes(id TEXT PRIMARY KEY, sealed INT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, spec TEXT NOT NULL,
          deps TEXT NOT NULL, state TEXT NOT NULL, attempt INT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,
          key TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL);
        ''')

    def _event(self, key, kind, subject):
        self.db.execute('INSERT OR IGNORE INTO events(key,kind,subject) VALUES(?,?,?)', (key,kind,subject))

    def _submit(self, task, depends_on):
        data = task_to_json(task)
        deps = json.dumps(sorted(set(depends_on)))
        old = self.db.execute('SELECT spec,deps FROM tasks WHERE id=?', (task.id,)).fetchone()
        if old:
            if old != (data, deps): raise ValueError('task id reused with different specification')
            return
        for dep in json.loads(deps):
            if not self.db.execute('SELECT 1 FROM tasks WHERE id=?', (dep,)).fetchone():
                raise ValueError('dependencies must already be registered')
        scope = self.db.execute('SELECT sealed FROM scopes WHERE id=?', (task.scope,)).fetchone()
        if scope and scope[0]: raise ValueError('scope is sealed')
        self.db.execute('INSERT OR IGNORE INTO scopes VALUES(?,0)', (task.scope,))
        self.db.execute('INSERT INTO tasks VALUES(?,?,?,"pending",0)', (task.id,data,deps))

    def submit_task(self, task, depends_on=()):
        with self.db: self._submit(task, depends_on)

    def _seal(self, scope):
        self.db.execute('INSERT OR IGNORE INTO scopes VALUES(?,0)', (scope,))
        self.db.execute('UPDATE scopes SET sealed=1 WHERE id=?', (scope,))
        self._check_scopes()

    def seal_scope(self, scope):
        with self.db: self._seal(scope)

    def release_scope(self, scope, tasks):
        """Atomic publication, including zero candidates. Identical replay is a no-op."""
        if any(t.scope != scope for t in tasks): raise ValueError('scope mismatch')
        with self.db:
            existing = self.db.execute('SELECT sealed FROM scopes WHERE id=?', (scope,)).fetchone()
            if existing and existing[0]:
                ids = {r[0] for r in self.db.execute('SELECT id FROM tasks WHERE json_extract(spec,"$.scope")=?', (scope,))}
                if ids != {t.id for t in tasks}: raise ValueError('release membership changed')
            for task in tasks: self._submit(task, ())
            self._seal(scope)

    def ready_tasks(self):
        rows = self.db.execute('SELECT spec,deps FROM tasks WHERE state="pending" ORDER BY id').fetchall()
        return [TaskSpec(**json.loads(spec)) for spec,deps in rows if all(
            self.db.execute('SELECT state FROM tasks WHERE id=?', (d,)).fetchone() == ('succeeded',)
            for d in json.loads(deps))]

    def begin(self, task_id):
        with self.db:
            if task_id not in {t.id for t in self.ready_tasks()}: raise ValueError('task not ready')
            self.db.execute('UPDATE tasks SET state="running",attempt=attempt+1 WHERE id=?', (task_id,))
            return self.db.execute('SELECT attempt FROM tasks WHERE id=?', (task_id,)).fetchone()[0]

    def finish(self, task_id, attempt, exit_code, outputs_validated):
        with self.db:
            row = self.db.execute('SELECT state,attempt FROM tasks WHERE id=?', (task_id,)).fetchone()
            if row is None: raise KeyError(task_id)
            state, current = row
            if attempt != current: raise ValueError('stale attempt')
            result = 'succeeded' if exit_code == 0 and outputs_validated else 'failed'
            if state == result: return
            if state != 'running': raise ValueError('conflicting completion')
            self.db.execute('UPDATE tasks SET state=? WHERE id=?', (result,task_id))
            self._event(f'{task_id}:{attempt}:{result}', 'task_'+result, task_id)
            self._check_scopes()

    def retry(self, task_id):
        with self.db:
            if self.db.execute('SELECT state FROM tasks WHERE id=?', (task_id,)).fetchone() != ('failed',):
                raise ValueError('only failed tasks may be retried')
            self.db.execute('UPDATE tasks SET state="pending" WHERE id=?', (task_id,))

    def _check_scopes(self):
        for scope, in self.db.execute('SELECT id FROM scopes WHERE sealed=1').fetchall():
            states = self.db.execute('SELECT state FROM tasks WHERE json_extract(spec,"$.scope")=?', (scope,)).fetchall()
            if all(s == 'succeeded' for s, in states): self._event('scope:'+scope, 'scope_completed', scope)

    # Read-only views used by schedulers, so no scheduler depends on the
    # SQLite schema directly.
    def registration_order(self):
        return [r[0] for r in self.db.execute('SELECT id FROM tasks ORDER BY rowid')]

    def task_rows(self):
        return [{'id': i, 'scope': json.loads(spec)['scope'], 'state': st, 'attempt': a}
                for i, spec, st, a in self.db.execute(
                    'SELECT id,spec,state,attempt FROM tasks ORDER BY rowid')]

    def task_attempt(self, task_id):
        row = self.db.execute('SELECT attempt FROM tasks WHERE id=?', (task_id,)).fetchone()
        if row is None: raise KeyError(task_id)
        return row[0]

    def graph_rows(self):
        return {'scopes': self.db.execute('SELECT * FROM scopes').fetchall(),
                'tasks': self.db.execute('SELECT id,state,attempt FROM tasks ORDER BY rowid').fetchall(),
                'events': self.events_after()}

    def events_after(self, cursor=0):
        return self.db.execute('SELECT seq,kind,subject FROM events WHERE seq>? ORDER BY seq', (cursor,)).fetchall()
