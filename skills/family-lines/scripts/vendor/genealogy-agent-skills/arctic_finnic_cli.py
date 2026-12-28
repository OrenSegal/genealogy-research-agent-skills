#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Finnish, Sámi, Baltic-Finnic & Arctic Indigenous Genealogy.

Verified Live HTTP 200 Subcommands:
  riksarkivet-finnic-sami  Swedish National Archives Riksarkivet CC0 Open Search API
                           (data.riksarkivet.se/api/records) for pre-1809 Finland,
                           Swedish Sámi (Jukkasjärvi/Jokkmokk/Arjeplog/Gällivare),
                           Tornedalians, and Värmland/Dalarna Forest Finns
  nb-no-sami-kven          National Library of Norway API (api.nb.no/catalog/v1/items)
                           for Norwegian Sámi, Kven, Finnmark/Troms bygdebøker, and
                           historic Northern Norwegian newspapers
  nara-alaska-arctic       US National Archives Catalog v3 (/proxy/v3/records/search)
                           with clean WAF-safe keywords for Alaska Territory censuses,
                           BIA Alaska Native rolls, Russian Orthodox / Aleut WWII
                           evacuation, and Finnish-American Upper Peninsula / Mesabi
  ia-arctic-finnic         Internet Archive (archive.org/advancedsearch.php) for
                           Finnish/Karelian histories, Sámi/Kven records, Greenlandic/
                           Canadian Inuit, and Alaska Native archival works

Deterministic Forensic & Routing Subcommands:
  karelian-evacuee-router       Database of 38 Ceded Karelia (Luovutettu Karjala),
                                Petsamo & Salla parishes mapping Finnish/Swedish/Russian
                                names, 1940/1944 resettlement zones, Katiha/Mikkeli
                                holdings, and Siirtokarjalaisten tie workflows
  finnic-surname-fennicization  Decoder for 1906 & 1935 Swedish->Finnish Sukunimenmuutos
                                pairs, Western talonnimi vs Eastern -nen surnames,
                                Finnish-American Anglicizations, pre-1900 Swedish given
                                names, and Sámi/Kven Fornorsking naming shifts
  route-arctic                  Deep 7-group archival router (Finland Core, Ceded Karelia
                                & Ingria, Sámi 4-Country Sápmi, Kven/Tornedalian/Forest
                                Finns, Greenlandic Kalaallit, Alaska Native, Canadian
                                Inuit) with VERIFIED/DOCUMENTED tags & Sovereignty rules

100% Python 3.10+ stdlib-only (dependencies = []), cross-process fcntl 1 req/s
rate limiting (/tmp/arctic_finnic_ratelimit.lock), explicit User-Agent.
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

LOCK_FILE = '/tmp/arctic_finnic_ratelimit.lock'
MIN_INTERVAL = 1.0
CURRENT_YEAR = dt.date.today().year
USER_AGENT = (
    'ArcticFinnicGenealogyCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)

RIKSARKIVET_BASE = 'https://data.riksarkivet.se/api/records'
NB_ITEMS_URL = 'https://api.nb.no/catalog/v1/items'
NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'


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
# 1. Live API: Sweden Riksarkivet CC0 (riksarkivet-finnic-sami)
# =============================================================================

RIKSARKIVET_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All Swedish Riksarkivet Finnic & Sámi Holdings (Sápmi, Tornedalen, Forest Finns, Pre-1809 Finland)',
        'default_place': 'Jukkasjärvi',
        'recommended_parishes': [
            'Jukkasjärvi', 'Jokkmokk', 'Arjeplog', 'Gällivare', 'Karesuando',
            'Torneå', 'Pajala', 'Övertorneå', 'Finnmark', 'Gräsmark',
        ],
    },
    'swedish-sami': {
        'label': 'Swedish Sápmi & Lappförsamlingar (Jukkasjärvi, Jokkmokk, Arjeplog, Gällivare, Karesuando, Vilhelmina)',
        'default_place': 'Jukkasjärvi',
        'recommended_parishes': [
            'Jukkasjärvi', 'Karesuando (Enontekis)', 'Gällivare', 'Jokkmokk',
            'Arjeplog', 'Arvidsjaur', 'Sorsele', 'Tärna', 'Vilhelmina', 'Åsele',
            'Frostviken', 'Hotagen', 'Undersåker', 'Tännäs',
        ],
    },
    'tornedalian-norrbotten': {
        'label': 'Tornedalians / Meänmaa (Torneå, Övertorneå, Nedertorneå, Pajala, Hietaniemi, Karl Gustav)',
        'default_place': 'Övertorneå',
        'recommended_parishes': [
            'Torneå', 'Nedertorneå', 'Övertorneå', 'Hietaniemi', 'Pajala',
            'Junosuando', 'Korpilombolo', 'Tärendö', 'Karl Gustav',
        ],
    },
    'forest-finns-varmland': {
        'label': 'Savonian Forest Finns / Metsäsuomalaiset (Värmland, Dalarna, Hälsingland, Ångermanland)',
        'default_place': 'Fryksände',
        'recommended_parishes': [
            'Fryksände', 'Östmark', 'Lekvattnet', 'Gräsmark', 'Södra Finnskoga',
            'Norra Finnskoga', 'Dalby', 'Ny', 'Orsa Finnmark', 'Grangärde',
        ],
    },
    'pre-1809-finland': {
        'label': 'Pre-1809 Swedish-Era Finland Crown, Military, Land & Administrative Records in Stockholm',
        'default_place': 'Finland',
        'recommended_parishes': [
            'Åbo', 'Viborg', 'Kexholm', 'Tavastehus', 'Uleåborg', 'Vasa',
            'Kuopio', 'Savolax', 'Österbotten', 'Torneå',
        ],
    },
}


def cmd_riksarkivet_finnic_sami(args: argparse.Namespace) -> dict[str, Any]:
    """Query Swedish National Archives Riksarkivet CC0 Open Search API."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in RIKSARKIVET_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = RIKSARKIVET_SCOPES[scope]

    limit = max(1, min(50, args.limit))
    mode = args.mode
    params: dict[str, str | int] = {'limit': limit}

    place_val = (args.place or '').strip()
    if not place_val and not args.raw and mode == 'general' and not args.text and not args.name:
        place_val = scope_info['default_place']

    if mode == 'general':
        endpoint_base = RIKSARKIVET_BASE
        if args.text:
            params['text'] = args.text
        if args.name:
            params['name'] = args.name
        if place_val:
            params['place'] = place_val
        if args.digitised_only:
            params['only_digitised_materials'] = 'true'
        if not any(k in params for k in ('text', 'name', 'place')):
            raise ValueError('General mode requires --text, --name, --place, or a non-empty scope.')
    elif mode == 'births':
        endpoint_base = f'{RIKSARKIVET_BASE}/birthrecords'
        fn = (args.first_name or args.name or '').strip()
        if fn:
            params['first_name'] = fn
        if args.fathers_name:
            params['fathers_name'] = args.fathers_name
        if args.mothers_name:
            params['mothers_name'] = args.mothers_name
        if place_val:
            params['place'] = place_val
        elif not args.raw and not any(k in params for k in ('first_name', 'fathers_name', 'mothers_name')):
            params['place'] = scope_info['default_place']
        if not any(k in params for k in ('first_name', 'fathers_name', 'mothers_name', 'place')):
            raise ValueError('Births mode requires --first-name/--name, --fathers-name, --mothers-name, or --place.')
    elif mode == 'marriages':
        endpoint_base = f'{RIKSARKIVET_BASE}/marriagerecords'
        if args.grooms_name:
            params['grooms_name'] = args.grooms_name
        if args.brides_name:
            params['brides_name'] = args.brides_name
        if place_val:
            params['parish'] = place_val
        elif not args.raw and not any(k in params for k in ('grooms_name', 'brides_name')):
            params['parish'] = scope_info['default_place']
        if not any(k in params for k in ('grooms_name', 'brides_name', 'parish')):
            raise ValueError('Marriages mode requires --grooms-name, --brides-name, or --place.')
    elif mode == 'deeds':
        endpoint_base = f'{RIKSARKIVET_BASE}/indexoftitledeeds'
        if args.property_name:
            params['property_name'] = args.property_name
        if place_val:
            params['parish'] = place_val
        elif not args.raw and not args.property_name:
            params['parish'] = scope_info['default_place']
        if not any(k in params for k in ('property_name', 'parish')):
            raise ValueError('Deeds mode requires --property-name or --place.')
    else:
        raise ValueError(f'Unsupported mode: {mode}')

    if args.year_min is not None:
        params['year_min'] = args.year_min
    if args.year_max is not None:
        params['year_max'] = args.year_max

    url = f'{endpoint_base}?{urllib_parse.urlencode(params)}'
    data = rate_limited_get_json(url, timeout=30)

    records = []
    for item in data.get('items', []):
        meta = item.get('metadata', {})
        links = item.get('_links', {})
        rec_id = item.get('id')
        obj_type = item.get('objectType')
        sok_url = links.get('html') or (
            f'https://sok.riksarkivet.se/arkiv/{rec_id}'
            if obj_type == 'RecordSet' and rec_id
            else None
        )
        records.append({
            'id': rec_id,
            'object_type': obj_type,
            'type': item.get('type'),
            'caption': item.get('caption'),
            'metadata': meta,
            'api_url': links.get('self'),
            'sok_url': sok_url,
        })

    return {
        'archive': 'Swedish National Archives (Riksarkivet Open Search API, CC0 1.0)',
        'status': 'VERIFIED_HTTP_200',
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_parishes': scope_info['recommended_parishes'],
        'mode': mode,
        'endpoint': url,
        'total_hits': data.get('totalHits', 0),
        'returned': len(records),
        'records': records,
        'research_note': (
            'Swedish Sámi (Lappförsamlingar), Tornedalian parishes (split in 1809 along the Torne River), '
            'and Värmland/Dalarna Forest Finn parishes sit directly in Riksarkivet. For pre-1809 Finland, '
            'central Crown accounts, Landshövdingarnas skrivelser, military rullor, and Savolax/Karelia '
            'regimental rolls remain in Stockholm even though local church books stayed in Finland.'
        ),
    }


# =============================================================================
# 2. Live API: National Library of Norway (nb-no-sami-kven)
# =============================================================================

NB_NO_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All National Library of Norway Sámi, Kven & Finnmark/Troms Holdings',
        'suffix': '',
    },
    'sami-sapmi': {
        'label': 'Norwegian Sápmi (Kautokeino, Karasjok, Tana, Nesseby, Porsanger, Tysfjord, Røros, Snåsa)',
        'suffix': 'samisk',
    },
    'kven-ruija': {
        'label': 'Kven / Ruija Finnish-Origin Communities in Finnmark & Troms (Vadsø, Alta, Lyngen, Nordreisa, Børselv)',
        'suffix': 'kven',
    },
    'finnmark-troms-bygdebok': {
        'label': 'Finnmark & Troms Bygdebøker, Slektsbøker & Local Parish Histories',
        'suffix': 'Finnmark bygdebok',
    },
    'nordland-trondelag-sami': {
        'label': 'Lule, Pite & South Sámi (Tysfjord, Rana, Hattfjelldal, Snåsa, Røros)',
        'suffix': 'sørsamisk OR lulesamisk',
    },
}


def cmd_nb_no_sami_kven(args: argparse.Namespace) -> dict[str, Any]:
    """Query National Library of Norway catalog API (api.nb.no/catalog/v1/items)."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NB_NO_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NB_NO_SCOPES[scope]

    raw_q = (args.query or '').strip()
    if not raw_q and not scope_info['suffix']:
        raise ValueError('Provide --query or choose a specific --scope for nb-no-sami-kven')

    if raw_q and scope_info['suffix'] and not args.raw:
        low = raw_q.lower()
        markers = ('samisk', 'same', 'sámi', 'kven', 'kvenene', 'finnmark', 'troms', 'bygdebok')
        q_eff = raw_q if any(m in low for m in markers) else f"{raw_q} {scope_info['suffix']}"
    else:
        q_eff = raw_q or scope_info['suffix']

    size = max(1, min(50, args.limit))
    params: dict[str, str | int] = {'q': q_eff, 'size': size}
    if args.media_type:
        params['filter'] = f'mediatype:{args.media_type}'
    url = f'{NB_ITEMS_URL}?{urllib_parse.urlencode(params)}'
    data = rate_limited_get_json(url, timeout=25)

    page = data.get('page', {})
    items = data.get('_embedded', {}).get('items', [])
    records = []
    for item in items:
        meta = item.get('metadata', {})
        ids = meta.get('identifiers', {})
        geo = meta.get('geographic', {})
        origin = meta.get('originInfo', {})
        access = item.get('accessInfo', {})
        links = item.get('_links', {})
        urn = ids.get('urn')
        item_id = item.get('id')
        web_target = urn or item_id
        allowed_from = access.get('accessAllowedFrom', 'UNKNOWN')
        records.append({
            'id': item_id,
            'urn': urn,
            'title': meta.get('title'),
            'creators': meta.get('creators', []),
            'issued': origin.get('issued'),
            'publisher': origin.get('publisher'),
            'county': geo.get('county'),
            'city': geo.get('city'),
            'geographics': meta.get('subject', {}).get('geographics', []),
            'media_types': meta.get('mediaTypes', []),
            'page_count': meta.get('pageCount'),
            'is_digital': access.get('isDigital'),
            'is_public_domain': access.get('isPublicDomain'),
            'access_allowed_from': allowed_from,
            'viewability': access.get('viewability'),
            'nb_url': f'https://www.nb.no/items/{web_target}' if web_target else None,
            'iiif_manifest': (links.get('presentation') or {}).get('href'),
            'access_note': (
                'Worldwide full-view (public domain).'
                if access.get('isPublicDomain') or allowed_from == 'ALL'
                else 'Bokhylla / Norwegian-IP scan access (bibliographic metadata is global; page images require Norwegian IP or library access).'
            ),
        })

    return {
        'archive': 'National Library of Norway (Nasjonalbiblioteket — api.nb.no)',
        'status': 'VERIFIED_HTTP_200',
        'scope': scope,
        'scope_label': scope_info['label'],
        'effective_query': q_eff,
        'media_type': args.media_type or None,
        'endpoint': url,
        'total_elements': page.get('totalElements', 0),
        'returned': len(records),
        'records': records,
        'research_note': (
            'NB.no holds digitized Finnmark/Troms bygdebøker, Kven newspapers (e.g. Ruijan Kaiku), '
            'Sámi periodicals (Sámi Áigi, Sagat, Nuorttanaste), and Qvigstad/Nielsen ethnographies. '
            'Always cross-check church records in Digitalarkivet (1865/1875/1900/1910/1920 censuses).'
        ),
    }


