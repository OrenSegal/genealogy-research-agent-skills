#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Brazilian, Mexican & Andean Indigenous/Mestizo Genealogy.

Verified Live HTTP 200 Subcommands:
  nara-latam-border        US NARA Catalog v3 (/proxy/v3/records/search) with
                           clean WAF-safe keywords scoped to US-Mexico Border
                           Crossings (1895-1964), Bracero Program (1942-1964),
                           Mexican Revolution/consular dispatches, US-Southwest
                           borderlands & Latin American federal collections
  ia-latam-genealogy       Internet Archive (archive.org/advancedsearch.php)
                           scoped to Genealogia Paulistana (Silva Leme),
                           Archivo General de Indias catalogs, Mexican
                           padrones/cronicas, Andean visitas & Southern Cone
                           / Gran Colombia genealogical volumes
  wikidata-latam-colonial  Wikidata MediaWiki API (wbsearchentities +
                           wbgetentities, NOT SPARQL) resolving colonial
                           virreinatos, audiencias, corregimientos, misiones &
                           modern municipalities in es/pt/qu/ay/nah/gn/en + P625
  europeana-latam-iberia   Europeana Search API v2 (wskey=api2demo) for
                           Iberian-American colonial maps, Ultramar manuscripts
                           and European emigration holdings

Deterministic Forensic & Routing Subcommands:
  decode-casta-and-orthography
                           Decode colonial Casta/Calidad parish terms & book-
                           split guidance, classify Indigenous surnames (Nahuatl,
                           Maya, Quechua, Aymara, Guarani, Mapudungun) with
                           colonial orthographic expansions, parse Hispanic vs.
                           Luso-Brazilian surname order, & enforce the Fake
                           Sephardic Surname List Firewall
  decode-dispensa-and-padron
                           Decode Catholic Dispensas de Consanguinidad /
                           Afinidad canon-law degrees (generations back to
                           common ancestor) & colonial Padron/Visita/Tributo
                           terms
  route-latam-deep         7-corridor deep archival router with explicit
                           VERIFIED / DOCUMENTED source tags

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/latam_deep_subgroups_ratelimit.lock), explicit User-Agent.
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

LOCK_FILE = '/tmp/latam_deep_subgroups_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'LatAmDeepSubgroupsGenealogyCLI/1.0 '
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
# 1. Live API: US NARA Catalog v3 (nara-latam-border)
# =============================================================================

NARA_LATAM_RGS: dict[str, str] = {
    '21': 'Records of District Courts of the United States (Southwest & Naturalization Petitions)',
    '29': 'Records of the Bureau of the Census (US Federal Censuses, Texas/NM/AZ/CA Borderlands)',
    '49': 'Records of the Bureau of Land Management (Spanish & Mexican Land Grants in NM/CA/CO)',
    '59': 'General Records of the Department of State (Mexico, Andes, Brazil, Central America & Southern Cone Dispatches)',
    '75': 'Records of the Bureau of Indian Affairs (US-Mexico Border Tribes: Yaqui, Tohono Oodham, Apache, Pueblo)',
    '76': 'Records of Boundary and Claims Commissions and Arbitrations (US-Mexico Chamizal/Rio Grande)',
    '84': 'Records of Foreign Service Posts of the Department of State (Consular Vital, Passport & Protection Files)',
    '85': 'Records of the Immigration and Naturalization Service (US-Mexico Border Crossings 1895-1964, M1711, A3379)',
    '94': 'Records of the Adjutant Generals Office (1916-1917 Punitive Expedition & Border Patrols)',
    '174': 'General Records of the Department of Labor (Mexican Farm Labor / Bracero Program Oversight)',
    '211': 'Records of the War Manpower Commission (1942-1945 Bracero Labor Contracting)',
    '235': 'General Records of the Department of Health, Education, and Welfare / Farm Labor Health',
    '393': 'Records of U.S. Army Continental Commands (1846-1920 Southwest Frontier & Presidios)',
}

NARA_LATAM_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Mexico, US-Mexico Border, Bracero & Latin America Federal Holdings',
        'suffix': 'Mexico',
        'markers': (
            'mexico', 'mexican', 'bracero', 'el paso', 'laredo', 'nogales', 'san ysidro',
            'browsville', 'brownsville', 'eagle pass', 'juarez', 'chihuahua', 'sonora',
            'new mexico', 'texas', 'california', 'arizona', 'peru', 'bolivia', 'ecuador',
            'brazil', 'colombia', 'venezuela', 'guatemala', 'chile', 'argentina', 'paraguay',
            'uruguay', 'costa rica', 'nicaragua', 'honduras', 'salvador', 'panama',
        ),
        'recommended_rgs': ['85', '59', '84', '174', '211', '49', '393'],
    },
    'mexico-border-crossings': {
        'label': 'US-Mexico Border Crossings (1895-1964: El Paso, Laredo, Nogales, Eagle Pass, San Ysidro, Brownsville - RG 85)',
        'suffix': 'Mexican border',
        'markers': (
            'border', 'el paso', 'laredo', 'nogales', 'eagle pass', 'brownsville',
            'calexico', 'san ysidro', 'douglas', 'del rio', 'hidalgo', 'roma', 'presidio',
            'mexican', 'mexico', 'm1711', 'a3379',
        ),
        'recommended_rgs': ['85', '21', '59'],
    },
    'bracero-program': {
        'label': 'Bracero Mexican Agricultural Labor Program (1942-1964 - RG 174, RG 211, RG 85)',
        'suffix': 'Bracero',
        'markers': ('bracero', 'mexican labor', 'farm labor', 'agricultural worker', 'contract labor'),
        'recommended_rgs': ['174', '211', '85', '59'],
    },
    'mexican-revolution-consular': {
        'label': 'Mexican Revolution (1910-1920) & US Consular Dispatches (RG 59, RG 84, RG 94, RG 393)',
        'suffix': 'Mexican Revolution',
        'markers': ('revolution', 'juarez', 'veracruz', 'villa', 'carranza', 'chihuahua', 'sonora', 'consular', 'mexico'),
        'recommended_rgs': ['59', '84', '94', '393', '76'],
    },
    'us-southwest-borderlands': {
        'label': 'US-Southwest Spanish/Mexican Land Grants & Borderland Presidios (RG 49, RG 393, RG 75)',
        'suffix': 'New Mexico land grant',
        'markers': ('land grant', 'new mexico', 'texas', 'california', 'arizona', 'bexar', 'santa fe', 'presidio', 'mission'),
        'recommended_rgs': ['49', '393', '75', '29'],
    },
    'central-south-america': {
        'label': 'Central America, Andes, Brazil, Gran Colombia & Southern Cone US Diplomatic/Consular Files (RG 59, RG 84)',
        'suffix': 'South America',
        'markers': (
            'peru', 'lima', 'bolivia', 'ecuador', 'brazil', 'rio de janeiro', 'sao paulo',
            'colombia', 'bogota', 'venezuela', 'caracas', 'guatemala', 'costa rica',
            'nicaragua', 'honduras', 'salvador', 'chile', 'argentina', 'buenos aires',
            'uruguay', 'paraguay', 'andes',
        ),
        'recommended_rgs': ['59', '84', '85'],
    },
}

_NARA_CLEAN_RE = re.compile(r'[^A-Za-z0-9\s\-\.\']+')


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_latam_border(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_LATAM_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_LATAM_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-latam-border')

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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Mexico, Border Crossings, Bracero & LatAm)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': args.record_group or None,
        'record_group_note': NARA_LATAM_RGS.get(str(args.record_group or '').strip()),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'NARA Catalog v3 strips Boolean punctuation for WAF safety. For US-Mexico Border Crossings '
            '(1895-1964, RG 85), check M1711/A3379 manifests for exact Mexican municipio, nearest relative '
            'left behind, and head-tax/vaccination stamps; for Bracero Program (1942-1964), cross-check '
            'RG 174/211 with Mexican municipal contracting registries.'
        ),
    }


# =============================================================================
# 2. Live API: Internet Archive (ia-latam-genealogy)
# =============================================================================

IA_LATAM_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Latin American Genealogies, Colonial Padrones, Visitas & AGI Volumes',
        'clause': (
            '("Genealogia Paulistana" OR "Silva Leme" OR "Archivo General de Indias" OR '
            '"Archivo General de la Nacion" OR padrones OR visitas OR cronicas OR '
            'Mexico OR Peru OR Bolivia OR Brazil OR Brasil OR Colombia OR Guatemala OR Chile OR Argentina)'
        ),
    },
    'brazil-genealogia-paulistana': {
        'label': 'Brazil: Genealogia Paulistana (Silva Leme), Nobiliarchia Paulistana, Sesmarias & IHGSP',
        'clause': (
            '("Genealogia Paulistana" OR "Silva Leme" OR "Nobiliarchia Paulistana" OR '
            '"Pedro Taques" OR sesmarias OR "Sao Paulo" OR "Minas Gerais" OR Brasil OR Brazil)'
        ),
    },
    'mexico-padrones-cronicas': {
        'label': 'Mexico & Northern Borderlands: Padrones, Cronicas, AGN Catalogs & Misiones',
        'clause': (
            '(Mexico OR "Nueva Espana" OR padrones OR misiones OR Chihuahua OR Sonora OR '
            '"Nuevo Leon" OR Oaxaca OR Michoacan OR Guadalajara OR Puebla OR Zacatecas)'
        ),
    },
    'andean-visitas-tributos': {
        'label': 'Andes (Peru, Bolivia, Ecuador): Visitas, Tributos, Kurakas, Charcas & Quito',
        'clause': (
            '(Peru OR Bolivia OR Ecuador OR Charcas OR Lima OR Cuzco OR Cusco OR Potosi OR '
            'Quito OR "Alto Peru" OR Andes)'
        ),
    },
    'agi-seville-indias': {
        'label': 'Archivo General de Indias (Seville), Pasajeros a Indias & Colecciones de Documentos',
        'clause': (
            '("Archivo General de Indias" OR "Pasajeros a Indias" OR "Catalogo de pasajeros" OR '
            '"Documentos ineditos" OR Indias OR Sevilla)'
        ),
    },
    'gran-colombia-central-america': {
        'label': 'Gran Colombia (Colombia/Venezuela) & Central America / Maya Highlands',
        'clause': (
            '(Colombia OR Bogota OR Antioquia OR Venezuela OR Caracas OR Guatemala OR '
            '"Costa Rica" OR Nicaragua OR Honduras OR Maya OR Chiapas OR Yucatan)'
        ),
    },
    'southern-cone': {
        'label': 'Southern Cone (Argentina, Uruguay, Chile, Paraguay & Misiones Jesuiticas)',
        'clause': (
            '(Argentina OR "Buenos Aires" OR Tucuman OR Salta OR Chile OR Santiago OR '
            'Uruguay OR Montevideo OR Paraguay OR Asuncion OR "Misiones" OR Jesuitas)'
        ),
    },
}


def cmd_ia_latam_genealogy(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for LatAm colonial genealogies, padrones & visitas."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_LATAM_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_LATAM_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-latam-genealogy')

    parts = ['mediatype:texts']
    if raw_q:
        parts.append(f'({raw_q})')
    if not args.raw and scope_clause:
        parts.append(scope_clause)

    if args.year_min or args.year_max:
        ymin = (args.year_min or '1500').strip().zfill(4)
        ymax = (args.year_max or str(CURRENT_YEAR)).strip().zfill(4)
        parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(parts)
    rows = min(max(args.limit, 1), 100)
    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'language', 'subject', 'downloads'],
        'sort[]': ['downloads desc'],
        'rows': str(rows),
        'page': str(max(args.page, 1)),
        'output': 'json',
    }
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
        'archive': 'Internet Archive — Genealogia Paulistana, AGI Catalogs, Padrones, Visitas & Colonial Histories',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_LATAM_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
        'research_note': (
            'Verify OCR-derived dates and family links in _djvu.txt directly against the scanned page '
            'images (OCR regularly misreads colonial abbreviations, 17th-c. numerals, and Portuguese/Spanish '
            'table columns).'
        ),
    }


# =============================================================================
# 3. Live API: Wikidata MediaWiki API (wikidata-latam-colonial)
# =============================================================================

WIKIDATA_LANGS = ('es', 'pt', 'qu', 'ay', 'nah', 'gn', 'en')

