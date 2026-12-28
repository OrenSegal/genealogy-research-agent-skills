#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Pacific Islander (Polynesian, Micronesian & Melanesian) Genealogy.

Live API subcommands:
  digitalnz-pacific       Query DigitalNZ Open v3 API (Māori Whakapapa, Papers Past Pacific news
                          for Samoa/Tonga/Fiji/Cook Islands/Tahiti/Hawaii, Māori Land Court
                          notices, and Auckland Museum Online Cenotaph Pacific servicemen).
                          Supports optional --api-key / DIGITALNZ_API_KEY and reports shared
                          anonymous quota exhaustion (HTTP 403) cleanly without crashing.
  nara-pacific            Query US National Archives Catalog (/proxy/v3/records/search) scoped to
                          Territory of Hawaii (1900-1950), American Samoa (1920-1950), Guam
                          (1920-1950), and Trust Territory of the Pacific Islands (Micronesia:
                          Palau, Marshall Islands, FSM, Northern Marianas).
  ia-pacific              Query Internet Archive advancedsearch.php for 19th-c. Hawaiian Māhele /
                          Nupepa / Kingdom records, Samoan/Tongan/Fijian/Māori colonial blue
                          books, Spanish Marianas/Guam histories, and LMS/Methodist/Catholic
                          Pacific mission registers.
  wikidata-pacific        Query Wikidata MediaWiki API (wbsearchentities + wbgetentities) to
                          resolve Pacific islands, ahupuaʻa, iwi, districts, figures, and
                          colonial vs Indigenous names + P625 coordinates.
  qsa-south-sea-islanders Query Queensland State Archives Open Data CKAN Datastore for
                          Australian South Sea Islanders (1867-1948 / Blackbirding 1863-1904)
                          from Vanuatu, Solomon Islands, PNG, and New Caledonia.

Deterministic archival & cultural-naming tools:
  decode-pacific-naming   Analyze Pacific naming systems, orthography, adoption & traps:
                          Native Hawaiian 1860 Name Law + hānai + K/T, L/R, W/V shifts;
                          Samoan Matai titles vs birth names; Guam/CNMI CHamoru Familian
                          clan nicknames; Māori Ingoa/Whakapapa; Tongan Tohi Hohoko; Fijian
                          Vola ni Kawa Bula (VKB); and Micronesian matrilineal clans (Kebliil,
                          Bwij, Einang).
  route-pacific-island    Deterministic deep archive playbooks across 9 Pacific regions
                          (Hawaii, Samoa, Tonga, Aotearoa Māori, Fiji, Guam & Marianas,
                          Tahiti/French Polynesia, Micronesia, Melanesia) + Oral Genealogy
                          Sovereignty & Sacred-Knowledge Protocol.

Stdlib-only, cross-process file-locked 1 req/s rate limit (/tmp/pacific_islander_ratelimit.lock),
UTF-8 JSON output via --output.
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
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/pacific_islander_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'PacificIslanderGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


def rate_limited_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> tuple[str, dict[str, str]]:
    """Perform HTTP GET with cross-process fcntl 1 req/s rate limit and exponential backoff."""
    req_headers = {'User-Agent': USER_AGENT}
    if headers:
        req_headers.update(headers)

    for attempt in range(retries):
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

        req = urllib_request.Request(url, headers=req_headers)
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read().decode('utf-8', errors='replace')
                return body, resp_headers
        except urllib_error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = e.read().decode('utf-8', errors='replace')[:1000]
            except OSError:
                err_body = str(e.reason)
            raise RuntimeError(f'HTTP {e.code} for {url}: {err_body}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {e}') from e
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
) -> dict:
    """Fetch JSON over HTTP GET, verifying the response is actual JSON rather than an HTML shell."""
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    text, resp_headers = rate_limited_get(url, headers=hdrs, timeout=timeout)
    ctype = resp_headers.get('content-type', '').lower()
    stripped = text.lstrip()
    if 'html' in ctype or stripped.startswith('<!doctype') or stripped.startswith('<html'):
        raise RuntimeError(
            f'Endpoint returned HTML instead of JSON (content-type={ctype!r}) for {url}'
        )
    return json.loads(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', str(text), flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    return re.sub(r'\s+', ' ', html_lib.unescape(cleaned)).strip()


def strip_diacritics(text: str) -> str:
    """Strip macrons/diacritics and Polynesian ʻokina/fakauʻa glottal marks for ASCII query variants."""
    replaced = (
        text.replace('ʻ', '')
        .replace('ʼ', '')
        .replace('‘', '')
        .replace('’', '')
        .replace("'", '')
        .replace('`', '')
    )
    nfd = unicodedata.normalize('NFD', replaced)
    return ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')


# ---------------------------------------------------------------------------
# 1. Live API: DigitalNZ Open v3 (Māori Whakapapa, Papers Past Pacific, Cenotaph)
# ---------------------------------------------------------------------------

DIGITALNZ_REGION_TERMS: dict[str, str] = {
    'all': '',
    'maori': 'Maori OR Whakapapa OR "Maori Land Court" OR iwi',
    'samoa': 'Samoa OR Apia OR Upolu OR Savaii OR Pago',
    'tonga': 'Tonga OR Nukualofa OR Vavau OR Tongatapu',
    'fiji': 'Fiji OR Suva OR Levuka OR Bau',
    'cook-islands': '"Cook Islands" OR Rarotonga OR Aitutaki',
    'tahiti': 'Tahiti OR Papeete OR "Society Islands" OR Marquesas',
    'hawaii': 'Hawaii OR Honolulu OR Sandwich Islands',
    'niue': 'Niue',
    'pacific': 'Pacific OR Samoa OR Tonga OR Fiji OR Rarotonga OR Maori',
}


def cmd_digitalnz_pacific(args: argparse.Namespace) -> dict:
    """Query DigitalNZ Open v3 API for Māori Whakapapa, Papers Past Pacific news & Cenotaph."""
    limit = min(max(args.limit, 1), 100)
    raw_q = args.query.strip()
    reg_key = (args.region or 'all').strip().lower()
    reg_clause = DIGITALNZ_REGION_TERMS.get(reg_key, '')
    effective_q = f'({raw_q}) AND ({reg_clause})' if (reg_clause and not args.raw) else raw_q

    params: list[tuple[str, str]] = [
        ('text', effective_q),
        ('per_page', str(limit)),
        ('page', str(max(args.page, 1))),
    ]
    api_key = (args.api_key or os.environ.get('DIGITALNZ_API_KEY', '')).strip()
    if api_key:
        params.append(('api_key', api_key))

    if args.category and args.category.lower() != 'all':
        cat_map = {
            'newspapers': 'Newspapers',
            'archives': 'Archives',
            'images': 'Images',
            'books': 'Books',
            'manuscripts': 'Manuscripts',
            'maps': 'Maps',
            'articles': 'Articles',
        }
        cat_val = cat_map.get(args.category.lower(), args.category)
        params.append(('and[category][]', cat_val))
    if args.century:
        params.append(('and[century][]', str(args.century)))
    if args.partner:
        params.append(('and[content_partner][]', args.partner.strip()))

    url = 'https://api.digitalnz.org/v3/records.json?' + urllib_parse.urlencode(params)
    redacted_url = url.replace(api_key, '***') if api_key else url

    try:
        raw = rate_limited_get_json(url, timeout=25)
    except RuntimeError as exc:
        msg = str(exc)
        if 'HTTP 403' in msg and 'anonymous key has reached the maximum' in msg.lower():
            return {
                'archive': 'DigitalNZ Open v3 API (Papers Past Pacific, Māori Land Court Notices, Online Cenotaph)',
                'status': 'ANONYMOUS_DAILY_QUOTA_EXHAUSTED_HTTP_403',
                'query_url': redacted_url,
                'query': effective_q,
                'region_filter': reg_key,
                'category_filter': args.category,
                'total_hits': 0,
                'returned': 0,
                'records': [],
                'action_required': (
                    'DigitalNZ returned HTTP 403 because the shared anonymous daily API quota is exhausted today. '
                    'Pass a free personal DigitalNZ v3 key via --api-key YOUR_KEY or DIGITALNZ_API_KEY=... '
                    '(register at https://digitalnz.org/developers/api-docs-v3), or search Papers Past / '
                    'DigitalNZ directly in a browser.'
                ),
            }
        raise

    search_box = raw.get('search') or {}
    results = []
    for item in (search_box.get('results') or [])[:limit]:
        results.append({
            'id': item.get('id'),
            'title': item.get('title'),
            'description': strip_html(item.get('description'))[:600] if item.get('description') else None,
            'category': item.get('category'),
            'content_partner': item.get('content_partner'),
            'collection': item.get('collection'),
            'date': item.get('date'),
            'landing_url': item.get('landing_url'),
            'source_url': item.get('source_url'),
        })

    return {
        'archive': 'DigitalNZ Open v3 API (Papers Past Pacific, Māori Land Court Notices, Online Cenotaph)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': redacted_url,
        'query': effective_q,
        'region_filter': reg_key,
        'category_filter': args.category,
        'century_filter': args.century,
        'total_hits': search_box.get('result_count', len(results)),
        'returned': len(results),
        'records': results,
        'research_note': (
            'DigitalNZ v3 indexes 5.51M+ Papers Past newspaper articles (including NZ coverage of Samoa, Tonga, '
            'Fiji, Cook Islands, Tahiti, Hawaii, and Māori Land Court notices) plus Auckland Museum Online Cenotaph '
            'Pacific servicemen dossiers.'
        ),
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP 200 API: US National Archives Catalog (/proxy/v3/records/search)
# ---------------------------------------------------------------------------

NARA_PACIFIC_SCOPES: dict[str, dict[str, object]] = {
    'all': {
        'label': 'All US Pacific Territories & Islands',
        'terms': '',
        'recommended_rgs': ['29', '38', '126', '85', '350', '407'],
    },
    'hawaii': {
        'label': 'Territory of Hawaii (1900-1959; Censuses 1900-1950, INS, Military)',
        'terms': 'Territory of Hawaii',
        'recommended_rgs': ['29', '85', '126', '38', '163', '407'],
    },
    'american-samoa': {
        'label': 'American Samoa (1900-present; US Naval Govt & Censuses 1920-1950)',
        'terms': 'American Samoa',
        'recommended_rgs': ['29', '38', '80', '126', '284'],
    },
    'guam': {
        'label': 'Guam (1898-present; US Naval Govt & Censuses 1920-1950, Spanish-American War transfers)',
        'terms': 'Guam',
        'recommended_rgs': ['29', '38', '80', '126', '350'],
    },
    'ttpi-micronesia': {
        'label': 'Trust Territory of the Pacific Islands (1947-1994; Palau, Marshalls, FSM, Northern Marianas)',
        'terms': 'Trust Territory of the Pacific Islands',
        'recommended_rgs': ['126', '38', '313', '350'],
    },
    'pacific': {
        'label': 'Broad US Pacific Holdings',
        'terms': 'Pacific Islands',
        'recommended_rgs': ['29', '38', '126', '85'],
    },
}


def cmd_nara_pacific(args: argparse.Namespace) -> dict:
    """Query the live NARA Catalog /proxy/v3/records/search JSON endpoint scoped to US Pacific territories."""
    terr = (args.territory or 'all').strip().lower()
    scope_info = NARA_PACIFIC_SCOPES.get(terr)
    if not scope_info:
        raise ValueError(f'Unknown --territory {args.territory!r}')

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-pacific')

    effective_q = raw_q
    scope_terms = str(scope_info['terms'] or '').strip()
    if raw_q and scope_terms and not args.raw and scope_terms.lower() not in raw_q.lower():
        effective_q = f'{raw_q} {scope_terms}'

    params: dict[str, str] = {
        'limit': str(min(max(args.limit, 1), 100)),
        'page': str(max(args.page, 1)),
    }
    if naid:
        params['naId_is'] = naid
    else:
        params['q'] = effective_q

    if args.record_group:
        params['recordGroupNumber'] = str(args.record_group).strip()
    if args.online_only:
        params['availableOnline'] = 'true'
    if args.level:
        params['levelOfDescription'] = args.level.strip()

    url = 'https://catalog.archives.gov/proxy/v3/records/search?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url, timeout=30)

    hits_box = raw.get('body', {}).get('hits', {})
    total_obj = hits_box.get('total') or {}
    total_val = total_obj.get('value') if isinstance(total_obj, dict) else int(total_obj or 0)

    records = []
    for hit in (hits_box.get('hits') or [])[: args.limit]:
        rec = (hit.get('_source') or {}).get('record') or {}
        rec_naid = rec.get('naId')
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
                'designator': obj.get('objectDesignator'),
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
            'naId': rec_naid,
            'catalog_url': f'https://catalog.archives.gov/id/{rec_naid}' if rec_naid else None,
            'title': rec.get('title'),
            'level_of_description': rec.get('levelOfDescription'),
            'scope_note': strip_html(rec.get('scopeAndContentNote'))[:600],
            'ancestors': ancestors,
            'microform_publications': microforms,
            'digital_objects_count': len(dig_objs),
            'sample_digital_objects': sample_objects,
        })

    return {
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Pacific Territories)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'territory': terr,
        'territory_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'query': effective_q if not naid else None,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: Internet Archive Pacific Historical Works & Mission Texts
