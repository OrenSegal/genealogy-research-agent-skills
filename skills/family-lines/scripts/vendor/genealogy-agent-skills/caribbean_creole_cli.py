#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Caribbean, West Indian & Creole Genealogy.

Verified Live HTTP 200 Subcommands:
  uk-gazette-caribbean      Official UK Gazettes (London, Edinburgh, Belfast)
                            for British West Indies estates, probate, colonial
                            appointments, and Windrush-era naturalisations
  delpher-dutch-caribbean   Koninklijke Bibliotheek Delpher SRU (jsru.kb.nl:
                            DDD_artikel using date >= YYYY AND date <= YYYY,
                            plus optional :ocr XML full-text resolver) for
                            Curacao, Aruba, Bonaire, Sint Maarten, Statia,
                            Saba, and Suriname historic newspapers
  nara-caribbean-panama     US NARA Catalog v3 (/proxy/v3/records/search) with
                            clean WAF-safe keywords for Panama Canal Zone
                            Silver Roll / Isthmian Canal Commission (RG 185),
                            US Virgin Islands (1917+, RG 55), Key West / NY /
                            New Orleans arrivals (RG 36/85), & Hispanic/Haitian
                            collections
  ia-caribbean              Internet Archive (archive.org/advancedsearch.php)
                            for Caribbeana, Handbook of Jamaica, Monumental
                            Inscriptions of the British West Indies, Barbados,
                            Bermuda, Antigua, Haiti, Suriname & Canal Zone texts
  wikidata-caribbean-places Wikidata MediaWiki API (wbsearchentities +
                            wbgetentities, NOT SPARQL) resolving islands,
                            parishes, plantations & colonial names across
                            en/fr/es/nl/da/ht/pap with P625 coordinates

Deterministic Forensic & Routing Subcommands:
  decode-caribbean-naming   Analyze West Indian pet/yard/day names vs formal
                            baptismal names, post-emancipation surname rules
                            across 6 empires (1834-1886), Indo-Caribbean
                            (Girmitiya) & Chinese-Caribbean shifts, Haitian /
                            Saint-Domingue / Louisiana Creole (f.m.c./f.w.c.,
                            dit, 1791-1809 diaspora), & Curacao Sephardic /
                            Papiamentu surname clues
  route-island              Route 30 Caribbean, West Indian, and circum-
                            Caribbean islands/corridors to exact colonial
                            archives, civil-registration dates, emancipation
                            registers, and diaspora bridges (VERIFIED/DOCUMENTED)

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/caribbean_creole_ratelimit.lock), explicit User-Agent.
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
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/caribbean_creole_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'CaribbeanCreoleGenealogyCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


class RateLimitError(Exception):
    """Raised when an upstream API returns HTTP 429 after retries."""


def polite_rate_limit() -> None:
    """Enforce cross-process 1 req/s rate limiting via fcntl file lock."""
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
    """Perform HTTP GET guarded by cross-process 1 req/s fcntl lock & retries."""
    req_headers = {
        'User-Agent': USER_AGENT,
        'Accept': 'application/json, application/xml, text/xml;q=0.9, */*;q=0.8',
    }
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
            body = ''
            try:
                body = exc.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(exc.reason)
            if exc.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {body}') from e_or(exc)
            raise RuntimeError(f'HTTP {exc.code} from {url}: {body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def e_or(exc: Exception) -> Exception:
    return exc


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
) -> Any:
    """Fetch JSON over HTTP GET, rejecting HTML SPA/WAF fallback responses."""
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    raw_bytes, resp_headers = rate_limited_get_bytes(url, headers=hdrs, timeout=timeout)
    text = raw_bytes.decode('utf-8', errors='replace')
    ctype = resp_headers.get('content-type', '').lower()
    stripped = text.lstrip().lower()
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


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def write_output(payload: dict[str, Any], output_path: str | None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + '\n'
    if output_path:
        abs_path = os.path.abspath(output_path)
        parent = os.path.dirname(abs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(abs_path, 'w', encoding='utf-8') as fh:
            fh.write(text)
        print(f'Wrote {output_path}')
    else:
        print(text, end='')


# =============================================================================
# 1. Live API: Official UK Gazettes (uk-gazette-caribbean)
# =============================================================================

GAZETTE_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All British West Indies & Windrush Caribbean Notices',
        'clause': (
            'Jamaica OR Barbados OR Trinidad OR Tobago OR "British Guiana" OR Demerara '
            'OR Bahamas OR Bermuda OR "British Honduras" OR Antigua OR "St. Kitts" OR Nevis '
            'OR Montserrat OR Dominica OR "St. Lucia" OR "St. Vincent" OR Grenada OR Cayman '
            'OR "Turks and Caicos"'
        ),
    },
    'jamaica-cayman': {
        'label': 'Jamaica, Cayman Islands & Turks and Caicos',
        'clause': 'Jamaica OR Kingston OR "Spanish Town" OR "Montego Bay" OR Cayman OR "Turks and Caicos"',
    },
    'barbados-windward': {
        'label': 'Barbados, Grenada, St. Lucia, St. Vincent & Dominica',
        'clause': 'Barbados OR Bridgetown OR Grenada OR "St. Lucia" OR "St. Vincent" OR Dominica',
    },
    'trinidad-guyana': {
        'label': 'Trinidad & Tobago, British Guiana (Demerara, Berbice, Essequibo)',
        'clause': 'Trinidad OR Tobago OR "Port of Spain" OR "British Guiana" OR Demerara OR Berbice OR Essequibo OR Georgetown',
    },
    'leeward-bahamas-bermuda': {
        'label': 'Leeward Islands (Antigua, St. Kitts, Nevis, Montserrat, BVI), Bahamas, Bermuda & Belize',
        'clause': 'Antigua OR "St. Kitts" OR "St. Christopher" OR Nevis OR Montserrat OR Tortola OR Anguilla OR Bahamas OR Nassau OR Bermuda OR "British Honduras" OR Belize',
    },
    'windrush-naturalisation': {
        'label': 'Windrush Era Naturalisations, British Nationality & UK Estates',
        'clause': '(Naturalisation OR "British Nationality" OR "Certificate of Naturalization" OR Windrush) AND (Jamaica OR Barbados OR Trinidad OR Guiana OR Grenada OR "St. Lucia" OR Antigua OR Montserrat OR Dominica OR Bahamas)',
    },
    'estates-probate': {
        'label': 'West Indian Plantations, Creditors, Probate & Deceased Estates',
        'clause': '(Probate OR Administration OR "Deceased Estate" OR Plantation OR Creditor) AND (Jamaica OR Barbados OR Trinidad OR Demerara OR Antigua OR Grenada OR Bahamas OR Bermuda)',
    },
}


def cmd_uk_gazette_caribbean(args: argparse.Namespace) -> dict[str, Any]:
    """Query Official UK Gazettes JSON API for British West Indies & Windrush notices."""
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
        raise ValueError('Provide --query or select a --scope for uk-gazette-caribbean')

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
        'status': 'VERIFIED_HTTP_200',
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
            'Historical 18th-mid-20th century Gazette entries often have category=null. '
            'Use Gazette notices to trace West Indian plantation chancery/creditor notices, '
            'colonial civil/military appointments, West India Regiment commissions, and Home Office naturalisations.'
        ),
    }


# =============================================================================
# 2. Live API: Dutch KB Delpher SRU (delpher-dutch-caribbean)
# =============================================================================

DELPHER_CARIBBEAN_REGIONS: dict[str, dict[str, str]] = {
    'all-dutch-caribbean': {
        'label': 'All Dutch Caribbean (Curacao, Aruba, Bonaire, Sint Maarten, Statia, Saba) & Suriname',
        'clause': (
            '(Curacao OR "Curaçao" OR Willemstad OR Aruba OR Oranjestad OR Bonaire '
            'OR "Sint Maarten" OR "St. Maarten" OR "Sint Eustatius" OR Statia OR Saba '
            'OR Suriname OR Paramaribo)'
        ),
    },
    'curacao-abc': {
        'label': 'Curacao, Aruba & Bonaire (Amigoe di Curacao, De Curacaosche Courant, Willemstad)',
        'clause': (
            '(Curacao OR "Curaçao" OR Willemstad OR "Amigoe di Curacao" OR "Curaçaosche Courant" '
            'OR Aruba OR Oranjestad OR Bonaire OR Kralendijk)'
        ),
    },
    'windward-sss': {
        'label': 'Dutch Windward Islands: Sint Maarten, Sint Eustatius (Statia) & Saba',
        'clause': (
            '("Sint Maarten" OR "St. Maarten" OR Philipsburg OR "Sint Eustatius" '
            'OR "St. Eustatius" OR Statia OR Saba)'
        ),
    },
    'suriname': {
        'label': 'Suriname (Paramaribo, Nickerie, Coronie, De West & Suriname press)',
        'clause': '(Suriname OR Paramaribo OR Nickerie OR Coronie OR "De West")',
    },
    'emancipation-1863': {
        'label': '1863 Dutch Caribbean & Suriname Emancipation / Manumission Notices',
        'clause': (
            '(Curacao OR "Curaçao" OR Aruba OR Bonaire OR "Sint Maarten" OR "Sint Eustatius" OR Saba OR Suriname) '
            'AND (emancipatie OR vrijlating OR slaven OR manumissie OR 1863)'
        ),
    },
    'sephardic-curacao': {
        'label': 'Curacao & Suriname Sephardic Jewish Press & Familieberichten',
        'clause': (
            '(Curacao OR "Curaçao" OR Willemstad OR Suriname) AND '
            '("Mikve Israel" OR "Mikvé Israel" OR Sephardisch OR Portugeesch OR Israëlietische '
            'OR Maduro OR Senior OR Henriquez OR Capriles OR Jesurun OR Curiel OR Monsanto)'
        ),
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


def cmd_delpher_dutch_caribbean(args: argparse.Namespace) -> dict[str, Any]:
    """Query KB Delpher SRU (DDD_artikel) scoped to Dutch Caribbean & Suriname."""
    region = (args.region or 'all-dutch-caribbean').strip().lower()
    if region not in DELPHER_CARIBBEAN_REGIONS:
        raise ValueError(f'Unknown --region {args.region!r}')

    cql_parts: list[str] = []
    q_fmt = _format_cql_term(args.query or '')
    if q_fmt:
        cql_parts.append(q_fmt)

    reg_clause = DELPHER_CARIBBEAN_REGIONS[region]['clause']
    if reg_clause and not args.raw:
        cql_parts.append(reg_clause)

    if not cql_parts:
        raise ValueError('Provide --query or a --region for delpher-dutch-caribbean')

    if args.type and args.type != 'all':
        cql_parts.append(f'type={args.type}')

    if args.year_min is not None:
        ymin = str(args.year_min).strip()
        if not re.fullmatch(r'\d{4}', ymin):
            raise ValueError('--year-min must be a 4-digit year YYYY.')
        cql_parts.append(f'date >= {ymin}')
    if args.year_max is not None:
        ymax = str(args.year_max).strip()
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
            'issued_span': rd.findtext('dcx:issued', default='', namespaces=ns),
            'identifier': ident,
            'ocr_resolver_url': ocr_url,
            'delpher_url': delpher_url,
        }
        if ocr_fetched < ocr_limit and ocr_url:
            try:
                ocr_bytes, _ = rate_limited_get_bytes(ocr_url, timeout=25)
                ocr_root = ET.fromstring(ocr_bytes)
                ocr_text = ' '.join(t.strip() for t in ocr_root.itertext() if t and t.strip())
                entry['ocr_excerpt'] = re.sub(r'\s+', ' ', ocr_text)[:1500]
                ocr_fetched += 1
            except Exception as exc:
                entry['ocr_error'] = str(exc)
        records.append(entry)

    return {
        'archive': 'Koninklijke Bibliotheek Delpher SRU (DDD_artikel — Dutch Caribbean & Suriname)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'region': region,
        'region_label': DELPHER_CARIBBEAN_REGIONS[region]['label'],
        'article_type': args.type,
        'cql_query': cql,
        'diagnostic': diag_msg or None,
        'total_records': int(total_text) if total_text.isdigit() else len(records),
        'returned': len(records),
        'records': records,
        'research_note': (
            'Delpher DDD_artikel requires CQL `date >= YYYY AND date <= YYYY` (never `date within`). '
            'Use --type familiebericht for birth/marriage/death notices and --fetch-ocr N to resolve '
            '`:ocr` XML excerpts from Amigoe di Curacao, De Curacaosche Courant, Aruba & Suriname press.'
        ),
    }


# =============================================================================
# 3. Live API: NARA Catalog v3 (nara-caribbean-panama)
# =============================================================================

NARA_CARIBBEAN_RGS: dict[str, str] = {
    '21': 'Records of District Courts of the United States (Naturalizations & Admiralty)',
    '29': 'Records of the Bureau of the Census (USVI 1920-1950, PR 1910-1950, Canal Zone 1912-1940)',
    '36': 'Records of the U.S. Customs Service (1820-1891 Key West, New Orleans, NYC, Savannah)',
    '55': 'Records of the Government of the Virgin Islands (1917+ USVI / St. Thomas & St. Croix)',
    '59': 'General Records of the Department of State (Consular Dispatches: Kingston, Havana, Port-au-Prince, Curacao, Panama)',
    '84': 'Records of Foreign Service Posts of the Department of State (Local Consular Vital & Passport Registers)',
    '85': 'Records of the Immigration and Naturalization Service (INS Manifests: Key West, Miami, Tampa, NYC, New Orleans, San Juan)',
    '126': 'Records of the Office of Territories (USVI & Puerto Rico Administration)',
    '127': 'Records of the U.S. Marine Corps (Haiti 1915-1934 & Dominican Republic 1916-1924 Occupations)',
    '140': 'Records of the Military Government of Cuba (1899-1902)',
    '185': 'Records of the Panama Canal (Isthmian Canal Commission 1904-1914 Silver Roll & Canal Zone)',
    '350': 'Records of the Bureau of Insular Affairs (Puerto Rico, Cuba, Dominican Customs)',
}

NARA_CARIBBEAN_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Caribbean, Panama Canal & US Virgin Islands Holdings',
        'suffix': 'Caribbean',
        'markers': (
            'caribbean', 'jamaica', 'barbados', 'trinidad', 'panama', 'isthmian',
            'canal', 'virgin islands', 'st. thomas', 'st. croix', 'cuba', 'havana',
            'puerto rico', 'haiti', 'dominican', 'bahamas', 'bermuda', 'curacao',
            'suriname', 'guiana', 'antigua', 'grenada', 'lucia', 'vincent',
            'martinique', 'guadeloupe', 'key west', 'saint-domingue', 'west indies',
        ),
        'recommended_rgs': ['185', '55', '85', '36', '59', '29', '126'],
    },
    'panama-canal-silver-roll': {
        'label': 'Panama Canal Zone / Isthmian Canal Commission Silver Roll & Canal Employees (RG 185)',
        'suffix': 'Isthmian Canal',
        'markers': ('panama', 'isthmian', 'canal zone', 'ancon', 'colon', 'cristobal', 'silver roll'),
        'recommended_rgs': ['185', '29', '59', '85'],
    },
    'us-virgin-islands': {
        'label': 'US Virgin Islands (St. Thomas, St. Croix, St. John 1917+ Transfer, RG 55 & RG 126)',
        'suffix': 'Virgin Islands',
        'markers': ('virgin islands', 'st. thomas', 'st. croix', 'st. john', 'christiansted', 'frederiksted'),
        'recommended_rgs': ['55', '126', '29', '85', '59'],
    },
    'key-west-ny-nola-arrivals': {
        'label': 'Key West, Miami, Tampa, New York & New Orleans Caribbean Arrivals & Saint-Domingue Refugees (RG 36 & RG 85)',
        'suffix': 'West Indies',
        'markers': ('key west', 'miami', 'tampa', 'new orleans', 'new york', 'west indies', 'jamaica', 'cuba', 'bahamas', 'haiti'),
        'recommended_rgs': ['85', '36', '21', '59'],
    },
    'cuba-pr-hispanic': {
        'label': 'Cuba, Puerto Rico & Dominican Republic US Insular/Military/INS Files (RG 350, RG 140, RG 85)',
        'suffix': 'Puerto Rico',
        'markers': ('cuba', 'havana', 'santiago', 'puerto rico', 'san juan', 'dominican', 'santo domingo'),
        'recommended_rgs': ['350', '140', '85', '29', '59'],
    },
    'haiti-dr-consular': {
        'label': 'Haiti & Dominican Republic US Consular & Marine Occupation Records (RG 59, RG 84, RG 127)',
        'suffix': 'Haiti',
        'markers': ('haiti', 'port-au-prince', 'cap-haitien', 'dominican', 'santo domingo'),
        'recommended_rgs': ['59', '84', '127'],
    },
}

