"""Read a connector's tables into a data folder, so a run can use a database.

The blocks read files (they may not import a database client), so a run on a
connector starts here: every table is read into data/imports/<connector>-<time>/ in
the shared schema, the folder passes the same schema checks as an upload, and the
nine blocks run on it. The folder is kept, so every run says exactly what it read.

The database holds one table per file, named as the file: retailers, stores,
products, deductions, visits, sales_weekly and (optional) field_executives. The
agreements are documents, so they are a table too:

    agreements(name, text)   one row per file: name A001 or A001_amend_1, text the .md

and an optional one-row table gives what meta.json gives:

    meta(as_of_date, auto_file_limit_inr)

An S3 connector holds the files themselves: its prefix is copied as it is.

Drivers are not installed with the project (a sync would change everyone's setup).
A database connector needs its own driver, installed by hand on the computer that
runs it: the message below names the package. A folder connector needs none.
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib
import json
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from decimal import Decimal
from pathlib import Path
from typing import Any

from shelfguard.upload import place

TABLES = ("retailers", "stores", "products", "deductions", "visits", "sales_weekly")
OPTIONAL_TABLES = ("field_executives",)
_NAME_COLUMNS = ("name", "file_name", "filename", "agreement_file", "id")
_TEXT_COLUMNS = ("text", "content", "body", "markdown")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
BATCH = 5000

DRIVERS = {
    "postgres": ("psycopg", "PostgreSQL"),
    "mysql": ("pymysql", "MySQL"),
    "sqlserver": ("pymssql", "SQL Server"),
    "snowflake": ("snowflake.connector", "Snowflake"),
    "bigquery": ("google.cloud.bigquery", "BigQuery"),
    "s3": ("boto3", "Amazon S3"),
}
# The package that holds each driver, for the message when it is missing
PACKAGES = {
    "postgres": "psycopg[binary]",
    "mysql": "pymysql",
    "sqlserver": "pymssql",
    "snowflake": "snowflake-connector-python",
    "bigquery": "google-cloud-bigquery",
    "s3": "boto3",
}

Log = Callable[[str], None]


class ImportFailed(RuntimeError):
    """The connector could not be read; the message says why, in plain words."""


def _driver(kind: str) -> Any:
    module, label = DRIVERS[kind]
    try:
        return importlib.import_module(module)
    except ImportError:
        raise ImportFailed(
            f"The {label} driver is not installed with ShelfGuard. To read from "
            f"{label} on this computer, install it first: "
            f'python -m uv pip install "{PACKAGES[kind]}"'
        ) from None


def _ident(value: str, what: str) -> str:
    if not _IDENT.match(value or ""):
        raise ImportFailed(f"{what} {value!r} must be a plain name: letters, digits, _")
    return value


@contextmanager
def connect(
    kind: str, props: dict[str, Any]
) -> Iterator[tuple[Any, Callable[[str], str]]]:
    """A DB-API connection to the connector, and how to name one of its tables in SQL."""

    driver = _driver(kind)
    timeout = 15
    try:
        if kind == "postgres":
            schema = _ident(str(props.get("schema") or "public"), "Schema")
            conn = driver.connect(
                host=props["host"],
                port=int(props["port"]),
                dbname=props["database"],
                user=props["user"],
                password=props.get("password") or None,
                sslmode=props.get("sslmode") or "prefer",
                connect_timeout=timeout,
            )

            def name(table: str) -> str:
                return f'"{schema}"."{table}"'

        elif kind == "mysql":
            conn = driver.connect(
                host=props["host"],
                port=int(props["port"]),
                database=props["database"],
                user=props["user"],
                password=props.get("password") or "",
                ssl={} if props.get("ssl") else None,
                connect_timeout=timeout,
                charset="utf8mb4",
            )

            def name(table: str) -> str:
                return f"`{table}`"

        elif kind == "sqlserver":
            schema = _ident(str(props.get("schema") or "dbo"), "Schema")
            conn = driver.connect(
                server=props["host"],
                port=str(props["port"]),
                database=props["database"],
                user=props["user"],
                password=props.get("password") or "",
                login_timeout=timeout,
                encryption="require" if props.get("encrypt") else "off",
                charset="UTF-8",
            )

            def name(table: str) -> str:
                return f"[{schema}].[{table}]"

        elif kind == "snowflake":
            conn = driver.connect(
                account=props["account"],
                user=props["user"],
                password=props.get("password") or None,
                warehouse=props["warehouse"],
                database=props["database"],
                schema=props.get("schema") or "PUBLIC",
                role=props.get("role") or None,
                login_timeout=timeout,
            )

            def name(table: str) -> str:
                return table  # unquoted: Snowflake folds it to the upper-case name

        elif kind == "bigquery":
            from google.cloud.bigquery import dbapi

            project = str(props["project"])
            dataset = _ident(str(props["dataset"]), "Dataset")
            client = driver.Client.from_service_account_json(
                str(Path(str(props["credentials"])).expanduser()),
                project=project,
                location=props.get("location") or None,
            )
            conn = dbapi.connect(client)

            def name(table: str) -> str:
                return f"`{project}.{dataset}.{table}`"

        else:
            raise ImportFailed(f"{kind} is not a database")
    except ImportFailed:
        raise
    except (
        Exception
    ) as exc:  # the driver's own words: wrong password, no such host, ...
        raise ImportFailed(f"Could not connect: {_first_line(exc)}") from None
    try:
        yield conn, name
    finally:
        # closing a broken connection must not hide the real error
        with suppress(Exception):
            conn.close()


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text.splitlines()[0][:300]


def _cell(value: Any) -> str:
    """A database value as the CSV files write it."""

    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0) and value.tzinfo is None:
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return (
            str(int(value))
            if value == value.to_integral_value()
            else format(value.normalize(), "f")
        )
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value).decode("utf-8", errors="replace")
    return str(value)


def _rows(conn: Any, sql: str) -> tuple[list[str], Iterator[Sequence[Any]]]:
    cursor = conn.cursor()
    cursor.execute(sql)
    columns = [str(d[0]).strip().lower() for d in cursor.description]

    def batches() -> Iterator[Sequence[Any]]:
        try:
            while True:
                batch = cursor.fetchmany(BATCH)
                if not batch:
                    return
                yield from batch
        finally:
            cursor.close()

    return columns, batches()


def _missing(conn: Any) -> None:
    """After a failed query: PostgreSQL needs a rollback before the next one."""

    with suppress(Exception):  # not every driver has a transaction to roll back
        conn.rollback()


def export_tables(
    conn: Any, name: Callable[[str], str], folder: Path, log: Log
) -> dict[str, int]:
    """Every table into folder, in the shared schema. Returns rows per file written.

    A table that is not there is left out, and the schema checks then say which.
    """

    folder.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for table in (*TABLES, *OPTIONAL_TABLES):
        try:
            columns, rows = _rows(conn, f"SELECT * FROM {name(table)}")
        except Exception as exc:
            _missing(conn)
            if table in TABLES:
                log(f"{table}: not read ({_first_line(exc)})")
            continue
        count = 0
        with (folder / f"{table}.csv").open(
            "w", newline="", encoding="utf-8"
        ) as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_cell(v) for v in row])
                count += 1
        written[f"{table}.csv"] = count
        log(f"Read {table}: {count:,} rows.")

    try:
        columns, rows = _rows(conn, f"SELECT * FROM {name('agreements')}")
    except Exception as exc:
        _missing(conn)
        log(f"agreements: not read ({_first_line(exc)})")
    else:
        key = next((c for c in _NAME_COLUMNS if c in columns), None)
        text = next((c for c in _TEXT_COLUMNS if c in columns), None)
        if key is None or text is None:
            log(
                f"agreements: needs a name and a text column, found {', '.join(columns)}"
            )
        else:
            docs = 0
            for row in rows:
                record = dict(zip(columns, row, strict=False))
                stem = _cell(record[key]).strip().removesuffix(".md")
                target = place(f"{stem}.md")
                if not stem or target is None:
                    continue
                path = folder / target
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(_cell(record[text]), encoding="utf-8")
                docs += 1
            written["agreements"] = docs
            log(f"Read agreements: {docs:,} files.")

    try:
        columns, rows = _rows(conn, f"SELECT * FROM {name('meta')}")
        first = next(iter(rows), None)
    except Exception:
        _missing(conn)
        first = None
    if first is not None:
        record = dict(zip(columns, first, strict=False))
        meta: dict[str, Any] = {"read_from": "meta table"}
        if record.get("as_of_date"):
            meta["as_of_date"] = _cell(record["as_of_date"])[:10]
        if record.get("auto_file_limit_inr") not in (None, ""):
            meta["params"] = {
                "auto_file_limit_inr": int(
                    Decimal(_cell(record["auto_file_limit_inr"]))
                )
            }
        (folder / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        written["meta.json"] = 1
    return written


def copy_s3(props: dict[str, Any], folder: Path, log: Log) -> dict[str, int]:
    """The files under the bucket's prefix into folder (never _key/)."""

    boto3 = _driver("s3")
    try:
        client = boto3.client(
            "s3",
            region_name=props.get("region") or None,
            aws_access_key_id=props.get("access_key_id") or None,
            aws_secret_access_key=props.get("secret_access_key") or None,
        )
        prefix = str(props.get("prefix") or "")
        written: dict[str, int] = {}
        pages = client.get_paginator("list_objects_v2").paginate(
            Bucket=props["bucket"], Prefix=prefix
        )
        for page in pages:
            for item in page.get("Contents", []):
                key = item["Key"]
                target = place(key[len(prefix) :])
                if target is None:
                    continue
                path = folder / target
                path.parent.mkdir(parents=True, exist_ok=True)
                client.download_file(props["bucket"], key, str(path))
                written[target] = item.get("Size", 0)
    except ImportFailed:
        raise
    except Exception as exc:
        raise ImportFailed(
            f"Could not read s3://{props.get('bucket')}/{props.get('prefix') or ''}: {_first_line(exc)}"
        ) from None
    log(f"Copied {len(written)} files from s3://{props['bucket']}/{prefix}.")
    return written


