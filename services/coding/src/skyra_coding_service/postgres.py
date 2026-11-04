"""Explicit, checksummed PostgreSQL migrations. Never migrates canonical SQLite history."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


class DatabaseUnavailable(RuntimeError):
    pass


class CatalogueConflict(RuntimeError):
    pass


def private_dsn(root: Path) -> str:
    """DPAPI decryption stays in the Windows host, never in the renderer."""
    from bootstrap import protect
    data = json.loads((root / 'postgres.json').read_text(encoding='utf-8'))
    if set(data) != {'connection_dpapi'}:
        raise ValueError('Invalid private database configuration')
    return protect(data['connection_dpapi'], decrypt=True)


class Database:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def transaction(self):
        try:
            with psycopg.connect(self.dsn, connect_timeout=5, row_factory=dict_row,
                    options='-c statement_timeout=5000 -c lock_timeout=3000') as connection:
                if connection.execute('SELECT current_database() AS name').fetchone()['name'] != 'skyra_code':
                    raise DatabaseUnavailable('Wrong database target')
                yield connection
        except psycopg.errors.UniqueViolation:
            raise CatalogueConflict('Provider code or request identity already exists') from None
        except psycopg.Error:
            # Never propagate driver diagnostics containing connection/source details.
            raise DatabaseUnavailable('PostgreSQL operation unavailable') from None

    def migrate(self):
        """Explicit administrative command; startup never changes database structure."""
        folder = Path(__file__).with_name('migrations')
        with self.transaction() as db:
            db.execute('SELECT pg_advisory_xact_lock(738401602)')
            db.execute('''CREATE TABLE IF NOT EXISTS skyra_code.schema_migrations (
                version integer PRIMARY KEY, name text NOT NULL,
                sha256 char(64) NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())''')
            existing = {row['version']: row for row in db.execute(
                'SELECT version,name,sha256 FROM skyra_code.schema_migrations')}
            files = sorted(folder.glob('*.sql'))
            versions = {int(file.stem.split('_', 1)[0]) for file in files}
            if set(existing) - versions:
                raise DatabaseUnavailable('Database has newer migrations')
            for file in files:
                version = int(file.stem.split('_', 1)[0])
                source = file.read_text(encoding='utf-8')
                digest = hashlib.sha256(source.encode('utf-8')).hexdigest()
                if version in existing:
                    if existing[version]['sha256'] != digest or existing[version]['name'] != file.name:
                        raise DatabaseUnavailable('Migration checksum mismatch')
                    continue
                db.execute(source)
                db.execute('INSERT INTO skyra_code.schema_migrations(version,name,sha256) VALUES (%s,%s,%s)',
                           (version, file.name, digest))
            return len(files)
