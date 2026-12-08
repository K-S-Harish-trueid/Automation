"""Test setup: a throw-away data folder (set BEFORE qi modules are imported) and no real AI models.

Every AI service is mocked in the tests that need one; nothing here loads a model or touches the GPU.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="qi-test-")
os.environ["QI_DATA_DIR"] = _TMP
os.environ["QI_RMS_MODE"] = "stub"
os.environ["QI_DEMO_DATA"] = "1"
os.environ["QI_IDLE_UNLOAD_MIN"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from qi.main import app
    with TestClient(app, headers={"X-Qi-User": "Test Receiver"}) as c:
        yield c


@pytest.fixture
def vendor_id(client):
    return next(v["id"] for v in client.get("/api/vendors").json() if v["name"] == "Green Valley Produce")


@pytest.fixture
def data_dir():
    return Path(_TMP)
