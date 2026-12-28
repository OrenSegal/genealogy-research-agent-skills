#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Arab, Levantine, Egyptian, Gulf, Iraqi & Maghreb Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  nara-mahjar           Search NARA Catalog v3 scoped to Arab/Syrian/Lebanese/
                        Palestinian/Yemeni/Egyptian Mahjar immigration, consular &
                        naturalization records
  europeana-mena        Search Europeana v2 for French Maghreb (Algeria, Tunisia,
                        Morocco), Ottoman Levant & Egyptian archival holdings
  ia-arab-mena          Search Internet Archive for Syrian-American / Al-Hoda
                        directories, Egypt/Sudan/Aden/Gulf gazetteers, Ottoman
                        Salnames & Maghreb colonial annals
  wikidata-mena-places  Resolve historical/modern Arabic, French, Ottoman, Amazigh
                        & English place names across MENA + P625 coordinates

Deterministic offline forensic, calendar & routing subcommands:
  hijri-date-convert    Exact Islamic Lunar Hijri (Qamari tabular) <-> Gregorian
                        <-> Julian <-> Coptic (13-month AM) <-> Ottoman Rumi
  decode-arab-names     Arabic Nasab patronymic chain parser, Amazigh Ait/Ould &
                        Coptic stem decoder + Mahjar surname shift expander
  route-mena-region     Deep VERIFIED vs DOCUMENTED archival playbooks across
                        all 7 MENA & Eastern Christian/Druze/Amazigh regions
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

LOCK_FILE = '/tmp/arab_mena_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyArabMenaCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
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
# 1. nara-mahjar (NARA Catalog v3)
# =============================================================================
NARA_SCOPE_PRESETS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Arab, Syrian, Lebanese, Palestinian, Yemeni & Egyptian Mahjar across NARA',
        'query_suffix': 'Syrian Lebanese Arab Palestine Egypt Yemen',
        'default_rg': '',
    },
    'immigration-naturalization': {
        'label': 'US INS ship manifests, border crossings & naturalization records (RG 85)',
        'query_suffix': 'Syrian immigration',
        'default_rg': '85',
    },
    'consular-levant-egypt': {
        'label': 'US State Dept consular dispatches: Beirut, Damascus, Aleppo, Jerusalem, Cairo, Alexandria (RG 59 / RG 84)',
        'query_suffix': 'Beirut consulate',
        'default_rg': '59',
    },
    'yemen-gulf-aden': {
        'label': 'Yemeni, Aden, Red Sea & Arabian Gulf maritime/consular records',
        'query_suffix': 'Aden Yemen Arabia',
        'default_rg': '59',
    },
    'palestine-jordan': {
        'label': 'Jerusalem, Jaffa, Haifa & Transjordan consular/passport/relief records',
        'query_suffix': 'Jerusalem Palestine',
        'default_rg': '59',
    },
}

_NARA_CLEAN_RE = re.compile(r'[^A-Za-z0-9\s\-\.\']+')


