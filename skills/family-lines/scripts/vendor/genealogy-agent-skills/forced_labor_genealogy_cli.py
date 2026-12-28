#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Slavery, Indenture, Convict & Forced-Labor Genealogy.

Live verified HTTP 200 API subcommands:
  qld-convicts-indenture     Query Queensland State Archives Open Data CKAN
                             (data.qld.gov.au) across British Convict
                             Transportation Registers (HO 11, 1787-1867,
                             123,890 records), Moreton Bay Convict Register
                             (1824-1839), South Sea Islander Registers
                             (1867-1948 / Blackbirding), and Assisted Immigrant
                             Registers (1864-1945).
  uk-gazette-transportation  Query Official UK Gazettes (London, Edinburgh,
                             Belfast) for transportation pardons, Tickets of
                             Leave, colonial emancipation, and indenture notices.
  nara-coerced-labor         Query US National Archives Catalog (/proxy/v3/records/search)
                             using clean WAF-safe keywords across Freedmen's Bureau
                             (RG 105), Coastwise Slave Manifests (RG 36), DC
                             Emancipation, Southern Claims, USCT, and WWII
                             forced-labor / POW records.
  ia-forced-labor            Query Internet Archive (/advancedsearch.php) for
                             convict transportation rolls, colonial indenture
                             registers, Slave Narratives, Girmit/Coolie histories,
                             South Sea Islander records, Ostarbeiter & Gulag texts.

Deterministic archival & forensic subcommands:
  decode-coerced-labor-terms Decode 75+ historical coerced-labor legal, naval,
                             plantation, convict, and archival terms across all
                             8 global systems.
  pivot-paper-trail          Paper-Trail Pivot Engine mapping minimal starting
                             clues (ship name, 1870 census, factory town, parish)
                             to deep primary proof across all 8 labor systems.
  route-forced-labor         Deep 8-system global archival router with explicit
                             VERIFIED vs. DOCUMENTED tags, Anti-Myth Firewalls
                             (incl. the "Irish Slaves" meme vs. real penal
                             transportation), and Human Dignity / Living-Privacy
                             safeguards.

Stdlib-only, cross-process fcntl 1 req/s rate limit
(/tmp/forced_labor_genealogy_ratelimit.lock), UTF-8 JSON output via --output
(or stdout if omitted).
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
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/forced_labor_genealogy_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'ForcedLaborGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


