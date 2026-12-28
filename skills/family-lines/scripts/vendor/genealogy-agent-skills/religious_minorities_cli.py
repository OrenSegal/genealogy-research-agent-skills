#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Amish, Mennonite, Quaker, Huguenot & Religious Minorities Genealogy.

Verified Live HTTP 200 Subcommands:
  uk-gazette-minorities        Official UK Gazettes (London, Edinburgh, Belfast)
                               for Huguenot/Walloon naturalizations & denizations,
                               Quaker/Moravian/Non-Conformist trusts, estates &
                               legal notices
  delpher-mennonite-walloon    Koninklijke Bibliotheek Delpher SRU (jsru.kb.nl:
                               DDD_artikel using date >= YYYY AND date <= YYYY,
                               plus optional :ocr XML full-text resolver) for
                               Doopsgezinden/Mennonite, Waalse Kerk/Walloon &
                               Hernhutter/Quaker Dutch historic newspapers
  ia-religious-minorities      Internet Archive (archive.org/advancedsearch.php)
                               for Hinshaw Quaker Genealogy, Huguenot Society of
                               London, Strassburger-Hinke, Moravian, Mennonite,
                               Amish, Schwenkfelder, Waldensian & Doukhobor texts
  nara-minorities              US NARA Catalog v3 (/proxy/v3/records/search) with
                               clean WAF-safe keywords for WWI/WWII conscientious
                               objectors, Mennonite/Doukhobor/Molokan/Quaker
                               immigration, naturalization & BIA Quaker files

Deterministic Forensic, Calendar & Routing Subcommands:
  quaker-date-and-meeting      Exact pre-1752 vs post-1752 Quaker ordinal month
                               & First-Seventh Day weekday converter (Lady Day
                               double-dating, 1751 short year, Sept 1752 gap,
                               Julian -> Gregorian) + Monthly Meeting checklist
  decode-sectarian-records     Deterministic glossary & phrase decoder for 70+
                               Quaker, Amish/Mennonite, Moravian, Huguenot,
                               Waldensian/Brethren/Schwenkfelder/LDS & Russian
                               sectarian archival terms
  route-denomination           9-denomination archival router with VERIFIED vs
                               DOCUMENTED tags, migration corridors, and traps

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/religious_minorities_ratelimit.lock), explicit User-Agent.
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

LOCK_FILE = '/tmp/religious_minorities_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'ReligiousMinoritiesGenealogyCLI/1.0 '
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
                raise RateLimitError(f'HTTP 429 from {url}: {body}') from exc
            raise RuntimeError(f'HTTP {exc.code} from {url}: {body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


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
# 1. Live API: Official UK Gazettes (uk-gazette-minorities)
# =============================================================================

GAZETTE_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Huguenot, Quaker, Moravian, Mennonite & Non-Conformist UK Notices',
        'clause': (
            'Huguenot OR Walloon OR "French Protestant" OR "Threadneedle Street" OR '
            'Quaker OR "Society of Friends" OR Moravian OR "United Brethren" OR '
            'Fulneck OR Mennonite OR Waldensian OR "Non-Conformist" OR Dissenters'
        ),
    },
    'huguenot-naturalisation': {
        'label': 'Huguenot & Walloon Naturalisations, Denizations, Royal Bounty & French Churches',
        'clause': (
            '(Huguenot OR Walloon OR "French Protestant" OR "Threadneedle Street" '
            'OR Spitalfields OR Portarlington OR Denization OR Naturalisation OR Naturalization)'
        ),
    },
    'quaker-friends': {
        'label': 'Quaker (Society of Friends) Meeting Houses, Affirmations, Estates & Conscientious Notices',
        'clause': (
            '(Quaker OR Quakers OR "Society of Friends" OR "Friends Meeting" '
            'OR "Meeting House" OR "Meeting-House")'
        ),
    },
    'moravian-brethren': {
        'label': 'Moravian (Unitas Fratrum) Congregations: Fulneck, Ockbrook, Fairfield, Gracehill & London',
        'clause': (
            '(Moravian OR "United Brethren" OR "Unitas Fratrum" OR Herrnhut '
            'OR Fulneck OR Ockbrook OR Gracehill)'
        ),
    },
    'nonconformist-trusts': {
        'label': 'Non-Conformist Chapels, Dissenters, Baptists, Mennonites & Waldensian Appeals',
        'clause': (
            '("Non-Conformist" OR Nonconformist OR Dissenters OR Mennonite OR '
            'Waldensian OR Vaudois OR "Meeting-House" OR "Chapel Trust")'
        ),
    },
    'estates-probate': {
        'label': 'Probate, Creditors & Deceased Estates Tied to Quaker/Moravian/Huguenot Communities',
        'clause': (
            '(Probate OR Administration OR "Deceased Estate" OR Creditor) AND '
            '(Quaker OR Moravian OR Huguenot OR Walloon OR "French Church" OR Dissenters)'
        ),
    },
}


def cmd_uk_gazette_minorities(args: argparse.Namespace) -> dict[str, Any]:
    """Query Official UK Gazettes JSON API for religious-minority notices."""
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
        raise ValueError('Provide --query or select a --scope for uk-gazette-minorities')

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
            'Historical pre-1950 Gazette entries commonly return category=null. '
            'Use Gazette notices to trace Huguenot/Walloon naturalizations & denizations, '
            'Quaker and Moravian Meeting House charity/trustee appointments, non-conformist '
            'burial grounds, and deceased estate creditor calls.'
        ),
    }


# =============================================================================
# 2. Live API: Dutch KB Delpher SRU (delpher-mennonite-walloon)
# =============================================================================

DELPHER_MINORITY_REGIONS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Dutch Doopsgezinden (Mennonites), Waalse Kerk (Walloons/Huguenots), Hernhutters & Quakers',
        'clause': (
            '(Doopsgezind OR Doopsgezinden OR Doopsgezinde OR Mennoniet OR Mennonieten '
            'OR "Waalse Kerk" OR "Waalsche Kerk" OR "Waalsche Gemeente" OR Hugenoten '
            'OR Hernhutter OR Hernhutters OR Broedergemeente OR Kwakers)'
        ),
    },
    'doopsgezind-mennonite': {
        'label': 'Doopsgezinden & Mennonites (Friesland, Noord-Holland, Groningen, Danzig/Russia Relief)',
        'clause': (
            '(Doopsgezind OR Doopsgezinden OR Doopsgezinde OR Mennoniet OR Mennonieten '
            'OR "Menno Simons" OR "Algemeene Doopsgezinde")'
        ),
    },
    'waalse-kerk-huguenot': {
        'label': 'Waalse Kerk / Église Wallonne & Huguenot Refuge Press in the Netherlands',
        'clause': (
            '("Waalse Kerk" OR "Waalsche Kerk" OR "Waalsche Gemeente" OR "Waalse Gemeente" '
            'OR "Eglise Wallonne" OR Hugenoten OR Hugenoot)'
        ),
    },
    'hernhutter-moravian': {
        'label': 'Moravians / Hernhutters & Evangelische Broedergemeente (Zeist, Haarlem, Suriname)',
        'clause': (
            '(Hernhutter OR Hernhutters OR Broedergemeente OR "Evangelische Broedergemeente" OR Zeist)'
        ),
    },
    'quaker-kwakers': {
        'label': 'Dutch & British Quakers (Kwakers / Genootschap der Vrienden)',
        'clause': '(Kwaker OR Kwakers OR Quaker OR Quakers OR "Genootschap der Vrienden")',
    },
    'familieberichten': {
        'label': 'Historic Dutch Minority Birth, Marriage & Death Notices (Familieberichten)',
        'clause': (
            '(Doopsgezind OR Doopsgezinde OR "Waalse Kerk" OR "Waalsche Kerk" OR '
            'Hernhutter OR Broedergemeente) AND (overleden OR gehuwd OR geboren)'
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


def cmd_delpher_mennonite_walloon(args: argparse.Namespace) -> dict[str, Any]:
    """Query KB Delpher SRU (DDD_artikel) scoped to Doopsgezinden, Waalse Kerk & Moravians."""
    region = (args.region or 'all').strip().lower()
    if region not in DELPHER_MINORITY_REGIONS:
        raise ValueError(f'Unknown --region {args.region!r}')

    cql_parts: list[str] = []
    q_fmt = _format_cql_term(args.query or '')
    if q_fmt:
        cql_parts.append(q_fmt)

    reg_clause = DELPHER_MINORITY_REGIONS[region]['clause']
    if reg_clause and not args.raw:
        cql_parts.append(reg_clause)

    if not cql_parts:
        raise ValueError('Provide --query or a --region for delpher-mennonite-walloon')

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
        'archive': 'Koninklijke Bibliotheek Delpher SRU (DDD_artikel — Doopsgezinden, Waalse Kerk & Hernhutters)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'region': region,
        'region_label': DELPHER_MINORITY_REGIONS[region]['label'],
        'article_type': args.type,
        'cql_query': cql,
        'diagnostic': diag_msg or None,
        'total_records': int(total_text) if total_text.isdigit() else len(records),
        'returned': len(records),
        'records': records,
        'research_note': (
            'Delpher DDD_artikel requires CQL `date >= YYYY AND date <= YYYY` (never `date within`). '
            'Pass --fetch-ocr N to resolve `:ocr` XML excerpts from historic Dutch newspapers covering '
            'Doopsgezind (Mennonite) communities, Waalse Kerk (Walloon/Huguenot) congregations, and Zeist Moravians.'
        ),
    }


# =============================================================================
# 3. Live API: Internet Archive (ia-religious-minorities)
# =============================================================================

IA_MINORITY_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Quaker, Huguenot, Mennonite, Amish, Moravian, Schwenkfelder, Waldensian & Doukhobor Primary Texts',
        'clause': (
            '(Hinshaw OR "Quaker Genealogy" OR "Huguenot Society" OR Strassburger OR '
            'Moravian OR Mennonite OR Amish OR Schwenkfelder OR Waldensian OR '
            'Vaudois OR Doukhobor OR Molokan OR Dunkard OR Tunkers OR Ephrata)'
        ),
    },
    'quaker-hinshaw': {
        'label': 'Hinshaw Encyclopedia of American Quaker Genealogy, Monthly Meeting Digests & Besse Sufferings',
        'clause': (
            '(Hinshaw OR "Encyclopedia of American Quaker Genealogy" OR "Society of Friends" '
            'OR "Monthly Meeting" OR "Friends Historical" OR "Quaker Arrivals" OR Besse)'
        ),
    },
    'huguenot-walloon': {
        'label': 'Huguenot Society of London Quarto Series, Threadneedle Street, Denizations & US/SA Settlements',
        'clause': (
            '("Huguenot Society" OR Huguenot OR Huguenots OR Walloon OR "Threadneedle Street" '
            'OR "Edict of Nantes" OR "Manakintown" OR "New Paltz" OR Portarlington)'
        ),
    },
    'amish-mennonite-brethren': {
        'label': 'Mennonite, Amish, Strassburger-Hinke Pennsylvania German Pioneers, Dunkard/Brethren & Ephrata',
        'clause': (
            '(Mennonite OR Mennonites OR Amish OR Strassburger OR "Pennsylvania German Pioneers" '
            'OR Anabaptist OR Dunkard OR Tunkers OR "Church of the Brethren" OR Ephrata OR "Ausbund")'
        ),
    },
    'moravian-schwenkfelder': {
        'label': 'Moravian (Unitas Fratrum / Bethlehem / Wachovia / Herrnhut) & Schwenkfelder Genealogies',
        'clause': (
            '(Moravian OR "Unitas Fratrum" OR Herrnhut OR "Wachovia" OR Bethlehem '
            'OR Lebenslauf OR Schwenkfelder OR Schwenckfeld)'
        ),
    },
    'waldensian-vaudois': {
        'label': 'Waldensian / Vaudois (Piedmont Valleys, Glorieuse Rentrée, Uruguay & Valdese NC)',
        'clause': '(Waldensian OR Waldenses OR Vaudois OR "Torre Pellice" OR Valdese OR Piedmont)',
    },
    'lds-pioneer': {
        'label': 'LDS / Mormon Pioneer Overland Travel, Perpetual Emigrating Fund, Millennial Star & Nauvoo',
        'clause': (
            '("Perpetual Emigrating" OR "Mormon Pioneer" OR "Millennial Star" OR Nauvoo '
            'OR "Winter Quarters" OR "Handcart" OR "Latter-day Saints")'
        ),
    },
    'doukhobor-molokan': {
        'label': 'Doukhobors, Molokans & Russian Old Believers (1899 Canada, Transcaucasia & US/Mexico)',
        'clause': '(Doukhobor OR Doukhobors OR Dukhobor OR Molokan OR Molokans OR "Old Believers" OR Starovery)',
    },
}


def cmd_ia_religious_minorities(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for primary religious-minority publications."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_MINORITY_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_MINORITY_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-religious-minorities')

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
        'archive': 'Internet Archive — Religious Minorities Primary Works & Published Transcripts',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_MINORITY_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
    }


# =============================================================================
# 4. Live API: NARA Catalog v3 (nara-minorities)
# =============================================================================

NARA_MINORITY_RGS: dict[str, str] = {
    '21': 'Records of District Courts of the United States (Naturalizations & Alien Petitions)',
    '29': 'Records of the Bureau of the Census (Federal & Territorial Censuses)',
    '36': 'Records of the U.S. Customs Service (1820-1891 Port Passenger Lists)',
    '48': 'Records of the Office of the Secretary of the Interior (Utah Territory & Land)',
    '49': 'Records of the Bureau of Land Management (Homestead & Territorial Land Entries)',
    '59': 'General Records of the Department of State (Passports, Consular Dispatches & Emigration)',
    '75': 'Records of the Bureau of Indian Affairs (incl. Grant\'s 1869 Quaker Peace Policy Agencies)',
    '85': 'Records of the Immigration and Naturalization Service (Ship/Border Manifests, C-Files, A-Files)',
    '94': 'Records of the Adjutant General\'s Office (Pre-WWI Military & Exemption Records)',
    '147': 'Records of the Selective Service System (World War II Draft & 4-E Conscientious Objector CPS)',
    '153': 'Records of the Office of the Judge Advocate General (Army) (WWI Conscientious Objector Court-Martials)',
    '163': 'Records of the Selective Service System (World War I Draft Boards & Class V-F/Noncombatant Claims)',
    '407': 'Records of the Adjutant General\'s Office, 1917- (WWI/WWII Personnel & Exemption Files)',
}

NARA_MINORITY_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Religious-Minority, Conscientious Objector & Sectarian Immigration Records',
        'suffix': 'Mennonite',
        'markers': (
            'quaker', 'friends', 'mennonite', 'amish', 'moravian', 'huguenot',
            'doukhobor', 'molokan', 'conscientious', 'objector', 'brethren',
            'schwenkfelder', 'waldensian', 'mormon', 'utah', 'shaker', 'hutterite',
        ),
        'recommended_rgs': ['163', '147', '85', '153', '75', '21', '29'],
    },
    'conscientious-objector': {
        'label': 'WWI & WWII Conscientious Objector, Civilian Public Service (CPS) & Selective Service Files',
        'suffix': 'conscientious objector',
        'markers': ('conscientious', 'objector', 'civilian public service', 'selective service', 'noncombatant'),
        'recommended_rgs': ['163', '147', '153', '407', '94'],
    },
    'mennonite-amish': {
        'label': 'Mennonite, Amish & Hutterite Immigration, Naturalization & Exemption Files',
        'suffix': 'Mennonite',
        'markers': ('mennonite', 'amish', 'hutterite', 'anabaptist', 'brethren'),
        'recommended_rgs': ['85', '36', '163', '147', '49', '29'],
    },
    'quaker-friends': {
        'label': 'Quaker (Society of Friends) Draft Exemptions, BIA Peace Policy Agencies (RG 75) & Migration',
        'suffix': 'Quaker',
        'markers': ('quaker', 'friends', 'swarthmore', 'peace policy'),
        'recommended_rgs': ['163', '147', '75', '21', '29', '36'],
    },
    'huguenot-colonial': {
        'label': 'Colonial Huguenot, French Protestant & Walloon Memorials / Land / Naturalization Claims',
        'suffix': 'Huguenot',
        'markers': ('huguenot', 'walloon', 'french protestant', 'manakin', 'new rochelle', 'new paltz'),
        'recommended_rgs': ['15', '36', '93', '360'],
    },
    'doukhobor-molokan': {
        'label': 'Doukhobor, Molokan & Russian Old Believer Manifests, Consular & Border Crossings',
        'suffix': 'Molokan',
        'markers': ('doukhobor', 'dukhobor', 'molokan', 'old believer', 'caucasus', 'kars'),
        'recommended_rgs': ['85', '59', '29', '163'],
    },
    'lds-pioneer-territories': {
        'label': 'LDS / Utah Territory Censuses, Polygamy/Edmunds-Tucker Court Files, Land & Emigration',
        'suffix': 'Utah Territory',
        'markers': ('utah', 'mormon', 'latter day', 'deseret', 'nauvoo'),
        'recommended_rgs': ['29', '48', '49', '21', '85'],
    },
}