COLONIAL_PLACE_NOTES: dict[str, dict[str, str]] = {
    'cusco': {
        'colonial_jurisdiction': 'Viceroyalty of Peru (1542–1824) — Corregimiento & Intendencia del Cuzco; Real Audiencia del Cuzco (1787)',
        'indigenous_names': 'Qosqo / Qusqu (Quechua)',
        'archive_tip': 'Search Archivo Regional del Cusco (ARC — Protocolos Notariales, Cabildo, Corregimiento, Causas Indígenas) and Archivo Arzobispal del Cusco (bautismos/matrimonios/dispensas across Parroquia del Sagrario, San Blas, Santa Ana, San Cristóbal, Belén).',
    },
    'cuzco': {
        'colonial_jurisdiction': 'Viceroyalty of Peru (1542–1824) — Corregimiento & Intendencia del Cuzco',
        'indigenous_names': 'Qosqo / Qusqu (Quechua)',
        'archive_tip': 'See Cusco note: check colonial spelling "Cuzco" in PARES/AGI Lima and ARC notarial protocols.',
    },
    'oaxaca': {
        'colonial_jurisdiction': 'Viceroyalty of New Spain — Antequera de Oaxaca / Marquesado del Valle de Oaxaca / Intendencia de Oaxaca (1786)',
        'indigenous_names': 'Huāxyacac (Nahuatl) / Lulaa (Zapotec) / Ñundua (Mixtec)',
        'archive_tip': 'Search both "Antequera" and "Oaxaca" in AGN Mexico (Indios, Tierras, Tributos) and Archivo Histórico del Poder Ejecutivo de Oaxaca / Archivo General del Estado (AGEO). Note Mixtec/Zapotec cacicazgo lineages.',
    },
    'ouro preto': {
        'colonial_jurisdiction': 'Capitania de São Paulo e Minas de Ouro (1709) -> Capitania de Minas Gerais (1720); Colonial Vila Rica do Ouro Preto',
        'indigenous_names': 'Vila Rica (colonial Portuguese name until 1823)',
        'archive_tip': 'Search "Vila Rica" in Arquivo Público Mineiro (APM), Arquivo Histórico da Casa dos Contos, and Cúria Arquidiocesana de Mariana for 18th-c. livros de batismo/óbito de escravos, forros, and irmandades (Rosário dos Pretos / Mercês).',
    },
    'vila rica': {
        'colonial_jurisdiction': 'Colonial capital of Minas Gerais (now Ouro Preto, MG, Brazil)',
        'indigenous_names': 'Ouro Preto (post-1823)',
        'archive_tip': 'Primary hub for Minas Gerais gold-cycle inventários, devassas, alforrias, and Projeto Resgate AHU Minas Gerais.',
    },
    'potosi': {
        'colonial_jurisdiction': 'Viceroyalty of Peru (1542–1776) -> Viceroyalty of the Río de la Plata (1776–1825); Audiencia de Charcas',
        'indigenous_names': 'P\'utuqsi (Quechua/Aymara); Villa Imperial de Potosí',
        'archive_tip': 'Key mita & forastero migration magnet! Search Archivo y Biblioteca Nacionales de Bolivia (ABNB Sucre — Minas, Revisitas, Expedientes Coloniales) and Casa Nacional de Moneda (Potosí) to trace mitayos back to home highland ayllus.',
    },
    'sucre': {
        'colonial_jurisdiction': 'Seat of Real Audiencia de Charcas (1559–1825); colonial names La Plata / Chuquisaca / Charcas',
        'indigenous_names': 'Chuqichaka (Quechua/Aymara)',
        'archive_tip': 'Search "La Plata" and "Charcas" in PARES/AGI Charcas and ABNB Sucre (Archivo y Biblioteca Nacionales de Bolivia).',
    },
    'bogota': {
        'colonial_jurisdiction': 'New Kingdom of Granada (1538–1717) -> Viceroyalty of New Granada (1717–1819); colonial Santa Fe de Bogotá',
        'indigenous_names': 'Bacatá / Muyquytá (Muisca/Chibcha)',
        'archive_tip': 'Search "Santa Fe" / "Santafé" in AGN Colombia (Caciques e Indios, Negros y Esclavos, Genealogías, Poblaciones) and Arquidiócesis de Bogotá.',
    },
    'antigua guatemala': {
        'colonial_jurisdiction': 'Captaincy General of Guatemala (1542–1821); colonial Santiago de los Caballeros de Guatemala (until 1773 earthquake)',
        'indigenous_names': 'Panchoy Valley (Kaqchikel Maya territory)',
        'archive_tip': 'Search "Santiago de Guatemala" in AGCA (Guatemala City) and AGI Audiencia de Guatemala (PARES); post-1776 records shift to Nueva Guatemala de la Asunción.',
    },
    'san antonio': {
        'colonial_jurisdiction': 'Spanish Texas (Provincias Internas) — Villa de San Fernando de Béxar & Presidio San Antonio de Béxar (1718)',
        'indigenous_names': 'Yanaguana (Payaya Coahuiltecan)',
        'archive_tip': 'Search Bexar Archives (1717–1836, Briscoe Center UT Austin), San Fernando Cathedral registers (FamilySearch), and Mission San Antonio de Valero (Alamo) / San José / Concepción burial & baptismal books.',
    },
    'santa fe': {
        'colonial_jurisdiction': 'Kingdom of New Mexico (1598–1821) — Villa Real de la Santa Fe de San Francisco de Asís',
        'indigenous_names': 'Ogapoge (Tewa)',
        'archive_tip': 'Search Spanish Archives of New Mexico (SANM I & II), Archdiocese of Santa Fe Diligencias Matrimoniales (Chávez index!), and New Mexico 1750/1790 censuses for vecinos, genízaros, and Pueblo baptisms.',
    },
    'asuncion': {
        'colonial_jurisdiction': 'Governorate of Río de la Plata y del Paraguay (1537–1776) -> Intendencia del Paraguay (Viceroyalty of Río de la Plata)',
        'indigenous_names': 'Paraguay / Paragua\'ỹ (Guaraní)',
        'archive_tip': 'Search Archivo Nacional de Asunción (ANA — Sección Historia, Propiedades y Testamentos) and Jesuit Misiones registers; note post-1870 War of the Triple Alliance matrilineal household survival.',
    },
    'temuco': {
        'colonial_jurisdiction': 'Wallmapu / Araucanía (autonomous Mapuche territory until 1883 Ocupación de la Araucanía)',
        'indigenous_names': 'Temuko (Mapudungun: "temu water")',
        'archive_tip': 'Seat of CONADI Archivo General de Asuntos Indígenas holding original Mapuche Títulos de Merced (1884–1929) & Radicaciones alongside Chilean Registro Civil (1885+).',
    },
    'sao paulo': {
        'colonial_jurisdiction': 'Capitania de São Vicente -> São Paulo e Minas de Ouro -> Capitania de São Paulo (1765)',
        'indigenous_names': 'Piratininga (Tupi)',
        'archive_tip': 'Search Silva Leme Genealogia Paulistana (ia-latam-genealogy), Arquivo Público do Estado de São Paulo (Maços de População 1765–1866, Sesmarias), and Cúria Metropolitana de São Paulo.',
    },
    'quito': {
        'colonial_jurisdiction': 'Real Audiencia de Quito (1563–1822; rotated between Viceroyalty of Peru & New Granada)',
        'indigenous_names': 'Kitu (Kichwa)',
        'archive_tip': 'Search Archivo Nacional del Ecuador (ANE Quito — Indígenas, Real Hacienda, Esclavos, Cacicazgos) and Archivo Histórico Arquidiocesano de Quito.',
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


def cmd_wikidata_latam_colonial(args: argparse.Namespace) -> dict[str, Any]:
    """Resolve LatAm colonial jurisdictions & modern municipalities via Wikidata MediaWiki API."""
    query = args.query.strip()
    if not query:
        raise ValueError('--query cannot be empty.')

    lang = (args.language or 'en').strip() or 'en'
    limit = min(max(args.limit, 1), 15)
    search_limit = min(25, max(limit * 3, 10))

    search_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': query,
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'limit': str(search_limit),
        'format': 'json',
    })
    sdata = rate_limited_get_json(search_url)
    ids = [h['id'] for h in (sdata.get('search') or []) if h.get('id')]

    norm_key = strip_accents(query).lower()
    hist_note = COLONIAL_PLACE_NOTES.get(query.lower()) or COLONIAL_PLACE_NOTES.get(norm_key)

    if not ids:
        return {
            'archive': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'status': 'VERIFIED_HTTP_200',
            'query': query,
            'language': lang,
            'kind': args.kind,
            'search_url': search_url,
            'colonial_crosswalk_note': hist_note,
            'returned': 0,
            'places': [],
        }

    langs_str = '|'.join(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    ent_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|descriptions|aliases|claims|sitelinks',
        'languages': langs_str,
        'format': 'json',
    })
    edata = rate_limited_get_json(ent_url)
    entities = edata.get('entities', {})

    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P17', 'P131', 'P1365', 'P1366', 'P31', 'P19', 'P20'):
            _, qlist = _extract_wd_claims(claims, prop)
            ref_qids.update(qlist[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_url = f'{WIKIDATA_API_URL}?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en|es|pt',
            'format': 'json',
        })
        rdata = rate_limited_get_json(ref_url)
        for rqid, rent in rdata.get('entities', {}).items():
            lbls = rent.get('labels', {})
            lbl = (
                lbls.get('en', {}).get('value')
                or lbls.get('es', {}).get('value')
                or lbls.get('pt', {}).get('value')
            )
            if lbl:
                ref_labels[rqid] = lbl

    places = []
    for qid in ids:
        if len(places) >= limit:
            break
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        _, p31_q = _extract_wd_claims(claims, 'P31')
        is_human = 'Q5' in p31_q
        if args.kind == 'person' and not is_human:
            continue
        if args.kind == 'place' and is_human:
            continue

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
            lc: obj.get('value')
            for lc, obj in (ent.get('labels') or {}).items()
            if obj.get('value')
        }
        aliases = {
            lc: [a.get('value') for a in alist if a.get('value')][:8]
            for lc, alist in (ent.get('aliases') or {}).items()
            if alist
        }

        _, p17_q = _extract_wd_claims(claims, 'P17')
        _, p131_q = _extract_wd_claims(claims, 'P131')
        _, p1365_q = _extract_wd_claims(claims, 'P1365')
        _, p1366_q = _extract_wd_claims(claims, 'P1366')
        inception, _ = _extract_wd_claims(claims, 'P571')
        dissolved, _ = _extract_wd_claims(claims, 'P576')
        geonames, _ = _extract_wd_claims(claims, 'P1566')

        sitelinks = ent.get('sitelinks', {})
        wiki_urls: dict[str, str] = {}
        for sk in ('enwiki', 'eswiki', 'ptwiki', 'quwiki', 'aywiki', 'nahwiki', 'gnwiki'):
            title = sitelinks.get(sk, {}).get('title')
            if title:
                wlang = sk.replace('wiki', '')
                wiki_urls[sk] = f'https://{wlang}.wikipedia.org/wiki/' + urllib_parse.quote(title.replace(' ', '_'))

        descs = ent.get('descriptions', {})
        desc = (
            descs.get(lang, {}).get('value')
            or descs.get('en', {}).get('value')
            or descs.get('es', {}).get('value')
            or descs.get('pt', {}).get('value')
        )

        places.append({
            'qid': qid,
            'entity_kind': 'person' if is_human else 'place_or_jurisdiction',
            'label': labels.get(lang) or labels.get('en') or labels.get('es') or labels.get('pt'),
            'description': desc,
            'instance_of_P31': [ref_labels.get(q, q) for q in p31_q[:6]],
            'coordinates_P625': coords,
            'countries_P17': [ref_labels.get(q, q) for q in p17_q[:6]],
            'located_in_P131': [ref_labels.get(q, q) for q in p131_q[:8]],
            'official_names_P1448': official_names[:10],
            'multilingual_labels': labels,
            'aliases': aliases,
            'replaces_P1365': [ref_labels.get(q, q) for q in p1365_q[:5]],
            'replaced_by_P1366': [ref_labels.get(q, q) for q in p1366_q[:5]],
            'inception_P571': inception[:3],
            'dissolved_P576': dissolved[:3],
            'geonames_id_P1566': geonames[:3],
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'wikipedia_urls': wiki_urls,
        })

    return {
        'archive': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities — es/pt/qu/ay/nah/gn/en)',
        'status': 'VERIFIED_HTTP_200',
        'query': query,
        'language': lang,
        'kind': args.kind,
        'search_url': search_url,
        'entities_url': ent_url,
        'colonial_crosswalk_note': hist_note,
        'returned': len(places),
        'places': places,
    }


# =============================================================================
# 4. Live API: Europeana Search API v2 (europeana-latam-iberia)
# =============================================================================

EUROPEANA_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All Iberian-American Colonial Maps, Ultramar Manuscripts & Emigration Holdings',
        'qf': ['COUNTRY:spain OR COUNTRY:portugal OR COUNTRY:italy OR COUNTRY:germany OR COUNTRY:france'],
        'query_boost': '',
    },
    'spain-indias-maps': {
        'label': 'Spain & Indias Colonial Maps, Audiencias & Ultramar Manuscripts',
        'qf': ['COUNTRY:spain'],
        'query_boost': '',
    },
    'portugal-brazil-ultramar': {
        'label': 'Portugal & Brazil Ultramar Cartography, Sesmarias & Emigration Holdings',
        'qf': ['COUNTRY:portugal'],
        'query_boost': '',
    },
    'emigration-diaspora': {
        'label': 'European Emigration & Americas Colonial Voyages / Maps',
        'qf': ['COUNTRY:spain OR COUNTRY:portugal OR COUNTRY:italy OR COUNTRY:germany'],
        'query_boost': '',
    },
}


