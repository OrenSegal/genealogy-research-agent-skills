#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Deep South Asian Subgroups & Diaspora Genealogy.

Companion to `indian-south-asian-genealogy` covering the deep subgroup,
calendar, naming, and diaspora corridors that British-India-Office-only
guides miss:
  - Sikh & Punjabi (Singh/Kaur + Gotra + Pind + 1947 West->East Chak resettlements)
  - Pakistani & Kashmiri (Biraderi/Zaat + Mirpur Mangla Dam -> UK + 1947 Muhajir)
  - Bangladeshi & Bengali (Sylheti Lascar maritime BT 350/BT 364 + Baris)
  - Sri Lankan (Sinhalese Ge/Vasagama house names, Tamil patronymics, Dutch Burghers & VOC Thombos)
  - Nepali & Tibetan (Thar/Gotra, Gurkha 1947 split, CTA Green Book & non-surname house names)
  - Parsi / Zoroastrian (-walla suffixes, Parsi Prakash, Navsari/Surat/Mumbai Atash Behram & Irani)
  - Goan & Mangalorean Catholic (Portuguese baptismal surnames + Comunidade/Gaunkari clans)
  - Gujarati East African (Patel/Lohana/Khoja/Bohra -> 1972 Ugandan Asian expulsion)

Verified Live HTTP 200 Subcommands:
  uk-gazette-south-asia       Query Official UK Gazettes (London, Edinburgh, Belfast)
  nara-south-asian-pacific    Query US NARA Catalog v3 (Angel Island, Stockton, Bellingham, Thind, Lascar)
  delpher-ceylon-malabar      Query Dutch KB Delpher SRU (VOC Ceylon, Colombo, Galle, Jaffna, Cochin)
  ia-south-asian-subgroups    Query Internet Archive (Parsi Prakash, District Gazetteers, Thombos, Gurkhas)

Deterministic Tools:
  convert-south-asian-calendars   Convert Vikrami Samvat, Indian Saka, Nanakshahi, Bengali Bangabda,
                                  Islamic Hijri (Qamari), and Gregorian with spring-new-year split windows
  decode-subgroup-names           Decode subgroup naming rules, clan/gotra/biraderi/ge/thar patterns & traps
  route-subgroup                  Deep archive & diaspora playbooks across all 8 South Asian subgroups

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s rate limiting
(/tmp/south_asian_subgroups_ratelimit.lock), clear User-Agent, UTF-8 JSON output.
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
import xml.etree.ElementTree as ET
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/south_asian_subgroups_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'SouthAsianSubgroupsGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


# =============================================================================
# Shared Polite HTTP & JSON Utilities
# =============================================================================


def polite_rate_limit() -> None:
    """Enforce cross-process 1 req/s rate limit via fcntl file lock."""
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


