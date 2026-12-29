#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Québécois, Acadian, Cajun, Franco-American, Creole & Métis Genealogy.

Verified Live HTTP 200 Subcommands:
  nara-franco-american          US NARA Catalog v3 (/proxy/v3/records/search)
                                with clean WAF-safe keywords for St. Albans
                                Canadian border crossings (M1464/M1461), New
                                England mill-town naturalizations (RG 21/85),
                                Louisiana/Missouri/Michigan French & Acadian
                                collections, and Red River borderland files
  ia-acadian-quebec             Internet Archive (archive.org/advancedsearch.php)
                                for Tanguay's Dictionnaire Généalogique,
                                Arsenault's Histoire et généalogie des Acadiens,
                                Acadian Exiles, Filles du Roi, Dictionnaire
                                National, & Louisiana/Franco-American histories
  wikidata-new-france           Wikidata MediaWiki API (wbsearchentities +
                                wbgetentities, NOT SPARQL) resolving historic
                                Quebec seigneuries, Acadian parishes, Louisiana
                                Acadiana parishes, & Red River settlements in
                                fr/en with P625 coordinates
  europeana-acadian-france      Europeana Search API v2 (wskey=api2demo or
                                EUROPEANA_API_KEY) for French Atlantic departure
                                ports (La Rochelle, Nantes, Saint-Malo,
                                Belle-Île-en-Mer, Rochefort) & Acadian exile
                                holdings in France

Deterministic Forensic & Routing Subcommands:
  resolve-dit-and-anglicization Bidirectional forensic engine covering 85+
                                classic Quebec/Acadian dit-name clusters AND
                                70+ New England / Midwest / Louisiana English
                                calques & phonetic Anglicizations + Quebec
                                female-maiden-name persistence rules
  route-grand-derangement       1755-1785 deportation & exile corridor tracker:
                                Acadian origin basins -> colonial/UK/French
                                deportation ports -> 1767 Belle-Île-en-Mer &
                                1772-1775 Nantes/Châtellerault rolls -> the 7
                                Spanish Convoy Ships of 1785 to Louisiana
  route-francophone-americas    Deep 7-corridor archival router covering Quebec,
                                Acadia/Maritimes, Cajun Acadiana, Franco-American
                                New England/Midwest, Louisiana Creole (f.m.c./
                                f.w.c.), Red River/Western Métis, and
                                Franco-Ontarian/Prairies with VERIFIED/DOCUMENTED
                                tags and extreme founder endogamy warnings

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/acadian_quebec_cajun_ratelimit.lock), explicit User-Agent.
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

LOCK_FILE = '/tmp/acadian_quebec_cajun_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'FrancophoneAmericasGenealogyCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)

NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'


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


def normalize_key(text: str) -> str:
    cleaned = strip_accents(text).lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s\-']", ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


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
# 1. Live API: NARA Catalog v3 (nara-franco-american)
# =============================================================================

NARA_FRANCO_RGS: dict[str, str] = {
    '21': 'Records of District Courts of the United States (New England, Midwest & Louisiana Naturalizations)',
    '29': 'Records of the Bureau of the Census (US Federal Censuses 1790-1950)',
    '36': 'Records of the U.S. Customs Service (1820-1891 New Orleans, Boston, Portland & Great Lakes Ports)',
    '49': 'Records of the Bureau of Land Management (Louisiana, Missouri, Michigan & Old Northwest French Private Land Claims)',
    '59': 'General Records of the Department of State (Quebec, Montreal, New Brunswick, Nova Scotia & French Consular Posts)',
    '75': 'Records of the Bureau of Indian Affairs (Great Lakes, Turtle Mountain, Red River & Michigan/Wisconsin Mixed-Blood Rolls)',
    '76': 'Records of Boundary and Claims Commissions (Northeast Maine/New Brunswick & Northern US-Canada Border)',
    '85': 'Records of the Immigration and Naturalization Service (St. Albans M1464/M1461/M1463, Detroit/Port Huron & New Orleans)',
    '94': 'Records of the Adjutant General\'s Office (Civil War US/French-Canadian Volunteers & Louisiana Regiments)',
    '109': 'War Department Collection of Confederate Records (Louisiana Acadian & Creole Regiments)',
}

NARA_FRANCO_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Francophone North America Holdings (St. Albans, New England, Louisiana, Midwest)',
        'suffix': 'Canadian French',
        'markers': (
            'st. albans', 'st albans', 'quebec', 'acadian', 'acadia', 'cajun',
            'louisiana', 'new orleans', 'french canadian', 'franco', 'michigan',
            'detroit', 'maine', 'new hampshire', 'vermont', 'massachusetts',
            'rhode island', 'connecticut', 'missouri', 'kaskaskia', 'vincennes',
            'red river', 'pembina', 'turtle mountain', 'madawaska', 'aroostook',
        ),
        'recommended_rgs': ['85', '21', '49', '36', '29', '75'],
    },
    'st-albans-border': {
        'label': 'St. Albans District Canadian-US Border Crossings (1895-1954, M1464/M1461/M1463, RG 85)',
        'suffix': 'St. Albans',
        'markers': ('st. albans', 'st albans', 'border', 'vermont', 'maine', 'canada', 'quebec', 'new brunswick'),
        'recommended_rgs': ['85', '36'],
    },
    'new-england-mills': {
        'label': 'New England Mill-Town Naturalizations & French-Canadian Arrivals (MA, NH, RI, ME, VT, CT, RG 21/85)',
        'suffix': 'Massachusetts',
        'markers': (
            'massachusetts', 'lowell', 'fall river', 'new bedford', 'worcester',
            'manchester', 'nashua', 'woonsocket', 'lewiston', 'biddeford',
            'burlington', 'maine', 'new hampshire', 'rhode island', 'vermont',
        ),
        'recommended_rgs': ['21', '85', '29'],
    },
    'louisiana-cajun-creole': {
        'label': 'Louisiana Acadian, Cajun & Creole French Records, Land Claims & New Orleans Arrivals (RG 49/85/36/21)',
        'suffix': 'Louisiana',
        'markers': (
            'louisiana', 'acadian', 'cajun', 'creole', 'new orleans', 'opelousas',
            'attakapas', 'lafourche', 'natchitoches', 'baton rouge', 'st. martin',
        ),
        'recommended_rgs': ['49', '85', '36', '21', '109'],
    },
    'midwest-great-lakes': {
        'label': 'Great Lakes & Illinois Country French Records (Detroit, Mackinac, Green Bay, Vincennes, Ste. Genevieve)',
        'suffix': 'Michigan',
        'markers': ('detroit', 'michigan', 'mackinac', 'green bay', 'wisconsin', 'vincennes', 'kaskaskia', 'missouri', 'illinois', 'indiana'),
        'recommended_rgs': ['49', '75', '85', '21'],
    },
    'metis-borderlands': {
        'label': 'Red River, Pembina & Turtle Mountain Métis / Mixed-Blood US-Canada Borderlands (RG 75/49/85)',
        'suffix': 'Pembina',
        'markers': ('pembina', 'red river', 'turtle mountain', 'chippewa', 'metis', 'north dakota', 'montana', 'minnesota'),
        'recommended_rgs': ['75', '49', '85', '76'],
    },
}

_NARA_CLEAN_RE = re.compile(r"[^A-Za-z0-9\s\-\.\']+")


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_franco_american(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_FRANCO_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_FRANCO_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-franco-american')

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

    effective_rg = str(args.record_group).strip() if args.record_group else None
    if not effective_rg and scope == 'st-albans-border' and not args.raw and not naid:
        effective_rg = '85'
    if effective_rg:
        params['recordGroupNumber'] = effective_rg
    if args.online_only:
        params['availableOnline'] = 'true'

    url = f'{NARA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Francophone North America)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': effective_rg,
        'record_group_note': NARA_FRANCO_RGS.get(effective_rg or ''),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'NARA Catalog v3 strips Boolean punctuation to avoid WAF rejections. '
            'For 1895-1954 Canadian-US rail/foot/ferry border arrivals, search St. Albans District '
            '(M1464/M1461/M1463, RG 85) which covers crossings from Maine to the Pacific Coast; '
            'for New England mill towns, pair RG 21 District Court naturalizations with state civil indices; '
            'for Louisiana/Missouri/Michigan French land claims, check RG 49.'
        ),
    }


# =============================================================================
# 2. Live API: Internet Archive (ia-acadian-quebec)
# =============================================================================

IA_FRANCOPHONE_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Tanguay, Arsenault, Acadian, Filles du Roi, Cajun, Franco-American & Métis Texts',
        'clause': (
            '(Tanguay OR "Dictionnaire genealogique" OR Arsenault OR "Acadian" OR Acadia '
            'OR "Filles du Roi" OR "Dictionnaire national" OR Quebec OR "Nouvelle-France" '
            'OR Louisiana OR Cajun OR Metis OR "Red River")'
        ),
    },
    'tanguay-quebec-filles-du-roi': {
        'label': 'Tanguay Dictionnaire Généalogique, Filles du Roi, Drouin/Dictionnaire National & New France',
        'clause': (
            '(Tanguay OR "Dictionnaire genealogique des familles canadiennes" OR "Filles du Roi" '
            'OR "Dictionnaire national" OR "Carignan" OR "Nouvelle-France" OR "Quebec")'
        ),
    },
    'acadia-arsenault-exiles': {
        'label': 'Acadia, Bona Arsenault, Grand Dérangement Exiles & Maritime Parish Histories',
        'clause': (
            '(Arsenault OR Acadian OR Acadiens OR Acadia OR Acadie OR "Grand-Pre" '
            'OR "Port-Royal" OR Beaubassin OR "Acadian Exiles")'
        ),
    },
    'cajun-louisiana-creole': {
        'label': 'Louisiana Acadians, Cajun, Creole, Opelousas, Attakapas & Natchitoches Sources',
        'clause': (
            '(Louisiana OR Louisiane OR Cajun OR Opelousas OR Attakapas OR Lafourche '
            'OR Natchitoches OR "New Orleans" OR "Acadians in Louisiana")'
        ),
    },
    'franco-american-new-england': {
        'label': 'Franco-American New England & Midwest Parish/City Directories & Histories',
        'clause': (
            '("Franco-American" OR "Franco-Americains" OR "French Canadians" OR Lowell '
            'OR "Fall River" OR Woonsocket OR Lewiston OR Manchester OR Detroit OR Kaskaskia)'
        ),
    },
    'metis-red-river-fur-trade': {
        'label': 'Red River Settlement, St. Boniface, Métis, Voyageurs & Hudson\'s Bay / North West Co.',
        'clause': (
            '(Metis OR "Red River" OR "St. Boniface" OR "Saint-Boniface" OR Assiniboia '
            'OR Voyageur OR "North West Company" OR "Selkirk")'
        ),
    },
}


def cmd_ia_acadian_quebec(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for Francophone Americas genealogical works."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_FRANCOPHONE_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_FRANCOPHONE_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-acadian-quebec')

    parts = ['mediatype:texts']
    if raw_q:
        parts.append(f'({raw_q})')
    if not args.raw:
        if scope_clause:
            parts.append(scope_clause)
        parts.append('-collection:usfederalcourts')

    if args.year_min or args.year_max:
        ymin = (args.year_min or '1600').strip().zfill(4)
        ymax = (args.year_max or str(CURRENT_YEAR)).strip().zfill(4)
        parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(parts)
    rows = min(max(args.limit, 1), 100)
    params: dict[str, Any] = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'language', 'subject', 'downloads'],
        'rows': str(rows),
        'page': str(max(args.page, 1)),
        'output': 'json',
    }
    if not args.raw:
        params['sort[]'] = 'downloads desc'
    url = f'{IA_SEARCH_URL}?{urllib_parse.urlencode(params, doseq=True)}'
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
        'archive': 'Internet Archive — Tanguay, Arsenault, Acadian, Cajun, Franco-American & Métis Works',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_FRANCOPHONE_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
        'research_note': (
            'CRITICAL METHODOLOGY WARNING: Cyprien Tanguay\'s 1871-1890 Dictionnaire généalogique '
            'and Bona Arsenault\'s Histoire et généalogie des Acadiens are indispensable finding aids '
            'available on Internet Archive, NOT final proof — cross-verify every link against primary '
            'parish registers (PRDH-IGD, Drouin, CEA Moncton/Stephen A. White, Diocese of Baton Rouge).'
        ),
    }


# =============================================================================
# 3. Live API: Wikidata MediaWiki API (wikidata-new-france)
# =============================================================================

NEW_FRANCE_PLACE_NOTES: dict[str, dict[str, str]] = {
    'grand-pre': {
        'modern_name': 'Grand-Pré, Kings County, Nova Scotia, Canada',
        'historical_jurisdiction': 'Les Mines / Minas Basin, Acadie (1680-1755); St-Charles-des-Mines parish',
        'note': (
            'Heartland of Minas Basin Acadians. Parish registers of St-Charles-des-Mines (1707-1748) '
            'survived removal to Louisiana (St. Gabriel / Baton Rouge Diocese!). Site of the 5 Sep 1755 '
            'deportation assembly inside the church; exiles were shipped to MA, PA, MD, VA, SC, and England.'
        ),
    },
    'beaubassin': {
        'modern_name': 'Beaubassin / Amherst area, Cumberland County, Nova Scotia & Westmorland County, NB',
        'historical_jurisdiction': 'Chignecto Isthmus, Acadie (1672-1755); Notre-Dame-de-Bon-Secours',
        'note': (
            'Border zone around Fort Beauséjour / Fort Lawrence. Beaubassin parish registers (1712-1748) '
            'partially survive at CEA Moncton / BAnQ / La Rochelle; refugees fled north to Île Saint-Jean (PEI) '
            'and Restigouche before the 1758 second deportation.'
        ),
    },
    'port-royal': {
        'modern_name': 'Annapolis Royal, Annapolis County, Nova Scotia, Canada',
        'historical_jurisdiction': 'Capitol of Acadie (1605-1710) -> British Annapolis Royal (1710-1755); St-Jean-Baptiste',
        'note': (
            'Oldest permanent Acadian settlement. St-Jean-Baptiste parish registers (1702-1755) survive '
            'and are held by Nova Scotia Archives / Moncton CEA / Drouin.'
        ),
    },
    'pisiquid': {
        'modern_name': 'Windsor / Falmouth, Hants County, Nova Scotia, Canada',
        'historical_jurisdiction': 'Pisiguit (L\'Assomption & Sainte-Famille parishes), Minas Basin, Acadie',
        'note': (
            'Pisiquid parish books were largely lost in 1755, forcing reconstruction via 1701-1755 censuses, '
            '1767 Belle-Île-en-Mer declarations, and Louisiana/Quebec marriage dispensations.'
        ),
    },
    'cobequid': {
        'modern_name': 'Truro / Maitland / Noel area, Colchester & Hants Counties, Nova Scotia',
        'historical_jurisdiction': 'Cobeguit (Sts-Pierre-et-Paul parish), Minas Basin, Acadie',
        'note': (
            'Cobequid parish books were lost during the 1755-1758 removals; many families fled overland '
            'to Île Saint-Jean (PEI) and were deported in 1758 to Saint-Malo and Boulogne.'
        ),
    },
    'ile saint-jean': {
        'modern_name': 'Prince Edward Island (PEI), Canada',
        'historical_jurisdiction': 'French Île Saint-Jean (1720-1758); St-Pierre-du-Nord & Port-LaJoye parishes',
        'note': (
            'Captured after Louisbourg fell in 1758. Over 3,100 Acadians were deported to France '
            '(Saint-Malo/Cherbourg/La Rochelle); ~1,600 perished in winter Atlantic sinkings (Violet, '
            'Duke William, Ruby). Check 1752 Sieur de la Roque census!'
        ),
    },
    'saint-martinville': {
        'modern_name': 'St. Martinville, St. Martin Parish, Louisiana, USA',
        'historical_jurisdiction': 'Poste des Attakapas (1765+), Spanish Colonial Louisiana',
        'note': (
            'First major Acadian settlement in Bayou Teche (led by Joseph "Beausoleil" Broussard, 1765). '
            'St. Martin of Tours parish registers (1756+) are indexed in Rev. Donald Hébert\'s Southwest Louisiana Records.'
        ),
    },
    'opelousas': {
        'modern_name': 'Opelousas, St. Landry Parish, Louisiana, USA',
        'historical_jurisdiction': 'Poste des Opelousas (Spanish Louisiana)',
        'note': (
            'Key junction for Acadians, French military settlers, and Gens de couleur libres (f.m.c./f.w.c.). '
            'St. Landry Catholic Church registers (1776+) & Opelousas colonial civil/notarial files.'
        ),
    },
    'saint-boniface': {
        'modern_name': 'Saint-Boniface, Winnipeg, Manitoba, Canada',
        'historical_jurisdiction': 'Red River Colony / Assiniboia (1818+ Catholic Mission)',
        'note': (
            'Spiritual and archival capital of the Red River Métis. Note: the 1860 cathedral fire destroyed '
            'early 1818-1860 parish books! Bridge missing decades via HBC servants\' contracts, Selkirk/Red River '
            'censuses (1827-1849), St. François-Xavier registers (1834+), and LAC RG 15 Métis Scrip.'
        ),
    },
    'batoche': {
        'modern_name': 'Batoche, Saskatchewan, Canada',
        'historical_jurisdiction': 'South Saskatchewan River Métis Settlement (1870s-1885)',
        'note': (
            'Founded by Red River Métis families migrating west after 1870 Manitoba Transfer; site of the '
            '1885 North-West Resistance. Cross-link St-Antoine-de-Padoue registers with LAC RG 15 Scrip.'
        ),
    },
    'kaskaskia': {
        'modern_name': 'Kaskaskia, Randolph County, Illinois, USA',
        'historical_jurisdiction': 'Pays des Illinois (French Louisiana -> 1763 British -> 1778 US)',
        'note': (
            'Immaculate Conception (1695+) registers and the Kaskaskia Manuscripts (notarial contracts '
            '1714-1816) document early Canadien voyageur-Indigenous marriages and Ste. Geneviève/St. Louis founders.'
        ),
    },
    'detroit': {
        'modern_name': 'Detroit, Wayne County, Michigan, USA',
        'historical_jurisdiction': 'Fort Pontchartrain du Détroit (1701-1760 New France -> 1796 US)',
        'note': (
            'Ste-Anne-de-Détroit (1704+) & Assumption (Sandwich/Windsor, ON, 1761+) span BOTH sides of '
            'the Detroit River — essential for Great Lakes Franco-American & Franco-Ontarian families.'
        ),
    },
    'madawaska': {
        'modern_name': 'Madawaska / Edmundston / Van Buren (Upper St. John River Valley, ME & NB)',
        'historical_jurisdiction': 'Acadian-Canadien Settlement (1785+) spanning Maine (US) & New Brunswick (CA)',
        'note': (
            'Settled 1785 by displaced Acadians from Kennebecasis & Kamouraska. The 1842 Webster-Ashburton '
            'Treaty split families across the US-Canada border — always search BOTH Aroostook County ME and Madawaska County NB.'
        ),
    },
    'woonsocket': {
        'modern_name': 'Woonsocket, Providence County, Rhode Island, USA',
        'historical_jurisdiction': 'Premier Franco-American "Little Canada" Textile Center (1860s-1940s)',
        'note': (
            'Check Ste-Anne, Précieux-Sang, St. Charles, and Union Saint-Jean-Baptiste d\'Amérique archives '
            'alongside St. Albans M1464 border crossings and RI state vital records (1853+).'
        ),
    },
    'belle-ile-en-mer': {
        'modern_name': 'Belle-Île-en-Mer (Le Palais, Bangor, Locmaria, Sauzon), Morbihan, Brittany, France',
        'historical_jurisdiction': 'Acadian Resettlement Colony (1765-1770s, 78 Acadian families)',
        'note': (
            'Site of the famous 1767 Declarations of Belle-Île-en-Mer (AD Morbihan), where Acadian heads of '
            'household swore multi-generation family genealogies back to Acadia! Essential bridge for lost Pisiquid/Cobequid lines.'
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


def cmd_wikidata_new_france(args: argparse.Namespace) -> dict[str, Any]:
    """Resolve historic Quebec seigneuries, Acadian parishes, Acadiana & Red River places via Wikidata."""
    query = args.query.strip()
    if not query:
        raise ValueError('--query cannot be empty.')

    search_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': query,
        'language': args.language,
        'type': 'item',
        'limit': str(min(max(args.limit, 1), 15)),
        'format': 'json',
    })
    sdata = rate_limited_get_json(search_url)
    ids = [h['id'] for h in (sdata.get('search') or []) if h.get('id')]

    norm_key = normalize_key(query)
    hist_note = NEW_FRANCE_PLACE_NOTES.get(query.lower()) or NEW_FRANCE_PLACE_NOTES.get(norm_key)
    if not hist_note:
        for k, v in NEW_FRANCE_PLACE_NOTES.items():
            if k in norm_key or norm_key in k:
                hist_note = v
                break

    if not ids:
        return {
            'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities — New France / Acadia / Acadiana / Métis)',
            'status': 'VERIFIED_HTTP_200',
            'query': query,
            'search_url': search_url,
            'historical_crosswalk_note': hist_note,
            'returned': 0,
            'places': [],
        }

    langs = 'fr|en|es|cr|mic'
    ent_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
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
        ref_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en|fr',
            'format': 'json',
        })
        rdata = rate_limited_get_json(ref_url)
        for rqid, rent in rdata.get('entities', {}).items():
            lbl = (
                rent.get('labels', {}).get('en', {}).get('value')
                or rent.get('labels', {}).get('fr', {}).get('value')
            )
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

        labels = {
            lang: obj.get('value')
            for lang, obj in (ent.get('labels') or {}).items()
            if obj.get('value')
        }
        descriptions = {
            lang: obj.get('value')
            for lang, obj in (ent.get('descriptions') or {}).items()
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
        _, p1365_q = _extract_wd_claims(claims, 'P1365')
        _, p1366_q = _extract_wd_claims(claims, 'P1366')
        geonames_ids, _ = _extract_wd_claims(claims, 'P1566')
        cgndb_ids, _ = _extract_wd_claims(claims, 'P821')

        places.append({
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'labels': labels,
            'descriptions': descriptions,
            'aliases': aliases,
            'coordinates_p625': coords,
            'instance_of': [ref_labels.get(q, q) for q in p31_q[:5]],
            'countries_p17': [ref_labels.get(q, q) for q in p17_q[:5]],
            'admin_units_p131': [ref_labels.get(q, q) for q in p131_q[:5]],
            'replaces_p1365': [ref_labels.get(q, q) for q in p1365_q[:5]],
            'replaced_by_p1366': [ref_labels.get(q, q) for q in p1366_q[:5]],
            'geonames_id': geonames_ids[0] if geonames_ids else None,
            'canadian_cgndb_id': cgndb_ids[0] if cgndb_ids else None,
        })

    return {
        'archive': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities — New France / Acadia / Acadiana / Métis)',
        'status': 'VERIFIED_HTTP_200',
        'query': query,
        'language': args.language,
        'search_url': search_url,
        'historical_crosswalk_note': hist_note,
        'returned': len(places),
        'places': places,
    }


