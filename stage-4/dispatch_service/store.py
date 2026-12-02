"""Durable key/value storage: SQLite in WAL mode with full fsync, written by one
background thread that group-commits. A response is sent only after every write
submitted before it has been committed (see `barrier`)."""
import asyncio
import queue
import sqlite3
import threading


def _connect(path):
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    return db


class Store:
    def __init__(self, path):
        self._db = _connect(path)
        self._queue = queue.Queue()
        self._seq = 0
        self._durable = 0
        self._waiters = []
        self._loop = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def load_all(self):
        return list(self._db.execute("SELECT k, v FROM kv"))

    def start(self, loop):
        self._loop = loop
        self._thread.start()

    def submit(self, ops, clear=False):
        """ops: list of (key, json_text). clear: drop everything first."""
        if not ops and not clear:
            return
        self._seq += 1
        self._queue.put((self._seq, ops, clear))

    async def barrier(self):
        if self._durable >= self._seq:
            return
        fut = self._loop.create_future()
        self._waiters.append((self._seq, fut))
        await fut

    def _advance(self, seq):
        self._durable = seq
        keep = []
        for need, fut in self._waiters:
            if need <= seq:
                if not fut.done():
                    fut.set_result(None)
            else:
                keep.append((need, fut))
        self._waiters = keep

    def _run(self):
        while True:
            batch = [self._queue.get()]
            while True:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            db = self._db
            db.execute("BEGIN IMMEDIATE")
            for _, ops, clear in batch:
                if clear:
                    db.execute("DELETE FROM kv")
                for k, v in ops:
                    if v is None:
                        db.execute("DELETE FROM kv WHERE k = ?", (k,))
                    else:
                        db.execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", (k, v))
            db.execute("COMMIT")
            self._loop.call_soon_threadsafe(self._advance, batch[-1][0])
