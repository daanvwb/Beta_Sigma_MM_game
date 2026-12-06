from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_healthz() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_index_served() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Beta Sigma MM Game" in response.text


def test_play_page_served() -> None:
    response = client.get("/j/ABCDE")
    assert response.status_code == 200
    assert 'src="/static/js/play.js"' in response.text
    assert client.get("/static/js/play.js").status_code == 200
