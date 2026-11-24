"""Dynamic DAG state: future scopes declared and expanded by an Adapter.

The module is deliberately ignorant of the application.  Adapters publish
known TaskSpecs and declare future scopes; only the Adapter may expand one.
"""
import json
from threading import Lock

from ..model.task import TaskSpec


class DynamicGraph:
    def __init__(self, manager):
        self.manager=manager
        self.db=manager.db
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS future_scopes(
            id TEXT PRIMARY KEY, depends_on TEXT NOT NULL, state TEXT NOT NULL,
            expected_kind TEXT NOT NULL, version INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS graph_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')
        self.db.execute("INSERT OR IGNORE INTO graph_meta VALUES('version','0')"); self.db.commit()
        self._lock=Lock()

    def _version(self):
        self.db.execute("UPDATE graph_meta SET value=CAST(value AS INTEGER)+1 WHERE key='version'")
        return int(self.db.execute("SELECT value FROM graph_meta WHERE key='version'").fetchone()[0])

    def declare_future_scope(self, scope_id, depends_on=(), expected_kind='computed'):
        deps=sorted(set(depends_on))
        with self.db:
            old=self.db.execute('SELECT depends_on,expected_kind FROM future_scopes WHERE id=?',(scope_id,)).fetchone()
            if old and old != (json.dumps(deps),expected_kind): raise ValueError('future scope changed')
            if not old:
                v=self._version(); self.db.execute('INSERT INTO future_scopes VALUES(?,?,?,?,?)',(scope_id,json.dumps(deps),'declared',expected_kind,v))
                self.manager._event('future_scope:'+scope_id,'future_scope_declared',scope_id)

    def expand_scope(self, scope_id, tasks, dependencies=()):
        """Publish known members atomically; future science selection remains Adapter-owned."""
        row=self.db.execute('SELECT state FROM future_scopes WHERE id=?',(scope_id,)).fetchone()
        if row is None: raise KeyError(scope_id)
        deps=json.loads(self.db.execute('SELECT depends_on FROM future_scopes WHERE id=?',(scope_id,)).fetchone()[0])
        for dep in deps:
            done=self.db.execute('SELECT 1 FROM events WHERE kind IN ("scope_completed","future_scope_completed") AND subject=?',(dep,)).fetchone()
            if not done: raise ValueError('future scope dependency is not complete: '+dep)
        if row[0] in ('expanded','sealed','completed'):
            existing={r[0] for r in self.db.execute('SELECT id FROM tasks WHERE json_extract(spec,"$.scope")=?',(scope_id,))}
            if existing != {t.id for t in tasks}: raise ValueError('future scope membership changed')
            return
        for task in tasks:
            self.manager._submit(task, dependencies)
        v=self._version(); self.db.execute('UPDATE future_scopes SET state="expanded",version=? WHERE id=?',(v,scope_id))
        self.manager._event('future_scope:'+scope_id+':expanded','future_scope_expanded',scope_id)
        self.db.commit()

    def seal_scope(self, scope_id):
        row=self.db.execute('SELECT state FROM future_scopes WHERE id=?',(scope_id,)).fetchone()
        if row is None: raise KeyError(scope_id)
        if row[0] == 'declared': raise ValueError('cannot seal an unexpanded future scope')
        with self.db:
            self.manager._seal(scope_id);v=self._version()
            self.db.execute('UPDATE future_scopes SET state="sealed",version=? WHERE id=?',(v,scope_id))
            self.manager._event('future_scope:'+scope_id+':sealed','future_scope_sealed',scope_id)
            self._complete()

    def _complete(self):
        for scope,state in self.db.execute('SELECT id,state FROM future_scopes WHERE state="sealed"').fetchall():
            states=self.db.execute('SELECT state FROM tasks WHERE json_extract(spec,"$.scope")=?',(scope,)).fetchall()
            if states and all(s[0]=='succeeded' for s in states):
                v=self._version();self.db.execute('UPDATE future_scopes SET state="completed",version=? WHERE id=?',(v,scope))
                self.manager._event('future_scope:'+scope+':completed','future_scope_completed',scope)

    def snapshot(self):
        self.refresh()
        version=int(self.db.execute("SELECT value FROM graph_meta WHERE key='version'").fetchone()[0])
        futures=[{'id':i,'depends_on':json.loads(d),'state':s,'expected_kind':k,'version':v}
                  for i,d,s,k,v in self.db.execute('SELECT id,depends_on,state,expected_kind,version FROM future_scopes ORDER BY id')]
        tasks=[{'id':t.id,'scope':t.scope,'state':st,'attempt':a} for spec,st,a in self.db.execute('SELECT spec,state,attempt FROM tasks ORDER BY rowid') for t in [_task_from_json(spec)]]
        return {'version':version,'tasks':tasks,'future_scopes':futures,'ready':[t.id for t in self.manager.ready_tasks()]}

    def refresh(self):
        with self.db:
            self._complete()

def _task_from_json(spec):
    return TaskSpec(**json.loads(spec))
