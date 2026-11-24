"""Event-driven wake-up loop around a scheduler's ``tick``."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, Queue
from threading import Condition
import json
import time


class EventDrivenScheduler:
    """Wake-on-event scheduler with a low-frequency polling fallback.

    Events are coalesced by (kind, subject). Adapter callbacks run in a small
    executor, so a slow Select callback cannot hold the scheduling lock.
    """
    def __init__(self, scheduler, graph=None, fallback_seconds=2.0, workers=1, journal=None):
        self.scheduler=scheduler;self.graph=graph;self.fallback_seconds=fallback_seconds
        self.events=Queue();self.condition=Condition();self.pending=set();self.stop_requested=False
        self.executor=ThreadPoolExecutor(max_workers=workers);self.callbacks={};self.journal=Path(journal) if journal else None
        self.epoch=0
    def on(self, kind, callback): self.callbacks[kind]=callback
    def publish(self, kind, subject='*', payload=None):
        key=(kind,subject)
        with self.condition:
            if key not in self.pending:
                self.pending.add(key);self.events.put((kind,subject,payload));self.condition.notify()
    def _drain(self):
        out=[]
        while True:
            try: e=self.events.get_nowait();self.pending.discard((e[0],e[1]));out.append(e)
            except Empty: return out
    def step(self):
        events=self._drain(); self.epoch+=1
        for kind,subject,payload in events:
            cb=self.callbacks.get(kind)
            if cb: self.executor.submit(cb,subject,payload)
        self.scheduler.tick()
        if self.journal:
            with self.journal.open('a') as f:f.write(json.dumps({'time':time.time(),'kind':'scheduling_epoch','epoch':self.epoch,'events':[(k,s) for k,s,_ in events]})+'\n')
        return events
    def run(self, stop_when=None, timeout=None):
        started=time.time()
        while not self.stop_requested:
            self.step()
            if stop_when and stop_when(): break
            if timeout is not None and time.time()-started>=timeout: break
            with self.condition: self.condition.wait(timeout=self.fallback_seconds)
        self.executor.shutdown(wait=True)
    def stop(self):
        self.stop_requested=True
        with self.condition:self.condition.notify_all()
