import json

import pytest

HALF_EMOJI = "caf\ud83d"
EXPECTED = "holds a character that is not valid text (a lone UTF-16 surrogate)"


def saved(owner, server):
    server.add("/page", body=b"<p>" + b"words to read " * 30 + b"</p>", headers={"Content-Type": "text/html"})
    return owner.post("/api/items", json={"url": server.url("/page")}).get_json()


@pytest.mark.parametrize("field", ["title", "tags"])
def test_saving_with_half_an_emoji_is_400(owner, server, field):
    server.add("/page", body=b"<p>" + b"words to read " * 30 + b"</p>", headers={"Content-Type": "text/html"})
    value = [HALF_EMOJI] if field == "tags" else HALF_EMOJI
    reply = owner.post("/api/items", json={"url": server.url("/page"), field: value})
    assert reply.status_code == 400
    assert EXPECTED in reply.get_json()["error"]
    assert field in reply.get_json()["error"]


@pytest.mark.parametrize("field,value", [("note", HALF_EMOJI), ("title", HALF_EMOJI), ("tags", [HALF_EMOJI])])
def test_editing_with_half_an_emoji_is_400_and_changes_nothing(owner, server, field, value):
    item = saved(owner, server)
    reply = owner.patch(f"/api/items/{item['id']}", json={field: value})
    assert reply.status_code == 400
    assert EXPECTED in reply.get_json()["error"]
    assert owner.get(f"/api/items/{item['id']}").get_json()["note"] == ""


def test_a_collection_name_with_half_an_emoji_is_400(owner):
    reply = owner.post("/api/collections", json={"name": HALF_EMOJI})
    assert reply.status_code == 400
    assert EXPECTED in reply.get_json()["error"]


def test_a_highlight_with_half_an_emoji_is_400(owner, server):
    item = saved(owner, server)
    reply = owner.post(f"/api/items/{item['id']}/highlights", json={"text": HALF_EMOJI})
    assert reply.status_code == 400


def test_the_v1_add_route_refuses_half_an_emoji(owner, server):
    server.add("/page", body=b"<p>" + b"words to read " * 30 + b"</p>", headers={"Content-Type": "text/html"})
    reply = owner.post("/api/v1/items", json={"url": server.url("/page"), "title": HALF_EMOJI})
    assert reply.status_code == 400


def test_a_json_import_with_half_an_emoji_is_400_and_imports_nothing(owner, library):
    payload = {"app": "read-later", "version": 1, "items": [{"url": "https://site.example.test/a"}, {"url": "https://site.example.test/b", "title": HALF_EMOJI}]}
    reply = owner.post_raw("/api/import", json.dumps(payload).encode(), "application/json")
    assert reply.status_code == 400
    assert EXPECTED in reply.get_json()["error"]
    assert library.counts()["all"] == 0


@pytest.mark.parametrize("depth", [500, 900, 3000])
def test_a_deeply_nested_body_is_a_400_never_a_500(owner, server, depth):
    item = saved(owner, server)
    nested = "[" * depth + "]" * depth
    reply = owner.patch(f"/api/items/{item['id']}", data='{"tags": ' + nested + "}", content_type="application/json")
    assert reply.status_code == 400
    assert reply.get_json()["error"]


def test_a_lone_surrogate_deep_inside_the_body_is_still_refused(owner, server):
    from readlater.library import LibraryError, refuse_lone_surrogates
    value = [HALF_EMOJI]
    for _ in range(400):
        value = [value]
    with pytest.raises(LibraryError):
        refuse_lone_surrogates({"tags": value}, "the request")
