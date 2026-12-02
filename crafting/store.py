"""Durable acquisition evidence, separate from catalogue versions and assessments."""
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

CHANNELS = ('LIVE', 'PTU', 'EPTU', 'TECH-PREVIEW', 'PREVIEW', 'HOTFIX', 'UNIDENTIFIED')
SCHEMA = """
CREATE TABLE IF NOT EXISTS setting(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profile(env TEXT,player TEXT,label TEXT,PRIMARY KEY(env,player));
CREATE TABLE IF NOT EXISTS cursor(env TEXT,path TEXT,data TEXT NOT NULL,PRIMARY KEY(env,path));
CREATE TABLE IF NOT EXISTS event(id TEXT PRIMARY KEY,env TEXT,player TEXT,stamp TEXT,name TEXT,
    blueprint TEXT,item TEXT,patch TEXT,build TEXT,raw TEXT,source TEXT,origin TEXT,matched TEXT);
CREATE INDEX IF NOT EXISTS event_scope ON event(env,player,stamp);
CREATE TABLE IF NOT EXISTS evidence(event TEXT,path TEXT,PRIMARY KEY(event,path));
CREATE TABLE IF NOT EXISTS activity(seq INTEGER PRIMARY KEY,stamp TEXT,env TEXT,player TEXT,kind TEXT,message TEXT);
CREATE TABLE IF NOT EXISTS catalogue(env TEXT,version TEXT,id TEXT,data TEXT,PRIMARY KEY(env,version,id));
CREATE TABLE IF NOT EXISTS edition(env TEXT PRIMARY KEY, version TEXT,updated TEXT,source TEXT);
CREATE TABLE IF NOT EXISTS alias(env TEXT,player TEXT,build TEXT,name TEXT,id TEXT,PRIMARY KEY(env,player,build,name));
CREATE TABLE IF NOT EXISTS assessment(env TEXT,player TEXT,id TEXT,state TEXT,wish INTEGER DEFAULT 0,
    PRIMARY KEY(env,player,id));
CREATE TABLE IF NOT EXISTS reset(env TEXT,player TEXT,stamp TEXT,PRIMARY KEY(env,player));
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def key(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def audit(db, env, player, kind, message):
    db.execute('INSERT INTO activity(stamp,env,player,kind,message) VALUES(?,?,?,?,?)',
               (now(), env, player, kind, message))


class Store:
    def __init__(self, directory):
        self.path = Path(directory) / 'blueprints.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 2:
                raise ValueError('A newer SC Cockpit version is required for this collection.')
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Blueprint database integrity check failed.')
            if version < 2:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if tables and not {'event', 'cursor', 'assessment'}.issubset(tables):
                    raise ValueError('Unrecognized database schema. Original file preserved.')
                if tables:
                    backup = self.path.with_suffix(f'.before-v2-{key(now())[:8]}.sqlite3')
                    with closing(sqlite3.connect(backup)) as copy:
                        db.backup(copy)
                db.execute('PRAGMA journal_mode=WAL')
                db.executescript('BEGIN IMMEDIATE;' + SCHEMA)
                db.execute(
                    'CREATE TABLE IF NOT EXISTS edition_info(env TEXT,version TEXT,build TEXT,patch TEXT,PRIMARY KEY(env,version))')
                db.execute('CREATE INDEX IF NOT EXISTS catalogue_identity ON catalogue(env,id)')
                db.execute('PRAGMA user_version=2')
            db.execute(
                'CREATE TABLE IF NOT EXISTS blueprint_detail(env TEXT,version TEXT,id TEXT,data TEXT,PRIMARY KEY(env,version,id))')

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def settings(self):
        with self.db() as db:
            return {r[0]: json.loads(r[1]) for r in db.execute('SELECT key,value FROM setting')}

    def configure(self, **changes):
        with self.db() as db:
            db.executemany('INSERT OR REPLACE INTO setting VALUES(?,?)',
                           [(k, json.dumps(v)) for k, v in changes.items()])


def add_event(db, env, player, event, source, origin):
    eid = key(env, player, event['stamp'], event['name'], event.get('blueprint'), event.get('item'))
    added = db.execute('INSERT OR IGNORE INTO event VALUES(?,?,?,?,?,?,?,?,?,?,?,?,NULL)',
                       (eid, env, player, event['stamp'], event['name'], event.get('blueprint'), event.get('item'),
                        event.get('patch'), event.get('build'), event.get('raw'), source, origin)).rowcount
    db.execute('INSERT OR IGNORE INTO evidence VALUES(?,?)', (eid, source))
    enriched = False
    if added:
        audit(db, env, player, origin, event['name'])
    elif event.get('raw'):
        # An imported summary can arrive before its original log on another PC.
        enriched = bool(db.execute(
            'UPDATE event SET raw=?,source=?,origin=?,build=COALESCE(?,build),patch=COALESCE(?,patch) '
            'WHERE id=? AND raw IS NULL',
            (event['raw'], source, origin, event.get('build'), event.get('patch'), eid)).rowcount)
        if enriched:
            audit(db, env, player, 'log evidence recovered', event['name'])
    return eid, bool(added), enriched
