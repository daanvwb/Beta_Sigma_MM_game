from app.config import Settings


def test_from_env_defaults(monkeypatch):
    for name in ["ROUND_SECONDS", "HINT_SECONDS", "PUBLIC_URL", "MAX_LOBBIES"]:
        monkeypatch.delenv(name, raising=False)
    s = Settings.from_env()
    assert s == Settings()
    assert s.round_seconds == 180.0 and s.hint_seconds == 60.0 and s.max_lobbies == 50


def test_from_env_overrides(monkeypatch):
    monkeypatch.setenv("ROUND_SECONDS", "30")
    monkeypatch.setenv("PUBLIC_URL", "https://example.test/")
    s = Settings.from_env()
    assert s.round_seconds == 30.0 and s.public_url == "https://example.test"
