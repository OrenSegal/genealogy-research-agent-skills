#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Vietnamese, Filipino, Indonesian & Southeast Asian Genealogy.

Live HTTP-200 verified endpoints:
  delpher-indies     Koninklijke Bibliotheek Delpher SRU (jsru.kb.nl: DDD_artikel
                     1815-1960 newspapers scoped to Dutch East Indies / Indonesia —
                     Batavia, Soerabaja, Semarang, Bandoeng, Medan, Makassar —
                     incl. familieberichten & optional :ocr full-text fetch)
  nara-se-asia       US National Archives Catalog (/proxy/v3/records/search) scoped
                     to US Philippine colonial era (1898-1946), Hawaii Sakada,
                     Vietnam/Cambodia/Laos 1975-1995 refugees, & SE Asia military
  ia-se-asia         Internet Archive advancedsearch.php for Spanish Philippine
                     Guias Oficiales, Dutch East Indies Regeringsalmanakken,
                     French Indochina Annuaires, Burmese/Malayan directories &
                     SE Asian refugee histories
  wikidata-se-asia   Wikidata MediaWiki API (wbsearchentities + wbgetentities)
                     resolving historical/colonial <-> modern SE Asian places
                     (Batavia/Jakarta, Saigon/Ho Chi Minh City, Rangoon/Yangon,
                     Buitenzorg/Bogor, Intramuros/Manila, Phnom Penh, Vientiane,
                     Luang Prabang) with coordinates & multilingual names

Deterministic forensic & routing tools:
  decode-se-asian-names  Nov 21, 1849 Filipino Claveria Decree firewall & -co/-ko
                         Hokkien-Filipino compounds; Vietnamese Que quan + Ten dem
                         + Gia Pha analysis; Hmong 18-Clan (Xeem) exogamy & RPA/
                         White/Green/Lao/Thai/French/US spelling expansion;
                         Indonesian/Malay/Javanese/Batak/Balinese/Burmese mononyms,
                         bin/binti, Batak Marga, Javanese/Balinese titles, Ejaan
                         Lama <-> EYD, & Burmese honorifics firewall
  route-se-asian-lineage Deep evidence-first archival playbooks across 6 SE Asian
                         research corridors (VERIFIED vs DOCUMENTED portals,
                         refugee camps, parish books, internment cards & ICRC)

Enforces cross-process 1 req/s fcntl rate limiting (/tmp/se_asian_ratelimit.lock)
on all HTTP calls and outputs structured UTF-8 JSON.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import html as html_lib
import json
import os
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/se_asian_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'SEAsianGenealogyCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)


class RateLimitError(Exception):
    """Raised when an upstream API returns HTTP 429 after retries."""


def rate_limited_get_bytes(
    url: str,
    timeout: int = 25,
    retries: int = 3,
    extra_headers: dict[str, str] | None = None,
) -> bytes:
    """Perform an HTTP GET guarded by a cross-process 1 req/s fcntl lock."""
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

        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'application/json, application/xml, text/xml;q=0.9, */*;q=0.8',
        }
        if extra_headers:
            headers.update(extra_headers)
        req = urllib_request.Request(url, headers=headers)
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib_error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            body = ''
            try:
                body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(e.reason)
            if e.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {body}') from e
            raise RuntimeError(f'HTTP {e.code} from {url}: {body}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {e}') from e
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(
    url: str,
    timeout: int = 25,
    retries: int = 3,
    extra_headers: dict[str, str] | None = None,
) -> dict:
    raw_bytes = rate_limited_get_bytes(
        url, timeout=timeout, retries=retries, extra_headers=extra_headers
    )
    text = raw_bytes.decode('utf-8', errors='replace')
    stripped = text.lstrip().lower()
    if stripped.startswith('<!doctype') or stripped.startswith('<html'):
        raise RuntimeError(f'Endpoint returned HTML instead of JSON for {url}')
    return json.loads(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', str(text), flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    return re.sub(r'\s+', ' ', html_lib.unescape(cleaned)).strip()


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    stripped = ''.join(ch for ch in nfkd if not unicodedata.combining(ch))
    return stripped.replace('Đ', 'D').replace('đ', 'd')


# =============================================================================
# 1. Delpher SRU Dutch East Indies / Indonesia (jsru.kb.nl) — VERIFIED HTTP 200
# =============================================================================
INDIES_CITY_FILTERS = {
    'all-indies': (
        '(Batavia OR Soerabaja OR Semarang OR Bandoeng OR Medan OR Makassar OR '
        'Soerakarta OR Djokjakarta OR Padang OR Palembang OR Buitenzorg OR '
        '"Nederlands-Indië" OR "Nederlandsch-Indië")'
    ),
    'batavia': '(Batavia OR "Bataviaasch Nieuwsblad" OR "Java-Bode" OR Weltevreden OR "Meester Cornelis")',
    'soerabaja': '(Soerabaja OR Surabaya OR "Soerabaijasch Handelsblad" OR "De Indische Courant")',
    'semarang': '(Semarang OR "De Locomotief")',
    'bandoeng': '(Bandoeng OR Bandung OR "De Preanger-bode" OR "Algemeen Indisch Dagblad")',
    'medan': '(Medan OR "Sumatra Post" OR "De Sumatra Post" OR Deli)',
    'makassar': '(Makassar OR Makasser OR Celebes OR Manado OR Menado)',
}


def _format_cql_term(query: str) -> str:
    q = query.strip()
    if not q:
        raise ValueError('Query cannot be empty.')
    if '"' in q or '(' in q or '=' in q or re.search(r'\b(AND|OR|NOT)\b', q):
        return q
    if ' ' in q:
        return f'"{q}"'
    return q


def cmd_delpher_indies(args: argparse.Namespace) -> dict:
    """Query KB Delpher SRU DDD_artikel scoped to Dutch East Indies / Indonesia."""
    cql_parts = [_format_cql_term(args.query)]

    if args.type != 'all':
        cql_parts.append(f'type={args.type}')

    city_expr = INDIES_CITY_FILTERS.get(args.city)
    if city_expr:
        cql_parts.append(city_expr)

    if args.year_min:
        ymin = args.year_min.strip()
        if not re.fullmatch(r'\d{4}', ymin):
            raise ValueError('--year-min must be a 4-digit year YYYY.')
        cql_parts.append(f'date >= {ymin}')
    if args.year_max:
        ymax = args.year_max.strip()
        if not re.fullmatch(r'\d{4}', ymax):
            raise ValueError('--year-max must be a 4-digit year YYYY.')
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
    xml_bytes = rate_limited_get_bytes(url)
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
        entry: dict[str, object] = {
            'date': rd.findtext('dc:date', default='', namespaces=ns),
            'title': rd.findtext('dc:title', default='', namespaces=ns),
            'type': rd.findtext('dc:type', default='', namespaces=ns),
            'publisher': [p.text for p in rd.findall('dc:publisher', ns) if p.text],
            'source': rd.findtext('dc:source', default='', namespaces=ns),
            'issued_span': rd.findtext('dcx:issued', default='', namespaces=ns),
            'identifier': ident,
            'ocr_resolver_url': ocr_url,
            'delpher_url': delpher_url,
        }
        if ocr_fetched < ocr_limit and ocr_url:
            try:
                ocr_bytes = rate_limited_get_bytes(ocr_url)
                ocr_root = ET.fromstring(ocr_bytes)
                ocr_text = ' '.join(t.strip() for t in ocr_root.itertext() if t and t.strip())
                entry['ocr_excerpt'] = re.sub(r'\s+', ' ', ocr_text)[:1500]
                ocr_fetched += 1
            except Exception as exc:
                entry['ocr_error'] = str(exc)
        records.append(entry)

    return {
        'archive': 'Koninklijke Bibliotheek Delpher SRU — Dutch East Indies Press (DDD_artikel)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'cql_query': cql,
        'city_filter': args.city,
        'article_type': args.type,
        'diagnostic': diag_msg or None,
        'total_records': int(total_text) if total_text.isdigit() else len(records),
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 2. NARA Catalog v3 (/proxy/v3/records/search) — VERIFIED HTTP 200
# =============================================================================
NARA_SE_ASIA_RGS = {
    '59': 'General Records of the Department of State (Consular, ODP, Visa & Evacuation Files)',
    '85': 'Records of the Immigration and Naturalization Service (INS Arrivals, Hawaii & Refugees)',
    '94': "Records of the Adjutant General's Office, 1780s-1917 (Philippine-American War)",
    '127': 'Records of the U.S. Marine Corps (Philippines & Vietnam)',
    '242': 'National Archives Collection of Foreign Records Seized (WWII Capture)',
    '338': 'Records of U.S. Army Operational, Tactical, and Support Organizations (WWII-Vietnam)',
    '350': 'Records of the Bureau of Insular Affairs (US Philippine Colonial Era 1898-1946)',
    '395': 'Records of U.S. Army Overseas Operations and Commands, 1898-1942 (Philippines)',
    '407': "Records of the Adjutant General's Office, 1917- (WWII Philippine Scouts/POWs)",
    '472': 'Records of the U.S. Forces in Southeast Asia, 1950-1975 (MACV / Vietnam)',
}

NARA_SCOPE_BOOSTS = {
    'all': '',
    'philippines-colonial': 'Philippines',
    'hawaii-sakada': 'Filipino Hawaii',
    'indochina-refugees': '(Vietnam OR Cambodia OR Laos) (refugee OR evacuation OR Babylift OR "New Life" OR Guam)',
    'us-military-se-asia': '(Philippines OR Vietnam OR Indochina OR Burma OR Indonesia)',
}


def cmd_nara_se_asia(args: argparse.Namespace) -> dict:
    """Query the live NARA Catalog /proxy/v3/records/search endpoint for SE Asia records."""
    params: dict[str, str] = {
        'limit': str(min(max(args.limit, 1), 50)),
        'page': str(max(args.page, 1)),
    }
    if args.naid:
        params['naId_is'] = str(args.naid).strip()
        effective_q = None
    elif args.query:
        base_q = args.query.strip()
        boost = '' if args.raw else NARA_SCOPE_BOOSTS.get(args.scope, '')
        if boost and boost.lower() not in base_q.lower():
            effective_q = f'{base_q} {boost}'
        else:
            effective_q = base_q
        params['q'] = effective_q
    else:
        raise ValueError('Provide either --query or --naid for nara-se-asia.')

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
    for hit in (hits_box.get('hits') or [])[: args.limit]:
        rec = (hit.get('_source') or {}).get('record') or {}
        naid = rec.get('naId')
        dig_objs = rec.get('digitalObjects') or []
        ancestors = [
            {
                'naId': a.get('naId'),
                'title': a.get('title'),
                'level': a.get('levelOfDescription'),
            }
            for a in (rec.get('ancestors') or [])
        ]
        records.append({
            'naId': naid,
            'catalog_url': f'https://catalog.archives.gov/id/{naid}' if naid else None,
            'title': rec.get('title'),
            'level_of_description': rec.get('levelOfDescription'),
            'scope_note': strip_html(rec.get('scopeAndContentNote'))[:600],
            'ancestors': ancestors,
            'digital_objects_count': len(dig_objs),
            'sample_digital_objects': [
                {
                    'objectId': obj.get('objectId'),
                    'filename': obj.get('objectFilename'),
                    'type': obj.get('objectType'),
                    'url': obj.get('objectUrl'),
                }
                for obj in dig_objs[:5]
            ],
        })

    return {
        'archive': 'US National Archives Catalog (/proxy/v3/records/search)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': args.scope,
        'effective_query': effective_q,
        'naid': args.naid,
        'record_group_filter': args.record_group,
        'record_group_note': NARA_SE_ASIA_RGS.get(str(args.record_group or '').strip()),
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 3. Internet Archive SE Asian Directories & Histories — VERIFIED HTTP 200
# =============================================================================
IA_SCOPE_FILTERS = {
    'all': (
        '(Philippines OR Filipinas OR "Nederlandsch-Indië" OR "Dutch East Indies" OR '
        'Java OR Batavia OR Indochine OR Indochina OR Vietnam OR Saigon OR Cambodia OR '
        'Laos OR Hmong OR Burma OR Rangoon OR Malaya OR Singapore OR Straits)'
    ),
    'philippines-spanish-us': (
        '(Filipinas OR Philippines OR Manila OR Luzon OR Visayas OR '
        '"Guia Oficial" OR "Philippine Commission" OR "Blair" OR Intramuros)'
    ),
    'dutch-east-indies': (
        '("Regeringsalmanak" OR "Regeeringsalmanak" OR "Nederlandsch-Indië" OR '
        '"Nederlandsch Indie" OR Batavia OR Soerabaja OR Java OR Sumatra OR '
        '"Dutch East Indies")'
    ),
    'french-indochina': (
        '(Indochine OR Indochina OR Cochinchine OR Tonkin OR Annam OR Saigon OR '
        'Hanoi OR Cambodge OR Laos OR "Annuaire general")'
    ),
    'burma-malaya': (
        '(Burma OR Rangoon OR Yangon OR Mandalay OR Malaya OR "Straits Settlements" OR '
        'Singapore OR Penang OR Malacca)'
    ),
    'refugees-diaspora': (
        '(Hmong OR "boat people" OR refugee OR "Ban Vinai" OR "Khao-I-Dang" OR '
        '"Pulau Bidong" OR Galang OR "Phanat Nikhom" OR Bataan OR Cambodia OR Vietnam)'
    ),
}


def cmd_ia_se_asia(args: argparse.Namespace) -> dict:
    """Query Internet Archive advancedsearch.php for SE Asian almanacs & histories."""
    q_parts = ['mediatype:texts', f'({args.query.strip()})']
    if not args.raw and args.scope in IA_SCOPE_FILTERS:
        q_parts.append(IA_SCOPE_FILTERS[args.scope])

    if args.year_min or args.year_max:
        ymin = (args.year_min or '1600').strip().zfill(4)
        ymax = (args.year_max or str(CURRENT_YEAR)).strip().zfill(4)
        q_parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(q_parts)
    rows = min(max(args.limit, 1), 100)
    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'language', 'subject'],
        'rows': str(rows),
        'page': '1',
        'output': 'json',
    }
    url = 'https://archive.org/advancedsearch.php?' + urllib_parse.urlencode(params, doseq=True)
    raw = rate_limited_get_json(url, timeout=25)
    resp = raw.get('response', {})
    docs = []
    for d in (resp.get('docs') or [])[:args.limit]:
        ident = d.get('identifier', '')
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'date': d.get('date'),
            'creator': d.get('creator'),
            'language': d.get('language'),
            'subject': d.get('subject'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })
    return {
        'archive': 'Internet Archive — Southeast Asian Colonial Almanacs, Gazettes & Histories',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'query': args.query,
        'scope': args.scope,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'results': docs,
    }


