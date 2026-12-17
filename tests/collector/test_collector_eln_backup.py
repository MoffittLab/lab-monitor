"""--mode eln_backup: the ELN backup's status file(s) as `eln_backup` messages."""
import json

import pytest

# What moffitt-ai-tools' weekly-backup.py writes (schema 1)
STATUS = {
    "schema": 1,
    "name": "moffeln1",
    "written": "2026-12-10T04:12:00Z",
    "last_run": {
        "started": "2026-12-10T06:00:00Z", "finished": "2026-12-10T08:12:00Z", "minutes": 132.0,
        "status": "ok", "reason": None, "backup_status": "ok", "verify_status": "ok",
        "files_new": 52, "files_replaced": 41, "files_removed": 6, "files_archived": 47,
        "errors": 0, "checksum_mode": "last run + sample",
        "checksums_checked": 1093, "checksums_matched": 1093,
    },
    "storage": {"total_bytes": 528_000_000_000, "drive_bytes": 486_000_000_000,
                "dupl_bytes": 3_100_000_000, "arch_bytes": 38_900_000_000, "files": 70_123},
    "drive_files": 63_402,
    "last_ok": "2026-12-10T08:12:00Z",
    "last_full_check": "2026-12-03T09:40:00Z",
    "backup_stamp": "261210", "verify_stamp": "261210-verify",
    "version": "925829c 2026-12-09 eln-backup: weekly-backup.py",
}


@pytest.fixture
def eln():
    from lib import eln_backup
    return eln_backup


def write(path, doc):
    path.write_text(json.dumps(doc) if not isinstance(doc, str) else doc, encoding='utf-8')
    return str(path)


def test_status_file_becomes_a_flat_payload(eln, tmp_path):
    p = eln.read_status(write(tmp_path / 'status.json', STATUS))
    assert p['source_status'] == 'ok'
    assert p['backup_name'] == 'moffeln1'
    assert (p['last_run_status'], p['backup_status'], p['verify_status']) == ('ok', 'ok', 'ok')
    assert (p['files_new'], p['files_replaced'], p['files_removed'], p['files_archived']) == (52, 41, 6, 47)
    assert p['total_bytes'] == 528_000_000_000 and p['stored_files'] == 70_123
    assert p['last_run_started'] == '2026-12-10T06:00:00Z'
    assert p['last_ok'] == '2026-12-10T08:12:00Z'
    assert 'last_run_reason' not in p                  # null in the file: left out, never ""
    # a single-drive status has no drive count; the fields are left out, not zeroed
    assert 'drives_total' not in p and 'drives_ok' not in p
    assert 'warnings' not in p and 'last_run_warning' not in p     # older status files: absent
    # flat: every value is a number or a string (charts and the Manager's wide table)
    assert all(isinstance(v, (int, float, str)) for v in p.values())


def test_warnings_are_passed_on(eln, tmp_path):
    doc = json.loads(json.dumps(STATUS))
    doc['last_run'].update(warnings=1, warning='1 file too large to export')
    p = eln.read_status(write(tmp_path / 'status.json', doc))
    assert (p['warnings'], p['last_run_warning']) == (1, '1 file too large to export')
    doc['last_run'].update(warnings=0, warning=None)
    p = eln.read_status(write(tmp_path / 'status.json', doc))
    assert p['warnings'] == 0 and 'last_run_warning' not in p


# What moffitt-ai-tools' workspace-backup.py writes (schema 2: many drives, with a drive count)
STATUS2 = {
    "schema": 2,
    "name": "moffeln2",
    "written": "2026-12-14T04:30:00Z",
    "drives_total": 16,
    "drives_ok": 15,
    "last_run": {
        "started": "2026-12-14T06:00:00Z", "finished": "2026-12-14T07:40:00Z", "minutes": 100.0,
        "status": "failed", "reason": "drives failed: Jack Cheng", "checksum_mode": "last run + sample",
        "backup_status": "ok", "verify_status": "failed",
        "files_new": 120, "files_replaced": 8, "files_removed": 2, "errors": 1,
    },
    "storage": {"total_bytes": 91_000_000_000, "files": 12_345},
    "last_ok": "2026-12-07T07:30:00Z",
}


