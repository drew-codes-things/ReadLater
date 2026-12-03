import secrets

import pytest

from readlater.agent import AGENT_ROUTES, AgentAccess
from readlater.auth import ProxyAuth
from readlater.config import ConfigError
from readlater.web import create_app
from conftest import fixture_bytes
from test_auth import settings_with

HTML = {"Content-Type": "text/html; charset=utf-8"}
KEY = "0123456789abcdef" * 4
BRAIN = "192.168.0.10"
STRANGER = "192.168.0.99"
FORBIDDEN_ROUTES = [("DELETE", "/api/items/1"), ("PATCH", "/api/items/1"), ("GET", "/api/export"), ("GET", "/api/items"),
                    ("POST", "/api/items/1/refetch"), ("POST", "/api/bin/empty")]


def build_client(library, saver, link_checker, agent):
    auth = ProxyAuth(trusted_proxies=("127.0.0.1", "::1"), user_header="X-Forwarded-User")
    flask_app = create_app(library, saver, link_checker, auth, b"k" * 32, agent=agent)
    flask_app.testing = True
    return flask_app.test_client()


@pytest.fixture
def agent_client(library, saver, link_checker):
    return build_client(library, saver, link_checker, AgentAccess(KEY, (BRAIN,), AGENT_ROUTES))

def agent_headers(key=KEY):
    return {"Authorization": f"Bearer {key}"}


def from_address(address):
    return {"REMOTE_ADDR": address}


def serve(server, path="/posts/bird-box"):
    server.add(path, body=fixture_bytes("article.html"), headers=HTML)
    return server.url(path)


def save(client, server, path="/posts/bird-box", **extra):
    return client.post("/api/v1/items", json={"url": serve(server, path), **extra}, headers=agent_headers(), environ_overrides=from_address(BRAIN))


def read(client, path):
    return client.get(path, headers=agent_headers(), environ_overrides=from_address(BRAIN))


def test_the_key_saves_a_link_and_lists_and_searches_it_without_a_csrf_token(agent_client, server):
    saved = save(agent_client, server, tags=["birds"])
    assert saved.status_code == 201
    item = saved.get_json()["item"]
    assert set(item) == {"id", "title", "url", "site", "excerpt", "readingMinutes", "progress", "favorite", "tags", "savedAt"}
    assert read(agent_client, "/api/v1/unread").get_json()["items"][0]["id"] == item["id"]
    assert [entry["id"] for entry in read(agent_client, "/api/v1/search?q=bird").get_json()["items"]] == [item["id"]]


def test_the_key_still_gets_the_link_safety_checks(agent_client, connector, library):
    response = agent_client.post("/api/v1/items", json={"url": "http://169.254.169.254/latest/meta-data/"}, headers=agent_headers(),
                                 environ_overrides=from_address(BRAIN))
    assert response.status_code == 400
    assert connector.addresses == []
    assert library.counts()["all"] == 0


def test_the_key_ignores_a_foreign_origin_on_its_routes(agent_client, server):
    server.add("/posts/origin", body=fixture_bytes("article.html"), headers=HTML)
    response = agent_client.post("/api/v1/items", json={"url": server.url("/posts/origin")},
                                 headers={**agent_headers(), "Origin": "https://elsewhere.example"}, environ_overrides=from_address(BRAIN))
    assert response.status_code == 201


def test_a_wrong_key_from_the_allowed_address_is_401_and_never_echoed(agent_client):
    response = agent_client.get("/api/v1/unread", headers=agent_headers("b" * 40), environ_overrides=from_address(BRAIN))
    assert response.status_code == 401
    assert "b" * 40 not in response.get_data(as_text=True) and KEY not in response.get_data(as_text=True)


@pytest.mark.parametrize("method,path", FORBIDDEN_ROUTES)
def test_the_key_cannot_reach_any_other_route(agent_client, method, path):
    response = agent_client.open(path, method=method, json={}, headers=agent_headers(), environ_overrides=from_address(BRAIN))
    assert response.status_code == 403