# =============================================================================
# 4. Wikidata MediaWiki API (SE Asian Places & Colonial Names) — VERIFIED HTTP 200
# =============================================================================
SE_ASIA_HISTORICAL_PLACE_NOTES: dict[str, dict[str, str]] = {
    'batavia': {
        'modern_name': 'Jakarta, Indonesia',
        'colonial_era': 'Dutch East Indies (VOC 1619–1799; Netherlands East Indies 1816–1949)',
        'note': 'Pre-1949 civil, church, and Delpher press entries use Batavia, Weltevreden, or Meester Cornelis (now Jatinegara).',
    },
    'buitenzorg': {
        'modern_name': 'Bogor, West Java, Indonesia',
        'colonial_era': 'Dutch East Indies (seat of Governor-General)',
        'note': 'Search Delpher & Roosje Roos under "Buitenzorg" prior to 1949.',
    },
    'soerabaja': {
        'modern_name': 'Surabaya, East Java, Indonesia',
        'colonial_era': 'Dutch East Indies (Ejaan Lama spelling: Soerabaja / Soerabaia)',
        'note': 'Major Dutch naval/commercial port; check Soerabaijasch Handelsblad in Delpher.',
    },
    'bandoeng': {
        'modern_name': 'Bandung, West Java, Indonesia',
        'colonial_era': 'Dutch East Indies (Preanger Regencies)',
        'note': 'Ejaan Lama "oe" -> modern "u" shift in 1947/1972.',
    },
    'djokjakarta': {
        'modern_name': 'Yogyakarta, Indonesia',
        'colonial_era': 'Dutch East Indies (Jogjakarta / Djokjakarta / Djokja)',
        'note': 'Check both Dj- and J- prefixes in colonial directories.',
    },
    'saigon': {
        'modern_name': 'Ho Chi Minh City (Thành phố Hồ Chí Minh), Vietnam',
        'colonial_era': 'French Cochinchina (1862–1954) & Republic of Vietnam (1955–1975)',
        'note': 'Separate Chinatown twin city of Chợ Lớn (Cholon) merged in 1931/1956; check French ANOM & Gia Định / Sài Gòn records.',
    },
    'tourane': {
        'modern_name': 'Đà Nẵng (Da Nang), Vietnam',
        'colonial_era': 'French Annam concession (1888–1954)',
        'note': 'French colonial État Civil on ANOM uses "Tourane".',
    },
    'faifo': {
        'modern_name': 'Hội An, Quảng Nam, Vietnam',
        'colonial_era': 'French Indochina / Nguyen port',
        'note': 'Historic Chinese/Japanese/Vietnamese trade port; French records say Faifo.',
    },
    'rangoon': {
        'modern_name': 'Yangon, Myanmar (Burma)',
        'colonial_era': 'British Burma (1852–1948)',
        'note': 'British India Office (IOR) & Burma Gazette files index Rangoon; renamed Yangon in 1989.',
    },
    'moulmein': {
        'modern_name': 'Mawlamyine, Mon State, Myanmar',
        'colonial_era': 'British Tenasserim / Burma',
        'note': 'Early British Burma administrative capital (1826–1852).',
    },
    'intramuros': {
        'modern_name': 'Intramuros, Manila, Philippines',
        'colonial_era': 'Spanish Captaincy General of the Philippines (1571–1898)',
        'note': 'Walled core of Manila; severe WWII February 1945 archive/parish destruction—check Archdiocese of Manila & FamilySearch microfilm copies.',
    },
    'phnom penh': {
        'modern_name': 'Phnom Penh, Cambodia',
        'colonial_era': 'French Protectorate of Cambodia (1863–1953)',
        'note': 'Also spelled Pnom-Penh in early French ANOM files.',
    },
    'vientiane': {
        'modern_name': 'Vientiane (Viangchan), Laos',
        'colonial_era': 'French Protectorate of Laos (1893–1953)',
        'note': 'Check French ANOM and 1975+ Nong Khai / Ban Vinai Thai border crossings.',
    },
    'luang prabang': {
        'modern_name': 'Luang Prabang (Louangphabang), Laos',
        'colonial_era': 'Royal seat under French Protectorate of Laos',
        'note': 'Often spelled Louang-Prabang in French colonial dossiers.',
    },
}


def _extract_wd_claims(claims: dict, prop: str) -> tuple[list[str], list[str]]:
    vals: list[str] = []
    qids: list[str] = []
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
    return vals, qids