# =============================================================================
# 3. Live API: NARA Catalog v3 (nara-alaska-arctic)
# =============================================================================

NARA_ARCTIC_RGS: dict[str, str] = {
    '75': 'Records of the Bureau of Indian Affairs (Alaska Division, BIA School/Reindeer/Allotment & WWII Aleut Relocation)',
    '126': 'Records of the Office of Territories (Territory of Alaska, WWII Aleut Evacuation & Rehabilitation)',
    '22': 'Records of the U.S. Fish and Wildlife Service (Pribilof Islands St. Paul & St. George Aleut Sealing/Community Logs)',
    '29': 'Records of the Bureau of the Census (1880-1950 Alaska Territory Schedules & Upper Peninsula MI / Mesabi MN)',
    '49': 'Records of the Bureau of Land Management (Alaska Native Allotment & Homestead Case Files)',
    '85': 'Records of the Immigration and Naturalization Service (Finnish, Sámi & Canadian Arctic Border/Port Crossings)',
    '21': 'Records of District Courts of the United States (Alaska, Upper Peninsula MI & Northern MN Naturalizations)',
    '59': 'General Records of the Department of State (Helsinki/Vyborg/Petrozavodsk Consular Posts & 1867 Alaska Purchase)',
    '200': 'National Archives Gift Collection (Including cross-referenced Russian-American / Alaska microfilms)',
}

NARA_ARCTIC_SCOPES: dict[str, dict[str, Any]] = {
    'all': {
        'label': 'All NARA Alaska, Arctic Indigenous & Finnish-American Holdings',
        'suffix': 'Alaska',
        'markers': (
            'alaska', 'aleut', 'pribilof', 'unalaska', 'kodiak', 'sitka', 'nome',
            'barrow', 'bethel', 'juneau', 'funter bay', 'inuit', 'yupik', 'inupiat',
            'tlingit', 'haida', 'athabascan', 'russian orthodox', 'finnish', 'finland',
            'michigan', 'minnesota', 'copper country', 'mesabi', 'duluth', 'hancock',
        ),
        'recommended_rgs': ['75', '126', '22', '29', '85', '21'],
    },
    'alaska-native-bia': {
        'label': 'Alaska Native BIA Agency, Reindeer Service, Boarding Schools & Land Allotments (RG 75 / RG 49)',
        'suffix': 'Alaska Native',
        'markers': ('alaska', 'native', 'reindeer', 'allotment', 'bia', 'indian', 'school', 'tlingit', 'yupik', 'inupiat', 'athabascan'),
        'recommended_rgs': ['75', '49', '126'],
    },
    'russian-orthodox-aleut-wwii': {
        'label': 'Unangax̂ / Aleut WWII Evacuation (Funter Bay / Pribilofs) & Russian Orthodox Alaska Records (RG 75/126/22)',
        'suffix': 'Aleut',
        'markers': ('aleut', 'pribilof', 'funter', 'unalaska', 'st. paul', 'st. george', 'attu', 'atka', 'orthodox', 'russian'),
        'recommended_rgs': ['75', '126', '22', '200'],
    },
    'alaska-territory-census': {
        'label': 'Alaska Territory Federal Censuses (1880-1950), Courts & Territorial Records (RG 29 / RG 21 / RG 126)',
        'suffix': 'Alaska census',
        'markers': ('alaska', 'census', 'sitka', 'juneau', 'nome', 'fairbanks', 'ketchikan', 'kodiak', 'anchorage'),
        'recommended_rgs': ['29', '21', '126'],
    },
    'finnish-american-upper-midwest': {
        'label': 'Finnish, Karelian & Sámi Immigration to Upper Peninsula MI, Mesabi Range MN & Pacific NW (RG 85/21/29)',
        'suffix': 'Finland',
        'markers': ('finland', 'finnish', 'hancock', 'calumet', 'marquette', 'duluth', 'hibbing', 'astoria', 'sault'),
        'recommended_rgs': ['85', '21', '29', '59'],
    },
}

_NARA_CLEAN_RE = re.compile(r"[^A-Za-z0-9\s\-\.\']+")


