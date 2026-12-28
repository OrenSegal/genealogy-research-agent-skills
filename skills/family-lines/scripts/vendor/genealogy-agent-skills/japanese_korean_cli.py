#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Japanese, Okinawan (Uchinanchu) & Korean Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  nara-wra-internment          Search NARA Catalog v3 scoped to RG 210 War Relocation Authority
                               (WRA) Japanese-American Internment Records (1942-1946),
                               Form WRA-26 Evacuee Case Files, and Honolulu/Seattle/SF manifests
  ia-jp-kr-diaspora            Search Internet Archive for Japanese-American (Issei/Nisei/Nikkei),
                               Okinawan-Hawaiian, Peruvian/Brazilian Nikkei & Korean-American texts
  wikidata-jp-kr-places        Resolve Japanese prefectures/historic han/municipalities (Honseki)
                               and Korean Bon-gwan clan seats in ja, ko, Hanja/Kanji, ryu & en + P625 coords

Deterministic offline forensic, calendar & routing subcommands:
  convert-jp-kr-era            Exact Japanese Imperial Era (Tenpo 1830 through Reiwa) and Korean Era
                               (Dangi, Geonyang, Gwangmu, Yunghee, Provisional ROK & colonial Hoyeok) converter
  analyze-jp-okinawan-kr-name  Okinawan vs Mainland Japanese surname detector (45+ Okinawan surnames +
                               1945 Battle of Okinawa destroyed-Koseki protocol, Muko-yoshi alert) &
                               Korean Bon-gwan / Hangryeol / romanization-drift / Jokbo-forgery analyzer
  route-lineage                Deep VERIFIED vs DOCUMENTED archival playbooks across all 7 lineages:
                               mainland-japanese-koseki, okinawan-ryukyuan, nikkei-americas-hawaii,
                               korean-hojeok-jokbo, korean-adoptee-ncrc-separated,
                               koryo-saram-soviet-korean, and zainichi-korean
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
from datetime import date
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/japanese_korean_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyJapaneseOkinawanKoreanCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<[^>]+>', ' ', str(text))
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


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
# 1. nara-wra-internment (NARA Catalog v3 — RG 210 WRA & INS Manifests)
# =============================================================================
WRA_CAMPS: dict[str, dict[str, str]] = {
    'manzanar': {
        'label': 'Manzanar War Relocation Center (Inyo County, California; 1942-1945)',
        'query_term': 'Manzanar',
    },
    'tule-lake': {
        'label': 'Tule Lake War Relocation Center / Segregation Center (Modoc County, California; 1942-1946)',
        'query_term': '"Tule Lake"',
    },
    'heart-mountain': {
        'label': 'Heart Mountain War Relocation Center (Park County, Wyoming; 1942-1945)',
        'query_term': '"Heart Mountain"',
    },
    'poston': {
        'label': 'Poston / Colorado River War Relocation Center (La Paz County, Arizona; 1942-1945)',
        'query_term': 'Poston',
    },
    'rohwer': {
        'label': 'Rohwer War Relocation Center (Desha County, Arkansas; 1942-1945)',
        'query_term': 'Rohwer',
    },
    'gila-river': {
        'label': 'Gila River War Relocation Center (Pinal County, Arizona; 1942-1945)',
        'query_term': '"Gila River"',
    },
    'minidoka': {
        'label': 'Minidoka War Relocation Center (Jerome County, Idaho; 1942-1945)',
        'query_term': 'Minidoka',
    },
    'topaz': {
        'label': 'Topaz / Central Utah War Relocation Center (Millard County, Utah; 1942-1945)',
        'query_term': 'Topaz',
    },
    'jerome': {
        'label': 'Jerome War Relocation Center (Chicot/Drew Counties, Arkansas; 1942-1944)',
        'query_term': 'Jerome',
    },
    'amache': {
        'label': 'Granada / Amache War Relocation Center (Prowers County, Colorado; 1942-1945)',
        'query_term': '(Amache OR Granada)',
    },
}

NARA_SCOPE_PRESETS: dict[str, dict[str, str]] = {
    'wra-rg210': {
        'label': 'RG 210 War Relocation Authority (WRA) Japanese-American Internment Records (1942-1946)',
        'query_suffix': '("War Relocation Authority" OR Evacuee OR Relocation OR Manzanar OR "Tule Lake" OR Poston OR Minidoka OR Topaz OR "Heart Mountain" OR "Gila River" OR Rohwer OR Jerome OR Amache)',
        'default_rg': '210',
    },
    'wra-26-case-files': {
        'label': 'RG 210 Form WRA-26 Individual Evacuee Case Files, Rosters & Camp Transfers',
        'query_suffix': '("WRA-26" OR "Form 26" OR "Evacuee Case" OR "Individual" OR "Final Accountability Roster")',
        'default_rg': '210',
    },
    'manifests-honolulu-seattle-sf': {
        'label': 'RG 85 INS Honolulu, Seattle & San Francisco Ship Manifests & Exclusion/Alien Files (Japanese, Okinawan, Korean)',
        'query_suffix': '(Honolulu OR Seattle OR "San Francisco") AND (Japanese OR Korean OR Okinawa OR Ryukyu)',
        'default_rg': '85',
    },
    'all': {
        'label': 'All NARA holdings for Japanese, Okinawan & Korean genealogy (RG 210 WRA, RG 85 INS, RG 389 Enemy Alien, RG 59)',
        'query_suffix': '("War Relocation Authority" OR Manzanar OR "Tule Lake" OR Japanese OR Okinawa OR Korean)',
        'default_rg': '',
    },
}


def cmd_nara_wra_internment(args: argparse.Namespace) -> dict[str, Any]:
    scope = (args.scope or 'wra-rg210').strip().lower()
    preset = NARA_SCOPE_PRESETS[scope]
    camp_key = (args.camp or 'all').strip().lower()
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)

    params: dict[str, str] = {
        'limit': str(limit),
        'page': str(page),
    }

    raw_query = (args.query or '').strip()
    camp_term = WRA_CAMPS[camp_key]['query_term'] if camp_key != 'all' else ''

    if args.naid:
        params['naId_is'] = str(args.naid).strip()
    else:
        parts: list[str] = []
        if raw_query:
            parts.append(raw_query)
        if camp_term and camp_term.strip('"()').lower() not in raw_query.lower():
            parts.append(camp_term)
        if not parts:
            parts.append(preset['query_suffix'])
        elif scope == 'wra-26-case-files' and 'wra' not in raw_query.lower() and 'evacuee' not in raw_query.lower():
            parts.append(preset['query_suffix'])
        elif scope == 'manifests-honolulu-seattle-sf' and not any(
            city in raw_query.lower() for city in ('honolulu', 'seattle', 'san francisco')
        ):
            parts.append(preset['query_suffix'])
        params['q'] = ' '.join(parts)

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
        'camp_filter': WRA_CAMPS[camp_key]['label'] if camp_key != 'all' else 'All 10 WRA centers',
        'record_group_filter': rg or None,
        'query_url': url,
        'query': params.get('q'),
        'naid': args.naid,
        'total_found': total_val,
        'page': page,
        'returned': len(records),
        'records': records,
        'genealogical_note': (
            'RG 210 Form WRA-26 Evacuee Case Files & Final Accountability Rosters frequently record exact Japanese/Okinawan '
            'prefecture, county (gun), and village (mura / Honseki), parents names, US entry port/date, and camp transfers. '
            'Also cross-check Densho Digital Repository interactively in browser (DOCUMENTED; ddr.densho.org blocks automated HTTP bots).'
        ),
    }


# =============================================================================
# 2. ia-jp-kr-diaspora (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '(Japanese OR Issei OR Nisei OR Nikkei OR Okinawa OR Okinawan OR Uchinanchu OR '
        'Korean OR Chosun OR Joseon OR "War Relocation Authority" OR Manzanar OR "Tule Lake" OR '
        '"Heart Mountain" OR Topaz OR Poston OR Minidoka OR Honolulu OR "Kasato Maru")'
    ),
    'nikkei-us-wra': (
        '("War Relocation Authority" OR Manzanar OR "Tule Lake" OR "Heart Mountain" OR Poston OR '
        '"Gila River" OR Minidoka OR Topaz OR Rohwer OR Jerome OR Amache OR Issei OR Nisei OR Nikkei OR '
        '"Japanese American" OR "Japanese-American")'
    ),
    'okinawan-hawaiian': (
        '(Okinawa OR Okinawan OR Ryukyu OR Uchinanchu) AND '
        '(Hawaii OR Honolulu OR Oahu OR Maui OR Kauai OR Hilo OR "sugar plantation" OR '
        'Issei OR Nisei OR Nikkei OR immigrant OR immigration OR genealogy OR directory OR "Japanese in Hawaii")'
    ),
    'latin-america-nikkei': (
        '(Nikkei OR Nikkeijin OR "Kasato Maru" OR "imigracao japonesa" OR "Japanese in Peru" OR '
        '"Japanese in Brazil" OR "Peru" OR "Brazil" OR "Sao Paulo" OR "Lima" OR "Crystal City")'
    ),
    'korean-diaspora': (
        '(Korean OR Korea OR Chosun OR Joseon OR "Korean National Association" OR "Shinhan Minbo" OR '
        'Honolulu OR California OR "Syngman Rhee" OR "Ahn Chang-ho")'
    ),
}


