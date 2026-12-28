#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Adoptee, Foundling, Orphan Train, Child Migrant & Unknown-Parentage Genealogy.

Verified Live HTTP 200 Subcommands:
  nara-orphan-foundling          US NARA Catalog v3 (/proxy/v3/records/search) with
                                 WAF-safe keywords for orphan asylums, federal Indian
                                 boarding schools, Freedmen's orphanages, WWII DP children,
                                 and US territorial/consular adoption records
  find-and-connect-au            Australia's Find & Connect institutional locator via
                                 its public WordPress REST JSON API (/wp-json/wp/v2/entity)
                                 for Forgotten Australians, Former Child Migrants &
                                 Stolen Generations homes and record custodians
  ia-orphan-foundling            Internet Archive (archive.org/advancedsearch.php) for
                                 NY Children's Aid Society / Orphan Trains, NY Foundling
                                 Hospital, London Foundling Hospital, Barnardo's / British
                                 Home Children, and historical orphan-asylum annual reports
  wikidata-foundling-institutions Wikidata MediaWiki API (wbsearchentities + wbgetentities,
                                 NOT SPARQL) resolving historic foundling hospitals & orphan
                                 institutions with coordinates and authority identifiers

Deterministic Reference, Forensic & Routing Subcommands:
  us-obc-access                  All 50 US States + DC (51 jurisdictions) Adoptee Original
                                 Birth Certificate (OBC) access reference with contact
                                 preference / veto notes & DOCUMENTED_VERIFY_CURRENT_STATUTE
  detect-foundling-surname       60+ European & Latin American foundling surnames (Italy,
                                 Spain/Portugal/LatAm, France, Germany/Austria, UK/Ireland)
                                 plus post-1866 Italian anti-stigma invented-surname rules &
                                 Foundling Wheel / Segnali / Wet-Nurse ledger recovery steps
  route-unknown-parentage        Deep 9-corridor trauma-informed router covering US OBC,
                                 Orphan Trains, British Home Children, Ireland 2022 Act,
                                 Australia Forgotten Australians/Child Migrants, Canada
                                 Sixties Scoop, Intercountry Adoption (incl. Korea NCRC
                                 July 19, 2025 transfer), European Foundling Wheels, and
                                 NPE / Donor-Conceived Consent Protocols

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/adoptee_foundling_ratelimit.lock), explicit User-Agent.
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
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/adoptee_foundling_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'AdopteeFoundlingGenealogyCLI/1.0 '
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
    timeout: int = 30,
    retries: int = 3,
) -> tuple[bytes, dict[str, str]]:
    """Perform HTTP GET guarded by cross-process 1 req/s fcntl lock & retries."""
    req_headers = {
        'User-Agent': USER_AGENT,
        'Accept': 'application/json, text/plain;q=0.9, */*;q=0.8',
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
                time.sleep(2 ** (attempt + 1))
                continue
            body = ''
            try:
                body = exc.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(exc.reason)
            if exc.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {body}') from exc
            raise RuntimeError(f'HTTP {exc.code} from {url}: {body}') from exc
        except (urllib_error.URLError, TimeoutError, OSError) as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {exc}') from exc
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[Any, dict[str, str]]:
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
    return json.loads(text), resp_headers


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', str(text), flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<br\s*/?>', ' ', cleaned, flags=re.I)
    cleaned = re.sub(r'</(p|li|h[1-6]|div|tr)>', '\n', cleaned, flags=re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    lines = [re.sub(r'[ \t]+', ' ', html_lib.unescape(ln)).strip() for ln in cleaned.splitlines()]
    return ' '.join(ln for ln in lines if ln).strip()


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
# 1. Live API: US NARA Catalog v3 (nara-orphan-foundling)
# =============================================================================

NARA_ORPHAN_RGS: dict[str, str] = {
    '59': 'General Records of the Department of State (Consular Adoption, Passport & Overseas Child Welfare)',
    '75': 'Records of the Bureau of Indian Affairs (Federal Indian Boarding Schools & Orphanages)',
    '84': 'Records of the Foreign Service Posts of the Department of State (Consular Files)',
    '85': 'Records of the Immigration and Naturalization Service (Orphan Visas, Displaced Children, A-Files)',
    '105': 'Records of the Bureau of Refugees, Freedmen, and Abandoned Lands (Freedmen Orphan Asylums & Apprenticeships)',
    '185': 'Records of the Panama Canal (Canal Zone Orphan & Court Records)',
    '260': 'Records of U.S. Occupation Headquarters, WWII (Unaccompanied DP Children & IRO/UNRRA Tracing)',
    '278': 'Records of the Displaced Persons Commission (1948–1952 Orphan & DP Child Admissions)',
    '351': 'Records of the Government of the District of Columbia (DC Orphan Asylums & Board of Children Guardians)',
}

NARA_ORPHAN_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Orphan Asylum, Boarding School, Freedmen, WWII DP Child & Consular Records',
        'suffix': 'orphan',
        'markers': (
            'orphan', 'foundling', 'boarding school', 'carlisle', 'freedmen',
            'displaced', 'unaccompanied', 'adoption', 'children', 'asylum',
            'home', 'apprenticeship', 'welfare', 'consular',
        ),
        'recommended_rgs': ['105', '75', '85', '59', '260', '278', '351'],
    },
    'orphan-asylums': {
        'label': 'US Federal, DC & Territorial Orphan Asylums and Children Guardians Boards',
        'suffix': 'orphan asylum',
        'markers': ('orphan', 'asylum', 'foundling', 'children home', 'guardians'),
        'recommended_rgs': ['351', '105', '185'],
    },
    'indian-boarding-schools': {
        'label': 'Federal Indian Boarding Schools & BIA Student Case Files (RG 75)',
        'suffix': 'Indian School',
        'markers': ('indian school', 'boarding school', 'carlisle', 'haskell', 'chilocco', 'chemawa', 'sherman'),
        'recommended_rgs': ['75'],
    },
    'freedmen-orphanages': {
        'label': 'Freedmen Bureau Orphan Asylums, Hospitals & Indenture/Apprenticeship Registers (RG 105)',
        'suffix': 'Freedmen orphan',
        'markers': ('freedmen', 'orphan', 'asylum', 'apprentice', 'indenture'),
        'recommended_rgs': ['105'],
    },
    'wwii-dp-children': {
        'label': 'WWII Unaccompanied Displaced Children, USCOM & Displaced Persons Commission (RG 260, RG 278, RG 85)',
        'suffix': 'Displaced Persons children',
        'markers': ('displaced', 'unaccompanied', 'iro', 'unrra', 'european children', 'refugee'),
        'recommended_rgs': ['260', '278', '85', '59'],
    },
    'consular-intercountry': {
        'label': 'US Consular, Foreign Service & Territorial Adoption / Orphan Visa Records (RG 59, RG 84, RG 85)',
        'suffix': 'adoption consular',
        'markers': ('adoption', 'consular', 'orphan', 'visa', 'korea', 'foreign service', 'canal zone'),
        'recommended_rgs': ['59', '84', '85', '185'],
    },
}

_NARA_CLEAN_RE = re.compile(r'[^A-Za-z0-9\s\-\.\']+')


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_orphan_foundling(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_ORPHAN_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_ORPHAN_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-orphan-foundling')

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
    raw, _ = rate_limited_get_json(url, timeout=30)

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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Orphan, Boarding School, Freedmen & DP Child Records)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'record_group_note': NARA_ORPHAN_RGS.get(str(args.record_group or '').strip()),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'privacy_and_archival_note': (
            'NARA Catalog v3 strips Boolean operators for WAF safety. Note that many modern '
            'post-1940 adoption, USCIS A-File, and BIA student files are privacy-restricted '
            'under FOIA/Privacy Act (72–100+ year rules) and must be requested by the adoptee, '
            'former student, or authorized next-of-kin.'
        ),
    }


# =============================================================================
# 2. Live API: Australia Find & Connect WP REST JSON API (find-and-connect-au)
# =============================================================================

FC_VALID_STATES = {'all', 'nsw', 'vic', 'qld', 'wa', 'sa', 'tas', 'nt', 'act'}


def _parse_fc_sections(content_html: str) -> dict[str, str]:
    """Extract structured <h4> sections (Access Conditions, Records, Details, etc.) from Find & Connect HTML."""
    sections: dict[str, str] = {}
    if not content_html:
        return sections
    parts = re.split(r'<h[34][^>]*>(.*?)</h[34]>', content_html, flags=re.S | re.I)
    intro = strip_html(parts[0])
    if intro:
        sections['overview'] = intro[:900]
    for idx in range(1, len(parts) - 1, 2):
        heading = strip_html(parts[idx]).lower().replace(' ', '_')
        body = strip_html(parts[idx + 1])
        if heading and body:
            sections[heading] = body[:900]
    return sections


def cmd_find_and_connect_au(args: argparse.Namespace) -> dict[str, Any]:
    """Query Find & Connect Australia via its public WordPress REST JSON API (/wp-json/wp/v2/entity)."""
    query = (args.query or '').strip()
    if not query:
        raise ValueError('--query cannot be empty for find-and-connect-au')

    state_norm = (args.state or 'all').strip().lower()
    if state_norm not in FC_VALID_STATES:
        raise ValueError(f'Invalid --state {args.state!r}; choose from {sorted(FC_VALID_STATES)}')

    entity_type = (args.entity_type or 'all').strip().lower()
    limit = min(max(args.limit, 1), 50)
    per_page = 100 if (state_norm != 'all' or entity_type != 'all') else min(limit, 50)

    matched: list[dict[str, Any]] = []
    api_urls: list[str] = []
    wp_total = 0
    wp_total_pages = 1

    max_pages = 2 if (state_norm != 'all' or entity_type != 'all') else 1
    page = max(args.page, 1)

    for pg in range(page, page + max_pages):
        params = {
            'search': query,
            'per_page': str(per_page),
            'page': str(pg),
        }
        url = 'https://www.findandconnect.gov.au/wp-json/wp/v2/entity?' + urllib_parse.urlencode(params)
        api_urls.append(url)
        data, resp_headers = rate_limited_get_json(url, timeout=30)
        if not isinstance(data, list):
            raise RuntimeError('Unexpected non-list JSON from Find & Connect REST API')

        if pg == page:
            try:
                wp_total = int(resp_headers.get('x-wp-total', len(data)))
            except ValueError:
                wp_total = len(data)
            try:
                wp_total_pages = int(resp_headers.get('x-wp-totalpages', 1))
            except ValueError:
                wp_total_pages = 1

        for item in data:
            cls_list = item.get('class_list') or []
            states = sorted({c.replace('state-', '').upper() for c in cls_list if c.startswith('state-')})
            etypes = sorted({c.replace('entity-type-', '') for c in cls_list if c.startswith('entity-type-')})
            efuncs = sorted({c.replace('entity-function-', '') for c in cls_list if c.startswith('entity-function-')})

            if state_norm != 'all' and state_norm.upper() not in states:
                continue
            if entity_type != 'all' and entity_type not in etypes:
                continue

            title_raw = (item.get('title') or {}).get('rendered', '')
            excerpt_raw = (item.get('excerpt') or {}).get('rendered', '')
            content_raw = (item.get('content') or {}).get('rendered', '')
            sections = _parse_fc_sections(content_raw)

            matched.append({
                'id': item.get('id'),
                'slug': item.get('slug'),
                'title': strip_html(title_raw),
                'url': item.get('link'),
                'states': states,
                'entity_types': etypes,
                'entity_functions': efuncs,
                'excerpt': strip_html(excerpt_raw)[:450],
                'access_conditions': sections.get('access_conditions'),
                'records_summary': sections.get('records'),
                'overview': sections.get('overview'),
            })
            if len(matched) >= limit:
                break

        if len(matched) >= limit or pg >= wp_total_pages or not data:
            break

    return {
        'archive': 'Find & Connect Australia — WordPress REST JSON API (/wp-json/wp/v2/entity)',
        'status': 'VERIFIED_HTTP_200',
        'query': query,
        'state_filter': state_norm.upper() if state_norm != 'all' else 'all',
        'entity_type_filter': entity_type,
        'api_urls_queried': api_urls,
        'total_unfiltered_matches': wp_total,
        'returned': len(matched),
        'records': matched,
        'support_services_note': (
            'Find & Connect Support Services (1800 16 11 09 in Australia) and Link-Up Services '
            '(for Stolen Generations) provide free, trauma-informed records assistance and mediated '
            'reunion support for Forgotten Australians, Former Child Migrants, and Stolen Generations.'
        ),
    }


# =============================================================================
# 3. Live API: Internet Archive (ia-orphan-foundling)
# =============================================================================

