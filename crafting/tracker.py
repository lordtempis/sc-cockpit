"""Host-only Crafting application service; telemetry and replay stay independent."""
import json
import re
from pathlib import Path
import sqlite3
import threading
from . import catalogue, exchange
from .scanner import Scanner
from .store import CHANNELS, Store, audit, now

DISPLAY_FIELDS = ('category', 'subcategory', 'manufacturer', 'size',
                  'contractor', 'faction', 'sources', 'obtainability')
OWNED_STATES = ('awarded', 'owned')


def award_identity(event):
    return event['name'], event['blueprint'], event['item']


def match_names(db, env, player, content):
    if not isinstance(content, str) or len(content) > 150000:
        raise ValueError('Paste up to 500 blueprint names.')
    names = list(dict.fromkeys(line.strip() for line in content.splitlines() if line.strip()))
    if not 1 <= len(names) <= 500:
        raise ValueError('Paste between 1 and 500 blueprint names, one per line.')
    matcher = catalogue.Matcher(db, env)
    states = dict(db.execute('SELECT id,state FROM assessment WHERE env=? AND player=?', (env, player)))
    matches = {}
    unmatched = []
    for name in names:
        ident = matcher.resolve(dict(name=name, blueprint=None, item=None, build=None, player=player))
        if ident in matcher.current:
            matches.setdefault(ident, dict(id=ident, name=matcher.current[ident]['name'], state=states.get(ident)))
        else:
            unmatched.append(name)
    return dict(matches=list(matches.values()), unmatched=unmatched)