def rate_limited_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> tuple[str, dict[str, str]]:
    """Perform HTTP GET with cross-process fcntl 1 req/s rate limit and backoff."""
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
                err_body = e.read().decode('utf-8', errors='replace')[:800]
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
    """Fetch JSON over HTTP GET, verifying payload is JSON rather than an HTML shell."""
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    text, resp_headers = rate_limited_get(url, headers=hdrs, timeout=timeout)
    ctype = resp_headers.get('content-type', '').lower()
    stripped = text.lstrip()
    if (
        not stripped
        or 'html' in ctype
        or stripped.startswith('<!doctype')
        or stripped.startswith('<html')
    ):
        raise RuntimeError(
            f'Endpoint returned HTML/non-JSON instead of JSON (content-type={ctype!r}) for {url}'
        )
    return json.loads(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', str(text), flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    return re.sub(r'\s+', ' ', html_lib.unescape(cleaned)).strip()


# ---------------------------------------------------------------------------
# 1. Live HTTP 200 API: Queensland State Archives Open Data CKAN Datastore
# ---------------------------------------------------------------------------

QLD_RESOURCE_TABLES: dict[str, list[tuple[str, str, str]]] = {
    'convicts': [
        (
            'dbcfa4a6-3ec7-4264-bcee-43b21a470d34',
            'british-convict-registers-ho11-1787-to-1867',
            'British Convict Transportation Registers 1787-1867 (State Library of QLD / UK TNA HO 11, 123,890 records)',
        ),
        (
            'f79328f8-faa0-4465-8e9d-b9a65f3ab386',
            'convict-register-chronological-1824-to-1839',
            'Moreton Bay Chronological Convict Register 1824-1839 (Queensland State Archives)',
        ),
    ],
    'south-sea-islanders': [
        (
            '98047f82-0b4e-4e9e-9d3d-c7b55457229a',
            'australian-south-sea-islanders-1867-to-1948',
            'Australian South Sea Islanders 1867-1948 (Inspector of Pacific Islanders & 1906 Exemption/Deportation)',
        ),
        (
            '84afe2e2-0d1a-48f0-8d3c-2d66e8b63f14',
            'south-sea-islanders-1867-to-1908-combined',
            'South Sea Islanders 1867-1908 Combined Index (Blackbirding / Sugar Plantation Contracts)',
        ),
    ],
    'immigrants': [
        (
            '0c976207-a184-4605-b171-a65a76a2ad2e',
            'register-of-immigrants-1864-to-1878',
            'Register of Immigrants 1864-1878 (Assisted & Bounty Arrivals)',
        ),
        (
            '54d9a8e4-8b5b-41fa-86ad-b94a40d1991a',
            'register-of-immigrants-brisbane-1885-to-1917',
            'Register of Immigrants, Brisbane 1885-1917',
        ),
        (
            '4a99b544-5eb6-40c2-8a85-36a6c6b7c0f1',
            'index-to-register-of-immigrants-maryborough-1871-1915',
            'Register of Immigrants, Maryborough 1871-1915',
        ),
        (
            'c4f3efcb-5912-4436-a84a-d5734925a533',
            'immigration-1909-1932',
            'Queensland Immigrants 1909-1932',
        ),
        (
            '49a8f18e-cbe5-45e1-b55d-5c236fed39ff',
            'register-of-immigrants-and-missing-immigrants',
            'Immigrants & Missing Immigrants Cards 1920-1945',
        ),
    ],
}


def _clean_qld_record(rec: dict, slug: str, label: str, category: str) -> dict:
    cleaned: dict[str, object] = {
        'category': category,
        'dataset': slug,
        'dataset_label': label,
    }
    skip = {'_id', '_full_text', 'rank', 'Description'}
    for k, v in rec.items():
        if k in skip or v is None or v == '':
            continue
        cleaned[k] = v
    return cleaned


def cmd_qld_convicts_indenture(args: argparse.Namespace) -> dict:
    """Query Queensland State Archives Open Data CKAN Datastore for convicts, South Sea Islanders & immigrants."""
    cat = (args.category or 'all').strip().lower()
    if cat == 'all':
        selected = [
            ('convicts', QLD_RESOURCE_TABLES['convicts'][0]),
            ('convicts', QLD_RESOURCE_TABLES['convicts'][1]),
            ('south-sea-islanders', QLD_RESOURCE_TABLES['south-sea-islanders'][0]),
            ('south-sea-islanders', QLD_RESOURCE_TABLES['south-sea-islanders'][1]),
            ('immigrants', QLD_RESOURCE_TABLES['immigrants'][0]),
            ('immigrants', QLD_RESOURCE_TABLES['immigrants'][1]),
        ]
    elif cat in QLD_RESOURCE_TABLES:
        selected = [(cat, entry) for entry in QLD_RESOURCE_TABLES[cat]]
    else:
        raise ValueError(f'Unknown --category {args.category!r}')

    limit = min(max(args.limit, 1), 25)
    tables_queried: list[dict] = []
    all_records: list[dict] = []

    for table_cat, (rid, slug, label) in selected:
        params = {
            'resource_id': rid,
            'q': args.query.strip(),
            'limit': str(limit),
        }
        url = 'https://www.data.qld.gov.au/api/3/action/datastore_search?' + urllib_parse.urlencode(params)
        raw = rate_limited_get_json(url, timeout=25)
        res = raw.get('result') or {}
        recs = res.get('records') or []
        tables_queried.append({
            'category': table_cat,
            'resource_id': rid,
            'dataset': slug,
            'label': label,
            'total_matches': res.get('total', 0),
            'returned': len(recs),
            'query_url': url,
        })
        for rec in recs[:limit]:
            all_records.append(_clean_qld_record(rec, slug, label, table_cat))

    return {
        'archive': 'Queensland State Archives & State Library of Queensland Open Data CKAN (data.qld.gov.au)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': args.query.strip(),
        'category': cat,
        'tables_queried': tables_queried,
        'returned': len(all_records),
        'records': all_records,
        'research_note': (
            'British Convict Registers (HO 11, 123,890 rows) cover transportation across NSW, Van Diemen\'s Land '
            '(Tasmania), Western Australia, and Moreton Bay with ship, departure date, trial court, sentence, and '
            'aliases. South Sea Islander tables document Melanesian laborers brought under the 1863-1904 Pacific '
            'Islands Labour Trade (Blackbirding), including island of origin, vessel, and 1906 exemption/deportation notes.'
        ),
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP 200 API: Official UK Gazettes (Transportation, Pardons, Emancipation)
# ---------------------------------------------------------------------------

GAZETTE_FOCUS_CLAUSES: dict[str, str] = {
    'all': '(transportation OR transported OR pardon OR "ticket of leave" OR convict OR emancipation OR indenture OR apprentice)',
    'transportation-pardons': '(transportation OR transported OR pardon OR convict OR "Van Diemen" OR "New South Wales" OR "Botany Bay")',
    'ticket-of-leave': '("ticket of leave" OR "conditional pardon" OR "free pardon" OR "remission")',
    'emancipation-slavery': '(emancipation OR slavery OR "slave compensation" OR apprenticeship OR manumission)',
    'indenture-apprenticeship': '(indenture OR apprentice OR "bound out" OR servants)',
}


def cmd_uk_gazette_transportation(args: argparse.Namespace) -> dict:
    """Query Official London, Edinburgh & Belfast Gazettes for transportation, pardons, emancipation & indenture."""
    focus = (args.focus or 'all').strip().lower()
    if focus not in GAZETTE_FOCUS_CLAUSES:
        raise ValueError(f'Unknown --focus {args.focus!r}')

    raw_q = args.query.strip()
    effective_q = raw_q if args.raw else f'({raw_q}) AND {GAZETTE_FOCUS_CLAUSES[focus]}'

    limit = min(max(args.limit, 1), 100)
    params: dict[str, str] = {
        'text': effective_q,
        'results-page-size': str(limit),
        'results-page': str(max(args.page, 1)),
    }
    if args.start_year is not None:
        params['start-publish-date'] = f'{args.start_year}-01-01'
    if args.end_year is not None:
        params['end-publish-date'] = f'{args.end_year}-12-31'

    ed = (args.edition or 'all').strip().lower()
    url = 'https://www.thegazette.co.uk/all-notices/notice/data.json?' + urllib_parse.urlencode(params)
    if ed != 'all':
        ed_map = {'london': 'London', 'edinburgh': 'Edinburgh', 'belfast': 'Belfast'}
        if ed not in ed_map:
            raise ValueError(f'Unknown --edition {args.edition!r}')
        url += '&' + urllib_parse.urlencode({'edition': ed_map[ed]})

    raw = rate_limited_get_json(url, timeout=25)
    entries = raw.get('entry') or []
    if isinstance(entries, dict):
        entries = [entries]

    records = []
    for e in entries[:limit]:
        records.append({
            'id': e.get('id'),
            'title': e.get('title'),
            'published': e.get('published'),
            'updated': e.get('updated'),
            'snippet': strip_html(e.get('content'))[:600],
        })

    return {
        'archive': 'The Gazette (Official London, Edinburgh & Belfast Gazettes — 1665-present)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'query': effective_q,
        'focus': focus,
        'edition': ed,
        'total_found': int(raw.get('f:total', len(records))),
        'page': args.page,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: US National Archives Catalog (/proxy/v3/records/search)
# ---------------------------------------------------------------------------

NARA_COERCED_SCOPES: dict[str, dict[str, object]] = {
    'all': {
        'label': 'All US Coerced Labor, Emancipation, Freedmen & Forced-Labor Holdings',
        'keywords': '',
        'recommended_rgs': ['105', '36', '94', '15', '217', '242', '260'],
    },
    'freedmens-bureau': {
        'label': "Freedmen's Bureau & Freedman's Bank (RG 105 / M1900-M1914)",
        'keywords': 'Freedmen Bureau',
        'recommended_rgs': ['105'],
    },
    'coastwise-manifests': {
        'label': 'Coastwise Slave Manifests 1808-1860 (RG 36 Customs Service)',
        'keywords': 'slave manifest',
        'recommended_rgs': ['36'],
    },
    'dc-emancipation': {
        'label': 'District of Columbia Compensated Emancipation Petitions 1862 (RG 217)',
        'keywords': 'Emancipation',
        'recommended_rgs': ['217', '21'],
    },
    'southern-claims': {
        'label': 'Southern Claims Commission 1871-1880 (RG 217 / RG 56 / RG 233)',
        'keywords': 'Southern Claims',
        'recommended_rgs': ['217', '56', '233'],
    },
    'usct-pensions': {
        'label': 'United States Colored Troops Service & Pension Files (RG 94 / RG 15)',
        'keywords': 'Colored Troops',
        'recommended_rgs': ['94', '15'],
    },
    'wwii-forced-labor': {
        'label': 'WWII Nazi Forced Labor, Ostarbeiter, Restitution & POW Records (RG 242 / RG 260 / RG 389)',
        'keywords': 'forced labor',
        'recommended_rgs': ['242', '260', '153', '389'],
    },
}


def _sanitize_nara_keywords(text: str) -> str:
    """Strip quotes/boolean operators that can trigger NARA CloudFront WAF 403."""
    cleaned = re.sub(r'["\'();|&]+', ' ', text)
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_coerced_labor(args: argparse.Namespace) -> dict:
    """Query NARA Catalog v3 (/proxy/v3/records/search) with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    scope_info = NARA_COERCED_SCOPES.get(scope)
    if not scope_info:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    naid = (args.naid or '').strip()
    raw_q = (args.query or '').strip()
    if not raw_q and not naid:
        raw_q = str(scope_info['keywords'] or 'Freedmen Bureau')

    if args.raw:
        effective_q = raw_q
    else:
        clean_q = _sanitize_nara_keywords(raw_q)
        scope_kw = str(scope_info['keywords'] or '').strip()
        if scope_kw and scope_kw.lower() not in clean_q.lower():
            effective_q = f'{clean_q} {scope_kw}'.strip()
        else:
            effective_q = clean_q

    params: dict[str, str] = {
        'limit': str(min(max(args.limit, 1), 100)),
        'page': str(max(args.page, 1)),
    }
    if naid:
        params['naId_is'] = naid
    else:
        params['q'] = effective_q

    rg = (args.record_group or '').strip()
    if not rg and len(scope_info['recommended_rgs']) == 1:
        rg = str(scope_info['recommended_rgs'][0])
    if rg:
        params['recordGroupNumber'] = rg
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
        dig_objs = rec.get('digitalObjects') or []
        ancestors = [
            {
                'naId': a.get('naId'),
                'title': a.get('title'),
                'level': a.get('levelOfDescription'),
            }
            for a in (rec.get('ancestors') or [])
        ]
        microforms = [
            {
                'publication': m.get('microformPublicationId'),
                'note': m.get('note'),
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
            'sample_digital_objects': [
                {
                    'objectId': o.get('objectId'),
                    'filename': o.get('objectFilename'),
                    'type': o.get('objectType'),
                    'url': o.get('objectUrl'),
                }
                for o in dig_objs[:5]
            ],
        })

    return {
        'archive': 'US National Archives Catalog (/proxy/v3/records/search)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'record_group_filter': rg or None,
        'recommended_record_groups': scope_info['recommended_rgs'],
        'query': effective_q if not naid else None,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Internet Archive Coerced-Labor Books & Rolls
# ---------------------------------------------------------------------------

IA_FORCED_LABOR_TOPICS: dict[str, str] = {
    'all': (
        '(convict OR transportation OR "Old Bailey" OR indentured OR redemptioners OR '
        '"slave narratives" OR freedmen OR manumission OR girmit OR coolie OR '
        '"South Sea Islanders" OR blackbirding OR Ostarbeiter OR Zwangsarbeiter OR '
        'Gulag OR serfdom OR katorga)'
    ),
    'convict-rolls': (
        '(convict OR transportation OR "Old Bailey" OR Newgate OR "Van Diemen" OR '
        '"Botany Bay" OR hulks OR "Quarter Sessions" OR Coldham)'
    ),
    'indentured-redemptioners': (
        '(indentured OR "indentured servants" OR redemptioners OR "Bristol" OR '
        '"Foreign Plantations" OR "Strassburger" OR apprentices OR "Jacobite")'
    ),
    'slave-narratives': (
        '("slave narratives" OR freedmen OR manumission OR abolition OR "WPA" OR '
        '"Slave Schedule" OR emancipation OR "Freedmen\'s Bureau")'
    ),
    'girmit-coolie': (
        '(girmit OR coolie OR "indentured" OR "India Office" OR emigration OR '
        'Mauritius OR Fiji OR Trinidad OR Guyana OR Suriname)'
    ),
    'blackbirding': (
        '("South Sea Islanders" OR Kanaka OR blackbirding OR Polynesian OR '
        'Queensland OR "New Hebrides" OR "Solomon Islands")'
    ),
    'wwii-forced-labor': (
        '(Ostarbeiter OR Zwangsarbeiter OR "forced labor" OR "slave labor" OR '
        'Arolsen OR "displaced persons" OR "Fremdarbeiter")'
    ),
    'serfdom-gulag': (
        '(serfdom OR krepostnye OR "revision list" OR Gulag OR katorga OR '
        '"special settlers" OR Siberia OR "Solovki" OR "Memorial")'
    ),
}


def cmd_ia_forced_labor(args: argparse.Namespace) -> dict:
    """Query Internet Archive advancedsearch.php for coerced-labor books, rolls & directories."""
    topic = (args.topic or 'all').strip().lower()
    if topic not in IA_FORCED_LABOR_TOPICS:
        raise ValueError(f'Unknown --topic {args.topic!r}')

    parts = ['mediatype:texts', f'({args.query.strip()})']
    if not args.raw:
        parts.append(IA_FORCED_LABOR_TOPICS[topic])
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
        'archive': 'Internet Archive Coerced-Labor Texts, Rolls & Historical Records',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'solr_query': full_q,
        'topic': topic,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# ---------------------------------------------------------------------------
# 5. Deterministic Glossary: 75+ Coerced-Labor Legal & Archival Terms
# ---------------------------------------------------------------------------

COERCED_LABOR_GLOSSARY: list[dict[str, str]] = [
    # --- Chattel Slavery ---
    {
        'term': 'Coastwise Manifest',
        'system': 'chattel-slavery',
        'meaning': (
            'US Customs manifest required under the Act Prohibiting Importation of Slaves (effective 1808, '
            'enforced 1808-1860, NARA RG 36) for any ship transporting enslaved persons by sea between US ports '
            '(e.g., Norfolk/Baltimore/Charleston to New Orleans/Mobile/Savannah).'
        ),
        'genealogical_goldmine': (
            'Unlike 1850/1860 Slave Schedules, Coastwise Manifests list EVERY enslaved person by GIVEN NAME '
            '(sometimes surname), age, sex, complexion, exact height in feet/inches, shipper name, and consignee/buyer!'
        ),
    },
    {
        'term': 'Manumission',
        'system': 'chattel-slavery',
        'meaning': (
            'Formal legal act by an enslaver freeing an enslaved person—recorded in county deed books, probate wills, '
            'special legislative acts, or state/territorial court petitions (and sometimes Quaker monthly meeting minutes).'
        ),
        'genealogical_goldmine': (
            'Often states exact age, parentage, family relationships (e.g., freeing a mother and named children), '
            'physical description, and post-freedom residence or surname.'
        ),
    },
    {
        'term': 'Chattel Mortgage',
        'system': 'chattel-slavery',
        'meaning': (
            'A county deed-book or court-recorded loan security agreement in which an enslaver pledged named enslaved '
            'people as collateral for debt.'
        ),
        'genealogical_goldmine': (
            'Surfaces in FamilySearch Full-Text Search of unindexed county deed books; names individuals and often '
            'groups mothers with children or husbands/wives years before 1870.'
        ),
    },
    {
        'term': 'Dower Division',
        'system': 'chattel-slavery',
        'meaning': (
            'Court-ordered partition of a deceased enslaver\'s estate allocating a widow\'s one-third life-interest '
            'share ("dower") and dividing remaining property among named heirs.'
        ),
        'genealogical_goldmine': (
            'Explicitly pairs enslaved people by name/valuation with the specific inheriting son, daughter, or '
            'son-in-law—allowing you to trace an enslaved family across marriage/surname changes of the enslaving family.'
        ),
    },
    {
        'term': 'Slave Schedule (1850 & 1860 US Federal Census)',
        'system': 'chattel-slavery',
        'meaning': (
            'Separate federal census schedules (Schedule 2) enumerating enslaved populations under the enslaver\'s '
            'name by age, sex, and color—almost NEVER listing given names (except occasionally for centenarians or '
            'rare enumerator exceptions).'
        ),
        'genealogical_goldmine': (
            'Use strictly for age-sex-count consistency checking and geographic proximity; NEVER treat an 1850/1860 '
            'tick mark alone as identity proof without corroborating probate, deed, or Freedmen\'s Bureau records.'
        ),
    },
    {
        'term': 'Cohabitation Register',
        'system': 'chattel-slavery',
        'meaning': (
            'County or Freedmen\'s Bureau registers (1865-1869, notably VA, NC, KY, TN, MS) recording marriages '
            'of formerly enslaved couples whose earlier slave marriages had lacked legal standing.'
        ),
        'genealogical_goldmine': (
            'Frequently records years cohabited (dating pre-emancipation unions!), children\'s names/ages, birthplaces, '
            'and former enslavers\' names.'
        ),
    },
    {
        'term': 'Freedmen\'s Bureau Labor Contract',
        'system': 'chattel-slavery',
        'meaning': (
            'Written post-emancipation work agreements (1865-1868, NARA RG 105) supervised by Bureau agents between '
            'freedpeople and planters to replace coerced unpaid labor with regulated wages or crop shares.'
        ),
        'genealogical_goldmine': (
            'Groups whole freed families together on a named plantation—often linking 1865-68 individuals straight '
            'back to the planter who enslaved them before 1865.'
        ),
    },
    {
        'term': 'Freedman\'s Bank Signature Card / Ledger',
        'system': 'chattel-slavery',
        'meaning': (
            'Account-opening identification ledgers (1865-1874) of the Freedman\'s Savings and Trust Company across '
            '37 branches (480,000+ depositors and family members).'
        ),
        'genealogical_goldmine': (
            'One of the richest genealogy records in US history: captures birthplace, residence, age, complexion, '
            'former enslaver, plantation, parents, siblings, spouse, children, and USCT regiment.'
        ),
    },
    {
        'term': 'Contraband of War',
        'system': 'chattel-slavery',
        'meaning': (
            'Civil War Union legal designation (starting May 1861 at Fort Monroe, VA) for enslaved people who escaped '
            'to Union lines, leading to Contraband Camp registers, ration rolls, and USCT enlistment.'
        ),
        'genealogical_goldmine': (
            'Contraband camp registers (Fort Monroe, Corinth, Memphis, DC, Port Royal) often record former enslaver, '
            'origin county, family group, age, and date of self-emancipation.'
        ),
    },
    {
        'term': 'Free Negro Register',
        'system': 'chattel-slavery',
        'meaning': (
            'County court registration books (especially VA, MD, DE, OH, IN) requiring free people of color to '
            'register certificates of freedom with physical descriptions and renewal numbers.'
        ),
        'genealogical_goldmine': (
            'Documents parentage (e.g., "born free of [mother]"), manumission deed dates, height, scars, complexion, '
            'and witnesses before 1865.'
        ),
    },
    {
        'term': 'Carta de Alforria (Carta de Liberdade)',
        'system': 'chattel-slavery',
        'meaning': (
            'Portuguese/Brazilian (and Spanish *Carta de Libertad*) notarial deed granting freedom—either gratuitous, '
            'conditional (upon the enslaver\'s death), or paid (*onerosa* / self-purchase).'
        ),
        'genealogical_goldmine': (
            'Recorded in local *cartório* *Livros de Notas*; names the freed person, African *nação* or *crioulo* '
            'origin, mother, children, and payment terms.'
        ),
    },
    {
        'term': 'Forro / Liberto',
        'system': 'chattel-slavery',
        'meaning': (
            'Ibero-American / Luso-Brazilian status terms for a formerly enslaved person who had been manumitted '
            '(*forro* / *liberto*, distinct from *ingênuo* born free).'
        ),
        'genealogical_goldmine': (
            'Appearance in parish *batismos/óbitos* or post-1888 civil records signals an immediate search of '
            'local *Cartório* *Cartas de Alforria* and the former enslaver\'s *inventário*.'
        ),
    },
    {
        'term': 'Coartação (Coartado)',
        'system': 'chattel-slavery',
        'meaning': (
            'Iberian/Cuban/Brazilian legal mechanism allowing an enslaved person to fix an agreed purchase price '
            'and pay for their freedom in installments.'
        ),
        'genealogical_goldmine': (
            'Generates multi-year notarial receipts, *ações de liberdade* (freedom suits), and probate annotations '
            'documenting kin and social networks.'
        ),
    },
    {
        'term': 'Inventário (Brazilian Probate Inventory)',
        'system': 'chattel-slavery',
        'meaning': (
            'Court probate inventory of a deceased Brazilian estate—often surviving intact in local judicial archives '
            'despite the 1890 Ministry of Finance tax-ledger destruction.'
        ),
        'genealogical_goldmine': (
            'Lists enslaved individuals by name, age, valuation, family ties, and sometimes attaches copies of '
            '1872/1887 *Matrículas de Escravos* showing parentage.'
        ),
    },
    {
        'term': 'Matrícula de Escravos (1872 & 1887 Brazil)',
        'system': 'chattel-slavery',
        'meaning': (
            'National Brazilian slave registration schedules mandated after the 1871 *Lei do Ventre Livre* and 1885 '
            '*Lei dos Sexagenários*; duplicates survive inside probate *inventários* and property deeds.'
        ),
        'genealogical_goldmine': (
            'Captures full registration number, name, color, age, marital status, *filiação* (parents!), occupation, '
            'and municipality.'
        ),
    },
    {
        'term': 'Emancipatieregister (Suriname & Dutch Caribbean 1863)',
        'system': 'chattel-slavery',
        'meaning': (
            'Official 1 July 1863 emancipation ledgers (Nationaal Archief / OpenArchieven.nl) recording the legal '
            'surname assigned to every newly emancipated person in Suriname and the Dutch Antilles.'
        ),
        'genealogical_goldmine': (
            'Explicitly links the enslaved single name, birth year, mother, and plantation directly to the post-1863 '
            'family surname.'
        ),
    },
    {
        'term': 'T 71 Slave Registers (British Caribbean 1813-1834)',
        'system': 'chattel-slavery',
        'meaning': (
            'Triennial UK National Archives registers (`T 71`) compiled across British colonies between abolition of '
            'the trade (1807) and emancipation (1834), cross-linked to UCL *Legacies of British Slavery*.'
        ),
        'genealogical_goldmine': (
            'Lists every enslaved person by name, age, color, occupation, birthplace (African vs. Creole), and '
            'mother\'s name, tracking births, deaths, and sales every 3 years.'
        ),
    },
    {
        'term': 'Registres d\'Individualité (French Colonies 1848)',
        'system': 'chattel-slavery',
        'meaning': (
            '1848 emancipation registers held at ANOM (Guadeloupe, Martinique, Réunion, French Guiana) assigning '
            'official legal surnames (*noms patronymiques*) to newly freed citizens.'
        ),
        'genealogical_goldmine': (
            'Links newly created surname + first names back to former enslaved single names, ages, origins, and '
            'maternal family groups.'
        ),
    },

    # --- British Convict Transportation (Colonial America & Australia) ---
    {
        'term': 'Ticket of Leave',
        'system': 'convict-australia',
        'meaning': (
            'Revocable early-liberty pass issued to well-behaved convicts in NSW, Van Diemen\'s Land, and WA after '
            'serving a qualifying fraction of sentence, allowing them to work for wages within a specified police district.'
        ),
        'genealogical_goldmine': (
            'Printed in colonial Government Gazettes and registered with exact ship, arrival year, native place, '
            'district of residence, and subsequent permission-to-marry applications.'
        ),
    },
    {
        'term': 'Conditional Pardon',
        'system': 'convict-australia',
        'meaning': (
            'Pardon restoring full civil freedom within the Australian colonies (or anywhere outside Great Britain/Ireland) '
            'on the strict condition that the recipient never return to the United Kingdom.'
        ),
        'genealogical_goldmine': (
            'Preserved in UK TNA `HO 10` / `HO 11` and colonial Secretary registers with full physical description, '
            'trial details, and colonial residence.'
        ),
    },
    {
        'term': 'Absolute Pardon (Free Pardon)',
        'system': 'convict-australia',
        'meaning': (
            'Unconditional royal pardon restoring full rights everywhere, permitting return to Britain or Ireland.'
        ),
        'genealogical_goldmine': (
            'Often cross-referenced in *The Gazette* (London/Edinburgh/Belfast), UK Home Office petitions (`HO 17`/`HO 18`), '
            'and colonial dispatches.'
        ),
    },
    {
        'term': 'Certificate of Freedom',
        'system': 'convict-australia',
        'meaning': (
            'Official document issued upon completion of a fixed transportation sentence (typically 7 or 14 years; '
            'life-sentence convicts needed a pardon instead).'
        ),
        'genealogical_goldmine': (
            'Carries the convict\'s ship, arrival year, native parish/county, trade, birth year, height, complexion, '
            'hair/eyes, and scars/tattoos.'
        ),
    },
    {
        'term': 'Convict Indent (Transportation Indent)',
        'system': 'convict-australia',
        'meaning': (
            'Master shipping ledger created upon embarkation/arrival in Australia listing every convict on a transport '
            'vessel (surviving in NSW State Archives, Libraries Tasmania `CON 14`/`CON 15`, and WA).'
        ),
        'genealogical_goldmine': (
            'The single richest Australian convict sheet: often records native parish/town, parents\' and siblings\' '
            'names ("father John at Leeds; brother Thomas transported earlier"), marital status, children, religion, '
            'literacy, height, and detailed tattoo inscriptions!'
        ),
    },
    {
        'term': 'Conduct Register',
        'system': 'convict-australia',
        'meaning': (
            'Detailed colonial administrative ledger (especially Tasmania `CON 31`, `CON 32`, `CON 33`—free digitized '
            'at Libraries Tasmania!) tracking a convict\'s offenses, punishments, masters, passes, and pardons over decades.'
        ),
        'genealogical_goldmine': (
            'Often transcribes the convict\'s own arrival interrogation ("statement of offence" and family back home), '
            'dates of Ticket of Leave, marriage permissions, and death.'
        ),
    },
    {
        'term': 'Hulk (Prison Hulk)',
        'system': 'convict-australia',
        'meaning': (
            'Decommissioned Royal Navy warships moored at Woolwich, Portsmouth, Chatham, Plymouth, Bermuda, and Gibraltar '
            'used as floating prisons (1776-1857) for convicts awaiting transportation (UK TNA `HO 8` / `HO 9`).'
        ),
        'genealogical_goldmine': (
            'Bridge between local county Quarter Sessions/Assizes and the Australian transport ship; records deaths '
            'on the hulks for convicts who never actually sailed!'
        ),
    },
    {
        'term': 'Assignment System',
        'system': 'convict-australia',
        'meaning': (
            'Pre-1840 NSW and Van Diemen\'s Land labor system assigning transported convicts to private settlers/employers '
            'as unpaid bound laborers in exchange for food, clothing, and shelter.'
        ),
        'genealogical_goldmine': (
            'Tracked in annual Convict Musters (`HO 10`), Assignment Books, and colonial newspapers (including '
            'runaway notices naming physical marks and native place).'
        ),
    },
    {
        'term': 'Probation System',
        'system': 'convict-australia',
        'meaning': (
            'Post-1840 Tasmanian penal system replacing private assignment with staged government labor gangs, '
            'probation stations, pass-holder hiring depots, and Ticket of Leave.'
        ),
        'genealogical_goldmine': (
            'Generated Tasmania\'s massive `CON 33` Conduct Registers and Hiring Depot rolls with precise locations and dates.'
        ),
    },
    {
        'term': 'Convict Muster',
        'system': 'convict-australia',
        'meaning': (
            'Periodic colony-wide headcount (`HO 10`, e.g., 1806, 1811, 1814, 1822, 1825, 1828 NSW Census & Muster) '
            'accounting for every convict, emancipist, and free settler.'
        ),
        'genealogical_goldmine': (
            'Reveals marital unions, children born in the colony, master\'s name, district, and current legal status '
            '(GS = Government Service, TL = Ticket of Leave, FS = Free by Servitude).'
        ),
    },
    {
        'term': 'Transport (Convict Transport / "His Majesty\'s Seven-Year Passenger")',
        'system': 'convict-america',
        'meaning': (
            'Person sentenced under English, Scottish, or Irish law—especially the **Transportation Act of 1718** '
            '(4 Geo. 1 c. 11)—to 7 or 14 years (or life if reprieved from hanging) forced labor in the American/Caribbean '
            'colonies (~50,000+ sent 1615-1775, halting only with the American Revolution).'
        ),
        'genealogical_goldmine': (
            'Tracked via **Old Bailey Proceedings**, Middlesex/Home Circuit Assizes, Treasury Money Books (`T 53` '
            'contract lists!), Coldham\'s *Bonded Passengers to America*, and MD/VA county court importations & runaway ads.'
        ),
    },
    {
        'term': 'Quarter Sessions & Assizes',
        'system': 'convict-america',
        'meaning': (
            'British and Irish criminal trial courts: county Quarter Sessions (petty/grand larceny, 7-year sentences) '
            'and circuit Assizes / Old Bailey (capital felonies often commuted to 14 years or life transportation).'
        ),
        'genealogical_goldmine': (
            'Trial indictments, gaol calendars, and Home Office Criminal Petitions (`HO 17`/`HO 18`/`HO 47`) preserve '
            'origin parish, age, occupation, and character letters from parents or spouses.'
        ),
    },
    {
        'term': 'Gaol Delivery',
        'system': 'convict-america',
        'meaning': (
            'Royal commission empowering Assize judges to clear a county gaol by trying all prisoners; Newgate '
            'Prisoners\' Calendars and London/Middlesex Gaol Delivery rolls list pre-transport inmates.'
        ),
        'genealogical_goldmine': (
            'Confirms exact parish of arrest, aliases, co-defendants, and whether a prisoner was executed, reprieved, '
            'or shipped.'
        ),
    },
    {
        'term': 'Colonial Conviction (Secondary Transportation)',
        'system': 'convict-australia',
        'meaning': (
            'Additional sentence imposed inside Australia for offenses committed after arrival, resulting in transfer '
            'to ultra-harsh penal stations (Norfolk Island, Port Arthur, Macquarie Harbour, Moreton Bay).'
        ),
        'genealogical_goldmine': (
            'Explains sudden disappearances from NSW into Moreton Bay (QLD CKAN `convicts`) or Tasmania/Norfolk Island rolls.'
        ),
    },

    # --- Colonial Indenture, Redemptioners & 17th/18th-c. Penal Transports ---
    {
        'term': 'Indenture (Indentured Servant)',
        'system': 'colonial-indenture-pows',
        'meaning': (
            'Time-limited, transferable legal labor contract (typically 4–7 years, or to age 21/18 for minors) in which '
            'an individual bound themselves (or was bound by court/parish) to pay passage to America or the Caribbean.'
        ),
        'genealogical_goldmine': (
            'English departure registers (*Bristol Servants to Foreign Plantations* 1654–1686, London/Middlesex/Liverpool '
            'rolls) name exact English/Welsh/Irish home parish, father\'s name/trade, age, and ship.'
        ),
    },
    {
        'term': 'Redemptioner',
        'system': 'colonial-indenture-pows',
        'meaning': (
            '18th/early-19th-century Continental European (primarily German/Swiss/Alsatian Palatine) migrant who '
            'embarked on credit and had ~14 days after arrival (usually in Philadelphia or Baltimore) to "redeem" the '
            'passage debt—or have their labor auctioned for 3–7 years to pay the ship captain.'
        ),
        'genealogical_goldmine': (
            'Search Philadelphia Mayor\'s Indenture Books (1771–1773, 1745–1746), Pennsylvania German Society lists, '
            'Strassburger-Hinke *Pennsylvania German Pioneers*, and ship captains\' account books.'
        ),
    },
    {
        'term': 'Free-Willer',
        'system': 'colonial-indenture-pows',
        'meaning': (
            '17th/18th-century term for an emigrant who voluntarily signed an indenture before leaving Europe (as opposed '
            'to a convict transport, kidnapped victim/"spirited", or post-arrival redemptioner).'
        ),
        'genealogical_goldmine': (
            'Normally appears in port-of-departure magistrates\' indenture books (Bristol, London, Liverpool) rather than '
            'court transportation calendars.'
        ),
    },
    {
        'term': 'Headright',
        'system': 'colonial-indenture-pows',
        'meaning': (
            'Colonial land-grant system (notably Virginia & Maryland, 1618–1700s) awarding 50 acres of land to whoever '
            'paid the passage of an immigrant—including indentured servants, convicts, and enslaved Africans.'
        ),
        'genealogical_goldmine': (
            'Virginia Patent Books (Nugent\'s *Cavaliers and Pioneers*) list thousands of named servants transported '
            'by a named planter/merchant when no ship passenger list survives!'
        ),
    },
    {
        'term': 'Freedom Dues',
        'system': 'colonial-indenture-pows',
        'meaning': (
            'Statutory or contractual end-of-term payment owed to an indentured servant upon completing their term '
            '(typically clothing, grain/corn, tools, or small cash/land).'
        ),
        'genealogical_goldmine': (
            'Disputes over unpaid freedom dues or "judging of servant\'s age" generate colonial county court order-book '
            'entries establishing exact arrival year and age!'
        ),
    },
    {
        'term': 'Runaway Servant Notice',
        'system': 'colonial-indenture-pows',
        'meaning': (
            '18th-century colonial newspaper advertisement (*Pennsylvania Gazette*, *Maryland Gazette*, *Virginia Gazette*) '
            'offering a reward for an escaped indentured servant, convict transport, or enslaved person.'
        ),
        'genealogical_goldmine': (
            'Provides extraordinary personal details unavailable anywhere else: Irish/Scottish/German dialect accent, '
            'trade, scars, clothing, ship of arrival, and suspected destination.'
        ),
    },
    {
        'term': 'Neuländer (Soul-Driver)',
        'system': 'colonial-indenture-pows',
        'meaning': (
            '18th-century recruiter (*Neuländer* in German Rhine states; "soul-driver" in English colonies) paid '
            'commissions to recruit German/Swiss migrants onto Rotterdam/Philadelphia redemptioner ships or march '
            'unsold servants inland to farms.'
        ),
        'genealogical_goldmine': (
            'German village emigration records and *Mannumission* (emigration-tax release) books in Baden, Württemberg, '
            'and the Palatinate often name the agent or ship.'
        ),
    },
    {
        'term': 'Pauper Apprentice',
        'system': 'colonial-indenture-pows',
        'meaning': (
            'Orphaned or parish-poor child bound out by English Poor Law Overseers (or US county overseers of the poor) '
            'until age 21/24 (boys) or 18/21 (girls)—and occasionally shipped to the colonies or Australia.'
        ),
        'genealogical_goldmine': (
            'English parish chest *Apprenticeship Indentures* and US County Court Order Books name the child\'s exact '
            'parents (or "bastardy" settlement examination) and master.'
        ),
    },
    {
        'term': 'Covenanter / Cromwellian / Jacobite Penal Transport',
        'system': 'colonial-indenture-pows',
        'meaning': (
            '17th/18th-century Scottish, Irish, and English prisoners of war or political/religious dissenters '
            'forcibly transported for fixed terms or penal servitude (e.g., 1650 Dunbar & 1651 Worcester Scottish POWs '
            'sent to New England/Barbados/VA; 1650s Cromwellian Irish transports to Barbados/Montserrat; 1685 Monmouth '
            '& Covenanter transports; 1715 & 1745 Jacobite transports).'
        ),
        'genealogical_goldmine': (
            'Surviving rolls include *Suffolk Deeds* (Massachusetts Bay ironworks/lumber Dunbar POWs), UK TNA State '
            'Papers (`SP`), *Prisoners of the \'45*, and Barbados St. Michael/Christ Church parish registers. '
            'CRITICAL: Real historical penal/indentured servitude—NOT hereditary racialized chattel slavery.'
        ),
    },
    {
        'term': 'Servants to Foreign Plantations (Bristol 1654-1686)',
        'system': 'colonial-indenture-pows',
        'meaning': (
            'Earliest surviving systematic British emigrant departure registers (~10,000+ servants), mandated by '
            'Bristol\'s City Council in 1654 to prevent kidnapping ("spiriting") of children and adults.'
        ),
        'genealogical_goldmine': (
            'Records servant\'s name, home village/county (across England, Wales & Ireland), destination colony '
            '(VA, MD, Barbados, Nevis, Jamaica), master, and term.'
        ),
    },

    # --- Asian Indentured Labor (Girmitiya, Coolie, Javanese, Japanese) ---
    {
        'term': 'Girmit / Girmitiya',
        'system': 'asian-indenture',
        'meaning': (
            'Vernacular rendering of "Agreement"—the 5-year British Indian indenture contract (1834–1920) under which '
            '~1.2+ million Indian laborers (*Girmitiyas*) were transported to Mauritius, Fiji, Trinidad, Guyana, '
            'Suriname, Natal (South Africa), and Jamaica.'
        ),
        'genealogical_goldmine': (
            'Generates **Emigration Passes** (e.g., 60,965 digitized Fiji passes at NLA; 34,000+ Suriname contracts at '
            'Nationaal Archief) listing father\'s name, caste/religion, district, tehsil, village, ship, and scars!'
        ),
    },
    {
        'term': 'Kala Pani ("Black Water")',
        'system': 'asian-indenture',
        'meaning': (
            'Historical South Asian cultural term for crossing the ocean under indenture, associated with ritual '
            'loss of caste status and permanent/long-term separation from ancestral villages in UP, Bihar, and Madras.'
        ),
        'genealogical_goldmine': (
            'Explains why *jahajibhai* ("ship-brothers") forged lifelong fictive-kin networks in the colonies and why '
            'caste/sub-caste labels sometimes shifted on arrival.'
        ),
    },
    {
        'term': 'Emigration Pass (Indian Indenture)',
        'system': 'asian-indenture',
        'meaning': (
            'Official numbered contract pass issued at Calcutta, Madras, or Bombay depots prior to embarkation for '
            'British, Dutch, or French plantation colonies.'
        ),
        'genealogical_goldmine': (
            'The ultimate bridge back to India: records Depot Register No., Pass No., Name, Father\'s Name, Age, Sex, '
            'Caste, Zillah (District), Pargana/Thana, Village, Next of Kin, Height, and Distinguishing Marks.'
        ),
    },
    {
        'term': 'Protector of Emigrants',
        'system': 'asian-indenture',
        'meaning': (
            'Colonial/British Indian official appointed at Calcutta, Madras, and destination ports (e.g., Port Louis, '
            'Suva, Georgetown, Durban, Paramaribo) to inspect contracts, estates, mortality, and repatriation claims.'
        ),
        'genealogical_goldmine': (
            'Annual Protector reports (India Office Records `IOR/V` and colonial Blue Books) track ship voyages, '
            'mortality, estate transfers, and return-ship passenger lists.'
        ),
    },
    {
        'term': 'Kangani / Maistry',
        'system': 'asian-indenture',
        'meaning': (
            'Recruiter-foreman systems (Tamil *Kangani* in Ceylon/Malaya; Telugu/Tamil *Maistry* in Burma) that replaced '
            'formal Crown indenture with debt-bound gang recruitment from the 1880s–1930s.'
        ),
        'genealogical_goldmine': (
            'Unlike Crown *Girmit* Emigration Passes, *Kangani* migrants rarely have centralized passes—trace through '
            'Malayan/Ceylon estate check-rolls, remittances, and village origin networks in Tamil Nadu/Andhra.'
        ),
    },
    {
        'term': 'Sardar (Sirdar)',
        'system': 'asian-indenture',
        'meaning': (
            'Overseer or gang-leader among Indian indentured laborers on Caribbean, Mauritian, or Fijian plantations '
            '(and recruitment *arkati* sub-agents in India).'
        ),
        'genealogical_goldmine': (
            'Sardars frequently appear in Protector of Emigrants complaint files, plantation paylists, and Fiji/Trinidad '
            'marriage witnesses.'
        ),
    },
    {
        'term': 'Coolie (Archival Contract Labor Term)',
        'system': 'asian-indenture',
        'meaning': (
            'Historical 19th-century colonial bureaucratic term (now recognized as derogatory; preserve strictly when '
            'searching historical catalog titles) for indentured Chinese (~250,000+ sent to Cuba, Peru, British Guiana, '
            'Transvaal) and Indian contract laborers.'
        ),
        'genealogical_goldmine': (
            'Cuba\'s *Registro de Asiáticos* & 1874 *Chinese Commission* testimonies, Peru\'s *Archivo General de la '
            'Nación* contracts, and British Guiana arrival registers preserve Chinese village/district names and ages.'
        ),
    },
    {
        'term': 'Contract-Expiree (Time-Expired)',
        'system': 'asian-indenture',
        'meaning': (
            'Laborer who completed their initial 5-year *girmit* (or 10-year residency for return passage) and either '
            're-indentured, settled as a small farmer (*free Indian* / *kulie*), or boarded a return ship to India.'
        ),
        'genealogical_goldmine': (
            'Triggers colonial land-commutation grants (especially in Trinidad & Guyana instead of return passage!), '
            'naturalizations, and colonial BDM registrations.'
        ),
    },

    # --- Pacific / Melanesian Blackbirding ---
    {
        'term': 'Blackbirding',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Coerced, deceptive, or kidnapped recruitment (1863–1904) of ~62,000+ Melanesian & Pacific Islanders—chiefly '
            'from New Hebrides (Vanuatu), Solomon Islands, Loyalty Islands, and PNG—for Queensland and Fiji sugar plantations.'
        ),
        'genealogical_goldmine': (
            'Tracked in Queensland State Archives **Inspector of Pacific Islanders** registers (`qld-convicts-indenture '
            '--category south-sea-islanders`), vessel logbooks, and 1885 Royal Commission testimonies.'
        ),
    },
    {
        'term': 'Inspector of Pacific Islanders',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Queensland colonial official created under the *Polynesian Labourers Act 1868* / *Pacific Island Labourers '
            'Act 1880* to register arrivals, wage contracts, bank savings, deaths, and employer transfers.'
        ),
        'genealogical_goldmine': (
            'Registers record Islander name (often anglicized or phoneticized), home island/passage, ship, employer '
            'plantation (Mackay, Bundaberg, Maryborough, Townsville), wage account, and date of death or deportation.'
        ),
    },
    {
        'term': 'Ticket-Holder (Exemption Certificate, Qld)',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Rare exemption granted to a small minority of South Sea Islanders under the *Pacific Island Labourers Act '
            '1901* (e.g., arrived before Sept 1879, married outside the group, or owned freehold land) allowing them to '
            'avoid mass deportation in 1906–1908.'
        ),
        'genealogical_goldmine': (
            'Exemption applications (`QSA` & `NAA`) preserve detailed family trees, arrival ship, marriage history, '
            'and decades of Queensland employment.'
        ),
    },
    {
        'term': 'Time-Expired Islander',
        'system': 'pacific-blackbirding',
        'meaning': (
            'South Sea Islander who had completed an initial 3-year sugar contract and re-engaged in Queensland '
            'rather than returning immediately—becoming eligible for broader rural employment before 1901 restrictions.'
        ),
        'genealogical_goldmine': (
            'Re-engagement registers often link an Islander across multiple ships and employers, refining island of origin.'
        ),
    },
    {
        'term': 'Deportation Order (Pacific Island Labourers Act 1901)',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Federal Australian White Australia policy legislation ordering the expulsion of most South Sea Islanders '
            'between 1904 and 1908 (~7,000+ deported, often to unfamiliar islands).'
        ),
        'genealogical_goldmine': (
            'Deportation passenger lists (`NAA` & `QSA`) capture returnees\' Queensland bank balances, island destination, '
            'and family dependents—bridging Queensland families to Vanuatu and the Solomon Islands.'
        ),
    },
    {
        'term': 'Recruiting License & Government Agent Log',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Colonial license issued to a schooner/brigantine captain accompanied by an official Government Agent whose '
            'journal recorded every island landing, trade payment, and Islander embarked.'
        ),
        'genealogical_goldmine': (
            'Government Agent journals at QSA (`COL/A` / `IPI`) pinpoint the EXACT anchorage/bay in Malaita, Tanna, '
            'Epi, or Ambrym where an ancestor boarded.'
        ),
    },
    {
        'term': 'Walkabout / Desertion Return',
        'system': 'pacific-blackbirding',
        'meaning': (
            'Police or Inspector notice reporting an Islander who left a plantation prior to contract expiry.'
        ),
        'genealogical_goldmine': (
            'Published in Queensland Police Gazettes with physical description, companions, home island, and employer.'
        ),
    },

    # --- WWII Nazi Forced Labor ---
    {
        'term': 'Ostarbeiter ("Eastern Worker")',
        'system': 'wwii-forced-labor',
        'meaning': (
            'Nazi racialized forced-labor classification (1942–1945) for ~3–5+ million civilians deported from Nazi-occupied '
            'Soviet territories (Ukraine, Belarus, Russia) to work in German factories, mines, farms, and camps, forced '
            'to wear an *OST* badge.'
        ),
        'genealogical_goldmine': (
            'Extensive survival in **Arolsen Archives** (*Ausländerkartei*, *Krankenkassenkarten*, DP CM/1 files) and '
            'Soviet post-war *filtration files* (in regional Ukrainian SBU / Russian / Belarusian archives) naming exact '
            'village, parents, birth date, and German employer!'
        ),
    },
    {
        'term': 'Zwangsarbeiter / Fremdarbeiter',
        'system': 'wwii-forced-labor',
        'meaning': (
            'German archival terms for WWII forced laborers (~13 million non-German civilians and POWs across the Reich: '
            'Poles wearing *P*, French/Dutch/Belgian *Zivilarbeiter*, Italians *IMI*, and *Ostarbeiter*).'
        ),
        'genealogical_goldmine': (
            'Tracked across municipal *Ausländerpolizei* registers, company personnel files, sickness funds, and '
            'post-1945 Allied IRO/DP records at Arolsen Archives.'
        ),
    },
    {
        'term': 'Ausländerkarte (Foreigner Registration Card)',
        'system': 'wwii-forced-labor',
        'meaning': (
            'German wartime police/municipal registration card filled out for every foreign forced laborer residing in '
            'a German town, factory barrack, or farm.'
        ),
        'genealogical_goldmine': (
            'Often carries a **passport-style photograph**, fingerprints, exact home village, father\'s and mother\'s '
            'names, employer firm, and arrival/transfer dates (digitized at Arolsen Archives!).'
        ),
    },
    {
        'term': 'Krankenkassenkarte (Sickness Insurance Card)',
        'system': 'wwii-forced-labor',
        'meaning': (
            'German *Allgemeine Ortskrankenkasse* (AOK) or factory health-insurance ledger card created for forced '
            'laborers so employers could track deductions and hospital admissions.'
        ),
        'genealogical_goldmine': (
            'Frequently survives when municipal police cards burned—recording birth date, birthplace, employer, and '
            'dates of work or hospitalization.'
        ),
    },
    {
        'term': 'Arbeitserziehungslager (AEL — Labor Education Camp)',
        'system': 'wwii-forced-labor',
        'meaning': (
            'Gestapo-run punishment camps across Germany for forced laborers accused of slowing work, escaping, or '
            'breaking Nazi decrees—often fatal or feeding straight into concentration camps.'
        ),
        'genealogical_goldmine': (
            'Arolsen Archives *Haftstättenverzeichnis* and AEL admission lists link an arrested worker from a civilian '
            'factory to Gestapo/KL transport records.'
        ),
    },
    {
        'term': 'Kriegsgefangener (POW / Stalag / Oflag / IMI)',
        'system': 'wwii-forced-labor',
        'meaning': (
            'Prisoner of war held by Germany—including ~5.7M Soviet POWs (excluded from Geneva protections), Polish POWs '
            'later converted to *Zivilarbeiter*, and ~600k+ Italian Military Internees (*IMI*) forced into labor after Sept 1943.'
        ),
        'genealogical_goldmine': (
            'German Wehrmacht *WASt* (now **Bundesarchiv Abteilung PA** in Berlin), *OBD Memorial* (captured Soviet '
            '*Personalkarte I* green/white cards with mother\'s maiden name!), and ICRC Geneva archives.'
        ),
    },
    {
        'term': 'EVZ Compensation File (Stiftung "Erinnerung, Verantwortung und Zukunft")',
        'system': 'wwii-forced-labor',
        'meaning': (
            '2000–2007 German Foundation compensation program paying ~1.66 million surviving Nazi slave and forced '
            'laborers through partner organizations (IOM, JCC, national foundations in Poland, Ukraine, Russia, Belarus, Czechia).'
        ),
        'genealogical_goldmine': (
            'Application dossiers contain sworn autobiographical timelines and archived factory proofs (governed by '
            'strict living-privacy & next-of-kin access rules).'
        ),
    },

    # --- Imperial Russian Serfdom & Soviet Gulag / Special Settlers ---
    {
        'term': 'Krepostnoy (Serf)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Unfree peasant bound to a noble landowner\'s estate (*pomeshchichiy*) or state/crown land in the Russian '
            'Empire until the **Emancipation Manifesto of 19 February (3 March NS) 1861**.'
        ),
        'genealogical_goldmine': (
            'Did NOT usually carry hereditary surnames before 1861; traced via patronymics inside landowner-grouped '
            '*Revizskie skazki* and Orthodox *Metricheskie knigi* ("pomeshchika [Landowner]\'s peasant...").'
        ),
    },
    {
        'term': 'Revizskie skazki (Revision Lists, 1719–1858)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Ten Imperial Russian Empire poll-tax censuses (1st in 1719 through 10th in 1857–1858) enumerating serfs, '
            'state peasants, and townspeople (*meshchane*) by estate and household.'
        ),
        'genealogical_goldmine': (
            'Every Revision compares the current household to the PREVIOUS Revision—explicitly recording deaths, '
            'conscriptions (*v rekruty*), escapes, and transfers between landowners!'
        ),
    },
    {
        'term': 'Dvorovye lyudi (Household Serfs)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Landless domestic serfs attached directly to a Russian noble\'s manor house rather than an agricultural '
            'village allotment; often bought/sold or moved between urban mansions and country estates.'
        ),
        'genealogical_goldmine': (
            'Listed in a separate section at the start of an estate\'s *Revizskaya skazka*; watch for cross-province '
            'moves (e.g., Moscow/St. Petersburg manor back to a rural estate).'
        ),
    },
    {
        'term': 'Obrok vs. Barshchina',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Two primary serf obligations: *obrok* (cash/in-kind quitrent, often allowing serfs temporary *otkhod* '
            'internal passports to work in cities!) vs. *barshchina* (compulsory unpaid corvée labor days on the lord\'s demesne).'
        ),
        'genealogical_goldmine': (
            '*Obrok* serfs frequently generated external passport/guild records in St. Petersburg, Moscow, or Odessa '
            'that still cite their home province, *uyezd*, and landowner!'
        ),
    },
    {
        'term': 'Volnaya (Otpusknaya — Serf Manumission Deed)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Legal emancipation deed issued by a Russian landowner freeing an individual serf or family prior to 1861, '
            'requiring them to register into a free estate (*meshchane*, merchants, or state peasants).'
        ),
        'genealogical_goldmine': (
            'Preserved in provincial *Kazennaya palata* (Treasury Chamber) files alongside *Revizskie skazki*.'
        ),
    },
    {
        'term': 'Spetsposelentsy (Special Settlers)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Millions of Soviet civilians deported en masse to Siberia, Kazakhstan, the Urals, and the Far North—including '
            '1930–33 dekulakized peasants (*trudposelentsy*), 1940–41 Polish/Baltic deportees, 1941 Soviet Germans, '
            'and 1943–44 Punished Peoples (Chechens, Ingush, Crimean Tatars, Kalmyks, Balkars, Meskhetian Turks).'
        ),
        'genealogical_goldmine': (
            'Tracked in local MVD *komendatura* family registration cards (*posemeynye kartochki*)—often far easier '
            'to access via regional MVD Information Centers & **OpenList / Memorial** than individual camp prisoner files!'
        ),
    },
    {
        'term': 'ITL (Ispravitelno-Trudovoy Lager — Gulag Corrective Labor Camp)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Soviet OGPU/NKVD/MVD forced-labor camp system (1930–1960, e.g., Kolyma/Dalstroy, Vorkutlag, Karlag, '
            'BAMLag, Solovki) holding political prisoners (Article 58) and criminal/administrative convicts.'
        ),
        'genealogical_goldmine': (
            'Generates an *Uchetnaya kartochka zaklyuchennogo* (prisoner card), *sledstvennoe delo* (investigative file '
            'with arrest questionnaire naming whole family!), and post-1956/1991 Rehabilitation file.'
        ),
    },
    {
        'term': 'Katorga',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Imperial Russian (1699–1917, Nerchinsk, Kara, Sakhalin) and briefly revived Stalinist (1943–1956 *katorzhnye '
            'raboty*) penal hard-labor exile.'
        ),
        'genealogical_goldmine': (
            'Imperial Sakhalin & Siberian *Katorga* files (RGIA/RGIA DV, Tobolsk Exile Chancellery) include mugshots, '
            'sentence, home village, and family members who voluntarily followed (*dobrovolno posledovavshie*).'
        ),
    },
    {
        'term': 'Trudarmiya (Labor Army 1941–1946)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'WWII Soviet forced-labor mobilization of Soviet Germans, Finns, Hungarians, Romanians, and Central Asians '
            'into NKVD-run militarized labor columns inside Ural, Siberian, and Komi Gulag camps.'
        ),
        'genealogical_goldmine': (
            'Documented in the *Gedenkbuch* / *Knigi Pamyati rossiyskikh nemtsev* (Bogoslovlag, IvdelLag, Tagillag, '
            'Vorkutlag) and regional MVD archives.'
        ),
    },
    {
        'term': 'Reabilitatsiya (Rehabilitation Certificate)',
        'system': 'russian-serfdom-gulag',
        'meaning': (
            'Official post-Stalin (1954+) or post-1991 legal certificate clearing a political victim or special settler '
            'of unlawful repression, issued by prosecutor/MVD/FSB offices.'
        ),
        'genealogical_goldmine': (
            'Family descendants proving direct kinship can apply to regional MVD/FSB/SBU archives to inspect or obtain '
            'copies of the underlying arrest, interrogation, and exile files.'
        ),
    },

    # --- Colonial Latin American Coerced Labor ---
    {
        'term': 'Encomienda',
        'system': 'chattel-slavery',
        'meaning': (
            '16th–18th-century Spanish Crown grant awarding a *encomendero* the right to extract tribute and forced '
            'labor from named Indigenous communities (*pueblos de indios*) in exchange for nominal Christian instruction.'
        ),
        'genealogical_goldmine': (
            'Tribute censuses (*tasaciones*, *visitas*, *padrones*) at AGI Seville and colonial national archives (AGN '
            'Mexico, AGN Peru, Bogotá) list Indigenous families by *ayllu*/*calpulli* and cacique.'
        ),
    },
    {
        'term': 'Mita (Colonial Andean Forced Draft)',
        'system': 'chattel-slavery',
        'meaning': (
            'Spanish colonial adaptation of the Inca rotational labor draft (*mit\'a*), compelling Indigenous men from '
            'across the Andes to perform hazardous forced labor in Potosí silver mines, Huancavelica mercury mines, and *obrajes*.'
        ),
        'genealogical_goldmine': (
            'Generates *padrones de mitayos*, *retasas*, and parish migration notes (*indios forasteros* who fled '
            'their home *ayllu* to escape the *mita*!).'
        ),
    },
    {
        'term': 'Repartimiento',
        'system': 'chattel-slavery',
        'meaning': (
            'Compulsory rotational draft of Indigenous laborers in colonial Mesoamerica and the Andes (*repartimiento '
            'de indios*)—or forced goods-purchase quotas (*repartimiento de mercancías*) driving debt peonage.'
        ),
        'genealogical_goldmine': (
            'Colonial *Juzgado General de Indios* petitions and *visita* tribute rolls document community complaints, '
            'village leaders, and family lineages.'
        ),
    },
]


def cmd_decode_coerced_labor_terms(args: argparse.Namespace) -> dict:
    """Decode historical coerced-labor legal, naval, plantation, convict & archival terms."""
    term_q = (args.term or '').strip()
    sys_filter = (args.system or 'all').strip().lower()

    pool = COERCED_LABOR_GLOSSARY
    if sys_filter != 'all':
        pool = [item for item in pool if item['system'] == sys_filter]

    if term_q.lower() in ('all', '*'):
        matches = pool
    else:
        q_low = term_q.lower()
        exact = [item for item in pool if item['term'].lower() == q_low]
        if exact:
            matches = exact
        else:
            matches = [
                item
                for item in pool
                if q_low in item['term'].lower()
                or q_low in item['meaning'].lower()
                or q_low in item['genealogical_goldmine'].lower()
            ]

    return {
        'tool': 'Coerced-Labor Legal & Archival Glossary Decoder',
        'status': 'DETERMINISTIC_LOCAL_LOOKUP',
        'query': term_q,
        'system_filter': sys_filter,
        'total_glossary_terms': len(COERCED_LABOR_GLOSSARY),
        'matched_count': len(matches),
        'matches': matches,
    }


# ---------------------------------------------------------------------------
# 6. Deterministic Paper-Trail Pivot Engine
# ---------------------------------------------------------------------------

PAPER_TRAIL_CHAINS: dict[str, dict[str, object]] = {
    'us-slavery': {
        'system_label': 'Trans-Atlantic & Intra-American Chattel Slavery (US Focus + Atlantic Corridors)',
        'core_principle': (
            'Because 1850/1860 US Slave Schedules omit given names, break the 1870 Census brick wall by pivoting '
            'from 1870–1880 neighborhood/FAN-club clusters -> Freedmen\'s Bureau/Bank & USCT -> enslaver estate '
            'probate & deeds -> Coastwise Slave Manifests (RG 36).'
        ),
        'pivot_chains': {
            '1870-census': [
                'Step 1 (1870–1880 Census Cluster): Extract target household PLUS every surrounding Black and white household on the same 10 census pages; note exact birthplace state and ages.',
                'Step 2 (Post-Emancipation Named Bridges): Check Freedmen\'s Bureau labor contracts (1865–68), 1865–69 County Cohabitation Registers, Freedman\'s Bank Signature Books (480k+ depositors), Last Seen newspaper ads (informationwanted.org), and USCT pension depositions.',
                'Step 3 (Candidate Enslaver Identification): Combine geography + Freedmen\'s Bureau/Bank + neighbor surnames (never assume 1870 surname == last enslaver!).',
                'Step 4 (FamilySearch Full-Text Search of Unindexed County Records): Search candidate enslaver surname + county + ancestor given name in wills, estate divisions (dower shares), chattel mortgages, and bills of sale.',
                'Step 5 (Coastwise Slave Manifests RG 36, 1808–1860): If the ancestor moved from VA/MD/NC/SC to LA/MS/AL/GA/TX, search NARA RG 36 Coastwise Manifests by enslaver/shipper name to retrieve exact given name, age, height, complexion, and ship.',
            ],
            'plantation-or-enslaver': [
                'Step 1: Pull the enslaver\'s probate estate packet, inventory, appraisal, and dower division in county court records (plus Chancery equity suits if heirs disputed!).',
                'Step 2: Map where each heir married or moved—enslaved families were frequently split across inheriting daughters\' married surnames.',
                'Step 3: Cross-check 1850/1860 Slave Schedules ONLY as an age-sex-count consistency check against the named probate list.',
                'Step 4: Search Freedmen\'s Bureau labor contracts for that exact plantation and Southern Claims Commission files for testimony by formerly enslaved residents.',
            ],
            'ship-name': [
                'Step 1 (Domestic US Sea Transport 1808–1860): Check NARA RG 36 Coastwise Slave Manifests (New Orleans, Mobile, Savannah, Charleston, Norfolk, Baltimore) for inbound/outbound lists naming every person aboard.',
                'Step 2 (Trans-Atlantic Voyages): Check SlaveVoyages.org (36,000+ voyages; African Names Database for 90,000+ recaptured Africans 1808–1862) and Enslaved.org.',
                'Step 3 (Caribbean Bridges): UK TNA T 71 / UCL LBS (British Caribbean), Nationaal Archief / OpenArchieven.nl Slavenregisters (Suriname/Dutch Antilles), ANOM 1848 (French colonies).',
            ],
        },
        'dead_end_traps': [
            'Assuming the 1870 surname belonged to the last enslaver (many chose earlier enslavers, fathers\' enslavers, occupational names, or freedom names).',
            'Treating 1850/1860 Slave Schedule tick marks as proof without named probate/deed/Freedmen corroboration.',
            'Believing the "Rui Barbosa burned all Brazilian slavery records" myth (cartório inventários, matrículas, and alforrias survived locally).',
        ],
    },
    'uk-convict-australia': {
        'system_label': 'British Convict Transportation to Australia (1788–1868, ~162,000+ Convicts)',
        'core_principle': (
            'Australian colonial penal bureaucracy is among the richest genealogical record sets on Earth—a single '
            'transport ship name or colonial BDM death certificate pivots straight to native British/Irish parish, '
            'parents, siblings, and physical tattoos.'
        ),
        'pivot_chains': {
            'surname-only': [
                'Step 1 (Colonial BDM / Cemetery / Census): Check Australian state BDM (NSW/VIC/QLD/TAS/WA; TAS 1838+, NSW/VIC/QLD 1856+) and 1828 NSW Census / Mustering.',
                'Step 2 (British Convict Registers HO 11): Query `qld-convicts-indenture --category convicts` (123,890 SLQ/HO 11 entries + Moreton Bay 1824–39) to recover exact Ship, Date of Departure, Trial Court/Assizes, Sentence, and Aliases.',
                'Step 3 (Colonial Convict Indent & Conduct Register): With ship + year, pull the **Convict Indent** (NSW State Archives / Libraries Tasmania `CON 14`/`CON 15` / WA) and **Conduct Register** (Tasmania `CON 31`/`CON 32`/`CON 33` free digitized!) to extract exact native parish/town, parents, siblings, height, hair, eyes, and tattoos.',
                'Step 4 (Tickets of Leave, Pardons & Gazette): Search `uk-gazette-transportation` + NSW/Tasmanian Government Gazettes for Ticket of Leave, Conditional/Absolute Pardon, and Permission to Marry.',
                'Step 5 (Origin Parish & UK Trial): Pivot from trial court/date + native parish on the Indent to Old Bailey Online / County Quarter Sessions / Assizes / TNA `HO 17`/`HO 18` petitions and UK parish baptisms!',
            ],
            'ship-name': [
                'Step 1: Search `qld-convicts-indenture --category convicts --query "<Ship>"` to list convicts on that HO 11 voyage and confirm departure date & colony of arrival (NSW, VDL, WA).',
                'Step 2: Pull the matching Convict Indent and Surgeon Superintendent\'s medical journal (UK TNA `ADM 101`, digitized) for the voyage.',
                'Step 3: Follow the individual through Musters (`HO 10`), Assignment/Probation records, Ticket of Leave, and Certificate of Freedom.',
            ],
        },
        'dead_end_traps': [
            'Searching only under the married or colonial surname—convicts frequently used aliases on trial or reverted/shifted names after emancipation.',
            'Forgetting **Prison Hulks** (`HO 8`/`HO 9`): many sentenced to transportation died aboard hulks at Woolwich/Portsmouth/Bermuda and never reached Australia.',
            'Skipping Tasmanian Libraries free digitized `CON` records or Founders & Survivors / Digital Panopticon cross-links.',
        ],
    },
    'uk-convict-america': {
        'system_label': 'British Convict Transportation to Colonial America & Caribbean (1615–1775, ~50,000+ Convicts)',
        'core_principle': (
            'Before Australia (1788), Britain transported ~50,000+ convicts to Maryland, Virginia, Barbados, and Jamaica—'
            'especially after the **1718 Transportation Act**. Pivot from UK trial/Treasury contractor lists to Maryland/Virginia '
            'county importations and runaway ads.'
        ),
        'pivot_chains': {
            'surname-only': [
                'Step 1 (British Trial & Pardon Records): Search Old Bailey Online (1674–1913), UK National Archives `T 53` Treasury Money Books (listing contractors Jonathan Forward, Andrew Reid, John Stewart + ship + convicts!), and State Papers (`SP`).',
                'Step 2 (Published Master Indexes): Cross-check Peter Wilson Coldham\'s *The Complete Book of Emigrants in Bondage 1614–1775* (Internet Archive via `ia-forced-labor`) to obtain exact county/Assize court, sentence date, ship, and landing colony.',
                'Step 3 (Maryland & Virginia County Court Importations): In MD (especially Anne Arundel, Baltimore, Charles, Prince George\'s, Queen Anne\'s) and VA (Northern Neck/Tidewater), search county court judgments, servant-importation lists, and colonial tobacco-planter sales.',
                'Step 4 (Colonial Newspaper Runaway Ads): Search *Maryland Gazette* & *Virginia Gazette* runaway servant ads, which routinely cite the transport ship, trade, physical scars, and English/Irish/Scottish home county!',
            ],
            'ship-name': [
                'Step 1: Match ship name + captain in Coldham / Treasury `T 53` / Bristol or London port books.',
                'Step 2: Pull Maryland Naval Officer shipping entries or Virginia Port Naval Office lists to identify the exact landing port and merchant purchaser.',
                'Step 3: Search county court order books for the ~6–12 months after arrival for indenture sales, court-adjudged age, or freedom/runaway proceedings.',
            ],
        },
        'dead_end_traps': [
            'Expecting a centralized federal manifest—colonial America had no single national arrival archive; records sit in British Treasury/Assize rolls and colonial county courthouses.',
            'Confusing 1718–1775 felon transports with 17th-century voluntary indentured servants or 1650s/1715/1745 POWs.',
        ],
    },
    'colonial-indenture-redemptioner': {
        'system_label': 'Colonial European Indentured Servants, German Redemptioners & 17th/18th-c. Scottish/Irish Penal Transports',
        'core_principle': (
            'Trace temporary contract servants and redemptioners across BOTH sides of the Atlantic: departure magistracy '
            'books (Bristol, London, Liverpool) or Rhine *Manumission* releases -> ship passenger/oath lists -> colonial '
            'port indenture books & Virginia headrights.'
        ),
        'pivot_chains': {
            'surname-only': [
                'Step 1 (British Servants): Search *Bristol Servants to Foreign Plantations* (1654–1686), London Guildhall/Middlesex Sessions (1682–1692, 1718–1759), Liverpool (1697–1707), and Virginia Headright Patents (Nugent *Cavaliers & Pioneers*).',
                'Step 2 (German/Swiss Redemptioners): Search Strassburger-Hinke *Pennsylvania German Pioneers* (1727–1808 oaths of allegiance at Philadelphia), the Philadelphia Mayor\'s Indenture Book (1745–46, 1771–73), and Maryland Port of Baltimore redemptioner ledgers.',
                'Step 3 (Scottish & Irish POWs 1650–1745): Check Dunbar/Worcester POW rolls (*Suffolk Deeds* MA, Lynn/Berwick ironworks, Barbados parishes), 1685 Covenanter/Monmouth rolls, and *Prisoners of the \'45* (Scottish History Society) for 1715/1745 Jacobite transports.',
                'Step 4 (European Origin): Pivot from the specific Palatine/Swiss/British origin parish or ship muster straight to German *Kirchenbücher*, Swiss *Auswanderungsregister*, or Scottish/English parish baptisms.',
            ],
            'ship-name': [
                'Step 1: Verify ship arrival in Philadelphia (Strassburger-Hinke) or Virginia/Maryland Naval Office returns.',
                'Step 2: Pull the port\'s Mayor/Justice Indenture Register for the 2–4 weeks after docking to see who purchased the redemptioner\'s contract.',
                'Step 3: Check county court records in that buyer\'s county 3–7 years later for freedom dues, marriages, or naturalizations.',
            ],
        },
        'dead_end_traps': [
            'Falling for the viral "Irish Slaves" meme—never conflate temporary fixed-term indenture or 1650s/1745 penal transportation with hereditary, perpetual racialized chattel slavery.',
            'Ignoring female maiden-name changes or colonial phonetic spelling shifts (e.g., German *Bauer* -> *Bower*, Scottish *MacLeod* -> *McCloud*).',
        ],
    },
    'asian-girmit-coolie': {
        'system_label': 'Asian Indentured Labor (Girmitiya Indian, Chinese Coolie, Javanese & Japanese Contract Labor, 1834–1920)',
        'core_principle': (
            'British, Dutch, and French sugar colonies built hyper-detailed depot bureaucracy before departure. Pivot from '
            'a colonial vital/plantation record -> Colony Registration/Pass No. -> Emigration Pass -> Indian District/Tehsil/Village '
            'or Chinese ancestral *Xiang/Cun*.'
        ),
        'pivot_chains': {
            'surname-only': [
                'Step 1 (Colony Anchor): Find the immigrant\'s Registration/Pass Number on a colonial marriage, death, land grant, or child\'s birth record (in Fiji, Trinidad, Guyana, Mauritius, Suriname, Natal, Cuba, Peru, or Hawaii).',
                'Step 2 (Emigration Pass / Contract Register): Pull the numbered Emigration Pass (Fiji NLA 60,965 digitized passes; Suriname Nationaal Archief 34,000+ contracts; Mauritius Mahatma Gandhi Institute; Trinidad/Guyana National Archives).',
                'Step 3 (Extract Indian / Asian Origin Fields): Read Father\'s Name, Caste/Religion, Zillah (District), Thana/Tehsil, Village, Next of Kin, Ship, and Arrival Date.',
                'Step 4 (Homeland Pivot): Cross-check district land/revenue/patwari records in UP/Bihar/Tamil Nadu, *panda bahi* pilgrimage ledgers (Haridwar/Puri/Prayagraj), or Hawaii/Cuba/Peru Chinese clan association (*Huiguan*) tombstones.',
            ],
            'ship-name': [
                'Step 1: Search colonial Protector of Emigrants arrival roll for that ship and year (e.g., *Leonidas* 1879 Fiji, *Fatel Razack* 1845 Trinidad, *Lalla Rookh* 1873 Suriname).',
                'Step 2: Match ancestor\'s given name/age/father\'s name across the alphabetical or sequential ship roll.',
                'Step 3: Check Return-Ship registers if the ancestor repatriated to Calcutta/Madras or later re-migrated.',
            ],
        },
        'dead_end_traps': [
            'Searching Indian *Girmitiyas* by modern hereditary surname—most arrived with single names plus father\'s name (sometimes later adopting the father\'s given name or village/title as a surname).',
            'Confusing *Kangani*/*Maistry* debt-recruited migrants (Malaya/Ceylon/Burma, few central passes) with Crown *Girmit* Emigration Passes.',
        ],
    },
    'pacific-blackbirding': {
        'system_label': 'Pacific / Melanesian Blackbirding (1863–1904, ~62,000+ Islanders to Queensland & Fiji)',
        'core_principle': (
            'Pivot from Australian/Fijian family oral history or sugar-district vital records -> Queensland Inspector of '
            'Pacific Islanders registers (`qld-convicts-indenture --category south-sea-islanders`) -> Government Agent '
            'ship journals -> island anchorage & home community.'
        ),
        'pivot_chains': {
            'surname-only': [
                'Step 1 (QLD Open Data CKAN): Run `qld-convicts-indenture --category south-sea-islanders` across both the 1867–1948 (71,440 rows) and 1867–1908 Combined (11,500 rows) tables.',
                'Step 2 (Extract Ship, Employer & Island): Record the Islander\'s registered name/aliases, Island/Passage name (e.g., Malaita, Tanna, Epi, Ambrym, Pentecost, Lifou), Ship, Arrival Date, and Plantation District (Mackay, Bundaberg, Maryborough, Ayr, Ingham).',
                'Step 3 (1901–1908 Exemption vs. Deportation Files): Check QSA & NAA exemption applications (for Ticket-Holders who remained in Australia) or 1906–1908 deportation manifests (for returnees).',
                'Step 4 (Island Anchorage & Oral Kinship): Pull the ship\'s Government Agent Logbook at QSA to pinpoint the exact bay/anchorage, then bridge respectfully with Vanuatu/Solomon Islands community elders and mission baptismal books.',
            ],
            'ship-name': [
                'Step 1: Query `qld-convicts-indenture --category south-sea-islanders --query "<Ship>"` to retrieve contracts linked to that recruiting schooner.',
                'Step 2: Pull the QSA Government Agent logbook and Queensland Harbour Master / Immigration inward passenger list for that voyage.',
            ],
        },
        'dead_end_traps': [
            'Treating Anglicized plantation names ("Sam", "Tom", "Charlie" + island name) as permanent family surnames without checking QSA bank/exemption files for Indigenous names.',
            'Ignoring intra-Pacific transfers (some Islanders worked in Fiji/Samoa/New Caledonia before or after Queensland).',
        ],
    },
    'wwii-ostarbeiter': {
        'system_label': 'WWII Nazi Forced Labor (Ostarbeiter, Zwangsarbeiter & POWs, 13M+ Forced Laborers)',
        'core_principle': (
            'Nazi labor bureaucracy tracked foreign workers for policing, rationing, and sickness-insurance deductions—'
            'creating a massive surviving paper trail at Arolsen Archives, German municipal/state archives, and post-war '
            'Soviet/Allied repatriation files.'
        ),
        'pivot_chains': {
            'factory-or-camp': [
                'Step 1 (Arolsen Archives Online & Inquiry): Search `collections.arolsen-archives.org` by surname (testing Cyrillic/Polish/German transliterations: e.g., `tsch/ch`, `sch/sh`, `w/v`, `j/y`) AND by German town/employer.',
                'Step 2 (Extract Card-Level Proof): Pull *Ausländerkarten* (police cards with photo & parents!), *Krankenkassenkarten* (AOK health insurance cards), factory paylists, and DP Care & Maintenance (`CM/1`) questionnaires.',
                'Step 3 (Municipal & Firm Archives): Contact the German *Stadtarchiv* where the factory/farm sat (for local *Meldekarten*, burial registers, and civil registries) and corporate archives (Krupp, IG Farben, Siemens, VW).',
                'Step 4 (Repatriation & Filtration Files): For Soviet *Ostarbeiter*, check NARA/Allied repatriation lists (`nara-coerced-labor --scope wwii-forced-labor`) AND regional post-war Soviet *filtration files* (e.g., Ukrainian regional state/SBU archives—which contain detailed interrogations and home village data!).',
                'Step 5 (POWs): For military POWs (*Kriegsgefangene*), check **OBD Memorial** (*Personalkarte I*), **Bundesarchiv PA (former WASt)**, and ICRC Geneva.',
            ],
            'surname-only': [
                'Step 1: Search Arolsen Archives with phonetic/orthographic German variants + birth year.',
                'Step 2: Cross-check `nara-coerced-labor --scope wwii-forced-labor` for Allied displaced-persons & war-crimes labor records.',
                'Step 3: If alive/eligible or researching a deceased claimant, check whether an EVZ (2000–2007) compensation dossier exists under next-of-kin privacy rules.',
            ],
        },
        'dead_end_traps': [
            'Searching only exact English spelling—German clerks transliterated Slavic names phonetically (`Александр` -> `Alexander/Oleksander`, `Шевченко` -> `Schewtschenko`).',
            'Assuming bombing destroyed everything—when police cards burned, *Krankenkassenkarten* (sickness funds) and Allied DP *CM/1* files frequently survived.',
        ],
    },
    'soviet-gulag-serfdom': {
        'system_label': 'Imperial Russian Serfdom (Krepostnye) & Soviet Gulag / Special Settlers (Spetsposelentsy)',
        'core_principle': (
            'Two distinct unfree-labor eras separated by 1861/1917 require completely different pivot logic: Pre-1861 '
            'serfs are organized by **Landowner Estate**, whereas 1920s–1950s Soviet prisoners & special settlers are '
            'tracked by **Arrest/Deportation Jurisdiction & Settlement Komendatura**.'
        ),
        'pivot_chains': {
            'parish-or-village': [
                'Step 1 (Pre-1861 Serfdom — Work Back via Metricheskie Knigi): Trace 1917 -> 1861 Orthodox parish registers (*Metricheskie knigi*) noting the phrase *"pomeshchika [Landowner Name]\'s krestyanin"* (or *"vremennoobyazanny"* right after 1861!).',
                'Step 2 (10th–5th Revizskie Skazki, 1858 back to 1795): Once you know the village AND landowner surname, pull that estate\'s *Revizskaya skazka* in the provincial archive (*Guberniya* Treasury Chamber fond) to trace multi-generational households back to 1719.',
                'Step 3 (Estate Sales & Transfers): If a family disappears between Revisions, check the *"purchased from / transferred to"* margin notes in the Revision List to follow them to the seller\'s or heir\'s estate!',
            ],
            'factory-or-camp': [
                'Step 1 (Soviet Era 1918–1956 — OpenList & Memorial): Search **OpenList** (3M+ repression victims), Memorial *Lists of Victims*, and *Books of Memory* (*Knigi Pamyati*) by surname, birth year, and origin oblast.',
                'Step 2 (Distinguish Camp Prisoner vs. Special Settler): Camp prisoners (*ITL* / Article 58) generated arrest/investigative files (*sledstvennye dela*); deported families (*Spetsposelentsy* — kulaks, Germans, Poles, Balts, Chechens, Crimean Tatars) generated **family settlement cards** at MVD *komendatury*.',
                'Step 3 (Rehabilitation File Access): Prepare direct-descent proof (birth/marriage/death chain) to request copies of the investigative or special-settlement file from the regional MVD Information Center, FSB/SBU, or state archive (*GARF* for central Gulag policy & camp admin).',
            ],
        },
        'dead_end_traps': [
            'Searching pre-1861 Russian serfs by modern surname—most serfs adopted fixed legal surnames only in the late 19th century (often from patronymics, nicknames, or the village/owner).',
            'Assuming a deported family\'s record sits in Moscow (*GARF*)—individual prisoner and *spetsposelentsy* files normally reside in the **regional** MVD/archive of the arrest or exile oblast!',
        ],
    },
}


def cmd_pivot_paper_trail(args: argparse.Namespace) -> dict:
    """Deterministic Paper-Trail Pivot Engine mapping minimal clues to primary proof."""
    sys_key = (args.system or 'all').strip().lower()
    clue = (args.starting_clue or 'all').strip().lower()

    if sys_key == 'all':
        selected = PAPER_TRAIL_CHAINS
    elif sys_key in PAPER_TRAIL_CHAINS:
        selected = {sys_key: PAPER_TRAIL_CHAINS[sys_key]}
    else:
        raise ValueError(f'Unknown --system {args.system!r}')

    output_chains: dict[str, object] = {}
    for k, entry in selected.items():
        chains = dict(entry['pivot_chains'])  # type: ignore[arg-type]
        if clue != 'all':
            if clue in chains:
                chains = {clue: chains[clue]}
            else:
                # Provide all available chains for that system with a note if exact clue key not distinct
                chains = {
                    **chains,
                    '_note': f'Clue {clue!r} not a dedicated sub-key for {k}; showing all pivot chains for {k}.',
                }
        output_chains[k] = {
            'system_label': entry['system_label'],
            'core_principle': entry['core_principle'],
            'pivot_chains': chains,
            'dead_end_traps': entry['dead_end_traps'],
        }

    return {
        'tool': 'Paper-Trail Pivot Engine (Minimal Clue -> Deep Primary Proof)',
        'status': 'DETERMINISTIC_LOCAL_ENGINE',
        'system_filter': sys_key,
        'starting_clue_filter': clue,
        'available_systems': list(PAPER_TRAIL_CHAINS.keys()),
        'results': output_chains,
    }


# ---------------------------------------------------------------------------
# 7. Deterministic 8-System Archival Router + Anti-Myth & Dignity Firewalls
# ---------------------------------------------------------------------------

FORCED_LABOR_SYSTEMS: dict[str, dict[str, object]] = {
    'chattel-slavery': {
        'title': '1. Trans-Atlantic & Intra-American Chattel Slavery (1500s–1888)',
        'primary_archives': [
            {
                'name': 'NARA Catalog v3 — Coastwise Slave Manifests (RG 36, 1808–1860) & Freedmen\'s Bureau (RG 105)',
                'status': 'VERIFIED',
                'access': 'Live CLI `nara-coerced-labor --scope coastwise-manifests` / `--scope freedmens-bureau`',
            },
            {
                'name': 'Last Seen: Finding Family After Slavery (informationwanted.org)',
                'status': 'VERIFIED',
                'access': 'Omeka REST API (paired skill `african-american-and-african-diaspora-genealogy`)',
            },
            {
                'name': 'OpenArchieven.nl Suriname & Dutch Caribbean Slavenregisters & 1863 Emancipation',
                'status': 'VERIFIED',
                'access': 'OpenArchieven REST API (paired skill `african-american-and-african-diaspora-genealogy`)',
            },
            {
                'name': 'SlaveVoyages.org & Enslaved.org',
                'status': 'VERIFIED',
                'access': 'Open web / academic linked-data portals (36,000+ voyages, 90,000+ African Names Database)',
            },
            {
                'name': 'FamilySearch Full-Text Search (2B+ unindexed wills, deeds, probate, Freedmen\'s Bureau)',
                'status': 'DOCUMENTED',
                'access': 'Browser login required (familysearch.org/en/search/full-text)',
            },
            {
                'name': 'UK TNA T 71 Slave Registers (1813–1834) & UCL Legacies of British Slavery',
                'status': 'DOCUMENTED',
                'access': 'Browser / Ancestry / UCL LBS (ucl.ac.uk/lbs returns HTTP 403 to CLI bots)',
            },
            {
                'name': 'French ANOM 1848 Registres d\'Individualité & Brazil Cartórios / Inventários / Cartas de Alforria',
                'status': 'DOCUMENTED',
                'access': 'ANOM interactive browser & local Brazilian municipal/state archives + FamilySearch',
            },
        ],
        'key_breakthrough': 'Never stop at 1850/1860 Slave Schedules; pivot to Coastwise Manifests, Freedmen\'s Bureau/Bank, USCT pensions, and enslaver probate/dower divisions.',
    },
    'convict-america': {
        'title': '2. British Convict Transportation to Colonial America & the Caribbean (1615–1775)',
        'primary_archives': [
            {
                'name': 'Official UK Gazettes (London, Edinburgh, Belfast — pardons & transportation notices)',
                'status': 'VERIFIED',
                'access': 'Live CLI `uk-gazette-transportation --focus transportation-pardons`',
            },
            {
                'name': 'Internet Archive (Coldham *Bonded Passengers*, Old Bailey & Colonial Court volumes)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic convict-rolls`',
            },
            {
                'name': 'Old Bailey Proceedings Online (1674–1913) & Digital Panopticon',
                'status': 'DOCUMENTED',
                'access': 'Interactive web research (oldbaileyonline.org / digitalpanopticon.org)',
            },
            {
                'name': 'UK TNA Treasury Money Books (T 53), State Papers (SP), Assizes & County Quarter Sessions',
                'status': 'DOCUMENTED',
                'access': 'TNA Discovery / county record offices',
            },
            {
                'name': 'Maryland & Virginia County Court Importation Orders & Colonial Newspaper Runaway Ads',
                'status': 'DOCUMENTED',
                'access': 'Maryland State Archives, Library of Virginia, and digitized colonial gazettes',
            },
        ],
        'key_breakthrough': 'Combine British trial/Treasury contractor lists (T 53) with Maryland/Virginia county court importations and runaway ads.',
    },
    'convict-australia': {
        'title': '3. British Convict Transportation to Australia (1788–1868, ~162,000+ Convicts)',
        'primary_archives': [
            {
                'name': 'Queensland State Archives / SLQ Open Data CKAN (HO 11 British Convict Registers 1787–1867, 123,890 rows + Moreton Bay 1824–1839)',
                'status': 'VERIFIED',
                'access': 'Live CLI `qld-convicts-indenture --category convicts`',
            },
            {
                'name': 'Official UK Gazettes (Free/Conditional Pardons & Transportation Notices)',
                'status': 'VERIFIED',
                'access': 'Live CLI `uk-gazette-transportation --focus ticket-of-leave`',
            },
            {
                'name': 'Libraries Tasmania Names Index (CON 14/15/31/32/33 Indents & Conduct Registers)',
                'status': 'DOCUMENTED',
                'access': 'Free digitized scans in browser (libraries.tas.gov.au; protected from CLI scraping)',
            },
            {
                'name': 'NSW State Archives & Public Record Office Victoria (PROV) + State Library WA',
                'status': 'DOCUMENTED',
                'access': 'Interactive browser portals (PROV WAF-gated against CLI)',
            },
            {
                'name': 'UK TNA HO 10 Musters, HO 11 Registers, HO 8/9 Prison Hulks, ADM 101 Surgeon Journals, Founders & Survivors',
                'status': 'DOCUMENTED',
                'access': 'TNA Discovery / Findmypast / Ancestry / foundersandsurvivors.org',
            },
        ],
        'key_breakthrough': 'Convict Indents and Tasmanian Conduct Registers capture native parish, parents, siblings, height, hair, and tattoos.',
    },
    'colonial-indenture-pows': {
        'title': '4. Colonial European Indentured Servants, German Redemptioners & 17th/18th-c. Scottish/Irish Penal Transports',
        'primary_archives': [
            {
                'name': 'Internet Archive (Bristol *Servants to Foreign Plantations* 1654–1686, Strassburger-Hinke, *Prisoners of the \'45*, Virginia Headrights)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic indentured-redemptioners`',
            },
            {
                'name': 'Official UK Gazettes (1715/1745 Jacobite attainders, pardons & colonial servant notices)',
                'status': 'VERIFIED',
                'access': 'Live CLI `uk-gazette-transportation --focus indenture-apprenticeship`',
            },
            {
                'name': 'Philadelphia Mayor\'s Indenture Book (1745–46, 1771–73) & Historical Society of PA',
                'status': 'DOCUMENTED',
                'access': 'Published transcripts & HSP / FamilySearch microfilm',
            },
            {
                'name': 'London/Middlesex/Liverpool Servant Registers & Suffolk Deeds (MA 1650–51 Dunbar POWs)',
                'status': 'DOCUMENTED',
                'access': 'London Metropolitan Archives, Liverpool Record Office, NEHGS, FamilySearch',
            },
        ],
        'key_breakthrough': 'Check departure indenture books (Bristol/London/Liverpool), Virginia Headright patents, and German Rhine *Manumission* releases.',
    },
    'asian-indenture': {
        'title': '5. Asian Indentured Labor (Girmitiya Indian, Chinese Coolie, Javanese & Japanese Contract Labor, 1834–1920)',
        'primary_archives': [
            {
                'name': 'Nationaal Archief Suriname Hindostani (34,000+) & Javanese Contract Laborers via OpenArchieven.nl',
                'status': 'VERIFIED',
                'access': 'Live OpenArchieven API (paired skill `indian-south-asian-genealogy`)',
            },
            {
                'name': 'Internet Archive (Protector of Emigrants reports, *Girmit* / *Coolie* commission rolls, Hawaii/Cuba/Peru studies)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic girmit-coolie`',
            },
            {
                'name': 'National Library of Australia (NLA) / Archives of Fiji — 60,965 Digitized Fiji Indian Emigration Passes',
                'status': 'DOCUMENTED',
                'access': 'Interactive browser access via NLA / Fiji National Archives',
            },
            {
                'name': 'Mauritius Mahatma Gandhi Institute (MGI), Trinidad, Guyana & Natal Colonial Archives + UK IOR/L/PJ',
                'status': 'DOCUMENTED',
                'access': 'British Library India Office Records & destination national archives',
            },
            {
                'name': 'Cuba *Registro de Asiáticos* & Peru AGN Chinese Contract Ledgers + Hawaii Sugar Planters\' Association (HSPA)',
                'status': 'DOCUMENTED',
                'access': 'University of Hawaii Hamilton Library HSPA Archive & Cuban/Peruvian national archives',
            },
        ],
        'key_breakthrough': 'Locate the colonial Registration/Pass Number first—it unlocks the Emigration Pass naming father, caste, district, tehsil, and Indian village.',
    },
    'pacific-blackbirding': {
        'title': '6. Pacific / Melanesian Blackbirding (1863–1904, ~62,000+ Islanders to Queensland & Fiji)',
        'primary_archives': [
            {
                'name': 'Queensland State Archives Open Data CKAN — Australian South Sea Islanders 1867–1948 (71,440 rows) & Combined 1867–1908 (11,500 rows)',
                'status': 'VERIFIED',
                'access': 'Live CLI `qld-convicts-indenture --category south-sea-islanders`',
            },
            {
                'name': 'Internet Archive (1885 Royal Commission, Polynesian Labourers Acts, Pacific recruiting memoirs)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic blackbirding`',
            },
            {
                'name': 'QSA Inspector of Pacific Islanders Original Registers, Savings Bank Ledgers & Government Agent Journals',
                'status': 'DOCUMENTED',
                'access': 'Queensland State Archives (Brisbane) & QSA digital image links inside CKAN records',
            },
            {
                'name': 'National Archives of Australia (NAA) 1901–1908 Exemption & Deportation Files + Fiji Plantation Registers',
                'status': 'DOCUMENTED',
                'access': 'NAA RecordSearch (Cloudflare WAF -> open in browser) & Fiji National Archives',
            },
        ],
        'key_breakthrough': 'Pair QLD CKAN South Sea Islander rows with QSA Government Agent ship journals to pinpoint exact Vanuatu/Solomon island anchorages.',
    },
    'wwii-forced-labor': {
        'title': '7. WWII Nazi Forced Labor (Ostarbeiter, Zwangsarbeiter & POWs, 13M+ Forced Laborers)',
        'primary_archives': [
            {
                'name': 'US National Archives Catalog v3 (RG 242 Captured German, RG 260 OMGUS Restitution, RG 389 POWs)',
                'status': 'VERIFIED',
                'access': 'Live CLI `nara-coerced-labor --scope wwii-forced-labor`',
            },
            {
                'name': 'Internet Archive (Allied SHAEF DP lists, Nuremberg forced-labor exhibits, Ostarbeiter memoirs)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic wwii-forced-labor`',
            },
            {
                'name': 'Arolsen Archives (International Center on Nazi Persecution — 30M+ documents incl. Ausländerkarten, Krankenkassenkarten & CM/1)',
                'status': 'DOCUMENTED',
                'access': 'Interactive search at collections.arolsen-archives.org (plus free online inquiry form)',
            },
            {
                'name': 'German Bundesarchiv (incl. Abteilung PA / former WASt), Municipal Stadtarchive & EVZ Foundation Records',
                'status': 'DOCUMENTED',
                'access': 'Written researcher/family requests subject to German privacy & archival statutes',
            },
            {
                'name': 'Regional Post-War Soviet Filtration Files (e.g., Ukraine SBU/State Oblast Archives) & OBD Memorial',
                'status': 'DOCUMENTED',
                'access': 'Ukrainian digitized regional portals / direct family inquiries',
            },
        ],
        'key_breakthrough': 'Check Arolsen Archives by BOTH phonetic German spellings AND German factory/municipality for surviving *Ausländerkarten* and *Krankenkassenkarten*.',
    },
    'russian-serfdom-gulag': {
        'title': '8. Imperial Russian Serfdom (Krepostnye) & Soviet Gulag / Special Settlers (Spetsposelentsy)',
        'primary_archives': [
            {
                'name': 'Internet Archive (Imperial *Revizskie skazki* guides, Siberian *Katorga*, Soviet Gulag & *Memorial* studies)',
                'status': 'VERIFIED',
                'access': 'Live CLI `ia-forced-labor --topic serfdom-gulag`',
            },
            {
                'name': 'OpenList (ru.openlist.wiki, 3M+ Soviet political repression biographies) & International Memorial *Lists of Victims*',
                'status': 'DOCUMENTED',
                'access': 'Interactive web lookup (lists.memo.ru / openlist.wiki)',
            },
            {
                'name': 'Provincial Russian/Ukrainian/Belarusian Archives — *Metricheskie knigi* & *Revizskie skazki* (1719–1858)',
                'status': 'DOCUMENTED',
                'access': 'Regional State Archives & FamilySearch digitized holdings (grouped by landowner estate!)',
            },
            {
                'name': 'GARF (State Archive of the Russian Federation) & Regional MVD/FSB/SBU Rehabilitation Archives',
                'status': 'DOCUMENTED',
                'access': 'Kinship-verified written archival requests for arrest (*sledstvennye dela*) and *spetsposelentsy* files',
            },
        ],
        'key_breakthrough': 'Pre-1861 serfs are indexed by **Landowner Estate**, while Soviet *spetsposelentsy* are indexed in **regional exile MVD family cards**.',
    },
}

ANTI_MYTH_FIREWALL: list[dict[str, str]] = [
    {
        'myth': '"Irish Slaves" Meme (claiming 17th-century Irish in the Caribbean/America were chattel slaves identical to or treated worse than enslaved Africans)',
        'verdict': 'FALSE_HISTORICAL_CONFLATION',
        'truth': (
            'Historians (including Liam Hogan, Jerome Handler, Matthew Reilly, and Hilary Beckles) have thoroughly debunked '
            'viral "Irish Slaves" memes. During the 1650s Cromwellian conquest and later 1715/1745 Jacobite rebellions, '
            'thousands of Irish and Scottish prisoners of war, vagrants, and convicts WERE forcibly transported under brutal '
            'penal or fixed-term indentured servitude (typically 4–10 years) to Barbados, Montserrat, Virginia, and New England. '
            'HOWEVER, temporary contract indenture and time-limited penal transportation were fundamentally distinct from '
            'hereditary, lifelong, racialized chattel slavery: indentured servants retained legal personhood, could sue in court '
            '(e.g., over freedom dues), could not have their children born into permanent hereditary bondage, and became free '
            'upon completing their term. Document real 1650s–1745 Irish/Scottish penal transports honestly using *Servants to '
            'Foreign Plantations*, Barbados parish registers, *Suffolk Deeds*, and *Prisoners of the \'45*—without false equivalence.'
        ),
    },
    {
        'myth': '"The 1870 US Census Brick Wall means no records exist for enslaved people before 1870"',
        'verdict': 'FALSE_BRICK_WALL_ASSUMPTION',
        'truth': (
            'Millions of pre-1870 and immediate post-1865 records name enslaved individuals directly: NARA RG 36 Coastwise '
            'Slave Manifests (1808–1860), enslaver probate inventories/dower divisions/chattel mortgages (FamilySearch Full-Text), '
            'Freedman\'s Bank Signature Books (480k+ entries), Freedmen\'s Bureau contracts, Cohabitation Registers, USCT pensions, '
            'and Last Seen reunification ads.'
        ),
    },
    {
        'myth': '"Rui Barbosa burned all Brazilian slavery records in 1890"',
        'verdict': 'FALSE_OVERGENERALIZATION',
        'truth': (
            'Finance Minister Rui Barbosa\'s December 1890 decree destroyed central Ministry of Finance tax ledgers. '
            'Massive primary documentation survived outside his ministry in local *cartórios*, probate *inventários*, '
            '*cartas de alforria*, *ações de liberdade*, Catholic *batismos de escravos*, and attached *matrículas*.'
        ),
    },
    {
        'myth': '"Convict ancestry in Australia or America cannot be traced past the ship because criminals changed names or had no paper trail"',
        'verdict': 'FALSE',
        'truth': (
            'British and colonial penal authorities recorded extraordinary biometric and family metadata—Convict Indents, '
            'Tasmanian Conduct Registers, `HO 11` registers, `T 53` Treasury books, and Old Bailey/Assize calendars routinely '
            'preserve native parish, parents, siblings, aliases, height, scars, and tattoos.'
        ),
    },
    {
        'myth': '"South Sea Islanders in Queensland were all voluntary informed contract migrants"',
        'verdict': 'FALSE',
        'truth': (
            'Especially in the early 1860s–1880s, widespread deception, coercion, and outright kidnapping (*blackbirding*) '
            'occurred across the New Hebrides (Vanuatu) and Solomon Islands, documented in the 1885 Queensland Royal Commission '
            'and Government Agent journals, followed by mass forced deportations under the 1901 White Australia legislation.'
        ),
    },
    {
        'myth': '"All WWII forced-labor and Soviet Gulag records were destroyed"',
        'verdict': 'FALSE',
        'truth': (
            'Over 30 million documents survive at Arolsen Archives (*Ausländerkarten*, *Krankenkassenkarten*, DP files), '
            'alongside 3M+ entries in OpenList / Memorial and surviving regional MVD/SBU *spetsposelentsy* & filtration files.'
        ),
    },
]

DIGNITY_AND_PRIVACY_FIREWALL: dict[str, object] = {
    'human_dignity_standards': [
        'Center personhood and agency: use person-first language ("enslaved person", "convict transport", "indentured laborer", "forced laborer") in narrative analysis while preserving exact historical terms ONLY inside verbatim archive citations or search queries.',
        'Treat plantation inventories, chattel mortgages, auction notices, convict punishment books, and Nazi racial cards as forensic evidence—never sensationalize violence or reproduce gratuitous slurs outside exact source transcription when essential to identification.',
        'Respect descendant community sovereignty (especially Australian South Sea Islander communities, Vanuatu/Solomon kastom lineages, African-descended families, and Indigenous communities).'
    ],
    'living_privacy_and_trauma_rules': [
        'NEVER publish or expose PII (birth dates, addresses, medical/criminal details, or identity numbers) of living individuals or likely-living 20th-century survivors (e.g., WWII Ostarbeiter / EVZ claimants, Gulag survivors, or living adoptees/descendants).',
        'Respect statutory closure windows (e.g., German PStG 110/80/30 rules, EVZ claimant confidentiality, Australian/UK 75-100 year BDM & prison privacy windows, and kin-verified access rules for Russian/Ukrainian MVD/SBU rehabilitation files).',
        'Clearly distinguish verified primary-source facts (A/B/C/D proof tiers) from uncorroborated family lore or AI guesses.'
    ],
}


def cmd_route_forced_labor(args: argparse.Namespace) -> dict:
    """Route research across all 8 historical coerced-labor & unfree-migration systems."""
    sys_key = (args.system or 'all').strip().lower()
    if sys_key == 'all':
        systems = FORCED_LABOR_SYSTEMS
    elif sys_key in FORCED_LABOR_SYSTEMS:
        systems = {sys_key: FORCED_LABOR_SYSTEMS[sys_key]}
    else:
        raise ValueError(f'Unknown --system {args.system!r}')

    return {
        'tool': 'Global Coerced-Labor & Unfree-Migration Archival Router',
        'status': 'DETERMINISTIC_LOCAL_ROUTER',
        'system_filter': sys_key,
        'systems': systems,
        'anti_myth_firewall': ANTI_MYTH_FIREWALL,
        'dignity_and_privacy_firewall': DIGNITY_AND_PRIVACY_FIREWALL,
    }


# ---------------------------------------------------------------------------
# Output & Argument Parser
# ---------------------------------------------------------------------------

def write_output(data: dict, output_path: str) -> None:
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write('\n')
        print(f'Success! Data written to: {output_path}')
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Slavery, Indenture, Convict & Forced-Labor Genealogy CLI (stdlib-only)'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. qld-convicts-indenture
    p_qld = sub.add_parser(
        'qld-convicts-indenture',
        help='Query live QLD Open Data CKAN for British Convicts (HO 11), Moreton Bay Convicts, South Sea Islanders & Immigrants',
    )
    p_qld.add_argument('--query', required=True, help='Surname, ship, island, or trial place (e.g., "Smith", "Malaita", "Neptune")')
    p_qld.add_argument(
        '--category',
        default='all',
        choices=['all', 'convicts', 'south-sea-islanders', 'immigrants'],
        help='CKAN dataset group (default: all)',
    )
    p_qld.add_argument('--limit', type=int, default=10, help='Maximum records per table (1-25)')
    p_qld.add_argument('--output', default='', help='Optional output UTF-8 JSON file path (prints to stdout if omitted)')

    # 2. uk-gazette-transportation
    p_gaz = sub.add_parser(
        'uk-gazette-transportation',
        help='Query Official UK Gazettes for transportation pardons, Tickets of Leave, colonial emancipation & indenture',
    )
    p_gaz.add_argument('--query', required=True, help='Surname, ship, or colony (e.g., "Smith", "Jamaica", "Botany Bay")')
    p_gaz.add_argument(
        '--focus',
        default='all',
        choices=list(GAZETTE_FOCUS_CLAUSES.keys()),
        help='Notice focus filter (default: all)',
    )
    p_gaz.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'], help='Gazette edition')
    p_gaz.add_argument('--start-year', type=int, default=None, help='Start year (YYYY)')
    p_gaz.add_argument('--end-year', type=int, default=None, help='End year (YYYY)')
    p_gaz.add_argument('--raw', action='store_true', help='Send --query without focus boolean clause')
    p_gaz.add_argument('--page', type=int, default=1, help='1-based page number')
    p_gaz.add_argument('--limit', type=int, default=10, help='Maximum records (1-100)')
    p_gaz.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 3. nara-coerced-labor
    p_nara = sub.add_parser(
        'nara-coerced-labor',
        help='Query NARA Catalog v3 (/proxy/v3/records/search) with WAF-safe keywords across RG 105, RG 36, RG 217 & WWII forced labor',
    )
    p_nara.add_argument('--query', default='', help='Clean keywords (e.g., "Washington", "New Orleans", "Ostarbeiter")')
    p_nara.add_argument('--naid', default='', help='Optional specific NARA Identifier (naId)')
    p_nara.add_argument(
        '--scope',
        default='all',
        choices=list(NARA_COERCED_SCOPES.keys()),
        help='Target coerced-labor archival scope (default: all)',
    )
    p_nara.add_argument('--record-group', default='', help='Optional NARA Record Group (e.g., 105, 36, 94, 217, 242)')
    p_nara.add_argument('--online-only', action='store_true', help='Restrict to digitized online records')
    p_nara.add_argument('--raw', action='store_true', help='Send --query verbatim without scope sanitization/keywords')
    p_nara.add_argument('--page', type=int, default=1, help='1-based page number')
    p_nara.add_argument('--limit', type=int, default=10, help='Maximum records (1-100)')
    p_nara.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 4. ia-forced-labor
    p_ia = sub.add_parser(
        'ia-forced-labor',
        help='Query Internet Archive for convict rolls, colonial indenture books, Slave Narratives, Girmit, Blackbirding, Ostarbeiter & Gulag texts',
    )
    p_ia.add_argument('--query', required=True, help='Search query (e.g., "Coldham", "Bristol servants", "Fiji girmit")')
    p_ia.add_argument(
        '--topic',
        default='all',
        choices=list(IA_FORCED_LABOR_TOPICS.keys()),
        help='Topic filter (default: all)',
    )
    p_ia.add_argument('--start-year', type=int, default=None, help='Start year (YYYY)')
    p_ia.add_argument('--end-year', type=int, default=None, help='End year (YYYY)')
    p_ia.add_argument('--raw', action='store_true', help='Do not append topic filter')
    p_ia.add_argument('--page', type=int, default=1, help='1-based page number')
    p_ia.add_argument('--limit', type=int, default=10, help='Maximum results (1-100)')
    p_ia.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 5. decode-coerced-labor-terms
    p_dec = sub.add_parser(
        'decode-coerced-labor-terms',
        help='Decode 75+ historical coerced-labor legal, naval, plantation, convict & archival terms',
    )
    p_dec.add_argument('--term', required=True, help='Term or keyword (e.g., "Ticket of Leave", "Coastwise", "Girmit", or "all")')
    p_dec.add_argument(
        '--system',
        default='all',
        choices=[
            'all', 'chattel-slavery', 'convict-america', 'convict-australia',
            'colonial-indenture-pows', 'asian-indenture', 'pacific-blackbirding',
            'wwii-forced-labor', 'russian-serfdom-gulag',
        ],
        help='Optional system filter (default: all)',
    )
    p_dec.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 6. pivot-paper-trail
    p_piv = sub.add_parser(
        'pivot-paper-trail',
        help='Paper-Trail Pivot Engine: map minimal clue to deep primary proof across all 8 coerced-labor systems',
    )
    p_piv.add_argument(
        '--system',
        required=True,
        choices=['all', *PAPER_TRAIL_CHAINS.keys()],
        help='Coerced-labor system (or "all")',
    )
    p_piv.add_argument(
        '--starting-clue',
        default='all',
        choices=['all', 'ship-name', '1870-census', 'plantation-or-enslaver', 'factory-or-camp', 'parish-or-village', 'surname-only'],
        help='Minimal clue available (default: all)',
    )
    p_piv.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 7. route-forced-labor
    p_rt = sub.add_parser(
        'route-forced-labor',
        help='Global 8-system coerced-labor archival router + Anti-Myth & Human Dignity / Living-Privacy Firewalls',
    )
    p_rt.add_argument(
        '--system',
        default='all',
        choices=['all', *FORCED_LABOR_SYSTEMS.keys()],
        help='Target system (default: all)',
    )
    p_rt.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    # 8. old-bailey-transportation (LIVE DHI Old Bailey API 1674-1913)
    p_ob = sub.add_parser(
        'old-bailey-transportation',
        help='LIVE query of Old Bailey Online (1674-1913) for convict transportation trials to America, Caribbean & Australia',
    )
    p_ob.add_argument('--query', required=True, help='Convict surname, full name, or crime (e.g., "Smith", "Cuthbertson")')
    p_ob.add_argument('--include-all-sentences', action='store_true', help='Do not append "transported" filter term')
    p_ob.add_argument('--limit', type=int, default=10, help='Maximum trials to return (1-50, default 10)')
    p_ob.add_argument('--output', default='', help='Optional output UTF-8 JSON file path')

    return parser


def cmd_old_bailey_transportation(args: argparse.Namespace) -> dict:
    limit = max(1, min(int(args.limit), 50))
    q = args.query.strip() if args.include_all_sentences else f'{args.query.strip()} transported'
    params = urllib_parse.urlencode({'text': q, 'size': str(limit)})
    url = f'https://www.dhi.ac.uk/api/data/oldbailey_record?{params}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    hits_obj = payload.get('hits') or {}
    total = hits_obj.get('total')
    if isinstance(total, dict):
        total = total.get('value', 0)
    trials = []
    for item in (hits_obj.get('hits') or [])[:limit]:
        src = item.get('_source') or {}
        idkey = src.get('idkey', '')
        text = re.sub(r'\s+', ' ', str(src.get('text') or '')).strip()
        trials.append({
            'idkey': idkey,
            'title': src.get('title'),
            'record_url': f'https://www.oldbaileyonline.org/record/{idkey}' if idkey else '',
            'scan_images': src.get('images') or [],
            'excerpt': text[:800],
        })
    return {
        'tool': 'old-bailey-transportation',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'query_sent': q,
        'total_hits': total,
        'returned': len(trials),
        'trials': trials,
        'next_step_pivots': [
            '1615-1775 American/Caribbean convicts -> cross-check Peter Wilson Coldham, UK TNA T 53, and MD/VA county landing rolls.',
            '1788-1868 Australian convicts -> pivot by trial session date into HO 11 Convict Transportation Registers, QLD CKAN (qld-convicts-indenture), Digital Panopticon & Tasmanian Conduct Registers.',
        ],
    }


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        'qld-convicts-indenture': cmd_qld_convicts_indenture,
        'uk-gazette-transportation': cmd_uk_gazette_transportation,
        'nara-coerced-labor': cmd_nara_coerced_labor,
        'ia-forced-labor': cmd_ia_forced_labor,
        'decode-coerced-labor-terms': cmd_decode_coerced_labor_terms,
        'pivot-paper-trail': cmd_pivot_paper_trail,
        'route-forced-labor': cmd_route_forced_labor,
        'old-bailey-transportation': cmd_old_bailey_transportation,
    }
    try:
        data = handlers[args.command](args)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
