"""One-off copy of the SQLite database into an EMPTY PostgreSQL database.

    python migrate_to_pg.py postgresql://user:pass@localhost:5432/docket

Builds the schema from the current models (the Alembic history has SQLite-only SQL),
copies every row in one transaction, fixes the id sequences, and stamps Alembic at head.
"""
import sys

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text

from app import create_app
from core.db import db


def copy(src, dst):
    tables = db.metadata.sorted_tables  # parents before children
    extra = set(inspect(src).get_table_names()) - {t.name for t in tables} - {"alembic_version"}
    if extra:
        print("skipped, not in models:", ", ".join(sorted(extra)))

    with src.connect() as s, dst.begin() as d:
        for t in tables:
            rows = [dict(r._mapping) for r in s.execute(select(t))]
            # self-references (employees.reporting_manager_id, approval_nodes.parent_id): insert NULL, then patch
            self_fk = [fk.parent.name for fk in t.foreign_keys if fk.column.table is t]
            if rows:
                d.execute(t.insert(), [{**r, **{c: None for c in self_fk}} for r in rows])
            for c in self_fk:
                pk = list(t.primary_key)[0]
                for r in rows:
                    if r[c] is not None:
                        d.execute(t.update().where(pk == r[pk.name]).values({c: r[c]}))
            pks = list(t.primary_key)
            if len(pks) == 1 and isinstance(pks[0].type, db.Integer):  # move the id sequence past the copied ids
                d.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', '{pks[0].name}'), "
                               f"COALESCE((SELECT MAX({pks[0].name}) FROM {t.name}), 0) + 1, false)"))
            n = d.execute(select(db.func.count()).select_from(t)).scalar()
            assert n == len(rows), f"{t.name}: {len(rows)} read, {n} written"
            print(f"{t.name}: {n}")


def main(pg_url):
    app = create_app()
    with app.app_context():
        src = db.engine
        assert src.dialect.name == "sqlite", f"source is {src.dialect.name}, expected sqlite"
        rev = src.connect().execute(text("SELECT version_num FROM alembic_version")).scalar()
        head = ScriptDirectory.from_config(AlembicConfig("alembic.ini")).get_current_head()
        assert rev == head, f"SQLite is at {rev}, run 'alembic upgrade head' on it first (head is {head})"
        dst = create_engine(pg_url)
        assert not inspect(dst).get_table_names(), "target database is not empty"
        db.metadata.create_all(dst)
        copy(src, dst)
        with dst.begin() as d:
            d.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)"))
            d.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": rev})
        print("done, alembic at", rev)


if __name__ == "__main__":
    main(sys.argv[1])