def rate_limited_get_bytes(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> tuple[bytes, dict[str, str]]:
    """Perform HTTP GET with cross-process fcntl 1 req/s rate limit and exponential backoff."""
    req_headers = {'User-Agent': USER_AGENT}
    if headers:
        req_headers.update(headers)

    for attempt in range(retries):
        polite_rate_limit()
        req = urllib_request.Request(url, headers=req_headers)
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.read(), resp_headers
        except urllib_error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                err_body = str(exc.reason)
            raise RuntimeError(f'HTTP {exc.code} for {url}: {err_body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
) -> dict[str, Any]:
    """Fetch JSON over HTTP GET, verifying response is JSON rather than an HTML error/challenge page."""
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    raw_bytes, resp_headers = rate_limited_get_bytes(url, headers=hdrs, timeout=timeout)
    text = raw_bytes.decode('utf-8', errors='replace')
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


def normalize_ascii(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def write_output(payload: dict[str, Any], output_path: str | None) -> None:
    if output_path:
        abs_path = os.path.abspath(output_path)
        parent = os.path.dirname(abs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(abs_path, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write('\n')
        print(f'Wrote {output_path}')
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


# =============================================================================
# 1. Live API: Official UK Gazettes (London, Edinburgh & Belfast)
# =============================================================================

GAZETTE_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Unfiltered UK Gazette South Asia / Diaspora query',
        'clause': '',
    },
    'gurkha': {
        'label': 'Gurkha Regiments (1st-10th Gurkha Rifles, Brigade of Gurkhas, Nepal officers/honours)',
        'clause': 'Gurkha OR Goorkha OR Nepal',
    },
    'sikh-punjabi': {
        'label': 'Sikh & Punjabi Regiments, Punjab Civil Service, Lahore/Amritsar/Jullundur',
        'clause': 'Sikh OR Punjab OR Lahore OR Amritsar',
    },
    'indian-army': {
        'label': 'British Indian Army, Indian Civil Service, Indian Medical Service & ICS/IMS',
        'clause': '"Indian Army" OR "Indian Civil Service" OR "Indian Medical Service" OR Bengal OR Madras OR Bombay',
    },
    'ceylon': {
        'label': 'Ceylon (Sri Lanka) Civil Service, Ceylon Rifles, Colombo/Kandy/Galle/Jaffna',
        'clause': 'Ceylon OR Colombo OR Kandy OR Trincomalee',
    },
    'east-african-asian': {
        'label': 'East African Asian Colonial Appointments, Kenya/Uganda/Tanganyika/Zanzibar & Naturalisations',
        'clause': '"East Africa" OR Kenya OR Uganda OR Tanganyika OR Zanzibar OR Mombasa',
    },
    'pakistani-bengali': {
        'label': 'East Bengal / Sylhet / Chittagong / Karachi / Sind / Baluchistan / Frontier',
        'clause': 'Bengal OR Sylhet OR Chittagong OR Karachi OR Sind OR Baluchistan OR Peshawar',
    },
    'naturalisation': {
        'label': 'British Nationality / Naturalisation Certificates (Home Office Gazette lists)',
        'clause': 'Naturalisation OR "British Nationality" OR "Certificate of Naturalization"',
    },
}


def cmd_uk_gazette_south_asia(args: argparse.Namespace) -> dict[str, Any]:
    """Query Official UK Gazettes JSON API for Gurkha, Sikh, Ceylon, Indian Army & diaspora notices."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in GAZETTE_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    ed = (args.edition or 'all').strip().lower()
    ed_map = {'all': '', 'london': 'London', 'edinburgh': 'Edinburgh', 'belfast': 'Belfast'}
    if ed not in ed_map:
        raise ValueError(f'Invalid --edition {args.edition!r}')

    raw_q = (args.query or '').strip()
    scope_clause = GAZETTE_SCOPES[scope]['clause']
    if not raw_q and not scope_clause:
        raise ValueError('Provide --query or select a non-"all" --scope for uk-gazette-south-asia')

    if raw_q and scope_clause and not args.raw:
        q_term = f'({raw_q})' if ' ' in raw_q and not raw_q.startswith('(') else raw_q
        effective_q = f'{q_term} AND ({scope_clause})'
    else:
        effective_q = raw_q or scope_clause

    limit = min(max(args.limit, 1), 100)
    params: dict[str, str] = {
        'text': effective_q,
        'results-page-size': str(limit),
        'results-page': str(max(args.page, 1)),
    }
    if ed_map[ed]:
        params['edition'] = ed_map[ed]
    if args.start_year:
        params['start-publish-date'] = f'{args.start_year:04d}-01-01'
    if args.end_year:
        params['end-publish-date'] = f'{args.end_year:04d}-12-31'

    endpoint = (
        'https://www.thegazette.co.uk/awards-and-accreditation/notice/data.json'
        if args.awards_only
        else 'https://www.thegazette.co.uk/all-notices/notice/data.json'
    )
    url = f'{endpoint}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=25)

    entries = raw.get('entry') or []
    if isinstance(entries, dict):
        entries = [entries]

    records = []
    for entry in entries[:limit]:
        links = entry.get('link') or []
        if isinstance(links, dict):
            links = [links]
        pdf_url = ''
        html_url = ''
        for lk in links:
            href = str(lk.get('@href') or '')
            full_href = href if href.startswith('http') else f'https://www.thegazette.co.uk{href}'
            if href.endswith('.pdf') and not pdf_url:
                pdf_url = full_href
            elif lk.get('@type') == 'text/html' and not html_url:
                html_url = full_href
        cat = entry.get('category')
        cat_term = cat.get('@term') if isinstance(cat, dict) else None
        records.append({
            'id': entry.get('id'),
            'title': entry.get('title'),
            'published': entry.get('published'),
            'category': cat_term,
            'notice_code': entry.get('f:notice-code'),
            'notice_url': html_url or entry.get('id'),
            'pdf_url': pdf_url or None,
            'snippet': strip_html(entry.get('content'))[:650],
        })

    return {
        'archive': 'The Gazette (Official London, Edinburgh & Belfast Gazettes, 1665-present)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'endpoint': 'awards-and-accreditation' if args.awards_only else 'all-notices',
        'query_url': url,
        'scope': scope,
        'scope_label': GAZETTE_SCOPES[scope]['label'],
        'effective_query': effective_q,
        'edition': ed,
        'date_filter': {'start_year': args.start_year, 'end_year': args.end_year},
        'total_found': int(raw.get('f:total', len(records))),
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'Historical 19th-mid-20th century Gazette entries often have category=null. '
            'Use Gazette notices to trace Gurkha/Sikh/Indian Army commissions, MC/DSM/IDSM gallantry, '
            'Ceylon civil appointments, East African colonial officers, and Home Office naturalisations.'
        ),
    }


# =============================================================================
# 2. Live API: NARA Catalog v3 (US Pacific Coast South Asian & Lascar Records)
# =============================================================================

NARA_SOUTH_ASIA_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA South Asian & Diaspora US Records (RG 85, RG 21, RG 36, RG 59, RG 60)',
        'terms': '',
        'recommended_rgs': ['85', '21', '36', '59', '60'],
    },
    'angel-island-ca': {
        'label': 'Angel Island / San Francisco Immigration Station (RG 85, early 1900s South Asian detainees)',
        'terms': '("Angel Island" OR "San Francisco") AND (Hindu OR Sikh OR Punjab OR India)',
        'recommended_rgs': ['85', '36', '21'],
    },
    'stockton-yuba-punjabi': {
        'label': 'Stockton / Yuba City / Sacramento / Imperial Valley CA Punjabi-Sikh Settlers',
        'terms': '(Stockton OR "Yuba City" OR Sacramento OR El Centro OR Fresno) AND (Hindu OR Sikh OR Punjab OR India)',
        'recommended_rgs': ['85', '21', '29', '60'],
    },
    'bellingham-wa': {
        'label': 'Bellingham / Seattle / Astoria / Portland Pacific Northwest Punjabi-Sikh Corridor & 1907 Riot',
        'terms': '(Bellingham OR Seattle OR Portland OR Astoria OR Washington) AND (Hindu OR Sikh OR India)',
        'recommended_rgs': ['85', '59', '60', '21'],
    },
    'thind-naturalization': {
        'label': 'United States v. Bhagat Singh Thind (1923) & South Asian Naturalization / Denaturalization Case Files',
        'terms': '(Thind OR naturalization OR citizenship OR denaturalization) AND (Hindu OR India OR Sikh)',
        'recommended_rgs': ['21', '85', '60', '267'],
    },
    'bengali-lascar': {
        'label': 'Bengali / Sylheti / East Indian Lascar Seamen & Crew Lists (NYC / East & Gulf / Pacific Ports)',
        'terms': '(Lascar OR Bengali OR Calcutta OR Chittagong OR Bombay) AND (seaman OR crew OR vessel OR India)',
        'recommended_rgs': ['36', '85', '41', '59'],
    },
    'pacific-coast': {
        'label': 'Broad US Pacific Coast South Asian Arrivals, Passports & Ghadar Era Files',
        'terms': '("Pacific Coast" OR California OR Oregon OR Washington OR Vancouver) AND (Hindu OR Sikh OR India OR Ghadar)',
        'recommended_rgs': ['85', '59', '60', '21', '36'],
    },
}


def cmd_nara_south_asian_pacific(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search scoped to early US South Asian & Lascar files."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_SOUTH_ASIA_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_SOUTH_ASIA_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    scope_terms = str(scope_info['terms'] or '').strip()
    if not raw_q and not naid and not scope_terms:
        raise ValueError('Provide --query, --naid, or a non-"all" --scope for nara-south-asian-pacific')

    if raw_q and scope_terms and not args.raw:
        q_part = f'({raw_q})' if ' ' in raw_q and not raw_q.startswith('(') else raw_q
        effective_q = f'{q_part} AND {scope_terms}'
    else:
        effective_q = raw_q or scope_terms

    limit = min(max(args.limit, 1), 100)
    params: dict[str, str] = {
        'limit': str(limit),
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

    url = 'https://catalog.archives.gov/proxy/v3/records/search?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url, timeout=30)

    hits_box = raw.get('body', {}).get('hits', {})
    total_obj = hits_box.get('total') or {}
    total_val = total_obj.get('value') if isinstance(total_obj, dict) else int(total_obj or 0)

    records = []
    for hit in (hits_box.get('hits') or [])[:limit]:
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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — South Asian Pacific & Lascar)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'query': effective_q if not naid else None,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'historical_search_tip': (
            'Before 1946, US INS and census clerks frequently recorded Sikh, Punjabi Muslim, and Bengali '
            'immigrants under the racial/ethnic label "Hindu" or "East Indian" regardless of religion. '
            'Always test queries with both "Hindu" and surname/ship/port names.'
        ),
    }


# =============================================================================
# 3. Live API: Dutch KB Delpher SRU (Dutch Ceylon / Malabar / VOC Newspapers)
# =============================================================================

DELPHER_REGIONS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Unfiltered KB Delpher DDD_artikel',
        'clause': '',
    },
    'ceylon-sri-lanka': {
        'label': 'Ceylon / Sri Lanka (Colombo, Galle, Jaffna, Trincomalee, Kandy, Matara)',
        'clause': '(Ceylon OR Ceilon OR Colombo OR Galle OR Punto-Gale OR Jaffna OR Jaffnapatnam OR Trincomalee OR Kandy)',
    },
    'colombo': {
        'label': 'Colombo (VOC seat & British Ceylon port)',
        'clause': 'Colombo',
    },
    'galle': {
        'label': 'Galle / Point de Galle (VOC southern port & Burgher stronghold)',
        'clause': '(Galle OR "Point de Galle" OR "Punto Gale")',
    },
    'jaffna': {
        'label': 'Jaffna / Jaffnapatnam (Northern Ceylon VOC & Tamil corridor)',
        'clause': '(Jaffna OR Jaffnapatnam OR Jafnapatnam)',
    },
    'cochin-malabar': {
        'label': 'Cochin & Malabar Coast (VOC Dutch Malabar, Cranganore, Quilon, Cannanore)',
        'clause': '(Cochin OR Malabar OR Kotsjin OR Cananoor OR Quilon OR Tuticorin)',
    },
    'burgher-voc': {
        'label': 'Ceylon Burgher / VOC Colonial Notices & Familieberichten',
        'clause': '(Ceylon OR Ceilon OR Colombo OR Galle OR Cochin) AND (Burgher OR Burghers OR predikant OR Gouverneur OR VOC OR overleden OR geboren OR gehuwd)',
    },
}


def _format_cql_term(query: str) -> str:
    q = query.strip()
    if not q:
        return ''
    if '"' in q or '(' in q or '=' in q or re.search(r'\b(AND|OR|NOT)\b', q):
        return q
    if ' ' in q:
        return f'"{q}"'
    return q


def cmd_delpher_ceylon_malabar(args: argparse.Namespace) -> dict[str, Any]:
    """Query KB Delpher SRU (DDD_artikel) for Dutch Ceylon Burgher, VOC Colombo/Galle/Jaffna & Malabar."""
    region = (args.region or 'ceylon-sri-lanka').strip().lower()
    if region not in DELPHER_REGIONS:
        raise ValueError(f'Unknown --region {args.region!r}')

    cql_parts: list[str] = []
    q_fmt = _format_cql_term(args.query or '')
    if q_fmt:
        cql_parts.append(q_fmt)

    reg_clause = DELPHER_REGIONS[region]['clause']
    if reg_clause and not args.raw:
        cql_parts.append(reg_clause)

    if not cql_parts:
        raise ValueError('Provide --query or a non-"all" --region for delpher-ceylon-malabar')

    if args.type and args.type != 'all':
        cql_parts.append(f'type={args.type}')

    if args.year_min is not None:
        ymin = str(args.year_min).zfill(4)
        cql_parts.append(f'date >= {ymin}')
    if args.year_max is not None:
        ymax = str(args.year_max).zfill(4)
        cql_parts.append(f'date <= {ymax}')

    cql = ' AND '.join(cql_parts)
    max_recs = min(max(args.limit, 1), 50)
    params = {
        'version': '1.2',
        'operation': 'searchRetrieve',
        'x-collection': 'DDD_artikel',
        'query': cql,
        'maximumRecords': str(max_recs),
        'recordSchema': 'dc',
    }
    url = 'https://jsru.kb.nl/sru/sru?' + urllib_parse.urlencode(params)
    xml_bytes, _ = rate_limited_get_bytes(url, timeout=25)
    root = ET.fromstring(xml_bytes)

    ns = {
        'srw': 'http://www.loc.gov/zing/srw/',
        'dc': 'http://purl.org/dc/elements/1.1/',
        'dcx': 'http://krait.kb.nl/coop/tel/handbook/telterms.html',
        'diag': 'http://www.loc.gov/zing/srw/diagnostic/',
    }
    total_text = root.findtext('srw:numberOfRecords', default='0', namespaces=ns)
    diag_msg = root.findtext('.//diag:message', default='', namespaces=ns)

    records = []
    ocr_fetched = 0
    ocr_limit = max(args.fetch_ocr, 0)
    for rec in root.findall('.//srw:record', ns)[:max_recs]:
        rd = rec.find('srw:recordData', ns)
        if rd is None:
            continue
        ident = rd.findtext('dc:identifier', default='', namespaces=ns)
        delpher_url = ident[:-4] if ident.endswith(':ocr') else ident
        ocr_url = ident if ident.endswith(':ocr') else None
        entry: dict[str, Any] = {
            'date': rd.findtext('dc:date', default='', namespaces=ns),
            'title': rd.findtext('dc:title', default='', namespaces=ns),
            'type': rd.findtext('dc:type', default='', namespaces=ns),
            'publisher': [p.text for p in rd.findall('dc:publisher', ns) if p.text],
            'source': rd.findtext('dc:source', default='', namespaces=ns),
            'identifier': ident,
            'ocr_resolver_url': ocr_url,
            'delpher_url': delpher_url,
        }
        if ocr_fetched < ocr_limit and ocr_url:
            try:
                ocr_bytes, _ = rate_limited_get_bytes(ocr_url, timeout=25)
                ocr_root = ET.fromstring(ocr_bytes)
                ocr_text = ' '.join(t.strip() for t in ocr_root.itertext() if t and t.strip())
                entry['ocr_excerpt'] = re.sub(r'\s+', ' ', ocr_text)[:1200]
                ocr_fetched += 1
            except Exception as exc:
                entry['ocr_error'] = str(exc)
        records.append(entry)

    return {
        'archive': 'Koninklijke Bibliotheek Delpher SRU (DDD_artikel — Dutch Ceylon & Malabar)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'region': region,
        'region_label': DELPHER_REGIONS[region]['label'],
        'cql_query': cql,
        'diagnostic': diag_msg or None,
        'total_records': int(total_text) if total_text.isdigit() else len(records),
        'returned': len(records),
        'records': records,
        'research_note': (
            'Delpher DDD_artikel requires CQL `date >= YYYY AND date <= YYYY` (not range brackets). '
            'Use --fetch-ocr 2 to resolve `:ocr` XML excerpts for Dutch Ceylon shipping lists, '
            'Batavia/Netherlands familieberichten mentioning Colombo/Galle/Jaffna Burghers, and Cochin notices.'
        ),
    }


# =============================================================================
# 4. Live API: Internet Archive South Asian Subgroup Texts
# =============================================================================

IA_SUBGROUP_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All South Asian Subgroups & Diaspora Primary Texts',
        'clause': (
            '(Punjab OR Sikh OR Pakistan OR Kashmir OR Bengal OR Sylhet OR Ceylon OR Burgher '
            'OR Thombo OR Gurkha OR Nepal OR Parsi OR Zoroastrian OR Goa OR Catholic OR Tibetan '
            'OR "East Africa" OR Uganda OR Partition)'
        ),
    },
    'parsi-prakash': {
        'label': 'Parsi Prakash, Navsari/Surat/Bombay Zoroastrian Chronicles & Irani Works',
        'clause': '("Parsi Prakash" OR Parsi OR Parsees OR Zoroastrian OR Navsari OR Udvada OR "Atash Behram")',
    },
    'punjab-gazetteers': {
        'label': 'Punjab District Gazetteers, Settlement Reports, Customary Law & Canal Colonies',
        'clause': '("Punjab District Gazetteer" OR "Punjab Gazetteer" OR "Settlement Report" OR "Customary Law" OR Lyallpur OR Amritsar OR Jullundur OR Ludhiana OR Sialkot OR Rawalpindi)',
    },
    'castes-tribes': {
        'label': 'Castes & Tribes Ethnographic Compendia (Ibbetson, Rose, Thurston, Risley, Enthoven, Crooke)',
        'clause': '("Castes and Tribes" OR "Tribes and Castes" OR Ibbetson OR "H. A. Rose" OR Thurston OR Risley OR Enthoven)',
    },
    'ceylon-burgher-thombos': {
        'label': 'Ceylon Thombos, Dutch Burgher Union Journal, Paulusz & VOC Sri Lanka Archives',
        'clause': '("Dutch Burgher Union" OR Thombo OR Thombos OR Ceylon OR Colombo OR Galle OR Jaffna OR "J. H. O. Paulusz")',
    },
    'gurkha-regimental': {
        'label': 'Gurkha Regimental Histories, Nepal Gazetteers & Himalayan Lineages',
        'clause': '(Gurkha OR Gurkhas OR Goorkha OR Nepal OR "Kathmandu" OR "Khas" OR "Gurung" OR "Magar")',
    },
    'goan-catholic': {
        'label': 'Goan & Mangalorean Catholic Parish Studies, Comunidades & Portuguese Goa Chronicles',
        'clause': '(Goa OR Goan OR Mangalore OR Mangalorean OR Konkani OR Comunidade OR Salsette OR Bardez) AND (Catholic OR parish OR diocese OR Portuguese OR church)',
    },
    'partition-1947': {
        'label': '1947 Partition Official Reports, Punjab/Bengal Boundary Commission & Evacuee Rehabilitation',
        'clause': '(Partition OR "Boundary Commission" OR Radcliffe OR evacuee OR rehabilitation OR refugee) AND (Punjab OR Bengal OR Sindh OR Pakistan OR India)',
    },
    'bengal-sylhet-lascar': {
        'label': 'Bengal / Sylhet / Assam District Gazetteers & Lascar Maritime History',
        'clause': '(Sylhet OR Chittagong OR Noakhali OR Dacca OR Bengal OR Lascar OR Lascars)',
    },
    'tibetan-nepali': {
        'label': 'Tibetan & Himalayan Diaspora, Dalai Lama/CTA Chronicles & Mustang/Sikkim/Darjeeling',
        'clause': '(Tibet OR Tibetan OR Dharamsala OR Darjeeling OR Sikkim OR Mustang OR Kalimpong)',
    },
}


def cmd_ia_south_asian_subgroups(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for South Asian subgroup gazetteers & chronicles."""
    scope = (args.collection_scope or 'all').strip().lower()
    if scope not in IA_SUBGROUP_SCOPES:
        raise ValueError(f'Unknown --collection-scope {args.collection_scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_SUBGROUP_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or a specific --collection-scope for ia-south-asian-subgroups')

    parts = ['mediatype:texts']
    if raw_q:
        parts.append(f'({raw_q})')
    if not args.raw and scope_clause:
        parts.append(scope_clause)
    if args.start_year is not None or args.end_year is not None:
        ymin = str(args.start_year if args.start_year is not None else 1500).zfill(4)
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
    raw = rate_limited_get_json(url, timeout=30)
    resp = raw.get('response') or {}

    items = []
    for doc in (resp.get('docs') or [])[:rows]:
        ident = doc.get('identifier')
        desc = doc.get('description')
        if isinstance(desc, list):
            desc = ' '.join(str(x) for x in desc)
        items.append({
            'identifier': ident,
            'title': doc.get('title'),
            'date': doc.get('date'),
            'creator': doc.get('creator'),
            'language': doc.get('language'),
            'downloads': doc.get('downloads'),
            'description': strip_html(str(desc or ''))[:450] if desc else None,
            'details_url': f'https://archive.org/details/{ident}' if ident else None,
            'djvu_txt_url': f'https://archive.org/stream/{ident}/{ident}_djvu.txt' if ident else None,
        })

    return {
        'archive': 'Internet Archive Advanced Search (South Asian Subgroups & Gazetteers)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'collection_scope': scope,
        'scope_label': IA_SUBGROUP_SCOPES[scope]['label'],
        'effective_query': full_q,
        'total_found': resp.get('numFound', len(items)),
        'page': args.page,
        'returned': len(items),
        'items': items,
    }


# =============================================================================
# 5. Deterministic Multi-Calendar Converter (South Asian + Hijri + Gregorian)
# =============================================================================


def is_gregorian_leap(y: int) -> bool:
    return (y % 4 == 0 and y % 100 != 0) or (y % 400 == 0)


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


def jdn_to_rd(jdn: int) -> int:
    return jdn - 1721425


def rd_to_jdn(rd: int) -> int:
    return rd + 1721425


def fmt_iso(y: int, m: int, d: int) -> str:
    return f'{y:04d}-{m:02d}-{d:02d}'


# --- Islamic Lunar Hijri (Qamari) — Tabular 30-year cycle ---
ISLAMIC_EPOCH_RD = 227015  # 1 Muharram 1 AH = 622-07-16 Julian
HIJRI_MONTHS = [
    '', 'Muharram', 'Safar', "Rabi' al-Awwal", "Rabi' al-Thani",
    'Jumada al-Ula', 'Jumada al-Thani', 'Rajab', "Sha'ban",
    'Ramadan', 'Shawwal', "Dhu al-Qa'dah", 'Dhu al-Hijjah',
]


def is_hijri_leap(iy: int) -> bool:
    return ((11 * iy + 14) % 30) < 11


def hijri_month_days(iy: int, im: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Hijri month {im} (expected 1..12)')
    if im % 2 == 1:
        return 30
    if im == 12 and is_hijri_leap(iy):
        return 30
    return 29


def hijri_to_jdn(iy: int, im: int, iday: int) -> int:
    max_d = hijri_month_days(iy, im)
    if not (1 <= iday <= max_d):
        raise ValueError(f'Invalid Hijri day {iday} for {iy}-{im:02d} (max {max_d})')
    rd = (
        iday
        + (29 * (im - 1) + im // 2)
        + (iy - 1) * 354
        + (3 + 11 * iy) // 30
        + ISLAMIC_EPOCH_RD
        - 1
    )
    return rd_to_jdn(rd)


def jdn_to_hijri(jdn: int) -> tuple[int, int, int]:
    rd = jdn_to_rd(jdn)
    iy = (30 * (rd - ISLAMIC_EPOCH_RD) + 10646) // 10631
    prior_days = rd - jdn_to_rd(hijri_to_jdn(iy, 1, 1))
    im = min(12, (11 * (prior_days + 1) + 330) // 325)
    while prior_days < (jdn_to_rd(hijri_to_jdn(iy, im, 1)) - jdn_to_rd(hijri_to_jdn(iy, 1, 1))):
        im -= 1
    iday = rd - jdn_to_rd(hijri_to_jdn(iy, im, 1)) + 1
    return iy, im, iday


# --- Indian National Saka Calendar (Epoch 78 CE, fixed solar) ---
SAKA_MONTHS = [
    '', 'Chaitra', 'Vaisakha', 'Jyaistha', 'Asadha', 'Sravana', 'Bhadra',
    'Asvina', 'Kartika', 'Agrahayana', 'Pausa', 'Magha', 'Phalguna',
]


def is_saka_leap(sy: int) -> bool:
    return is_gregorian_leap(sy + 78)


def saka_month_days(sy: int, sm: int) -> int:
    if not (1 <= sm <= 12):
        raise ValueError(f'Invalid Saka month {sm} (expected 1..12)')
    if sm == 1:
        return 31 if is_saka_leap(sy) else 30
    if 2 <= sm <= 6:
        return 31
    return 30


def saka_to_jdn(sy: int, sm: int, sd: int) -> int:
    max_d = saka_month_days(sy, sm)
    if not (1 <= sd <= max_d):
        raise ValueError(f'Invalid Saka day {sd} for {sy}-{sm:02d} (max {max_d})')
    gy_start = sy + 78
    start_day = 21 if is_gregorian_leap(gy_start) else 22
    jdn_start = gregorian_to_jdn(gy_start, 3, start_day)
    offset = sum(saka_month_days(sy, m) for m in range(1, sm)) + (sd - 1)
    return jdn_start + offset


def jdn_to_saka(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = jdn_to_gregorian(jdn)
    sy = gy - 78
    if jdn < saka_to_jdn(sy, 1, 1):
        sy -= 1
    rem = jdn - saka_to_jdn(sy, 1, 1)
    sm = 1
    while sm < 12:
        mlen = saka_month_days(sy, sm)
        if rem < mlen:
            break
        rem -= mlen
        sm += 1
    return sy, sm, rem + 1


# --- Nanakshahi Sikh Calendar (2003 SGPC Solar Rule: Epoch 1469 CE / 1 Chet = March 14) ---
NANAKSHAHI_MONTHS = [
    '', 'Chet', 'Vaisakh', 'Jeth', 'Harh', 'Sawan', 'Bhadon',
    'Assu', 'Katik', 'Maghar', 'Poh', 'Magh', 'Phagun',
]


def is_nanakshahi_leap(ny: int) -> bool:
    return is_gregorian_leap(ny + 1469)


def nanakshahi_month_days(ny: int, nm: int) -> int:
    if not (1 <= nm <= 12):
        raise ValueError(f'Invalid Nanakshahi month {nm} (expected 1..12)')
    if 1 <= nm <= 5:
        return 31
    if 6 <= nm <= 11:
        return 30
    return 31 if is_nanakshahi_leap(ny) else 30


def nanakshahi_to_jdn(ny: int, nm: int, nd: int) -> int:
    max_d = nanakshahi_month_days(ny, nm)
    if not (1 <= nd <= max_d):
        raise ValueError(f'Invalid Nanakshahi day {nd} for {ny}-{nm:02d} (max {max_d})')
    gy_start = ny + 1468
    jdn_start = gregorian_to_jdn(gy_start, 3, 14)
    offset = sum(nanakshahi_month_days(ny, m) for m in range(1, nm)) + (nd - 1)
    return jdn_start + offset


def jdn_to_nanakshahi(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = jdn_to_gregorian(jdn)
    ny = gy - 1468
    if jdn < nanakshahi_to_jdn(ny, 1, 1):
        ny -= 1
    rem = jdn - nanakshahi_to_jdn(ny, 1, 1)
    nm = 1
    while nm < 12:
        mlen = nanakshahi_month_days(ny, nm)
        if rem < mlen:
            break
        rem -= mlen
        nm += 1
    return ny, nm, rem + 1


# --- Bengali Bangabda Calendar (Bangla Academy Revised Rule: Epoch 593 CE / 1 Boishakh = April 14) ---
BENGALI_MONTHS = [
    '', 'Boishakh', 'Jyoishtho', 'Asharh', 'Shrabon', 'Bhadro', 'Ashwin',
    'Kartik', 'Ogrohayon', 'Poush', 'Magh', 'Falgun', 'Choitro',
]


def is_bengali_leap(by: int) -> bool:
    return is_gregorian_leap(by + 594)


def bengali_month_days(by: int, bm: int) -> int:
    if not (1 <= bm <= 12):
        raise ValueError(f'Invalid Bengali month {bm} (expected 1..12)')
    if 1 <= bm <= 6:
        return 31
    if bm == 11:
        return 30 if is_bengali_leap(by) else 29
    return 30


def bengali_to_jdn(by: int, bm: int, bd: int) -> int:
    max_d = bengali_month_days(by, bm)
    if not (1 <= bd <= max_d):
        raise ValueError(f'Invalid Bengali day {bd} for {by}-{bm:02d} (max {max_d})')
    gy_start = by + 593
    jdn_start = gregorian_to_jdn(gy_start, 4, 14)
    offset = sum(bengali_month_days(by, m) for m in range(1, bm)) + (bd - 1)
    return jdn_start + offset


def jdn_to_bengali(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = jdn_to_gregorian(jdn)
    by = gy - 593
    if jdn < bengali_to_jdn(by, 1, 1):
        by -= 1
    rem = jdn - bengali_to_jdn(by, 1, 1)
    bm = 1
    while bm < 12:
        mlen = bengali_month_days(by, bm)
        if rem < mlen:
            break
        rem -= mlen
        bm += 1
    return by, bm, rem + 1


# --- Vikrami Samvat (Chaitradi Lunar / Nepali & Punjabi Solar Baisakhi Windows) ---
VIKRAMI_CHAITRADI_MONTHS = [
    '', 'Chaitra', 'Vaisakha', 'Jyeshtha', 'Ashadha', 'Shravana', 'Bhadrapada',
    'Ashvina', 'Kartika', 'Margashirsha', 'Pausha', 'Magha', 'Phalguna',
]
NEPALI_BS_SOLAR_MONTHS = [
    '', 'Baisakh', 'Jestha', 'Ashadh', 'Shrawan', 'Bhadra', 'Ashwin',
    'Kartik', 'Mangsir', 'Poush', 'Magh', 'Falgun', 'Chaitra',
]


def _jdn_summary(jdn: int) -> dict[str, Any]:
    gy, gm, gd = jdn_to_gregorian(jdn)
    sy, sm, sd = jdn_to_saka(jdn)
    ny, nm, nd = jdn_to_nanakshahi(jdn)
    by, bm, bd = jdn_to_bengali(jdn)
    hy, hm, hd = jdn_to_hijri(jdn)
    vs_solar_approx = (gy + 57) if (gm, gd) >= (4, 14) else (gy + 56)
    return {
        'gregorian': fmt_iso(gy, gm, gd),
        'saka': f'{sy}-{sm:02d}-{sd:02d} ({SAKA_MONTHS[sm]} {sd}, {sy} Saka)',
        'nanakshahi': f'{ny}-{nm:02d}-{nd:02d} ({NANAKSHAHI_MONTHS[nm]} {nd}, {ny} NS)',
        'bengali_bangabda': f'{by}-{bm:02d}-{bd:02d} ({BENGALI_MONTHS[bm]} {bd}, {by} BS)',
        'hijri_qamari_tabular': f'{hy}-{hm:02d}-{hd:02d} ({HIJRI_MONTHS[hm]} {hd}, {hy} AH)',
        'vikrami_samvat_approx_year': vs_solar_approx,
    }


def _gregorian_year_split_window(gy: int) -> dict[str, Any]:
    """Explain how a single Gregorian year splits across all 5 South Asian calendars."""
    return {
        'gregorian_year': gy,
        'vikrami_samvat': {
            'jan_to_mar_or_apr': gy + 56,
            'mar_or_apr_to_dec': gy + 57,
            'note': (
                f'Chaitra Shukla 1 (North India lunar VS) begins between mid-March and mid-April '
                f'(Nepali solar Baisakh 1 begins ~Apr 13/14). Thus early {gy} is VS {gy + 56}, '
                f'and post-new-year {gy} is VS {gy + 57}. Gujarati Kartikadi VS starts in Oct/Nov ({gy + 56} -> {gy + 57}).'
            ),
        },
        'indian_national_saka': {
            'jan_1_to_mar_20_or_21': gy - 79,
            'mar_21_or_22_to_dec_31': gy - 78,
            'chaitra_1_gregorian': fmt_iso(gy, 3, 21 if is_gregorian_leap(gy) else 22),
        },
        'nanakshahi_sikh': {
            'jan_1_to_mar_13': gy - 1469,
            'mar_14_to_dec_31': gy - 1468,
            'chet_1_gregorian': fmt_iso(gy, 3, 14),
        },
        'bengali_bangabda': {
            'jan_1_to_apr_13_or_14': gy - 594,
            'apr_14_or_15_to_dec_31': gy - 593,
            'pohela_boishakh_gregorian': fmt_iso(gy, 4, 14),
        },
        'hijri_qamari_spanning': {
            'jan_1_hijri': _jdn_summary(gregorian_to_jdn(gy, 1, 1))['hijri_qamari_tabular'],
            'dec_31_hijri': _jdn_summary(gregorian_to_jdn(gy, 12, 31))['hijri_qamari_tabular'],
        },
    }


def cmd_convert_south_asian_calendars(args: argparse.Namespace) -> dict[str, Any]:
    """Deterministic converter across Vikrami, Saka, Nanakshahi, Bengali Bangabda, Hijri, and Gregorian."""
    src = args.from_cal.strip().lower()
    year = args.year
    month = args.month
    day = args.day

    if month is not None and not (1 <= month <= 12):
        raise ValueError(f'--month must be 1..12, got {month}')

    if day is not None and month is None:
        raise ValueError('--day requires --month to be specified')

    out: dict[str, Any] = {
        'tool': 'convert-south-asian-calendars',
        'input': {'calendar': src, 'year': year, 'month': month, 'day': day},
    }

    if src == 'gregorian':
        if month is not None and day is not None:
            jdn = gregorian_to_jdn(year, month, day)
            out['exact_date'] = _jdn_summary(jdn)
        elif month is not None:
            m_days = (gregorian_to_jdn(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1) - gregorian_to_jdn(year, month, 1))
            j1 = gregorian_to_jdn(year, month, 1)
            j2 = j1 + m_days - 1
            out['month_span'] = {'start': _jdn_summary(j1), 'end': _jdn_summary(j2)}
        else:
            out['year_split_window'] = _gregorian_year_split_window(year)
        return out

    if src == 'saka':
        start_jdn = saka_to_jdn(year, month or 1, day or 1)
        end_jdn = (
            start_jdn if day is not None
            else saka_to_jdn(year, month or 12, saka_month_days(year, month or 12))
        )
        out['split_rule'] = 'Saka year begins 1 Chaitra = March 22 (March 21 if CE=Saka+78 is leap). Chaitra-Pausa(early) in Saka+78; Pausa(late)-Phalguna in Saka+79.'
        out['spring_new_year_gregorian'] = fmt_iso(*jdn_to_gregorian(saka_to_jdn(year, 1, 1)))
        if day is not None:
            out['exact_date'] = _jdn_summary(start_jdn)
        else:
            out['gregorian_span'] = {
                'start': _jdn_summary(start_jdn),
                'end': _jdn_summary(end_jdn),
                'gregorian_years_spanned': sorted({jdn_to_gregorian(start_jdn)[0], jdn_to_gregorian(end_jdn)[0]}),
            }
        return out

    if src == 'nanakshahi':
        start_jdn = nanakshahi_to_jdn(year, month or 1, day or 1)
        end_jdn = (
            start_jdn if day is not None
            else nanakshahi_to_jdn(year, month or 12, nanakshahi_month_days(year, month or 12))
        )
        out['split_rule'] = 'Nanakshahi (2003 solar rule, Epoch 1469 CE) begins 1 Chet = March 14. Chet-Maghar (months 1-9) in NS+1468; Poh spans Dec-Jan; Magh-Phagun (months 11-12) in NS+1469.'
        out['spring_new_year_gregorian'] = fmt_iso(*jdn_to_gregorian(nanakshahi_to_jdn(year, 1, 1)))
        out['sgpc_variant_note'] = (
            'Pre-2003 and post-2010 SGPC Bikrami-linked Sikh calendars shift Sangrand dates by 1-2 days '
            'around Bikrami solar sankranti; verify exact gurpurab dates if pre-2003.'
        )
        if day is not None:
            out['exact_date'] = _jdn_summary(start_jdn)
        else:
            out['gregorian_span'] = {
                'start': _jdn_summary(start_jdn),
                'end': _jdn_summary(end_jdn),
                'gregorian_years_spanned': sorted({jdn_to_gregorian(start_jdn)[0], jdn_to_gregorian(end_jdn)[0]}),
            }
        return out

    if src == 'bengali':
        start_jdn = bengali_to_jdn(year, month or 1, day or 1)
        end_jdn = (
            start_jdn if day is not None
            else bengali_to_jdn(year, month or 12, bengali_month_days(year, month or 12))
        )
        out['split_rule'] = 'Bengali Bangabda (Epoch 593 CE) begins 1 Boishakh (Pohela Boishakh) = April 14 (Bangladesh Bangla Academy) or April 14/15 (West Bengal Panjika). Boishakh-Poush(early) in BS+593; Magh-Choitro in BS+594.'
        out['spring_new_year_gregorian'] = fmt_iso(*jdn_to_gregorian(bengali_to_jdn(year, 1, 1)))
        if day is not None:
            out['exact_date'] = _jdn_summary(start_jdn)
        else:
            out['gregorian_span'] = {
                'start': _jdn_summary(start_jdn),
                'end': _jdn_summary(end_jdn),
                'gregorian_years_spanned': sorted({jdn_to_gregorian(start_jdn)[0], jdn_to_gregorian(end_jdn)[0]}),
            }
        return out

    if src == 'hijri':
        start_jdn = hijri_to_jdn(year, month or 1, day or 1)
        end_jdn = (
            start_jdn if day is not None
            else hijri_to_jdn(year, month or 12, hijri_month_days(year, month or 12))
        )
        out['split_rule'] = 'Islamic Lunar Hijri (Qamari) year is 354/355 days (~11 days shorter than Gregorian), drifting backward through all Gregorian seasons over ~33 years.'
        out['tabular_caveat'] = 'Tabular 30-year arithmetic; local Hilal moon-sighting in South Asia may differ by +-1 to 2 days.'
        if day is not None:
            out['exact_date'] = _jdn_summary(start_jdn)
        else:
            out['gregorian_span'] = {
                'start': _jdn_summary(start_jdn),
                'end': _jdn_summary(end_jdn),
                'gregorian_years_spanned': sorted({jdn_to_gregorian(start_jdn)[0], jdn_to_gregorian(end_jdn)[0]}),
            }
        return out

    if src == 'vikrami':
        ce_main = year - 57
        ce_tail = year - 56
        out['split_rule'] = (
            f'Vikrami Samvat (VS {year}) spans TWO Gregorian years: '
            f'spring new year to Dec 31 = {ce_main} CE (VS - 57); '
            f'Jan 1 to next spring new year = {ce_tail} CE (VS - 56).'
        )
        out['new_year_variants'] = {
            'chaitradi_north_india_lunar': {
                'starts': f'Chaitra Shukla 1 (~mid-March to mid-April {ce_main})',
                'ends': f'Phalguna Amavasya (~mid-March to mid-April {ce_tail})',
                'ce_window': f'{ce_main}-03/04 to {ce_tail}-03/04',
            },
            'bikram_sambat_nepali_punjabi_solar': {
                'starts': f'1 Baisakh (~April 13/14, {ce_main})',
                'ends': f'end of Chaitra (~April 12/13, {ce_tail})',
                'ce_window': f'{ce_main}-04-13/14 to {ce_tail}-04-12/13',
            },
            'kartikadi_gujarati_western_india': {
                'starts': f'Kartika Shukla 1 (~Oct/Nov {ce_main})',
                'ends': f'Ashvina Amavasya (~Oct/Nov {ce_tail})',
                'ce_window': f'{ce_main}-10/11 to {ce_tail}-10/11 (note: in Jan-Oct {ce_tail}, Kartikadi agrees with Chaitradi; in Nov-Dec {ce_main}, Kartikadi is already VS {year} while Chaitradi is still VS {year - 1}!)',
            },
        }
        if month is not None:
            ch_name = VIKRAMI_CHAITRADI_MONTHS[month]
            np_name = NEPALI_BS_SOLAR_MONTHS[month]
            # Chaitradi: month 1..9 -> ce_main; month 10 (Pausha) -> Dec ce_main / Jan ce_tail; month 11..12 -> ce_tail
            if 1 <= month <= 9:
                ch_ce = str(ce_main)
            elif month == 10:
                ch_ce = f'{ce_main} (late Dec) or {ce_tail} (Jan)'
            else:
                ch_ce = str(ce_tail)
            # Nepali solar BS: month 1..8 (Baisakh-Mangsir) -> ce_main; month 9 (Poush) -> Dec/Jan; month 10..12 -> ce_tail
            if 1 <= month <= 8:
                np_ce = str(ce_main)
            elif month == 9:
                np_ce = f'{ce_main} (mid-Dec) or {ce_tail} (early Jan)'
            else:
                np_ce = str(ce_tail)
            out['month_resolution'] = {
                'month_number': month,
                'chaitradi_lunar_month': ch_name,
                'chaitradi_ce_year': ch_ce,
                'nepali_solar_bs_month': np_name,
                'nepali_solar_ce_year': np_ce,
                'warning': 'Specify whether your record is North Indian lunar Chaitradi, Nepali solar BS (1=Baisakh), or Gujarati Kartikadi (1=Kartika)!',
            }
        return out

    raise ValueError(f'Unsupported calendar {src!r}')


# =============================================================================
# 6. Deterministic Subgroup Name & Clan Decoder (`decode-subgroup-names`)
# =============================================================================

SIKH_GOTRAS = {
    'gill', 'sandhu', 'sundhoo', 'dhillon', 'sidhu', 'grewal', 'brar', 'virk', 'bains',
    'randhawa', 'bhatti', 'bajwa', 'ahluwalia', 'arora', 'khatri', 'ramgarhia', 'saini',
    'sodhi', 'bedi', 'kahlon', 'cheema', 'deol', 'sekhon', 'toor', 'chahal', 'aulakh',
    'mann', 'maan', 'nijjar', 'hundal', 'sohal', 'lally', 'pannu', 'kang', 'garcha',
    'kular', 'boparai', 'takhar', 'sahota', 'johal', 'dosanjh', 'atwal', 'dhaliwal',
    'malhotra', 'kapoor', 'chopra', 'khanna', 'sethi', 'oberoi', 'suri', 'bhatia',
    'bhullar', 'chhina', 'hehar', 'jhajj', 'khaira', 'mahal', 'purewal', 'rai', 'shergill',
    'thind', 'tiwana', 'uppul', 'uppal',
}

PAKISTANI_KASHMIRI_BIRADERIS = {
    'chaudhry', 'choudhary', 'chaudhari', 'choudhry', 'malik', 'raja', 'mirza',
    'syed', 'sayyid', 'shah', 'qureshi', 'butt', 'bhat', 'dar', 'lone', 'wani', 'mir',
    'sheikh', 'shaikh', 'awan', 'rajput', 'arain', 'jatt', 'jat', 'gakhar', 'niazi',
    'afridi', 'yusufzai', 'yousafzai', 'khattak', 'marwat', 'wazir', 'bangash',
    'khokhar', 'cheema', 'chattha', 'tarar', 'warraich', 'bhatti', 'mughal', 'abbasi',
    'satti', 'hashmi', 'kazmi', 'zaidi', 'gilani', 'rizvi', 'siddiqui', 'farooqui',
    'ansari', 'memon', 'khoja', 'bohra', 'janjuah', 'janjua', 'tiwana', 'noon', 'daud',
}

BANGLADESHI_BENGALI_NAMES = {
    'chowdhury', 'choudhury', 'miah', 'mia', 'uddin', 'haque', 'huq', 'rahman',
    'ahmed', 'ahmad', 'begum', 'khan', 'talukder', 'talukdar', 'sikder', 'sardar',
    'bhuiyan', 'mozumdar', 'majumdar', 'mondal', 'biswas', 'banerjee', 'bandyopadhyay',
    'chatterjee', 'chattopadhyay', 'mukherjee', 'mukhopadhyay', 'ganguly', 'gangopadhyay',
    'bhattacharya', 'sengupta', 'das', 'bose', 'basu', 'ghosh', 'roy', 'ray',
    'dutta', 'datta', 'sen', 'sarkar', 'mitra', 'islam', 'ali', 'hossain', 'hussain',
    'khatun', 'bibi', 'akhter', 'chakraborty', 'karim', 'mahmud', 'kar', 'debnath',
}

SRI_LANKAN_BURGHERS = {
    'van dort', 'anthonisz', 'loos', 'foenander', 'jansz', 'speldewinde', 'vandersmagt',
    'van cuylenburg', 'bogaars', 'kreltszheim', 'toussaint', 'modder', 'roelofsz',
    'de zilwa', 'de vos', 'de kretser', 'van langenberg', 'van geyzel', 'de saram',
    'de mel', 'de fonseka', 'fonseka', 'perera', 'pereira', 'fernando', 'de silva',
    'silva', 'dias', 'rodrigo', 'soysa', 'de soysa', 'corea', 'alwis', 'de alwis',
}

SRI_LANKAN_SINHALESE_MARKERS = {
    'wickramasinghe', 'senanayake', 'bandaranaike', 'jayawardena', 'jayewardene',
    'wijeratne', 'gunasekara', 'rathnayake', 'ratnayake', 'herath', 'disanayake',
    'dissanayake', 'karunaratne', 'rajapaksa', 'rajapakse', 'abeysekera', 'weerakoon',
    'samaraweera', 'kulatunga', 'pathirana', 'ranasinghe', 'amarasinghe', 'premadasa',
    'mudiyanselage', 'gedara', 'lage', 'ge', 'hena', 'hena-ge', 'gamage', 'liyanage',
}

SRI_LANKAN_TAMIL_NAMES = {
    'sivakumar', 'thambiah', 'navaratnam', 'arunasalam', 'nadesan', 'selvarajah',
    'sivasubramaniam', 'balasubramaniam', 'ponnambalam', 'chelvanayakam', 'thiruchelvam',
    'coomaraswamy', 'kadirgamar', 'yogaratnam', 'mahendran', 'rajaratnam', 'ratnasabapathy',
    'pillai', 'mudaliyar', 'aiyar', 'iyer',
}

NEPALI_THARS = {
    'gurung', 'magar', 'pun', 'thapa', 'rana', 'gharti', 'ale', 'roka', 'rai', 'limbu',
    'subba', 'tamang', 'lama', 'sherpa', 'shrestha', 'maharjan', 'shakya', 'pradhan',
    'adhikari', 'poudel', 'paudel', 'koirala', 'dahal', 'bhattarai', 'regmi', 'basnet',
    'chhetri', 'thakuri', 'karki', 'khadka', 'bista', 'kami', 'damai', 'sarki', 'ghale',
    'guragain', 'neupane', 'oli', 'pandey', 'bohora', 'rawal', 'shahi', 'malla',
}

PARSI_MARKERS = {
    'tata', 'wadia', 'petit', 'mehta', 'contractor', 'mistry', 'dastur', 'mobed',
    'irani', 'bhabha', 'palkhivala', 'daruwala', 'godrej', 'cama', 'shroff', 'modi',
    'mody', 'karanjia', 'bharucha', 'daver', 'banaji', 'jeejeebhoy', 'dadabhoy',
    'readymoney', 'driver', 'doctor', 'engineer', 'vakil', 'clerk', 'framji',
    'hormusji', 'rustomji', 'jamsetji', 'sohrabji', 'nusserwanji', 'cowasji',
    'dinshaw', 'behramji', 'manekji', 'byramji', 'pestomji', 'pestonji', 'patel', 'desai',
}

GOAN_CATHOLIC_SURNAMES = {
    "d'souza", 'dsouza', 'de souza', 'souza', 'fernandes', 'fernandez', 'rodrigues',
    'pereira', 'lobo', "d'silva", 'dsilva', 'de silva', 'dias', 'gomes', 'mendes',
    'mascarenhas', 'coutinho', 'almeida', 'azevedo', 'sequeira', 'barreto', 'carvalho',
    'cardozo', 'furtado', 'noronha', 'viegas', 'braganza', 'moniz', 'rebelo',
    'colaco', 'saldanha', 'rego', "d'costa", 'dcosta', 'costa', 'pinto', 'vaz', 'pais',
    'castelino', 'tauro', 'rasquinha', 'naik', 'kamat', 'shenoy', 'prabhu', 'pai',
}

TIBETAN_GIVEN_NAMES = {
    'tenzin', 'dorje', 'dorjee', 'lobsang', 'pema', 'tashi', 'dolma', 'drolma',
    'yangchen', 'sonam', 'karma', 'dawa', 'nyima', 'phuntsok', 'phuntsog', 'kelsang',
    'norbu', 'wangchuk', 'wangchuck', 'rinchen', 'gyatso', 'passang', 'pasangs',
    'rigzin', 'choden', 'chodon', 'thupten', 'jigme', 'namgyal', 'dechen', 'palden',
    'ngawang', 'jamphel', 'yeshi', 'lhundup', 'tsering', 'tsedon', 'sangye',
}

GUJARATI_EAST_AFRICAN = {
    'patel', 'shah', 'mehta', 'desai', 'amin', 'parikh', 'joshi', 'bhatt', 'trivedi',
    'lohana', 'thakkar', 'ghelani', 'popat', 'ruparell', 'madhvani', 'kassam', 'jaffer',
    'lalji', 'virani', 'hirji', 'mawji', 'sachedina', 'kermali', 'fazal', 'somji',
    'merchant', 'tyabji', 'kaderbhai', 'patni', 'soni', 'mistry', 'panchal', 'darji',
    'chohan', 'solanki', 'parmar', 'gohil', 'vaghella', 'vaghela', 'zaveri', 'dholakia',
}


def cmd_decode_subgroup_names(args: argparse.Namespace) -> dict[str, Any]:
    """Decode South Asian subgroup naming systems, clan/gotra/biraderi/ge/thar patterns & archival keys."""
    raw_name = args.name.strip()
    if not raw_name:
        raise ValueError('--name cannot be empty')
    sg = args.subgroup.strip().lower()

    norm = normalize_ascii(raw_name).lower()
    tokens = [t for t in re.split(r"[\s,.;()]+", norm) if t]
    joined = ' '.join(tokens)

    findings: list[dict[str, Any]] = []

    def want(target: str) -> bool:
        return sg in ('all', target)

    # 1. Sikh / Punjabi
    if want('sikh-punjabi'):
        matched_gotras = [t for t in tokens if t in SIKH_GOTRAS]
        has_singh_kaur = any(t in ('singh', 'kaur', 'sing', 'kour') for t in tokens)
        if matched_gotras or has_singh_kaur or sg == 'sikh-punjabi':
            findings.append({
                'subgroup': 'sikh-punjabi',
                'detected_markers': {
                    'religious_identifier': [t for t in tokens if t in ('singh', 'kaur', 'sing', 'kour')],
                    'gotra_or_clan': matched_gotras,
                },
                'naming_rule': (
                    'Singh (male) and Kaur (female) are shared Khalsa religious identifiers, NOT hereditary surnames. '
                    'Many pre-migration and 1900s–1950s diaspora records omit the Gotra clan completely and record only '
                    '"<GivenName> Singh". Conversely, Western clerks often indexed Singh as the surname.'
                ),
                'mandatory_linkage_keys': [
                    'Ancestral village (Pind) + Tehsil + Pre-1947 District',
                    'Gotra / Zat clan (e.g., Sandhu, Gill, Dhillon, Sidhu, Grewal, Ahluwalia, Arora, Khatri, Ramgarhia)',
                    'West -> East Punjab 1947 Chak (Canal Colony) resettlement (Lyallpur/Faisalabad, Montgomery/Sahiwal, Sargodha, Sheikhupura)',
                ],
                'colonial_variants': [
                    'Drop or keep "Singh"/"Kaur" separately in searches; NARA Angel Island / US Census clerks often labeled Sikhs "Hindu".',
                    'Watch phonetic shifts: Sandhu/Sundhoo, Dhillon/Dillon, Sidhu/Seedhoo, Bains/Baines, Thind/Thend.',
                ],
            })

    # 2. Pakistani / Kashmiri Muslim
    if want('pakistani-muslim'):
        matched_bir = [t for t in tokens if t in PAKISTANI_KASHMIRI_BIRADERIS]
        if matched_bir or sg == 'pakistani-muslim':
            findings.append({
                'subgroup': 'pakistani-muslim',
                'detected_markers': {'biraderi_zaat_or_title': matched_bir},
                'naming_rule': (
                    'Pakistani & Azad Kashmiri names traditionally follow <Given Name> + <Father\'s Name> or '
                    '<Title/Biraderi/Zaat> (Chaudhry, Malik, Raja, Mirza, Syed, Qureshi, Butt, Dar, Lone, Awan, Arain, '
                    'Rajput, Niazi, Yusufzai). Two unrelated families can share "Chaudhry" or "Malik"; women often took '
                    'their husband\'s given name (e.g., "Begum" or "<HusbandGiven>") in British/Pakistani passports.'
                ),
                'mandatory_linkage_keys': [
                    'Biraderi / Zaat + ancestral Mauza (village) + Tehsil + District (Muhafiz Khana / Patwari)',
                    'Mirpur (Azad Kashmir) -> 1961–66 Mangla Dam Displacement -> UK Bradford / Birmingham / Luton bridge',
                    '1947 Muhajir origin city in UP / Bihar / Delhi / Hyderabad Deccan (for Karachi / Hyderabad Sindh families)',
                ],
                'colonial_variants': [
                    'Check Mohammed/Muhammad/Mahomed/Md./Mian prefixes and bin/ibn or walad ("son of") in Urdu Nikah Namas & revenue jamabandis.',
                ],
            })

    # 3. Bangladeshi / Bengali Sylheti
    if want('bangladeshi-sylheti'):
        matched_beng = [t for t in tokens if t in BANGLADESHI_BENGALI_NAMES]
        if matched_beng or sg == 'bangladeshi-sylheti':
            findings.append({
                'subgroup': 'bangladeshi-sylheti',
                'detected_markers': {'title_or_surname': matched_beng},
                'naming_rule': (
                    'Bangladeshi Muslim names mix shared honorific/land-tenure titles (Chowdhury, Talukder, Bhuiyan, '
                    'Sikder, Mozumdar, Miah, Uddin, Haque, Begum) with patronymic or religious given names; Bengali Hindu '
                    'surnames underwent British anglicization (Bandyopadhyay->Banerjee, Chattopadhyay->Chatterjee, '
                    'Mukhopadhyay->Mukherjee, Gangopadhyay->Ganguly, Basu->Bose).'
                ),
                'mandatory_linkage_keys': [
                    'Ancestral Bari (homestead) + Gram (village) + Union + Upazila/Thana + Zila (District)',
                    'Sylhet pre-1947 Assam administrative corridor (1947 Sylhet Referendum split Sylhet from Assam to East Bengal)',
                    'UK TNA BT 350 / BT 364 Lascar Seamen Crew Agreements & HO naturalisations (1920s–50s Sylheti & Chittagong seamen)',
                ],
                'colonial_variants': [
                    'Search "Abdul", "Sk." (Sheikh), "Md." abbreviated in ship articles; check British merchant ships (Ellerman, Clan, B.I.S.N., Brocklebank).',
                ],
            })

    # 4. Sri Lankan
    if want('sri-lankan'):
        matched_bur = [b for b in SRI_LANKAN_BURGHERS if b in joined]
        matched_sin = [t for t in tokens if t in SRI_LANKAN_SINHALESE_MARKERS]
        matched_tam = [t for t in tokens if t in SRI_LANKAN_TAMIL_NAMES]
        has_initial_patronymic = bool(re.match(r'^[a-z]\.?\s+[a-z]{3,}', norm))
        if matched_bur or matched_sin or matched_tam or has_initial_patronymic or sg == 'sri-lankan':
            findings.append({
                'subgroup': 'sri-lankan',
                'detected_markers': {
                    'dutch_or_portuguese_burgher': matched_bur,
                    'sinhalese_ge_or_surname': matched_sin,
                    'tamil_name_or_initial_pattern': matched_tam + (['initial + given-name pattern'] if has_initial_patronymic else []),
                },
                'naming_rule': (
                    'Three distinct Sri Lankan systems coexist: '
                    '(1) Sinhalese hereditary *Ge* / *Vasagama* house/ancestral names PRECEDE the given name in deeds and parish books '
                    '(e.g., "Ranasinghe Mudiyanselage..."); coastal families also carry Portuguese baptismal names (Perera, Fernando, De Silva). '
                    '(2) Sri Lankan Tamils traditionally have NO Western hereditary surname — they use <Father\'s Initial(s)> + <Given Name> '
                    '(e.g., "K. Sivakumar" -> son may be "S. Rajendran"!). '
                    '(3) Dutch & Portuguese Burghers (Anthonisz, Van Dort, Loos, Foenander, De Zilwa, Jansz) trace through Dutch Burgher Union journals & VOC Thombos.'
                ),
                'mandatory_linkage_keys': [
                    'Sinhalese: Full *Ge*/*Vasagama* string + Korale/Pattuwa + Village (Sri Lanka National Archives Thombo/Land Registrar)',
                    'Tamil: Father\'s full given name behind the initial + Jaffna/Batticaloa/Trincomalee temple/parish/civil registry',
                    'Burgher: Dutch Burgher Union (DBU) Journal + Wolvendaal/Galle/Jaffna Dutch Reformed Church books + KB Delpher VOC/family notices',
                ],
            })

    # 5. Nepali / Gurkha
    if want('nepali-gurkha'):
        matched_thar = [t for t in tokens if t in NEPALI_THARS]
        if matched_thar or sg == 'nepali-gurkha':
            findings.append({
                'subgroup': 'nepali-gurkha',
                'detected_markers': {'thar_or_ethnic_clan': matched_thar},
                'naming_rule': (
                    'Nepali names center on *Thar* (clan/lineage) and *Gotra* — especially among Gurkha-recruited '
                    'communities (Gurung, Magar, Pun, Thapa, Ale, Rai, Limbu, Tamang, Sherpa) and Pahadi Brahmin/Chhetri '
                    '(Adhikari, Poudel, Koirala, Basnet, Karki). Early British Indian Army & Gurkha attestation rolls often '
                    'recorded only "<GivenName> Gurung" or "<GivenName> Thapa" + Army Number + Regiment + Nepal Anchal/District!'
                ),
                'mandatory_linkage_keys': [
                    'Thar + Sub-clan (e.g., Gurung Charjat/Solahjat; Magar 12/18 Panth; Rai/Limbu Kipat clan) + VDC/District + Bikram Sambat (BS) date',
                    'Gurkha Army Number + Regiment (1st–10th Gurkha Rifles; post-1947 split: 2nd, 6th, 7th, 10th to British Army; 1st, 3rd, 4th, 5th, 8th, 9th + 11th to India)',
                ],
            })

    # 6. Parsi / Zoroastrian
    if want('parsi-zoroastrian'):
        matched_parsi = [t for t in tokens if t in PARSI_MARKERS]
        has_walla = [t for t in tokens if re.search(r'wal+a$', t)]
        has_ji = [t for t in tokens if re.search(r'(ji|jee)$', t) and len(t) > 4]
        if matched_parsi or has_walla or has_ji or sg == 'parsi-zoroastrian':
            findings.append({
                'subgroup': 'parsi-zoroastrian',
                'detected_markers': {
                    'known_parsi_surname_or_marker': matched_parsi,
                    'walla_occupational_or_place_suffix': has_walla,
                    'patronymic_ji_pattern': has_ji,
                },
                'naming_rule': (
                    'Parsi surnames frequently reflect 18th–19th century British-era trades or Mumbai/Gujarat residences '
                    'via "-walla/-wala" (Daruwala, Palkhivala, Contractor, Mistry, Doctor, Engineer) alongside priestly/ancestral '
                    'names (Dastur, Mobed, Tata, Wadia, Petit, Cama) and older "-ji" patronymic middle/surnames (Framji, Hormusji, '
                    'Rustomji). Irani Zoroastrians arrived later (19th–20th c.) from Yazd & Kerman.'
                ),
                'mandatory_linkage_keys': [
                    '*Parsi Prakash* (Bomanjee Byramjee Patel — chronological Bombay/Gujarat Parsi chronicle from 1700s onward)',
                    'Navsari / Surat / Udvada / Broach / Mumbai Atash Behram & Agiary *Navjote* / marriage / Tower of Silence (*Dokhma*) death registers',
                    'Bombay Parsi Punchayet (BPP) records & Yazd/Kerman origin town for Irani lines',
                ],
            })

    # 7. Goan & Mangalorean Catholic
    if want('goan-catholic'):
        matched_goan = [g for g in GOAN_CATHOLIC_SURNAMES if g in joined or g in tokens]
        if matched_goan or sg == 'goan-catholic':
            findings.append({
                'subgroup': 'goan-catholic',
                'detected_markers': {'portuguese_or_comunidade_surname': matched_goan},
                'naming_rule': (
                    '16th–17th century Catholic conversions in Goa (Ilhas/Tiswadi, Bardez, Salcete) and later migrations to '
                    'Mangalore/South Kanara conferred Portuguese godparents\'/priests\' surnames (D\'Souza, Fernandes, Rodrigues, '
                    'Pereira, Lobo, Pinto, D\'Costa). Thousands of unrelated families share "D\'Souza" or "Fernandes"!'
                ),
                'mandatory_linkage_keys': [
                    'Exact Goan *Aldeia* (village) + *Comunidade* / *Gaunkari* (*Vangodd* clan) + Catholic parish (*Igreja*)',
                    'Portuguese-language *Assentos de Baptismo / Casamento / Óbito* (Goa Directorate of Archives / Goa Archdiocese / FamilySearch)',
                    '19th–20th c. Goan diaspora bridges to Bombay, Karachi, Aden, Kenya, Uganda & Tanganyika',
                ],
            })

    # 8. Gujarati East African
    if want('gujarati-east-african'):
        matched_gea = [t for t in tokens if t in GUJARATI_EAST_AFRICAN]
        if matched_gea or sg == 'gujarati-east-african':
            findings.append({
                'subgroup': 'gujarati-east-african',
                'detected_markers': {'gujarati_or_east_african_community_marker': matched_gea},
                'naming_rule': (
                    'East African South Asians span Gujarati Hindu Patidar/Patel (*Gam*/*Gol* village marriage circles in Charotar/Kheda/Anand), '
                    'Lohana (Thakkar/Popat/Madhvani), Jain Shah/Mehta, Ismaili Khoja (often patronymic: Kassam, Jaffer, Lalji, Virani), '
                    'Dawoodi Bohra, and Punjabi Sikh Ramgarhia artisans (*Fundis* on the Uganda Railway).'
                ),
                'mandatory_linkage_keys': [
                    'Ancestral Gujarat *Gam* (village) + Taluka + District (Kheda/Anand, Kutch, Jamnagar/Kathiawar, Surat) or Khoja *Jamatkhana*',
                    '1896–1901 Uganda Railway coolie/artisan rolls -> Kenya/Uganda/Tanganyika/Zanzibar immigration & British Protected Person / CUKC passports',
                    '1967–72 Kenyanisation & Aug–Nov 1972 Idi Amin 90-day Ugandan Asian Expulsion (UK TNA FCO/HO files, Uganda Resettlement Board, Canada/US arrivals)',
                ],
            })

    # 9. Tibetan
    if want('tibetan'):
        matched_tib = [t for t in tokens if t in TIBETAN_GIVEN_NAMES]
        if matched_tib or sg == 'tibetan':
            findings.append({
                'subgroup': 'tibetan',
                'detected_markers': {'tibetan_personal_name_component': matched_tib},
                'naming_rule': (
                    'Traditional Tibetan names have NO hereditary family surname! Individuals typically bear two personal names '
                    '(often given by a Lama, e.g., "Tenzin Dorje" or "Pema Dolma") shared across unrelated families; aristocrats '
                    'and rural estates instead carried house/estate names (*Khang-ming*), and monks took ordination names.'
                ),
                'mandatory_linkage_keys': [
                    'Home province (*Cholka-sum*: U-Tsang, Kham, or Amdo) + native village/nomad camp + monastery affiliation + house name (*Khang-ming*)',
                    'Post-1959 escape route (Chumbi/Nathu La, Nepal/Mustang, Arunachal) -> Indian Registration Certificate (RC) / Identity Certificate (IC) + CTA Dharamsala Green Book (*Rangzen Lagdeb*)',
                ],
            })

    if not findings:
        findings.append({
            'subgroup': 'unmatched_or_cross_subgroup',
            'note': f'No exact token match in built-in lexicons for {raw_name!r}; re-run with --subgroup <specific-subgroup> to retrieve the full naming rules and linkage keys.',
        })

    return {
        'tool': 'decode-subgroup-names',
        'input_name': raw_name,
        'subgroup_filter': sg,
        'tokens': tokens,
        'analyses': findings,
    }


# =============================================================================
# 7. Deep Subgroup Archive & Diaspora Router (`route-subgroup`)
# =============================================================================

SUBGROUP_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'sikh-punjabi-partition': {
        'title': 'Sikh & Punjabi Genealogy + 1947 West->East Punjab Canal Colony & Pacific Coast Bridge',
        'overview': (
            'Sikh and Punjabi lineages break the British-India-Office-only bottleneck through village revenue records '
            '(Jamabandi, Mutation Registers, Shajra Nasab), pre-1947 Lyallpur/Montgomery/Sargodha Chak allotment records, '
            'Gurdwara/Singh Sabha registers, and early 1900s Pacific Coast US/Canadian immigration files.'
        ),
        'verified_live_cli_tools': [
            'nara-south-asian-pacific --scope angel-island-ca / stockton-yuba-punjabi / bellingham-wa / thind-naturalization',
            'uk-gazette-south-asia --scope sikh-punjabi',
            'ia-south-asian-subgroups --collection-scope punjab-gazetteers / partition-1947',
            'convert-south-asian-calendars --from nanakshahi (and --from vikrami)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'Punjab Patwari & Tehsil Muhafiz Khana (Jamabandi & Shajra Nasab)',
                'status': 'DOCUMENTED',
                'detail': 'Village revenue pedigrees (Urdu Nastaliq & Gurmukhi) + mutation registers (naming widows & daughters). Offline/in-person at Tehsil Record Rooms in Indian & Pakistani Punjab (FamilySearch Moga 1887–1958 covers Moga/part of Ferozepur only).',
            },
            {
                'archive': '1947 West->East Punjab Chak Resettlement & Evacuee Claims',
                'status': 'DOCUMENTED',
                'detail': 'Families who migrated from Lyallpur (Faisalabad), Montgomery (Sahiwal), Sargodha, Sheikhupura, or Multan Chaks filed Rehabilitation claims in East Punjab / Jullundur / Patiala / Delhi (Revenue Dept & NAI Abhilekh Patal). Remember: Canal Colony settlers (1885–1930s) originally came from older East/Central Punjab districts (Amritsar, Jullundur, Ludhiana, Hoshiarpur, Gurdaspur, Sialkot)!',
            },
            {
                'archive': 'British Library India Office Family History (`indiafamily.bl.uk`)',
                'status': 'DOCUMENTED (OUTAGE)',
                'detail': 'Old indiafamily.bl.uk remains UNAVAILABLE after the Oct 2023 BL cyber attack; use FIBIS + TNA Discovery + rebuilt searcharchives.bl.uk.',
            },
        ],
        'critical_traps': [
            'Singh and Kaur are religious identifiers, NOT hereditary surnames — require Ancestral Village (Pind) + Tehsil + Gotra.',
            'US 1900–1940 census & Angel Island RG 85 INS records routinely mislabeled Sikhs as "Hindu".',
            'Do not confuse a Canal Colony Chak (founded 1890s–1920s in West Punjab) with the deeper pre-1885 ancestral village in Doaba/Majha/Malwa.',
        ],
    },
    'pakistani-kashmiri-muhajir': {
        'title': 'Pakistani, Azad Kashmiri (Mirpur -> UK) & 1947 Muhajir Lineages',
        'overview': (
            'Combines Punjab/KP/Sindh revenue *Muhafiz Khana* archives (*Missal-e-Bandobast*, *Jamabandi*, *Shajra Nasab*), '
            '1947 RL-2 evacuee land registers, *Nikah Nama* marriage contracts, and the massive 1961–66 Mangla Dam displacement '
            'corridor from Mirpur (Azad Kashmir) to UK industrial cities (Bradford, Birmingham, Luton).'
        ),
        'verified_live_cli_tools': [
            'uk-gazette-south-asia --scope pakistani-bengali / naturalisation',
            'ia-south-asian-subgroups --collection-scope punjab-gazetteers / partition-1947',
            'convert-south-asian-calendars --from hijri (and --from vikrami)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'Pakistan NADRA (FRC) & Union Council Vital Registers',
                'status': 'DOCUMENTED',
                'detail': 'NADRA Family Registration Certificates (FRCs) provide modern household linkage (strictly privacy-restricted to applicants/family); Union Councils hold post-1961 Muslim Family Laws Ordinance Nikah Namas & vital registers.',
            },
            {
                'archive': 'Tehsil Muhafiz Khana (Jamabandi / Shajra Nasab) & RL-2 Refugee Register',
                'status': 'DOCUMENTED',
                'detail': 'RL-2 Rehabilitation Land Registers (1958 Act) bridge 1947 Muhajir claimants from East Punjab, UP, Delhi, and Bihar to Pakistan allotments; Board of Revenue & National Archives of Pakistan (Islamabad).',
            },
            {
                'archive': 'Mirpur Mangla Dam Displacement (1961–1966) & UK Voucher Bridge',
                'status': 'DOCUMENTED',
                'detail': 'Over 100,000 Mirpuris were displaced by the Mangla Dam (completed 1967), using compensation vouchers and 1962 Commonwealth Immigrants Act work vouchers to settle in Bradford, Birmingham, Luton, and Rochdale. Check UK Naturalisation indexes (TNA HO 409 / Gazette) + Mirpur sub-district land compensation lists.',
            },
        ],
        'critical_traps': [
            'Chaudhry, Malik, Raja, Syed, Qureshi, Butt, and Dar are titles or biraderis shared across unrelated clans — require Mauza (village) + Tehsil + Biraderi.',
            'Muhajir families in Karachi/Hyderabad Sindh must trace backward through 1947–55 RL-2 claims or Indian UP/Bihar/CP district records.',
        ],
    },
    'bangladeshi-sylheti-lascar': {
        'title': 'Bangladeshi & Bengali Lineages + Sylheti Lascar Maritime Bridge',
        'overview': (
            'Bridges East Bengal / Sylhet / Chittagong families across the 1947 Partition (including the 1947 Sylhet '
            'Referendum moving Sylhet from Assam to East Pakistan) and 1971 Liberation War, with a major early-20th-century '
            'maritime bridge through UK & US Lascar seamen records.'
        ),
        'verified_live_cli_tools': [
            'nara-south-asian-pacific --scope bengali-lascar',
            'uk-gazette-south-asia --scope pakistani-bengali / naturalisation',
            'ia-south-asian-subgroups --collection-scope bengal-sylhet-lascar / partition-1947',
            'convert-south-asian-calendars --from bengali (and --from hijri)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'UK TNA BT 350 & BT 364 (Registrar General of Shipping & Seamen — Lascar & Asiatic Crew)',
                'status': 'DOCUMENTED',
                'detail': 'Holds Continuous Certificate of Discharge / Seamen\'s Pouch (BT 350/BT 364/BT 372) and Crew Agreements for Sylheti, Noakhali, and Chittagong engine-room/saloon Lascars signing on at Calcutta/Bombay and jumping/settling in London, Cardiff, Liverpool, and NYC (see Vivek Bald\'s *Bengali Harlem* NARA RG 36/85 bridge).',
            },
            {
                'archive': 'Bengal Khatian (CS/RS/SA/BRS Land Records) & Bangladesh Union Parishad',
                'status': 'DOCUMENTED',
                'detail': 'Cadastral Survey (CS, ~1888–1940) and Revisional Survey (RS) *Khatian* ledgers at District Record Rooms (and Bangladesh e-Porcha portals) record ancestral *Bari* proprietors across generations.',
            },
            {
                'archive': 'Assam State Archives (pre-1947 Sylhet District)',
                'status': 'DOCUMENTED',
                'detail': 'Before Aug 1947, Sylhet was administered under Assam Province (not Bengal Presidency!) — check Assam gazetteers, tea-garden/revenue indices, and Calcutta shipping offices.',
            },
        ],
        'critical_traps': [
            'Pre-1947 Sylhet civil/administrative history sits in ASSAM records, not only Bengal Presidency!',
            'Bengali Bangabda calendar starts April 14/15 (Pohela Boishakh), so Jan–Apr dates subtract 594 instead of 593.',
        ],
    },
    'sri-lankan-thombos-burgher': {
        'title': 'Sri Lankan (Sinhalese Ge/Vasagama, Tamil Patronymics & Dutch/Portuguese Burgher VOC Thombos)',
        'overview': (
            'Sri Lanka possesses three distinct naming & archival traditions layered across Portuguese (1505–1658), Dutch VOC '
            '(1640–1796), and British Ceylon (1796–1948) regimes.'
        ),
        'verified_live_cli_tools': [
            'delpher-ceylon-malabar --region ceylon-sri-lanka / colombo / galle / jaffna / burgher-voc',
            'uk-gazette-south-asia --scope ceylon',
            'ia-south-asian-subgroups --collection-scope ceylon-burgher-thombos',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'Sri Lanka National Archives (Colombo) — Dutch VOC *Thombos* (Head & Land Registers)',
                'status': 'DOCUMENTED',
                'detail': '18th-century Dutch VOC *Hoofd-thombos* (family/head registers) and *Land-thombos* cover Western, Southern (Galle/Matara), and Jaffna provinces, naming multi-generation Sinhalese, Tamil, and Burgher households with exact village plots. Digitization/catalogs exist in Colombo & Nationaal Archief (The Hague, VOC 1.04.02).',
            },
            {
                'archive': 'Dutch Burgher Union (DBU) Journal & Wolvendaal / Galle DRC Church Books',
                'status': 'DOCUMENTED',
                'detail': 'Multi-decade DBU genealogy volumes trace Dutch/German/Portuguese Burgher families (Anthonisz, Van Dort, Loos, Foenander, De Zilwa); pair with FamilySearch Ceylon Dutch Reformed & Catholic microfilms and KB Delpher.',
            },
            {
                'archive': 'Registrar General\'s Department (Sri Lanka Civil BDM, 1867+)',
                'status': 'DOCUMENTED',
                'detail': 'Compulsory civil registration consolidated in 1867 (Kandyan marriage law separate). Sinhalese records place the *Ge*/*Vasagama* house name first; Tamil records list father\'s given name/initial before the child\'s given name.',
            },
        ],
        'critical_traps': [
            'Sinhalese *Ge* (house) names precede the personal name and can be truncated or dropped in Westernized citations.',
            'Sri Lankan Tamils use father\'s initial + given name (not hereditary surnames): father K. Sivakumar -> son S. Rajendran.',
            'Coastal Sinhalese and Burghers share Portuguese surnames (Perera, Fernando, De Silva) — check religion, *Ge* name, and parish.',
        ],
    },
    'nepali-gurkha-tibetan': {
        'title': 'Nepali / Gurkha Regiments & Tibetan Diaspora Lineages',
        'overview': (
            'Covers Himalayan lineages spanning Nepal (Bikram Sambat solar calendar, *Thar/Gotra*, and British/Indian Gurkha '
            'regimental corridors) and post-1959 Tibetan refugee communities (non-surname personal + house/monastery/region keys).'
        ),
        'verified_live_cli_tools': [
            'uk-gazette-south-asia --scope gurkha',
            'ia-south-asian-subgroups --collection-scope gurkha-regimental / tibetan-nepali',
            'convert-south-asian-calendars --from vikrami (use Nepali Solar BS 1 Baisakh = ~Apr 13/14)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'The Gurkha Museum (Winchester) & UK Ministry of Defence (MoD) / India Army Gurkha Records',
                'status': 'DOCUMENTED',
                'detail': 'Post-1947 Tripartite Agreement split Gurkha regiments: 2nd, 6th, 7th, and 10th Gurkha Rifles transferred to the British Army (Winchester / UK MoD Disclosures for deceased personnel with next-of-kin consent); 1st, 3rd, 4th, 5th, 8th, 9th (plus newly raised 11th) stayed with the Indian Army.',
            },
            {
                'archive': 'Nepal Department of National ID & Civil Registration / Guthi & Land (*Malpot*) Records',
                'status': 'DOCUMENTED',
                'detail': 'Vital dates in Nepal use Bikram Sambat (BS ≈ CE + 57, starting mid-April). Rural lineages rely on VDC/Ward family registers, *Lalpurja* land deeds, and oral *Thar* clan genealogies.',
            },
            {
                'archive': 'Central Tibetan Administration (CTA Dharamsala) Green Book (*Rangzen Lagdeb*) & Indian RC/IC',
                'status': 'DOCUMENTED',
                'detail': 'Post-1959 Tibetan refugees lack hereditary surnames and appear in Indian Foreigners Regional Registration Office (FRRO) Registration Certificates (RC), Tibetan Settlement Office rolls (Bylakuppe, Mundgod, Majnu-ka-Tilla, Darjeeling, Kathmandu), and CTA Dharamsala Green Book records (strictly restricted to authorized family members).',
            },
        ],
        'critical_traps': [
            'Always convert Nepali Bikram Sambat dates carefully across Jan–mid-April (BS - 56) vs. mid-April–Dec (BS - 57).',
            'Tibetan personal names (Tenzin, Dorje, Pema, Dolma) are NOT hereditary surnames — require region (*Cholka-sum*), house name (*Khang-ming*), monastery, and settlement camp.',
        ],
    },
    'parsi-zoroastrian': {
        'title': 'Parsi & Irani Zoroastrian Lineages (Mumbai, Navsari, Surat, Udvada & Yazd/Kerman)',
        'overview': (
            'One of the best-chronicle-documented communities in South Asia via *Parsi Prakash*, Gujarati/Mumbai Fire Temple '
            'registers, and 19th-century Aden/Karachi/Hong Kong/Shanghai/London merchant diasporas.'
        ),
        'verified_live_cli_tools': [
            'ia-south-asian-subgroups --collection-scope parsi-prakash',
            'uk-gazette-south-asia --query "Parsi OR Parsees OR Wadia OR Tata OR Cama OR Irani"',
            'convert-south-asian-calendars --from vikrami (note Gujarati Kartikadi & Parsi Kadmi/Shenshai/Fasli calendar awareness)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': '*Parsi Prakash* (Bomanjee Byramjee Patel, 1888+; Internet Archive digitized volumes)',
                'status': 'VERIFIED (via IA CLI) & DOCUMENTED',
                'detail': 'Comprehensive chronological register of Parsi births, deaths, marriages, Navjotes, endowments, and community events in Bombay, Surat, Navsari, and Bharuch.',
            },
            {
                'archive': 'Bombay Parsi Punchayet (BPP), Navsari Bhagarsath Anjuman & Atash Behram Registers',
                'status': 'DOCUMENTED',
                'detail': 'Fire temple *Navjote* (initiation), marriage (*Ashirwad*), and Doongerwadi/Tower of Silence (*Dokhma*) death registers; plus *Bombay Parsi Directory* and *Zoroastrian Trust Funds of Europe* (London Brookwood Cemetery Parsi section!).',
            },
            {
                'archive': 'Irani Zoroastrian Migration (Yazd & Kerman -> Mumbai/Pune, 19th–20th c.)',
                'status': 'DOCUMENTED',
                'detail': 'Distinguish older Gujarat-settled Parsis from 19th/20th-century Irani Zoroastrian migrants from Yazd, Taft, and Kerman (pair with `persian-azerbaijani-caucasus-jewish-genealogy` for Solar Shamsi dates).',
            },
        ],
        'critical_traps': [
            'Before fixed "-walla" / trade surnames solidified in the mid-1800s, Parsi men used <GivenName> + <FatherName>-ji (e.g., Jamshedji Nusserwanji).',
            'Gujarati Kartikadi Vikrami Samvat starts in Oct/Nov (Kartik), ~6 months after North Indian Chaitradi.',
        ],
    },
    'goan-mangalorean-catholic': {
        'title': 'Goan & Mangalorean Catholic Lineages (Portuguese Parish Books & Comunidade Clans)',
        'overview': (
            'Completely separate from British India Office returns (`IOR/N`)! Goan Catholic records are in Portuguese '
            'and Latin inside Goa Archdiocese parishes and the Directorate of Archives, while Mangalorean Catholics bridge '
            'between 16th–18th c. Goa migrations and South Kanara (British Madras Presidency).'
        ),
        'verified_live_cli_tools': [
            'ia-south-asian-subgroups --collection-scope goan-catholic',
            'uk-gazette-south-asia --query "Goa OR Goan OR Mangalore OR D\'Souza OR Fernandes"',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'Directorate of Archives and Archaeology (Panaji, Goa) & Goa Archdiocese Parish Books',
                'status': 'DOCUMENTED',
                'detail': 'Holds Portuguese *Assentos de Baptismo, Casamento e Óbito* (baptisms, marriages, burials from late 1500s/1600s onward), *Forais* / *Tombo* *Comunidade* (*Gaunkari*) village clan lists, and *Passaportes* to Bombay/East Africa. FamilySearch holds microfilmed Goa Archdiocese sets (`1724–1996`, check local Centre/account access).',
            },
            {
                'archive': 'Mangalorean Catholic *Rosario* / *Milagres* Parish Registers (South Kanara)',
                'status': 'DOCUMENTED',
                'detail': 'Traces families who migrated from Goa to Kanara (1560–1760), endured the 1784–1799 Seringapatam captivity, and returned to South Kanara parishes (Milagres, Rosario, Bantwal, Kallianpur).',
            },
            {
                'archive': 'Goan Diaspora in Bombay (Cavel/Dabul/Bandra), Karachi, Aden & East Africa',
                'status': 'DOCUMENTED',
                'detail': 'Search East African Goan clubs/directories, Karachi St. Patrick\'s Cathedral registers, and Bombay Archdiocese parishes.',
            },
        ],
        'critical_traps': [
            'Never assume two Goan "D\'Souza" or "Fernandes" families are related without matching the exact *Aldeia* (village) and *Comunidade/Vangodd* clan.',
            'British India Office `IOR/N` rarely contains Portuguese Goa parish entries — go to Goa Archdiocese / Panaji Archives / FamilySearch.',
        ],
    },
    'gujarati-east-african-1972': {
        'title': 'Gujarati & Punjabi East African Diaspora + 1972 Ugandan Asian Expulsion Bridge',
        'overview': (
            'Traces multi-hop families from Gujarat (Charotar/Kheda, Kutch, Kathiawar, Surat) and Punjab (Ramgarhia artisans) '
            'to Zanzibar, Kenya, Uganda, and Tanganyika (1880s–1960s), and onward to the UK, Canada, and US after 1967–72 expulsions.'
        ),
        'verified_live_cli_tools': [
            'uk-gazette-south-asia --scope east-african-asian',
            'ia-south-asian-subgroups --query "East Africa OR Uganda OR Kenya OR Zanzibar OR Lohana OR Khoja"',
            'convert-south-asian-calendars --from vikrami (Gujarati Kartikadi VS)',
        ],
        'documented_archives_and_realities': [
            {
                'archive': 'UK National Archives (Kew) — FCO / HO / PREM 1972 Ugandan Asian Expulsion & CUKC Files',
                'status': 'DOCUMENTED',
                'detail': 'Following Idi Amin\'s 4 Aug 1972 90-day expulsion order, ~28,000 UK-passport/CUKC holders were airlifted via the Uganda Resettlement Board (RAF camps like Stradishall, Greenham Common, Gaydon). Check UK TNA FCO 31, HO 289 (Uganda Resettlement Board), and HO 394/409 naturalisation/registration series (respecting UK 100-year privacy closures on living persons!).',
            },
            {
                'archive': 'East African Protectorate / Kenya / Uganda / Zanzibar Immigration & *Jamatkhana* / Samaj Rolls',
                'status': 'DOCUMENTED',
                'detail': '1896–1901 Uganda Railway artisan recruitment (Karachi/Bombay -> Mombasa), *Kenya/Uganda Official Gazettes*, Mombasa/Nairobi/Kampala Indian Association directories, Gujarati *Patidar* (*Gam* marriage circles), and Aga Khan Ismaili *Jamatkhana* / Bohra community archives.',
            },
            {
                'archive': 'Indian Origin Village (*Gam* & *Taluka*) + *Vahivancha Barot* / *Panda Bahi*',
                'status': 'DOCUMENTED',
                'detail': 'Bridge back from East African birth/passport records (which often name the Gujarat town/taluka) to Kheda/Anand, Bhuj/Kutch, Jamnagar, or Surat land records and *Barot* genealogists.',
            },
        ],
        'critical_traps': [
            'Check citizenship status nuance in 1963–72 East Africa: Citizen of the UK and Colonies (CUKC) vs. British Protected Person (BPP) vs. Kenyan/Ugandan citizen vs. stateless.',
            'Respect strict living-privacy rules on 1972 Ugandan Asian resettlement survivors.',
        ],
    },
}


