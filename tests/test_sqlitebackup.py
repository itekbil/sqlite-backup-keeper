import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src import sqlitebackup


def make_db(path, rows=3):
    conn = sqlite3.connect(path)
    try:
        conn.execute('CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)')
        conn.executemany(
            'INSERT INTO notes (body) VALUES (?)',
            [(f'note {index}',) for index in range(rows)],
        )
        conn.commit()
    finally:
        conn.close()


class BackupCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / 'app.db'
        make_db(self.source)
        self.out = self.root / 'backups'

    def tearDown(self):
        self.tmp.cleanup()


class CopyDatabaseTest(BackupCase):
    def test_copy_is_readable(self):
        result = sqlitebackup.copy_database(
            self.source, self.out, stamp='20240101T000000Z'
        )
        self.assertEqual(result.integrity, 'ok')
        self.assertTrue(result.target.is_file())
        conn = sqlite3.connect(result.target)
        try:
            count = conn.execute('SELECT COUNT(*) FROM notes').fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(count, 3)

    def test_source_file_is_not_modified(self):
        before = self.source.stat().st_size
        sqlitebackup.copy_database(self.source, self.out, stamp='20240101T000000Z')
        self.assertEqual(self.source.stat().st_size, before)

    def test_missing_source_raises(self):
        with self.assertRaises(FileNotFoundError):
            sqlitebackup.copy_database(self.root / 'missing.db', self.out)

    def test_keep_must_be_positive(self):
        with self.assertRaises(ValueError):
            sqlitebackup.copy_database(self.source, self.out, keep=0)


class RetentionTest(BackupCase):
    def test_old_copies_are_removed(self):
        for day in range(1, 5):
            sqlitebackup.copy_database(
                self.source, self.out, keep=2, stamp=f'2024010{day}T000000Z'
            )
        names = [path.name for path in sqlitebackup.list_backups(self.out, 'app')]
        self.assertEqual(
            names,
            ['app-20240103T000000Z.db', 'app-20240104T000000Z.db'],
        )

    def test_removed_paths_are_reported(self):
        sqlitebackup.copy_database(
            self.source, self.out, keep=2, stamp='20240101T000000Z'
        )
        sqlitebackup.copy_database(
            self.source, self.out, keep=2, stamp='20240102T000000Z'
        )
        result = sqlitebackup.copy_database(
            self.source, self.out, keep=2, stamp='20240103T000000Z'
        )
        self.assertEqual(
            [path.name for path in result.removed],
            ['app-20240101T000000Z.db'],
        )


class ManifestTest(BackupCase):
    def test_manifest_records_each_run(self):
        for day in range(1, 4):
            sqlitebackup.copy_database(
                self.source, self.out, keep=5, stamp=f'2024010{day}T000000Z'
            )
        manifest = self.out / 'manifest.json'
        records = json.loads(manifest.read_text(encoding='utf-8'))
        self.assertEqual(len(records), 3)
        self.assertTrue(all(item['integrity'] == 'ok' for item in records))

    def test_broken_manifest_is_replaced(self):
        self.out.mkdir(parents=True)
        (self.out / 'manifest.json').write_text('not json', encoding='utf-8')
        sqlitebackup.copy_database(self.source, self.out, stamp='20240101T000000Z')
        manifest = self.out / 'manifest.json'
        records = json.loads(manifest.read_text(encoding='utf-8'))
        self.assertEqual(len(records), 1)


class CliTest(BackupCase):
    def test_main_writes_backup(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = sqlitebackup.main(
                [str(self.source), '--out', str(self.out), '--keep', '2']
            )
        self.assertEqual(code, 0)
        self.assertIn('wrote', buffer.getvalue())
        self.assertEqual(len(sqlitebackup.list_backups(self.out, 'app')), 1)

    def test_missing_database_exits_one(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = sqlitebackup.main(
                [str(self.root / 'missing.db'), '--out', str(self.out)]
            )
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