IA_ORPHAN_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Orphan Trains, Foundling Hospitals, British Home Children & Orphan Asylum Reports',
        'clause': (
            '("Children\'s Aid Society" OR "Orphan Train" OR "Foundling Hospital" OR '
            '"New York Foundling" OR "Barnardo" OR "Quarrier" OR "British Home Children" OR '
            '"Orphan Asylum" OR "Foundling" OR "Enfants-Trouvés")'
        ),
    },
    'orphan-trains': {
        'label': 'New York Children\'s Aid Society, NY Juvenile Asylum & US Orphan Trains (1854–1929)',
        'clause': (
            '("Children\'s Aid Society" OR "Charles Loring Brace" OR "Orphan Train" OR '
            '"New York Juvenile Asylum" OR "Placing Out" OR "Home for the Friendless")'
        ),
    },
    'ny-foundling': {
        'label': 'New York Foundling Hospital, Sisters of Charity & Mercy Trains (1869+)',
        'clause': (
            '("New York Foundling" OR "Foundling Asylum" OR "Sisters of Charity" AND orphan)'
        ),
    },
    'london-foundling': {
        'label': 'London Foundling Hospital (Thomas Coram), Coram\'s Fields & UK Foundlings',
        'clause': (
            '("Foundling Hospital" AND (London OR Coram OR Handel)) OR "Coram" OR "Foundling Hospital"'
        ),
    },
    'british-home-children': {
        'label': 'British Home Children (Barnardo\'s, Quarriers, MacPherson, Rye, Fairbridge, Middlemore)',
        'clause': (
            '("Barnardo" OR "Quarrier" OR "MacPherson" OR "Maria Rye" OR "Fairbridge" OR '
            '"Middlemore" OR "Fegan" OR "Waifs and Strays" OR "British Home Children")'
        ),
    },
    'orphan-asylums': {
        'label': 'Historical Orphan Asylum Annual Reports & State Board of Charities Directories',
        'clause': (
            '("Orphan Asylum" OR "Orphans\' Home" OR "Board of State Charities" OR "Brefotrofio" OR "Hospicio")'
        ),
    },
}


def cmd_ia_orphan_foundling(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for orphan/foundling primary reports."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_ORPHAN_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_ORPHAN_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-orphan-foundling')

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
    raw, _ = rate_limited_get_json(url, timeout=30)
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
        'archive': 'Internet Archive — Orphan Trains, Foundling Hospitals & Child Migrant Reports',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_ORPHAN_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
        'research_note': (
            'Historic annual reports of the NY Children\'s Aid Society, Board of State Charities, '
            'and Barnardo\'s often list placing-out agent names, receiving towns, and aggregate '
            'transfer cohorts, while individual child case files remain held by the successor '
            'agencies (CAS, NY Foundling, Coram, Barnardo\'s, Quarriers) for privacy.'
        ),
    }


# =============================================================================
# 4. Live API: Wikidata MediaWiki API (wikidata-foundling-institutions)
# =============================================================================

FOUNDLING_INSTITUTION_NOTES: dict[str, dict[str, str]] = {
    'ospedale degli innocenti': {
        'country': 'Italy (Florence)',
        'founded': '1419 (opened 1445)',
        'custodian_archive': 'Archivio Storico dell\'Istituto degli Innocenti (Firenze)',
        'note': (
            'Holds extraordinary continuous registers of admitted infants (Balie e Bambini) '
            'and intact split medallions/tokens (segnali) back to 1445!'
        ),
    },
    "real casa dell'annunziata": {
        'country': 'Italy (Naples)',
        'founded': '1318 / 1343',
        'custodian_archive': 'Archivio Storico dell\'Annunziata / Archivio di Stato di Napoli',
        'note': (
            'Major Southern Italian ruota (foundling wheel) where the traditional surname '
            '"Esposito" (from expositus) originated for generations of Neapolitan foundlings.'
        ),
    },
    'london foundling hospital': {
        'country': 'United Kingdom (London)',
        'founded': '1739 (opened 1741 by Thomas Coram)',
        'custodian_archive': 'London Metropolitan Archives (LMA) & Coram (coram.org.uk)',
        'note': (
            'Famous for preserved 1741–1760 silk, coin, and ribbon admission tokens (many displayed '
            'at The Foundling Museum), General Registers, and petition/billet books at LMA.'
        ),
    },
    'foundling hospital': {
        'country': 'United Kingdom (London) / Ireland (Dublin)',
        'founded': '1739 (London) / 1704 (Dublin)',
        'custodian_archive': 'London Metropolitan Archives & Coram / National Archives of Ireland',
        'note': (
            'Distinguish London Foundling Hospital (Coram/LMA) from the Dublin Foundling Hospital '
            '(1704–1835, James\'s Street), whose surviving admission registers are partially indexed.'
        ),
    },
    'new york foundling hospital': {
        'country': 'United States (New York City)',
        'founded': '1869 (Sisters of Charity, Sr. Mary Irene Fitzgibbon)',
        'custodian_archive': 'The New York Foundling Record Access / Archdiocesan Archives',
        'note': (
            'Operated "Mercy Trains" (1870s–1929) placing Catholic infants and toddlers with '
            'families across the Midwest, South, and West; original intake ledgers remain private '
            'and accessed via The New York Foundling\'s official record-request unit.'
        ),
    },
    'hôpital des enfants-trouvés': {
        'country': 'France (Paris)',
        'founded': '1638 / 1670 (Vincent de Paul)',
        'custodian_archive': 'Archives de l\'AP-HP (Assistance Publique – Hôpitaux de Paris) & Archives de Paris',
        'note': (
            'Parisian foundling admissions (procès-verbaux d\'abandon, registres d\'inscription, '
            'colliers/médailles, and wet-nurse placement ledgers) preserved in AP-HP series.'
        ),
    },
    "children's aid society": {
        'country': 'United States (New York City)',
        'founded': '1853 (Charles Loring Brace)',
        'custodian_archive': 'New York Historical (MS collections) & Children\'s Aid (childrensaidnyc.org)',
        'note': (
            'Launched the Orphan Trains (1854–1929), placing ~200,000+ children westward. '
            'Official adoptee/descendant record inquiries go through Children\'s Aid\'s archive/post-adoption office.'
        ),
    },
    "barnardo's": {
        'country': 'United Kingdom / Canada / Australia',
        'founded': '1866 (Thomas John Barnardo)',
        'custodian_archive': 'Barnardo\'s Making Connections / Family History Service (UK)',
        'note': (
            'Sent 30,000+ British Home Children to Canada and Australia (1869–1948/1967). '
            'Access to individual case files (often containing arrival photos & consent notes) '
            'is mediated for former residents and direct descendants.'
        ),
    },
}


def _extract_wd_claims(claims: dict[str, Any], prop: str) -> tuple[list[str], list[str]]:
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


def cmd_wikidata_foundling_institutions(args: argparse.Namespace) -> dict[str, Any]:
    """Resolve historic foundling hospitals & orphan institutions via Wikidata MediaWiki API."""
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
    sdata, _ = rate_limited_get_json(search_url)
    ids = [h['id'] for h in (sdata.get('search') or []) if h.get('id')]

    norm_key = strip_accents(query).lower()
    curated_note = None
    for k, v in FOUNDLING_INSTITUTION_NOTES.items():
        if k == query.lower() or strip_accents(k) == norm_key or strip_accents(k) in norm_key:
            curated_note = v
            break

    if not ids:
        return {
            'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities — Foundling & Orphan Institutions)',
            'status': 'VERIFIED_HTTP_200',
            'query': query,
            'search_url': search_url,
            'curated_archival_note': curated_note,
            'returned': 0,
            'institutions': [],
        }

    ent_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|descriptions|aliases|claims|sitelinks',
        'languages': 'en|it|fr|es|pt|de|ko',
        'format': 'json',
    })
    edata, _ = rate_limited_get_json(ent_url)
    entities = edata.get('entities', {})

    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P17', 'P131', 'P31', 'P112', 'P485'):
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
        rdata, _ = rate_limited_get_json(ref_url)
        for rqid, rent in rdata.get('entities', {}).items():
            lbl = rent.get('labels', {}).get('en', {}).get('value')
            if lbl:
                ref_labels[rqid] = lbl

    institutions = []
    for qid in ids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})

        coords = None
        for c in claims.get('P625', []):
            dv = c.get('mainsnak', {}).get('datavalue', {}).get('value')
            if isinstance(dv, dict) and 'latitude' in dv and 'longitude' in dv:
                coords = {'latitude': dv['latitude'], 'longitude': dv['longitude']}
                break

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
        _, p31_q = _extract_wd_claims(claims, 'P31')
        _, p112_q = _extract_wd_claims(claims, 'P112')
        _, p485_q = _extract_wd_claims(claims, 'P485')
        inception, _ = _extract_wd_claims(claims, 'P571')
        dissolved, _ = _extract_wd_claims(claims, 'P576')
        viaf, _ = _extract_wd_claims(claims, 'P214')
        gnd, _ = _extract_wd_claims(claims, 'P227')
        loc, _ = _extract_wd_claims(claims, 'P244')
        isni, _ = _extract_wd_claims(claims, 'P213')
        websites, _ = _extract_wd_claims(claims, 'P856')

        enwiki = ent.get('sitelinks', {}).get('enwiki', {}).get('title')
        institutions.append({
            'qid': qid,
            'label_en': labels.get('en'),
            'description': (ent.get('descriptions') or {}).get('en', {}).get('value'),
            'labels_multilingual': labels,
            'aliases': aliases,
            'coordinates_P625': coords,
            'instance_of': [ref_labels.get(q, q) for q in p31_q[:4]],
            'located_in': [ref_labels.get(q, q) for q in p131_q[:4]],
            'country': [ref_labels.get(q, q) for q in p17_q[:4]],
            'founded_by_P112': [ref_labels.get(q, q) for q in p112_q[:4]],
            'archives_at_P485': [ref_labels.get(q, q) for q in p485_q[:4]],
            'inception_P571': inception[:2],
            'dissolved_P576': dissolved[:2],
            'identifiers': {
                'viaf_P214': viaf[:2],
                'gnd_P227': gnd[:2],
                'loc_P244': loc[:2],
                'isni_P213': isni[:2],
            },
            'official_website_P856': websites[:2],
            'enwiki_url': (
                f"https://en.wikipedia.org/wiki/{urllib_parse.quote(enwiki.replace(' ', '_'))}"
                if enwiki else None
            ),
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
        })

    return {
        'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities — Foundling & Orphan Institutions)',
        'status': 'VERIFIED_HTTP_200',
        'query': query,
        'search_url': search_url,
        'curated_archival_note': curated_note,
        'returned': len(institutions),
        'institutions': institutions,
    }


# =============================================================================
# 5. Deterministic: All 50 US States + DC OBC Access (us-obc-access)
# =============================================================================