_NARA_CLEAN_RE = re.compile(r'[^A-Za-z0-9\s\-\.\']+')


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_caribbean_panama(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_CARIBBEAN_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_CARIBBEAN_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-caribbean-panama')

    effective_q = None
    params: dict[str, str] = {
        'limit': str(min(max(args.limit, 1), 50)),
        'page': str(max(args.page, 1)),
    }
    if naid:
        params['naId_is'] = naid
    else:
        clean_q = _clean_nara_query(raw_q)
        if not clean_q:
            raise ValueError('Query contained no searchable ASCII keywords after sanitization.')
        low = clean_q.lower()
        markers = scope_info['markers']
        if args.raw or any(m in low for m in markers):
            effective_q = clean_q
        else:
            effective_q = f"{clean_q} {scope_info['suffix']}".strip()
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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Caribbean, Panama & USVI)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'record_group_note': NARA_CARIBBEAN_RGS.get(str(args.record_group or '').strip()),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'NARA Catalog v3 strips Boolean punctuation to avoid WAF rejections. For Panama Canal Zone '
            'Silver Roll workers (1904-1914+), pair RG 185 Isthmian Canal Commission personnel cards with '
            'Gorgas/Ancon hospital & Canal Zone vital records; for USVI post-1917, pair RG 55 with '
            'pre-1917 free Danish Rigsarkivet (sa.dk) censuses.'
        ),
    }


# =============================================================================
# 4. Live API: Internet Archive (ia-caribbean)
# =============================================================================

IA_CARIBBEAN_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Caribbean, West Indies, Guiana, Canal Zone & Creole Primary Works',
        'clause': (
            '(Caribbeana OR "Handbook of Jamaica" OR "Monumental Inscriptions" OR '
            '"West Indies" OR Jamaica OR Barbados OR Trinidad OR Tobago OR Antigua OR '
            'Bermuda OR Bahamas OR Guiana OR Demerara OR Haiti OR "Saint-Domingue" OR '
            'Martinique OR Guadeloupe OR Curacao OR Suriname OR "Panama Canal" OR '
            '"Virgin Islands" OR "St. Croix" OR "St. Thomas")'
        ),
    },
    'caribbeana-bwi-almanacs': {
        'label': 'Caribbeana, Monumental Inscriptions, Handbook of Jamaica & BWI Almanacs/Registers',
        'clause': (
            '(Caribbeana OR "Vere Langford Oliver" OR "Monumental Inscriptions" OR '
            '"Handbook of Jamaica" OR "Barbados" OR "Antigua" OR "St. Kitts" OR '
            '"Nevis" OR "Bermuda" OR "Bahamas" OR "British Guiana")'
        ),
    },
    'french-haiti-creole': {
        'label': 'Haiti, Saint-Domingue, Martinique, Guadeloupe & Creole Diaspora Works',
        'clause': (
            '(Haiti OR "Saint-Domingue" OR "San Domingo" OR Martinique OR Guadeloupe '
            'OR Cayenne OR "Moreau de Saint-Mery" OR "Saint-Mery")'
        ),
    },
    'dutch-danish-caribbean': {
        'label': 'Curacao, Suriname, St. Croix, St. Thomas & Danish/Dutch West Indies Almanacs',
        'clause': (
            '(Curacao OR "Curaçao" OR Suriname OR Surinam OR "St. Croix" OR '
            '"St. Thomas" OR "Danish West Indies" OR "West-Indie")'
        ),
    },
    'hispanic-panama-limon': {
        'label': 'Cuba, Puerto Rico, Dominican Republic, Panama Canal & Costa Rica Limon',
        'clause': (
            '("Panama Canal" OR "Isthmian Canal" OR Limon OR "Puerto Rico" OR Cuba '
            'OR "Santo Domingo" OR "Dominican Republic")'
        ),
    },
}


def cmd_ia_caribbean(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for Caribbean almanacs, Caribbeana & registers."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_CARIBBEAN_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_CARIBBEAN_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-caribbean')

    parts = ['mediatype:texts']
    if raw_q:
        parts.append(f'({raw_q})')
    if not args.raw and scope_clause:
        parts.append(scope_clause)

    if args.year_min or args.year_max:
        ymin = (args.year_min or '1600').strip().zfill(4)
        ymax = (args.year_max or str(CURRENT_YEAR)).strip().zfill(4)
        parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(parts)
    rows = min(max(args.limit, 1), 100)
    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'language', 'subject', 'downloads'],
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
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'date': d.get('date'),
            'creator': d.get('creator'),
            'language': d.get('language'),
            'subject': d.get('subject'),
            'downloads': d.get('downloads'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
            'djvu_txt_url': f'https://archive.org/stream/{ident}/{ident}_djvu.txt' if ident else None,
        })

    return {
        'archive': 'Internet Archive — Caribbean Almanacs, Caribbeana, Monumental Inscriptions & Histories',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_CARIBBEAN_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
    }


# =============================================================================
# 5. Live API: Wikidata MediaWiki API (wikidata-caribbean-places)
# =============================================================================