# ---------------------------------------------------------------------------

IA_PACIFIC_REGIONS: dict[str, str] = {
    'all': '(Hawaii OR Hawaiian OR Samoa OR Tonga OR Fiji OR Maori OR Guam OR Marianas OR Tahiti OR Micronesia OR Melanesia OR Polynesia)',
    'hawaii': '(Hawaii OR Hawaiian OR Honolulu OR Mahele OR Nupepa OR Kauai OR Maui OR Oahu)',
    'samoa': '(Samoa OR Samoan OR Apia OR Tutuila OR Upolu OR Savaii)',
    'tonga': '(Tonga OR Tongan OR Tongatapu OR Nukualofa OR Vavau)',
    'fiji': '(Fiji OR Fijian OR Suva OR Levuka OR Bau)',
    'maori': '(Maori OR "New Zealand" OR Aotearoa OR Waikato OR Ngapuhi OR Rotorua)',
    'guam-marianas': '(Guam OR Marianas OR Marianne OR Chamorro OR Saipan OR Agana OR Hagatna)',
    'tahiti': '(Tahiti OR Tahitian OR "Society Islands" OR Marquesas OR Papeete OR "French Polynesia")',
    'micronesia': '(Micronesia OR Caroline OR Marshall OR Palau OR Pelew OR Ponape OR Truk OR Yap OR Gilbert)',
    'melanesia': '(Melanesia OR "New Hebrides" OR Vanuatu OR Solomon OR "New Guinea" OR Papua OR "New Caledonia" OR Kanak)',
}

IA_PACIFIC_DOC_CLAUSES: dict[str, str] = {
    'all': '',
    'mahele-nupepa': '(Mahele OR "Land Commission" OR Nupepa OR Kuokoa OR "Hawaiian Kingdom" OR genealogy OR Mookuauhau)',
    'mission-register': '(missionary OR "London Missionary Society" OR Wesleyan OR Methodist OR Catholic OR Marist OR Anglican OR baptism OR church)',
    'colonial-bluebook': '("blue book" OR "colonial report" OR gazette OR "high commissioner" OR consular OR ordinance OR administrative)',
    'genealogy-history': '(genealogy OR history OR tradition OR legends OR "Polynesian Society" OR "Bishop Museum" OR lineage)',
    'newspaper': '(newspaper OR gazette OR nupepa OR chronicle OR herald OR star OR advertiser)',
    'census-directory': '(census OR directory OR almanac OR "Thrum" OR registers OR "voters")',
}


