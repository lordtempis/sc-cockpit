"""Versioned factual catalogue and conservative, inspectable matching."""
from collections import defaultdict
import json
import re
import unicodedata
from urllib.parse import quote, urlsplit, urlencode
from urllib.request import Request, urlopen

from .store import CHANNELS, audit, key, now

FORMAT = 'sc-cockpit.catalogue/1'
API = 'https://api.star-citizen.wiki/api/blueprints'
CLASS = re.compile(r'^\s*\[([EP])-S(\d{1,2})\]\s*', re.I)
COMPONENT = re.compile(r'^\s*\[(MIL|CIV|IND|CMP|STH|BRK|COOL|QDRV|SHLD)-S(\d{1,2})-[A-D]\]\s*', re.I)
ITEM_SIZE = re.compile(r'(?:^|_)s(\d{1,2})(?:_|$)', re.I)
STATES = {'obtainable', 'unverified', 'internal', 'deprecated', 'unobtainable'}
FIELDS = ('id', 'item', 'name', 'category', 'subcategory', 'manufacturer', 'size', 'classification', 'description',
          'sources', 'missions', 'contractor', 'faction', 'reputation', 'probability', 'recipe', 'materials',
          'quality', 'aliases', 'build', 'patch', 'environment', 'source', 'updated', 'obtainability', 'item_class',
          'wiki_version', 'is_available_by_default', 'craft_time_label')


def normal(value):
    # Preserve token boundaries, digits, Roman numerals and variant words.
    prefix = CLASS.match(value) or COMPONENT.match(value)
    value = unicodedata.normalize('NFKC', value[prefix.end():] if prefix else value).casefold()
    return ' '.join(re.findall(r'[^\W_]+', value, re.UNICODE))


def equipment_size(entry):
    if entry.get('size') is not None:
        return entry['size']
    match = ITEM_SIZE.search(entry.get('item_class') or '')
    return int(match[1]) if match else None


def records(db, env):
    edition = db.execute('SELECT * FROM edition WHERE env=?', (env,)).fetchone()
    current = {}
    if edition:
        for r in db.execute('SELECT data FROM catalogue WHERE env=? AND version=?', (env, edition['version'])):
            data = json.loads(r[0])
            current[data['id']] = data
    return current, dict(edition) if edition else {}


def validate(doc):
    json.dumps(doc, allow_nan=False)
    if not isinstance(doc, dict) or doc.get('format') != FORMAT or doc.get('environment') not in CHANNELS:
        raise ValueError('Select a version 1 SC Cockpit catalogue with a supported environment.')
    for field in ('build', 'patch'):
        if doc.get(field) is not None and not isinstance(doc[field], str):
            raise ValueError('Invalid catalogue '+field)
    for f in ('version', 'source', 'updated'):
        if not isinstance(doc.get(f), str) or not doc[f].strip():
            raise ValueError('Catalogue requires '+f)
    entries = doc.get('entries')
    if not isinstance(entries, list) or not 0 < len(entries) <= 50000:
        raise ValueError('Invalid catalogue entry count.')
    seen = set()
    for e in entries:
        if not isinstance(e, dict) or any(not isinstance(e.get(k), str) or not 0 < len(e[k]) <= 300 for k in ('id', 'name')):
            raise ValueError('Each entry needs a stable identifier and display name.')
        if e.get('size') is not None and type(e['size']) not in (str, int):
            raise ValueError('Invalid size.')
        if 'is_available_by_default' in e and type(e['is_available_by_default']) is not bool:
            raise ValueError('Default access must be true or false.')
        if e['id'] in seen:
            raise ValueError('Duplicate catalogue identifier: '+e['id'])
        seen.add(e['id'])
        if e.get('obtainability', 'unverified') not in STATES:
            raise ValueError('Unknown obtainability.')
        aliases = e.get('aliases', [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) for a in aliases):
            raise ValueError('Aliases must be a list of localized or former names.')
        for k in ('item', 'item_class', 'classification', 'build', 'patch', 'category', 'subcategory', 'manufacturer', 'contractor', 'faction'):
            if e.get(k) is not None and not isinstance(e[k], str):
                raise ValueError('Invalid '+k)