# =============================================================================
# 4. Live API: Europeana Search API v2 (europeana-acadian-france)
# =============================================================================

EUROPEANA_ACADIAN_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All French Atlantic Departure Ports, Acadian Exiles in France & New France Holdings',
        'clause': (
            '("La Rochelle" OR Rochefort OR Nantes OR "Saint-Malo" OR "Belle-Ile-en-Mer" '
            'OR "Belle-Île-en-Mer" OR Chatellerault OR "Châtellerault" OR Morlaix OR Bordeaux '
            'OR Dieppe OR Honfleur OR Acadie OR Acadiens OR "Nouvelle-France")'
        ),
        'countries': ['France'],
    },
    'belle-ile-en-mer-brittany': {
        'label': 'Belle-Île-en-Mer, Morbihan, Saint-Malo & Brittany Acadian Exile Holdings (1758-1785)',
        'clause': '("Belle-Ile-en-Mer" OR "Belle-Île-en-Mer" OR Morbihan OR "Saint-Malo" OR Morlaix OR Bretagne)',
        'countries': ['France'],
    },
    'nantes-chatellerault-poitou': {
        'label': 'Nantes, Paimboeuf, Châtellerault & Poitou Acadian Resettlement & 1785 Convoy Ports',
        'clause': '(Nantes OR Paimboeuf OR Chatellerault OR "Châtellerault" OR Poitou OR Vienne OR "Loire-Atlantique")',
        'countries': ['France'],
    },
    'la-rochelle-rochefort-aunis': {
        'label': 'La Rochelle, Rochefort, Brouage & Île de Ré — Primary Embarkation Ports for Quebec & Acadia',
        'clause': '("La Rochelle" OR Rochefort OR Brouage OR Aunis OR Saintonge OR "Charente-Maritime")',
        'countries': ['France'],
    },
    'saint-malo-normandy-ports': {
        'label': 'Normandy & Channel Ports (Dieppe, Honfleur, Rouen, Le Havre, Cherbourg, Perche)',
        'clause': '(Dieppe OR Honfleur OR "Le Havre" OR Rouen OR Cherbourg OR Perche OR Normandie)',
        'countries': ['France'],
    },
    'new-france-maps-manuscripts': {
        'label': 'New France, Quebec, Acadie & Louisiane Historical Maps, Prints & Archives in Europe',
        'clause': '("Nouvelle-France" OR Acadie OR Acadiens OR Quebec OR Louisiane)',
        'countries': [],
    },
}


def cmd_europeana_acadian_france(args: argparse.Namespace) -> dict[str, Any]:
    """Query Europeana Search API v2 for French departure ports & Acadian exile holdings."""
    scope_key = (args.scope or 'all').strip().lower()
    if scope_key not in EUROPEANA_ACADIAN_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    scope_info = EUROPEANA_ACADIAN_SCOPES[scope_key]
    user_q = (args.query or '').strip()
    scope_q = scope_info['clause']
    if args.raw:
        if not user_q:
            raise ValueError('Provide --query when using --raw')
        scoped_q = user_q
    else:
        scoped_q = f'({user_q}) AND {scope_q}' if user_q else scope_q

    wskey = (args.api_key or os.environ.get('EUROPEANA_API_KEY') or 'api2demo').strip()
    limit = max(1, min(50, args.limit))
    params: list[tuple[str, str]] = [
        ('wskey', wskey),
        ('query', scoped_q),
        ('rows', str(limit)),
        ('profile', 'standard'),
    ]
    if args.country_filter and scope_info['countries']:
        for c in scope_info['countries']:
            params.append(('qf', f'COUNTRY:"{c}"'))
    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=25)

    items_out = []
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
            'description': strip_html(desc_val[0] if isinstance(desc_val, list) and desc_val else desc_val)[:500],
            'europeana_url': it.get('guid'),
            'source_record_url': shown_at[0] if isinstance(shown_at, list) and shown_at else shown_at,
        })

    return {
        'archive': 'Europeana Search API v2 (French Departure Ports, Acadian Exiles & New France Holdings)',
        'status': 'VERIFIED_HTTP_200',
        'scope': scope_key,
        'scope_label': scope_info['label'],
        'media_type': args.media_type,
        'query': scoped_q,
        'query_url': url.replace(wskey, '<wskey>'),
        'total_results': raw.get('totalResults', len(items_out)),
        'returned': len(items_out),
        'items': items_out,
        'research_note': (
            'Europeana aggregates digitized French port/maritime holdings and BnF/Gallica/regional collections. '
            'For primary French parish/notarial/passenger-roll images (Charente-Maritime, Loire-Atlantique, '
            'Ille-et-Vilaine, Morbihan, Vienne), pair with Fichier Origine and the departmental AD portals.'
        ),
    }


# =============================================================================
# 5. Deterministic Engine: resolve-dit-and-anglicization (85+ dit, 70+ calques)
# =============================================================================

