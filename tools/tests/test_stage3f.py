"""第三轮审查：链身份、原子补丁、排期和失败分类。"""

import json
from datetime import datetime
from pathlib import Path
from unittest import mock

from aris2.config import Config
from aris2.core.chain_api import ChainApi
from aris2.errors import ChainNotFound, CommandError, SchemaError
from aris2.models import Schedule
from test_stage3e import RuntimeCase


class PersistenceBoundaryTest(RuntimeCase):
    def test_canonical_filename_does_not_override_content_identity(self):
        actual = self.create(id='first')
        self.create(id='second')
        left = self.rt.store.path_for('first')
        right = self.rt.store.path_for('second')
        first, second = left.read_bytes(), right.read_bytes()
        left.write_bytes(second)
        right.write_bytes(first)
        self.assertEqual(self.rt.store.load('first').id, 'first')
        self.rt.handle('update_chain', {'chain': dict(actual, name='已修改')})
        self.assertEqual(json.loads(left.read_bytes())['id'], 'second')
        self.assertEqual(json.loads(right.read_bytes())['name'], '已修改')

    def test_case_variant_cannot_overwrite_existing_chain_even_with_custom_filename(self):
        actual = self.create(id='Upper')
        old = self.rt.store.path_for('Upper')
        renamed = old.with_name('人工命名.json')
        old.rename(renamed)
        with self.assertRaises(CommandError) as exc:
            self.create(id='upper')
        self.assertEqual(exc.exception.code, 'chain_exists')
        self.assertEqual(json.loads(renamed.read_bytes())['id'], actual['id'])
        with self.assertRaises(ChainNotFound):
            self.rt.store.load('upper')

    def test_reserved_device_basename_is_rejected(self):
        for cid in ('NUL', 'com1.note', 'LPT²'):
            with self.subTest(cid=cid), self.assertRaises(CommandError) as exc:
                self.create(id=cid)
            self.assertEqual(exc.exception.code, 'invalid_chain')

    def test_in_place_extra_change_is_persisted_without_spurious_revision(self):
        data = self.create(id='c')
        data['extension'] = {'nested': [1]}
        saved = self.rt.handle('update_chain', {'chain': data})['chain']
        self.rt.patch_chain('c', lambda c: c._extra['extension']['nested'].append(2))
        updated = self.rt.store.load('c')
        self.assertEqual(updated._extra['extension']['nested'], [1, 2])
        self.assertEqual(updated.rev, saved['rev'] + 1)
        self.rt.patch_chain('c', lambda c: None)
        self.assertEqual(self.rt.store.load('c').rev, updated.rev)

    def test_reentrant_patch_cannot_commit_inside_outer_transaction(self):
        created = self.create(id='c')
        self.events.clear()
        def outer(c):
            self.rt.patch_chain(c.id, lambda inner: setattr(inner, 'enabled', False))
            raise ValueError('外层失败')
        with self.assertRaisesRegex(RuntimeError, 'mutator'):
            self.rt.patch_chain('c', outer)
        self.assertEqual(self.rt.store.load('c').to_dict(), created)
        self.assertEqual(self.rt.get_chain('c').to_dict(), created)
        self.assertEqual(self.changed_events(), [])

    def test_directory_creation_failure_is_save_failed(self):
        with mock.patch.object(self.rt.store, 'ensure', side_effect=PermissionError('拒写')):
            with self.assertRaises(CommandError) as exc:
                self.create(id='c')
        self.assertEqual(exc.exception.code, 'save_failed')
        self.assertEqual(self.rt.handle('list_chains'), [])

    def test_stale_ensure_next_run_uses_current_disk_schedule(self):
        self.create(id='c')
        stale = self.rt.store.load('c')
        stale.schedule = Schedule(mode='interval', every_hours=1)
        now = datetime(2026, 12, 9, 10).timestamp()
        self.assertFalse(self.rt._scheduler.ensure_next_run(stale, now))
        self.assertIsNone(self.rt.store.load('c').next_run)

    def test_failed_set_next_run_does_not_mark_schedule_as_manually_set(self):
        self.create(id='c')
        state = {}
        api = ChainApi(self.rt, self.rt.store.load('c'), state)
        with mock.patch.object(self.rt.store, 'save', side_effect=SchemaError('拒写')):
            with self.assertRaises(SchemaError):
                api.set_next_run('2031-01-01T10:00:00')
        self.assertNotIn('requested_next_run', state)
        api.set_next_run(None)
        self.assertIn('requested_next_run', state)

    def test_invalid_ipc_section_fails_closed(self):
        path = Path(self._td.name) / 'bad-config.json'
        path.write_text('{"ipc": false}', encoding='utf-8')
        self.rt.config = Config.load(path)
        with self.assertRaises(CommandError) as exc:
            self.create(id='c')
        self.assertEqual(exc.exception.code, 'write_disabled')
        self.assertTrue(self.rt.handle('validate_chain', {'chain': {'name': '草稿'}})['ok'])

    def test_event_subscribers_cannot_mutate_each_others_payload(self):
        def mutate(name, payload):
            if name == 'chains_changed':
                payload['changed'].append('不应泄漏')
        received = []
        cancel = self.rt.subscribe(mutate)
        self.addCleanup(cancel)
        self.rt.subscribe(lambda name, payload: received.append(payload))
        self.rt._notify_chains_changed('rescan', changed=['c'])
        self.assertEqual(received[-1]['changed'], ['c'])
