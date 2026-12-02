"""Read-only, resumable Game.log and logbackups scanner."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
from datetime import datetime

from kill_monitor import HEADER, LOGIN, MAX_LINE
from session_activity import HUD
from .store import CHANNELS, add_event, audit, key, now

AWARD = re.compile(HEADER + r'<' + HUD +
                   r'>\s+Added notification "(?:Received Blueprint|Bauplan erhalten):\s*(?P<name>[^\r\n]+?):\s*"\s+\[\d+\] to queue\.')
PREFIXES = (b'Received Blueprint:', b'Bauplan erhalten:')
CHUNK = 1024 * 1024
HEADER_BUILD = re.compile(rb'^<[^>]+>\s+BackupNameAttachment=" Build\((\d+)\)')
HEADER_FILE_VERSION = re.compile(rb'^<[^>]+>\s+FileVersion:\s*([0-9.]+)')

HEADER_BRANCH = re.compile(rb'^<[^>]+> Branch: sc-(?:alpha|release)-([0-9]+(?:\.[0-9]+)+)\b')


def location(root, env):
    path = Path(root)
    if path.name.upper() in CHANNELS:
        return path if path.name.upper() == env else path.parent / env
    if (path / 'Game.log').is_file() and not (path / env).is_dir():
        return path
    return path / env


class Scanner:
    def __init__(self, store, on_event=None):
        self.store = store
        self.on_event = on_event
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.rebuild = False
        self.health = {'status': 'Starting', 'processed': 0, 'total': 0, 'errors': 0}
        self.last_live = 0.
        self.error_messages = {}

    def request(self, rebuild=False):
        with self.lock:
            self.rebuild |= rebuild
            self.wake.set()

    def report(self, **values):
        with self.lock:
            self.health.update(values)

    def read(self, path, env, live=False, catch_up=False):
        """Commit awards and the cursor together. End an incomplete record at the next newline."""
        path = Path(path)
        with self.store.db() as db:
            old = db.execute('SELECT data FROM cursor WHERE env=? AND path=?', (env, str(path))).fetchone()
        cursor = json.loads(old[0]) if old else {}
        stat = path.stat()
        if not live and cursor.get('stat') == [stat.st_size, stat.st_mtime_ns]:
            return False
        with path.open('rb') as f:
            stat = os.fstat(f.fileno())
            start = cursor.get('at', 0)
            f.seek(max(0, start-64))
            anchor = f.read(min(start, 64)).hex()
            f.seek(0)
            head = f.readline(512)
            signature = hashlib.sha256(head).hexdigest()
            session = signature if HEADER_BUILD.match(head) else key(
                str(path), stat.st_dev, stat.st_ino, signature)
            # A restarted game can rewrite the same inode with the same header and tail.
            # Recheck the prefix containing login records, even when the new file grew.
            f.seek(0)
            prefix = hashlib.sha256(f.read(min(start, 4096))).hexdigest()
            previous_stat = cursor.get('stat')
            rewritten = previous_stat and previous_stat[0] == stat.st_size and previous_stat[1] != stat.st_mtime_ns
            if (rewritten or cursor.get('prefix') != prefix or cursor.get('head') != signature or cursor.get('anchor') != anchor or stat.st_size < start
                    or cursor.get('identity') != [stat.st_dev, stat.st_ino]):
                start = 0
                cursor = dict(head=signature, identity=[stat.st_dev, stat.st_ino], player='unknown-'+session,
                              label='Unidentified session '+session[:8], build=None, patch=None,
                              historic=stat.st_size if catch_up or not live else 0,
                              duplicates=0, parsed=0, rejected=0)
            if catch_up:
                cursor['historic'] = stat.st_size
            f.seek(start)
            block = f.read(CHUNK)
            end = block.rfind(b'\n')+1
            skip = cursor.get('skip', False)
            if not end and len(block) < MAX_LINE and old and not catch_up and not block:
                return False
            if not end and len(block) >= MAX_LINE:
                end = len(block)
                cursor['skip'] = True
            pos = start
            matched_events = []
            with self.store.db() as db:
                for line in block[:end].splitlines(keepends=True):
                    pos += len(line)
                    if skip:
                        skip = not line.endswith(b'\n')
                        cursor['skip'] = skip
                        continue
                    if len(line) > MAX_LINE or not line.endswith(b'\n'):
                        continue
                    if b'BackupNameAttachment=' in line:
                        m = HEADER_BUILD.search(line)
                        if m:
                            cursor['build'] = m[1].decode()
                    elif b'FileVersion:' in line:
                        m = HEADER_FILE_VERSION.search(line)
                        if m:
                            cursor['file_version'] = m[1].decode()
                    elif b'> Branch:' in line:
                        m = HEADER_BRANCH.match(line)
                        if m:
                            cursor['patch'] = m[1].decode()
                    elif b'<AccountLoginCharacterStatus_Character>' in line:
                        m = LOGIN.match(line.decode('utf8', 'replace'))
                        if m:
                            fields = dict(s.split(' ', 1) for s in m[2].split(' [', 1)[0].split(' - ') if ' ' in s)
                            if fields.get('state') not in (None, 'STATE_CURRENT'):
                                continue
                            label = fields.get('name', '').strip()
                            account = fields.get('accountId', '')
                            cursor['player'] = ('account-'+key(account, label.casefold()) if account.isdigit() and account != '0'
                                                and label else 'session-'+key(session, label))
                            cursor['label'] = label or 'Unidentified session '+session[:8]
                    elif b'<SHUDEvent_OnNotification>' in line and any(p in line for p in PREFIXES):
                        raw = line.decode('utf8', 'replace').rstrip('\r\n')
                        m = AWARD.match(raw)
                        try:
                            if not m or not m['name'].strip():
                                raise ValueError()
                            stamp = datetime.fromisoformat(m['stamp'].replace('Z', '+00:00')).isoformat()
                        except ValueError:
                            cursor['rejected'] += 1
                            continue
                        cursor['parsed'] += 1
                        event = dict(stamp=stamp, name=m['name'].strip(),
                                     build=cursor['build'], patch=cursor['patch'], raw=raw)
                        origin = 'live' if live and pos > cursor['historic'] else 'historical'
                        eid, fresh, enriched = add_event(db, env, cursor['player'], event, str(path), origin)
                        if not fresh:
                            cursor['duplicates'] += 1
                        if fresh or enriched:
                            matched_events.append(eid)
                        db.execute('INSERT OR REPLACE INTO profile VALUES(?,?,?)',
                                   (env, cursor['player'], cursor['label']))
                cursor['at'] = start+end
                f.seek(0)
                cursor['prefix'] = hashlib.sha256(f.read(min(cursor['at'], 4096))).hexdigest()
                f.seek(max(0, cursor['at']-64))
                cursor['anchor'] = f.read(min(cursor['at'], 64)).hex()
                cursor['stat'] = [stat.st_size, stat.st_mtime_ns] if len(block) < CHUNK else None
                if live and cursor['player'] and not cursor['player'].startswith('unknown-'):
                    db.execute('INSERT OR REPLACE INTO profile VALUES(?,?,?)',
                               (env, cursor['player'], cursor['label']))
                if self.on_event and matched_events:
                    self.on_event(db, env, matched_events)
                db.execute('INSERT OR REPLACE INTO cursor VALUES(?,?,?)', (env, str(path), json.dumps(cursor)))
        if live:
            self.report(player=cursor['player'], build=cursor['build'],
                        patch=cursor['patch'], file_version=cursor.get('file_version'))
        return len(block) == CHUNK

    def safe_read(self, path, env, live=False, catch_up=False):
        try:
            more = self.read(path, env, live, catch_up)
            self.error_messages.pop(str(path), None)
            return more
        except OSError as exc:
            message = type(exc).__name__ + ': ' + str(path)
            if self.error_messages.get(str(path)) != message:
                self.error_messages[str(path)] = message
                with self.store.db() as db:
                    audit(db, env, '', 'file error', message)
            self.report(errors=len(self.error_messages))
            return False

    def run(self):
        next_scan = 0
        previous = None
        while not self.stop.is_set():
            try:
                cfg = self.store.settings()
                env, root = cfg.get('env', 'LIVE'), cfg.get('root', '')
                active = Path(cfg['log']) if cfg.get('log') else location(root, env)/'Game.log'
                with self.lock:
                    forced = self.wake.is_set()
                    rebuild, self.rebuild = self.rebuild, False
                    self.wake.clear()
                changed = (env, str(active)) != previous
                previous = env, str(active)
                if changed:
                    self.error_messages.clear()
                    self.report(player=None, patch=None, build=None, file_version=None)
                if not root or not active.parent.is_dir():
                    self.report(status='Waiting for installation', path=str(active) if root else None)
                else:
                    if rebuild:
                        with self.store.db() as db:
                            db.execute('DELETE FROM cursor WHERE env=?', (env,))
                            audit(db, env, '', 'rebuild',
                                  'Replaying available logs; preserving acquisitions and corrections')
                    self.report(path=str(active))
                    if changed or forced or time.monotonic() >= next_scan:
                        backups = active.parent/'logbackups'
                        try:
                            files = sorted((p for p in backups.iterdir() if p.suffix.lower() ==
                                           '.log'), key=lambda p: p.name) if backups.is_dir() else []
                            self.error_messages.pop(str(backups), None)
                        except OSError as exc:
                            files = []
                            message = f'{type(exc).__name__}: {backups}'
                            if self.error_messages.get(str(backups)) != message:
                                self.error_messages[str(backups)] = message
                                with self.store.db() as db:
                                    audit(db, env, '', 'file error', message)
                        self.report(status='Scanning history', processed=0, total=len(files)+1)
                        for i, path in enumerate([active]+files):
                            first = True
                            while not self.stop.is_set() and not self.wake.is_set():
                                more = self.safe_read(path, env, path == active, first and path == active and (
                                    changed or rebuild or not cfg.get('monitor', True)))
                                first = False
                                if cfg.get('monitor', True) and path != active and time.monotonic()-self.last_live >= 1:
                                    self.safe_read(active, env, True)
                                    self.last_live = time.monotonic()
                                if not more:
                                    break
                            if self.stop.is_set() or self.wake.is_set():
                                break
                            self.report(processed=i+1, errors=len(self.error_messages))
                        else:
                            if rebuild and self.on_event:
                                with self.store.db() as db:
                                    self.on_event(db, env, None)
                            if not self.error_messages:
                                self.store.configure(last_scan=now())
                        next_scan = time.monotonic()+300
                    elif cfg.get('monitor', True):
                        self.safe_read(active, env, True)
                    self.report(status=('Waiting for Game.log' if not active.exists() else 'Monitoring') if cfg.get(
                        'monitor', True) else 'Live monitoring paused', errors=len(self.error_messages))
            except Exception as exc:
                self.report(status='Tracker error · '+str(exc))
            self.wake.wait(1)
