from datetime import date
from pathlib import Path

import pytest
import yaml

from solar.api import ApiConfig
from solar.battery import battery_configs
from solar.finance import FinanceConfig
from solar.load import SiteConfig
from solar.policies import POLICIES
from solar.tariffs import Tariff

ROOT = Path(__file__).resolve().parents[1]
BATTERY_CONFIGS = sorted((ROOT / "configs" / "battery").glob("*.yaml"))
TARIFF = ROOT / "configs" / "tariff.yaml"
SITE = ROOT / "configs" / "site.yaml"


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def test_tariff_loads():
    tariff = Tariff.from_dict(load(TARIFF))
    assert tariff.periods and tariff.feed_in_rate >= 0


def test_site_loads():
    cfg = load(SITE)
    assert SiteConfig.from_dict(cfg).interval_minutes > 0
    assert ApiConfig.from_dict(cfg["api"]).max_retries >= 0


def test_every_yaml_in_configs_is_covered():
    all_yaml = set((ROOT / "configs").rglob("*.yaml"))
    assert all_yaml == set(BATTERY_CONFIGS) | {TARIFF, SITE}


@pytest.mark.parametrize("path", BATTERY_CONFIGS, ids=lambda p: p.name)
def test_battery_config_loads(path):
    cfg = load(path)
    assert battery_configs(cfg)
    assert cfg["policy"]["name"] in POLICIES
    FinanceConfig.from_dict(cfg["finance"])
    Tariff.from_dict(load(ROOT / cfg["tariff"]))
    period = cfg["period"]
    assert date.fromisoformat(str(period["start"])) < date.fromisoformat(str(period["end"]))
