"""pytest 公共夹具：每个用例用独立的临时 DATA_DIR 和独立 SQLite 库。"""
import sys
from pathlib import Path

import pytest

# 让 tests 能 import app（backend 目录加入 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import db as db_mod
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "ocr_engine", "stub")
    db_mod.reset_engine()

    from app.main import app

    with TestClient(app) as c:  # with 会触发 lifespan：建目录 + 建表
        yield c
    db_mod.reset_engine()