# Curated 85+ classic Quebec & Acadian dit-name clusters.
# Format: (base_surname, [dit_aliases], origin_note, regional_note)
DIT_CLUSTERS: list[dict[str, Any]] = [
    {
        'base': 'Roy',
        'dits': ['Desjardins', 'Audy', 'Portelance', 'Châtellereau', 'Mazereau', 'Tintamarre', 'Lapensée', 'Picotte', 'Voisine', 'Lauzier'],
        'origin': 'Multiple distinct 17th-c. Poitou/Saintonge/Normandy founders (Antoine Roy dit Desjardins, Siméon Roy dit Audy, etc.).',
        'note': 'NEVER merge Roy dit Desjardins with Roy dit Audy or Roy dit Portelance — they are completely unrelated genetic/archival lineages!',
    },
    {
        'base': 'Gauthier',
        'dits': ['Landreville', 'Saint-Germain', 'Larouche', 'Saguingorra', 'Delisle', 'Bernard', 'Rabot'],
        'origin': 'Multiple founders (Mathurin Gauthier dit Landreville, Jean Gauthier dit Larouche, Pierre Gauthier dit Saguingorra).',
        'note': 'Carignan-Salières soldier aliases & regional branch markers; some US branches kept Landreville/Larouche only.',
    },
    {
        'base': 'Gagné',
        'dits': ['Bellavance', 'Poitevin', 'Gaspar'],
        'origin': 'Louis Gagné (1643, Perche -> Beaupré) & Pierre Gagné; Bellavance adopted in Montmagny/Beauce branches.',
        'note': 'Frequently shifted to Bellavance in Maine/NH or phoneticized to Gonyea/Gonyer/Gagner in US.',
    },
    {
        'base': 'Boucher',
        'dits': ['Desrosiers', 'Desroches', 'Belleville', 'De Boucherville', 'Montbrun', 'Niverville', 'Grosbois', 'Grandpré', 'Laperrière'],
        'origin': 'Gaspard Boucher (1634, Mortagne-au-Perche) & Marin Boucher (1634); seigneurial/military territorial dits.',
        'note': 'Boucher dit Desrosiers / Belleville often dropped Boucher; US branches also shifted to Bushey or Butcher.',
    },
    {
        'base': 'Côté',
        'dits': ['Fréchette', 'Landroche', 'Lefebvre'],
        'origin': 'Jean Côté (c. 1635, Quebec) & descendants on Île d\'Orléans and South Shore.',
        'note': 'Also written Costé/Coté; Anglicized as Cotey/Cote/Coaty in New England.',
    },
    {
        'base': 'Hébert',
        'dits': ['Lecompte', 'Manuel', 'Jolicoeur', 'Larose', 'Lambert', 'Deslauriers', 'Lenoir'],
        'origin': 'Louis Hébert (1617 apothecary), Antoine & Étienne Hébert (Acadia, c. 1640), plus soldier lines.',
        'note': 'Acadian Héberts split across Quebec, Louisiana (Hebert), and New England (Abare/Abear/Habert).',
    },
    {
        'base': 'Bélanger',
        'dits': ['Saint-Jean', 'Bonsecours', 'Catherine'],
        'origin': 'François Bélanger (1636, Normandy -> Beaupré) & Nicolas Bélanger dit Catherine (1659).',
        'note': 'Distinct founders: François (Beaupré) vs. Nicolas dit Catherine (Beauport).',
    },
    {
        'base': 'Pelletier',
        'dits': ['Gobleteux', 'Antaya', 'Marolles', 'Châteauneuf', 'Passavant'],
        'origin': 'Guillaume Pelletier (1641, Perche -> Beauport), Nicolas Pelletier, & François Pelletier dit Antaya.',
        'note': 'Antaya became a standalone surname in Sorel/Michigan/Wisconsin fur-trade lines; Pelletier -> Peltier/Pelkey.',
    },
    {
        'base': 'Lévesque',
        'dits': ['Lafrance', 'Sanssoucy', 'Rompré', 'Dusablon'],
        'origin': 'Robert Lévesque (1679, Normandy -> Rivière-Ouelle) & later branches.',
        'note': 'Often translated literally to Bishop in New England/Midwest or written Lévêque/Levecque.',
    },
    {
        'base': 'Morin',
        'dits': ['Valcourt', 'Chenevert', 'Boucher', 'Denevers', 'Rochebelle'],
        'origin': 'Noël Morin (1636), Alphonse Morin dit Valcourt, Pierre Morin dit Boucher (Acadia!).',
        'note': 'Pierre Morin dit Boucher is a foundational Acadian (Beaubassin/Gaspé) ancestor distinct from Quebec Morins.',
    },
    {
        'base': 'Lavoie',
        'dits': ['De la Voye', 'Belleville', 'Réné'],
        'origin': 'René de la Voye (1656, Rouen -> Beaupré) & Pierre de la Voye.',
        'note': 'Appears as De la Voye in 17th-c. registers; Anglicized to Lavoy/Lavoye/Lovejoy in NY/VT.',
    },
    {
        'base': 'Ouellet',
        'dits': ['Ouellette', 'Hoilette', 'D\'Amours'],
        'origin': 'René Hoûallet / Ouellet (1666, Paris -> Ste-Famille/Rivière-Ouelle).',
        'note': 'Almost universally shifted to Ouellette or Anglicized to Willett/Willette/Willet in Maine/MA/NY.',
    },
    {
        'base': 'Fortin',
        'dits': ['Bellefontaine', 'Lagrandeur', 'Plermel'],
        'origin': 'Julien Fortin dit Bellefontaine (1650, Le Mans -> Beaupré).',
        'note': 'Descendants often split between Fortin and Bellefontaine/Bellefountain.',
    },
    {
        'base': 'Girard',
        'dits': ['Guibert', 'Sanschagrin', 'Breton', 'Jolicoeur', 'Provençal'],
        'origin': 'Joachim Girard, Pierre Girard, & 18th-c. soldiers.',
        'note': 'Military nom de guerre aliases (Sanschagrin, Jolicoeur) frequently eclipsed Girard.',
    },
    {
        'base': 'Martin',
        'dits': ['Barnabé', 'Montpellier', 'Beaulieu', 'Pelland', 'Ladouceur', 'Saint-Jean', 'Versailles', 'L\'Écossais'],
        'origin': 'Barnabé Martin (Acadia), Antoine Martin dit Montpellier (1646), Pierre Martin (Acadia 1636), Abraham Martin (1620, "L\'Écossais").',
        'note': 'Critical: Martin dit Barnabé (Acadia/LA) vs. Martin dit Montpellier (QC) vs. Martin dit Pelland (Berthier) are totally separate.',
    },
    {
        'base': 'Gagnon',
        'dits': ['Belzile', 'Belles-Îles'],
        'origin': 'Mathurin, Jean & Pierre Gagnon (c. 1640, Tourouvre-au-Perche -> Beaupré).',
        'note': 'Robert Gagnon (unrelated Perche founder on Île d\'Orléans) also founded a large branch; Belzile split off in Bas-St-Laurent.',
    },
    {
        'base': 'Tremblay',
        'dits': ['Picote', 'Romain', 'L\'Oiseau'],
        'origin': 'Pierre Tremblay (1647, Randonnai/Perche -> Beaupré/Charlevoix).',
        'note': 'Nearly all North American Tremblays/Trombleys/Trumbles descend from Pierre Tremblay & Ozanne Achon (Charlevoix founder effect!).',
    },
    {
        'base': 'Bouchard',
        'dits': ['Petit-Claude', 'Dorval', 'Lavallée', 'Clement'],
        'origin': 'Claude Bouchard dit Petit-Claude (1650, Perche -> Charlevoix) & Michel Bouchard (Rivière-Ouelle).',
        'note': 'Charlevoix & Petite-Rivière-Saint-François endogamy hotspot.',
    },
    {
        'base': 'Béliveau',
        'dits': ['Blondin', 'Belliveau', 'Béliveaux'],
        'origin': 'Antoine Belliveau (c. 1645, Port-Royal, Acadie) & Andrée Guyon.',
        'note': 'Key Acadian line across Memramcook, Clare NS, Nicolet QC, and New England.',
    },
    {
        'base': 'Thibodeau',
        'dits': ['Lacroix', 'Thibodeaux', 'Thibault'],
        'origin': 'Pierre Thibodeau (1654, Poitou -> Port-Royal/Chipoudy, Acadie).',
        'note': 'Louisiana Cajun spelling Thibodeaux; New England phonetic Tebedo/Tibedo/Thebado.',
    },
    {
        'base': 'Boudreau',
        'dits': ['Boudrot', 'Boudreaux', 'Castor', 'Miquelon'],
        'origin': 'Michel Boudrot (c. 1639, La Rochelle -> Port-Royal, Acadie).',
        'note': '17th/18th-c. Acadian registers spell it Boudrot; Louisiana shifted to Boudreaux; Quebec/Maritimes to Boudreau.',
    },
    {
        'base': 'Arsenault',
        'dits': ['Cointin', 'Arseneau', 'Arseneaux'],
        'origin': 'Pierre Arsenault (1671, Port-Royal -> Beaubassin, Acadie).',
        'note': 'Foundational Beaubassin/Île Saint-Jean/Îles-de-la-Madeleine/PEI Acadian surname.',
    },
    {
        'base': 'Landry',
        'dits': ['Charlot', 'Pitre'],
        'origin': 'René Landry l\'aîné & René Landry le jeune (c. 1640-1652, Port-Royal, Acadie).',
        'note': 'Two distinct René Landrys in early Acadia (check Y-DNA/parish dispensations!); US phonetic Laundrie/Laundry.',
    },
    {
        'base': 'LeBlanc',
        'dits': ['Jolicoeur', 'Jasmin', 'Maigre', 'White'],
        'origin': 'Daniel LeBlanc (c. 1645, Port-Royal, Acadie) & Antoine LeBlanc dit Jolicoeur (Quebec).',
        'note': 'Largest Acadian surname family; often calqued to White in Maine/MA/New Brunswick/Nova Scotia.',
    },
    {
        'base': 'Comeau',
        'dits': ['L\'Esturgeon', 'Deslauriers', 'Comeaux', 'Como'],
        'origin': 'Pierre Comeau (c. 1636, Burgundy -> Port-Royal, Acadie).',
        'note': 'Louisiana spelling Comeaux; New England phonetic Como.',
    },
    {
        'base': 'Richard',
        'dits': ['Sanssoucy', 'Lafleur', 'Beaupré', 'Larose', 'Martin'],
        'origin': 'Michel Richard dit Sanssoucy (1652, Saintonge -> Port-Royal, Acadie) & Guillaume Richard dit Lafleur.',
        'note': 'Very common Acadian & Quebec surname; check father\'s dit to separate Port-Royal vs. Trois-Rivières lines.',
    },
    {
        'base': 'Bourgeois',
        'dits': ['Grandpré', 'Lejeune'],
        'origin': 'Jacques Bourgeois (1642 surgeon, Port-Royal -> Beaubassin, Acadie).',
        'note': 'Founder of Beaubassin (1672); heavily dispersed to Louisiana, Quebec (St-Jacques-de-l\'Achigan), and Maritimes.',
    },
    {
        'base': 'Savoie',
        'dits': ['Savoy', 'Savoye'],
        'origin': 'François Savoie (c. 1650, Port-Royal, Acadie).',
        'note': 'Written Savoye in early Acadie, Savoy in Louisiana/New Brunswick.',
    },
    {
        'base': 'Cormier',
        'dits': ['Thibier', 'Rossignol'],
        'origin': 'Robert Cormier (1644 carpenter, La Rochelle -> Cape Breton/Port-Royal, Acadie).',
        'note': 'Key Beaubassin, Memramcook, Îles-de-la-Madeleine, and Louisiana lineage.',
    },
    {
        'base': 'Poirier',
        'dits': ['Lajeunesse', 'Lafleur', 'Desloges', 'Perry'],
        'origin': 'Jehan Poirier (c. 1648, Port-Royal/Beaubassin, Acadie) & Jean Poirier dit Lajeunesse (QC).',
        'note': 'Frequently Anglicized to Perry (both phonetic and calque via "pear tree"!) in MA/RI/ME/PEI.',
    },
    {
        'base': 'Doucet',
        'dits': ['Maillard', 'Laverdure', 'Doucette'],
        'origin': 'Germain Doucet dit Laverdure (1632, Port-Royal, Acadie).',
        'note': 'Very often spelled Doucette in Nova Scotia and New England.',
    },
    {
        'base': 'Gaudet',
        'dits': ['Varouel', 'Gaudette', 'Godette'],
        'origin': 'Jean Gaudet (c. 1636, Martaizé/Poitou -> Port-Royal, Acadie).',
        'note': 'One of the oldest Acadian families; US branches commonly spell Gaudette or Godette.',
    },
    {
        'base': 'Babin',
        'dits': ['Lacroix', 'Babineaux', 'Babine'],
        'origin': 'Antoine Babin (c. 1661, Port-Royal, Acadie).',
        'note': 'Shifted to Babineaux in Louisiana, Babine in Massachusetts/Newfoundland.',
    },
    {
        'base': 'Breau',
        'dits': ['Vincelotte', 'Breaux', 'Brault', 'Brow'],
        'origin': 'Vincent Breau (c. 1652, Poitou -> Port-Royal, Acadie).',
        'note': 'Louisiana Breaux, Quebec Brault, New England Brow.',
    },
    {
        'base': 'Arceneau',
        'dits': ['Arceneaux', 'Arseneau', 'Arsenault'],
        'origin': 'See Pierre Arsenault (Acadia) — Louisiana branch stabilized as Arceneaux.',
        'note': 'Louisiana and Maritime branches share the 1671 Port-Royal/Beaubassin root.',
    },
    {
        'base': 'Broussard',
        'dits': ['Beausoleil', 'Brussard'],
        'origin': 'Jean-François Broussard (c. 1680, Port-Royal -> Petitcoudiac, Acadie).',
        'note': 'Joseph "Beausoleil" Broussard led the 1765 Halifax-to-Saint-Domingue-to-Attakapas migration.',
    },
    {
        'base': 'Robichaud',
        'dits': ['Cadet', 'Niganne', 'Robicheaux', 'Robisho'],
        'origin': 'Étienne Robichaud (c. 1663, Port-Royal, Acadie).',
        'note': 'Cadet branch settled Cobequid/Neguac NB; Louisiana Robicheaux; Maine/NH Robisho.',
    },
    {
        'base': 'Chiasson',
        'dits': ['Lavallée', 'Giasson', 'Chasson'],
        'origin': 'Guyon (Denis) Chiasson dit Lavallée (c. 1664, La Rochelle -> Beaubassin, Acadie).',
        'note': 'Quebec/Gaspé branches often spelled Giasson; Cheticamp NS & Magdalen Islands Chiasson.',
    },
    {
        'base': 'Cyr',
        'dits': ['Miquelon', 'Sire', 'Sears'],
        'origin': 'Pierre Sire / Cyr (c. 1668, Bourges -> Beaubassin, Acadie) & André Cyr (QC).',
        'note': 'Major Madawaska/Aroostook ME/NB lineage; sometimes Anglicized to Sears.',
    },
    {
        'base': 'Dugas',
        'dits': ['Dugas de Boisjoli', 'Labrosse'],
        'origin': 'Abraham Dugas (1640 armourer, Toulouse -> Port-Royal, Acadie).',
        'note': 'Ancestor of nearly all Acadian/Cajun Dugas families.',
    },
    {
        'base': 'Melanson',
        'dits': ['Laverdure', 'Melançon', 'Melanson'],
        'origin': 'Pierre & Charles Melanson (1657 Scottish/English-origin brothers -> Port-Royal, Acadie).',
        'note': 'Unique Scottish/English-mother Acadian origin (Priscilla Mellanson); French spelling Melançon.',
    },
    {
        'base': 'Dion',
        'dits': ['Guyon', 'Lemoine', 'Dutilly', 'Young'],
        'origin': 'Jean Guyon du Buisson (1634, Mortagne-au-Perche -> Beauport).',
        'note': 'Guyon contracted to Dion in 18th-c. Quebec, then phonetically Anglicized to Young in New England!',
    },
    {
        'base': 'Caron',
        'dits': ['Talbot', 'Bélanger'],
        'origin': 'Robert Caron (1636, Quebec) & Claude Caron.',
        'note': 'Sometimes confused with Carpentier or Charron in rough census handwriting.',
    },
    {
        'base': 'Simard',
        'dits': ['Lombrette'],
        'origin': 'Noël Simard dit Lombrette (1657, Angoulême -> Beaupré/Baie-St-Paul).',
        'note': 'Massive Charlevoix/Saguenay-Lac-Saint-Jean founder effect.',
    },
    {
        'base': 'Gingras',
        'dits': ['Jangras', 'Gengras'],
        'origin': 'Charles & Sébastien Gingras (1665, Poitou -> Neuville/St-Augustin).',
        'note': 'Phonetic spellings in US censuses include Jangrow, Gengraw, Jingras.',
    },
    {
        'base': 'Perron',
        'dits': ['Suire', 'Dugrenier', 'Desnoyers'],
        'origin': 'Daniel-François Perron dit Suire (1662, La Rochelle -> Château-Richer).',
        'note': 'Huguenot-origin La Rochelle sailor who abjured in Quebec; descendants settled Charlevoix/Beauce.',
    },
    {
        'base': 'Beauchamp',
        'dits': ['Le Grand Beauchamp', 'Fairfield'],
        'origin': 'Jacques Beauchamp (1659, La Rochelle -> Montreal) & Jean Beauchamp dit Le Petit.',
        'note': 'Classic literal New England translation: Beauchamp ("beautiful field") -> Fairfield!',
    },
    {
        'base': 'Boisvert',
        'dits': ['Denevers', 'De Nevers', 'Greenwood'],
        'origin': 'Étienne de Nevers dit Brentigny -> descendants took Boisvert ("green wood") in Nicolet/Trois-Rivières.',
        'note': 'De Nevers -> Boisvert -> Greenwood (triple surname transformation across 3 centuries!).',
    },
    {
        'base': 'Courtemanche',
        'dits': ['Jolicoeur', 'Shortsleeve'],
        'origin': 'Antoine Courtemanche dit Jolicoeur (1663, Le Mans -> Montreal).',
        'note': 'Famous New England literal translation: courte manche ("short sleeve") -> Shortsleeve!',
    },
    {
        'base': 'Lacroix',
        'dits': ['Lefebvre', 'Langevin', 'Corbin', 'Cross'],
        'origin': 'François Joseph de Lacroix, David Lacroix, & Lefebvre dit Lacroix.',
        'note': 'Translated literally to Cross in Vermont, Massachusetts, Maine & Michigan.',
    },
    {
        'base': 'Boulanger',
        'dits': ['Lefebvre', 'Saint-Pierre', 'Baker'],
        'origin': 'Claude Lefebvre dit Boulanger (1669, Île d\'Orléans) & Boulanger lines.',
        'note': 'Lefebvre dit Boulanger splits into Lefebvre, Boulanger, and English Baker!',
    },
    {
        'base': 'Charpentier',
        'dits': ['Lapaille', 'Sansfaçon', 'Carpenter'],
        'origin': 'Jean Charpentier dit Lapaille (1669, Quebec) & Noël Charpentier.',
        'note': 'Literally translated to Carpenter across NY/VT/MA/MI.',
    },
    {
        'base': 'Meunier',
        'dits': ['Lafleur', 'Lapierre', 'Laramée', 'Lagacé', 'Miller'],
        'origin': 'Mathurin Meunier (1647, Île d\'Orléans), Pierre Meunier dit Lapierre, & Bertrand Meunier dit Lagacé.',
        'note': 'Lagacé/Lagassé split from Meunier; Meunier ("miller") regularly became Miller in the US.',
    },
    {
        'base': 'Lefebvre',
        'dits': ['Boulanger', 'Angers', 'Descôteaux', 'Lacroix', 'Villemure', 'Senneville', 'Lasisseraye', 'Saint-Jean', 'Bean', 'Smith'],
        'origin': 'Over 20 distinct Lefebvre founders in New France (meaning "the smith").',
        'note': 'Descôteaux, Villemure, Senneville, and Boulanger all split from distinct Lefebvre lines; US shift -> Lefevre/Bean/Smith.',
    },
    {
        'base': 'Desjardins',
        'dits': ['Roy', 'Zacharie', 'Charbonnier', 'Gardiner'],
        'origin': 'Antoine Roy dit Desjardins (1665 Carignan-Salières soldier -> Montreal/Kamouraska).',
        'note': 'Most Quebec Desjardins descend from Antoine Roy dit Desjardins; sometimes translated to Gardiner/Gardner.',
    },
    {
        'base': 'Benoît',
        'dits': ['Livernois', 'Laforest', 'Vaillancourt', 'Able', 'Benway'],
        'origin': 'Paul Benoît dit Livernois (1653, Longueuil) & Martin Benoît dit Laforest (Acadia).',
        'note': 'Livernois became a major Quebec/Michigan surname; Benoît -> Benway/Benoit in New England.',
    },
    {
        'base': 'Lamarre',
        'dits': ['Gabarus', 'Bélisle', 'Delamarre'],
        'origin': 'Pierre Lamarre (1665) & Acadian/Quebec branches.',
        'note': 'Check both Lamarre and Bélisle in Kamouraska/Rivière-Ouelle registers.',
    },
    {
        'base': 'Belisle',
        'dits': ['Vasseur', 'Rotureau', 'Chevrefils', 'Germain', 'Goyer', 'Lamarre'],
        'origin': 'Multiple unrelated lines using "Belisle / Bélisle" (Germain dit Bélisle, Goyer dit Bélisle, Rotureau dit Bélisle).',
        'note': 'High-risk dit-collision surname — always trace back to the marriage act naming both parents.',
    },
    {
        'base': 'Desrosiers',
        'dits': ['Dutremble', 'Lafrenière', 'Deguire', 'Boucher'],
        'origin': 'Antoine Desrosiers (1642, Trois-Rivières/Champlain).',
        'note': 'Sons adopted Dutremble, Lafrenière, and Moreau-linked aliases across Nicolet/Berthier.',
    },
    {
        'base': 'Tessier',
        'dits': ['Lavigne', 'Laplante', 'Maringouin'],
        'origin': 'Urbain Tessier dit Lavigne (1648, Montreal) & Marc-Antoine Tessier.',
        'note': 'Lavigne and Tessier alternate for generations in Montreal, Vaudreuil & Ontario.',
    },
    {
        'base': 'Lavigne',
        'dits': ['Tessier', 'Brisetout', 'Plante', 'Poudrier', 'Rivard'],
        'origin': 'Most often Tessier dit Lavigne or Rivard dit Lavigne (Trois-Rivières/Batiscan).',
        'note': 'Also occasionally Anglicized to Vine in New England.',
    },
    {
        'base': 'Rivard',
        'dits': ['Lavigne', 'Lanouette', 'Laglanderie', 'Loranger', 'Préville', 'Bellefeuille', 'Montendre', 'Lacoursière', 'Maisonbasse', 'Dufresne'],
        'origin': 'Nicolas & Robert Rivard (1648, Tourouvre-au-Perche -> Trois-Rivières/Batiscan).',
        'note': 'One of the richest dit-branching trees in New France (10+ distinct territorial aliases!).',
    },
    {
        'base': 'Provencher',
        'dits': ['Villebrun', 'Ducharme', 'Belleville', 'Beaulorier'],
        'origin': 'Sébastien Provencher (1662, Cap-de-la-Madeleine/Nicolet).',
        'note': 'Branches split into Provencher, Villebrun, and Ducharme.',
    },
    {
        'base': 'Ducharme',
        'dits': ['Charron', 'Tétreau', 'Provencher', 'Repentigny'],
        'origin': 'Charron dit Ducharme, Tétreau dit Ducharme, and Provencher dit Ducharme.',
        'note': 'Great Lakes/Michigan/Wisconsin fur-trade branches frequently used Ducharme alone.',
    },
    {
        'base': 'Charron',
        'dits': ['Ducharme', 'Laferrière', 'Cabanac'],
        'origin': 'Pierre Charron dit Laferrière (1665, Sorel/Contrecoeur) & Jean Charron.',
        'note': 'Cabanac and Laferrière split off as standalone surnames in Verchères/Berthier/Ontario.',
    },
    {
        'base': 'Vachon',
        'dits': ['Pomerleau', 'Laminée', 'Desfourchettes', 'Vashon'],
        'origin': 'Paul Vachon (1650 royal notary, Vendée -> Beauport).',
        'note': 'Beauce branch widely adopted Pomerleau (so Pomerleau = Vachon!).',
    },
    {
        'base': 'Pomerleau',
        'dits': ['Vachon'],
        'origin': 'Descended from Paul Vachon\'s son Noël Vachon dit Pomerleau (Beauce).',
        'note': 'Often spelled Pommerleau / Pummelow in Maine.',
    },
    {
        'base': 'Goulet',
        'dits': ['Lépine', 'Goulette'],
        'origin': 'Jacques Goulet (1645, Normandel/Perche -> Beaupré/Repentigny).',
        'note': 'Spelled Goulette in New England; check Perche/Tourouvre origin.',
    },
    {
        'base': 'Paquet',
        'dits': ['Lavallée', 'Larivière', 'Pasquier', 'Paquette'],
        'origin': 'Méry Paquet, Philippe Paquet, & Isaac-Étienne Pasquier dit Lavallée.',
        'note': 'Modern spelling Paquette; Anglicized to Packett/Puckett/Piquette in some border towns.',
    },
    {
        'base': 'Bergeron',
        'dits': ['Damboise', 'D\'Amboise', 'Nantes'],
        'origin': 'André Bergeron (1666, St-Nicolas) & Barthélemy Bergeron dit Damboise (Acadia!).',
        'note': 'Barthélemy Bergeron dit Damboise founded the Acadian Damboise/Bergeron line (Madawaska/NB).',
    },
    {
        'base': 'Larrivée',
        'dits': ['Maurice', 'Delisle'],
        'origin': 'Jean & Maurice Larrivée (1665, Île d\'Orléans/Sorel).',
        'note': 'Phonetic US shifts include Larivee, Larry, Larrabee (occasionally confused with English Larrabee).',
    },
    {
        'base': 'Perrin',
        'dits': ['Garreau', 'Saint-Onge'],
        'origin': 'Henri Perrin (1647, Montreal) & soldier lines.',
        'note': 'Garreau dit Saint-Onge also intersects St-Onge lines.',
    },
    {
        'base': 'Blanchard',
        'dits': ['Raynaud', 'Gentilhomme', 'Turenne'],
        'origin': 'Jean Blanchard (c. 1636, Port-Royal, Acadie) & Jean Raynaud dit Blanchard (QC).',
        'note': 'Separate Acadian (Port-Royal) and Quebec (Pointe-aux-Trembles) lines.',
    },
    {
        'base': 'Hamel',
        'dits': ['Beauchamp', 'Faucher'],
        'origin': 'Charles & Jean Hamel (1656, Normandy -> Sillery/Ste-Croix).',
        'note': 'Very common in Eastern Townships -> Manchester NH / Lowell MA textile mills.',
    },
    {
        'base': 'Mercier',
        'dits': ['Lajoye', 'Caudebec', 'Lacombe'],
        'origin': 'Julien Mercier (1647, Tourouvre-au-Perche -> Beaupré) & Pascal Mercier.',
        'note': 'Julien Mercier is the main Beaupré/Bellechasse/Beauce ancestor.',
    },
    {
        'base': 'Cloutier',
        'dits': ['L\'Écuyer'],
        'origin': 'Zacharie Cloutier (1634, Mortagne-au-Perche -> Beauport).',
        'note': 'One of the earliest Perche founding families; massive French-Canadian & Métis pedigree overlap.',
    },
    {
        'base': 'Poulin',
        'dits': ['Lafrance', 'Cressac'],
        'origin': 'Claude Poulin (1636, Rouen -> Beaupré) & Jean Poulin.',
        'note': 'Beauce branch often written Poulin; US shift Poolin/Poland.',
    },
    {
        'base': 'Tanguay',
        'dits': ['La Navette', 'Lanavette'],
        'origin': 'Jean Tanguay dit La Navette (1692, Brittany -> St-Vallier/Berthier-sur-Mer).',
        'note': 'Ancestor of genealogist Mgr. Cyprien Tanguay!',
    },
    {
        'base': 'Dumont',
        'dits': ['Guéret', 'Laviolette', 'Lafleur'],
        'origin': 'Jacques Guéret dit Dumont (1691, Normandy -> Kamouraska) & Julien Dumont dit Lafleur.',
        'note': 'Guéret dit Dumont is the Kamouraska/Madawaska/Métis line (Gabriel Dumont\'s ancestor!).',
    },
    {
        'base': 'Riel',
        'dits': ['L\'Irlande', 'Rielle'],
        'origin': 'Jean-Baptiste Riel dit L\'Irlande (c. 1700 soldier, Limerick/Ireland -> Berthierville/Lavaltrie!).',
        'note': 'Remarkable Irish-born soldier in New France who founded the Quebec & Red River Métis Riel family (Louis Riel)!',
    },
    {
        'base': 'Deslauriers',
        'dits': ['Legault', 'Babineau', 'Cazeau', 'Jacquet', 'Normandeau', 'Renaud'],
        'origin': 'Multiple lines: Legault dit Deslauriers (Montreal), Babineau dit Deslauriers (Acadia!), Normandeau dit Deslauriers.',
        'note': 'CRITICAL TRAP: Babineau dit Deslauriers (Acadia) vs. Legault dit Deslauriers (Montreal) are totally distinct.',
    },
    {
        'base': 'Desmarais',
        'dits': ['Abraham', 'Courville', 'Beaulac', 'Desmarest'],
        'origin': 'Paul Abraham dit Desmarais & Robert Desmarais.',
        'note': 'Michigan/Wisconsin/Minnesota lines often dropped Abraham and kept Desmarais/Demaray.',
    },
    {
        'base': 'Beaudoin',
        'dits': ['L\'Archevêque', 'Courcival', 'Bowdoin'],
        'origin': 'Jean Beaudoin (1663, Pointe-aux-Trembles) & René Beaudoin (Île d\'Orléans).',
        'note': 'US spellings include Bodoin, Bowdoin, Baldwin (false calque!).',
    },
    {
        'base': 'Lépine',
        'dits': ['Chevaudier', 'Marest', 'Bérubé', 'Goulet', 'Lalumière'],
        'origin': 'Jean Chevaudier dit Lépine, Marest dit Lépine, & Red River Lépine Métis lines.',
        'note': 'Check both Chevaudier and Marest in Montreal/Quebec City registers.',
    },
    {
        'base': 'Saint-Onge',
        'dits': ['Payant', 'Garreau', 'Martineau', 'Benoît', 'Saintonge'],
        'origin': 'Payant dit Saint-Onge, Garreau dit Saint-Onge, & Martineau dit Saint-Onge ("from Saintonge").',
        'note': 'Regional origin alias (Saintonge, France) shared by multiple unrelated families.',
    },
    {
        'base': 'Poitevin',
        'dits': ['Potvin', 'Arpin', 'Gagné', 'Cadieux', 'Laviolette', 'Rousseau'],
        'origin': 'Meaning "from Poitou" — attached to Arpin, Gagné, Rousseau, etc.; contracted to Potvin.',
        'note': 'US phonetic Potvin/Putvin/Patwin.',
    },
    {
        'base': 'Nadeau',
        'dits': ['Lavigne', 'Nado'],
        'origin': 'Joseph-Ozanie Nadeau dit Lavigne (1661, Saintonge -> Île d\'Orléans).',
        'note': 'Maine/New Brunswick border branches often spell it Nado or Neddo.',
    },
    {
        'base': 'Bérubé',
        'dits': ['Berube', 'Baraby'],
        'origin': 'Damien Bérubé (1671, Normandy -> Rivière-Ouelle).',
        'note': 'Massively represented in Kamouraska, Aroostook ME, and Fall River MA (Berube/Baraby).',
    },
]