def cmd_wikidata_se_asia(args: argparse.Namespace) -> dict:
    """Resolve historical/colonial <-> modern SE Asian places via Wikidata MediaWiki API."""
    query = args.query.strip()
    if not query:
        raise ValueError('--query cannot be empty.')

    search_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': query,
        'language': args.language,
        'type': 'item',
        'limit': str(min(max(args.limit, 1), 15)),
        'format': 'json',
    })
    sdata = rate_limited_get_json(search_url)
    ids = [h['id'] for h in (sdata.get('search') or []) if h.get('id')]

    hist_note = SE_ASIA_HISTORICAL_PLACE_NOTES.get(query.lower())

    if not ids:
        return {
            'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities)',
            'status': 'VERIFIED_HTTP_200',
            'query': query,
            'search_url': search_url,
            'historical_crosswalk_note': hist_note,
            'returned': 0,
            'places': [],
        }

    langs = 'en|id|nl|vi|tl|ms|my|km|lo|fr|es|zh'
    ent_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|descriptions|aliases|claims|sitelinks',
        'languages': langs,
        'format': 'json',
    })
    edata = rate_limited_get_json(ent_url)
    entities = edata.get('entities', {})

    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P17', 'P131', 'P1365', 'P1366', 'P31'):
            _, qlist = _extract_wd_claims(claims, prop)
            ref_qids.update(qlist[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en',
            'format': 'json',
        })
        rdata = rate_limited_get_json(ref_url)
        for rqid, rent in rdata.get('entities', {}).items():
            lbl = rent.get('labels', {}).get('en', {}).get('value')
            if lbl:
                ref_labels[rqid] = lbl

    places = []
    for qid in ids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})

        coords = None
        for c in claims.get('P625', []):
            dv = c.get('mainsnak', {}).get('datavalue', {}).get('value')
            if isinstance(dv, dict) and 'latitude' in dv and 'longitude' in dv:
                coords = {
                    'latitude': dv['latitude'],
                    'longitude': dv['longitude'],
                }
                break

        official_names = []
        for c in claims.get('P1448', []):
            dv = c.get('mainsnak', {}).get('datavalue', {}).get('value')
            if isinstance(dv, dict) and dv.get('text'):
                official_names.append({
                    'text': dv.get('text'),
                    'language': dv.get('language'),
                })

        labels = {
            lang: obj.get('value')
            for lang, obj in (ent.get('labels') or {}).items()
            if obj.get('value')
        }
        aliases = {
            lang: [a.get('value') for a in alist if a.get('value')]
            for lang, alist in (ent.get('aliases') or {}).items()
            if alist
        }

        _, p17_q = _extract_wd_claims(claims, 'P17')
        _, p131_q = _extract_wd_claims(claims, 'P131')
        _, p1365_q = _extract_wd_claims(claims, 'P1365')
        _, p1366_q = _extract_wd_claims(claims, 'P1366')
        _, p31_q = _extract_wd_claims(claims, 'P31')
        inception, _ = _extract_wd_claims(claims, 'P571')
        dissolved, _ = _extract_wd_claims(claims, 'P576')
        geonames, _ = _extract_wd_claims(claims, 'P1566')

        enwiki = ent.get('sitelinks', {}).get('enwiki', {}).get('title')
        places.append({
            'qid': qid,
            'label_en': labels.get('en'),
            'description': ent.get('descriptions', {}).get('en', {}).get('value'),
            'instance_of': [ref_labels.get(q, q) for q in p31_q[:5]],
            'coordinates': coords,
            'countries_P17': [ref_labels.get(q, q) for q in p17_q],
            'located_in_P131': [ref_labels.get(q, q) for q in p131_q],
            'official_names_P1448': official_names[:12],
            'multilingual_labels': labels,
            'aliases': aliases,
            'replaces_P1365': [ref_labels.get(q, q) for q in p1365_q],
            'replaced_by_P1366': [ref_labels.get(q, q) for q in p1366_q],
            'inception_P571': inception,
            'dissolved_P576': dissolved,
            'geonames_id_P1566': geonames,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'enwiki_url': (
                'https://en.wikipedia.org/wiki/' + urllib_parse.quote(enwiki.replace(' ', '_'))
            ) if enwiki else None,
        })

    return {
        'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities)',
        'status': 'VERIFIED_HTTP_200',
        'query': query,
        'search_url': search_url,
        'entity_url': ent_url,
        'historical_crosswalk_note': hist_note,
        'returned': len(places),
        'places': places,
    }


# =============================================================================
# 5. Deterministic: SE Asian Name & Surname Forensics (decode-se-asian-names)
# =============================================================================
FILIPINO_COMMON_CLAVERIA_EXEMPT = {
    'cruz', 'dela cruz', 'de la cruz', 'santos', 'los santos', 'de los santos',
    'reyes', 'bautista', 'garcia', 'mendoza', 'ramos', 'aquino', 'villanueva',
    'torres', 'flores', 'rivera', 'gonzales', 'gonzalez', 'castillo', 'lopez',
    'perez', 'sanchez', 'ramirez', 'rosario', 'del rosario', 'evangelista',
    'castro', 'fernandez', 'morales', 'navarro', 'soriano', 'pascual',
    'mercado', 'santiago', 'tolentino', 'valdez', 'diaz', 'domingo',
    'hernandez', 'jimenez', 'ocampo', 'salazar', 'marquez', 'ferrera',
}

FILIPINO_CHINESE_COMPOUNDS = {
    'cojuangco', 'yuchengco', 'tanco', 'limjap', 'gokongwei', 'licauco',
    'sychangco', 'ongpin', 'pempengco', 'teehankee', 'syquia', 'tuason',
    'locsin', 'cuaycong', 'conjuangco', 'chanco', 'limcaoco', 'lopa',
    'dy', 'sy', 'uy', 'lim', 'tan', 'ong', 'go', 'co', 'chua', 'yap', 'ang',
    'yu', 'lao', 'ngo', 'lee', 'tee', 'wee', 'sio', 'kho',
}

VIETNAMESE_SURNAMES: dict[str, dict[str, object]] = {
    'nguyen': {
        'vietnamese': 'Nguyễn',
        'approx_share': '~38-40% of Vietnam',
        'variants': ['Nguyễn', 'Nguyen', 'Ngô (distinct!)'],
        'note': 'Over a third of ethnic Vietnamese share Nguyễn; surname-only searches are useless without Quê quán (ancestral village) + middle name (Tên đệm) + Gia Phả.',
    },
    'tran': {
        'vietnamese': 'Trần',
        'approx_share': '~11%',
        'variants': ['Trần', 'Tran'],
        'note': '2nd most common Vietnamese surname; check branch middle name & village.',
    },
    'le': {
        'vietnamese': 'Lê',
        'approx_share': '~9-10%',
        'variants': ['Lê', 'Le'],
        'note': '3rd most common surname; distinct from Lý (Li) and Lữ.',
    },
    'pham': {
        'vietnamese': 'Phạm',
        'approx_share': '~7%',
        'variants': ['Phạm', 'Pham'],
        'note': '4th most common; verify ancestral commune and clan branch.',
    },
    'hoang': {
        'vietnamese': 'Hoàng / Huỳnh',
        'approx_share': '~5%',
        'variants': ['Hoàng', 'Hoang', 'Huỳnh', 'Huynh'],
        'note': 'NAMING TABOO SHIFT: In Central/Southern Vietnam, Hoàng shifted to Huỳnh due to Nguyễn Lord Nguyễn Hoàng naming taboo (kỵ húy)! Search BOTH Hoàng and Huỳnh.',
    },
    'huynh': {
        'vietnamese': 'Huỳnh (Southern/Central taboo variant of Hoàng)',
        'approx_share': '~5% (with Hoàng)',
        'variants': ['Huỳnh', 'Huynh', 'Hoàng', 'Hoang'],
        'note': 'NAMING TABOO SHIFT: Huỳnh and Hoàng share the same Hán-Nôm root (黃); Northern branches use Hoàng while Southern branches use Huỳnh.',
    },
    'phan': {
        'vietnamese': 'Phan',
        'approx_share': '~4.5%',
        'variants': ['Phan', 'Phạm (distinct!)'],
        'note': 'Distinct from Phạm (范) vs Phan (潘).',
    },
    'vu': {
        'vietnamese': 'Vũ / Võ',
        'approx_share': '~3.9%',
        'variants': ['Vũ', 'Vu', 'Võ', 'Vo'],
        'note': 'REGIONAL SHIFT: Vũ (Northern Vietnam) and Võ (Central/Southern Vietnam) are the exact same character (武)! Search both.',
    },
    'vo': {
        'vietnamese': 'Võ / Vũ',
        'approx_share': '~3.9%',
        'variants': ['Võ', 'Vo', 'Vũ', 'Vu'],
        'note': 'REGIONAL SHIFT: Võ (South/Central) = Vũ (North), same Hán-Nôm character (武).',
    },
    'dang': {
        'vietnamese': 'Đặng',
        'approx_share': '~2.1%',
        'variants': ['Đặng', 'Dang'],
        'note': 'Check ancestral village and generation middle names.',
    },
    'bui': {
        'vietnamese': 'Bùi',
        'approx_share': '~2%',
        'variants': ['Bùi', 'Bui'],
        'note': 'Check northern Red River Delta vs southern migrants.',
    },
    'do': {
        'vietnamese': 'Đỗ',
        'approx_share': '~1.4%',
        'variants': ['Đỗ', 'Do', 'Đoàn (distinct!)'],
        'note': 'Watch diacritic collisions in US records: Đỗ vs Đô vs Đồ.',
    },
    'ho': {
        'vietnamese': 'Hồ',
        'approx_share': '~1.3%',
        'variants': ['Hồ', 'Ho'],
        'note': 'Common in Nghệ An / Hà Tĩnh and southern migrations.',
    },
    'ngo': {
        'vietnamese': 'Ngô',
        'approx_share': '~1.3%',
        'variants': ['Ngô', 'Ngo'],
        'note': 'Distinct from Nguyễn; Hán-Việt 吳.',
    },
    'duong': {
        'vietnamese': 'Dương',
        'approx_share': '~1%',
        'variants': ['Dương', 'Duong'],
        'note': 'Check southern/northern origin.',
    },
    'ly': {
        'vietnamese': 'Lý',
        'approx_share': '~0.5%',
        'variants': ['Lý', 'Ly'],
        'note': 'Often shares Sino-Vietnamese roots with Hoa/Chinese-Vietnamese Li/Lee.',
    },
}