def cmd_europeana_latam_iberia(args: argparse.Namespace) -> dict[str, Any]:
    """Query Europeana Search API v2 (wskey=api2demo) for Iberian-American maps & Ultramar holdings."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in EUROPEANA_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    raw_q = (args.query or '').strip()
    if not raw_q:
        raise ValueError('Provide --query for europeana-latam-iberia')

    rows = max(1, min(50, args.limit))
    params: list[tuple[str, str]] = [
        ('wskey', 'api2demo'),
        ('query', raw_q),
        ('rows', str(rows)),
        ('profile', 'standard'),
    ]
    for qf_val in EUROPEANA_SCOPES[scope]['qf']:
        params.append(('qf', qf_val))
    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=25)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Europeana: {type(raw)}')

    items_out = []
    for it in raw.get('items', [])[:rows]:
        items_out.append({
            'id': it.get('id'),
            'title': it.get('title', [None])[0] if isinstance(it.get('title'), list) else it.get('title'),
            'country': it.get('country'),
            'data_provider': it.get('dataProvider'),
            'provider': it.get('provider'),
            'creator': it.get('dcCreator'),
            'year': it.get('year'),
            'type': it.get('type'),
            'language': it.get('dcLanguage') or it.get('language'),
            'description': (
                (it.get('dcDescription') or [None])[0]
                if isinstance(it.get('dcDescription'), list)
                else it.get('dcDescription')
            ),
            'europeana_url': it.get('guid'),
            'source_record_url': (
                (it.get('edmIsShownAt') or [None])[0]
                if isinstance(it.get('edmIsShownAt'), list)
                else it.get('edmIsShownAt')
            ),
        })

    return {
        'archive': 'Europeana Search API v2 (wskey=api2demo — Iberian-American Maps, Ultramar & Emigration)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': EUROPEANA_SCOPES[scope]['label'],
        'query': raw_q,
        'media_type': args.media_type,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 5. Deterministic Analyzer: decode-casta-and-orthography
# =============================================================================

CASTA_LEXICON: dict[str, dict[str, Any]] = {
    'espanol': {
        'canonical_term': 'Español / Española (or Branco / Branca in Brazil)',
        'colonial_meaning': (
            'Person socially and legally classified as European/Spanish descent (either Iberian-born Peninsular '
            'or American-born Criollo). In colonial parishes after 1650, socially mobile Castizos and light-skinned '
            'Mestizos often entered this category.'
        ),
        'parish_books_to_check': [
            'Libro de Españoles (bautismos, matrimonios, entierros)',
            'Cross-check Libro de Castas/Mestizos if siblings disappear — upward calidad mobility was common!',
        ],
        'calidad_drift_warning': 'NEVER assume "español" in 1790 equals 100% Iberian ancestry; check parents/grandparents in earlier books.',
    },
    'criollo': {
        'canonical_term': 'Criollo (Spanish America) vs. Crioulo (Brazil)',
        'colonial_meaning': (
            'CRITICAL LINGUISTIC SPLIT: In Spanish America, "criollo" usually meant American-born person of Spanish '
            'descent (though in Peru/Panama/Cuba it could also mean locally born enslaved Black person: "negro criollo"). '
            'In Portuguese Brazil, "crioulo" specifically meant a Black person born in Brazil (as opposed to "africano" / "da Costa" / "de nação" born in Africa)!'
        ),
        'parish_books_to_check': [
            'Spanish America: Libro de Españoles OR Libro de Negros/Esclavos (check context & parents!).',
            'Brazil: Livros de Batismos/Óbitos de Escravos e Forros + Irmandade de Nossa Senhora do Rosário dos Pretos.',
        ],
        'calidad_drift_warning': 'Always distinguish Spanish "criollo" (American-born Spaniard) from "negro criollo" / Brazilian "crioulo".',
    },
    'indio': {
        'canonical_term': 'Indio / India / Natural',
        'colonial_meaning': (
            'Indigenous person legally tied to a pueblo de indios, ayllu, parcialidad, or mission, subject to royal '
            'tribute (tributo) and exempt from Inquisition jurisdiction. Often prefixed "indio ladino" (Spanish-speaking) '
            'or "indio tributario / originario / forastero".'
        ),
        'parish_books_to_check': [
            'Libro de Indios / Naturales',
            'Libro de Indios y Castas (combined registers)',
            'Revisitas de Tributarios, Padrones, & Cofradía books',
        ],
        'calidad_drift_warning': 'A person called "indio" in a rural pueblo might be labeled "mestizo" or "ladino" after moving to a mining town or city.',
    },
    'mestizo': {
        'canonical_term': 'Mestizo / Mestiza (Brazil: Mestiço / Mameluco)',
        'colonial_meaning': (
            'In colonial Spanish casta taxonomy, nominally mixed Spanish + Indigenous heritage; in practice a broad '
            'social category covering people living outside Indigenous tribute rolls who spoke Spanish and wore European dress.'
        ),
        'parish_books_to_check': [
            'Libro de Castas / Mestizos / Quebrados',
            'Libro de Indios (if raised in maternal pueblo)',
            'Libro de Españoles (if socially elevated or married into criollo family)',
        ],
        'calidad_drift_warning': 'Siblings with the exact same two parents frequently appear split across Mestizo, Coyote, Indio, and Español registers.',
    },
    'castizo': {
        'canonical_term': 'Castizo / Castiza',
        'colonial_meaning': (
            'Colonial New Spain / Spanish American term nominally denoting Spanish + Mestizo parentage (3/4 European, '
            '1/4 Indigenous); socially poised on the threshold of passing into Libro de Españoles.'
        ),
        'parish_books_to_check': [
            'Libro de Castas AND Libro de Españoles (check both for siblings and marriages!)',
        ],
        'calidad_drift_warning': 'Children of a Castizo and an Español were routinely baptized directly in the Libro de Españoles.',
    },
    'coyote': {
        'canonical_term': 'Coyote / Coyota (Northern New Spain & Central Mexico)',
        'colonial_meaning': (
            'Colonial Mexican casta label usually applied to Mestizo + Indio parentage (or mixed Indigenous-Spanish-African '
            'households in Sonora, Chihuahua, New Mexico, Bajío, and Central Mexico). Does NOT imply a fixed genetic fraction.'
        ),
        'parish_books_to_check': [
            'Libro de Castas / Indios y Castas',
            'New Mexico Diligencias Matrimoniales & Northern Presidio Padrones',
        ],
        'calidad_drift_warning': 'In 18th-c. New Mexico and Jalisco, "coyote" sometimes overlapped with "mestizo" or "lobo" across different priests.',
    },
    'lobo': {
        'canonical_term': 'Lobo / Loba',
        'colonial_meaning': (
            'Colonial Spanish casta term generally indicating mixed Indigenous + African (or Afro-Mestizo) ancestry, '
            'shifting regionally (synonymous in places with zambo or pardo).'
        ),
        'parish_books_to_check': [
            'Libro de Castas / Pardos y Mulatos / Quebrados',
            'Libro de Indios (check maternal line if mother lived in pueblo de indios)',
        ],
        'calidad_drift_warning': 'Regional meaning varies sharply between Veracruz, Oaxaca, Zacatecas, and Peru.',
    },
    'pardo': {
        'canonical_term': 'Pardo / Parda (and Pardo Forro in Brazil)',
        'colonial_meaning': (
            'Brown/mixed-heritage Afro-descendant (often African + European and/or Indigenous heritage). Widely used '
            'across Venezuela, Colombia, Brazil, Cuba, Argentina, and coastal Peru/Mexico for free people of color, '
            'militiamen (Milicias de Pardos), and artisans.'
        ),
        'parish_books_to_check': [
            'Libro de Pardos y Morenos / Castas',
            'Brazil: Batismos/Casamentos de Livres e Forros, Irmandades (Rosário/N.S. da Boa Morte), Militias',
            'Venezuela: Gracias al Sacar / Limpieza de Sangre petitions',
        ],
        'calidad_drift_warning': 'In 19th-c. Brazil and Venezuela, "pardo" encompassed both Afro-European and Afro-Indigenous free citizens; do not equate with modern census categories.',
    },
    'mulato': {
        'canonical_term': 'Mulato / Mulata (Mulato Libre vs. Mulato Esclavo)',
        'colonial_meaning': (
            'Person of mixed African and European (or sometimes mixed Afro-Indigenous) ancestry; priests specified legal '
            'status ("mulato esclavo" vs. "mulato libre / forro").'
        ),
        'parish_books_to_check': [
            'Libro de Pardos, Mulatos y Negros / Esclavos',
            'Libro de Castas',
            'Notarial Escrituras de Alforria / Cartas de Libertad (manumission)',
        ],
        'calidad_drift_warning': 'Always check whether the record says "libre/forro" or "esclavo/a" — enslaved children followed the mother\'s legal condition (partus sequitur ventrem).',
    },
    'morisco': {
        'canonical_term': 'Morisco / Morisca (Colonial Mexico Casta sense)',
        'colonial_meaning': (
            'WARNING — DUAL HISTORICAL MEANING: In Spain, "morisco" meant a baptized Muslim convert; in 17th–18th c. '
            'colonial Mexico, "morisco" was a casta term for Spanish + Mulato parentage (fair-skinned person of partial African descent).'
        ),
        'parish_books_to_check': [
            'Libro de Castas / Mulatos y Españoles (check both!)',
        ],
        'calidad_drift_warning': 'Do NOT confuse Mexican colonial casta "morisco" with Iberian Muslim-convert Moriscos!',
    },
    'zambo': {
        'canonical_term': 'Zambo / Zambaigo (Andes, Gran Colombia, Central America)',
        'colonial_meaning': (
            'Colonial Spanish term for mixed African + Indigenous ancestry (also "chino" in parts of Peru or "cafuzo" in Brazil).'
        ),
        'parish_books_to_check': [
            'Libro de Castas / Pardos y Negros',
            'AGN Colombia Negros y Esclavos & Caciques e Indios',
        ],
        'calidad_drift_warning': 'Children of an enslaved African father and free Indigenous mother were legally FREE (because indigenous people could not legally be enslaved as chattel after 1542 Leyes Nuevas), though frequently tied to labor.',
    },
    'ladino': {
        'canonical_term': 'Ladino / Ladina (Guatemala/Central America vs. Andes vs. Sephardi)',
        'colonial_meaning': (
            'THREE COMPLETELY DIFFERENT MEANINGS BY REGION: '
            '(1) In Guatemala/Chiapas/Central America: Hispanicized Mestizo or non-Indigenous Spanish-speaker (often of Indigenous/Mestizo roots who left Maya community dress/language); '
            '(2) In 16th–18th c. Andes & Mexico: an Indigenous or African person fluent in Spanish ("indio ladino" / "negro ladino", contrasted with "bozal"); '
            '(3) In Mediterranean Jewish studies: Judeo-Spanish language (unrelated to Central American "ladino"!).'
        ),
        'parish_books_to_check': [
            'Guatemala/Central America: Libro de Ladinos / Españoles y Ladinos (separate from Libro de Naturales/Indios!)',
        ],
        'calidad_drift_warning': 'In Guatemala, "ladino" NEVER means Sephardic Jewish — it is the regional civil/parish term for Hispanicized/Mestizo populations.',
    },
    'forro': {
        'canonical_term': 'Forro / Forra / Liberto / Liberta (Brazil & Portuguese Empire)',
        'colonial_meaning': (
            'Formerly enslaved person who obtained legal freedom via manumission (carta de alforria), testamentary '
            'emancipation, baptismal purchase, or coartação (installment self-purchase).'
        ),
        'parish_books_to_check': [
            'Brazil: Livros de Escravos e Forros, Cartórios de Notas (Escrituras de Alforria), Testamentos',
        ],
        'calidad_drift_warning': 'Often paired with color/origin ("pardo forro", "preta forra", "crioula forra", "Mina forro"). Check the former enslaver\'s inventário and carta de alforria!',
    },
    'pardo forro': {
        'canonical_term': 'Pardo Forro / Parda Forra (Brazil)',
        'colonial_meaning': (
            'Freed mixed-heritage Afro-Brazilian (manumitted either at baptism, by will, or via carta de alforria). '
            'Frequently appears in Minas Gerais, Bahia, Pernambuco, Rio, and São Paulo 18th–19th c. parish & militia rolls.'
        ),
        'parish_books_to_check': [
            'Livros de Batismos/Casamentos/Óbitos de Livres e Forros (and check Escravos books prior to manumission!)',
            'Cartórios de Notas: Livros de Notas -> Escrituras de Alforria',
            'Irmandades de Homens Pardos (e.g., São José dos Homens Pardos, Mercês)',
        ],
        'calidad_drift_warning': 'Search both before and after manumission — parents may still sit in the Escravos register while children sit in Livres/Forros.',
    },
    'caboclo': {
        'canonical_term': 'Caboclo / Cabocla (Brazil)',
        'colonial_meaning': (
            'In Brazil, historically applied to assimilated/detribalized Indigenous people or mixed Indigenous + European '
            'inhabitants of the interior Sertão and Amazon (earlier also called "índio manso" or "tapuia").'
        ),
        'parish_books_to_check': [
            'Brazil: Paróquias do Sertão / Aldeamentos Indígenas, Sesmarias, Maços de População (SP)',
        ],
        'calidad_drift_warning': 'In rural Brazil, "caboclo" shifted over time from Indigenous convert to rural backlander; check aldeamento and parish records.',
    },
    'mameluco': {
        'canonical_term': 'Mameluco / Mameluca (Colonial Brazil)',
        'colonial_meaning': (
            'Early colonial Brazilian term (especially 16th–17th c. São Paulo, Bahia, Pernambuco) for European + Indigenous '
            'parentage—central to Bandeirante and Paulista genealogies (Silva Leme Genealogia Paulistana).'
        ),
        'parish_books_to_check': [
            'Genealogia Paulistana (Silva Leme) + São Paulo Inventários e Testamentos (16th–17th c.)',
        ],
        'calidad_drift_warning': 'Early Paulista wills frequently acknowledge mameluco/bastardo children alongside legitimate heirs—read every inventory!',
    },
    'exposito': {
        'canonical_term': 'Expósito / Expósita (Brazil: Exposto / Engeitado)',
        'colonial_meaning': (
            'Foundling infant left on a doorstep ("expuesto a las puertas de...") or at a church/hospital foundling wheel '
            '(Casa de Expósitos / Roda dos Expostos). CRITICAL TRAP: In 18th–19th c. Latin America, unmarried Spanish or '
            'mestizo parents sometimes "exposed" their own newborn at the house of a relative or trusted neighbor to '
            'shield the mother\'s honor, then raised the child!'
        ),
        'parish_books_to_check': [
            'Usually entered in Libro de Españoles (presumed legitimate/Spanish unless phenotype noted otherwise) OR Foundling Hospital registers',
            'CHECK THE PERSON WHO BROUGHT/SPONSORED THE CHILD ("padrinos" / "en casa de...") — often the biological aunt, grandparent, or father!',
        ],
        'calidad_drift_warning': '"Expósito" is NOT a surname (even though some adults later kept "Expósito" or "Engeitado") and does NOT guarantee unknown parentage in the local community!',
    },
    'hijo natural': {
        'canonical_term': 'Hijo Natural / Hija Natural (Brazil: Filho Natural)',
        'colonial_meaning': (
            'Child born to unmarried parents who were legally free to marry each other at conception (contrasted with '
            '"hijo ilegítimo/adulterino/sacrílego" where an impediment existed). Often legitimized later ("legitimado por '
            'subsiguiente matrimonio") when the parents married!'
        ),
        'parish_books_to_check': [
            'Check marriage records of the mother 1–10 years AFTER the birth for legitimation notes ("reconocieron por su hijo natural a...").',
            'Check father\'s will (testamento) — fathers routinely named and endowed natural children in probates.',
        ],
        'calidad_drift_warning': 'Never assume "hijo natural" means the father was unrecorded; many baptisms omit the father, yet later marriage or probate records explicitly name him.',
    },
}

CASTA_ALIASES: dict[str, str] = {
    'espanola': 'espanol', 'blanco': 'espanol', 'blanca': 'espanol', 'branco': 'espanol', 'branca': 'espanol',
    'criolla': 'criollo', 'crioulo': 'criollo', 'crioula': 'criollo',
    'india': 'indio', 'natural': 'indio', 'naturales': 'indio', 'indigena': 'indio',
    'mestiza': 'mestizo', 'mestico': 'mestizo', 'mestica': 'mestizo',
    'castiza': 'castizo',
    'coyota': 'coyote',
    'loba': 'lobo',
    'parda': 'pardo',
    'mulata': 'mulato',
    'morisca': 'morisco',
    'zamba': 'zambo', 'zambaigo': 'zambo', 'cafuzo': 'zambo',
    'ladina': 'ladino',
    'forra': 'forro', 'liberto': 'forro', 'liberta': 'forro',
    'parda forra': 'pardo forro', 'pardo liberto': 'pardo forro',
    'cabocla': 'caboclo',
    'mameluca': 'mameluco',
    'exposita': 'exposito', 'exposto': 'exposito', 'exposta': 'exposito', 'engeitado': 'exposito', 'engeitada': 'exposito',
    'hija natural': 'hijo natural', 'filho natural': 'hijo natural', 'filha natural': 'hijo natural',
}

INDIGENOUS_SURNAME_CATALOG: dict[str, dict[str, Any]] = {
    'Nahuatl (Central Mexico / Puebla / Tlaxcala / Oaxaca)': {
        'exact_names': {
            'moctezuma', 'moteuczoma', 'cuauhtemoc', 'guatemoc', 'xochitl', 'sochitl',
            'chimalpopoca', 'tlacaelel', 'netzahualcoyotl', 'nezahualcoyotl', 'ixcoatl',
            'itzcoatl', 'malintzin', 'tecuichpo', 'axayacatl', 'tizoc', 'ahuitzotl',
            'quetzalcoatl', 'xochicale', 'tlaloc', 'mazatl', 'tepoztecatl', 'popoca',
            'tecuhtli', 'xolotl', 'maxixcatzin', 'xicotencatl', 'cuitlahuac', 'tzontemoc',
            'tecpan', 'copil', 'tlatelolco', 'coatzin', 'tochtli', 'ocelotl',
        },
        'suffixes': ('tzin', 'tlan', 'tepec', 'tecatl', 'popoca', 'catl', 'tzintli', 'xochitl', 'coyotl', 'coatl'),
        'prefixes': ('xochi', 'tlal', 'cuauh', 'tecp', 'chimal', 'quetzal', 'itz', 'huex', 'tzon', 'mictl'),
        'note': (
            'In Central Mexico, Nahuatl surnames appear heavily in 16th–17th c. nobiliary/cacicazgo records, '
            'Tlaxcala/Puebla parish books, and calpulli compound names; many non-noble Nahua families instead took '
            'Spanish saint/devotional names (de la Cruz, de Santiago, de Jesús) after baptism.'
        ),
    },
    'Yucatec Maya (Yucatán / Campeche / Quintana Roo)': {
        'exact_names': {
            'pech', 'canul', 'kanul', 'dzul', 'zul', 'poot', 'balam', 'xiu', 'cocom',
            'cupul', 'chan', 'may', 'tun', 'ek', 'cauich', 'kauich', 'uc', 'uk', 'yam',
            'pat', 'hau', 'moo', 'pool', 'noh', 'tzuc', 'tsuk', 'chuc', 'chi', 'tzab',
            'keb', 'queb', 'ku', 'cuxim', 'mis', 'mex', 'uyub', 'canché', 'canche',
            'cab', 'chel', 'chable', 'camal', 'baas', 'ak', 'ake', 'be', 'cime', 'coh',
            'cot', 'couoh', 'dzip', 'ehuan', 'huchim', 'itzná', 'kantun', 'kin', 'kumul',
            'maas', 'matu', 'mukul', 'naal', 'oxte', 'pacab', 'panti', 'pech', 'polanco',
            'puc', 'puch', 'tamay', 'tuz', 'uicab', 'witz', 'xool', 'yah', 'yeh', 'zib',
        },
        'suffixes': (),
        'prefixes': ('dz', 'tz', 'xh', 'ch'),
        'note': (
            'Yucatec Maya patronymic ch\'ibal lineages (Pech, Canul, Dzul, Poot, Balam, Xiu, Chan, May, Tun, etc.) '
            'survived continuously from pre-Hispanic times into modern Yucatán civil registries! Watch dz/tz, x=sh, '
            'and k/c/qu spelling variation.'
        ),
    },
    'Highland Maya — K\'iche\' / Kaqchikel / Q\'eqchi\' / Mam (Guatemala & Chiapas)': {
        'exact_names': {
            'pop', 'choc', 'chok', 'caal', 'kaal', 'cucul', 'kukul', 'coc', 'kok', 'tzul',
            'tsul', 'yat', 'xol', 'shol', 'batz', 'kawek', 'tzikin', 'ajpub', 'ic', 'ich',
            'pacay', 'pacaj', 'quib', 'kib', 'tiul', 'chen', 'bol', 'maaz', 'tzi', 'sub',
            'sac', 'ixim', 'chay', 'choy', 'perez', 'balam', 'toj', 'xicay', 'cajbon',
            'coj', 'sajche', 'chuc', 'ax', 'quiej', 'quiej', 'xep', 'sic', 'tumin',
        },
        'suffixes': (),
        'prefixes': ('aj', 'ix', 'tz', 'xh', 'quie'),
        'note': (
            'Search AGCA Guatemala (Cofradías, Tributos, Tierras) and FamilySearch Guatemalan parish books '
            '(separate Libros de Naturales/Indios vs. Ladinos). Colonial scribes used "x" for /sh/ (Xol -> Shol) '
            'and "qu/c" for /k/.'
        ),
    },
    'Quechua (Peru / Ecuador / Bolivia / NW Argentina)': {
        'exact_names': {
            'quispe', 'qhispi', 'huaman', 'guaman', 'waman', 'condori', 'cundor', 'choque',
            'choquehuanca', 'ccahuana', 'cahuana', 'yupanqui', 'capac', 'tupac', 'puma',
            'vilca', 'willka', 'rimachi', 'sullca', 'sulca', 'ñahui', 'nahui', 'atahuallpa',
            'atauallpa', 'huayna', 'sinchi', 'inca', 'inga', 'huarcaya', 'guarcaya',
            'huallpa', 'guallpa', 'huanca', 'guanca', 'cusi', 'kusi', 'ccori', 'cori',
            'calla', 'paucar', 'pauqar', 'tito', 'thito', 'ccahuapaza', 'sanca', 'llacta',
            'mayta', 'manco', 'roca', 'ulloa', 'tahuada', 'huarachi', 'pillco', 'pilco',
            'chambi', 'chavez', 'lliclla', 'ccallo', 'auqui', 'auqui', 'apaza', 'mamani',
        },
        'suffixes': ('huanca', 'yupanqui', 'huaman', 'guaman', 'poma', 'puma', 'vilca', 'ccahua', 'cahua', 'mayta'),
        'prefixes': ('cc', 'hua', 'gua', 'll', 'ñ'),
        'note': (
            'Quechua surnames persist heavily across Southern Peru (Cusco, Puno, Apurímac, Ayacucho, Huancavelica), '
            'Bolivia, and highland Ecuador. Watch colonial orthography: Huaman/Guaman/Waman, Ccahuana/Cahuana, '
            'Quispe/Qhispi, Vilca/Willka. Pair parishes with Revisitas de Tributarios (originario vs. forastero).'
        ),
    },
    'Aymara (Altiplano — Puno, La Paz, Oruro, Northern Chile)': {
        'exact_names': {
            'mamani', 'condori', 'apaza', 'quispe', 'choque', 'alanoca', 'limachi',
            'callisaya', 'calisaya', 'nina', 'ticona', 'marca', 'huanca', 'pari',
            'quisbert', 'chura', 'chambi', 'machaca', 'huaylla', 'tarqui', 'larico',
            'copa', 'kopa', 'cutipa', 'colque', 'qullqi', 'katari', 'catari', 'palli',
            'paucara', 'flores', 'chacolla', 'humerez', 'sirpa', 'ayllon', 'tintaya',
            'chuquimia', 'chipana', 'aruni', 'paye', 'calsina', 'yanarico', 'paco',
        },
        'suffixes': ('saya', 'machi', 'noca', 'huanca', 'chambi', 'colque', 'catari'),
        'prefixes': ('ch', 'cc', 'll', 'hua'),
        'note': (
            'Aymara Altiplano surnames (Mamani, Condori, Apaza, Alanoca, Limachi, Callisaya, Ticona, Chura) span '
            'Puno (Peru), La Paz/Oruro/Potosí (Bolivia), and Arica/Tarapacá (Chile)—cross-border mita and highland '
            'ayllu networks mean families frequently appear across all three republics!'
        ),
    },
    'Guaraní (Paraguay / NE Argentina / Southern Brazil)': {
        'exact_names': {
            'guarani', 'guayrara', 'ñeenguirú', 'neenguiru', 'abiaru', 'yvoty', 'mborevi',
            'itapua', 'curuzu', 'tacuari', 'paragua', 'tupa', 'camba', 'carai', 'arapey',
            'piri', 'nandu', 'yacare', 'guazu', 'mirim', 'taquari', 'guayra', 'irazusta',
            'parana', 'yegros', 'cavallero', 'cabañas',
        },
        'suffixes': ('guazu', 'mirim', 'retá', 'reta', 'pucu', 'puku'),
        'prefixes': ('y', 'ñ', 'mb', 'nd', 'gu'),
        'note': (
            'In the 30 Jesuit Reductions (Misiones Jesuíticas, 1609–1767), Guaraní families were recorded by cacicazgo '
            'within each pueblo; after 1767 many shifted to Spanish saint/patronymic surnames while retaining Guaraní '
            'middle/clan names or place origins.'
        ),
    },
    'Mapuche / Mapudungun (Southern Chile & Patagonia)': {
        'exact_names': {
            'catrileo', 'marileo', 'curileo', 'huenuleo', 'huaiquipan', 'guaiquipan',
            'calfupan', 'nahuelpan', 'millapan', 'huenchuman', 'loncoman', 'ancaman',
            'painequeo', 'nancuqueo', 'ñancuqueo', 'llancaqueo', 'curamil', 'huilicura',
            'millacura', 'melillan', 'ancallan', 'millanao', 'catrilaf', 'huenchulaf',
            'coliqueo', 'lemunao', 'antiman', 'painemal', 'lincoman', 'chihuailaf',
            'calfucura', 'catrihual', 'reiman', 'cayupan', 'cayul', 'catricheo',
            'huircan', 'trarupil', 'manquilef', 'mariman', 'levio', 'llancaleo', 'cura',
        },
        'suffixes': (
            'leo', 'leufu', 'pan', 'pangui', 'man', 'manque', 'queo', 'keo', 'cheo',
            'cura', 'kura', 'llan', 'llanca', 'nao', 'nahuel', 'ñanco', 'nanco',
            'huenu', 'guenu', 'filu', 'laf', 'lafquen', 'mal', 'hual', 'mil', 'lef',
        ),
        'prefixes': ('catri', 'calfu', 'milla', 'huen', 'guen', 'llanc', 'ñanc', 'nanc', 'paine', 'curi', 'nahuel', 'antü', 'anti'),
        'note': (
            'Mapuche surnames encode patrilineal kuga/totemic lineages (e.g., -leo river, -pan puma, -man condor, '
            '-queo flint, -cura stone, -llan green bead, -nao jaguar, -laf lake/sea). ALWAYS check Chile\'s 1884–1929 '
            'Títulos de Merced (CONADI Temuco) alongside 1885+ Registro Civil!'
        ),
    },
}

FAKE_SEPHARDIC_COMMON_SURNAMES = {
    'garcia', 'rodriguez', 'martinez', 'hernandez', 'lopez', 'gonzalez', 'perez', 'sanchez',
    'ramirez', 'torres', 'flores', 'rivera', 'gomez', 'diaz', 'cruz', 'morales', 'reyes',
    'ortiz', 'gutierrez', 'chavez', 'ramos', 'vargas', 'castillo', 'jimenez', 'mendoza',
    'ruiz', 'aguilar', 'medina', 'castro', 'delgado', 'vega', 'santos', 'silva', 'souza',
    'sousa', 'pereira', 'oliveira', 'costa', 'ferreira', 'almeida', 'rocha', 'carvalho',
    'martins', 'ribeiro', 'alves', 'gomes', 'lopes', 'fernandes', 'fernandez', 'cardoso',
    'cardenas', 'moreno', 'alonso', 'guerrero', 'salazar', 'cortes', 'romero', 'navarro',
}

DEVOTIONAL_SURNAMES = {
    'de la cruz', 'la cruz', 'cruz', 'de jesus', 'jesus', 'del rosario', 'rosario',
    'de los santos', 'dos santos', 'santos', 'da conceicao', 'conceicao', 'de la concepcion',
    'das chagas', 'dos anjos', 'de los angeles', 'de dios', 'del carmen', 'do carmo',
    'da silva', 'de santiago', 'de la trinidad', 'da trindade', 'espiritu santo',
    'espirito santo', 'de guadalupe', 'de san juan', 'de san jose', 'de san pedro',
}

PREPOSITIONS_SURNAME = {'de', 'del', 'la', 'las', 'los', 'da', 'das', 'do', 'dos', 'y', 'e', 'van', 'von'}


def _expand_colonial_orthography(name: str) -> list[str]:
    """Generate colonial Spanish/Portuguese & Indigenous transcription variants."""
    raw = name.strip()
    if not raw:
        return []
    base = strip_accents(raw).lower()
    variants: set[str] = {raw, base}

    substitutions = [
        (r'^hu', 'gu'),
        (r'^gu', 'hu'),
        (r'^hu', 'w'),
        (r'^w', 'hu'),
        (r'hu([aeiou])', r'gu\1'),
        (r'gu([aeiou])', r'hu\1'),
        (r'x', 'j'),
        (r'j', 'x'),
        (r'x', 's'),
        (r'x', 'sh'),
        (r'qu([ei])', r'k\1'),
        (r'qu([ei])', r'c\1'),
        (r'qu([ao])', r'cu\1'),
        (r'^cc', 'c'),
        (r'^c([aou])', r'cc\1'),
        (r'll', 'y'),
        (r'y', 'i'),
        (r'i', 'y'),
        (r'b', 'v'),
        (r'v', 'b'),
        (r'ph', 'f'),
        (r'th', 't'),
        (r'z', 's'),
        (r's', 'z'),
        (r'c([ei])', r'z\1'),
        (r'z([ei])', r'c\1'),
        (r'dz', 'tz'),
        (r'tz', 'dz'),
        (r'ñ', 'nn'),
        (r'ñ', 'ni'),
        (r'nh', 'n'),
        (r'lh', 'll'),
        (r'ss', 's'),
        (r'ae$', 'aes'),
        (r'aes$', 'ais'),
        (r'ez$', 'es'),
        (r'es$', 'ez'),
    ]

    for pat, repl in substitutions:
        cand = re.sub(pat, repl, base)
        if cand != base:
            variants.add(cand)
            # Also generate accent-preserved/title variants
            variants.add(cand.title())

    # Double-letter Portuguese reduction (e.g. Mattos -> Matos, Mello -> Melo, Souza -> Sousa)
    reduced = re.sub(r'([bcdfglmnprst])\1', r'\1', base)
    if reduced != base:
        variants.add(reduced)
        variants.add(reduced.title())

    return sorted(variants, key=lambda s: (s.lower(), s))[:25]


def _classify_indigenous_surname(surname: str) -> list[dict[str, Any]]:
    norm = strip_accents(surname.strip()).lower()
    if not norm:
        return []
    matches = []
    for fam, info in INDIGENOUS_SURNAME_CATALOG.items():
        reasons = []
        if norm in info['exact_names']:
            reasons.append('exact_catalog_match')
        for suf in info['suffixes']:
            if len(norm) > len(suf) + 1 and norm.endswith(suf):
                reasons.append(f'suffix:-{suf}')
        for pref in info['prefixes']:
            if len(norm) > len(pref) + 2 and norm.startswith(pref):
                reasons.append(f'prefix:{pref}-')
        if reasons:
            matches.append({
                'language_family': fam,
                'match_basis': reasons,
                'confidence_hint': 'HIGH' if 'exact_catalog_match' in reasons else 'MODERATE_PATTERN',
                'archival_note': info['note'],
            })
    return matches


def _parse_dual_order(full_name: str, tradition: str) -> dict[str, Any]:
    tokens = [t for t in full_name.strip().split() if t]
    if len(tokens) < 2:
        return {
            'input_name': full_name,
            'warning': 'Need at least two tokens to parse given vs. dual surname order.',
        }

    # Group particles like "de la Cruz", "dos Santos", "da Silva"
    units: list[str] = []
    i = 0
    while i < len(tokens):
        low = strip_accents(tokens[i]).lower()
        if low in PREPOSITIONS_SURNAME and i + 1 < len(tokens):
            buf = [tokens[i]]
            i += 1
            while i < len(tokens) and strip_accents(tokens[i]).lower() in PREPOSITIONS_SURNAME and i + 1 < len(tokens):
                buf.append(tokens[i])
                i += 1
            if i < len(tokens):
                buf.append(tokens[i])
                i += 1
            units.append(' '.join(buf))
        else:
            units.append(tokens[i])
            i += 1

    devotional_hits = [u for u in units if strip_accents(u).lower() in DEVOTIONAL_SURNAMES]

    out: dict[str, Any] = {
        'input_name': full_name,
        'parsed_units': units,
        'tradition_mode': tradition,
        'devotional_surname_alert': (
            f'Detected religious/devotional unit(s) {devotional_hits}. In colonial Spanish America & Brazil, '
            'names like "de la Cruz", "de Jesús", "del Rosario", "dos Santos", or "da Conceição" were often '
            'adopted by women, expósitos, or converts independently of biological fathers—verify parentage in body text!'
        ) if devotional_hits else None,
    }

    if len(units) >= 3:
        last_two = units[-2:]
        given_guess = ' '.join(units[:-2])
        if tradition in ('spanish', 'both', 'auto'):
            out['spanish_interpretation'] = {
                'likely_given_names': given_guess,
                'likely_apellido_paterno_FATHER': last_two[0],
                'likely_apellido_materno_MOTHER': last_two[1],
                'us_clerk_trap': (
                    f'US censuses/SSNs/draft cards frequently dropped "{last_two[1]}" OR misfiled '
                    f'under "{last_two[1]}" because it stood last!'
                ),
            }
        if tradition in ('brazilian', 'both', 'auto'):
            out['luso_brazilian_interpretation'] = {
                'likely_given_names': given_guess,
                'likely_sobrenome_materno_MOTHER_or_MIDDLE': last_two[0],
                'likely_sobrenome_paterno_FATHER_LAST': last_two[1],
                'order_trap': (
                    f'In Brazil, the paternal surname is typically LAST ("{last_two[1]}"), the exact opposite of '
                    f'Hispanic order—and siblings sometimes selected different grandparent combinations!'
                ),
            }
    else:
        out['single_surname_interpretation'] = {
            'likely_given_name': units[0],
            'likely_surname': units[1],
            'note': 'Only one surname present; check parish books for the omitted maternal (Spanish) or middle (Brazilian) surname.',
        }

    return out


def cmd_decode_casta_and_orthography(args: argparse.Namespace) -> dict[str, Any]:
    """Decode colonial Casta/Calidad terms, Indigenous surnames, orthography & Iberian/Brazilian order."""
    if not any([args.term, args.surname, args.full_name]):
        raise ValueError('Provide at least one of --term, --surname, or --full-name.')

    result: dict[str, Any] = {
        'tool': 'decode-casta-and-orthography',
        'status': 'DETERMINISTIC_FORENSIC_DECODE',
    }

    if args.term:
        terms_raw = [t.strip() for t in args.term.split(',') if t.strip()]
        decoded_terms = []
        for t in terms_raw:
            norm = strip_accents(t).lower()
            canon = CASTA_ALIASES.get(norm, norm)
            entry = CASTA_LEXICON.get(canon)
            if entry:
                decoded_terms.append({'input_term': t, **entry})
            else:
                decoded_terms.append({
                    'input_term': t,
                    'canonical_term': 'Unrecognized or specialized regional casta/status term',
                    'colonial_meaning': (
                        'Not in core casta lexicon; transcribe verbatim in quotes and inspect neighboring entries '
                        'in the same parish book to see how that priest used the term.'
                    ),
                    'parish_books_to_check': [
                        'Libro de Españoles',
                        'Libro de Indios / Naturales',
                        'Libro de Castas / Pardos / Mulatos / Esclavos',
                    ],
                })
        result['casta_calidad_analysis'] = {
            'colonial_segregation_rule': (
                'Spanish American parishes segregated books (Españoles vs. Indios vs. Castas/Pardos/Esclavos) '
                'until ~1821–1824 (and Brazil segregated Escravos/Forros until 1888). Always search ALL parallel '
                'registers for the exact same years and parish.'
            ),
            'terms': decoded_terms,
        }

    if args.surname:
        s_raw = args.surname.strip()
        s_norm = strip_accents(s_raw).lower()
        ind_matches = _classify_indigenous_surname(s_raw)
        variants = _expand_colonial_orthography(s_raw)
        is_common_sephardic_bait = s_norm in FAKE_SEPHARDIC_COMMON_SURNAMES
        result['surname_analysis'] = {
            'input_surname': s_raw,
            'indigenous_family_matches': ind_matches if ind_matches else [
                {
                    'language_family': 'No exact Indigenous-lexicon match (likely Iberian, devotional, or uncataloged local surname)',
                    'note': 'Remember many Indigenous & Afro-Latino families adopted Spanish/Portuguese surnames at baptism without altering biological roots.',
                }
            ],
            'colonial_orthographic_variants': variants,
            'sephardic_surname_firewall': {
                'flagged_as_viral_list_bait': is_common_sephardic_bait,
                'rule': (
                    'FAKE SEPHARDIC SURNAME LIST FIREWALL: Common Iberian surnames (García, Rodríguez, Martínez, '
                    'Pérez, Gómez, Silva, Pereira, Oliveira, etc.) NEVER prove Jewish/Converso ancestry on their own. '
                    'Require continuous documentary linkage to an Inquisition trial, Limpieza de Sangre dossier, or '
                    'documented colonial converso pioneer.'
                ),
            },
        }

    if args.full_name:
        result['dual_surname_order_analysis'] = _parse_dual_order(args.full_name, args.tradition)

    return result


# =============================================================================
# 6. Deterministic Analyzer: decode-dispensa-and-padron
# =============================================================================

PADRON_LEXICON: dict[str, dict[str, str]] = {
    'tributario': {
        'term': 'Tributario (Indio Tributario / Tributario Entero)',
        'meaning': (
            'Adult Indigenous male (usually ages 18–50) legally liable for royal head-tax (tributo) and labor service '
            '(mita / repartimiento). Listed by name with spouse and children in colonial Revisitas de Tributarios!'
        ),
        'archive_tip': 'Check AGN Peru (Tributos), ABNB Sucre (Revisitas), AGN Mexico (Tributos), ANE Quito (Indígenas).',
    },
    'proximo a tributar': {
        'term': 'Próximo a Tributar (or Muchacho / Reservado)',
        'meaning': (
            'Teenage boy (typically ages 13–17) recorded in a Visita/Revisita just before entering tributary age (18), '
            'versus "Reservado" (exempt due to age >50, illness, or cacique/alcalde office).'
        ),
        'archive_tip': 'High-value age bracket! A boy listed as "próximo" in a 1785 revisita was born ~1768–1772.',
    },
    'originario': {
        'term': 'Originario (Indio Originario con Tierras)',
        'meaning': (
            'Indigenous resident descending from the ancestral ayllu / pueblo de indios with communal land rights '
            '(paying higher tribute than forasteros but rooted in that community across generations).'
        ),
        'archive_tip': 'Anchor originario families in local Padrón/Visita series and Cofradía/Testamento records.',
    },
    'forastero': {
        'term': 'Forastero / Agregado / Llactaruna (Andes & Mexico)',
        'meaning': (
            'Indigenous migrant living outside their ancestral ayllu/pueblo (often to escape Potosí/Huancavelica mita '
            'or heavy tribute). Colonial revisitas frequently record the forastero\'s HOME pueblo/provincia of origin!'
        ),
        'archive_tip': 'CRITICAL BREAKTHROUGH: When an Andean line stalls in a mining/hacienda parish, search Revisitas for "forastero natural de..." to jump back to the home village!',
    },
    'yanacona': {
        'term': 'Yanacona (Andes)',
        'meaning': (
            'Indigenous laborer permanently attached to a Spanish hacienda, estate, or urban household rather than '
            'a communal ayllu (exempt from rotational mita but bound to the estate).'
        ),
        'archive_tip': 'Trace yanaconas through hacienda estate inventories, notarial protocolos, and nearby rural parishes.',
    },
    'ayllu': {
        'term': 'Ayllu (Andean Kinship & Territorial Lineage Unit)',
        'meaning': (
            'Pre-Hispanic and colonial Andean corporate kinship-land clan (grouped into Upper/Lower moieties: '
            'Hanansaya / Hurinsaya). Colonial parish baptisms and revisitas routinely record the exact ayllu name!'
        ),
        'archive_tip': 'Always transcribe the ayllu and parcialidad name (Hanansaya/Hurinsaya)—same-surname individuals in different ayllus may belong to distinct clans.',
    },
    'parcialidad': {
        'term': 'Parcialidad / Barrio / Calpulli',
        'meaning': (
            'Subdivision of a Pueblo de Indios (e.g., San Juan, Santiago, Hanansaya, Hurinsaya). Priests sorted '
            'tribute and parish entries by parcialidad/barrio.'
        ),
        'archive_tip': 'When multiple people share a common Indigenous surname in a town, separate lines by parcialidad/calpulli.',
    },
    'cacique': {
        'term': 'Cacique / Kuraka / Gobernador de Indios',
        'meaning': (
            'Hereditary Indigenous noble/community leader serving as intermediary with Spanish authorities. Families '
            'preserved multi-generation pedigrees inside cacicazgo succession lawsuits!'
        ),
        'archive_tip': 'Search AGN Mexico (Vínculos/Tierras), AGN Colombia (Caciques e Indios), AGN Peru (Derecho Indígena), ABNB Sucre, and AGI Informaciones de Méritos y Servicios.',
    },
    'vecino': {
        'term': 'Vecino / Vecina (vs. Morador / Residente)',
        'meaning': (
            'Full taxpaying/property-holding municipal citizen ("vecino") with voting/cabildo rights, contrasted with '
            '"morador" or "residente" (temporary or non-privileged resident). Note: "vecino" does NOT automatically '
            'mean "español" in late colonial borderlands—many mestizos, genízaros, and pardos held vecino status.'
        ),
        'archive_tip': 'Check Cabildo actas, Padrones de Vecindario, and notarial protocols.',
    },
    'encomienda': {
        'term': 'Encomienda / Encomendero / Repartimiento',
        'meaning': (
            '16th–17th c. Crown grant assigning Indigenous tribute/labor from specific pueblos to a Spanish encomendero '
            '(later abolished/reverted to the Crown). Encomienda visitas list every tributary household head!'
        ),
        'archive_tip': 'Search AGI Justicia / Escribanía / Patronato (PARES) and regional AGN series.',
    },
    'reduccion': {
        'term': 'Reducción / Congregación / Pueblo de Indios',
        'meaning': (
            'Resettlement of dispersed Indigenous hamlets into nucleated Spanish-grid mission towns (1550s–1600s in Peru '
            'under Viceroy Toledo & Mexico Congregaciones; 1609–1767 Jesuit Reductions in Paraguay/Misiones/Chiquitos).'
        ),
        'archive_tip': 'To find pre-1600 origins, identify which older dispersed hamlets were consolidated into the reducción.',
    },
    'genizaro': {
        'term': 'Genízaro (New Mexico & Northern Borderlands)',
        'meaning': (
            'Detribalized Plains/Apache/Navajo/Ute/Comanche captives ransomed or baptized into Spanish frontier '
            'settlements (Abiquiú, Tomé, Belén, San Miguel del Vado, Santa Fe) serving as frontier militia.'
        ),
        'archive_tip': 'Search Archdiocese of Santa Fe baptisms ("indio de rescate" / "criado de...") and New Mexico SANM censuses.',
    },
    'soldado de cuera': {
        'term': 'Soldado de Cuera (Presidio Leather-Jacket Soldier)',
        'meaning': (
            'Spanish frontier cavalry stationed at Northern New Spain presidios (Sonora, Chihuahua, Coahuila, Texas, '
            'New Mexico, Alta California). Left detailed Hojas de Servicio, Filaciones (physical descriptions!), and marriage licenses.'
        ),
        'archive_tip': 'Check AGN Mexico Provincias Internas / Indiferente de Guerra, Bexar Archives, and Huntington ECPP.',
    },
    'sesmaria': {
        'term': 'Sesmaria (Colonial Brazil Land Grant)',
        'meaning': (
            'Royal Portuguese land grant conferred until 1822 in Brazil—naming petitioner, neighbors (confrontações), '
            'family service, and exact sertão river/valley.'
        ),
        'archive_tip': 'Search Arquivo Nacional SIAN, Projeto Resgate (AHU), and state public archives (SP, MG, BA, PE, CE, RS).',
    },
    'bandeirante': {
        'term': 'Bandeirante / Sertanista (São Paulo & Interior Brazil)',
        'meaning': (
            '17th–18th c. Luso-Brazilian & Mameluco expeditionaries from São Vicente/São Paulo pushing into Minas '
            'Gerais, Goiás, Mato Grosso, and the South.'
        ),
        'archive_tip': 'Start with Silva Leme Genealogia Paulistana (ia-latam-genealogy) and Inventários e Testamentos de São Paulo.',
    },
    'quilombola': {
        'term': 'Quilombola / Mocambo / Palenque',
        'meaning': (
            'Self-emancipated Afro-descendant community (Quilombo/Mocambo in Brazil; Palenque in Colombia/Cuba/Ecuador). '
            'Documented in colonial military expedition logs, judicial devassas, and modern INCRA/constitutional land titles.'
        ),
        'archive_tip': 'Search Arquivo Nacional SIAN, Fundação Cultural Palmares (Brazil), and AGN Colombia Negros y Esclavos.',
    },
}

PADRON_ALIASES: dict[str, str] = {
    'tributos': 'tributario', 'indio tributario': 'tributario', 'tributarios': 'tributario',
    'reservado': 'proximo a tributar', 'muchacho': 'proximo a tributar',
    'originarios': 'originario',
    'forasteros': 'forastero', 'agregado': 'forastero', 'agregados': 'forastero',
    'yanaconas': 'yanacona',
    'ayllus': 'ayllu', 'hanansaya': 'ayllu', 'hurinsaya': 'ayllu',
    'parcialidades': 'parcialidad', 'calpulli': 'parcialidad', 'barrio': 'parcialidad',
    'kuraka': 'cacique', 'curaca': 'cacique', 'cacicazgo': 'cacique', 'gobernador de indios': 'cacique',
    'vecinos': 'vecino', 'morador': 'vecino',
    'encomendero': 'encomienda', 'repartimiento': 'encomienda',
    'congregacion': 'reduccion', 'pueblo de indios': 'reduccion', 'misiones': 'reduccion',
    'genizaros': 'genizaro', 'indio de rescate': 'genizaro',
    'presidio': 'soldado de cuera', 'hoja de servicio': 'soldado de cuera', 'filiacion': 'soldado de cuera',
    'sesmarias': 'sesmaria',
    'bandeirantes': 'bandeirante', 'sertanista': 'bandeirante',
    'quilombo': 'quilombola', 'mocambo': 'quilombola', 'palenque': 'quilombola',
}


def _decode_dispensa_degree(raw_degree: str) -> dict[str, Any]:
    text = strip_accents(raw_degree.strip()).lower()
    is_afinidad = 'afin' in text
    is_ilicita = 'ilicit' in text or 'copula' in text
    is_espiritual = 'espiritual' in text or 'compadraz' in text

    if is_espiritual:
        return {
            'input_degree': raw_degree,
            'kind': 'Impedimento de Parentesco Espiritual (Compadrazgo)',
            'meaning': (
                'Canonical impediment arising NOT from blood, but from godparenthood (baptism or confirmation '
                'sponsor between one spouse and the other\'s parent/sibling/previous child). Confirms close social '
                'or familial proximity—read witness depositions carefully!'
            ),
            'generations_to_common_ancestor': None,
        }

    nums = [int(n) for n in re.findall(r'\b([1-6])\b', re.sub(r'[º°o]', '', text))]
    if not nums:
        return {
            'input_degree': raw_degree,
            'warning': (
                'Could not extract canonical degrees (1–6). Examples: "2º con 2º", "3 con 4", '
                '"4º grado igual", "afinidad 2 con 2".'
            ),
        }

    d1 = nums[0]
    d2 = nums[1] if len(nums) >= 2 else nums[0]
    lo, hi = min(d1, d2), max(d1, d2)

    if is_afinidad:
        kin_map = {
            (1, 1): 'Widow/widower marrying deceased spouse\'s sibling (1st degree affinity) — or parent/child in illicit union',
            (1, 2): 'Marrying deceased spouse\'s aunt/uncle or niece/nephew (1st with 2nd degree affinity)',
            (2, 2): 'Marrying deceased spouse\'s 1st cousin (2nd degree affinity)',
            (3, 3): 'Marrying deceased spouse\'s 2nd cousin (3rd degree affinity)',
        }
        return {
            'input_degree': raw_degree,
            'kind': 'Dispensa de Afinidad' + (' (por Cópula Ilícita)' if is_ilicita else ' (por Matrimonio Anterior)'),
            'canonical_degrees': f'{d1}º con {d2}º',
            'generations_from_previous_partner_to_shared_ancestor': [d1, d2],
            'relationship_meaning': kin_map.get(
                (lo, hi),
                f'One spouse is related to the OTHER spouse\'s former partner/spouse at canonical {d1}º con {d2}º.',
            ),
            'genealogical_goldmine': (
                'Affinity dispensations PROVE a previous marriage or prior partner—often revealing an otherwise '
                'unrecorded half-sibling or earlier spouse whose death record is missing!'
            ),
        }

    # Consanguinity (canon law post-1215 Fourth Lateran Council counting generations back to common ancestor)
    rel_labels = {
        (1, 1): 'Siblings (1º con 1º — rarely/never dispensed)',
        (1, 2): 'Uncle/Aunt with Niece/Nephew (1º con 2º — papal/special dispensation)',
        (2, 2): '1st Cousins (Primos hermanos / Segundo grado igual)',
        (2, 3): '1st Cousins Once Removed (Tío segundo con sobrina segunda / Segundo con tercer grado)',
        (2, 4): '1st Cousins Twice Removed (Segundo con cuarto grado)',
        (3, 3): '2nd Cousins (Primos segundos / Tercer grado igual)',
        (3, 4): '2nd Cousins Once Removed (Tercer con cuarto grado)',
        (4, 4): '3rd Cousins (Primos terceros / Cuarto grado igual)',
        (4, 5): '3rd Cousins Once Removed (rarely required pre-1917; post-1917 Code of Canon Law ended 4th-degree requirement)',
    }

    civil_degree = d1 + d2
    common_anc_label = {
        2: 'Grandparents (abuelos)',
        3: 'Great-grandparents (bisabuelos)',
        4: '2x-Great-grandparents (tatarabuelos)',
        5: '3x-Great-grandparents (cuartos abuelos)',
    }

    return {
        'input_degree': raw_degree,
        'kind': 'Dispensa de Consanguinidad (Pre-1917 / 1917 Canon Law)',
        'canonical_degrees': f'{d1}º con {d2}º' + (' (igual)' if d1 == d2 else ' (desigual / mixto)'),
        'civil_law_degree_equivalent': f'{civil_degree}º grado civil',
        'relationship': rel_labels.get((lo, hi), f'Consanguineous relatives at canonical {d1}º con {d2}º'),
        'generations_back_spouse_A': d1,
        'generations_back_spouse_B': d2,
        'common_ancestor_tier_for_deeper_spouse': common_anc_label.get(hi, f'{hi} generations back'),
        'expected_drawn_tree_depth': (
            f'Expect the diocesan expediente to name at least {d1} ancestral generation(s) for Spouse A and '
            f'{d2} generation(s) for Spouse B converging at their shared {common_anc_label.get(hi, "ancestors")}!'
        ),
        'trap_warning': (
            'Note 1917 Code of Canon Law (effective May 1918) changed counting and narrowed dispensations to 3rd degree '
            'collateral (modern 2nd cousins); in 1983 Canon Law, degrees switched to civil counting (1st cousins = 4th degree). '
            'For all colonial and 19th-c. Latin American dispensas, ALWAYS use pre-1917 canonical counting shown above!'
        ),
    }


def cmd_decode_dispensa_and_padron(args: argparse.Namespace) -> dict[str, Any]:
    """Analyze Catholic Dispensas de Consanguinidad/Afinidad & colonial Padron/Visita/Tributo terms."""
    if not args.degree and not args.term:
        raise ValueError('Provide --degree and/or --term for decode-dispensa-and-padron.')

    out: dict[str, Any] = {
        'tool': 'decode-dispensa-and-padron',
        'status': 'DETERMINISTIC_CANON_AND_ADMIN_DECODE',
    }

    if args.degree:
        out['dispensa_analysis'] = _decode_dispensa_degree(args.degree)

    if args.term:
        terms_raw = [t.strip() for t in args.term.split(',') if t.strip()]
        decoded = []
        for t in terms_raw:
            norm = strip_accents(t).lower()
            canon = PADRON_ALIASES.get(norm, norm)
            entry = PADRON_LEXICON.get(canon)
            if entry:
                decoded.append({'input_term': t, **entry})
            else:
                decoded.append({
                    'input_term': t,
                    'term': 'Unrecognized colonial administrative term',
                    'meaning': 'Check exact wording inside the Visita/Padrón/Tributo header to see local fiscal definition.',
                    'archive_tip': 'Consult AGN Mexico / AGN Peru / ABNB Sucre / AGN Colombia / PARES glossaries.',
                })
        out['padron_visita_analysis'] = decoded

    return out


# =============================================================================
# 7. Deterministic Router: route-latam-deep (7 Corridors)
# =============================================================================

CORRIDOR_ROUTES: dict[str, dict[str, Any]] = {
    'mexico-northern-frontier-central': {
        'title': 'Mexico (Central, Bajío, Oaxaca) & Northern Frontier Misiones / Presidios (US Southwest)',
        'parish_segregation_end': '~1821–1824 (after Mexican Independence; check Españoles, Indios & Castas books before 1824)',
        'civil_registration_start': '1859 (Reform Laws), nationwide consolidation ~1867+; only surviving nominal census: 1930',
        'verified_cli_tools': [
            'nara-latam-border --scope mexico-border-crossings (1895-1964 M1711/A3379)',
            'nara-latam-border --scope bracero-program (1942-1964)',
            'nara-latam-border --scope mexican-revolution-consular / us-southwest-borderlands',
            'ia-latam-genealogy --scope mexico-padrones-cronicas',
            'wikidata-latam-colonial (Oaxaca, Chihuahua, Sonora, Santa Fe, San Antonio)',
        ],
        'documented_archives': [
            'FamilySearch Mexico Catholic & Registro Civil collections (DOCUMENTED — browse unindexed municipal/parish catalogs!)',
            'AGN Mexico (Indios, Tierras, Tributos, Californias, Provincias Internas, Inquisición, Vínculos — DOCUMENTED)',
            'Diocesan Informaciones Matrimoniales (Morelia/Michoacán, Guadalajara, Puebla, Oaxaca, Durango — DOCUMENTED)',
            'Bexar Archives (Texas 1717-1836), New Mexico SANM & Diligencias Matrimoniales, Huntington ECPP California (DOCUMENTED)',
            'PARES / AGI Seville — Audiencia de México & Guadalajara, Pasajeros a Indias (DOCUMENTED)',
        ],
        'critical_traps': [
            'Missing siblings in Libro de Españoles are frequently baptized in Libro de Castas or Libro de Indios.',
            '1910–1920 Mexican Revolution destroyed or displaced municipal civil books—bridge via diocesan duplicate parish books & NARA border crossings.',
            'US-Southwest Genízaros and "indios de rescate" appear inside Spanish parish books under captors\'/godparents\' surnames.',
        ],
    },
    'andean-peru-bolivia-ecuador': {
        'title': 'Andean Highlands & Coast (Peru, Bolivia / Charcas, Ecuador / Quito)',
        'parish_segregation_end': '~1821–1825 (check Libros de Españoles vs. Indios/Naturales vs. Castas/Pardos/Esclavos)',
        'civil_registration_start': 'Peru 1852 (uneven outside Lima until ~1890s–1930s); Bolivia 1898/1940; Ecuador 1900',
        'verified_cli_tools': [
            'ia-latam-genealogy --scope andean-visitas-tributos',
            'wikidata-latam-colonial (Cusco, Potosí, Sucre/La Plata, Quito)',
            'europeana-latam-iberia --scope spain-indias-maps',
        ],
        'documented_archives': [
            'FamilySearch Peru, Bolivia & Ecuador Catholic parish registers (DOCUMENTED)',
            'AGN Peru (Derecho Indígena, Tributos, Protocolos Notariales) & Archivo Regional del Cusco (DOCUMENTED)',
            'ABNB Sucre — Archivo y Biblioteca Nacionales de Bolivia (Minas, Revisitas, Expedientes Coloniales — DOCUMENTED)',
            'ANE Quito — Archivo Nacional del Ecuador (Indígenas, Cacicazgos, Esclavos, Real Hacienda — DOCUMENTED)',
            'PARES / AGI Seville — Audiencias of Lima, Charcas & Quito (DOCUMENTED)',
        ],
        'critical_traps': [
            'Trans-regional Forastero migration: highland families moved hundreds of kilometers to avoid Potosí/Huancavelica mita—check Revisitas for "forastero natural de..."!',
            'Always record the Ayllu and Parcialidad (Hanansaya/Hurinsaya) alongside Quechua/Aymara surnames (Quispe, Mamani, Condori, Huamán).',
            'Orthographic drift: Huamán/Guamán/Waman, Ccahuana/Cahuana, Callisaya/Calisaya.',
        ],
    },
    'brazil-interior-and-immigrants': {
        'title': 'Interior Brazil (Sertão, Minas, Bahia, Pernambuco, São Paulo Bandeirantes, Escravos & Southern Colonização)',
        'parish_segregation_end': '1888 abolition for Livros de Escravos e Forros (civil Cartórios began 1 Jan 1889; select cities 1874)',
        'civil_registration_start': '1 Jan 1889 nationwide (1874 select cities); request Inteiro Teor per CNJ Provimento 149/2023',
        'verified_cli_tools': [
            'ia-latam-genealogy --scope brazil-genealogia-paulistana (Silva Leme & IHGSP)',
            'wikidata-latam-colonial (Ouro Preto/Vila Rica, São Paulo, Recife, Salvador)',
            'europeana-latam-iberia --scope portugal-brazil-ultramar',
        ],
        'documented_archives': [
            'FamilySearch Brazil Catholic & Cartório Civil collections (DOCUMENTED)',
            'Arquivo Nacional SIAN (1875-1987 Rio arrivals, Sesmarias, Judicial — DOCUMENTED)',
            'Museu da Imigração SP (Hospedaria do Brás 1887+ & Santos — DOCUMENTED) & State Immigrant Portals (SC/PR/RS/ES/MG)',
            'Hemeroteca Digital Brasileira (memoria.bn.gov.br — CAPTCHA-gated, DOCUMENTED)',
            'Arquivo Público do Estado de São Paulo (Maços de População 1765-1866) & Arquivo Público Mineiro (DOCUMENTED)',
        ],
        'critical_traps': [
            'Luso-Brazilian surname order puts Maternal BEFORE Paternal (father\'s surname last — opposite of Spanish!).',
            'Check BOTH Livres/Forros AND Escravos books + Cartórios de Notas (Escrituras de Alforria) + Inventários Post-Mortem.',
            'Southern Colonização: link immigrant ship lists to Núcleos/Lotes Coloniais (Linha/Travessão/Lote) to bridge back to Europe/Japan.',
        ],
    },
    'colombia-venezuela-gran-colombia': {
        'title': 'Gran Colombia (Colombia / New Granada & Venezuela)',
        'parish_segregation_end': '~1821–1824 (separate Españoles, Indios & Pardos/Esclavos books; abolition Colombia 1851, Venezuela 1854)',
        'civil_registration_start': 'Colombia 1853/1938 (parish certificates remained primary legal proof until 1938!); Venezuela 1873',
        'verified_cli_tools': [
            'ia-latam-genealogy --scope gran-colombia-central-america',
            'wikidata-latam-colonial (Bogotá / Santa Fe, Cartagena, Popayán, Caracas)',
            'europeana-latam-iberia --scope spain-indias-maps',
        ],
        'documented_archives': [
            'AGN Colombia (Caciques e Indios, Negros y Esclavos, Genealogías, Poblaciones, Capellanías — DOCUMENTED)',
            'FamilySearch Colombia & Venezuela Catholic parishes + Venezuelan Matrículas de Parroquia (DOCUMENTED)',
            'Regional Colombian archives: Antioquia (Medellín), Boyacá (Tunja), Cauca (Popayán) (DOCUMENTED)',
            'Archivo General de la Nación (Caracas) & Gracias al Sacar / Limpieza de Sangre dossiers (DOCUMENTED)',
            'PARES / AGI Seville — Audiencia de Santa Fe & Caracas (DOCUMENTED)',
        ],
        'critical_traps': [
            'In Colombia prior to 1938, Catholic parish baptisms/marriages serve as primary civil proof—never skip diocesan dispensas!',
            'In Venezuela, annual Matrículas de Parroquia list entire households by street/hacienda including enslaved & pardo members.',
        ],
    },
    'central-america-maya': {
        'title': 'Central America & Maya Highlands (Guatemala, El Salvador, Honduras, Nicaragua, Costa Rica, Panama)',
        'parish_segregation_end': '~1821–1824 (Guatemala split Libros de Naturales/Indios vs. Españoles/Ladinos)',
        'civil_registration_start': 'Guatemala 1877 (RENAP modern); Costa Rica 1888 (TSE); El Salvador ~1880s; Honduras 1881; Nicaragua 1879; Panama 1914',
        'verified_cli_tools': [
            'ia-latam-genealogy --scope gran-colombia-central-america',
            'wikidata-latam-colonial (Antigua Guatemala, Comayagua, Cartago, León)',
            'nara-latam-border --scope central-south-america',
        ],
        'documented_archives': [
            'AGCA Guatemala — Archivo General de Centro América (Tierras, Tributos, Cofradías, Protocolos — DOCUMENTED)',
            'TSE Costa Rica (Tribunal Supremo de Elecciones — DOCUMENTED) & Cartago colonial protocolos',
            'FamilySearch Guatemala, Costa Rica, El Salvador, Honduras, Nicaragua & Panama Catholic/Civil collections (DOCUMENTED)',
            'PARES / AGI Seville — Audiencia de Guatemala & Tierra Firme/Panamá (DOCUMENTED)',
        ],
        'critical_traps': [
            'In Guatemala, "Ladino" means non-Indigenous Hispanicized/Mestizo person — NEVER Judeo-Spanish!',
            'Civil wars (Guatemala, El Salvador) & 1931/1972 Managua earthquakes destroyed municipal civil books—recover via diocesan curia parish duplicates.',
            'For Limón (Costa Rica) & Panama Canal Zone Afro-Caribbean migrants, pair with caribbean-west-indian-and-creole-genealogy.',
        ],
    },
    'southern-cone-ar-uy-cl-py': {
        'title': 'Southern Cone (Argentina, Uruguay, Chile & Paraguay)',
        'parish_segregation_end': '~1813–1824 (Buenos Aires/Chile/Uruguay kept Libros de Naturales/Castas/Morenos into early 1800s)',
        'civil_registration_start': 'Uruguay 1879; Chile 1885; Argentina 1884–1889 (varies by province); Paraguay 1880/1899',
        'verified_cli_tools': [
            'ia-latam-genealogy --scope southern-cone',
            'wikidata-latam-colonial (Asunción, Temuco, Tucumán, Salta, Córdoba, Montevideo)',
            'europeana-latam-iberia --scope emigration-diaspora',
        ],
        'documented_archives': [
            'CEMLA Argentina (cemla.com/buscador/ — 4M+ arrivals 1800-1960; CAPTCHA-gated, DOCUMENTED)',
            'FamilySearch Argentina (1869 & 1895 National Censuses + parishes), Chile (1885+ Registro Civil & parishes), Uruguay (DOCUMENTED)',
            'CONADI Archivo General de Asuntos Indígenas (Temuco, Chile) — Mapuche Títulos de Merced 1884-1929 (DOCUMENTED)',
            'Archivo Nacional de Asunción (Paraguay — Jesuit Misiones & Triple Alliance aftermath) (DOCUMENTED)',
            'Abuelas de Plaza de Mayo / CONADI Argentina (1976-1983 Desaparecidos reunification — DOCUMENTED)',
        ],
        'critical_traps': [
            'CEMLA uses CAPTCHAs — search interactively in a browser, never automate.',
            'Northwestern Argentina (Salta, Jujuy, Tucumán, Santiago del Estero) shares Andean Quechua/Charcas colonial visitas with Bolivia.',
            'Paraguay post-1870 War of the Triple Alliance: heavy male mortality created multi-generation matrilineal households.',
            'Chilean Mapuche lineages: link 1885+ Registro Civil directly to 1884-1929 Títulos de Merced household lists.',
        ],
    },
    'indigenous-casta-parish-strategy': {
        'title': 'Master Cross-Regional Strategy for Segregated & Missing Colonial Parish Books',
        'parish_segregation_end': '1821–1824 (Spanish America) / 1888 (Brazil slavery abolition)',
        'civil_registration_start': '1852–1900 depending on republic (always exhaust civil & border records first!)',
        'verified_cli_tools': [
            'decode-casta-and-orthography (book-split diagnostics, calidad drift, Indigenous surname & orthography expansion)',
            'decode-dispensa-and-padron (canon-law kinship charts & tributary/visita terms)',
            'nara-latam-border & ia-latam-genealogy & wikidata-latam-colonial',
        ],
        'documented_archives': [
            '1. Lock municipio/parroquia via civil/border records (Registro Civil / Cartórios / NARA / CEMLA / Museu da Imigração)',
            '2. Open ALL parallel colonial parish books (Españoles, Indios, Castas, Pardos, Esclavos) for +/-15 years',
            '3. Pull Diocesan Informaciones Matrimoniales / Dispensas for 3-to-4-generation drawn trees',
            '4. Cross-index Compadrazgo (padrinos), Cofradías, and Notarial Testamentos / Alforrias',
            '5. Escalate to Visitas, Revisitas de Tributarios, Padrones, Sesmarias & PARES/AGI',
        ],
        'critical_traps': [
            'Never trust a negative search if you only opened Libro de Españoles or only checked indexed transcripts.',
            'Enforce Fake Sephardic Surname List & Royal Aztec/Inca Descent Firewalls at every step.',
        ],
    },
}


def cmd_route_latam_deep(args: argparse.Namespace) -> dict[str, Any]:
    """Route research across 7 deep Latin American & Indigenous/Mestizo corridors."""
    corridor = (args.corridor or 'all').strip().lower()
    if corridor == 'all':
        return {
            'tool': 'route-latam-deep',
            'status': 'DETERMINISTIC_ARCHIVAL_ROUTER',
            'corridors_count': len(CORRIDOR_ROUTES),
            'corridors': CORRIDOR_ROUTES,
        }
    if corridor not in CORRIDOR_ROUTES:
        raise ValueError(
            f'Unknown --corridor {args.corridor!r}. Choose from: {", ".join(["all", *CORRIDOR_ROUTES.keys()])}'
        )
    return {
        'tool': 'route-latam-deep',
        'status': 'DETERMINISTIC_ARCHIVAL_ROUTER',
        'corridor': corridor,
        **CORRIDOR_ROUTES[corridor],
    }


# =============================================================================
# CLI Parser
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Brazilian, Mexican & Andean Indigenous/Mestizo Genealogy CLI (100% stdlib)',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. nara-latam-border
    p_nara = sub.add_parser(
        'nara-latam-border',
        help='Live HTTP 200 NARA Catalog v3 (US-Mexico Border Crossings, Bracero, Revolution, Southwest & LatAm)',
    )
    p_nara.add_argument('--query', default='', help='Search keywords (WAF-safe ASCII sanitization applied)')
    p_nara.add_argument('--naid', default='', help='Specific NARA naId to fetch')
    p_nara.add_argument('--scope', default='all', choices=sorted(NARA_LATAM_SCOPES.keys()))
    p_nara.add_argument('--record-group', default='', help='Filter by NARA Record Group number (e.g. 85, 59, 174)')
    p_nara.add_argument('--online-only', action='store_true', help='Restrict to digitized/online NARA records')
    p_nara.add_argument('--raw', action='store_true', help='Send query without auto-appending scope suffix')
    p_nara.add_argument('--limit', type=int, default=10)
    p_nara.add_argument('--page', type=int, default=1)
    p_nara.add_argument('--output', default=None)

    # 2. ia-latam-genealogy
    p_ia = sub.add_parser(
        'ia-latam-genealogy',
        help='Live HTTP 200 Internet Archive (Genealogia Paulistana, AGI catalogs, padrones, visitas)',
    )
    p_ia.add_argument('--query', default='', help='Search query')
    p_ia.add_argument('--scope', default='all', choices=sorted(IA_LATAM_SCOPES.keys()))
    p_ia.add_argument('--year-min', default='')
    p_ia.add_argument('--year-max', default='')
    p_ia.add_argument('--raw', action='store_true', help='Do not append geographic/source scope clause')
    p_ia.add_argument('--limit', type=int, default=10)
    p_ia.add_argument('--page', type=int, default=1)
    p_ia.add_argument('--output', default=None)

    # 3. wikidata-latam-colonial
    p_wd = sub.add_parser(
        'wikidata-latam-colonial',
        help='Live HTTP 200 Wikidata MediaWiki API (colonial places & municipalities in es/pt/qu/ay/nah/gn/en + P625)',
    )
    p_wd.add_argument('--query', required=True, help='Place, colonial jurisdiction, or historical figure')
    p_wd.add_argument('--language', default='en', help='Search language (en, es, pt, qu, ay, nah, gn)')
    p_wd.add_argument('--kind', default='all', choices=('all', 'place', 'person'))
    p_wd.add_argument('--limit', type=int, default=5)
    p_wd.add_argument('--output', default=None)

    # 4. europeana-latam-iberia
    p_eu = sub.add_parser(
        'europeana-latam-iberia',
        help='Live HTTP 200 Europeana v2 (Iberian-American colonial maps, Ultramar & emigration)',
    )
    p_eu.add_argument('--query', required=True, help='Search query')
    p_eu.add_argument('--scope', default='all', choices=sorted(EUROPEANA_SCOPES.keys()))
    p_eu.add_argument('--media-type', default='ALL', choices=('ALL', 'TEXT', 'IMAGE'))
    p_eu.add_argument('--limit', type=int, default=10)
    p_eu.add_argument('--output', default=None)

    # 5. decode-casta-and-orthography
    p_casta = sub.add_parser(
        'decode-casta-and-orthography',
        help='Deterministic decoder for Casta/Calidad parish terms, Indigenous surnames, orthography & surname order',
    )
    p_casta.add_argument('--term', default='', help='Colonial casta/calidad term(s), comma-separated (e.g. "pardo forro, coyote")')
    p_casta.add_argument('--surname', default='', help='Surname to classify (Nahuatl/Maya/Quechua/Aymara/Guarani/Mapudungun) & expand orthography')
    p_casta.add_argument('--full-name', default='', help='Full name to parse Hispanic vs. Brazilian surname order & devotional traps')
    p_casta.add_argument('--tradition', default='auto', choices=('auto', 'spanish', 'brazilian', 'both'))
    p_casta.add_argument('--output', default=None)

    # 6. decode-dispensa-and-padron
    p_disp = sub.add_parser(
        'decode-dispensa-and-padron',
        help='Deterministic analyzer for Catholic Dispensas de Consanguinidad/Afinidad & Padron/Visita/Tributo terms',
    )
    p_disp.add_argument('--degree', default='', help='Canonical degree string (e.g. "3º con 4º", "2 con 2", "afinidad 2 con 2")')
    p_disp.add_argument('--term', default='', help='Colonial padron/visita/tributo term(s), comma-separated (e.g. "forastero, ayllu")')
    p_disp.add_argument('--output', default=None)

    # 7. route-latam-deep
    p_route = sub.add_parser(
        'route-latam-deep',
        help='7-corridor deep LatAm & Indigenous/Mestizo archival router with VERIFIED/DOCUMENTED tags',
    )
    p_route.add_argument(
        '--corridor',
        default='all',
        choices=['all', *CORRIDOR_ROUTES.keys()],
        help='Corridor key or "all"',
    )
    p_route.add_argument('--output', default=None)

    # 8. ibge-brazil (LIVE Official IBGE Names Decade Frequency + Municipalities)
    p_ibge = sub.add_parser(
        'ibge-brazil',
        help='LIVE query of Official IBGE Brazil API (Census name frequency by decade pre-1930..2010 OR state municipalities)',
    )
    grp_ib = p_ibge.add_mutually_exclusive_group(required=True)
    grp_ib.add_argument('--name', help='Given name (or rare surname-as-given-name) to query IBGE decade frequency (e.g., "Maria", "Severino")')
    grp_ib.add_argument('--state-uf', help='2-letter Brazilian state UF code to list official municipalities (e.g., SP, BA, MG, PE, RS)')
    p_ibge.add_argument('--filter-municipality', default='', help='Optional substring filter when listing --state-uf municipalities')
    p_ibge.add_argument('--output', default=None)

    # 9. inegi-mexico (LIVE Official INEGI Mexico Geographic Catalog: states & municipalities cvegeo)
    p_in = sub.add_parser(
        'inegi-mexico',
        help='LIVE query of Official INEGI Mexico Marco Geoestadístico API (states & municipal cvegeo codes)',
    )
    p_in.add_argument('--state-code', default='', help='2-digit INEGI state code (e.g. 14=Jalisco, 19=Nuevo Leon, 20=Oaxaca). Omit to list all 32 states.')
    p_in.add_argument('--filter', default='', help='Optional substring filter for state or municipality name')
    p_in.add_argument('--output', default=None)

    return parser


def cmd_ibge_brazil(args: argparse.Namespace) -> dict[str, Any]:
    hdrs = {'User-Agent': 'GenealogyAgentSkills/1.0'}
    if args.name:
        clean = urllib_parse.quote(args.name.strip().lower())
        url = f'https://servicodados.ibge.gov.br/api/v2/censos/nomes/{clean}'
        req = urllib_request.Request(url, headers=hdrs)
        with urllib_request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8', errors='replace'))
        return {
            'tool': 'ibge-brazil',
            'mode': 'census-name-decades',
            'status': 'LIVE_API_VERIFIED',
            'api_endpoint': url,
            'query': args.name,
            'results': data,
            'note': 'Official IBGE Censo Demográfico given-name frequency by birth decade (pre-1930 through 2010) — helps assess namesake collision risk in Brazilian Cartórios.',
        }
    uf = args.state_uf.strip().upper()
    url = f'https://servicodados.ibge.gov.br/api/v1/localidades/estados/{urllib_parse.quote(uf)}/municipios'
    req = urllib_request.Request(url, headers=hdrs)
    with urllib_request.urlopen(req, timeout=15) as resp:
        muns = json.loads(resp.read().decode('utf-8', errors='replace'))
    needle = args.filter_municipality.strip().lower()
    out = []
    for m in muns:
        name = m.get('nome', '')
        if needle and needle not in name.lower():
            continue
        mic = m.get('microrregiao') or {}
        meso = mic.get('mesorregiao') or {}
        out.append({
            'ibge_id': m.get('id'),
            'municipality': name,
            'microregion': mic.get('nome'),
            'mesoregion': meso.get('nome'),
        })
    return {
        'tool': 'ibge-brazil',
        'mode': 'state-municipalities',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'state_uf': uf,
        'total_matching': len(out),
        'municipalities': out[:100],
        'note': 'Historical pre-1950 Brazilian civil records often sit in the older mother-municipality (município-mãe) Cartório before emancipation.',
    }


def cmd_inegi_mexico(args: argparse.Namespace) -> dict[str, Any]:
    hdrs = {'User-Agent': 'GenealogyAgentSkills/1.0'}
    sc = args.state_code.strip()
    if sc:
        sc = sc.zfill(2)
        url = f'https://gaia.inegi.org.mx/wscatgeo/mgem/{urllib_parse.quote(sc)}'
        mode = 'municipalities'
    else:
        url = 'https://gaia.inegi.org.mx/wscatgeo/mgee/'
        mode = 'states'
    req = urllib_request.Request(url, headers=hdrs)
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    rows = payload.get('datos') or []
    needle = args.filter.strip().lower()
    if needle:
        rows = [
            r for r in rows
            if needle in str(r.get('nom_agee', '')).lower() or needle in str(r.get('nom_agem', '')).lower()
        ]
    return {
        'tool': 'inegi-mexico',
        'mode': mode,
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'state_code': sc or 'ALL',
        'total_matching': len(rows),
        'records': rows[:150],
        'note': 'Official INEGI Marco Geoestadístico cvegeo codes for locating Mexican Registro Civil (1859+) and Catholic parish jurisdictions.',
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'nara-latam-border': cmd_nara_latam_border,
        'ia-latam-genealogy': cmd_ia_latam_genealogy,
        'wikidata-latam-colonial': cmd_wikidata_latam_colonial,
        'europeana-latam-iberia': cmd_europeana_latam_iberia,
        'decode-casta-and-orthography': cmd_decode_casta_and_orthography,
        'decode-dispensa-and-padron': cmd_decode_dispensa_and_padron,
        'route-latam-deep': cmd_route_latam_deep,
        'ibge-brazil': cmd_ibge_brazil,
        'inegi-mexico': cmd_inegi_mexico,
    }
    try:
        payload = dispatch[args.command](args)
        write_output(payload, getattr(args, 'output', None))
        return 0
    except Exception as exc:
        print(json.dumps({'error': str(exc), 'command': args.command}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
