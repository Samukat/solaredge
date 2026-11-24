"""Offline checks of the API client (no network: requests are faked)."""

from pathlib import Path

import pytest
import yaml

from solar import api

ROOT = Path(__file__).resolve().parents[1]
CFG = api.ApiConfig.from_dict(yaml.safe_load((ROOT / "configs" / "site.yaml").read_text())["api"])


@pytest.fixture
def creds(tmp_path) -> api.Credentials:
    env = tmp_path / ".env"
    env.write_text("SOLAREDGE_SITE_ID=123\nSOLAREDGE_ACCESS_TOKEN=a\nSOLAREDGE_OBTAINED_AT=0\n")
    return api.Credentials(env)


def test_none_values_are_never_written(creds):
    creds.update(site_id=None, token_type="")
    assert creds["site_id"] == "123"
    assert "SITE_ID=123" in creds.path.read_text()


class FakeResponse:
    def __init__(self, status: int):
        self.status_code, self.headers, self.text = status, {}, ""


def test_persistent_401_stops_after_one_refresh(creds, monkeypatch):
    client = api.Client(creds, CFG)
    refreshes = []
    monkeypatch.setattr(client, "_expired", lambda: False)
    monkeypatch.setattr(client, "refresh", lambda: refreshes.append(1))
    monkeypatch.setattr(client, "_request", lambda path, params: FakeResponse(401))
    with pytest.raises(SystemExit):
        client.get("/energy", {})
    assert len(refreshes) == 1


def test_server_errors_are_capped(creds, monkeypatch):
    client = api.Client(creds, CFG)
    monkeypatch.setattr(client, "_expired", lambda: False)
    monkeypatch.setattr(client, "_request", lambda path, params: FakeResponse(503))
    monkeypatch.setattr(api.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit):
        client.get("/energy", {})
