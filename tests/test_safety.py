"""Synthetic storage, session and process list regressions."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from session_core import ProcessMemory, SessionStore


class Memory:
    value = '100'

    def alive(self, session):
        return True

    def read_entries(self, session, entries):
        return [dict(value=self.value, error=None) for _ in entries]

    def write_entry(self, session, entry, value):
        self.value = value

    def write_entries(self, session, entries, value):
        self.value = value
        return [item['id'] for item in entries], []


class Safety(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = SessionStore(self.root / 'sessions.json', Memory())
        self.store.active = 'one'
        self.store.sessions['one'] = dict(id='one', pid=10, name='Test', groups=[], entries=[])
        self.store.save_entry('Test', '0x1000', 'int32')

    def test_failed_freeze_and_unfreeze_always_stop(self):
        store = self.store
        entry = store.session['entries'][0]
        with patch.object(store, 'persist', side_effect=OSError('no space')):
            with self.assertRaises(OSError):
                store.freeze_entry(entry['id'], True)
            self.assertFalse(entry['frozen'])
            store.memory.value = '140'
            store.tick_freezes()
            self.assertEqual(store.memory.value, '140')
        store.freeze_entry(entry['id'], True)
        with patch.object(store, 'persist', side_effect=OSError('no space')):
            store.freeze_entry(entry['id'], False)
            self.assertFalse(entry['frozen'])
            self.assertIn('stopped', store.state()['write_warning'])

    def test_write_receipt_and_group_rollback(self):
        store = self.store
        group = store.session['groups'][0]['id']
        with patch.object(store, 'persist', side_effect=OSError('no space')):
            store.write_group(group, '144')
            self.assertEqual(store.memory.value, '144')
            self.assertTrue(store.state()['write_warning'])
            with self.assertRaises(OSError):
                store.remove_group(group)
            self.assertEqual(store.session['groups'][0]['id'], group)
            self.assertEqual(len(store.session['entries']), 1)

    def test_save_selection_requires_original_session_and_search(self):
        store = self.store
        rows = [dict(address='0x9999', kind='int32')]
        store.scan.update(id='latest', has_scan=True, results=rows)
        for session, scan in [('old', 'latest'), ('one', 'other'), ('old', None)]:
            with self.assertRaises(ValueError):
                store.save_entries('New', rows, '', session, scan)
        self.assertEqual(len(store.session['groups']), 1)
        store.save_entries('New', rows, '', 'one', 'latest')
        self.assertEqual(len(store.session['groups']), 2)

    def test_current_steam_game_precedes_alphabetical_and_large_helpers(self):
        root = self.root
        boot = root / 'sys/kernel/random/boot_id'
        boot.parent.mkdir(parents=True)
        boot.write_text('boot')
        for pid, (name, app, size) in enumerate([
            ('A.exe', '', 100), ('BigGame.exe', '12', 9000), ('Launcher.exe', '34', 15000),
            ('Zelda.exe', '34', 1000), ('NativeGame', '56', 2000)], 1000):
            folder = root / str(pid)
            folder.mkdir()
            for filename, data in [('comm', name), ('cmdline', name), ('statm', f'0 {size}'),
                                   ('stat', '1 (proc) R ' + '0 ' * 20),
                                   ('environ', 'SteamAppId=' + app + '\0PRIVATE=test')]:
                (folder / filename).write_text(data)
        memory = ProcessMemory(root)
        with patch.dict(os.environ, DECKY_USER=''):
            for app, name in [('34', 'Zelda.exe'), ('56', 'NativeGame'), ('', 'BigGame.exe')]:
                rows = memory.processes(app)
                self.assertEqual(rows[0]['name'], name)
                self.assertTrue(rows[0]['suggested'])
                self.assertEqual(sum(row['suggested'] for row in rows), 1)
                self.assertNotIn('PRIVATE', str(rows))