# Complete 18 Hmong Clans (Xeem) across RPA White/Green, Thai, Lao, French, Vietnamese & US English
HMONG_18_CLANS: list[dict[str, object]] = [
    {'clan': 'Vang', 'rpa_white': 'Vaj', 'rpa_green': 'Vaaj', 'variants': ['Vang', 'Vaj', 'Vaaj', 'Wang', 'Vàng', 'Wa']},
    {'clan': 'Xiong', 'rpa_white': 'Xyooj', 'rpa_green': 'Xyooj', 'variants': ['Xiong', 'Xyooj', 'Siong', 'Syong', 'Shong', 'Giàng', 'Seung']},
    {'clan': 'Yang', 'rpa_white': 'Yaj', 'rpa_green': 'Yaaj', 'variants': ['Yang', 'Yaj', 'Yaaj', 'Ya', 'Yong', 'Dương', 'Yangx']},
    {'clan': 'Lee / Ly', 'rpa_white': 'Lis', 'rpa_green': 'Lis', 'variants': ['Lee', 'Lis', 'Ly', 'Li', 'Lý', 'Lea']},
    {'clan': 'Her', 'rpa_white': 'Hawj', 'rpa_green': 'Hawj', 'variants': ['Her', 'Hawj', 'Heu', 'Herr', 'Hơ', 'Hoe', 'Hur']},
    {'clan': 'Moua', 'rpa_white': 'Muas', 'rpa_green': 'Muas', 'variants': ['Moua', 'Muas', 'Mua', 'Mùa', 'Moa']},
    {'clan': 'Vue', 'rpa_white': 'Vwj', 'rpa_green': 'Vwj', 'variants': ['Vue', 'Vwj', 'Vu', 'Vừ', 'Veu', 'Vew']},
    {'clan': 'Thao', 'rpa_white': 'Thoj', 'rpa_green': 'Thoj', 'variants': ['Thao', 'Thoj', 'Thor', 'Thào', 'Tao', 'Thow']},
    {'clan': 'Khang', 'rpa_white': 'Khab', 'rpa_green': 'Khaab', 'variants': ['Khang', 'Khab', 'Khaab', 'Kha', 'Khàng', 'Kang']},
    {'clan': 'Lor', 'rpa_white': 'Lauj', 'rpa_green': 'Lauj', 'variants': ['Lor', 'Lauj', 'Lo', 'Lao', 'Lò', 'Law']},
    {'clan': 'Cha / Chang', 'rpa_white': 'Tsab', 'rpa_green': 'Tsaab', 'variants': ['Cha', 'Tsab', 'Tsaab', 'Chang', 'Chaw', 'Tcha', 'Cháng']},
    {'clan': 'Chue', 'rpa_white': 'Tswb', 'rpa_green': 'Tswb', 'variants': ['Chue', 'Tswb', 'Chu', 'Chù', 'Cheu', 'Tcheu']},
    {'clan': 'Fang', 'rpa_white': 'Faj', 'rpa_green': 'Faaj', 'variants': ['Fang', 'Faj', 'Faaj', 'Fa', 'Phàng', 'Phang']},
    {'clan': 'Hang', 'rpa_white': 'Ham', 'rpa_green': 'Haam', 'variants': ['Hang', 'Ham', 'Haam', 'Hàng', 'Ha']},
    {'clan': 'Kong', 'rpa_white': 'Koo', 'rpa_green': 'Koo', 'variants': ['Kong', 'Koo', 'Kou', 'Khổng', 'Ko']},
    {'clan': 'Kue', 'rpa_white': 'Kwm', 'rpa_green': 'Kwm', 'variants': ['Kue', 'Kwm', 'Ku', 'Cư', 'Keu', 'Kou']},
    {'clan': 'Pha', 'rpa_white': 'Phab', 'rpa_green': 'Phaab', 'variants': ['Pha', 'Phab', 'Phaab', 'Phang', 'Phà', 'Phaa']},
    {'clan': 'Cheng', 'rpa_white': 'Tsheej', 'rpa_green': 'Tsheej', 'variants': ['Cheng', 'Tsheej', 'Ching', 'Chếnh', 'Tseng']},
]

BATAK_MARGAS = {
    'siregar', 'nasution', 'lubis', 'harahap', 'simanjuntak', 'hutabarat',
    'siahaan', 'panjaitan', 'sitompul', 'tampubolon', 'pohan', 'ritonga',
    'hasibuan', 'simbolon', 'nainggolan', 'purba', 'ginting', 'tarigan',
    'sembiring', 'karo-karo', 'perangin-angin', 'sinaga', 'manurung',
    'sihombing', 'hutapea', 'pardede', 'pasribu', 'pasaribu', 'sagala',
    'sitorus', 'marpaung', 'silalahi', 'napitupulu', 'pane', 'rambe',
}

JAVANESE_TITLES = {'raden', 'rm', 'ra', 'mas', 'ki', 'kyai', 'kanjeng', 'bagus', 'gusti', 'pangeran'}
BALINESE_BIRTH_ORDER = {
    'wayan': '1st-born (commoner/general; also Putu / Gede / Iluh)',
    'putu': '1st-born (often noble/middle; also Wayan / Gede)',
    'gede': '1st-born male',
    'made': '2nd-born (also Kadek / Nengah)',
    'kadek': '2nd-born (also Made / Nengah)',
    'nengah': '2nd-born',
    'nyoman': '3rd-born (also Komang)',
    'komang': '3rd-born (also Nyoman)',
    'ketut': '4th-born (cycles back to Wayan/Putu for 5th!)',
}
BALINESE_CASTE_MARKERS = {
    'ida': 'Brahmana caste prefix (Ida Bagus / Ida Ayu) — NOT a surname',
    'anak': 'Kshatriya prefix (Anak Agung) — NOT a surname',
    'agung': 'Kshatriya title element (Anak Agung / Gusti Agung) — NOT a surname',
    'cokorda': 'Kshatriya royal title — NOT a surname',
    'dewa': 'Kshatriya title (Dewa / Desak) — NOT a surname',
    'gusti': 'Wesya title (I Gusti / Gusti Ayu) — NOT a surname',
    'ni': 'Balinese female gender marker (Ni) — NOT a given name or surname',
    'i': 'Balinese male gender marker (I) — NOT an initial or surname',
}
BURMESE_HONORIFICS = {
    'u': 'Elder/respected male honorific ("Mr." / "Uncle") — NEVER a surname!',
    'daw': 'Adult/respected female honorific ("Mrs./Ms./Aunt") — NEVER a surname!',
    'ko': 'Peer/older brother male honorific — NEVER a surname!',
    'ma': 'Sister/younger woman honorific — NEVER a surname!',
    'maung': 'Younger brother / young male honorific — NEVER a surname!',
    'mg': 'Abbreviation of Maung (young male honorific) — NEVER a surname!',
    'bo': 'Military officer title ("Leader/Captain") — NEVER a surname!',
    'saya': 'Teacher/master honorific — NEVER a surname!',
    'sayadaw': 'Senior Buddhist monk honorific — NEVER a surname!',
    'thakin': 'Colonial-era nationalist honorific ("Master") — NEVER a surname!',
    'saw': 'Sgaw Karen male prefix (NOT a surname)',
    'naw': 'Sgaw Karen female prefix (NOT a surname)',
    'mahn': 'Pwo Karen male prefix (NOT a surname)',
    'nang': 'Shan female prefix (NOT a surname)',
    'sai': 'Shan male prefix (NOT a surname)',
    'khun': 'Shan/Pa-O noble male prefix (NOT a surname)',
    'salai': 'Chin male prefix (NOT a surname)',
    'mai': 'Chin female prefix (NOT a surname)',
}
TIONGHOA_ASSIMILATION_HINTS = {
    'salim': 'Common 1966 Indonesian assimilation of Hokkien Lim (林)',
    'halim': 'Common 1966 Indonesian assimilation of Hokkien Lim (林)',
    'limanto': 'Common 1966 Indonesian assimilation of Hokkien Lim (林)',
    'widjaja': 'Common 1966 Indonesian assimilation of Hokkien Oei / Huang (黃) or Wee',
    'wijaya': 'Common 1966 Indonesian assimilation of Hokkien Oei / Huang (黃)',
    'tanoto': 'Common 1966 Indonesian assimilation of Hokkien Tan / Chen (陳)',
    'tanjaya': 'Common 1966 Indonesian assimilation of Hokkien Tan / Chen (陳)',
    'tanuwijaya': 'Common 1966 Indonesian assimilation of Hokkien Tan (陳)',
    'soeryadjaya': 'Common 1966 Indonesian assimilation of Hokkien Tjia / Xie (謝)',
    'hartono': 'Common 1966 Indonesian assimilation of Hokkien Oei (黃) or Tjioe',
    'ciputra': 'Common 1966 Indonesian assimilation of Hokkien Tjie (徐)',
    'santoso': 'Frequently adopted 1966 Indonesian surname (note: also common Javanese mononym/name)',
    'susanto': 'Frequently adopted 1966 Indonesian surname (also Javanese given name)',
}


def _ejaan_lama_variants(token: str) -> list[str]:
    """Generate Ejaan Lama (pre-1947/1972) <-> Ejaan Baru (EYD) Indonesian/Malay variants."""
    variants = {token}
    low = token.lower()
    # Lama -> Baru
    baru = low.replace('oe', 'u').replace('dj', 'j').replace('tj', 'c').replace('nj', 'ny').replace('sj', 'sy').replace('ch', 'kh')
    if baru != low:
        variants.add(baru.title())
    # If 'j' appears before vowel in older Dutch texts, might be 'y' (Soerabaja <-> Surabaya)
    if 'j' in low and 'dj' not in low and 'tj' not in low:
        variants.add(low.replace('j', 'y').title())
    # Baru -> Lama
    lama = low
    lama = re.sub(r'(?<![aeiou])u', 'oe', lama) if 'u' in lama else lama
    lama = lama.replace('u', 'oe')
    lama = re.sub(r'(?<![dt])j', 'dj', lama)
    lama = lama.replace('c', 'tj').replace('ny', 'nj').replace('sy', 'sj')
    if lama != low:
        variants.add(lama.title())
    if 'y' in low and 'ny' not in low and 'sy' not in low:
        variants.add(low.replace('y', 'j').title())
    return sorted(variants)


