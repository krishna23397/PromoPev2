"""Uploads and connectors on the desk's Configure page.

An upload lands in a folder of its own and must pass every schema check before a run
may use it; a folder that fails is removed. Connectors keep their secrets off the page.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import shutil
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from data.generate import generate
from shelfguard import connectors
from shelfguard.upload import check_folder, place, save_files

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("seed") / "data"
    generate(7, folder)
    shutil.rmtree(folder / "_key", ignore_errors=True)
    return folder


def _files(folder: Path) -> list[tuple[str, bytes]]:
    return [
        (str(p.relative_to(folder.parent)).replace("\\", "/"), p.read_bytes())
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    ]


def _failed(folder: Path) -> dict[str, str]:
    return {c.id: c.detail for c in check_folder(folder) if not c.passed}


def test_files_go_where_the_pipeline_reads_them() -> None:
    assert place("out/deductions.csv") == "deductions.csv"
    assert place("Visits.CSV") == "visits.csv"
    assert place("out/agreements/A001_amend_1.md") == "agreements/A001_amend_1.md"
    assert place("A002.md") == "agreements/A002.md"
    assert place("out/meta.json") == "meta.json"
    # never an answer key, a hidden folder, a path out of the folder, or a stray file
    assert place("out/_key/deductions.csv") is None
    assert place(".git/config") is None
    assert place("../deductions.csv") is None
    assert place("notes.txt") is None


def test_a_generated_folder_passes_every_check(dataset: Path) -> None:
    assert _failed(dataset) == {}


def test_a_missing_column_or_file_fails_and_says_which(
    dataset: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "bad"
    shutil.copytree(dataset, folder)
    with (folder / "deductions.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    with (folder / "deductions.csv").open("w", newline="", encoding="utf-8") as handle:
        names = [k for k in rows[0] if k != "amount"]
        writer = csv.DictWriter(handle, fieldnames=names, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    (folder / "visits.csv").unlink()
    failed = _failed(folder)
    assert "amount" in failed["deductions.csv"]
    assert "missing" in failed["visits.csv"]


def test_unreadable_values_fail_past_a_few(dataset: Path, tmp_path: Path) -> None:
    folder = tmp_path / "dates"
    shutil.copytree(dataset, folder)
    text = (folder / "deductions.csv").read_text(encoding="utf-8").splitlines()
    head, rest = text[0], text[1:]
    cols = head.split(",")
    at = cols.index("period_start")
    broken = []
    for line in rest:
        row = next(csv.reader([line]))
        row[at] = "someday"
        out = io.StringIO()
        csv.writer(out, lineterminator="").writerow(row)
        broken.append(out.getvalue())
    (folder / "deductions.csv").write_text(
        "\n".join([head, *broken]) + "\n", encoding="utf-8"
    )
    assert "period_start" in _failed(folder)["deductions.csv"]


def test_meta_is_written_only_into_an_uploads_own_folder(
    dataset: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "nometa"
    shutil.copytree(dataset, folder)
    (folder / "meta.json").unlink()
    assert "meta" in _failed(folder)
    assert not (folder / "meta.json").exists()
    assert all(c.passed for c in check_folder(folder, fill_meta=True))
    assert (
        json.loads((folder / "meta.json").read_text())["params"]["auto_file_limit_inr"]
        == 200_000
    )


def test_a_zip_is_unpacked_and_its_key_skipped(dataset: Path, tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in _files(dataset):
            archive.writestr(name, data)
        archive.writestr("data/_key/answers.json", b"{}")
    target = tmp_path / "unzipped"
    target.mkdir()
    saved = save_files(target, [("data.zip", buffer.getvalue())])
    assert not (target / "_key").exists()
    assert any(s["why"] == "answer keys are never read" for s in saved["skipped"])
    assert all(c.passed for c in check_folder(target))


def _server(tmp_path: Path, data_dir: Path) -> tuple[ModuleType, ThreadingHTTPServer]:
    spec = importlib.util.spec_from_file_location(
        "desk_upload", ROOT / "demo" / "server.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    setattr(module, "ROOT", tmp_path)  # noqa: B010 (uploads go under the test's folder)
    module.Handler.data_dir = data_dir
    module.Handler.results_path = tmp_path / "results.json"
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return module, server


def _post_files(port: int, files: list[tuple[str, bytes]]) -> dict[str, Any]:
    boundary = "----shelfguardtest"
    body = (
        b"".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
            + data
            + b"\r\n"
            for name, data in files
        )
        + f"--{boundary}--\r\n".encode()
    )
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/upload",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        result: dict[str, Any] = json.loads(response.read())
    return result


def test_the_desk_keeps_a_good_upload_and_drops_a_bad_one(
    dataset: Path, tmp_path: Path
) -> None:
    _, server = _server(tmp_path, dataset)
    port = server.server_address[1]
    try:
        good = _post_files(port, _files(dataset))
        assert good["ok"], [c for c in good["checks"] if c["status"] == "fail"]
        assert Path(good["folder"]).is_dir()
        assert Path(good["folder"]).parent == tmp_path / "data" / "uploads"

        bad = _post_files(
            port, [f for f in _files(dataset) if not f[0].endswith("visits.csv")]
        )
        assert not bad["ok"] and bad["folder"] is None
        assert len(list((tmp_path / "data" / "uploads").iterdir())) == 1
    finally:
        server.shutdown()


def test_a_connector_never_sends_its_password_back(tmp_path: Path) -> None:
    saved = connectors.save(
        tmp_path,
        {
            "kind": "postgres",
            "name": "Finance warehouse",
            "properties": {
                "host": "db.example.internal",
                "database": "promo",
                "user": "reader",
                "password": "s3cret",
            },
        },
    )
    assert "password" not in saved["properties"] and saved["secrets_set"] == [
        "password"
    ]
    assert saved["properties"]["port"] == 5432
    assert "s3cret" not in json.dumps(connectors.listing(tmp_path))
    # Saving again with the password left empty keeps it
    again = connectors.save(
        tmp_path, {**saved, "properties": {**saved["properties"], "password": ""}}
    )
    assert connectors.get(tmp_path, again["id"])["properties"]["password"] == "s3cret"
    with pytest.raises(ValueError, match="Host"):
        connectors.clean(
            "postgres", {"host": "http://x/y", "database": "d", "user": "u"}
        )


def test_a_folder_connector_runs_the_schema_checks(
    dataset: Path, tmp_path: Path
) -> None:
    result = connectors.test(tmp_path, "folder", {"path": str(dataset)})
    assert result["ok"] and result["checks"]
    assert not connectors.test(tmp_path, "folder", {"path": str(tmp_path / "nope")})[
        "ok"
    ]


def test_an_upload_over_the_limit_is_refused(tmp_path: Path, dataset: Path) -> None:
    _, server = _server(tmp_path, dataset)
    port = server.server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/upload",
        data=b"x",
        headers={
            "Content-Type": "multipart/form-data; boundary=b",
            "Content-Length": str(60 * 1024 * 1024),
        },
        method="POST",
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        assert caught.value.code == 413
    finally:
        server.shutdown()