def test_many_drive_status_reports_the_drive_count(eln, tmp_path):
    p = eln.read_status(write(tmp_path / 'status.json', STATUS2))
    assert p['source_status'] == 'ok'
    assert p['backup_name'] == 'moffeln2'
    assert (p['drives_total'], p['drives_ok']) == (16, 15)
    # the aggregates workspace-backup.py folds into last_run still come through for the chip
    assert (p['last_run_status'], p['verify_status']) == ('failed', 'failed')
    assert (p['files_new'], p['files_removed']) == (120, 2)


def test_bad_values_are_left_out(eln, tmp_path):
    doc = json.loads(json.dumps(STATUS))
    doc['last_run'].update(files_new=True, files_removed='6', status='maybe', reason='x' * 500)
    doc['storage']['total_bytes'] = None
    p = eln.read_status(write(tmp_path / 's.json', doc))
    assert 'files_new' not in p and 'files_removed' not in p and 'total_bytes' not in p
    assert 'last_run_status' not in p                   # only ok / failed
    assert len(p['last_run_reason']) == eln.MAX_STR


@pytest.mark.parametrize('content, status', [
    (None, 'missing'),
    ('{not json', 'invalid'),
    ('[1, 2]', 'invalid'),
    ('[' * 100_000, 'invalid'),            # nested too deeply for json (RecursionError)
])
def test_unusable_files_are_reported_not_zeroed(eln, tmp_path, content, status):
    path = tmp_path / 'status.json'
    if content is not None:
        path.write_text(content, encoding='utf-8')
    p = eln.read_status(str(path))
    assert p['source_status'] == status and p['source_error']
    assert not set(p) - {'source_path', 'source_status', 'source_error'}


def test_oversized_file_is_invalid(eln, tmp_path, monkeypatch):
    monkeypatch.setattr(eln, 'MAX_FILE_BYTES', 10)
    p = eln.read_status(write(tmp_path / 'status.json', STATUS))
    assert p['source_status'] == 'invalid'


def test_mode_records_and_sends_one_message_per_file(collector, config, fake_manager, tmp_path, helpers):
    good = write(tmp_path / 'status.json', STATUS)
    config['eln_backup'] = {'paths': [good, str(tmp_path / 'gone.json')]}
    assert collector.collect_eln_backup(config, collector.logging.getLogger('t')) is True
    (call,) = fake_manager.calls
    msgs = call['payload']['messages']
    assert [m['data']['data_type'] for m in msgs] == ['eln_backup', 'eln_backup']
    assert [m['data']['source_status'] for m in msgs] == ['ok', 'missing']
    assert msgs[0]['header']['device_name'] == 'testbox' and msgs[0]['header']['msg_id']
    assert msgs[0]['data']['files_new'] == 52
    # acknowledged, so gone from the queue; kept in the local archive
    assert helpers.read_queue_file(collector.get_queue_path(config, 'testbox')) == []
    archive = [p for p in (tmp_path / 'data' / 'testbox').iterdir() if p.suffix == '.jsonl']
    assert len(archive) == 1 and archive[0].read_text().count('"eln_backup"') == 2


def test_mode_without_paths_fails(collector, config, fake_manager):
    assert collector.collect_eln_backup(config, collector.logging.getLogger('t')) is False
    config['eln_backup'] = {'paths': 'C:/not/a/list'}   # invalid: the default (none)
    assert collector.collect_eln_backup(config, collector.logging.getLogger('t')) is False
    assert fake_manager.calls == []


def test_dry_run_prints_and_records_nothing(collector, config, fake_manager, tmp_path, capsys):
    config['eln_backup'] = {'paths': [write(tmp_path / 'status.json', STATUS)]}
    assert collector.collect_eln_backup(config, collector.logging.getLogger('t'), dry_run=True)
    printed = json.loads(capsys.readouterr().out)
    assert printed[0]['data']['data_type'] == 'eln_backup'
    assert fake_manager.calls == []
    assert not (tmp_path / 'data').exists()


def test_payload_keys_obey_the_protocol(eln, tmp_path):
    """PROTOCOL R1: lower-case keys, none of the Manager's own column names."""
    import re
    p = eln.read_status(write(tmp_path / 'status.json', STATUS))
    for key in list(p) + ['data_type']:
        assert re.fullmatch(r'_?[a-z][a-z0-9_]{0,62}', key)
    assert not set(p) & {'id', 'timestamp', 'device_type', 'msg_id', 'data_type'}
