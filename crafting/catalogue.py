"""Versioned factual catalogue and conservative, inspectable matching."""
from collections import defaultdict
import json
import re
import unicodedata
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, urlopen

from .store import CHANNELS, audit, key, now

FORMAT = 'sc-cockpit.catalogue/1'
API = 'https://api.star-citizen.wiki/api/blueprints'
CLASS = re.compile(r'^\s*\[([EP])-S(\d{1,2})\]\s*',re.I)
STATES = {'obtainable','unverified','internal','deprecated','unobtainable'}
FIELDS = ('id','item','name','category','subcategory','manufacturer','size','classification','description',
          'sources','missions','contractor','faction','reputation','probability','recipe','materials',
          'quality','aliases','build','patch','environment','source','updated','obtainability','item_class')

def normal(value):
    # Preserve token boundaries, digits, Roman numerals and variant words.
    value = unicodedata.normalize('NFKC',CLASS.sub('',value)).casefold()
    return ' '.join(re.findall(r'[^\W_]+',value,re.UNICODE))

def records(db, env):
    edition = db.execute('SELECT * FROM edition WHERE env=?',(env,)).fetchone()
    current = {}
    if edition:
        for r in db.execute('SELECT data FROM catalogue WHERE env=? AND version=?',(env,edition['version'])):
            data = json.loads(r[0])
            current[data['id']] = data
    return current, dict(edition) if edition else {}

def validate(doc):
    if not isinstance(doc,dict) or doc.get('format')!=FORMAT or doc.get('environment') not in CHANNELS:
        raise ValueError('Select a version 1 SC Cockpit catalogue with a supported environment.')
    for field in ('build','patch'):
        if doc.get(field) is not None and not isinstance(doc[field],str): raise ValueError('Invalid catalogue '+field)
    for f in ('version','source','updated'):
        if not isinstance(doc.get(f),str) or not doc[f].strip(): raise ValueError('Catalogue requires '+f)
    entries=doc.get('entries')
    if not isinstance(entries,list) or not 0<len(entries)<=50000: raise ValueError('Invalid catalogue entry count.')
    seen=set()
    for e in entries:
        if not isinstance(e,dict) or any(not isinstance(e.get(k),str) or not 0<len(e[k])<=300 for k in ('id','name')):
            raise ValueError('Each entry needs a stable identifier and display name.')
        if e.get('size') is not None and type(e['size']) not in (str,int): raise ValueError('Invalid size.')
        if e['id'] in seen: raise ValueError('Duplicate catalogue identifier: '+e['id'])
        seen.add(e['id'])
        if e.get('obtainability','unverified') not in STATES: raise ValueError('Unknown obtainability.')
        aliases=e.get('aliases',[])
        if not isinstance(aliases,list) or any(not isinstance(a,str) for a in aliases):
            raise ValueError('Aliases must be a list of localized or former names.')
        for k in ('item','item_class','classification','build','patch','category','subcategory','manufacturer','contractor','faction'):
            if e.get(k) is not None and not isinstance(e[k],str): raise ValueError('Invalid '+k)

class Matcher:
    def __init__(self, db, env):
        self.current,self.edition=records(db,env)
        self.items=defaultdict(set)
        self.names=defaultdict(set)
        self.aliases=defaultdict(set)
        self.norm=defaultdict(set)
        self.builds=defaultdict(set)
        self.entries={}
        for row in db.execute('SELECT data FROM catalogue WHERE env=? ORDER BY rowid',(env,)):
            e=json.loads(row[0]); ident=e['id']
            self.entries[ident]=e
            if e.get('build'): self.builds[e['build']].add(ident)
            if e.get('item'): self.items[e['item']].add(ident)
            self.names[e['name']].add(ident)
            for n in [e['name'],*e.get('aliases',[])]:
                self.norm[normal(n)].add(ident)
            for n in e.get('aliases',[]): self.aliases[n].add(ident)
        self.manual={(r['player'],r['build'],r['name']):r['id'] for r in db.execute('SELECT * FROM alias WHERE env=?',(env,))}

    def resolve(self,e):
        if e['blueprint'] in self.entries: return e['blueprint']
        confirmed=self.manual.get((e['player'],e['build'] or '',e['name']))
        if confirmed in self.entries: return confirmed
        if e['blueprint']: return None
        if e['item']:
            candidates=self.items[e['item']]
            return next(iter(candidates)) if len(candidates)==1 else None
        prefix=CLASS.match(e['name'])
        for found in (self.names[e['name']],self.aliases[e['name']],self.norm[normal(e['name'])]):
            choices=set(found)
            if prefix:
                for ident in found:
                    entry=self.current.get(ident,self.entries[ident])
                    if entry.get('size') is not None and str(entry['size']).upper().lstrip('S') != prefix[2]:
                        choices.discard(ident)
                    cls=entry.get('classification')
                    if cls in ('P','E') and cls!=prefix[1].upper(): choices.discard(ident)
            if len(choices)>1 and e['build'] and choices & self.builds[e['build']]:
                choices &= self.builds[e['build']]
            if choices: return next(iter(choices)) if len(choices)==1 else None
        return None