# Curated 70+ Franco-American & Cajun/Louisiana English calques (literal translations)
# and phonetic Anglicizations.
ANGLICIZATION_MAP: list[dict[str, Any]] = [
    # Literal English Translations (Calques)
    {'french': 'Boisvert', 'english': ['Greenwood'], 'kind': 'literal_calque', 'note': 'bois vert = green wood (often originally Denevers dit Boisvert).'},
    {'french': 'Courtemanche', 'english': ['Shortsleeve', 'Shortsleeves'], 'kind': 'literal_calque', 'note': 'courte manche = short sleeve (Courtemanche dit Jolicoeur).'},
    {'french': 'Beauchamp', 'english': ['Fairfield', 'Beecham'], 'kind': 'literal_calque_and_phonetic', 'note': 'beau champ = fair field (Fairfield in VT/NY/MA; phonetic Beecham).'},
    {'french': 'Lacroix', 'english': ['Cross', 'Lacross'], 'kind': 'literal_calque', 'note': 'la croix = the cross.'},
    {'french': 'LeBlanc / Leblanc', 'english': ['White', 'Leblanc'], 'kind': 'literal_calque', 'note': 'le blanc = white (very common in Maine, NB, NS, MA).'},
    {'french': 'Boulanger', 'english': ['Baker', 'Boulanger'], 'kind': 'literal_calque', 'note': 'boulanger = baker (often Lefebvre dit Boulanger).'},
    {'french': 'Roy', 'english': ['King', 'Roy'], 'kind': 'literal_calque', 'note': 'roi/roy = king (VT, NH, MA, MI).'},
    {'french': 'Lévêque / Lévesque', 'english': ['Bishop', 'Leveck', 'Lavesque'], 'kind': 'literal_calque_and_phonetic', 'note': 'l\'évêque = the bishop.'},
    {'french': 'Meunier', 'english': ['Miller', 'Munnier'], 'kind': 'literal_calque', 'note': 'meunier = miller.'},
    {'french': 'Charpentier', 'english': ['Carpenter', 'Sharpenter'], 'kind': 'literal_calque', 'note': 'charpentier = carpenter.'},
    {'french': 'Lefebvre', 'english': ['Smith', 'Bean', 'Lefevre', 'Favour'], 'kind': 'literal_calque_and_phonetic', 'note': 'old French fevre = smith; "Bean" arises from folk confusion with fève (bean!).'},
    {'french': 'Desjardins', 'english': ['Gardiner', 'Gardner', 'Garden'], 'kind': 'literal_calque', 'note': 'des jardins = of the gardens (Roy dit Desjardins).'},
    {'french': 'Bonenfant', 'english': ['Goodchild', 'Goodwin'], 'kind': 'literal_calque', 'note': 'bon enfant = good child.'},
    {'french': 'Boileau', 'english': ['Drinkwater'], 'kind': 'literal_calque', 'note': 'boit l\'eau = drinks water.'},
    {'french': 'Bonannée', 'english': ['Goodyear'], 'kind': 'literal_calque', 'note': 'bonne année = good year.'},
    {'french': 'Dubois', 'english': ['Wood', 'Woods', 'Dubois'], 'kind': 'literal_calque', 'note': 'du bois = of the wood(s).'},
    {'french': 'Larivière', 'english': ['Rivers', 'River'], 'kind': 'literal_calque', 'note': 'la rivière = the river.'},
    {'french': 'Lamontagne', 'english': ['Mountain', 'Hill', 'Montague'], 'kind': 'literal_calque', 'note': 'la montagne = the mountain.'},
    {'french': 'Lapierre', 'english': ['Stone', 'Rock', 'Peters'], 'kind': 'literal_calque', 'note': 'la pierre = the stone / Peter.'},
    {'french': 'Laroche / Rochette', 'english': ['Stone', 'Rock', 'Roche'], 'kind': 'literal_calque', 'note': 'la roche = the rock.'},
    {'french': 'Dupuis / Dupuy', 'english': ['Wells', 'Dupuis'], 'kind': 'literal_calque', 'note': 'du puits = of the well.'},
    {'french': 'Lejeune', 'english': ['Young'], 'kind': 'literal_calque', 'note': 'le jeune = the young (common in Acadia/Nova Scotia/Maine).'},
    {'french': 'Poisson', 'english': ['Fish', 'Fisher'], 'kind': 'literal_calque', 'note': 'poisson = fish.'},
    {'french': 'Loiseau', 'english': ['Bird'], 'kind': 'literal_calque', 'note': 'l\'oiseau = the bird.'},
    {'french': 'Boutillier / Bouthillier', 'english': ['Butler'], 'kind': 'literal_calque', 'note': 'bouteiller = butler/cellarer.'},
    {'french': 'Couturier / Tailleur', 'english': ['Taylor'], 'kind': 'literal_calque', 'note': 'tailleur/couturier = tailor.'},
    {'french': 'Cordonnier', 'english': ['Shoemaker'], 'kind': 'literal_calque', 'note': 'cordonnier = shoemaker.'},
    {'french': 'Maçon / Masson', 'english': ['Mason'], 'kind': 'literal_calque_and_phonetic', 'note': 'maçon = mason.'},
    {'french': 'Boucher', 'english': ['Butcher', 'Bushey', 'Bushy'], 'kind': 'literal_calque_and_phonetic', 'note': 'boucher = butcher (calque) or phonetic Bushey in VT/NY/MA.'},
    {'french': 'Poirier', 'english': ['Perry', 'Peartree'], 'kind': 'literal_calque_and_phonetic', 'note': 'poirier = pear tree (and phonetic Perry).'},
    {'french': 'Vigneault / Lavigne', 'english': ['Vine', 'Vino'], 'kind': 'literal_calque_and_phonetic', 'note': 'vigne = vine.'},
    {'french': 'Léglise', 'english': ['Church'], 'kind': 'literal_calque', 'note': 'l\'église = the church.'},
    {'french': 'Lacombe', 'english': ['Valley', 'Coombs'], 'kind': 'literal_calque_and_phonetic', 'note': 'combe = small valley.'},
    {'french': 'Lavallée', 'english': ['Valley', 'Lovely', 'Lavalley'], 'kind': 'literal_calque_and_phonetic', 'note': 'la vallée = the valley (often phonetic Lovely in VT/NH!).'},
    {'french': 'Létourneau', 'english': ['Starling', 'Letourneau', 'Turnow'], 'kind': 'literal_calque_and_phonetic', 'note': 'l\'étourneau = the starling.'},
    {'french': 'Beauchemin', 'english': ['Fairway', 'Goodroad', 'Bushman'], 'kind': 'literal_calque_and_phonetic', 'note': 'beau chemin = fair way; phonetic Bushman in NY/VT.'},
    {'french': 'Beausoleil', 'english': ['Fairsun', 'Sunny', 'Bosley'], 'kind': 'literal_calque_and_phonetic', 'note': 'beau soleil = fair sun; phonetic Bosley.'},
    {'french': 'Dufresne', 'english': ['Ash', 'Ashton', 'Dufrene'], 'kind': 'literal_calque', 'note': 'du frêne = of the ash tree.'},
    {'french': 'Duchesne', 'english': ['Oak', 'Oaks', 'Dushane'], 'kind': 'literal_calque_and_phonetic', 'note': 'du chêne = of the oak.'},
    {'french': 'Desroches', 'english': ['Stone', 'Rocks', 'Derocher'], 'kind': 'literal_calque', 'note': 'des roches = of the rocks.'},
    {'french': 'Lebrun', 'english': ['Brown'], 'kind': 'literal_calque', 'note': 'le brun = brown.'},
    {'french': 'Lenoir', 'english': ['Black'], 'kind': 'literal_calque', 'note': 'le noir = black.'},
    {'french': 'Leduc', 'english': ['Duke', 'Laduke'], 'kind': 'literal_calque_and_phonetic', 'note': 'le duc = the duke; phonetic Laduke in VT/NY/MI.'},
    {'french': 'Marchand', 'english': ['Merchant'], 'kind': 'literal_calque', 'note': 'marchand = merchant.'},
    {'french': 'Chevalier', 'english': ['Knight'], 'kind': 'literal_calque', 'note': 'chevalier = knight.'},
    {'french': 'Lemieux', 'english': ['Better', 'Best', 'Lamew'], 'kind': 'literal_calque_and_phonetic', 'note': 'le mieux = the best/better.'},
    {'french': 'Bonneville', 'english': ['Goodtown', 'Bonnyville'], 'kind': 'literal_calque', 'note': 'bonne ville = good town.'},
    {'french': 'Printemps', 'english': ['Spring'], 'kind': 'literal_calque', 'note': 'printemps = spring.'},
    {'french': 'Gagnon', 'english': ['Goodwin', 'Gonyon', 'Ganion'], 'kind': 'folk_calque_and_phonetic', 'note': 'Gagnon -> phonetic Gonyon/Ganion; occasionally folk-translated as Goodwin.'},
    # Phonetic Anglicizations & Regional Shifts
    {'french': 'Ouellet / Ouellette', 'english': ['Willett', 'Willette', 'Willet', 'Wollett'], 'kind': 'phonetic_anglicization', 'note': 'Classic Maine/MA/NY phonetic shift from Ouellet.'},
    {'french': 'Gauthier', 'english': ['Gokey', 'Gochie', 'Gochey', 'Gotier', 'Gawkey'], 'kind': 'phonetic_anglicization', 'note': 'Very common Vermont/NY/Michigan shift ("Go-ky" from Gauthier).'},
    {'french': 'Hébert / Hebert', 'english': ['Abare', 'Abear', 'Habert', 'Hubbard', 'Herbert'], 'kind': 'phonetic_anglicization', 'note': 'Silent French H + -ert -> "Ay-bear" -> Abare/Abear (NY/VT/NH/ME); Louisiana keeps Hebert.'},
    {'french': 'Thibodeau', 'english': ['Thibodeaux', 'Tebedo', 'Tibedo', 'Thebado', 'Thibedeau'], 'kind': 'phonetic_and_cajun', 'note': 'Louisiana -x pluralization (Thibodeaux); New England phonetic Tebedo.'},
    {'french': 'Gagné', 'english': ['Gonyea', 'Gonyer', 'Gagner', 'Gonyeau'], 'kind': 'phonetic_anglicization', 'note': 'Gagné -> Gonyea/Gonyer across NY/VT/MA/MI.'},
    {'french': 'Pelletier', 'english': ['Pelkey', 'Peltier', 'Pelky'], 'kind': 'phonetic_anglicization', 'note': 'Extremely common in Aroostook ME, VT & NY: Pelletier -> Pelkey.'},
    {'french': 'Tremblay', 'english': ['Trombley', 'Trombly', 'Trumble', 'Trembly'], 'kind': 'phonetic_anglicization', 'note': 'Signature Michigan/NY/VT spelling shift from Charlevoix Tremblay.'},
    {'french': 'Dion / Guyon', 'english': ['Young', 'Dyon', 'Deon', 'Gion'], 'kind': 'phonetic_and_false_calque', 'note': 'Guyon sounded like "Yee-on" -> Young (in New England!), alongside phonetic Dyon/Deon.'},
    {'french': 'Lavoie', 'english': ['Lavoy', 'Lavoye', 'Lovejoy', 'Lavway'], 'kind': 'phonetic_anglicization', 'note': 'Phonetic Lavoy -> folk-shifted to Lovejoy in VT/NY/MI.'},
    {'french': 'Benoît', 'english': ['Benway', 'Benoit', 'Benware'], 'kind': 'phonetic_anglicization', 'note': 'Benoît ("Ben-wah") -> Benway/Benware in New England.'},
    {'french': 'Péloquin', 'english': ['Pelkey', 'Peliquin'], 'kind': 'phonetic_anglicization', 'note': 'Shares the Pelkey Anglicization with Pelletier in VT/NY/MA!'},
    {'french': 'Côté', 'english': ['Cotey', 'Cote', 'Cody', 'Coaty'], 'kind': 'phonetic_anglicization', 'note': 'Sometimes absorbed into Irish Cody in New England indices.'},
    {'french': 'Champagne', 'english': ['Shampine', 'Shampagne', 'Champine'], 'kind': 'phonetic_anglicization', 'note': 'Often originally Orion dit Champagne, Sylvestre dit Champagne, or Huyet dit Champagne.'},
    {'french': 'Gaudet', 'english': ['Gaudette', 'Godette', 'Godet', 'Goody'], 'kind': 'phonetic_anglicization', 'note': 'Adding -te preserves the final T sound in English.'},
    {'french': 'Boudreau / Boudrot', 'english': ['Boudreaux', 'Budrow', 'Boodro', 'Goodrow'], 'kind': 'phonetic_and_cajun', 'note': '18th-c. Acadian Boudrot -> Louisiana Boudreaux; New England Budrow/Boodro.'},
    {'french': 'Breau', 'english': ['Breaux', 'Brow', 'Brault', 'Brough'], 'kind': 'phonetic_and_cajun', 'note': 'Breau -> Louisiana Breaux, Quebec Brault, New England Brow.'},
    {'french': 'Landry', 'english': ['Laundrie', 'Laundry', 'Landrie'], 'kind': 'phonetic_anglicization', 'note': 'New England phonetic spelling Laundrie/Laundry.'},
    {'french': 'Bourque / Bourg', 'english': ['Burke', 'Bourk', 'Burk'], 'kind': 'phonetic_anglicization', 'note': 'Acadian Bourg -> Bourque -> Burke in Massachusetts/Nova Scotia (easily mistaken for Irish Burke!).'},
    {'french': 'Giroux', 'english': ['Gero', 'Jero', 'Jerow', 'Jerome'], 'kind': 'phonetic_anglicization', 'note': 'Giroux -> Gero/Jerow in NY/VT/MI.'},
    {'french': 'Gervais', 'english': ['Jarvis', 'Jervis', 'Gervais'], 'kind': 'phonetic_anglicization', 'note': 'Very frequent NY/VT/MI shift: Gervais -> Jarvis!'},
    {'french': 'Beaudoin', 'english': ['Bodoin', 'Bowdoin', 'Bodway', 'Baldwin'], 'kind': 'phonetic_anglicization', 'note': 'Beaudoin -> Bodway/Bowdoin/Baldwin.'},
    {'french': 'Larrivée', 'english': ['Larivee', 'Larrabee', 'Larry'], 'kind': 'phonetic_anglicization', 'note': 'Larrivée -> Larrabee/Larry in Maine/VT.'},
    {'french': 'Couture', 'english': ['Coutu', 'Cutler', 'Cooture'], 'kind': 'phonetic_anglicization', 'note': 'Couture -> phonetic/folk Cutler in New England.'},
    {'french': 'Paradis', 'english': ['Paradee', 'Paradise', 'Parady'], 'kind': 'phonetic_and_calque', 'note': 'Paradis -> Paradee/Parady/Paradise.'},
    {'french': 'Nadeau', 'english': ['Nado', 'Neddo', 'Neddeau'], 'kind': 'phonetic_anglicization', 'note': 'Nadeau -> Nado/Neddo in Maine/VT/NY.'},
    {'french': 'Lecompte / Lecomte', 'english': ['Lacombe', 'Count', 'Lecount'], 'kind': 'phonetic_and_calque', 'note': 'Lecompte -> Lecount / Count.'},
    {'french': 'Rousseau', 'english': ['Rousso', 'Russo', 'Brooks'], 'kind': 'phonetic_and_false_calque', 'note': 'Rousseau ("little redhead") was sometimes mis-translated as Brooks via ruisseau ("brook")!'},
]