def cmd_ia_pacific(args: argparse.Namespace) -> dict:
    """Query Internet Archive advancedsearch.php for Pacific historical books, Mahele, blue books & missions."""
    region = (args.region or 'all').strip().lower()
    doc_type = (args.doc_type or 'all').strip().lower()

    parts = ['mediatype:texts', f'({args.query.strip()})']
    if not args.raw:
        parts.append(IA_PACIFIC_REGIONS[region])
    if IA_PACIFIC_DOC_CLAUSES.get(doc_type):
        parts.append(IA_PACIFIC_DOC_CLAUSES[doc_type])
    if args.start_year is not None or args.end_year is not None:
        ymin = str(args.start_year if args.start_year is not None else 1600).zfill(4)
        ymax = str(args.end_year if args.end_year is not None else 2026).zfill(4)
        parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(parts)
    rows = min(max(args.limit, 1), 100)
    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'language', 'collection', 'description', 'downloads'],
        'rows': str(rows),
        'page': str(max(args.page, 1)),
        'output': 'json',
    }
    url = 'https://archive.org/advancedsearch.php?' + urllib_parse.urlencode(params, doseq=True)
    raw = rate_limited_get_json(url, timeout=25)
    resp = raw.get('response') or {}

    docs = []
    for d in (resp.get('docs') or [])[:rows]:
        ident = d.get('identifier', '')
        desc = d.get('description')
        if isinstance(desc, list):
            desc = ' '.join(str(x) for x in desc)
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'date': d.get('date'),
            'creator': d.get('creator'),
            'language': d.get('language'),
            'downloads': d.get('downloads'),
            'collection': d.get('collection'),
            'snippet': strip_html(desc)[:450] if desc else '',
            'url': f'https://archive.org/details/{ident}' if ident else '',
            'djvu_text_url': f'https://archive.org/download/{ident}/{ident}_djvu.txt' if ident else '',
        })

    return {
        'archive': 'Internet Archive Pacific Historical Texts (Māhele, Nupepa, Blue Books, Mission Registers)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'solr_query': full_q,
        'region': region,
        'doc_type': doc_type,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Wikidata Pacific Multilingual Place & Person Resolver
# ---------------------------------------------------------------------------

def _extract_wd_claims(claims: dict, prop: str) -> tuple[list[str], list[str], list[dict]]:
    vals: list[str] = []
    qids: list[str] = []
    coords: list[dict] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue')
        if not dv:
            continue
        dtype = dv.get('type')
        val = dv.get('value')
        if dtype == 'time' and isinstance(val, dict):
            vals.append(str(val.get('time', '')).lstrip('+').split('T')[0])
        elif dtype == 'wikibase-entityid' and isinstance(val, dict):
            qid = val.get('id')
            if qid:
                qids.append(qid)
        elif dtype == 'string' and isinstance(val, str):
            vals.append(val)
        elif dtype == 'monolingualtext' and isinstance(val, dict):
            txt = val.get('text')
            lang = val.get('language')
            if txt:
                vals.append(f'{txt} ({lang})' if lang else txt)
        elif dtype == 'globecoordinate' and isinstance(val, dict):
            lat = val.get('latitude')
            lon = val.get('longitude')
            if lat is not None and lon is not None:
                coords.append({'latitude': round(float(lat), 5), 'longitude': round(float(lon), 5)})
    return vals, qids, coords


PACIFIC_WD_LANGS = 'en|haw|mi|sm|to|ty|fj|ch|fr|es|de|ja|tpi|bi'


def cmd_wikidata_pacific(args: argparse.Namespace) -> dict:
    """Resolve Pacific islands, ahupuaʻa, iwi, districts, colonial/Indigenous names & coordinates."""
    limit = min(max(args.limit, 1), 15)
    search_lang = (args.language or 'en').strip()
    s_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': search_lang,
        'type': 'item',
        'limit': str(limit),
        'format': 'json',
    })
    sdata = rate_limited_get_json(s_url)
    hits = sdata.get('search') or []
    ids = [h['id'] for h in hits if h.get('id')]
    if not ids:
        return {
            'archive': 'Wikidata Pacific Multilingual Place, Iwi, Ahupuaʻa & Person Resolver',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'query_url': s_url,
            'query': args.query.strip(),
            'returned': 0,
            'records': [],
        }

    e_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|aliases|descriptions|claims|sitelinks',
        'languages': PACIFIC_WD_LANGS,
        'format': 'json',
    })
    edata = rate_limited_get_json(e_url)
    entities = edata.get('entities') or {}

    prop_map = {
        'P31': 'instance_of',
        'P17': 'countries',
        'P131': 'admin_territories',
        'P706': 'located_in_terrain_feature',
        'P19': 'birth_places',
        'P20': 'death_places',
        'P22': 'fathers',
        'P25': 'mothers',
        'P26': 'spouses',
        'P27': 'citizenships',
        'P172': 'ethnic_groups',
    }
    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in prop_map:
            _, qlist, _ = _extract_wd_claims(claims, prop)
            ref_qids.update(qlist[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        r_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en|haw|mi|sm|to|ty|fj|ch',
            'format': 'json',
        })
        rdata = rate_limited_get_json(r_url)
        for rqid, rent in (rdata.get('entities') or {}).items():
            lbls = rent.get('labels', {})
            val = None
            for lcode in ('en', 'haw', 'mi', 'sm', 'to', 'ty', 'fj', 'ch'):
                if lcode in lbls and lbls[lcode].get('value'):
                    val = lbls[lcode]['value']
                    break
            if val:
                ref_labels[rqid] = val

    records = []
    for qid in ids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        _, p31_qids, _ = _extract_wd_claims(claims, 'P31')
        is_human = 'Q5' in p31_qids
        if args.persons_only and p31_qids and not is_human:
            continue

        _, _, coords = _extract_wd_claims(claims, 'P625')
        native_labels, _, _ = _extract_wd_claims(claims, 'P1705')
        official_names, _, _ = _extract_wd_claims(claims, 'P1448')
        births, _, _ = _extract_wd_claims(claims, 'P569')
        deaths, _, _ = _extract_wd_claims(claims, 'P570')
        geonames_ids, _, _ = _extract_wd_claims(claims, 'P1566')
        dnzb_ids, _, _ = _extract_wd_claims(claims, 'P2745')
        adb_ids, _, _ = _extract_wd_claims(claims, 'P1907')
        cwgc_ids, _, _ = _extract_wd_claims(claims, 'P1908')
        fag_ids, _, _ = _extract_wd_claims(claims, 'P535')

        labels_multilingual = {
            lang: obj.get('value')
            for lang, obj in (ent.get('labels') or {}).items()
            if obj.get('value')
        }
        aliases_multilingual = {
            lang: [a.get('value') for a in arr if a.get('value')]
            for lang, arr in (ent.get('aliases') or {}).items()
            if arr
        }

        resolved_refs: dict[str, list[str]] = {}
        for prop, key in prop_map.items():
            _, qlist, _ = _extract_wd_claims(claims, prop)
            vals = [ref_labels.get(q, q) for q in qlist[:5]]
            if vals:
                resolved_refs[key] = vals

        enwiki = ent.get('sitelinks', {}).get('enwiki', {}).get('title')
        ext_links: dict[str, list[str]] = {}
        if geonames_ids:
            ext_links['geonames_P1566'] = [f'https://www.geonames.org/{x}' for x in geonames_ids]
        if dnzb_ids:
            ext_links['dictionary_of_nz_biography_P2745'] = [
                f'https://teara.govt.nz/en/biographies/{x}' for x in dnzb_ids
            ]
        if adb_ids:
            ext_links['australian_dictionary_of_biography_P1907'] = [
                f'https://adb.anu.edu.au/biography/{x}' for x in adb_ids
            ]
        if cwgc_ids:
            ext_links['cwgc_P1908'] = [
                f'https://www.cwgc.org/find-records/find-war-dead/casualty-details/{x}/' for x in cwgc_ids
            ]
        if fag_ids:
            ext_links['find_a_grave_P535'] = [f'https://www.findagrave.com/memorial/{x}' for x in fag_ids]

        records.append({
            'qid': qid,
            'is_human': is_human,
            'label_en': labels_multilingual.get('en'),
            'description': (ent.get('descriptions') or {}).get('en', {}).get('value'),
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'enwiki_url': (
                'https://en.wikipedia.org/wiki/' + urllib_parse.quote(enwiki.replace(' ', '_'))
            ) if enwiki else None,
            'multilingual_labels': labels_multilingual,
            'multilingual_aliases': aliases_multilingual,
            'native_labels_P1705': native_labels,
            'official_names_P1448': official_names,
            'coordinates_P625': coords,
            'birth_dates': births,
            'death_dates': deaths,
            **resolved_refs,
            'external_ids_and_urls': ext_links,
        })

    return {
        'archive': 'Wikidata Pacific Multilingual Place, Iwi, Ahupuaʻa & Person Resolver',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': s_url,
        'query': args.query.strip(),
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 5. Live HTTP 200 Bonus API: Queensland South Sea Islanders (1867-1948)
# ---------------------------------------------------------------------------

QSA_SSI_RESOURCES: list[tuple[str, str, str]] = [
    (
        '98047f82-0b4e-4e9e-9d3d-c7b55457229a',
        'australian-south-sea-islanders-1867-to-1948',
        'Australian South Sea Islanders 1867-1948 (incl. Inspector of Pacific Islanders & 1906 Exemption/Deportation)',
    ),
    (
        '84afe2e2-0d1a-48f0-8d3c-2d66e8b63f14',
        'south-sea-islanders-1867-to-1908-combined',
        'South Sea Islanders 1867-1908 Combined Index (Blackbirding / Sugar Plantation Contracts)',
    ),
]


def cmd_qsa_south_sea_islanders(args: argparse.Namespace) -> dict:
    """Query Queensland State Archives Open Data for Melanesian / South Sea Islander registers."""
    limit = min(max(args.limit, 1), 25)
    all_records: list[dict] = []
    tables_queried: list[dict] = []

    for rid, slug, label in QSA_SSI_RESOURCES:
        params = {
            'resource_id': rid,
            'q': args.query.strip(),
            'limit': str(limit),
        }
        url = 'https://www.data.qld.gov.au/api/3/action/datastore_search?' + urllib_parse.urlencode(params)
        raw = rate_limited_get_json(url, timeout=25)
        res = raw.get('result') or {}
        tables_queried.append({
            'resource_id': rid,
            'dataset': slug,
            'label': label,
            'total_matches': res.get('total', 0),
            'query_url': url,
        })
        skip_keys = {'_id', '_full_text', 'rank', 'Description'}
        for rec in (res.get('records') or [])[:limit]:
            cleaned: dict[str, object] = {'dataset': slug}
            for k, v in rec.items():
                if k not in skip_keys and v not in (None, ''):
                    cleaned[k] = v
            all_records.append(cleaned)

    return {
        'archive': 'Queensland State Archives Open Data — Australian South Sea Islanders (Melanesia 1867-1948)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': args.query.strip(),
        'tables_queried': tables_queried,
        'returned': len(all_records),
        'records': all_records,
        'genealogical_note': (
            'Covers ~62,000+ Melanesian laborers recruited/blackbirded from Vanuatu (Tanna, Epi, Ambrym, Malakula), '
            'Solomon Islands (Malaita, Guadalcanal), PNG, and Loyalty Islands to Queensland sugar plantations (1863-1904), '
            'plus 1906 Pacific Island Labourers Act deportation & exemption files.'
        ),
    }


# ---------------------------------------------------------------------------
# 6. Deterministic Tool: decode-pacific-naming
# ---------------------------------------------------------------------------

SAMOAN_MATAI_TITLES: dict[str, str] = {
    'tui': 'Paramount royal/district title prefix (e.g., Tui Atua, Tui Aʻana, Tui Manuʻa)',
    'malietoa': 'Paramount Tamaʻāiga title (Tuamasaga / Savaiʻi / Manono)',
    'mataʻafa': 'Paramount Tamaʻāiga title (Faleata / Atua)',
    'mataafa': 'Paramount Tamaʻāiga title (Faleata / Atua)',
    'tupua': 'Paramount Tamaʻāiga title (Tupua Tamasese — Aʻana)',
    'tamasese': 'Paramount Tamaʻāiga title (Vaimauga / Aʻana)',
    'tuimalealiʻifano': 'Paramount Tamaʻāiga title (Falelatai)',
    'tuimalealiifano': 'Paramount Tamaʻāiga title (Falelatai)',
    'savea': 'High-ranking aliʻi matai title (Matatufu / Palauli / Falelatai)',
    'faleomavaega': 'High-ranking matai title (Leone / Tutuila)',
    'leota': 'High-ranking matai title (Gautavai / Savaiʻi & Upolu)',
    'pule': 'Tulāfale / orator matai title',
    'fuataga': 'Matai title (Tutuila / Upolu)',
    'tuilaepa': 'High-ranking matai title (Lepa, Atua)',
    'fiame': 'High-ranking matai title (Lotofaga, Atua)',
    'faumuina': 'High-ranking matai title (Lepea / Safata)',
    'mauga': 'Paramount aliʻi title (Pago Pago, Tutuila)',
    'satele': 'High-ranking aliʻi title (Vailoa, Tutuila)',
    'tufele': 'Paramount district title (Manuʻa)',
    'letuli': 'High-ranking title (Iliʻili, Tutuila)',
    'fuimaono': 'High-ranking title (Saloʻo / Falealili)',
    'lutu': 'High-ranking title (Fagatogo, Tutuila)',
    'lauaki': 'Prominent tulāfale orator title (Safotulafai, Savaiʻi)',
    'toʻomata': 'High-ranking matai title (Solosolo / Savaiʻi)',
    'toomata': 'High-ranking matai title (Solosolo / Savaiʻi)',
    'suʻa': 'High-ranking matai title (Lefaga / Manuʻa)',
    'sua': 'High-ranking matai title',
}

CHAMORU_SURNAMES: set[str] = {
    'ada', 'aguon', 'arriola', 'babauta', 'blas', 'borja', 'cabrera', 'calvo',
    'camacho', 'castro', 'cepeda', 'chargualaf', 'charfauros', 'crisostomo',
    'cruz', 'de la cruz', 'del rosario', 'de leon guerrero', 'diaz', 'duenas',
    'fejeran', 'flores', 'franquez', 'garrido', 'guerrero', 'gumataotao',
    'herrera', 'iglesias', 'leon guerrero', 'lizama', 'lujan', 'manglona',
    'manibusan', 'martinez', 'mendiola', 'mesa', 'nauta', 'palomo',
    'pangelinan', 'perez', 'quinata', 'quintanilla', 'reyes', 'rivera',
    'roberto', 'rosario', 'sablan', 'salas', 'san agustin', 'san nicolas',
    'sanchez', 'santos', 'siguenza', 'taijeron', 'taitano', 'tenorio',
    'terlaje', 'torres', 'toves', 'tudela', 'ulloa', 'untalan', 'valenzuela',
    'villagomez',
}

CHAMORU_COMPOUND_SURNAMES: dict[str, list[str]] = {
    'leon guerrero': ['De Leon Guerrero', 'Leon Guerrero', 'Leon-Guerrero', 'Guerrero', 'Leon'],
    'de leon guerrero': ['De Leon Guerrero', 'Leon Guerrero', 'Guerrero', 'De Leon'],
    'san nicolas': ['San Nicolas', 'San-Nicolas', 'Nicolas'],
    'san agustin': ['San Agustin', 'San-Agustin', 'Agustin'],
    'de la cruz': ['De la Cruz', 'Dela Cruz', 'Cruz'],
    'del rosario': ['Del Rosario', 'Rosario'],
}

TONGAN_TITLES: set[str] = {
    'tupou', 'tungi', 'maʻafu', 'maafu', 'vaea', 'fielakepa', 'fusituʻa', 'fusitua',
    'kalanivalu', 'lātū', 'latu', 'nuku', 'ulukalala', 'veikune', 'tuʻi pelehake',
    'ata', 'fotu', 'kalaniuvalu', 'luani', 'niukapu', 'tuʻivakanō', 'tuivakano',
}

HAWAIIAN_MARKERS: set[str] = {
    'kamehameha', 'kalakaua', 'liliuokalani', 'kaahumanu', 'kapiolani', 'kealoha',
    'kekoa', 'kala', 'kaimana', 'kahale', 'kapono', 'kane', 'lani', 'mahoe',
    'malo', 'paki', 'pauahi', 'bishop', 'kawananakoa', 'kalani', 'mokihana',
    'naehu', 'opunui', 'paaluhi', 'waimea', 'kona', 'hilo',
}

MAORI_MARKERS: set[str] = {
    'ngata', 'tama', 'te', 'rangi', 'ranginui', 'tawhiao', 'potatau', 'whina',
    'pomare', 'buck', 'hiroa', 'parata', 'taiaroa', 'kerekere', 'te rangi',
    'waikato', 'ngapuhi', 'arawa', 'tuhoe', 'tainui', 'kahungunu',
}

FIJIAN_MARKERS: set[str] = {
    'ratu', 'adi', 'ro', 'buli', 'turi', 'cakobau', 'mara', 'sukuna',
    'ganilau', 'bavadra', 'rabuka', 'vunivalu', 'koro', 'naivalu', 'ravouvou',
}

PACIFIC_NAMING_RULES: dict[str, dict[str, object]] = {
    'hawaiian': {
        'culture_label': 'Native Hawaiian (Kānaka Maoli)',
        'critical_law_or_milestone': (
            '1860 Name Law Firewall — King Kamehameha IV’s "Act to Regulate Names" (August 24, 1860)'
        ),
        'summary': (
            'Prior to August 24, 1860, Native Hawaiians used single personal names (inoa) rather than hereditary '
            'Western surnames. The 1860 statute mandated that married women adopt their husband’s name and children '
            'adopt their father’s name as a family surname — yet in practice, siblings born before/around 1860 often '
            'chose DIFFERENT surnames (one taking their father’s personal name, another keeping their own personal '
            'name as a surname, or adopting a grandfather’s/aliʻi name!).'
        ),
        'adoption_and_kinship_rules': [
            'Hānai (Traditional Loving Adoption): Children raised by grandparents, aunts, uncles, or close friends '
            'via hānai often carry the hānai parents’ surname in censuses or church rolls while retaining biological '
            'claims in Māhele or probate records. ALWAYS document BOTH biological (mākua ponoʻī) and hānai parents respectfully.',
            'Hawaiian Naming Traditions (Inoa): Inoa pō (dream name), inoa ʻūlāleo (spirit-voice name), and '
            'inoa hoʻomanaʻo (commemorative name) carry deep spiritual meaning and cross-generational family links.',
        ],
        'orthography_and_mission_shifts': [
            'Diacritics: Modern Hawaiian uses the ʻokina (ʻ, glottal stop — a consonant!) and kahakō (macron: ā ē ī ō ū). '
            '19th/early-20th c. censuses, ship manifests, and Nupepa omit or replace ʻokina with apostrophes/hyphens/spaces '
            '(e.g., Kaʻahumanu -> Kaahumanu / Ka ahu manu). Always search both WITH and WITHOUT diacritics.',
            'Pre-1850 Mission Orthography Standardization (1826 Alphabet): Early foreign/missionary clerks wrote '
            'K↔T (Kamehameha/Tamehameha, Kauaʻi/Tauai, Kealakekua/Karakakooa), L↔R (Honolulu/Honoruru, Liholiho/Rihoriho), '
            'W↔V (Hawaiʻi/Owhyhee, Waikīkī/Waititi), and P↔B.',
        ],
    },
    'samoan': {
        'culture_label': 'Samoan (Independent Samoa & American Samoa)',
        'critical_law_or_milestone': 'Samoan Matai Title vs. Birth Name Trap (Suafa vs. Igoa Tauleʻaleʻa)',
        'summary': (
            'A Samoan chief’s Matai title (aliʻi high chief or tulāfale orator) replaces or precedes their birth name '
            'in adult censuses, Land & Titles Court dossiers, church rolls, and newspapers. Crucially, a Matai title '
            'is NOT a fixed patrilineal Western surname — upon a holder’s death, the ʻāiga (extended family) bestows '
            'the title on a chosen successor (brother, nephew, cousin, daughter, or son)!'
        ),
        'adoption_and_kinship_rules': [
            'Never treat a Matai title (e.g., Tui, Malietoa, Mataʻafa, Tupua, Savea, Leota, Mauga, Satele) as proof '
            'of parent-child surname continuity without verifying the village (nuʻu), ʻāiga, and birth name.',
            'Women and untitled men often carry their father’s personal name OR a family matai title as an adopted US/NZ '
            'surname in 20th-century migration records, splitting siblings across different surnames.',
        ],
        'orthography_and_mission_shifts': [
            'Samoan g is pronounced "ng" (as in "Pago Pago" = Pango Pango); early English/German clerks wrote "ng" or "g".',
            'The Samoan glottal stop (koma liliu ʻ) is frequently omitted in 1920–1950 American Samoa censuses and NZ records.',
        ],
    },
    'chamoru': {
        'culture_label': 'CHamoru / Chamorro (Guam & Northern Mariana Islands: Saipan, Tinian, Rota)',
        'critical_law_or_milestone': 'CHamoru Familian Clan-Name System & Spanish Compound-Surname Traps',
        'summary': (
            'Because 18th–19th century Spanish Catholic parish registration gave thousands of unrelated CHamoru families '
            'identical Spanish surnames (Cruz, Santos, Leon Guerrero, Camacho, Flores, Sablan, Borja, Taitano, Mendiola, '
            'Babauta, Pangelinan, Chargualaf, Quinata, San Nicolas), families are distinguished locally by their hereditary '
            'Familian (clan nickname — e.g., Familian Chamorro, Familian Biha, Familian Kiko, Familian Titang)!'
        ),
        'adoption_and_kinship_rules': [
            'Always record the Familian alongside the Spanish surname when interviewing elders or reading Guam obituaries '
            'and 1897 Spanish Padrón / 1920–1950 US Census entries — two "Jose Cruz" men in Agaña are often different Familian.',
            'Watch matronymic/poksai (customary CHamoru adoption) links and Spanish naming order (Given + Paternal + Maternal).',
        ],
        'orthography_and_mission_shifts': [
            'US Census & Navy clerks frequently split or dropped prefixes on compound surnames: '
            '"De Leon Guerrero" -> "Leon Guerrero" / "Guerrero" / "Leon"; "San Nicolas" -> "Nicolas"; "De la Cruz" -> "Cruz".',
            'Saipan/Tinian/Rota (CNMI) records add German (1899–1914) and Japanese South Seas Mandate (1914–1944) transliterations.',
        ],
    },
    'maori': {
        'culture_label': 'Māori (Aotearoa New Zealand)',
        'critical_law_or_milestone': 'Ingoa, Whakapapa, Māori Land Court Minute Books & Dialect Orthography',
        'summary': (
            'Traditional Māori naming tracks personal names (ingoa), baptismal English names paired with Māori surnames '
            '(e.g., Apirana Turupa Ngata; Te Rangi Hīroa / Peter Buck), and descent through waka, iwi, and hapū in '
            'Māori Land Court Minute Books (1865+).'
        ),
        'adoption_and_kinship_rules': [
            'Whāngai (Customary Māori Adoption): A tamaiti whāngai is raised openly within whānau/hapū and may inherit '
            'land rights through either birth or whāngai parents under tikanga — verify succession orders in Māori Land Court minutes.',
            'Separate Māori civil registration began in 1911 (marriages) and 1913 (births/deaths); earlier generations '
            'appear primarily in Anglican/Wesleyan/Catholic mission rolls and Native Land Court succession books.',
        ],
        'orthography_and_mission_shifts': [
            'Dialect & spelling shifts: South Island Ngāi Tahu "k" corresponds to northern "ng" (Kāi Tahu / Ngāi Tahu; '
            'Waitaki / Waitangi); Taranaki/Whanganui drops "h" in "wh" (Wanganui / Whanganui); older texts use double vowels '
            'instead of macrons (Maaori / Māori, Ngaapuhi / Ngāpuhi).',
        ],
    },
    'tongan': {
        'culture_label': 'Tongan (Kingdom of Tonga)',
        'critical_law_or_milestone': 'Tohi Hohoko (Oral/Royal Genealogies) & Noble Title Succession',
        'summary': (
            'Tongan nobility (houʻeiki / 33 hereditary noble titles) pass estate titles (e.g., Tupou, Maʻafu, Vaea, '
            'Fielakepa, Fusituʻa, Ulukalala, Tungi) through constitutional succession, while commoner families often '
            'took a father’s personal or Christianized name as a surname in late-19th/20th-century civil & church rolls.'
        ),
        'adoption_and_kinship_rules': [
            'Tongan customary adoption (ohi) places children with aunts/uncles/grandparents; track both birth and ohi parents.',
            'High-value repositories: Wesleyan/Methodist, Free Church of Tonga, Catholic, and LDS mission registers + Tonga Civil Registry.',
        ],
        'orthography_and_mission_shifts': [
            'Tongan uses the fakauʻa (ʻ) glottal stop, macron (toloi), and "ng" (written as "g" in some 19th-c. texts).',
        ],
    },
    'fijian': {
        'culture_label': 'Fijian (iTaukei & Indo-Fijian Girmitiyas)',
        'critical_law_or_milestone': 'Vola ni Kawa Bula (VKB) vs. Indo-Fijian Girmitiya Emigration Passes',
        'summary': (
            'Fiji contains two completely distinct genealogical systems: (1) Indigenous iTaukei clan registration in the '
            'official Vola ni Kawa Bula (VKB: yavusa -> mataqali -> tokatoka -> koro), where chiefly titles like Ratu (M) '
            'and Adi (F) precede personal names; and (2) Indo-Fijian descendants of 60,965 Girmitiyas (1879–1916), whose '
            'emigration passes list Indian zillah/thana/village and father’s name.'
        ),
        'adoption_and_kinship_rules': [
            'iTaukei records traditionally used single personal names or father’s personal name as a surname in Western '
            'documents, so the VKB mataqali & village (koro) are essential to link brothers carrying different surnames.',
            'Indo-Fijian Girmitiya emigrants often held single names + caste/honorific descriptors (Singh, Prasad, Lal, Khan) '
            'rather than fixed Western surnames.',
        ],
        'orthography_and_mission_shifts': [
            'Standard Fijian orthography trap (1835 Cargill/Cross system): "b" = mb (Bau = Mbau), "c" = th (Cakobau = Thakombau), '
            '"d" = nd (Nadi = Nandi), "g" = ng (Sigatoka = Singatoka), "q" = ngg (Beqa = Mbengga)! Search BOTH forms in colonial newspapers!',
        ],
    },
    'micronesian': {
        'culture_label': 'Micronesian (Palau, Marshall Islands, FSM: Yap/Chuuk/Pohnpei/Kosrae, Kiribati, Nauru)',
        'critical_law_or_milestone': 'Matrilineal Clan Systems Firewall (Palau Kebliil, Marshallese Bwij, Chuukese Einang)',
        'summary': (
            'Across most of Micronesia (Palau, Marshall Islands, Chuuk, Pohnpei, Kosrae, and outer Carolines), land rights, '
            'traditional titles, and clan identity are MATRILINEAL — passing through the MOTHER’s line (kebliil / blai in Palau, '
            'bwij / jowi in Marshalls, einang in Chuuk, sou/dipw in Pohnpei), NOT the father’s Western surname! '
            '(Yap combines patrilineal land estates [tabinaw] with matrilineal clans [genung].)'
        ),
        'adoption_and_kinship_rules': [
            'Never trace Micronesian land or title claims solely by paternal surname! Always record the mother’s clan '
            '(kebliil / bwij / einang) and home island/atoll.',
            'Japanese South Seas Mandate (Nan’yō Chō, 1914–1944) and US TTPI (1947–1986) records frequently converted '
            'father’s given name into a Western surname while Japanese-era records wrote names in katakana.',
        ],
        'orthography_and_mission_shifts': [
            'Multi-colonial orthography shifts: Spanish (e.g., Yap/Ponape/Palau) -> German (Pelew, Jaluit, Karolinen) -> '
            'Japanese katakana -> modern Micronesian orthographies (e.g., Truk -> Chuuk, Ponape -> Pohnpei, Kusaie -> Kosrae).',
        ],
    },
}


def _build_name_variants(name: str, culture: str) -> list[str]:
    variants: list[str] = []

    def add(v: str) -> None:
        v_clean = re.sub(r'\s+', ' ', v).strip()
        if v_clean and v_clean not in variants:
            variants.append(v_clean)

    add(name)
    ascii_name = strip_diacritics(name)
    add(ascii_name)

    tokens = ascii_name.split()
    lower_full = ascii_name.lower()

    # Compound CHamoru surname splits
    for comp, repls in CHAMORU_COMPOUND_SURNAMES.items():
        if comp in lower_full:
            for r in repls:
                add(re.sub(re.escape(comp), r, ascii_name, flags=re.I))

    # Strip recognized Samoan / Fijian titles if at start
    if tokens:
        t0 = tokens[0].lower()
        if t0 in SAMOAN_MATAI_TITLES or t0 in FIJIAN_MARKERS or t0 in TONGAN_TITLES:
            if len(tokens) > 1:
                add(' '.join(tokens[1:]))

    # Hawaiian / Polynesian pre-1850 consonant shifts (apply carefully)
    if culture in ('hawaiian', 'maori', 'tongan', 'samoan', 'all'):
        if 'k' in lower_full or 't' in lower_full:
            add(re.sub(r'K', 'T', re.sub(r'k', 't', ascii_name)))
            add(re.sub(r'T', 'K', re.sub(r't', 'k', ascii_name)))
        if 'l' in lower_full or 'r' in lower_full:
            add(re.sub(r'L', 'R', re.sub(r'l', 'r', ascii_name)))
            add(re.sub(r'R', 'L', re.sub(r'r', 'l', ascii_name)))
        if 'w' in lower_full or 'v' in lower_full:
            add(re.sub(r'W', 'V', re.sub(r'w', 'v', ascii_name)))
        if 'ng' in lower_full:
            add(re.sub(r'ng', 'k', ascii_name, flags=re.I))
            add(re.sub(r'ng', 'g', ascii_name, flags=re.I))
        if 'wh' in lower_full:
            add(re.sub(r'wh', 'w', ascii_name, flags=re.I))

    # Fijian phonetic colonial transcriptions (c->th, b->mb, d->nd, q->ngg, g->ng)
    if culture in ('fijian', 'all'):
        fij = ascii_name
        fij = re.sub(r'\bc', 'th', fij, flags=re.I)
        fij = re.sub(r'\bb', 'mb', fij, flags=re.I)
        fij = re.sub(r'\bd', 'nd', fij, flags=re.I)
        fij = re.sub(r'q', 'ngg', fij, flags=re.I)
        add(fij)

    return variants[:18]


def cmd_decode_pacific_naming(args: argparse.Namespace) -> dict:
    """Deterministic Pacific naming, adoption, diacritic, and clan-system analyzer."""
    name = args.name.strip()
    culture = args.culture.strip().lower()
    ascii_name = strip_diacritics(name)
    tokens_lower = [t.lower() for t in re.split(r'[\s\-]+', ascii_name) if t]
    full_lower = ascii_name.lower()

    detected_flags: list[dict[str, str]] = []
    inferred_cultures: list[str] = []

    # Check Samoan Matai titles
    for tok in tokens_lower:
        if tok in SAMOAN_MATAI_TITLES:
            inferred_cultures.append('samoan')
            detected_flags.append({
                'type': 'SAMOAN_MATAI_TITLE_DETECTED',
                'token': tok,
                'explanation': (
                    f'"{tok}" matches a known Samoan Matai title ({SAMOAN_MATAI_TITLES[tok]}). '
                    'Verify whether this is a bestowed chiefly title (suafa) or an adopted surname, '
                    'and pair with village (nuʻu) and ʻāiga.'
                ),
            })

    # Check CHamoru surnames
    for ch_s in sorted(CHAMORU_SURNAMES, key=len, reverse=True):
        if ch_s == full_lower or ch_s in full_lower.split() or (
            ' ' in ch_s and ch_s in full_lower
        ):
            inferred_cultures.append('chamoru')
            detected_flags.append({
                'type': 'CHAMORU_FAMILIAN_REQUIRED',
                'token': ch_s.title(),
                'explanation': (
                    f'"{ch_s.title()}" is a widespread CHamoru (Guam/CNMI) Spanish-era surname shared by '
                    'distinct families. Disambiguate using the hereditary Familian (clan nickname) and '
                    'village/barrio (1897 Spanish Census / 1920-1950 US Censuses).'
                ),
            })
            break

    # Check Fijian markers
    for tok in tokens_lower:
        if tok in FIJIAN_MARKERS:
            inferred_cultures.append('fijian')
            detected_flags.append({
                'type': 'FIJIAN_CHIEFLY_OR_ITAUKEI_MARKER',
                'token': tok,
                'explanation': (
                    f'"{tok}" is a Fijian iTaukei title/marker. Check the Vola ni Kawa Bula (VKB) '
                    'yavusa/mataqali/tokatoka registry and search colonial Fijian phonetic equivalents '
                    '(c=th, b=mb, d=nd, g=ng, q=ngg).'
                ),
            })

    # Check Tongan titles
    for tok in tokens_lower:
        if tok in TONGAN_TITLES:
            inferred_cultures.append('tongan')
            detected_flags.append({
                'type': 'TONGAN_TITLE_OR_SURNAME_MARKER',
                'token': tok,
                'explanation': (
                    f'"{tok}" corresponds to a Tongan noble/lineage title (Tohi Hohoko). Verify whether '
                    'it reflects a hereditary title or a 19th-century Christianized paternal name.'
                ),
            })

    # Check Hawaiian markers
    if any(tok in HAWAIIAN_MARKERS for tok in tokens_lower) or 'ʻ' in name or any(
        ch in name for ch in 'āēīōūĀĒĪŌŪ'
    ):
        inferred_cultures.append('hawaiian')
        detected_flags.append({
            'type': 'HAWAIIAN_1860_ACT_AND_HANAI_CHECK',
            'token': name,
            'explanation': (
                'Check pre-Aug 24, 1860 single-name convention (Act to Regulate Names), possible sibling '
                'surname splits, hānai customary adoption (track both biological and hānai parents), '
                'and K/T, L/R, W/V pre-1850 orthography shifts.'
            ),
        })

    # Check Māori markers
    if any(tok in MAORI_MARKERS for tok in tokens_lower) or re.search(r'\bng|\bwh', full_lower):
        inferred_cultures.append('maori')
        detected_flags.append({
            'type': 'MAORI_WHAKAPAPA_AND_MLC_CHECK',
            'token': name,
            'explanation': (
                'Pair personal/baptismal names with iwi/hapū identity in Māori Land Court Minute Books (1865+) '
                'and DigitalNZ / Niupepa Māori; check whāngai customary adoption and ng↔k / wh↔w / double-vowel '
                'dialect orthography.'
            ),
        })

    if culture == 'all':
        selected_cultures = list(dict.fromkeys(inferred_cultures)) or list(PACIFIC_NAMING_RULES.keys())
    else:
        selected_cultures = [culture]

    rule_details = {c: PACIFIC_NAMING_RULES[c] for c in selected_cultures if c in PACIFIC_NAMING_RULES}
    variants = _build_name_variants(name, culture)

    return {
        'tool': 'decode-pacific-naming',
        'status': 'DETERMINISTIC_COMPUTED',
        'input_name': name,
        'ascii_normalized': ascii_name,
        'requested_culture': culture,
        'inferred_cultural_signals': list(dict.fromkeys(inferred_cultures)),
        'detected_flags': detected_flags,
        'search_query_variants': variants,
        'cultural_naming_firewalls': rule_details,
        'universal_pacific_guardrails': [
            'Never force Western patrilineal surname assumptions onto pre-1860 Hawaii, Samoan Matai titles, '
            'Fijian VKB lineages, or matrilineal Micronesian clans (Palau Kebliil, Marshallese Bwij, Chuukese Einang).',
            'Customary adoption (Hawaiian hānai, Māori whāngai, Tongan ohi, CHamoru poksai, Samoan tama fai) '
            'creates real, enduring kinship duties — record both biological and adoptive/customary parents transparently.',
        ],
    }


# ---------------------------------------------------------------------------
# 7. Deterministic Tool: route-pacific-island
# ---------------------------------------------------------------------------

SOVEREIGNTY_PROTOCOL: dict[str, object] = {
    'title': 'Oral Genealogy Sovereignty & Sacred-Knowledge Protocol',
    'principles': [
        'Living Taonga & Sacred Heritage: Whakapapa (Māori), Moʻokūʻauhau (Hawaiian), Gafa (Samoan), and Tohi Hohoko '
        '(Tongan) are living cultural and spiritual treasures held by families, elders (kaumātua / kūpuna / matai), '
        'marae, and clan custodians — NOT mere public-domain data.',
        'Elder & Custodial Consent: Approach elders and community genealogists with humility, reciprocity, and '
        'permission before publishing sensitive oral lineages, sacred chants, or restricted clan records.',
        'Never Scrape Restricted Clan Registries: Never bypass logins or scrape restricted registers such as '
        'Fiji’s Vola ni Kawa Bula (VKB), Samoan Land & Titles Court files, or OHA/DHHL applicant dossiers.',
        'Anti-DNA-Land-Claim Firewall: Commercial autosomal DNA ethnicity percentages ("Polynesian/Melanesian/Micronesian %") '
        'NEVER establish legal Native Hawaiian homestead eligibility (HHCA 1921), Māori Land Court succession, Samoan Matai '
        'rights, Fijian VKB registration, or Micronesian clan title — documentary and recognized community descent govern.',
    ],
}

ISLAND_PLAYBOOKS: dict[str, dict[str, object]] = {
    'hawaii': {
        'region': 'Hawaiʻi (Hawaiian Islands — Kingdom, Republic, Territory & State)',
        'key_jurisdictional_timeline': [
            'Pre-1893: Kingdom of Hawaiʻi (Constitution 1840, 1848 Great Māhele, 1860 Name Act)',
            '1893–1898: Provisional Government & Republic of Hawaiʻi',
            '1898–1959: Territory of Hawaiʻi (1900 Organic Act; first US Federal Census in 1900)',
            '1959–present: State of Hawaiʻi (50th US State)',
        ],
        'verified_live_cli_tools': [
            'nara-pacific --territory hawaii (NARA Territory of Hawaii censuses 1900-1950, INS, selective service)',
            'ia-pacific --region hawaii --doc-type mahele-nupepa (19th-c. Māhele indices, Thrum’s Annuals, histories)',
            'wikidata-pacific (ahupuaʻa, aliʻi, districts & coordinates)',
            'digitalnz-pacific --region hawaii (19th-c. Pacific newspaper dispatches)',
        ],
        'documented_archives_and_portals': [
            {
                'name': '1848 Māhele & Land Commission Awards (LCA / Native Register & Native Testimony)',
                'status': 'DOCUMENTED',
                'notes': '1846–1855 sworn land claims naming multi-generation ancestors, ahupuaʻa, moku, and relatives (accessible via Papakilo, Waihona ʻĀina, AvaKonohiki, and Hawaii State Archives).',
            },
            {
                'name': 'Papakilo Database (papakilodatabase.com — OHA)',
                'status': 'DOCUMENTED',
                'notes': 'Office of Hawaiian Affairs integrated portal indexing Nupepa, Māhele Buke records, Kingdom vital indexes, and historic photos.',
            },
            {
                'name': 'Ulukau Hawaiian Electronic Library — Nupepa (ulukau.org, 1834–1948)',
                'status': 'DOCUMENTED',
                'notes': '100+ Hawaiian-language newspapers (Ka Nupepa Kuokoa, Ke Au Okoa, etc.) rich in published moʻokūʻauhau, kanikau (obituary dirges), and marriage/probate notices.',
            },
            {
                'name': 'Hawaii State Archives (Honolulu)',
                'status': 'DOCUMENTED',
                'notes': 'Kingdom censuses (1847–1896 partial), tax rolls, probate packets, Kingdom marriages/divorces, and sugar-plantation contract labor manifests (Chinese, Japanese, Portuguese, Filipino, Puerto Rican, Korean, Okinawan).',
            },
            {
                'name': 'Bernice Pauahi Bishop Museum & OHA / DHHL Genealogy Verification',
                'status': 'DOCUMENTED',
                'notes': 'Bishop Museum holds archival moʻokūʻauhau manuscripts; OHA (Kau Inoa / Hawaiian Registry) & DHHL (HHCA 1921 50% blood-quantum verification) guide primary-document proof.',
            },
        ],
        'traps_and_firewalls': [
            'August 24, 1860 Act to Regulate Names: Pre-1860 Hawaiians used single names; post-1860 siblings frequently adopted different surnames!',
            'Hānai customary adoption: Censuses and church books may list hānai parents without noting biological parents.',
            'Pre-1850 mission orthography: Search K/T, L/R, W/V shifts and omit ʻokina/kahakō in 19th-c. indexes.',
        ],
    },
    'samoa': {
        'region': 'Sāmoa (Independent State of Samoa & Territory of American Samoa)',
        'key_jurisdictional_timeline': [
            '1889–1899: Tripartite Condominium (UK, Germany, US)',
            '1900–1914 (Western): German Samoa; 1914–1962: NZ Military Occupation & Mandate/Trusteeship; 1962+: Independent Samoa',
            '1900–present (Eastern): American Samoa (US Naval Govt 1900–1951; first US Federal Census 1920)',
        ],
        'verified_live_cli_tools': [
            'nara-pacific --territory american-samoa (1920–1950 US Censuses, US Naval Administration RG 38/126/284)',
            'digitalnz-pacific --region samoa (Papers Past coverage of German/NZ Samoa, Samoan Times, Mau movement)',
            'ia-pacific --region samoa (19th-c. LMS/Methodist missionary works & colonial reports)',
            'wikidata-pacific (Upolu, Savaiʻi, Tutuila, villages & coordinates)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Samoan Land & Titles Court (Apia / Mulinuʻu & Pago Pago)',
                'status': 'DOCUMENTED',
                'notes': 'Holds sworn Gafa (genealogy) books and Matai title (suafa) succession rulings since 1903 (access governed by court/family standing).',
            },
            {
                'name': 'LMS (Ekalesia Faʻapotopotoga Kerisiano), Catholic (Marist), Methodist & LDS Church Books',
                'status': 'DOCUMENTED',
                'notes': 'Crucial for 1830s–1920s births/baptisms/marriages; many Samoan church & FamilySearch collections microfilmed/digitized.',
            },
            {
                'name': 'Archives New Zealand & German Bundesarchiv (R 1001)',
                'status': 'DOCUMENTED',
                'notes': 'Western Samoa 1900–1962 colonial administration, passenger lists, and naturalizations.',
            },
        ],
        'traps_and_firewalls': [
            'Matai Title Trap: Chiefly titles (Tui, Malietoa, Mataʻafa, Tupua, Savea, Leota, Mauga) replace birth names in adult records and pass to chosen ʻāiga successors — always anchor by village (nuʻu) and ʻāiga.',
            'American Samoa US Federal Censuses begin in 1920 (no 1900 or 1910 federal census!).',
        ],
    },
    'tonga': {
        'region': 'Kingdom of Tonga (Tongatapu, Haʻapai, Vavaʻu, Niuafoʻou, Niuatoputapu, ʻEua)',
        'key_jurisdictional_timeline': [
            '1845–present: Unified Kingdom of Tonga (Constitutions 1862 Emancipation / 1875; British Protected State 1900–1970)',
        ],
        'verified_live_cli_tools': [
            'digitalnz-pacific --region tonga (Papers Past & Auckland archival coverage of Tonga)',
            'ia-pacific --region tonga (Wesleyan/Methodist missionary journals & colonial consular books)',
            'wikidata-pacific (Tongatapu, Vavaʻu, Nukuʻalofa, royal/noble titles)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Tonga Palace Office / Royal Tohi Hohoko',
                'status': 'DOCUMENTED',
                'notes': 'Official royal and houʻeiki (noble) genealogical books (custodial heritage).',
            },
            {
                'name': 'Free Wesleyan (Methodist), Free Church of Tonga, Catholic & LDS Mission Registers',
                'status': 'DOCUMENTED',
                'notes': 'Primary 19th- and early-20th-century baptism, marriage, and burial ledgers (many accessible via FamilySearch and PAMBU).',
            },
            {
                'name': 'Tonga Civil Registry (Ministry of Justice, Nukuʻalofa) & Tonga Government Gazette',
                'status': 'DOCUMENTED',
                'notes': 'Statutory births, marriages, deaths, and noble/land notices.',
            },
        ],
        'traps_and_firewalls': [
            'Commoner surnames frequently crystallized from a father’s personal/baptismal name rather than ancient family surnames.',
            'Verify ohi (customary adoption) links alongside birth parents.',
        ],
    },
    'aotearoa-maori': {
        'region': 'Aotearoa New Zealand (Māori Whakapapa — North & South Islands, Rēkohu/Chatham Islands)',
        'key_jurisdictional_timeline': [
            '1840: Treaty of Waitangi; 1848+: General NZ BDM',
            '1865: Native Land Court (now Māori Land Court) established',
            '1868: Māori Electoral Rolls began; 1911/1913: Separate Māori Civil Marriage (1911) & Birth/Death (1913) registration',
        ],
        'verified_live_cli_tools': [
            'digitalnz-pacific --region maori (Niupepa Māori 1842–1933, Papers Past, Māori Land Court notices & Online Cenotaph Māori Battalion)',
            'ia-pacific --region maori (Journal of the Polynesian Society, Ngata/Best/White Māori traditions)',
            'wikidata-pacific (iwi, marae, rangatira & DNZB P2745 links)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Māori Land Court Minute Books (1865–present) & Archives New Zealand',
                'status': 'DOCUMENTED',
                'notes': 'Unmatched multi-generation sworn whakapapa testimony, hapū boundaries, and succession orders (indexed via University of Auckland / Te Kooti Whenua Māori).',
            },
            {
                'name': 'Te Kāhui Māngai (tkm.govt.nz) & NZ BDM Printouts',
                'status': 'DOCUMENTED',
                'notes': 'Official iwi/hapū/marae directory; order NZ BDM Printouts rather than certificates for full genealogical fields (Māori civil registers start 1911/1913).',
            },
        ],
        'traps_and_firewalls': [
            'Pre-1913 births/deaths sit in CMS Anglican, Wesleyan, Catholic mission rolls and Māori Land Court succession orders rather than NZ BDM.',
            'Watch whāngai customary adoption and dialect orthography (ng↔k in Ngāi Tahu, wh↔w in Taranaki/Whanganui, double vowels vs macrons).',
        ],
    },
    'fiji': {
        'region': 'Republic of Fiji (Viti Levu, Vanua Levu, Lau, Lomaiviti, Kadavu, Rotuma)',
        'key_jurisdictional_timeline': [
            '1874–1970: British Crown Colony of Fiji (1879–1916 Indian Girmit indentured labor era)',
            '1880s–1960s: Native Lands Commission compilation of the Vola ni Kawa Bula (VKB)',
        ],
        'verified_live_cli_tools': [
            'digitalnz-pacific --region fiji (Papers Past Fiji Times/Levuka coverage & NZ-Fiji connections)',
            'ia-pacific --region fiji (Fiji Blue Books, Wesleyan/Methodist mission histories, Rotuma/Lau)',
            'wikidata-pacific (provinces, koro, chiefly lineages)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Vola ni Kawa Bula (VKB — iTaukei Lands & Fisheries Commission, Suva)',
                'status': 'DOCUMENTED',
                'notes': 'Official patrilineal registry of all iTaukei landowners by yavusa -> mataqali -> tokatoka -> koro (restricted custodial access; never scrape).',
            },
            {
                'name': 'NLA Fiji Indian Emigration Passes (1879–1916 — 60,965 Girmitiyas)',
                'status': 'DOCUMENTED',
                'notes': 'Digitized passes capturing Indian zillah, thana, gaon (village), father’s name, caste, age, and ship.',
            },
            {
                'name': 'Fiji National Archives (Suva) & Western Pacific High Commission (WPHC)',
                'status': 'DOCUMENTED',
                'notes': 'Colonial Blue Books, Fiji Royal Gazette, European/part-European registers, Banaban & Rotuman records.',
            },
        ],
        'traps_and_firewalls': [
            '1835 Fijian Orthography Trap: b=mb, c=th, d=nd, g=ng, q=ngg (Cakobau=Thakombau, Nadi=Nandi, Beqa=Mbengga).',
            'iTaukei personal names often omit fixed Western surnames — anchor by yavusa/mataqali/koro in the VKB.',
        ],
    },
    'guam-marianas': {
        'region': 'Guam & Northern Mariana Islands (CNMI: Saipan, Tinian, Rota)',
        'key_jurisdictional_timeline': [
            '1668–1898: Spanish Marianas (1898 US acquisition of Guam)',
            '1899–1914 (CNMI): German Marianas; 1914–1944 (CNMI): Japanese South Seas Mandate (Nan’yō Chō)',
            '1898–present (Guam): US Naval Govt (1898–1950; first US Census 1920) & Territory of Guam',
        ],
        'verified_live_cli_tools': [
            'nara-pacific --territory guam (1920–1950 US Censuses of Guam, RG 38 Naval Govt, WWII repatriation/war claims)',
            'nara-pacific --territory ttpi-micronesia (Saipan/Tinian/Rota TTPI & post-WWII records)',
            'ia-pacific --region guam-marianas (19th-c. Spanish Marianas accounts, Governor reports, Navy Guam bulletins)',
            'wikidata-pacific (Hagåtña/Agaña, Saipan, municipalities & coordinates)',
        ],
        'documented_archives_and_portals': [
            {
                'name': '1897 Spanish Census of Guam & 1727–1897 Padrones (MARC — Univ. of Guam)',
                'status': 'DOCUMENTED',
                'notes': 'Richard F. Taitano Micronesian Area Research Center (MARC) holds microfilms/transcripts of Spanish Padrones (1727, 1758, 1897) and AGI/AHN Madrid colonial series.',
            },
            {
                'name': 'Catholic Archdiocese of Agaña Parish Registers',
                'status': 'DOCUMENTED',
                'notes': 'Baptisms, marriages, and burials (note 1944 WWII battle losses in Agaña; cross-check surviving barrio books and FamilySearch copies).',
            },
        ],
        'traps_and_firewalls': [
            'CHamoru Familian System: Identical Spanish surnames (Cruz, Santos, Leon Guerrero, Sablan, Taitano) belong to distinct Familian clan nicknames!',
            'US Census clerks frequently split compound Spanish surnames ("De Leon Guerrero" -> "Guerrero" / "Leon Guerrero").',
        ],
    },
    'tahiti-french-polynesia': {
        'region': 'Tahiti & French Polynesia (Society, Marquesas, Tuamotu, Austral & Gambier Islands)',
        'key_jurisdictional_timeline': [
            '1842–1880: French Protectorate of Tahiti (Kingdom of Pōmare); 1880+: Établissements français de l’Océanie (French Colony)',
            '1852–1887: Tomite (District Land Commissions recording family genealogies)',
        ],
        'verified_live_cli_tools': [
            'digitalnz-pacific --region tahiti (19th-c. Papers Past coverage of Tahiti/Papeete shipping & consuls)',
            'ia-pacific --region tahiti (LMS Tahiti mission journals, French Oceania reports, Pōmare histories)',
            'wikidata-pacific (Papeete, Bora Bora, Raiatea, Marquesas, Pōmare dynasty)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'French ANOM — État Civil (anom.archivesnationales.culture.gouv.fr)',
                'status': 'DOCUMENTED',
                'notes': 'Free digitized French Polynesia civil registration (~1840s–1910s) in interactive browser.',
            },
            {
                'name': 'SPAA (Service du Patrimoine Archivistique et Audiovisuel, Papeete) & Tomite Land Records (1852–1887)',
                'status': 'DOCUMENTED',
                'notes': 'Post-1910 état civil and priceless 1852–1887 Tomite land-claim testimonies detailing multi-generation ʻōpū / fetiʻi lineages.',
            },
        ],
        'traps_and_firewalls': [
            'French naming law & Tahitian single names: 19th-century civil registers often assigned a father’s Tahitian personal name or place-name as a surname, while French-Chinese (Hakka) families in Tahiti appear under Frenchified/clan spellings.',
        ],
    },
    'micronesia-palau-marshalls-fsm': {
        'region': 'Micronesia (Palau, Marshall Islands, FSM [Yap, Chuuk, Pohnpei, Kosrae], Kiribati & Nauru)',
        'key_jurisdictional_timeline': [
            'Pre-1899: Spanish East Indies (Palau, Carolines) & German Marshalls (1885) / Nauru (1888); UK Gilbert & Ellice Islands (1892)',
            '1899–1914: German New Guinea / Micronesia; 1914–1944: Japanese South Seas Mandate (Nan’yō Chō)',
            '1947–1994: US Trust Territory of the Pacific Islands (TTPI) -> Compact States (FSM, RMI, Palau)',
        ],
        'verified_live_cli_tools': [
            'nara-pacific --territory ttpi-micronesia (TTPI archives, WWII Micronesian Claims Commission, NARA RG 126/38/313)',
            'ia-pacific --region micronesia (19th-c. Boston ABCFM Morning Star mission reports, German Südsee-Expedition, colonial gazettes)',
            'wikidata-pacific (Koror, Majuro, Kolonia, Weno, Colonia/Yap, Tarawa)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'University of Hawaiʻi at Mānoa Hamilton Library — TTPI Archives Digital Collection',
                'status': 'DOCUMENTED',
                'notes': 'Digitized Trust Territory of the Pacific Islands (1947–1986) censuses, land records, Micronesian Claims Commission, and photographs.',
            },
            {
                'name': 'Spanish (AGI/AHN), German (Bundesarchiv R 1001), Japanese Nan’yō Chō & ABCFM Boston Mission Archives',
                'status': 'DOCUMENTED',
                'notes': 'Multi-imperial trail; ABCFM (American Board of Commissioners for Foreign Missions) papers at Harvard Houghton Library document Pohnpei, Kosrae, Chuuk & Marshalls from 1852.',
            },
        ],
        'traps_and_firewalls': [
            'Matrilineal Clan Firewall: Land & clan titles in Palau (Kebliil), Marshalls (Bwij/Jowi), Chuuk (Einang), and Pohnpei (Sou/Dipw) descend through the MOTHER’s line — not the father’s surname!',
            'Japanese-era (1914–1944) records used katakana/kanji transliterations and single names before US TTPI standardized paternal surnames.',
        ],
    },
    'melanesia-png-solomons-vanuatu': {
        'region': 'Melanesia (Papua New Guinea, Solomon Islands, Vanuatu, New Caledonia & Torres Strait)',
        'key_jurisdictional_timeline': [
            '1853–present: French New Caledonia (ANOM; 1864–1897 Bagne penal colony)',
            '1863–1904: Queensland South Sea Islander (Blackbirding) labor trade',
            '1884–1914: German New Guinea & British Papua; 1893–1978: British Solomon Islands Protectorate; 1906–1980: New Hebrides Anglo-French Condominium',
        ],
        'verified_live_cli_tools': [
            'qsa-south-sea-islanders (VERIFIED LIVE HTTP 200 — Queensland State Archives 1867–1948 South Sea Islander registers with ship, home island, and scan URLs!)',
            'ia-pacific --region melanesia (LMS/Anglican Melanesian Mission/Presbyterian/Marist reports & colonial Blue Books)',
            'digitalnz-pacific --region pacific (Papers Past Norfolk Island Melanesian Mission & Pacific labor-trade shipping)',
            'wikidata-pacific (Port Moresby, Honiara, Port Vila, Nouméa, Tanna, Malaita)',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'French ANOM — New Caledonia & New Hebrides Condominium',
                'status': 'DOCUMENTED',
                'notes': 'Digitized civil status, Kanak tribu registers, and 1864–1897 Bagne convict dossiers.',
            },
            {
                'name': 'Pacific Manuscripts Bureau (PAMBU, ANU) & National Archives of Australia (NAA)',
                'status': 'DOCUMENTED',
                'notes': 'Microfilmed Anglican Melanesian Mission (Norfolk Island St. Barnabas rolls), Presbyterian (Vanuatu), LMS (Papua), and Territory of Papua/New Guinea patrol reports & WWII ANGAU files.',
            },
            {
                'name': 'Queensland State Archives & AIATSIS — Torres Strait Islanders',
                'status': 'DOCUMENTED',
                'notes': 'Mission, Protector of Islanders, and pearling-fleet registers (distinct from mainland Aboriginal records).',
            },
        ],
        'traps_and_firewalls': [
            'Blackbirding Alias Trap: Melanesian laborers in Queensland were frequently renamed with European/ship nicknames (e.g., "Joe Tanna") — use qsa-south-sea-islanders to recover original island, ship, and 1906 exemption/deportation notes.',
            'Anglo-French Condominium Split (Vanuatu 1906–1980): British vs. French civil/land/mission files sit in separate London/Suva (WPHC) and Paris/ANOM (Nantes/Aix) repositories.',
        ],
    },
}

