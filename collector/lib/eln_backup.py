"""
--mode eln_backup: report the lab's ELN backup.

A weekly backup job (moffitt-ai-tools policy/eln-backup/weekly-backup.py) writes a small
status file on the machine it runs on. This mode reads each file listed in the collector
config's "eln_backup.paths" and turns it into one `eln_backup` message: when the backup last
ran, whether it and its check succeeded, how many files it copied, replaced and removed, and
the backup's size. The Dashboard shows it as a chip and flags a failed or overdue backup.

The collector only reports what the file says. A file that is missing, unreadable or not the
expected JSON is reported as such (source_status), with its fields left out (never 0).

Stdlib only; Python 3.8+.
"""
import json
import math
import os
from typing import Any, Optional

MAX_FILE_BYTES = 256 * 1024
MAX_STR = 200

# payload key: (path in the status file, kind)
FIELDS = {
    'backup_name':        (('name',), 'str'),
    'status_written':     (('written',), 'str'),
    'last_run_started':   (('last_run', 'started'), 'str'),
    'last_run_finished':  (('last_run', 'finished'), 'str'),
    'last_run_minutes':   (('last_run', 'minutes'), 'num'),
    'last_run_status':    (('last_run', 'status'), 'str'),
    'last_run_reason':    (('last_run', 'reason'), 'str'),
    'backup_status':      (('last_run', 'backup_status'), 'str'),
    'verify_status':      (('last_run', 'verify_status'), 'str'),
    'files_new':          (('last_run', 'files_new'), 'num'),
    'files_replaced':     (('last_run', 'files_replaced'), 'num'),
    'files_removed':      (('last_run', 'files_removed'), 'num'),
    'files_archived':     (('last_run', 'files_archived'), 'num'),
    'errors':             (('last_run', 'errors'), 'num'),
    'warnings':           (('last_run', 'warnings'), 'num'),
    'last_run_warning':   (('last_run', 'warning'), 'str'),
    'checksum_mode':      (('last_run', 'checksum_mode'), 'str'),
    'checksums_checked':  (('last_run', 'checksums_checked'), 'num'),
    'checksums_matched':  (('last_run', 'checksums_matched'), 'num'),
    # many-drive job (the Workspace backup) only: how many of the drives are ok. A single-drive
    # status file leaves these out, so the chip simply shows no drive count for it.
    'drives_total':       (('drives_total',), 'num'),
    'drives_ok':          (('drives_ok',), 'num'),
    'total_bytes':        (('storage', 'total_bytes'), 'num'),
    'drive_bytes':        (('storage', 'drive_bytes'), 'num'),
    'dupl_bytes':         (('storage', 'dupl_bytes'), 'num'),
    'arch_bytes':         (('storage', 'arch_bytes'), 'num'),
    'stored_files':       (('storage', 'files'), 'num'),
    'drive_files':        (('drive_files',), 'num'),
    'last_ok':            (('last_ok',), 'str'),
    'last_full_check':    (('last_full_check',), 'str'),
    'version':            (('version',), 'str'),
}
STATUSES = ('ok', 'failed')


def _get(doc: Any, path: tuple) -> Any:
    for part in path:
        if not isinstance(doc, dict):
            return None
        doc = doc.get(part)
    return doc


def _clean(value: Any, kind: str) -> Any:
    if kind == 'num':
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    if isinstance(value, str):
        return value[:MAX_STR]
    return None


def read_status(path: str) -> dict:
    """One `eln_backup` payload (without data_type) for one status file."""
    payload = {'source_path': path[:MAX_STR]}
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ValueError(f'larger than {MAX_FILE_BYTES} bytes')
        with open(path, encoding='utf-8-sig') as f:     # a BOM (PowerShell 5.1) is fine too
            doc = json.load(f)
        if not isinstance(doc, dict):
            raise ValueError('not a JSON object')
    except FileNotFoundError:
        payload.update(source_status='missing', source_error='no such file')
        return payload
    except OSError as e:
        payload.update(source_status='unreadable', source_error=(e.strerror or str(e))[:MAX_STR])
        return payload
    except (ValueError, RecursionError) as e:   # RecursionError: JSON nested too deeply
        payload.update(source_status='invalid',
                       source_error=(str(e) or type(e).__name__)[:MAX_STR])
        return payload
    payload['source_status'] = 'ok'
    for key, (where, kind) in FIELDS.items():
        v = _clean(_get(doc, where), kind)
        if v is not None:
            payload[key] = v
    if payload.get('last_run_status') not in STATUSES:
        payload.pop('last_run_status', None)
    return payload


def collect(paths: list) -> list:
    """One payload per configured status file, in the configured order."""
    return [read_status(p) for p in paths]