def _clean_nara_query(text: str) -> str:
    """Keep NARA query keywords clean & WAF-safe (strip Boolean operators/quotes/parens)."""
    cleaned = _NARA_CLEAN_RE.sub(' ', strip_accents(text))
    cleaned = re.sub(r'\b(AND|OR|NOT)\b', ' ', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def cmd_nara_alaska_arctic(args: argparse.Namespace) -> dict[str, Any]:
    """Query live NARA Catalog /proxy/v3/records/search with clean WAF-safe keywords."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in NARA_ARCTIC_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')
    scope_info = NARA_ARCTIC_SCOPES[scope]

    raw_q = (args.query or '').strip()
    naid = (args.naid or '').strip()
    if not raw_q and not naid:
        raise ValueError('Provide either --query or --naid for nara-alaska-arctic')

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
        'archive': 'US National Archives Catalog (/proxy/v3/records/search — Alaska, Arctic & Finnish-American)',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': scope_info['label'],
        'recommended_record_groups': scope_info['recommended_rgs'],
        'record_group_filter': effective_rg,
        'record_group_note': NARA_ARCTIC_RGS.get(effective_rg or ''),
        'effective_query': effective_q,
        'naid': naid or None,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'NARA Catalog v3 strips Boolean punctuation for WAF safety. For Alaska Native families, pair '
            'RG 75 (Alaska BIA School/Reindeer/Allotment), RG 126 (WWII Aleut evacuation), and RG 22 '
            '(Pribilof Islands logbooks) at NARA Seattle with the Library of Congress Alaskan Russian Church '
            'Archives (1816-1936, DOCUMENTED). Note: ANCSA enrollment & Tribal citizenship are determined '
            'exclusively by sovereign Tribes and Alaska Native Corporations.'
        ),
    }


# =============================================================================
# 4. Live API: Internet Archive (ia-arctic-finnic)
# =============================================================================

IA_ARCTIC_SCOPES: dict[str, dict[str, str]] = {
    'all': {
        'label': 'All Finnish, Karelian, Ingrian, Sámi, Kven, Greenlandic, Inuit & Alaska Native Texts',
        'clause': (
            '(Finland OR Karelia OR Karjala OR Inkeri OR Ingria OR Sami OR Lapp OR Lapland '
            'OR Finnmark OR Tornedalen OR Greenland OR Kalaallit OR Inuit OR Eskimo '
            'OR Alaska OR Aleut OR Unalaska OR Pribilof OR Sitka)'
        ),
    },
    'finland-karelia-ingria': {
        'label': 'Finland, Ceded Karelia (Viipuri/Sortavala/Käkisalmi), Ingria & Finnish-American Histories',
        'clause': (
            '(Finland OR Suomi OR Karelia OR Karjala OR Viipuri OR Viborg OR Sortavala '
            'OR Ingria OR Inkeri OR Suomalaiset OR "Finnish" OR Savonia OR Ostrobothnia)'
        ),
    },
    'sami-kven-lapland': {
        'label': 'Sámi (Sápmi), Kven, Tornedalian & Arctic Fenno-Scandian Sources',
        'clause': (
            '(Sami OR Saami OR Sapmi OR Lapland OR Lappmark OR Finnmark OR Kven '
            'OR Tornedalen OR Kautokeino OR Karasjok OR Jokkmokk OR Qvigstad)'
        ),
    },
    'greenland-kalaallit-inuit': {
        'label': 'Greenland (Kalaallit Nunaat), Hans Egede, Moravian Greenland & Danish Arctic Reports',
        'clause': (
            '(Greenland OR Gronland OR Kalaallit OR Godthaab OR Nuuk OR Jakobshavn '
            'OR Ilulissat OR Egede OR Kleinschmidt OR "Meddelelser om Gronland")'
        ),
    },
    'alaska-russian-orthodox': {
        'label': 'Alaska Native, Russian-American Co., Alaskan Russian Church Archives & Aleut WWII Sources',
        'clause': (
            '(Alaska OR Aleut OR Unalaska OR Kodiak OR Sitka OR Pribilof OR Yupik '
            'OR Inupiat OR Tlingit OR "Russian Orthodox" OR "Russian Church")'
        ),
    },
    'canadian-inuit-arctic': {
        'label': 'Canadian Inuit, Nunavut, Labrador Moravian Missions (Nain/Hopedale/Okak) & Eastern Arctic Patrol',
        'clause': (
            '(Inuit OR Nunavut OR Baffin OR Labrador OR Moravian OR Nain OR Hopedale '
            'OR Ungava OR "Eastern Arctic" OR "Hudson Bay")'
        ),
    },
}


def cmd_ia_arctic_finnic(args: argparse.Namespace) -> dict[str, Any]:
    """Query Internet Archive advancedsearch.php for Arctic & Baltic-Finnic works."""
    scope = (args.scope or 'all').strip().lower()
    if scope not in IA_ARCTIC_SCOPES:
        raise ValueError(f'Unknown --scope {args.scope!r}')

    raw_q = (args.query or '').strip()
    scope_clause = IA_ARCTIC_SCOPES[scope]['clause']
    if not raw_q and scope == 'all':
        raise ValueError('Provide --query or choose a specific --scope for ia-arctic-finnic')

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
        'archive': 'Internet Archive — Finnish, Karelian, Sámi, Greenlandic, Inuit & Alaska Native Texts',
        'status': 'VERIFIED_HTTP_200',
        'query_url': url,
        'scope': scope,
        'scope_label': IA_ARCTIC_SCOPES[scope]['label'],
        'effective_query': full_q,
        'num_found': resp.get('numFound', len(docs)),
        'page': args.page,
        'returned': len(docs),
        'results': docs,
        'research_note': (
            'Internet Archive holds historical Greenlandic mission reports (Meddelelser om Grønland, '
            'Egede), Moravian Labrador periodicals, Qvigstad Sámi studies, Alaskan Russian Church guides, '
            'and Finnish/Karelian local histories. Always corroborate published extracts against primary '
            'parish registers (Astia, Katiha, Digitalarkivet, Riksarkivet, Rigsarkivet, LoC).'
        ),
    }


# =============================================================================
# 5. Deterministic: Ceded Karelia & Petsamo/Salla Evacuee Router
# =============================================================================

KARELIAN_PARISHES: dict[str, dict[str, Any]] = {
    'viipuri': {
        'finnish': 'Viipuri (kaupunki & maaseurakunta)',
        'swedish': 'Viborg',
        'russian_modern': 'Vyborg (Выборг), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (Karelian Isthmus)',
        'confessions': 'Lutheran (Tuomiokirkkoseurakunta, Maaseurakunta, Eteläinen/Karjalan ruots./saks.) & Orthodox',
        'evacuation_resettlement_zones': [
            'Helsinki, Lahti, Tampere, Hämeenlinna & Turku (urban Viipuri evacuees dispersed nationwide, heavy concentration in Helsinki & Lahti)',
            'Rural Viipurin maalaiskunta relocated mainly to Orimattila, Nastola, Kärkölä & Hollola (Päijät-Häme / Uusimaa)',
        ],
        'katiha_and_archives': 'Kansallisarkisto Mikkeli Branch (Astia) & Katiha Karelian Database; Orthodox registers at Kuopio / Mikkeli.',
    },
    'koivisto': {
        'finnish': 'Koivisto',
        'swedish': 'Björkö',
        'russian_modern': 'Primorsk (Приморск), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (Gulf of Finland Isthmus coast)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Turku, Askainen, Lemu, Masku, Mietoinen, Mynämäki, Nousiainen, Raisio, Taivassalo, Vehmaa & Naantali (Varsinais-Suomi coastal archipelago)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; maritime/pilot logs also in Turku & Astia.',
    },
    'johannes': {
        'finnish': 'Johannes',
        'swedish': 'Sankt Johannes',
        'russian_modern': 'Sovetsky (Советский), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Kisko, Muurla, Perniö, Salo, Suomusjärvi, Uskela, Kiikala & Pertteli (Varsinais-Suomi)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli (Astia).',
    },
    'uusikirkko': {
        'finnish': 'Uusikirkko Vpl',
        'swedish': 'Nykyrka',
        'russian_modern': 'Polyany (Поляны), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Halikko, Kuusjoki, Paimio, Piikkiö, Sauvo, Karuna, Koski Tl & Marttila (Varsinais-Suomi)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; note suffix "Vpl" (Viipurin lääni) to distinguish from Uusikirkko Tl (Kalanti)!',
    },
    'kanneljarvi': {
        'finnish': 'Kanneljärvi',
        'swedish': 'Kanneljärvi',
        'russian_modern': 'Pobeda (Победа), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (split from Uusikirkko Vpl 1923)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Kalvola, Sääksmäki, Valkeakoski & Pirkanmaa/Häme rural districts',
        ],
        'katiha_and_archives': 'Pre-1923 records sit inside Uusikirkko Vpl; post-1923 in Kanneljärvi at Mikkeli / Katiha.',
    },
    'kuolemajärvi': {
        'finnish': 'Kuolemajärvi',
        'swedish': 'Kuolemajärvi',
        'russian_modern': 'Pionerskoye (Пионерское), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Aura, Karinainen, Lieto, Paattinen, Tarvasjoki, Pöytyä & Loimaa region (Varsinais-Suomi)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'terijoki': {
        'finnish': 'Terijoki',
        'swedish': 'Terijoki',
        'russian_modern': 'Zelenogorsk (Зеленогорск), St. Petersburg',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (separated from Kivennapa 1911)',
        'confessions': 'Lutheran & Orthodox (large St. Petersburg dacha/borderland Orthodox population)',
        'evacuation_resettlement_zones': [
            'Hauho, Tuulos, Lammi, Luopioinen, Hämeenlinna & Helsinki region',
        ],
        'katiha_and_archives': 'Pre-1911 Lutheran entries under Kivennapa; 1911+ Lutheran & Orthodox at Mikkeli / Katiha.',
    },
    'kivennapa': {
        'finnish': 'Kivennapa',
        'swedish': 'Kivinebb',
        'russian_modern': 'Pervomayskoye (Первомайское), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran & Orthodox (Lintula convent nearby)',
        'evacuation_resettlement_zones': [
            'Kangasala, Kuhmalahti, Sahalahti, Orivesi, Pälkäne & Tampere region (Pirkanmaa)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli (mother parish of Terijoki).',
    },
    'muolaa': {
        'finnish': 'Muolaa (incl. Kyyrölä)',
        'swedish': 'Mola',
        'russian_modern': 'Pravdino / Krasnoselskoye (Правдино / Красносельское)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran & Kyyrölä Russian-speaking Orthodox enclave',
        'evacuation_resettlement_zones': [
            'Forssa, Jokioinen, Humppila, Tammela, Ypäjä, Somero & Somerniemi (Lounais-Häme); Kyyrölä Orthodox settled heavily in Hämeenlinna & Järvenpää',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; Kyyrölä Orthodox books preserved at Mikkeli / Kuopio.',
    },
    'ayrapaa': {
        'finnish': 'Äyräpää',
        'swedish': 'Äyräpää',
        'russian_modern': 'Baryshevo (Барышево), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (separated from Muolaa 1926)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Hausjärvi, Hyvinkää, Janakkala, Loppi & Riihimäki (Kanta-Häme / Uusimaa)',
        ],
        'katiha_and_archives': 'Pre-1926 records sit inside Muolaa! Post-1926 in Äyräpää at Mikkeli / Katiha.',
    },
    'valkjarvi': {
        'finnish': 'Valkjärvi',
        'swedish': 'Valkjärvi',
        'russian_modern': 'Michurinskoye (Мичуринское), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Juupajoki, Längelmäki, Ruovesi, Vilppula & Mänttä (Pirkanmaa)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'rautu': {
        'finnish': 'Rautu',
        'swedish': 'Rautus',
        'russian_modern': 'Sosnovo (Сосново), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (bordering Ingria)',
        'confessions': 'Lutheran & Orthodox (Palkeala)',
        'evacuation_resettlement_zones': [
            'Mikkeli, Hirvensalmi, Kangasniemi, Mäntyharju, Pertunmaa & Ristiina (South Savonia)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; note close cross-border ties with Lempaala in Ingria!',
    },
    'sakkola': {
        'finnish': 'Sakkola',
        'swedish': 'Sakkola',
        'russian_modern': 'Gromovo (Громово), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Lempäälä, Vesilahti, Viiala, Kylmäkoski, Toijala & Akaa (Pirkanmaa)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'metsapirtti': {
        'finnish': 'Metsäpirtti',
        'swedish': 'Metsäpirtti',
        'russian_modern': 'Zaporozhskoye (Запорожское), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (Lake Ladoga west shore)',
        'confessions': 'Lutheran & Orthodox (Tiurula)',
        'evacuation_resettlement_zones': [
            'Akaa/Toijala, Hattula, Tyrväntö, Vanaja & Hämeenlinna region (Kanta-Häme)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'pyhajarvi_vpl': {
        'finnish': 'Pyhäjärvi Vpl',
        'swedish': 'Pyhäjärvi',
        'russian_modern': 'Otradnoye / Plodovoye (Отрадное / Плодовое)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Karkku, Mouhijärvi, Suoniemi, Tyrvää, Kiikka, Vammala & Nokia (Satakunta/Pirkanmaa)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; distinguish Pyhäjärvi Vpl from Pyhäjärvi Ul (Uusimaa) and Pyhäjärvi Ol (Oulu)!',
    },
    'raisala': {
        'finnish': 'Räisälä',
        'swedish': 'Räisälä',
        'russian_modern': 'Melnikovo (Мельниково), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Harjavalta, Kauvatsa, Keikyä, Kiukainen, Kokemäki, Köyliö, Säkylä & Huittinen (Satakunta)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'kakisalmi': {
        'finnish': 'Käkisalmi (kaupunki & maalaiskunta)',
        'swedish': 'Kexholm',
        'russian_modern': 'Priozersk (Приозерск), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (historic Kexholm County)',
        'confessions': 'Lutheran & Orthodox',
        'evacuation_resettlement_zones': [
            'Heinola, Asikkala, Sysmä, Hartola & Päijät-Häme',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; pre-1721 Swedish Kexholms län accounts in Riksarkivet Stockholm.',
    },
    'kaukola': {
        'finnish': 'Kaukola',
        'swedish': 'Kaukola',
        'russian_modern': 'Sevastyanovo (Севастьяново), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Ahlainen, Kullaa, Lavia, Merikarvia, Noormarkku, Pomarkku, Ulvila & Pori region (Satakunta)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'vuoksela': {
        'finnish': 'Vuoksela',
        'swedish': 'Vuoksela',
        'russian_modern': 'Romanovka / Vuoksela (Романовка)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (formed 1917 from Sakkola, Valkjärvi, Muolaa & Räisälä)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Kangasala, Pälkäne, Sääksmäki & Hattula (Pirkanmaa/Häme)',
        ],
        'katiha_and_archives': 'Pre-1917 records sit inside Sakkola, Valkjärvi, Muolaa, or Räisälä!',
    },
    'vuoksenranta': {
        'finnish': 'Vuoksenranta',
        'swedish': 'Vuoksenranta',
        'russian_modern': 'Ozerskoye (Озерское), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (formed 1924 from Antrea)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Iitti, Jaala, Kuusankoski & Valkeala (Kymenlaakso / Kouvola region)',
        ],
        'katiha_and_archives': 'Pre-1924 records sit inside Antrea! Post-1924 in Vuoksenranta at Mikkeli / Katiha.',
    },
    'heinjoki': {
        'finnish': 'Heinjoki',
        'swedish': 'Heinjoki',
        'russian_modern': 'Veshchevo (Вещёво), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Koski Hl (Hämeenkoski), Kärkölä, Lammi & Hollola (Päijät-Häme / Kanta-Häme)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'antrea': {
        'finnish': 'Antrea',
        'swedish': 'Sankt Andree',
        'russian_modern': 'Kamennogorsk (Каменногорск), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Artjärvi, Elimäki, Iitti, Kouvola, Kuusankoski, Sippola & Valkeala (Kymenlaakso)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'jaaski': {
        'finnish': 'Jääski',
        'swedish': 'Jääskis',
        'russian_modern': 'Lesogorsky (Лесогорский), Leningrad Oblast (small western strip stayed in Imatra)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Anjala, Elimäki, Sippola, Vehkalahti & Imatra/Ruokolahti border',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli (mother parish of Imatra/Kirvu/Joutseno).',
    },
    'kirvu': {
        'finnish': 'Kirvu',
        'swedish': 'Kirvus',
        'russian_modern': 'Svobodnoye (Свободное), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Hollola, Kärkölä, Nastola, Orimattila, Mäntsälä & Pornainen (Päijät-Häme / Uusimaa)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'vahviala': {
        'finnish': 'Vahviala',
        'swedish': 'Vahviala',
        'russian_modern': 'Yashino (Яшино), Leningrad Oblast',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (formed 1921 from Viipuri mlk & Säkkijärvi)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Anjala, Sippola, Vehkalahti & Lappeenranta/Ylämaa border',
        ],
        'katiha_and_archives': 'Pre-1921 records sit in Viipuri maalaiskunta or Säkkijärvi!',
    },
    'sakkijarvi': {
        'finnish': 'Säkkijärvi',
        'swedish': 'Säkkijärvi',
        'russian_modern': 'Kondratyevo (Кондратьево), Leningrad Oblast (tiny western corner merged into Miehikkälä/Ylämaa)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Hamina, Vehkalahti, Miehikkälä, Virolahti, Pyhtää & Sippola (Kymenlaakso coast)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'lavansaari': {
        'finnish': 'Lavansaari (Gulf of Finland Outer Island)',
        'swedish': 'Lövskär',
        'russian_modern': 'Moshchny Island (остров Мощный)',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (Outer Gulf islands w/ Seiskari, Suursaari, Tytärsaari)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Kotka, Kymi, Pyhtää, Haapasaari, Hamina & Pernaja/Loviisa maritime coast',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; maritime sailor rolls in Kotka/Viipuri Merimieshuone.',
    },
    'suursaari': {
        'finnish': 'Suursaari (plus Seiskari & Tytärsaari)',
        'swedish': 'Hogland (with Seitskär & Tyterskär)',
        'russian_modern': 'Gogland (Гогланд), Seskar & Bolshoy Tyuters',
        'region': 'isthmus',
        'historic_province': 'Viipurin lääni (Outer Gulf of Finland islands)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Kotka, Pyhtää, Ruotsinpyhtää, Pernaja, Hamina & Porvoo archipelago',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'sortavala': {
        'finnish': 'Sortavala (kaupunki & maaseurakunta)',
        'swedish': 'Sordavala',
        'russian_modern': 'Sortavala (Сортавала), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia)',
        'confessions': 'Lutheran & Orthodox (seat of Finnish Orthodox Archbishopric 1925-1944; Valamo Monastery nearby)',
        'evacuation_resettlement_zones': [
            'Jyväskylä, Laukaa, Kuopio, Pieksämäki, Varkaus & Kuopio (Orthodox administration moved to Kuopio; Valamo monks to Heinävesi New Valamo!)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli; Orthodox archives via Kuopio/Mikkeli & Orthodox Parish Archive.',
    },
    'ruskeala': {
        'finnish': 'Ruskeala',
        'swedish': 'Ruskeala',
        'russian_modern': 'Ruskeala (Рускеала), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia)',
        'confessions': 'Lutheran & Orthodox',
        'evacuation_resettlement_zones': [
            'Hankasalmi, Jyväskylän mlk, Laukaa, Toivakka & Konnevesi (Central Finland)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'harlu': {
        'finnish': 'Harlu',
        'swedish': 'Harlu',
        'russian_modern': 'Kharlu (Харлу), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (separated from Sortavala/Impilahti 1922)',
        'confessions': 'Lutheran & Orthodox',
        'evacuation_resettlement_zones': [
            'Konnevesi, Suolahti, Äänekoski, Sumiainen & Laukaa (Central Finland)',
        ],
        'katiha_and_archives': 'Pre-1922 records sit in Sortavala mlk or Impilahti!',
    },
    'impilahti': {
        'finnish': 'Impilahti',
        'swedish': 'Impilax',
        'russian_modern': 'Impilahti (Импилахти), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia; Pitkäranta industrial district)',
        'confessions': 'Lutheran & Orthodox (Pitkäranta Orthodox)',
        'evacuation_resettlement_zones': [
            'Keuruu, Multia, Petäjävesi, Jyväskylä, Kuopio & Varkaus',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'suistamo': {
        'finnish': 'Suistamo',
        'swedish': 'Suistamo',
        'russian_modern': 'Suystamo (Суйстамо), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Border/Ladoga Karelia — strong Karelian language & Orthodox heritage)',
        'confessions': 'Predominantly Orthodox (~85%) & Lutheran (Soanlahti/Suistamo)',
        'evacuation_resettlement_zones': [
            'Kuopio, Siilinjärvi, Maaninka, Karttula, Suonenjoki & Rautalampi (North Savonia)',
        ],
        'katiha_and_archives': 'Kansallisarkisto Mikkeli & Kuopio Orthodox registers; Katiha indexes both Orthodox & Lutheran entries!',
    },
    'salmi': {
        'finnish': 'Salmi (incl. Mantsinsaari & Lunkulansaari)',
        'swedish': 'Salmis',
        'russian_modern': 'Salmi (Салми), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Easternmost Ladoga Border Karelia)',
        'confessions': 'Predominantly Orthodox (~90%, Salmi & Mantsinsaari parishes) & Lutheran',
        'evacuation_resettlement_zones': [
            'Lapinlahti, Nilsiä, Varpaisjärvi, Sonkajärvi, Iisalmi & Kiuruvesi (North Savonia)',
        ],
        'katiha_and_archives': 'Kansallisarkisto Mikkeli & Katiha; Orthodox metrical books preserved at Mikkeli/Kuopio. Note Karelian-language & patronymic usage!',
    },
    'suojarvi': {
        'finnish': 'Suojärvi',
        'swedish': 'Suojärvi',
        'russian_modern': 'Suoyarvi (Суоярви), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Border Karelia)',
        'confessions': 'Predominantly Orthodox (Suojärvi & Annantehdas) & Lutheran (est. 1924)',
        'evacuation_resettlement_zones': [
            'Nurmes, Valtimo, Juuka, Pielisjärvi/Lieksa, Sotkamo & Rautavaara (North Karelia / Kainuu)',
        ],
        'katiha_and_archives': 'Pre-1924 Lutherans often in Soanlahti/Ilomantsi; Orthodox & Lutheran books at Mikkeli / Katiha.',
    },
    'jaakkima': {
        'finnish': 'Jaakkima & Lumivaara',
        'swedish': 'Jakimvaara',
        'russian_modern': 'Yaakkima / Lakhdenpokhya (Лахденпохья), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Seinäjoki, Ilmajoki, Kurikka, Jalasjärvi, Kauhajoki & Nurmo (South Ostrobothnia)',
        ],
        'katiha_and_archives': 'Lumivaara split from Jaakkima in 1923; check Jaakkima before 1923 in Katiha / Mikkeli.',
    },
    'kurkijoki': {
        'finnish': 'Kurkijoki',
        'swedish': 'Kronoborg',
        'russian_modern': 'Kurkiyoki (Куркиёки), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Alastaro, Loimaa, Mellilä, Metsämaa, Oripää & Vampula (Varsinais-Suomi / Satakunta)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli (rich 17th-century Kronoborg tax & court rolls too).',
    },
    'hiitola': {
        'finnish': 'Hiitola',
        'swedish': 'Hiitola',
        'russian_modern': 'Khiytola (Хийтола), Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin lääni (Ladoga Karelia)',
        'confessions': 'Lutheran & Orthodox (Tiurula)',
        'evacuation_resettlement_zones': [
            'Angelniemi, Halikko, Kemiö, Dragsfjärd, Perniö, Särkisalo & Vestanfjärd (Varsinais-Suomi)',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Mikkeli.',
    },
    'soanlahti_palkjarvi': {
        'finnish': 'Soanlahti, Pälkjärvi & Korpiselkä (ceded eastern parts)',
        'swedish': 'Soanlax / Pälkjärvi / Korpiselkä',
        'russian_modern': 'Soanlakhti / Pyalkyarvi / Korpiselkya, Republic of Karelia',
        'region': 'ladoga',
        'historic_province': 'Viipurin & Kuopion läänit (Border Karelia)',
        'confessions': 'Lutheran & Orthodox',
        'evacuation_resettlement_zones': [
            'Jämsä, Koskenpää, Korpilahti, Muurame, Kiihtelysvaara, Tuupovaara & Joensuu region',
        ],
        'katiha_and_archives': 'Katiha & Kansallisarkisto Joensuu / Mikkeli.',
    },
    'salla_kuusamo': {
        'finnish': 'Salla (Kuolajärvi eastern half) & Kuusamo (Paanajärvi / eastern villages)',
        'swedish': 'Salla / Kuolajärvi & Kuusamo',
        'russian_modern': 'Alakurtti / Kuolayarvi / Paanayarvi (Murmansk Oblast & Karelia)',
        'region': 'petsamo-salla-north',
        'historic_province': 'Lapin / Oulun lääni (Northeastern Lapland/Kainuu ceded 1940/1944)',
        'confessions': 'Lutheran',
        'evacuation_resettlement_zones': [
            'Remaining western Salla (Märkäjärvi) & Kuusamo centers, plus Rovaniemi, Kemijärvi & Tervola',
        ],
        'katiha_and_archives': 'Kansallisarkisto Oulu Branch (Astia) & HisKi (note Salla was named Kuolajärvi until 1936!).',
    },
    'petsamo': {
        'finnish': 'Petsamo (incl. Suonikylä, Kolttaköngäs, Liinahamari & Kalastajasaarento)',
        'swedish': 'Petsamo',
        'russian_modern': 'Pechenga (Печенга) & Rybachy Peninsula, Murmansk Oblast',
        'region': 'petsamo-salla-north',
        'historic_province': 'Lapin lääni (Finnish Arctic corridor 1920-1944)',
        'confessions': 'Lutheran (est. 1921) & Skolt Sámi Orthodox (Petsamo Monastery / Suonikylä / Paatsjoki)',
        'evacuation_resettlement_zones': [
            'Skolt Sámi (Kolttasaamelaiset) evacuated in 1944 to Sevettijärvi, Nellim & Keväjärvi in Inari; Finnish settlers scattered to Lapland (Tervola, Kemi, Rovaniemi)',
        ],
        'katiha_and_archives': 'Kansallisarkisto Oulu & Mikkeli (Astia) + Sámi Archives Inari (Sajos) + Skolt Sámi Orthodox Parish; pre-1920 Kola Orthodox records in Murmansk/Arkhangelsk.',
    },
}


def cmd_karelian_evacuee_router(args: argparse.Namespace) -> dict[str, Any]:
    """Deterministic router for 38+ Ceded Karelia, Petsamo & Salla parishes."""
    region_filter = (args.region or 'all').strip().lower()
    parish_q = (args.parish or '').strip()

    matched: list[dict[str, Any]] = []
    q_norm = normalize_key(parish_q) if parish_q and parish_q.lower() != 'all' else ''

    for slug, info in KARELIAN_PARISHES.items():
        if region_filter != 'all' and info['region'] != region_filter:
            continue
        if q_norm:
            hay = normalize_key(
                f"{slug} {info['finnish']} {info['swedish']} {info['russian_modern']}"
            )
            if q_norm not in hay:
                continue
        matched.append({'slug': slug, **info})

    return {
        'tool': 'karelian-evacuee-router',
        'region_filter': region_filter,
        'parish_query': parish_q or 'all',
        'total_parishes_in_database': len(KARELIAN_PARISHES),
        'matched_count': len(matched),
        'parishes': matched,
        'evacuee_recovery_workflow': [
            '1. KATIHA KARELIAN DATABASE (katiha.kansallisarkisto.fi, DOCUMENTED): Free index of Ceded Karelia Lutheran & Orthodox vital events (~1700s-1949) maintained by Kansallisarkisto Mikkeli Branch.',
            '2. KANSALLISARKISTO ASTIA & MIKKELI BRANCH (astia.narc.fi, DOCUMENTED): Physical church books of all ~47 ceded Karelian parishes were evacuated before 1940/1944 and sit at the National Archives Mikkeli Branch (church books <=100 years old are accessible only with archival permit/direct kinship).',
            '3. SIIRTOKARJALAISTEN TIE (4 vols, 1970-1971, Turku): Biographical encyclopedia of evacuated Karelian families listing parents, birth parish, pre-war farm, 1940/1944 evacuation steps, and post-war resettlement farm under the 1945 Maanhankintalaki.',
            '4. LAND ACQUISITION ACT (Maanhankintalaki 1945) & KARJALAN LIITTO: Each Karelian parish was assigned specific recipient municipalities in Western/Central/Southern Finland — track post-1945 descendants and estate deeds in the destination municipality!',
            '5. INGRIAN FINNS (Inkeriläiset) DISTINCTION: Ingria (St. Petersburg guberniya — Keltto, Toksova, Skuoritsa, Kupanitsa, Tyrö, etc.) was NEVER part of 1920-1940 Finland; trace via St. Petersburg Consistory microfilms, Katiha Inkeri sub-indices, and 1943-1944 Klooga evacuation lists.',
        ],
    }


# =============================================================================
# 6. Deterministic: Finnic Surname Fennicization, Talonnimi & Sámi/Kven Decoder
# =============================================================================

FENNICIZATION_PAIRS: list[dict[str, str]] = [
    {'swedish': 'Forsman', 'finnish': 'Koskinen', 'era': '1906/1935', 'literal_meaning': 'rapids-man -> of the rapids'},
    {'swedish': 'Lindholm', 'finnish': 'Lehtonen', 'era': '1906/1935', 'literal_meaning': 'linden-islet -> little grove'},
    {'swedish': 'Lindström', 'finnish': 'Virtanen', 'era': '1906/1935', 'literal_meaning': 'linden-stream -> stream'},
    {'swedish': 'Lindqvist', 'finnish': 'Niinistö / Leppälä', 'era': '1906/1935', 'literal_meaning': 'linden-twig -> bast/linden grove'},
    {'swedish': 'Lindgren', 'finnish': 'Lehtola', 'era': '1906/1935', 'literal_meaning': 'linden-branch -> grove place'},
    {'swedish': 'Stenberg', 'finnish': 'Kivimäki', 'era': '1906/1935', 'literal_meaning': 'stone-hill -> stone hill'},
    {'swedish': 'Stenroth', 'finnish': 'Kivinen', 'era': '1906', 'literal_meaning': 'stone-root -> stony'},
    {'swedish': 'Sjöberg', 'finnish': 'Merivuori / Järvimäki', 'era': '1906/1935', 'literal_meaning': 'sea/lake-hill'},
    {'swedish': 'Nyman', 'finnish': 'Uusitalo', 'era': '1906/1935', 'literal_meaning': 'new-man -> new house/farm'},
    {'swedish': 'Nyberg', 'finnish': 'Uusimäki', 'era': '1906/1935', 'literal_meaning': 'new-hill'},
    {'swedish': 'Nyström', 'finnish': 'Uusivirta', 'era': '1906/1935', 'literal_meaning': 'new-stream'},
    {'swedish': 'Bergström', 'finnish': 'Vuorinen', 'era': '1906/1935', 'literal_meaning': 'mountain-stream -> mountain'},
    {'swedish': 'Grönlund', 'finnish': 'Viitanen / Viherlehto', 'era': '1906/1935', 'literal_meaning': 'green-grove'},
    {'swedish': 'Holm', 'finnish': 'Saari', 'era': '1906/1935', 'literal_meaning': 'islet -> island'},
    {'swedish': 'Holmberg', 'finnish': 'Saarimäki', 'era': '1906/1935', 'literal_meaning': 'islet-hill'},
    {'swedish': 'Ek', 'finnish': 'Tammi', 'era': '1906/1935', 'literal_meaning': 'oak'},
    {'swedish': 'Ekström', 'finnish': 'Tammivirta / Tamminen', 'era': '1906/1935', 'literal_meaning': 'oak-stream'},
    {'swedish': 'Ekman', 'finnish': 'Tammela / Tamminen', 'era': '1906/1935', 'literal_meaning': 'oak-man'},
    {'swedish': 'Åberg', 'finnish': 'Jokela', 'era': '1906/1935', 'literal_meaning': 'river-hill -> river-place'},
    {'swedish': 'Sundqvist', 'finnish': 'Salminen', 'era': '1906/1935', 'literal_meaning': 'strait-twig -> strait'},
    {'swedish': 'Blomqvist', 'finnish': 'Kukkola / Kukkosten', 'era': '1906/1935', 'literal_meaning': 'flower-twig'},
    {'swedish': 'Sandberg', 'finnish': 'Hietamäki / Hietanen', 'era': '1906/1935', 'literal_meaning': 'sand-hill'},
    {'swedish': 'Westerlund', 'finnish': 'Länsivuori / Länsilehto', 'era': '1906/1935', 'literal_meaning': 'west-grove'},
    {'swedish': 'Nordström', 'finnish': 'Pohjanvirta', 'era': '1906/1935', 'literal_meaning': 'north-stream'},
    {'swedish': 'Söderström', 'finnish': 'Etelävirta', 'era': '1906/1935', 'literal_meaning': 'south-stream'},
    {'swedish': 'Österman', 'finnish': 'Itäluoma / Itälä', 'era': '1906/1935', 'literal_meaning': 'east-man'},
    {'swedish': 'Wikström', 'finnish': 'Lahtinen', 'era': '1906/1935', 'literal_meaning': 'bay-stream -> bay'},
    {'swedish': 'Granlund', 'finnish': 'Kuusisto', 'era': '1906/1935', 'literal_meaning': 'spruce-grove'},
    {'swedish': 'Björkman', 'finnish': 'Koivisto / Koivunen', 'era': '1906/1935', 'literal_meaning': 'birch-man'},
    {'swedish': 'Engström', 'finnish': 'Nurminen', 'era': '1906/1935', 'literal_meaning': 'meadow-stream -> meadow'},
    {'swedish': 'Rosenqvist', 'finnish': 'Ruusula / Ruusunen', 'era': '1906/1935', 'literal_meaning': 'rose-twig'},
    {'swedish': 'Bäckman', 'finnish': 'Puro', 'era': '1906/1935', 'literal_meaning': 'brook-man -> brook'},
    {'swedish': 'Hällfors', 'finnish': 'Kalliokoski', 'era': '1906/1935', 'literal_meaning': 'cliff-rapids'},
    {'swedish': 'Malmberg', 'finnish': 'Malmivaara', 'era': '1906', 'literal_meaning': 'ore-mountain'},
    {'swedish': 'Gummerus', 'finnish': 'Pihkala', 'era': '1906', 'literal_meaning': 'clerical Latin/Swedish -> resin-place'},
    {'swedish': 'Aspelin', 'finnish': 'Haapkylä', 'era': '1906', 'literal_meaning': 'aspen -> aspen village'},
    {'swedish': 'Järnefelt', 'finnish': 'Rautavaara', 'era': '1906', 'literal_meaning': 'iron-field -> iron-hill'},
    {'swedish': 'Brofeldt', 'finnish': 'Aho', 'era': '1906', 'literal_meaning': 'Juhani Aho family Fennicization'},
    {'swedish': 'Castrén', 'finnish': 'Kastari', 'era': '1935', 'literal_meaning': 'Latinized Ostrobothnian clerical surname'},
    {'swedish': 'Salenius', 'finnish': 'Salo', 'era': '1906/1935', 'literal_meaning': 'wilderness/grove'},
    {'swedish': 'Sohlberg', 'finnish': 'Auramo', 'era': '1906/1935', 'literal_meaning': 'sun-hill'},
    {'swedish': 'Hellman', 'finnish': 'Helanen', 'era': '1906/1935', 'literal_meaning': 'bright-man'},
    {'swedish': 'Ringbom', 'finnish': 'Rengas', 'era': '1906/1935', 'literal_meaning': 'ring-tree'},
    {'swedish': 'Lagus', 'finnish': 'Hirvensalo', 'era': '1906', 'literal_meaning': 'Finnish clerical family (originally Lepus/Jänis)'},
    {'swedish': 'Wegelius', 'finnish': 'Vuorjoki', 'era': '1906/1935', 'literal_meaning': 'clerical surname Fennicization'},
    {'swedish': 'Palmroos', 'finnish': 'Palmu', 'era': '1906/1935', 'literal_meaning': 'palm-rose'},
    {'swedish': 'Cajander', 'finnish': 'Kalela', 'era': '1935', 'literal_meaning': 'Kajaani Latinized clerical name -> Kalela'},
    {'swedish': 'Lillqvist', 'finnish': 'Pieniniemi', 'era': '1935', 'literal_meaning': 'little-twig -> little peninsula'},
]

FINNISH_ANGLICIZATIONS: list[dict[str, str]] = [
    {'finnish': 'Mäki / Mäkelä', 'us_ca': 'Mackey, Maki, Makela', 'notes': 'ä -> a; -i -> -ey (Upper Peninsula MI / Mesabi MN)'},
    {'finnish': 'Järvi / Järvinen', 'us_ca': 'Jarvis, Jarvi, Jarvinen', 'notes': 'ä -> a; final -i/-nen dropped or -is added'},
    {'finnish': 'Niemi / Nieminen', 'us_ca': 'Neimi, Nemi, Niemi, Nieminen', 'notes': 'ie diphthong transposed to ei'},
    {'finnish': 'Koski / Koskinen', 'us_ca': 'Koskey, Kosky, Koski, Koskinen', 'notes': 'Final -i -> -ey/-y'},
    {'finnish': 'Lahti / Lahtinen', 'us_ca': 'Lahtee, Latty, Lahti', 'notes': 'ht consonant cluster simplified'},
    {'finnish': 'Kallio', 'us_ca': 'Calio, Kellio, Kallio', 'notes': 'K -> C'},
    {'finnish': 'Virtanen', 'us_ca': 'Wirtanen, Viertanen, Virta', 'notes': 'Pre-1920 V/W interchange'},
    {'finnish': 'Korhonen', 'us_ca': 'Corhonen, Korhon, Korhonen', 'notes': 'K -> C or -nen dropped'},
    {'finnish': 'Laine', 'us_ca': 'Lane, Laine', 'notes': 'Phonetic English assimilation'},
    {'finnish': 'Salo / Salonen', 'us_ca': 'Sallow, Salo, Salonen', 'notes': 'English spelling assimilation'},
    {'finnish': 'Hänninen', 'us_ca': 'Hanninen, Hanen', 'notes': 'ä -> a; double n dropped'},
    {'finnish': 'Heikkinen', 'us_ca': 'Heikinen, Hakkinen, Hekkila', 'notes': 'Double k dropped'},
    {'finnish': 'Väänänen', 'us_ca': 'Waananen, Vananen, Vaananen', 'notes': 'ä -> a; V -> W'},
    {'finnish': 'Pulkkinen', 'us_ca': 'Pulkinen, Pulkkinen', 'notes': 'Double k dropped'},
    {'finnish': 'Peltonen', 'us_ca': 'Pelto, Pelton, Peltonen', 'notes': 'Shortened stem'},
    {'finnish': 'Mäkinen', 'us_ca': 'Makinen, Mackinen', 'notes': 'ä -> a'},
    {'finnish': 'Tuominen', 'us_ca': 'Tuomi, Tominen, Tuominen', 'notes': 'uo -> o'},
    {'finnish': 'Seppänen', 'us_ca': 'Seppanen, Seppa, Seppala', 'notes': 'ä -> a; sometimes truncated'},
    {'finnish': 'Kangas', 'us_ca': 'Kangus, Kangas', 'notes': 'Unstressed a -> u'},
    {'finnish': 'Ranta / Rantanen', 'us_ca': 'Rand, Ranta, Rantanen', 'notes': 'Assimilated to Rand'},
    {'finnish': 'Salmi', 'us_ca': 'Salmy, Salmi', 'notes': 'Final i -> y'},
    {'finnish': 'Hietala', 'us_ca': 'Hetala, Hietala', 'notes': 'ie simplified'},
    {'finnish': 'Kauppinen', 'us_ca': 'Kaupinen, Kauppi', 'notes': 'Double p dropped'},
    {'finnish': 'Oinas', 'us_ca': 'Oinos, Oinas', 'notes': 'Vowel drift'},
    {'finnish': 'Lehto / Lehtonen', 'us_ca': 'Leto, Lehto, Lehtonen', 'notes': 'ht simplified'},
    {'finnish': 'Saari / Saarinen', 'us_ca': 'Sari, Sarinen, Saari', 'notes': 'aa shortened to a'},
    {'finnish': 'Jokinen', 'us_ca': 'Joki, Yoki, Jokinen', 'notes': 'J -> Y (US phonetic "Yoki")'},
    {'finnish': 'Kivinen / Kivi', 'us_ca': 'Kevi, Kivi, Kivinen', 'notes': 'i/e drift'},
    {'finnish': 'Ylitalo / Ylönen', 'us_ca': 'Ylitalo, Ylonen, Ulitalo', 'notes': 'y -> u/i'},
    {'finnish': 'Österberg / Österman', 'us_ca': 'Osterberg, Easterberg', 'notes': 'ö -> o or calqued'},
]

SWEDISH_FINNISH_GIVEN_NAMES: dict[str, dict[str, str]] = {
    'juho': {'finnish': 'Juho / Juhani', 'swedish_church_book': 'Johan / Johannes'},
    'johan': {'finnish': 'Juho / Juhani / Janne', 'swedish_church_book': 'Johan / Johannes'},
    'heikki': {'finnish': 'Heikki', 'swedish_church_book': 'Henrik / Hindrik'},
    'henrik': {'finnish': 'Heikki / Henri', 'swedish_church_book': 'Henrik / Hindrik'},
    'matti': {'finnish': 'Matti', 'swedish_church_book': 'Matts / Matthias'},
    'matts': {'finnish': 'Matti', 'swedish_church_book': 'Matts / Matthias'},
    'pekka': {'finnish': 'Pekka / Pietari', 'swedish_church_book': 'Petter / Pehr / Per'},
    'petter': {'finnish': 'Pekka / Pietari', 'swedish_church_book': 'Petter / Pehr / Per'},
    'mikko': {'finnish': 'Mikko', 'swedish_church_book': 'Michel / Michael'},
    'antti': {'finnish': 'Antti', 'swedish_church_book': 'Anders'},
    'anders': {'finnish': 'Antti', 'swedish_church_book': 'Anders'},
    'yrjö': {'finnish': 'Yrjö', 'swedish_church_book': 'Jöran / Göran / Georg'},
    'kalle': {'finnish': 'Kalle / Kaarlo', 'swedish_church_book': 'Carl / Karl'},
    'lauri': {'finnish': 'Lauri', 'swedish_church_book': 'Lars'},
    'jaakko': {'finnish': 'Jaakko', 'swedish_church_book': 'Jacob / Jakob'},
    'erkki': {'finnish': 'Erkki', 'swedish_church_book': 'Erik / Eric'},
    'paavo': {'finnish': 'Paavo / Paavali', 'swedish_church_book': 'Påhl / Paul'},
    'tuomas': {'finnish': 'Tuomas', 'swedish_church_book': 'Thomas'},
    'martti': {'finnish': 'Martti', 'swedish_church_book': 'Mårten'},
    'olli': {'finnish': 'Olli', 'swedish_church_book': 'Olof'},
    'liisa': {'finnish': 'Liisa', 'swedish_church_book': 'Lisa / Elisabeth'},
    'kaisa': {'finnish': 'Kaisa / Katri', 'swedish_church_book': 'Carin / Catharina'},
    'maija': {'finnish': 'Maija / Mari', 'swedish_church_book': 'Maria / Maja'},
    'riitta': {'finnish': 'Riitta', 'swedish_church_book': 'Brita / Brigitta'},
    'kerttu': {'finnish': 'Kerttu', 'swedish_church_book': 'Gertrud'},
    'kreeta': {'finnish': 'Kreeta / Marketta', 'swedish_church_book': 'Greta / Margareta'},
}

SAMI_KVEN_PATTERNS: list[dict[str, str]] = [
    {'type': 'Sámi Core Family Name (Fornorsking target)', 'names': 'Gaup, Somby, Eira, Sara, Bongo, Hætta, Turi, Anti, Utsi, Nango, Porsanger, Svonni, Nutti, Kitti, Magga, Laiti, Aikio, Valle, Morottaja, Guttorm', 'notes': 'Often suppressed in 1850s-1930s Norwegian/Swedish censuses beneath patronymics (-sen/-sson) or Norwegian farm names!'},
    {'type': 'Sámi <-> Nordic Given Name Equivalents', 'names': 'Biera=Peder/Per, Ánde=Anders/Antti, Jovnna=Jon/Johan, Niillas=Nils, Mikkal=Mikkel, Máret=Marit/Margareta, Ingá=Inger/Inga, Elle=Ellen/Elen, Rávdná=Ragnhild', 'notes': 'Search both Sámi oral forms and clerical Nordic forms in church books.'},
    {'type': 'Kven Bilingual Surname Pairs (Finnish <-> Norwegian)', 'names': 'Kempainen/Kämppä, Halonen/Hallonen, Seppälä/Seppola, Rauti/Rautio, Korva, Suikki, Pääjärvi, Sotkajärvi, Juntti, Mustaparta, Peltoperä, Biti/Piiti', 'notes': 'Kven immigrants in Finnmark/Troms often carried Finnish surnames from Tornedalen/Lapland/Oulu alongside Norwegian farm names (e.g. Vadsø/Børselv/Alta).'},
]


def cmd_finnic_surname_fennicization(args: argparse.Namespace) -> dict[str, Any]:
    """Deterministic decoder for 1906/1935 Fennicizations, talonnimi/Eastern -nen, Anglicization & Sámi/Kven."""
    raw_name = (args.name or '').strip()
    if not raw_name:
        raise ValueError('Provide --name for finnic-surname-fennicization')
    norm = normalize_key(raw_name)
    mode = (args.mode or 'all').strip().lower()
    region = (args.region or 'all').strip().lower()

    fennic_matches = []
    if mode in ('all', 'fennicization'):
        for row in FENNICIZATION_PAIRS:
            hay = normalize_key(f"{row['swedish']} {row['finnish']}")
            if norm in hay or any(tok == norm for tok in hay.split()):
                fennic_matches.append(row)

    angli_matches = []
    if mode in ('all', 'anglicization'):
        for row in FINNISH_ANGLICIZATIONS:
            hay = normalize_key(f"{row['finnish']} {row['us_ca']}")
            if norm in hay or any(tok == norm for tok in hay.split()):
                angli_matches.append(row)

    given_matches = []
    if mode in ('all', 'given-name'):
        for k, v in SWEDISH_FINNISH_GIVEN_NAMES.items():
            hay = normalize_key(f"{k} {v['finnish']} {v['swedish_church_book']}")
            if norm in hay:
                given_matches.append({'query_token': k, **v})

    sami_kven_matches = []
    if mode in ('all', 'sami-kven') or region == 'sami-kven':
        for row in SAMI_KVEN_PATTERNS:
            hay = normalize_key(row['names'])
            if norm in hay or region == 'sami-kven':
                sami_kven_matches.append(row)

    # Heuristic structural signals
    signals: list[str] = []
    if norm.endswith('nen'):
        signals.append(
            'EASTERN HEREDITARY -nen SURNAME (Savonia/Karelia/Kainuu) OR 1906/1935/1920 FENNICIZED SURNAME: '
            'Check whether the -nen name existed before 1850 (Eastern Savonia/Karelia hereditary) or was newly adopted '
            'in 1906/1935 (Western Finland replacing a Swedish surname or shifting talonnimi).'
        )
    if norm.endswith(('tar', 'tär')):
        signals.append(
            'EASTERN FINNISH FEMALE -tar/-tär SUFFIX: Historical Savonian/Karelian female form of a -nen surname '
            '(e.g. Korhotar = Korhonen, Laititar = Laitinen, Miettitär = Miettinen).'
        )
    if norm.endswith(('la', 'lä', 'talo', 'mäki', 'maki', 'järvi', 'jarvi', 'koski', 'niemi', 'saari', 'ranta')):
        signals.append(
            'WESTERN FINLAND TALONNIMI / FARM-NAME PATTERN (OR 1920 NATURE SURNAME): Before 1920 in Western Finland '
            '(Ostrobothnia, Satakunta, Häme, Varsinais-Suomi), farm/croft names functioned as RESIDENCE ADDRESSES that '
            'changed whenever a tenant (torppari / mäkitupalainen) moved! Always track patronymic + birth date.'
        )
    if any(norm.endswith(sfx) for sfx in ('man', 'berg', 'strom', 'ström', 'qvist', 'kvist', 'holm', 'lund', 'gren', 'roth', 'sen', 'sson')):
        signals.append(
            'SWEDISH / CLERICAL / NORWEGIANIZED SURNAME FORM: Check 1906 & 1935 Sukunimenmuutos (Finnish Fennicization) '
            'if in Finland, or Fornorsking surname suppression if Sámi/Kven in Norway/Sweden.'
        )

    regional_rules: dict[str, Any] = {
        'western-finland': 'Patronymic + shifting talonnimi (farm address) + soldier names (sotilasnimi) until 1920 Sukunimilaki. Pre-1900 church books in Swedish.',
        'eastern-finland': 'True hereditary -nen surnames (Savonia, Karelia, Kainuu) documented back to 1500s tax rolls; women used -tar/-tär in 1600s-1800s.',
        'finnish-american': 'Diacritics stripped (ä->a, ö->o), endings clipped (-nen dropped) or phoneticized (Mäki->Mackey, Järvi->Jarvis, Jokinen->Yoki).',
        'sami-kven': 'Norwegianization (Fornorsking) hid Sámi family names under -sen or farm addresses; Kven families used bilingual Finnish/Norwegian spellings.',
    }

    return {
        'tool': 'finnic-surname-fennicization',
        'query_name': raw_name,
        'normalized': norm,
        'region': region,
        'mode': mode,
        'fennicization_matches': fennic_matches,
        'anglicization_matches': angli_matches,
        'given_name_crosswalk': given_matches,
        'sami_kven_matches': sami_kven_matches,
        'structural_signals': signals,
        'regional_rules': regional_rules if region == 'all' else {region: regional_rules.get(region, '')},
        'reference_databases': [
            {'name': 'Suomen Sukututkimusseura Nimenmuutokset (Sukunimenmuutostietokanta 1906-1940s)', 'status': 'DOCUMENTED', 'url': 'https://nimenmuutokset.genealogia.fi/'},
            {'name': 'HisKi & Kansallisarkisto Astia', 'status': 'DOCUMENTED', 'url': 'https://astia.narc.fi/'},
        ],
    }


# =============================================================================
# 7. Deterministic: Deep 7-Group Arctic & Finnic Router (route-arctic)
# =============================================================================

ARCTIC_GROUPS: dict[str, dict[str, Any]] = {
    'finland-core-hiski-astia': {
        'label': 'Finland Core (Varsinais-Suomi, Häme, Satakunta, Uusimaa, Ostrobothnia, Savonia, Kainuu)',
        'geographic_scope': 'Modern Republic of Finland (pre-1809 Sweden-Finland, 1809-1917 Grand Duchy, 1917+ Republic)',
        'surname_and_naming_system': (
            'West vs. East Divide: Western Finland used patronymics + shifting talonnimi (farm address) + soldier names; '
            'Eastern Finland (Savonia/Karelia) used hereditary -nen surnames since the 1500s. 1906 & 1935 Sukunimenmuutos '
            'campaigns Fennicized tens of thousands of Swedish surnames; 1920 Sukunimilaki mandated fixed surnames. '
            'Pre-1900 church books are written in Swedish.'
        ),
        'primary_archives': [
            {'name': 'Kansallisarkisto Astia (National Archives of Finland)', 'status': 'DOCUMENTED', 'url': 'https://astia.narc.fi/', 'notes': 'Free high-res rippikirjat (communion books), henkikirjat (poll tax), SAY (1539-1809), and judicial tuomiokirjat.'},
            {'name': 'HisKi (Genealogical Society of Finland)', 'status': 'DOCUMENTED', 'url': 'https://hiski.genealogia.fi/', 'notes': 'Volunteer index of Finnish Lutheran baptisms/marriages/burials (always verify against Astia/FFHA images!).'},
            {'name': 'FFHA / SSHY (Suomen Sukuhistoriallinen Yhdistys)', 'status': 'DOCUMENTED', 'url': 'https://www.sukuhistoria.fi/', 'notes': 'Digitized microfilmed parish books, rippikirjat, and moving-in/out muuttaneet books.'},
            {'name': 'Swedish National Archives Riksarkivet CC0 (`riksarkivet-finnic-sami`)', 'status': 'VERIFIED', 'url': 'https://data.riksarkivet.se/api/records', 'notes': 'Pre-1809 Stockholm Crown, Landshövdingarnas skrivelser, and military rolls for Finland.'},
            {'name': 'NARA Catalog v3 (`nara-alaska-arctic --scope finnish-american-upper-midwest`)', 'status': 'VERIFIED', 'url': 'https://catalog.archives.gov/proxy/v3/records/search', 'notes': 'Finnish immigration & naturalizations in Upper Peninsula MI, Mesabi Range MN & Pacific NW.'},
        ],
        'critical_traps': [
            '100-YEAR PRIVACY RULE: Finnish parish books within 100 years are restricted to direct descendants / researchers with archival permission.',
            'SWEDISH GIVEN NAMES: Pre-1900 books record Juho as Johan, Heikki as Henrik, Matti as Matts, Pekka as Petter.',
            'WESTERN FARM-NAME SHIFT: A tenant farmer moving farms changed talonnimi — follow patronymic + exact birth date.',
        ],
    },
    'ceded-karelia-and-ingria': {
        'label': 'Ceded Karelia (Luovutettu Karjala — 420k Evacuees), Petsamo & Ingrian Finns (Inkeriläiset)',
        'geographic_scope': 'Karelian Isthmus, Ladoga Karelia, Petsamo, eastern Salla/Kuusamo, and Historic Ingria (St. Petersburg guberniya)',
        'surname_and_naming_system': (
            'Lutheran and Orthodox Karelians (with strong patronymic & Karelian-dialect usage in Salmi/Suistamo/Suojärvi) '
            'plus Ingrian Finns (17th-century Savonian/Äyrämöinen migrants in Ingria: Keltto, Toksova, Skuoritsa, Tyrö, etc.).'
        ),
        'primary_archives': [
            {'name': 'Katiha Karelian Database (Kansallisarkisto Mikkeli)', 'status': 'DOCUMENTED', 'url': 'https://katiha.kansallisarkisto.fi/', 'notes': 'Free searchable index of evacuated Karelian Lutheran & Orthodox vital records and Ingrian parish extracts.'},
            {'name': 'Kansallisarkisto Mikkeli Branch (Astia)', 'status': 'DOCUMENTED', 'url': 'https://astia.narc.fi/', 'notes': 'Custodian of the physical evacuated church books of ~47 ceded Karelian parishes.'},
            {'name': 'Siirtokarjalaisten tie (4 vols., 1970-1971) & Karjalan Liitto', 'status': 'DOCUMENTED', 'url': 'https://www.karjalanliitto.fi/', 'notes': 'Biographical evacuee directory mapping pre-1944 Karelian homesteads to post-1945 Maanhankintalaki farms.'},
            {'name': 'Ingrian Archives (Kansallisarkisto Inkeri / Klooga 1943-44 / RGASPI / OpenList)', 'status': 'DOCUMENTED', 'url': 'https://kansallisarkisto.fi/', 'notes': '1943-1944 evacuation of ~63,000 Ingrians via Estonia to Finland, 1929-42 Soviet deportations, and 1990 paluumuuttaja files.'},
            {'name': 'Internet Archive (`ia-arctic-finnic --scope finland-karelia-ingria`)', 'status': 'VERIFIED', 'url': 'https://archive.org/advancedsearch.php', 'notes': 'Digitized historical Karelian/Finnish monographs and directories.'},
        ],
        'critical_traps': [
            '1940 vs. 1944 DOUBLE EVACUATION: Many Karelians evacuated in March 1940, returned in 1941-1942, and evacuated permanently in summer 1944.',
            'ORTHODOX BORDER KARELIA: Salmi, Suistamo & Suojärvi were ~85-90% Orthodox; search Orthodox metrical books (preserved at Mikkeli/Kuopio) and Katiha.',
            'INGRIA WAS NOT FINNISH TERRITORY (1920-1940): Ingrian parishes sat inside Russian Empire / USSR — rely on St. Petersburg Consistory films, 1943-44 Finnish evacuation files, and Soviet repression archives.',
        ],
    },
    'sami-sapmi-four-countries': {
        'label': 'Sámi Across Four Countries (Sápmi — Norway, Sweden, Finland & Kola Peninsula Russia)',
        'geographic_scope': 'Northern & Interior Norway, Sweden (Norrbotten/Västerbotten/Jämtland), Finland (Enontekiö/Utsjoki/Inari/Sodankylä/Petsamo) & Kola Peninsula',
        'surname_and_naming_system': (
            'Traditional siida territorial kinship + Sámi personal names (often paired with father/mother name) suppressed '
            'under 19th-20th c. assimilation (Norwegian Fornorsking) beneath Nordic patronymics or farm names. '
            'Cross-border Sámi moved freely before the 1852 (NO-RU/FI) and 1889 (SE-FI) border closures.'
        ),
        'primary_archives': [
            {'name': 'Swedish Riksarkivet CC0 (`riksarkivet-finnic-sami --scope swedish-sami`)', 'status': 'VERIFIED', 'url': 'https://data.riksarkivet.se/api/records', 'notes': 'Jukkasjärvi, Jokkmokk, Arjeplog, Gällivare, Karesuando, Vilhelmina & South Sámi Lappförsamlingar church books.'},
            {'name': 'National Library of Norway (`nb-no-sami-kven --scope sami-sapmi`)', 'status': 'VERIFIED', 'url': 'https://api.nb.no/catalog/v1/items', 'notes': 'Digitized Finnmark/Troms Sámi local histories, periodicals, and ethnographic works.'},
            {'name': 'Digitalarkivet Norway (Finnmark, Troms, Nordland, Trøndelag)', 'status': 'DOCUMENTED', 'url': 'https://www.digitalarkivet.no/', 'notes': '1865, 1875, 1891, 1900, 1910, 1920 censuses & Kautokeino/Karasjok/Tana/Nesseby/Tysfjord church books.'},
            {'name': 'Sámi Archives / Sámi Arkiiva (Kautokeino) & Sámi Archives Finland (Inari Sajos)', 'status': 'DOCUMENTED', 'url': 'https://www.arkivverket.no/en/sami-archives', 'notes': 'Specialized Sámi siida, reindeer-herding, boarding-school & Skolt Sámi (Suonikylä -> Sevettijärvi) archives.'},
        ],
        'critical_traps': [
            '1852 & 1889 BORDER CLOSURES: Karesuando & Kautokeino reindeer-herding siidas were split and forcibly relocated south to Troms, Jokkmokk & Arjeplog.',
            'FORNORSKING MARGINAL LABELS: Norwegian/Swedish clerks marked "Lapp", "Fin", "Fjeldfin", "Søfin" in margins while overwriting Sámi names with Norwegian/Swedish forms.',
            'SOVEREIGNTY & ELECTORAL ROLLS: Sámi identity/electoral eligibility is defined solely by each Sámi Parliament (Sametinget in NO/SE/FI) and community criteria — NEVER commercial DNA.',
        ],
    },
    'kven-tornedalian-forest-finns': {
        'label': 'Kven (Northern Norway), Tornedalians (Meänmaa) & Savonian Forest Finns (Metsäsuomalaiset)',
        'geographic_scope': 'Finnmark & Troms (Alta, Vadsø, Porsanger, Lyngen, Nordreisa), Torne River Valley (Sweden/Finland), and Värmland/Dalarna/Hedmark Finnskogen',
        'surname_and_naming_system': (
            'Three distinct Baltic-Finnic migration corridors outside modern Finland: (1) 17th-century Savonian Forest Finns '
            'bearing hereditary -inen/-nen surnames (e.g. Räisäinen, Lehmoinen, Suhoinen, Porkka, Karjalainen) into Värmland/Hedmark; '
            '(2) Tornedalians split in 1809 along the Torne River; (3) 18th-19th c. Kven migrants from Tornedalen/Lapland/Oulu '
            'to Finnmark & Troms adopting bilingual Finnish/Norwegian surname pairs.'
        ),
        'primary_archives': [
            {'name': 'National Library of Norway (`nb-no-sami-kven --scope kven-ruija`)', 'status': 'VERIFIED', 'url': 'https://api.nb.no/catalog/v1/items', 'notes': 'Kven / Ruija books, Finnmark local histories & Ruijan Kaiku newspaper.'},
            {'name': 'Swedish Riksarkivet CC0 (`riksarkivet-finnic-sami --scope tornedalian-norrbotten` / `forest-finns-varmland`)', 'status': 'VERIFIED', 'url': 'https://data.riksarkivet.se/api/records', 'notes': 'Torneå/Pajala/Övertorneå & Värmland Finnskogen parish registers and 17th-c. domböcker.'},
            {'name': 'Digitalarkivet Norway (Finnmark/Troms 1865-1920 censuses & Solør/Grue Hedmark)', 'status': 'DOCUMENTED', 'url': 'https://www.digitalarkivet.no/', 'notes': 'Explicitly notes Kven ("kv", "f", "finsk") ethnicity/birthplace in 1865-1910 censuses.'},
            {'name': 'Norsk Skogfinsk Museum (Grue/Finnskogen) & Kvensk Institutt (Børselv)', 'status': 'DOCUMENTED', 'url': 'https://www.kvenskinstitutt.no/', 'notes': 'Specialized cultural & genealogical archives for Forest Finns and Kven families.'},
        ],
        'critical_traps': [
            'THE "FINN" AMBIGUITY IN NORWAY: Before ~1865, Norwegian clerks used "Fin" for BOTH Sámi ("Fjeldfin/Søfin") and Kven ("Kvæn/Finlænder") — verify by birthplace (Torneå/Muonio/Kittilä vs. Kautokeino/Karasjok) and surname!',
            '1809 TORNE RIVER SPLIT: Families in Torneå/Övertorneå/Hietaniemi/Matarengi/Ylitornio held land and relatives on BOTH banks after 1809 — check both Swedish Riksarkivet AND Finnish Astia.',
        ],
    },
    'greenland-kalaallit-inuit': {
        'label': 'Greenlandic Inuit (Kalaallit) — Danish Rigsarkivet & Moravian/Lutheran Missions',
        'geographic_scope': 'West Greenland (Nuuk, Ilulissat, Sisimiut, Qaqortoq, Aasiaat, Upernavik), South, North (Avanersuaq/Thule) & East (Ammassalik/Tasiilaq 1894+)',
        'surname_and_naming_system': (
            'Traditional Kalaallisut naming (ateq — soul-naming after a recently deceased relative regardless of gender!) '
            'paired with Danish Lutheran / German Moravian (Herrnhut) baptismal names. Mixed Danish-Greenlandic lineages '
            'carried surnames like Berthelsen, Lynge, Chemnitz, Kleist, Olsen, Petersen, Motzfeldt, Egede; orthography '
            'reformed in 1973.'
        ),
        'primary_archives': [
            {'name': 'Danish Rigsarkivet / Arkivalieronline Greenland (Kirkebøger & Folketællinger)', 'status': 'DOCUMENTED', 'url': 'https://arkivalieronline.rigsarkivet.dk/', 'notes': 'Free digitized Greenlandic Lutheran & Moravian church books (1721/1733+) and censuses (1834, 1840, 1845, 1850, 1855, 1860, 1870, 1901, 1911, 1921).'},
            {'name': 'Nunatta Katersugaasivia / Greenland National Archives (Nuuk)', 'status': 'DOCUMENTED', 'url': 'https://nka.gl/', 'notes': 'Municipal hunting/trade lists, Moravian archives, and post-1920s local Greenlandic records.'},
            {'name': 'Internet Archive (`ia-arctic-finnic --scope greenland-kalaallit-inuit`)', 'status': 'VERIFIED', 'url': 'https://archive.org/advancedsearch.php', 'notes': 'Meddelelser om Grønland, Hans Egede, Kleinschmidt, and colonial Greenlandic demographic volumes.'},
        ],
        'critical_traps': [
            'DANISH COLONIAL VS KALAALLIT PLACE NAMES: Always map Nuuk=Godthåb, Ilulissat=Jakobshavn, Sisimiut=Holsteinsborg, Qaqortoq=Julianehåb, Aasiaat=Egedesminde, Maniitsoq=Sukkertoppen, Paamiut=Frederikshåb, Qasigiannguit=Christianshåb, Tasiilaq=Ammassalik.',
            'MORAVIAN (HERRNHUT) CONGREGATIONS: New Herrnhut (Noorliit/Nuuk), Lichtenfels, Lichtenau & Frederiksdal kept separate German-language Moravian church books until 1900.',
            'PRIVACY WINDOWS: Greenlandic church/census records follow Danish archival closure rules (50/75/100+ year rules depending on record type).',
        ],
    },
    'alaska-native-russian-orthodox-bia': {
        'label': 'Alaska Native (Inupiat, Yup\'ik, Unangax̂/Aleut, Alutiiq, Tlingit/Haida/Tsimshian, Athabascan)',
        'geographic_scope': 'Aleutian & Pribilof Islands, Kodiak, Bristol Bay/YK Delta, Arctic Slope/Norton Sound, Interior Athabascan, Southeast Panhandle',
        'surname_and_naming_system': (
            'Complex intersection of Indigenous clan/kinship names (e.g. Tlingit/Haida matrilineal moieties Eagle/Raven), '
            '19th-century Russian Orthodox baptismal/godparent sponsorships (giving Russian surnames across Unangax̂, Alutiiq, '
            'and Yup\'ik families), and late-19th/20th-century BIA/mission school English renaming.'
        ),
        'primary_archives': [
            {'name': 'NARA Catalog v3 (`nara-alaska-arctic --scope alaska-native-bia` / `russian-orthodox-aleut-wwii`)', 'status': 'VERIFIED', 'url': 'https://catalog.archives.gov/proxy/v3/records/search', 'notes': 'RG 75 (BIA Alaska School, Reindeer & Allotment), RG 126 (WWII Aleut Evacuation), RG 22 (Pribilof Islands St. Paul/St. George logs), RG 29 (1880-1950 Censuses).'},
            {'name': 'Library of Congress Alaskan Russian Church Archives (1816-1936)', 'status': 'DOCUMENTED', 'url': 'https://www.loc.gov/collections/alaskan-russian-church-archives/', 'notes': 'Russian Orthodox metrical books (baptisms, marriages, burials, confessional lists) for Unalaska, Kodiak, Sitka, Belkofski, Nushagak, St. Michael, Kenai, Pribilofs & Kuskokwim.'},
            {'name': 'Internet Archive (`ia-arctic-finnic --scope alaska-russian-orthodox`)', 'status': 'VERIFIED', 'url': 'https://archive.org/advancedsearch.php', 'notes': 'Alaskan Russian Church finding aids, Alaska Territorial Governor reports, and WWII Aleut Commission histories.'},
            {'name': 'Alaska State Archives & Sealaska Heritage / ANCSA Regional Corporations', 'status': 'DOCUMENTED', 'url': 'https://archives.alaska.gov/', 'notes': 'Alaska Territorial vital records, Native allotment case abstracts, and ANCSA (1971) cultural/enrollment offices.'},
        ],
        'critical_traps': [
            'WWII UNANGAX̂ / ALEUT INTERNMENT (1942-1945): Over 880 Aleut/Unangax̂ civilians from St. Paul, St. George, Unalaska, Atka, Nikolski & Akutan were evacuated to Southeast Alaska camps (Funter Bay, Killisnoo, Burnett Inlet, Ward Lake, Wrangell) — check NARA RG 75/126/22 and 1988 Aleut Restitution records!',
            '1900 & 1910 SPECIAL INDIAN CENSUS SCHEDULES: Crucial in Alaska for capturing Native names, village, tribe/clan, and mixed heritage.',
            'TRIBAL & ANCSA SOVEREIGNTY: Tribal citizenship and ANCSA corporation enrollment are determined SOLELY by each Tribe / ANCSA Corporation — NEVER by commercial DNA.',
        ],
    },
    'canadian-inuit-disc-numbers': {
        'label': 'Canadian Inuit (Nunavut, Nunavik, Inuvialuit & Nunatsiavut/Labrador)',
        'geographic_scope': 'Canadian Arctic Archipelago, Kivalliq/Keewatin, Kitikmeot, Qikiqtaaluk/Baffin, Nunavik (Northern Quebec), Inuvialuit (NWT), Nunatsiavut (Labrador)',
        'surname_and_naming_system': (
            'Traditional Inuit single names (and namesake/atiq traditions) had no European surnames until federal officials '
            'imposed metal Disc Numbers (E-Numbers Eastern Arctic E1-E9, W-Numbers Western Arctic W1-W3, 1941-1971) and '
            'launched Project Surname (1969-1972, led by Abe Okpik) assigning hereditary family surnames. Labrador Inuit '
            'appear much earlier in German Moravian church books (1771+).'
        ),
        'primary_archives': [
            {'name': 'Library and Archives Canada (LAC) RG 85 Northern Affairs & Eastern Arctic Patrol', 'status': 'DOCUMENTED', 'url': 'https://library-archives.canada.ca/', 'notes': 'Inuit Disc Number lists (1941-1971), C.D. Howe Eastern Arctic Patrol medical/trade rosters, RCMP Arctic censuses, and Project Surname cross-references.'},
            {'name': 'Moravian Church Archives (Labrador — Nain, Hopedale, Okak, Hebron, Makkovik 1771+)', 'status': 'DOCUMENTED', 'url': 'https://www.mun.ca/mha/', 'notes': 'Continuous German/Inuktitut baptisms, marriages, burials, and 1918 Spanish Flu Okak tragedy rolls.'},
            {'name': 'Inuit Land Claims Organizations (Nunavut Tunngavik, Makivik, Inuvialuit, Nunatsiavut)', 'status': 'DOCUMENTED', 'url': 'https://www.tunngavik.com/', 'notes': 'Sole authoritative beneficiary/enrollment bodies under modern Inuit land-claim agreements.'},
            {'name': 'Internet Archive (`ia-arctic-finnic --scope canadian-inuit-arctic`)', 'status': 'VERIFIED', 'url': 'https://archive.org/advancedsearch.php', 'notes': 'Public-domain Arctic expedition journals, Moravian Periodical Accounts, and Northern Affairs reports.'},
        ],
        'critical_traps': [
            'DISC NUMBER PREFIXES: E1-E9 (Eastern Arctic e.g. E5=North Baffin, E7=South Baffin, E9=Nunavik/East Hudson Bay) & W1-W3 (Western Arctic) are essential keys to bridge pre-1970 records.',
            'PROJECT SURNAME (1969-1972): Siblings sometimes chose different surnames during Project Surname — match via Disc Number + parents\' traditional names.',
            'TRAUMA & PRIVACY: Handle 1953-1955 High Arctic Relocations (Grise Fiord / Resolute Bay), TB sanatorium removals (Hamilton/Edmonton/Quebec City), and residential school records with trauma-informed care and strict living-privacy protection.',
        ],
    },
}


def cmd_route_arctic(args: argparse.Namespace) -> dict[str, Any]:
    """Deep 7-group archival router for Finnish, Sámi & Arctic Indigenous lineages."""
    group = (args.group or 'all').strip().lower()
    if group != 'all' and group not in ARCTIC_GROUPS:
        raise ValueError(f'Unknown --group {args.group!r}')

    selected = ARCTIC_GROUPS if group == 'all' else {group: ARCTIC_GROUPS[group]}
    return {
        'tool': 'route-arctic',
        'group_filter': group,
        'total_groups_supported': len(ARCTIC_GROUPS),
        'groups': selected,
        'mandatory_sovereignty_and_privacy_firewalls': [
            'INDIGENOUS SOVEREIGNTY FIREWALL: Tribal citizenship, Sámi Parliament (Sametinget) electoral-roll eligibility, Alaska Native Tribe / ANCSA enrollment, and Inuit beneficiary status are determined EXCLUSIVELY by each sovereign Nation/community — NEVER by an AI, online tree, or commercial DNA percentage.',
            'ANTI-COMMERCIAL-DNA FIREWALL: Autosomal DNA ethnicity estimates ("Finnish/Scandinavian/Indigenous Americas %") NEVER prove Sámi, Kven, Inuit, or Alaska Native tribal/legal affiliation.',
            'STRICT LIVING-PRIVACY FIREWALL: Respect statutory privacy windows (Finland 100-year church book closure; Sweden 70-year secrecy; Norway 60/80/100-year Digitalarkivet rules; Greenland/Denmark Rigsarkivet closures; US 72-year census; Canada 92-year census). Never output living PII or bypass paywalls/CF/logins.',
            'TRAUMA-INFORMED CARE: Handle 1940/1944 Karelian evacuations, Ingrian deportations, Sámi Fornorsking/boarding schools, WWII Unangax̂ internment (Funter Bay), and Canadian Inuit relocations/sanatorium removals with documentary accuracy and respect.',
        ],
    }


# =============================================================================
# CLI Parser & Entrypoint
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='arctic_finnic_cli.py',
        description='Live & deterministic genealogy toolkit for Finnish, Karelian, Ingrian, Sámi, Kven, Tornedalian, Greenlandic, Canadian Inuit & Alaska Native lineages.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. riksarkivet-finnic-sami
    p1 = sub.add_parser(
        'riksarkivet-finnic-sami',
        help='Live Riksarkivet CC0 Open Search API for pre-1809 Finland, Swedish Sámi, Tornedalians & Forest Finns.',
    )
    p1.add_argument('--mode', default='general', choices=['general', 'births', 'marriages', 'deeds'])
    p1.add_argument('--scope', default='all', choices=list(RIKSARKIVET_SCOPES.keys()))
    p1.add_argument('--text', default='', help='General mode full-text query.')
    p1.add_argument('--name', default='', help='General/births mode person name.')
    p1.add_argument('--first-name', default='', help='Births mode child first name.')
    p1.add_argument('--fathers-name', default='', help='Births mode father name.')
    p1.add_argument('--mothers-name', default='', help='Births mode mother name.')
    p1.add_argument('--grooms-name', default='', help='Marriages mode groom name.')
    p1.add_argument('--brides-name', default='', help='Marriages mode bride name.')
    p1.add_argument('--property-name', default='', help='Deeds mode property/farm name.')
    p1.add_argument('--place', '--parish', dest='place', default='', help='Parish or place name (e.g. Jukkasjärvi, Jokkmokk, Övertorneå).')
    p1.add_argument('--year-min', type=int, default=None)
    p1.add_argument('--year-max', type=int, default=None)
    p1.add_argument('--digitised-only', action='store_true')
    p1.add_argument('--raw', action='store_true')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--output', default=None)

    # 2. nb-no-sami-kven
    p2 = sub.add_parser(
        'nb-no-sami-kven',
        help='Live National Library of Norway API (api.nb.no) for Norwegian Sámi, Kven, Finnmark/Troms bygdebøker & newspapers.',
    )
    p2.add_argument('--query', default='', help='Search query (e.g. Kautokeino, Karasjok, Vadsø, Kven, Qvigstad).')
    p2.add_argument('--scope', default='all', choices=list(NB_NO_SCOPES.keys()))
    p2.add_argument('--media-type', default='', help='Optional filter: bøker, aviser, tidsskrift, foto, kart.')
    p2.add_argument('--raw', action='store_true')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--output', default=None)

    # 3. nara-alaska-arctic
    p3 = sub.add_parser(
        'nara-alaska-arctic',
        help='Live NARA Catalog v3 (WAF-safe keywords) for Alaska Territory censuses, BIA Alaska Native, Aleut WWII & Finnish-American.',
    )
    p3.add_argument('--query', default='', help='Clean keyword query (e.g. Pribilof, Funter Bay, Unalaska, Hancock Finland).')
    p3.add_argument('--naid', default=None, help='Exact NARA NAID lookup.')
    p3.add_argument('--scope', default='all', choices=list(NARA_ARCTIC_SCOPES.keys()))
    p3.add_argument('--record-group', default=None, help='Optional NARA RG (e.g. 75, 126, 22, 29, 49, 85, 21).')
    p3.add_argument('--online-only', action='store_true')
    p3.add_argument('--raw', action='store_true')
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', default=None)

    # 4. ia-arctic-finnic
    p4 = sub.add_parser(
        'ia-arctic-finnic',
        help='Live Internet Archive texts for Finnish/Karelian histories, Sámi/Kven, Greenlandic/Canadian Inuit & Alaska Native.',
    )
    p4.add_argument('--query', default='', help='Search terms (optional if --scope is non-all).')
    p4.add_argument('--scope', default='all', choices=list(IA_ARCTIC_SCOPES.keys()))
    p4.add_argument('--year-min', default=None)
    p4.add_argument('--year-max', default=None)
    p4.add_argument('--raw', action='store_true')
    p4.add_argument('--limit', type=int, default=10)
    p4.add_argument('--page', type=int, default=1)
    p4.add_argument('--output', default=None)

    # 5. karelian-evacuee-router
    p5 = sub.add_parser(
        'karelian-evacuee-router',
        help='Deterministic database of 38+ Ceded Karelia, Petsamo & Salla parishes with 1940/1944 resettlement zones & Katiha/Mikkeli routing.',
    )
    p5.add_argument('--parish', default='all', help='Finnish, Swedish, or Russian parish name (or "all").')
    p5.add_argument('--region', default='all', choices=['all', 'isthmus', 'ladoga', 'petsamo-salla-north'])
    p5.add_argument('--output', default=None)

    # 6. finnic-surname-fennicization
    p6 = sub.add_parser(
        'finnic-surname-fennicization',
        help='Deterministic decoder for 1906/1935 Swedish->Finnish Fennicization, Western talonnimi vs Eastern -nen, Anglicizations & Sámi/Kven names.',
    )
    p6.add_argument('--name', required=True, help='Surname or given name (e.g. Forsman, Koskinen, Stenberg, Mackey, Juho, Gaup).')
    p6.add_argument('--region', default='all', choices=['all', 'western-finland', 'eastern-finland', 'finnish-american', 'sami-kven'])
    p6.add_argument('--mode', default='all', choices=['all', 'fennicization', 'anglicization', 'sami-kven', 'given-name'])
    p6.add_argument('--output', default=None)

    # 7. route-arctic
    p7 = sub.add_parser(
        'route-arctic',
        help='Deep 7-group archival router for Finnish, Ceded Karelia/Ingria, Sámi, Kven/Tornedalian, Greenlandic, Alaska Native & Canadian Inuit.',
    )
    p7.add_argument('--group', default='all', choices=['all'] + list(ARCTIC_GROUPS.keys()))
    p7.add_argument('--output', default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        'riksarkivet-finnic-sami': cmd_riksarkivet_finnic_sami,
        'nb-no-sami-kven': cmd_nb_no_sami_kven,
        'nara-alaska-arctic': cmd_nara_alaska_arctic,
        'ia-arctic-finnic': cmd_ia_arctic_finnic,
        'karelian-evacuee-router': cmd_karelian_evacuee_router,
        'finnic-surname-fennicization': cmd_finnic_surname_fennicization,
        'route-arctic': cmd_route_arctic,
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
