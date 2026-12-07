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


def test_pages_and_assets_are_revalidated() -> None:
    for path in ["/", "/j/ABCDE", "/host/ABCDE", "/static/js/host.js", "/static/css/style.css"]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache", path
    js = client.get("/static/js/host.js")
    again = client.get("/static/js/host.js", headers={"If-None-Match": js.headers["etag"]})
    assert again.status_code == 304
    assert "no-cache" not in client.get("/healthz").headers.get("cache-control", "")
