import base64
import json

from app import config_store


def _encode(data, urlsafe=True):
    raw = json.dumps(data).encode()
    encoded = (base64.urlsafe_b64encode if urlsafe else base64.b64encode)(raw)
    return encoded.decode().rstrip("=")


def test_inline_config_is_read_from_the_url(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "DB", tmp_path / "cauldron.db")
    config = {
        "providers": [{"provider": "torbox", "api_key": "secret"}],
        "stream_mode": "all",
    }

    assert config_store.load_config(_encode(config)) == config


def test_inline_config_accepts_standard_base64(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "DB", tmp_path / "cauldron.db")
    config = {"providers": []}

    assert config_store.load_config(_encode(config, urlsafe=False)) == config


def test_stored_config_wins_over_inline(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "DB", tmp_path / "cauldron.db")
    config_id = config_store.save_config({"providers": [], "stored": True})

    assert config_store.load_config(config_id) == {"providers": [], "stored": True}


def test_values_that_are_not_inline_configs_are_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(config_store, "DB", tmp_path / "cauldron.db")

    assert config_store.load_config("0123456789abcdef0123456789abcdef") is None
    assert config_store.load_config("not-base64!") is None
    assert config_store.load_config(_encode(["providers"])) is None
    assert config_store.load_config(_encode({"provider": "torbox"})) is None
    assert config_store.load_config("e" * 9000) is None
