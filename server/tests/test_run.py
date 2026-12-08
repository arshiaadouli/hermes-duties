from app import __main__ as run


def test_all_interfaces_lists_this_computer_and_its_lan_address(monkeypatch):
    monkeypatch.setattr(run, "lan_ip", lambda: "192.168.15.197")
    assert run.server_urls("0.0.0.0", 8002) == ["http://localhost:8002", "http://192.168.15.197:8002"]


def test_all_interfaces_without_a_network_lists_only_this_computer(monkeypatch):
    monkeypatch.setattr(run, "lan_ip", lambda: None)
    assert run.server_urls("0.0.0.0", 8002) == ["http://localhost:8002"]


def test_one_address_lists_only_that_address(monkeypatch):
    monkeypatch.setattr(run, "lan_ip", lambda: "192.168.15.197")
    assert run.server_urls("192.168.15.197", 8002) == ["http://192.168.15.197:8002"]


def test_settings_default_to_every_interface_on_8002(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    settings = Settings(_env_file=None, db_uri="mongodb://x", db_name="x")
    assert (settings.host, settings.port) == ("0.0.0.0", 8002)