ISLAND_ALIASES: dict[str, str] = {
    'maori': 'aotearoa-maori',
    'nz-maori': 'aotearoa-maori',
    'aotearoa': 'aotearoa-maori',
    'guam': 'guam-marianas',
    'marianas': 'guam-marianas',
    'cnmi': 'guam-marianas',
    'tahiti': 'tahiti-french-polynesia',
    'french-polynesia': 'tahiti-french-polynesia',
    'micronesia': 'micronesia-palau-marshalls-fsm',
    'palau': 'micronesia-palau-marshalls-fsm',
    'marshalls': 'micronesia-palau-marshalls-fsm',
    'fsm': 'micronesia-palau-marshalls-fsm',
    'melanesia': 'melanesia-png-solomons-vanuatu',
    'png': 'melanesia-png-solomons-vanuatu',
    'solomons': 'melanesia-png-solomons-vanuatu',
    'vanuatu': 'melanesia-png-solomons-vanuatu',
}


def cmd_route_pacific_island(args: argparse.Namespace) -> dict:
    """Return deep archival routing playbook for one or all 9 Pacific Islander regions."""
    raw_island = args.island.strip().lower()
    key = ISLAND_ALIASES.get(raw_island, raw_island)

    if key == 'all':
        selected = ISLAND_PLAYBOOKS
    elif key in ISLAND_PLAYBOOKS:
        selected = {key: ISLAND_PLAYBOOKS[key]}
    else:
        valid = ', '.join(list(ISLAND_PLAYBOOKS.keys()) + ['all'])
        raise ValueError(f'Unknown --island {args.island!r}; choose from: {valid}')

    return {
        'tool': 'route-pacific-island',
        'status': 'DETERMINISTIC_COMPUTED',
        'island_requested': args.island,
        'resolved_key': key,
        'oral_genealogy_sovereignty_protocol': SOVEREIGNTY_PROTOCOL,
        'playbooks': selected,
    }


