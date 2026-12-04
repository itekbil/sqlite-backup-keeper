'''Copy live SQLite databases with the online backup API.'''

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_KEEP = 5
MANIFEST_NAME = 'manifest.json'
MANIFEST_LIMIT = 50


@dataclass(frozen=True)
class BackupResult:
    '''Outcome of one backup run.'''

    source: Path
    target: Path
    pages: int
    integrity: str
    removed: tuple[Path, ...]

    def as_dict(self) -> dict:
        return {
            'source': str(self.source),
            'target': str(self.target),
            'pages': self.pages,
            'integrity': self.integrity,
            'removed': [str(item) for item in self.removed],
        }


def default_stamp() -> str:
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def backup_name(stem: str, stamp: str) -> str:
    return f'{stem}-{stamp}.db'


def open_source(path: Path) -> sqlite3.Connection:
    '''Open the source read-only so the live file stays untouched.'''
    if not path.is_file():
        raise FileNotFoundError(f'database not found: {path}')
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    conn.execute('PRAGMA busy_timeout = 5000')
    return conn


def check_integrity(path: Path) -> tuple[str, int]:
    '''Run PRAGMA integrity_check and return its verdict plus page count.'''
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        rows = conn.execute('PRAGMA integrity_check').fetchall()
        pages = conn.execute('PRAGMA page_count').fetchone()[0]
    finally:
        conn.close()
    status = rows[0][0] if rows else 'unknown'
    return status, int(pages)


def list_backups(out_dir: Path, stem: str) -> list[Path]:
    return sorted(out_dir.glob(f'{stem}-*.db'))


def prune_backups(out_dir: Path, stem: str, keep: int) -> tuple[Path, ...]:
    '''Delete the oldest copies so that at most keep files remain.'''
    existing = list_backups(out_dir, stem)
    stale = existing[:-keep] if keep < len(existing) else []
    for path in stale:
        path.unlink(missing_ok=True)
    return tuple(stale)


def write_manifest(out_dir: Path, result: BackupResult) -> Path:
    manifest = out_dir / MANIFEST_NAME
    records: list[dict] = []
    if manifest.is_file():
        try:
            loaded = json.loads(manifest.read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            loaded = []
        if isinstance(loaded, list):
            records = [item for item in loaded if isinstance(item, dict)]
    records.append(result.as_dict())
    manifest.write_text(
        json.dumps(records[-MANIFEST_LIMIT:], indent=2) + '\n',
        encoding='utf-8',
    )
    return manifest


def copy_database(source, out_dir, keep=DEFAULT_KEEP, stamp=None) -> BackupResult:
    '''Copy source into out_dir, verify the copy, then prune old files.'''
    source = Path(source)
    out_dir = Path(out_dir)
    if keep < 1:
        raise ValueError('keep must be at least 1')
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / backup_name(source.stem, stamp or default_stamp())
    conn = open_source(source)
    try:
        dest = sqlite3.connect(target)
        try:
            conn.backup(dest)
        finally:
            dest.close()
    finally:
        conn.close()
    integrity, pages = check_integrity(target)
    if integrity != 'ok':
        target.unlink(missing_ok=True)
        raise RuntimeError(f'integrity check failed: {integrity}')
    removed = prune_backups(out_dir, source.stem, keep)
    result = BackupResult(source, target, pages, integrity, removed)
    write_manifest(out_dir, result)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='sqlitebackup',
        description='Copy a live SQLite database and verify the copy.',
    )
    parser.add_argument('database', help='path to the source database')
    parser.add_argument('--out', default='backups', help='directory for copies')
    parser.add_argument('--keep', type=int, default=DEFAULT_KEEP, help='copies to keep')
    parser.add_argument('--quiet', action='store_true', help='only print errors')
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.keep < 1:
        parser.error('--keep must be at least 1')
    try:
        result = copy_database(args.database, args.out, keep=args.keep)
    except (FileNotFoundError, RuntimeError, sqlite3.Error) as exc:
        print(f'backup failed: {exc}', file=sys.stderr)
        return 1
    if not args.quiet:
        print(f'wrote {result.target} ({result.pages} pages, {result.integrity})')
        for path in result.removed:
            print(f'removed {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