def _clean_nara_query(text: str) -> str:
    """Sanitize NARA query keywords so NARA's WAF does not reject Boolean punctuation."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_mahjar(args: argparse.Namespace) -> dict[str, Any]:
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
        clean_q = _clean_nara_query(raw_query)
        low = clean_q.lower()
        if scope == 'all':
            markers = (
                'syria', 'syrian', 'lebanon', 'lebanese', 'beirut', 'damascus',
                'aleppo', 'egypt', 'cairo', 'alexandria', 'palestine', 'jerusalem',
                'jaffa', 'iraq', 'baghdad', 'mosul', 'yemen', 'aden', 'morocco',
                'tangier', 'algiers', 'algeria', 'tunisia', 'tunis', 'libya',
                'tripoli', 'arab', 'mahjar', 'muscat', 'oman', 'bahrain', 'kuwait',
                'mahdi', 'khoury', 'haddad',
            )
            if any(m in low for m in markers):
                params['q'] = clean_q
            else:
                params['q'] = f'{clean_q} Syrian'
        else:
            # Append clean context word only if absent
            context_words = [w for w in preset['query_suffix'].split() if w.lower() not in low]
            params['q'] = f'{clean_q} {" ".join(context_words[:1])}'.strip() if context_words else clean_q
    else:
        raise ValueError('Provide --query (or --naid) for nara-mahjar')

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
        'mahjar_manifest_reminder': (
            'Pre-1920 US ship manifests usually record Lebanese/Syrian/Palestinian/Iraqi '
            'immigrants under "Turkey in Asia" or "Syria"; post-1920 French Mandate passports '
            'list "Syria" or "Grand Liban" (Lebanon).'
        ),
    }


# =============================================================================
# 2. europeana-mena (Europeana Search API v2)
# =============================================================================
EUROPEANA_REGION_CLAUSES: dict[str, str] = {
    'all': (
        '(Algeria OR Alger OR Algérie OR Tunisia OR Tunisie OR Morocco OR Maroc OR '
        'Egypt OR Egypte OR Cairo OR Alexandria OR Levant OR Beirut OR Damascus OR '
        'Syria OR Lebanon OR Palestine OR Jerusalem OR Baghdad OR Aden OR Tripoli)'
    ),
    'maghreb': '(Algeria OR Alger OR Algérie OR Oran OR Constantine OR Tunisia OR Tunisie OR Tunis OR Morocco OR Maroc OR Fez OR Tangier OR Tripoli OR Libya)',
    'levant': '(Syria OR Syrie OR Lebanon OR Liban OR Beirut OR Beyrouth OR Damascus OR Damas OR Aleppo OR Alep OR Palestine OR Jerusalem OR Jaffa OR Amman)',
    'egypt': '(Egypt OR Egypte OR Cairo OR Caire OR Alexandria OR Alexandrie OR Suez OR Nile OR Coptic OR Copte)',
    'gulf-iraq': '(Iraq OR Baghdad OR Mosul OR Basra OR Mesopotamia OR Aden OR Yemen OR Oman OR Muscat OR Bahrain OR Kuwait)',
}


def cmd_europeana_mena(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    region = args.region
    region_clause = EUROPEANA_REGION_CLAUSES[region]

    low_q = user_q.lower()
    region_markers = (
        'alger', 'tunis', 'moroc', 'maroc', 'libya', 'tripoli', 'egypt', 'cairo',
        'alexandr', 'copt', 'syria', 'syrie', 'leban', 'liban', 'beirut', 'beyrouth',
        'damasc', 'alep', 'palestin', 'jerusal', 'jaffa', 'iraq', 'baghdad', 'mosul',
        'basra', 'yemen', 'aden', 'oman', 'muscat', 'levant', 'maghreb',
    )
    if region == 'all' and any(m in low_q for m in region_markers):
        final_q = user_q
    else:
        final_q = f'({user_q}) AND {region_clause}'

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
        'region': region,
        'media_type': args.media_type,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 3. ia-arab-mena (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '(Syrian OR Lebanese OR Lebanon OR Syria OR Egypt OR Egyptian OR Sudan OR '
        'Palestine OR Iraq OR Mesopotamia OR Aden OR Yemen OR Muscat OR Bahrain OR '
        'Algeria OR Algerie OR Tunisia OR Tunisie OR Morocco OR Maroc OR '
        '"Al-Hoda" OR Salname OR Mahjar)'
    ),
    'mahjar-al-hoda': (
        '("Al-Hoda" OR "Syrian-American" OR "Syrian Business Directory" OR '
        '"Syrians in America" OR "Lebanese" OR "Brooklyn" OR "Mahjar")'
    ),
    'egypt-sudan': (
        '(Egypt OR Egyptian OR Cairo OR Alexandria OR Sudan OR Khartoum OR '
        'Coptic OR Almanac OR Gazetteer OR Directory)'
    ),
    'gulf-aden': (
        '(Aden OR Yemen OR Arabia OR "Persian Gulf" OR Oman OR Muscat OR '
        'Bahrain OR Kuwait OR Lorimer OR Gazetteer)'
    ),
    'ottoman-salname': (
        '(Salname OR Salnameh OR "سالنامه" OR Ottoman OR Vilayet OR Beirut OR '
        'Syria OR Suriye OR Aleppo OR Baghdad OR Basra OR Jerusalem)'
    ),
    'maghreb-colonial': (
        '(Algeria OR Algerie OR Algérie OR Oran OR Constantine OR Tunisia OR '
        'Tunisie OR Morocco OR Maroc OR Tangier OR Annuaire OR Indicateur)'
    ),
}


def cmd_ia_arab_mena(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    scope_clause = IA_SCOPE_CLAUSES[args.scope]
    low_q = user_q.lower()

    if args.scope == 'ottoman-salname' and 'salname' in low_q:
        full_q = f'{scope_clause} AND mediatype:texts'
    else:
        full_q = f'({user_q}) AND {scope_clause} AND mediatype:texts'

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
# 4. wikidata-mena-places (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'en', 'ar', 'fr', 'tr', 'ber', 'zgh', 'arz', 'ary', 'apc', 'de', 'it', 'es', 'he', 'el',
)

MENA_COUNTRY_QIDS = {
    'Q79',      # Egypt
    'Q822',     # Lebanon
    'Q858',     # Syria
    'Q810',     # Jordan
    'Q219060',  # State of Palestine
    'Q801',     # Israel (historical Palestine Ottoman/Mandate localities)
    'Q796',     # Iraq
    'Q805',     # Yemen
    'Q851',     # Saudi Arabia
    'Q842',     # Oman
    'Q817',     # Kuwait
    'Q398',     # Bahrain
    'Q846',     # Qatar
    'Q878',     # United Arab Emirates
    'Q1028',    # Morocco
    'Q262',     # Algeria
    'Q948',     # Tunisia
    'Q1016',    # Libya
    'Q1049',    # Sudan
    'Q1025',    # Mauritania
    'Q43',      # Turkey (Ottoman Cilicia/Alexandretta/Antakya/Mardin context)
    'Q794',     # Iran (Khuzestan/Gulf context)
}

HISTORICAL_MENA_CONTEXT: dict[str, dict[str, str]] = {
    'beirut': {
        'historical_names': 'Beirut (بيروت) / Beyrouth (French Mandate) / Vilayet of Beirut (1888–1918)',
        'archival_note': (
            'Capital of Ottoman Vilayet of Beirut (1888–1918, which stretched from Latakia to Nablus) and '
            'Grand Liban (1920) / Republic of Lebanon; core port for Mahjar departures via Marseille & Le Havre.'
        ),
    },
    'alexandria': {
        'historical_names': 'Alexandria (الإسكندرية / El-Iskandariya) / Alexandrie (French) / Alessandria (Italian)',
        'archival_note': (
            'Major cosmopolitan port of Khedivial/Royal Egypt; holds Egyptian Muslim civil & Dar al-Watha\'iq '
            'censuses (1848/1868/1882), Coptic Orthodox, Greek Orthodox, Italian, French & British consular registers.'
        ),
    },
    'cairo': {
        'historical_names': 'Cairo (القاهرة / Al-Qahira / Masr) / Le Caire',
        'archival_note': (
            'Houses Dar al-Watha\'iq al-Qawmiyya (Egyptian National Archives) and Coptic Orthodox Patriarchate '
            '(Abbasiya / Anba Rueiss); check historical quarters (Shubra, Harat al-Zuwayla, Bulaq, Masr al-Qadima).'
        ),
    },
    'damascus': {
        'historical_names': 'Damascus (دمشق / Al-Sham) / Damas / Şam (Ottoman)',
        'archival_note': 'Capital of Ottoman Syria Vilayet (Vilayet-i Suriye); key Hijaz Railway, Nüfus & Sharia court archive.',
    },
    'aleppo': {
        'historical_names': 'Aleppo (حلب / Halab) / Alep / Halep (Ottoman)',
        'archival_note': 'Capital of Ottoman Aleppo Vilayet (extended into Cilicia/Marash/Urfa/Antioch); major Melkite, Maronite, Syriac & Jewish hub.',
    },
    'jerusalem': {
        'historical_names': 'Jerusalem (القدس / Al-Quds) / Kudüs-i Şerif (Ottoman) / Jérusalem',
        'archival_note': 'Independent Ottoman Mutasarrifate (1872–1917); check FamilySearch Film/Catalog 4496121 Nüfus & Israel State Archives.',
    },
    'jaffa': {
        'historical_names': 'Jaffa (يافا / Yafa) / Yafa (Ottoman)',
        'archival_note': 'Primary Palestine port in Ottoman Jerusalem Mutasarrifate and British Mandate; Nüfus & UNRWA 1948 refugee origin rosters.',
    },
    'nablus': {
        'historical_names': 'Nablus (نابلس) / Nablus Sanjak',
        'archival_note': 'Rich Ottoman Sharia court sijills and 1876–1917 Nüfus registers (FamilySearch 4496121 / Jordan & Nablus archives).',
    },
    'baghdad': {
        'historical_names': 'Baghdad (بغداد) / Bağdad (Ottoman)',
        'archival_note': 'Ottoman Baghdad Vilayet Salnames, 1920s–1957 Iraqi civil Nufus & British Mandate IOR/FO files.',
    },
    'basra': {
        'historical_names': 'Basra (البصرة) / Basrah / Bussorah',
        'archival_note': 'Ottoman Basra Vilayet (which administratively included Kuwait & Al-Hasa until 1913) and British India Office Gulf files.',
    },
    'aden': {
        'historical_names': 'Aden (عدن)',
        'archival_note': 'British Aden Settlement/Presidency (1839–1937 under Bombay Presidency, then Aden Colony 1937–1967); records in BL IOR/R/20.',
    },
    'algiers': {
        'historical_names': 'Algiers (الجزائر / Al-Jaza\'ir) / Alger (French)',
        'archival_note': 'French Algeria Départements (1848–1962); check ANOM état civil (1830–1904+ digitized) & 1882 Loi sur l\'état civil indigène.',
    },
    'oran': {
        'historical_names': 'Oran (وهران / Wahran) / Département d\'Oran',
        'archival_note': 'ANOM French Algeria civil records (large Algerian, French, Spanish & Moroccan border populations).',
    },
    'constantine': {
        'historical_names': 'Constantine (قسنطينة / Qasantina) / Cirta',
        'archival_note': 'Eastern French Algeria Département de Constantine; ANOM état civil & Kabyle/Chaoui Aït tribal records.',
    },
    'tunis': {
        'historical_names': 'Tunis (تونس)',
        'archival_note': 'French Protectorate of Tunisia (1881–1956); civil status, Beylical *Medjba* tax rolls (1856+) & Nantes CADN consular records.',
    },
    'fez': {
        'historical_names': 'Fez / Fès (فاس / Fas)',
        'archival_note': 'Imperial Moroccan city; *adoul* notarial marriage/inheritance acts (*rusum*), Sharia qadi archives & French Protectorate CADN.',
    },
    'tangier': {
        'historical_names': 'Tangier (طنجة / Tanja) / Tanger (French) / Tánger (Spanish)',
        'archival_note': 'International Zone (1923–1956); multi-consular NARA RG 59/84, UK FO, Spanish & French diplomatic registers.',
    },
    'zahle': {
        'historical_names': 'Zahlé (زحلة) / Zahleh',
        'archival_note': 'Largest Greek Melkite Catholic hub in the Bekaa Valley; strong 1880–1930 Mahjar migration to Brazil, Argentina, Mexico & US.',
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


def cmd_wikidata_mena_places(args: argparse.Namespace) -> dict[str, Any]:
    lang = (args.language or 'en').strip() or 'en'
    limit = max(1, min(15, args.limit))
    search_limit = min(25, max(limit * 4, 15))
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
    hist_hint = HISTORICAL_MENA_CONTEXT.get(norm_q)

    if not qids:
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'query': args.query,
            'language': lang,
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
    for qid in qids[:25]:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P31', 'P131', 'P17', 'P485'):
            ref_qids.update(_extract_claim_qids(claims, prop)[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_params = urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': f'{lang}|en|ar|fr|tr',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        ref_ents = ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}
        for r_qid, r_ent in ref_ents.items():
            lbl = _pick_label(r_ent, (lang, 'en', 'ar', 'fr', 'tr'))
            if lbl:
                ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict[str, str | None]]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = tuple(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    candidates: list[tuple[int, dict[str, Any]]] = []
    for idx, qid in enumerate(qids):
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p31 = _extract_claim_qids(claims, 'P31')
        p17 = _extract_claim_qids(claims, 'P17')
        if 'Q5' in p31:
            continue

        is_mena = any(c in MENA_COUNTRY_QIDS for c in p17)
        has_coords = _extract_coord(claims) is not None
        if args.mena_only and not is_mena:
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
        for sk in ('enwiki', 'arwiki', 'frwiki', 'trwiki', 'arzwiki', 'arywiki'):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_lang = sk.replace('wiki', '')
                title_enc = urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
                wiki_urls[sk] = f'https://{wiki_lang}.wikipedia.org/wiki/{title_enc}'

        item_out: dict[str, Any] = {
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': _pick_label(ent, lang_order),
            'description': _pick_desc(ent, lang_order),
            'is_mena_country_match': is_mena,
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
        # Rank MENA country matches + coordinates before homonyms outside MENA (e.g., Alexandria, Egypt vs Romania)
        score = (0 if is_mena else 100) + (0 if has_coords else 20) + idx
        candidates.append((score, item_out))

    candidates.sort(key=lambda pair: pair[0])
    results = [item for _, item in candidates[:limit]]

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
        'query': args.query,
        'language': lang,
        'mena_only': bool(args.mena_only),
        'historical_context': hist_hint,
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# 5. hijri-date-convert (Hijri Qamari <-> Gregorian <-> Julian <-> Coptic <-> Rumi)
# =============================================================================
WEEKDAYS_FROM_JDN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

HIJRI_MONTHS = [
    'Muharram', 'Safar', "Rabi' al-Awwal", "Rabi' al-Thani",
    'Jumada al-Ula', 'Jumada al-Akhirah', 'Rajab', "Sha'ban",
    'Ramadan', 'Shawwal', "Dhu al-Qi'dah", 'Dhu al-Hijjah',
]

COPTIC_MONTHS = [
    'Tout (Thout)', 'Baba (Paopi)', 'Hator (Hathor)', 'Kiahk (Koiak)',
    'Toba (Tobi)', 'Amshir (Meshir)', 'Baramhat (Paremhat)', 'Baramouda (Parmouti)',
    'Bashans (Pashons)', 'Paona (Paoni)', 'Epep (Epip)', 'Mesra (Mesori)',
    'Pi Kogi Enavot (El-Nesi / Epagomenal)',
]

RUMI_MONTHS = [
    'Mart (March)', 'Nisan (April)', 'Mayıs (May)', 'Haziran (June)',
    'Temmuz (July)', 'Ağustos (August)', 'Eylül (September)', 'Teşrin-i Evvel (October)',
    'Teşrin-i Sani (November)', 'Kanun-ı Evvel (December)', 'Kanun-ı Sani (January)', 'Şubat (February)',
]


def gregorian_to_jdn(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - y_adj // 100 + y_adj // 400 - 32045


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


def julian_to_jdn(y: int, m: int, d: int) -> int:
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


# Islamic Lunar Hijri (Qamari) — Fatimid/Misri Civil Tabular 30-year cycle:
# Epoch: 1 Muharram 1 AH = 16 July 622 CE Julian = JDN 1948440
# Leap years in 30-yr cycle: {2, 5, 8, 10, 13, 16, 19, 21, 24, 27, 29} -> ((11*y + 11) % 30) < 11
# Benchmark verified: 1314-01-01 AH == 1896-06-12 Greg & 1448-01-01 AH == 2026-06-16 Greg
HIJRI_EPOCH_JDN = 1948440
HIJRI_LEAP_SET = {2, 5, 8, 10, 13, 16, 19, 21, 24, 27, 29}


def is_hijri_leap(iy: int) -> bool:
    return (iy % 30) in HIJRI_LEAP_SET


def hijri_month_days(iy: int, im: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Hijri month: {im}')
    if im % 2 == 1:
        return 30
    if im == 12 and is_hijri_leap(iy):
        return 30
    return 29


def hijri_to_jdn(iy: int, im: int, iday: int) -> int:
    if iy < 1:
        raise ValueError(f'Hijri year must be >= 1 (got {iy})')
    max_d = hijri_month_days(iy, im)
    if not (1 <= iday <= max_d):
        raise ValueError(f'Invalid Hijri day {iday} for {iy:04d}-{im:02d} (max {max_d})')
    cycles, rem = divmod(iy - 1, 30)
    leaps_in_rem = sum(1 for r in range(1, rem + 1) if r in HIJRI_LEAP_SET)
    year_start = HIJRI_EPOCH_JDN + cycles * 10631 + rem * 354 + leaps_in_rem
    month_days = 29 * (im - 1) + (im // 2)
    return year_start + month_days + (iday - 1)


def jdn_to_hijri(jdn: int) -> tuple[int, int, int]:
    if jdn < HIJRI_EPOCH_JDN:
        raise ValueError('Date precedes Islamic Hijri epoch (16 July 622 CE Julian)')
    days = jdn - HIJRI_EPOCH_JDN
    cycles, rem_days = divmod(days, 10631)
    iy = cycles * 30 + 1
    while True:
        ylen = 355 if is_hijri_leap(iy) else 354
        if rem_days < ylen:
            break
        rem_days -= ylen
        iy += 1
    im = 1
    while im < 12:
        mlen = hijri_month_days(iy, im)
        if rem_days < mlen:
            break
        rem_days -= mlen
        im += 1
    return iy, im, rem_days + 1


# Coptic Calendar (Anno Martyrum / Era of Martyrs)
# Epoch: 1 Tout 1 AM = 29 August 284 CE (Julian)
# Months 1..12 = 30 days each; Month 13 (Pi Kogi Enavot / El-Nesi) = 5 days (6 in leap year when cy % 4 == 3)
COPTIC_EPOCH_JDN = julian_to_jdn(284, 8, 29)  # 1825030


def is_coptic_leap(cy: int) -> bool:
    return (cy % 4) == 3


def coptic_month_days(cy: int, cm: int) -> int:
    if not (1 <= cm <= 13):
        raise ValueError(f'Invalid Coptic month: {cm}')
    if cm <= 12:
        return 30
    return 6 if is_coptic_leap(cy) else 5


def coptic_to_jdn(cy: int, cm: int, cd: int) -> int:
    if cy < 1:
        raise ValueError(f'Coptic year must be >= 1 (got {cy})')
    max_d = coptic_month_days(cy, cm)
    if not (1 <= cd <= max_d):
        raise ValueError(f'Invalid Coptic day {cd} for {cy:04d}-{cm:02d} (max {max_d})')
    return COPTIC_EPOCH_JDN - 1 + 365 * (cy - 1) + (cy // 4) + 30 * (cm - 1) + cd


def jdn_to_coptic(jdn: int) -> tuple[int, int, int]:
    if jdn < COPTIC_EPOCH_JDN:
        raise ValueError('Date precedes Coptic Era of Martyrs epoch (29 Aug 284 CE Julian)')
    cy = (4 * (jdn - COPTIC_EPOCH_JDN) + 1463) // 1461
    year_start = coptic_to_jdn(cy, 1, 1)
    rem = jdn - year_start
    cm = rem // 30 + 1
    cd = rem % 30 + 1
    return cy, cm, cd


# Ottoman Rumi (Maliye) Calendar — used in 1840–1925 Ottoman Nüfus & Sharia/state deeds
# Pre-1917: Julian calendar, year starts 1 Mart (March 1 Julian); Rumi Year = JulianYear - 584 (Mar-Dec) or - 585 (Jan-Feb).
# On 1 Mart 1333 Rumi (= 16 Feb 1917 Julian = 1 March 1917 Gregorian), Ottoman Empire adopted Gregorian dates (skipped 13 days).
# Note: 1334 Rumi dropped Kanun-i Sani & Subat? Specifically 1333 Rumi ran 1 Mar 1917 – 31 Dec 1917 (10 months); 1334 Rumi began 1 Jan 1918.
def rumi_to_jdn(ry: int, rm: int, rd: int) -> tuple[int, str]:
    if not (1 <= rm <= 12):
        raise ValueError(f'Invalid Rumi month: {rm} (1=Mart..12=Subat)')
    if ry < 1333:
        # Julian-based Rumi year starting March 1 Julian
        if rm <= 10:
            jy = ry + 584
            jm = rm + 2
        else:
            jy = ry + 585
            jm = rm - 10
        jdn = julian_to_jdn(jy, jm, rd)
        # Validate day didn't overflow Julian month
        if jdn_to_julian(jdn) != (jy, jm, rd):
            raise ValueError(f'Invalid Julian/Rumi day {rd} for Rumi {ry}-{rm:02d}')
        return jdn, 'Ottoman Rumi (pre-1917 Julian-based, year starts 1 Mart)'
    if ry == 1333:
        if rm > 10:
            raise ValueError('1333 Rumi had only 10 months (Mart–Kanun-i Evvel 1917); 1 Jan 1918 began 1334 Rumi.')
        gy = 1917
        gm = rm + 2
        jdn = gregorian_to_jdn(gy, gm, rd)
        if jdn_to_gregorian(jdn) != (gy, gm, rd):
            raise ValueError(f'Invalid Gregorian/Rumi day {rd} for 1333-{rm:02d}')
        return jdn, 'Ottoman Rumi 1333 (1917 Gregorian reform year: 10 months Mart–Aralik 1917)'
    # 1334+ Rumi (1918–1925): Gregorian year = ry + 584, standard Jan–Dec
    gy = ry + 584
    jdn = gregorian_to_jdn(gy, rm, rd)
    if jdn_to_gregorian(jdn) != (gy, rm, rd):
        raise ValueError(f'Invalid Gregorian/Rumi day {rd} for Rumi {ry}-{rm:02d}')
    return jdn, 'Ottoman Rumi post-1918 (Gregorian months 1=Ocak..12=Aralik, year = Greg - 584)'


def jdn_to_rumi_info(jdn: int) -> dict[str, Any]:
    gy, gm, gd = jdn_to_gregorian(jdn)
    jy, jm, jd = jdn_to_julian(jdn)
    cutover_jdn = gregorian_to_jdn(1917, 3, 1)
    end_rumi_jdn = gregorian_to_jdn(1926, 1, 1)
    start_rumi_jdn = julian_to_jdn(1840, 3, 13)  # 1256 Rumi (1840)

    if jdn < start_rumi_jdn:
        return {
            'active_in_ottoman_administration': False,
            'note': 'Before March 1840 (1256 Rumi) formal Rumi fiscal adoption; Ottoman records used Hijri Qamari only.',
        }
    if jdn < cutover_jdn:
        if jm >= 3:
            ry = jy - 584
            rm = jm - 2
        else:
            ry = jy - 585
            rm = jm + 10
        return {
            'active_in_ottoman_administration': True,
            'regime': 'Pre-1917 Julian-based Rumi (year starts 1 Mart)',
            'rumi_iso': f'{ry:04d}-{rm:02d}-{jd:02d}',
            'rumi_month_name': RUMI_MONTHS[rm - 1],
            'julian_equivalent': f'{jy:04d}-{jm:02d}-{jd:02d}',
        }
    if jdn < gregorian_to_jdn(1918, 1, 1):
        rm = gm - 2
        return {
            'active_in_ottoman_administration': True,
            'regime': '1333 Rumi transition year (Gregorian calendar adopted 1 Mart 1333 = 1 Mar 1917; 10 months)',
            'rumi_iso': f'1333-{rm:02d}-{gd:02d}',
            'rumi_month_name': RUMI_MONTHS[rm - 1],
        }
    if jdn < end_rumi_jdn:
        ry = gy - 584
        return {
            'active_in_ottoman_administration': True,
            'regime': '1918–1925 Rumi (Gregorian months Jan–Dec, year = Gregorian - 584)',
            'rumi_iso': f'{ry:04d}-{gm:02d}-{gd:02d}',
            'note': 'Month 1 = Ocak/Kanun-i Sani (Jan) rather than Mart after 1918 alignment.',
        }
    return {
        'active_in_ottoman_administration': False,
        'note': f'Post-1926 Republic of Turkey abolished Rumi (Gregorian = {gy:04d}-{gm:02d}-{gd:02d}; Rumi offset would be {gy - 584}).',
    }


def _parse_iso_date(text: str) -> tuple[int, int, int]:
    m = re.fullmatch(r'\s*(\d{1,4})-(\d{1,2})-(\d{1,2})\s*', text)
    if not m:
        raise ValueError(f'Date must be YYYY-MM-DD (got {text!r})')
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def cmd_hijri_date_convert(args: argparse.Namespace) -> dict[str, Any]:
    y, m, d = _parse_iso_date(args.date)
    src = args.from_cal.lower()
    source_note = ''

    if src in ('hijri', 'qamari'):
        jdn = hijri_to_jdn(y, m, d)
        source_note = 'Islamic Lunar Hijri (Qamari, Fatimid/Misri tabular 30-year cycle)'
    elif src == 'gregorian':
        jdn = gregorian_to_jdn(y, m, d)
        if jdn_to_gregorian(jdn) != (y, m, d):
            raise ValueError(f'Invalid Gregorian date: {args.date}')
        source_note = 'Proleptic Gregorian calendar'
    elif src == 'julian':
        jdn = julian_to_jdn(y, m, d)
        if jdn_to_julian(jdn) != (y, m, d):
            raise ValueError(f'Invalid Julian date: {args.date}')
        source_note = 'Julian calendar'
    elif src == 'coptic':
        jdn = coptic_to_jdn(y, m, d)
        source_note = 'Coptic Anno Martyrum (AM) calendar (13 months; Epoch 29 Aug 284 CE Julian)'
    elif src == 'rumi':
        jdn, source_note = rumi_to_jdn(y, m, d)
    else:
        raise ValueError(f'Unsupported calendar: {args.from_cal}')

    gy, gm, gd = jdn_to_gregorian(jdn)
    jy, jm, jd = jdn_to_julian(jdn)
    hy, hm, hd = jdn_to_hijri(jdn)
    cy, cm, cd = jdn_to_coptic(jdn)
    weekday = WEEKDAYS_FROM_JDN[jdn % 7]

    # Check if Dershowitz-Reingold tabular variant differs by 1 day
    dr_jdn = (
        hd + (29 * (hm - 1) + hm // 2) + (hy - 1) * 354 + (3 + 11 * hy) // 30
        + 227015 + 1721425 - 1
    )
    dr_shift = jdn - dr_jdn

    return {
        'status': 'DETERMINISTIC_COMPUTED',
        'input': {'date': args.date, 'from_calendar': src, 'source_note': source_note},
        'jdn': jdn,
        'weekday': weekday,
        'hijri_qamari': {
            'iso': f'{hy:04d}-{hm:02d}-{hd:02d}',
            'year': hy,
            'month': hm,
            'month_name': HIJRI_MONTHS[hm - 1],
            'day': hd,
            'is_tabular_leap_year': is_hijri_leap(hy),
            'tabular_model': 'Fatimid/Misri Civil Tabular (Epoch JDN 1948440; 30-yr leaps 2,5,8,10,13,16,19,21,24,27,29)',
            'lunar_sighting_caveat': (
                'Historical Islamic civil dates depend on local crescent moon (hilal) sighting and '
                'commonly vary by +/- 1 to 2 days from any tabular calculation.'
            ),
            'dr_kuwaiti_variant_delta_days': dr_shift,
        },
        'gregorian': {
            'iso': f'{gy:04d}-{gm:02d}-{gd:02d}',
            'year': gy,
            'month': gm,
            'day': gd,
        },
        'julian': {
            'iso': f'{jy:04d}-{jm:02d}-{jd:02d}',
            'year': jy,
            'month': jm,
            'day': jd,
            'gregorian_minus_julian_days': jdn - julian_to_jdn(gy, gm, gd),
        },
        'coptic': {
            'iso': f'{cy:04d}-{cm:02d}-{cd:02d}',
            'year_am': cy,
            'month': cm,
            'month_name': COPTIC_MONTHS[cm - 1],
            'day': cd,
            'is_leap_year': is_coptic_leap(cy),
            'epoch_note': '1 Tout 1 AM = 29 Aug 284 CE (Julian). Standard dating on Egyptian Coptic Orthodox baptism, marriage & burial registers.',
        },
        'ottoman_rumi': jdn_to_rumi_info(jdn),
    }


# =============================================================================
# 6. decode-arab-names (Nasab Parser & Mahjar Transliteration/Mutation Expander)
# =============================================================================
ARAB_SURNAME_CATALOG: dict[str, dict[str, Any]] = {
    'khoury': {
        'arabic': 'خوري / الخوري',
        'meaning': 'priest / presbyter (Syriac/Arabic clerical surname; overwhelmingly Maronite, Melkite, or Antiochian Greek Orthodox)',
        'regions': ['levant', 'egypt'],
        'variants': ['Khoury', 'Al-Khoury', 'El-Khoury', 'Khouri', 'Kouri', 'Chouri', 'Choury', 'Curi', 'Cury', 'Corey', 'Koury'],
        'mahjar_note': 'In Brazil & Argentina almost always spelled Curi / Cury / Juri; in US/Australia Khoury, Corey, or Koury.',
    },
    'haddad': {
        'arabic': 'حداد / الحداد',
        'meaning': 'blacksmith / ironworker (very common across Christian & Muslim families in Levant, Egypt & Maghreb)',
        'regions': ['levant', 'egypt', 'iraq', 'maghreb'],
        'variants': ['Haddad', 'Al-Haddad', 'El-Haddad', 'Hadad', 'Haddat', 'Alhaddad'],
        'mahjar_note': 'Often preserved as Haddad/Hadad, or translated directly to "Smith" in 1920s–1940s US naturalizations.',
    },
    'mansour': {
        'arabic': 'منصور',
        'meaning': 'victorious / divinely aided (common given name & surname across Muslim, Christian & Druze families)',
        'regions': ['levant', 'egypt', 'iraq', 'gulf-yemen', 'maghreb'],
        'variants': ['Mansour', 'Mansur', 'Mansoor', 'Al-Mansour', 'El-Mansouri', 'Mansouri'],
        'mahjar_note': 'Spanish/Portuguese Mahjar uses Mansur; US/French uses Mansour; Gulf/Iranian uses Mansoor.',
    },
    'hanna': {
        'arabic': 'حنا',
        'meaning': 'John (Christian Arabic form of Yohanna; frequent patronymic-turned-surname in US/Latin America)',
        'regions': ['levant', 'egypt', 'iraq'],
        'variants': ['Hanna', 'Hannah', 'Hana', 'Youhanna', 'Yohanna', 'Bou-Hanna', 'Abi-Hanna'],
        'mahjar_note': 'Example of the Mahjar Patronymic Shift: "Yusuf ibn Hanna Al-Khoury" routinely registered as "Joseph Hanna".',
    },
    'boutros': {
        'arabic': 'بطرس',
        'meaning': 'Peter (Christian Arabic; especially Lebanese Maronite, Melkite & Egyptian Coptic)',
        'regions': ['levant', 'egypt', 'iraq'],
        'variants': ['Boutros', 'Butros', 'Botros', 'Butrus', 'Petros', 'Boulos (Paul confusion)', 'Boutrus'],
        'mahjar_note': 'French-influenced Levant/Egypt documents spell Boutros; US manifests also show Butros, Botros, or anglicized Peters.',
    },
    'nassar': {
        'arabic': 'نصار',
        'meaning': 'helper / supporter (common in Lebanon, Palestine, Jordan, Egypt)',
        'regions': ['levant', 'egypt'],
        'variants': ['Nassar', 'Nasar', 'Nassr', 'Nasr', 'Al-Nassar', 'Nasser'],
        'mahjar_note': 'Carefully distinguish Nassar (نصار) from Nasr/Nasser (نصر) in Arabic script—Latin spellings merge them.',
    },
    'farah': {
        'arabic': 'فرح',
        'meaning': 'joy / gladness (common Christian & Muslim given name and surname across Levant & Egypt)',
        'regions': ['levant', 'egypt'],
        'variants': ['Farah', 'Farrah', 'Fara', 'Farhat', 'Farahie'],
        'mahjar_note': 'Frequently shifted to Farrah or Farr in US Midwest/New England mill towns.',
    },
    'bishara': {
        'arabic': 'بشارة',
        'meaning': 'good tidings / Annunciation (overwhelmingly Christian Levantine & Egyptian)',
        'regions': ['levant', 'egypt', 'iraq'],
        'variants': ['Bishara', 'Bechara', 'Beshara', 'Bichara', 'Bchara', 'Bisharah'],
        'mahjar_note': 'French orthography renders initial b/sh as Bechara / Bichara; US manifests show Beshara or Bishara.',
    },
    'assad': {
        'arabic': 'أسعد / أسد',
        'meaning': 'NOTE TWO DISTINCT ROOTS: As\'ad (أسعد, "happier/more fortunate") vs Asad (أسد, "lion")',
        'regions': ['levant', 'egypt', 'iraq', 'gulf-yemen'],
        'variants': ['Assad', 'Asad', 'Asaad', 'Assaad', 'El-Assad', 'Al-Asad', 'Saad'],
        'mahjar_note': 'Critical trap: Latin "Assad" merges As\'ad (ع) and Asad; always check Arabic script on Ottoman/mandate papers.',
    },
    'aoun': {
        'arabic': 'عون',
        'meaning': 'help / assistance (prominent Mount Lebanon Maronite & Levantine clan)',
        'regions': ['levant'],
        'variants': ['Aoun', 'Awn', 'Aon', 'Aun', 'Own', 'Oun'],
        'mahjar_note': 'French Mandate spelling "Aoun" vs Latin American "Aun" / "Aon" and US "Own".',
    },
    'karam': {
        'arabic': 'كرم',
        'meaning': 'generosity / nobility (ancient Mount Lebanon Maronite & Melkite clan; also Egyptian)',
        'regions': ['levant', 'egypt'],
        'variants': ['Karam', 'Karem', 'Caram', 'Karame', 'Khoury-Karam'],
        'mahjar_note': 'Brazil/Argentina Mahjar commonly spells Caram; US retains Karam or Karem.',
    },
    'ghanem': {
        'arabic': 'غانم',
        'meaning': 'successful / prosperous (Muslim, Christian & Druze families across Levant, Gulf & Maghreb)',
        'regions': ['levant', 'egypt', 'gulf-yemen', 'maghreb'],
        'variants': ['Ghanem', 'Ghanim', 'Ghannam', 'Ranem', 'Ganem', 'Al-Ghanim'],
        'mahjar_note': 'Latin American Spanish/Portuguese often drops the silent gh- to Ganem.',
    },
    'sabbagh': {
        'arabic': 'صباغ / الصباغ',
        'meaning': 'dyer (urban textile craft surname in Aleppo, Damascus, Beirut, Cairo, Tunis)',
        'regions': ['levant', 'egypt', 'iraq', 'maghreb'],
        'variants': ['Sabbagh', 'Al-Sabbagh', 'Sabagh', 'Sabbag', 'Sebbag', 'Sabbah'],
        'mahjar_note': 'Maghrebi French records often spell Sebbag / Sabbag; Brazil uses Sabbag.',
    },
    'mikhail': {
        'arabic': 'ميخائيل',
        'meaning': 'Michael (Christian Arabic; widespread among Egyptian Copts, Lebanese, Syrians & Iraqis)',
        'regions': ['egypt', 'levant', 'iraq'],
        'variants': ['Mikhail', 'Mikhael', 'Mikha\'il', 'Mekhael', 'Michael', 'Michail'],
        'mahjar_note': 'Often anglicized immediately to Michael on US Declarations of Intention.',
    },
    'girgis': {
        'arabic': 'جرجس / جرجيس',
        'meaning': 'George (classic Egyptian Coptic Orthodox form; Levantine parallel is Jirjis / Georges)',
        'regions': ['egypt', 'levant'],
        'variants': ['Girgis', 'Gerges', 'Guirguis', 'Gurgis', 'Jirjis', 'Jiryes', 'Gorgis', 'Georges'],
        'mahjar_note': 'French-educated Copts in Cairo/Alexandria almost always wrote "Guirguis" (hard g before i/e); US uses Girgis/Gerges.',
    },
    'bouazizi': {
        'arabic': 'بوعزيزي',
        'meaning': 'Maghrebi Bou- ("father/possessor of") + Azizi (clan/saint/nisba; Tunisia, Algeria, Morocco)',
        'regions': ['maghreb'],
        'variants': ['Bouazizi', 'Bou-Azizi', 'Buazizi', 'Ben Azizi', 'Azizi'],
        'mahjar_note': 'Classic Maghrebi compound (Bou- + -i nisba). Check 1882 Algerian état civil or Tunisian tribal/locality registers.',
    },
    'makhlouf': {
        'arabic': 'مخلوف',
        'meaning': 'compensated / succeeded (very common in Lebanon, Maghreb, Egypt)',
        'regions': ['levant', 'maghreb', 'egypt'],
        'variants': ['Makhlouf', 'Makhluf', 'Machlouf', 'Macluf', 'Maklouf'],
        'mahjar_note': 'Latin American records frequently render kh as c/j (Macluf / Majluf).',
    },
    'maalouf': {
        'arabic': 'معلوف',
        'meaning': 'cherished / familiar (historic Mount Lebanon / Zahle / Hawran Ghassanid Christian family)',
        'regions': ['levant'],
        'variants': ['Maalouf', 'Malouf', 'Maluf', 'Maaluf', 'Maloof'],
        'mahjar_note': 'US Mahjar commonly wrote Maloof; Brazil/Mexico wrote Maluf; French Lebanon wrote Maalouf.',
    },
    'daher': {
        'arabic': 'ضاهر / ظاهر',
        'meaning': 'apparent / victorious (also linked to Zahir al-Umar / Lebanese-Syrian-Palestinian clans)',
        'regions': ['levant', 'egypt', 'maghreb'],
        'variants': ['Daher', 'Zahir', 'Zaher', 'Dahar', 'Al-Daher', 'Tahir'],
        'mahjar_note': 'Levantine colloquial pronunciation turns classical Dh/Z into hard D (Daher / Dahar).',
    },
    'saliba': {
        'arabic': 'صليبا / صليبي',
        'meaning': 'Cross (Christian Arabic surname; Lebanon, Palestine, Syria, Iraq)',
        'regions': ['levant', 'iraq'],
        'variants': ['Saliba', 'Salibi', 'Sliba', 'Saleeba', 'Saliby'],
        'mahjar_note': 'Well-preserved in US, Australia & Latin America as Saliba / Saliby.',
    },
    'tannous': {
        'arabic': 'طنوس',
        'meaning': 'Antony / Anthony (vernacular Levantine Christian; Maronite & Melkite)',
        'regions': ['levant'],
        'variants': ['Tannous', 'Tanous', 'Tannus', 'Tanus', 'Antoun', 'Anthony'],
        'mahjar_note': 'Frequently shifted to Thomas or Anthony in US census enumerations.',
    },
    'abdel': {
        'arabic': 'عبد الـ...',
        'meaning': 'Servant of [Divine Name] — MUST NEVER BE SPLIT (e.g., Abdel-Nour, Abdul-Rahman, Abdallah)',
        'regions': ['levant', 'egypt', 'iraq', 'gulf-yemen', 'maghreb'],
        'variants': ['Abdallah', 'Abdullah', 'Abdel-Rahman', 'Abdul-Rahman', 'Abdelnour', 'Abdel-Massih', 'Abdo', 'Abed'],
        'mahjar_note': 'US clerks routinely split "Abd al-Rahman" into first="Abdul" + surname="Rahman", or truncated to "Abdo" / "Abed".',
    },
}

SURNAME_ALIASES: dict[str, str] = {
    'al-khoury': 'khoury', 'elkhoury': 'khoury', 'el-khoury': 'khoury', 'khouri': 'khoury',
    'kouri': 'khoury', 'chouri': 'khoury', 'choury': 'khoury', 'curi': 'khoury', 'cury': 'khoury', 'corey': 'khoury',
    'al-haddad': 'haddad', 'el-haddad': 'haddad', 'hadad': 'haddad',
    'mansur': 'mansour', 'mansoor': 'mansour', 'al-mansour': 'mansour', 'mansouri': 'mansour',
    'hannah': 'hanna', 'youhanna': 'hanna', 'yohanna': 'hanna',
    'butros': 'boutros', 'botros': 'boutros', 'butrus': 'boutros',
    'nasar': 'nassar', 'nassr': 'nassar', 'nasr': 'nassar', 'nasser': 'nassar',
    'farrah': 'farah', 'farhat': 'farah',
    'bechara': 'bishara', 'beshara': 'bishara', 'bichara': 'bishara',
    'asad': 'assad', 'asaad': 'assad', 'assaad': 'assad',
    'awn': 'aoun', 'aon': 'aoun', 'aun': 'aoun',
    'karem': 'karam', 'caram': 'karam',
    'ghanim': 'ghanem', 'ghannam': 'ghanem', 'ganem': 'ghanem',
    'sabagh': 'sabbagh', 'sabbag': 'sabbagh', 'sebbag': 'sabbagh',
    'mikhael': 'mikhail', 'mekhael': 'mikhail',
    'gerges': 'girgis', 'guirguis': 'girgis', 'gurgis': 'girgis', 'jirjis': 'girgis', 'gorgis': 'girgis',
    'bou-azizi': 'bouazizi', 'buazizi': 'bouazizi', 'azizi': 'bouazizi',
    'makhluf': 'makhlouf', 'macluf': 'makhlouf', 'majluf': 'makhlouf',
    'malouf': 'maalouf', 'maluf': 'maalouf', 'maloof': 'maalouf',
    'zahir': 'daher', 'zaher': 'daher',
    'salibi': 'saliba', 'saliby': 'saliba',
    'tanous': 'tannous', 'tannus': 'tannous',
    'abdallah': 'abdel', 'abdullah': 'abdel', 'abdo': 'abdel', 'abdul': 'abdel', 'abdelnour': 'abdel',
}


def _generate_arab_translit_variants(token: str) -> list[str]:
    clean = strip_accents(token).strip()
    low = clean.lower()
    variants: set[str] = {clean}

    # Sun-letter & article variants
    bare = re.sub(r'^(al|el|ar|as|ash|ad|at|an|az|ul)-?', '', low)
    if bare and bare != low and len(bare) >= 3:
        variants.add(bare.capitalize())
        variants.add(f'Al-{bare.capitalize()}')
        variants.add(f'El-{bare.capitalize()}')
        variants.add(f'El{bare}')

    # Phonetic French / English / Spanish-Portuguese Arab transliteration rules
    rules = [
        ('kh', ('ch', 'k', 'c', 'h')),
        ('ch', ('kh', 'sh')),
        ('sh', ('ch', 'x')),
        ('ou', ('u', 'oo')),
        ('oo', ('ou', 'u')),
        ('u', ('ou', 'oo')),
        ('ph', ('f',)),
        ('f', ('ph',)),
        ('dj', ('j', 'g')),
        ('j', ('dj', 'y', 'g')),
        ('gu', ('g',)),
        ('g', ('gu', 'j')),
        ('gh', ('g', 'r')),
        ('q', ('k', 'g', 'c')),
        ('k', ('c', 'q')),
        ('c', ('k', 's')),
        ('y', ('i', 'j')),
        ('i', ('y', 'e')),
        ('aa', ('a',)),
        ('ss', ('s',)),
        ('dd', ('d',)),
        ('mm', ('m',)),
        ('nn', ('n',)),
    ]
    for src, dsts in rules:
        if src in low:
            for dst in dsts:
                variants.add(low.replace(src, dst, 1).title())

    return sorted(variants)[:18]


def cmd_decode_arab_names(args: argparse.Namespace) -> dict[str, Any]:
    raw_name = args.name.strip()
    if not raw_name:
        raise ValueError('--name cannot be empty')

    norm = strip_accents(raw_name).strip()
    tokens = [t for t in re.split(r'[\s]+', norm) if t]

    parsed_chain: list[dict[str, str]] = []
    structural_markers: list[str] = []
    core_stems: list[str] = []

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower().strip('.,;:')

        if low in ('ibn', 'bin', 'ben', 'b.', 'ebn'):
            parsed_chain.append({'token': tok, 'role': 'nasab_son_of', 'meaning': 'son of (Arabic ibn / bin / Maghrebi ben)'})
            structural_markers.append('Patronymic chain (Ibn/Bin/Ben): verify full 3-part ism + nasab + laqab/nisba before matching.')
        elif low in ('bint', 'bent'):
            parsed_chain.append({'token': tok, 'role': 'nasab_daughter_of', 'meaning': 'daughter of (Arabic bint)'})
            structural_markers.append('Female patronymic (Bint): women retain natal father/family surname after marriage in Islamic & Arab civil records.')
        elif low in ('abu', 'abi', 'abo', 'bou', 'bu'):
            parsed_chain.append({'token': tok, 'role': 'kunya_father_of', 'meaning': 'father of / possessor of (kunya Abu/Abi/Maghrebi Bou-)'})
            structural_markers.append('Kunya / Bou- prefix: may reflect firstborn son OR a characteristic/locality surname (e.g., Bouazizi, Abou-Chakra).')
        elif low in ('umm', 'om', 'oum'):
            parsed_chain.append({'token': tok, 'role': 'kunya_mother_of', 'meaning': 'mother of (kunya Umm / Oum)'})
        elif low in ('ait', 'ath', 'at'):
            parsed_chain.append({'token': tok, 'role': 'amazigh_clan', 'meaning': 'people/sons/tribe of (Amazigh/Berber Aït / Ath)'})
            structural_markers.append('Amazigh (Kabyle/Rif/Atlas) clan marker Aït: identifies tribal confederation or mountain village clan.')
        elif low in ('ould', 'weld', 'wuld', 'sidi', 'moulay', 'lalla'):
            parsed_chain.append({'token': tok, 'role': 'maghrebi_title_or_patronym', 'meaning': 'Maghrebi/Hassaniya filiation (Ould = son of) or honorific (Sidi/Moulay/Lalla)'})
            structural_markers.append('Maghrebi/Mauritanian/Saharan marker (Ould/Sidi/Moulay).')
        elif low.startswith(('abd', 'abdel', 'abdul', 'abdo')):
            parsed_chain.append({'token': tok, 'role': 'theophoric_abd_compound', 'meaning': 'Servant of [Divine Name] — compound given name, not standalone surname'})
            structural_markers.append('Theophoric Abd al- compound: US/Western clerks often split "Abd al-Rahman" into first="Abdul" + surname="Rahman".')
            core_stems.append(low)
        else:
            parsed_chain.append({'token': tok, 'role': 'ism_laqab_or_nisba', 'meaning': 'Given name (ism), family/tribal/trade name (laqab), or origin nisba (-i)'})
            core_stems.append(low)
        i += 1

    # Detect fused prefixes inside single tokens (Bouazizi, Al-Khoury, Abou-Jaoude, El-Masri)
    matched_catalog: list[dict[str, Any]] = []
    expanded_variants: dict[str, list[str]] = {}
    seen_keys: set[str] = set()

    for stem in core_stems:
        if stem.startswith(('bou', 'abou', 'abi')) and len(stem) > 5 and stem not in ('boutros',):
            structural_markers.append(f'Fused prefix in "{stem}": check both hyphenated/spaced ("Bou {stem[3:]}") and unprefixed forms.')
        if stem.startswith(('al-', 'el-', 'al', 'el')) and len(stem) > 5:
            structural_markers.append(f'Definite article Al-/El- in "{stem}": search both with and without Al-/El- (e.g., El-Masri vs Masri).')
        if stem.endswith(('i', 'y')) and len(stem) >= 5 and stem not in ('khoury', 'curi', 'karam'):
            structural_markers.append(f'Possible geographic/tribal Nisba ending (-i/-y) in "{stem}" (e.g., Al-Masri = from Egypt, Al-Halabi = from Aleppo).')

        lookup = stem
        bare_lookup = re.sub(r'^(al|el|abou|abu|bou)-?', '', lookup)
        key = SURNAME_ALIASES.get(lookup) or SURNAME_ALIASES.get(bare_lookup) or (lookup if lookup in ARAB_SURNAME_CATALOG else None) or (bare_lookup if bare_lookup in ARAB_SURNAME_CATALOG else None)
        if key and key not in seen_keys:
            seen_keys.add(key)
            entry = ARAB_SURNAME_CATALOG[key]
            if args.region == 'all' or args.region in entry['regions']:
                matched_catalog.append({'stem_key': key, **entry})

        expanded_variants[stem] = _generate_arab_translit_variants(stem)

    all_query_terms: list[str] = []
    for mc in matched_catalog:
        all_query_terms.extend(mc['variants'])
    for vlist in expanded_variants.values():
        all_query_terms.extend(vlist)
    dedup_terms = list(dict.fromkeys(all_query_terms))[:25]

    return {
        'status': 'DETERMINISTIC_DECODED',
        'input_name': raw_name,
        'region_filter': args.region,
        'parsed_nasab_chain': parsed_chain,
        'structural_alerts': list(dict.fromkeys(structural_markers)),
        'catalog_matches': matched_catalog,
        'transliteration_variants': expanded_variants,
        'boolean_search_string': ' OR '.join(f'"{t}"' if ' ' in t else t for t in dedup_terms[:16]),
        'mahjar_patronymic_to_surname_shift': {
            'mechanism': (
                'Until the late Ottoman/French Mandate era, most Arab rural families used an ism + father\'s ism + '
                'grandfather\'s ism (+ optional village/clan laqab) rather than a fixed Western surname. Upon '
                'entering the US, Brazil, Argentina, Mexico, or Australia, clerks froze the father\'s first name '
                'into the permanent family surname.'
            ),
            'classic_examples': [
                'Yusuf ibn Hanna Al-Khoury -> Joseph Hanna (Brooklyn/Boston) OR José Curi (São Paulo) OR George Corey (Detroit)',
                'Mansour ibn Yusuf Haddad -> Jorge Mansur (Buenos Aires) OR Mansour Joseph (Massachusetts)',
                'Girgis ibn Mikhail -> George Michael / Girgis Guirguis (Alexandria/Cairo French-educated Copt -> US)',
            ],
        },
        'pre_1920_manifest_trap': (
            'Before 1920–1924, US, Canadian, Brazilian & Argentine ship manifests routinely listed immigrants from '
            'Mount Lebanon, Syria, Palestine, Jordan, and Iraq under "Turkey in Asia" or "Syria" (and Egyptians '
            'occasionally under "Turkey" before 1914). Always verify the "Last Permanent Residence" & "Nearest Relative" '
            'village column rather than the national birth-country column.'
        ),
    }


# =============================================================================
# 7. route-mena-region (7 Regional MENA & Community Playbooks)
# =============================================================================
REGION_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'lebanon-syria-levant': {
        'title': 'Lebanon & Syria (Mount Lebanon Mutasarrifate, Vilayets of Beirut/Syria/Aleppo & Grand Liban)',
        'sovereignty_timeline': [
            '1516–1918: Ottoman Empire (Eyalets/Vilayets of Damascus/Syria, Aleppo, Sidon/Beirut, and 1861–1915 autonomous Mount Lebanon Mutasarrifate)',
            '1920–1943/1946: French Mandate for Syria and Lebanon (Grand Liban proclaimed Sept 1, 1920)',
            '1943/1946–present: Independent Republic of Lebanon & Syrian Arab Republic',
        ],
        'verified_live_cli_tools': [
            'nara-mahjar --scope immigration-naturalization / consular-levant-egypt',
            'ia-arab-mena --scope mahjar-al-hoda / ottoman-salname',
            'europeana-mena --region levant',
            'wikidata-mena-places (ar/fr/tr/en place resolution)',
        ],
        'documented_archives_and_records': [
            {
                'source': '1932 Lebanese Census & Personal Status Registers (Sijill al-Nufus)',
                'status': 'DOCUMENTED',
                'detail': 'Foundational Lebanese civil registry (arranged by Qada/village, Sijill house number & confessional sect). Extracts (Ikhraj Qayd Fardi / A\'ili) held at Ministry of Interior & Municipalities (DGCS); access via Lebanese citizen/descendant/legal representative.',
            },
            {
                'source': 'Ottoman Nüfus Defterleri (1830s–1917) — BOA Istanbul & FamilySearch Film/Catalog 4496121',
                'status': 'DOCUMENTED',
                'detail': 'Ottoman household censuses arranged by kaza, village/mahalle, and millet. BOA holds Anatolia/Syria/Lebanon imperial volumes; FamilySearch holds digitized Ottoman Palestine/Southern Levant Nüfus.',
            },
            {
                'source': 'Al-Hoda (New York, 1898–1971) & Mir\'at al-Gharb Mahjar Press + Syrian-American Directories',
                'status': 'VERIFIED/DOCUMENTED',
                'detail': 'Primary Arabic-language obituary, village-society & business trail for Brooklyn ("Little Syria"), Boston, Detroit & São Paulo. Search directories via ia-arab-mena.',
            },
            {
                'source': 'Brazil (Museu da Imigração SP / Hospedaria dos Imigrantes) & Argentina (CEMLA 1882–1960)',
                'status': 'DOCUMENTED',
                'detail': 'Massive Lebanese/Syrian ("Turcos" on pre-1920 rolls!) immigration to São Paulo, Buenos Aires, Veracruz/Mexico & Sydney.',
            },
        ],
        'key_traps': [
            'Pre-1920 US/Latin American manifests label Lebanese & Syrians as "Turkey in Asia", "Turkey", or "Turco".',
            'Patronymic-to-surname shift: grandfather/father given name (Hanna, Tannous, Mansour, Yusuf) often replaced the ancestral village/clan surname.',
            '1888–1918 "Vilayet of Beirut" included coastal Syria (Latakia) and northern Palestine (Acre, Haifa, Nablus)—not just modern Beirut.',
        ],
    },
    'palestine-jordan': {
        'title': 'Palestine & Jordan (Ottoman Jerusalem Mutasarrifate, Syria Vilayet & British Mandate)',
        'sovereignty_timeline': [
            '1516–1917: Ottoman Empire (Independent Mutasarrifate of Jerusalem 1872–1917; Sanjaks of Acre/Nablus in Beirut Vilayet; Ajloun/Salt/Karak in Syria Vilayet)',
            '1917–1948: British Mandate for Palestine & Emirate of Transjordan (1921–1946)',
            '1948–present: Hashemite Kingdom of Jordan, West Bank, Gaza Strip & Israel',
        ],
        'verified_live_cli_tools': [
            'nara-mahjar --scope palestine-jordan',
            'wikidata-mena-places (ar/tr/fr/he/en)',
            'ia-arab-mena --scope ottoman-salname',
            'europeana-mena --region levant',
        ],
        'documented_archives_and_records': [
            {
                'source': 'FamilySearch Catalog 4496121 (Ottoman Nüfus Registers of Palestine, 1876–1917)',
                'status': 'DOCUMENTED',
                'detail': 'Microfilmed/digitized Ottoman household registers from Israel State Archives covering Jerusalem, Jaffa, Gaza, Hebron, Nablus, Jenin, Tulkarm, Acre, Nazareth & Safed (Arabic/Ottoman Turkish script, dated in Hijri & Rumi).',
            },
            {
                'source': 'UNRWA Refugee Family Files (~30M+ digitized documents, 1948–present)',
                'status': 'DOCUMENTED',
                'detail': 'Multi-generational family-composition cards (Ex-Codes, 1948 village of origin, rations & camp history across Jordan, Lebanon, Syria, West Bank & Gaza). Access strictly restricted to verified registered descendants/UNRWA portals.',
            },
            {
                'source': 'British Mandate Palestine Gazette, Citizenship/Naturalization Files & NARA Jerusalem Consular Files',
                'status': 'VERIFIED/DOCUMENTED',
                'detail': 'Israel State Archives (Mandate citizenship & land/tabu records, partial open digitization) + NARA RG 59/84 Jerusalem & Jaffa consular files (via nara-mahjar).',
            },
            {
                'source': 'Latin Patriarchate of Jerusalem, Greek Orthodox Patriarchate & Jordan Civil Status Dept',
                'status': 'DOCUMENTED',
                'detail': 'Christian baptism/marriage books (Bethlehem, Ramallah, Beit Jala, Nazareth, Salt, Madaba, Karak) + Jordan Department of Civil Status & Passports.',
            },
        ],
        'key_traps': [
            'Ottoman Nüfus dates mix Hijri Qamari and Ottoman Rumi (use hijri-date-convert --from rumi and --from hijri).',
            'Ramallah, Bethlehem, and Beit Jala Christian emigrants to Latin America/US (1890–1925) frequently appear as "Turkish" or "Syrian" before Mandate passports.',
        ],
    },
    'egypt-muslim-coptic': {
        'title': 'Egypt (Ottoman Khedivate, British Protectorate & Republic — Muslim & Coptic Orthodox Lineages)',
        'sovereignty_timeline': [
            '1517–1805: Ottoman Eyalet of Egypt',
            '1805–1914: Muhammad Ali Dynasty (Khedivate of Egypt; British occupation from 1882)',
            '1914–1922/1953: Sultanate / Kingdom of Egypt',
            '1953–present: Arab Republic of Egypt',
        ],
        'verified_live_cli_tools': [
            'hijri-date-convert (supports BOTH Islamic Qamari AND 13-month Coptic Anno Martyrum AM!)',
            'wikidata-mena-places --query "Alexandria" / "Cairo"',
            'ia-arab-mena --scope egypt-sudan',
            'europeana-mena --region egypt',
            'nara-mahjar --scope consular-levant-egypt',
        ],
        'documented_archives_and_records': [
            {
                'source': 'Dar al-Watha\'iq al-Qawmiyya (Egyptian National Archives) — 1848, 1868 & 1882 Egyptian Censuses',
                'status': 'DOCUMENTED',
                'detail': 'Remarkably detailed 19th-century individual-level census registers (Ta\'dad al-Nufus 1848/1868/1882) listing households by shyakha/village, age, occupation, and origin, plus Sharia court sijills & pension files (onsite/researcher permit in Cairo).',
            },
            {
                'source': 'Coptic Orthodox Patriarchate (Abbasiya / Anba Rueiss) & Diocesan Church Registers',
                'status': 'DOCUMENTED',
                'detail': 'Baptism, betrothal/marriage (Iklil) and burial ledgers kept in Arabic and dated in the Coptic Anno Martyrum (AM) calendar (1 Tout 1 AM = Aug 29, 284 CE Julian). Convert exact dates via hijri-date-convert --from coptic.',
            },
            {
                'source': 'Civil Status Organization (Maslahat al-Ahwal al-Madaniya, 1912+/1961+)',
                'status': 'DOCUMENTED',
                'detail': 'Birth, marriage & death certificates (Shahadat Milad / Wafat) issued via local Qism/Markaz civil offices to family members.',
            },
            {
                'source': 'Cosmopolitan Alexandria/Cairo Consular & British/French/Italian Archives (TNA FO, CADN Nantes, Egypt Almanac)',
                'status': 'VERIFIED/DOCUMENTED',
                'detail': 'Directory & gazetteer holdings searchable on Internet Archive (ia-arab-mena --scope egypt-sudan) and Europeana.',
            },
        ],
        'key_traps': [
            'Egyptian naming convention uses compound 3- or 4-part patronymics (Ism + Father + Grandfather + Great-Grandfather), NOT a single inherited Western surname—except in some prominent Upper Egypt/Delta/Coptic families.',
            'Coptic church registers use the 13-month Anno Martyrum (AM) year (~284 years behind Gregorian), NOT Hijri!',
            'Alexandria/Cairo French-educated Copts and Muslims wrote G as "Gu" before e/i (Girgis -> Guirguis, Gamal -> Gamal/Gamal).',
        ],
    },
    'iraq-mesopotamia': {
        'title': 'Iraq / Mesopotamia (Ottoman Vilayets of Baghdad, Basra, Mosul & Kingdom/Republic of Iraq)',
        'sovereignty_timeline': [
            '1534–1918: Ottoman Empire (Vilayets of Baghdad, Basra [incl. Kuwait/Hasa pre-1913], and Mosul)',
            '1920–1932: British Mandate of Mesopotamia / Kingdom of Iraq',
            '1932–present: Kingdom / Republic of Iraq',
        ],
        'verified_live_cli_tools': [
            'ia-arab-mena --scope ottoman-salname / gulf-aden',
            'wikidata-mena-places --query "Baghdad" / "Mosul" / "Basra"',
            'nara-mahjar',
            'europeana-mena --region gulf-iraq',
        ],
        'documented_archives_and_records': [
            {
                'source': 'Iraqi Civil Registration (Sijill 1934 / 1947 / 1957 Census Books)',
                'status': 'DOCUMENTED',
                'detail': 'The 1957 Iraqi Census (Sijill 1957) is the baseline civil proof document in modern Iraq (administered by Directorate of Nationality & Civil Status; required for citizenship & family tree reconstruction).',
            },
            {
                'source': 'Ottoman Salnames (Baghdad, Mosul, Basra) & BOA Istanbul Registers',
                'status': 'VERIFIED/DOCUMENTED',
                'detail': 'Published provincial yearbooks searchable via Internet Archive (ia-arab-mena --scope ottoman-salname); manuscript Nüfus & Tapu land books in BOA Istanbul.',
            },
            {
                'source': 'Chaldean Catholic, Syriac Catholic/Orthodox & Assyrian Church of the East (Mosul/Alqosh/Tel Keppe/Baghdad) + Mandaean & Turkmen Records',
                'status': 'DOCUMENTED',
                'detail': 'Northern Iraq Christian parish registers (Alqosh, Tel Keppe, Karamlesh, Qaraqosh/Bakhdida) & 1918–1921 Baqubah/Mindan camp rolls (UK TNA FO/CO).',
            },
        ],
        'key_traps': [
            'Iraqi surnames frequently take the tribal/nisba Al- prefix + -i suffix (Al-Dulaimi, Al-Jubouri, Al-Bayati) or city nisba (Al-Mosuli, Al-Baghdadi, Al-Karkhi).',
            'Mosul/Nineveh Plain Christians (Chaldeans/Syriacs) often migrated via Beirut/Marseille to Detroit & Chicago under "Syrian", "Turkish", or "Mesopotamian" manifest labels.',
        ],
    },
    'yemen-gulf-oman': {
        'title': 'Yemen, Aden & Arabian Gulf (Hijaz/Najd, Oman, Bahrain, Kuwait, Qatar, UAE)',
        'sovereignty_timeline': [
            '1839–1967: British Aden Settlement (Bombay Presidency -> Aden Colony 1937) & Aden Protectorate',
            '1820–1971: British Trucial States, Bahrain, Kuwait, Qatar & Muscat/Oman Protectorate Relations (Persian Gulf Residency at Bushire/Bahrain)',
            '1918–1962/1990: Mutawakkilite Kingdom of Yemen (North) & PDRY (South) -> unified Yemen; Saudi unification 1932',
        ],
        'verified_live_cli_tools': [
            'nara-mahjar --scope yemen-gulf-aden',
            'ia-arab-mena --scope gulf-aden (Lorimer Gazetteer of the Persian Gulf, Oman & Central Arabia)',
            'wikidata-mena-places --query "Aden" / "Muscat"',
        ],
        'documented_archives_and_records': [
            {
                'source': 'British Library India Office Records IOR/R/15 (Persian Gulf Residency) & IOR/R/20 (Aden) + Qatar Digital Library (qdl.qa)',
                'status': 'DOCUMENTED',
                'detail': 'Massive digitized British colonial correspondence, pearl-merchant passports, slave manumission certificates (1900s–1950s!), dhow crew lists, Aden harbor registers & Gulf ruling-family/tribal trees. (Note: qdl.qa blocks automated non-browser scraping with HTTP 403—browse qdl.qa directly.)',
            },
            {
                'source': 'Yemeni/Adenese Merchant & Seafarer Trails (Cardiff/South Shields UK, Lackawanna NY, Dearborn MI, East Africa, Singapore/Indonesia Hadhrami)',
                'status': 'DOCUMENTED',
                'detail': 'Yemeni (especially Aden, Radfan, Taiz, Ibb & Hadhramaut) men worked as British merchant marine firemen/stokers (UK BT 349/364/372 Seamen\'s Pouches at TNA Kew) and US Great Lakes auto/steel workers (NARA RG 85 Detroit/NY manifests).',
            },
            {
                'source': 'Hadhrami Sadah / Qabili Genealogical Manuscripts & Zanzibar/East African Waqf/Colonial Archives',
                'status': 'DOCUMENTED',
                'detail': 'Ba \'Alawi and Hadhrami nasab manuscripts (Shams al-Zahira) and Indian Ocean diaspora registers across Mombasa, Zanzibar, Hyderabad & Surabaya.',
            },
        ],
        'key_traps': [
            'Yemeni sailors on British ships before 1967 often carried "Adenese" or "British Protected Person" seaman papers rather than North Yemeni passports.',
            'Gulf & Saudi lineages preserve tribal nasab (Al- / Bin / Al Bu-) rather than Western surnames; check both clan nisba (e.g., Al-Dosari, Al-Harthi) and ruling/merchant manumission or passport registers in IOR/R/15.',
        ],
    },
    'maghreb-algeria-morocco-tunisia-libya': {
        'title': 'Maghreb (Algeria, Morocco, Tunisia, Libya — Arab & Amazigh/Berber Lineages)',
        'sovereignty_timeline': [
            '1830–1962: French Algeria (Départements d\'Alger, Oran, Constantine; ANOM)',
            '1881–1956: French Protectorate of Tunisia',
            '1912–1956: French & Spanish Protectorates in Morocco (+ Tangier International Zone 1923–1956)',
            '1911–1943/1951: Italian Libya (Tripolitania, Cyrenaica, Fezzan)',
        ],
        'verified_live_cli_tools': [
            'europeana-mena --region maghreb',
            'ia-arab-mena --scope maghreb-colonial',
            'wikidata-mena-places --query "Algiers" / "Tunis" / "Fez"',
            'decode-arab-names --region maghreb (Bou-, Ben-, Ould-, Aït-)',
        ],
        'documented_archives_and_records': [
            {
                'source': 'ANOM (Archives nationales d\'outre-mer) — État Civil d\'Algérie (1830–1904+ online; 1905–1962 onsite/APC)',
                'status': 'DOCUMENTED',
                'detail': 'Digitized European & Algerian Muslim/Jewish civil acts up to ~1904 on anom.archivesnationales.culture.gouv.fr; post-1904 acts held in Algerian APC (communes) & Nantes.',
            },
            {
                'source': '1882 Algerian Loi sur l\'État Civil Indigène (23 March 1882) — Forced Patronymic Registers',
                'status': 'DOCUMENTED',
                'detail': 'French colonial commissions assigned fixed French-spelled surnames to Muslim Algerian families—sometimes splitting full brothers into different surnames or assigning arbitrary/derogatory names! Check the "Registre Matrice" (tree-diagram linkage cards) showing pre-1882 patronymic + assigned surname.',
            },
            {
                'source': 'Morocco & Tunisia: Sharia Qadi / Adoul Marriage Deeds, Habous/Waqf, Tunisian Medjba Tax Rolls (1856+) & Nantes CADN',
                'status': 'DOCUMENTED',
                'detail': 'Moroccan pre-1915/pre-1950 lineages sit in family *adoul* (notarial) marriage & inheritance scrolls (*rusum*) and tribal *Jemaa* records; Tunisia holds 1856+ *Medjba* poll-tax and French Protectorate civil registers.',
            },
            {
                'source': 'Italian Libya (Tripolitania & Cyrenaica 1911–1943) & Ottoman Trablusgarp Vilayet Registers',
                'status': 'DOCUMENTED',
                'detail': 'Italian municipal state civil records (Tripoli/Benghazi, especially for Italian-Libyan/Maltese/Jewish/coastal families) and Ottoman *Salname-i Trablusgarp*.',
            },
        ],
        'key_traps': [
            '1882 Algerian Surname Trap: two brothers born before 1882 in Kabylia or Oran may carry DIFFERENT colonial French-assigned surnames; always look for the pre-1882 Arabic patronymic ("ben X ben Y") and the Registre Matrice.',
            'French orthography in North Africa turns Arabic ق/ك into q/k/g, و into ou, ش into ch, ج into dj, and غ into gh/r (e.g., Bouaziz, Djelloul, Benyoussef, Aït Menguellet).',
        ],
    },
    'druze-maronite-eastern-christian': {
        'title': 'Druze, Maronite, Melkite, Antiochian Orthodox & Syriac/Coptic Confessional Archives',
        'sovereignty_timeline': [
            'Ottoman Millet System (1516–1918): confessional communities (Tawa\'if) administered their own baptisms, marriages, burials & personal-status courts.',
            'French Mandate & Independent Levant/Egypt (1920–present): civil registers (1932 Lebanon, Syria, Jordan, Egypt) run parallel to ecclesiastical/community registries.',
        ],
        'verified_live_cli_tools': [
            'decode-arab-names (religious/clerical stems: Khoury, Boutros, Hanna, Saliba, Tannous, Girgis, Bishara, Mikhail)',
            'nara-mahjar --scope immigration-naturalization',
            'ia-arab-mena --scope mahjar-al-hoda',
            'hijri-date-convert (Coptic AM & Gregorian/Julian)',
        ],
        'documented_archives_and_records': [
            {
                'source': 'Maronite Patriarchate (Bkerke) & Diocesan Parish Books (Mount Lebanon, Zahle, North Lebanon, Cyprus)',
                'status': 'DOCUMENTED',
                'detail': 'Latin, Syriac (Karshuni — Arabic written in Syriac script!), and Arabic parish baptism/marriage registers back to the 17th–19th centuries in village churches and Bkerke archives.',
            },
            {
                'source': 'Melkite Greek Catholic (Ain Traz / Raboueh) & Antiochian Greek Orthodox (Balamand / Damascus) Registers',
                'status': 'DOCUMENTED',
                'detail': 'Heavy concentrations in Zahle, Damascus, Aleppo, Beirut, Tyre, Acre & Galilee; rich US/Brazil/Argentina Mahjar parishes (e.g., St. Nicholas Cathedral Brooklyn, Our Lady of Lebanon, Igreja Melkita São Paulo).',
            },
            {
                'source': 'Druze Community Councils (Mashyakhat al-Aql — Chouf/Aley Lebanon, Suwayda/Jabal al-Druze Syria, Julis/Daliyat al-Karmel)',
                'status': 'DOCUMENTED',
                'detail': 'Endogamous clan lineages (*Nasab* / *Bayt* / *A\'ila*, e.g., Jumblatt, Arslan, Talhouq, Abu-Chakra, Al-Atrash) recorded in Druze Sharia/personal-status courts, 1932 Lebanese Sijill, and village-clan oral & written genealogies.',
            },
            {
                'source': 'Coptic Orthodox Patriarchate & Syriac Orthodox/Catholic Patriarchates (Damascus, Homs, Beirut, Cairo)',
                'status': 'DOCUMENTED',
                'detail': 'Coptic registers dated in Anno Martyrum (AM); Syriac registers often in Karshuni or Arabic.',
            },
        ],
        'key_traps': [
            'Karshuni Script Trap: older Maronite and Syriac parish books in Mount Lebanon and Syria/Iraq are written in the Arabic language using Syriac letters!',
            'US Mahjar Parish Bridges: when an immigrant\'s 1910 manifest only says "Syria" or "Turkey in Asia", their US Maronite, Melkite, or Antiochian Orthodox marriage record almost always names the exact Lebanese/Syrian ancestral village.',
        ],
    },
}


def cmd_route_mena_region(args: argparse.Namespace) -> dict[str, Any]:
    region = args.region
    pb = REGION_PLAYBOOKS[region]
    year_note = None
    if args.year is not None:
        yr = args.year
        if yr < 1918:
            year_note = (
                f'Year {yr}: Pre-1918 Ottoman/Colonial era. Expect Hijri Qamari or Ottoman Rumi dates in Levant/Iraq '
                f'(Nüfus / Salname), Egyptian Coptic AM / Hijri censuses in Egypt, or French ANOM/Protectorate records in Maghreb. '
                f'US manifests before 1920 almost always say "Turkey in Asia" or "Syria".'
            )
        elif yr <= 1948:
            year_note = (
                f'Year {yr}: Mandate / Interwar era. Check 1932 Lebanon Census, British Mandate Palestine/Iraq/Aden files, '
                f'French Syria/Lebanon/Maghreb civil records, and NARA RG 59/85 consular/immigration records.'
            )
        else:
            year_note = (
                f'Year {yr}: Post-1948 Modern State & Privacy Window era. Respect living-person privacy laws, UNRWA '
                f'descendant restrictions, and post-1904/1926 civil status confidentiality closures.'
            )
    return {
        'status': 'DETERMINISTIC_PLAYBOOK',
        'region': region,
        'year_context': year_note,
        **pb,
    }


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================
def _emit_output(payload: dict[str, Any], output_path: str | None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if output_path:
        out_dir = os.path.dirname(os.path.abspath(output_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
        summary = {
            'status': payload.get('status'),
            'wrote': output_path,
            'bytes': len(text.encode('utf-8')),
        }
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='arab_mena_cli.py',
        description='Arab, Levantine, Egyptian, Gulf, Iraqi & Maghreb Genealogy CLI (100% stdlib)',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. nara-mahjar
    p1 = sub.add_parser('nara-mahjar', help='Search NARA Catalog v3 for Arab/Mahjar immigration & consular files')
    p1.add_argument('--query', help='Clean search keywords (avoid Boolean punctuation for NARA WAF)')
    p1.add_argument('--naid', help='Specific NARA ID (naId)')
    p1.add_argument('--scope', default='all', choices=sorted(NARA_SCOPE_PRESETS.keys()))
    p1.add_argument('--record-group', default=None, help='Override NARA Record Group (e.g. 59, 84, 85)')
    p1.add_argument('--online-only', action='store_true')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', help='Optional JSON output path')

    # 2. europeana-mena
    p2 = sub.add_parser('europeana-mena', help='Search Europeana v2 for Maghreb, Levant, Egypt & Gulf/Iraq holdings')
    p2.add_argument('--query', required=True)
    p2.add_argument('--region', default='all', choices=sorted(EUROPEANA_REGION_CLAUSES.keys()))
    p2.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'])
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--output', help='Optional JSON output path')

    # 3. ia-arab-mena
    p3 = sub.add_parser('ia-arab-mena', help='Search Internet Archive for Mahjar directories, Salnames & MENA gazetteers')
    p3.add_argument('--query', required=True)
    p3.add_argument('--scope', default='all', choices=sorted(IA_SCOPE_CLAUSES.keys()))
    p3.add_argument('--sort', default='relevance', choices=['relevance', 'downloads', 'date'])
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', help='Optional JSON output path')

    # 4. wikidata-mena-places
    p4 = sub.add_parser('wikidata-mena-places', help='Resolve MENA place names across ar/fr/tr/ber/en + P625 coordinates')
    p4.add_argument('--query', required=True)
    p4.add_argument('--language', default='en')
    p4.add_argument('--mena-only', action='store_true', help='Restrict strictly to MENA country QIDs')
    p4.add_argument('--limit', type=int, default=5)
    p4.add_argument('--output', help='Optional JSON output path')

    # 5. hijri-date-convert
    p5 = sub.add_parser('hijri-date-convert', help='Convert Hijri Qamari <-> Gregorian <-> Julian <-> Coptic AM <-> Ottoman Rumi')
    p5.add_argument('--date', required=True, help='Date as YYYY-MM-DD')
    p5.add_argument('--from', dest='from_cal', required=True, choices=['hijri', 'qamari', 'gregorian', 'julian', 'coptic', 'rumi'])
    p5.add_argument('--output', help='Optional JSON output path')

    # 6. decode-arab-names
    p6 = sub.add_parser('decode-arab-names', help='Decode Arabic Nasab chains, Amazigh/Coptic stems & Mahjar surname shifts')
    p6.add_argument('--name', required=True, help='Full name or surname (e.g. "Al-Khoury", "Bouazizi", "Girgis")')
    p6.add_argument('--region', default='all', choices=['all', 'levant', 'egypt', 'iraq', 'gulf-yemen', 'maghreb'])
    p6.add_argument('--output', help='Optional JSON output path')

    # 7. route-mena-region
    p7 = sub.add_parser('route-mena-region', help='Get VERIFIED vs DOCUMENTED archive playbook for a MENA region')
    p7.add_argument('--region', required=True, choices=sorted(REGION_PLAYBOOKS.keys()))
    p7.add_argument('--year', type=int, default=None, help='Optional target research year for historical context')
    p7.add_argument('--output', help='Optional JSON output path')

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'nara-mahjar': cmd_nara_mahjar,
        'europeana-mena': cmd_europeana_mena,
        'ia-arab-mena': cmd_ia_arab_mena,
        'wikidata-mena-places': cmd_wikidata_mena_places,
        'hijri-date-convert': cmd_hijri_date_convert,
        'decode-arab-names': cmd_decode_arab_names,
        'route-mena-region': cmd_route_mena_region,
    }
    try:
        payload = dispatch[args.command](args)
        _emit_output(payload, getattr(args, 'output', None))
        return 0
    except Exception as exc:
        err = {'status': 'ERROR', 'command': args.command, 'error': str(exc)}
        print(json.dumps(err, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