def cmd_resolve_dit_and_anglicization(args: argparse.Namespace) -> dict[str, Any]:
    """Bidirectional forensic resolver for Quebec/Acadian dit-names & Franco-American Anglicizations."""
    query = args.name.strip()
    if not query:
        raise ValueError('--name cannot be empty.')

    q_norm = normalize_key(query)
    # Handle explicit "X dit Y" or "X dite Y"
    dit_split = re.split(r'\s+\bdit[e]?\b\s+', q_norm)
    tokens = [t for t in dit_split if t]
    search_terms = list(dict.fromkeys([q_norm] + tokens + q_norm.split()))

    dit_matches: list[dict[str, Any]] = []
    seen_dit_bases: set[str] = set()
    for cluster in DIT_CLUSTERS:
        base_norm = normalize_key(cluster['base'])
        dit_norms = [normalize_key(d) for d in cluster['dits']]
        all_forms = [base_norm] + dit_norms
        matched_on = []
        for term in search_terms:
            if len(term) < 3:
                continue
            for form in all_forms:
                if term == form or (len(term) >= 4 and (term in form.split() or form == term)):
                    matched_on.append(term)
        if matched_on and cluster['base'] not in seen_dit_bases:
            seen_dit_bases.add(cluster['base'])
            dit_matches.append({
                'base_surname': cluster['base'],
                'dit_aliases': cluster['dits'],
                'matched_terms': sorted(set(matched_on)),
                'origin': cluster['origin'],
                'research_note': cluster['note'],
                'boolean_search_string': ' OR '.join(
                    [f'"{cluster["base"]}"'] + [f'"{d}"' for d in cluster['dits'][:6]]
                ),
            })

    ang_matches: list[dict[str, Any]] = []
    seen_ang: set[str] = set()
    for row in ANGLICIZATION_MAP:
        fr_parts = [normalize_key(p) for p in row['french'].split('/')]
        en_parts = [normalize_key(e) for e in row['english']]
        all_parts = fr_parts + en_parts
        matched_on = []
        for term in search_terms:
            if len(term) < 3:
                continue
            for part in all_parts:
                if term == part or term in part.split():
                    matched_on.append(term)
        if matched_on and row['french'] not in seen_ang:
            seen_ang.add(row['french'])
            ang_matches.append({
                'french_surname': row['french'],
                'anglicized_or_calque_forms': row['english'],
                'shift_type': row['kind'],
                'matched_terms': sorted(set(matched_on)),
                'note': row['note'],
            })

    female_rule = {
        'rule': 'Quebec & Acadian Catholic Female Maiden-Name Persistence Rule',
        'explanation': (
            'Unlike English/US common-law coverture where a woman\'s birth surname disappears after marriage, '
            'Quebec civil and Catholic parish registers (and pre-1760s Acadian registers) consistently recorded '
            'married women under their BIRTH/MAIDEN surname throughout life and on burial acts — phrased as '
            '"Marie Josephte Roy dite Desjardins, épouse de [or veuve de] Jean-Baptiste Gagnon".'
        ),
        'implication_for_us_research': (
            'When a Franco-American woman\'s Quebec baptismal record cannot be found under her husband\'s '
            'surname or her father\'s US-anglicized surname, recover her maiden surname + dit-alias from '
            'her US marriage act, children\'s baptismal records (French parishes in MA/NH/RI/ME/MI kept '
            'mother\'s maiden name!), or St. Albans border manifest.'
        ),
    }

    cajun_orthography_note = {
        'rule': 'Louisiana Cajun Silent-Final -x & Nasal Conventions',
        'examples': [
            'Boudrot / Boudreau -> Boudreaux',
            'Thibodeau -> Thibodeaux',
            'Babin -> Babineaux',
            'Comeau -> Comeaux',
            'Breau -> Breaux',
            'Arseneau -> Arceneaux',
            'Robichaud -> Robicheaux',
            'Préjean -> Prejean / Pridgeon',
        ],
        'explanation': (
            'In 19th-century Louisiana, clerks regularly appended a silent plural/ornamental "-x" to Acadian '
            'surnames ending in the "-o" sound (-eau/-ot). Always strip "-x" when tracing back to pre-1785 '
            'Acadian or French exile censuses.'
        ),
    }

    return {
        'tool': 'resolve-dit-and-anglicization',
        'query': query,
        'mode': args.mode,
        'dit_cluster_database_size': len(DIT_CLUSTERS),
        'anglicization_database_size': len(ANGLICIZATION_MAP),
        'dit_matches_count': len(dit_matches),
        'dit_matches': dit_matches if args.mode in ('auto', 'all', 'dit') else [],
        'anglicization_matches_count': len(ang_matches),
        'anglicization_matches': ang_matches if args.mode in ('auto', 'all', 'anglicization') else [],
        'quebec_female_maiden_name_rule': female_rule,
        'louisiana_cajun_orthography': cajun_orthography_note,
        'next_step_guidance': (
            'Always search BOTH halves of a dit-name AND any English calque/phonetic shift simultaneously '
            'across PRDH-IGD / Drouin (Quebec) and St. Albans M1464 / New England vital indices (US).'
        ),
    }


# =============================================================================
# 6. Deterministic Tracker: route-grand-derangement (1755-1785)
# =============================================================================

ACADIA_ORIGIN_BASINS: dict[str, dict[str, Any]] = {
    'grand-pre-minas': {
        'name': 'Grand-Pré / Les Mines (Minas Basin, Nova Scotia)',
        'parishes': ['Saint-Charles-des-Mines (1707-1748 surviving registers)'],
        'key_families': ['Landry', 'LeBlanc', 'Hébert', 'Boudrot', 'Babin', 'Thériot', 'Melanson', 'Aucoin', 'Dupuis', 'Granger', 'Daigle', 'Richard'],
        'deportation_phase': 'First Wave (Oct-Dec 1755, Lt. Col. John Winslow)',
        'primary_deportation_destinations': [
            'Massachusetts (Boston & dispersed inland towns)',
            'Pennsylvania (Philadelphia)',
            'Maryland (Annapolis, Baltimore, Oxford, Port Tobacco — "French Neutrals")',
            'Virginia (Williamsburg -> REJECTED by Governor Dinwiddie May 1756 -> shipped as POWs to England: Liverpool, Bristol, Southampton, Falmouth!)',
            'Connecticut',
        ],
        'survivor_note': (
            'Grand-Pré\'s surviving St-Charles-des-Mines registers (1707-1748) were carried by Exiles and '
            'preserved at the Diocese of Baton Rouge, Louisiana! Virginia-bound deportees who were sent to '
            'England (1756-1763) later repatriated to France (Saint-Malo/Morlaix/Nantes/Belle-Île-en-Mer) and '
            'formed the bulk of the 1785 Spanish Convoy to Louisiana.'
        ),
    },
    'pisiquid': {
        'name': 'Pisiquid / Pisiguit (Windsor / Falmouth, Minas Basin, Nova Scotia)',
        'parishes': ['L\'Assomption-de-Pisiguit', 'Sainte-Famille-de-Pisiguit (registers lost 1755)'],
        'key_families': ['Benoît', 'Breau', 'Trahan', 'Boudrot', 'Hébert', 'LeBlanc', 'Vincent', 'Dugas', 'Guédry', 'Forest'],
        'deportation_phase': 'First Wave (Oct-Dec 1755, Capt. Alexander Murray)',
        'primary_deportation_destinations': [
            'Virginia -> England (1756-1763 POW camps: Liverpool, Bristol, Southampton, Falmouth) -> France (1763-1785)',
            'Maryland & Pennsylvania',
            'Massachusetts & Connecticut',
            'Overland flight to Île Saint-Jean (PEI) -> deported 1758 to Saint-Malo',
        ],
        'survivor_note': (
            'Because Pisiquid parish books burned/vanished in 1755, the 1767 Belle-Île-en-Mer Declarations '
            '(AD Morbihan) and 1772-1775 Nantes/Châtellerault rolls are critical to rebuild Pisiquid parentage.'
        ),
    },
    'cobequid': {
        'name': 'Cobequid / Cobeguit (Truro / Noel / Maitland, Minas Basin, Nova Scotia)',
        'parishes': ['Saints-Pierre-et-Paul-de-Cobequid (registers lost)'],
        'key_families': ['Bourg', 'Dugas', 'Hébert', 'Robichaud', 'Thériot', 'Blanchard', 'Benoît', 'Aucoin', 'Gautrot'],
        'deportation_phase': 'Fled before capture (late 1755) -> Second Wave from Île Saint-Jean (1758)',
        'primary_deportation_destinations': [
            'Overland escape to Île Saint-Jean (PEI) & Tatamagouche -> 1758 deportation to Saint-Malo, Boulogne, Cherbourg',
            'Quebec (Nicolet, Bécancour, L\'Assomption, St-Jacques-de-l\'Achigan)',
            'Later 1785 Convoy to Louisiana',
        ],
        'survivor_note': (
            'Cobequid families dominate the 1752 Sieur de la Roque census of Île Saint-Jean and the 1758-1772 '
            'Saint-Malo passenger/pension rolls.'
        ),
    },
    'beaubassin-chignecto': {
        'name': 'Beaubassin / Chignecto Isthmus & Trois-Rivières (Petitcoudiac, Memramcook, Chipoudy)',
        'parishes': ['Notre-Dame-de-Bon-Secours-de-Beaubassin (1712-1748 surviving registers)', 'Chipoudy / Petitcoudiac'],
        'key_families': ['Arsenault', 'Bourgeois', 'Cormier', 'Cyr', 'Poirier', 'Chiasson', 'Bernard', 'Gaudet', 'Broussard', 'Thibodeau', 'Richard'],
        'deportation_phase': 'Fort Beauséjour fall (June 1755) & Oct-Dec 1755 + 1758 Petitcoudiac/St. John River raids',
        'primary_deportation_destinations': [
            'South Carolina (Charleston) & Georgia (Savannah) -> many walked/sailed back north or to Saint-Domingue & Louisiana!',
            'New York & Connecticut',
            'Guerrilla resistance in NB/Gaspé/Restigouche -> Halifax imprisonment -> 1765 St-Domingue -> Louisiana (Broussard)',
            'Quebec (Nicolet, St-Grégoire, Kamouraska) & Madawaska (1785)',
        ],
        'survivor_note': (
            'Joseph "Beausoleil" Broussard and Petitcoudiac/Beaubassin prisoners held at Halifax sailed to '
            'Saint-Domingue and New Orleans in 1765, establishing the Bayou Teche (Attakapas) settlement.'
        ),
    },
    'port-royal-annapolis': {
        'name': 'Port-Royal / Annapolis Royal (Annapolis Valley, Nova Scotia)',
        'parishes': ['Saint-Jean-Baptiste-de-Port-Royal (1702-1755 surviving registers)'],
        'key_families': ['Comeau', 'Dugas', 'Gaudet', 'Doucet', 'Robichaud', 'Savoie', 'Richard', 'Girouard', 'Boudreau', 'Brun', 'Bastarrache'],
        'deportation_phase': 'First Wave (Dec 1755, delayed departure) + overland escape to Saint John River / NB',
        'primary_deportation_destinations': [
            'Massachusetts (Boston) & Connecticut',
            'New York',
            'South Carolina (Charleston) -> several returned to Clare / St. Mary\'s Bay NS (1768+)',
            'Quebec (St-Jacques-de-l\'Achigan, Nicolet, Montreal) & Madawaska (NB/ME)',
        ],
        'survivor_note': (
            'Port-Royal has the best-preserved pre-1755 church books (1702-1755). Many Port-Royal deportees '
            'settled in Connecticut/Massachusetts and marched overland after 1763 to Quebec or St. Mary\'s Bay (Clare), NS.'
        ),
    },
    'ile-saint-jean-pei': {
        'name': 'Île Saint-Jean (Prince Edward Island)',
        'parishes': ['Saint-Pierre-du-Nord (1724-1758)', 'Port-LaJoye / Saint-Jean-l\'Évangéliste (1721-1758)'],
        'key_families': ['Arsenault', 'Gallant (Haché)', 'Poirier', 'Doiron', 'Boudreau', 'Chiasson', 'Richard', 'Bourg', 'Gautrot', 'Longuépée'],
        'deportation_phase': 'Second Wave (Aug-Dec 1758, Lord Rollo, following fall of Louisbourg)',
        'primary_deportation_destinations': [
            'France (Saint-Malo, Cherbourg, Brest, Boulogne, La Rochelle, Rochefort)',
            'Catastrophic Dec 1758 Atlantic sinkings: Violet (~360 lost), Duke William (~360 lost), Ruby (~213 lost)',
            'Miquelon / Saint-Pierre (1763-1778, 1783-1793) & Chéticamp / Rustico / Magdalen Islands',
            '1785 Spanish Convoy from Nantes/Saint-Malo to Louisiana',
        ],
        'survivor_note': (
            'Always pair the 1752 Sieur de la Roque Census of Île Saint-Jean with Saint-Malo 1758-1772 '
            'disembarkation & pension rolls (Archives d\'Ille-et-Vilaine).'
        ),
    },
    'ile-royale-cape-breton': {
        'name': 'Île Royale (Cape Breton / Louisbourg, Nova Scotia)',
        'parishes': ['Notre-Dame-des-Anges (Louisbourg)', 'Port-Toulouse (St. Peters)', 'Île Madame'],
        'key_families': ['Boudreau', 'Landry', 'Samson', 'Fougere', 'Marchand', 'Petitpas', 'Poirier', 'LeBlanc', 'Dugas'],
        'deportation_phase': '1745 (first siege -> La Rochelle/Rochefort) & 1758 (second fall -> France)',
        'primary_deportation_destinations': [
            'France (La Rochelle, Rochefort, Saint-Malo)',
            'Miquelon / Île Madame / Chéticamp / Arichat (post-1763 maritime return)',
            'Quebec (Gaspé / Bonaventure / Magdalen Islands)',
        ],
        'survivor_note': (
            'ANOM holds extensive Louisbourg / Île Royale civil registers (1715-1758), mirrored in CEA Moncton & BAnQ.'
        ),
    },
}

DEPORTATION_COLONY_BRIDGES: list[dict[str, str]] = [
    {'colony_or_port': 'Massachusetts (Boston & towns)', 'years': '1755-1767', 'records_and_path': 'Massachusetts Archives "French Neutrals" vols. 23-24; 1766-67 petitions to return to Quebec (L\'Assomption/St-Jacques) or Clare, NS.'},
    {'colony_or_port': 'Connecticut (New London & towns)', 'years': '1755-1767', 'records_and_path': 'Connecticut Colonial Records; 1767 ship departures to Quebec (L\'Assomption, Nicolet, St-Philippe-de-Laprairie).'},
    {'colony_or_port': 'New York (NYC & Long Island)', 'years': '1755-1767', 'records_and_path': 'NY Colonial Manuscripts; many families moved to Quebec or Saint-Domingue/Louisiana.'},
    {'colony_or_port': 'Pennsylvania (Philadelphia)', 'years': '1755-1766', 'records_and_path': 'PA Colonial Records; St. Joseph\'s Catholic Church (Philadelphia) baptisms/burials; survivors moved to Quebec & Saint-Domingue.'},
    {'colony_or_port': 'Maryland (Baltimore, Annapolis, Oxford, Port Tobacco)', 'years': '1755-1769', 'records_and_path': 'Maryland Archives; Baltimore "French Town" St. Peter\'s; 1766-1769 vessels (Britannia, Virgin, etc.) carrying families to Louisiana (St. Gabriel / Ascension / Cabanocey)!'},
    {'colony_or_port': 'Virginia -> England (Liverpool, Bristol, Southampton, Falmouth)', 'years': '1755-1763', 'records_and_path': 'Virginia rejected ~1,140 Acadians (May 1756) and shipped them to English port prisons until the 1763 Treaty of Paris, when France repatriated survivors to Saint-Malo, Morlaix, Boulogne & Rochefort.'},
    {'colony_or_port': 'South Carolina & Georgia (Charleston / Savannah)', 'years': '1755-1765', 'records_and_path': 'SC Commons House Journals; some walked northward, others sailed to Saint-Domingue or returned to Acadia/Quebec.'},
    {'colony_or_port': 'France (Saint-Malo, Morlaix, Nantes, La Rochelle, Rochefort, Belle-Île-en-Mer, Châtellerault)', 'years': '1758-1785', 'records_and_path': '1767 Belle-Île-en-Mer Declarations (AD Morbihan); 1762-1772 Saint-Malo rolls (AD Ille-et-Vilaine); 1772-1775 Châtellerault/Poitou agricultural settlement rolls (AD Vienne); 1773-1785 Nantes Admiralty & subsistence rolls (AD Loire-Atlantique) leading directly to the 1785 7-Ship Convoy!'},
]

SPANISH_CONVOY_1785_SHIPS: list[dict[str, Any]] = [
    {
        'order': 1,
        'ship': 'Le Bon Papa',
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-05-10',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-07-29',
        'captain': 'Jean-Baptiste Pelletier',
        'approx_acadians': 156,
        'settlement_targets': ['St. Gabriel', 'Manchac', 'Bayou des Écores'],
    },
    {
        'order': 2,
        'ship': 'La Bergère',
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-05-14',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-08-15',
        'captain': 'Guillaume Loisel',
        'approx_acadians': 267,
        'settlement_targets': ['Bayou Lafourche (Valenzuela / Donaldsonville–Thibodaux corridor)'],
    },
    {
        'order': 3,
        'ship': 'Le Beaumont',
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-06-11',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-08-19',
        'captain': 'Daniel Courant',
        'approx_acadians': 178,
        'settlement_targets': ['Baton Rouge', 'Manchac', 'Terre-aux-Boeufs'],
    },
    {
        'order': 4,
        'ship': 'Le Saint-Rémi',
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-06-27',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-09-09',
        'captain': 'Augustin Baudin',
        'approx_acadians': 320,
        'settlement_targets': ['Bayou Lafourche', 'Baton Rouge', 'Attakapas'],
    },
    {
        'order': 5,
        'ship': "L'Amitié",
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-08-20',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-11-07',
        'captain': 'Pierre Beltremieux',
        'approx_acadians': 291,
        'settlement_targets': ['Bayou Lafourche'],
    },
    {
        'order': 6,
        'ship': "La Ville d'Archangel",
        'departure_port': 'Saint-Malo, Brittany, France (NOTE: only convoy ship departing Saint-Malo rather than Nantes/Paimboeuf)',
        'departure_date': '1785-08-12',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-12-03',
        'captain': 'François-Guillaume Besnard',
        'approx_acadians': 307,
        'settlement_targets': ['Bayou des Écores', 'Bayou Lafourche', 'St. Martinville / Attakapas'],
    },
    {
        'order': 7,
        'ship': 'La Caroline',
        'departure_port': 'Nantes / Paimboeuf, France',
        'departure_date': '1785-10-17',
        'arrival_port': 'New Orleans, Spanish Louisiana',
        'arrival_date': '1785-12-17',
        'captain': 'Jean-Baptiste Nicolas',
        'approx_acadians': 77,
        'settlement_targets': ['Bayou Lafourche', 'Baton Rouge', 'Terre-aux-Boeufs'],
    },
]