US_OBC_STATUTES: list[dict[str, Any]] = [
    # --- UNRESTRICTED (15 states) ---
    {
        'state': 'AK', 'name': 'Alaska', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Voluntary Contact Preference & Medical History Form (does NOT block OBC release)',
        'registry_or_agency': 'Alaska Bureau of Vital Statistics',
        'notes': 'Unrestricted adult adoptee access to Original Birth Certificate (OBC) at age 18+.',
    },
    {
        'state': 'AL', 'name': 'Alabama', 'tier': 'unrestricted', 'min_age': 19,
        'contact_preference': 'Birth Parent Contact Preference Form & Medical History (does NOT block OBC release)',
        'registry_or_agency': 'Alabama Department of Public Health — Center for Health Statistics',
        'notes': 'Unrestricted access at age 19+ since 2000 law; contact preference form may accompany OBC.',
    },
    {
        'state': 'CO', 'name': 'Colorado', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference & Updated Medical History Form (does NOT block OBC)',
        'registry_or_agency': 'Colorado Department of Public Health & Environment (CDPHE)',
        'notes': 'Unrestricted adult adoptee access (18+) to non-certified/certified OBC across all adoption eras (2014/2016 reforms).',
    },
    {
        'state': 'CT', 'name': 'Connecticut', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Voluntary Contact Preference & Health History Form (does NOT block OBC)',
        'registry_or_agency': 'Connecticut Department of Public Health — Vital Records',
        'notes': 'Unrestricted OBC access for all adult adoptees (18+) regardless of birth year effective Oct 1, 2021 (PA 21-21).',
    },
    {
        'state': 'HI', 'name': 'Hawaii', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Notice/Confidentiality affidavit procedures exist, though adult adoptees (18+) can access adoption files/OBC',
        'registry_or_agency': 'Hawaii Family Court / Department of Health Vital Records',
        'notes': 'Adult adoptees (18+) have statutory right to inspect court adoption records and obtain OBC.',
    },
    {
        'state': 'KS', 'name': 'Kansas', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'None blocking release (Kansas never permanently sealed adult adoptee OBCs)',
        'registry_or_agency': 'Kansas Office of Vital Statistics (KDHE)',
        'notes': 'Historically unrestricted; adult adoptees (18+) have long been able to obtain their OBC.',
    },
    {
        'state': 'LA', 'name': 'Louisiana', 'tier': 'unrestricted', 'min_age': 24,
        'contact_preference': 'Birth Parent Contact Preference Form (does NOT block OBC release)',
        'registry_or_agency': 'Louisiana Department of Health — Vital Records Registry (and DCFS Voluntary Registry)',
        'notes': 'Unrestricted non-certified OBC access at age 24+ effective Aug 1, 2022 (HB 450).',
    },
    {
        'state': 'MA', 'name': 'Massachusetts', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Voluntary Contact Preference & Medical Info Form (does NOT block OBC)',
        'registry_or_agency': 'Massachusetts Registry of Vital Records and Statistics',
        'notes': 'Unrestricted OBC access for all adult adoptees (18+) across all birth years effective Nov 3, 2022.',
    },
    {
        'state': 'ME', 'name': 'Maine', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference Form & Medical History (does NOT block OBC)',
        'registry_or_agency': 'Maine DHHS Data, Research, and Vital Statistics (DRVS)',
        'notes': 'Unrestricted adult adoptee access (18+) to non-certified OBC since 2009.',
    },
    {
        'state': 'MN', 'name': 'Minnesota', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference Form (does NOT block OBC release)',
        'registry_or_agency': 'Minnesota Department of Health — Office of Vital Records',
        'notes': 'Unrestricted non-certified OBC access for all adult adoptees (18+) effective July 1, 2024.',
    },
    {
        'state': 'NH', 'name': 'New Hampshire', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference & Health History Form (does NOT block OBC)',
        'registry_or_agency': 'New Hampshire Division of Vital Records Administration',
        'notes': 'Unrestricted non-certified OBC access at age 18+ since 2005.',
    },
    {
        'state': 'NY', 'name': 'New York', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'No veto; Department of Health / NYC DOHMH issues certified OBC',
        'registry_or_agency': 'NYS Department of Health Vital Records / NYC Dept. of Health & Mental Hygiene',
        'notes': 'Unrestricted OBC access at age 18+ effective Jan 15, 2020 (NYC and Rest-of-State use separate portals!).',
    },
    {
        'state': 'OR', 'name': 'Oregon', 'tier': 'unrestricted', 'min_age': 21,
        'contact_preference': 'Voluntary Contact Preference Form (does NOT block OBC)',
        'registry_or_agency': 'Oregon Health Authority — Center for Health Statistics',
        'notes': 'Unrestricted OBC access at age 21+ enacted by Ballot Measure 58 (1998/2000).',
    },
    {
        'state': 'RI', 'name': 'Rhode Island', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference Form (does NOT block OBC)',
        'registry_or_agency': 'Rhode Island Department of Health — Office of Vital Records',
        'notes': 'Unrestricted non-certified OBC access for all adult adoptees (18+) effective July 1, 2022.',
    },
    {
        'state': 'VT', 'name': 'Vermont', 'tier': 'unrestricted', 'min_age': 18,
        'contact_preference': 'Contact Preference Form (does NOT block OBC; old disclosure vetoes repealed)',
        'registry_or_agency': 'Vermont Department of Health — Vital Records / Vermont Adoption Registry',
        'notes': 'Unrestricted OBC access at age 18+ effective July 1, 2023 (H.222).',
    },

    # --- RESTRICTED OR CONDITIONAL (21 states) ---
    {
        'state': 'AR', 'name': 'Arkansas', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Birth Parent Redaction Request & Contact Preference Form (redaction can mask parent name)',
        'registry_or_agency': 'Arkansas Department of Health — Vital Records',
        'notes': 'Adult adoptees (21+) may obtain OBC upon written request, subject to active birth-parent redaction requests.',
    },
    {
        'state': 'AZ', 'name': 'Arizona', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Year-split statute (pre-1968 and post-2022 vs 1968–2022 rules); confidential intermediary program',
        'registry_or_agency': 'Arizona Department of Health Services / Arizona Confidential Intermediary Program',
        'notes': 'Year-dependent access rules (pre-June 20, 1968 and Sept 28, 2021/2022+ reforms); verify exact birth-year eligibility.',
    },
    {
        'state': 'DE', 'name': 'Delaware', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Birth Parent Disclosure Veto / Non-Disclosure Statement blocks release if filed',
        'registry_or_agency': 'Delaware Office of Vital Statistics',
        'notes': 'Adoptees age 21+ may request OBC unless a birth parent filed a notarized non-disclosure veto.',
    },
    {
        'state': 'IA', 'name': 'Iowa', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Contact Preference Form & Medical History; birth parent may request Name Redaction',
        'registry_or_agency': 'Iowa Department of Health and Human Services — Bureau of Health Statistics',
        'notes': '2021 law (HF 855) opened OBCs for 18+ adoptees, subject to birth-parent redaction requests.',
    },
    {
        'state': 'IL', 'name': 'Illinois', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Birth Parent Medical Information Exchange / Redaction Denial Form (historical cutoffs)',
        'registry_or_agency': 'Illinois Department of Public Health — Adoption Registry & Medical Information Exchange',
        'notes': 'Non-certified OBC available at 21+ unless birth parent filed an active denial/redaction (varies by pre-1946 vs post-1946 rules).',
    },
    {
        'state': 'IN', 'name': 'Indiana', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Non-Release Form blocks identifying release if active',
        'registry_or_agency': 'Indiana Department of Health — Adoption History Registry',
        'notes': '2018 reform allows adult adoptee identifying access at 18+ unless a valid Non-Release Form is on file.',
    },
    {
        'state': 'KY', 'name': 'Kentucky', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Consent-based inspection; Cabinet for Health and Family Services mediates birth-parent contact',
        'registry_or_agency': 'Kentucky Cabinet for Health and Family Services / Circuit Court',
        'notes': 'Adult adoptees (21+) may inspect records if birth parents consented or are verified deceased; otherwise court order.',
    },
    {
        'state': 'MD', 'name': 'Maryland', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Disclosure Veto applies to 2000+ adoptions; pre-1947 vs 1947–1999 splits & Mutual Consent Registry',
        'registry_or_agency': 'Maryland Department of Human Services / Vital Statistics',
        'notes': 'Complex cutoff rules: pre-1947 open by request; 2000+ open at 21+ unless disclosure veto filed; 1947–1999 via registry/intermediary/court.',
    },
    {
        'state': 'MI', 'name': 'Michigan', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Denial Statement blocks identifying release (1945–1980 vs post-1980 rules)',
        'registry_or_agency': 'Michigan Central Adoption Registry (MDHHS)',
        'notes': 'Pre-1945 and 1945–1980/post-1980 statutory splits; confidential intermediary available where denial is not filed.',
    },
    {
        'state': 'MO', 'name': 'Missouri', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Contact Preference Form & Medical History; older redaction rules (2016/2018 reform)',
        'registry_or_agency': 'Missouri Department of Health & Senior Services — Bureau of Vital Records',
        'notes': 'Non-certified OBC at 18+ enacted 2016 (effective 2018 for all years), subject to Contact Preference / historical redaction options.',
    },
    {
        'state': 'MS', 'name': 'Mississippi', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Birth Parent Affidavit refusing release blocks identifying disclosure',
        'registry_or_agency': 'Mississippi Bureau of Vital Records / Department of Child Protection Services',
        'notes': 'Adult adoptees (21+) may request OBC unless birth parent filed a refusal affidavit.',
    },
    {
        'state': 'MT', 'name': 'Montana', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Disclosure Veto (for post-1997 vs pre-1967/1967–1997 statutory brackets)',
        'registry_or_agency': 'Montana DPHHS Vital Statistics / Confidential Intermediary',
        'notes': 'Statutory access depends on exact adoption year bracket (pre-1967, 1967–1997, post-1997) and disclosure vetoes.',
    },
    {
        'state': 'NE', 'name': 'Nebraska', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Complex year-based Non-Consent / Consent rules (pre-1941, 1941–1988, 1988+)',
        'registry_or_agency': 'Nebraska DHHS Vital Records',
        'notes': 'Access depends on adoption date bracket and whether birth parents filed non-consent forms.',
    },
    {
        'state': 'NJ', 'name': 'New Jersey', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Redaction Request (historical window) & Contact Preference Form',
        'registry_or_agency': 'New Jersey Department of Health — Vital Statistics and Registry',
        'notes': 'Unredacted non-certified OBC at 18+ (effective 2017) unless a birth parent filed a redaction request during the statutory window.',
    },
    {
        'state': 'OH', 'name': 'Ohio', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Redaction Request (for 1964–1996 cohort) & Contact Preference Form',
        'registry_or_agency': 'Ohio Department of Health — Vital Statistics',
        'notes': 'Pre-1964 and post-Sept 18, 1996 (after age 21) accessible; 1964–1996 opened in 2015 subject to birth-parent redaction.',
    },
    {
        'state': 'OK', 'name': 'Oklahoma', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Affidavit of Nondisclosure (blocks post-1997 OBC; pre-1997 requires court/intermediary)',
        'registry_or_agency': 'Oklahoma State Department of Health / Mutual Consent & Confidential Intermediary',
        'notes': 'Post-Nov 1, 1997 adoptions accessible at 18+ unless nondisclosure affidavit on file; earlier adoptions via intermediary/court.',
    },
    {
        'state': 'PA', 'name': 'Pennsylvania', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Name Redaction Request & Medical History Form',
        'registry_or_agency': 'Pennsylvania Department of Health — Division of Vital Records',
        'notes': 'Non-certified OBC summary at 18+ (effective Nov 2017, Act 127) unless birth parent filed redaction request.',
    },
    {
        'state': 'TN', 'name': 'Tennessee', 'tier': 'restricted-or-conditional', 'min_age': 21,
        'contact_preference': 'Contact Veto Registry (strict legal penalties for violating an active Contact Veto)',
        'registry_or_agency': 'Tennessee Department of Children\'s Services — Post-Adoption Services',
        'notes': 'Adult adoptees (21+) may access adoption records/OBC via DCS, subject to Contact Veto rules and limited historical exceptions.',
    },
    {
        'state': 'TX', 'name': 'Texas', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Central Adoption Registry (mutual consent); OBC open ONLY if adoptee already knows BOTH birth parents\' names',
        'registry_or_agency': 'Texas Vital Statistics — Central Adoption Registry (CAR)',
        'notes': 'Unique statutory rule: adult adoptees (18+) can get non-certified OBC without court order ONLY if they already submit the exact names of both birth parents.',
    },
    {
        'state': 'WA', 'name': 'Washington', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Contact Preference Form & Historical Affidavit of Nondisclosure (post-1993 rules)',
        'registry_or_agency': 'Washington State Department of Health — Center for Health Statistics',
        'notes': '2014 reform opened non-certified OBC at 18+ unless a birth parent filed a valid nondisclosure affidavit.',
    },
    {
        'state': 'WI', 'name': 'Wisconsin', 'tier': 'restricted-or-conditional', 'min_age': 18,
        'contact_preference': 'Birth Parent Affidavit consenting or withholding identity',
        'registry_or_agency': 'Wisconsin Department of Children and Families — Adoption Records Search Program',
        'notes': 'Access mediated through DCF Search Program (18+); birth parent identity released with parental consent/affidavit or death verification.',
    },

    # --- SEALED / COURT-ORDER REQUIRED (15 jurisdictions incl. DC) ---
    {
        'state': 'CA', 'name': 'California', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Mutual Consent Program (AD 902 Waiver) via CDSS / licensed adoption agency',
        'registry_or_agency': 'California Department of Social Services (CDSS) Adoptions Branch / Superior Court',
        'notes': 'OBCs are sealed upon adoption; unsealing requires a Superior Court petition showing good cause (or pre-1935 historical exceptions).',
    },
    {
        'state': 'DC', 'name': 'District of Columbia', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'No general unrestricted OBC law; court order required',
        'registry_or_agency': 'DC Superior Court Family Court / DC Vital Records Division',
        'notes': 'Sealed; requires Superior Court order upon showing of good cause/welfare.',
    },
    {
        'state': 'FL', 'name': 'Florida', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Florida Adoption Reunion Registry (FARR — mutual consent)',
        'registry_or_agency': 'Florida Department of Children and Families (FARR) / Circuit Court',
        'notes': 'OBC sealed; identifying info requires court order or mutual match via Florida Adoption Reunion Registry.',
    },
    {
        'state': 'GA', 'name': 'Georgia', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Georgia Adoption Reunion Registry (DFCS mediated consent)',
        'registry_or_agency': 'Georgia DFCS Adoption Reunion Registry / Superior Court',
        'notes': 'Sealed by default; Superior Court order or mediated consent through Georgia Adoption Reunion Registry.',
    },
    {
        'state': 'ID', 'name': 'Idaho', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Idaho Voluntary Adoption Registry',
        'registry_or_agency': 'Idaho Bureau of Vital Records and Health Statistics',
        'notes': 'Sealed; requires court order or mutual match on the Voluntary Adoption Registry.',
    },
    {
        'state': 'NC', 'name': 'North Carolina', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Confidential Intermediary Services (via original agency or County DSS)',
        'registry_or_agency': 'NC Division of Social Services / Superior Court',
        'notes': 'Sealed; requires court order or mediated Confidential Intermediary search (no unrestricted OBC).',
    },
    {
        'state': 'ND', 'name': 'North Dakota', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Child-placing agency / ND HHS mutual-consent search',
        'registry_or_agency': 'North Dakota Health & Human Services / District Court',
        'notes': 'Sealed; requires court order or mediated consent via placing agency/ND HHS.',
    },
    {
        'state': 'NM', 'name': 'New Mexico', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'CYFD / agency search & consent mediation',
        'registry_or_agency': 'New Mexico CYFD / District Court',
        'notes': 'Sealed; adult adoptee may petition court or request CYFD/agency search for consent.',
    },
    {
        'state': 'NV', 'name': 'Nevada', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Nevada State Register for Adoptions (mutual consent)',
        'registry_or_agency': 'Nevada Division of Child and Family Services / District Court',
        'notes': 'Sealed; requires court order or mutual match in State Register for Adoptions.',
    },
    {
        'state': 'SC', 'name': 'South Carolina', 'tier': 'sealed-court-order', 'min_age': 21,
        'contact_preference': 'Mutual consent / agency intermediary (21+)',
        'registry_or_agency': 'South Carolina DSS / Family Court',
        'notes': 'Sealed; requires Family Court order for good cause or written mutual consent via placing agency.',
    },
    {
        'state': 'SD', 'name': 'South Dakota', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'South Dakota Voluntary Registry (DSS)',
        'registry_or_agency': 'South Dakota Department of Social Services / Circuit Court',
        'notes': 'Sealed; requires Circuit Court order or mutual match via DSS Voluntary Registry.',
    },
    {
        'state': 'UT', 'name': 'Utah', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Utah Mutual-Consent Voluntary Adoption Registry (pre-1965 vs post-1965 nuances)',
        'registry_or_agency': 'Utah Office of Vital Records and Statistics',
        'notes': 'Sealed; requires District Court order or Mutual-Consent Registry match (check pre-1965 historic rules).',
    },
    {
        'state': 'VA', 'name': 'Virginia', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Virginia DSS / agency-mediated disclosure with birth parent consent',
        'registry_or_agency': 'Virginia Department of Social Services / Circuit Court',
        'notes': 'Sealed; requires Circuit Court order for good cause or birth-parent consent obtained via DSS/agency.',
    },
    {
        'state': 'WV', 'name': 'West Virginia', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'West Virginia Mutual Consent Voluntary Adoption Registry',
        'registry_or_agency': 'West Virginia DHHR / Circuit Court',
        'notes': 'Sealed; requires Circuit Court order or Mutual Consent Registry match.',
    },
    {
        'state': 'WY', 'name': 'Wyoming', 'tier': 'sealed-court-order', 'min_age': 18,
        'contact_preference': 'Wyoming Confidential Intermediary Program',
        'registry_or_agency': 'Wyoming Department of Family Services / District Court',
        'notes': 'Sealed; requires District Court order or Confidential Intermediary consent search.',
    },
]

