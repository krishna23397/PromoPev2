"""A run on a database: its tables are read into a folder that passes the upload's checks.

SQLite stands in for the database here: every driver is a DB-API connection, read the
same way. A real server (PostgreSQL) needs one running, so it is tried by hand, not here.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import shutil
import sqlite3
from pathlib import Path
from types import ModuleType

import pytest

from data.generate import generate
from shelfguard import connectors
from shelfguard.dbimport import export_tables
from shelfguard.upload import check_folder

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("seed") / "data"
    generate(11, folder)
    shutil.rmtree(folder / "_key", ignore_errors=True)
    return folder


def _database(dataset: Path, path: Path, *, skip: str = "") -> sqlite3.Connection:
    """The data set as a database: one table per CSV (amounts as numbers), the
    agreements as (name, text) rows and meta as one row."""
    conn = sqlite3.connect(path)
    for file in sorted(dataset.glob("*.csv")):
        if file.stem == skip:
            continue
        with file.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        columns = list(rows[0])
        numeric = {"amount", "units", "price", "list_price"}
        conn.execute(
            f'CREATE TABLE "{file.stem}" ('
            + ", ".join(f'"{c}" {"REAL" if c in numeric else "TEXT"}' for c in columns)
            + ")"
        )
        conn.executemany(
            f'INSERT INTO "{file.stem}" VALUES ({", ".join("?" for _ in columns)})',
            [[r[c] if r[c] != "" else None for c in columns] for r in rows],
        )
    conn.execute('CREATE TABLE "agreements" (name TEXT, text TEXT)')
    conn.executemany(
        'INSERT INTO "agreements" VALUES (?, ?)',
        [
            (p.stem, p.read_text(encoding="utf-8"))
            for p in sorted((dataset / "agreements").glob("*.md"))
        ],
    )
    meta = json.loads((dataset / "meta.json").read_text(encoding="utf-8"))
    conn.execute('CREATE TABLE "meta" (as_of_date TEXT, auto_file_limit_inr INTEGER)')
    conn.execute(
        'INSERT INTO "meta" VALUES (?, ?)',
        (meta["as_of_date"], meta["params"]["auto_file_limit_inr"]),
    )
    conn.commit()
    return conn


def test_a_database_reads_into_a_folder_that_passes_every_check(
    dataset: Path, tmp_path: Path
) -> None:
    conn = _database(dataset, tmp_path / "promo.db")
    folder = tmp_path / "import"
    lines: list[str] = []
    written = export_tables(conn, lambda t: f'"{t}"', folder, lines.append)
    assert [c.as_dict() for c in check_folder(folder) if not c.passed] == []
    # Same rows, same agreements, the same limit and as-of date
    for file in dataset.glob("*.csv"):
        with file.open(encoding="utf-8") as handle:
            assert written[file.name] == sum(1 for _ in handle) - 1
    assert written["agreements"] == len(list((dataset / "agreements").glob("*.md")))
    assert (folder / "agreements" / "A001.md").read_text(encoding="utf-8") == (
        dataset / "agreements" / "A001.md"
    ).read_text(encoding="utf-8")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    original = json.loads((dataset / "meta.json").read_text(encoding="utf-8"))
    assert meta["as_of_date"] == original["as_of_date"]
    assert meta["params"] == original["params"]
    # A number stored as REAL comes back as the CSV wrote it: 120000, not 120000.0
    with (folder / "deductions.csv").open(encoding="utf-8") as handle:
        first = next(csv.DictReader(handle))
    with (dataset / "deductions.csv").open(encoding="utf-8") as handle:
        assert first["amount"] == next(csv.DictReader(handle))["amount"]
    assert any(line.startswith("Read deductions") for line in lines)


def test_a_missing_table_is_named_by_the_checks(dataset: Path, tmp_path: Path) -> None:
    conn = _database(dataset, tmp_path / "promo.db", skip="visits")
    folder = tmp_path / "import"
    lines: list[str] = []
    export_tables(conn, lambda t: f'"{t}"', folder, lines.append)
    failed = {c.id: c.detail for c in check_folder(folder) if not c.passed}
    assert "missing" in failed["visits.csv"]
    assert any(line.startswith("visits: not read") for line in lines)


def _server() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "desk_dbimport", ROOT / "demo" / "server.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_run_on_a_connector_reads_it_first(
    dataset: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _server()
    setattr(server, "ROOT", tmp_path)  # noqa: B010 (imports go under the test's folder)
    server.Handler.data_dir = dataset
    saved = connectors.save(
        tmp_path,
        {
            "kind": "postgres",
            "name": "Finance DB",
            "properties": {
                "host": "db.internal",
                "database": "promo",
                "user": "reader",
            },
        },
    )
    db = _database(dataset, tmp_path / "promo.db")

    def read(
        kind: str, props: dict[str, object], folder: Path, log: object
    ) -> dict[str, int]:
        assert kind == "postgres" and props["host"] == "db.internal"
        return export_tables(db, lambda t: f'"{t}"', folder, server.JOB.log.append)

    monkeypatch.setattr("shelfguard.dbimport.read_connector", read)
    config = server._config({"source": "connector", "connector_id": saved["id"]})
    folder = server._read_connector(config)
    assert folder.parent == tmp_path / "data" / "imports" and folder.name.startswith(
        "finance-db-"
    )
    assert config["folder"] == str(folder)
    assert any("schema checks pass" in line for line in server.JOB.log)


def test_a_folder_connector_is_a_folder_run(dataset: Path, tmp_path: Path) -> None:
    server = _server()
    setattr(server, "ROOT", tmp_path)  # noqa: B010
    saved = connectors.save(
        tmp_path,
        {"kind": "folder", "name": "Exports", "properties": {"path": str(dataset)}},
    )
    config = server._config({"source": "connector", "connector_id": saved["id"]})
    assert config["source"] == "folder" and Path(config["folder"]) == dataset.resolve()
    with pytest.raises(ValueError, match="no such connector"):
        server._config({"source": "connector", "connector_id": "nope"})