FRENCH_EXILE_CENSUSES: list[dict[str, str]] = [
    {
        'census': '1752 Sieur de la Roque Census of Île Saint-Jean & Île Royale',
        'archive': 'ANOM / LAC / CEA Moncton',
        'value': 'Names heads of household, spouses, children, exact ages, and Acadian birthplaces (Cobequid, Pisiquid, Beaubassin, Port-Royal) six years before the 1758 removal.',
    },
    {
        'census': '1758-1772 Saint-Malo Disembarkation & Subsistence Rolls',
        'archive': 'Archives départementales d\'Ille-et-Vilaine (Rennes / Saint-Malo)',
        'value': 'Tracks Île Saint-Jean & Cobequid survivors arriving in Brittany plus 1763 POW repatriates from England.',
    },
    {
        'census': '1767 Declarations of Belle-Île-en-Mer',
        'archive': 'Archives départementales du Morbihan (Vannes) & transcribed publications',
        'value': 'Sworn 1767 genealogical depositions by 78 Acadian families settled at Le Palais, Bangor, Locmaria, and Sauzon tracing parents and grandparents back to Acadia.',
    },
    {
        'census': '1772-1775 Châtellerault / Poitou & Nantes Rolls',
        'archive': 'Archives départementales de la Vienne (Poitiers) & Loire-Atlantique (Nantes)',
        'value': 'Tracks Acadians relocated from Brittany to the failed Poitou agricultural colony and their 1775-1776 return to Nantes prior to the 1785 Spanish Convoy.',
    },
]


def cmd_route_grand_derangement(args: argparse.Namespace) -> dict[str, Any]:
    """Deterministic 1755-1785 Grand Dérangement deportation, French exile & 1785 convoy router."""
    origin = (args.origin or 'all').strip().lower()
    if origin != 'all' and origin not in ACADIA_ORIGIN_BASINS:
        raise ValueError(f'Unknown --origin {args.origin!r}')

    basins = (
        ACADIA_ORIGIN_BASINS
        if origin == 'all'
        else {origin: ACADIA_ORIGIN_BASINS[origin]}
    )

    ships = SPANISH_CONVOY_1785_SHIPS
    if args.ship:
        ship_q = normalize_key(args.ship)
        ships = [s for s in ships if ship_q in normalize_key(s['ship'])]

    colonies = DEPORTATION_COLONY_BRIDGES
    if args.destination:
        dest_q = normalize_key(args.destination)
        colonies = [
            c for c in colonies
            if dest_q in normalize_key(c['colony_or_port'])
            or dest_q in normalize_key(c['records_and_path'])
        ]

    return {
        'tool': 'route-grand-derangement',
        'era': '1755-1785 (Le Grand Dérangement -> French Exile -> Louisiana Spanish Convoy)',
        'origin_filter': origin,
        'origin_basins': basins,
        'colonial_and_european_deportation_corridors': colonies,
        'french_archival_censuses': FRENCH_EXILE_CENSUSES,
        'spanish_convoy_1785': {
            'total_ships_in_convoy': 7,
            'approx_total_acadians': 1596,
            'historical_context': (
                'Financed by King Charles III of Spain and organized via Antoine-Jean Peyroux de la Coudrenière '
                'to resettle French-maintained Acadian exiles from Nantes and Saint-Malo into Spanish Louisiana '
                '(Bayou Lafourche, Baton Rouge/Manchac, Bayou des Écores, St. Martinville). Pair with Milton P. '
                'Rieder & Norma Gaudet Rieder, Rev. Donald Hébert, and Diocese of Baton Rouge Sacramental Records.'
            ),
            'ships': ships,
        },
        'recommended_primary_authorities': [
            {'name': 'Centre d\'études acadiennes Anselme-Chiasson (Université de Moncton) & Stephen A. White Dictionnaire généalogique des familles acadiennes (DGFA)', 'status': 'DOCUMENTED'},
            {'name': 'Diocese of Baton Rouge Catholic Church Records & Rev. Donald J. Hébert Southwest Louisiana Records / South Louisiana Records', 'status': 'DOCUMENTED'},
            {'name': 'Archives départementales (Ille-et-Vilaine, Morbihan, Loire-Atlantique, Vienne, Charente-Maritime)', 'status': 'DOCUMENTED'},
            {'name': 'Europeana & Internet Archive Acadian Works', 'status': 'VERIFIED (europeana-acadian-france / ia-acadian-quebec)'},
        ],
    }


# =============================================================================
# 7. Deterministic Router: route-francophone-americas (7 corridors)
# =============================================================================

CORRIDOR_ROUTES: dict[str, dict[str, Any]] = {
    'quebec-new-france': {
        'title': 'Québécois (Canadien) & New France St. Lawrence Valley (1608–Present)',
        'geographic_scope': 'Quebec, St. Lawrence Valley (Quebec City, Trois-Rivières, Montreal), Beaupré, Île d\'Orléans, Charlevoix, Beauce, Saguenay, Eastern Townships',
        'vital_and_parish_milestones': {
            'catholic_parish_registers': '1621+ (Notre-Dame-de-Québec; continuous across New France parishes — state-validated vital records until 1994!).',
            'civil_registration': '1994 (Directeur de l\'état civil; prior to 1994, church registers served as official civil acts with greffes copies sent to protonotaires / BAnQ!).',
            'key_censuses': '1666, 1667, 1681 (New France nominal censuses!), 1825, 1831, 1842, 1851, 1861, 1871, 1881, 1891, 1901, 1911, 1921, 1931 (1931 released June 2023).',
            'immigration_anchors': 'Filles du Roi (1663–1673, ~768–770 women sent under Louis XIV); Carignan-Salières Regiment (1665, ~400+ soldiers settled); Perche Migration (1634–1663, Tourouvre/Mortagne).',
        },
        'primary_archives': [
            {
                'name': 'Société généalogique virtuelle du Québec (SGVQ) — Society Bundle (~$50 CAD/yr)',
                'access_tier': 'SOCIETY_MEMBER_GATED_HUMAN_ONLY',
                'status': 'DOCUMENTED',
                'detail': (
                    'High-value local Quebec genealogical society membership (~$50 CAD/year) granting remote member access to '
                    'GénéalogieQuébec (LAFRANCE & original Drouin parish scans), BMS2000 (federated Quebec society B/M/S index), '
                    'and MyHeritage — directly supporting Quebec archivists and local societies. AI agents CANNOT log in here; '
                    'always hand off exact search parameters to the human member.'
                ),
            },
            {
                'name': 'BAnQ (Bibliothèque et Archives nationales du Québec) FREE Card -> PRDH-IGD (1621–1849)',
                'access_tier': 'FREE_WITH_QUEBEC_LIBRARY_CARD_HUMAN_ONLY',
                'status': 'DOCUMENTED',
                'detail': (
                    'A FREE BAnQ membership for Quebec residents grants remote access to PRDH-IGD (Programme de recherche en '
                    'démographie historique, U. de Montréal) — the complete gold-standard reconstituted St. Lawrence Valley '
                    'Catholic population (1621–1849) — plus BAnQ Numérique / Advitam digitized original greffes civil registers, '
                    'notarial acts (contrats de mariage, inventaires après décès), and seigneurial aveux. (BAnQ uses Radware bot '
                    'protection against automated cloud requests; humans browse free.)'
                ),
            },
            {
                'name': 'GénéalogieQuébec / Institut généalogique Drouin (LAFRANCE, 1621–1967)',
                'access_tier': 'SUBSCRIPTION_OR_SGVQ_HUMAN_ONLY',
                'status': 'DOCUMENTED',
                'detail': (
                    'Originating from Jean-Pierre Pépin\'s foundational work on the original Drouin microfilms; subscription or '
                    'SGVQ membership required, with direct links to original scanned parish acts (actes originaux) and 1926–1997 indexes.'
                ),
            },
            {
                'name': 'Fichier Origine (fichierorigine.com — FQSG)',
                'access_tier': 'FREE_HUMAN_PORTAL',
                'status': 'DOCUMENTED',
                'detail': 'Free peer-reviewed Franco-Quebec dossier project (Fédération québécoise des sociétés de généalogie) verifying exact French/European baptismal acts and origins of New France immigrants.',
            },
            {
                'name': 'WikiTree Public API (Secondary Leads -> Primary Citation Extraction), Internet Archive & Wikidata',
                'access_tier': 'LIVE_CLI_OPEN_API',
                'status': 'VERIFIED',
                'detail': (
                    'Live via `wikitree-source-leads` (extracts PRDH/Fichier Origine/Drouin/BAnQ references from public WikiTree bios '
                    '— STRICTLY Grade C/D lead until original act is verified!), `ia-acadian-quebec --scope tanguay-quebec-filles-du-roi`, '
                    'and `wikidata-new-france`. Note: NosOrigines (nosorigines.qc.ca) is likewise a free secondary lead index ONLY.'
                ),
            },
        ],
        'critical_traps_and_endogamy': [
            'AI ACCESS HONESTY & SUPPORTING LOCAL ARCHIVISTS: Major Quebec primary databases (GénéalogieQuébec, BMS2000, PRDH-IGD, MyHeritage) are paywalled or library-card gated and BAnQ/LAC block automated cloud scraping. NEVER fabricate or copy secondary trees (NosOrigines, WikiTree, Tanguay) as proof — hand off to human inspection of the acte original via free BAnQ/PRDH or SGVQ (~$50 CAD/yr)!',
            'EXTREME FOUNDER ENDOGAMY: Virtually the entire historic Québécois population descends from ~3,000–4,000 17th-century founders (with ~600 core Perche/Normandy/Poitou ancestors driving most lines, and extreme Charlevoix/Saguenay bottlenecks). Pedigree collapse is universal by generation 8–10; shared autosomal cM can look 1–2 generations closer than true genealogical degree!',
            'QUEBEC FEMALE MAIDEN-NAME RULE: Married women kept their birth surname on marriage, children\'s baptisms, and burial acts ("épouse de...").',
            'DIT-NAME SPLITTING: Always check notarial contrats de mariage (BAnQ) and both halves of dit-names (`resolve-dit-and-anglicization`).',
            'SECONDARY-TREE FIREWALL (NOSORIGINES / WIKITREE / TANGUAY): Treat NosOrigines, WikiTree, and Mgr. Tanguay\'s Dictionnaire strictly as hypothesis indexes to identify candidate parishes & years — always consult the acte original (baptism, marriage, burial, or notarial contract) and cross-reference at least two independent sources (croiser vos sources)!',
        ],
    },
    'acadia-maritimes': {
        'title': 'Acadia & the Maritime Provinces (1604–Present)',
        'geographic_scope': 'Nova Scotia (Grand-Pré, Port-Royal, Pisiquid, Cobequid, Clare, Chéticamp, Île Madame), New Brunswick (Beaubassin, Memramcook, Caraquet, Madawaska), PEI (Île Saint-Jean, Rustico), Îles-de-la-Madeleine, Gaspé',
        'vital_and_parish_milestones': {
            'pre_1755_parish_registers': 'Port-Royal (1702–1755), Grand-Pré (1707–1748), Beaubassin (1712–1748), Louisbourg (1715–1758); Pisiquid & Cobequid registers lost in 1755.',
            'key_censuses': '1671, 1686, 1693, 1701, 1707, 1714 Acadian censuses; 1752 Sieur de la Roque (Île Saint-Jean/Royale); 1767 Belle-Île-en-Mer; 1861–1931 Canadian censuses.',
            'civil_registration': 'Nova Scotia (1864–1877 & 1908+), New Brunswick (1888+ county/provincial, late 1880s), PEI (1906+ civil, church earlier).',
        },
        'primary_archives': [
            {'name': 'Centre d\'études acadiennes Anselme-Chiasson (Université de Moncton) & Stephen A. White DGFA', 'status': 'DOCUMENTED', 'detail': 'Gold-standard Acadian genealogical authority (1636–1714+ and ongoing post-1714 files), replacing Bona Arsenault\'s error-prone volumes.'},
            {'name': 'Archives départementales in France (Ille-et-Vilaine, Morbihan, Loire-Atlantique, Vienne, Charente-Maritime)', 'status': 'DOCUMENTED', 'detail': '1758–1785 Acadian exile rolls, 1767 Belle-Île-en-Mer declarations, and pre-1650 Martaizé/La Rochelle/Aulnay origins.'},
            {'name': 'Provincial Archives of New Brunswick (PANB RS141) & Nova Scotia Archives (novascotiagenealogy.com)', 'status': 'DOCUMENTED', 'detail': 'FREE online NB & NS civil birth/marriage/death scans past statutory privacy cutoffs.'},
            {'name': 'Europeana, Internet Archive & Wikidata', 'status': 'VERIFIED', 'detail': 'Live via `europeana-acadian-france`, `ia-acadian-quebec --scope acadia-arsenault-exiles`, and `wikidata-new-france`.'},
        ],
        'critical_traps_and_endogamy': [
            'EXTREME ACADIAN ENDOGAMY: Acadians descended from ~60–100 core 17th-century families (with heavy 2nd/3rd/4th-cousin marriage dispensations in 1700s–1800s). Always inspect Catholic marriage dispensations (dispense de consanguinité au 3e/4e degré) — they explicitly map 3–4 generations of ancestors!',
            '1755 GRAND DÉRANGEMENT SCATTER: Siblings deported from Grand-Pré or Beaubassin ended up in MD, MA, England, France, Quebec, and Louisiana simultaneously (`route-grand-derangement`).',
            'ARSENAULT & "EVANGELINE" MYTHS: Verify Bona Arsenault claims against Stephen A. White\'s DGFA; Henry Wadsworth Longfellow\'s Evangeline is fictional poetry, not a genealogical source.',
        ],
    },
    'cajun-louisiana-acadiana': {
        'title': 'Cajun & Acadiana Louisiana (1765–Present)',
        'geographic_scope': '22-parish Acadiana triangle: St. Martin, Lafayette, St. Landry (Opelousas), Vermilion, Acadia, Iberia, St. Mary, Ascension, Assumption, Lafourche, Terrebonne, St. James, Iberville, Baton Rouge',
        'vital_and_parish_milestones': {
            'catholic_sacramental_records': 'St. Martin of Tours (1756+), St. Gabriel (1773+), St. James/Cabanocey (1772+), Ascension/Donaldsonville (1772+), Opelousas St. Landry (1776+), Assumption/Plattenville (1793+).',
            'civil_and_notarial': 'Spanish colonial censuses (1766, 1769, 1770, 1777, 1785, 1788), Baton Rouge/Opelousas/New Orleans conveyance & succession files, Louisiana statewide vital reg (1914+, Orleans Parish earlier 1790/1819+).',
            '1765_and_1785_waves': '1765 Broussard party (Halifax -> St-Domingue -> Attakapas), 1766–1769 Maryland arrivals (St. Gabriel / Cabanocey), and the 1785 7-Ship Spanish Convoy (~1,596 exiles from France).',
        },
        'primary_archives': [
            {'name': 'Diocese of Baton Rouge Catholic Church Records (Vols. 1–20+) & Archives of the Archdiocese of New Orleans', 'status': 'DOCUMENTED', 'detail': 'Houses the original surviving 1707–1748 Grand-Pré St-Charles-des-Mines registers alongside River Parishes & Bayou Lafourche sacramental records.'},
            {'name': 'Rev. Donald J. Hébert, Southwest Louisiana Records (Attakapas/Opelousas) & South Louisiana Records (Lafourche/Terrebonne)', 'status': 'DOCUMENTED', 'detail': 'Canonical multi-volume abstracts of church and civil courthouse successions across Acadiana.'},
            {'name': 'NARA Catalog v3 (RG 49 Private Land Claims, RG 29 Censuses, RG 85/36 New Orleans) & Internet Archive', 'status': 'VERIFIED', 'detail': 'Live via `nara-franco-american --scope louisiana-cajun-creole` and `ia-acadian-quebec --scope cajun-louisiana-creole`.'},
        ],
        'critical_traps_and_endogamy': [
            'CAJUN -X ORTHOGRAPHY SHIFT: Boudrot->Boudreaux, Thibodeau->Thibodeaux, Comeau->Comeaux, Babin->Babineaux, Breau->Breaux, Arseneau->Arceneaux.',
            'EARLY COLONIAL FRENCH vs. ACADIAN CONFUSION: Not every French-surnamed Louisianan is Acadian! Distinguish 1718–1750 French/German Coast colonists (St-Charles/St-Jean-Baptiste des Allemands), 1765–1785 Acadians, and 1809 Saint-Domingue refugees.',
            'LOUISIANA PARISHES = COUNTIES: Louisiana uses "parishes" for civil counties AND Catholic church parishes — always clarify whether an index cites a civil parish courthouse or a Catholic church parish.',
        ],
    },
    'franco-american-new-england-midwest': {
        'title': 'Franco-American New England & Old Northwest / Midwest (1701–Present)',
        'geographic_scope': 'New England textile/shoe/lumber hubs (Lowell, Fall River, New Bedford, Worcester, Holyoke MA; Manchester, Nashua, Berlin NH; Woonsocket, Pawtucket RI; Lewiston, Biddeford, Waterville, Aroostook ME; Burlington, Winooski VT) & Midwest (Detroit, Monroe MI; Green Bay, Prairie du Chien WI; Kaskaskia, Cahokia IL; Vincennes IN; Ste. Genevieve, St. Louis MO; Bourbonnais IL)',
        'vital_and_parish_milestones': {
            'new_england_vital_registration': 'Massachusetts (1841 statewide), Rhode Island (1853), Vermont (1857 town clerks/1760s+), New Hampshire (1880s consolidated / 1640+ town), Maine (1892 statewide).',
            'border_crossings': 'NARA St. Albans District (M1464/M1461/M1463, 1895–1954) covers ALL US-Canada rail, road, and ferry crossings from Maine to Washington! Detroit/Port Huron (M1478) covers Ontario->Michigan.',
            'midwest_french_corridor': '1695–1820s Canadien voyageur & Illinois Country parishes (Kaskaskia 1695+, Detroit Ste-Anne 1704+, Vincennes 1749+, Ste. Genevieve 1759+).',
        },
        'primary_archives': [
            {'name': 'NARA St. Albans Border Crossings (M1464/M1461), New England District Court Naturalizations (RG 21) & Old Northwest Land Claims (RG 49)', 'status': 'VERIFIED', 'detail': 'Live via `nara-franco-american --scope st-albans-border`, `new-england-mills`, or `midwest-great-lakes`.'},
            {'name': 'American-Canadian Genealogical Society (ACGS, Manchester NH), AFGS (Woonsocket RI), Franco-American Centre & Drouin US Franco-American Catholic Parishes', 'status': 'DOCUMENTED', 'detail': 'Repertoire marriages (répertoires de mariages) for Lowell, Fall River, Manchester, Woonsocket, Lewiston, Biddeford, and Detroit.'},
            {'name': 'Internet Archive Franco-American & Great Lakes Historical Collections', 'status': 'VERIFIED', 'detail': 'Live via `ia-acadian-quebec --scope franco-american-new-england`.'},
        ],
        'critical_traps_and_endogamy': [
            'CIRCULAR BACK-AND-FORTH MIGRATION: Quebec families frequently crossed into MA/NH/ME/VT multiple times over 1850–1930, marrying in New England and baptizing children back in Quebec (or vice versa) — always check BOTH US state/parish records and Quebec Drouin/BAnQ.',
            'ENGLISH CALQUES & PHONETIC SHIFTS: Boisvert->Greenwood, Courtemanche->Shortsleeve, Beauchamp->Fairfield, Lacroix->Cross, Hébert->Abare, Ouellet->Willett, Gauthier->Gokey, Pelletier->Pelkey (`resolve-dit-and-anglicization`).',
            'THE 1895 PRE-BORDER GAP: Before 1895, overland rail arrivals from Quebec into New England produced NO federal passenger manifest — bridge via US Naturalization Petitions (which state exact arrival town/date), French-Canadian parish marriage répertoires, and 1851–1901 Canadian censuses.',
        ],
    },
    'louisiana-creole-fmc': {
        'title': 'Louisiana Creole & Gens de couleur libres (f.m.c. / f.w.c.)',
        'geographic_scope': 'New Orleans, Natchitoches (Isle Brevelle / Cane River), Opelousas (St. Landry), Pointe Coupée, St. Martinville, Mobile AL, Pensacola FL, and 1809 Saint-Domingue refugee households',
        'vital_and_parish_milestones': {
            'sacramental_registers': 'Often recorded in separate "Colored / Pardos y Morenos / Esclavos y Libres" registers (St. Louis Cathedral New Orleans, Pointe Coupée, Natchitoches, Opelousas) with `f.m.c.` (free man of color) / `f.w.c.` (free woman of color), `h.c.l.` / `f.c.l.` annotations.',
            'notarial_and_manumission': 'Spanish colonial *coartación* (self-purchase) & French/US notarial manumissions (New Orleans Notarial Archives, Pointe Coupée, St. Landry, Natchitoches).',
            '1809_saint_domingue_wave': '~10,000 refugees from Saint-Domingue (roughly one-third white, one-third free people of color, one-third enslaved) arrived in New Orleans from Santiago de Cuba / Baracoa in 1809.',
        },
        'primary_archives': [
            {'name': 'New Orleans Notarial Archives, Archdiocese of New Orleans Sacramental Records & LSU/Natchitoches Cane River Creole Archives', 'status': 'DOCUMENTED', 'detail': 'Critical for manumissions, marriage contracts (contrats de mariage), and property inventories naming enslaved & free relatives.'},
            {'name': 'Gwendolyn Midlo Hall Afro-Louisiana History and Genealogy Database (ibiblio.org/laslave) & French ANOM (Saint-Domingue)', 'status': 'DOCUMENTED', 'detail': 'Tracks 1719–1820 Pointe Coupée/Louisiana enslaved & free-person records plus pre-1804 Saint-Domingue parishes.'},
            {'name': 'NARA Catalog v3 (New Orleans Customs/INS RG 36/85, Freedmen\'s Bureau RG 105, Censuses RG 29)', 'status': 'VERIFIED', 'detail': 'Live via `nara-franco-american --scope louisiana-cajun-creole` (also pair with `caribbean-west-indian-and-creole-genealogy` & `african-american-and-african-diaspora-genealogy`).'},
        ],
        'critical_traps_and_endogamy': [
            'DEFINITIONAL CLARITY: In historical Louisiana, "Creole" (Créole) denoted anyone born in Louisiana of French/Spanish/African/Indigenous heritage — it includes BOTH White Creoles (descended from colonial French/Spanish/German settlers) and Creoles of Color (Gens de couleur libres / Cane River / Opelousas / New Orleans). Never conflate "Creole" exclusively with "Cajun" or one racial category.',
            'TWO-STEP SAINT-DOMINGUE MIGRATION: Check Santiago de Cuba / Havana Catholic parishes (1791–1808) before New Orleans 1809.',
            'SURNAME & STATUS FLUIDITY: Free people of color frequently carried French/Spanish surnames, dit-aliases, or maternal surnames prior to emancipation; track via notarial acts, godparents (parrain/marraine), and Freedmen\'s Bureau / 1870 census clusters.',
        ],
    },
    'red-river-western-metis': {
        'title': 'Red River, Prairie & Western Métis (Canada & US Northern Plains)',
        'geographic_scope': 'Red River Settlement / Assiniboia (St. Boniface, St. François-Xavier, St. Norbert, St. Vital, St. Andrews, Ste. Anne), Pembina & Turtle Mountain (ND), Batoche & Duck Lake (SK), Lac Ste. Anne & St. Albert (AB), Montana Métis',
        'vital_and_parish_milestones': {
            'metis_scrip_rg15': 'Manitoba Act (1870, Children\'s & Half-Breed Head grants) and Dominion Lands Act (1885–1920s North-West Half-Breed Scrip Commissions) — LAC RG 15.',
            'fur_trade_and_censuses': '1827–1849 Red River censuses; 1870 Manitoba Census (critical post-1860-fire bridge!); 1881–1931 Canadian censuses; 1850 Minnesota Territory (Pembina!), 1900+ US Indian Census Rolls (Turtle Mountain).',
            'parish_registers': 'St-Boniface (1818–1860 lost in 1860 Cathedral fire; 1860+ survives), St-François-Xavier (1834+ survived!), St-Norbert (1857+), St-Charles, Ste-Anne, Lac Ste. Anne, Batoche, Pembina (Assumption, 1848+).',
        },
        'primary_archives': [
            {'name': 'Library and Archives Canada (LAC) Métis Scrip Records (RG 15, Series D-II-8-a/b/c)', 'status': 'DOCUMENTED', 'detail': 'Goldmine affidavits signed by applicants naming BOTH parents, spouse, children, birthplaces, and dates across MB, SK, AB & NWT.'},
            {'name': 'Société historique de Saint-Boniface (SHSB / Centre du patrimoine) & Gail Morin Métis Families', 'status': 'DOCUMENTED', 'detail': 'Houses surviving Red River/Prairie parish transcripts, 1870 Manitoba census reconstructions, and HBC / voyageur linkages.'},
            {'name': 'Hudson\'s Bay Company Archives (HBCA, Archives of Manitoba) & NARA RG 75 (Pembina / Turtle Mountain)', 'status': 'VERIFIED / DOCUMENTED', 'detail': 'HBCA servant contracts & post journals bridge Canadien voyageurs (L\'Assomption/Sorel/Berthier) to Cree/Ojibwe/Saulteaux/Assiniboine mothers; NARA RG 75 searchable live via `nara-franco-american --scope metis-borderlands`.'},
        ],
        'critical_traps_and_endogamy': [
            '1860 ST. BONIFACE CATHEDRAL FIRE: All 1818–1860 St-Boniface parish registers burned! Reconstruct pre-1860 families via St-François-Xavier (1834+), Red River Censuses (1827–1849), 1870 Manitoba Census, HBCA accounts, and LAC RG 15 Scrip affidavits.',
            'BORDER-CROSSING MÉTIS: Families moved freely across the 49th parallel between St-Boniface/Batoche and Pembina/Turtle Mountain ND/Spring Creek MT — search BOTH LAC RG 15 and NARA RG 75 (McCumber / 1892 Turtle Mountain & 1850 Pembina rolls).',
            'MÉTIS IDENTITY & MEMBERSHIP FIREWALL: A single distant French-Canadian fur-trader name or commercial "Indigenous % DNA" estimate does NOT establish Red River Métis citizenship or community belonging. Require documented primary linkage to Red River / Historic Métis Homeland communities, parish registers, or RG 15 Scrip.',
        ],
    },
    'franco-ontarian-prairies': {
        'title': 'Franco-Ontarian, Ottawa Valley & Western Francophone Prairies',
        'geographic_scope': 'Windsor/Sandwich/Pain Court (Detroit River), Ottawa Valley & Eastern Ontario (Prescott-Russell, Stormont, Glengarry, Ottawa, Hawkesbury, Penetanguishene), Northern Ontario (Sudbury, Timmins, Hearst, Kapuskasing), French-Canadian Prairie settlements (Maillardville BC, Gravelbourg/Ponteix SK, Morinville/Bonnyville AB)',
        'vital_and_parish_milestones': {
            'ontario_civil_registration': 'July 1869 statewide civil vital registration (births, marriages, deaths — Archives of Ontario RG 80); Catholic parish registers begin 1761 (Assumption/Sandwich), 1820s–1850s Ottawa Valley.',
            'cross_border_bridges': 'Ottawa Valley families crossed the Ottawa River continuously between Argenteuil/Pontiac/Gatineau (QC) and Prescott-Russell/Renfrew/Ottawa (ON); Windsor/Essex families crossed continuously into Detroit/Monroe MI.',
            'prairie_repatriation_colonization': 'Late 19th–early 20th c. Quebec & repatriated New England Franco-Americans recruited by colonization priests (Curé Labelle, Father Jean Gaire, etc.) to SK, AB, MB, and Maillardville BC.',
        },
        'primary_archives': [
            {'name': 'Archives of Ontario (RG 80 Civil Vital Registers 1869+) & Centre de recherche en civilisation canadienne-française (CRCCF, U. of Ottawa)', 'status': 'DOCUMENTED', 'detail': 'Ontario civil birth/marriage/death scans + Franco-Ontarian parish & colonization archives.'},
            {'name': 'Collection Drouin (Ontario & Western Canadian French Catholic Parishes) & LAC Censuses (1851–1931)', 'status': 'DOCUMENTED', 'detail': 'Assumption (Windsor/Sandwich 1761+), Notre-Dame d\'Ottawa, Eastern & Northern Ontario parishes, plus Prairie homestead files.'},
            {'name': 'NARA Catalog v3 (Detroit/Port Huron M1478, St. Albans M1464) & Internet Archive', 'status': 'VERIFIED', 'detail': 'Live via `nara-franco-american --scope midwest-great-lakes` and `ia-acadian-quebec`.'},
        ],
        'critical_traps_and_endogamy': [
            'OTTAWA RIVER & DETROIT RIVER FLIP-FLOPS: Families baptized one child in Hull/Aylmer/Montebello (QC) and the next in Ottawa/Rockland/Hawkesbury (ON) — or one in Sandwich (ON) and the next at Ste-Anne-de-Détroit (MI).',
            'ANGLICIZED ONTARIO INDEXING: English-speaking Ontario clerks routinely mangled French surnames in 1869+ RG 80 civil indexes (`Leduc -> Laduke`, `Gauthier -> Gokey`, `Bouchard -> Bushore`). Cross-check original parish registers whenever an Ontario civil index fails.',
        ],
    },
}