def _analyze_filipino(raw: str, plain: str) -> dict:
    low = plain.lower().strip()
    is_claveria_exempt = low in FILIPINO_COMMON_CLAVERIA_EXEMPT
    is_hokkien_compound = low in FILIPINO_CHINESE_COMPOUNDS or (
        len(low) >= 5 and low.endswith(('co', 'ko')) and low not in ('blanco', 'franco', 'velasco', 'pacheco', 'orozco')
    )
    first_letter = re.sub(r'[^a-z]', '', low)[:1].upper() or '?'

    alerts = []
    if is_claveria_exempt:
        alerts.append(
            f'HIGH-COLLISION NON-MONOPHYLETIC SURNAME ({raw}): Exempt/ultra-common religious or '
            'Spanish surname widely adopted across unrelated Luzon/Visayas families in 1849. '
            'Does NOT prove Spanish ancestry, and matching surnames across towns do NOT prove kinship!'
        )
    else:
        alerts.append(
            f'CLAVERÍA GEOGRAPHIC SIGNAL ({raw}): On Nov 21, 1849, Governor-General Narciso Clavería '
            f'distributed alphabetical pages of the Catálogo Alfabético de Apellidos town-by-town. '
            f'If "{raw}" is a rare/distinctive Catálogo word, clustering around initial letter "{first_letter}" '
            'can help pinpoint a single 1849 municipality in Luzon or the Visayas!'
        )

    if is_hokkien_compound:
        alerts.append(
            f'FILIPINO-CHINESE / MESTIZO DE SANGLEY SIGNAL ({raw}): Matches Hokkien clan surname or '
            'the Philippine Hokkien "-co/-ko" honorific compound pattern (e.g., Cojuangco, Yuchengco, '
            'Ongpin). Check Gremio de Mestizos / Sangley Catholic parish registers and Chinese cemetery/clan halls!'
        )

    return {
        'group': 'filipino',
        'claveria_decree_date': '1849-11-21',
        'is_high_collision_claveria_exempt': is_claveria_exempt,
        'hokkien_sangley_signal': is_hokkien_compound,
        'alerts': alerts,
        'pre_1850_firewall': (
            'CRITICAL: Prior to 1850, indigenous Filipino families frequently used single saint names '
            '(e.g., Juan dela Cruz, Maria de los Santos) or native Tagalog/Visayan/Ilocano names that '
            'changed between generations. Expect an abrupt surname break between 1849 and 1852!'
        ),
        'primary_search_strategy': [
            'Search FamilySearch Philippines Catholic Parish Registers (bautismos/matrimonios/defunciones) — marriages often name ALL FOUR grandparents!',
            'Check National Archives of the Philippines (Vecindarios, Padrones, Protocolos) for 1849–1898 municipal lists.',
            'For 1906–1946 emigrants, pull Hawaii Sugar Planters’ Association (HSPA) Sakada cards & Honolulu passenger arrivals.',
        ],
    }


def _analyze_vietnamese(raw: str, plain: str) -> dict:
    tokens = [t for t in re.split(r'\s+', plain.strip()) if t]
    first_tok = tokens[0].lower() if tokens else ''
    last_tok = tokens[-1].lower() if tokens else ''

    matched_key = None
    for cand in (first_tok, last_tok):
        if cand in VIETNAMESE_SURNAMES:
            matched_key = cand
            break

    entry = VIETNAMESE_SURNAMES.get(matched_key) if matched_key else None
    has_thi = any(t.lower() == 'thi' for t in tokens)
    has_van = any(t.lower() == 'van' for t in tokens)

    alerts = [
        'VIETNAMESE NAME ORDER: Traditional order is [Family Surname (Họ)] + [Middle Name (Tên đệm)] + '
        '[Given Name (Tên gọi)]. Western immigration/census forms frequently flip this to Given + Surname '
        'or misfile the Given Name as the Surname!'
    ]
    if entry:
        alerts.append(f"{entry['vietnamese']} ({entry['approx_share']}): {entry['note']}")
    if has_thi:
        alerts.append('Detected "Thị" (female middle-name marker); drop "Thị" when indexing clan lines and recover her natal family surname.')
    if has_van:
        alerts.append('Detected "Văn" (common male middle-name marker); check whether a specific branch middle name (e.g., Đình, Công, Hữu, Ngọc) was used in Gia Phả.')

    return {
        'group': 'vietnamese',
        'matched_surname': entry,
        'mandatory_three_anchors': [
            '1. Exact Quê quán (ancestral village / Xã / Huyện / Tỉnh) — indispensable for Nguyễn (~40%), Trần (~11%), Lê (~9%).',
            '2. Exact Tên đệm (middle/generation name) and full Quốc ngữ diacritics.',
            '3. Gia Phả (family chronicle book) held by the eldest patrilineal branch (trưởng tộc) or ancestral temple (Nhà thờ họ).',
        ],
        'search_variants': entry['variants'] if entry else [raw, plain],
        'alerts': alerts,
    }


def _analyze_hmong(raw: str, plain: str) -> dict:
    tokens = [t for t in re.split(r'[\s/\-]+', plain.strip()) if t]
    matched_clans = []
    for clan in HMONG_18_CLANS:
        var_lows = {strip_accents(v).lower() for v in clan['variants']}  # type: ignore[arg-type]
        if any(tok.lower() in var_lows for tok in tokens) or plain.lower() in var_lows:
            matched_clans.append(clan)

    alerts = [
        'STRICT CLAN EXOGAMY (Txwv sib yuav koom xeem): Traditional Hmong marriage strictly prohibits '
        'marrying within the same Xeem (clan). A husband and wife NEVER share the same natal clan!',
        'WOMAN’S CLAN TRAP: On US/Western civil records, married Hmong women often appear under their '
        'husband’s surname, whereas Hmong ritual/funeral records and camp intakes retain her NATAL Xeem.',
        'RPA TONE LETTERS: In Romanized Popular Alphabet (RPA), final -b, -j, -v, -s, -g, -m, -d are '
        'TONE MARKERS (e.g., Xyooj = Xiong, Vaaj = Vang, Muas = Moua), not pronounced consonants!',
    ]
    return {
        'group': 'hmong',
        'matched_clans': matched_clans,
        'all_18_clans_count': len(HMONG_18_CLANS),
        'alerts': alerts,
        'search_variants': sorted({v for c in matched_clans for v in c['variants']}) if matched_clans else [raw, plain],  # type: ignore[attr-defined]
    }


def _analyze_indonesian_malay(raw: str, plain: str) -> dict:
    tokens = [t for t in re.split(r'\s+', plain.strip()) if t]
    low_tokens = [t.lower() for t in tokens]
    alerts = []
    classifications = []

    if len(tokens) == 1 and low_tokens[0] not in BATAK_MARGAS and low_tokens[0] not in TIONGHOA_ASSIMILATION_HINTS:
        classifications.append('Possible Mononym (Javanese / Sundanese / Madurese / Balinese single-name pattern)')
        alerts.append(
            'MONONYM WARNING: Many Javanese, Sundanese, and Balinese people carry a SINGLE name with NO '
            'hereditary surname! Western portals often fill "FNU/LNU" or duplicate the name ("Sukarno Sukarno"), '
            'or children take their father’s personal name as a surname in diaspora.'
        )

    if 'bin' in low_tokens or 'binti' in low_tokens or 'bte' in low_tokens:
        classifications.append('Malay / Muslim Patronymic (bin = son of / binti = daughter of)')
        alerts.append(
            'PATRONYMIC SHIFT: Everything after "bin" / "binti" / "bte" is the FATHER’S given name, NOT a '
            'hereditary family surname — it changes every generation!'
        )

    marga_hits = [t for t in low_tokens if t in BATAK_MARGAS]
    if marga_hits:
        classifications.append(f'Batak Marga patrilineal clan ({", ".join(marga_hits).title()})')
        alerts.append(
            'BATAK MARGA & TAROMBO: Unlike Javanese mononyms, Batak Margas (Siregar, Nasution, Lubis, '
            'Simanjuntak, etc.) are true hereditary patrilineal clans with strict exogamy and oral/written '
            'Tarombo pedigrees tracing 10–20+ generations!'
        )

    jav_hits = [t for t in low_tokens if t in JAVANESE_TITLES]
    if jav_hits:
        classifications.append(f'Javanese honorific/noble title ({", ".join(jav_hits)})')
        alerts.append('TITLE WARNING: Raden / Mas / Ki / Kyai are Javanese status titles, NOT surnames.')

    bal_birth = {t: BALINESE_BIRTH_ORDER[t] for t in low_tokens if t in BALINESE_BIRTH_ORDER}
    bal_caste = {t: BALINESE_CASTE_MARKERS[t] for t in low_tokens if t in BALINESE_CASTE_MARKERS}
    if bal_birth or bal_caste:
        classifications.append('Balinese birth-order / caste naming system (no Western surname)')
        if bal_birth:
            alerts.append(f'Balinese birth-order tokens: {bal_birth}')
        if bal_caste:
            alerts.append(f'Balinese caste/gender prefixes: {bal_caste}')

    tionghoa_hits = {t: TIONGHOA_ASSIMILATION_HINTS[t] for t in low_tokens if t in TIONGHOA_ASSIMILATION_HINTS}
    if tionghoa_hits:
        classifications.append('Indonesian-Chinese (Tionghoa) 1966 assimilated surname pattern')
        alerts.append(f'1966 Assimilation Hints (Cabinet Presidium 127/U/Kep/12/1966): {tionghoa_hits}')

    ejaan_variants = sorted({v for tok in tokens for v in _ejaan_lama_variants(tok)})
    if any(v.lower() != tok.lower() for v in ejaan_variants for tok in tokens):
        alerts.append(
            'EJAAN LAMA <-> EYD SPELLING SHIFT: Dutch-era Indonesian/Malay texts (pre-1947/1972) wrote '
            '"oe" for "u", "dj" for "j", "tj" for "c", and "j" for "y". Search Delpher & Roosje Roos with '
            'Ejaan Lama spellings!'
        )

    return {
        'group': 'indonesian-malay',
        'classifications': classifications or ['Indonesian / Malay name (verify mononym vs patronymic vs regional fam/marga)'],
        'ejaan_lama_eyd_variants': ejaan_variants,
        'alerts': alerts,
    }


