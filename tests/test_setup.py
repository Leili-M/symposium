"""Phase 0 checks: the package imports and the config files parse."""

from pathlib import Path

import yaml

import symposium

ROOT = Path(__file__).resolve().parent.parent


def test_package_version():
    assert symposium.SCHEMA_VERSION == 2


def test_configs_parse():
    models = yaml.safe_load((ROOT / "configs" / "models.yaml").read_text())
    default = yaml.safe_load((ROOT / "configs" / "default.yaml").read_text())
    for agent, alias in models["agents"].items():
        assert alias in models["chat_models"], f"{agent} uses unknown model alias {alias}"
    assert default["voices"]["host"] != default["voices"]["expert"]


def test_env_is_ignored():
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignored and "runs/" in ignored