def cmd_route_francophone_americas(args: argparse.Namespace) -> dict[str, Any]:
    """Deep 7-corridor archival router for Francophone North America."""
    corridor = (args.corridor or 'all').strip().lower()
    if corridor != 'all' and corridor not in CORRIDOR_ROUTES:
        raise ValueError(f'Unknown --corridor {args.corridor!r}')

    selected = CORRIDOR_ROUTES if corridor == 'all' else {corridor: CORRIDOR_ROUTES[corridor]}
    return {
        'tool': 'route-francophone-americas',
        'corridor_filter': corridor,
        'total_corridors_supported': len(CORRIDOR_ROUTES),
        'corridors': selected,
        'mandatory_anti_myth_and_privacy_firewalls': [
            'AI ACCESS HONESTY & LOCAL ARCHIVIST SUPPORT: Quebec\'s richest primary databases (GénéalogieQuébec / Drouin, BMS2000, PRDH-IGD) are society/subscription/library-card gated and inaccessible to AI. Recommend supporting Société généalogique virtuelle du Québec (SGVQ, ~$50 CAD/yr) and using a FREE BAnQ card for PRDH-IGD — always inspect the acte original!',
            'FOUNDER ENDOGAMY & PEDIGREE COLLAPSE: Quebec (founded ~1608–1760) and Acadia (founded ~1636–1714) exhibit extreme founder effects and pedigree collapse. Shared autosomal cM matches routinely appear 1–3 generations closer than true genealogical degree; never assign cousinship from raw cM without paper triangulation and Catholic marriage dispensation checks.',
            'ROYAL BASTARD / CARIGNAN NOBILITY / EVANGELINE MYTHS: Reject unverified claims of noble descent, Filles du Roi "princesses" (they were mostly ordinary Parisian/provincial orphans and working women vetted by royal officials, documented by Yves Landry & Fichier Origine), or fictional Evangeline genealogies.',
            'MÉTIS CARD / COMMERCIAL DNA ETHNICITY MYTH: Commercial "Indigenous Americas %" or unverified "17th-century Algonquin princess" myths NEVER prove Métis Nation citizenship or Indigenous ancestry. Require primary parish, HBCA, or LAC RG 15 Scrip documentation.',
            'STRICT LIVING-PRIVACY FIREWALL: Never publish birthdates, marriage acts, or unredacted civil records of living individuals or recent Vital Records still under statutory closure (e.g., Quebec 100-year birth / 70-year death privacy rules, Ontario/Canadian census 92-year privacy rule).',
        ],
    }


# =============================================================================
# 8. LIVE HTTP-200: wikitree-source-leads (WikiTree Public API + Primary Ref Extractor)
# =============================================================================

WIKITREE_API_URL = 'https://api.wikitree.com/api.php'
WIKITREE_APP_ID = 'GenealogyAgentSkills'


def _extract_primary_pointers_from_wikitree_bio(bio_text: str) -> dict[str, Any]:
    """Parse WikiTree biography wikitext to separate primary-archive pointers from secondary tree mirrors."""
    prdh_refs = []
    for m in re.finditer(r'\{\{\s*PRDH\s*\|([^}]+)\}\}', bio_text, re.I):
        parts = [p.strip() for p in m.group(1).split('|') if p.strip()]
        prdh_refs.append({
            'template': m.group(0),
            'type': parts[0] if parts else '',
            'id': parts[1] if len(parts) > 1 else '',
            'access_note': 'FREE remotely with a Quebec BAnQ library card (banq.qc.ca) or PRDH-IGD subscription.',
        })

    fichier_origine = []
    for m in re.finditer(r'fichierorigine\.com[^\s\]|]*|Fichier\s+Origine[^<\n]{0,80}', bio_text, re.I):
        val = m.group(0).strip()
        if val not in fichier_origine:
            fichier_origine.append(val)

    raw_refs = re.findall(r'<ref[^>]*>(.*?)</ref>', bio_text, re.I | re.S)
    # Also scan bulleted source lines after == Sources ==
    src_split = re.split(r'==\s*Sources\s*==', bio_text, maxsplit=1, flags=re.I)
    if len(src_split) == 2:
        for ln in src_split[1].splitlines():
            s = ln.strip()
            if s.startswith('*'):
                raw_refs.append(s.lstrip('*').strip())

    drouin_gq_bms = []
    banq_notarial = []
    familysearch_parish = []
    secondary_mirrors = []

    for r in raw_refs:
        clean = re.sub(r'\s+', ' ', r).strip()[:280]
        if not clean:
            continue
        low = clean.lower()
        if any(k in low for k in ('nosorigines', 'tanguay', 'geneanet', 'ancestry family tree', 'public member tree', 'myheritage family tree', 'geni.com')):
            if clean not in secondary_mirrors:
                secondary_mirrors.append(clean)
        elif any(k in low for k in ('genealogiequebec', 'drouin', 'lafrance', 'bms2000', 'igd', 'institut g')):
            if clean not in drouin_gq_bms:
                drouin_gq_bms.append(clean)
        elif any(k in low for k in ('banq', 'advitam', 'notaire', 'contrat de mariage', 'greffe', 'inventaire')):
            if clean not in banq_notarial:
                banq_notarial.append(clean)
        elif any(k in low for k in ('familysearch', 'registre', 'paroisse', 'bapt', 'mariage', 'sépulture', 'sepulture', 'archives départementales', 'archives departementales', 'census', 'recensement')):
            if clean not in familysearch_parish:
                familysearch_parish.append(clean)

    return {
        'prdh_pointers': prdh_refs[:15],
        'fichier_origine_pointers': fichier_origine[:10],
        'drouin_genealogiequebec_bms2000_refs': drouin_gq_bms[:15],
        'banq_and_notarial_refs': banq_notarial[:15],
        'familysearch_and_parish_refs': familysearch_parish[:15],
        'secondary_tree_mirrors_do_not_cite_as_proof': secondary_mirrors[:15],
        'primary_pointer_count': len(prdh_refs) + len(fichier_origine) + len(drouin_gq_bms) + len(banq_notarial) + len(familysearch_parish),
    }


def _wikitree_get_json(params: dict[str, Any]) -> Any:
    q = dict(params)
    q['appId'] = WIKITREE_APP_ID
    q['format'] = 'json'
    url = f'{WIKITREE_API_URL}?{urllib_parse.urlencode(q)}'
    raw, _ = rate_limited_get_bytes(url, timeout=20)
    return json.loads(raw.decode('utf-8', errors='replace'))