_NARA_CLEAN_RE = re.compile(r'[^A-Za-z0-9\s\-\.\']+')


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_minorities(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_MINORITY_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_MINORITY_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-minorities')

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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Religious Minorities & CO Records)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'record_group_note': NARA_MINORITY_RGS.get(str(args.record_group or '').strip()),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'NARA Catalog v3 strips Boolean punctuation for WAF safety. '
            'For WWI/WWII conscientious objectors (Quaker, Mennonite, Amish, Brethren, Molokan, Doukhobor), '
            'check RG 163 (WWI draft), RG 147 (WWII Selective Service / CPS), and RG 153 (JAG court-martials). '
            'For 1870s–1920s Plains Mennonite & Molokan arrivals, check RG 85 INS & RG 36 Customs manifests.'
        ),
    }


# =============================================================================
# 5. Deterministic Quaker Ordinal Date Converter & Monthly Meeting Checklist
# =============================================================================

QUAKER_WEEKDAYS: dict[int, dict[str, str]] = {
    0: {'standard': 'Monday', 'quaker': 'Second Day'},
    1: {'standard': 'Tuesday', 'quaker': 'Third Day'},
    2: {'standard': 'Wednesday', 'quaker': 'Fourth Day'},
    3: {'standard': 'Thursday', 'quaker': 'Fifth Day'},
    4: {'standard': 'Friday', 'quaker': 'Sixth Day'},
    5: {'standard': 'Saturday', 'quaker': 'Seventh Day'},
    6: {'standard': 'Sunday', 'quaker': 'First Day'},
}

MONTH_NAMES: dict[int, str] = {
    1: 'January', 2: 'February', 3: 'March', 4: 'April',
    5: 'May', 6: 'June', 7: 'July', 8: 'August',
    9: 'September', 10: 'October', 11: 'November', 12: 'December',
}

ORDINAL_SUFFIX = {1: 'st', 2: 'nd', 3: 'rd'}

# Pre-1752 Quaker month mapping: 1st Month = March .. 10th Month = December,
# 11th Month = January (next civil year), 12th Month = February (next civil year).
PRE1752_QUAKER_TO_CAL_MONTH: dict[int, tuple[int, int]] = {
    1: (3, 0),    # March (with Lady Day caveat for days 1-24!)
    2: (4, 0),    # April
    3: (5, 0),    # May
    4: (6, 0),    # June
    5: (7, 0),    # July
    6: (8, 0),    # August
    7: (9, 0),    # September
    8: (10, 0),   # October
    9: (11, 0),   # November
    10: (12, 0),  # December
    11: (1, 1),   # January (civil year Y+1)
    12: (2, 1),   # February (civil year Y+1)
}


def _ordinal(n: int) -> str:
    if 10 <= (n % 100) <= 20:
        return f'{n}th'
    return f'{n}{ORDINAL_SUFFIX.get(n % 10, "th")}'


def _is_julian_leap(year: int) -> bool:
    return year % 4 == 0


def _is_gregorian_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _days_in_month(year: int, month: int, julian: bool) -> int:
    if month in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if month in (4, 6, 9, 11):
        return 30
    leap = _is_julian_leap(year) if julian else _is_gregorian_leap(year)
    return 29 if leap else 28


def _julian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y2 = year + 4800 - a
    m2 = month + 12 * a - 3
    return day + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - 32083