# ---------------------------------------------------------------------------
# Output & CLI Entrypoint
# ---------------------------------------------------------------------------

def write_output(data: dict, output_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write('\n')
    print(f'Success! Data written to: {output_path}')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Pacific Islander (Polynesian, Micronesian & Melanesian) Genealogy CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. digitalnz-pacific
    p_dnz = sub.add_parser(
        'digitalnz-pacific',
        help='Query DigitalNZ v3 for Māori Whakapapa, Papers Past Pacific news, Māori Land Court & Cenotaph',
    )
    p_dnz.add_argument('--query', required=True, help='Search text (e.g., "Ngata", "Apia", "Malietoa")')
    p_dnz.add_argument(
        '--region',
        default='all',
        choices=list(DIGITALNZ_REGION_TERMS.keys()),
        help='Optional Pacific region query scope (default: all)',
    )
    p_dnz.add_argument(
        '--category',
        default='all',
        choices=['all', 'Newspapers', 'Archives', 'Images', 'Books', 'Manuscripts', 'Maps', 'Articles', 'newspapers', 'archives'],
        help='DigitalNZ category filter (Newspapers = Papers Past; Archives = Online Cenotaph/Archives NZ)',
    )
    p_dnz.add_argument('--century', type=int, default=None, choices=[1700, 1800, 1900, 2000], help='Optional century filter')
    p_dnz.add_argument('--partner', default='', help='Optional content partner filter')
    p_dnz.add_argument('--api-key', default='', help='Optional DigitalNZ v3 API key (or set DIGITALNZ_API_KEY)')
    p_dnz.add_argument('--raw', action='store_true', help='Do not append --region scope terms')
    p_dnz.add_argument('--page', type=int, default=1, help='1-based page number')
    p_dnz.add_argument('--limit', type=int, default=10, help='Maximum records (1-100)')
    p_dnz.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. nara-pacific
    p_nara = sub.add_parser(
        'nara-pacific',
        help='Query US National Archives Catalog (/proxy/v3/records/search) for Hawaii, American Samoa, Guam & TTPI',
    )
    p_nara.add_argument('--query', default='', help='Search text (e.g., "census", "Cruz", "Kamehameha")')
    p_nara.add_argument('--naid', default='', help='Specific NARA Identifier (naId)')
    p_nara.add_argument(
        '--territory',
        default='all',
        choices=list(NARA_PACIFIC_SCOPES.keys()),
        help='Scope query to Territory of Hawaii, American Samoa, Guam, or TTPI Micronesia',
    )
    p_nara.add_argument('--record-group', default='', help='Optional NARA Record Group (e.g., 29, 38, 85, 126)')
    p_nara.add_argument('--level', default='', help='Optional levelOfDescription (recordGroup, series, fileUnit, item)')
    p_nara.add_argument('--online-only', action='store_true', help='Restrict to digitized online records')
    p_nara.add_argument('--raw', action='store_true', help='Send --query verbatim without territory terms')
    p_nara.add_argument('--page', type=int, default=1, help='1-based page number')
    p_nara.add_argument('--limit', type=int, default=10, help='Maximum records (1-100)')
    p_nara.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. ia-pacific
    p_ia = sub.add_parser(
        'ia-pacific',
        help='Query Internet Archive for Hawaiian Māhele/Nupepa, Pacific blue books, Guam/Marianas & mission texts',
    )
    p_ia.add_argument('--query', required=True, help='Search query (e.g., "Mahele", "Samoa", "Guam")')
    p_ia.add_argument('--region', default='all', choices=list(IA_PACIFIC_REGIONS.keys()), help='Pacific island/region filter')
    p_ia.add_argument('--doc-type', default='all', choices=list(IA_PACIFIC_DOC_CLAUSES.keys()), help='Document class bias')
    p_ia.add_argument('--start-year', type=int, default=None, help='Start year (YYYY)')
    p_ia.add_argument('--end-year', type=int, default=None, help='End year (YYYY)')
    p_ia.add_argument('--raw', action='store_true', help='Do not append --region terms')
    p_ia.add_argument('--page', type=int, default=1, help='1-based page number')
    p_ia.add_argument('--limit', type=int, default=10, help='Maximum results (1-100)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. wikidata-pacific
    p_wd = sub.add_parser(
        'wikidata-pacific',
        help='Resolve Pacific islands, ahupuaʻa, iwi, districts, colonial vs Indigenous names & coordinates',
    )
    p_wd.add_argument('--query', required=True, help='Place, iwi, ahupuaʻa, or person name (e.g., "Hagåtña", "Apia")')
    p_wd.add_argument('--language', default='en', help='Search language code (default: en; e.g., haw, mi, sm, es)')
    p_wd.add_argument('--persons-only', action='store_true', help='Filter to human (Q5) entities only')
    p_wd.add_argument('--limit', type=int, default=5, help='Maximum candidate entities (1-15)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. qsa-south-sea-islanders
    p_qsa = sub.add_parser(
        'qsa-south-sea-islanders',
        help='Query Queensland State Archives Open Data for Australian South Sea Islanders (Melanesia 1867-1948)',
    )
    p_qsa.add_argument('--query', required=True, help='Name, island (e.g., "Tanna", "Malaita"), or ship name')
    p_qsa.add_argument('--limit', type=int, default=10, help='Maximum records per table (1-25)')
    p_qsa.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 6. decode-pacific-naming
    p_dec = sub.add_parser(
        'decode-pacific-naming',
        help='Decode Pacific naming systems, 1860 Hawaiian Name Law, hānai, Matai titles, Familian & matrilineal clans',
    )
    p_dec.add_argument('--name', required=True, help='Name or title to analyze (e.g., "Kamehameha", "Tui", "Leon Guerrero", "Ngata")')
    p_dec.add_argument(
        '--culture',
        default='all',
        choices=['hawaiian', 'samoan', 'tongan', 'maori', 'chamoru', 'fijian', 'micronesian', 'all'],
        help='Target Pacific naming culture (default: all)',
    )
    p_dec.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 7. route-pacific-island
    p_rt = sub.add_parser(
        'route-pacific-island',
        help='Deterministic archival research playbooks across 9 Pacific regions + Oral Genealogy Sovereignty Protocol',
    )
    p_rt.add_argument(
        '--island',
        required=True,
        help=(
            'Target region: hawaii, samoa, tonga, aotearoa-maori, fiji, guam-marianas, '
            'tahiti-french-polynesia, micronesia-palau-marshalls-fsm, melanesia-png-solomons-vanuatu, or all'
        ),
    )
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        'digitalnz-pacific': cmd_digitalnz_pacific,
        'nara-pacific': cmd_nara_pacific,
        'ia-pacific': cmd_ia_pacific,
        'wikidata-pacific': cmd_wikidata_pacific,
        'qsa-south-sea-islanders': cmd_qsa_south_sea_islanders,
        'decode-pacific-naming': cmd_decode_pacific_naming,
        'route-pacific-island': cmd_route_pacific_island,
    }
    try:
        data = handlers[args.command](args)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