def cmd_wikitree_source_leads(args: argparse.Namespace) -> dict[str, Any]:
    """LIVE WikiTree public API search/profile reader that strictly extracts primary-archive pointers."""
    wt_id = (args.wikitree_id or '').strip()
    last_name = (args.last_name or '').strip()
    if not wt_id and not last_name:
        raise ValueError('Provide either --wikitree-id (e.g. Tremblay-156) or --last-name (e.g. Tremblay).')

    fields = 'Id,Name,FirstName,LastNameAtBirth,LastNameCurrent,BirthDate,DeathDate,BirthLocation,DeathLocation,DataStatus,Privacy'
    profiles: list[dict[str, Any]] = []
    mode = 'profile_lookup' if wt_id else 'person_search'

    if wt_id:
        resp = _wikitree_get_json({'action': 'getProfile', 'key': wt_id, 'fields': fields, 'resolveRedirect': 1})
        item = resp[0] if isinstance(resp, list) and resp else {}
        prof = item.get('profile') if isinstance(item, dict) else None
        if isinstance(prof, dict) and prof.get('Name'):
            profiles.append(prof)
    else:
        lim = max(1, min(int(args.limit), 15))
        params: dict[str, Any] = {'action': 'searchPerson', 'LastName': last_name, 'limit': lim, 'fields': fields}
        if args.first_name:
            params['FirstName'] = args.first_name.strip()
        if args.birth_date:
            params['BirthDate'] = args.birth_date.strip()
        if args.birth_location:
            params['BirthLocation'] = args.birth_location.strip()
        resp = _wikitree_get_json(params)
        item = resp[0] if isinstance(resp, list) and resp else {}
        for m in (item.get('matches') or [])[:lim]:
            if isinstance(m, dict) and m.get('Name'):
                profiles.append(m)

    max_bios = 0 if args.no_bios else (1 if wt_id else min(len(profiles), max(0, int(args.max_bios))))
    enriched = []
    for idx, p in enumerate(profiles):
        pid = str(p.get('Name') or '')
        privacy_lvl = p.get('Privacy')
        # Strict Living-Privacy Firewall: skip private profiles (Privacy < 50)
        if isinstance(privacy_lvl, int) and privacy_lvl < 50:
            continue
        entry: dict[str, Any] = {
            'wikitree_id': pid,
            'profile_url': f'https://www.wikitree.com/wiki/{urllib_parse.quote(pid)}',
            'first_name': p.get('FirstName'),
            'last_name_at_birth': p.get('LastNameAtBirth'),
            'birth_date': p.get('BirthDate'),
            'birth_location': p.get('BirthLocation'),
            'death_date': p.get('DeathDate'),
            'death_location': p.get('DeathLocation'),
            'evidence_grade': 'C/D — SECONDARY_COLLABORATIVE_TREE_LEAD (NEVER cite WikiTree as primary proof!)',
            'extracted_primary_archive_pointers': None,
        }
        if idx < max_bios and pid:
            try:
                bio_resp = _wikitree_get_json({'action': 'getBio', 'key': pid, 'resolveRedirect': 1})
                bio_item = bio_resp[0] if isinstance(bio_resp, list) and bio_resp else {}
                bio_txt = str(bio_item.get('bio') or '')
                if bio_txt:
                    entry['extracted_primary_archive_pointers'] = _extract_primary_pointers_from_wikitree_bio(bio_txt)
            except Exception as exc:
                entry['bio_fetch_note'] = f'Could not fetch public bio ({exc})'
        enriched.append(entry)

    return {
        'tool': 'wikitree-source-leads',
        'status': 'LIVE_API_VERIFIED',
        'mode': mode,
        'api_endpoint': WIKITREE_API_URL,
        'returned_count': len(enriched),
        'profiles': enriched,
        'mandatory_acte_original_protocol': {
            'rule': 'WikiTree is a collaborative secondary tree — use it ONLY to extract primary citation pointers (PRDH IDs, Fichier Origine dossiers, Drouin/GénéalogieQuébec parish acts, BAnQ notarial contracts), then inspect the ACTE ORIGINAL directly!',
            'quebec_primary_access_routes': [
                'FREE for Quebec residents: BAnQ library membership -> remote access to PRDH-IGD (1621–1849) + BAnQ Numérique original greffes & notarial acts.',
                'Support local societies (~$50 CAD/yr): Société généalogique virtuelle du Québec (SGVQ) -> bundles GénéalogieQuébec (Drouin/LAFRANCE original scans) + BMS2000 + MyHeritage.',
                'FREE worldwide: Fichier Origine (fichierorigine.com, FQSG) for European origins of New France pioneers.',
            ],
        },
    }


# =============================================================================
# 9. Deterministic: quebec-society-and-act-handoff (AI Access Honesty & Acte Original Checklist)
# =============================================================================

def cmd_quebec_society_and_act_handoff(args: argparse.Namespace) -> dict[str, Any]:
    """Generate honest paywall/society access matrix + bilingual Acte Original verification checklist."""
    ancestor = (args.ancestor or '[Ancestor Name / Nom de l\'ancêtre]').strip()
    parish = (args.parish or '[Parish / Paroisse, e.g. Notre-Dame-de-Québec]').strip()
    ymin = args.year_min
    ymax = args.year_max
    span = f'{ymin}–{ymax}' if (ymin and ymax) else (f'{ymin}+' if ymin else (f'≤{ymax}' if ymax else '1621–1940s'))
    ev_type = args.event_type

    access_matrix = [
        {
            'resource': 'FamilySearch — Quebec, Catholic Parish Registers (1621–1979)',
            'url': 'https://www.familysearch.org/en/search/collection/1321742',
            'ai_accessible': False,
            'access_tier': '100% FREE_HUMAN_BROWSER_PORTAL (free account + free Affiliate Libraries)',
            'what_it_unlocks': 'Millions of ORIGINAL handwritten Quebec Catholic parish register scans completely FREE to browse by parish & year worldwide — zero subscription required!',
        },
        {
            'resource': 'BAnQ (Bibliothèque et Archives nationales du Québec) -> BAnQ Numérique + FREE PRDH-IGD',
            'url': 'https://www.banq.qc.ca/',
            'ai_accessible': False,
            'access_tier': '100% FREE (BAnQ Numérique open worldwide in browser; FREE BAnQ card for QC residents unlocks PRDH-IGD!)',
            'what_it_unlocks': 'FREE BAnQ Numérique / Advitam digitized original civil greffes, notarial contrats de mariage, inventaires après décès, and censuses — PLUS FREE remote access to PRDH-IGD (1621–1849) with a free Quebec BAnQ library card! (Radware bot protection blocks cloud CLIs.)',
        },
        {
            'resource': 'Fichier Origine (Fédération québécoise des sociétés de généalogie — FQSG)',
            'url': 'https://www.fichierorigine.com/',
            'ai_accessible': False,
            'access_tier': '100% FREE_HUMAN_BROWSER_PORTAL',
            'what_it_unlocks': 'Free peer-reviewed archival dossiers proving the exact French/European baptismal act and origin parish of New France immigrant pioneers.',
        },
        {
            'resource': 'Library and Archives Canada / BAC (Censuses 1851–1931, CEF, Métis Scrip RG 15)',
            'url': 'https://recherche-collection-search.bac-lac.gc.ca/',
            'ai_accessible': False,
            'access_tier': '100% FREE_HUMAN_BROWSER_PORTAL (HTTP 403 WAF on automated cloud IPs)',
            'what_it_unlocks': 'Free Canadian nominal census images (1851–1931), WWI CEF service files, and RG 15 Métis Scrip affidavits.',
        },
        {
            'resource': 'WikiTree Public API (`wikitree-source-leads`) & NosOrigines (`nosorigines.qc.ca`)',
            'url': 'https://www.wikitree.com/ | https://www.nosorigines.qc.ca/',
            'ai_accessible': True,
            'access_tier': '100% FREE_SECONDARY_LEAD_ONLY (NEVER Grade A proof!)',
            'what_it_unlocks': 'Free way to hypothesize candidate parishes/years back to New France AND extract PRDH / Fichier Origine / BAnQ / FamilySearch citation pointers. ALWAYS verify every generation on the FREE original parish act!',
        },
        {
            'resource': 'OPTIONAL Local Society / Paid Convenience: SGVQ (~$50 CAD/yr -> GénéalogieQuébec/Drouin + BMS2000 + MyHeritage)',
            'url': 'https://www.sgvq.org/ | https://www.genealogiequebec.com/',
            'ai_accessible': False,
            'access_tier': 'OPTIONAL_PAID_LAST_RESORT (never required — try free FamilySearch, BAnQ & local public libraries first!)',
            'what_it_unlocks': 'Optional paid convenience for faster name-indexed LAFRANCE / Jean-Pierre Pépin Drouin scans & BMS2000 (also often accessible FREE in-branch at Quebec municipal public libraries!).',
        },
    ]

    checklist_fields = [
        '1. Type d\'acte & date exacte / Exact Act Date vs. Event Date (baptism often 0–3 days after birth; burial 1–3 days after death; note marginal dates).',
        '2. Paroisse, registre, folio/page et numéro d\'acte (ex. B.14, M.3, S.22) + nom du prêtre officiant.',
        '3. Nom complet avec nom dit / Full Name + dit-alias (always verify both halves of dit-names!).',
        '4. Nom de jeune fille de la mère / Mother\'s Maiden Name (Quebec Catholic registers ALWAYS record women under their birth surname!).',
        '5. Parents vivants ou défunts ("feu / défunt") & leur paroisse de résidence (proves death window and origin parish!).',
        '6. Parrain et marraine (baptême) ou témoins (mariage/sépulture) / Godparents & Witnesses (goldmine FAN-club proof separating same-name cousins!).',
        '7. Dispense de consanguinité ou d\'affinité (ex. 3e au 4e degré) — explicitly maps 3–4 generations in endogamous Quebec/Acadian parishes!',
        '8. Contrat de mariage notarié (BAnQ greffes de notaires) — frequently names parents, siblings, dowry, and French origin parish when a parish act is brief.',
        '9. Signatures vs. « ont déclaré ne savoir signer » — forensic handwriting anchor proving identity across acts.',
        '10. Croiser au moins DEUX sources indépendantes / Cross-reference at least TWO independent primary acts (e.g., baptism + marriage + burial + census/notarial deed) before upgrading to GPS Grade A/B!',
    ]

    recommended_path = (
        '100% FREE PATH FIRST: (1) Open FREE FamilySearch Quebec Catholic Parish Registers (1621–1979) & FREE BAnQ Numérique (greffes + notarial contrats de mariage) + FREE Fichier Origine + FREE LAC censuses (1851–1931). '
        '(2) Get a FREE BAnQ library card (banq.qc.ca) for $0 remote PRDH-IGD (1621–1849) and check your local public library branch for free in-branch GénéalogieQuébec/BMS2000 access. '
        '(3) OPTIONAL ONLY if you want extra indexed convenience after exhausting free portals: SGVQ (~$50 CAD/yr).'
        if args.is_quebec_resident
        else '100% FREE PATH FIRST: (1) Browse original parish scans FREE on FamilySearch Quebec Catholic Parish Registers (1621–1979) + FREE BAnQ Numérique (notarial & civil greffes) + FREE Fichier Origine + FREE LAC censuses (1851–1931) + FREE local public library Ancestry/FamilySearch Affiliate access. '
        '(2) Use `wikitree-source-leads` to pull exact parish/year pointers, then read the FREE original scan! '
        '(3) OPTIONAL ONLY if a specific record is missing from free portals: local society membership (e.g., SGVQ ~$50 CAD/yr).'
    )

    return {
        'tool': 'quebec-society-and-act-handoff',
        'status': 'DETERMINISTIC_VERIFIED',
        'target': {
            'ancestor': ancestor,
            'parish': parish,
            'year_window': span,
            'event_type': ev_type,
            'is_quebec_resident': bool(args.is_quebec_resident),
        },
        'recommended_human_route': recommended_path,
        'ai_access_transparency_matrix': access_matrix,
        'acte_original_verification_checklist': checklist_fields,
        'discernment_and_source_cross_check_principle': (
            'AI accelerates name-variant expansion (`resolve-dit-and-anglicization`), citation-pointer extraction (`wikitree-source-leads`), '
            'US border-crossing search (`nara-franco-american`), and GEDCOM auditing — it does NOT replace reading the original parish register '
            '(acte original), cross-checking independent sources (croiser vos sources), or supporting the local archivists and societies who preserve them.'
        ),
    }


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='acadian_quebec_cajun_cli.py',
        description='Live & deterministic genealogy toolkit for Québécois, Acadian, Cajun, Franco-American, Creole & Métis lineages.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. nara-franco-american
    p1 = sub.add_parser(
        'nara-franco-american',
        help='Live NARA Catalog v3 (WAF-safe keywords) for St. Albans border crossings, New England mills, Louisiana & Midwest French records.',
    )
    p1.add_argument('--query', default='', help='Clean keyword query (surname, town, St. Albans, Acadian, Louisiana).')
    p1.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p1.add_argument('--scope', default='all', choices=list(NARA_FRANCO_SCOPES.keys()))
    p1.add_argument('--record-group', default=None, help='Optional NARA RG (e.g. 85, 21, 49, 36, 75, 29).')
    p1.add_argument('--online-only', action='store_true')
    p1.add_argument('--raw', action='store_true')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', default=None)

    # 2. ia-acadian-quebec
    p2 = sub.add_parser(
        'ia-acadian-quebec',
        help='Live Internet Archive texts (Tanguay, Arsenault, Acadian Exiles, Filles du Roi, Dictionnaire National, Louisiana/Métis).',
    )
    p2.add_argument('--query', default='', help='Search terms (optional if --scope is non-all).')
    p2.add_argument('--scope', default='all', choices=list(IA_FRANCOPHONE_SCOPES.keys()))
    p2.add_argument('--year-min', default=None)
    p2.add_argument('--year-max', default=None)
    p2.add_argument('--raw', action='store_true')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--page', type=int, default=1)
    p2.add_argument('--output', default=None)

    # 3. wikidata-new-france
    p3 = sub.add_parser(
        'wikidata-new-france',
        help='Live Wikidata MediaWiki API resolving historic Quebec seigneuries, Acadian parishes, Acadiana & Red River settlements + P625.',
    )
    p3.add_argument('--query', required=True, help='Place name (e.g., Grand-Pre, Beaubassin, Port-Royal, Saint-Boniface, Opelousas).')
    p3.add_argument('--language', default='fr', help='Search language code (default: fr; also accepts en).')
    p3.add_argument('--limit', type=int, default=5)
    p3.add_argument('--output', default=None)

    # 4. europeana-acadian-france
    p4 = sub.add_parser(
        'europeana-acadian-france',
        help='Live Europeana v2 search for French Atlantic departure ports (La Rochelle, Nantes, Saint-Malo, Belle-Île-en-Mer) & Acadian exiles.',
    )
    p4.add_argument('--query', default='', help='Optional surname, port, or topic query.')
    p4.add_argument('--scope', default='all', choices=list(EUROPEANA_ACADIAN_SCOPES.keys()))
    p4.add_argument('--country-filter', action='store_true', help='Restrict to France provider country when scope defines it.')
    p4.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'])
    p4.add_argument('--api-key', default=None, help='Optional Europeana key (defaults to EUROPEANA_API_KEY or api2demo).')
    p4.add_argument('--raw', action='store_true')
    p4.add_argument('--limit', type=int, default=10)
    p4.add_argument('--output', default=None)

    # 5. resolve-dit-and-anglicization
    p5 = sub.add_parser(
        'resolve-dit-and-anglicization',
        help='Bidirectional resolver for 85+ Quebec/Acadian dit-names & 70+ Franco-American English calques/phonetic shifts.',
    )
    p5.add_argument('--name', required=True, help='Surname or dit-name (e.g., Greenwood, Shortsleeve, Roy, Roy dit Desjardins, Abare, Boudreaux).')
    p5.add_argument('--mode', default='all', choices=['all', 'auto', 'dit', 'anglicization'])
    p5.add_argument('--output', default=None)

    # 6. route-grand-derangement
    p6 = sub.add_parser(
        'route-grand-derangement',
        help='Deterministic 1755-1785 Grand Dérangement deportation tracker, French exile censuses & 1785 7-Ship Spanish Convoy.',
    )
    p6.add_argument('--origin', default='all', choices=['all'] + list(ACADIA_ORIGIN_BASINS.keys()))
    p6.add_argument('--destination', default=None, help='Filter colonial/European destination (e.g., Maryland, England, France, Massachusetts).')
    p6.add_argument('--ship', default=None, help='Filter 1785 Spanish Convoy ship (e.g., Bon Papa, Bergere, Archangel).')
    p6.add_argument('--output', default=None)

    # 7. route-francophone-americas
    p7 = sub.add_parser(
        'route-francophone-americas',
        help='Deep 7-corridor archival router for Québécois, Acadian, Cajun, Franco-American, Creole, Métis & Franco-Ontarian lineages.',
    )
    p7.add_argument('--corridor', default='all', choices=['all'] + list(CORRIDOR_ROUTES.keys()))
    p7.add_argument('--output', default=None)

    # 8. wikitree-source-leads (LIVE WikiTree Public API + Primary Archive Pointer Extractor)
    p8 = sub.add_parser(
        'wikitree-source-leads',
        help='LIVE WikiTree Public API lookup extracting PRDH, Fichier Origine, Drouin/GénéalogieQuébec & BAnQ primary-act pointers (tagged secondary lead ONLY).',
    )
    p8.add_argument('--wikitree-id', default='', help='Direct WikiTree ID (e.g., Tremblay-156)')
    p8.add_argument('--last-name', default='', help='Surname to search (e.g., Tremblay)')
    p8.add_argument('--first-name', default='', help='Optional given name (e.g., Pierre)')
    p8.add_argument('--birth-date', default='', help='Optional birth year (e.g., 1626)')
    p8.add_argument('--birth-location', default='', help='Optional birth location substring (e.g., Quebec)')
    p8.add_argument('--limit', type=int, default=5, help='Max search hits (1-15, default 5)')
    p8.add_argument('--max-bios', type=int, default=2, help='Max public bios to parse for primary citation pointers (default 2)')
    p8.add_argument('--no-bios', action='store_true', help='Skip getBio calls and return search metadata only')
    p8.add_argument('--output', default=None)

    # 9. quebec-society-and-act-handoff
    p9 = sub.add_parser(
        'quebec-society-and-act-handoff',
        help='Honest AI-access transparency matrix (SGVQ ~$50/yr, free BAnQ->PRDH, GénéalogieQuébec, BMS2000) + bilingual Acte Original verification checklist.',
    )
    p9.add_argument('--ancestor', default='', help='Target ancestor name (optional)')
    p9.add_argument('--parish', default='', help='Target Quebec parish name (optional)')
    p9.add_argument('--year-min', type=int, default=None, help='Start year of search window')
    p9.add_argument('--year-max', type=int, default=None, help='End year of search window')
    p9.add_argument('--event-type', default='all', choices=['all', 'baptism', 'marriage', 'burial', 'notarial'])
    p9.add_argument('--is-quebec-resident', action='store_true', help='Highlight free BAnQ Quebec resident library card -> remote PRDH-IGD access')
    p9.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'nara-franco-american': cmd_nara_franco_american,
        'ia-acadian-quebec': cmd_ia_acadian_quebec,
        'wikidata-new-france': cmd_wikidata_new_france,
        'europeana-acadian-france': cmd_europeana_acadian_france,
        'resolve-dit-and-anglicization': cmd_resolve_dit_and_anglicization,
        'route-grand-derangement': cmd_route_grand_derangement,
        'route-francophone-americas': cmd_route_francophone_americas,
        'wikitree-source-leads': cmd_wikitree_source_leads,
        'quebec-society-and-act-handoff': cmd_quebec_society_and_act_handoff,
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
