#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Turkish, Kurdish, Persian, Afghan, Central Asian & Tatar Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  wikidata-turkic-iranian-places
      Resolve historical Ottoman, Persian, Central Asian & Russian Empire town renames
      across tr, ota, ku, fa, ps, uz, kk, ky, tk, tg, tt, crh, ru, en + P625 coordinates.
  ia-ottoman-persian-ca
      Search Internet Archive for Ottoman Salnames, Persian Qajar/Pahlavi chronicles,
      Russian Empire Turkestanskiy sbornik / Obzory, Tatar histories & Zoroastrian works.
  europeana-ottoman-ca
      Search Europeana v2 for Ottoman, Anatolian, Persian, Kurdish, Afghan & Tatar records.
  nara-turkic-iranian
      Search NARA Catalog v3 for Ottoman Turkish, Kurdish, Persian, Afghan & Central Asian
      consular, diplomatic & immigration/naturalization records.

Deterministic offline forensic & routing subcommands:
  convert-four-calendars
      Exact deterministic converter across Ottoman Rumi (1840-1925 with 1917 Julian/Gregorian
      shift), Iranian Solar Hijri (Shamsi/Jalali), Islamic Lunar Hijri (Qamari tabular),
      Julian Old Style, and Gregorian calendars.
  decode-naming-systems
      Decode Turkey's 1934 Soyadı Kanunu firewall, Iran's 1925 Sajl-e Ahval split-brother
      surnames (incl. Zoroastrian/Parsi & Bahá'í), Kurdish Ashirat & 4-state split, Afghan
      Pashtun Shajara/Tazkira patronymics, Kazakh Shezhire / Kyrgyz Sanzyra, Central Asian
      Russification & Volga/Crimean Tatar OMDS metrical naming patterns.
  route-group
      Deep VERIFIED vs DOCUMENTED archival playbooks across all 6 regional/ethnic groups.
"""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import sys
import time
import unicodedata
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/turkic_iranian_ca_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyTurkicIranianCentralAsianCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<[^>]+>', ' ', str(text))
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def normalize_digits(text: str) -> str:
    trans = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
    return text.translate(trans)


# =============================================================================
# Cross-Process Rate-Limited HTTP Client (1 req/s via fcntl)
# =============================================================================
class RateLimitError(Exception):
    """Raised when an upstream API persistently returns HTTP 429."""


def _acquire_rate_limit_slot() -> None:
    lock_dir = os.path.dirname(LOCK_FILE)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)
    with open(LOCK_FILE, 'a+', encoding='utf-8') as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            lf.seek(0)
            raw = lf.read().strip()
            last_ts = float(raw) if raw else 0.0
            now = time.monotonic()
            if last_ts > now:
                last_ts = 0.0
            wait = MIN_INTERVAL - (now - last_ts)
            if wait > 0:
                time.sleep(wait)
            lf.seek(0)
            lf.truncate()
            lf.write(f'{time.monotonic():.6f}')
            lf.flush()
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def rate_limited_get_json(
    url: str,
    timeout: int = 25,
    retries: int = 3,
) -> dict[str, Any] | list[Any]:
    for attempt in range(retries):
        _acquire_rate_limit_slot()
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
        }
        req = urllib_request.Request(url, headers=headers, method='GET')
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8', errors='replace'))
        except urllib_error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:600]
            except OSError:
                err_body = str(exc.reason)
            if exc.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {err_body}') from exc
            raise RuntimeError(f'HTTP {exc.code} from {url}: {err_body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


# =============================================================================
# 1. wikidata-turkic-iranian-places (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'en', 'tr', 'ota', 'ku', 'fa', 'ps', 'uz', 'kk', 'ky', 'tk', 'tg', 'tt', 'crh', 'ru', 'ar', 'de', 'fr',
)

HISTORICAL_PLACE_CONTEXT: dict[str, dict[str, str]] = {
    'izmir': {
        'historical_names': 'İzmir (إزمير) / Smyrna / Σμύρνη',
        'archival_note': (
            'Major Ottoman Aydın Vilayet port; search "Smyrna" on pre-1923 US ship manifests, '
            'British consular files, and Ottoman Salnames, and "İzmir" in Republican Turkish e-Devlet/Muhacir records.'
        ),
    },
    'smyrna': {
        'historical_names': 'Smyrna / İzmir (إزمير) / Σμύρνη',
        'archival_note': 'See İzmir; key 1922–1924 Population Exchange (Mübadele) and Ottoman port archive hub.',
    },
    'trabzon': {
        'historical_names': 'Trabzon (طربزون) / Trebizond / Τραπεζούντα',
        'archival_note': (
            'Capital of Ottoman Trabzon Vilayet (Black Sea coast); search "Trebizond" in pre-1923 US/UK consular '
            'files and "Trabzon" in Ottoman Nüfus Defterleri and 1916–1918 Russian occupation records.'
        ),
    },
    'trebizond': {
        'historical_names': 'Trebizond / Trabzon (طربزون) / Τραπεζούντα',
        'archival_note': 'See Trabzon.',
    },
    'diyarbakir': {
        'historical_names': 'Diyarbakır (دیاربکر) / Diyarbekir / Amed / Amid (آمِد)',
        'archival_note': (
            'Capital of Ottoman Diyarbekir Vilayet; Kurdish ("Amed"), Turkish ("Diyarbakır"/"Diyarbekir"), '
            'Syriac ("Omid"), and Armenian ("Dikranagerd"). Search "Diarbekir" / "Diyarbekir" in pre-1928 Ottoman/US records.'
        ),
    },
    'diyarbekir': {
        'historical_names': 'Diyarbekir / Diyarbakır / Amed / Amid',
        'archival_note': 'Official Ottoman spelling until 1937 Turkish reform; see Diyarbakır.',
    },
    'samarkand': {
        'historical_names': 'Samarqand / Samarkand (Самарқанд / سمرقند / Semerkant)',
        'archival_note': (
            'Imperial Russian Samarkand Oblast capital (1887–1924) and Uzbek SSR capital (1925–1930). '
            'Check Russian Empire Obzory, Turkestanskiy sbornik, and Uzbek Central State Archive (Tashkent).'
        ),
    },
    'samarqand': {
        'historical_names': 'Samarqand / Samarkand (Самарқанд / سمرقند)',
        'archival_note': 'See Samarkand.',
    },
    'bukhara': {
        'historical_names': 'Buxoro / Bukhara (Бухоро / بخارا / Бухара)',
        'archival_note': (
            'Emirate of Bukhara (Russian protectorate 1868–1920; Bukharan People\'s Soviet Republic 1920–1924). '
            'Distinguish "Old Bukhara" (Emirate) from "New Bukhara" (Kagan — Russian railway settlement).'
        ),
    },
    'almaty': {
        'historical_names': 'Almaty (Алматы) / Alma-Ata (1921–1993) / Verny (Верный, 1854–1921)',
        'archival_note': (
            'Search "Verny" (Верный, Semirechye Oblast) for 1854–1921 Tsarist records, '
            '"Alma-Ata" for 1921–1993 Soviet records, and "Almaty" for modern Kazakhstan.'
        ),
    },
    'verny': {
        'historical_names': 'Verny (Верный, 1854–1921) / Alma-Ata / Almaty',
        'archival_note': 'Tsarist administrative capital of Semirechye Oblast; see Almaty.',
    },
    'bishkek': {
        'historical_names': 'Bishkek (Бишкек) / Frunze (Фрунзе, 1926–1991) / Pishpek (Пишпек, 1878–1926)',
        'archival_note': (
            'Search "Pishpek" in Tsarist Semirechye Oblast uyezd rolls, "Frunze" in Soviet/WWII Pamyat Naroda '
            '& 1941–1945 evacuation lists, and "Bishkek" post-1991.'
        ),
    },
    'ashgabat': {
        'historical_names': 'Ashgabat (Aşgabat / Ашхабад) / Poltoratsk (Полторацк, 1919–1927) / Askhabad (1881–1919)',
        'archival_note': (
            'Search "Askhabad" / "Асхабад" for Tsarist Transcaspian Oblast records, '
            '"Poltoratsk" for early Soviet 1919–1927 files, and "Ashkhabad" / "Aşgabat" thereafter.'
        ),
    },
    'bakhchisarai': {
        'historical_names': 'Bağçasaray / Bakhchysarai / Bakhchisarai (Бахчисарай / باغچه‌سرای)',
        'archival_note': (
            'Historic Crimean Khanate capital and major Crimean Tatar cultural center; '
            'key for Taurida Governorate pre-1920 Muslim metrical books and 1944 Sürgünlük deportation origin tracing.'
        ),
    },
    'kazan': {
        'historical_names': 'Kazan (Казань / Казан / قازان)',
        'archival_note': (
            'Volga Tatar metropolis (Kazan Governorate / Tatar ASSR); check Orenburg Mohammedan Spiritual Assembly '
            '(OMDS) Islamic metrical books (1828–1917) in National Archive of the Republic of Tatarstan.'
        ),
    },
    'istanbul': {
        'historical_names': 'İstanbul (استانبول) / Konstantiniyye (قسطنطينيه) / Constantinople',
        'archival_note': (
            'Ottoman capital (Konstantiniyye / Dersaadet / Asitane on Ottoman documents until 1930); '
            'BOA (Başbakanlık / Devlet Arşivleri) houses central Nüfus, Muhacir, and Tapu registers.'
        ),
    },
    'constantinople': {
        'historical_names': 'Constantinople / Konstantiniyye / İstanbul',
        'archival_note': 'See İstanbul.',
    },
    'tehran': {
        'historical_names': 'Tehran (تهران) / Téhéran (French/AIU)',
        'archival_note': (
            'Qajar & Pahlavi capital; note French "Téhéran" spelling in pre-1940 diplomatic/AIU/passport files '
            'and 1925 Sabt-e Ahval (Register Office) centralization.'
        ),
    },
    'kabul': {
        'historical_names': 'Kabul (کابل / کابل)',
        'archival_note': 'Capital of Afghanistan; check British India Office (IOR/L/PS) & NARA diplomatic files.',
    },
    'dushanbe': {
        'historical_names': 'Dushanbe (Душанбе / دوشنبه) / Stalinabad (Сталинабад, 1929–1961) / Dyushambe',
        'archival_note': 'Search "Stalinabad" for 1929–1961 Soviet Tajik SSR records, WWII drafts, and evacuations.',
    },
    'astana': {
        'historical_names': 'Astana (Астана) / Nur-Sultan (2019–2022) / Akmola (1992–1998) / Tselinograd (1961–1992) / Akmolinsk (1830–1961)',
        'archival_note': 'Search "Akmolinsk" for Tsarist Akmolinsk Oblast and 1930s–40s Karlag/ALZHIR special settlements.',
    },
    'tashkent': {
        'historical_names': 'Toshkent / Tashkent (Ташкент / تاشکند)',
        'archival_note': 'Russian Turkestan Governor-Generalship capital (1867–1917) and Central State Archive of Uzbekistan.',
    },
    'erzurum': {
        'historical_names': 'Erzurum (أرض روم / Կարին / Karin)',
        'archival_note': 'Ottoman Eastern Anatolian provincial capital; 1877–78 and 1914–18 Muhacir displacement origin.',
    },
}


def _extract_claim_qids(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'wikibase-entityid':
            qid = dv.get('value', {}).get('id')
            if qid:
                out.append(str(qid))
    return out


def _extract_claim_monolingual(claims: dict[str, Any], prop: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'monolingualtext':
            val = dv.get('value', {})
            text = val.get('text')
            lang = val.get('language')
            if text:
                out.append({'language': str(lang or ''), 'text': str(text)})
    return out


def _extract_claim_times(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'time':
            t = dv.get('value', {}).get('time')
            if t:
                out.append(str(t).lstrip('+'))
    return out


def _extract_coord(claims: dict[str, Any]) -> dict[str, float] | None:
    for c in claims.get('P625', []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'globecoordinate':
            val = dv.get('value', {})
            lat = val.get('latitude')
            lon = val.get('longitude')
            if lat is not None and lon is not None:
                return {'latitude': float(lat), 'longitude': float(lon)}
    return None


def _pick_label(entity: dict[str, Any], langs: tuple[str, ...]) -> str | None:
    labels = entity.get('labels', {})
    for lang in langs:
        if lang in labels and labels[lang].get('value'):
            return str(labels[lang]['value'])
    for val in labels.values():
        if isinstance(val, dict) and val.get('value'):
            return str(val['value'])
    return None


def _pick_desc(entity: dict[str, Any], langs: tuple[str, ...]) -> str | None:
    descs = entity.get('descriptions', {})
    for lang in langs:
        if lang in descs and descs[lang].get('value'):
            return str(descs[lang]['value'])
    for val in descs.values():
        if isinstance(val, dict) and val.get('value'):
            return str(val['value'])
    return None


def cmd_wikidata_turkic_iranian_places(args: argparse.Namespace) -> dict[str, Any]:
    lang = (args.language or 'en').strip() or 'en'
    limit = max(1, min(15, args.limit))
    search_limit = min(25, max(limit * 3, 10))
    search_params = urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'format': 'json',
        'limit': str(search_limit),
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    search_data = rate_limited_get_json(search_url)
    hits = search_data.get('search', []) if isinstance(search_data, dict) else []
    qids = [str(h['id']) for h in hits if isinstance(h, dict) and 'id' in h]

    norm_q = strip_accents(args.query.strip()).lower()
    hist_hint = HISTORICAL_PLACE_CONTEXT.get(norm_q)

    if not qids:
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'query': args.query,
            'language': lang,
            'kind': args.kind,
            'historical_context': hist_hint,
            'query_urls': [search_url],
            'returned': 0,
            'results': [],
        }

    lang_list = '|'.join(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    ent_params = urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids[:25]),
        'languages': lang_list,
        'props': 'labels|aliases|descriptions|claims|sitelinks',
        'format': 'json',
    })
    ent_url = f'{WIKIDATA_API_URL}?{ent_params}'
    ent_data = rate_limited_get_json(ent_url)
    entities = ent_data.get('entities', {}) if isinstance(ent_data, dict) else {}

    ref_qids: set[str] = set()
    ref_props = ('P31', 'P131', 'P17', 'P485', 'P19', 'P20', 'P22', 'P25', 'P27')
    for qid in qids[:25]:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ref_props:
            ref_qids.update(_extract_claim_qids(claims, prop)[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_params = urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': f'{lang}|en|tr|ku|fa|ps|uz|kk|ky|tk|tg|tt|crh|ru',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        ref_ents = ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}
        for r_qid, r_ent in ref_ents.items():
            lbl = _pick_label(r_ent, (lang, 'en', 'tr', 'fa', 'ru', 'uz', 'kk', 'ku'))
            if lbl:
                ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict[str, str | None]]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = tuple(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    results: list[dict[str, Any]] = []
    for qid in qids:
        if len(results) >= limit:
            break
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p31 = _extract_claim_qids(claims, 'P31')
        p17 = _extract_claim_qids(claims, 'P17')
        p27 = _extract_claim_qids(claims, 'P27')
        is_human = 'Q5' in p31

        if args.kind == 'person' and not is_human:
            continue
        if args.kind == 'place' and is_human:
            continue

        labels_dict = ent.get('labels', {})
        multilingual_names = {
            lc: labels_dict[lc]['value']
            for lc in WIKIDATA_LANGS
            if lc in labels_dict and labels_dict[lc].get('value')
        }
        aliases_dict = ent.get('aliases', {})
        historical_aliases: dict[str, list[str]] = {}
        for lc in WIKIDATA_LANGS:
            vals = [a.get('value') for a in aliases_dict.get(lc, []) if a.get('value')]
            if vals:
                historical_aliases[lc] = vals[:8]

        sitelinks = ent.get('sitelinks', {})
        wiki_urls: dict[str, str] = {}
        for sk in (
            'enwiki', 'trwiki', 'kuwiki', 'fawiki', 'pswiki', 'uzwiki',
            'kkwiki', 'kywiki', 'tkwiki', 'tgwiki', 'ttwiki', 'crhwiki', 'ruwiki',
        ):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_lang = sk.replace('wiki', '')
                title_enc = urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
                wiki_urls[sk] = f'https://{wiki_lang}.wikipedia.org/wiki/{title_enc}'

        item_out: dict[str, Any] = {
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': _pick_label(ent, lang_order),
            'description': _pick_desc(ent, lang_order),
            'entity_kind': 'person' if is_human else 'place_or_concept',
            'multilingual_names': multilingual_names,
            'historical_and_local_aliases': historical_aliases,
            'native_labels_p1705': _extract_claim_monolingual(claims, 'P1705')[:8],
            'official_names_p1448': _extract_claim_monolingual(claims, 'P1448')[:8],
            'instance_of_p31': fmt_qids(p31[:6]),
            'country_p17': fmt_qids(p17[:6]),
            'admin_hierarchy_p131': fmt_qids(_extract_claim_qids(claims, 'P131')[:8]),
            'coordinates_p625': _extract_coord(claims),
            'archives_at_p485': fmt_qids(_extract_claim_qids(claims, 'P485')[:5]),
            'wikipedia_urls': wiki_urls,
        }
        if is_human:
            item_out['person_claims'] = {
                'date_of_birth_p569': _extract_claim_times(claims, 'P569')[:2],
                'place_of_birth_p19': fmt_qids(_extract_claim_qids(claims, 'P19')[:3]),
                'date_of_death_p570': _extract_claim_times(claims, 'P570')[:2],
                'place_of_death_p20': fmt_qids(_extract_claim_qids(claims, 'P20')[:3]),
                'father_p22': fmt_qids(_extract_claim_qids(claims, 'P22')[:2]),
                'mother_p25': fmt_qids(_extract_claim_qids(claims, 'P25')[:2]),
                'citizenship_p27': fmt_qids(p27[:4]),
            }
        results.append(item_out)

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
        'query': args.query,
        'language': lang,
        'kind': args.kind,
        'historical_context': hist_hint,
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# 2. ia-ottoman-persian-ca (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '(Ottoman OR Turkey OR Turkish OR Salname OR Anatolia OR Smyrna OR Trebizond OR '
        'Kurdish OR Kurdistan OR Yazidi OR Persia OR Persian OR Iran OR Qajar OR Pahlavi OR '
        'Zoroastrian OR Parsi OR Afghan OR Afghanistan OR Kabul OR Pashtun OR '
        'Turkestan OR Samarkand OR Bukhara OR Kazakh OR Kirghiz OR Kyrgyz OR Uzbek OR '
        'Turkmen OR Tajik OR Tatar OR Crimea OR Kazan OR Orenburg OR Uyghur)'
    ),
    'ottoman-salnames': (
        '(Salname OR "سالنامه" OR Ottoman OR Turkey OR Vilayet OR Anatolia OR '
        'Constantinople OR Smyrna OR Trebizond OR Muhacir OR Tanzimat)'
    ),
    'persian-qajar-pahlavi': (
        '(Persia OR Persian OR Iran OR Qajar OR Pahlavi OR Tehran OR Isfahan OR Shiraz OR Tabriz OR Mashhad)'
    ),
    'turkestan-obzory': (
        '("Turkestanskiy sbornik" OR "Туркестанский сборник" OR "Туркестанскій сборник" OR '
        'Turkestan OR Obzor OR "Обзор" OR Samarkand OR Bukhara OR Tashkent OR Fergana OR '
        'Semirechye OR Transcaspia OR "Syr-Darya" OR Kazakh OR Kirghiz OR Kyrgyz)'
    ),
    'tatar-crimea-volga': (
        '(Tatar OR Tartar OR Crimea OR Crimean OR Kazan OR Orenburg OR Ufa OR Bakhchisarai OR '
        '"Golden Horde" OR Volga OR Astrakhan OR Uyghur)'
    ),
    'zoroastrian-parsi-bahai': (
        '(Zoroastrian OR Parsi OR Parsee OR "Parsi Prakash" OR Yazd OR Kerman OR "Baha\'i" OR Bahai OR Babism)'
    ),
    'kurdish-afghan': (
        '(Kurdish OR Kurds OR Kurdistan OR Yazidi OR Yezidi OR Afghan OR Afghanistan OR '
        'Pashtun OR Pukhtun OR "Hayat-i Afghani" OR Kabul OR Kandahar OR Herat)'
    ),
}


def cmd_ia_ottoman_persian_ca(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    geo_clause = IA_SCOPE_CLAUSES[args.scope]
    low_q = user_q.lower()
    if args.scope == 'ottoman-salnames' and 'salname' in low_q:
        full_q = f'({user_q}) AND (Salname OR Ottoman OR Turkey OR Vilayet) AND mediatype:texts'
    elif args.scope == 'turkestan-obzory' and any(k in low_q for k in ('turkestan', 'obzor', 'обзор', 'туркестан')):
        full_q = f'({user_q}) AND {geo_clause} AND mediatype:texts'
    else:
        full_q = f'({user_q}) AND {geo_clause} AND mediatype:texts'

    params: list[tuple[str, str]] = [
        ('q', full_q),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'year'),
        ('fl[]', 'date'),
        ('fl[]', 'language'),
        ('fl[]', 'subject'),
        ('fl[]', 'mediatype'),
        ('rows', str(limit)),
        ('page', str(page)),
        ('output', 'json'),
    ]
    if args.sort == 'downloads':
        params.append(('sort[]', 'downloads desc'))
    elif args.sort == 'date':
        params.append(('sort[]', 'date asc'))

    url = f'{IA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    resp = raw.get('response', {}) if isinstance(raw, dict) else {}
    docs = resp.get('docs', [])

    items_out: list[dict[str, Any]] = []
    for d in docs:
        ident = d.get('identifier')
        items_out.append({
            'identifier': ident,
            'title': d.get('title'),
            'creator': d.get('creator'),
            'year': d.get('year') or d.get('date'),
            'language': d.get('language'),
            'subject': d.get('subject'),
            'details_url': f'https://archive.org/details/{ident}' if ident else None,
            'inside_text_search_url': (
                f'https://archive.org/details/{ident}?q={urllib_parse.quote(user_q)}'
                if ident else None
            ),
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'query': args.query,
        'scope': args.scope,
        'sort': args.sort,
        'page': page,
        'query_url': url,
        'num_found': resp.get('numFound'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 3. europeana-ottoman-ca (Europeana Search API v2)
# =============================================================================
EUROPEANA_GROUP_CLAUSES: dict[str, str] = {
    'all': (
        '(Ottoman OR Turkey OR Turkish OR Anatolia OR Kurdish OR Kurdistan OR '
        'Persia OR Persian OR Iran OR Afghan OR Afghanistan OR Turkestan OR '
        'Samarkand OR Bukhara OR Kazakh OR Tatar OR Crimea)'
    ),
    'turkish-ottoman': '(Ottoman OR Turkey OR Turkish OR Anatolia OR Constantinople OR Smyrna OR Osmani)',
    'kurdish': '(Kurdish OR Kurds OR Kurdistan OR Kurd OR Yazidi)',
    'persian-iranian': '(Persia OR Persian OR Iran OR Iranian OR Perse OR Persisch OR Qajar)',
    'afghan': '(Afghan OR Afghanistan OR Kabul OR Pashtun OR Kandahar OR Herat)',
    'central-asian': '(Turkestan OR Samarkand OR Bukhara OR Kazakh OR Kirghiz OR Uzbek OR Turkmen OR Tajik)',
    'tatar-crimean': '(Tatar OR Tartar OR Crimea OR Crimean OR Kazan OR Bakhchisarai OR "Golden Horde")',
}


def cmd_europeana_ottoman_ca(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    group_clause = EUROPEANA_GROUP_CLAUSES[args.group]

    low_q = user_q.lower()
    group_terms = (
        'ottoman', 'turk', 'anatol', 'smyrna', 'kurd', 'persia', 'iran', 'qajar',
        'afghan', 'kabul', 'turkestan', 'samarkand', 'bukhara', 'kazakh', 'kyrgyz',
        'uzbek', 'tatar', 'crimea', 'kazan', 'bakhchisarai',
    )
    if args.group == 'all' and any(t in low_q for t in group_terms):
        final_q = user_q
    else:
        final_q = f'({user_q}) AND {group_clause}'

    params: list[tuple[str, str]] = [
        ('wskey', 'api2demo'),
        ('query', final_q),
        ('rows', str(limit)),
        ('profile', 'standard'),
    ]
    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Europeana: {type(raw)}')

    items_out: list[dict[str, Any]] = []
    for it in raw.get('items', []):
        title_val = it.get('title')
        desc_val = it.get('dcDescription')
        shown_at = it.get('edmIsShownAt')
        items_out.append({
            'id': it.get('id'),
            'title': title_val[0] if isinstance(title_val, list) and title_val else title_val,
            'country': it.get('country'),
            'data_provider': it.get('dataProvider'),
            'provider': it.get('provider'),
            'creator': it.get('dcCreator'),
            'year': it.get('year'),
            'type': it.get('type'),
            'language': it.get('dcLanguage') or it.get('language'),
            'description': desc_val[0] if isinstance(desc_val, list) and desc_val else desc_val,
            'europeana_url': it.get('guid'),
            'source_record_url': shown_at[0] if isinstance(shown_at, list) and shown_at else shown_at,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Europeana Search API v2 (wskey=api2demo)',
        'query': args.query,
        'group': args.group,
        'media_type': args.media_type,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 4. nara-turkic-iranian (NARA Catalog v3)
# =============================================================================
NARA_SCOPE_PRESETS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Ottoman Turkish, Kurdish, Persian, Afghan & Central Asian records across NARA',
        'query_suffix': '(Turkey OR Ottoman OR Kurdish OR Persia OR Iran OR Afghanistan OR Turkestan OR Tatar)',
        'default_rg': '',
    },
    'ottoman-consular': {
        'label': 'US State Department Ottoman & Turkish consular files (Constantinople, Smyrna, Trebizond, Mersin, Adana, Ankara)',
        'query_suffix': '(Turkey OR Ottoman OR Constantinople OR Smyrna OR Trebizond OR Ankara)',
        'default_rg': '59',
    },
    'persian-iranian': {
        'label': 'US State Department & Foreign Service Iran / Persia consular & diplomatic records',
        'query_suffix': '(Persia OR Iran OR Tehran OR Tabriz OR Shiraz)',
        'default_rg': '59',
    },
    'afghan-central-asian': {
        'label': 'US diplomatic, OSS/intelligence & consular files on Afghanistan, Turkestan, Kazakh, Uzbek & Tatar regions',
        'query_suffix': '(Afghanistan OR Kabul OR Turkestan OR "Central Asia" OR Samarkand OR Tashkent OR Tatar OR Uyghur)',
        'default_rg': '',
    },
    'immigration-naturalization': {
        'label': 'US INS ship manifests, border crossings & naturalization records (RG 85)',
        'query_suffix': '(Turkey OR Ottoman OR Turkish OR Persian OR Iranian OR Afghan OR Kurdish OR Tatar)',
        'default_rg': '85',
    },
    'kurdish-near-east': {
        'label': 'US diplomatic & relief files mentioning Kurds, Kurdistan, Yazidis & Mosul/Diyarbakir/Sulaymaniyah',
        'query_suffix': '(Kurdish OR Kurds OR Kurdistan OR Yazidi OR Diyarbekir OR Mosul)',
        'default_rg': '59',
    },
}


def cmd_nara_turkic_iranian(args: argparse.Namespace) -> dict[str, Any]:
    scope = (args.scope or 'all').strip().lower()
    preset = NARA_SCOPE_PRESETS[scope]
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)

    params: dict[str, str] = {
        'limit': str(limit),
        'page': str(page),
    }
    raw_query = (args.query or '').strip()
    if args.naid:
        params['naId_is'] = str(args.naid).strip()
    elif raw_query:
        suffix = preset['query_suffix']
        if scope == 'all':
            low = raw_query.lower()
            markers = (
                'turkey', 'turkish', 'ottoman', 'kurd', 'persia', 'iran', 'afghan',
                'kabul', 'turkestan', 'samarkand', 'bukhara', 'tashkent', 'kazakh',
                'uzbek', 'tatar', 'uyghur', 'smyrna', 'trabzon', 'trebizond',
            )
            params['q'] = raw_query if any(m in low for m in markers) else f'{raw_query} {suffix}'
        elif suffix.strip('"').lower() not in raw_query.lower():
            params['q'] = f'{raw_query} {suffix}'
        else:
            params['q'] = raw_query
    else:
        raise ValueError('Provide --query (or --naid) for nara-turkic-iranian')

    rg = (args.record_group if args.record_group is not None else preset['default_rg']).strip()
    if rg:
        params['recordGroupNumber'] = rg
    if args.online_only:
        params['availableOnline'] = 'true'

    url = f'{NARA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=30)
    if not isinstance(raw, dict):
        raise RuntimeError('Unexpected non-object response from NARA Catalog v3')

    hits_box = raw.get('body', {}).get('hits', {})
    total_obj = hits_box.get('total') or {}
    total_val = total_obj.get('value') if isinstance(total_obj, dict) else int(total_obj or 0)

    records: list[dict[str, Any]] = []
    for hit in (hits_box.get('hits') or [])[:limit]:
        rec = (hit.get('_source') or {}).get('record') or {}
        naid = rec.get('naId')
        ancestors = [
            {
                'naId': a.get('naId'),
                'title': a.get('title'),
                'level': a.get('levelOfDescription'),
            }
            for a in (rec.get('ancestors') or [])
        ]
        dig_objs = rec.get('digitalObjects') or []
        sample_objects = [
            {
                'objectId': obj.get('objectId'),
                'filename': obj.get('objectFilename'),
                'type': obj.get('objectType'),
                'description': obj.get('objectDescription'),
                'url': obj.get('objectUrl'),
            }
            for obj in dig_objs[:5]
        ]
        microforms = [
            {
                'publication': m.get('microformPublicationId'),
                'title': m.get('note'),
            }
            for m in (rec.get('microformPublications') or [])
        ]
        records.append({
            'naId': naid,
            'catalog_url': f'https://catalog.archives.gov/id/{naid}' if naid else None,
            'title': rec.get('title'),
            'level_of_description': rec.get('levelOfDescription'),
            'scope_note': strip_html(rec.get('scopeAndContentNote'))[:600],
            'ancestors': ancestors,
            'microform_publications': microforms,
            'digital_objects_count': len(dig_objs),
            'sample_digital_objects': sample_objects,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'US National Archives Catalog (/proxy/v3/records/search)',
        'scope': scope,
        'scope_description': preset['label'],
        'record_group_filter': rg or None,
        'query_url': url,
        'query': params.get('q'),
        'naid': args.naid,
        'total_found': total_val,
        'page': page,
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 5. convert-four-calendars (Rumi, Shamsi, Qamari, Julian, Gregorian)
# =============================================================================
JALALI_BREAKS = [
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181,
    1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178,
]

SHAMSI_MONTHS = {
    1: ('Farvardin', 'فروردین'),
    2: ('Ordibehesht', 'اردیبهشت'),
    3: ('Khordad', 'خرداد'),
    4: ('Tir', 'تیر'),
    5: ('Mordad', 'مرداد'),
    6: ('Shahrivar', 'شهریور'),
    7: ('Mehr', 'مهر'),
    8: ('Aban', 'آبان'),
    9: ('Azar', 'آذر'),
    10: ('Dey', 'دی'),
    11: ('Bahman', 'بهمن'),
    12: ('Esfand', 'اسفند'),
}

QAMARI_MONTHS = {
    1: ('Muharram', 'محرم'),
    2: ('Safar', 'صفر'),
    3: ('Rabi al-Awwal', 'ربیع‌الاول'),
    4: ('Rabi al-Thani', 'ربیع‌الثانی'),
    5: ('Jumada al-Ula', 'جمادی‌الاول'),
    6: ('Jumada al-Thani', 'جمادی‌الثانی'),
    7: ('Rajab', 'رجب'),
    8: ('Shaban', 'شعبان'),
    9: ('Ramadan', 'رمضان'),
    10: ('Shawwal', 'شوال'),
    11: ('Dhu al-Qadah', 'ذی‌القعده'),
    12: ('Dhu al-Hijjah', 'ذی‌الحجه'),
}

RUMI_MONTHS = {
    1: ('Kânunusani', 'Ocak / January (11th Ottoman fiscal month pre-1918)'),
    2: ('Şubat', 'Şubat / February (12th Ottoman fiscal month pre-1918)'),
    3: ('Mart', 'Mart / March (1st Ottoman fiscal month pre-1918)'),
    4: ('Nisan', 'Nisan / April (2nd Ottoman fiscal month pre-1918)'),
    5: ('Mayıs', 'Mayıs / May (3rd Ottoman fiscal month pre-1918)'),
    6: ('Haziran', 'Haziran / June (4th Ottoman fiscal month pre-1918)'),
    7: ('Temmuz', 'Temmuz / July (5th Ottoman fiscal month pre-1918)'),
    8: ('Ağustos', 'Ağustos / August (6th Ottoman fiscal month pre-1918)'),
    9: ('Eylül', 'Eylül / September (7th Ottoman fiscal month pre-1918)'),
    10: ('Teşrinievvel', 'Ekim / October (8th Ottoman fiscal month pre-1918)'),
    11: ('Teşrinisani', 'Kasım / November (9th Ottoman fiscal month pre-1918)'),
    12: ('Kânunuevvel', 'Aralık / December (10th Ottoman fiscal month pre-1918)'),
}

WEEKDAYS_FROM_JDN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
ISLAMIC_EPOCH_RD = 227015  # Dershowitz-Reingold RD for 1 Muharram 1 AH (622-07-16 Julian)


def _tdiv(a: int, b: int) -> int:
    return int(a / b)


def gregorian_to_jdn(y: int, m: int, d: int) -> int:
    if not (1 <= m <= 12):
        raise ValueError(f'Invalid Gregorian month: {m}')
    max_d = _gregorian_month_days(y, m)
    if not (1 <= d <= max_d):
        raise ValueError(f'Invalid Gregorian day {d} for {y:04d}-{m:02d} (max {max_d})')
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - y_adj // 100 + y_adj // 400 - 32045


def _gregorian_month_days(y: int, m: int) -> int:
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    is_leap = (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0))
    return 29 if is_leap else 28


def jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


def _julian_month_days(y: int, m: int) -> int:
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    return 29 if (y % 4 == 0) else 28


def julian_to_jdn(y: int, m: int, d: int) -> int:
    if not (1 <= m <= 12):
        raise ValueError(f'Invalid Julian month: {m}')
    max_d = _julian_month_days(y, m)
    if not (1 <= d <= max_d):
        raise ValueError(f'Invalid Julian day {d} for {y:04d}-{m:02d} (max {max_d})')
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - 32083


def jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = d - 4800 + (m // 10)
    return year, month, day


def jdn_to_rd(jdn: int) -> int:
    return jdn - 1721425


def rd_to_jdn(rd: int) -> int:
    return rd + 1721425


def _jalali_cal(jy: int) -> tuple[bool, int, int]:
    if jy < JALALI_BREAKS[0] or jy >= JALALI_BREAKS[-1]:
        raise ValueError(f'Shamsi year {jy} outside supported range ({JALALI_BREAKS[0]}..{JALALI_BREAKS[-1] - 1})')
    gy = jy + 621
    leap_j = -14
    jp = JALALI_BREAKS[0]
    jump = 0
    for jm in JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _tdiv(jump, 33) * 8 + _tdiv(jump % 33, 4)
        jp = jm
    n = jy - jp
    leap_j = leap_j + _tdiv(n, 33) * 8 + _tdiv((n % 33) + 3, 4)
    if (jump % 33) == 4 and (jump - n) == 4:
        leap_j += 1
    leap_g = _tdiv(gy, 4) - _tdiv((_tdiv(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _tdiv(jump + 4, 33) * 33
    leap = (((n + 1) % 33) - 1) % 4
    if leap == -1:
        leap = 4
    return (leap == 0), gy, march


def is_shamsi_leap(jy: int) -> bool:
    return _jalali_cal(jy)[0]


def shamsi_month_days(jy: int, jm: int) -> int:
    if 1 <= jm <= 6:
        return 31
    if 7 <= jm <= 11:
        return 30
    if jm == 12:
        return 30 if is_shamsi_leap(jy) else 29
    raise ValueError(f'Invalid Shamsi month: {jm}')


def shamsi_to_jdn(jy: int, jm: int, jd: int) -> int:
    if not (1 <= jm <= 12):
        raise ValueError(f'Invalid Shamsi month: {jm}')
    max_d = shamsi_month_days(jy, jm)
    if not (1 <= jd <= max_d):
        raise ValueError(f'Invalid Shamsi day {jd} for {jy:04d}-{jm:02d} (max {max_d})')
    _, gy, march = _jalali_cal(jy)
    return gregorian_to_jdn(gy, 3, march) + (jm - 1) * 31 - _tdiv(jm, 7) * (jm - 7) + jd - 1


def jdn_to_shamsi(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = jdn_to_gregorian(jdn)
    jy = gy - 621
    _, _, march = _jalali_cal(jy)
    jdn1f = gregorian_to_jdn(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            return jy, 1 + _tdiv(k, 31), (k % 31) + 1
        k -= 186
    else:
        jy -= 1
        k += 179
        if is_shamsi_leap(jy):
            k += 1
    return jy, 7 + _tdiv(k, 30), (k % 30) + 1


def is_qamari_leap(iy: int) -> bool:
    return ((11 * iy + 14) % 30) < 11


def qamari_month_days(iy: int, im: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Qamari month: {im}')
    if im % 2 == 1:
        return 30
    if im == 12 and is_qamari_leap(iy):
        return 30
    return 29


def qamari_to_jdn(iy: int, im: int, iday: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Qamari month: {im}')
    max_d = qamari_month_days(iy, im)
    if not (1 <= iday <= max_d):
        raise ValueError(f'Invalid Qamari day {iday} for {iy:04d}-{im:02d} (max {max_d})')
    rd = (
        iday
        + (29 * (im - 1) + im // 2)
        + (iy - 1) * 354
        + (3 + 11 * iy) // 30
        + ISLAMIC_EPOCH_RD
        - 1
    )
    return rd_to_jdn(rd)


def jdn_to_qamari(jdn: int) -> tuple[int, int, int]:
    rd = jdn_to_rd(jdn)
    iy = (30 * (rd - ISLAMIC_EPOCH_RD) + 10646) // 10631
    prior_days = rd - jdn_to_rd(qamari_to_jdn(iy, 1, 1))
    im = min(12, (11 * (prior_days + 1) + 330) // 325)
    while prior_days < (jdn_to_rd(qamari_to_jdn(iy, im, 1)) - jdn_to_rd(qamari_to_jdn(iy, 1, 1))):
        im -= 1
    iday = rd - jdn_to_rd(qamari_to_jdn(iy, im, 1)) + 1
    return iy, im, iday


# Ottoman Rumi Calendar (Takvim-i Rumi)
# Phase A (1256-03-01 to 1332-02-15 Rumi == 1840-03-01 to 1917-02-15 Julian == 1840-03-13 to 1917-02-28 Gregorian):
#   Fiscal year starts 1 Mart (month 03). Months 03..12 -> Julian year = ry + 584;
#   Months 01..02 (Kânunusani, Şubat) -> Julian year = ry + 585.
#   Days 1332-02-16 through 1332-02-28 were skipped by the Feb 1917 Takvim-i Garbi law!
# Phase B (1333-03-01 to 1333-12-31 Rumi == 1917-03-01 to 1917-12-31 Gregorian):
#   1333 Rumi had only 10 months (03..12), Gregorian day-alignment, gy = ry + 584.
# Phase C (1334-01-01 to 1341-12-31 Rumi == 1918-01-01 to 1925-12-31 Gregorian):
#   Year starts 1 Kânunusani (01-01), Gregorian day-alignment, gy = ry + 584.
RUMI_CUTOVER_JDN = gregorian_to_jdn(1917, 3, 1)  # 1333-03-01 Rumi == 1917-03-01 Gregorian


def rumi_to_jdn(ry: int, rm: int, rd_day: int) -> tuple[int, str, list[str]]:
    if not (1 <= rm <= 12):
        raise ValueError(f'Invalid Rumi month: {rm}')
    warnings: list[str] = []

    if ry < 1256:
        warnings.append(
            f'Rumi year {ry} predates the official Ottoman Rumi fiscal calendar launch (1 Mart 1256 / 13 March 1840); '
            'calculated proleptically with Julian alignment.'
        )
    if ry > 1341:
        warnings.append(
            f'Rumi year {ry} postdates Turkey\'s adoption of the Gregorian calendar on 1 Jan 1926 (after 1341-12-31 Rumi); '
            'calculated proleptically with Gregorian alignment.'
        )

    if ry <= 1332:
        jul_y = ry + 584 if rm >= 3 else ry + 585
        if ry == 1332 and rm == 2 and rd_day > 15:
            raise ValueError(
                f'Rumi date 1332-02-{rd_day:02d} does not exist historically: the Ottoman calendar reform skipped '
                '16–28 Şubat 1332 (Feb 16–28, 1917 Julian) directly from 1332-02-15 (1917-02-28 Greg) to 1333-03-01 (1917-03-01 Greg).'
            )
        jdn = julian_to_jdn(jul_y, rm, rd_day)
        regime = 'Julian day-aligned Ottoman Rumi fiscal year (pre-March 1917; Mart=month 03 start)'
        return jdn, regime, warnings

    if ry == 1333:
        if rm in (1, 2):
            raise ValueError(
                'Rumi year 1333 had no months 01–02 (Kânunusani/Şubat): '
                '1332-02-15 Rumi (1917-02-28 Greg) was followed directly by 1333-03-01 Rumi (1917-03-01 Greg), '
                'and 1333 ended on 1333-12-31 (1917-12-31 Greg).'
            )
        greg_y = 1917
        jdn = gregorian_to_jdn(greg_y, rm, rd_day)
        regime = 'Gregorian day-aligned transitional 10-month Rumi year 1333 (Mar–Dec 1917)'
        return jdn, regime, warnings

    # ry >= 1334
    greg_y = ry + 584
    jdn = gregorian_to_jdn(greg_y, rm, rd_day)
    regime = 'Gregorian day-aligned reformed Rumi year (1918–1925: Jan 1 start, Rumi + 584 = Gregorian)'
    return jdn, regime, warnings


def jdn_to_rumi(jdn: int) -> dict[str, Any]:
    gy, gm, gd = jdn_to_gregorian(jdn)
    jy, jm, jd = jdn_to_julian(jdn)

    if jdn < RUMI_CUTOVER_JDN:
        ry = jy - 584 if jm >= 3 else jy - 585
        rm, rday = jm, jd
        regime = 'Julian day-aligned Ottoman Rumi fiscal year (pre-1917-03-01 Greg)'
    elif gy == 1917:
        ry = 1333
        rm, rday = gm, gd
        regime = 'Gregorian day-aligned transitional 10-month Rumi year 1333 (Mar–Dec 1917)'
    else:
        ry = gy - 584
        rm, rday = gm, gd
        regime = 'Gregorian day-aligned reformed Rumi year (Jan 1 start, Rumi + 584 = Gregorian)'

    m_name, m_note = RUMI_MONTHS[rm]
    fiscal_order = ((rm - 3) % 12) + 1 if jdn < RUMI_CUTOVER_JDN else rm
    status_note = 'Active historical Rumi period (1840–1925)'
    if jdn < julian_to_jdn(1840, 3, 1):
        status_note = 'Proleptic (predates 1 Mart 1256 / 13 March 1840 Rumi adoption)'
    elif gy >= 1926:
        status_note = 'Proleptic (Turkey adopted Gregorian year on 1 Jan 1926 after 1341-12-31 Rumi)'

    return {
        'iso': f'{ry:04d}-{rm:02d}-{rday:02d}',
        'year': ry,
        'month': rm,
        'day': rday,
        'month_name_ottoman': m_name,
        'month_note': m_note,
        'ottoman_fiscal_month_number': fiscal_order,
        'regime': regime,
        'historical_applicability': status_note,
    }


def _parse_iso_ymd(date_str: str) -> tuple[int, int, int]:
    cleaned = normalize_digits(date_str).strip()
    m = re.fullmatch(r'(-?\d{1,4})[-/](\d{1,2})[-/](\d{1,2})', cleaned)
    if not m:
        raise ValueError(f'Expected YYYY-MM-DD (or YYYY/MM/DD) date, got: {date_str!r}')
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def cmd_convert_four_calendars(args: argparse.Namespace) -> dict[str, Any]:
    src = args.source_calendar.strip().lower()
    y, m, d = _parse_iso_ymd(args.date)
    warnings: list[str] = []

    if src == 'gregorian':
        jdn = gregorian_to_jdn(y, m, d)
    elif src == 'julian':
        jdn = julian_to_jdn(y, m, d)
    elif src == 'rumi':
        jdn, regime, r_warns = rumi_to_jdn(y, m, d)
        warnings.extend(r_warns)
    elif src == 'shamsi':
        jdn = shamsi_to_jdn(y, m, d)
    elif src == 'qamari':
        jdn = qamari_to_jdn(y, m, d)
        warnings.append(
            'Qamari (Islamic Lunar Hijri) uses the standard astronomical tabular 30-year cycle; '
            'Ottoman, Persian & Central Asian civil/mosque records based on local moon sighting may vary by ±1–2 days.'
        )
    else:
        raise ValueError(f'Unsupported calendar {src!r}')

    gy, gm, gd = jdn_to_gregorian(jdn)
    jy, jm, jd = jdn_to_julian(jdn)
    sy, sm, sd = jdn_to_shamsi(jdn)
    qy, qm, qd = jdn_to_qamari(jdn)
    rumi_info = jdn_to_rumi(jdn)
    weekday = WEEKDAYS_FROM_JDN[jdn % 7]

    return {
        'status': 'DETERMINISTIC_COMPUTED',
        'input': {'calendar': src, 'date': f'{y:04d}-{m:02d}-{d:02d}'},
        'jdn': jdn,
        'weekday': weekday,
        'gregorian': {'iso': f'{gy:04d}-{gm:02d}-{gd:02d}', 'year': gy, 'month': gm, 'day': gd},
        'julian_old_style': {'iso': f'{jy:04d}-{jm:02d}-{jd:02d}', 'year': jy, 'month': jm, 'day': jd},
        'rumi_ottoman': rumi_info,
        'shamsi_iranian_solar': {
            'iso': f'{sy:04d}-{sm:02d}-{sd:02d}',
            'year': sy,
            'month': sm,
            'day': sd,
            'month_en': SHAMSI_MONTHS[sm][0],
            'month_fa': SHAMSI_MONTHS[sm][1],
        },
        'qamari_islamic_lunar': {
            'iso': f'{qy:04d}-{qm:02d}-{qd:02d}',
            'year': qy,
            'month': qm,
            'day': qd,
            'month_en': QAMARI_MONTHS[qm][0],
            'month_ar_fa': QAMARI_MONTHS[qm][1],
        },
        'warnings': warnings,
        'genealogy_notes': [
            'Ottoman Nüfus & Turkish civil records (1840–1925) use Rumi; check whether handwritten month numbers use fiscal order (Mart=1) or calendar order (Mart=3).',
            'Iranian Shenasnameh IDs & 7Dorim graves use Solar Hijri (Shamsi) from 1925 onward; Qajar-era deeds before 1925 use Lunar Hijri (Qamari).',
            'Russian Empire Central Asia & Tatar metrical books use Julian Old Style until Jan 31 / Feb 14, 1918 alongside Lunar Hijri (Qamari) in Islamic registers.',
        ],
    }


# =============================================================================
# 6. decode-naming-systems (Deterministic Onomastics & Surname Law Firewalls)
# =============================================================================
TURKISH_STEMS: dict[str, str] = {
    'demir': 'iron / blacksmith stem (Demir, Demirci, Demiroğlu)',
    'kaya': 'rock / cliff (Kaya, Kayalı, Karakaş)',
    'yilmaz': 'dauntless / unyielding (Yılmaz — top 1934 Soyadı Kanunu adoptive surname)',
    'yildiz': 'star (Yıldız)',
    'yildirim': 'thunderbolt (Yıldırım)',
    'sahin': 'falcon (Şahin)',
    'celik': 'steel (Çelik)',
    'arslan': 'lion (Arslan / Aslan)',
    'aslan': 'lion (Aslan / Arslan)',
    'kurt': 'wolf (Kurt, Kurtoğlu)',
    'ozturk': 'pure Turk (Öztürk — classic 1934 Republican surname)',
    'turk': 'Turk / Turkish (Türkoğlu, Türkmen)',
    'aydin': 'enlightened / Aydın province (Aydın)',
    'karahan': 'black khan / Karahanid',
    'cakir': 'grey-blue eyed (Çakır, Çakıroğlu)',
    'kilic': 'sword (Kılıç, Kılıçoğlu)',
    'polat': 'steel (Polat — shared across Turkish, Kurdish & Azerbaijani)',
    'koc': 'ram / brave (Koç, Koçoğlu)',
    'ozdemir': 'pure iron (Özdemir)',
    'ciftci': 'farmer / plowman (Çiftçi)',
    'berber': 'barber (Berber, Berberoğlu)',
    'terzi': 'tailor (Terzi, Terzioğlu)',
    'kuyumcu': 'goldsmith (Kuyumcu, Kuyumcuoğlu)',
    'imam': 'imam / prayer leader (İmamoğlu)',
    'haci': 'Mecca pilgrim title (Hacıoğlu, Hacıhaliloğlu)',
    'molla': 'Islamic scholar/judge title (Mollaoğlu)',
    'kara': 'black / dark / north / great (Karabulut, Karadağ, Karaoğlu)',
}

PERSIAN_STEMS: dict[str, str] = {
    'shiraz': 'from Shiraz (Fars province — Shirazi)',
    'tehran': 'from Tehran (Tehrani)',
    'isfahan': 'from Isfahan (Isfahani / Esfahani)',
    'esfahan': 'from Isfahan (Esfahani / Isfahani)',
    'tabriz': 'from Tabriz (Azerbaijan — Tabrizi)',
    'mashhad': 'from Mashhad (Khorasan — Mashhadi)',
    'yazd': 'from Yazd (major Zoroastrian & Iranian core — Yazdi)',
    'kerman': 'from Kerman (major Zoroastrian hub — Kermani)',
    'kashan': 'from Kashan (Kashani)',
    'qazvin': 'from Qazvin (Qazvini)',
    'rasht': 'from Rasht / Gilan (Rashti)',
    'mazandaran': 'from Mazandaran (Mazandarani)',
    'mobed': 'Zoroastrian priest title (Mobed / Mobedzadeh)',
    'dastur': 'high Zoroastrian priest title (Dastur / Dastoor)',
    'behdin': 'Zoroastrian layperson ("of the Good Religion" — Behdin)',
    'irani': 'Iranian (classic Mumbai/Gujarat Parsi returnee surname distinguishing Iranian Zoroastrians from Indian Parsis)',
    'hormozd': 'from Ahura Mazda / Hormozd (Zoroastrian/Iranian given/surname stem)',
    'hakim': 'physician / scholar (Hakim, Hakimi, Hakimian)',
    'tabib': 'physician (Tabib, Tabibi, Tabibzadeh)',
    'attar': 'apothecary / perfumer (Attar, Attari, Attarzadeh)',
    'bazzaz': 'cloth merchant (Bazzaz, Bazzazi)',
    'farhang': 'culture / dictionary (Farhang, Farhangi)',
    'bahrami': 'from Bahram (common Iranian & Zoroastrian name)',
    'rostam': 'from Rostam (Shahnameh hero; common Iranian & Zoroastrian name)',
    'hossein': 'from Husayn / Hossein (Hosseini, Hosseinizadeh)',
    'mohammad': 'from Muhammad (Mohammadi, Mohammadpour)',
    'ahmad': 'from Ahmad (Ahmadi, Ahmadzadeh)',
    'reza': 'from Reza (Rezai, Rezazadeh)',
}

KURDISH_TRIBES: dict[str, str] = {
    'barzani': 'Barzani tribe (Bahdinan / Iraqi Kurdistan — Erbil/Duhok border)',
    'talabani': 'Talabani tribe (Kirkuk / Sulaymaniyah region)',
    'jaff': 'Jaff (Caf) major Kurdish confederation (Halabja, Garmiyan, Kermanshah)',
    'baban': 'Baban principality/clan (Sulaymaniyah historical dynasty)',
    'mukri': 'Mukriyan / Mahabad Kurdish confederation (Iranian Kurdistan)',
    'shikak': 'Shikak / Shekak tribe (Urmia / Salmas / Hakkari borderlands)',
    'herki': 'Herki nomadic/cross-border tribe (Iraq–Iran–Turkey tri-border)',
    'milan': 'Milan / Milli tribal confederation (Viranşehir, Urfa, Mardin, Syria)',
    'zilan': 'Zilan confederation (Ağrı, Van, Kars, Iğdır)',
    'haydaran': 'Haydaran tribe (Van / Patnos / Malazgirt)',
    'jalali': 'Jalali / Celali tribe (Doğubayazıt / Maku / Ararat)',
    'pishdar': 'Pishdar / Pshdar tribe (Qaladiza / Sulaymaniyah–Sardasht border)',
    'dizayi': 'Dizayi tribe (Erbil plain)',
    'sorani': 'Sorani / Soran region or dialect group (Erbil–Sulaymaniyah–Mahabad)',
    'badini': 'Bahdinan / Badini region (Duhok, Zakho, Amadiya)',
    'ezidi': 'Yazidi (Êzidî) ethno-religious community (Sinjar, Sheikhan, Armenia/Georgia/Germany diaspora)',
    'yazidi': 'Yazidi (Êzidî) ethno-religious community',
    'sheikh': 'Yazidi or Kurdish Sufi Sheikh caste/lineage title (endogamous in Yazidism: Shamsani, Adani, Qatani)',
    'pir': 'Yazidi Pir religious caste or Kurdish Sufi elder (endogamous — only marries within Pir caste)',
    'mir': 'Kurdish Emir / Yazidi Mir (Sheikhan princely house) or Persian/Afghan title',
}

AFGHAN_TRIBES: dict[str, str] = {
    'durrani': 'Durrani (Abdali) Pashtun confederation (Kandahar / Helmand / Herat)',
    'barakzai': 'Barakzai (Durrani Zirak sub-tribe; royal dynasty 1826–1973)',
    'popalzai': 'Popalzai (Durrani Zirak sub-tribe; Sadozai royal branch)',
    'alokozai': 'Alokozai / Alakozai (Durrani Zirak sub-tribe)',
    'achakzai': 'Achakzai (Durrani Zirak — Kandahar/Chaman border)',
    'mohammadzai': 'Mohammadzai (Barakzai ruling clan of Kabul)',
    'ghilzai': 'Ghilzai / Ghilji Pashtun confederation (Ghazni, Zabul, Paktika, Logar)',
    'hotak': 'Hotak / Hotaki (Ghilzai sub-tribe; Kandahar/Ghazni)',
    'tokhi': 'Tokhi (Ghilzai sub-tribe; Zabul)',
    'kharoti': 'Kharoti (Ghilzai sub-tribe; Paktika/Ghazni)',
    'sulaimankhel': 'Sulaimankhel (Ghilzai sub-tribe)',
    'ahmadzai': 'Ahmadzai (Ghilzai or Wazir Pashtun clan)',
    'yusufzai': 'Yusufzai (Sarbani Eastern Pashtun confederation — Swat, Mardan, Buner, Peshawar, Kunar)',
    'afridi': 'Afridi (Karlani Pashtun tribe — Khyber/Tirah)',
    'shinwari': 'Shinwari (Nangarhar / Khyber border)',
    'mohmand': 'Mohmand (Nangarhar / Peshawar border)',
    'waziri': 'Wazir / Waziri (Karlani tribe — Waziristan / Paktika border)',
    'wardak': 'Wardak (Karlani tribe — Maidan Wardak)',
    'kakar': 'Kakar (Ghurghusht Pashtun confederation — Balochistan / Kandahar)',
    'zadran': 'Zadran (Karlani tribe — Paktia / Khost / Paktika)',
    'mangal': 'Mangal (Karlani tribe — Paktia / Kurram)',
    'noorzai': 'Noorzai / Nurzai (Durrani Panjpai sub-tribe — Farah / Herat / Kandahar)',
    'hazara': 'Hazara people (Hazarajat — Bamyan, Daykundi, Ghazni; Persian-speaking; major tribal divisions like Behsud, Jaghori, Dai Zangi, Dai Kundi)',
    'tajik': 'Tajik / Farsiwan (non-tribal Persian-speaking urban/valley lineages: Herat, Kabul, Panjshir, Badakhshan, Balkh)',
    'qizilbash': 'Qizilbash (historic Persian-speaking urban Kabul/Herat military-administrative lineages)',
}

CENTRAL_ASIAN_TATAR_PATTERNS: dict[str, str] = {
    'uly': 'Kazakh patronymic suffix "-ұлы" / "-uly" ("son of", replacing Soviet "-ov/-ev" post-1991)',
    'uli': 'Kazakh patronymic suffix "-uly" ("son of")',
    'qyzy': 'Kazakh/Kyrgyz/Uzbek daughter patronymic "-қызы" / "-qyzy" / "-qizi" ("daughter of")',
    'kyzy': 'Kyrgyz/Kazakh daughter patronymic "-kyzy"',
    'qizi': 'Uzbek/Azerbaijani/Tatar daughter patronymic "-qizi"',
    'uulu': 'Kyrgyz patronymic suffix "-уулу" / "-uulu" ("son of")',
    'ogli': 'Uzbek/Turkmen/Turkic patronymic "-oʻgʻli" / "-ogly" ("son of")',
    'zoda': 'Tajik patronymic suffix "-зода" / "-zoda" ("born of", post-1991 replacement for "-ov/-ev")',
    'zade': 'Persian/Tatar/Ottoman lineage suffix "-zade" / "-zadeh" ("born of")',
    'pur': 'Tajik/Persian suffix "-пур" / "-pour" ("son of")',
    'murza': 'Tatar / Crimean Tatar / Kazakh noble title "Murza / Mirza" (often hereditary in Tsarist nobility lists)',
    'tore': 'Kazakh "Töre" (Chinggisid aristocratic lineage outside the three Zhuz)',
    'kozha': 'Kazakh/Uzbek "Kozha / Khoja" (sacred lineage claiming descent from early Islamic missionaries, outside the three Zhuz)',
    'argyn': 'Argyn (major Kazakh Middle Zhuz / Orta Zhuz tribe)',
    'naiman': 'Naiman (major Kazakh Middle Zhuz / Orta Zhuz & Kyrgyz tribe)',
    'kipchak': 'Kipchak / Qypshaq (Kazakh Middle Zhuz, Kyrgyz, Uzbek & Tatar confederation)',
    'dulat': 'Dulat (major Kazakh Elder Zhuz / Uly Zhuz tribe)',
    'alban': 'Alban (Kazakh Elder Zhuz / Uly Zhuz tribe)',
    'suan': 'Suan (Kazakh Elder Zhuz / Uly Zhuz tribe)',
    'aday': 'Aday / Adai (Kazakh Junior Zhuz / Kishi Zhuz Baiuly tribe — Mangystau/West Kazakhstan)',
    'solto': 'Solto (major Kyrgyz Ong Kanat / Right Wing tribe — Chüy valley)',
    'sarybagysh': 'Sarybagysh (major Kyrgyz Ong Kanat tribe)',
    'bugu': 'Bugu (major Kyrgyz Ong Kanat tribe — Issyk-Kul)',
    'celebi': 'Crimean Tatar / Ottoman scholarly or notable title "Çelebi"',
}


def cmd_decode_naming_systems(args: argparse.Namespace) -> dict[str, Any]:
    raw_name = args.name.strip()
    norm = strip_accents(raw_name).lower()
    tokens = [t for t in re.split(r'[\s\-]+', norm) if t]
    group = args.group.strip().lower()

    detections: list[dict[str, Any]] = []
    variants: set[str] = {raw_name}
    firewalls: list[str] = []

    def want(g: str) -> bool:
        return group == 'all' or group == g

    # 1. Turkish 1934 Soyadı Kanunu & Ottoman Lakap
    if want('turkish'):
        if norm.endswith(('oglu', 'oğlu')) or any(t.endswith(('oglu', 'oğlu')) for t in tokens):
            detections.append({
                'group': 'turkish',
                'pattern': '-oğlu / -oglu ("son of")',
                'meaning': 'Classic Ottoman family/clan lakap stem converted into a surname in 1934 (or retained from an ancestor\'s lakap).',
                'archival_note': 'In pre-1934 Ottoman Nüfus Defterleri, strip "-oğlu" and search the ancestor\'s given name + father\'s name (ibn/bin) + village/mahalle.',
            })
            stem = re.sub(r'o[gğ]lu$', '', tokens[-1])
            if stem:
                variants.update([f'{stem}oğlu', f'{stem}oglu', f'{stem}zade', stem.title()])
        if norm.endswith('zade'):
            detections.append({
                'group': 'turkish',
                'pattern': '-zade ("descendant of")',
                'meaning': 'Ottoman notable/scholarly clan marker; restricted under 1934 Surname Law Art. 3 (though some families kept variants or switched to -oğlu/-er).',
            })
        if any(t in ('haci', 'molla', 'imam', 'bey', 'aga', 'efendi', 'seyh') or t.startswith(('haci', 'molla')) for t in tokens):
            detections.append({
                'group': 'turkish',
                'pattern': 'Ottoman honorific/title prefix (Hacı, Molla, İmam, Bey, Ağa, Efendi)',
                'meaning': 'Pre-1934 registers used titles instead of surnames; Turkey\'s 1934 Soyadı Kanunu banned aristocratic titles (Bey, Paşa, Ağa) as standalone surnames.',
            })
        for stem, desc in TURKISH_STEMS.items():
            if any(stem in t for t in tokens):
                detections.append({'group': 'turkish', 'pattern': f'Stem "{stem}"', 'meaning': desc})
        firewalls.append(
            'TURKEY JUNE 21, 1934 SURNAME LAW (SOYADI KANUNU) FIREWALL: Fixed hereditary surnames did NOT exist for Muslim Turks (and many Ottoman minorities) before 1934! '
            'Pre-1934 Ottoman Nüfus Defterleri identify people by Given Name + Father\'s Name + Lakap (clan/trade nickname) + Mahalle/Village. '
            'Law No. 2525 also banned foreign/tribal endings (-yan, -of, -viç, -pulos), forcing Muhacir, Kurdish, Laz & Circassian families to pick brand-new Turkish surnames in 1934.'
        )

    # 2. Persian / Iranian 1925 Sajl-e Ahval + Zoroastrian/Parsi + Bahá'í
    if want('persian-iranian'):
        for suf, desc in (
            ('zadeh', '-zadeh / -zade ("born of / descendant of")'),
            ('zade', '-zade ("born of")'),
            ('pour', '-pour / -pur ("son of")'),
            ('pur', '-pur / -pour ("son of")'),
            ('nezhad', '-nezhad / -nejad ("lineage / race of")'),
            ('nejad', '-nejad / -nezhad ("lineage of")'),
            ('niya', '-niya / -nia ("descendant / ancestor")'),
            ('nia', '-nia / -niya ("descendant / ancestor")'),
            ('far', '-far ("glory / splendor")'),
            ('ian', '-ian / -iyan (nisba / plural belonging; also common in Persian & Armenian)'),
            ('iyan', '-iyan / -ian'),
        ):
            if any(t.endswith(suf) for t in tokens):
                detections.append({'group': 'persian-iranian', 'pattern': desc, 'meaning': 'Standard post-1925 Iranian civil-registration surname suffix (Sajl-e Ahval).'})
                base = re.sub(f'{suf}$', '', tokens[-1])
                if len(base) >= 3:
                    variants.update([f'{base}i'.title(), f'{base}ian'.title(), f'{base}zadeh'.title(), f'{base}pour'.title()])
        if any(t.endswith('i') and len(t) > 4 for t in tokens):
            detections.append({
                'group': 'persian-iranian',
                'pattern': '-i (nisba suffix: origin town, trade, or ancestor)',
                'meaning': 'Classic Iranian surname ending (e.g. Shirazi, Yazdi, Hakimi, Ahmadi). Pre-1925 ancestors often used the city nisba without it being a fixed surname.',
            })
        for stem, desc in PERSIAN_STEMS.items():
            if any(stem in t for t in tokens):
                detections.append({'group': 'persian-iranian', 'pattern': f'Stem "{stem}"', 'meaning': desc})
        if any(t in ('mirza', 'khan', 'hajji', 'haji', 'seyyed', 'seyed', 'sayyid', 'agha', 'sheikh', 'mullah', 'molla') for t in tokens):
            detections.append({
                'group': 'persian-iranian',
                'pattern': 'Qajar/Pahlavi title marker',
                'meaning': 'In Qajar Iran, "Mirza" BEFORE a name meant educated scribe/clerk; AFTER a name ("Abbas Mirza") it meant Qajar royal prince. "Seyyed" marks claimed descent from Prophet Muhammad.',
            })
        firewalls.append(
            'IRAN 1925 MANDATORY SURNAME LAW (SAJL-E AHVAL / ثبت احوال) FIREWALL: Before 1925 (1304 SH), Iranians had NO fixed hereditary surnames—only given name + father\'s name + city/trade/title. '
            'During 1925 registration, full biological brothers routinely chose completely different surnames (one picked his father\'s name, one his city, one his trade)! '
            'Always trace via Shenasnameh father/grandfather fields rather than surname alone.'
        )

    # 3. Kurdish Tribal (Ashirat) & Yazidi & 4-State Split
    if want('kurdish'):
        for stem, desc in KURDISH_TRIBES.items():
            if any(stem in t for t in tokens):
                detections.append({'group': 'kurdish', 'pattern': f'Kurdish/Yazidi tribe or caste "{stem}"', 'meaning': desc})
        if any(t.endswith(('i', 'yan', 'zade')) for t in tokens):
            detections.append({
                'group': 'kurdish',
                'pattern': 'Kurdish nisba/tribal suffix (-î / -yan / -zade)',
                'meaning': 'In Iraq/Iran/Syria, Kurdish names often preserve tribal affiliation (Ashirat) as surname; in Turkey, 1934 Soyadı Kanunu replaced tribal names with Turkish words.',
            })
        firewalls.append(
            'KURDISH 4-STATE ORTHOGRAPHY & STATELESSNESS FIREWALL: The same Kurdish clan appears in Turkish Latin (ş, ç, ğ, ı + 1934 Turkish surname), '
            'Iraqi Arabic (al-/bin + Ashirat tribe), Iranian Persian (-i/-zadeh), and Syrian registers (watch for the 1962 Al-Hasakah Census that stripped ~120,000 Kurds into stateless Ajanib/Maktoumeen categories). '
            'For Yazidis, caste (Mir, Sheikh, Pir, Murid) is strictly endogamous and governs marriage & oral Qewl lineages.'
        )

    # 4. Afghan (Pashtun Shajara, Tajik, Hazara, Uzbek)
    if want('afghan'):
        for stem, desc in AFGHAN_TRIBES.items():
            if any(stem in t for t in tokens):
                detections.append({'group': 'afghan', 'pattern': f'Afghan tribe/group "{stem}"', 'meaning': desc})
        if any(t.endswith(('zai', 'zay', 'khel', 'khail')) for t in tokens):
            detections.append({
                'group': 'afghan',
                'pattern': 'Pashtun lineage suffix (-zai = descendant of / -khel = clan sub-branch)',
                'meaning': 'Maps directly into the Pashtun Shajara (genealogical tree of Qais Abdur Rashid -> Sarbani, Bettani, Ghurghusht, Karlani).',
            })
        if any(t in ('walad', 'walade', 'ibn', 'bin', 'bint', 'khan', 'malik', 'sardar', 'mawlawi', 'qari', 'haji') for t in tokens):
            detections.append({
                'group': 'afghan',
                'pattern': 'Afghan Tazkira / patronymic connector or honorific',
                'meaning': 'Afghan Tazkira (national ID) records Name + Father\'s Name (walad-e) + Grandfather\'s Name; many Afghans adopted a tribal or arbitrary surname only upon passport issuance or emigration.',
            })
        firewalls.append(
            'AFGHAN MONONYM / NON-SURNAME TAZKIRA FIREWALL: Most pre-2000 rural Afghan records (including paper Tazkiras) do NOT have hereditary Western surnames—identity is "Given Name, son of Father (walad-e), grandson of Grandfather, District/Village". '
            'Pashtun tribal names (-zai/-khel) identify large confederations rather than immediate biological cousins.'
        )

    # 5. Central Asian & Volga/Crimean Tatar & Uyghur
    if want('central-asian-tatar'):
        if any(t.endswith(('ov', 'ova', 'ev', 'eva', 'yev', 'yeva', 'vich', 'vna', 'ow', 'owa')) for t in tokens):
            detections.append({
                'group': 'central-asian-tatar',
                'pattern': 'Soviet/Tsarist Russified patronymic surname (-ov/-ev/-ovich/-ow)',
                'meaning': 'Imposed from the ancestor\'s given name during Tsarist/Soviet 1920s–1930s passportization (e.g., Kazakh/Uzbek/Kyrgyz/Tatar/Tajik grandfather\'s name + -ov/-ev).',
            })
            base = re.sub(r'(?:evich|ovich|ovna|evna|yeva|yev|ova|ov|eva|ev|owa|ow)$', '', tokens[-1])
            if len(base) >= 3:
                variants.update([f'{base}ov'.title(), f'{base}ev'.title(), f'{base}uly'.title(), f'{base}uulu'.title(), f'{base}zoda'.title()])
        for stem, desc in CENTRAL_ASIAN_TATAR_PATTERNS.items():
            if any(stem in t for t in tokens):
                detections.append({'group': 'central-asian-tatar', 'pattern': f'Central Asian / Tatar marker "{stem}"', 'meaning': desc})
        if len(tokens) == 2 and not any(tokens[-1].endswith(s) for s in ('ov', 'ova', 'ev', 'eva', 'zade', 'oglu', 'zoda')):
            detections.append({
                'group': 'central-asian-tatar',
                'pattern': 'Possible Uyghur / pre-Russification two-part patronymic',
                'meaning': 'Modern Uyghur names use [Given Name] + [Father\'s Given Name] (NO hereditary surname), so a child\'s "last name" changes every generation!',
            })
        firewalls.append(
            'CENTRAL ASIAN & TATAR PATRILINEAL FIREWALL: (1) Kazakh Shezhire (7 generations / Zheti Ata + 3 Zhuz) and Kyrgyz Sanzyra preserve deeper patrilineal kinship than Soviet -ov/-ev surnames, which froze a grandfather\'s given name in the 1920s–30s; '
            '(2) Volga & Crimean Tatars have huge surviving 1828–1917 Islamic metrical books (Metricheskie knigi) under the Orenburg (OMDS) and Taurida Spiritual Assemblies!'
        )

    # Transliteration variants (Turkish diacritics + Cyrillic/Russian <-> Latin)
    ascii_ver = (
        raw_name.replace('ş', 's').replace('Ş', 'S')
        .replace('ç', 'c').replace('Ç', 'C')
        .replace('ğ', 'g').replace('Ğ', 'G')
        .replace('ı', 'i').replace('İ', 'I')
        .replace('ö', 'o').replace('Ö', 'O')
        .replace('ü', 'u').replace('Ü', 'U')
        .replace('ə', 'e').replace('Ə', 'E')
        .replace('қ', 'q').replace('Қ', 'Q')
        .replace('ң', 'ng').replace('ө', 'o').replace('ү', 'u')
    )
    variants.add(ascii_ver)
    variants.add(raw_name.replace('sh', 'ş').replace('ch', 'ç').replace('kh', 'h').replace('gh', 'g'))

    return {
        'status': 'DETERMINISTIC_COMPUTED',
        'input_name': raw_name,
        'group_filter': group,
        'detected_patterns': detections,
        'search_variants': sorted(v for v in variants if v),
        'critical_firewalls': firewalls,
    }


# =============================================================================
# 7. route-group (Deep VERIFIED vs DOCUMENTED Archival Playbooks)
# =============================================================================
GROUP_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'turkish-ottoman-muhacir': {
        'title': 'Turkish, Ottoman Empire & Balkan/Caucasus Muhacir Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Ottoman/Greek/Armenian/Turkish town renames (e.g. Smyrna↔İzmir, Trebizond↔Trabzon, Diyarbekir↔Diyarbakır, Selanik↔Thessaloniki).',
            'ia-ottoman-persian-ca (--scope ottoman-salnames): Search Ottoman Salname yearbooks (1847–1918) naming vilayet officials, notables & districts.',
            'nara-turkic-iranian (--scope ottoman-consular): Search US State Dept RG 59 consular dispatches and RG 85 pre-1923 Ottoman immigrant manifests.',
            'europeana-ottoman-ca (--group turkish-ottoman): Search European Ottoman archival maps, directories & consular photos.',
        ],
        'documented_archives': [
            {
                'archive': 'e-Devlet Alt-Üst Soy Bilgisi Sorgulama (turkiye.gov.tr)',
                'status': 'DOCUMENTED (Turkish Citizen / Mavi Kart Login)',
                'coverage': 'Free official pedigree chart back to the 1830s–1880s compiled from Ottoman Nüfus registers, showing pre-1934 lakap, province, kaza, mahalle/köy, and Muhacir origin notes.',
            },
            {
                'archive': 'Ottoman State Archives — BOA / Devlet Arşivleri Başkanlığı (Istanbul)',
                'status': 'DOCUMENTED (Catalog / Onsite / Researcher)',
                'coverage': '1830s–1914 Nüfus Defterleri (household registers by kaza, mahalle/village & millet), Temettuat Defterleri (1840–1845 tax/asset censuses), and Muhacirin Komisyonu refugee resettlement ledgers (1860–1924).',
            },
            {
                'archive': '1923–1924 Greek-Turkish Population Exchange (Mübadele) Tasfiye Talepnameleri',
                'status': 'DOCUMENTED (BOA Istanbul & Lozan Mübadilleri Vakfı)',
                'coverage': 'Property-liquidation claims naming exact Macedonian, Thessalian, Cretan, or Epirote origin villages of Muslim Muhacir families resettled in Anatolia.',
            },
        ],
        'key_firewalls': [
            'June 21, 1934 Surname Law (Soyadı Kanunu): NO fixed surnames before 1934; trace via lakap + father\'s name + village.',
            'Rumi Calendar (1840–1925): Add 584 to Rumi year; apply Julian alignment until Feb 15, 1917 (1332 Rumi) and Gregorian from March 1, 1917 (1333 Rumi).',
            'Nov 1, 1928 Alphabet Reform: Pre-1928 Ottoman documents are in Arabic-script Ottoman Turkish (Osmanlıca).',
        ],
    },
    'kurdish-yazidi': {
        'title': 'Kurdish (Turkey, Iraq, Iran, Syria) & Yazidi (Êzidî) Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Kurdish/Turkish/Arabic/Persian town names (Amed↔Diyarbakır, Wan↔Van, Colemêrg↔Hakkari, Silêmanî↔Sulaymaniyah, Mehabad↔Mahabad).',
            'nara-turkic-iranian (--scope kurdish-near-east): Search US consular dispatches from Diyarbekir, Harput, Baghdad, Mosul, and Tabriz.',
            'ia-ottoman-persian-ca (--scope kurdish-afghan): Search early 20th-century Kurdish tribal surveys, dictionaries & Ottoman borderland reports.',
            'europeana-ottoman-ca (--group kurdish): Search European ethnographic, missionary & diplomatic collections.',
        ],
        'documented_archives': [
            {
                'archive': 'Turkey e-Devlet Alt-Üst Soy Bilgisi & Ottoman BOA Nüfus (Bakur / Eastern Anatolia)',
                'status': 'DOCUMENTED (Citizen Login / BOA Onsite)',
                'coverage': 'Pre-1934 Kurdish tribal/village households in Diyarbakır, Van, Bitlis, Hakkari, Mardin, Urfa, and Dersim/Tunceli (watch for 1937–1938 Dersim resettlement files).',
            },
            {
                'archive': 'Iraq 1957 General Census Registers & British Mandate India Office / TNA CO 730 (Bashur)',
                'status': 'DOCUMENTED (Iraqi Civil Status / UK TNA Kew)',
                'coverage': 'The 1957 Iraqi census ("Sijil 1957") is the foundational civil proof for Erbil, Sulaymaniyah, Duhok & Kirkuk families; pre-1932 tribal lists sit in UK TNA & India Office files.',
            },
            {
                'archive': 'Iran Sabt-e Ahval (Rojhelat: Mahabad, Sanandaj, Kermanshah, Urmia) & Syria 1962 Hasakah Records',
                'status': 'DOCUMENTED (National Civil Offices / UNHCR)',
                'coverage': 'Iranian Shenasnameh post-1925; in Syria, check 1962 Hasakah Census / Ajanib & Maktoumeen stateless registries for Jazira Kurdish families.',
            },
            {
                'archive': 'Yazidi Caste & Diaspora Archives (Lalish / Sinjar / Armenia & Georgia / Germany Celle-Oldenburg)',
                'status': 'DOCUMENTED (Oral Qewl & Post-Soviet/German Files)',
                'coverage': 'Endogamous Sheikh, Pir, and Murid caste lineages; 19th-century Kars/Erivan migration into Armenia & Georgia (check 1886 Transcaucasian Family Lists!).',
            },
        ],
        'key_firewalls': [
            '4-State Orthography & Surname Split: The same clan is written in Turkish Latin (1934 forced Turkish surname), Iraqi Arabic, Iranian Persian, and Syrian Arabic.',
            'Kurdish Village Renames (Turkey): Thousands of Kurdish villages were Turkified in the 1950s–1980s (e.g. via İçişleri Bakanlığı village lists); map old-to-new names first.',
        ],
    },
    'persian-zoroastrian-bahai': {
        'title': 'Persian / Iranian, Zoroastrian (Yazd/Kerman/Parsi) & Bahá\'í Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Iranian towns and Qajar/Pahlavi variants (Urmia↔Rezaiyeh, Bandar Abbas↔Gombroon, Kermanshah↔Bakhtaran).',
            'ia-ottoman-persian-ca (--scope persian-qajar-pahlavi & --scope zoroastrian-parsi-bahai): Search Qajar/Pahlavi chronicles, "Parsi Prakash", and Yazd/Kerman Zoroastrian histories.',
            'nara-turkic-iranian (--scope persian-iranian): Search US State Dept Tehran/Tabriz/Shiraz consular files & RG 85 Iranian immigrant arrivals.',
            'europeana-ottoman-ca (--group persian-iranian): Search European Qajar photographs, travelogues & Persian manuscripts.',
        ],
        'documented_archives': [
            {
                'archive': 'Iran National Organization for Civil Registration — Sabt-e Ahval (ثبت احوال) & Shenasnameh',
                'status': 'DOCUMENTED (Iranian Civil Registry / Family Documents)',
                'coverage': 'Mandatory civil registration from 1925 (1304 SH) onward; Shenasnameh booklets list parents, birth city/village, spouse, children, and Solar Hijri (Shamsi) dates.',
            },
            {
                'archive': 'Women\'s Worlds in Qajar Iran (Harvard University Digital Archive)',
                'status': 'DOCUMENTED (Browse Portal — qajarwomen.org)',
                'coverage': 'Digitized Qajar-era marriage contracts (aqdnameh), wills, waqf deeds, family photos & letters with Arabic/Persian transcriptions.',
            },
            {
                'archive': 'Zoroastrian & Parsi Bridge (Yazd/Kerman Anjomans ↔ Bombay/Mumbai Parsi Punchayet & "Parsi Prakash")',
                'status': 'DOCUMENTED (Community Archives & Published Chronicles)',
                'coverage': '19th–20th century Iranian Zoroastrians migrating to Bombay/Karachi/Pune often adopted the surname "Irani" (vs. earlier Parsi settlers); "Parsi Prakash" chronicles vital notices.',
            },
            {
                'archive': 'Bahá\'í World Centre Archives (Haifa), US Bahá\'í National Archives & Iran Persecution Files',
                'status': 'DOCUMENTED (Institutional Inquiry / Published Annals)',
                'coverage': 'Pre-1979 Iranian Bahá\'í community registers, 19th-century Babi/Bahá\'í lineage chronicles, and post-1979 refugee resettlement records (Austria/US/Canada/Australia).',
            },
        ],
        'key_firewalls': [
            '1925 Sajl-e Ahval Split-Brother Trap: Biological brothers picked unrelated surnames in 1925.',
            'Shamsi vs Qamari Calendar Shift: Iran switched official civil calendars from Lunar Hijri (Qamari) to Solar Hijri (Shamsi) in March 1925 (Farvardin 1304 SH).',
        ],
    },
    'afghan-pashtun-hazara-tajik': {
        'title': 'Afghan (Pashtun, Tajik, Hazara, Uzbek, Turkmen) Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Afghan provinces, districts & multilingual spellings (Kabul, Kandahar, Herat, Mazar-i-Sharif, Bamyan, Ghazni).',
            'ia-ottoman-persian-ca (--scope kurdish-afghan): Search "Hayat-i Afghani", British Frontier/Gazetteer volumes & Afghan ethnographic histories.',
            'nara-turkic-iranian (--scope afghan-central-asian): Search US Kabul diplomatic/consular files & post-1979 refugee dossiers.',
            'europeana-ottoman-ca (--group afghan): Search European Afghanistan historical maps, photos & manuscripts.',
        ],
        'documented_archives': [
            {
                'archive': 'Afghan National ID — Paper & Electronic Tazkira (تذکره)',
                'status': 'DOCUMENTED (Family-Held / ACCRA / NSIA Afghanistan)',
                'coverage': 'Core identity document listing holder, father (walad-e), grandfather, province, district, village, and ethnic/tribal note — without fixed Western hereditary surnames in most pre-2000 documents.',
            },
            {
                'archive': 'British Library India Office Records — IOR/L/PS (Political & Secret) & NWFP Gazetteers',
                'status': 'DOCUMENTED (British Library London / Qatar Digital Library / Published Gazetteers)',
                'coverage': '1839–1947 Pashtun tribal genealogical tables (Shajara), Kabul diaries, Durand Line jirga rolls & Hazara/Tajik district surveys.',
            },
            {
                'archive': 'Post-1979 Refugee Corridors (UNHCR Pakistan / Iran Amayesh Cards / US-Germany-Australia Asylum Files)',
                'status': 'DOCUMENTED (Personal/Descendant Request)',
                'coverage': '1979–2021 refugee intake forms capture 3-generation patrilineal chains, Afghan birth district, and first-asylum camp dates (Peshawar, Quetta, Mashhad, Tehran).',
            },
        ],
        'key_firewalls': [
            'No Hereditary Surname Firewall: Never treat a father\'s given name or a broad Pashtun confederation name (-zai/-khel) as a unique family surname.',
            'Pashtun Shajara Caution: Oral/written tribal genealogies accurately map clan alliances back ~5–8 generations, while ancient apical links (Qais Abdur Rashid) are legendary/structural.',
        ],
    },
    'kazakh-kyrgyz-uzbek-turkmen-tajik': {
        'title': 'Kazakh, Kyrgyz, Uzbek, Turkmen & Tajik Central Asian Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Tsarist/Soviet/Post-1991 town renames (Verny↔Alma-Ata↔Almaty, Pishpek↔Frunze↔Bishkek, Askhabad↔Poltoratsk↔Ashgabat, Akmolinsk↔Tselinograd↔Astana, Stalinabad↔Dushanbe).',
            'ia-ottoman-persian-ca (--scope turkestan-obzory): Search "Turkestanskiy sbornik", Russian Empire Oblast "Obzory" & statistical yearbooks.',
            'nara-turkic-iranian (--scope afghan-central-asian): Search US diplomatic/OSS files on Turkestan, Bukhara, Samarkand & Soviet Central Asia.',
            'europeana-ottoman-ca (--group central-asian): Search European Central Asian expeditions, maps & photography.',
        ],
        'documented_archives': [
            {
                'archive': 'Kazakh Shezhire (Шежіре / 3 Zhuz / Zheti Ata) & Kyrgyz Sanzyra (Санжыра)',
                'status': 'DOCUMENTED (Lineage Books / Oral Tradition / Local Clan Portals)',
                'coverage': 'Deep patrilineal clan lineages: Kazakh Elder (Uly), Middle (Orta), Junior (Kishi) Zhuz + Tore/Kozha; Kyrgyz Ong Kanat, Sol Kanat, Ichkilik. Crucial where 1930s famine/collectivization erased civil papers.',
            },
            {
                'archive': 'Russian Empire Central Asia — Tsarist Obzory, 1897 Census & Steppe/Turkestan Archives',
                'status': 'DOCUMENTED (Central State Archives of Kazakhstan, Uzbekistan, Kyrgyzstan, Tajikistan & Turkmenistan)',
                'coverage': '1867–1917 Governorate-General of Turkestan & Steppe Governor-Generalship tax/household lists (Podvornye spiski), Islamic qadi/metrical books & Russian settler records.',
            },
            {
                'archive': '1930–1933 Asharshylyk Famine, 1937–38 Repressions & WWII Pamyat Naroda / OpenList',
                'status': 'DOCUMENTED (Online Portals & Post-Soviet State Archives)',
                'coverage': 'WWII Red Army mobilization lists (Pamyat Naroda / OBD Memorial), Stalinist repression files (OpenList / MVD archives), and Karlag/ALZHIR special-settlement records.',
            },
        ],
        'key_firewalls': [
            '1920s–1930s Soviet Surname Freezing: Grandfather\'s given name became a Russified -ov/-ev surname; check 2–3 generations earlier without -ov/-ev!',
            'Alphabet Whirlwind: Central Asian records jumped Arabic/Chagatai -> Latin (Yañalif 1928–1940) -> Cyrillic (1940–present) -> modern Latin (Uzbek/Turkmen/Kazakh transitions).',
        ],
    },
    'crimean-volga-tatar-uyghur': {
        'title': 'Crimean Tatar, Volga Tatar & Uyghur Lineages',
        'verified_live_cli_steps': [
            'wikidata-turkic-iranian-places: Resolve Crimean/Volga/Xinjiang place names (Bağçasaray↔Bakhchisarai, Kazan, Ufa, Orenburg, Simferopol↔Aqmescit, Kashgar, Ghulja/Yining).',
            'ia-ottoman-persian-ca (--scope tatar-crimea-volga): Search Crimean Khanate, Volga Tatar, Kazan/Orenburg & Turkestan/Uyghur historical books.',
            'nara-turkic-iranian (--scope all): Search US consular & diaspora files mentioning Tatars, Crimea, Kazan & Xinjiang/Uyghurs.',
            'europeana-ottoman-ca (--group tatar-crimean): Search European Tatar, Crimean & Kazan collections.',
        ],
        'documented_archives': [
            {
                'archive': 'Orenburg Mohammedan Spiritual Assembly (OMDS, Ufa, est. 1788) — Metricheskie Knigi',
                'status': 'DOCUMENTED (State Archives of Tatarstan Kazan, Bashkortostan Ufa & Orenburg)',
                'coverage': 'Massive surviving 1828–1917 Arabic-script Tatar Islamic birth, marriage (nikah), divorce, and death registers alongside Russian Empire Revizskie Skazki (1795–1858) & 1897 Census!',
            },
            {
                'archive': 'Taurida Mohammedan Spiritual Administration (Simferopol) & 1944 Crimean Tatar Sürgünlük Files',
                'status': 'DOCUMENTED (Crimean Archive / GARF / Uzbek Special-Settlement & Memorial Lists)',
                'coverage': 'Pre-1920 Crimean parish metrical books; 1860–1914 Dobruja/Anatolia emigration (look at Ottoman Muhacir lists!); May 18, 1944 Sürgünlük deportation rosters to Uzbekistan, Urals & Mari ASSR.',
            },
            {
                'archive': 'Uyghur Diaspora & Cross-Border Semirechye/Kashgar Records',
                'status': 'DOCUMENTED (Kazakhstan/Kyrgyzstan Archives & Diaspora Histories)',
                'coverage': '1881 Ili Crisis (Taranchi/Uyghur migration into Russian Semirechye/Almaty), 1950s–1962 Soviet border crossings, and modern diaspora oral lineages (watch for father\'s-name patronymic format).',
            },
        ],
        'key_firewalls': [
            'Volga Tatar OMDS Myth-Bust: Unlike many regions, Volga/Ural Tatars DO have deep surviving 19th-century Islamic metrical books (1828–1917) in Kazan/Ufa/Orenburg!',
            'Uyghur Non-Surname Firewall: Uyghur names pair [Given Name] + [Father\'s Given Name] (unless Russified in Kazakhstan/Kyrgyzstan with -ov/-ev).',
        ],
    },
}


def cmd_route_group(args: argparse.Namespace) -> dict[str, Any]:
    group = args.group.strip().lower()
    pb = GROUP_PLAYBOOKS[group]
    year_note = None
    if args.year is not None:
        y = args.year
        if group == 'turkish-ottoman-muhacir':
            if y < 1926:
                year_note = f'Year {y} falls in the Ottoman/early-Republican Rumi calendar era (1840–1925); check Ottoman script (pre-1928) and pre-1934 lakap rules.'
            elif y < 1934:
                year_note = f'Year {y} predates the June 21, 1934 Soyadı Kanunu: fixed Turkish surnames were not yet in force.'
            else:
                year_note = f'Year {y} is post-1934 Soyadı Kanunu & post-1928 Latin alphabet; modern Turkish civil surname records apply.'
        elif group == 'persian-zoroastrian-bahai':
            if y < 1925:
                year_note = f'Year {y} predates Iran\'s 1925 Sajl-e Ahval surname law and Shamsi calendar adoption; search Qamari dates & city/father patronymics.'
            else:
                year_note = f'Year {y} falls in the post-1925 Sabt-e Ahval & Solar Hijri (Shamsi) era; check Shenasnameh & watch for split-brother surnames.'
        elif group in ('kazakh-kyrgyz-uzbek-turkmen-tajik', 'crimean-volga-tatar-uyghur'):
            if y < 1918:
                year_note = f'Year {y} uses Julian Old Style in Russian Empire records (+12/+13 days vs Gregorian) alongside Islamic Qamari in OMDS/qadi books.'
            elif 1941 <= y <= 1945:
                year_note = f'Year {y} covers WWII mobilization (Pamyat Naroda) and 1944 Crimean Tatar Sürgünlük deportation to Uzbekistan/Urals.'
            elif 1930 <= y <= 1938:
                year_note = f'Year {y} covers collectivization, Kazakh Asharshylyk famine, and 1937–38 Great Terror (OpenList/MVD).'
        else:
            year_note = f'Target year {y}: cross-check Gregorian vs local Rumi/Shamsi/Qamari/Julian calendar transitions.'

    return {
        'status': 'DOCUMENTED_ROUTING_PLAYBOOK',
        'group': group,
        'title': pb['title'],
        'target_year': args.year,
        'year_specific_guidance': year_note,
        'verified_live_cli_steps': pb['verified_live_cli_steps'],
        'documented_archives': pb['documented_archives'],
        'key_firewalls': pb['key_firewalls'],
    }


# =============================================================================
# CLI Parser & Output Writer
# =============================================================================
def _emit(payload: dict[str, Any], output_path: str | None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if output_path:
        out_dir = os.path.dirname(os.path.abspath(output_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
        summary = {
            'status': payload.get('status'),
            'output_file': output_path,
            'bytes_written': len(text.encode('utf-8')) + 1,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='turkic_iranian_ca_cli.py',
        description='Turkish, Kurdish, Persian, Afghan, Central Asian & Tatar Genealogy CLI (100% stdlib).',
    )
    sub = p.add_subparsers(dest='command', required=True)

    # 1. wikidata-turkic-iranian-places
    wd = sub.add_parser('wikidata-turkic-iranian-places', help='Live Wikidata place/person resolver across 14+ regional languages')
    wd.add_argument('--query', required=True, help='Place or historical figure name')
    wd.add_argument('--language', default='en', help='Initial search language (default: en)')
    wd.add_argument('--kind', choices=['all', 'place', 'person'], default='all')
    wd.add_argument('--limit', type=int, default=5)
    wd.add_argument('--output', help='Optional JSON output path')

    # 2. ia-ottoman-persian-ca
    ia = sub.add_parser('ia-ottoman-persian-ca', help='Live Internet Archive search for Salnames, Persian, Turkestan & Tatar works')
    ia.add_argument('--query', required=True, help='Search terms')
    ia.add_argument(
        '--scope',
        choices=[
            'all', 'ottoman-salnames', 'persian-qajar-pahlavi',
            'turkestan-obzory', 'tatar-crimea-volga', 'zoroastrian-parsi-bahai', 'kurdish-afghan',
        ],
        default='all',
    )
    ia.add_argument('--sort', choices=['relevance', 'downloads', 'date'], default='relevance')
    ia.add_argument('--limit', type=int, default=15)
    ia.add_argument('--page', type=int, default=1)
    ia.add_argument('--output', help='Optional JSON output path')

    # 3. europeana-ottoman-ca
    eu = sub.add_parser('europeana-ottoman-ca', help='Live Europeana v2 search for Ottoman, Persian, Kurdish, Afghan & Tatar records')
    eu.add_argument('--query', required=True, help='Search terms')
    eu.add_argument(
        '--group',
        choices=['all', 'turkish-ottoman', 'kurdish', 'persian-iranian', 'afghan', 'central-asian', 'tatar-crimean'],
        default='all',
    )
    eu.add_argument('--media-type', choices=['ALL', 'TEXT', 'IMAGE', 'SOUND', 'VIDEO'], default='ALL')
    eu.add_argument('--limit', type=int, default=15)
    eu.add_argument('--output', help='Optional JSON output path')

    # 4. nara-turkic-iranian
    nara = sub.add_parser('nara-turkic-iranian', help='Live NARA Catalog v3 search for Ottoman, Persian, Kurdish, Afghan & Central Asian files')
    nara.add_argument('--query', default='', help='Search query (required unless --naid)')
    nara.add_argument('--naid', help='Specific NARA ID')
    nara.add_argument(
        '--scope',
        choices=[
            'all', 'ottoman-consular', 'persian-iranian',
            'afghan-central-asian', 'immigration-naturalization', 'kurdish-near-east',
        ],
        default='all',
    )
    nara.add_argument('--record-group', default=None, help='Override Record Group (e.g. 59, 85)')
    nara.add_argument('--online-only', action='store_true')
    nara.add_argument('--limit', type=int, default=15)
    nara.add_argument('--page', type=int, default=1)
    nara.add_argument('--output', help='Optional JSON output path')

    # 5. convert-four-calendars
    cal = sub.add_parser('convert-four-calendars', help='Convert dates across Ottoman Rumi, Iranian Shamsi, Islamic Qamari, Julian & Gregorian')
    cal.add_argument(
        '--from',
        dest='source_calendar',
        required=True,
        choices=['rumi', 'shamsi', 'qamari', 'julian', 'gregorian'],
    )
    cal.add_argument('--date', required=True, help='Date as YYYY-MM-DD')
    cal.add_argument('--output', help='Optional JSON output path')

    # 6. decode-naming-systems
    dec = sub.add_parser('decode-naming-systems', help='Decode 1934/1925 surname laws, Kurdish/Afghan tribes & Central Asian/Tatar patronymics')
    dec.add_argument('--name', required=True, help='Personal name, surname, or tribal name')
    dec.add_argument(
        '--group',
        choices=['turkish', 'kurdish', 'persian-iranian', 'afghan', 'central-asian-tatar', 'all'],
        default='all',
    )
    dec.add_argument('--output', help='Optional JSON output path')

    # 7. route-group
    rt = sub.add_parser('route-group', help='Get VERIFIED vs DOCUMENTED archival playbooks for 6 regional/ethnic groups')
    rt.add_argument(
        '--group',
        required=True,
        choices=[
            'turkish-ottoman-muhacir',
            'kurdish-yazidi',
            'persian-zoroastrian-bahai',
            'afghan-pashtun-hazara-tajik',
            'kazakh-kyrgyz-uzbek-turkmen-tajik',
            'crimean-volga-tatar-uyghur',
        ],
    )
    rt.add_argument('--year', type=int, default=None, help='Optional target year for era-specific notes')
    rt.add_argument('--output', help='Optional JSON output path')

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == 'wikidata-turkic-iranian-places':
            res = cmd_wikidata_turkic_iranian_places(args)
        elif args.command == 'ia-ottoman-persian-ca':
            res = cmd_ia_ottoman_persian_ca(args)
        elif args.command == 'europeana-ottoman-ca':
            res = cmd_europeana_ottoman_ca(args)
        elif args.command == 'nara-turkic-iranian':
            res = cmd_nara_turkic_iranian(args)
        elif args.command == 'convert-four-calendars':
            res = cmd_convert_four_calendars(args)
        elif args.command == 'decode-naming-systems':
            res = cmd_decode_naming_systems(args)
        elif args.command == 'route-group':
            res = cmd_route_group(args)
        else:
            parser.error(f'Unknown command: {args.command}')
            return 2
        _emit(res, getattr(args, 'output', None))
        return 0
    except RateLimitError as exc:
        print(json.dumps({'status': 'RATE_LIMITED', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'status': 'ERROR', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