_US_OBC_BY_CODE: dict[str, dict[str, Any]] = {row['state']: row for row in US_OBC_STATUTES}
_US_OBC_BY_NAME: dict[str, dict[str, Any]] = {row['name'].lower(): row for row in US_OBC_STATUTES}


def cmd_us_obc_access(args: argparse.Namespace) -> dict[str, Any]:
    """Return deterministic 50-state + DC Adoptee OBC access rules with mandatory statute-check warning."""
    tier_filter = (args.tier or 'all').strip().lower()
    valid_tiers = {'all', 'unrestricted', 'restricted-or-conditional', 'sealed-court-order'}
    if tier_filter not in valid_tiers:
        raise ValueError(f'Invalid --tier {args.tier!r}; choose from {sorted(valid_tiers)}')

    state_arg = (args.state or 'all').strip()
    if state_arg.lower() == 'all':
        rows = list(US_OBC_STATUTES)
        if tier_filter != 'all':
            rows = [r for r in rows if r['tier'] == tier_filter]
    else:
        key_up = state_arg.upper()
        key_low = state_arg.lower()
        found = _US_OBC_BY_CODE.get(key_up) or _US_OBC_BY_NAME.get(key_low)
        if not found:
            raise ValueError(
                f'Unknown US state/jurisdiction {state_arg!r}. Use 2-letter postal code (e.g., NY, TX, CA, DC) or "all".'
            )
        rows = [found]
        if tier_filter != 'all' and found['tier'] != tier_filter:
            rows = []

    counts = {
        'unrestricted': sum(1 for r in US_OBC_STATUTES if r['tier'] == 'unrestricted'),
        'restricted-or-conditional': sum(1 for r in US_OBC_STATUTES if r['tier'] == 'restricted-or-conditional'),
        'sealed-court-order': sum(1 for r in US_OBC_STATUTES if r['tier'] == 'sealed-court-order'),
    }

    enriched = [
        {
            **r,
            'verification_status': 'DOCUMENTED_VERIFY_CURRENT_STATUTE',
            'authoritative_live_tracker': 'https://adopteerightslaw.com/united-states-obc/',
        }
        for r in rows
    ]

    return {
        'source': 'US Adoptee Original Birth Certificate (OBC) Statutory Reference (All 50 States + DC)',
        'verification_status': 'DOCUMENTED_VERIFY_CURRENT_STATUTE',
        'authoritative_tracker': 'Adoptee Rights Law Center (https://adopteerightslaw.com/united-states-obc/)',
        'state_query': state_arg,
        'tier_filter': tier_filter,
        'total_jurisdictions_in_db': len(US_OBC_STATUTES),
        'tier_counts_national': counts,
        'returned': len(enriched),
        'jurisdictions': enriched,
        'mandatory_legal_and_ethics_disclaimer': [
            'DOCUMENTED_VERIFY_CURRENT_STATUTE: State adoption and OBC laws change frequently by legislative session. ALWAYS verify the current statute on Adoptee Rights Law Center (adopteerightslaw.com) and the state Department of Health / Vital Records before filing.',
            'RESPECT CONTACT PREFERENCE FORMS & VETOES: In states with legal Contact Vetoes (e.g., TN) or Contact Preference Forms, strictly honor any recorded boundary — never bypass a veto via social media or third parties.',
            'PRE-ADOPTION NAME & AMENDED CERTIFICATE TRAP: A standard post-adoption US birth certificate shows the adoptive parents\' names; only the unsealed OBC (or pre-1930s unsealed state filings / delayed certificates) reveals the birth name.',
        ],
    }


# =============================================================================
# 6. Deterministic: European & LatAm Foundling Surname Engine (detect-foundling-surname)
# =============================================================================

FOUNDLING_SURNAMES: list[dict[str, Any]] = [
    # --- ITALY (Proietti / Ruota / Post-1866 Anti-Stigma Reforms) ---
    {'surname': 'Esposito', 'variants': ['Esposto', 'Sposito'], 'region': 'Italy (Naples / Campania / Mezzogiorno)', 'meaning': 'Exposed / placed in the wheel (Latin expositus; Real Casa dell\'Annunziata di Napoli)', 'era': '14th c.–1866+'},
    {'surname': 'Esposti', 'variants': ['Degli Esposti', 'Degli\'Esposti', 'Dell\'Esposto'], 'region': 'Italy (Emilia-Romagna / Bologna / Central)', 'meaning': 'Of the exposed ones (foundlings)', 'era': '15th–19th c.'},
    {'surname': 'Proietti', 'variants': ['Proietto', 'Proietti', 'Progetti'], 'region': 'Italy (Rome / Lazio / Umbria / Abruzzo)', 'meaning': 'Thrown/cast out (Latin projectus — standard Ospedale di Santo Spirito in Sassia, Rome)', 'era': '15th–19th c.'},
    {'surname': 'Innocenti', 'variants': ['Innocente', 'Nocenti', 'Nocentini', 'Degli Innocenti'], 'region': 'Italy (Florence / Tuscany)', 'meaning': 'Innocents (after Ospedale degli Innocenti, Florence — Massacre of the Innocents)', 'era': '1445–19th c.'},
    {'surname': 'Trovato', 'variants': ['Trovati', 'Trovatelli', 'Trovatello', 'Ritrovato'], 'region': 'Italy (Sicily / Calabria / South)', 'meaning': 'Found / little found one', 'era': '16th–19th c.'},
    {'surname': 'Casadei', 'variants': ['Casadio', 'Cà di Dio', 'Casa di Dio'], 'region': 'Italy (Romagna / Emilia / Marche)', 'meaning': 'House of God (referring to the ospizio / foundling home)', 'era': '16th–19th c.'},
    {'surname': 'Diotallevi', 'variants': ['Diotaiuti'], 'region': 'Italy (Central & North)', 'meaning': 'May God raise/help thee (pious foundling wish-name)', 'era': '15th–19th c.'},
    {'surname': 'Diotisalvi', 'variants': ['Salvati', 'Salvi'], 'region': 'Italy (Tuscany / Central)', 'meaning': 'May God save thee (pious foundling wish-name)', 'era': '15th–19th c.'},
    {'surname': 'Diodati', 'variants': ['Deodato', 'Donati', 'Donato'], 'region': 'Italy (Central & South)', 'meaning': 'Given by God / Gift of God (devotional foundling surname)', 'era': '15th–19th c.'},
    {'surname': 'Benvenuti', 'variants': ['Benvenuto', 'Benvenuta'], 'region': 'Italy (Tuscany / Veneto / Lombardy)', 'meaning': 'Welcome (warm non-pejorative foundling surname)', 'era': '16th–19th c.'},
    {'surname': 'Ignoti', 'variants': ['Ignoto', 'N.N.', 'Nescio Nomen'], 'region': 'Italy (Civil & Parish Registers)', 'meaning': 'Unknown / N.N. (nomen nescio — placeholder before surname assignment)', 'era': '18th–19th c.'},
    {'surname': 'Colombo', 'variants': ['Colombi', 'Colombini'], 'region': 'Italy (Milan / Lombardy — Ospedale Maggiore Ca\' Granda)', 'meaning': 'Dove (emblem of the Holy Spirit on the Milan Ospedale Maggiore coat of arms)', 'era': '17th–19th c.'},
    {'surname': 'Ventura', 'variants': ['Venturi', 'Venturini', 'Buonaventura', 'Fortunato'], 'region': 'Italy (Veneto / Emilia / South)', 'meaning': 'Good fortune / chance (hopeful foundling surname)', 'era': '16th–19th c.'},
    {'surname': 'Speranza', 'variants': ['Spera', 'Sperandio'], 'region': 'Italy (Pan-Italian)', 'meaning': 'Hope / hope in God', 'era': '16th–19th c.'},
    {'surname': 'D\'Amore', 'variants': ['Amore', 'Amori', 'Carità'], 'region': 'Italy (Central / South)', 'meaning': 'Of love / charity', 'era': '17th–19th c.'},
    {'surname': 'Bianchi', 'variants': ['Bianchini', 'Bianco'], 'region': 'Italy (Note: ALSO common non-foundling surname!)', 'meaning': 'White (symbol of innocence; assigned in some foundling homes, though also a top patronymic/nickname surname)', 'era': '16th–19th c.'},
    {'surname': 'Pietà', 'variants': ['Della Pietà', 'Pietade'], 'region': 'Italy (Venice — Ospedale della Pietà / South)', 'meaning': 'Of Mercy / Pity (Venetian foundling ospedale)', 'era': '15th–19th c.'},
    {'surname': 'Orfano', 'variants': ['Orfani', 'Orfanelli'], 'region': 'Italy (South / Central)', 'meaning': 'Orphan', 'era': '17th–19th c.'},
    {'surname': 'Bastardi', 'variants': ['Bastardo', 'Mulo', 'Incognito'], 'region': 'Italy (Pre-1866 historical registers)', 'meaning': 'Stigmatizing pre-reform labels banned under post-unification civil law', 'era': 'Pre-1866'},
    {'surname': 'Abbandonato', 'variants': ['Abbandonati', 'Abbandono'], 'region': 'Italy (South / Sicily)', 'meaning': 'Abandoned', 'era': '18th–19th c.'},
    {'surname': 'Fiori', 'variants': ['Fiore', 'Fiorentini', 'Rosa', 'Giglio'], 'region': 'Italy (Post-1866 anti-stigma botanical names; also ordinary)', 'meaning': 'Flowers / Rose / Lily — common non-stigmatizing civil-registrar inventions after Regio Decreto 2602/1865', 'era': '1866–20th c.'},
    {'surname': 'De Angelis', 'variants': ['Angeli', 'Angelo', 'Santi', 'Santo', 'Sanctis'], 'region': 'Italy (Central / South)', 'meaning': 'Of the Angels / Saints (often paired with feast day of discovery)', 'era': '16th–19th c.'},
    {'surname': 'Napoli', 'variants': ['Romano', 'Toscano', 'Veneziano', 'Milano'], 'region': 'Italy (Often ordinary geographic surnames, ALSO assigned to foundlings)', 'meaning': 'Geographic city/region surname (verify in Atti di Nascita for "genitori ignoti")', 'era': '18th–19th c.'},

    # --- SPAIN, PORTUGAL & LATIN AMERICA (Expósitos / Inclusa / Roda) ---
    {'surname': 'Expósito', 'variants': ['Exposito', 'Espósito', 'Esposito'], 'region': 'Spain & Hispanic Americas', 'meaning': 'Exposed infant placed in the torno (foundling wheel) or casa de expósitos', 'era': '16th–20th c.'},
    {'surname': 'Exposto', 'variants': ['Esposto', 'Enjeitado'], 'region': 'Portugal, Brazil & Azores/Madeira', 'meaning': 'Placed in the Roda dos Expostos (Santa Casa da Misericórdia)', 'era': '16th–20th c.'},
    {'surname': 'De Dios', 'variants': ['Dedios', 'De Deus', 'Deus'], 'region': 'Spain, Portugal & Latin America', 'meaning': 'Of God (classic foundling surname — "child of God")', 'era': '16th–19th c.'},
    {'surname': 'De Jesús', 'variants': ['De Jesus', 'Jesús', 'Jesus'], 'region': 'Spain, Portugal & Latin America', 'meaning': 'Of Jesus (classic orphanage/baptismal foundling surname)', 'era': '16th–19th c.'},
    {'surname': 'De la Cruz', 'variants': ['Cruz', 'Da Cruz', 'Santa Cruz'], 'region': 'Spain, Portugal & Latin America', 'meaning': 'Of the Cross (widely assigned to foundlings and enslaved converts; also common devotional surname)', 'era': '16th–19th c.'},
    {'surname': 'Iglesia', 'variants': ['Iglesias', 'De la Iglesia', 'Igreja'], 'region': 'Spain, Galicia, Portugal & LatAm', 'meaning': 'Of the Church (often given to infants left at a church porch; also ordinary toponymic)', 'era': '16th–19th c.'},
    {'surname': 'Valdés', 'variants': ['Valdes', 'Valdéz'], 'region': 'Cuba / Asturias / Spain', 'meaning': 'After Bishop Gerónimo Valdés (founder of Casa de Beneficencia y Maternidad, Havana — 1711+ Cuban foundlings)', 'era': '1711–20th c.'},
    {'surname': 'Enríquez', 'variants': ['Enriquez'], 'region': 'Mexico / Spain (Selective foundling contexts)', 'meaning': 'Sometimes assigned in regional orphanages; verify "expósito / padres no conocidos" in baptism', 'era': '17th–19th c.'},
    {'surname': 'San José', 'variants': ['San Jose', 'São José', 'San Juan', 'Santamaría', 'Santa Maria'], 'region': 'Spain, Portugal & Latin America', 'meaning': 'Saint\'s-day or patron-saint foundling surnames (San José / Santamaría)', 'era': '16th–19th c.'},
    {'surname': 'Inclusa', 'variants': ['De la Inclusa'], 'region': 'Spain (Madrid La Inclusa)', 'meaning': 'Directly named after the Madrid Inclusa foundling hospital', 'era': '16th–19th c.'},
    {'surname': 'Roda', 'variants': ['Da Roda', 'De la Roda'], 'region': 'Portugal, Brazil & Spain', 'meaning': 'Named after the Roda dos Expostos (foundling wheel)', 'era': '16th–19th c.'},
    {'surname': 'Desamparados', 'variants': ['De los Desamparados'], 'region': 'Spain (Valencia Nuestra Señora de los Desamparados)', 'meaning': 'Of the Forsaken / Patroness of Foundlings in Valencia', 'era': '16th–19th c.'},
    {'surname': 'Blanco', 'variants': ['Branco', 'Gracia', 'Grácia', 'Concepción', 'Milagro', 'Rey'], 'region': 'Spain, Portugal & Latin America', 'meaning': 'White / Grace / Immaculate Conception / Miracle / King (devotional & anti-stigma foundling names)', 'era': '17th–19th c.'},

    # --- FRANCE & FRANCOPHONE (Tour d'abandon / Enfants Assistés) ---
    {'surname': 'Trouvé', 'variants': ['Trouve', 'Trouvet', 'Trouvée'], 'region': 'France & Quebec', 'meaning': 'Found (enfant trouvé — left at the tour d\'abandon or church)', 'era': '17th–19th c.'},
    {'surname': 'Dieudonné', 'variants': ['Dieudonne', 'Donné', 'Donne'], 'region': 'France, Wallonia & Francophone Americas', 'meaning': 'God-given (classic foundling / long-awaited child surname)', 'era': '17th–19th c.'},
    {'surname': 'L\'Enfant', 'variants': ['Lenfant', 'Enfant', 'Bonenfant'], 'region': 'France', 'meaning': 'The child / good child', 'era': '17th–19th c.'},
    {'surname': 'De La Porte', 'variants': ['Delaporte', 'Laporte', 'Porte'], 'region': 'France (Verify against parish baptism!)', 'meaning': 'Of the Door/Gate (sometimes given to babies left at the hospice door; also common toponymic)', 'era': '17th–19th c.'},
    {'surname': 'Champ', 'variants': ['Duchamp', 'Duchemin', 'Chemin'], 'region': 'France (Verify against baptism/procès-verbal!)', 'meaning': 'Of the Field / Of the Road (where an abandoned infant was discovered)', 'era': '18th–19th c.'},
    {'surname': 'Janvier', 'variants': ['Février', 'Avril', 'Décembre', 'Mercredi', 'Dimanche'], 'region': 'France (Napoleonic / 19th-c. Enfants Assistés)', 'meaning': 'Month or day of the week of abandonment (also ordinary calendar surnames)', 'era': '18th–19th c.'},
    {'surname': 'Saint-Jean', 'variants': ['Saint-Pierre', 'Saint-Vincent', 'Sainte-Marie'], 'region': 'France & New France', 'meaning': 'Saint\'s feast day or parish/hospital of abandonment', 'era': '17th–19th c.'},
    {'surname': 'Miséricorde', 'variants': ['Misericorde', 'Charité'], 'region': 'France (Hospices de la Charité / Miséricorde)', 'meaning': 'Named after the charitable hospice admitting abandoned infants', 'era': '17th–19th c.'},
    {'surname': 'Orphelin', 'variants': ['L\'Orphelin'], 'region': 'France', 'meaning': 'Orphan (orphanage/hospice origin)', 'era': '18th–19th c.'},

    # --- GERMANY & AUSTRIA (Findelhaus / Drehlade) ---
    {'surname': 'Findling', 'variants': ['Findelkind', 'Fündling', 'Findel', 'Fündel'], 'region': 'Germany, Austria (Vienna Findelhaus) & Switzerland', 'meaning': 'Foundling / found child (Findelhaus / Drehlade)', 'era': '17th–19th c.'},
    {'surname': 'Waisenkind', 'variants': ['Waise', 'Weise'], 'region': 'Germany & Austria', 'meaning': 'Orphan child (note: Weise is also "wise/white")', 'era': '17th–19th c.'},
    {'surname': 'Gottlieb', 'variants': ['Gotthilf', 'Gottgabe', 'Fürchtegott'], 'region': 'Germany & Austria', 'meaning': 'Loved by God / God-help / God-gift (frequently assigned in Pietist orphanages & conversion/foundling registers, though also ordinary)', 'era': '17th–19th c.'},
    {'surname': 'Niemand', 'variants': ['Unbekannt'], 'region': 'Germany (Rare historical civil placeholder)', 'meaning': 'Nobody / Unknown', 'era': '18th–19th c.'},

    # --- ENGLAND, WALES, SCOTLAND & IRELAND (Foundling Hospital / Parish / Workhouse) ---
    {'surname': 'Foundling', 'variants': ['Fundling'], 'region': 'England', 'meaning': 'Literal foundling surname in early parish registers', 'era': '16th–19th c.'},
    {'surname': 'Monday', 'variants': ['Tuesday', 'Friday', 'Sunday'], 'region': 'England (Verify against parish baptism!)', 'meaning': 'Day of discovery (e.g., abandoned on Monday; also ordinary surname)', 'era': '17th–19th c.'},
    {'surname': 'Townsend', 'variants': ['Cross', 'Church', 'Chapel', 'Porch'], 'region': 'England & Ireland (Contextual — verify parish register!)', 'meaning': 'Location where infant was found (town\'s end, market cross, church porch; also very common ordinary English surnames)', 'era': '16th–19th c.'},
    {'surname': 'Spital', 'variants': ['Spittal', 'Hospital'], 'region': 'England & Scotland (London Spitalfields / Christ\'s Hospital / Edinburgh)', 'meaning': 'Left at or raised in a charitable hospital/spital (verify parish baptism)', 'era': '16th–19th c.'},
    {'surname': 'Temple', 'variants': ['Clement', 'Pancras', 'Bride', 'Giles', 'Martin', 'Bartholomew'], 'region': 'London Parishes (Temple, St Clement Danes, St Pancras, St Bride, St Giles, St Martin, St Bartholomew)', 'meaning': '17th–18th c. London parish vestries routinely surnamed abandoned infants after the parish itself (e.g., "Mary Temple", "John Pancras")!', 'era': '1600–1834'},
    {'surname': 'Coram', 'variants': ['Coramite'], 'region': 'England (London Foundling Hospital)', 'meaning': 'After Captain Thomas Coram (or famous benefactors/governors assigned by the London Foundling Hospital after 1760)', 'era': '1741–19th c.'},
]