def _analyze_cambodian_lao_burmese(raw: str, plain: str) -> dict:
    tokens = [t for t in re.split(r'\s+', plain.strip()) if t]
    low_tokens = [t.lower() for t in tokens]

    burmese_hits = {t: BURMESE_HONORIFICS[t] for t in low_tokens if t in BURMESE_HONORIFICS}
    alerts = []
    if burmese_hits:
        alerts.append(
            f'BURMESE HONORIFIC FIREWALL: Detected {burmese_hits}. Myanmar/Burma has NO traditional '
            'hereditary surnames! Do NOT index "U Thant" under surname "Thant" as a family line or treat '
            '"U/Daw/Ko/Ma/Maung/Saw/Naw" as part of a hereditary surname.'
        )
    else:
        alerts.append(
            'BURMESE / CAMBODIAN / LAO NAMING RULES: '
            '(1) Burmese: No traditional hereditary surnames; U/Daw/Ko/Ma/Maung are age/gender honorifics. '
            '(2) Cambodian (Khmer): Fixed surnames mandated in 1910 (order: Surname + Given Name); 1975–79 '
            'Khmer Rouge genocide destroyed civil books and forced survival aliases. '
            '(3) Lao: Fixed surnames mandated by 1943 ordinance (later in rural areas); Chao/Thao/Nang are titles/prefixes, not surnames.'
        )

    return {
        'group': 'cambodian-lao-burmese',
        'burmese_honorifics_detected': burmese_hits,
        'stripped_personal_tokens': [t for t in tokens if t.lower() not in BURMESE_HONORIFICS],
        'alerts': alerts,
    }


def cmd_decode_se_asian_names(args: argparse.Namespace) -> dict:
    """Decode Filipino, Vietnamese, Hmong, Indonesian/Malay, or Burmese/Khmer/Lao names."""
    raw = args.surname.strip()
    if not raw:
        raise ValueError('--surname cannot be empty.')
    full_input = f'{args.given_name.strip()} {raw}'.strip() if args.given_name else raw
    plain = strip_accents(full_input)

    groups_to_run = (
        ['filipino', 'vietnamese', 'hmong', 'indonesian-malay', 'cambodian-lao-burmese']
        if args.group == 'all'
        else [args.group]
    )

    analyses = {}
    if 'filipino' in groups_to_run:
        analyses['filipino'] = _analyze_filipino(full_input, plain)
    if 'vietnamese' in groups_to_run:
        analyses['vietnamese'] = _analyze_vietnamese(full_input, plain)
    if 'hmong' in groups_to_run:
        analyses['hmong'] = _analyze_hmong(full_input, plain)
    if 'indonesian-malay' in groups_to_run:
        analyses['indonesian-malay'] = _analyze_indonesian_malay(full_input, plain)
    if 'cambodian-lao-burmese' in groups_to_run:
        analyses['cambodian-lao-burmese'] = _analyze_cambodian_lao_burmese(full_input, plain)

    # Heuristic primary-match suggestions when --group all
    likely = []
    low = plain.lower()
    toks = [t.lower() for t in re.split(r'[\s/\-]+', low) if t]
    viet_diacritics = set('ăâđêôơưĂÂĐÊÔƠƯàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ')
    if any(t in VIETNAMESE_SURNAMES for t in toks) or any(ch in viet_diacritics for ch in raw):
        likely.append('vietnamese')
    if any(any(t == strip_accents(v).lower() for v in c['variants']) for c in HMONG_18_CLANS for t in toks):  # type: ignore[arg-type]
        likely.append('hmong')
    if low in FILIPINO_COMMON_CLAVERIA_EXEMPT or low in FILIPINO_CHINESE_COMPOUNDS or low.endswith(('co', 'ko')):
        likely.append('filipino')
    if any(t in BURMESE_HONORIFICS for t in toks):
        likely.append('cambodian-lao-burmese')
    if any(t in BATAK_MARGAS or t in JAVANESE_TITLES or t in BALINESE_BIRTH_ORDER or t in BALINESE_CASTE_MARKERS or t in TIONGHOA_ASSIMILATION_HINTS or t in ('bin', 'binti', 'bte') for t in toks):
        likely.append('indonesian-malay')
    if not likely and len(toks) == 1:
        likely.append('indonesian-malay (mononym or marga) / filipino / cambodian-lao-burmese')

    return {
        'input_raw': full_input,
        'ascii_normalized': plain,
        'group_requested': args.group,
        'likely_linguistic_matches': likely or ['ambiguous — inspect group analyses below'],
        'analyses': analyses,
    }


