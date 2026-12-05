# MAFC szakosztályi hírek → MAFC Facebook-oldal

A szakosztályi honlapok hírcsatornáit (RSS) félóránként ellenőrzi, és minden új
cikket automatikusan közzétesz a [MAFC Facebook-oldalán](https://www.facebook.com/mafcbme)
– szakosztálynévvel, címmel, rövid bevezetővel és a cikk linkjével (a Facebook a
cikk képét előnézetként mutatja).

| Szakosztály | Forrás |
|---|---|
| 🏀 MAFC Kosárlabda | mafcbasket.hu |
| 🏐 MAFC Röplabda | mafcvolley.com |
| 🏀 MAFC Martos Basketball | martos-basketball.hu |
| 🏋️ MAFC Súlyemelés | mafcsulyemeles.hu |

Új forrás felvétele: egy újabb blokk a `sources.json`-ba.

## Szabályok

- **Első futáskor** a meglévő cikkeket csak megjegyzi, nem posztolja őket.
- **Nem posztol kétszer:** a már feldolgozott cikkek a `state/seen.json`-ban vannak.
- **Csendes órák:** 22:00–7:00 között nem posztol, a cikkek reggel mennek ki.
- **Legfeljebb 3 poszt futásonként**, a többi a következő félórában.
- **3 napnál régebbi cikket nem posztol** (pl. ha egy honlap régi cikket frissít).

Ezek a workflow-ban környezeti változókkal módosíthatók (`QUIET_HOURS`, `MAX_POSTS`, `MAX_AGE_DAYS`).

## Beállítás

1. **Meta-app** – [developers.facebook.com/apps](https://developers.facebook.com/apps) → *App létrehozása* →
   „Egyéb” → típus: **Üzleti (Business)** → kapcsold az MAFC vállalkozási portfóliójához.
   Az *Alkalmazás beállításai → Alapvető* oldalon add meg az adatvédelmi szabályzat URL-jét
   (pl. a mafc.hu adatvédelmi oldala), majd kapcsold az appot **Élő (Live)** módba –
   fejlesztői módban a posztokat csak az app adminjai látnák.
2. **Rendszerfelhasználó és token** – [business.facebook.com/settings](https://business.facebook.com/settings) →
   *Felhasználók → Rendszerfelhasználók* → *Hozzáadás* (szerepkör: Admin) →
   *Eszközök hozzárendelése*: MAFC oldal, „Tartalom” jogosultsággal →
   *Új token generálása*: válaszd az appot, lejárat: **Soha**, jogosultságok:
   `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`.
3. **GitHub** – a tároló *Settings → Secrets and variables → Actions* oldalán:
   - *Secrets* → `FB_TOKEN` = a 2. lépésben kapott token
   - *Variables* → `FB_PAGE_ID` = `383490391675716` (az MAFC oldal Graph API-azonosítója)
4. **Próba** – *Actions → Szakosztályi hírek → Run workflow* („Csak próba” bejelölve).
   Ezután bejelölés nélkül egyszer futtasd: ekkor megjegyzi a meglévő cikkeket,
   és onnantól magától működik.

## Helyi futtatás

```bash
python mafc_fb_hirek.py             # token nélkül: száraz futás, csak kiírja a posztokat
python -m pytest tests              # tesztek
```