def cmd_ia_jp_kr_diaspora(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    geo_clause = IA_SCOPE_CLAUSES[args.scope]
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
    raw = rate_limited_get_json(url, timeout=30)
    if not isinstance(raw, dict):
        raise RuntimeError('Unexpected non-object response from Internet Archive')

    resp = raw.get('response', {})
    docs = resp.get('docs') or []
    records: list[dict[str, Any]] = []
    for doc in docs[:limit]:
        ident = doc.get('identifier')
        records.append({
            'identifier': ident,
            'title': doc.get('title'),
            'creator': doc.get('creator'),
            'year': doc.get('year'),
            'date': doc.get('date'),
            'language': doc.get('language'),
            'subject': doc.get('subject')[:6] if isinstance(doc.get('subject'), list) else doc.get('subject'),
            'item_url': f'https://archive.org/details/{ident}' if ident else None,
            'metadata_url': f'https://archive.org/metadata/{ident}' if ident else None,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'scope': args.scope,
        'query_url': url,
        'full_query': full_q,
        'total_found': resp.get('numFound', 0),
        'page': page,
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 3. wikidata-jp-kr-places (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'en', 'ja', 'ko', 'ryu', 'zh-hant', 'zh-hans', 'es', 'pt', 'ru',
)

HISTORICAL_PLACE_CONTEXT: dict[str, dict[str, str]] = {
    'okinawa': {
        'native_names': '沖縄県 (Okinawa-ken) / ウチナー (Uchinā) / Ryukyu Kingdom (琉球國, until 1879)',
        'archival_note': (
            'CRITICAL 1945 LOSS WARNING: ~80-90% of Okinawa municipal koseki books were destroyed in the April-June 1945 '
            'Battle of Okinawa. Recover pre-war Honseki (son/aza) via Hawaii/Peru/Brazil Nikkei manifests, WRA-26, JICA '
            'emigration rolls, and Monchu (門中) clan records.'
        ),
    },
    'hiroshima': {
        'native_names': '広島県 (Hiroshima-ken) / Historic Aki (安芸国) & Bingo (備後国) Provinces',
        'archival_note': (
            'Top #1 prefecture of origin for pre-war Japanese emigration to Hawaii, US Mainland, Canada, and Brazil. '
            'Municipal koseki survived widely outside the Aug 6, 1945 Hiroshima city hypocenter wards (Nakajima/central wards lost).'
        ),
    },
    'yamaguchi': {
        'native_names': '山口県 (Yamaguchi-ken) / Historic Suō (周防国) & Nagato/Chōshū (長門国) Provinces',
        'archival_note': (
            'Major Kanyaku Imin (1885-1894) government-contract emigration hub to Hawaii, especially Ōshima-gun (Suō-Ōshima).'
        ),
    },
    'kumamoto': {
        'native_names': '熊本県 (Kumamoto-ken) / Historic Higo Province (肥後国)',
        'archival_note': 'Major Issei origin for Hawaii, California, and Brazilian/Peruvian Nikkei communities.',
    },
    'wakayama': {
        'native_names': '和歌山県 (Wakayama-ken) / Historic Kii/Kishū Province (紀伊国)',
        'archival_note': 'Major coastal fishing/emigration origin (Mio-mura "Amerika-mura") to Steveston BC, California, and Australia.',
    },
    'kagoshima': {
        'native_names': '鹿児島県 (Kagoshima-ken) / Historic Satsuma (薩摩国) & Ōsumi Provinces',
        'archival_note': 'Note Amami Islands northern Ryukyuan cultural/surname overlap (e.g. Tokunoshima, Okinoerabu) with Okinawa.',
    },
    'gimhae': {
        'native_names': '김해시 (Gimhae-si / 金海市) — Bon-gwan seat of Gimhae Kim (김해 김씨) & Gimhae Heo (허씨)',
        'archival_note': (
            'Single largest Korean Bon-gwan clan seat (~4.4M+ bearers of Gimhae Kim). Two Gimhae Kims belong to dozens of '
            'distinct sub-branches (Pa / 파), and late-Joseon Jokbo adoption/purchase was especially common here.'
        ),
    },
    'gyeongju': {
        'native_names': '경주시 (Gyeongju-si / 慶州市) — Silla capital; Bon-gwan seat of Gyeongju Kim, Lee/Yi, Choi, Jeong, Seok',
        'archival_note': 'Ancient Silla capital; major Bon-gwan anchor for Kim, Lee, Choi, Bae, Seol, and Son clans.',
    },
    'jeonju': {
        'native_names': '전주시 (Jeonju-si / 全州市) — Bon-gwan seat of Jeonju Yi/Lee (전주 이씨, Joseon royal clan) & Jeonju Choi',
        'archival_note': 'Joseon royal Yi clan seat (over 100 princely sub-branches / Pa). Verify branch via 1909 Minjeokbu/Jejeok.',
    },
    'andong': {
        'native_names': '안동시 (Andong-si / 安東市) — Bon-gwan seat of Old & New Andong Kim, Andong Kwon, Andong Jang',
        'archival_note': 'Major Yeongnam Yangban center; note distinction between Gu-Andong Kim (Silla line) and Sin-Andong Kim (Goryeo line).',
    },
    'miryang': {
        'native_names': '밀양시 (Miryang-si / 密陽市) — Bon-gwan seat of Miryang Park/Pak (밀양 박씨) & Miryang Son',
        'archival_note': 'Largest Park/Pak Bon-gwan (~3.1M+ bearers); requires exact Pa (sub-branch) and 1909+ Jejeok confirmation.',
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


def cmd_wikidata_jp_kr_places(args: argparse.Namespace) -> dict[str, Any]:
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
            'languages': f'{lang}|en|ja|ko|zh-hant|ryu',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        ref_ents = ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}
        for r_qid, r_ent in ref_ents.items():
            lbl = _pick_label(r_ent, (lang, 'en', 'ja', 'ko', 'zh-hant', 'ryu'))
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
        for sk in ('enwiki', 'jawiki', 'kowiki', 'zhwiki'):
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
# 4. convert-jp-kr-era (Japanese Tenpo 1830-Reiwa + Korean Dangi/Gwangmu/Yunghee)
# =============================================================================
JP_ERAS: list[dict[str, Any]] = [
    {
        'key': 'tenpo',
        'name': 'Tenpo (天保)',
        'aliases': ('tenpo', 'tempo', 'tenpō', '天保'),
        'start_year': 1830,
        'end_year': 1844,
        'start_date': '1830-12-10',
        'end_date': '1844-12-01',
        'calendar_system': 'Lunisolar (Kansei-reki / Tenpo-reki from 1844)',
        'note': 'Late Edo period; pre-Meiji lunisolar years shift ~3-6 weeks relative to Gregorian.',
    },
    {
        'key': 'koka',
        'name': 'Koka (弘化)',
        'aliases': ('koka', 'kōka', '弘化'),
        'start_year': 1844,
        'end_year': 1848,
        'start_date': '1844-12-02',
        'end_date': '1848-02-27',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Late Edo period; lunisolar date shifts ~3-6 weeks relative to Gregorian.',
    },
    {
        'key': 'kaei',
        'name': 'Kaei (嘉永)',
        'aliases': ('kaei', '嘉永'),
        'start_year': 1848,
        'end_year': 1854,
        'start_date': '1848-02-28',
        'end_date': '1854-11-26',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Perry expedition era (Kaei 6 = 1853); lunisolar calendar.',
    },
    {
        'key': 'ansei',
        'name': 'Ansei (安政)',
        'aliases': ('ansei', '安政'),
        'start_year': 1854,
        'end_year': 1860,
        'start_date': '1854-11-27',
        'end_date': '1860-03-17',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Ansei treaties & Meiji precursor era; lunisolar calendar.',
    },
    {
        'key': 'manen',
        'name': "Man'en (万延)",
        'aliases': ('manen', "man'en", '万延', '萬延'),
        'start_year': 1860,
        'end_year': 1861,
        'start_date': '1860-03-18',
        'end_date': '1861-02-18',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Short Bakumatsu era (1860-1861).',
    },
    {
        'key': 'bunkyu',
        'name': 'Bunkyu (文久)',
        'aliases': ('bunkyu', 'bunkyū', '文久'),
        'start_year': 1861,
        'end_year': 1864,
        'start_date': '1861-02-19',
        'end_date': '1864-02-19',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Bakumatsu era; first Korean/Russian Far East migration waves coincide (1863-64).',
    },
    {
        'key': 'genji',
        'name': 'Genji (元治)',
        'aliases': ('genji', '元治'),
        'start_year': 1864,
        'end_year': 1865,
        'start_date': '1864-02-20',
        'end_date': '1865-04-06',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Short Bakumatsu era (1864-1865).',
    },
    {
        'key': 'keio',
        'name': 'Keio (慶応)',
        'aliases': ('keio', 'keiō', '慶応', '慶應'),
        'start_year': 1865,
        'end_year': 1868,
        'start_date': '1865-04-07',
        'end_date': '1868-01-24',
        'calendar_system': 'Lunisolar (Tenpo-reki)',
        'note': 'Final Edo era; 1868 Gannenmono first Japanese contract laborers to Hawaii sailed in Keio 4 / Meiji 1 (1868)!',
    },
    {
        'key': 'meiji',
        'name': 'Meiji (明治)',
        'aliases': ('meiji', '明治'),
        'start_year': 1868,
        'end_year': 1912,
        'start_date': '1868-01-25',
        'end_date': '1912-07-29',
        'calendar_system': 'Lunisolar 1868-1872; Gregorian from 1873-01-01 (Meiji 6.1.1)',
        'note': (
            'Retroactively dated to 1868-01-25 (proclaimed 1868-10-23). Jinshin Koseki enacted 1872 (Meiji 5). '
            'Gregorian adoption skipped Meiji 5 Dec 3-31 -> Meiji 6 Jan 1 = 1873-01-01. Ended July 29, 1912 (Meiji 45); '
            'July 30, 1912 = Taisho 1!'
        ),
    },
    {
        'key': 'taisho',
        'name': 'Taisho (大正)',
        'aliases': ('taisho', 'taishō', '大正'),
        'start_year': 1912,
        'end_year': 1926,
        'start_date': '1912-07-30',
        'end_date': '1926-12-24',
        'calendar_system': 'Gregorian',
        'note': (
            'Taisho 1 (Gannen) = July 30 - Dec 31, 1912 (Jan 1 - July 29, 1912 was Meiji 45). '
            'Taisho 15 ended Dec 24, 1926; Dec 25, 1926 = Showa 1! Used across Japan, Okinawa, Taiwan & colonial Korea Hojeok.'
        ),
    },
    {
        'key': 'showa',
        'name': 'Showa (昭和)',
        'aliases': ('showa', 'shōwa', '昭和'),
        'start_year': 1926,
        'end_year': 1989,
        'start_date': '1926-12-25',
        'end_date': '1989-01-07',
        'calendar_system': 'Gregorian',
        'note': (
            'Showa 1 (Gannen) = ONLY Dec 25-31, 1926! Showa 17 = 1942 (WWII WRA incarceration). '
            'Showa 20 = 1945 (Battle of Okinawa & Korean liberation; colonial Hojeok ceased using Showa in late 1945). '
            'Showa 64 = Jan 1-7, 1989.'
        ),
    },
    {
        'key': 'heisei',
        'name': 'Heisei (平成)',
        'aliases': ('heisei', '平成'),
        'start_year': 1989,
        'end_year': 2019,
        'start_date': '1989-01-08',
        'end_date': '2019-04-30',
        'calendar_system': 'Gregorian',
        'note': 'Heisei 1 = Jan 8 - Dec 31, 1989; Heisei 31 = Jan 1 - Apr 30, 2019.',
    },
    {
        'key': 'reiwa',
        'name': 'Reiwa (令和)',
        'aliases': ('reiwa', '令和'),
        'start_year': 2019,
        'end_year': 2099,
        'start_date': '2019-05-01',
        'end_date': 'present',
        'calendar_system': 'Gregorian',
        'note': 'Reiwa 1 = May 1 - Dec 31, 2019.',
    },
]

KR_ERAS: list[dict[str, Any]] = [
    {
        'key': 'dangi',
        'name': 'Dangi (단기 / 檀紀 — Dangun Era)',
        'aliases': ('dangi', 'tanggi', 'dangun', '단기', '檀紀'),
        'offset': 2333,
        'start_year': 1,
        'end_year': 2099,
        'official_span': '1948-09-25 to 1961-12-31 (and widely used on gravestones, Jokbo & family documents)',
        'note': 'Dangi = Gregorian + 2333 (Gregorian = Dangi - 2333). Example: Dangi 4278 = 1945; Dangi 4283 = 1950.',
    },
    {
        'key': 'geonyang',
        'name': 'Geonyang (건양 / 建陽 — Joseon First Solar Era)',
        'aliases': ('geonyang', 'geon-yang', 'konyang', '건양', '建陽'),
        'start_year': 1896,
        'end_year': 1897,
        'start_date': '1896-01-01',
        'end_date': '1897-08-16',
        'note': 'Korea adopted the Gregorian solar calendar on Jan 1, 1896 (Geonyang 1).',
    },
    {
        'key': 'gwangmu',
        'name': 'Gwangmu (광무 / 光武 — Korean Empire)',
        'aliases': ('gwangmu', 'kwangmu', '광무', '光武'),
        'start_year': 1897,
        'end_year': 1907,
        'start_date': '1897-08-17',
        'end_date': '1907-08-02',
        'note': 'Korean Empire (Daehan Jeguk) Emperor Gojong era (Gwangmu 1 = 1897; Gwangmu 11 = 1907).',
    },
    {
        'key': 'yunghee',
        'name': 'Yunghee / Yunghui (융희 / 隆熙 — Korean Empire)',
        'aliases': ('yunghee', 'yunghui', 'yung-hui', '융희', '隆熙'),
        'start_year': 1907,
        'end_year': 1910,
        'start_date': '1907-08-03',
        'end_date': '1910-08-29',
        'note': (
            'Final Korean Empire era (Emperor Sunjong; Yunghee 1 = 1907, Yunghee 4 = 1910). '
            'The 1909 Minjeokbu (foundation of Korean Hojeok) was compiled in Yunghee 3 (1909)! '
            'From Aug 29, 1910 to Aug 15, 1945, colonial Korean Hojeok used Japanese Meiji 43 -> Taisho -> Showa 20.'
        ),
    },
    {
        'key': 'provisional-rok',
        'name': 'Daehan Minguk (대한민국 — Provisional Government of ROK Era)',
        'aliases': ('daehan-minguk', 'provisional-rok', 'minguk', '대한민국'),
        'start_year': 1919,
        'end_year': 1948,
        'start_date': '1919-04-11',
        'end_date': '1948-09-24',
        'note': 'Used in Korean independence/diaspora press (e.g., Shinhan Minbo) & 1948 transition (Minguk 1 = 1919; Minguk 30 = 1948).',
    },
]


def _parse_iso_date(y: int, m: int | None, d: int | None) -> date | None:
    if m is None or d is None:
        return None
    return date(y, m, d)


def _find_jp_era_for_exact_date(dt: date) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for spec in JP_ERAS:
        sd = date.fromisoformat(spec['start_date'])
        ed = date(2099, 12, 31) if spec['end_date'] == 'present' else date.fromisoformat(spec['end_date'])
        if sd <= dt <= ed:
            ey = dt.year - spec['start_year'] + 1
            matches.append({
                'era': spec['key'],
                'name': spec['name'],
                'era_year': ey,
                'label': f"{spec['name']} {ey}" + (' (Gannen / Year 1)' if ey == 1 else ''),
                'span': f"{spec['start_date']} to {spec['end_date']}",
                'calendar_system': spec['calendar_system'],
            })
    return matches


def cmd_convert_jp_kr_era(args: argparse.Namespace) -> dict[str, Any]:
    raw_era = strip_accents((args.era or '').strip()).lower().replace(' ', '-')
    year_val = args.year
    month = args.month
    day = args.day

    if (month is not None and day is None) or (day is not None and month is None):
        raise ValueError('Provide BOTH --month and --day together when specifying a calendar date.')

    if raw_era in ('western', 'gregorian', 'ad', 'ce'):
        wy = year_val
        exact_dt = _parse_iso_date(wy, month, day)
        jp_matches: list[dict[str, Any]] = []
        if exact_dt is not None:
            jp_matches = _find_jp_era_for_exact_date(exact_dt)
        else:
            for spec in JP_ERAS:
                if spec['start_year'] <= wy <= spec['end_year']:
                    ey = wy - spec['start_year'] + 1
                    jp_matches.append({
                        'era': spec['key'],
                        'name': spec['name'],
                        'era_year': ey,
                        'label': f"{spec['name']} {ey}" + (' (Gannen / Year 1)' if ey == 1 else ''),
                        'span': f"{spec['start_date']} to {spec['end_date']}",
                        'calendar_system': spec['calendar_system'],
                    })

        kr_matches: list[dict[str, Any]] = [
            {
                'era': 'dangi',
                'name': 'Dangi (단기 / 檀紀)',
                'era_year': wy + 2333,
                'label': f'Dangi {wy + 2333}',
                'note': 'Used on 1948-1961 South Korean official documents & Jokbo/gravestones.',
            }
        ]
        for kspec in KR_ERAS:
            if kspec['key'] == 'dangi':
                continue
            if kspec['start_year'] <= wy <= kspec['end_year']:
                ey = wy - kspec['start_year'] + 1
                kr_matches.append({
                    'era': kspec['key'],
                    'name': kspec['name'],
                    'era_year': ey,
                    'label': f"{kspec['name']} {ey}",
                    'span': f"{kspec['start_date']} to {kspec['end_date']}",
                })
        colonial_note = None
        if 1910 <= wy <= 1945:
            colonial_note = (
                f'COLONIAL KOREA WARNING ({wy}): Japanese colonial Korean Hojeok/Minjeokbu records '
                'recorded dates in Japanese imperial eras (Meiji 43-45, Taisho 1-15, Showa 1-20), NOT Korean eras.'
            )

        out: dict[str, Any] = {
            'status': 'DETERMINISTIC_OK',
            'input_type': 'western_gregorian',
            'western_year': wy,
            'exact_date': exact_dt.isoformat() if exact_dt else None,
            'matching_japanese_eras': jp_matches,
            'matching_korean_eras': kr_matches,
            'colonial_korean_hojeok_note': colonial_note,
            'transition_warning': (
                'Japanese transition years (1844, 1848, 1854, 1860, 1861, 1864, 1865, 1868, 1912, 1926, 1989, 2019) '
                'and Korean transitions (1897, 1907, 1910) span TWO eras depending on exact month & day!'
            ),
        }
        if wy < 1873:
            out['pre_1873_lunisolar_warning'] = (
                'Before Jan 1, 1873 (Meiji 6.1.1), Japanese records used lunisolar months; in Korea, lunar dates persisted '
                'in family/Jokbo records well into the 20th century (solar calendar adopted officially 1896).'
            )
        return out

    # Match Japanese era
    for spec in JP_ERAS:
        if raw_era in spec['aliases']:
            if year_val < 1:
                raise ValueError('Era year must be >= 1')
            wy = spec['start_year'] + year_val - 1
            exact_dt = _parse_iso_date(wy, month, day)
            out = {
                'status': 'DETERMINISTIC_OK',
                'calendar_tradition': 'Japanese Imperial Nengo',
                'input_era': spec['name'],
                'era_year': year_val,
                'western_year': wy,
                'exact_date': exact_dt.isoformat() if exact_dt else None,
                'era_span': f"{spec['start_date']} to {spec['end_date']}",
                'calendar_system': spec['calendar_system'],
                'historical_note': spec['note'],
                'equivalent_korean_dangi_year': wy + 2333,
            }
            if wy > spec['end_year']:
                max_ey = spec['end_year'] - spec['start_year'] + 1
                out['range_warning'] = (
                    f"{spec['name']} ended in {spec['end_year']} (Year {max_ey}, {spec['end_date']}); "
                    'verify original document or transcription!'
                )
            if exact_dt is not None:
                sd = date.fromisoformat(spec['start_date'])
                ed = date(2099, 12, 31) if spec['end_date'] == 'present' else date.fromisoformat(spec['end_date'])
                if not (sd <= exact_dt <= ed):
                    actual = _find_jp_era_for_exact_date(exact_dt)
                    out['date_boundary_warning'] = (
                        f'{exact_dt.isoformat()} falls OUTSIDE {spec["name"]} ({spec["start_date"]} to {spec["end_date"]})! '
                        f'Exact era for {exact_dt.isoformat()}: {actual[0]["label"] if actual else "out of range"}.'
                    )
            if 1910 <= wy <= 1945:
                out['colonial_korea_note'] = (
                    f'In colonial Korea ({wy}), Korean Hojeok/Jejeok registers also recorded this Japanese era year ({spec["name"]} {year_val}).'
                )
            return out

    # Match Korean era
    for kspec in KR_ERAS:
        if raw_era in kspec['aliases']:
            if year_val < 1:
                raise ValueError('Era year must be >= 1')
            if kspec['key'] == 'dangi':
                wy = year_val - kspec['offset']
                exact_dt = _parse_iso_date(wy, month, day)
                jp_equiv = [
                    f"{s['name']} {wy - s['start_year'] + 1}"
                    for s in JP_ERAS
                    if s['start_year'] <= wy <= s['end_year']
                ]
                return {
                    'status': 'DETERMINISTIC_OK',
                    'calendar_tradition': 'Korean Era',
                    'input_era': kspec['name'],
                    'era_year': year_val,
                    'western_year': wy,
                    'exact_date': exact_dt.isoformat() if exact_dt else None,
                    'official_span': kspec['official_span'],
                    'historical_note': kspec['note'],
                    'overlapping_japanese_eras': jp_equiv,
                }
            wy = kspec['start_year'] + year_val - 1
            exact_dt = _parse_iso_date(wy, month, day)
            out = {
                'status': 'DETERMINISTIC_OK',
                'calendar_tradition': 'Korean Era',
                'input_era': kspec['name'],
                'era_year': year_val,
                'western_year': wy,
                'exact_date': exact_dt.isoformat() if exact_dt else None,
                'era_span': f"{kspec['start_date']} to {kspec['end_date']}",
                'historical_note': kspec['note'],
                'equivalent_dangi_year': wy + 2333,
            }
            if wy > kspec['end_year']:
                max_ey = kspec['end_year'] - kspec['start_year'] + 1
                out['range_warning'] = (
                    f"{kspec['name']} ended in {kspec['end_year']} (Year {max_ey}, {kspec['end_date']}); verify document!"
                )
            return out

    valid_keys = [s['key'] for s in JP_ERAS] + [k['key'] for k in KR_ERAS] + ['western']
    raise ValueError(f"Unknown era '{args.era}'. Valid options: {', '.join(valid_keys)}")


# =============================================================================
# 5. analyze-jp-okinawan-kr-name
# =============================================================================
OKINAWAN_SURNAMES: dict[str, dict[str, Any]] = {
    'higa': {'kanji': '比嘉', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Higa'], 'notes': 'One of the top 3 most common Okinawan surnames.'},
    'shimabukuro': {'kanji': '島袋', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Shimabukuro', 'Shimabuku'], 'notes': 'Classic Uchinanchu surname; occasional US truncation to Shimabuku.'},
    'arakaki': {'kanji': '新垣', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Arakaki', 'Shingaki', 'Niigaki'], 'notes': 'Diagnostic Okinawan surname (mainland reading Shingaki/Niigaki is far rarer).'},
    'gushiken': {'kanji': '具志堅', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Gushiken'], 'notes': 'Diagnostic Okinawan surname.'},
    'chinen': {'kanji': '知念', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Chinen'], 'notes': 'Diagnostic southern Okinawa surname (Chinen-son).'},
    'taira': {'kanji': '平良', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Taira', 'Hira'], 'notes': 'In Okinawa/Miyako written 平良 (distinct from mainland Heike 平 clan).'},
    'kaneshiro': {'kanji': '金城', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Kaneshiro', 'Kinjo', 'Kanashiro', 'Kinjō'], 'notes': 'Same kanji 金城 read Kaneshiro (native Ryukyuan) or Kinjo (Sino-Ryukyuan)!'},
    'kinjo': {'kanji': '金城', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Kinjo', 'Kinjō', 'Kaneshiro', 'Kanashiro'], 'notes': 'Same kanji 金城 as Kaneshiro; extremely common in Okinawa & Hawaii Nikkei.'},
    'oshiro': {'kanji': '大城', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Oshiro', 'Ōshiro', 'Ogusuku'], 'notes': 'Top 5 Okinawan surname (distinct from mainland Ogishima/Ojo).'},
    'tamashiro': {'kanji': '玉城', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Tamashiro', 'Tamagusuku'], 'notes': 'Diagnostic Okinawan surname (Tamagusuku-son).'},
    'nakasone': {'kanji': '仲宗根', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Nakasone'], 'notes': 'Diagnostic Okinawan/Miyako surname.'},
    'miyagi': {'kanji': '宮城', 'specificity': 'strongly_okinawan', 'alt_readings': ['Miyagi', 'Miyagusuku'], 'notes': 'Very common in Okinawa (distinct from Miyagi Prefecture in Tohoku; check Honseki!).'},
    'uehara': {'kanji': '上原', 'specificity': 'shared_high_okinawan', 'alt_readings': ['Uehara', 'Uyehara'], 'notes': 'Found in both Okinawa (very high frequency) and mainland Japan (Nagano/Gunma); pre-1920 US manifests often spell Uyehara.'},
    'uyehara': {'kanji': '上原', 'specificity': 'shared_high_okinawan', 'alt_readings': ['Uyehara', 'Uehara'], 'notes': 'Classic Hawaii/US prewar romanization of Uehara; strongly associated with Okinawan immigrants.'},
    'gima': {'kanji': '儀間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Gima'], 'notes': 'Diagnostic Okinawan surname (Naha/Kumejima/Oroku).'},
    'matayoshi': {'kanji': '又吉', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Matayoshi'], 'notes': 'Diagnostic Okinawan surname.'},
    'zukeran': {'kanji': '瑞慶覧', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Zukeran'], 'notes': 'Diagnostic Okinawan surname (Kitanakagusuku).'},
    'teruya': {'kanji': '照屋', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Teruya'], 'notes': 'Diagnostic Okinawan surname.'},
    'toguchi': {'kanji': '渡口', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Toguchi', 'Wataguchi'], 'notes': 'Diagnostic Okinawan surname (Motobu/Yomitan).'},
    'kishimoto': {'kanji': '岸本', 'specificity': 'shared_high_okinawan', 'alt_readings': ['Kishimoto'], 'notes': 'High frequency in northern Okinawa (Nago/Motobu) AND mainland Kansai/Wakayama.'},
    'yogi': {'kanji': '与儀 / 與儀', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Yogi'], 'notes': 'Diagnostic Okinawan surname.'},
    'toma': {'kanji': '当間 / 當間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Toma', 'Tōma'], 'notes': 'Diagnostic Okinawan surname (distinct from mainland 東間).'},
    'maeshiro': {'kanji': '真栄城', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Maeshiro'], 'notes': 'Diagnostic Okinawan surname.'},
    'kudaka': {'kanji': '久高', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Kudaka'], 'notes': 'Diagnostic Okinawan surname (Kudaka Island / southern Okinawa).'},
    'asato': {'kanji': '安里', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Asato'], 'notes': 'Diagnostic Okinawan surname.'},
    'kadena': {'kanji': '嘉手納', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Kadena'], 'notes': 'Diagnostic Okinawan surname (Kadena town).'},
    'sunabe': {'kanji': '砂辺 / 砂邊', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Sunabe'], 'notes': 'Diagnostic Okinawan surname (Chatan).'},
    'hokama': {'kanji': '外間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Hokama'], 'notes': 'Diagnostic Okinawan surname.'},
    'nakama': {'kanji': '仲間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Nakama'], 'notes': 'Diagnostic Okinawan surname.'},
    'shiroma': {'kanji': '城間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Shiroma', 'Gusukuma'], 'notes': 'Diagnostic Okinawan surname (Urasoe); Gusukuma is alternate reading of same kanji.'},
    'gusukuma': {'kanji': '城間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Gusukuma', 'Shiroma'], 'notes': 'Alternate Ryukyuan reading of 城間 (Shiroma).'},
    'yonamine': {'kanji': '与那嶺 / 與那嶺', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Yonamine'], 'notes': 'Diagnostic Okinawan surname.'},
    'ige': {'kanji': '伊芸', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Ige'], 'notes': 'Diagnostic Okinawan surname (Kin-cho Igei).'},
    'kuba': {'kanji': '久場', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Kuba'], 'notes': 'Diagnostic Okinawan surname.'},
    'ginoza': {'kanji': '宜野座', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Ginoza'], 'notes': 'Diagnostic Okinawan surname (Ginoza village).'},
    'uema': {'kanji': '上間', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Uema', 'Uyema'], 'notes': 'Diagnostic Okinawan surname.'},
    'nakamura': {'kanji': '中村 / 仲村', 'specificity': 'shared_mainland_and_okinawan', 'alt_readings': ['Nakamura'], 'notes': 'SHARED: #8 in mainland Japan (中村) AND very common in Okinawa (often 仲村 / 仲村渠 Nakandakari); verify Honseki!'},
    'miyazato': {'kanji': '宮里', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Miyazato', 'Miyasato'], 'notes': 'Diagnostic Okinawan surname.'},
    'shinzato': {'kanji': '新里', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Shinzato', 'Niizato'], 'notes': 'Diagnostic Okinawan surname.'},
    'takara': {'kanji': '高良', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Takara'], 'notes': 'Diagnostic Okinawan surname.'},
    'nagamine': {'kanji': '長嶺', 'specificity': 'strongly_okinawan', 'alt_readings': ['Nagamine'], 'notes': 'High frequency in Okinawa (Toyosaki/Tomigusuku).'},
    'sakihara': {'kanji': '崎原 / 崎浜', 'specificity': 'strongly_okinawan', 'alt_readings': ['Sakihara', 'Sakihama'], 'notes': 'Diagnostic Okinawan/Amami surname.'},
    'nakandakari': {'kanji': '仲村渠', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Nakandakari'], 'notes': 'Diagnostic Okinawan surname (Tamagusuku).'},
    'agarie': {'kanji': '東江', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Agarie', 'Higashie'], 'notes': 'Diagnostic Okinawan surname (east=agari in Ryukyuan!).'},
    'yamashiro': {'kanji': '山城', 'specificity': 'strongly_okinawan', 'alt_readings': ['Yamashiro', 'Yamagusuku'], 'notes': 'Very common in Okinawa (distinct from Kyoto Yamashiro Province; check Honseki).'},
    'yara': {'kanji': '屋良', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Yara'], 'notes': 'Diagnostic Okinawan surname (Kadena).'},
    'tengan': {'kanji': '天願', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Tengan'], 'notes': 'Diagnostic Okinawan surname (Uruma/Gushikawa).'},
    'kuniyoshi': {'kanji': '国吉 / 國吉', 'specificity': 'strongly_okinawan', 'alt_readings': ['Kuniyoshi'], 'notes': 'Diagnostic Okinawan surname (Itoman/Kumejima).'},
    'ishimine': {'kanji': '石嶺', 'specificity': 'diagnostic_okinawan', 'alt_readings': ['Ishimine'], 'notes': 'Diagnostic Okinawan surname (Shuri).'},
}

MAINLAND_JP_TOP_SURNAMES: dict[str, str] = {
    'sato': '佐藤 (#1 in Japan; concentrated in Tohoku & Kanto)',
    'suzuki': '鈴木 (#2 in Japan; Kanto/Tokai)',
    'takahashi': '高橋 (#3 in Japan; Tohoku/Kanto)',
    'tanaka': '田中 (#4 in Japan; western Japan & nationwide)',
    'watanabe': '渡辺/渡邊 (#5 in Japan)',
    'ito': '伊藤 (#6 in Japan; Tokai/Tohoku)',
    'yamamoto': '山本 (#7 in Japan; Kansai/Chugoku)',
    'kobayashi': '小林 (#9 in Japan; Nagano/Kanto)',
    'kato': '加藤 (#10 in Japan)',
    'yoshida': '吉田',
    'yamada': '山田',
    'sasaki': '佐々木 (high in Hiroshima/Shimane/Tohoku)',
    'yamaguchi': '山口 (also present in Okinawa; verify Honseki)',
    'matsumoto': '松本',
    'inoue': '井上',
    'kimura': '木村',
    'hayashi': '林',
    'shimizu': '清水',
    'yamazaki': '山崎',
    'mori': '森',
    'ikeda': '池田',
    'hashimoto': '橋本',
    'abe': '阿部 / 安倍',
    'ishikawa': '石川 (also present in Okinawa; verify Honseki)',
    'okamoto': '岡本',
    'fujimoto': '藤本',
    'nakagawa': '中川',
    'takeuchi': '竹内',
    'ota': '太田',
    'fujita': '藤田',
    'morita': '森田',
    'harada': '原田',
    'murakami': '村上',
}

KOREAN_SURNAME_CLUSTERS: list[dict[str, Any]] = [
    {
        'canonical': 'Kim',
        'hangul': '김',
        'hanja': '金',
        'variants': ('kim', 'gim', '김', '金'),
        'major_bongwan': ['Gimhae (김해)', 'Gyeongju (경주)', 'Gwangsan (광산)', 'Andong (안동)', 'Gimnyeong (김녕)', 'Uiseong (의성)', 'Cheongpung (청풍)'],
        'soshi_kaimei_examples': ['Kaneyama (金山)', 'Kanemoto (金本)', 'Kaneda (金田)', 'Kaneko (金子)', 'Kanazawa (金沢)'],
        'koryo_saram_cyrillic': 'Ким (Kim)',
        'note': '~21.5% of South Koreans bear Kim. Gimhae Kim, Gyeongju Kim, and Andong Kim are completely unrelated clans!',
    },
    {
        'canonical': 'Lee / Yi',
        'hangul': '이 (North/Koryo: 리)',
        'hanja': '李',
        'variants': ('lee', 'yi', 'rhee', 'i', 'ri', 'li', '이', '리', '李'),
        'major_bongwan': ['Jeonju (전주 — Joseon royal clan)', 'Gyeongju (경주)', 'Seongju (성주)', 'Gwangju (광주)', 'Hansan (한산)', 'Yeonan (연안)'],
        'soshi_kaimei_examples': ['Ri / Lee kept or Kiyomoto (李本/清本)', 'Iwamoto (岩本)', 'Kunimoto (国本)', 'Matsumoto (松本)'],
        'koryo_saram_cyrillic': 'Ли (Li)',
        'note': 'Yi, Lee, Rhee (Syngman Rhee style), I, and North/Koryo-saram Ri/Li all represent 이/李. Jeonju Yi and Gyeongju Yi are unrelated.',
    },
    {
        'canonical': 'Park / Pak',
        'hangul': '박',
        'hanja': '朴',
        'variants': ('park', 'pak', 'bak', 'bark', '박', '朴'),
        'major_bongwan': ['Miryang (밀양)', 'Bannam (반남)', 'Hamnyang (함양)', 'Suncheon (순천)', 'Chungju (충주)'],
        'soshi_kaimei_examples': ['Arai (新井)', 'Boku (朴)', 'Matsuyama (松山)', 'Takayama (高山)'],
        'koryo_saram_cyrillic': 'Пак (Pak)',
        'note': 'Park/Pak/Bak are identical in Korean (박); Miryang Park dominates numerically, but sub-branch (Pa) & Bon-gwan must match.',
    },
    {
        'canonical': 'Choi / Choe',
        'hangul': '최',
        'hanja': '崔',
        'variants': ('choi', 'choe', 'chwe', 'choy', 'tsoi', 'tsoy', '최', '崔'),
        'major_bongwan': ['Gyeongju (경주)', 'Jeonju (전주)', 'Haeju (해주)', 'Gangneung (강릉)', 'Tamjin (탐진)'],
        'soshi_kaimei_examples': ['Yamamoto (山本)', 'Takayama (高山)', 'Nishiyama (西山)'],
        'koryo_saram_cyrillic': 'Цой (Tsoi / Tsoy)',
        'note': 'Romanized Choi, Choe, Choy, or Soviet Koryo-saram Tsoi/Цой.',
    },
    {
        'canonical': 'Jung / Jeong / Chung',
        'hangul': '정',
        'hanja': '鄭 / 丁 / 程',
        'variants': ('jung', 'jeong', 'chung', 'cheong', 'joung', 'chong', 'ten', '정', '鄭', '丁', '程'),
        'major_bongwan': ['Dongnae (동래 鄭)', 'Gyeongju (경주 鄭)', 'Yeonil (연일 鄭)', 'Jinju (진주 鄭)', 'Naju (나주 丁)', 'Changwon (창원 丁)'],
        'soshi_kaimei_examples': ['Matsui (松井)', 'Tanaka (田中)', 'Tei (鄭)'],
        'koryo_saram_cyrillic': 'Тен (Ten) / Чон (Chon)',
        'note': 'Three DIFFERENT Hanja surnames (鄭, 丁, 程) all pronounce Jeong/Jung/Chung in Hangul; Hanja + Bon-gwan are mandatory!',
    },
    {
        'canonical': 'Jang / Chang',
        'hangul': '장',
        'hanja': '張 / 蔣 / 章',
        'variants': ('jang', 'chang', 'jhang', '장', '張', '蔣', '章'),
        'major_bongwan': ['Indong (인동 張)', 'Deoksu (덕수 張)', 'Andong (안동 張)', 'Asan (아산 蔣)'],
        'soshi_kaimei_examples': ['Harimoto (張本)', 'Nagamoto (長本)'],
        'koryo_saram_cyrillic': 'Чан (Chan) / Тян (Tyan)',
        'note': 'Multiple Hanja (張, 蔣, 章); Jang vs Chang reflects McCune-Reischauer vs Revised Romanization.',
    },
    {
        'canonical': 'Yoon / Yun',
        'hangul': '윤',
        'hanja': '尹',
        'variants': ('yoon', 'yun', 'youn', '윤', '尹'),
        'major_bongwan': ['Papyeong (파평)', 'Haenam (해남)', 'Chilwon (칠원)', 'Namwon (남원)'],
        'soshi_kaimei_examples': ['Ito (伊東)', 'Hirata (平田)'],
        'koryo_saram_cyrillic': 'Юн (Yun)',
        'note': 'Papyeong Yoon is the largest branch; check Hanja 尹 + Bon-gwan.',
    },
    {
        'canonical': 'Cho / Jo',
        'hangul': '조',
        'hanja': '趙 / 曺',
        'variants': ('cho', 'jo', 'joe', 'dyo', '조', '趙', '曺'),
        'major_bongwan': ['Hanyang (한양 趙)', 'Baegeon (배천 趙)', 'Hamann (함안 趙)', 'Changnyeong (창녕 曺)'],
        'soshi_kaimei_examples': ['Toyoda (豊田)', 'Yasuda (安田)', 'Matsumoto (松本)'],
        'koryo_saram_cyrillic': 'Дё (Dyo) / Чо (Cho)',
        'note': 'Two distinct Hanja surnames (趙 vs 曺) both read Jo/Cho!',
    },
    {
        'canonical': 'Shin / Sin',
        'hangul': '신',
        'hanja': '申 / 辛 / 愼',
        'variants': ('shin', 'sin', 'sheen', '신', '申', '辛', '愼'),
        'major_bongwan': ['Pyeongsan (평산 申)', 'Goryeong (고령 申)', 'Yeongsan (영산 辛)', 'Geochang (거창 愼)'],
        'soshi_kaimei_examples': ['Shigemitsu (重光)', 'Hirayama (平山)'],
        'koryo_saram_cyrillic': 'Шин (Shin)',
        'note': 'Three distinct Hanja surnames (申, 辛, 愼) read Shin/Sin.',
    },
    {
        'canonical': 'Lim / Im / Yim',
        'hangul': '임 (North/Koryo: 림)',
        'hanja': '林 / 任',
        'variants': ('lim', 'im', 'yim', 'rim', '임', '림', '林', '任'),
        'major_bongwan': ['Naju (나주 林)', 'Pyeongtaek (평택 林)', 'Pungcheon (풍천 任)', 'Jangheung (장흥 任)'],
        'soshi_kaimei_examples': ['Hayashi (林)', 'Hayashida (林田)'],
        'koryo_saram_cyrillic': 'Лим (Lim) / Им (Im)',
        'note': 'Two distinct Hanja (林 vs 任); initial L/R retained in North Korea & Koryo-saram (림/Лим).',
    },
    {
        'canonical': 'Kwon / Gwon',
        'hangul': '권',
        'hanja': '權',
        'variants': ('kwon', 'gwon', 'kweon', 'kwun', '권', '權'),
        'major_bongwan': ['Andong (안동)', 'Yecheon (예천)'],
        'soshi_kaimei_examples': ['Ando (安東)', 'Gonda (権田)'],
        'koryo_saram_cyrillic': 'Квон (Kvon)',
        'note': 'Andong Kwon is overwhelmingly dominant (originally Kim before 930 CE Goryeo grant).',
    },
    {
        'canonical': 'Hwang / Whang',
        'hangul': '황',
        'hanja': '黃',
        'variants': ('hwang', 'whang', 'huang', '황', '黃'),
        'major_bongwan': ['Changwon (창원)', 'Jangsu (장수)', 'Pyeonghae (평해)'],
        'soshi_kaimei_examples': ['Koyama (黄山)', 'Kojima (小島)'],
        'koryo_saram_cyrillic': 'Хван (Khvan)',
        'note': 'Early Hawaii/US Korean records frequently spell Hwang as Whang.',
    },
    {
        'canonical': 'Suh / Seo',
        'hangul': '서',
        'hanja': '徐',
        'variants': ('suh', 'seo', 'so', 'seoh', 'surh', '서', '徐'),
        'major_bongwan': ['Dalseong (달성)', 'Icheon (이천)', 'Daegu (대구)', 'Nampo (남포)'],
        'soshi_kaimei_examples': ['Daido (大東)', 'Joko (徐光)'],
        'koryo_saram_cyrillic': 'Со (So)',
        'note': 'Suh, Seo, Surh, So all represent 서/徐.',
    },
    {
        'canonical': 'Oh / O',
        'hangul': '오',
        'hanja': '吳',
        'variants': ('oh', 'o', '오', '吳'),
        'major_bongwan': ['Haeju (해주)', 'Dongbok (동복)', 'Boseong (보성)', 'Naju (나주)'],
        'soshi_kaimei_examples': ['Kure (呉)', 'Kureyama (呉山)'],
        'koryo_saram_cyrillic': 'О (O) / Огай (Ogai)',
        'note': 'In Russian/Soviet Koryo-saram records, single-syllable 오 became Огай (Ogai) or О (O)!',
    },
    {
        'canonical': 'Ahn / An',
        'hangul': '안',
        'hanja': '安',
        'variants': ('ahn', 'an', '안', '安'),
        'major_bongwan': ['Sunheung (순흥)', 'Gwangju (광주)', 'Juksan (죽산)'],
        'soshi_kaimei_examples': ['Yasuda (安田)', 'Yasumoto (安本)'],
        'koryo_saram_cyrillic': 'Ан (An)',
        'note': 'Sunheung Ahn is largest; Ahn Chang-ho (Dosan) popularized Ahn spelling in the US.',
    },
    {
        'canonical': 'Kang / Gang',
        'hangul': '강',
        'hanja': '姜 / 康',
        'variants': ('kang', 'gang', 'kahng', '강', '姜', '康'),
        'major_bongwan': ['Jinju (진주 姜)', 'Sincheon (신천 康)', 'Yeonggang (영강 康)'],
        'soshi_kaimei_examples': ['Oka (岡)', 'Shinagawa (品川)'],
        'koryo_saram_cyrillic': 'Кан (Kan)',
        'note': 'Two distinct Hanja (姜 vs 康).',
    },
    {
        'canonical': 'Han / Hahn',
        'hangul': '한',
        'hanja': '韓',
        'variants': ('han', 'hahn', '한', '韓'),
        'major_bongwan': ['Cheongju (청주)'],
        'soshi_kaimei_examples': ['Nishihara (西原)', 'Kiyohara (清原)'],
        'koryo_saram_cyrillic': 'Хан (Khan)',
        'note': 'Cheongju Han is overwhelmingly the main Bon-gwan.',
    },
    {
        'canonical': 'Yoo / Yu / Ryu',
        'hangul': '유 / 류',
        'hanja': '柳 / 劉 / 兪 / 庾',
        'variants': ('yoo', 'yu', 'you', 'ryu', 'ryoo', '유', '류', '柳', '劉', '兪'),
        'major_bongwan': ['Munhwa (문화 柳)', 'Pungsan (풍산 柳)', 'Gangneung (강릉 劉)', 'Gigye (기계 兪)'],
        'soshi_kaimei_examples': ['Yanagi (柳)', 'Yanagawa (柳川)'],
        'koryo_saram_cyrillic': 'Ю (Yu) / Лю (Lyu)',
        'note': 'Four completely different Hanja surnames share Yu/Yoo pronunciation!',
    },
]

JAPANESE_ROMANIZATION_DRIFT: list[tuple[str, str, str]] = [
    ('o / oh / ou / oo', 'お / おう / おお', 'Long "ō" appears as O, Oh, Ou, Oo (e.g., Sato/Satoh/Satou, Ota/Ohta, Ito/Itoh, Goto/Gotoh, Shimizu).'),
    ('u / uu', 'うう', 'Long "ū" drops macron in US manifests (e.g., Yuasa/Yuwasa, Kudo/Kudoh).'),
    ('ue / uye', 'うえ', 'Pre-1945 Hawaii/US manifests often write "uye" for "ue" (Uehara -> Uyehara, Ueno -> Uyeno, Ueda -> Uyeda, Uema -> Uyema).'),
    ('shi / si; chi / ti; tsu / tu', 'し/ち/つ', 'Kunrei-shiki (passport/prewar military) vs Hepburn: Sato/Satô, Shibata/Sibata, Tsuji/Tuzi, Takahashi/Takahasi.'),
    ('n before b/m/p -> m', 'ん', 'Phonetic m-assimilation in older US records: Honma/Homma, Shinbo/Shimbo, Nanbu/Nambu, Watanabe/Watanabbe.'),
    ('sh / j palatalization', 'しゃ/じゃ', 'Prewar US census clerical typos: Takahashi -> Takahasi/Takashi; Shimabukuro -> Shimabuku/Shimabukoro.'),
]


def _check_hangryeol_pattern(given_name: str | None) -> dict[str, Any] | None:
    if not given_name:
        return None
    cleaned = given_name.strip()
    parts = [p for p in re.split(r'[\s\-]+', cleaned) if p]
    hangul_chars = [ch for ch in cleaned if '\uac00' <= ch <= '\ud7af']
    syllable_count = len(hangul_chars) if hangul_chars else len(parts)
    return {
        'given_name': cleaned,
        'detected_syllable_count_hint': syllable_count,
        'hangryeol_rule': (
            'Most traditional Korean given names have TWO syllables: one personal syllable + one shared clan generation '
            'character (Hangryeolja / 돌림자 / 行列字). Compare siblings and paternal first cousins in the Hojeok/Jokbo: '
            'a repeating syllable (first syllable in one generation, second syllable in the next, often cycling through '
            'Five Elements radicals: 木 Wood -> 火 Fire -> 土 Earth -> 金 Metal -> 水 Water) confirms exact generational alignment.'
        ),
        'women_surname_retention_rule': (
            'Korean women DO NOT change their birth surname at marriage in Hojeok or Jokbo registers; '
            'always index mothers/grandmothers by their natal surname + natal Bon-gwan!'
        ),
    }


def cmd_analyze_jp_okinawan_kr_name(args: argparse.Namespace) -> dict[str, Any]:
    raw_surname = args.surname.strip()
    norm_surname = strip_accents(raw_surname).lower().replace('-', '').replace(' ', '')
    group = (args.group or 'all').strip().lower()

    okinawan_match = OKINAWAN_SURNAMES.get(norm_surname)
    mainland_match = MAINLAND_JP_TOP_SURNAMES.get(norm_surname)

    korean_matches: list[dict[str, Any]] = []
    for cl in KOREAN_SURNAME_CLUSTERS:
        if norm_surname in cl['variants'] or raw_surname in cl['variants']:
            korean_matches.append(cl)

    inferred_classification: list[str] = []
    if okinawan_match:
        if okinawan_match['specificity'] == 'shared_mainland_and_okinawan':
            inferred_classification.append('Shared Mainland Japanese & Okinawan (Uchinanchu) surname — verify Honseki!')
        else:
            inferred_classification.append('Diagnostic Okinawan (Uchinanchu) surname')
    if mainland_match:
        inferred_classification.append('High-frequency Mainland Japanese (Naichi) surname')
    if korean_matches:
        inferred_classification.append('Korean surname (requires Bon-gwan clan seat)')
    if not inferred_classification:
        inferred_classification.append('Unclassified / multi-reading or rare surname — verify exact Kanji/Hanja/Hangul & Honseki/Bon-gwan')

    out: dict[str, Any] = {
        'status': 'DETERMINISTIC_OK',
        'input_surname': raw_surname,
        'analysis_group': group,
        'inferred_classification': inferred_classification,
    }

    if group in ('all', 'okinawan', 'japanese'):
        is_okinawan_triggered = bool(okinawan_match) or group == 'okinawan'
        jp_block: dict[str, Any] = {
            'okinawan_surname_match': okinawan_match,
            'mainland_japanese_match': mainland_match,
            'romanization_drift_patterns': [
                {'pattern': p, 'kana': k, 'explanation': e}
                for p, k, e in JAPANESE_ROMANIZATION_DRIFT
            ],
            'koseki_and_muko_yoshi_alert': {
                'alert': 'MUKO-YOSHI (婿養子 — Adult Son-in-Law Adoption) & IE SURNAME CONTINUITY FIREWALL',
                'explanation': (
                    'In Japanese Koseki records, if a husband took his wife\'s surname at marriage (or a brother moved to '
                    'another household\'s surname), do NOT assume simple matrilineal naming: he was almost certainly legally '
                    'adopted as a muko-yoshi (adult son-in-law heir) into the wife\'s ie (household) to inherit property and '
                    'ancestral graves! Inspect the mibun jiko (status notes) for yoshi engumi (養子縁組) to locate his '
                    'biological parents\' original Koseki (jikka).'
                ),
                'pre_1875_commoner_surname_rule': (
                    'Prior to the Meiji 8 (1875) Myoji Hissho Gimu-rei decree (following 1870 permission), commoners (farmers, '
                    'artisans, merchants) rarely used official hereditary surnames in public documents; pre-1875 temple Kakocho '
                    'or Shumoninbetsucho may list yago (house names) or village labels instead!'
                ),
            },
        }
        if is_okinawan_triggered:
            jp_block['battle_of_okinawa_1945_koseki_protocol'] = {
                'alert': '1945 BATTLE OF OKINAWA DESTROYED-KOSEKI RECONSTRUCTION PROTOCOL TRIGGERED',
                'damage_reality': (
                    'Approximately 80-90% of pre-1945 municipal koseki registers across Okinawa Prefecture were destroyed '
                    'during the April-June 1945 Battle of Okinawa. Direct municipal Joseki requests often return no prewar '
                    'record unless the ancestral village (e.g., northern Yanbaru or certain outer islands) survived.'
                ),
                'reconstruction_steps': [
                    '1. Recover the exact pre-1945 Honseki (prefecture, gun, son/mura, aza) from overseas diaspora files FIRST: '
                    'Hawaii sugar plantation/passenger manifests, US RG 210 Form WRA-26 Evacuee Case Files, Peruvian Callao & '
                    'Brazilian Santos/Kasato Maru rolls, and pre-war US/Canadian/South American passports.',
                    '2. Query Okinawa Prefectural Archives & JICA Yokohama Japanese Overseas Migration Museum passport/emigration '
                    'ledgers (Okinawa-ken Kaigai Ijushi; 1899-1939 emigrants).',
                    '3. Trace Monchu (門中) patrilineal clan associations, Kafu (genealogy books, especially Shuri/Naha/Kumemura '
                    'lineages), and ancestral turtle-back tomb (kamekokobaka) inscriptions.',
                    '4. Request the 1945-1946 postwar reconstructed Kari-koseki (USCAR era) from the modern Okinawa municipality — '
                    'WARNING: reconstructed koseki were built from survivor affidavits and frequently omit pre-war overseas emigrants '
                    'or approximate birthdates.',
                ],
            }
        out['japanese_and_okinawan_analysis'] = jp_block

    if group in ('all', 'korean'):
        kr_block: dict[str, Any] = {
            'matched_korean_surname_clusters': korean_matches,
            'all_major_korean_romanization_drift': [
                {'canonical': c['canonical'], 'hangul': c['hangul'], 'hanja': c['hanja'], 'variants': list(c['variants'])}
                for c in KOREAN_SURNAME_CLUSTERS
            ],
            'bon_gwan_rule': (
                'CRITICAL: Korean surname alone (Kim, Lee/Yi, Park, Choi, Jung) CANNOT identify a lineage! '
                'Two bearers of the same surname are completely unrelated clans unless they share the exact Bon-gwan '
                '(본관 / 本貫 — ancestral clan seat, e.g., Gimhae Kim vs Gyeongju Kim vs Andong Kim) AND sub-branch (Pa / 파).'
            ),
            'late_joseon_jokbo_forgery_firewall': {
                'alert': 'LATE-JOSEON JOKBO (族譜) PURCHASE / FORGERY FIREWALL',
                'explanation': (
                    'During the 18th-19th centuries (late Joseon Dynasty), commoner (sangmin) and freed servile (nobi) '
                    'families frequently purchased entry into prestigious Yangban Jokbo or fabricated links onto Gimhae Kim, '
                    'Jeonju Yi, or Miryang Park genealogies to obtain tax/military-corvee exemptions. NEVER accept pre-1909 '
                    'aristocratic Jokbo links without corroboration from the 1909 Minjeokbu, local Hojeok/Jejeok Deungbon, '
                    'Hogu Danja household tax slips, or civil/military exam rosters (Bangmok).'
                ),
            },
            'soshi_kaimei_1940_trap': (
                'During 1940-1945 (Soshi-kaimei / 創氏改名), Koreans in colonial Korea and Japan (Zainichi) were compelled '
                'to adopt Japanese-style clan names (e.g., Kaneyama/Kaneda for Kim; Arai/Boku for Park; Iwamoto/Kiyomoto for Lee). '
                'Always check Japanese records under BOTH the Japanese sōshi/tsūmei and the original Korean surname.'
            ),
        }
        hangryeol = _check_hangryeol_pattern(args.given_name)
        if hangryeol:
            kr_block['hangryeol_analysis'] = hangryeol
        out['korean_analysis'] = kr_block

    return out


# =============================================================================
# 6. route-lineage (All 7 Japanese, Okinawan & Korean Lineages)
# =============================================================================
LINEAGE_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'mainland-japanese-koseki': {
        'title': 'Mainland Japanese Koseki, Joseki & Pre-1886 Temple Kakocho',
        'key_anchor': 'Exact Honseki (registered legal domicile: Prefecture / Gun / Mura / Aza) + Kanji name.',
        'statutory_rules': {
            'jinshin_koseki_1872': 'Modern household registry introduced 1872 (Meiji 5); surviving municipal records usually start with 1886 (Meiji 19) or 1898 (Meiji 31) formats.',
            'retention_150_years': 'Since 2010 revision of the Koseki Act Enforcement Regulations, closed Joseki and Kaisei-gen-koseki are retained for 150 years (previously 80 years); however, older Meiji/Taisho books destroyed before 2010 or in WWII/1923 Great Kanto Earthquake cannot be restored.',
            'privacy_firewall': 'DOCUMENTED ONLY: Japanese city/town halls (shiyakusho/yakuba) restrict Koseki/Joseki issuance strictly to direct lineal ascendants/descendants (with certified proof of continuous lineage linking applicant to ancestor) or authorized Japanese professionals / Densho Koseki Retrieval Service.',
        },
        'verified_cli_tools': [
            'nara-wra-internment (recover exact Honseki prefecture/gun/mura from RG 210 Form WRA-26 & RG 85 manifests)',
            'wikidata-jp-kr-places (resolve Meiji-era gun/mura Kanji & modern merged municipal jurisdictions)',
            'convert-jp-kr-era (convert Meiji, Taisho, Showa, Heisei, Reiwa & pre-1873 Tenpo-Keio lunisolar dates)',
        ],
        'documented_archives': [
            {'name': 'Honseki Municipal Hall (Shiyakusho / Yakuba) — Koseki, Joseki & Kaisei-gen-koseki', 'status': 'DOCUMENTED', 'note': 'Requires unbroken certified birth/marriage chain from applicant back to the ancestor.'},
            {'name': 'Family Buddhist Temple (Danna-dera) — Kakocho (過去帳) & Gravestone Kaimyo', 'status': 'DOCUMENTED', 'note': 'Primary bridge before 1886/1872; records death date, age, posthumous Buddhist name (kaimyo), and household head.'},
            {'name': 'Tokugawa Shumon Ninbetsu Aratamecho (宗門人別改帳, 1660s-1871)', 'status': 'DOCUMENTED', 'note': 'Edo-period temple-census registers surviving in prefectural archives & university collections.'},
            {'name': 'JACAR — Japan Center for Asian Historical Records (jacar.go.jp)', 'status': 'DOCUMENTED', 'note': 'Pre-1945 diplomatic, military, passport & colonial archives (interactive web portal).'},
            {'name': 'Densho Koseki Retrieval Service (densho.org/koseki/)', 'status': 'DOCUMENTED', 'note': 'Assists Nikkei descendants with bilingual Koseki applications and translations.'},
        ],
    },
    'okinawan-ryukyuan': {
        'title': 'Okinawan (Uchinanchu / Ryukyuan) Lineages & 1945 Koseki-Loss Workarounds',
        'key_anchor': 'Pre-1945 Honseki (Son / Aza), Monchu clan book (Kafu), and overseas Hawaii/Peru/Brazil emigration files.',
        'battle_of_okinawa_1945_reality': (
            'During the April-June 1945 Battle of Okinawa, ~80-90% of municipal Koseki offices were destroyed (especially '
            'central and southern Okinawa: Naha, Shuri, Itoman, Haebaru, Ginowan, Chatan). Postwar reconstructed Kari-koseki '
            '(1945-1946 USCAR era) rely on survivor testimony and often omit pre-war emigrants.'
        ),
        'ordered_workaround_stack': [
            '1. Run `nara-wra-internment` (US WRA-26 & Honolulu/Seattle/SF manifests) and `ia-jp-kr-diaspora --scope okinawan-hawaiian` FIRST to recover the pre-1945 son (village) and aza (hamlet).',
            '2. Query Okinawa Prefectural Archives & JICA Yokohama Japanese Overseas Migration Museum passport/emigration rolls (1899-1939 emigrants to Hawaii, US, Peru, Brazil, Philippines, Saipan/Micronesia).',
            '3. Trace Monchu (門中) patrilineal clan associations, surviving Kafu (家譜) family genealogies (especially Shuri/Naha/Kumemura lineages digitized at University of the Ryukyus / Okinawa Prefectural Library), and turtle-back tomb (kamekokobaka) inscriptions.',
            '4. Request the postwar 1945-1946 reconstructed Koseki from the municipal office (noting possible survivor-recall gaps for overseas relatives), and check surviving outer-island/northern Yanbaru books.',
        ],
        'documented_archives': [
            {'name': 'Okinawa Prefectural Archives & JICA Overseas Migration Museum (Yokohama)', 'status': 'DOCUMENTED', 'note': 'Pre-war passport ledgers & Okinawa-ken Kaigai Ijushi emigrant lists.'},
            {'name': 'Monchu (門中) Associations & University of the Ryukyus / Naha City Museum Kafu Collections', 'status': 'DOCUMENTED', 'note': 'Surviving Ryukyu Kingdom-era and modern clan genealogies.'},
            {'name': 'Hawaii Okinawa Center / United Okinawan Association of Hawaii (HUOA)', 'status': 'DOCUMENTED', 'note': 'Sonjinkai (village-association) rosters & family histories bridging Hawaii back to exact Okinawa son/aza.'},
        ],
    },
    'nikkei-americas-hawaii': {
        'title': 'Nikkei Diaspora — US Mainland, Hawaii, Canada, Peru & Brazil',
        'key_anchor': 'WRA Form 26 / Alien Registration / HSPA Plantation Cards / Kasato Maru & Callao Manifests -> Honseki.',
        'verified_cli_tools': [
            'nara-wra-internment (RG 210 WRA all 10 camps + RG 85 Honolulu/Seattle/SF manifests)',
            'ia-jp-kr-diaspora --scope nikkei-us-wra / okinawan-hawaiian / latin-america-nikkei',
        ],
        'country_corridors': {
            'United States & Hawaii': [
                'NARA RG 210 WRA Form 26 & Individual Evacuee Case Files (120,000+ incarcerees across Manzanar, Tule Lake, Heart Mountain, Poston, Rohwer, Gila River, Minidoka, Topaz, Jerome, Amache) — VERIFIED via `nara-wra-internment`.',
                'DOJ Enemy Alien Internment (Crystal City TX, Santa Fe NM, Fort Missoula MT, Lordsburg NM — RG 389 / RG 85) for Issei community leaders & Peruvian-Japanese deportees.',
                'Hawaii Sugar Planters Association (HSPA) Plantation Archives (UH Manoa) & Japanese Consulate Honolulu registration cards (DOCUMENTED).',
                'Densho Digital Repository (ddr.densho.org — DOCUMENTED interactive web search; blocks automated HTTP bots with 403).',
            ],
            'Canada': [
                'Library and Archives Canada RG 117 Office of the Custodian of Enemy Property & 1947 Bird Commission claims (1942 BC coastal uprooting, Steveston/Vancouver Island) — DOCUMENTED.',
                'Nikkei National Museum & Cultural Centre (Burnaby, BC) — DOCUMENTED.',
            ],
            'Peru & Brazil': [
                'Brazil: 1908 Kasato Maru onward — Arquivo Publico do Estado de Sao Paulo & Museu Historico da Imigracao Japonesa no Brasil (Sao Paulo) preserve original ship/landing family cards with exact Japanese prefecture, gun, mura & household relationships (DOCUMENTED).',
                'Peru: 1899 Sakura Maru onward — Callao/Lima passenger manifests & WWII US-run deportation files of ~1,800 Peruvian Japanese interned at Crystal City / Seabrook TX (search NARA RG 85/389 & INS files!).',
                'JICA Yokohama Overseas Migration Museum & Diplomatic Archives of MOFA Japan (Pre-war Passport Ledgers) — DOCUMENTED.',
            ],
        },
    },
    'korean-hojeok-jokbo': {
        'title': 'Korean Hojeok / Jejeok Deungbon, 1909 Minjeokbu & Jokbo',
        'key_anchor': 'Exact Bon-gwan (ancestral clan seat) + Hanja surname + 1909 Minjeokbu / Jejeok Deungbon.',
        'record_tiers': [
            '1. Gajok Gwangye Jeungmyeongseo (2008-present): Individual-centered Family Relations Certificates after abolition of the patrilineal Hoju system.',
            '2. Jejeok Deungbon (제적등본, 1909-2007 closed family registers): Maintained by South Korean municipal offices (gu/gun/eup/myeon) and Korean Consulates abroad. Tracks 4-5 generations back to the 1909 Minjeokbu and 1923 colonial Joseon Hojeok (using Japanese Taisho/Showa eras in 1910-1945!).',
            '3. Joseon Hogu Danja / Hojeok Daejang (17th-19th c. triennial household registers): Surviving volumes at Seoul National University Kyujanggak, Academy of Korean Studies (Jangseogak), and regional archives.',
            '4. Jokbo (족보 / Clan Genealogy Books): Held by FamilySearch (digitized Korean genealogies), National Library of Korea, and Jongchinhoe clan associations.',
        ],
        'anti_myth_firewalls': [
            'LATE-JOSEON JOKBO FORGERY FIREWALL: Never trust pre-1900 aristocratic Yangban Jokbo links without corroboration from 1909 Minjeokbu, Hogu Danja, or local Bangmok — 18th-19th c. commoners routinely purchased/forged Jokbo entries!',
            'NORTH KOREAN BON-JEOK: Post-1945 northern hometowns rely on pre-1945 colonial records or South Korea\'s post-war reconstructed North-domiciled family registers (Special Act registers in Seoul).',
        ],
        'documented_archives': [
            {'name': 'South Korean Municipal Offices / Consulates (Jejeok Deungbon & Family Relations Registry)', 'status': 'DOCUMENTED', 'note': 'Restricted to eligible family members/descendants with identity & relationship proof.'},
            {'name': 'FamilySearch Korean Genealogies (Jokbo) & National Library of Korea (nl.go.kr)', 'status': 'DOCUMENTED', 'note': 'Massive digitized Jokbo microfilm/scans requiring Hanja + Bon-gwan + Pa (sub-branch).'},
        ],
    },
    'korean-adoptee-ncrc-separated': {
        'title': 'Korean Overseas Adoptees (July 19, 2025 NCRC Reform) & Korean War Separated Families',
        'key_anchor': 'NCRC / KAdoption Unified Archive (transferred July 19, 2025) + Receiving-Country Immigration File + Korean Red Cross.',
        'major_july_2025_reform': {
            'effective_date': '2025-07-19',
            'summary': (
                'Effective July 19, 2025, under South Korea\'s revised Special Act on Adoption, private adoption agencies '
                '(Holt, KSS, ESWS, SWS) transferred historical domestic and intercountry adoption records to the public '
                'National Center for the Rights of the Child (NCRC). Adoptees now submit Adoption Information Disclosure '
                'Petitions through NCRC / KAdoption as a single government archive, which manages mediated birth-family consent outreach!'
            ),
            'status': 'DOCUMENTED',
        },
        'ordered_steps': [
            '1. Korean Overseas Adoptees: File an Adoption Information Disclosure Petition through NCRC (ncrc.or.kr) / KAdoption (kadoption.or.kr/en/) under the unified post-July 19, 2025 public archive.',
            '2. Simultaneously pull your Receiving-Country Immigration File (e.g. USCIS FOIA / A-File or N-560 Certificate of Citizenship file in the US), which often preserves original Korean birth/orphanage summaries, Korean passport numbers, medical forms, and unredacted agency memos.',
            '3. Korean War Separated Families (1950-1953): Register/search via Korean Red Cross & South Korean Ministry of Unification Integrated Information System for Separated Families (unikorea.go.kr), and cross-check the 1983 KBS Finding Dispersed Families UNESCO Memory of the World archive.',
            '4. Pair DNA testing carefully with the NCRC consent framework; remember living birth-parent privacy protections.',
        ],
        'documented_archives': [
            {'name': 'National Center for the Rights of the Child (NCRC — ncrc.or.kr/ncrc_en/main.do)', 'status': 'DOCUMENTED', 'note': 'Unified public custodian of Korean adoption files since July 19, 2025.'},
            {'name': 'KAdoption Portal (kadoption.or.kr/en/)', 'status': 'DOCUMENTED', 'note': 'Official bilingual portal for Adoption Information Disclosure Petitions & birth-family mediation.'},
            {'name': 'Korean Red Cross & Ministry of Unification Separated Families Registry (unikorea.go.kr)', 'status': 'DOCUMENTED', 'note': 'Official 1950-1953 Korean War separated-family & video-letter registry.'},
            {'name': 'USCIS FOIA / Genealogy Program (A-Files & N-560 Citizenship Files)', 'status': 'DOCUMENTED', 'note': 'Preserves US arrival & orphanage paperwork for US-adopted Korean children.'},
        ],
    },
    'koryo-saram-soviet-korean': {
        'title': 'Koryo-saram (Soviet Koreans) — 1863-1937 Russian Far East & 1937 Deportation to Central Asia',
        'key_anchor': 'Primorye/Ussuri village + Russian Orthodox baptismal name + 1937 NKVD Uzbekistan/Kazakhstan deportation file.',
        'historical_timeline': [
            '1863-1917: Koreans (mostly from northern Hamgyong provinces) settled Primorye / South Ussuri Krai (Posyet, Vladivostok, Nikolsk-Ussuriysky, Spassk, Suifun). Many baptized into Russian Orthodoxy, taking Russian given names (Ivan, Pyotr, Maria) + Korean surnames.',
            'Sept-Oct 1937 (NKVD Order No. 00593): Stalin\'s regime forcibly deported ~172,000 ethnic Koreans from the Soviet Far East by freight rail to Uzbekistan (Tashkent Oblast, Samarkand, Fergana) and Kazakhstan (Kyzylorda, Ushtobe, Almaty).',
            '1937-1938 Great Terror: Thousands of Koryo-saram educators, kolkhoz chairs, and soldiers were arrested/executed concurrently — documented in NKVD repression files!',
            'Sakhalin Koreans (Karafuto, distinct track): ~43,000 southern Koreans mobilized to Japanese-ruled South Sakhalin (1905-1945) and stranded after August 1945 Soviet control — trace via Sakhalin/Japanese Karafuto & Korean Red Cross repatriation records.',
        ],
        'cyrillic_surname_shift_warning': (
            'Search Russian/Kazakh/Uzbek archives under BOTH Korean and Cyrillic forms: '
            'Kim->Ким, Park->Пак, Lee->Ли, Choi->Цой (Tsoi/Tsoy!), Jeong->Тен (Ten) / Чон, '
            'Lim->Лим (Lim), Cho->Дё (Dyo) / Чо, Oh->Огай (Ogai) / О, Kang->Кан, Han->Хан, Shin->Шин.'
        ),
        'documented_archives': [
            {'name': 'RGIA DV (Russian State Historical Archive of the Far East, Vladivostok)', 'status': 'DOCUMENTED', 'note': '1863-1922 Primorye Korean settlement lists, Russian Orthodox metrical books & Tsarist citizenship records.'},
            {'name': 'Central State Archives of Kazakhstan (Almaty) & Uzbekistan (Tashkent) + MVD Rehabilitation Files', 'status': 'DOCUMENTED', 'note': '1937 special-settlement (spetsposelenie) train echelon lists & post-1991 Rehabilitation certificates.'},
            {'name': 'OpenList (openlist.wiki) / Memorial Victims of Political Terror (lists.memo.ru)', 'status': 'DOCUMENTED', 'note': '1937-1938 Great Terror Koryo-saram arrest & execution dossiers.'},
            {'name': 'Sakhalin Regional Archive & Korean Red Cross Sakhalin Korean Repatriation Records', 'status': 'DOCUMENTED', 'note': 'For Karafuto (post-1945 Sakhalin) Korean lines rather than 1937 Far East deportees.'},
        ],
    },
    'zainichi-korean': {
        'title': 'Zainichi Koreans in Japan — Alien Registration (1947-2012) & 1940 Soshi-kaimei Trap',
        'key_anchor': 'Japanese Alien Registration Card (Gaikokujin Torokugenpyo) + Japanese tsumei alias + Korean Bon-jeok.',
        'critical_traps': [
            '1940 SOSHI-KAIMEI (創氏改名) TRAP: Under 1939-1940 colonial ordinances, Koreans adopted Japanese-style surnames (e.g., Kaneyama/Kaneda for Kim; Arai/Boku for Park; Iwamoto/Kiyomoto for Lee). Postwar Zainichi often continued using Japanese tsumē (aliases) in daily life.',
            '1952 SAN FRANCISCO PEACE TREATY: Zainichi Koreans lost Japanese nationality on April 28, 1952; pre-1945 births/marriages in Korea sit in Korean Hojeok/Jejeok (NOT Japanese Koseki!), while post-1947 life in Japan sits in Alien Registration records.',
        ],
        'ordered_steps': [
            '1. Request deceased ancestor\'s historical Alien Registration Card (閉鎖外国人登録原票 / Heisa Gaikokujin Torokugenpyo, 1947-2012) from Japan\'s Immigration Services Agency (ISA / Shutsunyukoku Zairyu Kanricho) via personal information disclosure! It records exact Korean bon-jeok (ancestral hometown), Japanese tsumei, entry date to Japan, family members, and photo.',
            '2. Once Korean bon-jeok (often Jeju-do, Gyeongsangnam-do, Jeollanam-do) is recovered, request the pre-1945 / postwar Jejeok Deungbon from South Korea (via Consulate or municipal hall).',
            '3. If the ancestor naturalized as Japanese (Kika), check Kanpo (Official Gazette of Japan) for naturalization notices and then request the newly created Japanese Koseki (which records prior Korean surname & nationality!).',
            '4. For 1959-1984 North Korea repatriation (Kikoku Jigyo from Niigata to Chongjin), check Japanese Red Cross & ICRC Niigata embarkation archives.',
        ],
        'documented_archives': [
            {'name': 'Immigration Services Agency of Japan (ISA) — Closed Alien Registration Records (1947-2012)', 'status': 'DOCUMENTED', 'note': 'Goldmine primary source for deceased Zainichi ancestors; requested by relatives with proof of kinship.'},
            {'name': 'Kanpo (Official Gazette of Japan) — Naturalization (Kika) Notices', 'status': 'DOCUMENTED', 'note': 'Lists former nationality, address, prior Korean/tsumei name, and naturalized Japanese name.'},
            {'name': 'South Korean Consulates / Municipal Jejeok Deungbon & Jeju 4.3 Incident Archives (if Jeju origin)', 'status': 'DOCUMENTED', 'note': 'Bridges colonial-era Korean origin (many Zainichi migrated from Jeju & southern provinces 1920s-1949).'},
            {'name': 'Japanese Red Cross / ICRC Niigata 1959-1984 Repatriation Lists', 'status': 'DOCUMENTED', 'note': 'For families separated during the DPRK repatriation program.'},
        ],
    },
}


def cmd_route_lineage(args: argparse.Namespace) -> dict[str, Any]:
    lineage = args.lineage.strip().lower()
    pb = dict(LINEAGE_PLAYBOOKS[lineage])
    pb['status'] = 'DETERMINISTIC_OK'
    pb['lineage'] = lineage
    if args.year is not None:
        yr = args.year
        notes: list[str] = []
        if yr < 1873:
            notes.append(f'{yr}: Pre-Gregorian lunisolar calendar in Japan (switched 1873-01-01) and Korea (switched 1896-01-01).')
        if 1910 <= yr <= 1945:
            notes.append(f'{yr}: Japanese colonial rule in Korea; Korean Hojeok records used Japanese era years (Meiji 43 -> Taisho -> Showa 20).')
        if 1940 <= yr <= 1945:
            notes.append(f'{yr}: Soshi-kaimei (1940-1945) era — check BOTH Korean surname and Japanese sōshi/tsūmei!')
        if 1942 <= yr <= 1946:
            notes.append(f'{yr}: US WRA Japanese-American Incarceration (RG 210 Form WRA-26) & Peruvian-Japanese DOJ internment active.')
        if yr == 1945:
            notes.append('1945: Battle of Okinawa (Apr-Jun 1945) destroyed ~80-90% of Okinawan Koseki; August 1945 Korean liberation & Sakhalin partition.')
        if 1950 <= yr <= 1953:
            notes.append(f'{yr}: Korean War (1950-1953) — check Korean Red Cross / unikorea.go.kr Separated Families & southern/Jeju refugee movements.')
        if yr == 1937:
            notes.append('1937: Stalin NKVD Order No. 00593 deported ~172,000 Koryo-saram from Soviet Far East to Uzbekistan & Kazakhstan.')
        pb['year_context'] = {'year': yr, 'notes': notes or [f'{yr}: Check standard era conversion via `convert-jp-kr-era`.']}
    return pb


# =============================================================================
# Output & Argument Parser
# =============================================================================
def write_output(data: dict[str, Any], output_path: str | None) -> None:
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        print(f'Success! Data written to: {output_path}')
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Japanese, Okinawan (Uchinanchu) & Korean Genealogy CLI (stdlib-only, 1 req/s fcntl rate-limited)',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. nara-wra-internment
    p_nara = sub.add_parser(
        'nara-wra-internment',
        help='Search NARA Catalog v3 scoped to RG 210 WRA Japanese-American Internment (1942-1946) & Honolulu/Seattle/SF manifests',
    )
    p_nara.add_argument('--query', default='', help='Search terms, e.g. "Manzanar", "WRA-26", "Shimabukuro", "Honolulu"')
    p_nara.add_argument('--naid', default=None, help='Optional exact NARA National Archives Identifier')
    p_nara.add_argument(
        '--camp',
        default='all',
        choices=['all'] + list(WRA_CAMPS.keys()),
        help='Optional WRA camp filter (default all)',
    )
    p_nara.add_argument(
        '--scope',
        default='wra-rg210',
        choices=list(NARA_SCOPE_PRESETS.keys()),
        help='NARA scope preset (default wra-rg210)',
    )
    p_nara.add_argument('--record-group', default=None, help='Optional NARA Record Group override (e.g. 210, 85, 389, 59)')
    p_nara.add_argument('--online-only', action='store_true', help='Filter to records with digitized online objects')
    p_nara.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_nara.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_nara.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 2. ia-jp-kr-diaspora
    p_ia = sub.add_parser(
        'ia-jp-kr-diaspora',
        help='Search Internet Archive for Issei/Nisei/Nikkei, Okinawan-Hawaiian, Peruvian/Brazilian Nikkei & Korean-American texts',
    )
    p_ia.add_argument('--query', required=True, help='Search terms, e.g. "Manzanar", "Okinawa", "Korean National Association"')
    p_ia.add_argument(
        '--scope',
        default='all',
        choices=list(IA_SCOPE_CLAUSES.keys()),
        help='Diaspora scope (default all)',
    )
    p_ia.add_argument('--sort', default='relevance', choices=['relevance', 'downloads', 'date'], help='Sort order (default relevance)')
    p_ia.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_ia.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_ia.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 3. wikidata-jp-kr-places
    p_wd = sub.add_parser(
        'wikidata-jp-kr-places',
        help='Resolve Japanese Honseki prefectures/han/municipalities and Korean Bon-gwan clan seats in ja, ko, ryu, Hanja/Kanji & en + P625 coords',
    )
    p_wd.add_argument('--query', required=True, help='Place or clan seat name, e.g. "Gimhae", "Okinawa", "Gyeongju", "Hiroshima"')
    p_wd.add_argument('--language', default='en', help='Primary search language (default en; also ja, ko, etc.)')
    p_wd.add_argument('--kind', default='any', choices=['any', 'place', 'person'], help='Filter entity kind (default any)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15, default 5)')
    p_wd.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 4. convert-jp-kr-era
    p_era = sub.add_parser(
        'convert-jp-kr-era',
        help='Convert Japanese Imperial Eras (Tenpo 1830 through Reiwa) and Korean Eras (Dangi, Gwangmu, Yunghee, etc.) <-> Western years',
    )
    p_era.add_argument(
        '--era',
        required=True,
        help='tenpo, koka, kaei, ansei, manen, bunkyu, genji, keio, meiji, taisho, showa, heisei, reiwa, dangi, geonyang, gwangmu, yunghee, provisional-rok, or western',
    )
    p_era.add_argument('--year', type=int, required=True, help='Era year or Western year (e.g. 17 for Showa 17, 4278 for Dangi 4278)')
    p_era.add_argument('--month', type=int, default=None, help='Optional month (1-12) for exact transition-date checks')
    p_era.add_argument('--day', type=int, default=None, help='Optional day (1-31) for exact transition-date checks')
    p_era.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 5. analyze-jp-okinawan-kr-name
    p_name = sub.add_parser(
        'analyze-jp-okinawan-kr-name',
        help='Okinawan vs Mainland Japanese surname detector (1945 Koseki-loss & Muko-yoshi alerts) & Korean Bon-gwan / Hangryeol / Jokbo analyzer',
    )
    p_name.add_argument('--surname', required=True, help='Surname in Latin, Kanji, Hangul, or Hanja (e.g. "Shimabukuro", "Kaneshiro", "Rhee")')
    p_name.add_argument(
        '--group',
        default='all',
        choices=['japanese', 'okinawan', 'korean', 'all'],
        help='Analysis group (default all)',
    )
    p_name.add_argument('--given-name', default=None, help='Optional given name for Korean Hangryeol generation-syllable guidance')
    p_name.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 6. route-lineage
    p_route = sub.add_parser(
        'route-lineage',
        help='Deep VERIFIED vs DOCUMENTED archival playbooks across all 7 Japanese, Okinawan & Korean lineages',
    )
    p_route.add_argument(
        '--lineage',
        required=True,
        choices=list(LINEAGE_PLAYBOOKS.keys()),
        help='Target lineage playbook',
    )
    p_route.add_argument('--year', type=int, default=None, help='Optional event year for calendar/colonial/war/deportation alerts')
    p_route.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 7. japan-search (LIVE Japan Search 30M+ Cross-Archive API)
    p_jps = sub.add_parser(
        'japan-search',
        help='LIVE query of Japan Search Cross-Archive API (30M+ National Diet Library, National Archives, Okinawan & prefectural items)',
    )
    p_jps.add_argument('--query', required=True, help='Keyword in Japanese Kanji/Kana or Romaji (e.g., "沖縄 戸籍", "広島 移民", "Shimabukuro")')
    p_jps.add_argument('--limit', type=int, default=10, help='Maximum items to return (1-50, default 10)')
    p_jps.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    return parser


def cmd_japan_search(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(int(args.limit), 50))
    params = urllib_parse.urlencode({'keyword': args.query.strip(), 'size': str(limit)})
    url = f'https://jpsearch.go.jp/api/item/search/jps-cross?{params}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    items = []
    for entry in payload.get('list') or []:
        c = entry.get('common') or {}
        iid = entry.get('id', '')
        items.append({
            'id': iid,
            'title': c.get('title'),
            'contributor': c.get('contributor') or [],
            'temporal': c.get('temporal') or [],
            'spatial': c.get('spatial') or [],
            'coordinates': c.get('coordinates'),
            'category': c.get('category') or [],
            'rights': c.get('contentsRightsType'),
            'item_url': c.get('linkUrl') or (f'https://jpsearch.go.jp/item/{iid}' if iid else ''),
            'image_urls': c.get('contentsUrl') or [],
        })
    return {
        'tool': 'japan-search',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'query': args.query,
        'total_hits': payload.get('hit', len(items)),
        'returned': len(items),
        'items': items,
        'tip': 'Query in Kanji (prefecture, han, village, clan, or 移民/名簿/系図) for highest recall across NDL, National Archives of Japan & Okinawan repositories.',
    }


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'nara-wra-internment':
            data = cmd_nara_wra_internment(args)
        elif args.command == 'ia-jp-kr-diaspora':
            data = cmd_ia_jp_kr_diaspora(args)
        elif args.command == 'wikidata-jp-kr-places':
            data = cmd_wikidata_jp_kr_places(args)
        elif args.command == 'convert-jp-kr-era':
            data = cmd_convert_jp_kr_era(args)
        elif args.command == 'analyze-jp-okinawan-kr-name':
            data = cmd_analyze_jp_okinawan_kr_name(args)
        elif args.command == 'route-lineage':
            data = cmd_route_lineage(args)
        elif args.command == 'japan-search':
            data = cmd_japan_search(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