class Matcher:
    def __init__(self, db, env):
        self.current, self.edition = records(db, env)
        self.items = defaultdict(set)
        self.names = defaultdict(set)
        self.aliases = defaultdict(set)
        self.norm = defaultdict(set)
        self.builds = defaultdict(set)
        self.entries = {}
        for row in db.execute('SELECT data FROM catalogue WHERE env=? ORDER BY rowid', (env,)):
            e = json.loads(row[0])
            ident = e['id']
            self.entries[ident] = e
            if e.get('build'):
                self.builds[e['build']].add(ident)
            if e.get('item'):
                self.items[e['item']].add(ident)
            self.names[e['name']].add(ident)
            for n in [e['name'], *e.get('aliases', [])]:
                self.norm[normal(n)].add(ident)
            for n in e.get('aliases', []):
                self.aliases[n].add(ident)
        self.manual = {(r['player'], r['build'], r['name']): r['id']
                       for r in db.execute('SELECT * FROM alias WHERE env=?', (env,))}

    def resolve(self, e):
        if e['blueprint'] in self.entries:
            return e['blueprint']
        confirmed = self.manual.get((e['player'], e['build'] or '', e['name']))
        if not confirmed:
            confirmed = self.manual.get((e['player'], '*', e['name']))
        if confirmed in self.entries:
            return confirmed
        if e['blueprint']:
            return None
        if e['item']:
            candidates = self.items.get(e['item'], ())
            return next(iter(candidates)) if len(candidates) == 1 else None
        prefix = CLASS.match(e['name']) or COMPONENT.match(e['name'])
        for found in (self.names.get(e['name'], ()), self.aliases.get(e['name'], ()), self.norm.get(normal(e['name']), ())):
            choices = set(found)
            if prefix:
                for ident in found:
                    entry = self.current.get(ident, self.entries[ident])
                    size = equipment_size(entry)
                    if size is not None and str(size).upper().lstrip('S') != prefix[2]:
                        choices.discard(ident)
                    cls = entry.get('classification')
                    if cls and cls.upper() in ('P', 'E', 'MIL', 'CIV', 'IND', 'CMP', 'STH', 'BRK') and cls.upper() != prefix[1].upper():
                        choices.discard(ident)
            if len(choices) > 1 and e['build'] and choices & self.builds[e['build']]:
                choices &= self.builds[e['build']]
            if choices:
                return next(iter(choices)) if len(choices) == 1 else None
        return None


def reconcile(db, env, ids=None, matcher=None):
    matcher = matcher or Matcher(db, env)
    if ids is None:
        rows = db.execute('SELECT * FROM event WHERE env=?', (env,))
    else:
        rows = (db.execute('SELECT * FROM event WHERE id=?', (i,)).fetchone() for i in ids)
    for e in rows:
        result = matcher.resolve(e)
        if result != e['matched']:
            db.execute('UPDATE event SET matched=? WHERE id=?', (result, e['id']))
            audit(db, env, e['player'], 'reconciled' if result else 'unresolved', e['name'])
        elif ids is not None and not result:
            audit(db, env, e['player'], 'unresolved', e['name'])


def install(db, doc):
    validate(doc)
    env = doc['environment']
    # A refresh with the same records reuses the snapshot even if the fetch date changed.
    fingerprint = {k: v for k, v in doc.items() if k not in ('updated', 'entries')}
    fingerprint['entries'] = sorted(doc['entries'], key=lambda entry: entry['id'])
    version = doc['version']+' @'+key(json.dumps(fingerprint, sort_keys=True, ensure_ascii=False))[:12]
    for entry in doc['entries']:
        e = {k: v for k, v in entry.items() if k in FIELDS}
        for field in ('source', 'updated', 'build', 'patch'):
            if field in doc:
                e.setdefault(field, doc[field])
        db.execute('INSERT OR IGNORE INTO catalogue VALUES(?,?,?,?)', (env, version, e['id'], json.dumps(e)))
    db.execute('INSERT OR REPLACE INTO edition_info VALUES(?,?,?,?)',
               (env, version, doc.get('build'), doc.get('patch')))
    db.execute('INSERT OR REPLACE INTO edition VALUES(?,?,?,?)', (env, version, doc['updated'], doc['source']))
    db.execute('INSERT OR REPLACE INTO setting VALUES(?,?)',
               ('complete:'+env, json.dumps(doc.get('complete') is True)))
    reconcile(db, env)
    audit(db, env, '', 'catalogue', version)