def _gregorian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y2 = year + 4800 - a
    m2 = month + 12 * a - 3
    return day + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def _jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    f = jdn + 1401 + (((4 * jdn + 274277) // 146097) * 3) // 4 - 38
    e = 4 * f + 3
    g = (e % 1461) // 4
    h = 5 * g + 2
    d = (h % 153) // 5 + 1
    m = ((h // 153 + 2) % 12) + 1
    y = e // 1461 - 4716 + (12 + 2 - m) // 12
    return y, m, d


def _jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    f = jdn + 1401
    e = 4 * f + 3
    g = (e % 1461) // 4
    h = 5 * g + 2
    d = (h % 153) // 5 + 1
    m = ((h // 153 + 2) % 12) + 1
    y = e // 1461 - 4716 + (12 + 2 - m) // 12
    return y, m, d


def _double_date_str(base_year: int, next_year: int) -> str:
    if base_year // 100 == next_year // 100:
        return f'{base_year}/{next_year % 100:02d}'
    return f'{base_year}/{next_year}'


def _parse_quaker_weekday(raw: str | None) -> int | None:
    if not raw:
        return None
    low = re.sub(r'[^a-z0-9]+', ' ', raw.strip().lower()).strip()
    mapping = {
        '1': 6, '1st': 6, 'first': 6, 'first day': 6, 'sunday': 6, 'sun': 6,
        '2': 0, '2nd': 0, 'second': 0, 'second day': 0, 'monday': 0, 'mon': 0,
        '3': 1, '3rd': 1, 'third': 1, 'third day': 1, 'tuesday': 1, 'tue': 1,
        '4': 2, '4th': 2, 'fourth': 2, 'fourth day': 2, 'wednesday': 2, 'wed': 2,
        '5': 3, '5th': 3, 'fifth': 3, 'fifth day': 3, 'thursday': 3, 'thu': 3,
        '6': 4, '6th': 4, 'sixth': 4, 'sixth day': 4, 'friday': 4, 'fri': 4,
        '7': 5, '7th': 5, 'seventh': 5, 'seventh day': 5, 'saturday': 5, 'sat': 5,
    }
    return mapping.get(low)


QUAKER_MEETING_CHECKLISTS: dict[str, list[str]] = {
    'removal': [
        'Trace Certificates of Removal in BOTH the sending Monthly Meeting (granted/signed -> `gct`) and receiving Monthly Meeting (produced/received -> `rocf` / `prcf`).',
        'A single Certificate of Removal often bridges two colonies, states, or Atlantic crossings (e.g., Chester MM PA -> Hopewell MM VA -> Cane Creek MM NC -> Whitewater MM IN).',
        'Inspect Women\'s Monthly Meeting minutes separately from Men\'s Monthly Meeting minutes — women\'s certificates frequently name daughters, widowed mothers, and traveling female Friends omitted from Men\'s abstracts.',
    ],
    'marriage': [
        'Quaker marriage required declaring intentions TWICE (1st and 2nd Monthly Meeting appearances), a committee of clearness inquiry, and signing a marriage certificate.',
        'The marriage certificate itself is genealogical gold: read ALL witness columns — immediate blood relatives traditionally signed in the right-hand column directly beneath the bride and groom!',
        'Check whether a marriage took place "in unity" at a Meeting House or triggered `mou` / `mcd` disciplinary proceedings.',
    ],
    'mou': [
        '`mou` = Married Out of Unity (married a non-Quaker, often before a civil magistrate or "hireling priest").',
        'Check the minutes 1–6 months AFTER marriage: the Friend was visited by overseers and either offered a written `condemnation` / `acknowledgement` (`ack` / `con`) to retain membership OR was `disowned` (`dis`).',
        'Crucial Clue: A Quaker `mou` disownment proves the approximate marriage date AND points you to county marriage bonds / Anglican / Presbyterian / Lutheran parish registers where the marriage actually occurred!',
    ],
    'mcd': [
        '`mcd` = Married Contrary to Discipline (married another Quaker, but without Monthly Meeting oversight — e.g., before a Justice of the Peace or without parental consent / waiting out bereavement).',
        'Both spouses\' Monthly Meetings may record the discipline; acknowledgements often restore membership within months.',
    ],
    'birth-burial': [
        'Quaker Birth & Burial registers record exact ordinal dates (`day`, `month`, `year`), parents\' names, and Monthly Meeting, though early Friends rejected ornate gravestones (preferring plain stones or unrecorded plots before ~1850).',
        'Before assuming a missing birth record, verify whether the parents were recently disowned (`dis`), Hicksite vs. Orthodox after the 1827–1828 Separation, or attending a Particular/Preparative Meeting whose book sits under a parent Monthly Meeting.',
    ],
}


def cmd_quaker_date_and_meeting(args: argparse.Namespace) -> dict[str, Any]:
    """Convert pre/post-1752 Quaker ordinal dates and return Monthly Meeting checklists."""
    day = int(args.day)
    month_ord = int(args.month)
    year = int(args.year)
    if not (1 <= month_ord <= 12):
        raise ValueError(f'--month must be an ordinal month 1..12, got {month_ord}')
    if not (1 <= day <= 31):
        raise ValueError(f'--day must be 1..31, got {day}')
    if not (1648 <= year <= CURRENT_YEAR + 5):
        raise ValueError(f'--year should be within Quaker era 1648..{CURRENT_YEAR + 5}, got {year}')

    style = (args.style or 'auto').strip().lower()
    if style == 'auto':
        is_old_style = year < 1752
    elif style == 'old-style-pre1752':
        is_old_style = True
    elif style == 'new-style-post1752':
        is_old_style = False
    else:
        raise ValueError(f'Unknown --style {args.style!r}')

    warnings: list[str] = []
    if year == 1751 and is_old_style and month_ord in (11, 12):
        warnings.append(
            '1751 SHORT YEAR TRAP: Under the British Calendar (New Style) Act 1750, 1751 began on '
            '25 March 1751 (1st Month) and ended on 31 December 1751 (10th Month), followed immediately '
            'by 1 January 1752 (1st Month 1752 NS). There were NO 11th or 12th Months in 1751; an '
            '`11th/12th mo 1751` entry typically reflects a clerk\'s Old Style carry-over for Jan/Feb 1752.'
        )

    if year == 1752 and not is_old_style and month_ord == 9 and 3 <= day <= 13:
        warnings.append(
            'SEPTEMBER 1752 11-DAY SKIP TRAP: In Great Britain and the British American colonies, '
            'Wednesday 2 September 1752 (OS) was followed directly by Thursday 14 September 1752 (NS). '
            'Dates 3–13 of 9th Month 1752 did not exist in the British Empire (except Continental Europe).'
        )

    quaker_literal = f'{_ordinal(day)} of {_ordinal(month_ord)} mo {year}'
    alternate_interpretation: dict[str, Any] | None = None

    if is_old_style:
        cal_month, year_offset = PRE1752_QUAKER_TO_CAL_MONTH[month_ord]
        if month_ord == 1 and day <= 24:
            # Standard legal Lady Day rule: Jan 1 - Mar 24 stay in the prior legal year -> civil OS year is year+1
            civil_os_year = year + 1
            os_label = f'{day} {MONTH_NAMES[cal_month]} {_double_date_str(year, civil_os_year)} OS'
            warnings.append(
                f'LADY DAY (25 MARCH) AMBIGUITY ON 1ST MONTH DAYS 1–24: Under legal English/Colonial Lady Day reckoning, '
                f'{quaker_literal} equals {os_label}. HOWEVER, some Quaker clerks changed the year number on 1st of 1st Month '
                f'(1 March) rather than 25 March — meaning it could represent {day} March {year} OS! '
                f'Check surrounding entries in the same Monthly Meeting minute book to confirm which convention that clerk used.'
            )
            # Compute alternate March-1-new-year date
            alt_jdn = _julian_to_jdn(year, 3, day)
            alt_ns_y, alt_ns_m, alt_ns_d = _jdn_to_gregorian(alt_jdn)
            alt_wd = QUAKER_WEEKDAYS[alt_jdn % 7]
            alternate_interpretation = {
                'convention': 'Quaker clerk starting new year on 1 March (1st of 1st Month) instead of 25 March Lady Day',
                'old_style_date': f'{day} March {year} OS',
                'new_style_gregorian': f'{alt_ns_d} {MONTH_NAMES[alt_ns_m]} {alt_ns_y} NS ({alt_ns_y:04d}-{alt_ns_m:02d}-{alt_ns_d:02d})',
                'weekday': alt_wd,
            }
        else:
            civil_os_year = year + year_offset
            if year_offset == 1:
                os_label = f'{day} {MONTH_NAMES[cal_month]} {_double_date_str(year, civil_os_year)} OS'
            else:
                os_label = f'{day} {MONTH_NAMES[cal_month]} {civil_os_year} OS'

        max_d = _days_in_month(civil_os_year, cal_month, julian=True)
        if day > max_d:
            raise ValueError(f'Invalid Julian date: {MONTH_NAMES[cal_month]} {civil_os_year} has only {max_d} days.')

        jdn = _julian_to_jdn(civil_os_year, cal_month, day)
        ns_y, ns_m, ns_d = _jdn_to_gregorian(jdn)
        wd_info = QUAKER_WEEKDAYS[jdn % 7]
        cal_shift_days = _julian_to_jdn(civil_os_year, cal_month, day) - _gregorian_to_jdn(civil_os_year, cal_month, day)

        conversion = {
            'era': 'Pre-1752 Old Style (Julian Calendar, 1st Month = March)',
            'quaker_ordinal_input': quaker_literal,
            'resolved_old_style_julian': os_label,
            'old_style_iso_julian': f'{civil_os_year:04d}-{cal_month:02d}-{day:02d}',
            'new_style_gregorian': f'{ns_d} {MONTH_NAMES[ns_m]} {ns_y} NS',
            'new_style_iso_gregorian': f'{ns_y:04d}-{ns_m:02d}-{ns_d:02d}',
            'julian_to_gregorian_shift_days': cal_shift_days,
            'julian_day_number': jdn,
            'computed_weekday': wd_info,
            'alternate_march_1_interpretation': alternate_interpretation,
        }
    else:
        # Post-1752 New Style (Gregorian in British Empire from 14 Sep 1752; Jan 1 New Year from 1 Jan 1752)
        # Note: Jan 1, 1752 through Sep 2, 1752 used Jan=1st Month BUT were still Julian (11 days behind Continental Europe)!
        cal_month = month_ord
        if year == 1752 and (month_ord < 9 or (month_ord == 9 and day <= 2)):
            max_d = _days_in_month(year, cal_month, julian=True)
            if day > max_d:
                raise ValueError(f'Invalid 1752 OS date: {MONTH_NAMES[cal_month]} 1752 has {max_d} days.')
            jdn = _julian_to_jdn(year, cal_month, day)
            ns_y, ns_m, ns_d = _jdn_to_gregorian(jdn)
            wd_info = QUAKER_WEEKDAYS[jdn % 7]
            warnings.append(
                '1752 TRANSITION WINDOW (1 JAN – 2 SEP 1752): New Year had already shifted to 1 January '
                '(1st Month = January), but Britain and its colonies had NOT yet dropped the 11 days until '
                '14 September 1752 — so this date is still Julian Old Style relative to Continental Europe!'
            )
            conversion = {
                'era': '1752 Transition Window (1st Month = January, Julian calendar prior to 14 Sep 1752)',
                'quaker_ordinal_input': quaker_literal,
                'resolved_british_date': f'{day} {MONTH_NAMES[cal_month]} {year} (Jan-1 New Style, Julian day)',
                'new_style_gregorian': f'{ns_d} {MONTH_NAMES[ns_m]} {ns_y} Gregorian',
                'new_style_iso_gregorian': f'{ns_y:04d}-{ns_m:02d}-{ns_d:02d}',
                'julian_to_gregorian_shift_days': 11,
                'julian_day_number': jdn,
                'computed_weekday': wd_info,
            }
        else:
            max_d = _days_in_month(year, cal_month, julian=False)
            if day > max_d:
                raise ValueError(f'Invalid Gregorian date: {MONTH_NAMES[cal_month]} {year} has only {max_d} days.')
            jdn = _gregorian_to_jdn(year, cal_month, day)
            wd_info = QUAKER_WEEKDAYS[jdn % 7]
            conversion = {
                'era': 'Post-1752 New Style (Gregorian Calendar, 1st Month = January)',
                'quaker_ordinal_input': quaker_literal,
                'resolved_gregorian': f'{day} {MONTH_NAMES[cal_month]} {year}',
                'iso_date': f'{year:04d}-{cal_month:02d}-{day:02d}',
                'julian_day_number': jdn,
                'computed_weekday': wd_info,
            }

    weekday_check: dict[str, Any] | None = None
    if args.weekday:
        sup = _parse_quaker_weekday(args.weekday)
        if sup is None:
            weekday_check = {
                'supplied': args.weekday,
                'status': 'UNRECOGNIZED_WEEKDAY_STRING',
            }
        else:
            actual_idx = conversion['julian_day_number'] % 7
            matches = sup == actual_idx
            weekday_check = {
                'supplied': args.weekday,
                'supplied_interpreted': QUAKER_WEEKDAYS[sup],
                'computed': QUAKER_WEEKDAYS[actual_idx],
                'matches': matches,
                'note': (
                    'Exact match! Cross-checking First/Second/.../Seventh Day against the computed calendar '
                    'weekday is a gold-standard audit for catching March-1 vs March-25 or transcription errors.'
                    if matches
                    else 'MISMATCH: Either the source entry used a different New-Year/calendar convention (e.g. Continental Gregorian or March-1 year flip) or a digit was misread in cursive!'
                ),
            }

    action = (args.action or 'all').strip().lower()
    if action == 'all':
        checklist = QUAKER_MEETING_CHECKLISTS
    elif action in QUAKER_MEETING_CHECKLISTS:
        checklist = {action: QUAKER_MEETING_CHECKLISTS[action]}
    else:
        raise ValueError(f'Unknown --action {args.action!r}')

    return {
        'tool': 'quaker-date-and-meeting',
        'conversion': conversion,
        'weekday_verification': weekday_check,
        'warnings': warnings,
        'regional_caveats': [
            'Scotland switched civil New Year to 1 January in 1600, though still Julian until 1752 — Scottish Quaker clerks sometimes still numbered March as 1st Month.',
            'Dutch and Continental European Quakers (e.g., Amsterdam/Rotterdam/Krefeld) lived under the Gregorian calendar already in the 17th–18th centuries.',
            'Never mechanically "fix" pre-1752 Quaker month numbers without recording BOTH the verbatim Quaker ordinal string and the converted historical/New Style date.',
        ],
        'meeting_context': args.meeting or None,
        'monthly_meeting_checklist': checklist,
    }


# =============================================================================
# 6. Deterministic Sectarian Record Glossary & Decoder (decode-sectarian-records)
# =============================================================================

SECTARIAN_GLOSSARY: list[dict[str, Any]] = [
    # --- QUAKER (Society of Friends) ---
    {
        'term': 'mou',
        'aliases': ['m.o.u.', 'married out of unity'],
        'denomination': 'quaker',
        'expansion': 'Married Out of Unity',
        'meaning': 'Married a non-Quaker (often before a magistrate or minister of another church). Triggers disciplinary minutes and either acknowledgement/condemnation or disownment.',
        'research_action': 'Check county marriage bonds and Anglican/Presbyterian/Lutheran registers within 1 year before the Monthly Meeting complaint.',
    },
    {
        'term': 'mcd',
        'aliases': ['m.c.d.', 'married contrary to discipline'],
        'denomination': 'quaker',
        'expansion': 'Married Contrary to Discipline',
        'meaning': 'Married another Quaker, but outside Monthly Meeting oversight (e.g., by civil Justice of the Peace, without parental consent, or without passing clearness twice).',
        'research_action': 'Search both spouses\' Monthly Meetings for acknowledgements restoring membership.',
    },
    {
        'term': 'rocf',
        'aliases': ['r.o.c.f.', 'rec on cert', 'received on certificate'],
        'denomination': 'quaker',
        'expansion': 'Received on Certificate From',
        'meaning': 'Incoming Certificate of Removal accepted by the destination Monthly Meeting, explicitly naming the prior Monthly Meeting!',
        'research_action': 'Jump directly back to the named sending Monthly Meeting minutes and look for the matching `gct` entry.',
    },
    {
        'term': 'gct',
        'aliases': ['g.c.t.', 'cert granted'],
        'denomination': 'quaker',
        'expansion': 'Granted Certificate To',
        'meaning': 'Outgoing Certificate of Removal issued to a departing Friend or family, naming the destination Monthly Meeting.',
        'research_action': 'Follow the named destination Monthly Meeting (`rocf`), even across colony/state/ocean boundaries.',
    },
    {
        'term': 'prcf',
        'aliases': ['p.r.c.f.', 'produced certificate'],
        'denomination': 'quaker',
        'expansion': 'Produced Certificate From',
        'meaning': 'Friend presented a Certificate of Removal in person (Hinshaw abbreviation); often names spouse and minor children.',
        'research_action': 'Read the full original minute book page, not just Hinshaw\'s 1-line abstract, for children\'s names.',
    },
    {
        'term': 'dis',
        'aliases': ['disowned', 'disownment', 'testimony against'],
        'denomination': 'quaker',
        'expansion': 'Disowned (Testimony of Disownment)',
        'meaning': 'Removed from Quaker membership for marrying out (`mou`), military service/paying militia fines ("hireling" / bearing arms), oath-taking, debt, or moral breach.',
        'research_action': 'NEVER stop researching a family after a `dis`! Disowned Quakers ("Fighting Quakers", etc.) often remained buried near Friends or moved into Methodist/Baptist/Presbyterian churches.',
    },
    {
        'term': 'ltm',
        'aliases': ['l.t.m.', 'liberty to marry'],
        'denomination': 'quaker',
        'expansion': 'Liberty to Marry',
        'meaning': 'Monthly Meeting clearance granted on second appearance allowing the couple to proceed with marriage.',
        'research_action': 'Look for the marriage certificate (`rmt` = reported married to) in the next month\'s minutes and marriage register.',
    },
    {
        'term': 'rmt',
        'aliases': ['r.m.t.', 'reported married'],
        'denomination': 'quaker',
        'expansion': 'Reported Married To',
        'meaning': 'Oversight committee reported the Quaker marriage was orderly accomplished.',
        'research_action': 'Locate the marriage register entry and list EVERY witness in the right-hand family column.',
    },
    {
        'term': 'con',
        'aliases': ['ack', 'condemnation', 'acknowledgement'],
        'denomination': 'quaker',
        'expansion': 'Condemned / Acknowledged Misconduct',
        'meaning': 'Member submitted a signed paper expressing sorrow for `mou`, `mcd`, militia service, or misconduct in order to remain in unity.',
        'research_action': 'Provides a confirmed residence date and often names the spouse.',
    },
    {
        'term': 'com',
        'aliases': ['complained of'],
        'denomination': 'quaker',
        'expansion': 'Complained Of (Preparative -> Monthly Meeting)',
        'meaning': 'Preparative Meeting brought a disciplinary report to the Monthly Meeting.',
        'research_action': 'Track subsequent 2–4 months of minutes for resolution (`con` or `dis`).',
    },
    {
        'term': 'dt',
        'aliases': ['dec', 'deceased'],
        'denomination': 'quaker',
        'expansion': 'Daughter / Deceased (context-dependent in Hinshaw)',
        'meaning': 'In Hinshaw abstracts, `dt` = daughter and `dec` = deceased; `s` = son, `w` = wife, `wd` = widow.',
        'research_action': 'Verify against the original un-abbreviated Quaker register image whenever possible.',
    },
    {
        'term': 'mm / qm / ym / pm',
        'aliases': ['mm', 'qm', 'ym', 'pm', 'monthly meeting', 'quarterly meeting', 'yearly meeting', 'preparative meeting'],
        'denomination': 'quaker',
        'expansion': 'Preparative -> Monthly -> Quarterly -> Yearly Meeting Hierarchy',
        'meaning': 'Monthly Meeting (MM) holds vital, removal, and disciplinary records; Preparative Meeting (PM) is local worship; Quarterly (QM) & Yearly (YM) oversee multiple MMs.',
        'research_action': 'Know which parent MM absorbed a "laid down" (closed) meeting.',
    },
    {
        'term': 'first day',
        'aliases': ['second day', 'third day', 'fourth day', 'fifth day', 'sixth day', 'seventh day'],
        'denomination': 'quaker',
        'expansion': 'Quaker Day-of-Week Naming (Sunday = First Day ... Saturday = Seventh Day)',
        'meaning': 'Friends avoided "pagan" Roman/Norse weekday and month names, using numbered weekdays and numbered months.',
        'research_action': 'Use `quaker-date-and-meeting --weekday` to cross-verify weekday against pre/post-1752 dates.',
    },
    {
        'term': 'birthright',
        'aliases': ['birthright member', 'convinced'],
        'denomination': 'quaker',
        'expansion': 'Birthright Member vs. Convinced Friend',
        'meaning': 'Children of two members in unity held automatic `birthright` membership (1737+ British rule); adult converts were `convinced` and joined by request (`recrq`).',
        'research_action': 'Explains why whole families appear in minutes without adult baptism.',
    },
    {
        'term': 'hicksite / orthodox',
        'aliases': ['hicksite', 'orthodox', 'wilburite', 'gurneyite'],
        'denomination': 'quaker',
        'expansion': '1827–1828 & 1845 Quaker Schisms',
        'meaning': 'Many North American Monthly Meetings split into parallel Hicksite and Orthodox minute books in 1827–1828.',
        'research_action': 'If an ancestor vanishes from a meeting in 1828, check the rival Hicksite or Orthodox branch of the SAME meeting name!',
    },
    # --- AMISH & MENNONITE ---
    {
        'term': 'taufer',
        'aliases': ['täufer', 'wiedertäufer', 'wiedertaufer', 'taeufer'],
        'denomination': 'amish-mennonite',
        'expansion': 'Täufer / Wiedertäufer (Anabaptists)',
        'meaning': 'Swiss-German archival term ("baptizers" / "re-baptizers") used in Bern, Zurich, Palatinate & Alsace state, court, and expulsion records.',
        'research_action': 'Search Canton Bern *Täuferkammern* (Chorgericht/Anabaptist Chamber) & *Täuferlisten* before 1711.',
    },
    {
        'term': 'tauferkammer',
        'aliases': ['täuferkammer', 'chorgericht'],
        'denomination': 'amish-mennonite',
        'expansion': 'Canton Bern Anabaptist Chamber / Morals Court',
        'meaning': 'State tribunal tracking, fining, imprisoning, and expelling Bernese Anabaptists (Emmental, Thun, Oberland) — preserves extraordinary family & property lists!',
        'research_action': 'Consult *Staatsarchiv des Kantons Bern* Täuferakten / *Quellen zur Geschichte der Täufer in der Schweiz*.',
    },
    {
        'term': 'mennonitenliste',
        'aliases': ['mennonitenlisten', 'schutzgeld'],
        'denomination': 'amish-mennonite',
        'expansion': 'Palatinate / Alsace / Kraichgau Mennonite Census & Protection-Tax Rolls',
        'meaning': 'Periodic state censuses (1660s–1800s) listing tolerated Mennonite heads of household, wives, children, and *Schutzgeld* (protection fees) in Kurpfalz, Zweibrücken, and Alsace.',
        'research_action': 'Bridge Swiss Emmental/Zurich refugees -> Kraichgau/Palatinate/Alsace *Mennonitenlisten* -> PA ship manifests.',
    },
    {
        'term': 'buergerrecht',
        'aliases': ['bürgerrecht', 'heimatrecht', 'untertanen'],
        'denomination': 'amish-mennonite',
        'expansion': 'Municipal Citizenship / Domicile Right',
        'meaning': 'Anabaptists were often denied full *Bürgerrecht* and lived as tolerated *Beisassen* / *Schutzverwandte* or *Pächter* (tenant estate farmers) on noble *Höfe*.',
        'research_action': 'Search noble estate lease contracts (*Erbbestandsbriefe* / *Hof*) rather than town citizen rolls.',
    },
    {
        'term': 'hof',
        'aliases': ['höfe', 'erbbestandshof', 'hofgut'],
        'denomination': 'amish-mennonite',
        'expansion': 'Manorial Estate / Farmstead (e.g., Ibersheim, Branchweilerhof, Weierhof)',
        'meaning': 'Palatine, Hessian, and Alsatian Mennonites/Amish frequently leased specific noble estates (*Höfe*) across generations.',
        'research_action': 'Use the named *Hof* (e.g., *Ibersheimer Hof*, *Kohlhof*, *Immelhäuser Hof*) as a geographical anchor across archives.',
    },
    {
        'term': 'schulze',
        'aliases': ['oberschulze', 'dorfschulze'],
        'denomination': 'amish-mennonite',
        'expansion': 'Village Headman (Vistula Delta & Imperial Russian Mennonite Colonies)',
        'meaning': 'Elected colony/village magistrate in *Chortitza* and *Molotschna* keeping *Seelenlisten* (soul/household lists) and land *Feuerstellen* rolls.',
        'research_action': 'Check *Molotschna* 1835 Census, *Chortitza* records, and Odessa State Archive *Fond 6* (*Guardianship Committee*).',
    },
    {
        'term': 'aeltester',
        'aliases': ['ältester', 'alteste', 'bischof', 'diener zum buch', 'diener der armen', 'vorsaenger', 'vorsänger'],
        'denomination': 'amish-mennonite',
        'expansion': 'Elder/Bishop (`Ältester`), Minister (`Diener zum Buch`), Deacon (`Diener der Armen`), Song Leader (`Vorsänger`)',
        'meaning': 'Ordained Amish/Mennonite leadership roles — Amish communities lack salaried clergy and often note ministerial ordinations in Family Bibles and *Diener-Register*.',
        'research_action': 'Check Gingerich & Kreider (*AAMG*) and *Mennonite Historical Bulletin* / *PA Mennonite Heritage* for ordination dates.',
    },
    {
        'term': 'ausbund',
        'aliases': ['märtyrerspiegel', 'martyrs mirror'],
        'denomination': 'amish-mennonite',
        'expansion': 'Ausbund (1564 Amish Hymnal) & Martyrs Mirror (1660)',
        'meaning': 'Heirloom Amish/Mennonite books whose flyleaves frequently hold multi-generational German *Fraktur* family birth/marriage/death registers (*Familienregister*).',
        'research_action': 'Search *Mennonite Historical Library* (Goshen, Lancaster, Muddy Creek, Bluffton) for transcribed Bible/Ausbund flyleaves.',
    },
    {
        'term': 'ordnung / bann / meidung',
        'aliases': ['ordnung', 'bann', 'meidung', 'shunning'],
        'denomination': 'amish-mennonite',
        'expansion': 'Ordnung (Congregational Rule), Bann (Excommunication) & Meidung (Shunning)',
        'meaning': 'Unwritten/oral community discipline; split the Amish from Swiss Mennonites under Jakob Ammann in 1693 over *Meidung* and foot-washing.',
        'research_action': 'Explains why Amish keep far fewer formal disciplinary minute books than Quakers — focus on land deeds, tax lists, and *Ausbund*/Bible records.',
    },
    {
        'term': 'plautdietsch',
        'aliases': ['low german', 'west prussian mennonite'],
        'denomination': 'amish-mennonite',
        'expansion': 'Plautdietsch (Low German Mennonite Dialect)',
        'meaning': 'Dutch-Flemish + West Prussian Low German language of Vistula Delta -> Russia -> Kansas/Manitoba/Mexico/Paraguay Mennonites (distinct from Swiss-South German *Pennsylvania Dutch*!).',
        'research_action': 'NEVER conflate Swiss-South German Amish/Mennonites with Dutch-Prussian-Russian *Plautdietsch* Mennonites — they have totally separate European migration histories!',
    },
    {
        'term': 'chortitza / molotschna',
        'aliases': ['chortitza', 'molotschna', 'am trakt', 'bergthal', 'fuerstenland', 'fürstenland'],
        'denomination': 'amish-mennonite',
        'expansion': 'Imperial Russian Mennonite Mother & Daughter Colonies (1789 & 1804+)',
        'meaning': '*Chortitza* (Old Colony, est. 1789 on the Dnieper) and *Molotschna* (est. 1804 in Taurida) housed Dutch-Prussian Mennonites until 1874/1920s migrations.',
        'research_action': 'Cross-reference Odessa Archive microfilms, *GRANDMA* database, and 1874 Quebec/NYC/Kansas/Manitoba arrivals.',
    },
    {
        'term': 'ewz',
        'aliases': ['einwandererzentralstelle', 'ewz50'],
        'denomination': 'amish-mennonite',
        'expansion': 'Einwandererzentralstelle (WWII German Naturalization Dossiers, 1939–1945)',
        'meaning': 'Nazi-era resettlement questionnaires (NARA T81 / Bundesarchiv) for ethnic Germans evacuated from Ukraine/Black Sea/Volhynia — often include 3-generation pedigrees & photos!',
        'research_action': 'Verify exact *EWZ* microfilm/frame; cross-check Soviet/Russian village claims against pre-1917 parish/colony books.',
    },
    {
        'term': 'grandma',
        'aliases': ['grandma database', 'mennonite genealogy'],
        'denomination': 'amish-mennonite',
        'expansion': 'Genealogical Registry and Database of Mennonite Ancestry (California Mennonite Historical Society)',
        'meaning': 'Massive compiled database (>1.5M individuals) of Dutch-Prussian-Russian Mennonites with unique `GM#` IDs.',
        'research_action': 'ANTI-MYTH RULE: Treat `GRANDMA` as a finding aid/clue index unless each link cites primary *Kirchenbuch*, *EWZ*, census, or ship records!',
    },
    # --- MORAVIAN (Herrnhuter Brüdergemeine) ---
    {
        'term': 'lebenslauf',
        'aliases': ['lebensläufe', 'lebenslaufe', 'memoir'],
        'denomination': 'moravian',
        'expansion': 'Moravian Autobiographical Death Memoir (*Lebenslauf*)',
        'meaning': 'GOLD-STANDARD PRIMARY RECORD: Moravians wrote first-person spiritual autobiographies read at their funeral (*Heimgang* notice appended by the pastor), naming exact European birth villages, parents, conversions, and voyages!',
        'research_action': 'Search Moravian Archives Bethlehem (PA), Winston-Salem (NC), Herrnhut (Germany), Zeist (NL), and Fulneck (UK) Memoir Indexes.',
    },
    {
        'term': 'chor',
        'aliases': ['chöre', 'choir', 'single brethren', 'single sisters', 'married choir'],
        'denomination': 'moravian',
        'expansion': 'Moravian Choir (*Chor*) Age/Marital Division',
        'meaning': 'Congregations organized into Single Brethren, Single Sisters, Married Couples, Widows, Widowers, Older Boys/Girls, and Children — each keeping its own diary (*Chordiarium*) and house!',
        'research_action': 'Check Single Brethren / Single Sisters House diaries for arrivals, trades, and departures between Herrnhut, London, Bethlehem, and Wachovia.',
    },
    {
        'term': 'heimgang',
        'aliases': ['heimgegangen', 'heimgang-anzeige'],
        'denomination': 'moravian',
        'expansion': 'Going Home (Moravian Term for Death)',
        'meaning': 'Moravian death registers record *Heimgang* ("went home") rather than *gestorben*, often with exact hour of death and burial row/stone number in *Gottesacker*.',
        'research_action': 'Pair *Heimgang* date with the flat recumbent gravestone in the Moravian *Gottesacker* ("God\'s Acre") and the *Lebenslauf*.',
    },
    {
        'term': 'los',
        'aliases': ['lot', 'das los'],
        'denomination': 'moravian',
        'expansion': 'The Lot (Sacred Decision by Drawing Lots, until ~1818/1918)',
        'meaning': '18th-century Moravians consulted *das Los* to approve marriages, missionary postings, and community admissions — documented in *Gemeinrat* / *Ältestenrat* minutes.',
        'research_action': 'Explains seemingly sudden transatlantic transfers or arranged matches across Bethlehem, Lititz, Nazareth, Salem, Fulneck, and Antigua/Suriname.',
    },
    {
        'term': 'gemeinrat / aeltestenrat',
        'aliases': ['gemeinrat', 'ältestenrat', 'aeltestenrat', 'gemeinhelfer', 'diarium'],
        'denomination': 'moravian',
        'expansion': 'Congregation Council (`Gemeinrat`), Elders Conference (`Ältestenrat`), & Congregation Diary (`Diarium`)',
        'meaning': 'Daily chronicles (*Gemeindiarium*) and council minutes recording visitors, births, baptisms, moves, and discipline.',
        'research_action': 'Read *Records of the Moravians in North Carolina* (Fries) and Bethlehem *Diarium* volumes.',
    },
    {
        'term': 'gottesacker',
        'aliases': ['gods acre', 'saal'],
        'denomination': 'moravian',
        'expansion': 'God\'s Acre (Moravian Cemetery) & Saal (Worship Hall)',
        'meaning': 'Burials arranged chronologically by Choir (Single Men, Single Women, Married Men, Married Women) rather than family plots, with uniform flat stones.',
        'research_action': 'Never expect husbands and wives side-by-side in classic 18th/19th-c. Moravian *Gottesacker* plots — check Choir sections and grave maps!',
    },
    # --- HUGUENOT & WALLOON ---
    {
        'term': 'abjuration',
        'aliases': ['abjurer', 'nouveaux convertis', 'nouveau converti'],
        'denomination': 'huguenot',
        'expansion': 'Forced Catholic Abjuration / "New Converts"',
        'meaning': 'Around the 1685 Revocation of the Edict of Nantes, *dragonnades* forced many Huguenots to sign *abjurations* — later labeled *Nouveaux Convertis* (NC) in French Catholic parish registers!',
        'research_action': 'Do NOT overlook Catholic parish registers in France after 1685! Look for `NC` / `nouveau converti` annotations or hidden *Désert* baptisms decades later.',
    },
    {
        'term': 'reconnaissance',
        'aliases': ['reconnoissance', 'reconciliation'],
        'denomination': 'huguenot',
        'expansion': 'Public Repentance/Reconciliation in Refuge Church',
        'meaning': 'Refugees who had signed a forced Catholic *abjuration* before escaping France made a formal *reconnaissance* before the Walloon/London/Berlin *Consistoire* to rejoin the Reformed Church.',
        'research_action': 'GOLDMINE: *Reconnaissance* minutes at Threadneedle Street or *Waalse Kerk* frequently state the refugee\'s exact French town/province of origin!',
    },
    {
        'term': 'temoignage',
        'aliases': ['témoignage', 'attestation', 'lettre de temoignage'],
        'denomination': 'huguenot',
        'expansion': 'Church Attestation / Certificate of Good Standing',
        'meaning': 'Letter of transfer carried from one Reformed/Walloon *Consistoire* to another — recorded in Dutch *Lidmaten* (membership) and *Waalse Kerk* books.',
        'research_action': 'Trace step-by-step migration (e.g., Sedan -> Leiden -> Amsterdam -> Cape Colony or Canterbury -> New York).',
    },
    {
        'term': 'consistoire',
        'aliases': ['consistory', 'anciens', 'diacres'],
        'denomination': 'huguenot',
        'expansion': 'Reformed/Walloon Church Consistory (Pastor, Elders, Deacons)',
        'meaning': 'Governing board maintaining *Registres de Consistoire*, poor-relief (*diaconie*) alms, and disciplinary/reconciliation acts.',
        'research_action': 'Search *Huguenot Society of London* Quarto Series and *Fichier Wallon* / *CBG* for published consistory abstracts.',
    },
    {
        'term': 'denization',
        'aliases': ['letters of denization', 'denizen', 'naturalization act'],
        'denomination': 'huguenot',
        'expansion': 'Royal Letters of Denization vs. Parliamentary Naturalization (England/Ireland)',
        'meaning': 'Denization (by Royal Letters Patent, cheaper, did not allow inheriting real estate before patent) vs. Private Act of Naturalization (or 1709 General Naturalization Act).',
        'research_action': 'Query `uk-gazette-minorities --scope huguenot-naturalisation` and *Letters of Denization and Acts of Naturalization* (Shaw, Huguenot Society Quarto Series Vols. 18 & 27 via `ia-religious-minorities`).',
    },
    {
        'term': 'royal bounty',
        'aliases': ['bounty rolls', 'french committee'],
        'denomination': 'huguenot',
        'expansion': 'Royal Bounty Poor Relief Rolls for French Protestant Refugees (England, 1680s–1750s+)',
        'meaning': 'Crown & charitable relief distributions naming impoverished Huguenot refugees, widows, trades, and former French provinces (archived at Lambeth Palace / Huguenot Library).',
        'research_action': 'Search Huguenot Society publications on Internet Archive (`ia-religious-minorities`).',
    },
    {
        'term': 'dragonnades / galeres',
        'aliases': ['dragonnades', 'galères', 'galeres', 'bagne'],
        'denomination': 'huguenot',
        'expansion': 'Dragonnades (Troop Billeting) & Galleys (Sentence for Secret Worship/Escape)',
        'meaning': 'Huguenot men caught attempting to flee France after 1685 or attending *Désert* assemblies were sentenced to the royal galleys (*galères* at Marseille/Toulon), women imprisoned in the *Tour de Constance* (Aigues-Mortes).',
        'research_action': 'Consult *Bulletin de la Société de l\'Histoire du Protestantisme Français* (SHPF) & *Archives Nationales* Series TT.',
    },
    {
        'term': 'eglise du desert',
        'aliases': ['église du désert', 'desert', 'bapteme au desert', 'mariage au desert'],
        'denomination': 'huguenot',
        'expansion': 'Secret "Church of the Desert" in France (1685–1787)',
        'meaning': 'Clandestine Protestant baptisms and marriages performed in woods/caves (especially Cévennes, Languedoc, Poitou, Dauphiné) until the 1787 Edict of Tolerance.',
        'research_action': 'Check French departmental archives (*Archives Départementales* Series 4E/5E *Registres du Désert*) and 1787–1788 *Déclarations de Tolérance* legitimizing prior marriages and children!',
    },
    {
        'term': 'waalse kerk / fichier wallon',
        'aliases': ['waalse kerk', 'waalsche kerk', 'fichier wallon', 'eglise wallonne', 'bibliotheque wallonne'],
        'denomination': 'huguenot',
        'expansion': 'Dutch Walloon Churches & 2-Million-Card *Fichier Wallon* Index',
        'meaning': 'French-speaking Reformed churches across the Dutch Republic (Amsterdam, Rotterdam, Leiden, Middelburg, Utrecht, Maastricht); their card index (*Fichier Wallon*) covers baptisms, marriages, burials, and *témoignages* across NL, Belgium, and Germany!',
        'research_action': 'Query live Dutch press via `delpher-mennonite-walloon --region waalse-kerk-huguenot` and inspect *Bibliothèque Wallonne* / FamilySearch FHL film index.',
    },
    {
        'term': 'douze patentees',
        'aliases': ['new paltz', 'patentees', 'manakintown', 'new rochelle', 'french santee'],
        'denomination': 'huguenot',
        'expansion': 'Core Colonial American Huguenot Settlements (1677–1700s)',
        'meaning': '*New Paltz NY* (1677 *Douze Patentees*, Walloons via Mannheim/Palatinate!), *New Rochelle NY* (1688), *Manakintown VA* (1700 *Mary and Ann* / *Peter and Anthony* / *Nassau*), and *Charleston / French Santee SC*.',
        'research_action': 'Verify early Colonial Walloons (like New Paltz) in German Palatinate (*Mannheim Walloon Church*) BEFORE jumping back to Northern France/Belgium!',
    },
    # --- WALDENSIAN, BRETHREN, SCHWENKFELDER & LDS ---
    {
        'term': 'tavola valdese / glorieuse rentree',
        'aliases': ['tavola valdese', 'glorieuse rentrée', 'glorieuse rentree', 'vaudois', 'torre pellice', 'valli valdesi'],
        'denomination': 'waldensian-brethren-lds',
        'expansion': 'Waldensian Board (Torre Pellice, Piedmont) & 1689 Glorious Return',
        'meaning': 'Waldensian (*Valdesi* / *Vaudois*) valleys in Piedmont (Pellice, Chisone, Germanasca) were expelled in 1686 to Switzerland/Germany, returned in 1689 (*Glorieuse Rentrée*), and later sent emigrants to Uruguay (*Colonia Valdense* 1858) and Valdese NC (1893).',
        'research_action': 'Search *Archivio della Tavola Valdese* (Torre Pellice), Baden-Württemberg/Hesse *Waldenserorte* (Pinache, Perouse, Walldorf), and Burke County NC / Colonia Uruguay registers.',
    },
    {
        'term': 'tunkers / dunkards',
        'aliases': ['tunkers', 'dunkards', 'dunkers', 'schwarzenau brethren', 'liebensmahl', 'ephrata'],
        'denomination': 'waldensian-brethren-lds',
        'expansion': 'Schwarzenau Brethren / Church of the Brethren (1708) & Ephrata Cloister',
        'meaning': 'Pietist-Anabaptist movement founded 1708 in Schwarzenau (Wittgenstein, Germany) by Alexander Mack -> migrated to Germantown PA (1719/1729); *Liebensmahl* = Love Feast; *Ephrata Cloister* (1732) split celibate monastic *Solitary* vs. married *Householders*.',
        'research_action': 'Search *Chronicon Ephratense*, Brethren Historical Library & Archives (Elgin IL), Juniata College, and Strassburger-Hinke ship rolls via `ia-religious-minorities`.',
    },
    {
        'term': 'corpus schwenckfeldianorum',
        'aliases': ['schwenkfelder', 'schwenckfeld', 'st. andrew', 'gedächtnistag'],
        'denomination': 'waldensian-brethren-lds',
        'expansion': 'Silesian Schwenkfelders (1734 *St. Andrew* Arrival in Philadelphia)',
        'meaning': 'Followers of Caspar Schwenckfeld from Lower Silesia (Harpersdorf/Armenruh) sheltered briefly in Saxony (Herrnhut/Berthelsdorf) before sailing to Philadelphia (1734) and settling Montgomery/Berks/Bucks/Lehigh counties PA.',
        'research_action': 'Consult *Genealogical Record of the Schwenkfelder Families* (Brecht 1923) and Schwenkfelder Library & Heritage Center (Pennsburg PA).',
    },
    {
        'term': 'pef',
        'aliases': ['perpetual emigrating fund', 'saints by sea', 'handcart'],
        'denomination': 'waldensian-brethren-lds',
        'expansion': 'Perpetual Emigrating Fund (LDS, 1849–1887)',
        'meaning': 'Revolving loan fund financing ~30,000+ British, Scandinavian, Swiss, and German Latter-day Saint converts from Liverpool -> US ports -> Utah Territory.',
        'research_action': 'Cross-check PEF Ledgers, *Saints by Sea* European/UK manifests, and *Mormon Pioneer Overland Travel* wagon/handcart company rosters.',
    },
    {
        'term': 'ecif',
        'aliases': ['early church information file', 'millennial star', 'ward', 'stake'],
        'denomination': 'waldensian-brethren-lds',
        'expansion': 'Early Church Information File (LDS) & Ward/Stake Records',
        'meaning': 'Compiled index of pre-1920s LDS historical cards, blessings, missions, and newspaper notices (*Millennial Star* UK, *Deseret News* UT); *Ward* = local congregation, *Stake* = regional grouping.',
        'research_action': 'Verify every ECIF card lead against original Ward baptism/blessing registers, 1850–1920 US censuses, and ship manifests.',
    },
    # --- RUSSIAN SECTARIANS (Doukhobors, Molokans, Old Believers) ---
    {
        'term': 'dukhobory / svobodniki',
        'aliases': ['dukhobory', 'doukhobors', 'svobodniki', 'sons of freedom', 'ccub', 'molochnye vody'],
        'denomination': 'russian-sectarian',
        'expansion': 'Doukhobors ("Spirit Wrestlers") & Christian Community of Universal Brotherhood (CCUB)',
        'meaning': 'Russian pacifist sect exiled from *Molochnye Vody* (Ukraine) to Transcaucasia (Bogdanovka/Georgia, Slavyanka/Azerbaijan, Kars Oblast) in 1841–45; ~7,500 emigrated in 1899 (aided by Tolstoy & Quakers) to Saskatchewan & BC Canada; *Svobodniki* = radical *Sons of Freedom* faction.',
        'research_action': 'Check 1899 Canadian ship lists (*SS Lake Huron*, *Lake Superior*, *Lake Ontario*), Library and Archives Canada (LAC) Doukhobor collections, and US/Canadian border manifests.',
    },
    {
        'term': 'molokane / pryguny',
        'aliases': ['molokane', 'molokans', 'pryguny', 'postoyannye', 'kars'],
        'denomination': 'russian-sectarian',
        'expansion': 'Molokans ("Milk Drinkers"): *Pryguny* (Jumpers) vs. *Postoyannye* (Steadfast)',
        'meaning': 'Russian Spiritual Christians exiled to Armenia, Azerbaijan, and Kars Oblast (1830s–1870s); *Pryguny* emigrated ~1904–1911 to **Boyle Heights (Los Angeles)**, San Francisco (Potrero Hill), and **Guadalupe Valley (Baja California, Mexico)**!',
        'research_action': 'Search NARA RG 85 (`nara-minorities --scope doukhobor-molokan`) for 1904–1920s Pacific/NY/Mexican border manifests showing Kars/Erivan/Tiflis/Baku birthplaces!',
    },
    {
        'term': 'raskolniki / starovery',
        'aliases': ['raskolniki', 'starovery', 'staroobryadtsy', 'old believers', 'pomortsy', 'fedoseevtsy'],
        'denomination': 'russian-sectarian',
        'expansion': 'Russian Old Believers (*Starovery* / *Staroobryadtsy*, pre-1666 Schism)',
        'meaning': 'Rejected Patriarch Nikon\'s 1653–1666 liturgical reforms; divided into *Popovtsy* (priested) and *Bezpopovtsy* (priestless). Later fled via Siberia/Harbin/Turkey/Romania (*Lipovans*) -> Brazil (Paraná), Oregon (Woodburn), and Alaska (Nikolaevsk).',
        'research_action': 'In Imperial Russia, Old Believers were often omitted from standard Orthodox *Metricheskie Knigi* until 1874/1905 *Raskolnik* civil registers; trace Harbin/China IRO refugee & NARA files for 20th-c. migrations.',
    },
]

# Build additional specialized abbreviations so glossary easily covers 70+ distinct terms
_EXTRA_TERMS: list[dict[str, Any]] = [
    {'term': 'recrq', 'aliases': ['rec by req', 'received by request'], 'denomination': 'quaker', 'expansion': 'Received by Request (Adult Quaker Convincement)', 'meaning': 'Adult non-member joined a Monthly Meeting by written/spoken request.', 'research_action': 'Look for marriage or spouse\'s membership around the same date.'},
    {'term': 'relrq', 'aliases': ['rel by req', 'released by request'], 'denomination': 'quaker', 'expansion': 'Released by Request (Resignation)', 'meaning': 'Voluntary resignation of Quaker membership (distinct from `dis` disownment).', 'research_action': 'Check whether the ancestor joined another denomination or moved away.'},
    {'term': 'cert', 'aliases': ['certificate'], 'denomination': 'quaker', 'expansion': 'Certificate (of Removal or Marriage Clearness)', 'meaning': 'Transfer document issued by a Monthly Meeting.', 'research_action': 'Always verify both sending and receiving meetings.'},
    {'term': 'rem', 'aliases': ['removed'], 'denomination': 'quaker', 'expansion': 'Removed (Moved Without or With Certificate)', 'meaning': 'Indicates departure from the meeting\'s verge.', 'research_action': 'Search neighboring county or frontier Monthly Meetings in the migration direction.'},
    {'term': 'overseer', 'aliases': ['overseers', 'elder'], 'denomination': 'quaker', 'expansion': 'Quaker Elder / Overseer', 'meaning': 'Appointed Friends responsible for pastoral care, marriage clearness visits, and disciplinary investigations.', 'research_action': 'Members of clearness/marriage committees were often trusted relatives or neighbors (FAN club!).'},
    {'term': 'testimony', 'aliases': ['peace testimony', 'plainness'], 'denomination': 'quaker', 'expansion': 'Quaker Testimony (Peace, Plainness, Oath-Refusal, Temperance)', 'meaning': 'Explains militia fines/distraints in tax rolls and "affirmed" (instead of "sworn") signatures on wills/deeds!', 'research_action': 'Spot hidden Quakers in county court/probate records whenever a witness **affirmed** (`solemnly affirmed`) rather than swore on the Bible.'},
    {'term': 'affirmation', 'aliases': ['affirmed', 'solemnly affirmed'], 'denomination': 'quaker', 'expansion': 'Legal Affirmation (Quaker / Mennonite / Moravian Oath Substitute)', 'meaning': 'Quakers and Anabaptists refused judicial oaths (Matthew 5:34); courts recorded "affirmed" instead of "sworn".', 'research_action': 'Strong indirect evidence of Quaker, Mennonite, Brethren, or Moravian affiliation in secular court/naturalization/pension files!'},
    {'term': 'sufferings', 'aliases': ['book of sufferings', 'besse'], 'denomination': 'quaker', 'expansion': 'Book of Sufferings (Fines, Distraints & Imprisonments)', 'meaning': 'Detailed Quaker registers of tithes, militia fines, and jailings (compiled by Joseph Besse 1753 and in Monthly/Quarterly books).', 'research_action': 'Often records exact parish, trade, and livestock/goods seized for 17th–18th c. British & American Quakers.'},
    {'term': 'doopsgezind', 'aliases': ['doopsgezinden', 'vermaning', 'waterlanders', 'zonisten', 'lamisten'], 'denomination': 'amish-mennonite', 'expansion': 'Dutch Mennonites (*Doopsgezinden*) & *Vermaning* (Meetinghouse)', 'meaning': 'Dutch Anabaptists practiced adult baptism (`bejaardendoop` — NOT infant baptism!) and met in hidden/modest *Vermaningen*; divided into *Waterlanders*, *Flemish*, *Frisian*, *Lamisten*, *Zonisten*.', 'research_action': 'Look for **adult** baptism entries around ages 16–25 in Dutch *DTB Doopsgezind* books + marriage registers; query `delpher-mennonite-walloon --region doopsgezind-mennonite`.'},
    {'term': 'bejaardendoop', 'aliases': ['adult baptism', 'glaubenstaufe'], 'denomination': 'amish-mennonite', 'expansion': 'Believer\'s / Adult Baptism (Mennonite, Amish, Brethren)', 'meaning': 'No infant baptismal register exists for practicing Mennonites, Amish, or Brethren! Baptisms occur at ~15–22 years old.', 'research_action': 'NEVER expect an infant baptism date in an Anabaptist/Brethren/Baptist register — use family registers, birth lists, deeds, and adult baptismal lists to triangulate birth year.'},
    {'term': 'kirchenbuch', 'aliases': ['kirchenbücher', 'familienbuch'], 'denomination': 'amish-mennonite', 'expansion': 'West Prussian / Russian Mennonite Church Book', 'meaning': 'Congregational registers (Danzig, Tiegenhagen, Heubuden, Rosenort, Ladekopp, Chortitza, Molotschna) recording births, adult baptisms, marriages, and deaths.', 'research_action': 'Check *Mennonite Historical Library* / FamilySearch West Prussia & Odessa microfilms.'},
    {'term': 'strassburger-hinke', 'aliases': ['strassburger', 'rupp'], 'denomination': 'amish-mennonite', 'expansion': 'Pennsylvania German Pioneers (Philadelphia Ship Lists, 1727–1808)', 'meaning': '3-volume master transcription (1934) of Captains\' Lists (A), Oaths of Allegiance (B), and Abjuration (C) — **note Quakers/Mennonites/Brethren affirmed instead of swearing!**', 'research_action': 'Query via `ia-religious-minorities --scope amish-mennonite-brethren`; compare List A (all males/ages) vs Lists B/C (signed autographs or marks!).'},
    {'term': 'gemeinhelfer / chorpfleger', 'aliases': ['chorpfleger', 'diener', 'vorsteher'], 'denomination': 'moravian', 'expansion': 'Moravian Choir Caretaker (`Chorpfleger`) / Warden (`Vorsteher`)', 'meaning': 'Choir spiritual and financial officers whose correspondence and rosters survive in Herrnhut and Bethlehem.', 'research_action': 'Trace single women and artisans moving between Moravian settlements.'},
    {'term': 'missionsdiarium', 'aliases': ['mission diary', 'herrnhut'], 'denomination': 'moravian', 'expansion': 'Moravian Foreign Mission Diaries (St. Thomas, Jamaica, Antigua, Suriname, Labrador, Cherokee, Delaware)', 'meaning': 'Moravians kept meticulous baptismal & *Lebenslauf* records of enslaved Afro-Caribbean and Indigenous converts from the 1730s onward!', 'research_action': 'Cross-link with `caribbean-west-indian-and-creole-genealogy` (USVI/Antigua/Suriname) and `indigenous-native-american-and-first-nations-genealogy` (Gnadenhütten/Springplace).'},
    {'term': 'registre pastoral', 'aliases': ['registres pastoraux', 'etat civil protestant', 'état civil protestant'], 'denomination': 'huguenot', 'expansion': 'Pre-1685 French Protestant Church Registers', 'meaning': 'Huguenot baptism, marriage, and burial books prior to the Oct 1685 Revocation (many preserved in *Archives Départementales* Series 2E/4E/5E or Paris *SHPF*).', 'research_action': 'Identify the exact French *province* and *temple* (e.g., Charenton, La Rochelle, Sedan, Nîmes, Montauban) from Refuge *reconnaissances* or denizations first.'},
    {'term': 'bourses francaises', 'aliases': ['bourses françaises', 'bourse francaise'], 'denomination': 'huguenot', 'expansion': 'Swiss Huguenot Refugee Relief Funds (Geneva, Lausanne, Bern, Neuchâtel)', 'meaning': 'Charitable refugee accounts (1680s–1720s) logging transit travelers, trades, and origin towns in Dauphiné, Vivarais, Languedoc, and Burgundy.', 'research_action': 'Essential waypoint between southern France and Brandenburg-Prussia (*Potsdam*), Hesse (*Kassel*/*Karlshafen*), or the Netherlands.'},
    {'term': 'franzoesische kolonie', 'aliases': ['französische kolonie', 'potsdam', 'huguenotten in berlin'], 'denomination': 'huguenot', 'expansion': '1685 Edict of Potsdam French Colony (Brandenburg-Prussia)', 'meaning': 'Elector Frederick William granted Huguenots separate French-language courts, churches, and civil/parish books (*Französischer Dom* Berlin, Prenzlau, Magdeburg, Halle).', 'research_action': 'Search *Archiv der Französischen Kirche zu Berlin* and *Deutscher Hugenotten-Verein* indexes; expect surnames to Germanize slowly across generations.'},
    {'term': 'franschhoek', 'aliases': ['oliphantshoek', 'cape huguenots'], 'denomination': 'huguenot', 'expansion': 'Franschhoek ("French Corner"), Cape Colony (1688+)', 'meaning': '~180–200 French Huguenot refugees settled by the Dutch VOC at the Cape (1688–1700), keeping French surnames (*Du Plessis*, *Marais*, *De Villiers*, *Roux*, *Le Roux*, *Joubert*, *Malan*, *Viljoen* [< Villion], *Cronjé* [< Crosnier])!', 'research_action': 'Check Dutch *Waalse Kerk* / VOC *monsterrollen* and South African *NGK* (Drakenstein/Paarl) registers.'},
    {'term': 'dissenters / nonconformists', 'aliases': ['nonconformist', 'rg 4', 'rg 5', 'rg 6', 'rg 8', 'dr williams'], 'denomination': 'quaker', 'expansion': 'UK TNA Non-Parochial Registers (RG 4, RG 5, RG 6, RG 8)', 'meaning': 'Surrendered in 1837/1857 to the UK Registrar General: **RG 6** = Quakers (1650s–1837!), **RG 4** = Independents/Baptists/Moravians/Huguenot chapels, **RG 5** = Dr. Williams\'s Library, **RG 8** = Additional non-parochial.', 'research_action': 'Essential UK bridge whenever ancestors are missing from Church of England parish registers!'},
    {'term': 'hutterite', 'aliases': ['bruderhof', 'hutterer', 'schmiedeleut', 'dariusleut', 'lehrerleut'], 'denomination': 'amish-mennonite', 'expansion': 'Hutterites (Communal Anabaptists: Moravia -> Slovakia -> Transylvania -> Ukraine -> Dakotas/Prairies)', 'meaning': 'Distinct from Amish and *Plautdietsch* Mennonites! Followed Jakob Hutter (1528), spoke Tyrolean/Carinthian *Hutterisch*, lived communally in *Bruderhöfe* (*Schmiedeleut*, *Dariusleut*, *Lehrerleut*), and migrated to South Dakota in 1874–1879.', 'research_action': 'Track *Chronicle of the Hutterian Brethren* (*Geschichtbuch*) and 1874–1879 US arrivals -> 1918 migration to Alberta/Manitoba.'},
]

ALL_GLOSSARY_ITEMS: list[dict[str, Any]] = SECTARIAN_GLOSSARY + _EXTRA_TERMS


def cmd_decode_sectarian_records(args: argparse.Namespace) -> dict[str, Any]:
    """Decode Quaker, Amish/Mennonite, Moravian, Huguenot, Waldensian, Brethren, LDS & Russian sectarian terms."""
    denom = (args.denomination or 'all').strip().lower()
    raw_term = (args.term or '').strip()

    pool = [
        item for item in ALL_GLOSSARY_ITEMS
        if denom == 'all' or item['denomination'] == denom
    ]

    if args.list_all:
        return {
            'tool': 'decode-sectarian-records',
            'denomination_filter': denom,
            'total_glossary_entries': len(pool),
            'entries': pool,
        }

    if not raw_term:
        raise ValueError('Provide --term (word or minute-book snippet) or --list-all.')

    norm_q = strip_accents(raw_term).lower()
    tokens = [t for t in re.split(r'[^a-z0-9\-/]+', norm_q) if t]

    matches: list[dict[str, Any]] = []
    seen_terms: set[str] = set()

    for item in pool:
        keys = [item['term']] + list(item.get('aliases') or [])
        norm_keys = [strip_accents(k).lower() for k in keys]
        matched_on: str | None = None
        for nk in norm_keys:
            if nk == norm_q:
                matched_on = nk
                break
            # Whole-word/phrase boundary search inside multi-word snippets
            if re.search(rf'(?<![a-z0-9]){re.escape(nk)}(?![a-z0-9])', norm_q):
                matched_on = nk
                break
        if not matched_on and len(norm_q) >= 3:
            for nk in norm_keys:
                if norm_q in nk or any(t == nk for t in tokens):
                    matched_on = nk
                    break
        if matched_on and item['term'] not in seen_terms:
            seen_terms.add(item['term'])
            matches.append({
                'matched_key': matched_on,
                **item,
            })

    # Detect embedded Quaker ordinal dates inside a snippet too!
    ordinal_date_hints: list[str] = []
    for m in re.finditer(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(\d{1,2})(?:st|nd|rd|th)?\s*(?:mo|month|m)\s*(\d{4})\b', norm_q):
        d_s, m_s, y_s = m.groups()
        ordinal_date_hints.append(
            f'Detected Quaker ordinal date ({d_s} of {m_s} mo {y_s}) — verify with: '
            f'uv run scripts/religious_minorities_cli.py quaker-date-and-meeting --day {d_s} --month {m_s} --year {y_s}'
        )

    return {
        'tool': 'decode-sectarian-records',
        'input_term': raw_term,
        'denomination_filter': denom,
        'total_glossary_size': len(ALL_GLOSSARY_ITEMS),
        'match_count': len(matches),
        'matches': matches,
        'quaker_date_hints': ordinal_date_hints,
        'fallback_note': (
            'No exact glossary match found. Run with `--list-all` to inspect all '
            f'{len(ALL_GLOSSARY_ITEMS)} indexed sectarian terms across Quaker, Amish/Mennonite, '
            'Moravian, Huguenot, Waldensian/Brethren/LDS, and Russian sectarian archives.'
        ) if not matches else None,
    }


# =============================================================================
# 7. Deep 9-Denomination Archival Router (route-denomination)
# =============================================================================

DENOMINATION_ROUTES: dict[str, dict[str, Any]] = {
    'quaker': {
        'title': 'Quakers (Religious Society of Friends) — UK, Ireland, Colonial America & Frontier Migrations',
        'origins_and_migration_corridors': [
            '1650s England (Lancashire/Yorkshire/Cumbria/London), Wales, Scotland & Ireland (Leinster/Ulster)',
            '1656–1682+ Barbados/Jamaica, Rhode Island, Long Island, Maryland Eastern Shore, Albemarle NC',
            '1682+ William Penn\'s Pennsylvania, West New Jersey & Delaware Valley (Chester, Bucks, Philadelphia, Burlington)',
            '1730s–1850s Shenandoah Valley VA (Hopewell) -> Piedmont NC (Cane Creek, New Garden) -> Ohio, Indiana (Whitewater), Iowa & Kansas',
        ],
        'key_historical_milestones': [
            '1650s–1752: Pre-1752 Quaker ordinal dating (1st Month = March; 11th Month = Jan; 12th Month = Feb)',
            '1737: British Birthright Membership rule codified',
            '1751/1752: Calendar Act transition (1751 = Mar 25–Dec 31; 1 Jan 1752 = 1st of 1st Month 1752; Sep 3–13 skipped)',
            '1827–1828: Hicksite vs. Orthodox Separation splitting American Monthly Meetings into dual books',
            '1869: Grant\'s Quaker Peace Policy administering federal Indian Agencies (NARA RG 75)',
        ],
        'signature_genealogical_records': [
            {'name': 'Monthly Meeting Minutes (Men\'s & Women\'s)', 'status': 'DOCUMENTED', 'detail': 'Certificates of Removal (`gct`/`rocf`), marriage clearness (`ltm`/`rmt`), and disciplinary disownments (`mou`/`mcd`/`dis`).'},
            {'name': 'Birth, Marriage & Burial Registers (and UK TNA RG 6)', 'status': 'DOCUMENTED', 'detail': 'UK pre-1837 Quaker registers surrendered to the Registrar General sit in UK TNA RG 6 (Friends House Library London holds digests/duplicates!).'},
            {'name': 'Hinshaw\'s Encyclopedia of American Quaker Genealogy (Vols. I–VI) & Heiss Indiana/Heiss-style Abstracts', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Vol I (NC), Vol II (NJ/PA), Vol III (NYC/LI), Vol IV–V (OH), Vol VI (VA). Searchable on Internet Archive (`ia-religious-minorities --scope quaker-hinshaw`) & Swarthmore/Haverford Friends Historical Libraries.'},
            {'name': 'NARA WWI/WWII Conscientious Objector & BIA RG 75 Files / Official UK Gazettes', 'status': 'VERIFIED', 'detail': 'Live via `nara-minorities --scope quaker-friends` and `uk-gazette-minorities --scope quaker-friends`.'},
        ],
        'critical_traps_and_firewalls': [
            'PRE-1752 MONTH OFF-BY-TWO TRAP: `15th of 11th mo 1720` is 15 January 1720/21 OS (26 January 1721 NS), NOT November 1720! Always convert with `quaker-date-and-meeting`.',
            'DISOWNMENT ≠ DEAD END: A `mou` (married out of unity) or Revolutionary War `dis` ("Fighting Quakers" / Free Quakers) stops Monthly Meeting entries, NOT the person\'s paper trail — pivot to county wills, deeds, and non-Quaker churches.',
            'Always inspect BOTH Men\'s and Women\'s Monthly Meeting minutes and original marriage certificate witness columns.',
        ],
        'living_privacy_and_endogamy_notes': [
            '20th-century Quaker records remain restricted by Yearly Meeting / archive privacy windows (~75–100 years).',
            'Colonial Delaware Valley and Piedmont NC Quaker communities exhibit heavy multi-generational endogamy — verify autosomal DNA matches carefully.',
        ],
        'companion_skills': ['paleography-calendar-and-historical-currency', 'colonial-american-and-us-state-records', 'uk-england-wales-scotland-genealogy'],
        'recommended_cli_commands': [
            'quaker-date-and-meeting --day 15 --month 11 --year 1720 --action removal',
            'ia-religious-minorities --query "Hinshaw" --scope quaker-hinshaw --limit 5',
            'uk-gazette-minorities --query "Society of Friends" --scope quaker-friends --limit 5',
            'nara-minorities --query "Quaker" --scope quaker-friends --limit 5',
        ],
    },
    'amish-swiss-palatine': {
        'title': 'Amish & Swiss-South German Mennonites — Bern/Zurich -> Alsace/Palatinate -> PA/OH/IN/IA/Ontario',
        'origins_and_migration_corridors': [
            '1525–1711 Switzerland: Canton Bern (Emmental, Thun, Oberland), Zurich, Basel & Schaffhausen',
            '1660s–1750s Palatinate (Kurpfalz, Zweibrücken), Kraichgau, Hesse, Alsace (Ste-Marie-aux-Mines / Markirch!) & Montbéliard',
            '1717–1775 & 1815–1860s North America: Lancaster, Berks, Chester, Somerset & Mifflin Counties PA -> Holmes/Wayne Counties OH, Elkhart/LaGrange IN, Kalona IA, Waterloo Ontario',
        ],
        'key_historical_milestones': [
            '1693: Jakob Ammann schism in Alsace (*Markirch* / Ste-Marie-aux-Mines) separating Amish from Swiss Brethren/Mennonites',
            '1710–1711: Bernese *Täufer* expulsions down the Rhine toward the Netherlands & Palatinate',
            '1727–1775: Philadelphia Port Captains\' Lists & Affirmations (Strassburger-Hinke *Pennsylvania German Pioneers*)',
            '1850s–1870s: Old Order Amish vs. Amish Mennonite (*Diener-Versammlungen*) divergence',
        ],
        'signature_genealogical_records': [
            {'name': 'Swiss Canton Täuferakten / Täuferkammern (Bern/Zurich) & Palatinate/Alsace Mennonitenlisten', 'status': 'DOCUMENTED', 'detail': 'State expulsion, confiscation, *Schutzgeld* tax, and noble *Hof* lease lists bypassing absent infant-baptism books.'},
            {'name': 'Ausbund & German Fraktur Family Bibles + Gingerich & Kreider (AAMG)', 'status': 'DOCUMENTED', 'detail': '*Amish and Amish Mennonite Genealogies* (1986) + Lancaster/Muddy Creek/Goshen/Bluffton Mennonite Historical Libraries.'},
            {'name': 'Strassburger-Hinke Pennsylvania German Pioneers & County Probate/Orphans Court', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Search published ship lists via `ia-religious-minorities --scope amish-mennonite-brethren`; pair with PA county Orphans\' Court land partitions.'},
            {'name': 'NARA WWI/WWII Selective Service / CPS Conscientious Objector Files', 'status': 'VERIFIED', 'detail': 'Live via `nara-minorities --scope conscientious-objector`.'},
        ],
        'critical_traps_and_firewalls': [
            'NO INFANT BAPTISMS: Practicing Amish and Mennonites baptized adults/youth (`Bejaardendoop`); never mistake absent Reformed/Lutheran infant baptisms for non-existence in a European village!',
            'HIGH SURNAME HOMONYMY + REPEATED GIVEN NAMES: Dozens of unrelated *Yoders*, *Millers*, *Stoltzfuses*, *Kauffmans*, *Hostetlers*, and *Troyers* share identical given names (`Jacob`, `John`, `Christian`, `Barbara`) — distinguish via wife\'s maiden name, exact township/acreage, Orphans\' Court petitions, and AAMG code!',
            'Never confuse Swiss-South German *Pennsylvania Dutch* Amish/Mennonites with Dutch-Prussian-Russian *Plautdietsch* Mennonites.',
        ],
        'living_privacy_and_endogamy_notes': [
            'STRICT LIVING-PRIVACY FIREWALL FOR OLD ORDER COMMUNITIES: Contemporary Old Order Amish, Old Order Mennonite, and Hutterite communities avoid public photography, Social Security/digital exposure, and online genealogy — NEVER publish living names, birthdates, church districts, or addresses!',
            'Severe endogamy + pedigree collapse means 3rd/4th-cousin DNA cM totals routinely mimic 1st/2nd-cousin ranges.',
        ],
        'companion_skills': ['german-austrian-swiss-dach-genealogy', 'colonial-american-and-us-state-records', 'dna-genetic-genealogy-methodology'],
        'recommended_cli_commands': [
            'ia-religious-minorities --query "Pennsylvania German Pioneers" --scope amish-mennonite-brethren --limit 5',
            'nara-minorities --query "Amish" --scope mennonite-amish --limit 5',
            'decode-sectarian-records --term "tauferkammer" --denomination amish-mennonite',
        ],
    },
    'mennonite-plautdietsch-russia': {
        'title': 'Dutch-Prussian-Russian (*Plautdietsch*) Mennonites — Friesland -> Vistula Delta -> Chortitza/Molotschna -> Americas',
        'origins_and_migration_corridors': [
            '1530s–1600s Netherlands (Friesland, Groningen, Waterland) & Flanders -> Vistula Delta / West Prussia (Danzig, Tiegenhagen, Elbing, Marienburg, Graudenz)',
            '1789+ Imperial Russia (New Russia / Ukraine): *Chortitza* (Old Colony 1789), *Molotschna* (1804), *Am Trakt*, *Bergthal*, *Fürstenland*, *Borsenko*, *Sagradowka*',
            '1874–1880s *Kanadier* Exodus (avoiding Russian 1874 conscription): Manitoba East/West Reserves, Kansas (Newton/Hillsboro/Halstead), Nebraska, Minnesota, Dakotas',
            '1922–1930s *Russländer* (Canada, Paraguay Chaco *Menno/Fernheim*, Brazil) & Mexico (*Cuauhtémoc/Durango* Old Colony 1922+), plus 1943–1945 *EWZ* WWII refugee dispersal',
        ],
        'key_historical_milestones': [
            '1536–1561: Menno Simons & Dutch *Doopsgezinden* consolidation',
            '1787–1789 & 1804: Catherine II / Paul I charters founding *Chortitza* and *Molotschna*',
            '1874: 18,000+ *Plautdietsch* Mennonites migrate to Kansas/Plains & Manitoba (*SS Peruvian*, *SS City of Brooklyn*, *SS Teutonia*)',
            '1922–1929: Soviet collectivization -> *Kanadier* move to Mexico/Paraguay; *Russländer* flee via Moscow/Riga/Harbin',
            '1943–1945: *EWZ* (*Einwandererzentralstelle*) German resettlement dossiers for evacuated Ukrainian Mennonites',
        ],
        'signature_genealogical_records': [
            {'name': 'KB Delpher Dutch Newspapers (Doopsgezinden & Russia Relief Notices)', 'status': 'VERIFIED', 'detail': 'Live via `delpher-mennonite-walloon --region doopsgezind-mennonite` (17th–20th c. Dutch *Doopsgezind* congregations & 1920s refugee committees).'},
            {'name': 'West Prussia Kirchenbücher + Odessa Archive (Fond 6) + 1835 Molotschna Census', 'status': 'DOCUMENTED', 'detail': 'Danzig/Tiegenhagen/Heubuden/Rosenort books + Russian *Seelenlisten* (many filmed on FamilySearch / Mennonite Heritage Archives Winnipeg / Bethel College MLA).'},
            {'name': 'GRANDMA Database (GM#) & 1943 EWZ Microfilms (NARA T81)', 'status': 'DOCUMENTED', 'detail': 'High-yield finding aids — ALWAYS verify `GRANDMA` IDs and `EWZ` claims against primary colony/ship/church records.'},
            {'name': 'NARA Manifests & Internet Archive Mennonite Histories', 'status': 'VERIFIED', 'detail': 'Live via `nara-minorities --scope mennonite-amish` and `ia-religious-minorities --scope amish-mennonite-brethren`.'},
        ],
        'critical_traps_and_firewalls': [
            'DO NOT CONFUSE WITH SWISS-AMISH: *Plautdietsch* surnames (*Friesen*, *Penner*, *Dyck/Dueck*, *Wiebe*, *Reimer*, *Klassen*, *Siemens*, *Loewen*, *Toews*, *Thiessen*, *Neufeld*, *Funk*, *Janzen*, *Peters*, *Wall*, *Sawatzky*) follow the Friesland -> Prussia -> Ukraine -> Kansas/Manitoba/Mexico/Paraguay corridor, NOT Bern -> Lancaster!',
            'Treat `GRANDMA` database entries without primary citations as `HYPOTHESIS / CLUE` only.',
            'Hutterites (*Hofer*, *Waldner*, *Wipf*, *Wollmann*, *Glanzer*, *Kleinsasser*, *Stahl*) were Austrian/Moravian communal Anabaptists in Ukraine — a 3rd distinct Anabaptist lineage!',
        ],
        'living_privacy_and_endogamy_notes': [
            'Redact living dates/IDs across modern Mexican, Paraguayan, Canadian, and US Mennonite colonies.',
            'Extreme multi-century endogamy inside Chortitza/Molotschna colonies heavily inflates shared DNA cM.',
        ],
        'companion_skills': ['dutch-flemish-benelux-genealogy', 'polish-ukrainian-czech-central-european-genealogy', 'russian-ukrainian-belarusian-and-baltic-genealogy', 'canadian-australian-nz-commonwealth-genealogy'],
        'recommended_cli_commands': [
            'delpher-mennonite-walloon --query "Doopsgezind" --region doopsgezind-mennonite --year-min 1850 --year-max 1940 --fetch-ocr 1 --limit 5',
            'nara-minorities --query "Mennonite" --scope mennonite-amish --limit 5',
            'ia-religious-minorities --query "Chortitza OR Molotschna" --scope amish-mennonite-brethren --limit 5',
        ],
    },
    'moravian-lebenslaufe': {
        'title': 'Moravians (*Herrnhuter Brüdergemeine* / *Unitas Fratrum*) — Autobiographical *Lebensläufe* & Mission Archives',
        'origins_and_migration_corridors': [
            '1457 Bohemia/Moravia (*Unitas Fratrum*) -> 1722 Renewal at Herrnhut (Upper Lusatia, Saxony, on Count Zinzendorf\'s Berthelsdorf estate)',
            'Netherlands (Zeist 1746), England/Ireland (Fetter Lane London, Fulneck Yorkshire 1744, Fairfield, Ockbrook, Gracehill Northern Ireland), Denmark (Christiansfeld)',
            'North America: Savannah GA (1735), **Bethlehem/Nazareth/Lititz PA (1741+)**, **Wachovia / Bethabara / Salem (Winston-Salem) NC (1753+)**, Hope NJ, Graceham MD',
            'Global Missions: St. Thomas/St. Croix USVI (1732!), Greenland (1733), Suriname (1735), Antigua/Jamaica/Barbados, Labrador, South Africa (Genadendal 1737), Cherokee & Delaware missions',
        ],
        'key_historical_milestones': [
            '1722: Christian David leads Moravian exiles to Herrnhut',
            '1732: First Moravian foreign mission (St. Thomas, Danish West Indies)',
            '1741–1753: Bethlehem PA & Wachovia/Salem NC settlements',
            '1744–1818+: *Choir* (*Chor*) system & *das Los* (marriage/transfer by Lot)',
        ],
        'signature_genealogical_records': [
            {'name': 'Autobiographical *Lebensläufe* (Memoirs at Bethlehem PA, Winston-Salem NC, Herrnhut, Fulneck & Zeist)', 'status': 'DOCUMENTED', 'detail': 'Unmatched primary biographies written in the first person (plus pastor\'s *Heimgang* death postscript), frequently naming exact German/Moravian/British birth villages, parents, trades & voyages!'},
            {'name': 'Church Books, Choir Diaries, Gemeindiarium & Gottesacker Plot Maps', 'status': 'DOCUMENTED', 'detail': 'Check *Records of the Moravians in North Carolina* (Adelaide Fries), Bethlehem *Kirchenbuch*, and Danish *Rigsarkivet* (`sa.dk`) for USVI/Christiansfeld.'},
            {'name': 'Official UK Gazettes, KB Delpher (Zeist/Suriname) & Internet Archive', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-minorities --scope moravian-brethren`, `delpher-mennonite-walloon --region hernhutter-moravian`, and `ia-religious-minorities --scope moravian-schwenkfelder`.'},
        ],
        'critical_traps_and_firewalls': [
            'GOTTESACKER BURIAL TRAP: Classic Moravian cemeteries buried people chronologically by **Choir** (Single Men, Single Women, Married Men, Married Women), NOT in husband-wife family plots!',
            'Language shift: 18th-century PA, NC, and Caribbean Moravian diaries/memoirs were written in **German Kurrentschrift** (`german-austrian-swiss-dach-genealogy`) — even for English or Afro-Caribbean converts!',
        ],
        'living_privacy_and_endogamy_notes': [
            'Respect living privacy on 20th-century provincial congregational directories.',
        ],
        'companion_skills': ['german-austrian-swiss-dach-genealogy', 'caribbean-west-indian-and-creole-genealogy', 'paleography-calendar-and-historical-currency'],
        'recommended_cli_commands': [
            'uk-gazette-minorities --query "Moravian" --scope moravian-brethren --limit 5',
            'delpher-mennonite-walloon --query "Hernhutter OR Zeist" --region hernhutter-moravian --limit 5',
            'ia-religious-minorities --query "Moravian" --scope moravian-schwenkfelder --limit 5',
        ],
    },
    'huguenot-walloon': {
        'title': 'Huguenots & Walloons — 1685 Revocation Refuge Corridors across Europe, South Africa & Colonial America',
        'origins_and_migration_corridors': [
            'Pre-1685 France (Normandy, Picardy, Île-de-France, Champagne, Poitou, Saintonge, Guyenne, Languedoc, Cévennes, Dauphiné) & Wallonia (Hainaut/Cambrésis/Flanders -> 1560s+ England & Netherlands!)',
            'Netherlands (*Waalse Kerk* / *Fichier Wallon*), England (*Threadneedle Street* London, *Spitalfields*, *Canterbury*, *Southampton*), Ireland (*Portarlington*, Dublin, Lisburn)',
            'Germany/Switzerland: Brandenburg-Prussia (*1685 Edict of Potsdam* / Berlin), Palatinate (*Mannheim* Walloons!), Hesse (*Kassel*/*Karlshafen*), Geneva/Bern/Lausanne (*Bourses Françaises*)',
            'Overseas: South Africa (*Franschhoek* 1688), New York (*New Paltz* 1677, *New Rochelle* 1688), Virginia (*Manakintown* 1700), South Carolina (*Charleston*/*French Santee*), Massachusetts/RI',
        ],
        'key_historical_milestones': [
            '1598: Edict of Nantes grants limited Protestant toleration in France',
            'Oct 1685: **Revocation of the Edict of Nantes (Edict of Fontainebleau)** triggers ~200,000+ refugee exodus + *Edict of Potsdam* (Nov 1685)',
            '1688: ~180–200 Huguenots sail via VOC ships to Cape of Good Hope (*Franschhoek*)',
            '1700: *Mary and Ann*, *Peter and Anthony*, and *Nassau* bring Huguenots to *Manakintown*, Virginia',
            '1787: Edict of Tolerance in France legitimizes *Désert* marriages and children',
        ],
        'signature_genealogical_records': [
            {'name': 'Huguenot Society of London Quarto Series (Threadneedle St, Denizations, Naturalizations, Royal Bounty, Portarlington)', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Extensively digitized on Internet Archive (`ia-religious-minorities --scope huguenot-walloon`)!'},
            {'name': 'Official UK Gazettes (Naturalisations, Denizations & Estates)', 'status': 'VERIFIED', 'detail': 'Live via `uk-gazette-minorities --scope huguenot-naturalisation`.'},
            {'name': 'Dutch KB Delpher SRU (Waalse Kerk / Église Wallonne) & 2M-Card Fichier Wallon', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Live press via `delpher-mennonite-walloon --region waalse-kerk-huguenot`; *Fichier Wallon* cards trace *témoignages* across NL/BE/DE.'},
            {'name': 'French Registres Pastoraux, Registres du Désert, SHPF Paris & Archives Nationales Series TT', 'status': 'DOCUMENTED', 'detail': 'Also check post-1685 Catholic parish books for `NC` (*Nouveaux Convertis*) entries and 1787–1788 *Tolérance* declarations.'},
        ],
        'critical_traps_and_firewalls': [
            'WALLOON vs. HUGUENOT DISTINCTION: Many early "Huguenots" in England (Canterbury/Norwich 1560s+) and New York (*New Paltz* 1677, *New Netherland* 1624!) were **French-speaking Walloons** from Spanish Netherlands/Hainaut/Artois who fled **a full century BEFORE 1685** (often stopping in Leiden, Amsterdam, or Mannheim first!).',
            'FAKE NOBLE `de` SURNAME MYTH: Anglophone/American family traditions frequently attach aristocratic `de` particles or noble French châteaux to humble Huguenot weavers/artisans without primary *Registre Pastoral* or *reconnaissance* proof.',
            'Anglicization & Germanization drift: e.g. *De la Fontaine* -> *Fountain*, *Le Roy* -> *King*, *Boulanger* -> *Baker*, *L\'Escuyer* -> *Squire*, *Guerin* -> *Gerrish*, *Peltreau* -> *Peltro*.',
        ],
        'living_privacy_and_endogamy_notes': [
            'Historical 17th–18th c. lineages are fully open; respect standard privacy windows for 20th-c. living descendants.',
        ],
        'companion_skills': ['french-belgian-francophone-genealogy', 'dutch-flemish-benelux-genealogy', 'uk-england-wales-scotland-genealogy', 'surname-reverse-engineering'],
        'recommended_cli_commands': [
            'ia-religious-minorities --query "Threadneedle Street" --scope huguenot-walloon --limit 5',
            'uk-gazette-minorities --query "Huguenot" --scope huguenot-naturalisation --limit 5',
            'delpher-mennonite-walloon --query "Waalse Kerk" --region waalse-kerk-huguenot --limit 5',
        ],
    },
    'waldensian-vaudois': {
        'title': 'Waldensians (*Vaudois* / *Valdesi*) — Piedmont Valleys -> Germany -> Uruguay/Argentina -> Valdese NC',
        'origins_and_migration_corridors': [
            '12th century–present: Alpine Valleys of Piedmont, Italy (*Valli Valdesi*: Torre Pellice, Luserna, Bobbio Pellice, Villar Pellice, Angrogna, Pomaretto, Prali)',
            '1686–1699 Refuge & *Glorieuse Rentrée*: Switzerland -> Baden-Württemberg & Hesse (*Waldenserorte*: Pinache, Serres, Perouse, Nordhausen, Walldorf, Rohrbach)',
            '1858+: South America (*Colonia Valdense* & *Cosmopolita*, Colonia Department, Uruguay; *San Gustavo* / *Iris* / *El Sombrerito*, Argentina)',
            '1893: **Valdese, Burke County, North Carolina** (and Monett MO) founded by Piedmont Waldensian families',
        ],
        'key_historical_milestones': [
            '1686–1689: Duke of Savoy expulsion & Henri Arnaud\'s 1689 *Glorieuse Rentrée* back to Piedmont valleys',
            '17 Feb 1848: King Charles Albert\'s *Lettere Patenti* granting civil emancipation in Piedmont',
            '1858: Foundation of *Colonia Valdense* in Uruguay',
            '1893: Arrival of first 29 Waldensian families in Valdese, North Carolina',
        ],
        'signature_genealogical_records': [
            {'name': 'Archivio della Tavola Valdese (Torre Pellice, Turin, Piedmont)', 'status': 'DOCUMENTED', 'detail': 'Parish baptisms, marriages, burials, *Atti di Emigrazione*, and Waldensian church registers (many 17th–19th c. registers microfilmed on FamilySearch / Italian *Antenati* for post-1866 civil books!).'},
            {'name': 'Württemberg/Hesse *Waldenserorte* Church Books (in French, then German)', 'status': 'DOCUMENTED', 'detail': 'Check *Deutsche Hugenotten-Gesellschaft* / *Landeskirchliches Archiv Stuttgart* (*Archion*) for 1699+ Waldensian colonies.'},
            {'name': 'Internet Archive (Waldensian Histories & Reports) & UK Gazettes (British Waldensian Aid)', 'status': 'VERIFIED', 'detail': 'Live via `ia-religious-minorities --scope waldensian-vaudois` and `uk-gazette-minorities --scope nonconformist-trusts`.'},
        ],
        'critical_traps_and_firewalls': [
            'LANGUAGE SHIFT IN PIEDMONT: Pre-1850s Piedmont Waldensian church registers were typically written in **French** (with Occitan/Franco-Provençal surname forms like *Peyrot*, *Rivoire*, *Rostan*, *Tron*, *Pons*, *Revel*, *Bertin*, *Malan*, *Geymonat*, *Bounous*) BEFORE shifting to **Italian** in 1866 civil registration!',
            'For 1858+ Uruguayan/Argentine Waldensians, pair Torre Pellice registers with Uruguay *Registro Civil* (1879+) and Montevideo/Buenos Aires passenger arrivals.',
        ],
        'living_privacy_and_endogamy_notes': [
            'Small Piedmont valleys & Valdese NC/Colonia Valdense share deeply recurring surnames — anchor by *borgata* (hamlet) and parents\' given names.',
        ],
        'companion_skills': ['italian-state-archives-genealogy', 'french-belgian-francophone-genealogy', 'latin-american-caribbean-and-hispanic-genealogy'],
        'recommended_cli_commands': [
            'ia-religious-minorities --query "Torre Pellice OR Waldensian" --scope waldensian-vaudois --limit 5',
            'uk-gazette-minorities --query "Waldensian" --scope nonconformist-trusts --limit 5',
        ],
    },
    'brethren-schwenkfelder': {
        'title': 'Church of the Brethren (*Dunkards/Tunkers*), Schwenkfelders & Ephrata Cloister — Germany/Silesia -> PA/VA/Midwest',
        'origins_and_migration_corridors': [
            'Schwarzenau Brethren (*Dunkards*/*Tunkers*): 1708 Schwarzenau (Wittgenstein) -> Krefeld -> **Germantown PA (1719/1729)** -> Lancaster/York/Bedford PA, Maryland, Shenandoah Valley VA, Ohio, Indiana, Illinois',
            'Ephrata Cloister: 1732 Conrad Beissel monastic/Sabbatarian offshoot in Lancaster County PA (Brotherhood/Sisterhood + married *Householders*)',
            'Schwenkfelders: Lower Silesia (Harpersdorf, Armenruh) -> Berthelsdorf/Herrnhut (1726–1734) -> Philadelphia on *St. Andrew* (Sep 1734) -> Montgomery/Berks/Bucks/Lehigh PA',
        ],
        'key_historical_milestones': [
            '1708: Alexander Mack leads first trine-immersion baptisms in the Eder River at Schwarzenau',
            '1719 & 1729: Peter Becker and Alexander Mack migrations to Germantown, Pennsylvania',
            '1732: Founding of Ephrata Cloister (*Chronicon Ephratense*, *Martyrs Mirror* 1748 PA print)',
            '24 Sep 1734: ~180 Schwenkfelders celebrate first *Gedächtnistag* (Day of Remembrance) in Philadelphia',
        ],
        'signature_genealogical_records': [
            {'name': 'Brethren Historical Library & Archives (Elgin IL) & Juniata College (Huntingdon PA)', 'status': 'DOCUMENTED', 'detail': 'Congregational histories, *Gospel Messenger* obituaries (1883+), Elder diaries, and *Brethren Encyclopedia* biographies.'},
            {'name': 'Schwenkfelder Library & Heritage Center (Pennsburg PA) & Brecht *Genealogical Record of the Schwenkfelder Families* (1923)', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Exhaustive 1734 *St. Andrew* manifest + multi-generation Silesian/PA pedigrees (check Internet Archive via `ia-religious-minorities`).'},
            {'name': 'Ephrata Cloister Registers & Chronicon Ephratense / Strassburger-Hinke', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Search via `ia-religious-minorities --scope amish-mennonite-brethren` and `--scope moravian-schwenkfelder`.'},
        ],
        'critical_traps_and_firewalls': [
            'NO INFANT BAPTISMS: Like Mennonites, Dunkards/Brethren practiced adult immersion — do not expect infant baptismal entries in congregational rolls; use wills, Orphans\' Court, family Bibles, and *Gospel Messenger* obituaries!',
            'Schwenkfelders were protected briefly by Zinzendorf\'s Moravians at Berthelsdorf (1726–1734) — check Herrnhut/Saxony transit records before assuming direct Silesia -> PA travel.',
            'Ephrata Cloister had both **celibate** (*Brother Jabez*, *Sister Anastasia*) and **married Householder** members: verify monastic vs. secular names!',
        ],
        'living_privacy_and_endogamy_notes': [
            'Observe standard 75–100 year living-privacy rules on modern congregation lists.',
        ],
        'companion_skills': ['german-austrian-swiss-dach-genealogy', 'colonial-american-and-us-state-records'],
        'recommended_cli_commands': [
            'ia-religious-minorities --query "Schwenkfelder" --scope moravian-schwenkfelder --limit 5',
            'ia-religious-minorities --query "Ephrata OR Tunkers OR Brethren" --scope amish-mennonite-brethren --limit 5',
        ],
    },
    'lds-pioneer': {
        'title': 'LDS / Mormon Pioneers — Perpetual Emigrating Fund, Overland Companies, *Saints by Sea* & ECIF',
        'origins_and_migration_corridors': [
            '1830–1846 Early US Stations: Palmyra/Fayette NY -> Kirtland OH -> Independence/Far West MO -> **Nauvoo IL** -> Winter Quarters NE / Kanesville (Council Bluffs) IA',
            '1837–1880s European Convert Emigration: **Great Britain & Wales** (Liverpool ships to New Orleans/NYC/Boston/Philadelphia), **Scandinavia** (Denmark/Sweden/Norway via Copenhagen & Hamburg), Switzerland & Germany',
            '1847–1868 Overland Trail: ~60,000+ pioneers in organized wagon and 1856–1860 **Handcart Companies** into Salt Lake Valley, Utah, Idaho, Arizona & Alberta (Cardston)',
        ],
        'key_historical_milestones': [
            '1846–1847: Nauvoo Exodus & Mormon Battalion (Mexican-American War, NARA military/pension rolls!)',
            '1849–1887: **Perpetual Emigrating Fund (PEF)** financing ~30,000+ converts (disincorporated by 1887 Edmunds-Tucker Act)',
            '1856: Willie & Martin Handcart Company tragedy (extensively documented in company rosters & diaries)',
            '1869: Transcontinental Railroad shifts migration from overland wagons to Union Pacific trains',
        ],
        'signature_genealogical_records': [
            {'name': 'Mormon Pioneer Overland Travel (1847–1868) & *Saints by Sea* European Emigration Registers', 'status': 'DOCUMENTED', 'detail': 'Church History Library (Salt Lake City) & Brigham Young University — links exact departure ship (Liverpool/Hamburg) + wagon/handcart company.'},
            {'name': 'Perpetual Emigrating Fund (PEF) Financial Ledgers & *Millennial Star* (UK 1840–1970)', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'Search *Millennial Star* & historical pioneer narratives on Internet Archive (`ia-religious-minorities --scope lds-pioneer`).'},
            {'name': 'Early Church Information File (ECIF) & Ward Membership / Blessing Registers', 'status': 'DOCUMENTED', 'detail': 'Index of pre-1920s local Ward records — always verify against primary Ward books and civil censuses.'},
            {'name': 'NARA Utah Territory Censuses (1850–1950), BLM Homesteads & Mormon Battalion Files', 'status': 'VERIFIED', 'detail': 'Live via `nara-minorities --scope lds-pioneer-territories`.'},
        ],
        'critical_traps_and_firewalls': [
            'COMPILED TREE / ECIF FIREWALL: NEVER treat crowd-sourced FamilySearch Family Tree temple ordinances or unverified ECIF index slips as standalone genealogical proof — trace back to original UK/Scandinavian/Swiss parish registers, ship manifests, and Ward records!',
            'PLURAL MARRIAGE RECORDS: Pre-1890 plural marriages may appear across multiple census households (`1850–1880`), *Sealed* endowment house logs, or 1880s federal **Edmunds / Edmunds-Tucker Act** prosecution files (NARA RG 21 Utah Territorial Court!).',
            'Watch for Scandinavian converts dropping patronymics or adopting surnames upon US arrival (cross-link `nordic-scandinavian-genealogy`).',
        ],
        'living_privacy_and_endogamy_notes': [
            'Respect living-privacy rules across contemporary Ward/membership records.',
        ],
        'companion_skills': ['uk-england-wales-scotland-genealogy', 'nordic-scandinavian-genealogy', 'migration-ship-manifests-and-border-crossings'],
        'recommended_cli_commands': [
            'ia-religious-minorities --query "Millennial Star" --scope lds-pioneer --limit 5',
            'nara-minorities --query "Utah Territory" --scope lds-pioneer-territories --limit 5',
        ],
    },
    'doukhobor-molokan-sectarian': {
        'title': 'Doukhobors, Molokans, Old Believers, Bahá\'ís & Parsis — Russian Sectarian Exile & Global Diasporas',
        'origins_and_migration_corridors': [
            'Doukhobors (*Spirit Wrestlers*): Central Russia/Tambov -> *Molochnye Vody* (Taurida, Ukraine, 1802) -> Transcaucasia (Georgia/Azerbaijan/Kars, 1841–45) -> **1899 Saskatchewan & British Columbia, Canada** (~7,500 on *SS Lake Huron*, *Lake Superior*, *Lake Ontario*)',
            'Molokans (*Milk Drinkers* — *Pryguny* & *Postoyannye*): Tambov/Voronezh/Saratov -> Armenia, Azerbaijan & **Kars Oblast** (1830s–1878) -> **1904–1911 Los Angeles (Boyle Heights), San Francisco & Guadalupe Valley, Baja California, Mexico** (plus Australia 1960s)',
            'Old Believers (*Starovery* / *Raskolniki*): Northern Russia/Volga -> Romania/Danube (*Lipovans*), Turkey, Siberia -> **Harbin/Manchuria -> Brazil (Paraná), Oregon (Woodburn) & Alaska (Nikolaevsk)**',
            'Bahá\'ís & Parsis (Zoroastrians): Iran (*Yazd/Kerman/Tehran/Shiraz*) -> India (*Mumbai/Gujarat* Parsis & Iranis) -> Levant (*Haifa/Acre*), Central Asia (*Ashgabat*), UK & North America',
        ],
        'key_historical_milestones': [
            '1841–1845 & 1878: Imperial Russian exile/resettlement of Doukhobors & Molokans into Georgia, Armenia, Azerbaijan & Kars Oblast',
            '29 June 1895: Doukhobor "Burning of Arms" in Transcaucasia -> Leo Tolstoy & British/US Quakers fund 1899 Canadian migration',
            '1904–1911: ~3,500+ *Pryguny* Molokans flee WWI/Russo-Japanese conscription to Los Angeles & Guadalupe Valley, Mexico',
            '1905–1917 & 1920s–1960s: Old Believer flight via Harbin (China) and International Refugee Organization (IRO) to Oregon, Alaska & Brazil',
        ],
        'signature_genealogical_records': [
            {'name': 'NARA Manifests, Border Crossings (Mexico/Canada) & Consular Files', 'status': 'VERIFIED', 'detail': 'Live via `nara-minorities --scope doukhobor-molokan` (captures Los Angeles/San Pedro, NYC, Galveston, Mexican border Guadalupe arrivals & WWI draft exemptions).'},
            {'name': 'Internet Archive Doukhobor / Molokan / Old Believer Primary Reports', 'status': 'VERIFIED', 'detail': 'Live via `ia-religious-minorities --scope doukhobor-molokan` (1899 *Friends\'* relief accounts, Maude\'s *A Peculiar People*, & Canadian reports).'},
            {'name': 'Library and Archives Canada (LAC) 1899 Doukhobor Ship Lists, CCUB Registers & 1901–1931 Censuses', 'status': 'DOCUMENTED', 'detail': 'Saskatchewan & BC homestead/community village books (*Otradnoe*, *Verigin*, *Brilliant* BC); also check Doukhobor Genealogy Website.'},
            {'name': 'Baja California (Ensenada/Guadalupe) Registro Civil & Boyle Heights Molokan Cemetery / *Sobranie* Records', 'status': 'DOCUMENTED', 'detail': 'Captures Russian given names/patronymics Hispanicized in Mexico or Anglicized in California.'},
        ],
        'critical_traps_and_firewalls': [
            'MISSING FROM ORTHODOX METRICAL BOOKS: Imperial Russian Doukhobors, Molokans, and Old Believers rejected Russian Orthodox sacraments — DO NOT expect them in standard Orthodox parish *Metricheskie Knigi*! Look instead for separate *Raskolnik* / *Sektant* civil registers (1874+), police/exile lists, and 1897 Census.',
            'KARS OBLAST BORDER SHIFT TRAP: Kars Oblast belonged to the **Russian Empire from 1878 to 1918/1921** (now northeastern Turkey) — US manifests and 1910–1930 US censuses for Molokans/Doukhobors often say "Russia", "Armenia", or "Turkey" for the exact same village (e.g., *Vladikars*, *Novoselovka*, *Vorontsovka*)!',
            'BAHÁ\'ÍS & PARSIS CROSS-LINKS: For Iranian Bahá\'í (Solar Hijri + Badíʻ calendar & Qajar/Pahlavi) research, invoke `turkish-kurdish-persian-afghan-and-central-asian-genealogy` or `persian-azerbaijani-caucasus-jewish-genealogy`; for Indian/Iranian Parsi (*-walla*, *Parsi Prakash*, *Atash Behram*), invoke `south-asian-subgroups-sikh-pakistani-bangladeshi-nepali-srilankan-genealogy`.',
        ],
        'living_privacy_and_endogamy_notes': [
            'Redact living dates/identities for contemporary Old Believer (Oregon/Alaska), Doukhobor, Molokan, and Iranian Bahá\'í families (where religious persecution risks remain active in Iran!).',
        ],
        'companion_skills': [
            'russian-ukrainian-belarusian-and-baltic-genealogy',
            'armenian-assyrian-and-caucasus-peoples-genealogy',
            'turkish-kurdish-persian-afghan-and-central-asian-genealogy',
            'south-asian-subgroups-sikh-pakistani-bangladeshi-nepali-srilankan-genealogy',
        ],
        'recommended_cli_commands': [
            'nara-minorities --query "Molokan" --scope doukhobor-molokan --limit 5',
            'ia-religious-minorities --query "Doukhobor" --scope doukhobor-molokan --limit 5',
            'decode-sectarian-records --term "molokane" --denomination russian-sectarian',
        ],
    },
}


def cmd_route_denomination(args: argparse.Namespace) -> dict[str, Any]:
    """Return deep archival routing for 9 religious-minority traditions."""
    slug = args.denomination.strip().lower()
    if slug not in DENOMINATION_ROUTES:
        raise ValueError(f'Unknown --denomination {args.denomination!r}')
    payload = dict(DENOMINATION_ROUTES[slug])
    payload['denomination_slug'] = slug
    payload['total_supported_denominations'] = len(DENOMINATION_ROUTES)
    payload['gps_and_privacy_reminders'] = [
        'Respect living-privacy rules strictly — especially for contemporary Old Order Amish/Mennonite/Hutterite communities and persecuted modern minorities (e.g., Iranian Bahá\'ís).',
        'Verify every lineage hop across independent primary records (GPS) — never accept unsourced compiled databases (GRANDMA, ECIF, peer trees) or "Three Brothers" myths as proof.',
    ]
    return payload


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='religious_minorities_cli.py',
        description='Live & deterministic genealogy toolkit for Quakers, Amish, Mennonites, Moravians, Huguenots, Waldensians, Brethren, LDS Pioneers & Russian Sectarians.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. uk-gazette-minorities
    p1 = sub.add_parser(
        'uk-gazette-minorities',
        help='Live Official UK Gazettes (London, Edinburgh, Belfast) for Huguenot, Quaker, Moravian & Non-Conformist notices.',
    )
    p1.add_argument('--query', default='', help='Name, meeting, church, or boolean query.')
    p1.add_argument('--scope', default='all', choices=list(GAZETTE_SCOPES.keys()))
    p1.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'])
    p1.add_argument('--start-year', type=int, default=None)
    p1.add_argument('--end-year', type=int, default=None)
    p1.add_argument('--awards-only', action='store_true')
    p1.add_argument('--raw', action='store_true', help='Send --query verbatim without scope terms.')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', default=None)

    # 2. delpher-mennonite-walloon
    p2 = sub.add_parser(
        'delpher-mennonite-walloon',
        help='Live Dutch KB Delpher SRU (DDD_artikel) for Doopsgezinden/Mennonites, Waalse Kerk/Walloons & Hernhutters.',
    )
    p2.add_argument('--query', default='', help='Surname, town, congregation, or CQL expression.')
    p2.add_argument('--region', default='all', choices=list(DELPHER_MINORITY_REGIONS.keys()))
    p2.add_argument('--type', default='all', choices=['all', 'artikel', 'familiebericht', 'advertentie', 'illustratie'])
    p2.add_argument('--year-min', default=None, help='Minimum 4-digit year YYYY (CQL date >= YYYY).')
    p2.add_argument('--year-max', default=None, help='Maximum 4-digit year YYYY (CQL date <= YYYY).')
    p2.add_argument('--fetch-ocr', type=int, default=0, help='Resolve :ocr XML excerpts for up to N hits.')
    p2.add_argument('--raw', action='store_true')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--output', default=None)

    # 3. ia-religious-minorities
    p3 = sub.add_parser(
        'ia-religious-minorities',
        help='Live Internet Archive texts (Hinshaw Quaker, Huguenot Society, Strassburger-Hinke, Moravian, Mennonite, Waldensian, Doukhobor).',
    )
    p3.add_argument('--query', default='', help='Search terms (optional if --scope is non-all).')
    p3.add_argument('--scope', default='all', choices=list(IA_MINORITY_SCOPES.keys()))
    p3.add_argument('--year-min', default=None)
    p3.add_argument('--year-max', default=None)
    p3.add_argument('--raw', action='store_true')
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', default=None)

    # 4. nara-minorities
    p4 = sub.add_parser(
        'nara-minorities',
        help='Live NARA Catalog v3 (WAF-safe keywords) for conscientious objectors, Mennonites, Quakers, Doukhobors, Molokans & LDS.',
    )
    p4.add_argument('--query', default='', help='Clean keyword query (person, group, camp, ship, RG subject).')
    p4.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p4.add_argument('--scope', default='all', choices=list(NARA_MINORITY_SCOPES.keys()))
    p4.add_argument('--record-group', default=None, help='Optional NARA RG (e.g. 163, 147, 153, 85, 75, 21, 29).')
    p4.add_argument('--online-only', action='store_true')
    p4.add_argument('--raw', action='store_true')
    p4.add_argument('--limit', type=int, default=10)
    p4.add_argument('--page', type=int, default=1)
    p4.add_argument('--output', default=None)

    # 5. quaker-date-and-meeting
    p5 = sub.add_parser(
        'quaker-date-and-meeting',
        help='Exact deterministic pre/post-1752 Quaker ordinal date & weekday converter + Monthly Meeting checklist.',
    )
    p5.add_argument('--day', type=int, required=True, help='Day of month (1-31).')
    p5.add_argument('--month', type=int, required=True, help='Quaker ordinal month (1-12; pre-1752: 1=March..11=Jan, 12=Feb; post-1752: 1=Jan..12=Dec).')
    p5.add_argument('--year', type=int, required=True, help='4-digit year as written in the Quaker minute/register.')
    p5.add_argument('--style', default='auto', choices=['auto', 'old-style-pre1752', 'new-style-post1752'])
    p5.add_argument('--weekday', default=None, help='Optional Quaker or standard weekday (e.g. "First Day", "4", "Wednesday") to cross-verify.')
    p5.add_argument('--meeting', default=None, help='Optional Monthly Meeting name for research context.')
    p5.add_argument('--action', default='all', choices=['all', 'removal', 'marriage', 'mou', 'mcd', 'birth-burial'])
    p5.add_argument('--output', default=None)

    # 6. decode-sectarian-records
    p6 = sub.add_parser(
        'decode-sectarian-records',
        help='Deterministic glossary & phrase decoder for 70+ Quaker, Amish/Mennonite, Moravian, Huguenot & Russian sectarian terms.',
    )
    p6.add_argument('--term', default='', help='Abbreviation, foreign archival term, or minute-book snippet.')
    p6.add_argument(
        '--denomination',
        default='all',
        choices=['all', 'quaker', 'amish-mennonite', 'moravian', 'huguenot', 'waldensian-brethren-lds', 'russian-sectarian'],
    )
    p6.add_argument('--list-all', action='store_true', help='Output all glossary entries (filtered by --denomination).')
    p6.add_argument('--output', default=None)

    # 7. route-denomination
    p7 = sub.add_parser(
        'route-denomination',
        help='Route 9 religious-minority traditions to primary archives, migration corridors & firewalls.',
    )
    p7.add_argument('--denomination', required=True, choices=list(DENOMINATION_ROUTES.keys()))
    p7.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'uk-gazette-minorities': cmd_uk_gazette_minorities,
        'delpher-mennonite-walloon': cmd_delpher_mennonite_walloon,
        'ia-religious-minorities': cmd_ia_religious_minorities,
        'nara-minorities': cmd_nara_minorities,
        'quaker-date-and-meeting': cmd_quaker_date_and_meeting,
        'decode-sectarian-records': cmd_decode_sectarian_records,
        'route-denomination': cmd_route_denomination,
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