_ITALIAN_POST1866_EXPLANATION = {
    'statute': 'Regio Decreto 15 novembre 1865, n. 2602 (Ordinamento dello stato civile, Art. 58 / effective 1866) & later circulars',
    'rule': (
        'Italian civil registrars were forbidden from giving stigmatizing surnames (like "Bastardi", '
        '"Esposito", or "Proietti") or noble/famous local family surnames. Instead, clerks invented '
        'arbitrary, unique, pleasant-sounding surnames — often botanical (Fiori, Rosa), geographic, '
        'seasonal, compound/whimsical (e.g., Buonanno, Allegri, Chiaraluce, Dolcevita), or reversed '
        'syllables — for each infant of "genitori ignoti" (unknown parents). Consequently, post-1866 '
        'Italian foundling surnames often do NOT look like "Esposito" or "Proietti"!'
    ),
    'how_to_spot_in_civil_birth': (
        'Inspect the original Italian Atti di Nascita (Parte I or Parte II): look for phrases '
        '"dalla ruota dei proietti", "esposto/a nella ruota", "figlio/a di genitori ignoti" '
        '(parents unknown), or "nato da donna che non consente di essere nominata" (born of a woman '
        'who does not consent to be named — Italian maternal anonymity!).'
    ),
}

_ARCHIVAL_RECOVERY_STEPS: dict[str, list[str]] = {
    'italy': [
        '1. CIVIL BIRTH ACT (Atti di Nascita, 1809–1865 Stato Civile Napoleonico/Restaurazione & 1866+): Locate the birth act at Antenati (antenati.cultura.gov.it, DOCUMENTED) or Comune Stato Civile. Check for "genitori ignoti", "proietto", and the exact timestamp and street/wheel location.',
        '2. FOUNDLING HOSPITAL ADMISSION REGISTER (Brefotrofio / Ruota / Ospizio degli Esposti at Archivio di Stato): Match the civil birth date to the Brefotrofio entry — it records the exact admission number, clothing description, baptismal parish, and ANY accompanying token!',
        '3. SPLIT MEDALLIONS / TOKENS & LETTERS (Segnali / Contrassegni): Mothers frequently broke a religious medal, playing card, coin, or paper note in half, placing one half with the baby so they could reclaim the child years later. Many Archivio di Stato boxes STILL hold the physical tokens!',
        '4. WET-NURSE LEDGERS (Registri delle Balie / Baliatico): Infants were sent within days to rural wet-nurses (balie) who received monthly stipends — these ledgers track the child\'s actual rural household, survival, or subsequent adoption/legitimation!',
        '5. LATER LEGITIMATION MARGIN NOTES (Annotazioni Marginali): Check the birth act margins for a later marriage of the birth mother/parents that formally recognized ("riconoscimento" / "legittimazione") the child years afterward!',
    ],
    'iberia_latam': [
        '1. PARISH BAPTISMAL REGISTER (Libro de Bautismos / Libro de Niños Expósitos): Look for "expósito/a", "en la puerta de la iglesia", "padres no conocidos", or "en la Roda/Inclusa". CRITICAL: Look closely at the GODPARENTS (padrinos / compadres) — in many Hispanic & Luso-Brazilian parishes, the godparents or the household head ("criado en casa de...") were biological relatives!',
        '2. CASA DE EXPÓSITOS / INCLUSAS / SANTA CASA DA MISERICÓRDIA: Locate the provincial Inclusa (Spain) or Misericórdia Roda dos Expostos ledger (Portugal/Brazil), which logs the exact day/hour, physical marks, wrapped cloth, and half-tokens (marcas / sinais / cédulas).',
        '3. WET-NURSE PAYMENTS (Livros de Criação / Amas de Cría): Trace the rural ama/ama-de-leite paid by the municipal Câmara or Misericórdia.',
        '4. SUBSEQUENT RECOGNITION OR WILLS (Testamentos / Perfilhação / Reconocimiento): Check notarial escrituras and wills of the "adoptive" or godparent household for "filho natural" or perfilhação clauses.',
    ],
    'france': [
        '1. ÉTAT CIVIL BIRTH ACT (1792+): Look for "enfant trouvé", "né de père et mère inconnus", or "déposé au tour de l\'hospice".',
        '2. ARCHIVES DÉPARTEMENTALES SÉRIE X (Assistance Publique / Enfants Assistés & Enfants Trouvés): Request the child\'s Pupille de l\'Assistance dossier and the Registre d\'entrée / Procès-verbal d\'abandon.',
        '3. COLLIERS, MÉDAILLES & MARQUES: Note the numbered tin/lead collar (collier) and any halved ribbon/medal (billet/marque de reconnaissance) logged upon admission.',
        '4. REGISTRES DE NOURRICES & CONTRATS DE PLACEMENT: Trace the rural wet-nurse (nourrice) in neighboring départements (e.g., Nièvre, Yonne, Sarthe for Parisian enfants assistés) where many children remained and married.',
    ],
    'germany_austria': [
        '1. FINDELHAUS / WAISENHAUS REGISTERS: In Vienna (Wiener Findelhaus / Niederösterreichisches Landesarchiv) and major German cities, check Findelbucher and Taufmatriken noting "unehelich / Findelkind" or "N.N.".',
        '2. PATERNITY & GUARDIANSHIP FILES (Vormundschaftsakten / Alimentationsakten): Even when the father was unnamed on the birth certificate, local magistrate guardianship files often recorded the putative father for child-support (Alimente) enforcement!',
    ],
    'uk_ireland': [
        '1. PARISH BAPTISM & VESTRY MINUTES (Pre-1837/1834): Check Churchwardens\' Accounts, Overseers of the Poor Examinations, and Settlement/Bastardy Bonds — parishes aggressively investigated mothers and fathers to avoid poor-rate liability!',
        '2. LONDON FOUNDLING HOSPITAL (LMA & Coram): For 1741–1760 (General Reception) and later petitions, check Petition Books, Billet Books (preserving cloth/coin tokens!), and Inspection Books.',
        '3. DUBLIN FOUNDLING HOSPITAL (1704–1835) & IRISH WORKHOUSE REGISTERS: Check surviving admission registers and Poor Law Union (Board of Guardians) Minute Books for abandoned or boarded-out ("nursed-out") children.',
    ],
}


