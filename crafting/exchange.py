"""Portable, scoped evidence and manual assessments. Raw logs stay on the PC."""
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import PureWindowsPath
from .catalogue import reconcile
from .store import add_event, audit, key

FORMAT = 'sc-cockpit.collection/1'
STATES = ('owned', 'unowned', None)
COLUMNS = ['format', 'environment', 'profile', 'kind', 'data']


def export(db, env, profile, subset, encoding):
    if subset not in ('all','ownership','wishlist','events','unresolved'):
        raise ValueError('Unknown export subset.')
    scope = (env, profile)
    rows = []
    if subset in ('all','ownership','wishlist'):
        for r in db.execute('SELECT id,state,wish FROM assessment WHERE env=? AND player=?', scope):
            if r['state'] and subset != 'wishlist':
                rows.append(dict(kind='ownership', id=r['id'], state=r['state']))
            if r['wish'] and subset != 'ownership':
                rows.append(dict(kind='wishlist', id=r['id']))
    if subset in ('all','events','unresolved'):
        for r in db.execute('SELECT * FROM event WHERE env=? AND player=? ORDER BY stamp',scope):
            if subset == 'unresolved' and r['matched']: continue
            item = {k:r[k] for k in ('stamp','name','item','blueprint','patch','build')}
            rows.append(dict(kind='event',source=PureWindowsPath(r['source']).name,**item))
    if subset == 'all':
        for r in db.execute('SELECT build,name,id FROM alias WHERE env=? AND player=?',scope):
            rows.append(dict(kind='alias', **dict(r)))
        for r in db.execute('SELECT stamp FROM reset WHERE env=? AND player=?', scope):
            rows.append(dict(kind='reset', stamp=r['stamp']))
    if encoding == 'json':
        return json.dumps(dict(format=FORMAT,environment=env,profile=profile,rows=rows),ensure_ascii=False,indent=2)
    if encoding != 'csv': raise ValueError('Select JSON or CSV.')
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([FORMAT,env,profile,row['kind'],json.dumps(row,ensure_ascii=False)])
    return out.getvalue()


def import_rows(db, env, player, content, apply=False):
    if not isinstance(content,str): raise ValueError('Select a collection file.')
    content = content.lstrip('\ufeff').strip()
    if content.startswith('{'):
        doc = json.loads(content)
        if (doc.get('format'),doc.get('environment'),doc.get('profile')) != (FORMAT,env,player):
            raise ValueError('Collection version, environment or profile differs from the selection.')
        rows=doc.get('rows')
    else:
        reader=csv.DictReader(io.StringIO(content,newline=''))
        if reader.fieldnames != COLUMNS: raise ValueError('Expected an SC Cockpit version 1 collection CSV.')
        rows=[]
        for entry in reader:
            if [entry.get(k) for k in COLUMNS[:3]] != [FORMAT,env,player]:
                raise ValueError('CSV version, environment or profile differs from the selection.')
            row=json.loads(entry['data'])
            if not isinstance(row,dict) or row.get('kind') != entry['kind']: raise ValueError('Invalid CSV row kind.')
            rows.append(row)
    if not isinstance(rows,list) or len(rows)>100000: raise ValueError('Invalid collection row count.')
    result={'added':0,'duplicates':0,'conflicts':0}
    ids=[]
    db.execute('SAVEPOINT collection_import')
    try:
        for index,row in enumerate(rows,1):
            if not isinstance(row,dict): raise ValueError(f'Invalid row {index}.')
            kind=row.get('kind')
            def string(field,required=True):
                v=row.get(field)
                if v is None and not required: return None
                if not isinstance(v,str) or not v.strip() or len(v)>1024: raise ValueError(f'Invalid {field} at row {index}.')
                return v
            def timestamp():
                d=datetime.fromisoformat(string('stamp').replace('Z','+00:00'))
                if not d.tzinfo: raise ValueError(f'Time zone required at row {index}.')
                return d.astimezone(timezone.utc).isoformat()
            verdict='added'
            if kind=='event':
                ev={k:string(k,False) for k in ('blueprint','item','patch','build')}
                ev.update(name=string('name'),stamp=timestamp())
                eid,added=add_event(db,env,player,ev,PureWindowsPath(string('source',False) or 'Imported collection').name,'import')
                if added: ids.append(eid)
                else: verdict='duplicates'
            elif kind in ('ownership','wishlist'):
                ident=string('id')
                args=(env,player,ident)
                db.execute('INSERT OR IGNORE INTO assessment(env,player,id) VALUES(?,?,?)',args)
                old=db.execute('SELECT state,wish FROM assessment WHERE env=? AND player=? AND id=?',args).fetchone()
                if kind=='ownership':
                    state=string('state')
                    if state not in STATES: raise ValueError(f'Invalid ownership at row {index}.')
                    if old['state']: verdict='duplicates' if old['state']==state else 'conflicts'
                    else: db.execute('UPDATE assessment SET state=? WHERE env=? AND player=? AND id=?',(state,*args))
                elif old['wish']: verdict='duplicates'
                else: db.execute('UPDATE assessment SET wish=1 WHERE env=? AND player=? AND id=?',args)
            elif kind=='alias':
                ident,name=string('id'),string('name')
                build=string('build',False) if row.get('build') else ''
                args=(env,player,build,name)
                old=db.execute('SELECT id FROM alias WHERE env=? AND player=? AND build=? AND name=?',args).fetchone()
                if old: verdict='duplicates' if old[0]==ident else 'conflicts'
                else: db.execute('INSERT INTO alias VALUES(?,?,?,?,?)',(*args,ident))
            elif kind=='reset':
                stamp=timestamp()
                old=db.execute('SELECT stamp FROM reset WHERE env=? AND player=?',(env,player)).fetchone()
                if old: verdict='duplicates' if old[0]==stamp else 'conflicts'
                else: db.execute('INSERT INTO reset VALUES(?,?,?)',(env,player,stamp))
            else: raise ValueError(f'Unknown kind at row {index}.')
            result[verdict]+=1
        if apply and result['added']:
            reconcile(db,env)
            audit(db,env,player,'collection import',json.dumps(result))
        if not apply: db.execute('ROLLBACK TO collection_import')
    except Exception:
        db.execute('ROLLBACK TO collection_import')
        raise
    finally:
        db.execute('RELEASE collection_import')
    return result
