from pathlib import Path

import pytest
import yaml

from solar.battery import battery_configs
from solar.finance import FinanceConfig
from solar.policies import POLICIES
from solar.tariffs import Tariff

ROOT = Path(__file__).resolve().parents[1]
BATTERY_CONFIGS = sorted((ROOT / "configs" / "battery").glob("*.yaml"))


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def test_tariff_loads():
    tariff = Tariff.from_dict(load(ROOT / "configs" / "tariff.yaml"))
    assert tariff.periods and tariff.feed_in_rate >= 0


def test_every_yaml_in_configs_is_covered():
    all_yaml = set((ROOT / "configs").rglob("*.yaml"))
    assert all_yaml == set(BATTERY_CONFIGS) | {ROOT / "configs" / "tariff.yaml"}


@pytest.mark.parametrize("path", BATTERY_CONFIGS, ids=lambda p: p.name)
def test_battery_config_loads(path):
    cfg = load(path)
    assert battery_configs(cfg)
    assert cfg["policy"]["name"] in POLICIES
    FinanceConfig.from_dict(cfg["finance"])
    Tariff.from_dict(load(ROOT / cfg["tariff"]))
    assert cfg["period"]["start"] < cfg["period"]["end"]