def cmd_route_subgroup(args: argparse.Namespace) -> dict[str, Any]:
    """Return deep primary-archive & diaspora playbook for any of the 8 South Asian subgroups."""
    sg = args.subgroup.strip().lower()
    if sg not in SUBGROUP_PLAYBOOKS:
        raise ValueError(f'Unknown --subgroup {args.subgroup!r}')
    payload = dict(SUBGROUP_PLAYBOOKS[sg])
    payload['subgroup'] = sg
    payload['companion_skill_note'] = (
        'Pair with `indian-south-asian-genealogy` for general FIBIS, IOR/N, Panda Bahi, and Fiji/Suriname indenture passes.'
    )
    return payload


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='south_asian_subgroups_cli.py',
        description='Live & deterministic genealogy toolkit for South Asian subgroups and diaspora corridors.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. uk-gazette-south-asia
    p_gaz = sub.add_parser(
        'uk-gazette-south-asia',
        help='Live Official UK Gazettes (London, Edinburgh, Belfast) for Gurkha, Sikh, Ceylon, Indian Army & naturalisation notices.',
    )
    p_gaz.add_argument('--query', default='', help='Name, regiment, place, or boolean query (optional if --scope is non-all).')
    p_gaz.add_argument('--scope', default='all', choices=list(GAZETTE_SCOPES.keys()), help='South Asian subgroup scope filter.')
    p_gaz.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'])
    p_gaz.add_argument('--start-year', type=int, default=None)
    p_gaz.add_argument('--end-year', type=int, default=None)
    p_gaz.add_argument('--awards-only', action='store_true', help='Query awards-and-accreditation endpoint.')
    p_gaz.add_argument('--raw', action='store_true', help='Send --query verbatim without appending scope terms.')
    p_gaz.add_argument('--limit', type=int, default=10)
    p_gaz.add_argument('--page', type=int, default=1)
    p_gaz.add_argument('--output', default=None)

    # 2. nara-south-asian-pacific
    p_nara = sub.add_parser(
        'nara-south-asian-pacific',
        help='Live NARA Catalog v3 scoped to early US Pacific Coast South Asian & Bengali Lascar records.',
    )
    p_nara.add_argument('--query', default='', help='Person name, ship, or keyword query.')
    p_nara.add_argument('--scope', default='all', choices=list(NARA_SOUTH_ASIA_SCOPES.keys()))
    p_nara.add_argument('--record-group', default=None, help='Optional NARA Record Group number (e.g., 85, 21, 36, 59, 60).')
    p_nara.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p_nara.add_argument('--online-only', action='store_true')
    p_nara.add_argument('--raw', action='store_true')
    p_nara.add_argument('--limit', type=int, default=10)
    p_nara.add_argument('--page', type=int, default=1)
    p_nara.add_argument('--output', default=None)

    # 3. delpher-ceylon-malabar
    p_del = sub.add_parser(
        'delpher-ceylon-malabar',
        help='Live Dutch KB Delpher SRU (DDD_artikel) for Dutch Ceylon Burgher, VOC Colombo/Galle/Jaffna & Malabar.',
    )
    p_del.add_argument('--query', default='', help='Surname, ship, or keyword query (optional when --region is set).')
    p_del.add_argument('--region', default='ceylon-sri-lanka', choices=list(DELPHER_REGIONS.keys()))
    p_del.add_argument('--type', default='all', choices=['all', 'artikel', 'advertentie', 'familiebericht', 'illustratie'])
    p_del.add_argument('--year-min', type=int, default=None, help='Minimum 4-digit year (uses CQL date >= YYYY).')
    p_del.add_argument('--year-max', type=int, default=None, help='Maximum 4-digit year (uses CQL date <= YYYY).')
    p_del.add_argument('--fetch-ocr', type=int, default=0, help='Fetch OCR XML excerpt for up to N hits.')
    p_del.add_argument('--raw', action='store_true')
    p_del.add_argument('--limit', type=int, default=10)
    p_del.add_argument('--output', default=None)

    # 4. ia-south-asian-subgroups
    p_ia = sub.add_parser(
        'ia-south-asian-subgroups',
        help='Live Internet Archive texts (Parsi Prakash, Punjab Gazetteers, Castes & Tribes, Ceylon Thombos, Gurkhas, Goan, Partition).',
    )
    p_ia.add_argument('--query', default='', help='Search terms (optional if --collection-scope is non-all).')
    p_ia.add_argument('--collection-scope', default='all', choices=list(IA_SUBGROUP_SCOPES.keys()))
    p_ia.add_argument('--start-year', type=int, default=None)
    p_ia.add_argument('--end-year', type=int, default=None)
    p_ia.add_argument('--raw', action='store_true')
    p_ia.add_argument('--limit', type=int, default=10)
    p_ia.add_argument('--page', type=int, default=1)
    p_ia.add_argument('--output', default=None)

    # 5. convert-south-asian-calendars
    p_cal = sub.add_parser(
        'convert-south-asian-calendars',
        help='Deterministic converter across Vikrami Samvat, Indian Saka, Nanakshahi, Bengali Bangabda, Hijri, and Gregorian.',
    )
    p_cal.add_argument(
        '--from',
        dest='from_cal',
        required=True,
        choices=['vikrami', 'saka', 'nanakshahi', 'bengali', 'hijri', 'gregorian'],
        help='Source calendar.',
    )
    p_cal.add_argument('--year', type=int, required=True, help='Source year.')
    p_cal.add_argument('--month', type=int, default=None, help='Optional month 1..12 (resolves pre/post-new-year split).')
    p_cal.add_argument('--day', type=int, default=None, help='Optional day 1..31 (exact day conversion for fixed/tabular calendars).')
    p_cal.add_argument('--output', default=None)

    # 6. decode-subgroup-names
    p_dec = sub.add_parser(
        'decode-subgroup-names',
        help='Decode Sikh Gotra/Pind, Pakistani Biraderi, Sylheti, Sri Lankan Ge/Tamil/Burgher, Parsi, Goan, Nepali & Tibetan names.',
    )
    p_dec.add_argument('--name', required=True, help='Personal name, surname, clan, or compound string.')
    p_dec.add_argument(
        '--subgroup',
        default='all',
        choices=[
            'sikh-punjabi',
            'pakistani-muslim',
            'bangladeshi-sylheti',
            'sri-lankan',
            'nepali-gurkha',
            'parsi-zoroastrian',
            'goan-catholic',
            'gujarati-east-african',
            'tibetan',
            'all',
        ],
    )
    p_dec.add_argument('--output', default=None)

    # 7. route-subgroup
    p_rte = sub.add_parser(
        'route-subgroup',
        help='Deep archival & diaspora playbooks for all 8 South Asian subgroups.',
    )
    p_rte.add_argument(
        '--subgroup',
        required=True,
        choices=list(SUBGROUP_PLAYBOOKS.keys()),
    )
    p_rte.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'uk-gazette-south-asia': cmd_uk_gazette_south_asia,
        'nara-south-asian-pacific': cmd_nara_south_asian_pacific,
        'delpher-ceylon-malabar': cmd_delpher_ceylon_malabar,
        'ia-south-asian-subgroups': cmd_ia_south_asian_subgroups,
        'convert-south-asian-calendars': cmd_convert_south_asian_calendars,
        'decode-subgroup-names': cmd_decode_subgroup_names,
        'route-subgroup': cmd_route_subgroup,
    }
    try:
        result = dispatch[args.command](args)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    write_output(result, getattr(args, 'output', None))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