# =============================================================================
# 6. Deterministic: Regional SE Asian Lineage Router (route-se-asian-lineage)
# =============================================================================
SE_ASIAN_ROUTES: dict[str, dict[str, object]] = {
    'filipino-spanish-us': {
        'title': 'Philippines — Spanish Colonial (1565–1898), US Colonial (1898–1946) & Hawaii Sakada',
        'historical_turning_points': [
            '1849-11-21: Clavería Decree (Catálogo Alfabético de Apellidos) standardized surnames town-by-town.',
            '1898–1946: US Colonial Era (NARA RG 350 Bureau of Insular Affairs, 1903/1918/1939 Censuses).',
            '1906–1946: Hawaii Sugar Planters’ Association (HSPA) Sakada plantation labor recruitment.',
            'Feb 1945: Battle of Manila destroyed major Manila/Intramuros civil & archival repositories (parish microfilms & provincial parishes often survived!).',
        ],
        'naming_and_calendar_traps': [
            'Clavería Firewall: Spanish surname != Spanish ancestry; same surname in two towns != related.',
            'Pre-1850 ancestors carried different saint or indigenous names.',
            'Filipino-Chinese (-co/-ko compounds, Lim/Tan/Sy/Ong) appear in Gremio de Mestizos / Sangley rolls.',
        ],
        'primary_archives': [
            {'name': 'FamilySearch Philippines Catholic Parish Registers (1600s–1980s, digitized images)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED', 'yield': 'Baptisms, marriages & burials often naming ALL FOUR grandparents and barrio/sitio.'},
            {'name': 'NARA Catalog v3 (RG 350, RG 94, RG 395, RG 85 Hawaii arrivals)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED', 'yield': 'Live via `nara-se-asia` CLI.'},
            {'name': 'Internet Archive Spanish Philippine Guías Oficiales & Censos', 'url': 'https://archive.org/', 'status': 'VERIFIED', 'yield': 'Live via `ia-se-asia --scope philippines-spanish-us`.'},
            {'name': 'Philippine Statistics Authority (PSA) Civil Registry & Local Civil Registrars (LCR)', 'url': 'https://psa.gov.ph/', 'status': 'DOCUMENTED', 'yield': '1930s+ civil births/marriages/deaths & late registrations.'},
            {'name': 'National Archives of the Philippines (Vecindarios, Padrones, Protocolos, Erección de Pueblos)', 'url': 'https://nationalarchives.gov.ph/', 'status': 'DOCUMENTED', 'yield': '18th–19th century tax, census, and notarial protocols.'},
            {'name': 'Hawaii Sakada HSPA Plantation Records & Honolulu Passenger Manifests', 'url': 'https://www.archives.gov/research/immigration', 'status': 'DOCUMENTED', 'yield': 'Exact barrio, municipality, province, age, ship, and plantation assignment.'},
        ],
        'ordered_research_steps': [
            '1. Lock exact town/municipality (bayan/municipio) and province from US/Hawaii immigration, PSA, or HSPA Sakada records.',
            '2. Run `decode-se-asian-names --group filipino` to test whether the surname is high-collision exempt or a localized 1849 Clavería surname.',
            '3. Search FamilySearch Philippines Catholic Parish Registers (1600s–1900s) for marriage records (which commonly list 4 grandparents) and expect a surname break across 1849–1852.',
            '4. Query `nara-se-asia` and `ia-se-asia` for 1898–1946 colonial/military/Guias Oficiales mentions.',
        ],
    },
    'vietnamese-indochina-boat-people': {
        'title': 'Vietnam — 1975–1995 Boat People & ODP Refugees, French ANOM & Gia Phả',
        'historical_turning_points': [
            '1862–1954: French Indochina (Cochinchina, Annam, Tonkin) — État Civil in French ANOM for French citizens, Eurasian families, civil servants & Tirailleurs.',
            '1954 Geneva Accords: ~900,000 Northern Vietnamese (incl. many Catholics) migrated South.',
            '1975–1995: Boat People exodus, Orderly Departure Program (ODP), Amerasian Homecoming Act (1987), & CPA screening.',
        ],
        'naming_and_calendar_traps': [
            '~38–40% share Nguyễn — surname-only search fails without Quê quán (ancestral village) + middle name (Tên đệm) + Gia Phả.',
            'Regional taboo/dialect shifts: Hoàng <-> Huỳnh, Vũ <-> Võ.',
            'Western immigration reversed Surname + Middle + Given order and stripped Quốc ngữ diacritics.',
        ],
        'primary_archives': [
            {'name': 'USCIS FOIA / Genealogy Program A-Files (ODP, Amerasian & Refugee Files)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED', 'yield': 'GOLDMINE: Preserves UNHCR camp certificates, boat numbers, sponsor affidavits, and original Vietnamese birthplaces.'},
            {'name': 'Major 1975–1995 First-Asylum Camps (Pulau Bidong, Galang, Phanat Nikhom, Bataan PRPC, Songkhla, Hong Kong Whitehead)', 'url': 'https://www.unhcr.org/', 'status': 'DOCUMENTED', 'yield': 'Camp registration numbers & UNHCR/ICRC tracing dossiers.'},
            {'name': 'French ANOM — Archives nationales d’outre-mer (Indochina État Civil)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED', 'yield': 'Pre-1954 French colonial civil records across Cochinchina, Annam & Tonkin.'},
            {'name': 'NARA Catalog v3 (RG 59, RG 85, RG 472, Operation Babylift / New Life)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED', 'yield': 'Live via `nara-se-asia --scope indochina-refugees`.'},
            {'name': 'Internet Archive (Annuaire général de l’Indochine & refugee histories)', 'url': 'https://archive.org/', 'status': 'VERIFIED', 'yield': 'Live via `ia-se-asia --scope french-indochina`.'},
        ],
        'ordered_research_steps': [
            '1. Pull the destination-country immigration file FIRST (USCIS A-File via FOIA/Genealogy Program, or Canadian/Australian/French immigration file) to recover boat number, camp (Pulau Bidong / Galang / Phanat Nikhom / Bataan PRPC / Whitehead), and exact Vietnamese hometown.',
            '2. Recover full Quốc ngữ spelling with diacritics, middle name (Tên đệm), and Quê quán (Làng/Xã/Huyện/Tỉnh) from elders, headstones, or ODP paperwork.',
            '3. Check French ANOM for pre-1954 colonial État Civil (especially urban Saigon/Hanoi/Haiphong/Tourane or Franco-Vietnamese lines).',
            '4. Connect with the ancestral village patrilineal hall (Nhà thờ họ / trưởng tộc) for the clan Gia Phả book.',
        ],
    },
    'hmong-lao-highland': {
        'title': 'Hmong & Lao Highland Lineages — 18 Xeem Clans, Refugee Camps & 1943 Lao Ordinance',
        'historical_turning_points': [
            '1943: French/Lao Royal Ordinance mandated fixed surnames in Laos (adopted unevenly in rural/highland provinces into the 1950s–1960s).',
            '1960s–1975: Secret War / Special Guerrilla Units (SGU) in Xiangkhouang, Luang Prabang & Sayaboury.',
            '1975–2004: Mekong crossings to Thailand camps (Ban Vinai, Chiang Kham, Nong Khai, Phanat Nikhom, Wat Tham Krabok).',
        ],
        'naming_and_calendar_traps': [
            '18 Hmong Clans (Xeem) enforce STRICT EXOGAMY — spouses are never from the same clan.',
            'Married women keep natal clan ritually even when US civil records show husband’s surname.',
            'RPA tone letters (-b/-j/-v/-s/-g/-m/-d) vs Thai/Lao/French/English spellings (Xyooj = Xiong, Vaaj = Vang, Muas = Moua).',
        ],
        'primary_archives': [
            {'name': 'USCIS A-Files & Thailand Camp Records (Ban Vinai, Nong Khai, Chiang Kham, Phanat Nikhom, Wat Tham Krabok)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED', 'yield': 'UNHCR camp cards, family composition charts, sponsor/volag (USCC/LIRS/IRC) files.'},
            {'name': 'NARA Catalog v3 (Indochina Evacuation, Laos, SGU & Refugee Files)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED', 'yield': 'Live via `nara-se-asia --scope indochina-refugees`.'},
            {'name': 'French ANOM Indochina (Protectorate of Laos civil & colonial rolls)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED', 'yield': 'Pre-1953 colonial civil/military registers.'},
            {'name': 'Hmong Clan Associations, Oral Funeral Chants (Qeej / Txiv Xaiv) & Elder Testimony', 'url': 'community-archives', 'status': 'DOCUMENTED', 'yield': 'Traditional funeral chants literally recite the migration path of villages back to Laos & China.'},
        ],
        'ordered_research_steps': [
            '1. Run `decode-se-asian-names --group hmong` to expand all RPA/White/Green/Lao/Thai/French/English clan variants.',
            '2. Interview elders separately for BOTH parents’ natal Xeem, Laos province/village (Ban / Muang / Khoueng), and Thai refugee camp ID.',
            '3. Request USCIS A-Files and resettlement agency (VolAg) dossiers to recover Ban Vinai / Nong Khai / Phanat Nikhom family composition records.',
            '4. Record Qeej / Txiv Xaiv and elder oral village histories before first-generation elders pass.',
        ],
    },
    'cambodian-khmer': {
        'title': 'Cambodia (Khmer) — 1910 Surname Decree, Khmer Rouge Era, Khao-I-Dang & DC-Cam',
        'historical_turning_points': [
            '1910: French Protectorate decree mandated fixed surnames in Cambodia.',
            '1975–1979: Khmer Rouge regime destroyed most civil registries and forced evacuations & survival name changes.',
            '1979–1993: Thai border camps (Khao-I-Dang, Site 2, Phanat Nikhom) & Philippine PRPC (Bataan).',
        ],
        'naming_and_calendar_traps': [
            'Traditional Khmer order is Surname + Given Name; many 1910 surnames were simply the grandfather’s personal name.',
            'Survivors frequently changed names/birthdates during 1975–1979 or in Khao-I-Dang for survival or resettlement.',
        ],
        'primary_archives': [
            {'name': 'USCIS A-Files & Khao-I-Dang / Site 2 / Phanat Nikhom / Bataan PRPC Resettlement Files', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED', 'yield': 'Primary refugee intake, family trees, and camp photos.'},
            {'name': 'Documentation Center of Cambodia (DC-Cam) & Tuol Sleng Archives', 'url': 'https://dccam.org/', 'status': 'DOCUMENTED', 'yield': 'Khmer Rouge prisoner biographies, confession dossiers, and mass-grave district histories.'},
            {'name': 'ICRC Restoring Family Links & UNHCR Tracing', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED', 'yield': 'Mediated tracing for relatives separated at Thai border camps.'},
            {'name': 'French ANOM (Protectorate of Cambodia État Civil)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED', 'yield': 'Pre-1953 colonial civil records.'},
        ],
        'ordered_research_steps': [
            '1. Obtain USCIS A-File / destination immigration file for Khao-I-Dang, Site 2, Phanat Nikhom, or Bataan PRPC records.',
            '2. Interview surviving elders for pre-1975 Khmer names, province/district (Khet/Srok/Khum), and Buddhist wat affiliations.',
            '3. Search DC-Cam if relatives disappeared during 1975–1979 Democratic Kampuchea.',
            '4. Query `wikidata-se-asia` & `ia-se-asia --scope french-indochina` for historical Cambodian place spellings.',
        ],
    },
    'indonesian-dutch-indies-malay': {
        'title': 'Indonesia (Dutch East Indies), Malaysia & Singapore — Delpher, Roosje Roos, Internment Cards & Batak Tarombo',
        'historical_turning_points': [
            '1602–1799: VOC (Dutch East India Company) & 1816–1949 Netherlands East Indies (Burgerlijke Stand 1828–1949).',
            '1942–1945: Japanese occupation & Indische internment camps (100,000+ civilians & KNIL POWs).',
            '1945–1949: Indonesian National Revolution / Bersiap & repatriations to the Netherlands.',
            '1966: Indonesian Cabinet Presidium Decision 127/U/Kep/12/1966 encouraged Tionghoa surname assimilation.',
        ],
        'naming_and_calendar_traps': [
            'Javanese/Sundanese/Balinese mononyms (no hereditary surname) vs Batak Marga clans vs Malay bin/binti patronymics.',
            'Ejaan Lama (oe/dj/tj/j) vs modern EYD (u/j/c/y) spelling shifts.',
            'Balinese birth-order prefixes (Wayan/Made/Nyoman/Ketut) and Javanese titles (Raden/Mas) are NOT surnames.',
        ],
        'primary_archives': [
            {'name': 'KB Delpher Dutch East Indies Newspapers & Familieberichten (1815–1960)', 'url': 'https://www.delpher.nl/', 'status': 'VERIFIED', 'yield': 'Live via `delpher-indies` CLI! Birth/marriage/death notices across Batavia, Soerabaja, Semarang, Bandoeng, Medan & Makassar.'},
            {'name': 'Internet Archive Regeringsalmanakken voor Nederlandsch-Indië & Straits Directories', 'url': 'https://archive.org/', 'status': 'VERIFIED', 'yield': 'Live via `ia-se-asia --scope dutch-east-indies`.'},
            {'name': 'Roosje Roos (IGV — Indische Genealogische Vereniging)', 'url': 'https://www.roosjeroos.nl/', 'status': 'DOCUMENTED', 'yield': 'Index of Dutch East Indies Burgerlijke Stand (1828–1949) & Regeeringsalmanak vital notices.'},
            {'name': 'Nationaal Archief & Dutch Red Cross — 1942–1945 Japanese Internment Cards (Indische Interneringskaarten)', 'url': 'https://www.nationaalarchief.nl/', 'status': 'DOCUMENTED', 'yield': 'Camp transfers, birthdates, occupations, and next-of-kin for European/Indo-European internees.'},
            {'name': 'VOC Opvarenden & KNIL Stamboeken (Nationaal Archief / OpenArchieven)', 'url': 'https://www.nationaalarchief.nl/', 'status': 'DOCUMENTED', 'yield': '17th–20th century Dutch maritime & colonial army service rolls.'},
            {'name': 'Batak Tarombo Associations & Malaysia/Singapore JPN / NAS', 'url': 'https://www.nas.gov.sg/', 'status': 'DOCUMENTED', 'yield': 'Patrilineal Batak Marga trees; Straits Settlements & Singapore civil/migration archives.'},
        ],
        'ordered_research_steps': [
            '1. Run `decode-se-asian-names --group indonesian-malay` to expand Ejaan Lama (oe/dj/tj/j) spellings and classify mononym vs Marga vs bin/binti.',
            '2. Query `delpher-indies` with `--type familiebericht --fetch-ocr 2` for colonial Dutch East Indies births/marriages/deaths.',
            '3. Query `ia-se-asia --scope dutch-east-indies` for *Regeringsalmanakken* and `wikidata-se-asia` for Batavia/Buitenzorg/Soerabaja place coordinates.',
            '4. Cross-check Roosje Roos (civil index) and Nationaal Archief Japanese Internment Cards / KNIL stamboeken in browser.',
        ],
    },
    'burmese-karen-shan-rohingya': {
        'title': 'Myanmar (Burma), Karen, Shan & Rohingya — British IOR/TNA, Diaspora Camps & Trauma-Informed ICRC',
        'historical_turning_points': [
            '1824–1948: British Burma (initially governed via British India Office until 1937 Burma Office separation).',
            '1942: Japanese invasion & overland evacuation of hundreds of thousands to India.',
            '1984–present: Thai-Burma border refugee camps (Mae La, Umpiem, Nu Po, Tham Hin) & Rohingya displacement (Cox’s Bazar / Malaysia / resettlement).',
        ],
        'naming_and_calendar_traps': [
            'NO HEREDITARY SURNAMES: U, Daw, Ko, Ma, Maung, Saw, Naw, Nang, Sai, Salai, Mai are honorifics/gender prefixes, NEVER surnames!',
            'SAFETY & ZERO-DOXXING FIREWALL: Never publish living names, camp IDs, or unprotected contact details for persecuted Karen, Shan, Chin, Kachin, or Rohingya families.',
        ],
        'primary_archives': [
            {'name': 'UK The National Archives (TNA) & British Library India Office / Burma Office Records (IOR/M, CO, WO)', 'url': 'https://discovery.nationalarchives.gov.uk/', 'status': 'DOCUMENTED', 'yield': 'Ecclesiastical returns (Anglo-Burmese/Christian), civil lists, Burma Police/Railways & WWII rolls.'},
            {'name': 'FIBIS (Families in British India Society — overlaps pre-1937 Burma!)', 'url': 'https://search.fibis.org/', 'status': 'DOCUMENTED', 'yield': 'Cross-reference `indian-south-asian-genealogy` for Anglo-Burmese & Indian-Burmese lines.'},
            {'name': 'Internet Archive Burma Gazette & Colonial Directories', 'url': 'https://archive.org/', 'status': 'VERIFIED', 'yield': 'Live via `ia-se-asia --scope burma-malaya`.'},
            {'name': 'ICRC Restoring Family Links (Karen, Shan & Rohingya Mediated Tracing)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED', 'yield': 'Confidential humanitarian tracing across Thailand, Bangladesh, Malaysia & resettlement countries.'},
            {'name': 'USCIS A-Files & UNHCR Resettlement Dossiers (Mae La / Tham Hin / Cox’s Bazar)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED', 'yield': 'Original Burmese/Karen/Rohingya village names, UNHCR IDs, and family tree sheets.'},
        ],
        'ordered_research_steps': [
            '1. Run `decode-se-asian-names --group cambodian-lao-burmese` to strip U/Daw/Ko/Ma/Maung/Saw/Naw/Nang/Sai honorifics cleanly.',
            '2. For pre-1948 colonial, Anglo-Burmese, missionary, or Indian-Burmese lines, search `ia-se-asia --scope burma-malaya`, British Library IOR/M & FIBIS.',
            '3. For 1984–present Karen, Shan, Chin, or Rohingya refugee separations, pull destination-country USCIS/UNHCR resettlement files and route living-family tracing strictly through ICRC Restoring Family Links with zero public PII exposure.',
        ],
    },
}


def cmd_route_se_asian_lineage(args: argparse.Namespace) -> dict:
    """Return an evidence-first regional research playbook for SE Asian lineages."""
    out = dict(SE_ASIAN_ROUTES[args.region])
    out['region'] = args.region
    return out


# =============================================================================
# CLI Entrypoint
# =============================================================================
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description='Vietnamese, Filipino, Indonesian & Southeast Asian Genealogy CLI (stdlib-only)'
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    # 1. delpher-indies
    p1 = sub.add_parser(
        'delpher-indies',
        help='Search KB Delpher SRU (DDD_artikel) scoped to Dutch East Indies / Indonesia',
    )
    p1.add_argument('--query', required=True, help='Surname, person, or CQL expression')
    p1.add_argument(
        '--type',
        default='all',
        choices=['all', 'artikel', 'familiebericht', 'advertentie', 'illustratie'],
        help='Delpher article type filter (familiebericht = birth/marriage/death notices)',
    )
    p1.add_argument(
        '--city',
        default='all-indies',
        choices=list(INDIES_CITY_FILTERS.keys()),
        help='Indies city/press scope (default: all-indies)',
    )
    p1.add_argument('--year-min', default='1815', dest='year_min', help='Start year YYYY (default 1815)')
    p1.add_argument('--year-max', default='1960', dest='year_max', help='End year YYYY (default 1960)')
    p1.add_argument('--fetch-ocr', type=int, default=0, dest='fetch_ocr', help='Fetch full OCR text for first N results')
    p1.add_argument('--limit', type=int, default=10, help='Max results (1-50)')
    p1.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    # 2. nara-se-asia
    p2 = sub.add_parser(
        'nara-se-asia',
        help='Search NARA Catalog v3 for US Philippines, Hawaii Sakada & SE Asia refugee/military records',
    )
    p2.add_argument('--query', default='', help='Search query')
    p2.add_argument('--naid', default='', help='Exact NARA NAID lookup')
    p2.add_argument(
        '--scope',
        default='all',
        choices=list(NARA_SCOPE_BOOSTS.keys()),
        help='SE Asian archival focus',
    )
    p2.add_argument('--record-group', default='', dest='record_group', help='Optional NARA RG (e.g. 350, 85, 59, 472)')
    p2.add_argument('--online-only', action='store_true', dest='online_only', help='Only records with digital scans')
    p2.add_argument('--raw', action='store_true', help='Do not append scope boost keywords')
    p2.add_argument('--limit', type=int, default=10, help='Max results (1-50)')
    p2.add_argument('--page', type=int, default=1, help='Result page')
    p2.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    # 3. ia-se-asia
    p3 = sub.add_parser(
        'ia-se-asia',
        help='Search Internet Archive for SE Asian colonial almanacs, directories & refugee histories',
    )
    p3.add_argument('--query', required=True, help='Search query')
    p3.add_argument(
        '--scope',
        default='all',
        choices=list(IA_SCOPE_FILTERS.keys()),
        help='Regional collection filter',
    )
    p3.add_argument('--year-min', default='', dest='year_min', help='Optional start year YYYY')
    p3.add_argument('--year-max', default='', dest='year_max', help='Optional end year YYYY')
    p3.add_argument('--raw', action='store_true', help='Skip regional filter terms')
    p3.add_argument('--limit', type=int, default=10, help='Max results (1-100)')
    p3.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    # 4. wikidata-se-asia
    p4 = sub.add_parser(
        'wikidata-se-asia',
        help='Resolve historical/colonial <-> modern SE Asian places & coordinates via Wikidata',
    )
    p4.add_argument('--query', required=True, help='Place name (e.g. Batavia, Buitenzorg, Saigon, Rangoon, Intramuros)')
    p4.add_argument('--language', default='en', help='Search language (default en)')
    p4.add_argument('--limit', type=int, default=5, help='Max entities (1-15)')
    p4.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    # 5. decode-se-asian-names
    p5 = sub.add_parser(
        'decode-se-asian-names',
        help='Decode Filipino Claveria/-co, Vietnamese Que quan, Hmong 18 Xeem, Indonesian mononyms/Marga & Burmese honorifics',
    )
    p5.add_argument('--surname', required=True, help='Surname, mononym, or full name string to analyze')
    p5.add_argument('--given-name', default='', dest='given_name', help='Optional given name / title prefix')
    p5.add_argument(
        '--group',
        default='all',
        choices=['filipino', 'vietnamese', 'hmong', 'indonesian-malay', 'cambodian-lao-burmese', 'all'],
        help='Target cultural/linguistic group (default: all)',
    )
    p5.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    # 6. route-se-asian-lineage
    p6 = sub.add_parser(
        'route-se-asian-lineage',
        help='Generate an evidence-first regional archive & tracing playbook',
    )
    p6.add_argument(
        '--region',
        required=True,
        choices=list(SE_ASIAN_ROUTES.keys()),
        help='SE Asian research corridor',
    )
    p6.add_argument('--output', default='', help='Write UTF-8 JSON to file path (default: stdout)')

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    handlers = {
        'delpher-indies': cmd_delpher_indies,
        'nara-se-asia': cmd_nara_se_asia,
        'ia-se-asia': cmd_ia_se_asia,
        'wikidata-se-asia': cmd_wikidata_se_asia,
        'decode-se-asian-names': cmd_decode_se_asian_names,
        'route-se-asian-lineage': cmd_route_se_asian_lineage,
    }
    try:
        result = handlers[args.cmd](args)
    except Exception as exc:
        print(f'Error ({args.cmd}): {exc}', file=sys.stderr)
        return 1

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out_path = os.path.abspath(args.output)
        out_dir = os.path.dirname(out_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(payload + '\n')
        print(f'Wrote {args.output} ({args.cmd})')
    else:
        print(payload)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
