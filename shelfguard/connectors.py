"""Data connectors for the desk's Configure page: where ShelfGuard's data comes from.

A connector is a kind (a folder, PostgreSQL, MySQL, SQL Server, Snowflake, BigQuery or
Amazon S3) and its properties. They are kept in runs/connectors.json, which git ignores.
A secret (a password or a key) is kept there too, but never sent back to the page: the
page sees only that it is set.

Testing a connector:
- a folder is checked against the schema, with the same checks an upload passes;
- a database is connected to with its driver, and each table's rows are counted;
- a bucket is listed, to see every file is under its prefix.

A run on a database or bucket reads it into a folder first (shelfguard/dbimport.py),
then checks that folder as an upload is checked, then runs the nine blocks on it.
"""

from __future__ import annotations

import json
import re
import socket
import uuid
from pathlib import Path
from typing import Any

SECRET = "secret"

# kind -> label, description, properties. A property: key, label, type
# (text | number | secret | select | switch | path), required, default, options, hint.
KINDS: dict[str, dict[str, Any]] = {
    "folder": {
        "label": "Folder of files",
        "description": "A folder in the shared schema: the CSV files, agreements/ and meta.json.",
        "properties": [
            {
                "key": "path",
                "label": "Folder",
                "type": "path",
                "required": True,
                "hint": "data/out, or a full path such as D:/exports/promo",
            },
        ],
    },
    "postgres": {
        "label": "PostgreSQL",
        "description": "A PostgreSQL database. Tables named as the files (retailers, stores, products, deductions, visits, sales_weekly), agreements(name, text) with one row per .md file, and optionally meta(as_of_date, auto_file_limit_inr).",
        "properties": [
            {"key": "host", "label": "Host", "type": "text", "required": True},
            {
                "key": "port",
                "label": "Port",
                "type": "number",
                "required": True,
                "default": 5432,
            },
            {"key": "database", "label": "Database", "type": "text", "required": True},
            {"key": "schema", "label": "Schema", "type": "text", "default": "public"},
            {"key": "user", "label": "User", "type": "text", "required": True},
            {"key": "password", "label": "Password", "type": SECRET},
            {
                "key": "sslmode",
                "label": "SSL",
                "type": "select",
                "default": "require",
                "options": ["disable", "prefer", "require", "verify-full"],
            },
        ],
    },
    "mysql": {
        "label": "MySQL",
        "description": "A MySQL or MariaDB database. Tables named as the files (retailers, stores, products, deductions, visits, sales_weekly), agreements(name, text) with one row per .md file, and optionally meta(as_of_date, auto_file_limit_inr).",
        "properties": [
            {"key": "host", "label": "Host", "type": "text", "required": True},
            {
                "key": "port",
                "label": "Port",
                "type": "number",
                "required": True,
                "default": 3306,
            },
            {"key": "database", "label": "Database", "type": "text", "required": True},
            {"key": "user", "label": "User", "type": "text", "required": True},
            {"key": "password", "label": "Password", "type": SECRET},
            {"key": "ssl", "label": "Use SSL", "type": "switch", "default": True},
        ],
    },
    "sqlserver": {
        "label": "SQL Server",
        "description": "A Microsoft SQL Server or Azure SQL database. Tables named as the files (retailers, stores, products, deductions, visits, sales_weekly), agreements(name, text) with one row per .md file, and optionally meta(as_of_date, auto_file_limit_inr).",
        "properties": [
            {"key": "host", "label": "Host", "type": "text", "required": True},
            {
                "key": "port",
                "label": "Port",
                "type": "number",
                "required": True,
                "default": 1433,
            },
            {"key": "database", "label": "Database", "type": "text", "required": True},
            {"key": "schema", "label": "Schema", "type": "text", "default": "dbo"},
            {"key": "user", "label": "User", "type": "text", "required": True},
            {"key": "password", "label": "Password", "type": SECRET},
            {
                "key": "encrypt",
                "label": "Encrypt the connection",
                "type": "switch",
                "default": True,
            },
        ],
    },
    "snowflake": {
        "label": "Snowflake",
        "description": "A Snowflake schema. Tables named as the files (retailers, stores, products, deductions, visits, sales_weekly), agreements(name, text) with one row per .md file, and optionally meta(as_of_date, auto_file_limit_inr).",
        "properties": [
            {
                "key": "account",
                "label": "Account",
                "type": "text",
                "required": True,
                "hint": "the part before .snowflakecomputing.com",
            },
            {
                "key": "warehouse",
                "label": "Warehouse",
                "type": "text",
                "required": True,
            },
            {"key": "database", "label": "Database", "type": "text", "required": True},
            {"key": "schema", "label": "Schema", "type": "text", "default": "PUBLIC"},
            {"key": "role", "label": "Role", "type": "text"},
            {"key": "user", "label": "User", "type": "text", "required": True},
            {"key": "password", "label": "Password", "type": SECRET},
        ],
    },
    "bigquery": {
        "label": "BigQuery",
        "description": "A BigQuery dataset. Tables named as the files (retailers, stores, products, deductions, visits, sales_weekly), agreements(name, text) with one row per .md file, and optionally meta(as_of_date, auto_file_limit_inr).",
        "properties": [
            {"key": "project", "label": "Project id", "type": "text", "required": True},
            {"key": "dataset", "label": "Dataset", "type": "text", "required": True},
            {
                "key": "location",
                "label": "Location",
                "type": "text",
                "default": "asia-south1",
            },
            {
                "key": "credentials",
                "label": "Service account key file",
                "type": "path",
                "required": True,
                "hint": "the .json key, on this computer",
            },
        ],
    },
    "s3": {
        "label": "Amazon S3",
        "description": "A bucket and prefix holding the files of the shared schema.",
        "properties": [
            {"key": "bucket", "label": "Bucket", "type": "text", "required": True},
            {
                "key": "prefix",
                "label": "Prefix",
                "type": "text",
                "hint": "for example promo/2026-12/",
            },
            {
                "key": "region",
                "label": "Region",
                "type": "text",
                "required": True,
                "default": "ap-south-1",
            },
            {"key": "access_key_id", "label": "Access key id", "type": "text"},
            {"key": "secret_access_key", "label": "Secret access key", "type": SECRET},
        ],
    },
}

