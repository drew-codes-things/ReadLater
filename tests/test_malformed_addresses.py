import json

import pytest
from conftest import fixture_bytes

from readlater.extract import ExtractError, extract_article
from readlater.netguard import UnsafeUrlError, check_url

HTML = {"Content-Type": "text/html"}
MALFORMED = ["http://[abc", "http://example.com]/", "http://[::1", "http://exa[mple.com/"]
ARTICLE_URL = "https://workshop.example.test/posts/bird-box"


@pytest.mark.parametrize("url", MALFORMED)
def test_a_malformed_address_is_an_unsafe_address_error(url):
    with pytest.raises(UnsafeUrlError):
        check_url(url)


@pytest.mark.parametrize("url", MALFORMED)
def test_saving_a_malformed_address_is_400_with_a_reason(owner, url):
    reply = owner.post("/api/items", json={"url": url})
    assert reply.status_code == 400
    assert reply.get_json()["error"]


def test_a_redirect_to_a_malformed_address_is_refused_on_save(owner, server):
    server.add("/hop", status=302, headers={"Location": "http://[oops/"})
    reply = owner.post("/api/items", json={"url": server.url("/hop")})
    assert reply.status_code == 400
    assert reply.get_json()["error"]


def test_the_link_check_skips_a_link_that_redirects_to_a_malformed_address(library, link_checker, server):
    server.add("/alive", body=b"<p>alive</p>", headers=HTML)
    server.add("/hop", status=302, headers={"Location": "http://[oops/"})
    library.add_item(server.url("/alive?one=1"))
    hopping = library.add_item(server.url("/hop"))
    library.add_item(server.url("/alive?two=2"))
    link_checker.start("all")
    assert link_checker.wait(30)
    status = link_checker.status()
    assert status["error"] == ""
    assert status["checked"] == 3
    assert library.get_item(hopping["id"])["linkStatus"] == "error"


def test_checking_one_link_that_redirects_to_a_malformed_address_is_not_a_crash(owner, library, server):
    server.add("/hop", status=302, headers={"Location": "http://[oops/"})
    hopping = library.add_item(server.url("/hop"))
    assert owner.post(f"/api/items/{hopping['id']}/check").status_code == 200
    assert owner.post(f"/api/items/{hopping['id']}/refetch").status_code == 200


def test_a_bookmarks_import_skips_the_malformed_address_and_keeps_the_rest(owner, library):
    lines = "".join(f'<DT><A HREF="https://site.example.test/b{n}">b{n}</A>\n' for n in range(3))
    page = f'<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><p>\n{lines}<DT><A HREF="http://example.com]/">typo</A>\n</DL><p>'
    reply = owner.post_raw("/api/import", page.encode(), "text/html")
    assert reply.status_code == 200
    assert reply.get_json()["added"] == 3
    assert reply.get_json()["skipped"] == 1
    assert library.counts()["all"] == 3


def test_a_json_import_skips_the_malformed_address_and_keeps_the_rest(owner, library):
    payload = {"app": "read-later", "version": 1, "items": [{"url": "https://site.example.test/j1"}, {"url": "http://[abc"}]}
    reply = owner.post_raw("/api/import", json.dumps(payload).encode(), "application/json")
    assert reply.status_code == 200
    assert reply.get_json()["added"] == 1
    assert reply.get_json()["skipped"] == 1


def test_a_malformed_author_address_does_not_break_extraction():
    page = fixture_bytes("article.html").decode("utf-8").replace("<head>", '<head><meta name="author" content="http://[abc">', 1)
    assert extract_article(page, ARTICLE_URL).text


def test_a_malformed_base_address_is_an_extraction_error_not_a_crash():
    page = fixture_bytes("article.html").decode("utf-8").replace("<head>", '<head><base href="http://[abc/">', 1)
    with pytest.raises(ExtractError):
        extract_article(page, ARTICLE_URL)


def test_a_malformed_page_address_does_not_break_the_title_fallback():
    page = "<html><body><article><p>" + "Plenty of words to read here. " * 20 + "</p></article></body></html>"
    assert extract_article(page, "http://[abc/post").text
