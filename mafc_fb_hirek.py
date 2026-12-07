#!/usr/bin/env python3
"""MAFC szakosztályi hírek -> MAFC Facebook-oldal.

A sources.json-ban felsorolt szakosztályi honlapok RSS/Atom hírcsatornáit
figyeli, és minden új cikket linkes bejegyzésként közzétesz az MAFC
Facebook-oldalán (Graph API). Az már feldolgozott cikkeket a
state/seen.json tárolja, így semmi nem kerül ki kétszer.

Környezeti változók:
  FB_PAGE_ID   – az MAFC Facebook-oldal azonosítója
  FB_TOKEN     – oldal-hozzáférési token VAGY rendszerfelhasználói token
                 (utóbbiból a szkript futáskor kéri le az oldal tokenjét)
  DRY_RUN=1    – nem posztol, csak kiírja, mit tenne (token nélkül is ez)
  MAX_POSTS    – egy futás alatt legfeljebb ennyi poszt (alap: 3)
  MAX_AGE_DAYS – ennél régebbi cikket nem posztol (alap: 3)
  QUIET_HOURS  – ekkor nem posztol, pl. "22-7" (alap), budapesti idő
"""
from __future__ import annotations

import email.utils
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
SOURCES_FILE = ROOT / "sources.json"
STATE_FILE = ROOT / "state" / "seen.json"
GRAPH = "https://graph.facebook.com/v25.0"
TZ = ZoneInfo("Europe/Budapest")
UA = "Mozilla/5.0 (compatible; MAFC-hirek-bot/1.0; +https://mafc.hu)"
KEEP_IDS = 300  # forrásonként ennyi azonosítót őrzünk meg

ATOM = "{http://www.w3.org/2005/Atom}"