_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$")


def _path(root: Path) -> Path:
    return root / "runs" / "connectors.json"


def _read(root: Path) -> list[dict[str, Any]]:
    path = _path(root)
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return [i for i in items if isinstance(i, dict) and i.get("kind") in KINDS]


def _write(root: Path, items: list[dict[str, Any]]) -> None:
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _secret_keys(kind: str) -> set[str]:
    return {p["key"] for p in KINDS[kind]["properties"] if p["type"] == SECRET}


def public(item: dict[str, Any]) -> dict[str, Any]:
    """A connector as the page sees it: every secret replaced by whether it is set."""

    secrets = _secret_keys(item["kind"])
    props = {k: v for k, v in item.get("properties", {}).items() if k not in secrets}
    return {
        **{k: v for k, v in item.items() if k != "properties"},
        "properties": props,
        "secrets_set": sorted(k for k in secrets if item.get("properties", {}).get(k)),
    }


def listing(root: Path) -> dict[str, Any]:
    return {"kinds": KINDS, "connectors": [public(i) for i in _read(root)]}


def clean(
    kind: str, props: dict[str, Any], old: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The properties checked and typed. An empty secret keeps the one already saved."""

    if kind not in KINDS:
        raise ValueError(f"unknown connector kind {kind!r}")
    out: dict[str, Any] = {}
    for spec in KINDS[kind]["properties"]:
        key, kind_ = spec["key"], spec["type"]
        value = props.get(key)
        if kind_ == SECRET:
            value = str(value or "") or (old or {}).get(key, "")
        elif kind_ == "number":
            if value in (None, ""):
                value = spec.get("default")
            else:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise ValueError(
                        f"{spec['label']} must be a whole number"
                    ) from None
                if key == "port" and not 0 < value < 65536:
                    raise ValueError("Port must be from 1 to 65535")
        elif kind_ == "switch":
            value = bool(spec.get("default")) if value is None else bool(value)
        elif kind_ == "select":
            value = str(value or spec.get("default") or "")
            if value not in spec["options"]:
                raise ValueError(
                    f"{spec['label']} must be one of {', '.join(spec['options'])}"
                )
        else:
            value = str(
                value if value is not None else spec.get("default") or ""
            ).strip()
            if key == "host" and value and not _HOST.match(value):
                raise ValueError(
                    "Host must be a name or address, without http:// or a path"
                )
        if spec.get("required") and value in (None, ""):
            raise ValueError(f"{spec['label']} is needed")
        out[key] = value
    return out


def save(root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    kind = str(payload.get("kind") or "")
    name = str(payload.get("name") or "").strip()[:60]
    if not name:
        raise ValueError("Give the connector a name")
    items = _read(root)
    cid = str(payload.get("id") or "")
    old = next((i for i in items if i["id"] == cid), None) if cid else None
    if old and old["kind"] != kind:
        old = None
    item = {
        "id": cid or uuid.uuid4().hex[:10],
        "kind": kind,
        "name": name,
        "properties": clean(
            kind, payload.get("properties") or {}, (old or {}).get("properties")
        ),
    }
    items = [i for i in items if i["id"] != item["id"]] + [item]
    _write(root, items)
    return public(item)


def delete(root: Path, cid: str) -> None:
    items = _read(root)
    if not any(i["id"] == cid for i in items):
        raise KeyError(cid)
    _write(root, [i for i in items if i["id"] != cid])


def get(root: Path, cid: str) -> dict[str, Any]:
    item = next((i for i in _read(root) if i["id"] == cid), None)
    if item is None:
        raise KeyError(cid)
    return item


def folder_of(root: Path, props: dict[str, Any]) -> Path:
    folder = Path(str(props.get("path") or "")).expanduser()
    return (folder if folder.is_absolute() else root / folder).resolve()


def _reach(host: str, port: int, timeout: float = 4.0) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, f"{host}:{port} answered."
    except socket.gaierror:
        return False, f"{host} is not a known host name."
    except TimeoutError:
        return False, f"{host}:{port} did not answer within {timeout:.0f} s."
    except OSError as exc:
        return False, f"{host}:{port} refused the connection ({exc.strerror or exc})."


def test(root: Path, kind: str, props: dict[str, Any]) -> dict[str, Any]:
    """{ok, detail, checks?}: a folder gets the schema checks, a database its tables counted."""

    if kind == "folder":
        from shelfguard.upload import check_folder

        folder = folder_of(root, props)
        if not folder.is_dir():
            return {
                "ok": False,
                "detail": f"{folder} is not a folder on this computer.",
            }
        checks = [c.as_dict() for c in check_folder(folder)]
        failed = [c for c in checks if c["status"] == "fail"]
        return {
            "ok": not failed,
            "detail": f"{folder}: all {len(checks)} schema checks pass."
            if not failed
            else f"{len(failed)} of {len(checks)} schema checks fail.",
            "checks": checks,
            "folder": str(folder),
        }
    if kind == "bigquery":
        key = Path(str(props.get("credentials") or "")).expanduser()
        if not key.is_file():
            return {"ok": False, "detail": f"{key} is not a file on this computer."}
        try:
            data = json.loads(key.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {"ok": False, "detail": "The key file is not JSON."}
        if data.get("type") != "service_account":
            return {"ok": False, "detail": "The key file is not a service-account key."}
    elif kind in ("postgres", "mysql", "sqlserver"):
        # A quick answer first: a wrong host or port fails in seconds, not at the driver's timeout
        ok, detail = _reach(str(props.get("host") or ""), int(props.get("port") or 0))
        if not ok:
            return {"ok": False, "detail": detail}
    from shelfguard.dbimport import probe

    return probe(kind, props)