def _match_foundling_surname(query: str) -> list[dict[str, Any]]:
    q_norm = strip_accents(query).strip().lower()
    if not q_norm:
        return []
    matches: list[dict[str, Any]] = []
    for entry in FOUNDLING_SURNAMES:
        candidates = [entry['surname']] + list(entry['variants'])
        cand_norms = [strip_accents(c).lower() for c in candidates]
        exact = q_norm in cand_norms
        partial = any(q_norm in cn or cn in q_norm for cn in cand_norms)
        if exact or partial:
            matches.append({
                'match_quality': 'EXACT' if exact else 'VARIANT_OR_PARTIAL',
                **entry,
            })
    matches.sort(key=lambda m: 0 if m['match_quality'] == 'EXACT' else 1)
    return matches


def cmd_detect_foundling_surname(args: argparse.Namespace) -> dict[str, Any]:
    """Analyze a surname for European/Latin American foundling-wheel & parish origins."""
    surname = (args.surname or '').strip()
    region = (args.region or 'all').strip().lower()
    valid_regions = {'all', 'italy', 'iberia-latam', 'france', 'germany-austria', 'uk-ireland'}
    if region not in valid_regions:
        raise ValueError(f'Invalid --region {args.region!r}; choose from {sorted(valid_regions)}')

    if args.list_all:
        rows = FOUNDLING_SURNAMES
        if region != 'all':
            reg_map = {
                'italy': 'italy',
                'iberia-latam': ('spain', 'portugal', 'cuba', 'mexico', 'latin america'),
                'france': 'france',
                'germany-austria': ('germany', 'austria', 'switzerland'),
                'uk-ireland': ('england', 'london', 'ireland'),
            }
            tokens = reg_map[region]
            if isinstance(tokens, str):
                tokens = (tokens,)
            rows = [r for r in rows if any(t in r['region'].lower() for t in tokens)]
        return {
            'tool': 'European & Latin American Foundling Surname Catalog (60+ core patterns)',
            'status': 'DOCUMENTED',
            'region_filter': region,
            'total_cataloged_entries': len(rows),
            'entries': rows,
            'italian_post_1866_reform': _ITALIAN_POST1866_EXPLANATION,
        }

    if not surname:
        raise ValueError('Provide --surname <name> or --list-all for detect-foundling-surname')

    matches = _match_foundling_surname(surname)
    detected = len(matches) > 0

    recovery_steps: dict[str, list[str]] = {}
    if region == 'italy' or any('italy' in m['region'].lower() for m in matches):
        recovery_steps['italy'] = _ARCHIVAL_RECOVERY_STEPS['italy']
    if region == 'iberia-latam' or any(x in m['region'].lower() for m in matches for x in ('spain', 'portugal', 'cuba', 'mexico', 'latin america')):
        recovery_steps['iberia_latam'] = _ARCHIVAL_RECOVERY_STEPS['iberia_latam']
    if region == 'france' or any('france' in m['region'].lower() for m in matches):
        recovery_steps['france'] = _ARCHIVAL_RECOVERY_STEPS['france']
    if region == 'germany-austria' or any(x in m['region'].lower() for m in matches for x in ('germany', 'austria')):
        recovery_steps['germany_austria'] = _ARCHIVAL_RECOVERY_STEPS['germany_austria']
    if region == 'uk-ireland' or any(x in m['region'].lower() for m in matches for x in ('england', 'london', 'ireland')):
        recovery_steps['uk_ireland'] = _ARCHIVAL_RECOVERY_STEPS['uk_ireland']
    if not recovery_steps:
        key = region.replace('-', '_') if region != 'all' else 'italy'
        recovery_steps[key] = _ARCHIVAL_RECOVERY_STEPS.get(key, _ARCHIVAL_RECOVERY_STEPS['italy'])

    return {
        'tool': 'European & Latin American Foundling (Proietti / Ruota / Tour / Roda) Surname & Recovery Engine',
        'status': 'DOCUMENTED',
        'queried_surname': surname,
        'region_hint': region,
        'foundling_pattern_detected': detected,
        'matches_count': len(matches),
        'matches': matches,
        'important_caveat': (
            'CRITICAL ANTI-OVERINTERPRETATION RULE: Many foundling-associated surnames (e.g., Bianchi, '
            'Fiori, Rosa, Colombo, Cruz, Iglesias, Temple, Townsend, Monday, Dieudonné) ALSO arose '
            'independently as ordinary patronymic, occupational, or toponymic surnames! NEVER assume '
            'foundling origin from a surname alone — verify the ancestor\'s original civil birth act '
            'or parish baptism for explicit markers ("genitori ignoti", "expósito", "enfant trouvé", '
            '"en la ruota/roda", "nursed out"). Conversely, after Italy\'s 1865/1866 civil reform, '
            'foundlings received newly invented non-stigmatizing surnames that do NOT appear on classic lists.'
        ),
        'italian_post_1866_reform': _ITALIAN_POST1866_EXPLANATION,
        'archival_recovery_steps': recovery_steps,
    }


# =============================================================================
# 7. Deterministic: 9-Corridor Unknown-Parentage Router (route-unknown-parentage)
# =============================================================================