CARIBBEAN_PLACE_NOTES: dict[str, dict[str, str]] = {
    'saint-domingue': {
        'modern_name': 'Republic of Haiti (Haïti / Ayiti)',
        'colonial_era': 'French Colony of Saint-Domingue (1659–1804); western third of Hispaniola',
        'note': 'Pre-1804 parishes (Cap-Français/Cap-Haïtien, Port-au-Prince, Léogâne, Jérémie, Les Cayes) are indexed in French ANOM État Civil & 1825 Indemnity records; 1791–1809 refugees appear in Santiago de Cuba, New Orleans, Charleston & Baltimore.',
    },
    'spanish town': {
        'modern_name': 'Spanish Town (St. Catherine Parish), Jamaica',
        'colonial_era': 'Spanish Villa de la Vega (1534–1655) -> British colonial capital of Jamaica (until 1872)',
        'note': 'Seat of Jamaica Registrar General\'s Department (RGD Twickenham Park) and Jamaica Archives; early Anglican parish books of St. Catherine go back to the 1660s.',
    },
    'port royal': {
        'modern_name': 'Port Royal (Kingston Parish), Jamaica',
        'colonial_era': '17th-century English maritime capital (1692 earthquake) & Royal Navy Dockyard',
        'note': 'St. Peter\'s Port Royal parish registers & naval records bridge English mariners, merchants, and enslaved households.',
    },
    'demerara': {
        'modern_name': 'Demerara (Georgetown / Region 4), Guyana',
        'colonial_era': 'Dutch colony (1745–1796/1803) -> United Colony of Demerara and Essequibo (1812) -> British Guiana (1831–1966)',
        'note': 'Pre-1814 Dutch planters/families appear in Nationaal Archief (The Hague) & KB Delpher; 1817–1832 enslaved registers sit in UK TNA T 71; 1838–1917 Indian/Madeiran/Chinese indenture records sit in Guyana National Archives.',
    },
    'berbice': {
        'modern_name': 'Berbice (New Amsterdam / Region 6), Guyana',
        'colonial_era': 'Dutch Berbice (1627–1803) -> British Guiana (1831)',
        'note': 'Kept separate Dutch Reformed/Lutheran and T 71 slave registers from Demerara-Essequibo prior to 1831.',
    },
    'christiansted': {
        'modern_name': 'Christiansted, St. Croix, US Virgin Islands',
        'colonial_era': 'Danish West Indies capital (1733–1917, formerly French Bassin)',
        'note': 'Search FREE Danish Rigsarkivet (sa.dk) 1841–1911 censuses & Lutheran/Anglican/Catholic/Moravian church books (Friedensthal/Friedensfeld) under St. Croix / Christiansted!',
    },
    'frederiksted': {
        'modern_name': 'Frederiksted ("West End"), St. Croix, US Virgin Islands',
        'colonial_era': 'Danish West Indies (1751–1917)',
        'note': 'Site of the 3 July 1848 Emancipation Proclamation by Governor Peter von Scholten; records sit in Danish Rigsarkivet (sa.dk) under St. Croix West End / Frederiksted.',
    },
    'charlotte amalie': {
        'modern_name': 'Charlotte Amalie, St. Thomas, US Virgin Islands',
        'colonial_era': 'Danish West Indies capital (1672–1917; also written "St. Thomas Town")',
        'note': 'Free port hub drawing Sephardic, French Huguenot, Dutch, British, and Afro-Caribbean families; check Danish Rigsarkivet (sa.dk) & St. Thomas Synagogue (1796+).',
    },
    'willemstad': {
        'modern_name': 'Willemstad, Curaçao',
        'colonial_era': 'Dutch WIC / Netherlands Antilles (1634–present; districts Otrobanda, Punda, Pietermaai, Scharloo)',
        'note': 'Check Nationaal Archief Curaçao, OpenArchieven.nl, Mikvé Israel-Emanuel (1732+), and live KB Delpher (`delpher-dutch-caribbean`).',
    },
    'paramaribo': {
        'modern_name': 'Paramaribo, Suriname',
        'colonial_era': 'English Willoughby Land (1651–1667) -> Dutch Suriname (1667–1975)',
        'note': 'Check OpenArchieven.nl for 1830–1863 Slavenregisters, 1 July 1863 Emancipatieregister, Hindostaanse/Javaanse Immigranten, and Volkstelling 1921/1950 + KB Delpher.',
    },
    'gustavia': {
        'modern_name': 'Gustavia, Saint-Barthélemy (French Caribbean)',
        'colonial_era': 'French -> SWEDISH colony (1784–1878!) -> French Guadeloupe/Overseas Collectivity',
        'note': 'CRITICAL TRAP: 1784–1878 Saint-Barthélemy records sit in SWEDISH archives (Riksarkivet, Stockholm) alongside French ANOM!',
    },
    'puerto limon': {
        'modern_name': 'Puerto Limón (Limón Province), Costa Rica',
        'colonial_era': 'Atlantic Banana & Railway Corridor (1872–1940s United Fruit Co. / Northern Railway)',
        'note': 'Major settlement of Jamaican, Barbadian, and St. Kitts/Nevis workers; check Costa Rica Registro Civil (1888+) & Limón Anglican/Methodist/Baptist church books.',
    },
    'san pedro de macoris': {
        'modern_name': 'San Pedro de Macorís, Dominican Republic',
        'colonial_era': 'Late 19th–20th c. Caribbean Sugar Industry Hub',
        'note': 'Heartland of the *Cocolo* British West Indian community (migrants from St. Kitts, Nevis, Anguilla, Tortola, Antigua, Montserrat, Barbados) — expect English surnames inside Spanish Dominican Registro Civil.',
    },
    'ancon': {
        'modern_name': 'Ancón, Panama (former US Panama Canal Zone)',
        'colonial_era': 'US Panama Canal Zone (1903–1979) — Administrative & Hospital Center',
        'note': 'Site of Ancon/Gorgas Hospital and ICC Silver Roll administration; search NARA RG 185 & Canal Zone vital records (1904–1979).',
    },
    'cristobal': {
        'modern_name': 'Cristóbal (Colón), Panama (former US Panama Canal Zone)',
        'colonial_era': 'Atlantic terminus of the Panama Canal Zone (Silver Roll districts: Silver City, Folk\'s River, Mount Hope)',
        'note': 'Search NARA RG 185, 1912–1940 Canal Zone censuses, and Colón/Mount Hope cemetery & parish registers.',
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


def cmd_wikidata_caribbean_places(args: argparse.Namespace) -> dict[str, Any]:
    """Resolve Caribbean islands, parishes & colonial names via Wikidata MediaWiki API."""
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

    norm_key = strip_accents(query).lower()
    hist_note = CARIBBEAN_PLACE_NOTES.get(query.lower()) or CARIBBEAN_PLACE_NOTES.get(norm_key)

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

    langs = 'en|fr|es|nl|da|ht|pap|pt|de'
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
        'languages_fetched': langs.split('|'),
        'search_url': search_url,
        'entity_url': ent_url,
        'historical_crosswalk_note': hist_note,
        'returned': len(places),
        'places': places,
    }


# =============================================================================
# 6. Deterministic Forensic Analyzer (decode-caribbean-naming)
# =============================================================================

AKAN_WEST_INDIAN_DAY_NAMES: dict[str, dict[str, str]] = {
    'quashie': {'akan': 'Kwasi (Sunday, male)', 'female_pair': 'Quasheba / Akosua', 'note': 'Very common in Jamaica/Barbados/Leeward T 71 slave registers & Anansi/Creole folklore before Christian baptism.'},
    'kwasi': {'akan': 'Kwasi (Sunday, male)', 'female_pair': 'Akosua / Quasheba', 'note': 'Akan Sunday day-name; also spelled Quashie, Quashee, Quassi, Kwassi.'},
    'quasheba': {'akan': 'Akosua (Sunday, female)', 'male_pair': 'Quashie / Kwasi', 'note': 'Recorded in Jamaican/BWI registers as Quasheba, Coosheba, Quashee.'},
    'cudjoe': {'akan': 'Kwadwo (Monday, male)', 'female_pair': 'Juba / Adwoa', 'note': 'Famous Maroon & BWI day-name; also spelled Cudjo, Codjo, Cojo, Kodjo.'},
    'cudjo': {'akan': 'Kwadwo (Monday, male)', 'female_pair': 'Juba / Adwoa', 'note': 'Variant of Cudjoe (Monday-born male).'},
    'juba': {'akan': 'Adwoa (Monday, female)', 'male_pair': 'Cudjoe / Kwadwo', 'note': 'Also spelled Jubba, Ajuba, Juba in Jamaica/Barbados/US Southern registers.'},
    'cubbenah': {'akan': 'Kwabena (Tuesday, male)', 'female_pair': 'Beneba / Abenaa', 'note': 'Also spelled Cobena, Cubena, Cubbenah, Quabina.'},
    'cubena': {'akan': 'Kwabena (Tuesday, male)', 'female_pair': 'Beneba / Abenaa', 'note': 'Variant of Cubbenah (Tuesday-born male).'},
    'beneba': {'akan': 'Abenaa (Tuesday, female)', 'male_pair': 'Cubbenah / Kwabena', 'note': 'Also spelled Beneeba, Bena, Beneba.'},
    'quaco': {'akan': 'Kwaku (Wednesday, male)', 'female_pair': 'Cuba / Akua', 'note': 'Also spelled Quako, Kwaku, Coaco; Suriname Dutch spelling: Quassie / Kwaku.'},
    'cuba': {'akan': 'Akua (Wednesday, female)', 'male_pair': 'Quaco / Kwaku', 'note': 'In BWI enslaved registers, "Cuba" was usually the Akan Wednesday female name Akua, not the island.'},
    'quao': {'akan': 'Yaw / Kwaw (Thursday, male)', 'female_pair': 'Abba / Yaa', 'note': 'Also spelled Quaw, Quow, Yao; prominent Maroon/Suriname day-name.'},
    'abba': {'akan': 'Yaa / Aba (Thursday, female)', 'male_pair': 'Quao / Yaw', 'note': 'Also spelled Aba, Abbab, Yaa.'},
    'cuffee': {'akan': 'Kofi (Friday, male)', 'female_pair': 'Phibba / Afia', 'note': 'Also spelled Cuffy, Cuffey, Coffy, Kofi, Koffi (e.g., 1763 Berbice leader Cuffy).'},
    'cuffy': {'akan': 'Kofi (Friday, male)', 'female_pair': 'Phibba / Afia', 'note': 'Variant of Cuffee (Friday-born male).'},
    'phibba': {'akan': 'Afia / Efua (Friday, female)', 'male_pair': 'Cuffee / Kofi', 'note': 'Also spelled Phibbah, Phibby, Pheba, Fibba, Afiba.'},
    'phibbah': {'akan': 'Afia / Efua (Friday, female)', 'male_pair': 'Cuffee / Kofi', 'note': 'Variant of Phibba (Friday-born female).'},
    'quamin': {'akan': 'Kwame (Saturday, male)', 'female_pair': 'Mimba / Amma', 'note': 'Also spelled Quamina, Kwame, Quame (e.g., 1823 Demerara deacon Quamina).'},
    'quamina': {'akan': 'Kwame (Saturday, male)', 'female_pair': 'Mimba / Amma', 'note': 'Variant of Quamin (Saturday-born male).'},
    'mimba': {'akan': 'Amma / Ama (Saturday, female)', 'male_pair': 'Quamin / Kwame', 'note': 'Also spelled Mimba, Memba, Amma.'},
}

YARD_PET_NAME_PATTERNS: dict[str, str] = {
    'boycie': 'Common BWI yard/pet name for a son (formal civil/RGD record will carry a distinct baptismal given name like Cyril, Percival, George, or Samuel).',
    'busha': 'Jamaican/BWI estate overseer/pet nickname — check formal baptismal names on civil/church rolls.',
    'tantie': 'Caribbean Creole honorific for aunt / older respected woman ("Tantie" + nickname); never a formal given name in RGD.',
    'macca': 'Jamaican/BWI yard nickname; not a formal baptismal name.',
    'baboo': 'Indo-Caribbean / BWI affectionate nickname (from Bhojpuri "Babu"); civil birth certificate will show formal Hindu/Muslim/Christian name.',
    'son-son': 'Common Caribbean pet name (doubled diminutive); check formal civil birth record by parents\' names & exact birth year/parish.',
    'sonson': 'Common Caribbean pet name (doubled diminutive); check formal civil birth record by parents\' names & exact birth year/parish.',
    'pops': 'Informal Caribbean elder/family nickname.',
    'papa': 'Informal Caribbean elder/family nickname or prefix.',
    'miss lou': 'Honorific + shortened nickname style (civil record uses full formal given name).',
    'dada': 'Caribbean/Indo-Caribbean pet nickname.',
    'babs': 'Informal Caribbean feminine nickname (often Barbara or Babette).',
    'junie': 'Informal Caribbean pet name (often Junior or June).',
    'sonny': 'Very common Caribbean/Guyanese/Trinidadian pet name used for a lifetime instead of the legal RGD birth-certificate given name!',
    'boysie': 'Very common Caribbean/Trinidadian/Jamaican pet name ("Boysie") — civil birth certificate almost always has a different legal given name.',
    'girlie': 'Very common Caribbean/BWI pet name — civil birth certificate almost always has a different legal given name.',
    'baby': 'Informal yard name / delayed-registration placeholder when child was unbaptized at registration.',
}

EMPIRE_EMANCIPATION_RULES: dict[str, dict[str, str]] = {
    'british-west-indies': {
        'emancipation_dates': '1 Aug 1834 (Slavery Abolition Act 1833) -> Apprenticeship 1834-1838 -> Full Emancipation 1 Aug 1838 (Antigua & Bermuda bypassed apprenticeship on 1 Aug 1834)',
        'surname_mechanism': 'No single state-mandated surname ledger. Freedpeople selected surnames from diverse sources: an earlier or current enslaver, a father\'s surname, a plantation/parish name, a respected historical/biblical figure, or an occupational/freedom name.',
        'primary_bridge': 'UK TNA T 71 Slave Registers (1813-1834) + UCL Legacies of British Slavery + Anglican/Moravian/Baptist/Methodist marriage & baptismal registers (1834-1845).',
    },
    'french-antilles-guyane': {
        'emancipation_dates': '27 Apr 1848 Decree (proclaimed May-June 1848 in Martinique, Guadeloupe & French Guiana)',
        'surname_mechanism': 'State-recorded 1848 Registres d\'Individualité (ANOM) assigned fixed hereditary surnames (often distinct classical, geographical, occupational, or newly coined names; French commissioners frequently barred copying the enslaver\'s exact surname) and linked them to former single slave names, mothers, and plantations.',
        'primary_bridge': 'ANOM 1848 Registres d\'Individualité + État Civil (Guadeloupe, Martinique, Guyane).',
    },
    'haiti-saint-domingue': {
        'emancipation_dates': 'Aug-Oct 1793 (Sonthonax abolition in Saint-Domingue), 4 Feb 1794 (French Convention), 1801 Constitution, 1 Jan 1804 (Haitian Independence)',
        'surname_mechanism': 'Earliest Caribbean emancipation — freedpeople adopted French, Creole, African-derived, or revolutionary names three decades before British emancipation; refugees fleeing 1791-1809 to Santiago de Cuba and New Orleans (1809) often appear with "f.m.c." / "f.w.c." status markers and "dit" aliases.',
        'primary_bridge': 'ANOM pre-1804 Saint-Domingue État Civil & Notariat + 1825 Indemnity + Cuba/New Orleans 1809 refugee registers.',
    },
    'danish-usvi': {
        'emancipation_dates': '3 July 1848 (Governor Peter von Scholten proclamation at Frederiksted, St. Croix)',
        'surname_mechanism': 'Gradual transition from single names / plantation tags to fixed surnames across 1848-1860; many adopted Danish/Moravian/English/Dutch-creole surnames.',
        'primary_bridge': 'FREE Danish Rigsarkivet (sa.dk) 1835-1911 censuses (1841/1846/1850/1855/1860/1870/1880/1901/1911) + St. Thomas/St. Croix/St. John church books.',
    },
    'dutch-caribbean-suriname': {
        'emancipation_dates': '1 July 1863 (Keti Koti / Emancipation across Suriname, Curacao, Aruba, Bonaire, Sint Maarten, Statia & Saba)',
        'surname_mechanism': 'Official Emancipatieregisters / Borderellen assigned fixed legal surnames on 1 July 1863 directly beside the enslaved single name and Slavenregister entry. Authorities generally prohibited taking the current owner\'s exact surname — producing anagrammed/inverted surnames, Dutch/nature words, or plantation references.',
        'primary_bridge': 'OpenArchieven.nl Suriname Slavenregisters & 1863 Emancipatieregister + Nationaal Archief Curacao / The Hague.',
    },
    'spanish-caribbean': {
        'emancipation_dates': 'Puerto Rico: 22 Mar 1873 (3-yr liberta/o contracts until 1876); Cuba: 1870 Moret Law -> 1880 Patronato -> 7 Oct 1886 final abolition',
        'surname_mechanism': 'Dual-surname (apellido paterno + materno) convention; formerly enslaved individuals frequently received a single maternal apellido, a devotional surname (de Jesús, de la Cruz), or a former owner\'s surname recorded in libros de pardos y morenos & 1870 Moret Law slave registries.',
        'primary_bridge': '1870 Moret Law Registros de Esclavos + Catholic parish libros de pardos y morenos + Registro Civil (1885+).',
    },
}

INDO_CARIBBEAN_SURNAME_PATTERNS: dict[str, dict[str, Any]] = {
    'persaud': {'origin': 'North Indian (Prasad) — Guyanese/Trinidadian English phonetic shift', 'variants': ['Persaud', 'Persad', 'Prasad', 'Parshad', 'Parashad'], 'note': 'Classic Indo-Guyanese/Indo-Trinidadian spelling of Prasad; 19th-c. Immigration Passes often show a single given name like "Ramprasad".'},
    'persad': {'origin': 'North Indian (Prasad) — Trinidadian phonetic shift', 'variants': ['Persad', 'Persaud', 'Prasad', 'Parshad'], 'note': 'Common in Trinidad & Jamaica; bridge to Calcutta/Madras Emigration Passes via ship name & father\'s name.'},
    'rampersad': {'origin': 'North Indian (Ramprasad)', 'variants': ['Rampersad', 'Rampersaud', 'Ramprasad', 'Ramparshad'], 'note': 'Single ancestral given name that froze into a hereditary Indo-Caribbean surname.'},
    'rampersaud': {'origin': 'North Indian (Ramprasad)', 'variants': ['Rampersaud', 'Rampersad', 'Ramprasad'], 'note': 'Standard Guyanese spelling of Ramprasad.'},
    'maharaj': {'origin': 'North Indian Brahmin title ("Great King" / priest)', 'variants': ['Maharaj', 'Maharajh', 'Maraj', 'Maharadj'], 'note': 'In Suriname spelled "Maharadj" (Dutch phonetic); in Trinidad/Guyana "Maharaj"/"Maraj". Never assume all Maharaj families share one ancestor.'},
    'singh': {'origin': 'North Indian Rajputs/Kshatriya/Sikh/Bhojpuri title', 'variants': ['Singh', 'Sing', 'Singhh'], 'note': 'High-collision surname in Trinidad, Guyana, Jamaica & Suriname — always pair with father\'s name, zila (district), village, and ship name on the Emigration Pass.'},
    'ramnarine': {'origin': 'North Indian (Ramnarayan)', 'variants': ['Ramnarine', 'Ramnarain', 'Ramnarayan', 'Ramnarien'], 'note': 'Note Dutch Suriname spelling "Ramnarien" vs British Caribbean "Ramnarine"/"Ramnarain".'},
    'baksh': {'origin': 'Indo-Caribbean Muslim (Bakhsh)', 'variants': ['Baksh', 'Bux', 'Bakhsh', 'Bakas', 'Baks'], 'note': 'Look for Dutch Suriname variants "Bakas" / "Baks" vs Guyanese/Trinidadian "Baksh" / "Bux".'},
    'sardjoe': {'origin': 'Dutch Suriname Ejaan Lama phonetic spelling of Sarju', 'variants': ['Sardjoe', 'Sarju', 'Sarjoo', 'Sardju'], 'note': 'Dutch "oe" = "u" and "dj" = "j" in Suriname Hindostaanse Immigrantenregisters!'},
    'bissessar': {'origin': 'North Indian (Bisheswar / Vishweshwar)', 'variants': ['Bissessar', 'Bisseswar', 'Bissoessar', 'Bissoon'], 'note': 'Check both British Caribbean (Bissessar) and Suriname Dutch (Bisseswar / Bissoessar).'},
    'sookdeo': {'origin': 'North Indian (Sukhdev / Sukhdeo)', 'variants': ['Sookdeo', 'Sukhdeo', 'Sukhdev', 'Soekdeo'], 'note': 'British Caribbean "oo" matches Dutch Suriname "oe" (Soekdeo).'},
    'moutou': {'origin': 'Tamil South Indian (Muthu) in Guadeloupe/Martinique', 'variants': ['Moutou', 'Moutoussamy', 'Muthu', 'Moothoo'], 'note': 'French Antilles Tamil *engagé* naming pattern (check ANOM Pondicherry/Karikal embarkation & Guadeloupe/Martinique parish rolls).'},
}

CHINESE_CARIBBEAN_SURNAMES: dict[str, dict[str, Any]] = {
    'chin': {'hanzi': '陳 / 錢', 'dialect_note': 'Hakka/Cantonese romanization (Chen/Chan); in Jamaica also appears in "Whole-Name-as-Surname" compounds like Chin Loy, Chin Yee, Chin Quee, Chin Shue!', 'variants': ['Chin', 'Chan', 'Chen', 'Tjin (Suriname)']},
    'chen': {'hanzi': '陳', 'dialect_note': 'Mandarin/Pinyin; in British West Indies usually Chin or Chan, in Suriname Tjin/Tjien, in Cuba Chen.', 'variants': ['Chen', 'Chin', 'Chan', 'Tjin']},
    'wong': {'hanzi': '黃 / 王', 'dialect_note': 'Hakka/Cantonese romanization (Wong/Ng); in Suriname Dutch spelling "Oen" or "Wong"; in Cuba "Wong"/"Huang".', 'variants': ['Wong', 'Ng', 'Huang', 'Oen', 'Wang']},
    'chong': {'hanzi': '張 / 鍾 / 莊', 'dialect_note': 'Very common Jamaican/Trinidadian/Guyanese Hakka spelling (Bao\'an/Dongguan); watch compounds like Chong Qui, Chong Sing.', 'variants': ['Chong', 'Cheong', 'Cheung', 'Chung', 'Tjon (Suriname)']},
    'chung': {'hanzi': '鍾 / 張', 'dialect_note': 'Hakka/Cantonese; watch Jamaican compounds like Chung Fatt, Chung Hing.', 'variants': ['Chung', 'Chong', 'Cheung', 'Tjong (Suriname)']},
    'lee': {'hanzi': '李', 'dialect_note': 'British Caribbean Lee / Ly; Suriname Li / Lie; watch Jamaican/Guyanese compounds like Lee Wah, Lee Loy, Lee Tang.', 'variants': ['Lee', 'Li', 'Lie', 'Ly']},
    'lowe': {'hanzi': '劉 / 羅', 'dialect_note': 'Jamaican Hakka romanization of Lau/Liu or Lo; distinct from British English surname Lowe — verify via parish & Chinese Association records!', 'variants': ['Lowe', 'Lau', 'Liu', 'Liao', 'Lioe (Suriname)']},
    'lyew': {'hanzi': '廖 / 劉', 'dialect_note': 'Distinctive Jamaican Hakka spelling (often Bao\'an county).', 'variants': ['Lyew', 'Liew', 'Liao', 'Lioe']},
    'ho': {'hanzi': '何', 'dialect_note': 'In Guyana/Suriname watch hyphenated full-name compounds like Ho-A-Shoo, Ho-A-Hing, Ho-A-Sjoe!', 'variants': ['Ho', 'He', 'Ho-A-Shoo', 'Ho-A-Sjoe']},
    'tjon': {'hanzi': '張 / 鍾', 'dialect_note': 'Suriname Dutch phonetic spelling (often Tjon-A-Tjoe, Tjon-A-Kiet, Tjon-A-Kon) freezing a 3-syllable Hakka full name as a compound surname.', 'variants': ['Tjon', 'Tjong', 'Chong', 'Chung']},
    'lam': {'hanzi': '林', 'dialect_note': 'Cantonese/Hakka; in Guyana/Trinidad/Jamaica also Lim, Lum, Ling.', 'variants': ['Lam', 'Lim', 'Lum', 'Lin']},
    'chang': {'hanzi': '鄭 / 張', 'dialect_note': 'Hakka/Mandarin; very common in Jamaica & Trinidad (e.g., Changoor? No, Changoor is Indo-Trinidadian — watch homographs!).', 'variants': ['Chang', 'Cheung', 'Chong', 'Zheng', 'Cheng']},
}

CURACAO_SEPHARDIC_SURNAMES: dict[str, dict[str, str]] = {
    'maduro': {'origin': 'Portuguese/Spanish Sephardic (Levy Maduro)', 'hub': 'Curacao (Mikvé Israel-Emanuel & Bet Haim), Aruba, Panama, St. Thomas, Dominican Republic'},
    'senior': {'origin': 'Spanish/Portuguese Sephardic (Senior Coronel)', 'hub': 'Curacao, Coro (Venezuela), Dominican Republic, Amsterdam'},
    'henriquez': {'origin': 'Portuguese/Spanish Sephardic (Cohen Henriquez / Bueno Henriquez)', 'hub': 'Curacao, Aruba, St. Thomas, Panama, Suriname'},
    'capriles': {'origin': 'Sephardic (Curacao & Venezuela/Coro corridor)', 'hub': 'Curacao, Venezuela, Panama'},
    'jesurun': {'origin': 'Portuguese Sephardic (Jessurun / Jesurun Pinto / Lobo)', 'hub': 'Curacao, Amsterdam, Barbados, St. Thomas, New York'},
    'curiel': {'origin': 'Portuguese Sephardic (Nuñes da Costa / Curiel)', 'hub': 'Curacao, Amsterdam, Hamburg, Venezuela'},
    'monsanto': {'origin': 'Portuguese Sephardic', 'hub': 'Curacao, St. Thomas, New Orleans, Suriname'},
    'penso': {'origin': 'Portuguese/Spanish Sephardic', 'hub': 'Curacao, St. Thomas, Venezuela, Panama'},
    'fidanque': {'origin': 'Sephardic (Hamburg -> St. Thomas -> Panama & Curacao)', 'hub': 'St. Thomas, Curacao, Panama, New York'},
    'delvalle': {'origin': 'Sephardic (Delvalle / Del Valle)', 'hub': 'Curacao, St. Thomas, Panama, Jamaica'},
    'de sola': {'origin': 'Sephardic (De Sola / Mendes de Sola)', 'hub': 'Curacao, St. Thomas, Venezuela, Panama, Montreal'},
    'naarden': {'origin': 'Note: Could be Suriname/Dutch Ashkenazi or place-name (Naar = Sephardic; Naarden = Dutch town).', 'hub': 'Netherlands / Suriname'},
    'naar': {'origin': 'Portuguese/Dutch Sephardic', 'hub': 'Curacao, St. Eustatius, Suriname, St. Thomas'},
    'marchena': {'origin': 'Spanish/Portuguese Sephardic', 'hub': 'Curacao, Dominican Republic, Venezuela'},
    'dovale': {'origin': 'Portuguese Sephardic (do Vale / Dovale)', 'hub': 'Curacao, St. Thomas, Jamaica'},
    'osorio': {'origin': 'Portuguese Sephardic (Aboab Osorio)', 'hub': 'Curacao, Amsterdam, Suriname'},
    'cardozo': {'origin': 'Portuguese/Spanish Sephardic (Cardoso / Cardozo)', 'hub': 'Curacao, Nevis, Barbados, St. Thomas, New York'},
    'lindo': {'origin': 'Portuguese/Spanish Sephardic', 'hub': 'Jamaica, Barbados, Curacao, Costa Rica'},
    'belisario': {'origin': 'Sephardic (Mendes Belisario)', 'hub': 'Jamaica, Barbados, London'},
    'da costa': {'origin': 'Portuguese Sephardic (or Luso-Caribbean)', 'hub': 'Jamaica, Barbados, Curacao, Suriname'},
}


def cmd_decode_caribbean_naming(args: argparse.Namespace) -> dict[str, Any]:
    """Deterministic forensic decoder for Caribbean, West Indian & Creole naming patterns."""
    full_name = (args.name or '').strip()
    if not full_name:
        raise ValueError('--name cannot be empty.')
    heritage = (args.heritage or 'all').strip().lower()

    norm_full = strip_accents(full_name).lower()
    raw_tokens = [t for t in re.split(r'[\s,/]+', full_name.strip()) if t]
    norm_tokens = [strip_accents(t).lower().strip('.:;()[]') for t in raw_tokens]

    findings: list[dict[str, Any]] = []
    search_variants: list[str] = [full_name]
    firewalls: list[str] = [
        'ENSLAVER-SURNAME ANTI-MYTH FIREWALL: Post-emancipation Caribbean people chose diverse surnames '
        '(earlier enslavers, fathers\' surnames, plantations, historical/biblical figures, occupations, '
        'or 1848/1863 state-assigned surnames). NEVER blindly assume an ancestor\'s surname equals their last enslaver!'
    ]

    # 1. Check Akan / West Indian day names & yard/pet names
    day_hits = []
    pet_hits = []
    for tok in norm_tokens:
        if tok in AKAN_WEST_INDIAN_DAY_NAMES:
            day_hits.append({'token': tok, **AKAN_WEST_INDIAN_DAY_NAMES[tok]})
        if tok in YARD_PET_NAME_PATTERNS:
            pet_hits.append({'token': tok, 'note': YARD_PET_NAME_PATTERNS[tok]})

    if day_hits:
        findings.append({
            'pattern': 'Akan / West Indian Day Name',
            'matches': day_hits,
            'action': 'Expect a Christian baptismal name alongside or replacing this day-name in post-1817 T 71 / parish / emancipation registers.',
        })
    if pet_hits:
        findings.append({
            'pattern': 'West Indian Yard / Pet Name (Informal vs. Legal RGD Name)',
            'matches': pet_hits,
            'action': 'Search civil RGD births by PARENTS\' names, exact parish/district, and birth-year window — never rely solely on the pet name index.',
        })

    # 2. Check Haitian / Saint-Domingue / Louisiana Creole markers (dit, f.m.c., f.w.c., etc.)
    creole_hits = []
    if re.search(r'\bdit\b|\bdite\b', norm_full):
        parts = re.split(r'\s+\bdit(?:e)?\b\s+', full_name, flags=re.I)
        creole_hits.append({
            'marker': 'French / Creole "dit" / "dite" alias',
            'components': parts,
            'note': 'Either component (before or after "dit") could become the sole hereditary surname in later generations or US/Cuban records.',
        })
        for p in parts:
            if p.strip():
                search_variants.append(p.strip())
    for code, desc in (
        ('f.m.c.', 'Free Man of Color (homme de couleur libre, h.c.l.)'),
        ('f.w.c.', 'Free Woman of Color (femme de couleur libre, f.c.l.)'),
        ('h.c.l.', 'Homme de couleur libre (free man of color)'),
        ('f.c.l.', 'Femme de couleur libre (free woman of color)'),
        ('fmc', 'Free Man of Color (f.m.c.)'),
        ('fwc', 'Free Woman of Color (f.w.c.)'),
    ):
        if code in norm_full:
            creole_hits.append({
                'marker': code,
                'meaning': desc,
                'note': 'Strong signal for pre-1804 Saint-Domingue free people of color or 1791-1809 refugees in Santiago de Cuba, New Orleans, Charleston, Savannah, or Baltimore.',
            })
    if any(
        t in ('toussaint', 'dessalines', 'jean-baptiste', 'jean-jacques', 'jean-louis', 'pierre-louis', 'saint-juste', 'st', 'saint')
        for t in norm_tokens
    ) or re.search(r'\b(?:jean|pierre|marie|louis|anne|saint|st)-[a-z]+', norm_full):
        creole_hits.append({
            'marker': 'French / Haitian Creole compound or saint-name structure',
            'note': 'In Haitian, Martinican, Guadeloupean, and Saint-Domingue Creole records, compound names (Jean-Baptiste, Pierre-Louis, St. Juste) frequently swap given/surname order across French, Spanish (Cuba 1791-1809), and English (Louisiana/US) clerks.',
        })
    if creole_hits:
        findings.append({
            'pattern': 'Haitian / Saint-Domingue / Francophone Creole Naming',
            'matches': creole_hits,
        })

    # 3. Check Indo-Caribbean (Girmitiya) patterns
    indo_hits = []
    for tok in norm_tokens:
        if tok in INDO_CARIBBEAN_SURNAME_PATTERNS:
            info = INDO_CARIBBEAN_SURNAME_PATTERNS[tok]
            indo_hits.append({'token': tok, **info})
            search_variants.extend(info['variants'])
    if indo_hits:
        findings.append({
            'pattern': 'Indo-Caribbean (Girmitiya / Hindostaanse / Engagé) Naming',
            'matches': indo_hits,
            'action': (
                'Bridge from fixed Caribbean surname back to the single given name + father\'s name + '
                'India zila (district) + ship name on British Guiana/Trinidad/Jamaica Emigration Passes '
                'or Suriname OpenArchieven.nl Hindostaanse Immigrantenregisters.'
            ),
        })

    # 4. Check Chinese-Caribbean patterns (including "Whole-Name-as-Surname" hyphenated compounds)
    chinese_hits = []
    hyphen_a_match = re.search(r'\b([a-z]+-a-[a-z]+)\b', norm_full, flags=re.I)
    if hyphen_a_match or any(tok in CHINESE_CARIBBEAN_SURNAMES for tok in norm_tokens):
        for tok in norm_tokens:
            if tok in CHINESE_CARIBBEAN_SURNAMES:
                info = CHINESE_CARIBBEAN_SURNAMES[tok]
                chinese_hits.append({'token': tok, **info})
                search_variants.extend(info['variants'])
        if hyphen_a_match:
            comp_tok = hyphen_a_match.group(1)
            chinese_hits.append({
                'token': comp_tok,
                'dialect_note': 'WHOLE-NAME-AS-SURNAME COMPOUND (e.g., Ho-A-Shoo, Tjon-A-Tjoe, Chin-A-Kiet): A 3-syllable Hakka/Cantonese personal name froze into a hereditary hyphenated surname in Guyana/Suriname!',
                'variants': [comp_tok.replace('-', ' '), comp_tok.split('-')[0]],
            })
            search_variants.extend([comp_tok.replace('-', ' '), comp_tok.split('-')[0]])
    if chinese_hits:
        findings.append({
            'pattern': 'Chinese-Caribbean (Hakka / Cantonese / Suriname / Cuban) Naming',
            'matches': chinese_hits,
            'action': 'Test both Western order (Given + Surname) and traditional Chinese order (Surname + Given), plus Hakka vs Dutch vs Spanish romanizations.',
        })

    # 5. Check Curacao / St. Thomas / Suriname Sephardic & Papiamentu clues
    seph_hits = []
    for tok in norm_tokens:
        if tok in CURACAO_SEPHARDIC_SURNAMES:
            seph_hits.append({'token': tok, **CURACAO_SEPHARDIC_SURNAMES[tok]})
    if seph_hits:
        findings.append({
            'pattern': 'Curacao / Dutch Caribbean / Western Sephardic Surname Clue',
            'matches': seph_hits,
            'action': 'Check Curacao Mikvé Israel-Emanuel & Bet Haim records, KB Delpher (`delpher-dutch-caribbean --region sephardic-curacao`), St. Thomas, Suriname Jodensavanne, and Coro (Venezuela) / Panama links.',
        })

    # 6. Papiamentu / Dutch-Caribbean orthographic variant expansion
    if heritage in ('all', 'dutch-caribbean-suriname', 'curacao-sephardic'):
        pap_variants: list[str] = []
        last_tok = raw_tokens[-1] if raw_tokens else full_name
        last_low = strip_accents(last_tok).lower()
        if 'oe' in last_low:
            pap_variants.append(re.sub('oe', 'u', last_low, flags=re.I).title())
        if 'u' in last_low and 'oe' not in last_low:
            pap_variants.append(re.sub('u', 'oe', last_low, flags=re.I).title())
        if 'dj' in last_low:
            pap_variants.append(re.sub('dj', 'j', last_low, flags=re.I).title())
        if 'sj' in last_low:
            pap_variants.append(re.sub('sj', 'sh', last_low, flags=re.I).title())
        if 'c' in last_low and heritage in ('dutch-caribbean-suriname', 'curacao-sephardic'):
            pap_variants.append(re.sub(r'c(?=[aou])', 'k', last_low, flags=re.I).title())
        if pap_variants:
            search_variants.extend(pap_variants)

    # Deduplicate search_variants preserving order
    seen_v: set[str] = set()
    dedup_variants: list[str] = []
    for v in search_variants:
        vl = v.strip()
        if vl and vl.lower() not in seen_v:
            seen_v.add(vl.lower())
            dedup_variants.append(vl)

    if heritage == 'all':
        relevant_empires = EMPIRE_EMANCIPATION_RULES
    else:
        empire_map = {
            'british-west-indies': ['british-west-indies'],
            'french-haiti-creole': ['french-antilles-guyane', 'haiti-saint-domingue'],
            'danish-usvi': ['danish-usvi'],
            'dutch-caribbean-suriname': ['dutch-caribbean-suriname'],
            'hispanic-cocolo': ['spanish-caribbean', 'british-west-indies'],
            'indo-caribbean': ['british-west-indies', 'dutch-caribbean-suriname', 'french-antilles-guyane'],
            'chinese-caribbean': ['british-west-indies', 'dutch-caribbean-suriname', 'spanish-caribbean'],
            'curacao-sephardic': ['dutch-caribbean-suriname'],
            'panama-limon': ['british-west-indies', 'french-antilles-guyane', 'spanish-caribbean'],
        }
        keys = empire_map.get(heritage, list(EMPIRE_EMANCIPATION_RULES.keys()))
        relevant_empires = {k: EMPIRE_EMANCIPATION_RULES[k] for k in keys}

    return {
        'tool': 'decode-caribbean-naming',
        'input_name': full_name,
        'heritage_filter': heritage,
        'tokens': raw_tokens,
        'findings': findings,
        'orthographic_and_search_variants': dedup_variants,
        'empire_emancipation_surname_rules': relevant_empires,
        'firewalls': firewalls,
        'fallback_note': (
            'If no specialized Akan/Indo/Chinese/Sephardic marker fired, remember that the vast majority of '
            'post-emancipation Caribbean surnames look like ordinary English, Scottish, Irish, French, Spanish, '
            'Dutch, or Danish surnames — always anchor by exact island + parish/quarter + estate/plantation!'
        ) if not findings else None,
    }


# =============================================================================
# 7. Deterministic Comprehensive Island & Corridor Router (route-island)
# =============================================================================

def _make_route(
    title: str,
    empire_timeline: str,
    civil_registration_start: str,
    emancipation_and_slave_registers: dict[str, Any],
    primary_archives: list[dict[str, str]],
    diaspora_bridges: list[str],
    critical_traps: list[str],
    recommended_cli: list[str],
) -> dict[str, Any]:
    return {
        'title': title,
        'empire_timeline': empire_timeline,
        'civil_registration_start': civil_registration_start,
        'emancipation_and_slave_registers': emancipation_and_slave_registers,
        'primary_archives': primary_archives,
        'diaspora_bridges': diaspora_bridges,
        'critical_traps': critical_traps,
        'recommended_cli_commands': recommended_cli,
    }


ISLAND_ROUTES: dict[str, dict[str, Any]] = {
    'jamaica': _make_route(
        title='Jamaica — RGD Spanish Town, Anglican Parishes, T 71, Windrush & Panama/Limón',
        empire_timeline='Spanish (1509–1655) -> English/British Colony (1655–1962) -> Independent (1962)',
        civil_registration_start='1878 (compulsory births & deaths; civil marriages 1880)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 (Apprenticeship 1834–1838; full emancipation 1 Aug 1838)',
            'registers': 'UK TNA T 71 (1817–1832 triennial Jamaica Slave Registers) + UCL Legacies of British Slavery (LBS) estate/compensation claims (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Jamaica Registrar General\'s Department (RGD, Twickenham Park, Spanish Town)', 'status': 'DOCUMENTED', 'detail': '1878+ civil birth, marriage, and death certificates (many pre-1930 books digitized on FamilySearch "Jamaica, Civil Registration, 1880-1999").'},
            {'name': 'Jamaica Archives (Spanish Town) & Island Record Office (Wills, Deeds, Crop Accounts)', 'status': 'DOCUMENTED', 'detail': 'Pre-1878 Anglican parish registers (1660s+), Baptist/Moravian/Wesleyan/Presbyterian rolls, 1943 Census (select parishes/survivors), Manumission books.'},
            {'name': 'UK TNA T 71 / UCL Legacies of British Slavery & UK TNA BT 26 / BT 27 Windrush Manifests', 'status': 'DOCUMENTED', 'detail': 'Bridge 1817–1832 enslaved mothers/children and 1948–1971 UK Windrush arrivals (Empire Windrush 22 June 1948).'},
            {'name': 'Official UK Gazettes / Internet Archive (Handbook of Jamaica) / NARA Catalog v3', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-caribbean`, `ia-caribbean`, and `nara-caribbean-panama`.'},
        ],
        diaspora_bridges=['Panama Canal (1880s & 1904–1914 Silver Roll)', 'Puerto Limón Costa Rica (1872–1940s)', 'Cuba sugar mills (Camagüey/Oriente 1910s–1930s)', 'UK Windrush Generation (1948–1971)', 'Harlem/NYC & Miami arrivals (NARA RG 85)'],
        critical_traps=[
            'Yard/pet names ("Sonny", "Boysie", "Phibba") differ from legal RGD birth-certificate names — verify by parents & parish.',
            '1907 Kingston earthquake & fire damaged some Kingston city files, though RGD Spanish Town duplicates largely survived.',
            'Do not assume an ancestor\'s surname equals their 1834/1838 enslaver\'s surname.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Jamaica" --scope jamaica-cayman --limit 5',
            'ia-caribbean --query "Handbook of Jamaica" --scope caribbeana-bwi-almanacs --limit 5',
            'nara-caribbean-panama --query "Jamaica" --scope panama-canal-silver-roll --limit 5',
        ],
    ),
    'barbados': _make_route(
        title='Barbados — BDA Black Rock, 1637+ Anglican Parishes, T 71 & Panama Silver Roll',
        empire_timeline='English/British Colony continuously (1627–1966; NEVER changed imperial hands) -> Independent (1966)',
        civil_registration_start='1885–1891 (Registration Act 1890; Anglican baptisms/burials extend back to 1637!)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 (Apprenticeship 1834–1838; full emancipation 1 Aug 1838)',
            'registers': 'UK TNA T 71 (1817–1834 Barbados Slave Registers) + Barbados Department of Archives (BDA) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Barbados Department of Archives (BDA, Black Rock, St. Michael)', 'status': 'DOCUMENTED', 'detail': 'Anglican parish registers (1637+ — among the deepest continuous records in the Americas!), wills/deeds (RB series), Moravian/Methodist books, and Monumental Inscriptions.'},
            {'name': 'FamilySearch "Barbados Church Records, 1637-1887" & Registration Office (Bridgetown)', 'status': 'DOCUMENTED', 'detail': 'Heavily indexed/microfilmed parish baptisms, marriages & burials across all 11 parishes.'},
            {'name': 'NARA RG 185 Isthmian Canal Commission Silver Roll & UK TNA BT 26 Windrush', 'status': 'DOCUMENTED', 'detail': '~20,000+ Barbadians contracted directly for the 1904–1914 Panama Canal ("Panama Money") — huge bridge!'},
            {'name': 'Official UK Gazettes & Internet Archive (Oliver\'s Monumental Inscriptions / Barbados)', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-caribbean` and `ia-caribbean`.'},
        ],
        diaspora_bridges=['Panama Canal Silver Roll (1904–1914, largest single island workforce)', 'Guyana & Trinidad 19th-c. migration', 'UK Windrush (London Transport/NHS)', 'NYC/Boston arrivals'],
        critical_traps=[
            'Barbados never had large uncultivated Crown lands — post-1838 freedpeople frequently remained in the same parish or emigrated to Panama, Trinidad, or Guyana.',
            '11 parishes (St. Michael, Christ Church, St. Philip, St. George, St. John, St. James, St. Thomas, St. Peter, St. Lucy, St. Andrew, St. Joseph) are key search anchors.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Barbados" --scope barbados-windward --limit 5',
            'nara-caribbean-panama --query "Barbados" --scope panama-canal-silver-roll --limit 5',
            'ia-caribbean --query "Barbados" --scope caribbeana-bwi-almanacs --limit 5',
        ],
    ),
    'trinidad': _make_route(
        title='Trinidad — Spanish Cabildo, French Creole, Girmitiya Indenture (1845–1917) & T 71',
        empire_timeline='Spanish (1498–1797; 1783 Cedula of Population drew French planters & free/enslaved Creoles) -> British (1797–1962) -> Independent (1962)',
        civil_registration_start='1848 (Registrar General, Port of Spain — very early civil registration!)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1813 Trinidad Slave Register was the FIRST Crown Colony register in the BWI! 1813–1834) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Registrar General\'s Department (Port of Spain) & National Archives of Trinidad and Tobago (NATT)', 'status': 'DOCUMENTED', 'detail': '1848+ civil BDM, General Register of Indian Immigrants (1845–1917, ~143,939 arrivals with ship, father, caste & India zila/thana!), Chinese arrivals, and Cocoa Panyol/Venezuelan records.'},
            {'name': 'Archdiocese of Port of Spain & Anglican/Presbyterian (Canadian Mission) Registers', 'status': 'DOCUMENTED', 'detail': 'Pre-1848 Spanish/French Catholic parish books (Port of Spain Cathedral, San Fernando, Arima) + Canadian Presbyterian mission schools/baptisms for Indo-Trinidadians.'},
            {'name': 'UK TNA T 71 (1813–1834) & UK TNA BT 26 Windrush', 'status': 'DOCUMENTED', 'detail': '1813 Trinidad T 71 register gives African country/nation, color, age, and maternal links.'},
            {'name': 'Official UK Gazettes & Internet Archive', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-caribbean --scope trinidad-guyana` and `ia-caribbean`.'},
        ],
        diaspora_bridges=['French Creole arrivals from Grenada, Martinique, Guadeloupe & St. Lucia (1783–1830s)', 'Venezuelan "Cocoa Panyols" (Paria Peninsula)', 'Barbados/Grenada/St. Vincent oilfield & urban migration', 'UK Windrush & Toronto/NYC'],
        critical_traps=[
            'Remember Trinidad and Tobago kept SEPARATE records until their 1889–1899 administrative union!',
            '1845–1917 Indo-Trinidadian Immigration Passes use single North Indian names + father\'s name before fixed surnames solidified.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Trinidad" --scope trinidad-guyana --limit 5',
            'ia-caribbean --query "Trinidad" --limit 5',
        ],
    ),
    'tobago': _make_route(
        title='Tobago — Courland/Dutch/French/British Registers & Pre-1899 Separate Archive',
        empire_timeline='Contested Courland/Dutch/French/British -> British (1814) -> Federated with Trinidad (1889/1899)',
        civil_registration_start='1868 (separate Tobago civil registration before 1899 Trinidad union)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1819–1834 Tobago Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Tobago Trust / Scarborough Archives & NATT (Port of Spain)', 'status': 'DOCUMENTED', 'detail': '1868+ civil vital registers, Moravian (Montgomery/Moriah) & Anglican (St. Andrew Scarborough) parish books, and pre-1899 land deeds.'},
            {'name': 'UK TNA T 71 (1819–1834) & UK Gazettes', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'Estate & slave registers in Kew T 71; Gazette notices via `uk-gazette-caribbean`.'},
        ],
        diaspora_bridges=['Trinidad (post-1889 internal migration)', 'Barbados & Grenada links', 'UK Windrush'],
        critical_traps=['Always search Tobago separately from Trinidad for pre-1899 civil, parish, and T 71 records.'],
        recommended_cli=[
            'uk-gazette-caribbean --query "Tobago" --scope trinidad-guyana --limit 5',
            'ia-caribbean --query "Tobago" --limit 5',
        ],
    ),
    'guyana': _make_route(
        title='Guyana (British Guiana) — Dutch Essequibo/Demerara/Berbice, T 71 & Girmitiya/Madeiran/Chinese Passes',
        empire_timeline='Dutch Colonies of Essequibo, Demerara & Berbice (1616–1796/1803) -> United British Guiana (1831–1966) -> Independent (1966)',
        civil_registration_start='1869 (General Register Office, Georgetown; pre-1869 Dutch Reformed, Anglican, Catholic, Lutheran, & Moravian)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1832 Berbice & Demerara-Essequibo Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Walter Rodney National Archives of Guyana (Georgetown) & Guyana GRO', 'status': 'DOCUMENTED', 'detail': '1869+ civil BDM, ~238,900 Indian Girmitiya Immigration Registers (1838–1917, ship/father/zila/village!), ~31,000 Portuguese Madeiran (1835+) & ~14,000 Chinese (1853+) indenture registers!'},
            {'name': 'Nationaal Archief (The Hague) & KB Delpher (Pre-1814 Dutch Essequibo/Demerara/Berbice)', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'Pre-1814 Dutch planter/colonist/WIC records in The Hague and `delpher-dutch-caribbean` (`Demerara`, `Berbice`, `Essequebo`).'},
            {'name': 'UK TNA T 71 & Official UK Gazettes', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'T 71 slave registers & Demerara/Berbice estates (`uk-gazette-caribbean`).'},
        ],
        diaspora_bridges=['Suriname border (Corentyne River / Nickerie)', 'Madeira -> Demerara (1835+)', 'UK, Toronto, NYC (Richmond Hill/Queens) post-1960s diaspora'],
        critical_traps=[
            'Check Demerara/Essequibo SEPARATELY from Berbice prior to the 1831 union.',
            'Guyanese Chinese "Whole-Name-as-Surname" compounds (Ho-A-Shoo, Tang-A-Foo) and Indo-Guyanese "Persaud" spellings require `decode-caribbean-naming`.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Demerara OR Berbice" --scope trinidad-guyana --limit 5',
            'delpher-dutch-caribbean --query "Demerara" --region all-dutch-caribbean --raw --year-min 1780 --year-max 1860 --limit 5',
            'ia-caribbean --query "British Guiana" --limit 5',
        ],
    ),
    'bahamas': _make_route(
        title='Bahamas — 1783 Loyalist Plantations, Liberated Africans, T 71 & Key West/Miami Bridge',
        empire_timeline='British Colony (1648/1718–1973; Spanish brief 1782–83) -> Independent (1973)',
        civil_registration_start='1850 (Registrar General\'s Department, Nassau — early BWI civil registration!)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1822–1834 Bahamas Slave Registers — incl. Out Islands & Turks & Caicos) + Liberated Africans (TNA CO 23 / SlaveVoyages African Names Database) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Department of Archives (Nassau) & Registrar General\'s Department (1850+)', 'status': 'DOCUMENTED', 'detail': 'Civil BDM (1850+, widely filmed on FamilySearch), Loyalist land grants (1783–1790s from Georgia/Carolinas/East Florida!), wills & deeds.'},
            {'name': 'UK TNA T 71 & CO 23 Liberated African Registers (1811–1860)', 'status': 'DOCUMENTED', 'detail': 'Thousands of Africans rescued from intercepted illegal slave vessels settled in Carmichael, Adelaide, Gambier & Fox Hill (check SlaveVoyages African Names Database!).'},
            {'name': 'NARA RG 36/85 (Key West, Miami & Florida Bahamian Arrivals)', 'status': 'VERIFIED', 'detail': 'Massive 19th–early 20th c. Out Island -> Key West ("Conchs") & Coconut Grove/Miami maritime migration (`nara-caribbean-panama`).'},
        ],
        diaspora_bridges=['1783 Loyalist enslavers + enslaved people from SC, GA, East Florida & NY', 'Key West & Coconut Grove/Miami (1830s–1920s)', 'Turks & Caicos (attached to Bahamas prior to 1848)'],
        critical_traps=[
            'Black Bahamian lineages may trace to 1783 Loyalist arrivals from US South OR 1811–1860 Liberated Africans rescued at sea!',
            'Pre-1848 Turks & Caicos records sit under Bahamas jurisdiction.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Bahamas" --scope leeward-bahamas-bermuda --limit 5',
            'nara-caribbean-panama --query "Bahamas Key West" --scope key-west-ny-nola-arrivals --limit 5',
        ],
    ),
    'belize': _make_route(
        title='Belize (British Honduras) — Baymen, Creole, Garifuna (1802–1832) & Belize RGD',
        empire_timeline='British Settlement of Honduras / Baymen (1638–1862) -> Colony of British Honduras (1862–1981) -> Independent Belize (1981)',
        civil_registration_start='1885 (Vital Statistics Unit / General Registry, Belize City)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838 (note unique 1834 Belize Slave Register)',
            'registers': 'UK TNA T 71 (1834 British Honduras Slave Register) + Belize Archives & Records Service (Belmopan) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Belize Archives and Records Service (Belmopan) & Vital Statistics Unit (Belize City)', 'status': 'DOCUMENTED', 'detail': '1885+ civil BDM, Anglican St. John\'s Cathedral (1812+ Belize City), Catholic/Methodist registers, Garifuna coastal parishes (Dangriga/Stann Creek, Punta Gorda), and 1847–1901 Caste War of Yucatán refugee records in Corozal/Orange Walk.'},
            {'name': 'UK TNA T 71 (1834) & Official UK Gazettes', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'T 71 register + colonial notices via `uk-gazette-caribbean`.'},
        ],
        diaspora_bridges=['Garifuna arrival from St. Vincent via Roatán, Honduras (1802–1832, Garifuna Settlement Day 19 Nov 1832)', 'Honduras/Guatemala coastal links & Mosquito Shore evacuation (1787)', 'Chicago, Los Angeles & NYC Belizean diaspora'],
        critical_traps=[
            '1931 and 1961 (Hurricane Hattie) hurricanes damaged coastal records in Belize City/Dangriga — check surviving duplicate parish and Belmopan archive books.',
            'Garifuna families carry Hispanicized/Francophone surnames from St. Vincent & Central America (Arzú, Palacio, Castillo, Ramos, Lambey).',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "British Honduras OR Belize" --scope leeward-bahamas-bermuda --limit 5',
            'ia-caribbean --query "British Honduras" --limit 5',
        ],
    ),
    'bermuda': _make_route(
        title='Bermuda — 1619+ Parish Registers, Immediate 1834 Abolition & NARA East Coast Links',
        empire_timeline='English/British Colony (1609/1612–present; British Overseas Territory)',
        civil_registration_start='1866 (Registry General, Hamilton; Anglican parish records extend back to 1619!)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 — Bermuda legislature DECLINED Apprenticeship and enacted IMMEDIATE emancipation on 1 Aug 1834!',
            'registers': 'UK TNA T 71 (1821–1833 Bermuda Slave Registers) + Bermuda Archives (Hamilton) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Bermuda Archives (Government Administration Building, Hamilton) & Registry General (1866+)', 'status': 'DOCUMENTED', 'detail': '1619+ Anglican parish registers across 9 parishes, 1821–1833 Slave Registers, early wills/inventories, *Bermuda Royal Gazette* (1784+!), and *Mercer* / *Hollis Hallett* published abstracts.'},
            {'name': 'Turks & Caicos / Bahamas / Virginia / Carolina Maritime Links', 'status': 'DOCUMENTED', 'detail': 'Bermudian seafarers & enslaved salt-rakers settled Turks & Caicos, Eleuthera (1648), and Virginia/South Carolina.'},
            {'name': 'Official UK Gazettes & Internet Archive (Bermuda Historical Quarterly / Lefroy)', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-caribbean` and `ia-caribbean`.'},
        ],
        diaspora_bridges=['Turks & Caicos salt industry (17th–19th c.)', 'US East Coast maritime (NYC, Boston, Norfolk, Charleston)', 'St. Kitts/Barbados/Azores (Portuguese Madeiran labor in Bermuda 1849+)'],
        critical_traps=[
            'Unlike Jamaica/Barbados, Bermuda had NO 1834–1838 Apprenticeship — full legal emancipation took effect on 1 Aug 1834.',
            'Expect 19th-century Madeiran Portuguese labor arrivals (1849+) alongside British, African, and Native American (17th-c. Pequot/King Philip\'s War captives!) lineages.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Bermuda" --scope leeward-bahamas-bermuda --limit 5',
            'ia-caribbean --query "Bermuda" --scope caribbeana-bwi-almanacs --limit 5',
        ],
    ),
    'antigua-barbuda': _make_route(
        title='Antigua & Barbuda — Immediate 1834 Abolition, Codrington/Moravian Books & Cocolo Bridge',
        empire_timeline='English/British Colony (1632–1981) -> Independent (1981)',
        civil_registration_start='1856 (Civil Registry, St. John\'s; Anglican parishes from 1680s; Moravian Spring Gardens from 1756!)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 — Antigua ALSO bypassed Apprenticeship and granted immediate full emancipation on 1 Aug 1834!',
            'registers': 'UK TNA T 71 (1817–1832 Antigua & Barbuda Slave Registers) + UCL LBS + Codrington/Bethell Estate papers (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'National Archives of Antigua and Barbuda (St. John\'s) & Civil Registry (1856+)', 'status': 'DOCUMENTED', 'detail': '1856+ civil BDM, Anglican St. John/St. Paul/St. George/St. Peter/St. Philip/St. Mary registers, and extraordinary Moravian missionary registers (1756+ naming enslaved converts!).'},
            {'name': 'Oliver\'s *History of the Island of Antigua* & *Caribbeana* (Internet Archive)', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean --scope caribbeana-bwi-almanacs`.'},
        ],
        diaspora_bridges=['Dominican Republic & Cuba *Cocolo* sugar migration', 'Panama Canal, Aruba/Curacao refineries, USVI & Harlem NYC'],
        critical_traps=[
            'Barbuda was leased as a single Codrington family estate until 1870 — check Gloucestershire Archives (Codrington papers) and Barbuda parish/T 71 books.',
            'Moravian Church registers (1756+) are often richer for enslaved/early freed families than Anglican rolls.',
        ],
        recommended_cli=[
            'ia-caribbean --query "Antigua" --scope caribbeana-bwi-almanacs --limit 5',
            'uk-gazette-caribbean --query "Antigua" --scope leeward-bahamas-bermuda --limit 5',
        ],
    ),
    'st-kitts-nevis': _make_route(
        title='St. Kitts & Nevis (plus Anguilla) — 1623 BWI Mother Colony, T 71, Cocolos & Windrush',
        empire_timeline='English/British (1623–1983, French partitions on St. Kitts until 1713) -> Independent (1983; Anguilla separated 1967/1980)',
        civil_registration_start='1859 (St. Kitts/Nevis/Anguilla Civil Registry; Anglican/Moravian/Methodist back to 1700s)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1834 St. Christopher, Nevis & Anguilla Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'St. Kitts National Archives (Basseterre) & Nevis Historical & Conservation Society', 'status': 'DOCUMENTED', 'detail': '1859+ civil BDM, Basseterre & Charlestown Anglican/Methodist/Moravian books, Hamilton Estate papers, and pre-1967 Anguilla records.'},
            {'name': 'Oliver\'s *Caribbeana* & *Monumental Inscriptions* (Internet Archive)', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean --scope caribbeana-bwi-almanacs`.'},
        ],
        diaspora_bridges=['Dominican Republic *Cocolo* settlements (San Pedro de Macorís/La Romana)', 'St. Thomas/St. Croix USVI', 'Bermuda (early 1900s)', 'UK Windrush (Slough/Leeds/Birmingham)'],
        critical_traps=[
            'Before 1713, St. Kitts (St. Christopher) was partitioned into French and English quarters — earliest Catholic French entries sit in ANOM.',
            'Anguilla records prior to 1967–1980 are intertwined with St. Kitts administration.',
        ],
        recommended_cli=[
            'ia-caribbean --query "St. Kitts OR Nevis OR Christopher" --scope caribbeana-bwi-almanacs --limit 5',
            'uk-gazette-caribbean --query "Nevis OR Kitts" --scope leeward-bahamas-bermuda --limit 5',
        ],
    ),
    'montserrat': _make_route(
        title='Montserrat — Irish/Afro-Montserratian Lineages, T 71 & 1995 Volcanic Evacuation',
        empire_timeline='English/British Colony (1632–present, settled initially by Irish Catholics from St. Kitts & Virginia; British Overseas Territory)',
        civil_registration_start='1862 (Registrar General; Anglican St. Anthony/St. Peter/St. George)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1831 Montserrat Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Montserrat Public Library / National Trust (Brades) & British Library Endangered Archives (EAP)', 'status': 'DOCUMENTED', 'detail': 'Surviving Plymouth civil/parish volumes evacuated after 1995 Soufrière Hills eruption (partial digitization via BL EAP!).'},
            {'name': 'Oliver\'s *Caribbeana* & UK Gazettes', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean` and `uk-gazette-caribbean`.'},
        ],
        diaspora_bridges=['Dominican Republic *Cocolos*', 'Antigua & USVI', 'UK Windrush & post-1995 evacuation to UK (London/Birmingham)'],
        critical_traps=[
            'Irish surnames (`Ryan`, `Daly`, `Tuitt`, `Galloway`, `Furlonge`, `Cassell`, `Sweeney`, `Kirwan`) are ubiquitous among Afro-Montserratians from 17th-c. Irish settlers/enslavers — verify via T 71 & parishes.',
            '1995 volcanic destruction of Plymouth forced emergency evacuation of court/civil archives to Brades.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Montserrat" --scope leeward-bahamas-bermuda --limit 5',
            'ia-caribbean --query "Montserrat" --scope caribbeana-bwi-almanacs --limit 5',
        ],
    ),
    'dominica': _make_route(
        title='Dominica — French Catholic Kwéyòl Heritage, British RGD (1860+), T 71 & Kalinago Territory',
        empire_timeline='French settlement -> British (1763, French 1778–1783, British 1783–1978) -> Independent (1978)',
        civil_registration_start='1860 (Civil Registry, Roseau; Catholic Roseau Cathedral & rural French-era parishes)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1832 Dominica Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Dominica Registry (Roseau) & Diocese of Roseau Catholic Parish Books', 'status': 'DOCUMENTED', 'detail': 'Civil BDM (1860+) plus French-language Catholic baptism/marriage books (Roseau, Soufrière, Portsmouth, Grand Bay, Pointe Michel).'},
            {'name': 'UK TNA T 71 & ANOM (French period 1778–1783 / pre-1763)', 'status': 'DOCUMENTED', 'detail': 'Cross-check both British Kew T 71 and French ANOM for 18th-c. transitions.'},
        ],
        diaspora_bridges=['Guadeloupe & Martinique (nearest French neighbors)', 'Trinidad, Venezuela & Panama', 'UK Windrush'],
        critical_traps=[
            'Dominica is an English-official island with deep French Catholic / Kwéyòl naming traditions — check French Catholic parishes even under British rule.',
            'Do not confuse Dominica (Eastern Caribbean) with the Dominican Republic!',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "Dominica" --scope barbados-windward --limit 5',
            'ia-caribbean --query "Dominica" --limit 5',
        ],
    ),
    'st-lucia': _make_route(
        title='St. Lucia — 14 Regime Shifts, French Civil Code Status, Catholic Books & Panama/Cayenne',
        empire_timeline='Alternated 14 times between France & Britain -> British (1814–1979) -> Independent (1979)',
        civil_registration_start='1869 (Civil Status Registry, Castries; retaining Napoleonic Code Civil-influenced Catholic/civil conventions)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1815–1834 St. Lucia Slave Registers) + French ANOM pre-1814 État Civil (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Civil Status Registry (Castries) & Archdiocese of Castries Catholic Parishes', 'status': 'DOCUMENTED', 'detail': '1869+ civil vital records (many digitized on FamilySearch!) + French-era Castries, Soufrière, Vieux Fort, Dennery, Micoud, Choiseul parish books.'},
            {'name': 'UK TNA T 71 (1815–1834) & French ANOM (pre-1814 Sainte-Lucie)', 'status': 'DOCUMENTED', 'detail': '1815 St. Lucia T 71 register captures French-speaking enslaved families immediately after the 1814 cession.'},
        ],
        diaspora_bridges=['French Guiana (Cayenne gold rush) & Martinique', 'Panama Canal Silver Roll (thousands of St. Lucians!)', 'Cuba & UK Windrush'],
        critical_traps=[
            '1948 Castries fire burned major town buildings; check rural parish duplicates, Archdiocese of Castries, and FamilySearch microfilms.',
            'French surnames and Kwéyòl *ti-nom* nicknames coexist with British civil administration.',
        ],
        recommended_cli=[
            'uk-gazette-caribbean --query "St. Lucia" --scope barbados-windward --limit 5',
            'nara-caribbean-panama --query "St. Lucia" --scope panama-canal-silver-roll --limit 5',
        ],
    ),
    'st-vincent': _make_route(
        title='St. Vincent & the Grenadines — Carib/Garifuna 1797 Exile, Kingstown RGD & T 71',
        empire_timeline='French-British Neutral -> British (1763, French 1779–83, British 1783–1979) -> Independent (1979)',
        civil_registration_start='1867 (Registry Department, Kingstown; Anglican/Methodist from 1765/1790s)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1834 St. Vincent Slave Registers) + UCL LBS (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'St. Vincent & the Grenadines Registry (Kingstown) & National Archives', 'status': 'DOCUMENTED', 'detail': '1867+ civil BDM (partially digitized on FamilySearch), Kingstown/Bequia/Union Island parishes, and 1838–1880s Madeiran Portuguese & Indian indentured registers.'},
            {'name': 'UK TNA T 71 & CO 260 (1795–1797 Carib Wars & Baliceaux Deportation to Roatán)', 'status': 'DOCUMENTED', 'detail': 'Primary military/colonial dispatches documenting the ~5,000 Black Caribs (Garifuna) deported in 1797 to Roatán -> Belize/Honduras.'},
        ],
        diaspora_bridges=['Garifuna diaspora to Honduras, Belize, Guatemala & Nicaragua (1797+)', 'Trinidad, Barbados & Panama Canal', 'UK Windrush (High Wycombe/Reading/London)'],
        critical_traps=['Check both mainland St. Vincent parishes (Charlotte, St. George, St. Andrew, St. Patrick, St. David) and Grenadines (Bequia, Mustique, Canouan, Union Island).'],
        recommended_cli=[
            'uk-gazette-caribbean --query "St. Vincent" --scope barbados-windward --limit 5',
            'ia-caribbean --query "St. Vincent" --limit 5',
        ],
    ),
    'grenada': _make_route(
        title='Grenada (incl. Carriacou) — French-to-British Parishes, 1866 Civil Registry & Aruba/Trinidad Bridge',
        empire_timeline='French (1649–1762) -> British (1763, French 1779–83, British 1783–1974) -> Independent (1974)',
        civil_registration_start='1866 (Registrar General, St. George\'s; pre-1866 Catholic, Anglican & Presbyterian registers)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'UK TNA T 71 (1817–1834 Grenada & Carriacou Slave Registers) + French ANOM pre-1763/1779–83 (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Grenada Supreme Court Registry (St. George\'s) & FamilySearch Civil Registration (1866–1991)', 'status': 'DOCUMENTED', 'detail': 'Digitized civil births/marriages/deaths + Catholic & Anglican parish books across St. George, St. David, St. Andrew, St. Patrick, St. Mark, St. John & Carriacou.'},
            {'name': 'UK TNA T 71 & ANOM (Grenade)', 'status': 'DOCUMENTED', 'detail': 'Pre-1763 French *État Civil* in ANOM; 1817–1834 British registers in T 71.'},
        ],
        diaspora_bridges=['Trinidad (massive 19th–20th c. migration)', 'Aruba & Curacao oil refineries (1920s–1950s)', 'Venezuela, Panama & UK Windrush'],
        critical_traps=['Remember Grenada\'s 1795–1796 Fédon Rebellion destroyed some local estate records; verify via ANOM & Kew T 71/CO 101.'],
        recommended_cli=[
            'uk-gazette-caribbean --query "Grenada" --scope barbados-windward --limit 5',
            'ia-caribbean --query "Grenada" --limit 5',
        ],
    ),
    'cayman-islands': _make_route(
        title='Cayman Islands — Pre-1962 Jamaican Dependency, Seafaring Rolls & Tampa/Bay Islands',
        empire_timeline='British Dependency administered under Jamaica (1670–1962) -> Separate British Overseas Territory (1962–present)',
        civil_registration_start='1885–1901 (General Registry, George Town; pre-1901 check Jamaica RGD & Cayman Presbyterian/Church of God)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1835/1838',
            'registers': 'Filed inside JAMAICA T 71 Slave Registers (1817–1832) & Jamaica Archives (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Cayman Islands National Archive (George Town) & General Registry', 'status': 'DOCUMENTED', 'detail': 'Civil BDM, 1802–1934 Cayman censuses/memoranda, and maritime crew/turtle-schooner logs.'},
            {'name': 'Jamaica RGD / Jamaica Archives (Spanish Town) & NARA RG 85 (Tampa/Key West/Mobile)', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'Pre-1962 administrative/T 71 records sit with Jamaica; maritime arrivals in Tampa/Mobile/Key West (`nara-caribbean-panama`).'},
        ],
        diaspora_bridges=['Bay Islands (Roatán/Guanaja, Honduras, 1830s+)', 'Bluefields/Corn Islands (Nicaragua)', 'Tampa, Key West & Mobile maritime families'],
        critical_traps=['Always check Jamaica T 71 and Jamaica RGD for 19th-century Cayman ancestors!'],
        recommended_cli=[
            'uk-gazette-caribbean --query "Cayman" --scope jamaica-cayman --limit 5',
            'nara-caribbean-panama --query "Cayman" --scope key-west-ny-nola-arrivals --limit 5',
        ],
    ),
    'turks-and-caicos': _make_route(
        title='Turks & Caicos — Bermudian Salt-Rakers, Pre-1848 Bahamas & 1848–1962 Jamaica Dependency',
        empire_timeline='Bermudian Salt-Rakers (1678+) -> Bahamas (1799–1848) -> Jamaica Dependency (1848–1962) -> Separate BOT (1962)',
        civil_registration_start='1850s–1880s (Registrar General, Grand Turk; pre-1848 check Bahamas; 1848–1962 check Jamaica)',
        emancipation_and_slave_registers={
            'abolition': '1 Aug 1834 -> 1 Aug 1838',
            'registers': 'Filed inside BAHAMAS T 71 Slave Registers (1822–1834) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Turks & Caicos National Archive / Registrar General (Grand Turk) & Anglican St. Thomas', 'status': 'DOCUMENTED', 'detail': 'Grand Turk, Salt Cay & South Caicos parish/civil records.'},
            {'name': 'Bahamas Archives (pre-1848) & Jamaica Archives (1848–1962)', 'status': 'DOCUMENTED', 'detail': 'Jurisdictional shifts mean colonial/T 71 files sit in Nassau and Spanish Town.'},
        ],
        diaspora_bridges=['Bermuda (origins of salt-raker families)', 'Bahamas (Inagua/Nassau)', 'Haiti/Dominican Republic (Puerto Plata maritime trade)', 'NYC/Miami'],
        critical_traps=['Check ALL THREE archives depending on date: Bermuda (1700s), Bahamas (1799–1848), and Jamaica (1848–1962)!'],
        recommended_cli=[
            'uk-gazette-caribbean --query "Turks and Caicos" --scope jamaica-cayman --limit 5',
        ],
    ),
    'usvi-danish-vi': _make_route(
        title='US / Danish Virgin Islands (St. Thomas, St. Croix, St. John) — FREE Danish Rigsarkivet (sa.dk) + NARA RG 55',
        empire_timeline='Danish West Indies (St. Thomas 1672, St. John 1718, St. Croix 1733 — until 31 Mar 1917) -> US Virgin Islands (1917–present)',
        civil_registration_start='1917+ US civil vital registry (preceded by comprehensive Danish Lutheran, Moravian, Catholic, Anglican, Dutch Reformed & Jewish church books 1730s–1917!)',
        emancipation_and_slave_registers={
            'abolition': '3 July 1848 (Governor Peter von Scholten proclamation at Frederiksted, St. Croix)',
            'registers': 'Danish Rigsarkivet (sa.dk) Slave Emancipation & Matrikler (tax/plantation) rolls + 1841/1846/1850/1855/1860 censuses (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Danish National Archives — Rigsarkivet (https://www.sa.dk / Arkivalieronline)', 'status': 'DOCUMENTED', 'detail': 'GOLDMINE (FREE ONLINE!): High-res digitized Danish West Indies Censuses (Folketællinger 1835, 1841, 1846, 1850, 1855, 1860, 1870, 1880, 1901, 1911!), Lutheran/Moravian/Anglican/Catholic/Jewish church books, Matrikler, and police/court protocols!'},
            {'name': 'NARA Catalog v3 — RG 55 (Govt of the Virgin Islands), RG 126, RG 29 (1920–1950 US Censuses) & RG 85', 'status': 'VERIFIED', 'detail': 'Live via `nara-caribbean-panama --scope us-virgin-islands`.'},
            {'name': 'St. Thomas Hebrew Congregation (Beracha Veshalom Vegemiluth Hasadim, 1796+)', 'status': 'DOCUMENTED', 'detail': 'Sephardic & Caribbean Jewish vital registers linked to Curacao, St. Eustatius & Panama.'},
        ],
        diaspora_bridges=['Leeward Islands (Tortola/BVI, Anguilla, St. Kitts, Nevis, Saba, Statia -> St. Thomas/St. Croix)', 'Puerto Rico ("Vieques / St. Croix" migration)', 'Harlem / Brooklyn NYC (1917–1940s)'],
        critical_traps=[
            'Even though the official regime was Danish, St. Thomas & St. Croix spoke English/Dutch Creole ("Negerhollands") and Moravian/Anglican/Catholic books are often in English, German, or Danish!',
            'Always search Danish Rigsarkivet `sa.dk` FREE before paying any commercial site for pre-1917 USVI censuses.',
        ],
        recommended_cli=[
            'nara-caribbean-panama --query "Virgin Islands" --scope us-virgin-islands --limit 5',
            'wikidata-caribbean-places --query "Christiansted" --limit 3',
            'ia-caribbean --query "Danish West Indies" --scope dutch-danish-caribbean --limit 5',
        ],
    ),
    'martinique': _make_route(
        title='Martinique — ANOM État Civil, 1848 Registres d\'Individualité & 1902 Mount Pelée Rule',
        empire_timeline='French Colony (1635–1946; brief British occupations 1762, 1794–1802, 1809–1814) -> French Overseas Department (DOM, 1946–present)',
        civil_registration_start='1792–1805 / 1830s+ État Civil (free/white); 1848+ universal État Civil (preceded by Catholic parish books from 1660s!)',
        emancipation_and_slave_registers={
            'abolition': '27 Apr / 22 May 1848',
            'registers': 'ANOM 1848 Registres d\'Individualité + pre-1848 Matricules des Esclaves (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'ANOM — Archives Nationales d\'Outre-Mer (http://anom.archivesnationales.culture.gouv.fr/)', 'status': 'DOCUMENTED', 'detail': 'Digitized État Civil (17th c.–early 20th c.) & 1848 Registres d\'Individualité naming newly assigned surnames, former single slave names, mothers & communes. (Open in browser; automated TLS clients may be rejected.)'},
            {'name': 'Archives Territoriales de Martinique (Fort-de-France)', 'status': 'DOCUMENTED', 'detail': 'Later 20th-c. État Civil, 1853–1884 Indian/Congolese *engagé* registers, and notarial minutes.'},
            {'name': 'Internet Archive & Wikidata', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean --scope french-haiti-creole` & `wikidata-caribbean-places`.'},
        ],
        diaspora_bridges=['Panama Canal (French 1880s & US Silver Roll phases)', 'St. Lucia, Dominica & Trinidad', 'Metropolitan France (BUMIDOM 1963–1981)'],
        critical_traps=[
            '1902 MOUNT PELÉE ERUPTION: The 8 May 1902 destruction of Saint-Pierre wiped out local municipal originals, BUT duplicate *greffes* deposited in France survived in ANOM!',
            'Respect French 75-year/100-year privacy rules on modern État Civil births/marriages.',
        ],
        recommended_cli=[
            'ia-caribbean --query "Martinique" --scope french-haiti-creole --limit 5',
            'nara-caribbean-panama --query "Martinique" --scope panama-canal-silver-roll --limit 5',
        ],
    ),
    'guadeloupe': _make_route(
        title='Guadeloupe (incl. Marie-Galante, Les Saintes, St-Martin & Swedish Saint-Barthélemy)',
        empire_timeline='French Colony (1635–1946; brief British occupations; St-Barthélemy Swedish 1784–1878!) -> French DOM (1946–present)',
        civil_registration_start='1792–1805 / 1830s+ État Civil; 1848+ universal État Civil (Catholic registers from 1660s)',
        emancipation_and_slave_registers={
            'abolition': '27 Apr / 27 May 1848 (Saint-Barthélemy emancipated by Sweden on 9 Oct 1847!)',
            'registers': 'ANOM 1848 Registres d\'Individualité (very rich coverage for Guadeloupe communes!) + Swedish Riksarkivet for 1784–1878 St-Barthélemy (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'ANOM Guadeloupe État Civil & 1848 Registres d\'Individualité', 'status': 'DOCUMENTED', 'detail': 'Digitized commune-by-commune registers (Basse-Terre, Pointe-à-Pitre, Le Moule, Capesterre, Marie-Galante, Les Saintes, St-Martin).'},
            {'name': 'Archives Départementales de la Guadeloupe (Gourbeyre) & Swedish Riksarkivet (St-Barthélemy)', 'status': 'DOCUMENTED', 'detail': '1854–1889 Indian *engagé* (~42,000 arrivals from Pondicherry/Karikal) & 1784–1878 Swedish St-Barthélemy colonial rolls.'},
        ],
        diaspora_bridges=['Panama Canal (1880s & 1904–1914)', 'Dominica & Antigua', 'Metropolitan France (BUMIDOM)'],
        critical_traps=[
            '1784–1878 Saint-Barthélemy records are in SWEDISH archives (Stockholm), with Swedish abolition occurring in October 1847!',
            'Guadeloupe experienced both the 1794–1802 first abolition (Victor Hugues) and Napoleon\'s 1802 re-enslavement before 1848.',
        ],
        recommended_cli=[
            'ia-caribbean --query "Guadeloupe" --scope french-haiti-creole --limit 5',
            'wikidata-caribbean-places --query "Gustavia" --limit 3',
        ],
    ),
    'haiti-saint-domingue': _make_route(
        title='Haiti & Saint-Domingue — ANOM Pre-1804, 1825 Indemnity & 1791–1809 Diaspora (Cuba/New Orleans/US)',
        empire_timeline='French Colony of Saint-Domingue (1659–1803) -> Independent Republic of Haiti (1 Jan 1804)',
        civil_registration_start='1792 / 1805–1826 Code Civil Haitian État Civil (preceded by pre-1804 Saint-Domingue Catholic/Civil registers)',
        emancipation_and_slave_registers={
            'abolition': '1793 (Sonthonax) -> 1794 (France) -> 1804 (Haitian Independence)',
            'registers': 'Pre-1804 ANOM Saint-Domingue État Civil, Notariat, & 1825 Haiti Indemnity estate claims (`Bases de données Saint-Domingue`) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'ANOM Saint-Domingue (Pre-1804 Parish Registers, Notariat & 1825 Indemnity)', 'status': 'DOCUMENTED', 'detail': 'Cap-Français, Port-au-Prince, Léogâne, Jérémie, Les Cayes, Jacmel, Gonaïves — names planters, free people of color (f.m.c./f.w.c.), and 1825 indemnity estates.'},
            {'name': 'Archives Nationales d\'Haïti (Port-au-Prince) & Catholic Parish Books', 'status': 'DOCUMENTED', 'detail': 'Post-1804 civil registers & diocese parishes (check FamilySearch Haitian microfilms & regional copies due to 2010 earthquake/instability).'},
            {'name': '1791–1809 Refugee Bridge: Santiago de Cuba -> New Orleans (1809) / Charleston / Baltimore / Philadelphia', 'status': 'DOCUMENTED / VERIFIED', 'detail': 'New Orleans 1809 Passenger Lists (~10,000 Saint-Domingue refugees expelled from Cuba — whites, *gens de couleur libres*, and enslaved people!), St. Louis Cathedral (NO) sacramental books, and NARA RG 36/59/85/127 (`nara-caribbean-panama`).'},
        ],
        diaspora_bridges=['Santiago de Cuba / Baracoa (1791–1809)', 'New Orleans, Charleston, Savannah, Baltimore, Philadelphia & NYC (1791–1809)', 'Cuba & Dominican Republic 20th-c. *braceros*', 'Bahamas, Miami, Boston & Montreal (1960s+)'],
        critical_traps=[
            'For 1791–1809 Saint-Domingue families, ALWAYS check the two-step bridge: Saint-Domingue -> Santiago de Cuba (1793–1808) -> New Orleans (1809) / Charleston / Baltimore!',
            'Modern Haitian civil records distinguish *Officiers d\'État Civil* by commune and rural *section communale*.',
        ],
        recommended_cli=[
            'ia-caribbean --query "Saint-Domingue OR Haiti" --scope french-haiti-creole --limit 5',
            'nara-caribbean-panama --query "Haiti" --scope haiti-dr-consular --limit 5',
            'wikidata-caribbean-places --query "Saint-Domingue" --limit 3',
        ],
    ),
    'french-guiana': _make_route(
        title='French Guiana (Guyane) — ANOM État Civil, 1848 Individualité & Bagne Convict Dossiers',
        empire_timeline='French Colony (1604/1643–1946; brief Portuguese/Brazilian 1809–1817) -> French DOM (1946–present)',
        civil_registration_start='1792–1805 / 1848+ État Civil (Catholic registers from 1670s)',
        emancipation_and_slave_registers={
            'abolition': '1848 (following brief 1794–1802 abolition)',
            'registers': 'ANOM 1848 Registres d\'Individualité + État Civil (Cayenne, Sinnamary, Roura, Kourou, Mana) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'ANOM — État Civil Guyane & Bagnes de Guyane (1852–1953 Penal Colony Registers!)', 'status': 'DOCUMENTED', 'detail': 'Digitized civil registers plus *Dossiers individuels de condamnés aux bagnes coloniaux* (Devil\'s Island/Saint-Laurent-du-Maroni — searchable by name on ANOM!).'},
            {'name': 'Archives Territoriales de Guyane (Cayenne)', 'status': 'DOCUMENTED', 'detail': 'Notarial records, St. Lucian / Caribbean gold-miner migration, and Maroon (*Businenge*) river border histories with Suriname.'},
        ],
        diaspora_bridges=['St. Lucia & Martinique gold-rush migration (1870s–1930s)', 'Suriname Marowijne River Maroon/Businenge links', 'Metropolitan France & North Africa (bagne transportees)'],
        critical_traps=['Always check ANOM\'s *Bagnes* database if an ancestor from France, Algeria, or French Antilles was transported to Cayenne/Saint-Laurent-du-Maroni (1852–1938).'],
        recommended_cli=[
            'ia-caribbean --query "Cayenne OR Guyane" --scope french-haiti-creole --limit 5',
        ],
    ),
    'curacao-aruba-bonaire': _make_route(
        title='Curaçao, Aruba & Bonaire (ABC Islands) — Delpher, OpenArchieven, Mikvé Israel & 1863 Emancipation',
        empire_timeline='Spanish (1499–1634) -> Dutch WIC / Netherlands Antilles (1634–present; British 1800–03, 1807–16)',
        civil_registration_start='1831 (Burgerlijke Stand in Curaçao, Aruba & Bonaire; preceded by Dutch Reformed, Catholic & Jewish registers)',
        emancipation_and_slave_registers={
            'abolition': '1 July 1863 (Emancipatie)',
            'registers': 'Nationaal Archief Curaçao & The Hague: Slavenregisters + 1863 Emancipatieregisters (Borderellen) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Koninklijke Bibliotheek Delpher SRU (Amigoe di Curaçao, De Curaçaosche Courant, Aruba)', 'status': 'VERIFIED', 'detail': 'Live via `delpher-dutch-caribbean --region curacao-abc` with `--fetch-ocr`!'},
            {'name': 'Nationaal Archief Curaçao (Willemstad), Archivo Nacional Aruba & OpenArchieven.nl', 'status': 'DOCUMENTED', 'detail': '1831+ Burgerlijke Stand, 1863 Emancipation lists, and *Mikvé Israel-Emanuel* (1732+, oldest active synagogue in the Americas) & *Bet Haim* cemetery transcriptions.'},
            {'name': '1915–1960 Shell (Curaçao) & Lago/Standard Oil (Aruba) Refinery Workforce', 'status': 'DOCUMENTED', 'detail': 'Drew thousands of British/French West Indians (Grenada, St. Vincent, Barbados, Suriname, Saba, Statia, Venezuela).'},
        ],
        diaspora_bridges=['Venezuela (Coro Sephardic & oil corridor)', 'Dominican Republic & Panama', 'Netherlands (post-1950s)', 'Eastern Caribbean -> Aruba/Curaçao oil refineries'],
        critical_traps=[
            'Check Papiamentu vs Dutch vs Spanish orthography (`k`/`c`, `oe`/`u`, `dj`/`j`) via `decode-caribbean-naming`.',
            'Aruba & Bonaire also preserve Indigenous Caquetío/mestizo family lines in early 18th–19th c. Catholic registers.',
        ],
        recommended_cli=[
            'delpher-dutch-caribbean --query "Willemstad" --region curacao-abc --year-min 1850 --year-max 1950 --fetch-ocr 1 --limit 5',
            'delpher-dutch-caribbean --query "Maduro" --region sephardic-curacao --limit 5',
            'wikidata-caribbean-places --query "Willemstad" --limit 3',
        ],
    ),
    'sint-maarten-statia-saba': _make_route(
        title='Sint Maarten, Sint Eustatius (Statia) & Saba — OpenArchieven, Delpher & "Golden Rock" Free Port',
        empire_timeline='Dutch WIC / Netherlands Antilles (1630s–present, alternating British/French occupations; St. Maarten partitioned 1648)',
        civil_registration_start='1831 / 1869 (Burgerlijke Stand; pre-1831 Reformed, Anglican, Methodist, Catholic & St. Eustatius Honen Dalim Jewish books)',
        emancipation_and_slave_registers={
            'abolition': '1 July 1863 (note: enslaved people on Dutch St. Maarten crossed to French Saint-Martin after May 1848 abolition, forcing early local de facto emancipation)',
            'registers': 'Nationaal Archief Curaçao / The Hague + OpenArchieven.nl + 1863 Borderellen (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'KB Delpher SRU (`delpher-dutch-caribbean --region windward-sss`) & Internet Archive', 'status': 'VERIFIED', 'detail': 'Historic Dutch Windward newspapers, colonial announcements, and *familienieuws*.'},
            {'name': 'Nationaal Archief Curaçao / The Hague & OpenArchieven.nl', 'status': 'DOCUMENTED', 'detail': 'Burgerlijke Stand, 18th-c. Sint Eustatius ("Golden Rock" American Revolution free port!) merchant/Jewish (*Honen Dalim*) & Saba church registers.'},
        ],
        diaspora_bridges=['French Saint-Martin (cross-border marriages on the same island!)', 'St. Thomas / St. Croix USVI & St. Kitts', 'Aruba/Curaçao oil refineries & Bermuda/NYC'],
        critical_traps=[
            'Sint Maarten (Dutch) and Saint-Martin (French) share one 34-sq-mile island — ALWAYS check both Dutch Burgerlijke Stand/Delpher AND French ANOM!',
            '1781 Admiral Rodney sack of Sint Eustatius scattered merchants & archives to St. Thomas, Curacao, Barbados, and the US.',
        ],
        recommended_cli=[
            'delpher-dutch-caribbean --query "Sint Eustatius OR Saba" --region windward-sss --limit 5',
            'ia-caribbean --query "Sint Eustatius OR Saba" --scope dutch-danish-caribbean --limit 5',
        ],
    ),
    'suriname': _make_route(
        title='Suriname — OpenArchieven 1863 Emancipation & Slavenregisters, Hindostaanse/Javaanse Passes & Delpher',
        empire_timeline='English (1651–1667) -> Dutch Suriname (1667–1975; British 1799–1802, 1804–1816) -> Independent (1975)',
        civil_registration_start='1828 (Burgerlijke Stand; earlier Dutch Reformed, Lutheran, Moravian/EBG & Jodensavanne Portuguese/High German Jewish books)',
        emancipation_and_slave_registers={
            'abolition': '1 July 1863 (*Keti Koti*)',
            'registers': 'OpenArchieven.nl & Nationaal Archief (The Hague / Paramaribo): Suriname Slavenregisters (1830–1863) & 1 July 1863 Emancipatieregister (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'KB Delpher SRU (De West, Suriname, De Surinamer — 1840s–1960s+)', 'status': 'VERIFIED', 'detail': 'Live via `delpher-dutch-caribbean --region suriname --type familiebericht --fetch-ocr 2`!'},
            {'name': 'OpenArchieven.nl & Nationaal Archief Suriname — 1863 Emancipation, Slavenregisters, Hindostaanse (1873–1916) & Javaanse (1890–1939) Immigranten, Volkstelling 1921/1950', 'status': 'DOCUMENTED', 'detail': 'GOLDMINE: Links pre-1863 slave names + plantation directly to post-1863 legal surnames, plus 34,000+ Indian & 33,000+ Javanese indenture registers!'},
            {'name': 'Moravian Church (EBG), Jodensavanne & Suriname Hakka Chinese Records', 'status': 'DOCUMENTED', 'detail': 'Pair with `african-american-and-african-diaspora-genealogy` (`openarch-suriname`) and `indian-south-asian-genealogy`.'},
        ],
        diaspora_bridges=['Netherlands (massive 1970s–1980s migration)', 'Guyana (Berbice/Corentyne) & French Guiana (Marowijne)', 'Java (Indonesia) & Bihar/UP (India)'],
        critical_traps=[
            'Dutch Ejaan Lama orthography (`oe`=`u`, `dj`=`j`, `tj`=`ch`) changes Indian & Javanese names (`Sardjoe` vs `Sarju`, `Soekdeo` vs `Sookdeo`).',
            'Maroon (*Businenge* — Ndyuka, Saramaka, Matawai, Paramaka, Aluku, Kwinti) treaties established autonomous interior nations before 1863.',
        ],
        recommended_cli=[
            'delpher-dutch-caribbean --query "Paramaribo" --region suriname --year-min 1870 --year-max 1950 --fetch-ocr 1 --limit 5',
            'wikidata-caribbean-places --query "Paramaribo" --limit 3',
        ],
    ),
    'cuba': _make_route(
        title='Cuba — Registro Civil (1885+), Pardos y Morenos, Moret Law, Saint-Domingue & BWI Sugar Workers',
        empire_timeline='Spanish Colony (1511–1898; British Havana 1762–63) -> US Military Govt (1899–1902) -> Republic of Cuba (1902)',
        civil_registration_start='1 Jan 1885 (Registro Civil nationwide; preceded by 16th–19th c. Catholic parish *libros de bautismos/matrimonios/defunciones*)',
        emancipation_and_slave_registers={
            'abolition': '1870 Moret Law (free womb / 60+) -> 1880 Patronato -> 7 Oct 1886 final abolition',
            'registers': '1870 Moret Law Registros de Esclavos + Catholic *libros de pardos y morenos* (Archivo Nacional de Cuba, Havana & regional archives) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Archivo Nacional de Cuba (Havana), Provincial Archives (Santiago, Matanzas, Cienfuegos) & Catholic Dioceses', 'status': 'DOCUMENTED', 'detail': 'Parish books (*blancos* vs *pardos y morenos/esclavos*), *Protocolos Notariales* (*Cartas de Libertad* / manumissions!), and 19th-c. *Chinos de Cuba* indenture rolls.'},
            {'name': 'NARA Catalog v3 — RG 140 (US Military Govt 1899–1902), RG 350, & RG 85 (Key West/Tampa/NYC/Miami Cuban Arrivals)', 'status': 'VERIFIED', 'detail': 'Live via `nara-caribbean-panama --scope cuba-pr-hispanic` and `--scope key-west-ny-nola-arrivals`.'},
            {'name': 'Internet Archive (1899 US War Dept Cuba Census & Cuban Directories)', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean --scope hispanic-panama-limon`.'},
        ],
        diaspora_bridges=['1791–1809 Saint-Domingue refugees in Oriente / Santiago de Cuba -> New Orleans 1809', '1910s–1930s Jamaican, Haitian & BWI *Cocolo* sugar workers in Camagüey/Guantánamo/Oriente', 'Key West & Ybor City/Tampa cigar makers (1868–1930s)', 'Miami / New York / Spain'],
        critical_traps=[
            'Before 1885–1890s, Catholic parishes separated *libros de españoles/blancos* from *libros de pardos y morenos* (enslaved & free people of color) — check BOTH!',
            'Jamaican and Haitian sugar workers in early 20th-c. Oriente/Camagüey often Hispanicized their given names while keeping English/French surnames.',
        ],
        recommended_cli=[
            'nara-caribbean-panama --query "Cuba" --scope cuba-pr-hispanic --limit 5',
            'nara-caribbean-panama --query "Key West Cuba" --scope key-west-ny-nola-arrivals --limit 5',
            'ia-caribbean --query "Cuba" --scope hispanic-panama-limon --limit 5',
        ],
    ),
    'puerto-rico': _make_route(
        title='Puerto Rico — 1885+ Registro Civil (FamilySearch), 1873 Abolition, US Censuses (1910–1950) & Hawaii',
        empire_timeline='Spanish Colony (1508–1898) -> US Territory / Commonwealth (1898–present)',
        civil_registration_start='1 Jan 1885 (Registro Civil — massively digitized on FamilySearch! Preceded by 17th–19th c. Catholic parish books)',
        emancipation_and_slave_registers={
            'abolition': '22 March 1873 (3-year labor contracts until 1876)',
            'registers': '1870 Moret Law & 1872–1873 Registro Central de Esclavos (Archivo General de Puerto Rico, San Juan) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'FamilySearch "Puerto Rico, Civil Registration, 1805–2001" & Archivo General de Puerto Rico (AGPR)', 'status': 'DOCUMENTED', 'detail': 'One of the richest digitized Caribbean collections! Civil births/marriages/deaths frequently list ALL FOUR grandparents + municipality (*pueblo*/*barrio*), plus 1872–73 slave registries and municipal *protocolos*.'},
            {'name': 'NARA Catalog v3 — RG 29 (1910, 1920, 1930, 1940 & 1950 US Federal Censuses of Puerto Rico!), RG 350 & RG 85', 'status': 'VERIFIED', 'detail': 'Live via `nara-caribbean-panama --scope cuba-pr-hispanic`.'},
        ],
        diaspora_bridges=['1900–1901 Hawaii Sugar Plantation Recruitment (NARA RG 85/29 Honolulu!)', 'St. Croix / St. Thomas USVI (1920s+)', 'New York City (*El Barrio* / Brooklyn / Lorain OH / Chicago)'],
        critical_traps=[
            'Remember dual-surname (*apellido paterno + materno*) order: US censuses and mainland records often dropped the *apellido materno* or treated it as the sole surname!',
            'Check municipal *barrio* level inside the 78 *municipios*.',
        ],
        recommended_cli=[
            'nara-caribbean-panama --query "Puerto Rico" --scope cuba-pr-hispanic --limit 5',
            'ia-caribbean --query "Puerto Rico" --scope hispanic-panama-limon --limit 5',
        ],
    ),
    'dominican-republic': _make_route(
        title='Dominican Republic — Estado Civil, San Pedro de Macorís Cocolos, Samaná 1824 Settlers & Sephardim',
        empire_timeline='Spanish Santo Domingo (1492–1795) -> French (1795–1809) -> Spanish -> Haitian Unification (1822–1844) -> Independent DR (1844, Spanish 1861–65)',
        civil_registration_start='1828 (Haitian/French Code Civil *Estado Civil* introduced!) & 1885+ modernized *Oficialías del Estado Civil* (JCE)',
        emancipation_and_slave_registers={
            'abolition': '1822 (abolished upon Haitian unification under Jean-Pierre Boyer!)',
            'registers': 'Pre-1822 Santo Domingo Cathedral & parish books + notarial protocols (Archivo General de la Nación, Santo Domingo) (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Junta Central Electoral (Oficialías del Estado Civil) & FamilySearch Dominican Civil/Catholic Books', 'status': 'DOCUMENTED', 'detail': '1828+ civil acts (with gaps) and 1590+ Santo Domingo Cathedral / Santiago / La Vega / Azua parish books.'},
            {'name': 'San Pedro de Macorís & La Romana *Cocolo* Anglican/Moravian/Wesleyan & Civil Registers', 'status': 'DOCUMENTED', 'detail': '1880s–1930s British West Indian sugar-estate workers (St. Kitts, Nevis, Anguilla, Tortola, Antigua, Montserrat, Barbados) — look for English surnames in DR civil books!'},
            {'name': 'Samaná 1824 African-American Black Settler Community (AME & Wesleyan Records) & Curacao Sephardic Families', 'status': 'DOCUMENTED', 'detail': '~6,000 free African Americans migrated from Philadelphia/Baltimore/NYC in 1824; Santo Domingo also received Curacao Sephardic merchants (Henriquez, Maduro, Marchena, De Marchena).'},
        ],
        diaspora_bridges=['Cocolo sugar workers from Leeward Islands & Barbados', '1824 African-American settlers in Samaná/Puerto Plata', 'Puerto Rico (Mona Passage) & NYC/Boston'],
        critical_traps=[
            'Slavery was abolished in 1822 (much earlier than Cuba/PR) — trace 19th-c. civil acts in Spanish AND French/Haitian-period (1822–1844) registers.',
            'Expect British West Indian (*Cocolo*) surnames (`Carty`, `Richardson`, `Lake`, `Morton`, `Charles`, `Gumbs`, `Hazel`) inside San Pedro de Macorís & La Romana Spanish civil books!',
        ],
        recommended_cli=[
            'wikidata-caribbean-places --query "San Pedro de Macoris" --limit 3',
            'nara-caribbean-panama --query "Dominican Republic" --scope haiti-dr-consular --limit 5',
        ],
    ),
    'panama-canal-zone': _make_route(
        title='Panama Canal Zone — 1880s French Canal & 1904–1914 US ICC Silver Roll (NARA RG 185)',
        empire_timeline='Colombian Department of Panama (1880–1889 French Canal Company) -> Republic of Panama + US Canal Zone (1903–1979/1999)',
        civil_registration_start='1904–1979 Canal Zone Vital Records (NARA / US State Dept) + Panama *Registro Civil* (1914+)',
        emancipation_and_slave_registers={
            'abolition': '1851 (Colombia/Panama) — primary genealogy focus here is the 1880s–1940s circum-Caribbean migrant workforce!',
            'registers': '1904–1979 NARA RG 185 Isthmian Canal Commission (ICC) Silver Roll Personnel Cards, Hospital Records & Canal Zone Censuses (1912–1940) (VERIFIED/DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'NARA Catalog v3 — RG 185 (Records of the Panama Canal / Isthmian Canal Commission) & RG 29 (Canal Zone Censuses)', 'status': 'VERIFIED', 'detail': 'Live via `nara-caribbean-panama --scope panama-canal-silver-roll`! Includes 1904–1914+ Gold vs Silver Roll personnel cards, metal brass-check numbers, Ancon/Gorgas/Colon hospital death/admission logs, and 1912/1920/1930/1940 Canal Zone censuses.'},
            {'name': 'West Indian Museum of Panama (Museo Afroantillano, Panama City), SAMAAP & Colón/Silver City Parishes', 'status': 'DOCUMENTED', 'detail': 'Anglican/Methodist/Catholic registers in Ancón, Balboa, La Boca, Red Tank, Paraíso, Cristóbal, Silver City & Mount Hope Cemetery.'},
        ],
        diaspora_bridges=['Barbados (~20,000+ contracted workers)', 'Jamaica (huge 1880s & 1904+ workforce)', 'St. Lucia, Martinique, Guadeloupe, Grenada, Trinidad, Antigua, Montserrat', 'Brooklyn/Harlem NYC (1920s–1960s Canal Zone retirees & children)'],
        critical_traps=[
            'The Canal Zone operated racially segregated **Gold Roll** (mainly white US citizens) and **Silver Roll** (West Indian, Caribbean & Panamanian workers) payrolls — search Silver Roll cards & "Brass Check" disc numbers!',
            'Canal Zone births 1904–1979 were filed under US Canal Zone jurisdiction (later transferred to US State Dept / NARA), NOT always Panama\'s national Registro Civil.',
        ],
        recommended_cli=[
            'nara-caribbean-panama --query "Isthmian Canal" --scope panama-canal-silver-roll --limit 5',
            'wikidata-caribbean-places --query "Ancon" --limit 3',
            'ia-caribbean --query "Panama Canal" --scope hispanic-panama-limon --limit 5',
        ],
    ),
    'limon-costa-rica': _make_route(
        title='Costa Rica (Puerto Limón) — Northern Railway, United Fruit Co. & Afro-Caribbean Registers',
        empire_timeline='Republic of Costa Rica — 1872–1940s Atlantic Banana & Railway Corridor (Northern Railway / United Fruit Company)',
        civil_registration_start='1888 (Costa Rica Registro Civil / Tribunal Supremo de Elecciones — richly indexed/digitized on FamilySearch!)',
        emancipation_and_slave_registers={
            'abolition': '1824 (Central America) — Limón community stems from 1872–1930s Jamaican, Barbadian & St. Kitts/Nevis labor migration!',
            'registers': 'Limón Anglican (St. Mark\'s), Methodist & Baptist English-speaking church books + 1949 Costa Rican citizenship/naturalization records (DOCUMENTED)',
        },
        primary_archives=[
            {'name': 'Costa Rica Registro Civil (TSE, 1888+) & FamilySearch "Costa Rica, Civil Registration, 1823–1975"', 'status': 'DOCUMENTED', 'detail': 'Records Limón births/marriages/deaths often noting parents\' Jamaican parish or BWI island origin.'},
            {'name': 'Limón Anglican (St. Mark\'s), Methodist & Baptist Church Registers + Archivo Nacional de Costa Rica (UFCO / Railway)', 'status': 'DOCUMENTED', 'detail': 'English-language church registers in Puerto Limón, Siquirres, Matina, Guápiles & Bataan.'},
            {'name': 'NARA & Internet Archive (United Fruit / Limón / Jamaican Migration)', 'status': 'VERIFIED', 'detail': 'Live via `ia-caribbean --scope hispanic-panama-limon` and `wikidata-caribbean-places`.'},
        ],
        diaspora_bridges=['Jamaica (overwhelming majority of 1872–1920s arrivals)', 'Barbados, St. Kitts, Nevis & Trinidad', 'Bocas del Toro (Panama) cross-border banana workers', 'NYC & Miami'],
        critical_traps=[
            'Until 1948–1949, many Costa Rican-born children of Jamaican/BWI parents were legally treated as British subjects rather than Costa Rican citizens — check BOTH British Consular birth registers (UK TNA `RG 33` / `FO`) AND post-1949 Costa Rican naturalization files!',
            'Spanish clerks frequently phoneticized English names in Limón civil registries (e.g., *Campbell* -> *Cambel*, *Wright* -> *Rait*).',
        ],
        recommended_cli=[
            'wikidata-caribbean-places --query "Puerto Limon" --limit 3',
            'ia-caribbean --query "Limon" --scope hispanic-panama-limon --limit 5',
        ],
    ),
}


def cmd_route_island(args: argparse.Namespace) -> dict[str, Any]:
    """Return full archival, emancipation, and diaspora routing for 30 Caribbean territories."""
    slug = args.island.strip().lower()
    if slug not in ISLAND_ROUTES:
        raise ValueError(f'Unknown --island {args.island!r}')
    payload = dict(ISLAND_ROUTES[slug])
    payload['island_slug'] = slug
    payload['total_supported_territories'] = len(ISLAND_ROUTES)
    payload['privacy_and_gps_reminders'] = [
        'Respect living-privacy rules (redact living birthdates, passport/alien IDs, and modern UK/US/EU civil records <100 years).',
        'Verify every link across independent records (GPS) — never treat enslaver surname or DNA ethnicity percentages as standalone proof.',
    ]
    return payload


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='caribbean_creole_cli.py',
        description='Live & deterministic genealogy toolkit for Caribbean, West Indian & Creole heritage.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. uk-gazette-caribbean
    p1 = sub.add_parser(
        'uk-gazette-caribbean',
        help='Live Official UK Gazettes (London, Edinburgh, Belfast) for British West Indies & Windrush.',
    )
    p1.add_argument('--query', default='', help='Name, island, estate, or boolean query.')
    p1.add_argument('--scope', default='all', choices=list(GAZETTE_SCOPES.keys()))
    p1.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'])
    p1.add_argument('--start-year', type=int, default=None)
    p1.add_argument('--end-year', type=int, default=None)
    p1.add_argument('--awards-only', action='store_true')
    p1.add_argument('--raw', action='store_true', help='Send --query verbatim without scope terms.')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', default=None)

    # 2. delpher-dutch-caribbean
    p2 = sub.add_parser(
        'delpher-dutch-caribbean',
        help='Live Dutch KB Delpher SRU (DDD_artikel) for Curacao, Aruba, Bonaire, SSS Islands & Suriname.',
    )
    p2.add_argument('--query', default='', help='Surname, island, ship, or CQL expression.')
    p2.add_argument('--region', default='all-dutch-caribbean', choices=list(DELPHER_CARIBBEAN_REGIONS.keys()))
    p2.add_argument('--type', default='all', choices=['all', 'artikel', 'familiebericht', 'advertentie', 'illustratie'])
    p2.add_argument('--year-min', default=None, help='Minimum 4-digit year YYYY (CQL date >= YYYY).')
    p2.add_argument('--year-max', default=None, help='Maximum 4-digit year YYYY (CQL date <= YYYY).')
    p2.add_argument('--fetch-ocr', type=int, default=0, help='Resolve :ocr XML excerpts for up to N hits.')
    p2.add_argument('--raw', action='store_true')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--output', default=None)

    # 3. nara-caribbean-panama
    p3 = sub.add_parser(
        'nara-caribbean-panama',
        help='Live NARA Catalog v3 (WAF-safe keywords) for Panama Silver Roll, USVI (1917+) & US/Caribbean arrivals.',
    )
    p3.add_argument('--query', default='', help='Clean keyword query (person, ship, island, RG subject).')
    p3.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p3.add_argument('--scope', default='all', choices=list(NARA_CARIBBEAN_SCOPES.keys()))
    p3.add_argument('--record-group', default=None, help='Optional NARA RG (e.g. 185, 55, 85, 36, 59, 350).')
    p3.add_argument('--online-only', action='store_true')
    p3.add_argument('--raw', action='store_true')
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', default=None)

    # 4. ia-caribbean
    p4 = sub.add_parser(
        'ia-caribbean',
        help='Live Internet Archive texts (Caribbeana, Handbook of Jamaica, Monumental Inscriptions & almanacs).',
    )
    p4.add_argument('--query', default='', help='Search terms (optional if --scope is non-all).')
    p4.add_argument('--scope', default='all', choices=list(IA_CARIBBEAN_SCOPES.keys()))
    p4.add_argument('--year-min', default=None)
    p4.add_argument('--year-max', default=None)
    p4.add_argument('--raw', action='store_true')
    p4.add_argument('--limit', type=int, default=10)
    p4.add_argument('--page', type=int, default=1)
    p4.add_argument('--output', default=None)

    # 5. wikidata-caribbean-places
    p5 = sub.add_parser(
        'wikidata-caribbean-places',
        help='Live Wikidata MediaWiki API resolving Caribbean parishes, islands & colonial names + P625 coordinates.',
    )
    p5.add_argument('--query', required=True, help='Place name (e.g., Saint-Domingue, Christiansted, Willemstad, Demerara).')
    p5.add_argument('--language', default='en', help='Search language code (default: en).')
    p5.add_argument('--limit', type=int, default=5)
    p5.add_argument('--output', default=None)

    # 6. decode-caribbean-naming
    p6 = sub.add_parser(
        'decode-caribbean-naming',
        help='Deterministic decoder for West Indian pet/day names, 6-empire emancipation surnames, Girmitiya, Hakka, Creole & Sephardic patterns.',
    )
    p6.add_argument('--name', required=True, help='Personal name, surname, or archival string (e.g., "Quashie Campbell", "Jean-Baptiste Toussaint dit LaFortune").')
    p6.add_argument(
        '--heritage',
        default='all',
        choices=[
            'all',
            'british-west-indies',
            'french-haiti-creole',
            'danish-usvi',
            'dutch-caribbean-suriname',
            'hispanic-cocolo',
            'indo-caribbean',
            'chinese-caribbean',
            'curacao-sephardic',
            'panama-limon',
        ],
    )
    p6.add_argument('--output', default=None)

    # 7. route-island
    p7 = sub.add_parser(
        'route-island',
        help='Route 30 Caribbean, West Indian & circum-Caribbean territories to exact archives, dates & diaspora bridges.',
    )
    p7.add_argument('--island', required=True, choices=list(ISLAND_ROUTES.keys()))
    p7.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'uk-gazette-caribbean': cmd_uk_gazette_caribbean,
        'delpher-dutch-caribbean': cmd_delpher_dutch_caribbean,
        'nara-caribbean-panama': cmd_nara_caribbean_panama,
        'ia-caribbean': cmd_ia_caribbean,
        'wikidata-caribbean-places': cmd_wikidata_caribbean_places,
        'decode-caribbean-naming': cmd_decode_caribbean_naming,
        'route-island': cmd_route_island,
    }
    try:
        result = dispatch[args.command](args)
    except Exception as exc:
        print(f'Error ({args.command}): {exc}', file=sys.stderr)
        return 1
    write_output(result, getattr(args, 'output', None))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
