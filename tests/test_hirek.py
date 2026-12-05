import json
import os
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mafc_fb_hirek as m  # noqa: E402

NOW = datetime.now(timezone.utc)


def rss(items):
    body = "".join(
        f"<item><title>{t}</title><link>{l}</link><guid isPermaLink='false'>{g}</guid>"
        f"<pubDate>{format_datetime(d)}</pubDate><description><![CDATA[{desc}]]></description></item>"
        for t, l, g, d, desc in items
    )
    return f"<?xml version='1.0' encoding='UTF-8'?><rss version='2.0'><channel><title>x</title>{body}</channel></rss>".encode()


WP_DESC = ("<p>Remek meccsen &#8211; 94-90-re nyertünk a BKG ellen. A párharc után "
           "köszönjük a szurkolást!</p> […] <p>A <a href='x'>NB I. B: Drámai győzelem</a> bejegyzés először "
           "<a href='y'>MAFC</a> -én jelent meg.</p>")


def test_parse_rss_and_clean():
    items = m.parse_feed(rss([("NB I. B: Dr&#225;mai győzelem", "https://a/1", "g1", NOW, WP_DESC)]))
    assert items[0]["title"] == "NB I. B: Drámai győzelem"
    ex = m.clean_excerpt(items[0]["summary"], items[0]["title"])
    assert "bejegyzés először" not in ex and "–" in ex and ex.startswith("Remek")
    assert "A párharc után" in ex
    en = m.clean_excerpt("<p>Szia.</p><p>The post <a>X Y</a> appeared first on Z.</p>", "X Y")
    assert en == "Szia."


def test_parse_atom():
    xml = b"""<feed xmlns='http://www.w3.org/2005/Atom'><entry><id>a1</id><title>Hello</title>
    <link rel='alternate' href='https://b/1'/><published>2026-12-04T20:07:43Z</published>
    <summary>Hi</summary></entry></feed>"""
    it = m.parse_feed(xml)[0]
    assert it["id"] == "a1" and it["link"] == "https://b/1" and it["date"].year == 2026


def test_excerpt_limit():
    ex = m.clean_excerpt("szó " * 200, limit=50)
    assert len(ex) <= 51 and ex.endswith("…")


def test_quiet_hours():
    tz = m.TZ
    assert m.in_quiet_hours(datetime(2026, 12, 5, 23, tzinfo=tz), "22-7")
    assert m.in_quiet_hours(datetime(2026, 12, 5, 3, tzinfo=tz), "22-7")
    assert not m.in_quiet_hours(datetime(2026, 12, 5, 12, tzinfo=tz), "22-7")
    assert not m.in_quiet_hours(datetime(2026, 12, 5, 12, tzinfo=tz), "")


def test_full_run(tmp_path, monkeypatch, capsys):
    feeds = {
        "https://f/a": rss([("Régi cikk", "https://a/old", "old", NOW - timedelta(days=1), "x")]),
    }
    monkeypatch.setattr(m, "fetch", lambda url: feeds[url])
    sources = [{"id": "a", "name": "MAFC Teszt", "emoji": "🏐", "hashtag": "Teszt", "feed": "https://f/a"}]
    (tmp_path / "sources.json").write_text(json.dumps(sources))
    monkeypatch.setattr(m, "SOURCES_FILE", tmp_path / "sources.json")
    monkeypatch.setattr(m, "STATE_FILE", tmp_path / "state" / "seen.json")
    monkeypatch.setenv("FB_PAGE_ID", "123")
    monkeypatch.setenv("FB_TOKEN", "tok")
    monkeypatch.setenv("QUIET_HOURS", "")
    posts = []
    monkeypatch.setattr(m, "resolve_page_token", lambda p, t: "pagetok")
    monkeypatch.setattr(m, "graph_request", lambda meth, path, params: (posts.append(params) if meth == "POST" else None) or {"id": "1_2", "name": "MAFC"})

    # 1. futás: csak megjegyzi a meglévőt
    assert m.main() == 0 and posts == []
    # 2. futás: két új cikk + egy túl régi
    feeds["https://f/a"] = rss([
        ("Új győzelem", "https://a/new", "new", NOW - timedelta(hours=1), "<p>Szép meccs.</p>"),
        ("Újabb hír", "https://a/new2", "new2", NOW - timedelta(minutes=5), "Részletek"),
        ("Nagyon régi", "https://a/ancient", "ancient", NOW - timedelta(days=30), "x"),
        ("Régi cikk", "https://a/old", "old", NOW - timedelta(days=1), "x"),
    ])
    assert m.main() == 0
    assert [p["link"] for p in posts] == ["https://a/new", "https://a/new2"]  # időrendben
    assert posts[0]["message"].startswith("🏐 MAFC Teszt\n\nÚj győzelem\n\nSzép meccs.")
    assert posts[0]["access_token"] == "pagetok"
    # 3. futás: semmi új -> nincs duplikáció
    assert m.main() == 0 and len(posts) == 2
    seen = json.loads((tmp_path / "state" / "seen.json").read_text())["a"]
    assert {"new", "new2", "ancient", "old"} <= set(seen)


def test_max_posts_and_quiet(tmp_path, monkeypatch):
    items = [(f"H{i}", f"https://a/{i}", f"g{i}", NOW - timedelta(minutes=i), "x") for i in range(5)]
    feeds = {"https://f/a": rss([])}
    monkeypatch.setattr(m, "fetch", lambda url: feeds[url])
    (tmp_path / "sources.json").write_text(json.dumps([{"id": "a", "name": "N", "emoji": "x", "hashtag": "h", "feed": "https://f/a"}]))
    monkeypatch.setattr(m, "SOURCES_FILE", tmp_path / "sources.json")
    monkeypatch.setattr(m, "STATE_FILE", tmp_path / "state" / "seen.json")
    monkeypatch.setenv("FB_PAGE_ID", "1"); monkeypatch.setenv("FB_TOKEN", "t")
    posts = []
    monkeypatch.setattr(m, "resolve_page_token", lambda p, t: "pt")
    monkeypatch.setattr(m, "graph_request", lambda *a: (posts.append(a) if a[0] == "POST" else None) or {"id": "x", "name": "MAFC"})
    monkeypatch.setenv("QUIET_HOURS", "")
    m.main()
    feeds["https://f/a"] = rss(items)
    monkeypatch.setenv("QUIET_HOURS", "0-24")  # mindig csendes
    m.main(); assert posts == []
    monkeypatch.setenv("QUIET_HOURS", "")
    m.main(); assert len(posts) == 3          # MAX_POSTS alapértéke
    m.main(); assert len(posts) == 5          # a maradék a következő futáskor


def test_bad_token_fails(tmp_path, monkeypatch):
    (tmp_path / "sources.json").write_text("[]")
    monkeypatch.setattr(m, "SOURCES_FILE", tmp_path / "sources.json")
    monkeypatch.setattr(m, "STATE_FILE", tmp_path / "state" / "seen.json")
    monkeypatch.setenv("FB_PAGE_ID", "1"); monkeypatch.setenv("FB_TOKEN", "bad")
    monkeypatch.setattr(m, "resolve_page_token", lambda p, t: t)
    def boom(*a):
        raise RuntimeError("Invalid OAuth access token")
    monkeypatch.setattr(m, "graph_request", boom)
    assert m.main() == 1