UNKNOWN_PARENTAGE_CORRIDORS: dict[str, dict[str, Any]] = {
    'us-domestic-adoption-obc': {
        'title': 'US Domestic Adoption, Original Birth Certificates (OBCs) & Sealed Court Records',
        'era': '1850s–present (state sealing accelerated 1930s–1970s; modern OBC reforms 1998–2024+)',
        'geography': 'All 50 US States + District of Columbia',
        'key_archives_and_portals': [
            {'name': 'Adoptee Rights Law Center — State OBC Access Tracker', 'url': 'https://adopteerightslaw.com/united-states-obc/', 'status': 'DOCUMENTED'},
            {'name': 'State Department of Health / Vital Records & Mutual Consent Registries', 'url': 'https://www.cdc.gov/nchs/w2w/', 'status': 'DOCUMENTED'},
            {'name': 'US NARA Catalog (DC, Territorial & Federal Orphanage Files)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED (CLI: nara-orphan-foundling)'},
        ],
        'primary_record_classes': [
            'Original Birth Certificate (OBC) vs. Amended Post-Adoption Birth Certificate',
            'State Adoption Registry / Confidential Intermediary / Non-Identifying Background Summary',
            'Pre-sealing 19th-century county Probate / Orphan Court guardianship dockets & legislative private acts',
            'Historical Newspaper "Adopted / Foundling / Abandoned Infant" notices & US Census ("Adopted son/daughter" 1880–1950)',
        ],
        'intermediary_and_legal_pathways': [
            'Check current statutory OBC tier first (`uv run scripts/adoptee_foundling_cli.py us-obc-access --state <ST>`), then verify live on Adoptee Rights Law Center.',
            'Request Non-Identifying Information (medical, heritage, ages of birth parents) from the placing agency even in sealed-record states.',
            'Use State Mutual Consent Registries or state-licensed Confidential Intermediaries where required.',
        ],
        'critical_traps_and_firewalls': [
            'AMENDED BIRTH CERTIFICATE TRAP: Standard certified US birth certificates issued after finalization substitute the adoptive parents and often the adoptive surname as if biological.',
            'PRE-1935/1940 DELAYED & UNSEALED RECORDS: Many adoptions before the late 1930s were informal guardianship agreements or recorded openly in county probate books.',
            'VETO & CONTACT PREFERENCE FIREWALL: Never violate a statutory Contact Veto or ignore a Contact Preference Form.',
        ],
        'gentle_first_contact_protocol': [
            'Before contacting an identified birth parent, pause and verify documentary + genetic triangulation (see `dna-genetic-genealogy-methodology`).',
            'Route first contact through a state Confidential Intermediary when available; otherwise send a private, non-demanding letter acknowledging privacy and welcoming zero-pressure medical-only exchange.',
        ],
        'companion_skills': ['dna-genetic-genealogy-methodology', 'colonial-american-and-us-state-records', 'evidence-citation-and-gps-proof-writer'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py us-obc-access --state all'],
    },
    'orphan-trains-1854-1929': {
        'title': 'US Orphan Trains, New York Children\'s Aid Society & New York Foundling Hospital (1854–1929)',
        'era': '1854–1929 (~200,000–250,000 children placed from NYC/Boston/Eastern cities to 45+ states & Canada)',
        'geography': 'New York / Boston -> Midwest, Great Plains, South & West (incl. Mercy Trains)',
        'key_archives_and_portals': [
            {'name': 'Internet Archive — NY Children\'s Aid Society & Board of Charities Reports', 'url': 'https://archive.org/', 'status': 'VERIFIED (CLI: ia-orphan-foundling --scope orphan-trains)'},
            {'name': 'National Orphan Train Complex (Concordia, Kansas)', 'url': 'https://orphantraindepot.org/', 'status': 'DOCUMENTED'},
            {'name': 'The Children\'s Aid Society & The New York Foundling Record Access Units', 'url': 'https://www.nyfoundling.org/', 'status': 'DOCUMENTED'},
            {'name': 'Wikidata Institutional Crosswalk', 'url': 'https://www.wikidata.org/', 'status': 'VERIFIED (CLI: wikidata-foundling-institutions)'},
        ],
        'primary_record_classes': [
            'Children\'s Aid Society (CAS) & NY Juvenile Asylum Intake Ledgers and Placing-Out Agent Reports',
            'New York Foundling Hospital ("Mercy Train") Baptismal & Placement Contracts (often matched by local Catholic parish priests)',
            'Local Midwest/Plains County Newspapers announcing "A Company of Homeless Children Will Arrive Tuesday"',
            '1880–1930 US Federal & State Censuses ("boarder", "ward", "adopted", "orphan", birthplace "New York")',
        ],
        'intermediary_and_legal_pathways': [
            'Direct descendants can submit formal lineage-verified record inquiries to Children\'s Aid (NYC), The New York Foundling, or the National Orphan Train Complex.',
            'Remember many Orphan Train children were NOT orphans — one or both parents were living, impoverished, widowed, or newly arrived immigrants in NYC tenements!',
        ],
        'critical_traps_and_firewalls': [
            'SURNAME REPLACEMENT & UNDOCUMENTED PLACEMENTS: Many children were never legally adopted in court — they simply took their foster family\'s surname while retaining their original given name (or vice versa)!',
            'NY FOUNDLING "MERCY TRAIN" TAGS: Children placed by the NY Foundling Hospital often carried a pinned tag or letter; check the local receiving Catholic parish baptism/confirmation entries for an annotation from NYC.',
        ],
        'gentle_first_contact_protocol': [
            'Most 1854–1929 riders are deceased, so living descendants are typically 2nd–4th cousins. When reaching out to DNA matches, share the arrival town, approximate birth year, and NYC birth-surname clue gently without asserting unverified claims.',
        ],
        'companion_skills': ['historic-newspaper-ocr-and-obituary-mining', 'dna-genetic-genealogy-methodology', 'us-vital-census-bridge'],
        'cli_followups': [
            'uv run scripts/adoptee_foundling_cli.py ia-orphan-foundling --query "Children\'s Aid Society" --scope orphan-trains',
            'uv run scripts/adoptee_foundling_cli.py wikidata-foundling-institutions --query "New York Foundling Hospital"',
        ],
    },
    'british-home-children-1869-1948': {
        'title': 'British Home Children (1869–1948 / Child Migration to Canada, Australia, NZ & South Africa)',
        'era': '1869–1948 (100,000+ UK children sent to Canada; later schemes to Australia/NZ continued to 1967/1970)',
        'geography': 'England, Scotland, Wales & Ireland -> Canada (Ontario, Quebec, Maritimes, Prairies), Australia, NZ',
        'key_archives_and_portals': [
            {'name': 'Library and Archives Canada (LAC) — Home Children, 1869–1932 Database', 'url': 'https://library-archives.canada.ca/', 'status': 'DOCUMENTED'},
            {'name': 'Barnardo\'s Family History Service / Quarriers / Middlemore / Fairbridge / Catholic Child Welfare', 'url': 'https://www.barnardos.org.uk/', 'status': 'DOCUMENTED'},
            {'name': 'Internet Archive — Barnardo\'s, Quarriers & Waifs and Strays Annuals', 'url': 'https://archive.org/', 'status': 'VERIFIED (CLI: ia-orphan-foundling --scope british-home-children)'},
            {'name': 'Find & Connect Australia (for Australian Fairbridge/Barnardo/Christian Brothers arrivals)', 'url': 'https://www.findandconnect.gov.au/', 'status': 'VERIFIED (CLI: find-and-connect-au)'},
        ],
        'primary_record_classes': [
            'UK Outward Passenger Lists (BT 27, 1890–1960) & Canadian Incoming Passenger Lists (RG 76) showing group/party shipments',
            'Barnardo\'s, Quarriers, Fegan, MacPherson, Maria Rye, Middlemore & Salvation Army Case Files (often containing intake photos & parental consent letters!)',
            'Canadian Distributing Home Inspection Books (e.g., Marchmont Belleville, Hazelbrae Peterborough, Knowlton QC, Bridge of Weir)',
            'CEF WWI Attestation Papers (RG 150) — thousands of British Home Boys enlisted in 1914–1918 and named their UK home or next-of-kin!',
        ],
        'intermediary_and_legal_pathways': [
            'Check LAC Home Children Index first to identify the EXACT sending agency (Barnardo, Quarriers, Catholic Emigration Assoc., etc.) and ship arrival date.',
            'Request the full case file directly from the successor agency\'s after-care/family-history desk (mediated proof of descent required for files under 100 years).',
        ],
        'critical_traps_and_firewalls': [
            'SILENT STIGMA & ALTERED BIRTH YEARS: Many Home Children hid their status from spouses/children due to social stigma and gave vague birthplaces ("England") or shifted ages by 1–3 years to qualify for farm labor or WWI enlistment.',
            'SIBLING SEPARATION ACROSS PROVINCES: Siblings sent on the same ship were routinely placed on separate farms — check adjacent lines on the ship manifest!',
        ],
        'gentle_first_contact_protocol': [
            'When contacting UK or Canadian cousins discovered via Home Child records, recognize that UK relatives often never knew a child was sent overseas (families were sometimes told the child had died or been adopted locally).',
        ],
        'companion_skills': ['uk-england-wales-scotland-genealogy', 'canadian-australian-nz-commonwealth-genealogy', 'migration-ship-manifests-and-border-crossings'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py ia-orphan-foundling --query "Barnardo" --scope british-home-children'],
    },
    'ireland-mother-baby-aai-2022': {
        'title': 'Ireland Mother & Baby Homes, Magdalene Laundries & Birth Information and Tracing Act 2022',
        'era': '1922–1998 (Bessborough, Sean Ross Abbey, Tuam, Castlepollard, St. Patrick\'s Navan Road, Magdalene institutions, illegal birth registrations)',
        'geography': 'Republic of Ireland (32 counties / cross-border UK & US adoptions)',
        'key_archives_and_portals': [
            {'name': 'Birth Information and Tracing Act 2022 Portal (birthinfo.ie)', 'url': 'https://www.birthinfo.ie/', 'status': 'DOCUMENTED'},
            {'name': 'Adoption Authority of Ireland (AAI) & Tusla Child and Family Agency', 'url': 'https://aai.gov.ie/', 'status': 'DOCUMENTED'},
            {'name': 'GRO Ireland (General Register Office — Adopted Children Register & Births)', 'url': 'https://www.irishgenealogy.ie/', 'status': 'DOCUMENTED'},
        ],
        'primary_record_classes': [
            'Birth Information and Tracing Act 2022 statutory release (full unredacted birth certificate, birth info, early-life info, care info, medical info)',
            'Contact Preference Register (AAI) — replaces prior total secrecy while recording whether a relative welcomes or declines contact',
            'Mother & Baby Home Institutional Admission/Discharge Registers & Commission of Investigation Archive transfers',
            'Pre-1952 (Adoption Act 1952) "nursed-out" / informal US foreign adoptions & Illegal Birth Registrations (falsified as born to adoptive parents)',
        ],
        'intermediary_and_legal_pathways': [
            'Apply under the Birth Information and Tracing Act 2022 via AAI / Tusla (`birthinfo.ie`) — legal right to birth certificates and early-life records without needing birth-parent permission!',
            'Check the Contact Preference Register FIRST and use AAI/Tusla tracing social workers when a "no contact" preference or sensitive institutional trauma is present.',
        ],
        'critical_traps_and_firewalls': [
            'NO-CONTACT PREFERENCE MANDATE: Under the 2022 Act, birth records are released even if a contact preference is registered, WITH mandatory statutory information sessions/privacy notices if "no contact" is recorded — NEVER breach a registered no-contact preference!',
            'ILLEGAL BIRTH REGISTRATIONS (ST. PATRICK\'S GUILD, ETC.): Some children were falsely registered directly as biological children of adoptive parents rather than going through a legal adoption order.',
        ],
        'gentle_first_contact_protocol': [
            'Always route first outreach through AAI/Tusla\'s free tracing social workers; survivors of Mother & Baby Homes and Magdalene Laundries often carry profound institutional trauma and strict family secrecy.',
        ],
        'companion_skills': ['irish-catholic-and-all-ireland-32-county-genealogy', 'dna-genetic-genealogy-methodology'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py ia-orphan-foundling --query "Dublin Foundling Hospital" --scope orphan-asylums'],
    },
    'australia-forgotten-child-migrants': {
        'title': 'Australia Forgotten Australians, Forced Adoptions, Stolen Generations & Former Child Migrants',
        'era': '1900s–1980s (~500,000 Forgotten Australians in institutional care, 7,000+ British/Maltese Child Migrants, Stolen Generations)',
        'geography': 'All Australian States & Territories (NSW, VIC, QLD, WA, SA, TAS, NT, ACT)',
        'key_archives_and_portals': [
            {'name': 'Find & Connect Australia (Live Institutional & Record Custodian Locator)', 'url': 'https://www.findandconnect.gov.au/', 'status': 'VERIFIED (CLI: find-and-connect-au)'},
            {'name': 'Find & Connect Support Services (1800 16 11 09) & State Adoption Information Services', 'url': 'https://www.findandconnect.gov.au/about/support-services/', 'status': 'DOCUMENTED'},
            {'name': 'AIATSIS Family History Unit & Link-Up Services (Stolen Generations)', 'url': 'https://aiatsis.gov.au/family-history', 'status': 'DOCUMENTED'},
            {'name': 'National Archives of Australia (NAA — Child Migrant Passenger & Immigration Files)', 'url': 'https://www.naa.gov.au/', 'status': 'DOCUMENTED'},
        ],
        'primary_record_classes': [
            'Find & Connect Entity Records (orphanages, Fairbridge/Bindoon/Castledare farms, mission stations, exact state archive/church custodian)',
            'State Adoption Information Services & Integrated Birth Certificates (varies by state: NSW, VIC, QLD, WA, SA, TAS, ACT, NT)',
            'NAA Child Migration Case Files (Fairbridge, Barnardo\'s, Christian Brothers WA, Northcote Farm VIC, Big Brother Movement)',
            'Ward of the State / Child Welfare Department Admission & Discharge Books (100-year privacy gates for third parties; free access for former residents)',
        ],
        'intermediary_and_legal_pathways': [
            'Run `find-and-connect-au` first to map the exact Home/Orphanage name to its current legal Record Custodian and Access Conditions.',
            'Engage Find & Connect Support Services (or Link-Up for Aboriginal and Torres Strait Islander people) for trauma-informed supported release of care files.',
        ],
        'critical_traps_and_firewalls': [
            '100-YEAR PRIVACY CLOSURES FOR NON-RESIDENTS: Care files are strictly closed to the general public, yet former residents (Forgotten Australians / Child Migrants) have priority statutory rights to their own files (with third-party redactions).',
            'CONTACT VETOES: Check state-level Contact Statements / Vetoes (historically varying across NSW, VIC, QLD, WA, SA, TAS) before attempting reunion.',
        ],
        'gentle_first_contact_protocol': [
            'Route living-family contact through State Adoption Information / Post-Adoption Resource Centres, Find & Connect Support Services, or Link-Up counselors.',
        ],
        'companion_skills': ['canadian-australian-nz-commonwealth-genealogy', 'indigenous-native-american-and-first-nations-genealogy', 'family-reunification-and-tracing-bridge'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py find-and-connect-au --query "Fairbridge" --state WA --limit 5'],
    },
    'canada-sixties-scoop-adoption': {
        'title': 'Canada Sixties Scoop, Provincial Sealed Adoptions & Indigenous Child Welfare Removals',
        'era': '1951–1980s (Sixties Scoop: ~20,000+ First Nations, Inuit & Métis children) + Provincial Domestic Adoptions',
        'geography': 'All Canadian Provinces & Territories (plus cross-border US & UK placements)',
        'key_archives_and_portals': [
            {'name': 'Sixties Scoop Healing Foundation & Indigenous Child Welfare Support', 'url': 'https://www.sixtiesscoophealing.ca/', 'status': 'DOCUMENTED'},
            {'name': 'Provincial Adoption Disclosure Registries (ServiceOntario, BC, AB, SK, MB, QC Retrouvailles, Maritimes)', 'url': 'https://www.canada.ca/', 'status': 'DOCUMENTED'},
            {'name': 'Crown-Indigenous Relations (CIRNAC) Status / Band Membership Registrars & NCTR', 'url': 'https://nctr.ca/', 'status': 'DOCUMENTED'},
        ],
        'primary_record_classes': [
            'Provincial Child Welfare / Children\'s Aid Society (CAS) & Adoption Disclosure Files (varying veto/disclosure rules by province: ON open 2009 w/ veto; BC open 1996 w/ veto; QC Loi 113/2018 & Loi 15/2022 cultural-origin reforms)',
            'CIRNAC / Indian Affairs Band Lists & Registry transfers (where Status was retained or obscured upon adoption)',
            'Church Residential School & Mission Baptismal Registers bridging pre-removal community ties',
        ],
        'intermediary_and_legal_pathways': [
            'Apply through the EXACT province where the adoption was finalized (not necessarily birth province!) for birth registration & post-adoption disclosure.',
            'For Sixties Scoop survivors, contact the province\'s Indigenous Adoption Disclosure / Liaison unit or First Nation Band Membership Clerk for trauma-informed community reconnection.',
        ],
        'critical_traps_and_firewalls': [
            'DISCLOSURE VETOES & NO-CONTACT DECLARATIONS: Ontario, BC, Alberta, and other provinces maintain enforceable Disclosure Vetoes or No-Contact Declarations — respect them unconditionally.',
            'TRIBAL/BAND SOVEREIGNTY & DNA RULE: Commercial DNA CANNOT establish Indian Status under the Indian Act or First Nation citizenship; documentary linkage to an ancestral Band/community is required.',
        ],
        'gentle_first_contact_protocol': [
            'Coordinate Indigenous cultural/family reconnection through First Nation Elders, Band Membership offices, or Sixties Scoop survivor organizations.',
        ],
        'companion_skills': ['indigenous-native-american-and-first-nations-genealogy', 'canadian-australian-nz-commonwealth-genealogy', 'quebecois-acadian-cajun-and-metis-francophone-americas-genealogy'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py ia-orphan-foundling --query "Children\'s Aid" --scope british-home-children'],
    },
    'intercountry-adoption-ncrc-global': {
        'title': 'Intercountry Adoption (South Korea NCRC July 19, 2025 Unified Archive, US A-Files & Global Hague/Pre-Hague)',
        'era': '1953–present (Post-Korean War, Vietnam Operation Babylift 1975, Romania/Russia/China/Guatemala/Colombia/India)',
        'geography': 'South Korea, Vietnam, China, Philippines, India, Eastern Europe & Latin America -> US, Europe, Australia, Canada',
        'key_archives_and_portals': [
            {'name': 'South Korea NCRC (National Center for the Rights of the Child — Unified Archive since July 19, 2025!)', 'url': 'https://www.ncrc.or.kr/ncrc_en/main.do', 'status': 'DOCUMENTED'},
            {'name': 'KAdoption Portal (Republic of Korea Adoption Information Disclosure Petitions)', 'url': 'https://www.kadoption.or.kr/en/', 'status': 'DOCUMENTED'},
            {'name': 'USCIS Genealogy / FOIA (Alien Registration A-File, IR-3 / IR-4 / Orphan Visa Packets)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
            {'name': 'US NARA Catalog (RG 59 / RG 84 / RG 85 Consular & Orphan Policy Records)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED (CLI: nara-orphan-foundling)'},
        ],
        'primary_record_classes': [
            'South Korea July 19, 2025 Single-Window Transfer: Private agencies (Holt, KWS, ESWS, SWS) transferred original adoption files into public NCRC custody — file an Adoption Information Disclosure Petition via NCRC/KAdoption!',
            'USCIS A-File (FOIA for living adoptee\'s own immigration file!): Often preserves the foreign birth certificate, orphanage relinquishment/police abandonment report, medical sheet, and US consular visa!',
            'Korean Family Relations Register (Hojoek / Jejeok / Family Relationship Certificate) & Police Missing-Person DNA Registry (329 / KNPA for foundlings)',
            'International Social Service (ISS) cross-border mediated family tracing',
        ],
        'intermediary_and_legal_pathways': [
            'For US intercountry adoptees: ALWAYS request your own complete USCIS A-File via FOIA (`first.uscis.gov`) — it frequently contains original foreign-language documents never handed to adoptive parents!',
            'For Korean adoptees: Petition through NCRC (`ncrc.or.kr` / `kadoption.or.kr`) under the Special Act on Adoption, recognizing the historic July 19, 2025 public archive consolidation (plus Korean National Police DNA comparison if foundling/unaccompanied).',
        ],
        'critical_traps_and_firewalls': [
            'FABRICATED OR "PAPER ORPHAN" HISTORIES: In multiple intercountry programs (historically Korea, Guatemala, Cambodia, Nepal, etc.), relinquishment papers or police "found on street" reports were sometimes standardized or inaccurate. Cross-check original hospital/police logs via NCRC/ISS and DNA cautiously.',
            'CITIZENSHIP VERIFICATION ALERT (US): Pre-Child Citizenship Act of 2000 adoptees entered on IR-4 or older visas should verify US naturalization/citizenship documentation before international travel.',
        ],
        'gentle_first_contact_protocol': [
            'Use NCRC / KAdoption / ISS professional bilingual social workers to verify whether a birth mother/family has consented to contact; in Korea and East Asia, single-mother stigma historically forced complete secrecy from later spouses and children.',
        ],
        'companion_skills': ['japanese-okinawan-and-korean-genealogy', 'east-and-southeast-asian-genealogy', 'family-reunification-and-tracing-bridge'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py nara-orphan-foundling --query "Korea adoption" --scope consular-intercountry'],
    },
    'european-foundling-wheels-tokens': {
        'title': 'European & Latin American Foundling Wheels (Ruota, Tour d\'abandon, Inclusa, Roda dos Expostos, Findelhaus)',
        'era': '14th century–early 20th century (abolished mostly 1860s–1920s)',
        'geography': 'Italy, France, Spain, Portugal, Latin America (Cuba, Brazil, Mexico), Austria/Germany, England & Ireland',
        'key_archives_and_portals': [
            {'name': 'Wikidata Foundling Institutions (Coordinates & Custodian Crosswalk)', 'url': 'https://www.wikidata.org/', 'status': 'VERIFIED (CLI: wikidata-foundling-institutions)'},
            {'name': 'Portale Antenati (Italy Stato Civile — Atti di Nascita "genitori ignoti")', 'url': 'https://antenati.cultura.gov.it/', 'status': 'DOCUMENTED'},
            {'name': 'French Archives Départementales Série X (Enfants Assistés) & AP-HP Paris', 'url': 'https://francearchives.gouv.fr/', 'status': 'DOCUMENTED'},
            {'name': 'London Metropolitan Archives / Coram & Portuguese Santa Casa / Digitarq', 'url': 'https://www.coram.org.uk/', 'status': 'DOCUMENTED'},
        ],
        'primary_record_classes': [
            'Civil Birth Acts & Parish Baptisms marking "genitori ignoti / expósito / enfant trouvé / Findelkind"',
            'Brefotrofio / Inclusa / Roda / Tour Admission Ledgers (date, exact hour, clothing, baptism)',
            'Split Tokens & Medallions (Segnali / Contrassegni / Billet / Marcas) preserved in Archivio di Stato or LMA',
            'Wet-Nurse Ledgers (Baliatico / Amas de cría / Nourrices) & Later Legitimation Marginalia',
        ],
        'intermediary_and_legal_pathways': [
            'Run `detect-foundling-surname` on the ancestral surname, then inspect the civil birth act for the exact hospice/wheel name and look up the Archivio di Stato / Série X / Misericórdia inventory.',
            'Check marginal annotations on BOTH the birth act and marriage record for delayed parental recognition (legittimazione / perfilhação).',
        ],
        'critical_traps_and_firewalls': [
            'ITALIAN POST-1866 INVENTED SURNAMES: After Regio Decreto 2602/1865 (1866), clerks stopped assigning "Esposito/Proietti" and invented unique botanical/whimsical names — never dismiss foundling status solely because a surname looks ordinary!',
            'GODPARENT & HOUSEHOLD CLUE IN IBERIA/LATAM: In Spanish and Portuguese parishes, an expósito\'s padrinos (godparents) or foster family ("criado en casa de...") were frequently maternal relatives.',
        ],
        'gentle_first_contact_protocol': [
            'Records are predominantly historical (pre-1925), but if tracing a 20th-century European maternal-anonymity birth (e.g., French accouchement sous X via CNAOP or Italian 100-year anonymous-birth rule), route exclusively through the statutory national council (CNAOP in France; Tribunale per i Minorenni in Italy).',
        ],
        'companion_skills': ['italian-state-archives-genealogy', 'french-belgian-francophone-genealogy', 'iberian-spanish-portuguese-genealogy', 'brazilian-mexican-and-andean-indigenous-mestizo-genealogy'],
        'cli_followups': [
            'uv run scripts/adoptee_foundling_cli.py detect-foundling-surname --surname "Proietti" --region italy',
            'uv run scripts/adoptee_foundling_cli.py wikidata-foundling-institutions --query "Ospedale degli Innocenti"',
        ],
    },
    'npe-donor-conceived-consent-protocol': {
        'title': 'Non-Paternal Event (NPE), Unexpected DNA Parentage & Donor-Conceived Person Discovery',
        'era': 'Historical NPEs (any era) & Modern Donor Conception (1940s–present)',
        'geography': 'Global (autosomal DNA networks, donor registries & statutory donor-conceived portals)',
        'key_archives_and_portals': [
            {'name': 'DNA Painter WATO (What Are The Odds?) & Dana Leeds Method (Cross-linked to dna-genetic-genealogy-methodology)', 'url': 'https://dnapainter.com/tools/wato', 'status': 'DOCUMENTED'},
            {'name': 'Donor Sibling Registry (DSR) & UK HFEA (Opening the Register — 18+ since Oct 2023 for 2005+ donations!)', 'url': 'https://www.hfea.gov.uk/', 'status': 'DOCUMENTED'},
            {'name': 'Australia State Donor Conception Registers (e.g., VARTA/VIC central registers with retrospective access)', 'url': 'https://www.varta.org.au/', 'status': 'DOCUMENTED'},
        ],
        'primary_record_classes': [
            'Autosomal DNA Shared-Match Clusters (Leeds Method 70–400 cM) & Shared cM Project v4.0 probabilities',
            'WATO Hypothesis Trees testing candidate biological fathers / grandparents (with full-vs-half sibling & endogamy checks)',
            'Statutory Donor Conception Registers (UK HFEA post-April 2005 donors identifiable at 18 starting Oct 2023; Victoria/Australia retrospective access)',
            'Historical Circumstantial Convergence: residences, workplaces, clinic locations, obituaries, yearbooks & military stations matching conception month',
        ],
        'intermediary_and_legal_pathways': [
            'Build and independently verify the genetic + documentary tree BEFORE contacting anyone (use `dna-genetic-genealogy-methodology` for cM/X-DNA/WATO verification).',
            'Screenshot and archive match details privately (NEVER publish living matches\' names/kits!) because distressed matches sometimes privatize profiles upon unexpected contact.',
            'For donor-conceived persons in statutory jurisdictions (UK HFEA, VIC/NSW/WA/SA Australia, etc.), use the state Donor Register\'s counseling & intermediary pathway first.',
        ],
        'critical_traps_and_firewalls': [
            'ZERO-DOXXING & LIVING-PRIVACY MANDATE: NEVER publish a living biological parent\'s, donor\'s, or DNA match\'s name, address, employer, or profile in public trees, forums, or AI outputs.',
            'DO NOT AMBUSH THIRD PARTIES: NEVER message a candidate biological father\'s spouse, children, siblings, or employer first, and NEVER post on public social media.',
            'ENDOGAMY & HALF-SIBLING TRAPS: Always check whether shared cM could reflect pedigree collapse/endogamy or a close collateral (uncle/half-sibling/grandfather) rather than assuming one hypothesis prematurely.',
        ],
        'gentle_first_contact_protocol': [
            '1. PRIVATE DIRECT MESSAGE ONLY: Contact ONLY the specific candidate parent, donor, or closest consenting match privately (never via relatives or work email).',
            '2. GENTLE, NON-DEMANDING FRAMING: State your birth year/place calmly, explain you took a DNA test for health/heritage and noticed an unexpected close match, and offer time/space without demanding a relationship.',
            '3. MEDICAL-ONLY OPTION: Explicitly offer a low-stakes option to share family medical history only if they prefer no ongoing contact.',
            '4. RESPECT IMMEDIATE NO-CONTACT: If the person denies, asks for time, or declines contact, respect that boundary immediately without follow-up pressure.',
        ],
        'companion_skills': ['dna-genetic-genealogy-methodology', 'family-reunification-and-tracing-bridge', 'evidence-citation-and-gps-proof-writer'],
        'cli_followups': ['uv run scripts/adoptee_foundling_cli.py us-obc-access --state all'],
    },
}


def cmd_route_unknown_parentage(args: argparse.Namespace) -> dict[str, Any]:
    """Route any of 9 adoptee, foundling, child-migrant, and unknown-parentage corridors."""
    corridor = (args.corridor or '').strip().lower()
    if corridor not in UNKNOWN_PARENTAGE_CORRIDORS:
        raise ValueError(f'Unknown --corridor {args.corridor!r}')
    info = UNKNOWN_PARENTAGE_CORRIDORS[corridor]
    return {
        'corridor': corridor,
        'all_available_corridors': list(UNKNOWN_PARENTAGE_CORRIDORS.keys()),
        **info,
        'mandatory_trauma_informed_ethic': (
            'TRAUMA-INFORMED, ZERO-DOXXING & INTERMEDIARY-FIRST MANDATE: Never publish or expose '
            'living adoptees\', birth parents\', donors\', or DNA matches\' PII. Always lead with '
            'official state/agency intermediary channels where available, strictly honor contact vetoes '
            'and contact-preference forms, and follow gentle, private, non-ambushing first-contact protocols.'
        ),
    }


# =============================================================================
# CLI Parser & Main
# =============================================================================


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='adoptee_foundling_cli.py',
        description=(
            'Stdlib-only CLI for Adoptee, Foundling, Orphan Train, Child Migrant & Unknown-Parentage '
            'Genealogy (4 live HTTP 200 APIs + 3 deterministic forensic/statutory/routing tools).'
        ),
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. nara-orphan-foundling
    p1 = sub.add_parser(
        'nara-orphan-foundling',
        help='Live US NARA Catalog v3 (WAF-safe keywords) for orphan asylums, boarding schools, Freedmen & DP children.',
    )
    p1.add_argument('--query', default='', help='Clean keyword query (e.g., "orphan asylum", "Carlisle Indian School", "Freedmen orphan").')
    p1.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p1.add_argument('--scope', default='all', choices=list(NARA_ORPHAN_SCOPES.keys()))
    p1.add_argument('--record-group', default=None, help='Optional NARA RG (e.g. 105, 75, 85, 59, 260, 278, 351).')
    p1.add_argument('--online-only', action='store_true')
    p1.add_argument('--raw', action='store_true')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', default=None)

    # 2. find-and-connect-au
    p2 = sub.add_parser(
        'find-and-connect-au',
        help='Live Australia Find & Connect institutional locator (/wp-json/wp/v2/entity) for Forgotten Australians & Child Migrants.',
    )
    p2.add_argument('--query', required=True, help='Institution, home, or organization name (e.g., "Fairbridge", "Barnardo", "Moore River").')
    p2.add_argument('--state', default='all', help='all, NSW, VIC, QLD, WA, SA, TAS, NT, ACT')
    p2.add_argument('--entity-type', default='all', dest='entity_type', help='Optional filter: all, home, organisation, archival-collection, etc.')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--page', type=int, default=1)
    p2.add_argument('--output', default=None)

    # 3. ia-orphan-foundling
    p3 = sub.add_parser(
        'ia-orphan-foundling',
        help='Live Internet Archive texts (Orphan Trains, NY Foundling, London Foundling, Barnardo/British Home Children).',
    )
    p3.add_argument('--query', default='', help='Search terms (optional if --scope is non-all).')
    p3.add_argument('--scope', default='all', choices=list(IA_ORPHAN_SCOPES.keys()))
    p3.add_argument('--year-min', default=None)
    p3.add_argument('--year-max', default=None)
    p3.add_argument('--raw', action='store_true')
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', default=None)

    # 4. wikidata-foundling-institutions
    p4 = sub.add_parser(
        'wikidata-foundling-institutions',
        help='Live Wikidata MediaWiki API resolving historic foundling hospitals & orphan institutions + coordinates.',
    )
    p4.add_argument('--query', required=True, help='Institution name (e.g., "Ospedale degli Innocenti", "London Foundling Hospital").')
    p4.add_argument('--language', default='en')
    p4.add_argument('--limit', type=int, default=5)
    p4.add_argument('--output', default=None)

    # 5. us-obc-access
    p5 = sub.add_parser(
        'us-obc-access',
        help='Deterministic 50-state + DC Adoptee Original Birth Certificate (OBC) access reference (DOCUMENTED_VERIFY_CURRENT_STATUTE).',
    )
    p5.add_argument('--state', default='all', help='Two-letter state code (e.g., NY, TX, CA, DC) or "all".')
    p5.add_argument('--tier', default='all', choices=['all', 'unrestricted', 'restricted-or-conditional', 'sealed-court-order'])
    p5.add_argument('--output', default=None)

    # 6. detect-foundling-surname
    p6 = sub.add_parser(
        'detect-foundling-surname',
        help='Deterministic European & Latin American foundling (Proietti/Ruota/Tour/Roda) surname detector & archive recovery engine.',
    )
    p6.add_argument('--surname', default='', help='Surname to test (e.g., Esposito, Proietti, Expósito, Trouvé, Findling, Temple).')
    p6.add_argument('--region', default='all', choices=['all', 'italy', 'iberia-latam', 'france', 'germany-austria', 'uk-ireland'])
    p6.add_argument('--list-all', action='store_true', help='List all cataloged foundling surnames (optionally filtered by --region).')
    p6.add_argument('--output', default=None)

    # 7. route-unknown-parentage
    p7 = sub.add_parser(
        'route-unknown-parentage',
        help='Deep 9-corridor trauma-informed router for adoptees, foundlings, child migrants, donor-conceived & NPE discovery.',
    )
    p7.add_argument('--corridor', required=True, choices=list(UNKNOWN_PARENTAGE_CORRIDORS.keys()))
    p7.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'nara-orphan-foundling': cmd_nara_orphan_foundling,
        'find-and-connect-au': cmd_find_and_connect_au,
        'ia-orphan-foundling': cmd_ia_orphan_foundling,
        'wikidata-foundling-institutions': cmd_wikidata_foundling_institutions,
        'us-obc-access': cmd_us_obc_access,
        'detect-foundling-surname': cmd_detect_foundling_surname,
        'route-unknown-parentage': cmd_route_unknown_parentage,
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
