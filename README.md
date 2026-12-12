# sqlite-backup-keeper

A small command line tool that copies a running SQLite database with the built-in backup API, then checks the copy with `PRAGMA integrity_check` before keeping it.

It is written for people who want a readable starting point: one module, standard library only, nothing to install beyond Python 3.10+.

python -m src.sqlitebackup app.db --out backups/ --keep 5

Copies land in `backups/app-<timestamp>.db`, older ones are pruned, and every run appends a record to `backups/manifest.json`.

Run the tests with `python -m unittest discover -s tests`.