def test_the_right_key_from_another_address_is_treated_as_no_key(agent_client):
    response = agent_client.get("/api/v1/unread", headers=agent_headers(), environ_overrides=from_address(STRANGER))
    assert response.status_code == 401
    assert response.get_json() == {"error": "sign in first"}


def test_without_a_configured_key_a_bearer_header_changes_nothing(library, saver, link_checker):
    client = build_client(library, saver, link_checker, None)
    plain = client.get("/api/v1/unread", environ_overrides=from_address(BRAIN))
    with_header = client.get("/api/v1/unread", headers=agent_headers(), environ_overrides=from_address(BRAIN))
    assert plain.status_code == with_header.status_code == 401
    assert plain.get_json() == with_header.get_json()
    assert client.get("/api/v1/unread", headers={**agent_headers(), "X-Forwarded-User": "me"}).status_code == 200


def test_the_signed_in_owner_still_needs_csrf(agent_client):
    assert agent_client.post("/api/v1/items", json={"url": "https://a.example.test/"}, headers={"X-Forwarded-User": "me"}).status_code == 403


def test_settings_default_to_no_key(monkeypatch, tmp_path):
    settings = settings_with(monkeypatch, tmp_path)
    assert settings.agent_key == "" and settings.agent_allowed_from == ()


def test_settings_take_a_key_with_its_address(monkeypatch, tmp_path):
    settings = settings_with(monkeypatch, tmp_path, AGENT_KEY=KEY, AGENT_ALLOWED_FROM=BRAIN)
    assert settings.agent_key == KEY and settings.agent_allowed_from == (BRAIN,)


@pytest.mark.parametrize("values", [{"AGENT_KEY": "short", "AGENT_ALLOWED_FROM": BRAIN}, {"AGENT_KEY": KEY},
                                    {"AGENT_ALLOWED_FROM": BRAIN}, {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "not-an-address"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "8.8.0.0/16"},
                                    {"AGENT_KEY": "a b" + "c" * 40, "AGENT_ALLOWED_FROM": BRAIN},
                                    {"AGENT_KEY": "a" * 40, "AGENT_ALLOWED_FROM": BRAIN},
                                    {"AGENT_KEY": "ab" * 20, "AGENT_ALLOWED_FROM": BRAIN},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "::ffff:0:0/96"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "::ffff:192.168.0.10"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "0.0.0.0"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "::"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "8.8.8.8"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "10.0.0.0/8"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "192.168.0.0/16"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": BRAIN, "TRUSTED_PROXIES": "192.168.0.0/24"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": BRAIN, "TRUSTED_PROXIES": "127.0.0.1,192.168.0.10"},
                                    {"AGENT_KEY": KEY, "AGENT_ALLOWED_FROM": "127.0.0.1", "TRUSTED_PROXIES": "127.0.0.1"}])
def test_settings_refuse_a_weak_or_open_key(monkeypatch, tmp_path, values):
    with pytest.raises(ConfigError):
        settings_with(monkeypatch, tmp_path, **values)


def test_a_narrow_private_range_and_a_loopback_proxy_are_accepted(monkeypatch, tmp_path):
    settings = settings_with(monkeypatch, tmp_path, AGENT_KEY=KEY, AGENT_ALLOWED_FROM="192.168.0.0/28,fd00::10",
                             TRUSTED_PROXIES="127.0.0.1,::1")
    assert settings.agent_allowed_from == ("192.168.0.0/28", "fd00::10")


def test_a_peer_seen_as_an_ipv4_mapped_address_still_matches_its_ipv4_entry():
    agent = AgentAccess(KEY, (BRAIN,), AGENT_ROUTES)
    headers = {"Authorization": f"Bearer {KEY}"}
    assert agent.claims(f"::ffff:{BRAIN}", headers)
    assert not agent.claims(f"::ffff:{STRANGER}", headers)


def test_every_key_the_docs_recommend_is_accepted(monkeypatch, tmp_path):
    for make in (lambda: secrets.token_urlsafe(32), lambda: secrets.token_hex(32)):
        for _ in range(2000):
            key = make()
            assert settings_with(monkeypatch, tmp_path, AGENT_KEY=key, AGENT_ALLOWED_FROM=BRAIN).agent_key == key
