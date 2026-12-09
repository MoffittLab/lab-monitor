"""
`eln_backup` (collector --mode eln_backup) needs no Manager change: like any data_type the
Manager doesn't interpret (PROTOCOL R6), it is stored as one wide history row per message and
served by GET /api/data/<system>/eln_backup, which the Dashboard reads. Checked against this
repository's Manager and against the OLD (f086e7e) and CURRENT (e5cd699) Managers.
"""
import logging
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for _p in (REPO / 'manager', REPO / 'tests' / 'manager', HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import manager as mgr  # noqa: E402
from compat_helpers import OLD_TOKEN  # noqa: E402
from current_manager import current_manager_dir  # noqa: E402
from manager_helpers import ADMIN, COLL_ATLAS, COLL_TRITON, READ, auth, base_config, make_msg, post_queue  # noqa: E402
from test_new_payloads_old_managers import queue_body, run_deployed  # noqa: E402

# A collector's eln_backup payload: one ok status file, one missing
OK = {
    'source_path': 'C:\\ProgramData\\eln-backup\\status.json', 'source_status': 'ok',
    'backup_name': 'moffeln1', 'status_written': '2026-12-10T08:12:30Z',
    'last_run_started': '2026-12-10T06:00:00Z', 'last_run_finished': '2026-12-10T08:12:00Z',
    'last_run_minutes': 132.0, 'last_run_status': 'ok', 'backup_status': 'ok', 'verify_status': 'ok',
    'files_new': 52, 'files_replaced': 41, 'files_removed': 6, 'files_archived': 47, 'errors': 0,
    'checksum_mode': 'last run + sample', 'checksums_checked': 1093, 'checksums_matched': 1093,
    'total_bytes': 528_000_000_000, 'drive_bytes': 486_000_000_000, 'dupl_bytes': 3_100_000_000,
    'arch_bytes': 38_900_000_000, 'stored_files': 70_123, 'drive_files': 63_402,
    'last_ok': '2026-12-10T08:12:00Z', 'last_full_check': '2026-12-03T09:40:00Z',
    'version': '925829c 2026-12-09 eln-backup',
}
MISSING = {'source_path': 'D:\\other\\status.json', 'source_status': 'missing',
           'source_error': 'no such file'}
TS = ('2026-12-10T12:00:00.000000Z', '2026-12-11T12:00:00.000000Z')


def batch():
    return [make_msg('eln_backup', OK, ts=TS[0]), make_msg('eln_backup', MISSING, ts=TS[1])]


def check_rows(rows):
    """Newest first; every field as sent; no central state was needed."""
    assert [r['source_status'] for r in rows] == ['missing', 'ok']
    ok = rows[1]
    for key, value in OK.items():
        assert ok[key] == value, key
    assert rows[0].get('files_new') is None         # not measured: NULL, never 0


def test_this_manager_stores_and_serves_eln_backup(tmp_path):
    mgr.init_app(base_config(str(tmp_path / 'data')), logging.getLogger('test-eln'))
    client = mgr.app.test_client()
    r = post_queue(client, batch(), token=COLL_TRITON)
    assert r.status_code == 200
    assert [x['status'] for x in r.get_json()['results']] == ['stored', 'stored']
    r = client.get('/api/data/Triton/eln_backup?limit=10', headers=auth(READ))
    assert r.status_code == 200
    check_rows(r.get_json()['rows'])
    # a system that never sent one: no rows (the Dashboard then shows no chip)
    post_queue(client, [make_msg('system_metrics', {'cpu_percent': 1.0}, name='Atlas')],
               token=COLL_ATLAS, name='Atlas')
    r = client.get('/api/data/Atlas/eln_backup?limit=10', headers=auth(READ))
    assert r.status_code == 200 and r.get_json()['rows'] == []


@pytest.fixture(params=['old', 'current'])
def deployed(request, old_code):
    if request.param == 'old':
        return {'code': old_code / 'manager', 'token': OLD_TOKEN,
                'config': lambda d: {'data_dir': d, 'auth_tokens': [OLD_TOKEN]}}
    return {'code': current_manager_dir(), 'token': ADMIN, 'config': base_config}


def test_deployed_managers_store_and_serve_eln_backup(deployed, tmp_path):
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    out = run_deployed(deployed['code'], deployed['config'](str(data_dir)), deployed['token'],
                       posts=[queue_body(batch())], gets=['/api/data/Triton/eln_backup?limit=10'])
    (post,) = out['posts']
    assert post['status'] == 200 and post['json']['stored'] == 2
    got = out['gets']['/api/data/Triton/eln_backup?limit=10']
    assert got['status'] == 200
    check_rows(got['json']['rows'])