# ---------------------------------------------------------------- feed parse
def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def _parse_date(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def clean_excerpt(raw: str, title: str = "", limit: int = 400) -> str:
    """HTML-ből rövid, tiszta bevezető."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    # WordPress-záradék: „A <cím> bejegyzés először <oldal> jelent meg.” / „The post <cím> appeared first on …”
    if title:
        t = re.escape(re.sub(r"\s+", " ", title.strip()))
        text = re.sub(rf"\s*(A\(z\)|Az|A)\s+{t}\s+bejegyzés először.*$", "", text, flags=re.S)
        text = re.sub(rf"\s*The post\s+{t}\s+appeared first on.*$", "", text, flags=re.S)
    text = re.sub(r"\s*The post\s.{0,300}?\sappeared first on.*$", "", text, flags=re.S)
    text = re.sub(r"\s*\[(…|&hellip;|\.\.\.)\]\s*$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Csak teljes mondatokat tartunk meg: a csonka (…-ra vagy ...-ra végződő) maradékot levágjuk.
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ0-9„\"])", text)
    out = ""
    for sent in sentences:
        if sent.endswith(("…", "...")) or not sent.endswith((".", "!", "?")):
            break
        if out and len(out) + 1 + len(sent) > limit:
            break
        out = f"{out} {sent}".strip()
    if out:
        return out
    # Nincs teljes mondat: szóhatáron vágunk.
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:–- ") + "…"
    return text


def parse_feed(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items: list[dict] = []
    if root.tag == f"{ATOM}feed":
        for e in root.findall(f"{ATOM}entry"):
            link = ""
            for l in e.findall(f"{ATOM}link"):
                if l.get("rel", "alternate") == "alternate":
                    link = l.get("href", "")
                    break
            items.append({
                "id": _text(e.find(f"{ATOM}id")) or link,
                "title": html.unescape(_text(e.find(f"{ATOM}title"))),
                "link": link,
                "summary": _text(e.find(f"{ATOM}summary")) or _text(e.find(f"{ATOM}content")),
                "date": _parse_date(_text(e.find(f"{ATOM}published")) or _text(e.find(f"{ATOM}updated"))),
            })
        return items
    channel = root.find("channel")
    if channel is None:
        raise ValueError("Ismeretlen hírcsatorna-formátum")
    for it in channel.findall("item"):
        link = _text(it.find("link"))
        items.append({
            "id": _text(it.find("guid")) or link,
            "title": html.unescape(_text(it.find("title"))),
            "link": link,
            "summary": _text(it.find("description")),
            "date": _parse_date(_text(it.find("pubDate"))),
        })
    return items


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


# ------------------------------------------------------------------ posting
def build_message(src: dict, item: dict) -> str:
    parts = [f"{src['emoji']} {src['name']}", "", item["title"]]
    excerpt = clean_excerpt(item["summary"], item["title"])
    if excerpt and excerpt.lower() != item["title"].lower():
        parts += ["", excerpt]
    parts += ["", "👉 A teljes cikk a linkre kattintva olvasható.", "", f"#MAFC #{src['hashtag']}"]
    return "\n".join(parts)


def graph_request(method: str, path: str, params: dict) -> dict:
    data = urllib.parse.urlencode(params).encode()
    if method == "GET":
        req = urllib.request.Request(f"{GRAPH}/{path}?{data.decode()}")
    else:
        req = urllib.request.Request(f"{GRAPH}/{path}", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise RuntimeError(f"Graph API hiba ({e.code}): {body}") from None


def resolve_page_token(page_id: str, token: str) -> str:
    """Rendszerfelhasználói/felhasználói tokenből oldal-token; ha már az, marad."""
    try:
        res = graph_request("GET", page_id, {"fields": "access_token", "access_token": token})
        if res.get("access_token"):
            return res["access_token"]
    except RuntimeError as e:
        print(f"  (oldal-token lekérése nem sikerült, a megadott tokent használom: {e})")
    return token


def in_quiet_hours(now_local: datetime, spec: str) -> bool:
    if not spec:
        return False
    start, end = (int(x) for x in spec.split("-"))
    h = now_local.hour
    return (start <= h or h < end) if start > end else (start <= h < end)


# -------------------------------------------------------------------- main
def main() -> int:
    page_id = os.environ.get("FB_PAGE_ID", "").strip()
    token = os.environ.get("FB_TOKEN", "").strip()
    preview = os.environ.get("PREVIEW") == "1"  # minden forrás legfrissebb cikkét mutatja, nem posztol
    dry_run = preview or os.environ.get("DRY_RUN") == "1" or not (page_id and token)
    max_posts = int(os.environ.get("MAX_POSTS", "3"))
    max_age = timedelta(days=float(os.environ.get("MAX_AGE_DAYS", "3")))
    quiet = os.environ.get("QUIET_HOURS", "22-7")
    force = os.environ.get("FORCE_TITLE", "").strip().lower()  # kézi próba: ezt a cikket most kiteszi

    now = datetime.now(timezone.utc)
    now_local = now.astimezone(TZ)
    sources = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    quiet_now = in_quiet_hours(now_local, quiet)

    mode = "ELŐNÉZET" if preview else ("SZÁRAZ FUTÁS" if dry_run else "éles")
    print(f"Futás: {now_local:%Y-%m-%d %H:%M} (Budapest) | {mode}"
          f"{' | csendes óra' if quiet_now else ''}")

    page_token = None
    if page_id and token and (not dry_run or preview):
        # Token ellenőrzése minden éles futás elején – hiba esetén azonnal kiderül.
        page_token = resolve_page_token(page_id, token)
        try:
            info = graph_request("GET", page_id, {"fields": "name", "access_token": page_token})
            print(f"Facebook-oldal: {info.get('name')} ({page_id}) – a token érvényes.")
        except RuntimeError as e:
            print(f"! A Facebook-token nem működik: {e}")
            return 1

    candidates: list[tuple[datetime, dict, dict]] = []
    errors = 0
    for src in sources:
        sid = src["id"]
        try:
            items = parse_feed(fetch(src["feed"]))
        except Exception as e:  # noqa: BLE001 – egy forrás hibája ne állítsa meg a többit
            errors += 1
            print(f"! {src['name']}: hírcsatorna-hiba: {e}")
            continue
        if preview:
            latest = max(items, key=lambda it: it["date"] or now) if items else None
            if latest:
                print(f"\n=== {src['name']} – legfrissebb cikk ({latest['date']:%Y-%m-%d}) ===")
                print(build_message(src, latest) + f"\n[link: {latest['link']}]")
            continue
        if force:
            for it in items:
                if force in it["title"].lower():
                    candidates.append((now, src, it))
                    print(f"- {src['name']}: kézi közzététel: {it['title']}")
            continue
        seen = state.get(sid)
        if seen is None:
            # Első alkalom: a meglévő cikkeket csak megjegyezzük, nem posztoljuk.
            state[sid] = [it["id"] for it in items][:KEEP_IDS]
            print(f"- {src['name']}: első futás, {len(items)} meglévő cikk megjegyezve.")
            continue
        seen_set = set(seen)
        new = [it for it in items if it["id"] and it["id"] not in seen_set]
        for it in new:
            if it["date"] and now - it["date"] > max_age:
                seen.insert(0, it["id"])  # túl régi – megjegyezzük, nem posztoljuk
                print(f"- {src['name']}: régi cikk kihagyva: {it['title']}")
            else:
                candidates.append((it["date"] or now, src, it))
        print(f"- {src['name']}: {len(items)} cikk, ebből új: {len(new)}")

    candidates.sort(key=lambda c: c[0])  # legrégebbi elöl
    posted = 0
    post_errors = 0
    for _, src, it in candidates:
        if not force and (quiet_now or posted >= max_posts):
            print(f"  ⏸ később: {src['name']} – {it['title']}")
            continue
        msg = build_message(src, it)
        if dry_run:
            print("  ─── PÉLDA-POSZT ───\n" + msg + f"\n  [link: {it['link']}]\n")
        else:
            try:
                res = graph_request("POST", f"{page_id}/feed",
                                    {"message": msg, "link": it["link"], "access_token": page_token})
                print(f"  ✔ közzétéve: {src['name']} – {it['title']} (id: {res.get('id')})")
            except RuntimeError as e:
                errors += 1
                post_errors += 1
                print(f"  ✘ sikertelen: {src['name']} – {it['title']}: {e}")
                continue
        state.setdefault(src["id"], [])
        if it["id"] not in state[src["id"]]:
            state[src["id"]].insert(0, it["id"])
        posted += 1

    for sid in state:
        state[sid] = state[sid][:KEEP_IDS]
    if force and posted == 0:
        print(f"! Nem találtam cikket ezzel a címmel: {force!r}")
        return 1
    if not dry_run or os.environ.get("SAVE_STATE_IN_DRY_RUN") == "1":
        STATE_FILE.parent.mkdir(exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Kész: {posted} poszt, {errors} hiba.")
    # Csak sikertelen posztolásnál jelezzen hibát (egy-egy elérhetetlen honlap nem az).
    return 1 if post_errors else 0


if __name__ == "__main__":
    sys.exit(main())