def wiki_json(url, limit):
    headers = {'Accept':'application/json','User-Agent':'SC-Cockpit/Blueprints'}
    with urlopen(Request(url, headers=headers), timeout=20) as response:
        blob = response.read(limit + 1)
    if len(blob) > limit:
        raise ValueError('Wiki response too large. Cached data retained.')
    return json.loads(blob)


def wiki_entry(row):
    output = row.get('output') or {}
    default = row.get('is_available_by_default') is True
    sources = []
    if default:
        sources.append('Default access')
    if row.get('unlocking_missions_count'):
        sources.append('Mission association')
    return dict(
        id=row['uuid'], name=output.get('name') or row.get(
            'output_name') or row.get('output_class') or row['uuid'],
        item=output.get('uuid') or row.get('output_item_uuid'),
        item_class=output.get('class') or row.get('output_class'),
        category=output.get('type_label') or output.get('type'), subcategory=output.get('sub_type'),
        wiki_version=row.get('game_version'), recipe=row.get('tiers') or row.get('requirement_groups'),
        materials=row.get('ingredients'), missions=row.get('unlocking_missions'), sources=sources,
        craft_time_label=row.get('craft_time_label'),
        obtainability='obtainable' if default else 'unverified', is_available_by_default=default)


def wiki_detail(ident, version):
    from uuid import UUID
    if str(UUID(ident)) != ident.lower() or not version:
        raise ValueError('A Wiki blueprint UUID and game version are required.')
    url = API + '/' + ident + '?' + urlencode({'version': version})
    entry = wiki_entry(wiki_json(url, 8*1024*1024)['data'])
    if entry['id'] != ident or entry['wiki_version'] != version:
        raise ValueError('Unexpected Wiki blueprint or version.')
    return entry


def wiki_catalogue(env, version='', progress=lambda n: None):
    if env != 'LIVE' and not version:
        raise ValueError('Select an explicit Wiki game-version code for a test channel.')
    version_url = API.rsplit('/',1)[0] + '/game-versions/' + quote(version or 'default',safe='')
    release = wiki_json(version_url, 512*1024)['data']
    code = release.get('code')
    if not isinstance(code,str) or not code or str(release.get('channel','')).upper()!=env:
        raise ValueError('Wiki game version belongs to a different or unknown environment. Select its exact version code.')
    build_code = re.fullmatch(r'([0-9]+(?:\.[0-9]+)+)-'+re.escape(env)+r'\.(\d+)',code,re.I)
    patch,build = build_code.groups() if build_code else (None,None)
    url = API+'?'+urlencode({'page[size]':'100','version':code})
    entries = []
    seen = set()
    while url:
        if url in seen or len(seen) >= 500:
            raise ValueError('Invalid catalogue pagination.')
        seen.add(url)
        target = urlsplit(url)
        if target.scheme != 'https' or target.netloc != 'api.star-citizen.wiki' or target.path != '/api/blueprints':
            raise ValueError('Unexpected catalogue page URL.')
        page = wiki_json(url, 24*1024*1024)
        meta = page.get('meta') or {}
        if 'current_page' in meta and meta['current_page'] != len(seen):
            raise ValueError('Unexpected Wiki page number. Cached catalogue retained.')
        for row in page['data']:
            entry = wiki_entry(row)
            if entry['wiki_version'] != code:
                raise ValueError('Blueprint page differs from the selected Wiki version. Cached catalogue retained.')
            entries.append(entry)
        progress(len(entries))
        if 'last_page' in meta:
            # Some Wiki next links repeat page[number]. Build a single pinned page request.
            last = meta['last_page']
            if type(last) != int or not len(seen) <= last <= 500:
                raise ValueError('Invalid Wiki page count.')
            url = API+'?'+urlencode({'page[size]': '100', 'page[number]': len(seen)+1, 'version': code}) if len(seen) < last else None
            if url is None and 'total' in meta and len(entries) != meta['total']:
                raise ValueError('Incomplete Wiki catalogue. Cached catalogue retained.')
        else:
            url = page['links']['next']
    return dict(format=FORMAT, version=code, source=API, patch=patch, build=build,
                environment=env, updated=now(), complete=False, entries=entries)