def read_connector(
    kind: str, props: dict[str, Any], folder: Path, log: Log
) -> dict[str, int]:
    """Everything the connector holds into folder, ready for the schema checks."""

    folder.mkdir(parents=True, exist_ok=True)
    if kind == "s3":
        return copy_s3(props, folder, log)
    with connect(kind, props) as (conn, name):
        return export_tables(conn, name, folder, log)


def probe(kind: str, props: dict[str, Any]) -> dict[str, Any]:
    """Connect and count each table's rows: the Test button for a database."""

    if kind == "s3":
        boto3 = _driver("s3")
        try:
            client = boto3.client(
                "s3",
                region_name=props.get("region") or None,
                aws_access_key_id=props.get("access_key_id") or None,
                aws_secret_access_key=props.get("secret_access_key") or None,
            )
            listed = client.list_objects_v2(
                Bucket=props["bucket"],
                Prefix=str(props.get("prefix") or ""),
                MaxKeys=1000,
            )
        except Exception as exc:
            return {
                "ok": False,
                "detail": f"Could not list the bucket: {_first_line(exc)}",
            }
        names = {
            place(i["Key"][len(str(props.get("prefix") or "")) :])
            for i in listed.get("Contents", [])
        }
        checks = [
            {
                "id": f,
                "title": f,
                "status": "pass" if f in names else "fail",
                "detail": "found" if f in names else "not under the prefix",
            }
            for f in [f"{t}.csv" for t in TABLES]
        ]
        docs = sum(1 for n in names if n and n.startswith("agreements/"))
        checks.append(
            {
                "id": "agreements",
                "title": "agreements/*.md",
                "status": "pass" if docs else "fail",
                "detail": f"{docs} files",
            }
        )
        failed = [c for c in checks if c["status"] == "fail"]
        return {
            "ok": not failed,
            "detail": "Every file is under the prefix."
            if not failed
            else f"{len(failed)} missing.",
            "checks": checks,
        }

    try:
        with connect(kind, props) as (conn, name):
            checks = []
            for table in (*TABLES, "agreements"):
                try:
                    cursor = conn.cursor()
                    cursor.execute(f"SELECT COUNT(*) FROM {name(table)}")
                    count = int(cursor.fetchone()[0])
                    cursor.close()
                    checks.append(
                        {
                            "id": table,
                            "title": table,
                            "status": "pass" if count else "fail",
                            "detail": f"{count:,} rows" if count else "empty",
                        }
                    )
                except Exception as exc:
                    _missing(conn)
                    checks.append(
                        {
                            "id": table,
                            "title": table,
                            "status": "fail",
                            "detail": f"not found ({_first_line(exc)[:120]})",
                        }
                    )
    except ImportFailed as exc:
        return {"ok": False, "detail": str(exc)}
    failed = [c for c in checks if c["status"] == "fail"]
    return {
        "ok": not failed,
        "detail": "Connected; every table is there. A run reads them all, then checks them as an upload is checked."
        if not failed
        else f"Connected, but {len(failed)} of {len(checks)} tables are missing or empty.",
        "checks": checks,
    }
