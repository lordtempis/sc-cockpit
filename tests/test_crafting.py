import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cockpit import State, handler_for
from crafting import catalogue
from crafting.scanner import location
from crafting.store import Store
from crafting.tracker import Tracker, HostTracker
from sharing import DisplayHandler
from test_sharing import request


FIXTURE = (Path(__file__).parent / 'fixtures/crafting/award.log').read_bytes()
HEADER, AWARD = FIXTURE.rsplit(b'\n', 2)[:2]
HEADER += b'\n'
AWARD += b'\n'
ORIGINAL = b'[P-S4] Deadbolt IV Cannon'
EXAMPLES = [('[E-S6] Omnisky XVIII Cannon', 'Omnisky XVIII Cannon'),
            ('[P-S5] Deadbolt V Cannon', 'Deadbolt V Cannon'), ('[E-S1] Attrition-1 Repeater', 'Attrition-1 Repeater')]


def line(name, ms=8):
    return AWARD.replace(ORIGINAL, name.encode()).replace(b'35.008Z', f'35.{ms:03d}Z'.encode())


def wait_for(check):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.04)
    raise AssertionError('Timed out waiting for tracker')


class BlueprintTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.log = self.root / 'StarCitizen' / 'LIVE' / 'Game.log'
        self.log.parent.mkdir(parents=True)
        self.archive = self.log.parent / 'logbackups'
        self.archive.mkdir()
        self.tracker = Tracker(self.root / 'data', self.log, start=False)
        self.addCleanup(self.tracker.close)

    def feed(self, content=FIXTURE, env='LIVE'):
        self.log.write_bytes(content)
        while self.tracker.scanner.read(self.log, env, live=True):
            pass
        return self.tracker.read(dict(env=env))

    def cmd(self, action, **options):
        return self.tracker.command(dict(action=action, **options))

    def install(self, entries, **extra):
        doc = dict(format=catalogue.FORMAT, environment='LIVE', version='test', source='fixture',
                   updated='2026-12-01', entries=entries)
        self.cmd('catalogue', document={**doc, **extra})

    def test_canonical_variants_and_malformed_candidates(self):
        content = HEADER + b''.join(line(name, i) for i, (name, _) in enumerate(EXAMPLES))
        content += line('Pulse "Rouge" Pistol', 4) + line('ZZ', 5).replace(b'[Notice]', b'[Chat]')
        content += line('ZZ', 6).replace(b' to queue.', b' cut') + b'ReuseChannel BlueprintLibraryService\n'
        s = self.feed(content)
        self.assertEqual(s['counts']['historical'], 3)
        self.assertEqual(s['counts']['owned'], 3)
        self.assertFalse(s['counts']['complete'])
        event, = s['unresolved']
        self.assertEqual(event['name'], 'Pulse "Rouge" Pistol')
        detail = self.tracker.read(dict(view='evidence', id=event['id']))
        self.assertIn('Pulse "Rouge"', detail['raw'])
        self.assertNotIn('MissionId', detail)
        self.assertEqual((detail['patch'], detail['build']), ('4.10.0', '13220821'))
        d = self.tracker.read(dict(view='settings'))['diagnostics']
        self.assertEqual((d['parsed'], d['rejected'], d['matched']), (4, 2, 3))

    def test_rotation_truncation_partial_line_duplicate_sources_and_restart(self):
        self.log.write_bytes(HEADER)
        r = self.tracker.scanner.read
        r(self.log, 'LIVE', True, True)
        with self.log.open('ab') as f:
            f.write(AWARD[:-8])
        r(self.log, 'LIVE', True)
        self.assertFalse(self.tracker.read({})['recent'])
        with self.log.open('ab') as f:
            f.write(AWARD[-8:])
        r(self.log, 'LIVE', True)
        ev, = self.tracker.read({})['recent']
        self.assertEqual(ev['origin'], 'live')
        backup = self.archive/'rotated.log'
        self.log.rename(backup)
        r(backup, 'LIVE')
        self.assertEqual(len(self.tracker.read(dict(view='evidence', id=ev['id']))['files']), 2)
        self.log.write_bytes(HEADER + line('Second'))
        r(self.log, 'LIVE', True)
        self.log.write_bytes(HEADER + line('Third'))
        r(self.log, 'LIVE', True)
        restarted = Tracker(self.root/'data', self.log, start=False)
        restarted.scanner.read(self.log, 'LIVE', True, True)
        self.assertEqual(len(restarted.read({})['recent']), 3)
        self.assertFalse(restarted.scanner.safe_read(self.root/'absent.log', 'LIVE'))
        self.assertEqual(restarted.scanner.health['errors'], 1)
        restarted.close()

    def test_background_import_of_300_files_and_rebuild(self):
        self.log.write_bytes(HEADER)
        for i in range(300):
            (self.archive/f'{i:04}.log').write_bytes(HEADER+line('Archive', i))
        self.tracker.thread.start()

        def done():
            return self.tracker.scanner.health.get('status') == 'Monitoring' and self.tracker.scanner.health.get('processed') == 301
        wait_for(done)
        self.assertEqual(self.tracker.read(dict(view='settings'))['diagnostics']['events'], 300)
        self.tracker.store.configure(notifications=True)
        since = self.tracker.read(dict(view='status'))['revision']
        with self.log.open('ab') as f:
            f.write(line('Live arrival'))
        wait_for(lambda: self.tracker.read(dict(view='status', since=since))['awards'])
        self.assertEqual(self.tracker.read(dict(view='status', since=since))['awards'], ['Live arrival'])
        first = self.tracker.store.settings()['last_scan']
        self.cmd('rebuild')
        wait_for(lambda: self.tracker.store.settings()['last_scan'] != first and done())
        d = self.tracker.read(dict(view='settings'))['diagnostics']
        self.assertEqual((d['events'], d['duplicates']), (301, 301))

    def test_scopes_and_manual_corrections(self):
        a = self.feed(HEADER+line(EXAMPLES[0][0]))
        profile = a['player']
        ident = a['recent'][0]['matched']
        self.cmd('ownership', id=ident, value='owned', player=profile)
        self.cmd('wish', id=ident, value=True, player=profile)
        self.cmd('reset', player=profile)
        self.assertEqual(self.tracker.read(dict(view='detail', id=ident, player=profile))
                         ['assessment']['state'], 'owned')
        self.cmd('ownership', id=ident, value=None, player=profile)
        detail = self.tracker.read(dict(view='detail', id=ident, player=profile))
        self.assertEqual(detail['assessment']['state'], 'uncertain')
        self.assertTrue(detail['assessment']['wish'])
        b = self.feed(HEADER.replace(b'accountId 1234', b'accountId 4321')+line(EXAMPLES[0][0]))
        self.assertNotEqual(profile, b['player'])
        self.assertFalse(self.tracker.read(
            dict(view='detail', id=ident, player=b['player']))['assessment']['wish'])
        ptu = self.feed(HEADER+line(EXAMPLES[0][0]), 'PTU')
        self.assertEqual(ptu['counts']['unresolved'], 1)
        self.assertEqual(location(self.log.parent, 'PTU'), self.log.parent.parent/'PTU')
        self.assertRaises(ValueError, self.cmd, 'alias', env='LIVE',
                          player=profile, id=ident, event=ptu['recent'][0]['id'])

    def test_ambiguous_names_aliases_renames_size_and_catalogue_updates(self):
        self.install([dict(id='a', name='Variant Alpha', size=1, classification='E', aliases=['V-1']),
                      dict(id='b', name='Variant Beta', size=2, classification='E', aliases=['V 1'])], build='13220821')
        s = self.feed(HEADER+line('v.1')+line('[E-S1] v 1', 9)+line('[P-S1] v 1', 10))
        self.assertEqual(s['counts']['unresolved'], 2)
        self.assertEqual(s['recent'][1]['matched'], 'a')
        self.cmd('alias', event=s['recent'][2]['id'], id='b')
        self.cmd('ownership', id='b', value='unowned')
        self.install([dict(id='a', name='Localized Alpha'), dict(id='b', name='New Beta')], build='13220821')
        self.assertEqual(self.tracker.read(dict(view='detail', id='b'))['assessment']['state'], 'unowned')
        with self.log.open('ab') as f:
            f.write(line('Variant Beta', 11))
        self.tracker.scanner.read(self.log, 'LIVE', True)
        self.assertEqual(self.tracker.read({})['recent'][0]['matched'], 'b')
        self.assertIn('Exact build match', self.tracker.read(dict(view='settings'))['compatibility'])
        old = self.tracker.read({})['edition']['version']
        self.assertRaises(ValueError, self.install, [dict(id='a', name='A'), dict(id='a', name='Duplicate')])
        self.assertEqual(self.tracker.read({})['edition']['version'], old)

    def test_library_evidence_across_wipe_and_catalogue_refresh(self):
        self.install([dict(id='shield', name='FR-66', item_class='shld_godi_s01_fr66_scitem'),
                      dict(id='starter', name='Starter suit', is_available_by_default=True),
                      dict(id='other', name='Other shield', obtainability='obtainable')], complete=True)
        name = '[MIL-S1-A] FR-66'
        s = self.feed(HEADER + line(name) + line(name, 9) + line('New name', 10) + line('New name', 11))
        self.assertEqual((s['counts']['owned'], s['counts']['defaults']), (1, 1))
        group, = s['award_groups']
        self.assertEqual((group['name'], group['occurrences'], group['state']), ('New name', 2, 'unmatched'))
        self.assertEqual(len(self.tracker.read(dict(view='award', id=group['id']))['history']), 2)
        self.assertRaises(ValueError, self.tracker.read, dict(view='award', id=group['id'], player='personal'))
        self.cmd('reset')
        after = self.tracker.read({})
        self.assertEqual((after['counts']['owned'], after['counts']['defaults']), (0, 1))
        self.assertEqual(after['award_groups'][0]['state'], 'uncertain')
        self.assertEqual(self.tracker.read(dict(view='detail', id='shield'))['assessment']['state'], 'uncertain')
        doc = dict(format='sc-cockpit.collection/1', environment='LIVE', profile=s['player'], rows=[
            dict(kind='event', name=name, stamp=after['wipe']),
            dict(kind='event', name='New name', stamp=after['wipe'])])
        self.cmd('import', content=json.dumps(doc))
        self.assertEqual(self.tracker.read({})['counts']['owned'], 1)
        self.cmd('alias', event=group['id'], id='other', all_builds=True)
        merged = self.tracker.read({})
        self.assertEqual((merged['counts']['owned'], merged['counts']['owned_obtainable']), (2, 1))
        self.assertFalse(merged['award_groups'])
        self.assertEqual(self.tracker.read(dict(view='award', id=group['id']))['event']['matched'], 'other')
        self.cmd('ownership', id='shield', value='unowned')
        self.assertEqual(self.tracker.read({})['counts']['owned'], 1)
        self.cmd('ownership', id='shield', value=None)
        self.assertEqual(self.tracker.read({})['counts']['owned'], 2)

    def test_component_matching_and_pasted_names_are_conservative(self):
        self.install([dict(id='small', name='Shield', item_class='shld_test_s01_shield_scitem'),
                      dict(id='large', name='Shield', size=2),
                      dict(id='known', name='Recon helmet', aliases=['Former helmet']),
                      dict(id='legacy', name='Starter', sources=['Default access'])], source=catalogue.API)
        self.cmd('ownership', id='small', value='unowned')
        pasted = 'Shield\n[MIL-S1-A] Shield\n[MIL-S1-A] Shield\n[CIV-S3-A] Shield\nFormer helmet\nRecon helmet\nUnknown'
        preview = self.cmd('match_names', content=pasted)
        self.assertEqual([(r['id'], r['state']) for r in preview['matches']], [('small', 'unowned'), ('known', None)])
        self.assertEqual(preview['unmatched'], ['Shield', '[CIV-S3-A] Shield', 'Unknown'])
        self.assertEqual((self.tracker.read({})['counts']['owned'], self.tracker.read({})['counts']['defaults']), (0, 1))
        self.cmd('wish', id='legacy', value=True)
        self.install([dict(id='known', name='Recon helmet')])
        self.assertEqual(self.tracker.read(dict(view='detail', id='legacy'))['assessment']['state'], 'unrecorded')

    def test_interchange_atomic_idempotent_and_conflict_aware(self):
        s = self.feed(HEADER+line(EXAMPLES[1][0]))
        ident = s['recent'][0]['matched']
        self.cmd('ownership', id=ident, value='owned')
        self.cmd('wish', id=ident, value=True)
        self.cmd('reset')
        for fmt in ('csv', 'json'):
            content = self.tracker.read(dict(view='export', encoding=fmt))['content']
            self.assertNotIn(str(self.root), content)
            self.assertNotIn('SHUDEvent', content)
            other = Tracker(self.root/f'other-{fmt}', start=False)
            options = dict(content=content, restore=True)
            self.assertRaises(ValueError, other.command, dict(action='import', content=content))
            self.assertEqual(other.command(dict(action='preview', **options))['added'], 4)
            self.assertEqual(other.read({})['counts']['owned'], 0)
            self.assertEqual(other.command(dict(action='import', **options))['added'], 4)
            self.assertEqual(other.command(dict(action='import', **options))['duplicates'], 4)
            other.command(dict(action='ownership', id=ident, value='unowned', player=s['player']))
            self.assertEqual(other.command(dict(action='import', **options))['conflicts'], 1)
            other.close()
        export = json.loads(content)
        export['rows'] += [dict(kind='wishlist', id='invalid-temporary'),
                           dict(kind='event', name='bad date', stamp='Yesterday')]
        self.assertRaises(ValueError, self.cmd, 'import', content=json.dumps(export))
        self.assertNotIn('invalid-temporary', [r['id'] for r in self.tracker.read({})['rows']])
        finder = 'Time Acquired,Blueprint Acquired,PlayerName\n2026-05-30T12:00:00.111Z,Sample,ExamplePilot\n'
        self.assertRaises(ValueError, self.cmd, 'preview', content=finder)
        self.assertEqual(self.cmd('preview', content=finder, external=True)['added'], 1)
        self.assertRaises(ValueError, self.cmd, 'preview', content=finder.replace(
            'ExamplePilot', 'OtherPilot'), external=True)

    def test_public_api_pages_and_failure_keep_cached_snapshot(self):
        row = dict(uuid='wiki-id', output=dict(uuid='item', name='Wiki item', type_label='Sample'), game_version='4.10.0-LIVE.13220821',
                   ingredients=[dict(quantity=0)], is_available_by_default=False)
        pages = [dict(data=dict(code=row['game_version'],channel='live')), dict(data=[row], links=dict(next=catalogue.API+'?page=2')),
                 dict(data=[dict(row, uuid='other')], links=dict(next=None))]
        with patch('crafting.catalogue.urlopen', side_effect=[io.BytesIO(json.dumps(p).encode()) for p in pages]):
            doc = catalogue.wiki_catalogue('LIVE')
        self.assertEqual(doc['entries'][0]['materials'][0]['quantity'], 0)
        self.assertEqual(doc['entries'][0]['obtainability'], 'unverified')
        self.cmd('catalogue', document=doc)
        version = self.tracker.read({})['edition']['version']
        with patch('crafting.catalogue.urlopen', side_effect=OSError('Offline')):
            self.cmd('update')
            wait_for(lambda: self.tracker.job.startswith('Update failed'))
        self.assertEqual(self.tracker.read({})['edition']['version'], version)

    def test_wiki_pagination_uses_one_pinned_page_number(self):
        code = '4.10.3-LIVE.13165946'
        row = dict(uuid='first', output_name='Starter', game_version=code, is_available_by_default=True)
        repeated = catalogue.API+'?page[number]=1&page[number]=2'
        pages = [dict(data=dict(code=code, channel='live')),
                 dict(data=[row], meta=dict(current_page=1, last_page=2, total=2), links=dict(next=repeated)),
                 dict(data=[dict(row, uuid='second')], meta=dict(current_page=2, last_page=2, total=2))]
        with patch('crafting.catalogue.wiki_json', side_effect=pages) as get:
            doc = catalogue.wiki_catalogue('LIVE')
        self.assertEqual(len(doc['entries']), 2)
        self.assertTrue(doc['entries'][0]['is_available_by_default'])
        from urllib.parse import parse_qs, urlsplit
        self.assertEqual(parse_qs(urlsplit(get.call_args.args[0]).query),
                         {'version': [code], 'page[size]': ['100'], 'page[number]': ['2']})
        pages[-1]['meta']['total'] = 3
        with patch('crafting.catalogue.wiki_json', side_effect=pages):
            self.assertRaisesRegex(ValueError, 'Incomplete', catalogue.wiki_catalogue, 'LIVE')

    def test_migration_corruption_and_explicit_recovery(self):
        self.feed()
        with self.tracker.store.db() as db:
            db.execute('DROP TABLE edition_info')
            db.execute('PRAGMA user_version=1')
        migrated = Store(self.root/'data')
        with migrated.db() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM event').fetchone()[0], 1)
        self.assertEqual(len(list((self.root/'data').glob('*.before-v2-*.sqlite3'))), 1)
        broken = self.root/'broken'
        broken.mkdir()
        path = broken/'blueprints.sqlite3'
        path.write_bytes(b'broken database')
        host = HostTracker(broken)
        self.addCleanup(host.close)
        self.assertTrue(host.read({})['recovery'])
        backup = Path(host.command(dict(action='recover'))['backup'])
        self.assertEqual((backup/path.name).read_bytes(), b'broken database')
        self.assertIn('edition', host.read({}))

    def test_host_route_and_display_permissions(self):
        server = SimpleNamespace(server_port=8744)
        handler = handler_for(State(demo=True), crafting=self.tracker)
        host = 'localhost:8744'
        for route in ('/', '/crafting.js', '/api/crafting'):
            code, body = request(handler, server, route, host=host)
            self.assertEqual(code, 200, route)
        self.assertEqual(json.loads(body)['env'], 'LIVE')
        self.assertEqual(request(handler, server, '/api/crafting', host=host, post={'action': 'reset'})[0], 403)
        display = SimpleNamespace(authority='192.168.1.2:8745', token='pair')
        for suffix in ('', '?view=export', '?view=evidence'):
            self.assertEqual(request(DisplayHandler, display, '/pair/api/crafting' +
                             suffix, host=display.authority)[0], 404)
        self.assertEqual(request(DisplayHandler, display, '/pair/api/crafting',
                         host=display.authority, post={'action': 'reset'})[0], 405)

    def test_stable_ids_precede_names_and_duplicate_logs_improve_imported_evidence(self):
        self.install([dict(id='known', name='Name collision', item='output-id'),
                      dict(id='other', name='Other item')])
        doc = dict(format='sc-cockpit.collection/1', environment='LIVE', profile='personal', rows=[
            dict(kind='event', name='Name collision', blueprint='other', stamp='2026-01-01T00:00:00Z'),
            dict(kind='event', name='Foreign translation', item='output-id', stamp='2026-01-01T00:00:01Z'),
            dict(kind='event', name='Name collision', blueprint='unknown-id', stamp='2026-01-01T00:00:02Z')])
        self.cmd('import', content=json.dumps(doc))
        self.assertEqual([e['matched'] for e in self.tracker.read({})['recent']], [None, 'known', 'other'])
        self.feed(HEADER)
        player = self.tracker.read({})['player']
        finder = 'Time Acquired,Blueprint Acquired\n2026-05-29T21:40:35.008Z,[P-S4] Deadbolt IV Cannon\n'
        self.cmd('import', content=finder, external=True, player=player)
        self.feed(FIXTURE)
        e, = self.tracker.read(dict(player=player))['recent']
        proof = self.tracker.read(dict(view='evidence', player=player, id=e['id']))
        self.assertTrue(proof['raw'])
        self.assertEqual(len(proof['files']), 2)

    def test_bulk_catalogue_and_offline_versioned_mission_details(self):
        ident = '00000000-0000-0000-0000-000000000001'
        entries = [dict(id=ident, name='Test item', wiki_version='4.10')]
        entries.extend(dict(id=str(i), name=f'Equipment {i}', size=i %
                       9, manufacturer='Example') for i in range(3000))
        self.install(entries, source=catalogue.API)
        edition = self.tracker.read({})['edition']['version']
        self.install(list(reversed(entries)), source=catalogue.API, updated='2026-12-02')
        current = self.tracker.read({})
        self.assertEqual(current['edition']['version'], edition)
        self.assertEqual(len(current['rows']), 3001)
        row = dict(uuid=ident, output=dict(name='Test item'), game_version='4.10', ingredients=[],
                   unlocking_missions=[dict(title='Sample mission', chance=0)])
        with patch('crafting.catalogue.urlopen', return_value=io.BytesIO(json.dumps(dict(data=row)).encode())):
            self.cmd('wiki_detail', id=ident)
        reopened = Tracker(self.root/'data', start=False)
        detail = reopened.read(dict(view='detail', id=ident))
        self.assertEqual(detail['entry']['missions'][0]['chance'], 0)
        self.assertTrue(detail['detail_cached'])
        reopened.close()

    def test_unlabelled_installation_and_unscoped_csv_do_not_combine_accounts(self):
        custom = Tracker(self.root/'custom-data',self.root/'custom'/'Game.log',start=False)
        self.assertEqual(custom.read({})['env'],'UNIDENTIFIED')
        csv = 'Time Acquired,Blueprint Acquired,PlayerName\n2026-05-29T21:40:35.008Z,Sample,FirstPilot\n'
        self.cmd('import',content=csv,external=True,player='personal')
        self.assertRaises(ValueError,self.cmd,'preview',content=csv.replace('FirstPilot','SecondPilot'),external=True,player='personal')

    def test_unknown_sources_are_isolated_and_catalogue_removal_preserves_history(self):
        for n in ('first', 'second'):
            path = self.archive/(n+'.log')
            path.write_bytes(b'Incomplete header\n'+AWARD)
            self.tracker.scanner.read(path, 'LIVE')
        with self.tracker.store.db() as db:
            self.assertEqual(db.execute('SELECT count(distinct player) FROM event').fetchone()[0], 2)
        s = self.feed(HEADER+line(EXAMPLES[0][0]))
        ident = s['recent'][0]['matched']
        self.cmd('wish', id=ident, value=True)
        self.install([dict(id='new', name='Different item')])
        detail = self.tracker.read(dict(view='detail', id=ident))
        self.assertTrue(detail['entry']['retained'])
        self.assertEqual(detail['assessment']['state'], 'awarded')
        self.assertTrue(detail['assessment']['wish'])
        self.assertEqual(len(detail['history']), 1)