def reconcile(db,env,ids=None):
    matcher=Matcher(db,env)
    if ids is None:
        rows=db.execute('SELECT * FROM event WHERE env=?',(env,))
    else:
        rows=(db.execute('SELECT * FROM event WHERE id=?',(i,)).fetchone() for i in ids)
    for e in rows:
        result=matcher.resolve(e)
        if result != e['matched']:
            db.execute('UPDATE event SET matched=? WHERE id=?',(result,e['id']))
            audit(db,env,e['player'],'reconciled' if result else 'unresolved',e['name'])
        elif ids is not None and not result:
            audit(db,env,e['player'],'unresolved',e['name'])

def install(db,doc):
    validate(doc)
    env=doc['environment']
    version=doc['version']+' @'+key(doc)[:12]
    for entry in doc['entries']:
        e={k:v for k,v in entry.items() if k in FIELDS}
        for field in ('source','updated','build','patch'):
            if field in doc: e.setdefault(field,doc[field])
        db.execute('INSERT OR IGNORE INTO catalogue VALUES(?,?,?,?)',(env,version,e['id'],json.dumps(e)))
    db.execute('INSERT OR REPLACE INTO edition_info VALUES(?,?,?,?)',(env,version,doc.get('build'),doc.get('patch')))
    db.execute('INSERT OR REPLACE INTO edition VALUES(?,?,?,?)',(env,version,doc['updated'],doc['source']))
    db.execute('INSERT OR REPLACE INTO setting VALUES(?,?)',('complete:'+env,json.dumps(doc.get('complete') is True)))
    reconcile(db,env)
    audit(db,env,'','catalogue',version)

def wiki_catalogue(env,version='',progress=lambda n:None):
    if env!='LIVE' and not version:
        raise ValueError('Select an explicit Wiki game-version code for a test channel.')
    args={'page[size]':'100'}
    if version: args['version']=version
    url=API+'?'+urlencode(args)
    entries=[]; seen=set(); versions=set()
    while url:
        if url in seen or len(seen)>=500: raise ValueError('Invalid catalogue pagination.')
        seen.add(url)
        target=urlsplit(url)
        if target.scheme!='https' or target.netloc!='api.star-citizen.wiki' or target.path!='/api/blueprints':
            raise ValueError('Unexpected catalogue page URL.')
        with urlopen(Request(url,headers={'Accept':'application/json','User-Agent':'SC-Cockpit/Blueprints'}),timeout=20) as res:
            blob=res.read(24*1024*1024+1)
        if len(blob)>24*1024*1024: raise ValueError('Catalogue page too large.')
        page=json.loads(blob)
        for row in page['data']:
            output=row.get('output') or {}
            name=output.get('name') or row.get('output_name') or row.get('output_class') or row['uuid']
            patch=row.get('game_version')
            if patch: versions.add(patch)
            missions=row.get('unlocking_missions')
            entries.append(dict(id=row['uuid'],name=name,item=output.get('uuid') or row.get('output_item_uuid'),
                item_class=output.get('class') or row.get('output_class'),category=output.get('type_label') or output.get('type'),
                subcategory=output.get('sub_type'),patch=patch,recipe=row.get('tiers') or row.get('requirement_groups'),
                materials=row.get('ingredients'),missions=missions, sources=['Default access'] if row.get('is_available_by_default') is True
                else ['Mission association'] if row.get('unlocking_missions_count') else None,
                obtainability='obtainable' if row.get('is_available_by_default') is True else 'unverified'))
        progress(len(entries))
        url=page['links']['next']
    if len(versions)>1: raise ValueError('Multiple game versions in one response. Cached catalogue retained.')
    return dict(format=FORMAT,version=next(iter(versions),version or 'Wiki default'),source=API,
                environment=env,updated=now(),complete=False,entries=entries)
