"""Expand the public, simulated Coding snapshot for both local web clients in a fresh checkout."""
import gzip
import hashlib
from pathlib import Path
import re
import tempfile

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data/coding-demo.duckdb"
SHA256 = "8be035135e1df7504154a6210ae8fee876b5cfac949265ca73e20ebfd0127d57"
P360 = Path("data/generated/p360")
FOLDERS = {"p360": P360, **{s: P360 / "bronze" / s for s in ("clarity", "documents", "pacs")}}
ASSET = re.compile(
    r"apps/coding/web/src/(?:fixtures|views/(?:about|changes|changesplain|rules))/[\w.-]+\.json"
    r"|apps/patient360/public/coding/claims-snapshot/(?:Z[0-9]+|index)\.json"
    r"|data/generated/documents/coding/(?:NOTE|AMB)-[\w-]+\.txt"
)


def expand(db, stage: Path) -> None:
    tables = db.execute("SELECT table_schema, table_name FROM information_schema.tables WHERE table_type='BASE TABLE'")
    for schema, table in tables.fetchall():
        if schema not in FOLDERS:
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", table):
            raise SystemExit(f"Unexpected table name: {table}")
        target = stage / FOLDERS[schema] / f"{table}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        path = target.as_posix().replace("'", "''")
        db.execute(f"""COPY "{schema}"."{table}" TO '{path}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    for name, digest, compressed in db.execute("SELECT path, sha256, content_gzip FROM assets").fetchall():
        if not ASSET.fullmatch(name):
            raise SystemExit(f"Unexpected file in snapshot: {name}")
        data = gzip.decompress(compressed)
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"Snapshot checksum mismatch: {name}")
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def main() -> None:
    if not DB.is_file() or hashlib.sha256(DB.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("Missing or incorrect data/coding-demo.duckdb. Get the file and script from the same Git revision.")
    for rel in ("data/generated", "apps/coding/data", "apps/coding/web/src/fixtures",
                "apps/patient360/public/coding/claims-snapshot"):
        folder = ROOT / rel
        if folder.is_symlink() or (folder.exists() and any(folder.iterdir())):
            raise SystemExit(f"{rel} already exists. Use a fresh clone, or skip restore if the demo is installed.")
    with tempfile.TemporaryDirectory(dir=DB.parent) as tmp, duckdb.connect(str(DB), read_only=True) as db:
        stage = Path(tmp)
        expand(db, stage)
        files = [p.relative_to(stage) for p in stage.rglob("*") if p.is_file()]
        for rel in files:
            dest = ROOT / rel
            if dest.resolve() != dest or dest.exists() or dest.is_symlink():
                raise SystemExit(f"Refusing to replace or follow {rel}. Use a fresh clone.")
        for rel in files:
            dest = ROOT / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as output:
                output.write((stage / rel).read_bytes())
        patients, findings, changes = db.execute("""
            SELECT (SELECT count(*) FROM p360.p360_patient),
                   (SELECT count(*) FROM p360.p360_coding_finding),
                   (SELECT count(*) FROM changes)
        """).fetchone()
        print(f"Restored {patients} simulated patients, {findings} findings and {changes} calendar entries.")
        print("Next: follow 'Offline coding demo' in apps/coding/README.md to start the two web clients.")


if __name__ == "__main__":
    main()