class Tracker:
    def __init__(self, directory, game_log=None, start=True):
        self.store = Store(directory)
        self.match_revision = None
        self.matcher = None
        self.scanner = Scanner(self.store, self.match_events)
        self.job_lock = threading.Lock()
        self.job = 'Idle'
        self.download_worker = None
        cfg = self.store.settings()
        if game_log and not cfg.get('custom_root'):
            game_log = Path(game_log)
            channel = game_log.parent.name.upper()
            self.store.configure(root=str(game_log.parent.parent if channel in CHANNELS else game_log.parent),
                                 log=str(game_log), env=channel if channel in CHANNELS else 'UNIDENTIFIED')
        with self.store.db() as db:
            if not db.execute("SELECT 1 FROM edition WHERE env='LIVE'").fetchone():
                catalogue.install(db, json.loads(Path(__file__).with_name(
                    'reference.json').read_text(encoding='utf8')))
            if cfg.get('matcher_version', 0) < 2:
                for env, in db.execute('SELECT DISTINCT env FROM event'):
                    catalogue.reconcile(db, env)
                db.execute("INSERT OR REPLACE INTO setting VALUES('matcher_version','2')")
        self.thread = threading.Thread(target=self.scanner.run, daemon=True, name='blueprint-logs')
        if start:
            self.thread.start()

    def match_events(self, db, env, ids):
        # One index per catalogue/alias revision across every chunk of the background scan.
        revision = db.execute(
            'SELECT (SELECT version FROM edition WHERE env=?), (SELECT max(rowid) FROM alias WHERE env=?)',
            (env, env)).fetchone()
        signature = (env, *revision)
        if signature != self.match_revision:
            self.matcher = catalogue.Matcher(db, env)
            self.match_revision = signature
        catalogue.reconcile(db, env, ids, self.matcher)

    def close(self):
        self.scanner.stop.set()
        self.scanner.wake.set()
        if self.thread.is_alive():
            self.thread.join(2)
        if self.download_worker and self.download_worker.is_alive():
            self.download_worker.join(2)

    def scope(self, db, q):
        cfg = self.store.settings()
        env = q.get('env') or cfg.get('env', 'LIVE')
        if env not in CHANNELS:
            raise ValueError('Select a supported environment.')
        profiles = dict(db.execute('SELECT player,label FROM profile WHERE env=? ORDER BY label,player', (env,)))
        profiles.setdefault('personal', 'Local manual collection')
        player = q.get('player') or (self.scanner.health.get('player') if env == cfg.get('env', 'LIVE') else None)
        if player not in profiles:
            if q.get('player'):
                raise ValueError('Unknown profile for this environment.')
            player = next(iter(profiles))
        return env, player, profiles

    def read(self, q):
        with self.store.db() as db:
            db.execute('BEGIN')
            view = q.get('view', 'list')
            cfg = {r[0]: json.loads(r[1]) for r in db.execute('SELECT key,value FROM setting')}
            with self.scanner.lock:
                health = self.scanner.health.copy()
            if view == 'status':
                revision = db.execute('SELECT IFNULL(MAX(seq),0) FROM activity').fetchone()[0]
                awards = []
                if cfg.get('notifications') and q.get('since') is not None:
                    rows = db.execute("SELECT message FROM activity WHERE seq>? AND env=? AND kind='live' ORDER BY seq",
                                      (max(0, int(q['since'])), cfg.get('env', 'LIVE')))
                    awards = [r[0] for r in rows]
                return dict(revision=revision, health=health, awards=awards, job=self.job)
            env, player, profiles = self.scope(db, q)
            scope = env, player
            entries, edition = catalogue.records(db, env)
            common = dict(env=env, player=player, profiles=profiles, edition=edition, channels=CHANNELS)
            evs = [dict(r) for r in db.execute(
                'SELECT id,name,matched,stamp,build,patch,blueprint,item,source,origin FROM event WHERE env=? AND player=? ORDER BY stamp DESC,id', scope)]
            matched = {}
            for e in evs:
                if e['matched']:
                    matched.setdefault(e['matched'], []).append(e)
            changes = {r['id']: r for r in db.execute('SELECT * FROM assessment WHERE env=? AND player=?', scope)}
            cutoff = db.execute('SELECT stamp FROM reset WHERE env=? AND player=?', scope).fetchone()
            wipe = cutoff[0] if cutoff else None
            for ident in (changes.keys() | matched.keys()) - entries.keys():
                old = db.execute(
                    'SELECT data,version FROM catalogue WHERE env=? AND id=? ORDER BY rowid DESC LIMIT 1', (env, ident)).fetchone()
                entries[ident] = json.loads(old[0]) if old else dict(id=ident, name=ident)
                entries[ident]['obtainability'] = 'unverified'
                entries[ident]['retained'] = True
                entries[ident]['catalogue_version'] = old['version'] if old else None

            def summary(e):
                ident = e['id']
                award = matched.get(ident, [{}])[0]
                latest = award.get('stamp')
                change = changes.get(ident)
                state = change['state'] if change else None
                if not state:
                    # Older Wiki snapshots stored the same default-access flag as a source label.
                    default = e.get('is_available_by_default', edition.get('source') == catalogue.API
                                    and isinstance(e.get('sources'), list) and 'Default access' in e['sources'])
                    if latest and (not wipe or latest >= wipe):
                        state = 'awarded'
                    elif default and not e.get('retained'):
                        state = 'default'
                    else:
                        state = 'uncertain' if latest else 'unrecorded'
                return dict(id=ident, name=e['name'], search=' '.join(e.get('aliases', [])), state=state,
                            wish=bool(change and change['wish']), latest=latest, origin=award.get('origin'),
                            size=catalogue.equipment_size(e),
                            **{k: e.get(k) for k in DISPLAY_FIELDS if k not in ('obtainability', 'size')},
                            obtainability=e.get('obtainability', 'unverified'))
            if view == 'evidence':
                row = db.execute('SELECT * FROM event WHERE id=? AND env=? AND player=?',
                                 (q.get('id'), *scope)).fetchone()
                if not row:
                    raise ValueError('Unknown acquisition for this profile.')
                result = dict(row)
                result['files'] = [r[0]
                                   for r in db.execute('SELECT path FROM evidence WHERE event=? ORDER BY path', (row['id'],))]
                for label in ('MissionId', 'ObjectiveId'):
                    m = re.search(r'\b'+label+r': \[([a-f0-9-]{36})\]', row['raw'] or '', re.I)
                    if m and m[1] != '00000000-0000-0000-0000-000000000000':
                        result[label] = m[1]
                return result
            if view == 'award':
                event = next((e for e in evs if e['id'] == q.get('id')), None)
                if not event:
                    raise ValueError('Unknown acquisition for this profile.')
                history = [e for e in evs if not e['matched'] and award_identity(e) == award_identity(event)]
                return dict(**common, event=event, history=history,
                            targets=[dict(id=e['id'], name=e['name']) for e in entries.values() if not e.get('retained')])
            if view == 'detail':
                ident = q.get('id')
                if ident not in entries:
                    raise ValueError('Unknown blueprint.')
                assessment = summary(entries[ident])
                cached = db.execute('SELECT data FROM blueprint_detail WHERE env=? AND version=? AND id=?',
                                    (env, edition.get('version'), ident)).fetchone()
                if cached:
                    entries[ident].update(json.loads(cached[0]))
                return dict(**common, detail_cached=bool(cached), entry=entries[ident], assessment=assessment, history=matched.get(ident, []))
            if view == 'settings':
                diag = dict(db.execute("""SELECT 'parsed',coalesce(sum(json_extract(data,'$.parsed')),0) FROM cursor WHERE env=?
                    UNION ALL SELECT 'rejected',coalesce(sum(json_extract(data,'$.rejected')),0) FROM cursor WHERE env=?
                    UNION ALL SELECT 'duplicates',coalesce(sum(json_extract(data,'$.duplicates')),0) FROM cursor WHERE env=?""", (env, env, env)))
                diag.update(builds=sorted({e['build'] for e in evs if e['build']}), events=len(evs), matched=sum(map(len, matched.values())), unresolved=len(evs)-sum(map(len, matched.values())),
                            unresolved_names=sorted({e['name'] for e in evs if not e['matched']}))
                info = db.execute('SELECT build,patch FROM edition_info WHERE env=? AND version=?',
                                  (env, edition.get('version'))).fetchone()
                compatibility = 'Unknown · no verified exact-build mapping'
                if env == cfg.get('env', 'LIVE') and info and info['build'] and health.get('build'):
                    compatibility = ('Exact build match' if info['build'] == health['build']
                                     else 'Different recorded build; compatibility unverified')+' · catalogue '+info['build']
                return dict(**common, settings=cfg, health=health, diagnostics=diag, job=self.job, compatibility=compatibility)
            if view == 'activity':
                offset = max(0, int(q.get('offset', 0)))
                rows = db.execute(
                    "SELECT stamp,kind,message FROM activity WHERE env=? AND (player=? OR player='') ORDER BY seq DESC LIMIT 51 OFFSET ?", (*scope, offset))
                return dict(**common, rows=[dict(r) for r in rows])
            if view == 'export':
                return dict(content=exchange.export(db, *scope, q.get('subset', 'all'), q.get('encoding', 'json')))
            if view != 'list':
                raise ValueError('Unknown collection view.')
            rows = [summary(e) for e in entries.values()]
            unresolved = [e for e in evs if not e['matched']]
            groups = {}
            for event in unresolved:
                # The newest occurrence represents the group. Keep conflicting supplied identifiers separate.
                group = groups.setdefault(award_identity(event), dict(
                    id=event['id'], name=event['name'], latest=event['stamp'], origin=event['origin'], occurrences=0,
                    state='uncertain' if wipe and event['stamp'] < wipe else 'unmatched'))
                group['occurrences'] += 1
            obtainable = [r for r in rows if r['obtainability'] == 'obtainable']
            counts = dict(obtainable=len(obtainable), owned=sum(r['state'] in OWNED_STATES for r in rows),
                          defaults=sum(r['state'] == 'default' for r in rows),
                          historical=len(matched), awards=len(evs), unresolved=len(unresolved), unrecorded=sum(r['state'] == 'unrecorded' for r in rows),
                          complete=cfg.get('complete:'+env, False), owned_obtainable=sum(r['state'] in OWNED_STATES for r in obtainable))
            return dict(**common, rows=rows, counts=counts, unresolved=unresolved, award_groups=list(groups.values()),
                        wipe=wipe, recent=evs[:10])

    def command(self, q):
        if not isinstance(q, dict):
            raise ValueError('Invalid tracker request.')
        action = q.get('action')
        if action == 'configure':
            env = q.get('environment')
            root = q.get('root')
            if env not in CHANNELS or not isinstance(root, str) or len(root) > 4096:
                raise ValueError('Invalid installation settings.')
            changes = dict(env=env, monitor=q.get('monitor') is True, notifications=q.get('notifications') is True)
            old = self.store.settings()
            if root != old.get('root', '') or env != old.get('env', 'LIVE'):
                changes.update(root=root.strip(), custom_root=True, log='')
            self.store.configure(**changes)
            self.scanner.request()
            return dict(saved=True)
        if action in ('scan', 'rebuild'):
            self.scanner.request(action == 'rebuild')
            return dict(queued=True)
        if action == 'wiki_detail':
            ident = q.get('id')
            with self.store.db() as db:
                env, _, _ = self.scope(db, q)
                entries, edition = catalogue.records(db, env)
                entry = entries.get(ident, {})
                if edition.get('source') != catalogue.API or not entry.get('wiki_version'):
                    raise ValueError('Select a versioned Wiki catalogue entry.')
            # The external call never holds a database write transaction.
            detail = catalogue.wiki_detail(ident, entry['wiki_version'])
            with self.store.db() as db:
                db.execute('INSERT OR REPLACE INTO blueprint_detail VALUES(?,?,?,?)',
                           (env, edition['version'], ident, json.dumps({k: v for k, v in detail.items() if v is not None})))
            return dict(saved=True)
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            env, player, _ = self.scope(db, q)
            if action == 'match_names':
                return match_names(db, env, player, q.get('content'))
            if action == 'update':
                version = q.get('version', '')
                if not isinstance(version, str) or len(version) > 120:
                    raise ValueError('Invalid Wiki version code.')
                if not self.job_lock.acquire(False):
                    raise ValueError('A catalogue download is already running.')
                self.job = 'Downloading'

                def download():
                    try:
                        doc = catalogue.wiki_catalogue(env, version, lambda n: setattr(
                            self, 'job', f'Downloaded {n} entries'))
                        if self.scanner.stop.is_set():
                            return
                        with self.store.db() as conn:
                            catalogue.install(conn, doc)
                        self.job = f"Updated {len(doc['entries'])} entries"
                    except Exception as exc:
                        message = 'Update failed · '+str(exc)
                        if not self.scanner.stop.is_set():
                            try:
                                with self.store.db() as conn:
                                    audit(conn, env, '', 'catalogue error', message)
                            except (OSError, sqlite3.Error) as log_error:
                                message += ' · Could not save activity: '+str(log_error)
                        self.job = message
                    finally:
                        self.job_lock.release()
                self.download_worker = threading.Thread(target=download, daemon=True, name='blueprint-catalogue')
                self.download_worker.start()
                return dict(queued=True)
            if action == 'catalogue':
                doc = q.get('document')
                catalogue.validate(doc)
                if doc['environment'] != env:
                    raise ValueError('Select the environment of this catalogue first.')
                catalogue.install(db, doc)
            elif action in ('preview', 'import'):
                content = q.get('content')
                if q.get('restore') is True:
                    player = exchange.restore_profile(content, env)
                result = exchange.import_rows(db, env, player, content, action ==
                                              'import', q.get('external') is True)
                if action == 'import' and q.get('restore') is True and player != 'personal':
                    db.execute('INSERT OR IGNORE INTO profile VALUES(?,?,?)',
                               (env, player, 'Restored profile '+player[-6:]))
                return dict(**result, profile=player)
            elif action == 'reset':
                db.execute('INSERT OR REPLACE INTO reset VALUES(?,?,?)', (env, player, now()))
                audit(db, env, player, 'ownership reset',
                      'Earlier historical awards marked uncertain. Manual assessments retained.')
            elif action in ('ownership', 'wish', 'alias'):
                ident = q.get('id')
                if not isinstance(ident, str) or not db.execute('SELECT 1 FROM catalogue WHERE env=? AND id=? UNION SELECT 1 FROM assessment WHERE env=? AND player=? AND id=?', (env, ident, env, player, ident)).fetchone():
                    raise ValueError('Select a known blueprint.')
                if action == 'alias':
                    event = db.execute('SELECT * FROM event WHERE id=? AND env=? AND player=?',
                                       (q.get('event'), env, player)).fetchone()
                    if not event:
                        raise ValueError('Unknown acquisition for this profile.')
                    db.execute('INSERT OR REPLACE INTO alias VALUES(?,?,?,?,?)', (env, player,
                               '*' if q.get('all_builds') is True else event['build'] or '', event['name'], ident))
                    audit(db, env, player, 'confirmed alias', event['name']+' → '+ident)
                    catalogue.reconcile(db, env)
                else:
                    value = q.get('value')
                    field = 'state' if action == 'ownership' else 'wish'
                    if action == 'ownership' and value not in exchange.STATES or action == 'wish' and type(value) != bool:
                        raise ValueError('Invalid assessment.')
                    args = env, player, ident
                    db.execute('INSERT OR IGNORE INTO assessment(env,player,id) VALUES(?,?,?)', args)
                    if db.execute(f'UPDATE assessment SET {field}=? WHERE env=? AND player=? AND id=? AND {field} IS NOT ?', (value, *args, value)).rowcount:
                        audit(db, env, player, action, ident+' · '+str(value))
            else:
                raise ValueError('Unknown tracker action.')
        return dict(saved=True)


class HostTracker:
    """Keep a damaged personal database from interrupting the cockpit."""

    def __init__(self, directory, game_log=None):
        self.directory = Path(directory)
        self.game_log = game_log
        self.tracker = None
        self.lock = threading.Lock()
        self.error = ''
        self.open()

    def open(self):
        try:
            self.tracker = Tracker(self.directory, self.game_log)
        except (ValueError, sqlite3.Error, OSError) as exc:
            self.error = str(exc)

    def read(self, q):
        if self.tracker:
            return self.tracker.read(q)
        return dict(error=self.error, recovery=True)

    def command(self, q):
        with self.lock:
            if self.tracker:
                return self.tracker.command(q)
            if q.get('action') != 'recover':
                raise ValueError(self.error)
            from tempfile import mkdtemp
            backup = Path(mkdtemp(prefix='preserved-', dir=self.directory))
            for suffix in ('', '-wal', '-shm', '-journal'):
                path = self.directory/('blueprints.sqlite3'+suffix)
                if path.exists():
                    path.rename(backup/path.name)
            self.open()
            if not self.tracker:
                raise ValueError(self.error)
            return dict(backup=str(backup))

    def close(self):
        if self.tracker:
            self.tracker.close()
