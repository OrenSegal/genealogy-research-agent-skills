#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Historical Geopolitics, Exonym Resolution & Boundary Shifts.

Live verified HTTP 200 API subcommands:
  wikidata-place   Query Wikidata MediaWiki API (wbsearchentities + batched wbgetentities)
                   for multilingual exonyms (18+ languages), historical P17/P131 timelines,
                   coordinates (P625), GeoNames ID (P1566) & GND ID (P227).
  nominatim-place  Query OpenStreetMap Nominatim for modern coordinates, bounding box,
                   administrative hierarchy & multilingual namedetails.
  gnd-place        Query lobid.org GND Authority API (type:PlaceOrGeographicName) for DNB
                   historical place names, variant names, coordinates & external IDs.

Deterministic geopolitical & boundary tools:
  border-shift-timeline   20 shifting borderlands with sovereignty timelines, record languages,
                          split-archive warnings & US Census birthplace decoders.
  county-boundary-warning US mother-county & state splits + UK 1974/1975 Local Government Act
                          reorganizations + Ireland 6-level Townland/Parish/Barony/PLU hierarchy.

Stdlib-only, cross-process file-locked 1 req/s rate limit (/tmp/place_resolver_ratelimit.lock),
UTF-8 JSON output. Never bypasses CAPTCHAs, Anubis checks, logins, or paywalls.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import time
import unicodedata
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/place_resolver_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyPlaceResolverCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)

WIKIDATA_API = 'https://www.wikidata.org/w/api.php'
NOMINATIM_API = 'https://nominatim.openstreetmap.org/search'
LOBID_GND_API = 'https://lobid.org/gnd/search'

# 18 core historical/genealogical languages required + helpful regional/classical extras
TARGET_LANGS = [
    'en', 'de', 'pl', 'uk', 'ru', 'cs', 'sk', 'hu', 'ro',
    'fr', 'it', 'nl', 'yi', 'lt', 'el', 'tr', 'es', 'pt',
    'la', 'be', 'he', 'sv', 'da', 'fi', 'hr', 'sr', 'bg', 'lv', 'et',
]


class RateLimitError(Exception):
    """Raised when an upstream server returns HTTP 429 after retries."""


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    retries: int = 3,
) -> dict | list:
    """Perform an HTTP GET with cross-process fcntl 1 req/s locking and exponential backoff."""
    req_headers = {
        'User-Agent': USER_AGENT,
        'Accept': 'application/json',
    }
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
                payload = resp.read().decode('utf-8', errors='replace')
                return json.loads(payload)
        except urllib_error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** (attempt + 1))
                continue
            body = ''
            try:
                body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(e.reason)
            if e.code == 429:
                raise RateLimitError(f'HTTP 429 for {url}: {body}') from e
            raise RuntimeError(f'HTTP {e.code} for {url}: {body}') from e
        except (urllib_error.URLError, TimeoutError, OSError) as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {e}') from e
            time.sleep(2 ** (attempt + 1))

    raise RuntimeError(f'Exhausted retries for {url}')


def fold_text(text: str) -> str:
    """Case-fold and strip diacritics for accent-tolerant deterministic matching."""
    nfd = unicodedata.normalize('NFD', text)
    stripped = ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')
    return stripped.replace('ł', 'l').replace('Ł', 'L').casefold()


def write_output(data: dict | list, output_path: str | None) -> None:
    """Write formatted UTF-8 JSON to file if --output is given, else print to stdout."""
    rendered = json.dumps(data, ensure_ascii=False, indent=2)
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(rendered + '\n')
        summary = {'ok': True, 'output': output_path}
        if isinstance(data, dict):
            for k in ('command', 'count', 'total_hits', 'total_regions', 'region'):
                if k in data:
                    summary[k] = data[k]
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(rendered)


# ---------------------------------------------------------------------------
# 1. wikidata-place (LIVE HTTP 200: Wikidata MediaWiki API)
# ---------------------------------------------------------------------------


def _parse_wikidata_time(time_str: str | None) -> str | None:
    if not time_str:
        return None
    m = re.match(r'^([+-]?\d{1,4})-(\d{2})-(\d{2})T', time_str)
    if not m:
        return time_str
    year = m.group(1).lstrip('+')
    month = m.group(2)
    day = m.group(3)
    if month == '00' and day == '00':
        return year
    if day == '00':
        return f'{year}-{month}'
    return f'{year}-{month}-{day}'


def _extract_string_claims(claims: dict, prop: str) -> list[str]:
    vals: list[str] = []
    for st in claims.get(prop, []):
        dv = st.get('mainsnak', {}).get('datavalue', {})
        val = dv.get('value')
        if isinstance(val, str) and val not in vals:
            vals.append(val)
    return vals


def _extract_entity_claims(claims: dict, prop: str) -> list[dict]:
    items: list[dict] = []
    for st in claims.get(prop, []):
        dv = st.get('mainsnak', {}).get('datavalue', {})
        val = dv.get('value')
        if not isinstance(val, dict):
            continue
        qid = val.get('id')
        if not qid:
            continue
        quals = st.get('qualifiers', {})
        starts = [
            _parse_wikidata_time(q.get('datavalue', {}).get('value', {}).get('time'))
            for q in quals.get('P580', [])
            if 'datavalue' in q
        ]
        ends = [
            _parse_wikidata_time(q.get('datavalue', {}).get('value', {}).get('time'))
            for q in quals.get('P582', [])
            if 'datavalue' in q
        ]
        items.append({
            'qid': qid,
            'rank': st.get('rank', 'normal'),
            'start_date': starts[0] if starts else None,
            'end_date': ends[0] if ends else None,
        })
    return items


def _batch_resolve_qids(qids: list[str], pref_lang: str) -> dict[str, str]:
    """Resolve Wikidata QIDs to human-readable labels in batched wbgetentities calls (<=50/call)."""
    unique_qids = list(dict.fromkeys(q for q in qids if q))
    resolved: dict[str, str] = {}
    langs = f'{pref_lang}|en|de|pl|fr|it|es|ru|uk'
    for i in range(0, len(unique_qids), 50):
        chunk = unique_qids[i : i + 50]
        url = WIKIDATA_API + '?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(chunk),
            'format': 'json',
            'props': 'labels',
            'languages': langs,
        })
        resp = rate_limited_get_json(url)
        entities = resp.get('entities', {}) if isinstance(resp, dict) else {}
        for qid, ent in entities.items():
            labels = ent.get('labels', {})
            label_val = None
            for cand in (pref_lang, 'en', 'de', 'fr', 'pl', 'it', 'es'):
                if cand in labels:
                    label_val = labels[cand].get('value')
                    break
            if not label_val and labels:
                first_lang = next(iter(labels))
                label_val = labels[first_lang].get('value')
            resolved[qid] = label_val or qid
    return resolved


def cmd_wikidata_place(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 20))
    search_url = WIKIDATA_API + '?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.place,
        'language': args.lang,
        'uselang': args.lang,
        'format': 'json',
        'limit': limit,
        'type': 'item',
    })
    search_resp = rate_limited_get_json(search_url)
    hits = search_resp.get('search', []) if isinstance(search_resp, dict) else []
    qids = [h.get('id') for h in hits if h.get('id')]

    if not qids:
        return {
            'command': 'wikidata-place',
            'query': args.place,
            'language': args.lang,
            'count': 0,
            'results': [],
        }

    get_url = WIKIDATA_API + '?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids),
        'format': 'json',
        'props': 'labels|aliases|descriptions|claims',
    })
    ent_resp = rate_limited_get_json(get_url)
    entities = ent_resp.get('entities', {}) if isinstance(ent_resp, dict) else {}

    # Collect all referenced QIDs (P17, P131, P31) across all matched entities
    ref_qids: list[str] = []
    parsed_raw: list[dict] = []
    for qid in qids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p17 = _extract_entity_claims(claims, 'P17')
        p131 = _extract_entity_claims(claims, 'P131')
        p31 = _extract_entity_claims(claims, 'P31')
        for item in p17 + p131 + p31:
            ref_qids.append(item['qid'])
        parsed_raw.append({
            'qid': qid,
            'ent': ent,
            'claims': claims,
            'p17': p17,
            'p131': p131,
            'p31': p31,
        })

    qid_labels = _batch_resolve_qids(ref_qids, args.lang) if ref_qids else {}

    results: list[dict] = []
    for row in parsed_raw:
        qid = row['qid']
        ent = row['ent']
        claims = row['claims']
        labels = ent.get('labels', {})
        aliases = ent.get('aliases', {})
        descriptions = ent.get('descriptions', {})

        primary_label = (
            labels.get(args.lang, {}).get('value')
            or labels.get('en', {}).get('value')
            or qid
        )
        primary_desc = (
            descriptions.get(args.lang, {}).get('value')
            or descriptions.get('en', {}).get('value')
            or ''
        )

        multilingual_exonyms: dict[str, dict] = {}
        unique_variants: list[str] = []
        seen_fold: set[str] = set()

        def _add_variant(v: str) -> None:
            if not v:
                return
            k = v.casefold()
            if k not in seen_fold:
                seen_fold.add(k)
                unique_variants.append(v)

        for lang_code in TARGET_LANGS:
            lbl = labels.get(lang_code, {}).get('value')
            al_list = [a.get('value') for a in aliases.get(lang_code, []) if a.get('value')]
            if lbl or al_list:
                multilingual_exonyms[lang_code] = {
                    'label': lbl,
                    'aliases': al_list,
                }
                if lbl:
                    _add_variant(lbl)
                for a in al_list:
                    _add_variant(a)

        coords = None
        for st in claims.get('P625', []):
            dv = st.get('mainsnak', {}).get('datavalue', {}).get('value', {})
            if isinstance(dv, dict) and 'latitude' in dv and 'longitude' in dv:
                coords = {
                    'latitude': dv['latitude'],
                    'longitude': dv['longitude'],
                    'precision': dv.get('precision'),
                }
                break

        def _decorate(items: list[dict]) -> list[dict]:
            out = []
            for it in items:
                out.append({
                    'qid': it['qid'],
                    'label': qid_labels.get(it['qid'], it['qid']),
                    'rank': it['rank'],
                    'start_date': it['start_date'],
                    'end_date': it['end_date'],
                })
            # Sort preferred / open-ended or newest first, keeping chronological clarity
            out.sort(key=lambda x: (
                0 if x['rank'] == 'preferred' else 1,
                x['start_date'] or '9999',
                x['end_date'] or '9999',
            ))
            return out

        geonames_ids = _extract_string_claims(claims, 'P1566')
        gnd_ids = _extract_string_claims(claims, 'P227')

        results.append({
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': primary_label,
            'description': primary_desc,
            'instance_of': [
                {'qid': it['qid'], 'label': qid_labels.get(it['qid'], it['qid'])}
                for it in row['p31']
            ],
            'coordinates': coords,
            'geonames_id': geonames_ids[0] if geonames_ids else None,
            'geonames_ids': geonames_ids,
            'gnd_id': gnd_ids[0] if gnd_ids else None,
            'gnd_ids': gnd_ids,
            'countries_p17': _decorate(row['p17']),
            'administrative_units_p131': _decorate(row['p131']),
            'multilingual_exonyms': multilingual_exonyms,
            'unique_name_variants': unique_variants,
        })

    return {
        'command': 'wikidata-place',
        'source': 'Wikidata MediaWiki API (wbsearchentities + batched wbgetentities)',
        'query': args.place,
        'language': args.lang,
        'count': len(results),
        'results': results,
    }


# ---------------------------------------------------------------------------
# 2. nominatim-place (LIVE HTTP 200: OpenStreetMap Nominatim)
# ---------------------------------------------------------------------------


def cmd_nominatim_place(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 20))
    params: dict[str, str | int] = {
        'q': args.place,
        'format': 'jsonv2',
        'addressdetails': 1,
        'namedetails': 1,
        'limit': limit,
    }
    if args.country_code:
        params['countrycodes'] = args.country_code.strip().lower()

    url = NOMINATIM_API + '?' + urllib_parse.urlencode(params)
    raw_list = rate_limited_get_json(url, headers={'Accept-Language': 'en'})
    if not isinstance(raw_list, list):
        raw_list = []

    results: list[dict] = []
    for item in raw_list:
        nd = item.get('namedetails') or {}
        multilingual_names: dict[str, str] = {}
        historical_alt_names: dict[str, str] = {}
        for k, v in nd.items():
            if k.startswith('name:') and isinstance(v, str):
                multilingual_names[k[5:]] = v
            elif k in ('name', 'old_name', 'alt_name', 'loc_name', 'official_name') and isinstance(v, str):
                historical_alt_names[k] = v
            elif k.startswith(('old_name:', 'alt_name:')) and isinstance(v, str):
                historical_alt_names[k] = v

        bbox_raw = item.get('boundingbox') or []
        bbox = [float(x) for x in bbox_raw] if len(bbox_raw) == 4 else None

        results.append({
            'place_id': item.get('place_id'),
            'osm_type': item.get('osm_type'),
            'osm_id': item.get('osm_id'),
            'name': item.get('name'),
            'display_name': item.get('display_name'),
            'category': item.get('category'),
            'type': item.get('type'),
            'addresstype': item.get('addresstype'),
            'place_rank': item.get('place_rank'),
            'importance': item.get('importance'),
            'coordinates': {
                'latitude': float(item['lat']) if 'lat' in item else None,
                'longitude': float(item['lon']) if 'lon' in item else None,
            },
            'boundingbox_south_north_west_east': bbox,
            'administrative_hierarchy': item.get('address') or {},
            'multilingual_names': multilingual_names,
            'historical_and_alt_names': historical_alt_names,
            'namedetails_raw': nd,
        })

    return {
        'command': 'nominatim-place',
        'source': 'OpenStreetMap Nominatim Search v2',
        'query': args.place,
        'country_code': args.country_code or None,
        'count': len(results),
        'results': results,
    }


# ---------------------------------------------------------------------------
# 3. gnd-place (LIVE HTTP 200: lobid.org DNB GND Authority API)
# ---------------------------------------------------------------------------


def _parse_wkt_point(wkt: str) -> dict | None:
    m = re.search(r'Point\s*\(\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\)', wkt, re.I)
    if not m:
        return None
    # WKT Point order is (longitude latitude)
    return {'longitude': float(m.group(1)), 'latitude': float(m.group(2))}


def cmd_gnd_place(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 20))
    url = LOBID_GND_API + '?' + urllib_parse.urlencode({
        'q': args.place,
        'filter': 'type:PlaceOrGeographicName',
        'format': 'json',
        'size': limit,
    })
    resp = rate_limited_get_json(url)
    members = resp.get('member', []) if isinstance(resp, dict) else []

    results: list[dict] = []
    for m in members:
        coords = None
        geo = m.get('geo')
        if isinstance(geo, dict) and 'lat' in geo and 'lon' in geo:
            coords = {'latitude': float(geo['lat']), 'longitude': float(geo['lon'])}
        elif isinstance(m.get('hasGeometry'), list):
            for hg in m['hasGeometry']:
                for wkt in hg.get('asWKT', []):
                    coords = _parse_wkt_point(wkt)
                    if coords:
                        break
                if coords:
                    break

        broader = [
            {'id': b.get('id'), 'label': b.get('label')}
            for b in (m.get('broaderTermPartitive') or [])
            if isinstance(b, dict)
        ]
        area_codes = [
            {'id': a.get('id'), 'label': a.get('label')}
            for a in (m.get('geographicAreaCode') or [])
            if isinstance(a, dict)
        ]
        same_as = []
        for s in (m.get('sameAs') or []):
            if isinstance(s, dict) and s.get('id'):
                coll = (s.get('collection') or {}).get('abbr') or (s.get('collection') or {}).get('name')
                same_as.append({'id': s['id'], 'collection': coll})

        results.append({
            'gnd_id': m.get('gndIdentifier'),
            'gnd_uri': m.get('id'),
            'preferred_name': m.get('preferredName'),
            'variant_names': m.get('variantName') or [],
            'types': m.get('type') or [],
            'coordinates': coords,
            'broader_geographic_areas': broader,
            'geographic_area_codes': area_codes,
            'historical_notes': m.get('biographicalOrHistoricalInformation') or [],
            'same_as': same_as,
        })

    return {
        'command': 'gnd-place',
        'source': 'German National Library (DNB) GND via lobid.org',
        'query': args.place,
        'total_hits': resp.get('totalItems', len(results)) if isinstance(resp, dict) else len(results),
        'count': len(results),
        'results': results,
    }


# ---------------------------------------------------------------------------
# 4. border-shift-timeline (Deterministic: 20 Shifting Borderlands)
# ---------------------------------------------------------------------------

BORDERLANDS: list[dict] = [
    {
        'slug': 'galicia',
        'name': 'Galicia & Lodomeria (Galicja / Halychyna)',
        'modern_countries': ['Poland (Lesser Poland, Subcarpathia)', 'Ukraine (Lviv, Ivano-Frankivsk, Ternopil Oblasts)'],
        'key_cities_exonyms': [
            'Lemberg / Lwów / Lviv / לעמבערג',
            'Krakau / Kraków',
            'Przemyśl / Перемишль',
            'Tarnopol / Ternopil',
            'Stanislau / Stanisławów / Ivano-Frankivsk',
            'Brody',
            'Kolomea / Kołomyja / Kolomyia',
            'Drohobycz / Drohobych',
            'Rzeszów',
            'Tarnów',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1349,
                'end_year': 1772,
                'sovereign_entity': 'Kingdom of Poland / Polish-Lithuanian Commonwealth',
                'administrative_unit': 'Ruthenian, Bełz, Kraków & Sandomierz Voivodeships',
                'official_civil_language': 'Latin / Polish',
                'church_record_languages': ['Latin (Roman Catholic)', 'Church Slavonic / Polish (Greek Catholic)', 'Hebrew / Polish (Jewish kahal)'],
                'script_and_calendar': 'Latin script; Gregorian (RC, 1582+) vs Julian (GC/Orthodox, 10–13 days behind)',
                'archive_custodian': 'AGAD Warsaw, Polish State Archives (Kraków/Przemyśl), TsDIAL Lviv',
                'notes': 'Pre-partition parish registers; noble court acts (Acta Castrensia et Terrestria).',
            },
            {
                'start_year': 1772,
                'end_year': 1867,
                'sovereign_entity': 'Habsburg Monarchy / Austrian Empire',
                'administrative_unit': 'Kingdom of Galicia and Lodomeria (1786–1849 included Bukovina)',
                'official_civil_language': 'German / Latin',
                'church_record_languages': ['Latin (Catholic & civil-mandated parish forms 1784+)', 'German (Protestant & Jewish)', 'Latin/Church Slavonic (Greek Catholic)'],
                'script_and_calendar': 'Latin/Kurrentschrift; Gregorian civil, Julian for Eastern-rite feasts; Josephine house numbers (Hausnummer) introduced 1784',
                'archive_custodian': 'TsDIAL Lviv (East), Polish State Archives Kraków/Przemyśl/Rzeszów (West), AGAD Warsaw (Zabużański)',
                'notes': 'Emperor Joseph II made parish priests state vital registrars in 1784; no separate secular civil office existed.',
            },
            {
                'start_year': 1867,
                'end_year': 1918,
                'sovereign_entity': 'Austria-Hungary (Cisleithanian Austria)',
                'administrative_unit': 'Crownland of Galicia and Lodomeria (autonomous Polish administration from 1869)',
                'official_civil_language': 'Polish / German / Ukrainian (Ruthenian)',
                'church_record_languages': ['Latin / Polish (Roman Catholic)', 'Latin / Ukrainian / Church Slavonic (Greek Catholic)', 'Polish / German / Hebrew (Jewish standesamt-like metryki)'],
                'script_and_calendar': 'Latin & Cyrillic; Gregorian & Julian dual dates common in Greek Catholic books',
                'archive_custodian': 'AGAD Warsaw (Zabużański collection), TsDIAL Lviv, Polish State Archives, Gesher Galicia',
                'notes': 'Peak era of transatlantic emigration; US manifests commonly say "Austria" or "Galicia".',
            },
            {
                'start_year': 1918,
                'end_year': 1920,
                'sovereign_entity': 'West Ukrainian People\'s Republic / Polish-Ukrainian & Polish-Soviet Wars',
                'administrative_unit': 'Contested Eastern Galicia',
                'official_civil_language': 'Ukrainian / Polish',
                'church_record_languages': ['Latin', 'Polish', 'Ukrainian'],
                'script_and_calendar': 'Gregorian adopted by Ukraine 1918 (church Julian persisted)',
                'archive_custodian': 'TsDIAL Lviv, Polish military/civil archives',
                'notes': '1918–1920 combat gaps; check neighboring parishes and military casualty lists.',
            },
            {
                'start_year': 1921,
                'end_year': 1939,
                'sovereign_entity': 'Second Polish Republic',
                'administrative_unit': 'Kraków, Lwów, Stanisławów & Tarnopol Voivodeships',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Polish / Latin (RC)', 'Ukrainian / Latin (GC)', 'Polish (Jewish)'],
                'script_and_calendar': 'Latin script; Gregorian calendar',
                'archive_custodian': 'USC Warszawa-Śródmieście (Zabużańskie civil <100 yrs), TsDIAL Lviv, State Archives of Lviv/Ternopil/Ivano-Frankivsk Oblasts',
                'notes': 'Confessional registration remained legal civil status in former Austrian Poland until 1945.',
            },
            {
                'start_year': 1939,
                'end_year': 1945,
                'sovereign_entity': 'USSR (1939–1941, 1944+) / Nazi Germany Generalgouvernement (1941–1944)',
                'administrative_unit': 'Western Ukrainian SSR / Distrikt Galizien & Distrikt Krakau',
                'official_civil_language': 'Ukrainian / Russian (Soviet) or German (Nazi)',
                'church_record_languages': ['Ukrainian ZAGS (1939–41)', 'German / Polish / Ukrainian (1941–44)'],
                'script_and_calendar': 'Cyrillic (Soviet) / Latin & Fraktur (German)',
                'archive_custodian': 'Ukrainian Oblast Archives, Arolsen Archives, Yad Vashem, IPN Poland',
                'notes': '1939–41 & 1944–47 forced population transfers (Akcja Wisła, Soviet-Polish border exchange).',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Ukrainian SSR / Ukraine (East) & Polish People\'s Republic / Poland (West)',
                'administrative_unit': 'Lviv, Ivano-Frankivsk, Ternopil Oblasts (UA); Lesser Poland & Subcarpathian Voivodeships (PL)',
                'official_civil_language': 'Ukrainian / Russian (USSR) or Polish (Poland)',
                'church_record_languages': ['Secular ZAGS / RACS (UA)', 'Secular USC (PL) from 1946'],
                'script_and_calendar': 'Cyrillic (UA) / Latin (PL); Gregorian',
                'archive_custodian': 'DARS/State Archives of Lviv, Ternopil, Ivano-Frankivsk; Polish USC & AP; AGAD Warsaw',
                'notes': 'Check Polish repatriation files (PUR) for families expelled from Lviv/Tarnopol to Wrocław/Silesia in 1945–1947.',
            },
        ],
        'split_archive_warnings': [
            'East Galician vital books (>100 years) were split after 1945: hundreds of Roman Catholic & Jewish registers were evacuated to AGAD Warsaw (Zabużański collection), while Greek Catholic & remaining registers stayed in TsDIAL Lviv and Oblast Archives!',
            'Civil/parish registers <100 years old from East Galicia repatriated to Poland sit at USC Warszawa-Śródmieście (Archiwum Zabużańskie).',
            'West Galicia (Kraków, Tarnów, Rzeszów, western Przemyśl) sits in Polish State Archives (Szukaj w Archiwach / Geneteka).',
        ],
        'us_census_birthplace_decoder': [
            '"Austria" / "Aust-Galicia": Standard pre-1918 birthplace for Polish, Ukrainian, and Jewish Galicians.',
            '"Poland" / "Austrian Poland": Common after 1918 or when mother tongue was Polish.',
            '"Russia": Often reported erroneously by US clerks or post-1945 arrivals from Soviet-annexed East Galicia.',
            '"Ukraine" / "Ruthenia": Reported post-1991 or by ethnically conscious Ukrainian/Ruthenian immigrants.',
        ],
    },
    {
        'slug': 'alsace-lorraine',
        'name': 'Alsace-Lorraine (Elsass-Lothringen / Alsace-Moselle)',
        'modern_countries': ['France (Bas-Rhin, Haut-Rhin, Moselle)'],
        'key_cities_exonyms': [
            'Strasbourg / Straßburg',
            'Colmar / Kolmar',
            'Mulhouse / Mülhausen',
            'Metz',
            'Thionville / Diedenhofen',
            'Haguenau / Hagenau',
            'Sarreguemines / Saargemünd',
            'Sélestat / Schlettstadt',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1648,
                'end_year': 1792,
                'sovereign_entity': 'Kingdom of France (with HRE/Free City enclaves like Mulhouse until 1798)',
                'administrative_unit': 'Province d\'Alsace & Trois-Évêchés / Duchy of Lorraine (to France 1766)',
                'official_civil_language': 'French / German / Latin',
                'church_record_languages': ['Latin (Catholic)', 'German (Lutheran/Reformed)', 'French (Lorraine/Welsch valleys)'],
                'script_and_calendar': 'Gregorian (Protestants in Alsace adopted 1682–1700); Kurrent & French cursive',
                'archive_custodian': 'Archives d\'Alsace (Bas-Rhin Adeloch, Haut-Rhin), Archives départementales de la Moselle',
                'notes': 'Mulhouse was an independent Swiss-allied republic until 1798.',
            },
            {
                'start_year': 1792,
                'end_year': 1871,
                'sovereign_entity': 'France (First Republic, First Empire, Restoration, Second Empire)',
                'administrative_unit': 'Départements Bas-Rhin, Haut-Rhin, Moselle, Meurthe',
                'official_civil_language': 'French',
                'church_record_languages': ['Secular État Civil (20 Sep 1792+)', 'Parallel parish books'],
                'script_and_calendar': 'French Republican Calendar (An I–An XIV, 22 Sep 1792 – 31 Dec 1805)!',
                'archive_custodian': 'Archives d\'Alsace (Adeloch/Haut-Rhin) & Moselle online',
                'notes': 'Continuous French État Civil + Tables Décennales from 1792; 1808 Napoleonic Jewish name-adoption lists (Prises de noms)!',
            },
            {
                'start_year': 1871,
                'end_year': 1918,
                'sovereign_entity': 'German Empire (Deutsches Reich)',
                'administrative_unit': 'Reichsland Elsaß-Lothringen (Bezirke Unterelsaß, Oberelsaß, Lothringen)',
                'official_civil_language': 'German',
                'church_record_languages': ['Secular Standesamt / État Civil continued uninterrupted in German!'],
                'script_and_calendar': 'German Kurrentschrift on printed forms; Gregorian',
                'archive_custodian': 'Archives d\'Alsace (Bas-Rhin/Haut-Rhin) & Archives de la Moselle',
                'notes': 'Check 1871–1872 Optants lists for residents choosing French nationality and emigrating to France/Algeria/US.',
            },
            {
                'start_year': 1918,
                'end_year': 1940,
                'sovereign_entity': 'French Third Republic',
                'administrative_unit': 'Départements Bas-Rhin, Haut-Rhin, Moselle',
                'official_civil_language': 'French',
                'church_record_languages': ['Secular État Civil (French)'],
                'script_and_calendar': 'French cursive; Mentions Marginales added in margins',
                'archive_custodian': 'Local Mairies & Departmental Archives (75-yr privacy for births/marriages)',
                'notes': 'Territoire de Belfort remained French in 1871 (never part of Reichsland).',
            },
            {
                'start_year': 1940,
                'end_year': 1944,
                'sovereign_entity': 'Nazi Germany (de facto annexation)',
                'administrative_unit': 'CdZ-Gebiet Elsaß (Gau Baden-Elsaß) & CdZ-Gebiet Lothringen (Westmark)',
                'official_civil_language': 'German',
                'church_record_languages': ['German Standesamt (first names & surnames forcibly Germanized)'],
                'script_and_calendar': 'German; Gregorian',
                'archive_custodian': 'Local Mairies, French ONACVG / Caen (Malgré-nous forced conscripts), Arolsen',
                'notes': 'Many families evacuated to southwest France (Dordogne/Haute-Vienne) in 1939–1940.',
            },
            {
                'start_year': 1944,
                'end_year': 2026,
                'sovereign_entity': 'French Republic',
                'administrative_unit': 'Bas-Rhin (67), Haut-Rhin (68), Moselle (57)',
                'official_civil_language': 'French',
                'church_record_languages': ['Secular État Civil; INSEE death index 1970+'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Mairies, Departmental Archives, MatchID INSEE Death Index (1970+)',
                'notes': 'Alsace-Moselle retains local Concordat religious law (salaried clergy, distinct social registers).',
            },
        ],
        'split_archive_warnings': [
            'Even though sovereignty flipped 4 times between 1870 and 1945, the municipal État Civil / Standesamt series stayed locally in Alsace-Moselle—no mass loss to Berlin!',
            '1871–1872 Optants who declared French citizenship are indexed at the Archives Nationales (Paris) and published in the Bulletin des lois.',
            'Lorraine border split in 1871: old Meurthe was split into Meurthe-et-Moselle (stayed French) and Moselle (annexed to Germany).',
        ],
        'us_census_birthplace_decoder': [
            '"France" (1850–1870, or post-1918): Standard for pre-1871 or French-identifying Alsatians.',
            '"Germany" / "Alsace-Lorraine" (1880–1910): Imperial German era (1871–1918).',
            '"Prussia": Misleading US census shorthand used by clerks for German-speaking Alsatians.',
        ],
    },
    {
        'slug': 'silesia',
        'name': 'Silesia (Schlesien / Śląsk / Slezsko)',
        'modern_countries': ['Poland (Lower Silesia, Opole, Silesian Voivodeships)', 'Czechia (Moravian-Silesian Region)', 'Germany (Görlitz / Upper Lusatia)'],
        'key_cities_exonyms': [
            'Breslau / Wrocław',
            'Kattowitz / Katowice',
            'Gleiwitz / Gliwice',
            'Oppeln / Opole',
            'Liegnitz / Legnica',
            'Beuthen / Bytom',
            'Ratibor / Racibórz',
            'Teschen / Cieszyn / Český Těšín',
            'Troppau / Opava',
            'Görlitz / Zgorzelec',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1526,
                'end_year': 1742,
                'sovereign_entity': 'Habsburg Monarchy (Lands of the Bohemian Crown)',
                'administrative_unit': 'Duchies of Silesia (Lower & Upper Silesia)',
                'official_civil_language': 'German / Latin / Czech / Polish',
                'church_record_languages': ['Latin / German (Catholic)', 'German / Polish (Protestant)'],
                'script_and_calendar': 'Kurrent & Latin; Gregorian adopted 1584',
                'archive_custodian': 'Polish State Archives (Wrocław/Opole/Katowice), Zemský archiv v Opavě',
                'notes': 'Early church registers survive from late 1500s–1600s in major towns.',
            },
            {
                'start_year': 1742,
                'end_year': 1871,
                'sovereign_entity': 'Kingdom of Prussia (most) vs. Austrian Empire (Austrian Silesia: Troppau/Teschen)',
                'administrative_unit': 'Prussian Province of Silesia (Breslau, Liegnitz, Oppeln) / Austrian Duchy of Upper & Lower Silesia',
                'official_civil_language': 'German (Prussia & Austria)',
                'church_record_languages': ['German / Latin / Polish (church duplicates Kirchenbuchduplikate 1794+)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'AP Wrocław/Katowice/Opole, Standesamt I Berlin, Zemský archiv Opava, Matricula Online',
                'notes': 'Know which side of the 1742 border your town lay on: Prussian Silesia vs. Austrian Silesia!',
            },
            {
                'start_year': 1871,
                'end_year': 1918,
                'sovereign_entity': 'German Empire (Prussian Silesia) & Austria-Hungary (Austrian Silesia)',
                'administrative_unit': 'Province of Silesia (Prussia) / Austrian Silesia (Cisleithania)',
                'official_civil_language': 'German',
                'church_record_languages': ['Prussian Standesamt 1 Oct 1874+ (German)', 'Austrian Silesia Matriken only (Latin/German/Polish/Czech)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'AP Wrocław/Opole/Katowice, Standesamt I Berlin, Zemský archiv Opava',
                'notes': 'Prussian Upper Silesia had many bilingual Polish/German families; Austrian Silesia had no secular Standesamt.',
            },
            {
                'start_year': 1919,
                'end_year': 1939,
                'sovereign_entity': 'Germany (Lower/West Upper Silesia), Poland (Eastern Upper Silesia 1922+), Czechoslovakia (Czech Silesia + Hlučín)',
                'administrative_unit': 'Niederschlesien/Oberschlesien (DE), Silesian Voivodeship (PL), Moravian-Silesian Land (CS)',
                'official_civil_language': 'German (DE), Polish (PL), Czech/Polish (CS)',
                'church_record_languages': ['Standesamt / USC / Matriky'],
                'script_and_calendar': 'Latin / Kurrent; Gregorian',
                'archive_custodian': 'AP Katowice (Silesia), AP Wrocław, Zemský archiv Opava, Standesamt I Berlin',
                'notes': '1921 Upper Silesia Plebiscite split industrial Katowice/Chorzów to Poland while Beuthen/Gleiwitz/Oppeln stayed German until 1945.',
            },
            {
                'start_year': 1939,
                'end_year': 1945,
                'sovereign_entity': 'Nazi Germany',
                'administrative_unit': 'Gaue Niederschlesien, Oberschlesien & Sudetenland',
                'official_civil_language': 'German',
                'church_record_languages': ['German Standesamt'],
                'script_and_calendar': 'German; Gregorian',
                'archive_custodian': 'Standesamt I Berlin, Polish State Archives, Bundesarchiv',
                'notes': 'Severe 1945 Siege of Breslau losses, though duplicate Zweitregister & church copies survive widely.',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Poland (east of Oder-Neisse), Czechia (Czech Silesia), Germany (Görlitz west)',
                'administrative_unit': 'Lower Silesian, Opole, Silesian Voivodeships (PL); Moravian-Silesian (CZ); Saxony (DE)',
                'official_civil_language': 'Polish / Czech / German',
                'church_record_languages': ['USC (PL), Matriky/Obecní úřad (CZ), Standesamt (DE)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Polish State Archives (Wrocław/Opole/Katowice), Bundesarchiv Lastenausgleich & HOK Bayreuth, Standesamt I Berlin',
                'notes': 'Millions of German Silesians expelled 1945–1947 (check HOK Bayreuth); Polish Kresy expellees resettled into Lower Silesia.',
            },
        ],
        'split_archive_warnings': [
            'Do not assume Breslau/Silesian records burned in 1945: Polish State Archives (AP Wrocław, AP Katowice, AP Opole) hold thousands of surviving Standesamt & church books alongside Standesamt I in Berlin.',
            'Austrian Silesia (Troppau/Opava, Teschen/Cieszyn) is split between Zemský archiv v Opavě (Czechia) and AP Katowice / Cieszyn (Poland).',
            'Expelled German Silesians (1945+) are documented in Bayreuth at the Bundesarchiv Lastenausgleichsarchiv and Heimatortskarteien (HOK).',
        ],
        'us_census_birthplace_decoder': [
            '"Germany" / "Prussia" / "Silesia": Standard for Prussian Silesia (Breslau, Oppeln, Liegnitz).',
            '"Poland": Used for Upper Silesia (Kattowitz/Katowice) post-1922 or Polish-identifying families.',
            '"Austria" / "Czechoslovakia": Used for Austrian Silesia (Teschen, Troppau, Bielitz).',
        ],
    },
    {
        'slug': 'posen-wielkopolska',
        'name': 'Posen / Greater Poland (Provinz Posen / Wielkopolska)',
        'modern_countries': ['Poland (Greater Poland & Kuyavian-Pomeranian Voivodeships)'],
        'key_cities_exonyms': [
            'Posen / Poznań',
            'Bromberg / Bydgoszcz',
            'Gnesen / Gniezno',
            'Lissa / Leszno',
            'Hohensalza / Inowrocław',
            'Schneidemühl / Piła',
            'Ostrowo / Ostrów Wielkopolski',
            'Rawitsch / Rawicz',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1386,
                'end_year': 1793,
                'sovereign_entity': 'Kingdom of Poland / Polish-Lithuanian Commonwealth',
                'administrative_unit': 'Poznań & Kalisz Voivodeships (Noteze/Netze District taken by Prussia 1772)',
                'official_civil_language': 'Polish / Latin',
                'church_record_languages': ['Latin (Catholic)', 'German / Polish (Protestant)'],
                'script_and_calendar': 'Gregorian (1582+)',
                'archive_custodian': 'Archdiocesan Archive Poznań & Gniezno, AP Poznań, AP Bydgoszcz',
                'notes': 'Northern Netze District (Bromberg/Piła) annexed by Prussia earlier in First Partition (1772).',
            },
            {
                'start_year': 1793,
                'end_year': 1807,
                'sovereign_entity': 'Kingdom of Prussia',
                'administrative_unit': 'Province of South Prussia (Südpreußen)',
                'official_civil_language': 'German',
                'church_record_languages': ['Latin / German (with Prussian duplicate church registers 1794+)'],
                'script_and_calendar': 'Kurrentschrift & Latin; Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, GStA PK Berlin',
                'notes': '1793–1806 South Prussian land/hearth surveys (Prussian General Land Law).',
            },
            {
                'start_year': 1807,
                'end_year': 1815,
                'sovereign_entity': 'Duchy of Warsaw (Napoleonic client state)',
                'administrative_unit': 'Poznań & Bydgoszcz Departments',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Combined Napoleonic civil-parish acts in Polish (May 1808+)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, Geneteka, Poznan Project',
                'notes': 'Napoleonic Code introduced rich paragraph-style civil records naming ages, occupations, and parents!',
            },
            {
                'start_year': 1815,
                'end_year': 1871,
                'sovereign_entity': 'Kingdom of Prussia',
                'administrative_unit': 'Grand Duchy / Province of Posen (Regierungsbezirke Posen & Bromberg)',
                'official_civil_language': 'German (Polish auxiliary early on)',
                'church_record_languages': ['Latin/Polish (Catholic)', 'German (Protestant)', 'German civil Jewish registers (1833/1847+)'],
                'script_and_calendar': 'Kurrent & Latin; Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, Poznan Project (1800–1899 marriages), BaSIA',
                'notes': 'Catholic/Protestant court duplicates (Duplikate) survive extensively.',
            },
            {
                'start_year': 1871,
                'end_year': 1918,
                'sovereign_entity': 'German Empire',
                'administrative_unit': 'Province of Posen (Prussia)',
                'official_civil_language': 'German',
                'church_record_languages': ['Prussian Standesamt 1 Oct 1874+ (German Kurrentschrift)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, Standesamt I Berlin, EZAB Berlin',
                'notes': 'German settlement commission (Ansiedlungskommission) and massive Polish/German emigration to US Midwest (Chicago, Milwaukee, Detroit).',
            },
            {
                'start_year': 1919,
                'end_year': 1939,
                'sovereign_entity': 'Second Polish Republic (after Greater Poland Uprising 1918–1919)',
                'administrative_unit': 'Poznań Voivodeship',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Polish USC civil registry (continued Prussian-style secular model)'],
                'script_and_calendar': 'Latin; Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, local USC offices',
                'notes': 'Western strip (Schneidemühl/Piła, Meseritz) remained in Weimar Germany as Grenzmark Posen-Westpreußen.',
            },
            {
                'start_year': 1939,
                'end_year': 1945,
                'sovereign_entity': 'Nazi Germany',
                'administrative_unit': 'Reichsgau Wartheland',
                'official_civil_language': 'German',
                'church_record_languages': ['German Standesamt (separate Deutsche Volksliste / Polish registers)'],
                'script_and_calendar': 'German; Gregorian',
                'archive_custodian': 'AP Poznań, IPN, Arolsen, Bundesarchiv',
                'notes': 'Mass deportations of Poles to Generalgouvernement and Baltic Germans resettled into Wartheland (EWZ files!).',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Poland',
                'administrative_unit': 'Greater Poland (Wielkopolska) & Kuyavian-Pomeranian Voivodeships',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Secular USC (Polish)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'AP Poznań, AP Bydgoszcz, USC offices (100/80/80 privacy)',
                'notes': 'Exceptionally high survival rate of 19th-century Posen parish and Standesamt registers.',
            },
        ],
        'split_archive_warnings': [
            'Check Poznan Project (1800–1899 marriages) and BaSIA / Szukaj w Archiwach (AP Poznań, AP Bydgoszcz) first—most Posen records stayed in Poland!',
            'Protestant & civil gaps from Posen can surface in Evangelisches Zentralarchiv (EZAB) Berlin or Standesamt I in Berlin.',
            'Schneidemühl (Piła) and western border towns stayed in Germany 1919–1945 (Grenzmark Posen-Westpreußen).',
        ],
        'us_census_birthplace_decoder': [
            '"Germany" / "Prussia" / "German Poland": Most common on 1880–1910 US censuses for Polish immigrants from Posen.',
            '"Poland": Reported in 1920+ censuses (after Polish independence) or 1900–1910 when clerks allowed "Poland (Ger.)".',
            '"Posen": Occasionally written directly as country/province of birth.',
        ],
    },
    {
        'slug': 'east-prussia',
        'name': 'East Prussia (Ostpreußen / Prusy Wschodnie)',
        'modern_countries': ['Russia (Kaliningrad Oblast)', 'Poland (Warmian-Masurian Voivodeship)', 'Lithuania (Klaipėda Region)'],
        'key_cities_exonyms': [
            'Königsberg / Kaliningrad / Królewiec',
            'Allenstein / Olsztyn',
            'Tilsit / Sovetsk / Tilžė',
            'Memel / Klaipėda',
            'Insterburg / Chernyakhovsk',
            'Lyck / Ełk',
            'Elbing / Elbląg',
            'Gumbinnen / Gusev',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1525,
                'end_year': 1701,
                'sovereign_entity': 'Duchy of Prussia (Polish fief until 1657/1660; Brandenburg-Prussia personal union 1618+)',
                'administrative_unit': 'Ducal Prussia (Warmia/Ermland remained Polish Royal Prussia until 1772!)',
                'official_civil_language': 'German / Latin',
                'church_record_languages': ['German / Polish / Lithuanian (Lutheran)', 'Latin (Catholic Warmia)'],
                'script_and_calendar': 'Ducal Prussia adopted Gregorian 1612 (Warmia 1582)',
                'archive_custodian': 'GStA PK Berlin, EZAB Berlin, Archiwum Archidiecezji Warmińskiej (Olsztyn)',
                'notes': 'Warmia (Allenstein/Braunsberg) was a Catholic Prince-Bishopric inside Poland until 1772!',
            },
            {
                'start_year': 1701,
                'end_year': 1871,
                'sovereign_entity': 'Kingdom of Prussia',
                'administrative_unit': 'Province of East Prussia (Königsberg & Gumbinnen Regierungsbezirke; joined with West Prussia 1829–1878)',
                'official_civil_language': 'German',
                'church_record_languages': ['German (Lutheran)', 'Latin/Polish (Warmia Catholic)', 'German/Lithuanian (Memel)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'GStA PK Berlin, EZAB Berlin, AP Olsztyn, LVIA Vilnius',
                'notes': '1732 Salzburg Protestant exiles settled heavily in Prussian Lithuania (Gumbinnen/Insterburg).',
            },
            {
                'start_year': 1871,
                'end_year': 1918,
                'sovereign_entity': 'German Empire',
                'administrative_unit': 'Province of East Prussia (Königsberg, Gumbinnen, and Allenstein from 1905)',
                'official_civil_language': 'German',
                'church_record_languages': ['Prussian Standesamt 1 Oct 1874+ (German)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'Standesamt I Berlin, AP Olsztyn, EZAB Berlin, LVIA Vilnius (Memel)',
                'notes': 'Masurians in southern East Prussia spoke Polish dialects but were predominantly Lutheran.',
            },
            {
                'start_year': 1919,
                'end_year': 1939,
                'sovereign_entity': 'Weimar/Nazi Germany (exclave), Lithuania (Memel 1923+), Poland (Soldau/Działdowo)',
                'administrative_unit': 'Ostpreußen (DE), Klaipėda Autonomous Region (LT), Soldau (PL)',
                'official_civil_language': 'German (DE), Lithuanian/German (Memel), Polish (Soldau)',
                'church_record_languages': ['Standesamt (DE & Memel)', 'USC (Soldau)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Standesamt I Berlin, LVIA Vilnius, AP Olsztyn',
                'notes': '1920 Allenstein Plebiscite kept southern East Prussia in Germany; Memel detached 1920 (to Lithuania 1923, re-annexed by Germany Mar 1939).',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'USSR / Russia (North: Kaliningrad), Lithuania (Memel/Klaipėda), Poland (South: Warmia-Masuria)',
                'administrative_unit': 'Kaliningrad Oblast (RU), Klaipėda County (LT), Warmian-Masurian Voivodeship (PL)',
                'official_civil_language': 'Russian (RU), Lithuanian (LT), Polish (PL)',
                'church_record_languages': ['Secular ZAGS / CMB / USC'],
                'script_and_calendar': 'Cyrillic (RU) / Latin (LT, PL); Gregorian',
                'archive_custodian': 'Standesamt I Berlin, GStA PK Berlin, EZAB Berlin, AP Olsztyn, LVIA Vilnius, HOK Bayreuth',
                'notes': 'Virtually entire German population of Kaliningrad Oblast fled/expelled 1945–1948; surviving pre-1945 registers live in Berlin, Olsztyn, and Vilnius.',
            },
        ],
        'split_archive_warnings': [
            'Do NOT write to Kaliningrad expecting pre-1945 German Standesamt books—surviving Königsberg/Gumbinnen registers were evacuated to Berlin (Standesamt I, EZAB, GStA PK) or burned in 1945.',
            'Southern East Prussia (Allenstein, Lyck, Osterode, Marienwerder) has extensive surviving Standesamt registers in Polish State Archives (AP Olsztyn, AP Elbląg).',
            'Memel Territory (Klaipėda, Šilutė/Heydekrug) surviving church and civil books are in Lithuania (LVIA Vilnius / Klaipėda) as well as Berlin.',
        ],
        'us_census_birthplace_decoder': [
            '"Germany" / "Prussia" / "East Prussia": Standard pre-1945.',
            '"Lithuania": Common for Prussian Lithuanians from Memel, Tilsit, or Heydekrug.',
            '"Poland": Used for Masurians or post-1945 southern East Prussia.',
            '"Russia": Occasional confusion with Russian borderlands or post-1945 Kaliningrad.',
        ],
    },
    {
        'slug': 'west-prussia-pomerania',
        'name': 'West Prussia & Pomerania (Westpreußen & Pommern)',
        'modern_countries': ['Poland (Pomeranian, West Pomeranian, Kuyavian-Pomeranian)', 'Germany (Mecklenburg-Vorpommern)'],
        'key_cities_exonyms': [
            'Danzig / Gdańsk',
            'Stettin / Szczecin',
            'Köslin / Koszalin',
            'Stolp / Słupsk',
            'Graudenz / Grudziądz',
            'Marienwerder / Kwidzyn',
            'Thorn / Toruń',
            'Kolberg / Kołobrzeg',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1648,
                'end_year': 1772,
                'sovereign_entity': 'Kingdom of Poland (Royal/West Prussia) vs. Brandenburg-Prussia (Farther Pomerania) vs. Sweden (Swedish Pomerania)',
                'administrative_unit': 'Pomeranian/Malbork/Chełmno Voivodeships (PL); Hinterpommern (PRU); Vorpommern (SE)',
                'official_civil_language': 'Polish/Latin/German (West Prussia); German (Pomerania)',
                'church_record_languages': ['Latin / German / Polish'],
                'script_and_calendar': 'Gregorian in Poland (1582) & Brandenburg (1700); Swedish Pomerania 1700/1753',
                'archive_custodian': 'AP Gdańsk, AP Toruń, AP Szczecin, Landesarchiv Greifswald',
                'notes': 'Mennonite congregations in the Vistula Delta kept vital lists in German/Dutch.',
            },
            {
                'start_year': 1772,
                'end_year': 1871,
                'sovereign_entity': 'Kingdom of Prussia (Vorpommern ceded by Sweden 1815)',
                'administrative_unit': 'Provinces of West Prussia (Danzig, Marienwerder) & Pomerania (Stettin, Köslin, Stralsund)',
                'official_civil_language': 'German',
                'church_record_languages': ['German (Lutheran)', 'Latin/Polish (Kashubian/Polish Catholic)', 'German Mennonite'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'AP Gdańsk, AP Szczecin, AP Koszalin, AP Bydgoszcz, Landesarchiv Greifswald',
                'notes': 'Kirchenbuchduplikate (1794–1874) widely digitized for Pomerania.',
            },
            {
                'start_year': 1871,
                'end_year': 1918,
                'sovereign_entity': 'German Empire',
                'administrative_unit': 'Provinces of West Prussia & Pomerania',
                'official_civil_language': 'German',
                'church_record_languages': ['Prussian Standesamt 1 Oct 1874+ (German)'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'AP Gdańsk, AP Szczecin, AP Koszalin, Standesamt I Berlin, Pommerscher Greif',
                'notes': 'Massive emigration from Pomerania (Stettin/Köslin) to Wisconsin, Michigan, and Minnesota (1850s–1890s).',
            },
            {
                'start_year': 1919,
                'end_year': 1939,
                'sovereign_entity': 'Poland (Polish Corridor), Free City of Danzig (1920–39), Weimar/Nazi Germany (Pomerania & Westprussia)',
                'administrative_unit': 'Pomeranian Voivodeship (PL), Freie Stadt Danzig, Provinzen Pommern & Grenzmark',
                'official_civil_language': 'Polish (Corridor), German/Polish (Danzig), German (Pommern)',
                'church_record_languages': ['USC / Standesamt'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'AP Gdańsk, AP Toruń, AP Szczecin, Standesamt I Berlin',
                'notes': 'Danzig Police Registration cards (Meldekartei) survive heavily at AP Gdańsk!',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Poland (east of Oder-Neisse, incl. Stettin & Danzig) & Germany (Vorpommern)',
                'administrative_unit': 'Pomeranian & West Pomeranian Voivodeships (PL); Mecklenburg-Vorpommern (DE)',
                'official_civil_language': 'Polish / German',
                'church_record_languages': ['USC (PL) / Standesamt (DE)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Polish State Archives (Gdańsk/Szczecin/Koszalin/Toruń), Landesarchiv Greifswald, Standesamt I Berlin, HOK Bayreuth',
                'notes': 'Szczecin/Stettin lies just west of the Oder mouth yet went to Poland in 1945.',
            },
        ],
        'split_archive_warnings': [
            'Vorpommern (Stralsund, Greifswald, Rügen) stayed in Germany (Landesarchiv Greifswald), whereas Hinterpommern & Stettin went to Poland (AP Szczecin, AP Koszalin).',
            'AP Gdańsk holds extraordinary surviving Free City of Danzig Meldekartei (resident cards) and Standesamt books.',
            'Check Pommerscher Greif (pommerscher-greif.de) and PTG Pomeranian Genealogical Association (ptg.gda.pl) indexes.',
        ],
        'us_census_birthplace_decoder': [
            '"Germany" / "Prussia" / "Pomerania" / "Pommern": Classic 19th-century US Midwest census entries.',
            '"Poland": Used for Polish/Kashubian immigrants or post-1919 Corridor towns.',
            '"Danzig": Often recorded specifically during Free City era (1920–1939).',
        ],
    },
    {
        'slug': 'bukovina',
        'name': 'Bukovina (Bukowina / Bucovina / Буковина)',
        'modern_countries': ['Ukraine (Chernivtsi Oblast)', 'Romania (Suceava County)'],
        'key_cities_exonyms': [
            'Czernowitz / Chernivtsi / Cernăuți / Чернівці / טשערנאָוויץ',
            'Suceava / Suczawa',
            'Radautz / Rădăuți',
            'Sereth / Siret',
            'Storozynetz / Storozhynets',
            'Kimpolung / Câmpulung Moldovenesc',
            'Sadagora / Sadhora',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1359,
                'end_year': 1775,
                'sovereign_entity': 'Principality of Moldavia (Ottoman vassal)',
                'administrative_unit': 'Upper Country (Țara de Sus) of Moldavia',
                'official_civil_language': 'Romanian (Cyrillic) / Church Slavonic',
                'church_record_languages': ['Romanian / Slavonic (Orthodox, sparse pre-1775)'],
                'script_and_calendar': 'Old Romanian Cyrillic; Julian calendar',
                'archive_custodian': 'Romanian National Archives (Suceava/Iași), DACO Chernivtsi',
                'notes': 'Systematic parish registration begins with Austrian annexation in 1775.',
            },
            {
                'start_year': 1775,
                'end_year': 1849,
                'sovereign_entity': 'Habsburg Monarchy / Austrian Empire',
                'administrative_unit': 'Austrian Military District (1775–1786), then Bukovina Circle of Galicia (1786–1849)',
                'official_civil_language': 'German / Latin',
                'church_record_languages': ['German/Latin/Romanian/Church Slavonic Matriken (1784+ state format)'],
                'script_and_calendar': 'Kurrent & Cyrillic; Gregorian civil vs Julian Orthodox',
                'archive_custodian': 'State Archive of Chernivtsi Oblast (DACO), ANR Suceava',
                'notes': 'Heavy Habsburg colonization of Bukovina Germans, Poles, Lipovans, Hungarians, and Ashkenazi Jews.',
            },
            {
                'start_year': 1849,
                'end_year': 1918,
                'sovereign_entity': 'Austrian Empire / Austria-Hungary (Cisleithania)',
                'administrative_unit': 'Duchy of Bukovina (Herzogtum Bukowina)',
                'official_civil_language': 'German (with Romanian & Ukrainian)',
                'church_record_languages': ['German (Protestant/Jewish)', 'Latin/Polish (RC)', 'Romanian/Ukrainian (Orthodox/GC)'],
                'script_and_calendar': 'Latin, Kurrent, Cyrillic, Hebrew; Gregorian & Julian dual dates',
                'archive_custodian': 'DACO Chernivtsi, ANR Suceava, FamilySearch, Czernowitz.ehpes.com',
                'notes': 'Czernowitz University & vibrant German-Jewish-Romanian-Ukrainian records.',
            },
            {
                'start_year': 1918,
                'end_year': 1940,
                'sovereign_entity': 'Kingdom of Romania',
                'administrative_unit': 'Cernăuți, Storojineț, Rădăuți, Suceava, Câmpulung Counties',
                'official_civil_language': 'Romanian',
                'church_record_languages': ['Secular Romanian Starea Civilă'],
                'script_and_calendar': 'Romanian adopted Gregorian calendar in 1919',
                'archive_custodian': 'DACO Chernivtsi (North), ANR Suceava (South)',
                'notes': 'Jewish/German/Ukrainian names frequently Romanianized in interwar records.',
            },
            {
                'start_year': 1940,
                'end_year': 1944,
                'sovereign_entity': 'USSR (North 1940–41, 1944+) / Kingdom of Romania (South; North re-occupied 1941–44)',
                'administrative_unit': 'Chernivtsi Oblast (USSR) / Governorate of Bukovina (RO)',
                'official_civil_language': 'Russian/Ukrainian (USSR) or Romanian (RO)',
                'church_record_languages': ['ZAGS (USSR) / Starea Civilă (RO)'],
                'script_and_calendar': 'Cyrillic (USSR) / Latin (RO)',
                'archive_custodian': 'DACO Chernivtsi, Yad Vashem, Arolsen, Bundesarchiv EWZ (1940 Umsiedlung)',
                'notes': '1940 Heim ins Reich resettlement of ~96,000 Bukovina Germans (EWZ files!); 1941–44 Transnistria deportations of Jews.',
            },
            {
                'start_year': 1944,
                'end_year': 2026,
                'sovereign_entity': 'Ukraine (North, USSR 1944–91) & Romania (South)',
                'administrative_unit': 'Chernivtsi Oblast (UA) & Suceava County (RO)',
                'official_civil_language': 'Ukrainian / Russian (UA) & Romanian (RO)',
                'church_record_languages': ['ZAGS/RACS (UA) & Starea Civilă (RO)'],
                'script_and_calendar': 'Cyrillic (UA) & Latin (RO)',
                'archive_custodian': 'DACO Chernivtsi & ANR Suceava',
                'notes': 'Northern vs Southern Bukovina border drawn in 1940/1944 cuts right across historical districts.',
            },
        ],
        'split_archive_warnings': [
            'Czernowitz (Chernivtsi) and Northern Bukovina historical Matriken & Romanian interwar registers are housed at DACO Chernivtsi (Ukraine), NOT Bucharest.',
            'Southern Bukovina (Suceava, Rădăuți, Siret, Câmpulung) is in ANR Suceava (Romania).',
            'Ethnic German families evacuated in 1940 generated detailed 4-generation EWZ Sippenfragebogen pedigrees (NARA/Bundesarchiv Berlin).',
        ],
        'us_census_birthplace_decoder': [
            '"Austria" / "Bukovina": Standard pre-1918 Austrian crownland reporting.',
            '"Romania": Standard post-1918 reporting.',
            '"Russia" / "Ukraine": Post-1944 Soviet annexation or ethnic-Ukrainian identification.',
        ],
    },
    {
        'slug': 'transylvania',
        'name': 'Transylvania (Siebenbürgen / Erdély / Ardeal / Transilvania)',
        'modern_countries': ['Romania (Alba, Bistrița-Năsăud, Brașov, Cluj, Covasna, Harghita, Hunedoara, Mureș, Sălaj, Sibiu)'],
        'key_cities_exonyms': [
            'Klausenburg / Kolozsvár / Cluj-Napoca',
            'Kronstadt / Brassó / Brașov',
            'Hermannstadt / Nagyszeben / Sibiu',
            'Neumarkt / Marosvásárhely / Târgu Mureș',
            'Bistritz / Beszterce / Bistrița',
            'Schäßburg / Segesvár / Sighișoara',
            'Karlsburg / Gyulafehérvár / Alba Iulia',
            'Großwardein / Nagyvárad / Oradea (Partium)',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1541,
                'end_year': 1699,
                'sovereign_entity': 'Principality of Transylvania (semi-independent Ottoman tributary)',
                'administrative_unit': 'Three Nations: Hungarian Counties, Székely Seats, Saxon Royal Land (Königsboden)',
                'official_civil_language': 'Latin / Hungarian / German',
                'church_record_languages': ['German (Saxon Lutheran, some from 1540s–1600s)', 'Hungarian/Latin (Reformed/Catholic/Unitarian)'],
                'script_and_calendar': 'Gregorian adopted 1590 (Catholic/Hungarian); Orthodox remained Julian',
                'archive_custodian': 'Zentralarchiv der Evang. Kirche Sibiu, Romanian County Archives (ANR)',
                'notes': 'Early Saxon Lutheran parish books are among the oldest in Eastern Europe.',
            },
            {
                'start_year': 1699,
                'end_year': 1867,
                'sovereign_entity': 'Habsburg Monarchy / Austrian Empire',
                'administrative_unit': 'Principality / Grand Principality of Transylvania (distinct from Kingdom of Hungary until 1867)',
                'official_civil_language': 'Latin / German / Hungarian',
                'church_record_languages': ['Latin/Hungarian (RC/GC)', 'German (Saxon Lutheran)', 'Hungarian (Reformed/Unitarian)', 'Romanian Cyrillic (Orthodox)'],
                'script_and_calendar': 'Latin, Kurrent, Cyrillic; Gregorian & Julian',
                'archive_custodian': 'Romanian County Archives (Cluj, Sibiu, Brașov, Mureș, Alba, Bistrița), Sibiu Saxon Archive',
                'notes': 'Partium counties (Bihor/Oradea, Satu Mare, Maramureș) were integrated earlier with Hungary.',
            },
            {
                'start_year': 1867,
                'end_year': 1918,
                'sovereign_entity': 'Austria-Hungary (Kingdom of Hungary / Transleithania)',
                'administrative_unit': 'Hungarian Counties (Kolozs, Brassó, Szeben, Maros-Torda, etc.)',
                'official_civil_language': 'Hungarian',
                'church_record_languages': ['Church registers until 30 Sep 1895', 'MANDATORY Hungarian State Civil Registry (Állami Anyakönyv) from 1 Oct 1895!'],
                'script_and_calendar': 'Latin script (Hungarian); Gregorian',
                'archive_custodian': 'Romanian County Archives (ANR) & Local Town Halls; MNL Budapest (statistical/census summaries)',
                'notes': 'Names of Romanians and Germans were often Magyarized in 1895–1918 state civil books.',
            },
            {
                'start_year': 1918,
                'end_year': 1940,
                'sovereign_entity': 'Kingdom of Romania',
                'administrative_unit': 'Romanian Județe (Cluj, Brașov, Sibiu, Mureș, etc.)',
                'official_civil_language': 'Romanian',
                'church_record_languages': ['Romanian Starea Civilă'],
                'script_and_calendar': 'Gregorian (Romania unified calendar 1919)',
                'archive_custodian': 'Romanian County Archives (ANR, 100-year closure for civil books)',
                'notes': 'Place names and personal names shifted to Romanian orthography.',
            },
            {
                'start_year': 1940,
                'end_year': 1944,
                'sovereign_entity': 'Split: Northern Transylvania (Hungary) vs. Southern Transylvania (Romania)',
                'administrative_unit': 'Second Vienna Award partition (Aug 1940)',
                'official_civil_language': 'Hungarian (North: Cluj/Oradea/Târgu Mureș) & Romanian (South: Sibiu/Brașov/Alba)',
                'church_record_languages': ['Hungarian civil (North)', 'Romanian civil (South)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Romanian County Archives, Yad Vashem / MNL (1944 Northern Transylvania Jewish deportations)',
                'notes': '1944 Holocaust deportations struck Northern Transylvania under Hungarian-German control.',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Romania',
                'administrative_unit': 'Transylvanian Counties (Județe)',
                'official_civil_language': 'Romanian (with Hungarian/German minority rights)',
                'church_record_languages': ['Secular Starea Civilă'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'ANR County Directions (100-yr lock) & local Primăria (Starea Civilă)',
                'notes': 'Most Transylvanian Saxons emigrated to West Germany 1970s–1990s.',
            },
        ],
        'split_archive_warnings': [
            '1895–1918 civil records are in Hungarian inside Romanian County Archives (ANR), NOT in Budapest—search by both Hungarian (Kolozsvár) and Romanian (Cluj) names.',
            'Transylvanian Saxon Lutheran parish books are centralized in the Zentralarchiv der Evangelischen Kirche A.B. in Sibiu (Hermannstadt).',
            'Romania enforces a strict 100-year closure on civil registers at ANR; records <100 years remain at the local Primăria.',
        ],
        'us_census_birthplace_decoder': [
            '"Hungary" / "Austria-Hungary": Standard for pre-1918 emigrants (Romanians, Hungarians, Saxons, Jews).',
            '"Romania": Standard post-1918 or later census self-reporting.',
            '"Austria" / "Transylvania": Common enumerator fallback for Austrian-era Transylvania.',
        ],
    },
    {
        'slug': 'upper-hungary-slovakia',
        'name': 'Upper Hungary / Slovakia (Felvidék / Oberungarn / Slovensko)',
        'modern_countries': ['Slovakia (Slovak Republic)'],
        'key_cities_exonyms': [
            'Pressburg / Pozsony / Bratislava',
            'Kaschau / Kassa / Košice',
            'Neusohl / Besztercebánya / Banská Bystrica',
            'Eperjes / Prešov',
            'Tyrnau / Nagyszombat / Trnava',
            'Sillein / Zsolna / Žilina',
            'Neutra / Nyitra / Nitra',
            'Leutschau / Lőcse / Levoča',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1000,
                'end_year': 1918,
                'sovereign_entity': 'Kingdom of Hungary (Habsburg from 1526; Austria-Hungary 1867–1918)',
                'administrative_unit': 'Hungarian Counties (Pozsony, Nyitra, Trencsén, Sáros, Zemplén, Szepes, Abaúj-Torna, etc.)',
                'official_civil_language': 'Latin (until 1844) -> Hungarian (1844–49, 1867–1918) / German (1849–60)',
                'church_record_languages': ['Latin (RC & GC)', 'Slovak/German/Hungarian (Lutheran)', 'Hungarian/German (Jewish)', 'MANDATORY Hungarian State Civil Registry 1 Oct 1895+'],
                'script_and_calendar': 'Gregorian (adopted 1587 in Royal Hungary)',
                'archive_custodian': 'Slovak Regional State Archives (Štátny archív Bratislava, Bytča, Košice, Levoča, Nitra, Prešov, Banská Bystrica); FamilySearch microfilms!',
                'notes': 'Church books pre-1895 + civil books 1895–1906 are extensively digitized on FamilySearch.',
            },
            {
                'start_year': 1918,
                'end_year': 1938,
                'sovereign_entity': 'First Czechoslovak Republic',
                'administrative_unit': 'Slovak Land (Slovenská krajina)',
                'official_civil_language': 'Slovak (Czech)',
                'church_record_languages': ['Czechoslovak State Civil Registry (continued 1895 Hungarian municipal format in Slovak)'],
                'script_and_calendar': 'Latin; Gregorian',
                'archive_custodian': 'Štátny archív (1930 & 1921 censuses online at Slovakiana / SNA Bratislava!); local Matričný úrad',
                'notes': '1921 and 1930 Czechoslovak census sheets give exact birthplaces, occupations, and household lists.',
            },
            {
                'start_year': 1938,
                'end_year': 1945,
                'sovereign_entity': 'First Slovak Republic (Axis client) + Southern Strip annexed by Hungary (First Vienna Award Nov 1938)',
                'administrative_unit': 'Slovakia (Bratislava/Prešov) vs. Hungary (Košice/Kassa, Komárno, Nové Zámky, Rimavská Sobota)',
                'official_civil_language': 'Slovak / Hungarian (ceded southern zone)',
                'church_record_languages': ['Slovak Matrika / Hungarian Állami Anyakönyv'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Slovak National Archives, local Matričný úrad, Yad Vashem / USHMM',
                'notes': '1942 & 1944 deportations of Slovak Jews; 1945–48 Carpathian German expulsions & Czechoslovak-Hungarian population exchange.',
            },
            {
                'start_year': 1945,
                'end_year': 1992,
                'sovereign_entity': 'Czechoslovakia',
                'administrative_unit': 'Slovak Socialist Republic / Slovakia',
                'official_civil_language': 'Slovak',
                'church_record_languages': ['State civil Matrika (sole legal registry from 1950)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Local Matričný úrad (100-yr privacy) & Štátny archív',
                'notes': 'Carpathian Germans (Zipser / Hauerland) expelled 1945–46 (HOK/Lastenausgleich in Bayreuth).',
            },
            {
                'start_year': 1993,
                'end_year': 2026,
                'sovereign_entity': 'Slovak Republic',
                'administrative_unit': '8 Regions (Kraje)',
                'official_civil_language': 'Slovak',
                'church_record_languages': ['Civil Matrika'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Ministry of Interior Regional State Archives & local Matričný úrad',
                'notes': 'Always identify the pre-1918 Hungarian county (megye/župa) when searching older indexes.',
            },
        ],
        'split_archive_warnings': [
            'Do NOT look in Hungary for Slovak parish or 1895–1918 civil books: almost all stayed locally in Slovakia and sit in the 7 regional Štátny archív repositories (and FamilySearch).',
            'Zemplén, Abaúj-Torna, Ung, and Sáros counties straddled modern Slovakia, Hungary, and Ukraine—check exact village county seat.',
            '1921 & 1930 Czechoslovak censuses are extraordinary free-to-access finding aids for linking 20th-century families.',
        ],
        'us_census_birthplace_decoder': [
            '"Hungary" / "Austria-Hungary": Standard for pre-1918 Slovak, Rusyn, German, and Hungarian immigrants.',
            '"Czechoslovakia" / "Slovakia": Standard post-1918.',
            '"Slavonia" / "Austria": Frequent US enumerator errors for "Slovak / Slovakia".',
        ],
    },
    {
        'slug': 'banat-vojvodina',
        'name': 'Banat, Bačka & Vojvodina (Banat / Bánság / Војводина)',
        'modern_countries': ['Serbia (AP Vojvodina)', 'Romania (Timiș, Caraș-Severin, Arad)', 'Hungary (Csongrád-Csanád)'],
        'key_cities_exonyms': [
            'Temeswar / Temesvár / Timișoara',
            'Neusatz / Újvidék / Novi Sad',
            'Maria-Theresiopel / Szabadka / Subotica',
            'Großbetschkerek / Nagybecskerek / Zrenjanin',
            'Werschetz / Versec / Vršac',
            'Pantschowa / Pancsova / Pančevo',
            'Lugosch / Lugos / Lugoj',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1552,
                'end_year': 1718,
                'sovereign_entity': 'Ottoman Empire',
                'administrative_unit': 'Temeşvar Eyalet & Sanjak of Segedin',
                'official_civil_language': 'Ottoman Turkish',
                'church_record_languages': ['Sparse Orthodox / Ottoman tax defters'],
                'script_and_calendar': 'Arabic script / Hijri',
                'archive_custodian': 'Ottoman Archives (BOA Istanbul)',
                'notes': 'Modern genealogical registers begin after Habsburg reconquest in 1718.',
            },
            {
                'start_year': 1718,
                'end_year': 1778,
                'sovereign_entity': 'Habsburg Monarchy',
                'administrative_unit': 'Banat of Temeswar (Imperial Crownland) & Habsburg Military Frontier (Banater Militärgrenze)',
                'official_civil_language': 'German / Latin',
                'church_record_languages': ['Latin (Catholic — Danube Swabian colonists from SW Germany!)'],
                'script_and_calendar': 'Latin / Kurrent; Gregorian',
                'archive_custodian': 'Romanian Archives (Timișoara), Vojvodina Archives (Novi Sad, Zrenjanin), Austrian Kriegsarchiv (Vienna)',
                'notes': 'Vienna Hofkammer colonization lists (Ansiedlungslisten) trace Danube Swabians back to Alsace, Lorraine, Palatinate, and Swabia!',
            },
            {
                'start_year': 1778,
                'end_year': 1867,
                'sovereign_entity': 'Kingdom of Hungary (except 1849–1860 Austrian Voivodeship of Serbia & Banat of Temeschwar)',
                'administrative_unit': 'Torontál, Temes, Krassó-Szörény, Bács-Bodrog Counties + Military Frontier (dissolved 1872–73)',
                'official_civil_language': 'Latin / German / Hungarian',
                'church_record_languages': ['Latin (RC)', 'German (Lutheran)', 'Serbian/Romanian (Orthodox)', 'Hungarian (Reformed)'],
                'script_and_calendar': 'Latin, Kurrent, Cyrillic; Gregorian & Julian',
                'archive_custodian': 'Historical Archives of Vojvodina (Subotica/Novi Sad/Zrenjanin/Pančevo), ANR Timișoara',
                'notes': 'Check Austrian Kriegsarchiv Vienna for families living inside the Military Frontier (e.g., Pančevo, Bela Crkva) before 1873.',
            },
            {
                'start_year': 1867,
                'end_year': 1918,
                'sovereign_entity': 'Austria-Hungary (Kingdom of Hungary)',
                'administrative_unit': 'Bács-Bodrog, Torontál, Temes, Krassó-Szörény Counties',
                'official_civil_language': 'Hungarian',
                'church_record_languages': ['Church books to Sep 1895', 'MANDATORY Hungarian State Civil Registry 1 Oct 1895+'],
                'script_and_calendar': 'Gregorian civil',
                'archive_custodian': 'Serbian Municipal/Vojvodina Archives & Romanian ANR Timișoara',
                'notes': 'Heaviest wave of Danube Swabian, Serbian, Hungarian, and Romanian migration to Ohio, Pennsylvania, Illinois, and St. Louis.',
            },
            {
                'start_year': 1918,
                'end_year': 1944,
                'sovereign_entity': 'Tri-partition (1920 Trianon): Kingdom of Yugoslavia (West Banat & Bačka), Romania (East Banat), Hungary (Szeged tip)',
                'administrative_unit': 'Danube Banovina (YU), Timiș-Torontal/Caraș (RO); 1941–44 Bačka annexed by Hungary, Serbian Banat under German rule',
                'official_civil_language': 'Serbo-Croatian (YU), Romanian (RO), Hungarian (1941–44 Bačka)',
                'church_record_languages': ['Civil / Parish registers'],
                'script_and_calendar': 'Cyrillic & Latin (YU); Latin (RO/HU); Gregorian adopted in Yugoslavia 1919',
                'archive_custodian': 'Archives of Vojvodina, ANR Timișoara, Donauschwaben Heimatortsbücher (AKdFF)',
                'notes': '1944–1948 internment and expulsion of Yugoslav Danube Swabians.',
            },
            {
                'start_year': 1945,
                'end_year': 2026,
                'sovereign_entity': 'Serbia (ex-Yugoslavia), Romania, Hungary',
                'administrative_unit': 'AP Vojvodina (RS), Western Romania (RO), Csongrád-Csanád (HU)',
                'official_civil_language': 'Serbian / Romanian / Hungarian',
                'church_record_languages': ['Secular state civil registries'],
                'script_and_calendar': 'Cyrillic & Latin (RS)',
                'archive_custodian': 'Vojvodina Archives (Novi Sad, Subotica, Zrenjanin), ANR Timișoara, AKdFF Stuttgart/Sindelfingen',
                'notes': 'AKdFF (Arbeitskreis donauschwäbischer Familienforscher) published hundreds of Banat/Batschka Ortsfamilienbücher!',
            },
        ],
        'split_archive_warnings': [
            '1920 Trianon split historic Torontál and Bács-Bodrog counties across THREE countries (Serbia, Romania, Hungary)—check which modern country holds the village today!',
            'Pre-1873 Military Frontier towns (Pančevo, Titel, Bela Crkva) have military-parish records in Vienna (Kriegsarchiv) as well as Serbia.',
            'Danube Swabian Ortssippenbücher (AKdFF) reconstruct hundreds of Banat & Bačka villages from microfilmed records.',
        ],
        'us_census_birthplace_decoder': [
            '"Hungary" / "Austria-Hungary" / "Austria": Standard pre-1918 for Banat Germans, Serbs, Hungarians, and Romanians.',
            '"Yugoslavia" / "Serbia": Post-1918 for Vojvodina / Western Banat / Bačka.',
            '"Romania": Post-1918 for Eastern Banat (Timișoara, Arad, Lugoj).',
        ],
    },
    {
        'slug': 'subcarpathian-rus',
        'name': 'Subcarpathian Rus / Carpathian Ruthenia (Kárpátalja / Закарпаття)',
        'modern_countries': ['Ukraine (Zakarpattia Oblast)'],
        'key_cities_exonyms': [
            'Ungvár / Užhorod / Uzhhorod / אונגוואר',
            'Munkács / Mukačevo / Mukachevo / מונקאטש',
            'Beregszász / Berehovo / Berehove',
            'Huszt / Chust / Khust',
            'Nagyszőlős / Vynohradiv',
            'Rahó / Rakhiv',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1000,
                'end_year': 1918,
                'sovereign_entity': 'Kingdom of Hungary (Austria-Hungary 1867–1918)',
                'administrative_unit': 'Ung, Bereg, Ugocsa, and northern Máramaros Counties',
                'official_civil_language': 'Latin (pre-1844) / Hungarian',
                'church_record_languages': ['Latin / Hungarian / Church Slavonic (Greek Catholic)', 'Hungarian / Hebrew (Jewish)', 'Hungarian State Civil Registry 1 Oct 1895+'],
                'script_and_calendar': 'Latin, Cyrillic, Hebrew; Gregorian civil',
                'archive_custodian': 'State Archive of Zakarpattia Oblast (DAZO — Berehove & Uzhhorod branches), FamilySearch',
                'notes': 'Peak Rusyn, Jewish, and Hungarian emigration to Pennsylvania coal/steel towns (1880s–1914).',
            },
            {
                'start_year': 1919,
                'end_year': 1938,
                'sovereign_entity': 'First Czechoslovak Republic',
                'administrative_unit': 'Subcarpathian Rus (Podkarpatská Rus)',
                'official_civil_language': 'Czech / Slovak / Rusyn-Ukrainian',
                'church_record_languages': ['Czechoslovak civil registry (Hungarian-style books continued in Czech/Ruthenian)'],
                'script_and_calendar': 'Latin & Cyrillic; Gregorian',
                'archive_custodian': 'DAZO Berehove/Uzhhorod (1921 & 1930 Czechoslovak censuses!)',
                'notes': '1921 and 1930 Czechoslovak censuses survive heavily in DAZO.',
            },
            {
                'start_year': 1938,
                'end_year': 1944,
                'sovereign_entity': 'Kingdom of Hungary (southern strip Nov 1938; full annexation Mar 1939 after brief Carpatho-Ukraine)',
                'administrative_unit': 'Kárpátalja Governorate',
                'official_civil_language': 'Hungarian',
                'church_record_languages': ['Hungarian civil registry'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'DAZO, MNL Budapest, Yad Vashem, Arolsen',
                'notes': 'Spring 1944 deportation of >100,000 Subcarpathian Jews to Auschwitz-Birkenau.',
            },
            {
                'start_year': 1944,
                'end_year': 1991,
                'sovereign_entity': 'USSR (Ukrainian SSR — formally ceded by Czechoslovakia June 1945)',
                'administrative_unit': 'Zakarpattia Oblast',
                'official_civil_language': 'Ukrainian / Russian',
                'church_record_languages': ['Soviet ZAGS'],
                'script_and_calendar': 'Cyrillic; Gregorian',
                'archive_custodian': 'DAZO Uzhhorod & Berehove',
                'notes': 'Greek Catholic Church outlawed 1949–1989 (clandestine or Orthodox records).',
            },
            {
                'start_year': 1991,
                'end_year': 2026,
                'sovereign_entity': 'Ukraine',
                'administrative_unit': 'Zakarpattia Oblast',
                'official_civil_language': 'Ukrainian',
                'church_record_languages': ['Ukrainian civil RACS'],
                'script_and_calendar': 'Cyrillic; Gregorian',
                'archive_custodian': 'DAZO (Berehove holds most pre-1945 vital books; Uzhhorod holds censuses/admin)',
                'notes': 'Remember southern Máramaros across the Tisza (Sighetu Marmației) stayed in Romania, while northern Máramaros (Khust/Rakhiv) went to Ukraine!',
            },
        ],
        'split_archive_warnings': [
            'Old Hungarian county records (Ung, Bereg, Ugocsa, Máramaros) are split: most villages are in DAZO Berehove/Uzhhorod (Ukraine), but border towns lie in Slovakia (Sobrance/Kráľovský Chlmec), Hungary (Vásárosnamény), and Romania (Sighet)!',
            'Never confuse Carpathian Rusyns ("Ruthenia") with Galicia: Subcarpathian Rus belonged to the Hungarian half of Austria-Hungary (1895 civil registration!), whereas Galicia belonged to the Austrian half.',
        ],
        'us_census_birthplace_decoder': [
            '"Hungary" / "Austria-Hungary": Standard pre-1918 birthplace.',
            '"Czechoslovakia" / "Ruthenia" / "Carpatho-Russia": Standard 1920–1940 census labels.',
            '"Russia" / "Ukraine": Common post-1945 USSR era or US clerk confusion.',
        ],
    },
    {
        'slug': 'congress-poland',
        'name': 'Congress Poland / Russian Poland (Królestwo Polskie / Privislinsky Kray)',
        'modern_countries': ['Poland (Central & Eastern Voivodeships)', 'Lithuania (southern Suwałki/Seinai fringe)'],
        'key_cities_exonyms': [
            'Warsaw / Warszawa / Варшава',
            'Łódź / Lodz / Лодзь',
            'Lublin / Люблин',
            'Kielce',
            'Radom',
            'Suwałki / Сувалки',
            'Płock',
            'Kalisz',
            'Częstochowa',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1795,
                'end_year': 1807,
                'sovereign_entity': 'Prussia (New East Prussia/South Prussia) & Austria (West Galicia)',
                'administrative_unit': 'Third Partition territories',
                'official_civil_language': 'German / Latin',
                'church_record_languages': ['Latin / Polish / German'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'AGAD Warsaw, Polish State Archives',
                'notes': 'Short interim partition before Napoleon created the Duchy of Warsaw.',
            },
            {
                'start_year': 1807,
                'end_year': 1815,
                'sovereign_entity': 'Duchy of Warsaw',
                'administrative_unit': 'Warsaw, Kalisz, Płock, Lublin, Radom, Kraków, Łomża Departments',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Napoleonic Code combined parish-civil acts in Polish (1 May 1808+)'],
                'script_and_calendar': 'Latin script; Gregorian',
                'archive_custodian': 'Polish State Archives (Szukaj w Archiwach / Geneteka / JRI-Poland)',
                'notes': 'Catholic priests initially acted as civil registrars for ALL confessions until 1826 when Jewish/Protestant books separated.',
            },
            {
                'start_year': 1815,
                'end_year': 1867,
                'sovereign_entity': 'Russian Empire (Autonomous Congress Kingdom of Poland)',
                'administrative_unit': '8 Voivodeships / Governorates (Warsaw, Lublin, Płock, Kalisz, Radom, Augustów, etc.)',
                'official_civil_language': 'Polish',
                'church_record_languages': ['Polish Napoleonic-format parish-civil acts (Catholic, Protestant, Jewish 1826+)'],
                'script_and_calendar': 'Latin script; Gregorian',
                'archive_custodian': 'Polish State Archives, Geneteka, JRI-Poland',
                'notes': 'Exceptionally detailed paragraph-format vital records in Polish.',
            },
            {
                'start_year': 1868,
                'end_year': 1915,
                'sovereign_entity': 'Russian Empire (Privislinsky Kray — Russification era)',
                'administrative_unit': '10 Governorates (Warsaw, Łódź/Piotrków, Lublin, Siedlce, Suwałki, Łomża, etc.)',
                'official_civil_language': 'Russian',
                'church_record_languages': ['MANDATORY RUSSIAN CYRILLIC in all Catholic, Protestant, Jewish & Orthodox civil-parish registers (1868–1915)!'],
                'script_and_calendar': 'Cyrillic script; dual Julian/Gregorian dates on Russian headers!',
                'archive_custodian': 'Polish State Archives, Geneteka, JRI-Poland, LVIA (parts of Suwałki)',
                'notes': 'CRITICAL 1868 RULE: Clerks transliterated Polish/German/Yiddish names into Russian Cyrillic (e.g., H->G/Kh, W->V, C/Cz->Ts/Ch).',
            },
            {
                'start_year': 1915,
                'end_year': 1918,
                'sovereign_entity': 'WWI German & Austro-Hungarian Occupation (Generalgouvernement Warschau & Lublin)',
                'administrative_unit': 'German & Austrian military zones',
                'official_civil_language': 'German / Polish',
                'church_record_languages': ['Polish / German resumed (Cyrillic dropped)'],
                'script_and_calendar': 'Latin; Gregorian',
                'archive_custodian': 'Polish State Archives',
                'notes': 'WWI occupation censuses and refugee lists.',
            },
            {
                'start_year': 1918,
                'end_year': 2026,
                'sovereign_entity': 'Poland (except 1939–1945 Nazi Generalgouvernement & Wartheland)',
                'administrative_unit': 'Central & Eastern Polish Voivodeships',
                'official_civil_language': 'Polish (German 1939–45)',
                'church_record_languages': ['Combined parish-civil until 1945; secular USC from 1946'],
                'script_and_calendar': 'Latin; Gregorian',
                'archive_custodian': 'Polish State Archives & USC offices (100/80/80 closure)',
                'notes': 'Note Warsaw city archive devastation in 1944 (reconstructed partially via church duplicates & AGAD).',
            },
        ],
        'split_archive_warnings': [
            'Do NOT confuse Congress Poland (Warsaw, Łódź, Lublin, Kielce, Suwałki) with the Russian Pale of Settlement (Białystok/Grodno, Vilnius, Minsk, Volhynia): Congress Poland kept Napoleonic paragraph-style civil records (Polish pre-1868, Russian 1868–1915) stored in Polish State Archives!',
            'Suwałki Governorate straddles the Poland-Lithuania border (Sejny/Suwałki in Poland; Marijampolė/Kalvarija in Lithuania LVIA).',
        ],
        'us_census_birthplace_decoder': [
            '"Russia" / "Russian Poland" / "Poland": Standard pre-1918.',
            '"Poland": Standard 1920+.',
            '"Austria" / "Germany": Rare errors unless town sat near Kraków/Kalisz border.',
        ],
    },
    {
        'slug': 'bessarabia-moldova',
        'name': 'Bessarabia & Moldova (Basarabia / Бессарабия)',
        'modern_countries': ['Moldova', 'Ukraine (Budjak/Odesa Oblast & Khotyn/Chernivtsi)', 'Transnistria'],
        'key_cities_exonyms': [
            'Kishinev / Chișinău / Кишинёв / קישינב',
            'Akkerman / Cetatea Albă / Bilhorod-Dnistrovskyi',
            'Ismail / Izmail',
            'Bender / Tighina',
            'Bălți / Beltsy',
            'Hotin / Khotyn',
            'Soroca',
            'Orhei',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1359,
                'end_year': 1812,
                'sovereign_entity': 'Principality of Moldavia (Ottoman suzerainty; Budjak under direct Ottoman rule)',
                'administrative_unit': 'Eastern Moldavia between Prut and Dniester',
                'official_civil_language': 'Romanian (Cyrillic) / Ottoman Turkish',
                'church_record_languages': ['Sparse Orthodox records'],
                'script_and_calendar': 'Julian calendar',
                'archive_custodian': 'ANRM Chișinău (rare), BOA Istanbul',
                'notes': 'Systematic vital records begin under Russian administration after 1812.',
            },
            {
                'start_year': 1812,
                'end_year': 1917,
                'sovereign_entity': 'Russian Empire (NOTE: 1856–1878 Cahul/Bolgrad/Izmail strip returned to Moldavia/Romania!)',
                'administrative_unit': 'Bessarabia Oblast (1812–73) / Bessarabia Governorate (1873–1917), inside Pale of Settlement',
                'official_civil_language': 'Russian (Romanian co-used early 19th c.)',
                'church_record_languages': ['Russian Cyrillic (Orthodox, Jewish metrical books, German colony Lutheran registers)'],
                'script_and_calendar': 'Cyrillic; Julian calendar (12 days behind in 19th c., 13 days in 20th c.)',
                'archive_custodian': 'National Archive of Moldova (ANRM Chișinău), State Archives of Odesa & Chernivtsi Oblasts, JewishGen Bessarabia SIG',
                'notes': 'Bessarabia German colonies (Tarutino, Sarata, Akkerman) have detailed EWZ & parish records.',
            },
            {
                'start_year': 1918,
                'end_year': 1940,
                'sovereign_entity': 'Kingdom of Romania',
                'administrative_unit': '9 Bessarabian Județe (Lăpușna, Bălți, Hotin, Cetatea Albă, Ismail, etc.)',
                'official_civil_language': 'Romanian',
                'church_record_languages': ['Romanian Starea Civilă'],
                'script_and_calendar': 'Latin script; Gregorian (1919+)',
                'archive_custodian': 'ANRM Chișinău, Odesa/Chernivtsi Oblast Archives, Romanian National Archives',
                'notes': '1930 Romanian Census & 1924–1940 municipal registries.',
            },
            {
                'start_year': 1940,
                'end_year': 1944,
                'sovereign_entity': 'USSR (1940–41, 1944+) / Romania (1941–44)',
                'administrative_unit': 'Moldavian SSR (center) + Ukrainian SSR (Hotin north & Budjak south)',
                'official_civil_language': 'Russian / Moldovan (Cyrillic) or Romanian',
                'church_record_languages': ['ZAGS / Starea Civilă'],
                'script_and_calendar': 'Cyrillic (USSR) / Latin (RO)',
                'archive_custodian': 'ANRM Chișinău, Yad Vashem (1941–44 Transnistria), Bundesarchiv EWZ (1940 Bessarabia Germans)',
                'notes': '93,000 Bessarabia Germans resettled to Reich in 1940 (EWZ files!); catastrophic 1941–44 Holocaust in Bessarabia/Transnistria.',
            },
            {
                'start_year': 1944,
                'end_year': 2026,
                'sovereign_entity': 'Republic of Moldova (USSR 1944–91), Ukraine (Budjak & Hotin), Transnistria',
                'administrative_unit': 'Moldova + Odesa/Chernivtsi Oblasts (UA)',
                'official_civil_language': 'Romanian (Moldovan) / Ukrainian / Russian',
                'church_record_languages': ['Civil Registry Offices (ASP Moldova / RACS Ukraine)'],
                'script_and_calendar': 'Latin (Moldova 1989+) / Cyrillic (UA, Transnistria)',
                'archive_custodian': 'ANRM Chișinău, Odesa Archive (Izmail branch), Chernivtsi Archive',
                'notes': 'Check whether the ancestral town fell into southern Budjak (now Ukraine/Odesa) or northern Hotin (now Ukraine/Chernivtsi)!',
            },
        ],
        'split_archive_warnings': [
            'Soviet 1940/1944 borders sliced off northern Hotin (to Chernivtsi Oblast, Ukraine) and southern Akkerman/Izmail/Budjak (to Odesa Oblast, Ukraine) — their archives sit in Ukraine, NOT Chișinău!',
            '1940 Bessarabia German resettlers have multi-generation EWZ pedigrees at NARA / Bundesarchiv Berlin.',
            '1856–1878 southern strip (Ismail/Bolgrad/Cahul) was under Romania—expect Romanian/French-style records for those 22 years.',
        ],
        'us_census_birthplace_decoder': [
            '"Russia" / "Bessarabia": Standard for 1812–1917 emigrants.',
            '"Romania": Standard for 1918–1940 emigrants or Romanian-identifying families.',
            '"Moldavia" / "USSR" / "Ukraine": Post-WWII arrivals.',
        ],
    },
    {
        'slug': 'karelia',
        'name': 'Karelia & Vyborg Province (Karjala / Viipurin lääni)',
        'modern_countries': ['Russia (Leningrad Oblast & Republic of Karelia)', 'Finland (South & North Karelia)'],
        'key_cities_exonyms': [
            'Viipuri / Viborg / Vyborg / Выборг',
            'Sortavala / Serdobol',
            'Käkisalmi / Kexholm / Priozersk',
            'Terijoki / Zelenogorsk',
            'Koivisto / Primorsk',
            'Kurkijoki',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1293,
                'end_year': 1721,
                'sovereign_entity': 'Kingdom of Sweden',
                'administrative_unit': 'Viborg & Nyslott County (western Karelia; Kexholm County from 1617)',
                'official_civil_language': 'Swedish',
                'church_record_languages': ['Swedish (Lutheran kyrkböcker from late 1600s)'],
                'script_and_calendar': 'Gothic/Latin; Swedish calendar (Julian until 1753, w/ 1700–1712 Swedish calendar quirk)',
                'archive_custodian': 'National Archives of Finland (Kansallisarkisto) & HisKi',
                'notes': 'Early records before 1710 Great Northern War are fragmentary.',
            },
            {
                'start_year': 1721,
                'end_year': 1812,
                'sovereign_entity': 'Russian Empire ("Old Finland")',
                'administrative_unit': 'Vyborg Governorate (1721 Nystad + 1743 Åbo cessions)',
                'official_civil_language': 'Swedish / German / Russian',
                'church_record_languages': ['Swedish/German/Finnish (Lutheran)', 'Russian (Orthodox)'],
                'script_and_calendar': 'Gregorian in Lutheran parishes (kept after 1753/1812) vs Julian in Orthodox',
                'archive_custodian': 'Kansallisarkisto (Mikkeli), HisKi, Katiha',
                'notes': 'Vyborg was a multilingual Swedish-German-Finnish-Russian port city.',
            },
            {
                'start_year': 1812,
                'end_year': 1917,
                'sovereign_entity': 'Grand Duchy of Finland (autonomous inside Russian Empire)',
                'administrative_unit': 'Viipuri Province (Viipurin lääni)',
                'official_civil_language': 'Swedish / Finnish',
                'church_record_languages': ['Swedish / Finnish (Lutheran rippikirjat & historiakirjat)', 'Russian/Finnish (Orthodox)'],
                'script_and_calendar': 'Gregorian (Lutheran) / Julian (Orthodox)',
                'archive_custodian': 'Kansallisarkisto Mikkeli, HisKi, Katiha (Karjala-tietokanta), Digihakemisto',
                'notes': 'Old Finland reunited with the Grand Duchy of Finland in 1812.',
            },
            {
                'start_year': 1917,
                'end_year': 1940,
                'sovereign_entity': 'Republic of Finland',
                'administrative_unit': 'Viipuri Province (ceded mostly to USSR in March 1940 & 1944; recovered briefly 1941–44)',
                'official_civil_language': 'Finnish / Swedish',
                'church_record_languages': ['Finnish / Swedish Lutheran & Orthodox parish registries'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Kansallisarkisto Mikkeli (evacuated Karelian parish archives!)',
                'notes': 'Over 420,000 Finnish Karelians evacuated westward in 1940 and 1944, taking their parish books with them!',
            },
            {
                'start_year': 1944,
                'end_year': 2026,
                'sovereign_entity': 'USSR / Russian Federation (ceded Karelia & Karelian Isthmus) & Finland (South/North Karelia)',
                'administrative_unit': 'Vyborgsky/Priozersky Districts (Leningrad Oblast), Ladoga Karelia (Republic of Karelia), Finland',
                'official_civil_language': 'Russian (RU) / Finnish (FI)',
                'church_record_languages': ['ZAGS (RU) / Finnish parish & DVV (FI)'],
                'script_and_calendar': 'Cyrillic (RU) / Latin (FI)',
                'archive_custodian': 'Kansallisarkisto Mikkeli (for ALL pre-1944 Finnish Karelian parishes!), National Archive of Karelia (Petrozavodsk for East/Russian Karelia)',
                'notes': 'Do NOT confuse Finnish Karelia (Viipuri/Sortavala) with East/Russian Karelia (Olonets/Petrozavodsk), which was never part of Finland.',
            },
        ],
        'split_archive_warnings': [
            'ALL surviving pre-1944 Lutheran and Orthodox church registers from ceded Finnish Karelia (Viipuri, Sortavala, Käkisalmi, etc.) were evacuated to Finland and live at the National Archives in Mikkeli (indexed free in Katiha & HisKi)—you do NOT need Russian archives for them!',
            'Pre-1944 land, court, and provincial admin files for Viipuri Province are also largely at Kansallisarkisto Mikkeli (with some early material in Vyborg/LOGAV).',
        ],
        'us_census_birthplace_decoder': [
            '"Finland" / "Russia-Finland": Standard for 1812–1940 Karelian Finns.',
            '"Russia": Common pre-1917 US enumerator entry for Grand Duchy of Finland.',
        ],
    },
    {
        'slug': 'schleswig-holstein',
        'name': 'Schleswig-Holstein & North Schleswig (Sønderjylland)',
        'modern_countries': ['Germany (Schleswig-Holstein, Hamburg-Altona)', 'Denmark (Region of Southern Denmark — Sønderjylland)'],
        'key_cities_exonyms': [
            'Flensburg / Flensborg',
            'Kiel',
            'Schleswig / Slesvig',
            'Altona (Hamburg)',
            'Hadersleben / Haderslev',
            'Apenrade / Aabenraa',
            'Sonderburg / Sønderborg',
            'Tondern / Tønder',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1460,
                'end_year': 1864,
                'sovereign_entity': 'Danish Monarchy (Duchies of Schleswig & Holstein in personal union with King of Denmark)',
                'administrative_unit': 'Duchy of Schleswig (Danish fief), Duchy of Holstein (HRE/German Confed.), Duchy of Lauenburg (1815+)',
                'official_civil_language': 'German / Danish',
                'church_record_languages': ['German (Holstein, South/Central Schleswig)', 'Danish (North Schleswig)'],
                'script_and_calendar': 'Gothic/Kurrent; Gregorian adopted 1700',
                'archive_custodian': 'Rigsarkivet (Aabenraa & Copenhagen), Landesarchiv Schleswig-Holstein (Schleswig), Arkivalieronline',
                'notes': '1769–1860 Danish royal censuses (Folketælling) cover BOTH Schleswig and Holstein!',
            },
            {
                'start_year': 1864,
                'end_year': 1920,
                'sovereign_entity': 'Austria-Prussia (1864–66) -> Kingdom of Prussia / German Empire (1867–1920)',
                'administrative_unit': 'Prussian Province of Schleswig-Holstein',
                'official_civil_language': 'German',
                'church_record_languages': ['Prussian Standesamt began 1 Oct 1874 across ALL of Schleswig-Holstein, including North Schleswig!'],
                'script_and_calendar': 'Kurrentschrift; Gregorian',
                'archive_custodian': 'Rigsarkivet Aabenraa (North Schleswig 1874–1920), Landesarchiv Schleswig-Holstein, StaH Hamburg (Altona)',
                'notes': 'Peak emigration from Schleswig-Holstein to Iowa (Davenport/Scott Co.), Nebraska, and California.',
            },
            {
                'start_year': 1920,
                'end_year': 2026,
                'sovereign_entity': 'Denmark (North Schleswig after 1920 Plebiscite) & Germany (South Schleswig & Holstein)',
                'administrative_unit': 'Sønderjyllands Amt / Syddanmark (DK) & Land Schleswig-Holstein (DE)',
                'official_civil_language': 'Danish (North) & German (South)',
                'church_record_languages': ['North Schleswig uniquely kept Prussian-style civil Personregister in Denmark alongside church books!', 'Standesamt (DE)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Rigsarkivet Aabenraa / Sall Data (DK), Landesarchiv Schleswig-Holstein & Archion (DE), Staatsarchiv Hamburg (Altona 1937+)',
                'notes': '1937 Greater Hamburg Act transferred Altona, Wandsbek, and Blankenese from Schleswig-Holstein to Hamburg.',
            },
        ],
        'split_archive_warnings': [
            '1769–1860 Schleswig-Holstein censuses are Danish royal censuses indexed at Rigsarkivet / Danish Family Search (sa.dk)!',
            'North Schleswig (Haderslev, Aabenraa, Sønderborg, Tønder) has Prussian Standesamt civil registers (1874–1920) stored in Denmark (Rigsarkivet Aabenraa)—the ONLY part of Denmark with secular Prussian-style civil registers.',
            'Altona (huge port & city) moved from Prussia/Schleswig-Holstein into Hamburg in 1937; check Staatsarchiv Hamburg.',
        ],
        'us_census_birthplace_decoder': [
            '"Germany" / "Prussia" / "Schleswig-Holstein" / "Holstein": Standard 1867–1920.',
            '"Denmark": Used by Danish-speakers from North Schleswig even during 1864–1920 German rule, or for pre-1864 births.',
        ],
    },
    {
        'slug': 'two-sicilies-southern-italy',
        'name': 'Kingdom of the Two Sicilies & Southern Italy (Mezzogiorno)',
        'modern_countries': ['Italy (Campania, Sicily, Calabria, Puglia, Basilicata, Abruzzo, Molise)'],
        'key_cities_exonyms': [
            'Naples / Napoli',
            'Palermo',
            'Salerno',
            'Eboli',
            'Bari',
            'Messina',
            'Catania',
            'Cosenza',
            'Potenza',
            'Reggio Calabria',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1563,
                'end_year': 1808,
                'sovereign_entity': 'Kingdoms of Naples & Sicily (Spanish/Austrian/Bourbon)',
                'administrative_unit': 'Provinces (Principato Citra/Ultra, Terra di Lavoro, Calabria, etc.)',
                'official_civil_language': 'Latin / Italian / Spanish',
                'church_record_languages': ['Latin (Catholic parish books: Battesimi, Matrimoni, Morti, Stati delle Anime)'],
                'script_and_calendar': 'Gregorian (1582)',
                'archive_custodian': 'Local Parishes & Diocesan Archives (Archivio Storico Diocesano); Catasto Onciario (1740s–50s tax censuses at Archivio di Stato Napoli)',
                'notes': '1741–1755 Catasto Onciario enumerates entire households, ages, and property in mainland Southern Italy!',
            },
            {
                'start_year': 1809,
                'end_year': 1815,
                'sovereign_entity': 'Napoleonic Kingdom of Naples (mainland) / British-protected Bourbon Sicily',
                'administrative_unit': 'Napoleonic Departments (mainland)',
                'official_civil_language': 'Italian',
                'church_record_languages': ['Secular Stato Civile Napoleonic started 1 Jan 1809 on Southern mainland!'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Portale Antenati & Provincial Archivi di Stato',
                'notes': 'Napoleonic Stato Civile (1809–1815) did NOT reach Sicily (ruled by Bourbons in Palermo).',
            },
            {
                'start_year': 1816,
                'end_year': 1861,
                'sovereign_entity': 'Kingdom of the Two Sicilies (Bourbon)',
                'administrative_unit': 'Mainland provinces + Sicily (Stato Civile extended to Sicily 1 Jan 1820!)',
                'official_civil_language': 'Italian',
                'church_record_languages': ['Stato Civile della Restaurazione (1816–1865 mainland; 1820–1865 Sicily) + Processetti Matrimoniali!'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Provincial Archivi di Stato (Portale Antenati) & Comune',
                'notes': 'Processetti Matrimoniali (marriage packets) include bride/groom birth extracts plus death acts of deceased parents & grandparents!',
            },
            {
                'start_year': 1861,
                'end_year': 2026,
                'sovereign_entity': 'Kingdom of Italy (1861–1946) -> Italian Republic (1946+)',
                'administrative_unit': 'Southern Italian Provinces & Comuni (Note 1866 Stato Civile reform)',
                'official_civil_language': 'Italian',
                'church_record_languages': ['Unified Italian Stato Civile (1866+)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Comune Ufficio di Stato Civile, Provincial Archivi di Stato (Tribunale copies), Liste di Leva (military)',
                'notes': 'Watch for provincial splits (e.g. Benevento created 1861, Caserta abolished 1927–45, Isernia 1970) and frazioni splitting into new comuni.',
            },
        ],
        'split_archive_warnings': [
            'Sicily started civil registration in 1820 (NOT 1809 like Naples/Salerno/Calabria)!',
            'Many rural frazioni (hamlets) became independent comuni in the 19th–20th c. or transferred provinces (e.g. between Salerno, Avellino, Benevento, Potenza).',
            'Provincial State Archives hold the Stato Civile della Restaurazione (1809/1820–1865) and Tribunale second copies (1866–1900s) plus Liste di Leva (military draft lists).',
        ],
        'us_census_birthplace_decoder': [
            '"Italy" / "South Italy" / "Naples" / "Sicily": 1910–1920 US censuses often specified "Italy (South)" or "Sicily".',
        ],
    },
    {
        'slug': 'veneto-lombardy',
        'name': 'Veneto, Lombardy & Trentino-South Tyrol (Lombardo-Veneto & Tirol)',
        'modern_countries': ['Italy (Lombardy, Veneto, Friuli-Venezia Giulia, Trentino-Alto Adige)', 'Slovenia & Croatia (Istria/Julian March)'],
        'key_cities_exonyms': [
            'Venice / Venezia / Venedig',
            'Milan / Milano / Mailand',
            'Verona',
            'Padua / Padova',
            'Trento / Trient',
            'Bolzano / Bozen',
            'Trieste / Triest',
            'Udine / Weiden',
            'Pola / Pula',
            'Fiume / Rijeka',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1563,
                'end_year': 1797,
                'sovereign_entity': 'Republic of Venice (Veneto/Friuli/Bergamo/Brescia/Istria) & Habsburg Duchy of Milan / County of Tyrol',
                'administrative_unit': 'Domini di Terraferma (Venice), Lombardy, Tyrol, Austrian Littoral (Trieste)',
                'official_civil_language': 'Italian / Latin / German',
                'church_record_languages': ['Latin (Catholic parish registers)'],
                'script_and_calendar': 'Gregorian (Venice New Year began March 1 until 1797 — more veneto!)',
                'archive_custodian': 'Diocesan & Parish Archives, Archivio di Stato di Venezia / Milano',
                'notes': 'TRAP: Venetian documents pre-1797 use more veneto (New Year on March 1)!',
            },
            {
                'start_year': 1806,
                'end_year': 1815,
                'sovereign_entity': 'Napoleonic Kingdom of Italy (1806–1815) & Illyrian Provinces (1809–1813)',
                'administrative_unit': 'Napoleonic Departments (Adda, Adige, Brenta, Adriatico, etc.)',
                'official_civil_language': 'Italian / French',
                'church_record_languages': ['Napoleonic Stato Civile (1806–1815 in Lombardy & Veneto!)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Archivi di Stato (Portale Antenati)',
                'notes': 'Brief 10-year window of secular civil records before Austria abolished them in 1816!',
            },
            {
                'start_year': 1815,
                'end_year': 1866,
                'sovereign_entity': 'Austrian Empire (Lombardy to 1859; Veneto to 1866; Trentino/South Tyrol/Trieste to 1918)',
                'administrative_unit': 'Kingdom of Lombardy-Venetia (1815–1866) / Princely County of Tyrol / Austrian Littoral',
                'official_civil_language': 'Italian / German',
                'church_record_languages': ['Austrian parish Matriken ONLY (NO secular civil Stato Civile 1816–1866/1871!)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Catholic Parishes & Diocesan Archives; Nati in Trentino (Trento); Kirchenbücher Südtirol; State Archives (Anagrafe)',
                'notes': 'Huge surprise for researchers used to Southern Italy: NO municipal birth certificates exist for Veneto (1816–1871) or Lombardy (1816–1865)!',
            },
            {
                'start_year': 1866,
                'end_year': 1918,
                'sovereign_entity': 'Kingdom of Italy (Lombardy 1859+, Veneto 1866+) vs. Austria-Hungary (Trentino, South Tyrol, Trieste, Istria)',
                'administrative_unit': 'Italian Provinces (Stato Civile started 1 Jan 1866 Lombardy, 1 Sep 1871 Veneto!) vs. Cisleithanian Austria',
                'official_civil_language': 'Italian (IT) / German-Italian-Slovenian-Croatian (AT)',
                'church_record_languages': ['Stato Civile (IT) vs. Parish Matriken (AT)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Italian Comuni & Archivi di Stato; Matriken Tirol / Nati in Trentino; Trieste/Pazin/Koper Archives',
                'notes': 'Veneto military draft lists (Liste di Leva) begin at annexation (1866, born ~1846+).',
            },
            {
                'start_year': 1919,
                'end_year': 2026,
                'sovereign_entity': 'Italy (Trentino-South Tyrol, Trieste, Gorizia) & Yugoslavia -> Slovenia/Croatia (Istria/Fiume 1945/47+)',
                'administrative_unit': 'Trentino-Alto Adige (civil registry 1923/24+), Venezia Giulia',
                'official_civil_language': 'Italian / German (South Tyrol) / Slovenian / Croatian',
                'church_record_languages': ['Stato Civile (IT 1924+) / Matične knjige (SI/HR)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Archivio di Stato di Trieste/Bolzano/Trento; Državni arhiv u Rijeci/Pazinu; Pokrajinski arhiv Koper',
                'notes': '1939 South Tyrol Option Agreement (Optanten) moved/registered families between Germany and Italy.',
            },
        ],
        'split_archive_warnings': [
            'DO NOT request 1816–1871 civil birth records from Veneto town halls (or 1816–1865 in Lombardy, or pre-1924 in Trentino/South Tyrol): Austria used parish Matriken as state records, so go to the parish/diocese!',
            'Pre-1797 Venetian records used more veneto dating (Jan & Feb belonged to the previous year until March 1).',
            'Pre-1919 emigrants from Trentino (Val di Non, Valsugana) or Trieste/Istria routinely appear as "Austria" or "Tyrol" on US censuses and ship manifests.',
        ],
        'us_census_birthplace_decoder': [
            '"Italy" / "North Italy": Standard for Lombardy and post-1866 Veneto.',
            '"Austria" / "Tyrol" / "Austria-Italy": Standard for pre-1919 Trentino, South Tyrol, Trieste, and Istria (and pre-1866 Veneto!).',
            '"Yugoslavia": Istria/Fiume post-1945.',
        ],
    },
    {
        'slug': 'ulster-ireland',
        'name': 'Ulster & Partitioned Ireland (Northern Ireland vs. Republic of Ireland)',
        'modern_countries': ['United Kingdom (Northern Ireland — 6 Counties)', 'Ireland (Republic of Ireland — 26 Counties, incl. 3 Ulster counties)'],
        'key_cities_exonyms': [
            'Belfast / Béal Feirste',
            'Londonderry / Derry / Doire',
            'Enniskillen',
            'Omagh',
            'Armagh',
            'Newry',
            'Donegal',
            'Cavan',
            'Monaghan',
            'Dublin / Baile Átha Cliath',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1609,
                'end_year': 1800,
                'sovereign_entity': 'Kingdom of Ireland (under British Crown)',
                'administrative_unit': 'Plantation of Ulster (9 Counties) + 4 Provinces',
                'official_civil_language': 'English / Latin',
                'church_record_languages': ['Church of Ireland (surviving mostly 1700s+)', 'Presbyterian (some back to 1670s)', 'Catholic (rare before 1780s–1820s)'],
                'script_and_calendar': 'British Julian (Lady Day Mar 25) until 1752; Gregorian from 14 Sep 1752',
                'archive_custodian': 'Registry of Deeds Dublin (1708+ SURVIVED!), PRONI Belfast, NLI Dublin',
                'notes': '1708 Registry of Deeds (Dublin) & 1796 Flaxgrowers Bounty list are major pre-1800 Ulster substitutes.',
            },
            {
                'start_year': 1801,
                'end_year': 1922,
                'sovereign_entity': 'United Kingdom of Great Britain and Ireland',
                'administrative_unit': '32 Counties / Poor Law Unions (PLUs) 1838+',
                'official_civil_language': 'English',
                'church_record_languages': ['1845 Non-Catholic Marriage Registration; 1864 Universal Civil Birth/Marriage/Death Registration (GRO Ireland)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'IrishGenealogy.ie (free historic civil & Dublin/Cork/Kerry church), PRONI Belfast, NLI Catholic Parish Registers, GRONI',
                'notes': '1922 Dublin Four Courts Fire destroyed 1821–1851 censuses (most), ~1,000 C of I parish originals, and pre-1900 probate wills (though Prerogative/Diocesan indexes & PRONI copies survive!).',
            },
            {
                'start_year': 1922,
                'end_year': 2026,
                'sovereign_entity': 'United Kingdom (Northern Ireland) & Irish Free State / Republic of Ireland',
                'administrative_unit': '6 NI Counties (Antrim, Armagh, Down, Fermanagh, Londonderry, Tyrone) vs. 26 RoI Counties (incl. Donegal, Cavan, Monaghan)',
                'official_civil_language': 'English (UK/IE) & Irish (IE)',
                'church_record_languages': ['Civil registration: GRONI (NI) & GRO Ireland (RoI); 1901 & 1911 censuses intact island-wide!'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'PRONI & GRONI (Belfast), National Archives of Ireland (Dublin, 1901/1911/1926 censuses), GRO Roscommon, IrishGenealogy.ie',
                'notes': '1926 Irish Free State census (26 counties) releases 18 April 2026; Northern Ireland had no 1926 census.',
            },
        ],
        'split_archive_warnings': [
            '9-county Historic Ulster is SPLIT: Donegal, Cavan, and Monaghan are in the Republic of Ireland (GRO Ireland / NAI), while Antrim, Armagh, Down, Fermanagh, Londonderry, and Tyrone are in Northern Ireland (PRONI / GRONI)!',
            'Irish Civil Registration (1845/1864+) is filed by Poor Law Union (Superintendent Registrar\'s District), which frequently crossed county lines!',
            'Pre-1922 civil records for ALL 32 counties (births 1864–1921, marriages 1845–1921, deaths 1864–1921) are indexed and viewable at IrishGenealogy.ie, while post-1922 NI records sit at GRONI.',
        ],
        'us_census_birthplace_decoder': [
            '"Ireland" / "Northern Ireland" / "North of Ireland": Common across all eras.',
            '"Scotland" / "England": Occasionally reported by Ulster-Scots or British-identifying Protestants.',
        ],
    },
    {
        'slug': 'west-virginia-virginia',
        'name': 'Virginia & West Virginia Separation (plus Kentucky Precedent)',
        'modern_countries': ['United States (Virginia, West Virginia, Kentucky, SW Pennsylvania overlap)'],
        'key_cities_exonyms': [
            'Wheeling',
            'Martinsburg',
            'Harpers Ferry',
            'Morgantown',
            'Clarksburg',
            'Charleston',
            'Staunton (Augusta County VA)',
            'Winchester (Frederick County VA)',
            'Romney (Hampshire County WV)',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1607,
                'end_year': 1776,
                'sovereign_entity': 'Colony of Virginia (British America)',
                'administrative_unit': 'Spotsylvania (1720) -> Orange (1734) -> Augusta (1738/45) & Frederick (1738/43) -> Hampshire (1754), Botetourt (1770), Fincastle (1772), Berkeley (1772)',
                'official_civil_language': 'English',
                'church_record_languages': ['Anglican vestry books / Quaker & German Lutheran/Reformed registers in Shenandoah & South Branch'],
                'script_and_calendar': 'Julian (Lady Day Mar 25) until 1752; Gregorian thereafter',
                'archive_custodian': 'Library of Virginia (Richmond), Augusta County Courthouse (Staunton — remarkably intact from 1745!)',
                'notes': 'Augusta County (Staunton) covered everything from the Blue Ridge to the Mississippi River in 1745–1770!',
            },
            {
                'start_year': 1776,
                'end_year': 1863,
                'sovereign_entity': 'Commonwealth of Virginia (United States)',
                'administrative_unit': 'All 50+ future WV counties were Virginia counties (Monongalia, Ohio, Yohogania 1776; Greenbrier 1778; Kanawha 1789); Kentucky split 1792',
                'official_civil_language': 'English',
                'church_record_languages': ['VA county court deeds, wills, marriage bonds, tithables & 1853–1863 VA/WV vital registers!'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Library of Virginia (Richmond), WV Archives & History (Charleston — online wvculture.org!), county courthouses',
                'notes': 'Yohogania County, VA (1776–1786) covered land around Pittsburgh/Washington County, PA until Mason-Dixon extension settled border!',
            },
            {
                'start_year': 1863,
                'end_year': 2026,
                'sovereign_entity': 'State of West Virginia (admitted 20 June 1863) & Commonwealth of Virginia',
                'administrative_unit': 'West Virginia (Berkeley & Jefferson annexed late 1863; border suit settled 1871)',
                'official_civil_language': 'English',
                'church_record_languages': ['County vital registers (1853+ WV/VA)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'WV State Archives (wvculture.org/vital-records) & Library of Virginia',
                'notes': 'Virginia started statewide county birth/death registration in 1853 (continued by WV!), so WV Archives holds many 1853–1863 records.',
            },
        ],
        'split_archive_warnings': [
            'Pre-1863 US Federal Censuses (1790–1860), Virginia Land Office grants/surveys, and Revolutionary War records for Wheeling, Martinsburg, Clarksburg, or Charleston are indexed under VIRGINIA!',
            '1853–1863 birth, marriage, and death registers for future WV counties exist at BOTH Library of Virginia and WV Culture (wvculture.org).',
            'SW Pennsylvania settlers in the 1770s appear in Virginia\'s Yohogania, Monongalia, and Ohio County courts before the 1780–84 PA-VA boundary settlement.',
        ],
        'us_census_birthplace_decoder': [
            '"Virginia": Correct legal birthplace for anyone born in present-day West Virginia before 20 June 1863 (and Kentucky before 1 June 1792).',
            '"West Virginia": Retroactively reported by many pre-1863 natives in 1870–1920 censuses!',
        ],
    },
    {
        'slug': 'maine-massachusetts',
        'name': 'Maine & Massachusetts Separation (District of Maine)',
        'modern_countries': ['United States (Maine, Massachusetts)', 'Canada (New Brunswick — St. John Valley / Aroostook border)'],
        'key_cities_exonyms': [
            'Portland (Falmouth)',
            'Augusta',
            'Bangor',
            'York',
            'Kittery',
            'Wiscasset',
            'Machias',
            'Castine',
            'Madawaska',
        ],
        'sovereignty_timeline': [
            {
                'start_year': 1652,
                'end_year': 1776,
                'sovereign_entity': 'Massachusetts Bay Colony / Province of Massachusetts Bay (British America)',
                'administrative_unit': 'York County (1652); Cumberland & Lincoln Counties split from York in 1760 (eastern Penobscot/Acadia contested with France/Nova Scotia)',
                'official_civil_language': 'English (French in Acadian/Madawaska settlements)',
                'church_record_languages': ['New England town vital records & Congregational/Anglican/Catholic parish books'],
                'script_and_calendar': 'Julian (Lady Day Mar 25) until 1752; Gregorian from Sep 1752',
                'archive_custodian': 'Massachusetts Archives (Boston), York County Probate/Deeds (Alfred), Lincoln County (Wiscasset), Maine State Archives',
                'notes': '1771 Massachusetts Tax Valuation covers Maine towns!',
            },
            {
                'start_year': 1776,
                'end_year': 1820,
                'sovereign_entity': 'Commonwealth of Massachusetts (District of Maine)',
                'administrative_unit': 'York, Cumberland, Lincoln, Hancock (1789), Washington (1789), Kennebec (1799), Oxford (1805), Somerset (1809), Penobscot (1816)',
                'official_civil_language': 'English (French in upper St. John Valley)',
                'church_record_languages': ['Town clerk vital records (Massachusetts Town Record model)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Massachusetts Archives (Boston: Rev War rolls, Eastern Lands grants, 1798 Direct Tax), Maine State Archives (Augusta), 1790–1810 Maine Censuses (as District of Maine)',
                'notes': '1790, 1800, and 1810 US Censuses list District of Maine under Massachusetts jurisdiction.',
            },
            {
                'start_year': 1820,
                'end_year': 2026,
                'sovereign_entity': 'State of Maine (admitted 15 March 1820) & Commonwealth of Massachusetts',
                'administrative_unit': 'Maine (16 counties; Aroostook created 1839; northern border fixed by 1842 Webster-Ashburton Treaty!)',
                'official_civil_language': 'English (French in St. John Valley)',
                'church_record_languages': ['Town vital records; statewide Maine vital registration began 1892 (earlier town records 1600s–1891)'],
                'script_and_calendar': 'Gregorian',
                'archive_custodian': 'Maine State Archives (Augusta), Massachusetts Archives (pre-1820 state/military/land records), PANB New Brunswick (Acadian/border)',
                'notes': '1842 Webster-Ashburton Treaty split the Acadian Madawaska settlement along the St. John River between Maine and New Brunswick.',
            },
        ],
        'split_archive_warnings': [
            'Pre-1820 Maine Revolutionary War service (Massachusetts Soldiers and Sailors), 1771 Tax Lists, and Eastern Lands proprietor grants live in the MASSACHUSETTS Archives, NOT Augusta!',
            'Pre-1820 Maine probate and deeds stayed in the local Maine county seats (York County in Alfred from 1652; Lincoln County in Wiscasset from 1760).',
            'Northern Aroostook / Madawaska families before 1842 appear in BOTH New Brunswick (British) and Maine/Massachusetts records.',
        ],
        'us_census_birthplace_decoder': [
            '"Massachusetts": Legally accurate birthplace for anyone born in Maine before 15 March 1820.',
            '"Maine": Retroactively reported by many pre-1820 natives in 1850–1880 censuses.',
            '"Canada" / "New Brunswick": Common for Aroostook / St. John Valley residents before 1842.',
        ],
    },
]


def _match_era_for_year(region: dict, year: int) -> list[dict]:
    matches = []
    for era in region.get('sovereignty_timeline', []):
        if era['start_year'] <= year <= era['end_year']:
            matches.append(era)
    return matches


def _search_region_score(region: dict, kw_folded: str) -> bool:
    haystack_parts = [
        region['slug'],
        region['name'],
        ' '.join(region['modern_countries']),
        ' '.join(region['key_cities_exonyms']),
        ' '.join(region['split_archive_warnings']),
        ' '.join(region['us_census_birthplace_decoder']),
    ]
    for era in region['sovereignty_timeline']:
        haystack_parts.extend([
            era['sovereign_entity'],
            era['administrative_unit'],
            era['official_civil_language'],
            ' '.join(era['church_record_languages']),
            era['notes'],
        ])
    return kw_folded in fold_text(' | '.join(haystack_parts))


def cmd_border_shift_timeline(args: argparse.Namespace) -> dict:
    if args.list:
        items = []
        for r in BORDERLANDS:
            entry = {
                'slug': r['slug'],
                'name': r['name'],
                'modern_countries': r['modern_countries'],
                'key_cities_exonyms': r['key_cities_exonyms'][:5],
                'era_count': len(r['sovereignty_timeline']),
            }
            if args.year is not None:
                entry['year'] = args.year
                entry['matched_eras'] = _match_era_for_year(r, args.year)
            items.append(entry)
        return {
            'command': 'border-shift-timeline',
            'mode': 'list',
            'total_regions': len(items),
            'regions': items,
        }

    if args.region:
        slug_q = args.region.strip().lower()
        found = next((r for r in BORDERLANDS if r['slug'] == slug_q), None)
        if not found:
            available = [r['slug'] for r in BORDERLANDS]
            raise ValueError(f'Unknown region slug {args.region!r}. Available: {", ".join(available)}')
        result = dict(found)
        if args.year is not None:
            result['year_query'] = args.year
            result['matched_eras'] = _match_era_for_year(found, args.year)
        return {
            'command': 'border-shift-timeline',
            'mode': 'region',
            'region': found['slug'],
            'result': result,
        }

    if args.search:
        kw = fold_text(args.search.strip())
        matches = []
        for r in BORDERLANDS:
            if _search_region_score(r, kw):
                entry = dict(r)
                if args.year is not None:
                    entry['year_query'] = args.year
                    entry['matched_eras'] = _match_era_for_year(r, args.year)
                matches.append(entry)
        return {
            'command': 'border-shift-timeline',
            'mode': 'search',
            'query': args.search,
            'year_query': args.year,
            'count': len(matches),
            'results': matches,
        }

    raise ValueError('Specify --list, --region <slug>, or --search <keyword>.')


# ---------------------------------------------------------------------------
# 5. county-boundary-warning (Deterministic: US & British Isles Splits)
# ---------------------------------------------------------------------------

COUNTY_BOUNDARY_DB: list[dict] = [
    {
        'code': 'PA',
        'aliases': ['PENNSYLVANIA'],
        'jurisdiction': 'Pennsylvania (United States)',
        'summary': '1682 original three counties (Bucks, Chester, Philadelphia) spawned massive western mother counties across 18th-century frontier migrations.',
        'mother_county_chains': [
            {
                'chain_name': 'Pennsylvania Western Expansion Spine',
                'timeline': [
                    '1682: Bucks, Chester, Philadelphia (original 3)',
                    '1729: Lancaster County carved from Chester (hub for Palatine German & Ulster-Scots pioneers)',
                    '1749: York County carved from Lancaster (Adams 1800)',
                    '1750: Cumberland County carved from Lancaster (Carlisle — main Scots-Irish gateway)',
                    '1752: Berks (from Philadelphia/Chester/Lancaster) & Northampton (from Bucks)',
                    '1771: Bedford County carved from Cumberland (covered all SW PA!)',
                    '1772: Northumberland County carved from Lancaster/Cumberland/Berks/Bedford/Northampton',
                    '1773: Westmoreland County carved from Bedford (first PA county entirely west of Alleghenies!)',
                    '1781: Washington County carved from Westmoreland (disputed with VA Yohogania until 1780–84!)',
                    '1783: Fayette County carved from Westmoreland',
                    '1788: Allegheny County carved from Westmoreland & Washington (Pittsburgh)',
                ],
            },
            {
                'chain_name': 'Wyoming Valley / Connecticut Claim Trap',
                'timeline': [
                    '1774–1782: Connecticut claimed northern PA (Wyoming Valley) as "Westmoreland County, Connecticut"!',
                    '1782: Decree of Trenton awarded territory to PA -> Northumberland -> Luzerne County (1786).',
                ],
            },
        ],
        'key_counties': ['Bucks', 'Chester', 'Philadelphia', 'Lancaster', 'York', 'Cumberland', 'Berks', 'Northampton', 'Bedford', 'Northumberland', 'Westmoreland', 'Washington', 'Fayette', 'Allegheny', 'Luzerne'],
        'warnings': [
            'A 1765 deed on land in present-day Pittsburgh (Allegheny Co.) will be filed in Cumberland County (Carlisle); a 1775 deed sits in Westmoreland County (Greensburg) OR Virginia\'s Yohogania County!',
            'Pre-1782 Wyoming Valley (Wilkes-Barre) settlers may appear in Connecticut Colony/State records under "Westmoreland County, CT".',
            'Statewide PA birth/death certificates began 1 Jan 1906; check county Orphan\'s Court & Register of Wills (1852–1855 brief vital gap + 1893–1905 county registers).',
        ],
    },
    {
        'code': 'VA',
        'aliases': ['VIRGINIA'],
        'jurisdiction': 'Virginia (United States)',
        'summary': 'Early Virginia counties spanned across future West Virginia, Kentucky, and SW Pennsylvania; plus Civil War "burned counties" (e.g., Hanover, Henrico, Caroline, Dinwiddie, Buckingham).',
        'mother_county_chains': [
            {
                'chain_name': 'Shenandoah Valley & Western Empire Spine',
                'timeline': [
                    '1720/21: Spotsylvania County formed (from Essex, King & Queen, King William)',
                    '1734: Orange County formed from Spotsylvania (covered Shenandoah Valley to Mississippi!)',
                    '1738/1743: Frederick County formed from Orange (Winchester)',
                    '1738/1745: Augusta County formed from Orange (Staunton — covered future WV, KY, OH/IL/IN claims!)',
                    '1754: Hampshire County formed from Frederick & Augusta (oldest WV county, Romney)',
                    '1770: Botetourt County formed from Augusta',
                    '1772: Fincastle County formed from Botetourt; Berkeley County from Frederick; Dunmore (renamed Shenandoah 1778) from Frederick',
                    '1776: Fincastle abolished -> Montgomery, Washington & Kentucky Counties (VA); Monongalia, Ohio & Yohogania formed from District of West Augusta',
                ],
            },
            {
                'chain_name': 'Southside Piedmont Spine',
                'timeline': [
                    '1735: Amelia County from Prince George & Brunswick',
                    '1746: Lunenburg County from Brunswick (mother of Halifax 1752, Bedford 1754, Charlotte/Mecklenburg 1765, Pittsylvania 1767)',
                ],
            },
        ],
        'key_counties': ['Spotsylvania', 'Orange', 'Frederick', 'Augusta', 'Hampshire', 'Botetourt', 'Fincastle', 'Berkeley', 'Shenandoah', 'Dunmore', 'Lunenburg', 'Brunswick', 'Halifax', 'Pittsylvania', 'Monongalia', 'Ohio', 'Yohogania'],
        'warnings': [
            'Augusta County (Staunton, VA) courthouse records survived from 1745 intact and cover vast trans-Allegheny territory before 1770.',
            'Independent Cities in Virginia (e.g., Richmond, Norfolk, Lynchburg, Staunton, Roanoke) hold separate court records from their surrounding counties!',
            'Pre-1863 West Virginia and pre-1792 Kentucky records are legally Virginia records (Library of Virginia land patents & Revolutionary War files).',
        ],
    },
    {
        'code': 'WV',
        'aliases': ['WEST VIRGINIA'],
        'jurisdiction': 'West Virginia (United States)',
        'summary': 'Admitted 20 June 1863 out of 50 western Virginia counties; pre-1863 federal/state records sit under Virginia.',
        'mother_county_chains': [
            {
                'chain_name': 'West Virginia Parentage from Virginia',
                'timeline': [
                    '1754: Hampshire (oldest county in WV, from Frederick & Augusta, VA)',
                    '1772: Berkeley (from Frederick, VA)',
                    '1776: Monongalia & Ohio (from District of West Augusta, VA)',
                    '1778: Greenbrier (from Botetourt & Montgomery, VA)',
                    '1784: Harrison (from Monongalia, VA)',
                    '1789: Kanawha (from Greenbrier & Montgomery, VA)',
                    '20 Jun 1863: West Virginia statehood; Berkeley & Jefferson added late 1863',
                ],
            },
        ],
        'key_counties': ['Hampshire', 'Berkeley', 'Jefferson', 'Monongalia', 'Ohio', 'Greenbrier', 'Harrison', 'Kanawha', 'Cabell', 'Wood', 'Brooke'],
        'warnings': [
            'All 1790–1860 US Federal Censuses for present-day WV counties are enumerated under VIRGINIA.',
            'Birth/marriage/death registers began in 1853 under Virginia law; WV Archives (wvculture.org) hosts free digitized images back to 1853.',
        ],
    },
    {
        'code': 'ME',
        'aliases': ['MAINE'],
        'jurisdiction': 'Maine (United States)',
        'summary': 'Governed as the District of Maine inside Massachusetts (1652–1820) until statehood on 15 March 1820.',
        'mother_county_chains': [
            {
                'chain_name': 'District of Maine Mother Counties',
                'timeline': [
                    '1652: York County (Yorkshire, MA — covered all settled Maine)',
                    '1760: Cumberland (Portland) & Lincoln (Wiscasset) carved from York',
                    '1789: Hancock & Washington carved from Lincoln',
                    '1799: Kennebec carved from Lincoln',
                    '1805–1816: Oxford (1805), Somerset (1809), Penobscot (1816)',
                    '15 Mar 1820: Maine statehood; Aroostook created 1839; Webster-Ashburton Treaty 1842',
                ],
            },
        ],
        'key_counties': ['York', 'Cumberland', 'Lincoln', 'Hancock', 'Washington', 'Kennebec', 'Oxford', 'Somerset', 'Penobscot', 'Aroostook'],
        'warnings': [
            '1790, 1800, and 1810 US Federal Censuses plus Revolutionary War service rolls for Maine are filed under Massachusetts.',
            'Pre-1820 deeds & probate stayed in Maine county courthouses (York/Alfred from 1652, Lincoln/Wiscasset from 1760).',
        ],
    },
    {
        'code': 'MA',
        'aliases': ['MASSACHUSETTS'],
        'jurisdiction': 'Massachusetts (United States)',
        'summary': 'Original 1643 four shires (Suffolk, Essex, Middlesex, Norfolk [Old Norfolk in NH!]) + 1685 Plymouth Colony counties + Maine until 1820.',
        'mother_county_chains': [
            {
                'chain_name': 'Massachusetts Shire & Border Shifts',
                'timeline': [
                    '1643: Suffolk, Essex, Middlesex, Old Norfolk (Old Norfolk towns mostly ceded to New Hampshire 1679/1741!)',
                    '1662: Hampshire County (western MA) -> spawned Worcester (1731, w/ Suffolk/Middlesex), Berkshire (1761), Franklin (1811), Hampden (1812)',
                    '1685: Plymouth, Barnstable, Bristol (Plymouth Colony merged into MA 1691; Bristol lost towns to RI in 1747)',
                    '1652–1820: District of Maine part of Massachusetts',
                ],
            },
        ],
        'key_counties': ['Suffolk', 'Essex', 'Middlesex', 'Old Norfolk', 'Hampshire', 'Worcester', 'Berkshire', 'Franklin', 'Hampden', 'Plymouth', 'Bristol', 'Barnstable'],
        'warnings': [
            'DO NOT confuse 1643–1679 "Old Norfolk County" (north of Merrimack: Hampton, Exeter, Salisbury) with modern Norfolk County (created 1793 south of Boston)!',
            'Several towns in eastern Rhode Island (Bristol, Warren, Barrington, Little Compton, Tiverton) were Massachusetts until 1747.',
        ],
    },
    {
        'code': 'KY',
        'aliases': ['KENTUCKY'],
        'jurisdiction': 'Kentucky (United States)',
        'summary': 'Formed from Virginia on 1 June 1792; 1790 US Census for Kentucky was lost in the War of 1812 (reconstructed from tax lists).',
        'mother_county_chains': [
            {
                'chain_name': 'Kentucky County Virginia -> 9 Pre-Statehood Counties',
                'timeline': [
                    '1772: Fincastle County, VA covered Kentucky',
                    '1776: Kentucky County, VA formed from Fincastle',
                    '1780: Kentucky County split into 3 VA counties: Jefferson, Fayette, Lincoln',
                    '1785–1790: Nelson (1785), Bourbon (1786), Mercer & Madison (1786), Mason & Woodford (1789)',
                    '1 Jun 1792: Kentucky admitted as 15th US State',
                ],
            },
        ],
        'key_counties': ['Fincastle', 'Kentucky', 'Jefferson', 'Fayette', 'Lincoln', 'Nelson', 'Bourbon', 'Mercer', 'Madison', 'Mason', 'Woodford'],
        'warnings': [
            'Pre-1792 Kentucky land grants (Old Kentucky Grants & Virginia Military Grants) are filed in the Virginia Land Office / Kentucky Secretary of State (sos.ky.gov)!',
            'The 1790 and 1800 Kentucky US Censuses burned; use the reconstructed tax lists ("First & Second Census of Kentucky").',
        ],
    },
    {
        'code': 'TN',
        'aliases': ['TENNESSEE'],
        'jurisdiction': 'Tennessee (United States)',
        'summary': 'Ceded by North Carolina (1789/1790 Southwest Territory) and admitted 1 June 1796; includes lost State of Franklin (1784–1788).',
        'mother_county_chains': [
            {
                'chain_name': 'North Carolina Western Counties -> Tennessee',
                'timeline': [
                    '1777: Washington County, NC (first NC county covering all of Tennessee!)',
                    '1779: Sullivan County, NC (from Washington)',
                    '1783: Davidson County, NC (Nashville / Cumberland settlements) & Greene County, NC',
                    '1784–1788: Unrecognized "State of Franklin" in East TN (created Sevier/Caswell/Wayne/Spencer counties)',
                    '1786: Sumner & Hawkins Counties, NC',
                    '1790–1796: Southwest Territory (Knox & Jefferson 1792; Sevier & Blount 1795)',
                    '1 Jun 1796: Tennessee admitted as 16th US State',
                ],
            },
        ],
        'key_counties': ['Washington', 'Sullivan', 'Davidson', 'Greene', 'Sumner', 'Hawkins', 'Knox', 'Jefferson', 'Sevier', 'Blount'],
        'warnings': [
            'Pre-1796 Tennessee land grants and Revolutionary War military warrants were issued by NORTH CAROLINA (check NC State Archives & TSLA Tennessee Land Grants)!',
            '1790, 1800, and 1810 Federal Censuses for Tennessee are largely lost (except Rutherford/Grainger partials in 1810); use county tax lists.',
        ],
    },
    {
        'code': 'NC',
        'aliases': ['NORTH CAROLINA'],
        'jurisdiction': 'North Carolina (United States)',
        'summary': 'Piedmont/Mountain mother counties (Anson, Rowan, Orange, Tryon) + lost 1777–1790 Tennessee counties + 1772 NC-SC border shift.',
        'mother_county_chains': [
            {
                'chain_name': 'North Carolina Piedmont & Western Mother Counties',
                'timeline': [
                    '1750: Anson County (from Bladen — covered western NC to the Mississippi!)',
                    '1752: Orange County (from Bladen/Granville/Johnston)',
                    '1753: Rowan County (from Anson — huge Moravian/German/Scots-Irish mother county: Surry 1770, Burke 1777, Iredell 1788, Davidson 1822)',
                    '1762: Mecklenburg County (from Anson)',
                    '1768: Tryon County (from Mecklenburg — ABOLISHED 1779 -> split into Lincoln & Rutherford; southern portion went to South Carolina in 1772 boundary survey!)',
                ],
            },
        ],
        'key_counties': ['Anson', 'Rowan', 'Orange', 'Mecklenburg', 'Tryon', 'Lincoln', 'Rutherford', 'Surry', 'Burke', 'Granville', 'Bladen'],
        'warnings': [
            'Tryon County, NC (1768–1779) was abolished in 1779 (named after Royal Governor William Tryon); its southern strip became York, Spartanburg, Union, and Cherokee counties in SOUTH CAROLINA in 1772!',
            'Western NC land grants before 1796 may actually lie in present-day Tennessee.',
        ],
    },
    {
        'code': 'NY',
        'aliases': ['NEW YORK'],
        'jurisdiction': 'New York (United States)',
        'summary': '1683 original 12 counties + 1772 Tryon/Charlotte -> Montgomery/Washington + massive Ontario/Genesee western land tracts + VT New Hampshire Grants dispute.',
        'mother_county_chains': [
            {
                'chain_name': 'Upstate & Western New York Expansion',
                'timeline': [
                    '1683: Original 12 (incl. Albany — covered all upstate & western NY + VT!)',
                    '1772: Tryon County (Mohawk Valley -> renamed Montgomery 1784) & Charlotte County (renamed Washington 1784); Cumberland & Gloucester (ceded to Vermont 1790!)',
                    '1789: Ontario County (from Montgomery — covered all western NY!)',
                    '1791: Herkimer, Otsego & Tioga (from Montgomery)',
                    '1802: Genesee County (from Ontario — mother of Niagara/Erie/Chautauqua/Cattaraugus)',
                    '1898: Greater New York consolidation (Kings/Brooklyn, Queens, Richmond/Staten Island, Bronx into NYC; Nassau split from Queens 1899)',
                ],
            },
        ],
        'key_counties': ['Albany', 'Tryon', 'Montgomery', 'Charlotte', 'Washington', 'Ontario', 'Herkimer', 'Otsego', 'Tioga', 'Genesee', 'Queens', 'Nassau', 'Kings'],
        'warnings': [
            'Pre-1784 records for the Mohawk Valley are indexed under "Tryon County" (renamed Montgomery); Lake Champlain/Upper Hudson under "Charlotte County" (renamed Washington).',
            'Before 1791, New York claimed Vermont as Cumberland and Gloucester counties (check both NY & VT!).',
            'New York State civil vital registration began ~1880/1881 (NYC earlier: 1866+); check New York State Censuses (1855, 1865, 1875, 1892, 1905, 1915, 1925)!',
        ],
    },
    {
        'code': 'ND',
        'aliases': ['SD', 'NORTH DAKOTA', 'SOUTH DAKOTA', 'DAKOTA TERRITORY'],
        'jurisdiction': 'North & South Dakota (Dakota Territory, 1861–1889)',
        'summary': 'Before 2 Nov 1889, ND and SD were a single Dakota Territory (which also briefly included Montana & Wyoming until 1864/1868!).',
        'mother_county_chains': [
            {
                'chain_name': 'Dakota Territory Evolution',
                'timeline': [
                    '1849–1858: Eastern Dakotas were part of Minnesota Territory (eastern ND/SD) & Nebraska Territory (western SD/ND)',
                    '1861: Dakota Territory created (initially included MT & WY!)',
                    '1868: Dakota Territory reduced to modern ND + SD (1870 & 1880 Federal Censuses & 1885 Territorial Census cover both as "Dakota Territory")',
                    '2 Nov 1889: Split into North Dakota (39th) & South Dakota (40th)',
                ],
            },
        ],
        'key_counties': ['Pembina', 'Cass', 'Burleigh', 'Yankton', 'Minnehaha', 'Lawrence', 'Pennington'],
        'warnings': [
            '1860 US Census for eastern Dakotas (Pembina / Red River Valley) is enumerated inside "Dakota (unorganized)" or Minnesota; 1870 & 1880 are indexed as "Dakota Territory".',
            'Many Dakota county names shifted or disappeared (e.g., Todd, Pratt, Gregory, Pembina shrinking); check Bureau of Land Management (GLORecords) homestead files by Meridian/Township/Range.',
        ],
    },
    {
        'code': 'OH',
        'aliases': ['OHIO'],
        'jurisdiction': 'Ohio (United States)',
        'summary': 'Northwest Territory (1788) -> unique mosaic of federal/state land surveys (Virginia Military District, Connecticut Western Reserve, Symmes Purchase, Congress Lands).',
        'mother_county_chains': [
            {
                'chain_name': 'Northwest Territory Mother Counties',
                'timeline': [
                    '1788: Washington County (Marietta — first Northwest Territory county, covered eastern half of Ohio)',
                    '1790: Hamilton County (Cincinnati — covered SW Ohio)',
                    '1796: Wayne County (Detroit — covered northern Ohio, Michigan & NW Indiana!)',
                    '1797: Adams & Jefferson Counties; 1800: Trumbull (entire Connecticut Western Reserve!)',
                    '1 Mar 1803: Ohio statehood (17 counties)',
                ],
            },
        ],
        'key_counties': ['Washington', 'Hamilton', 'Wayne', 'Adams', 'Jefferson', 'Trumbull', 'Ross', 'Cuyahoga', 'Franklin'],
        'warnings': [
            'Early Cleveland/NE Ohio deeds (1800–1810) sit in Trumbull County (Warren) and earlier Connecticut Land Company files in Hartford, CT!',
            'Virginia Military District (between Scioto & Little Miami Rivers) deeds/warrants tie back to Virginia Revolutionary War bounty records.',
        ],
    },
    {
        'code': 'GA',
        'aliases': ['GEORGIA'],
        'jurisdiction': 'Georgia (United States)',
        'summary': '1758–1777 Colonial Parishes -> 1777 original 8 counties -> famous 1805–1832 Georgia Land Lotteries opening Creek and Cherokee lands.',
        'mother_county_chains': [
            {
                'chain_name': 'Georgia Parishes -> 1777 Counties -> Lottery Counties',
                'timeline': [
                    '1758–1777: 12 Colonial Parishes (Christ Church, St. Paul, St. George, etc.)',
                    '1777: 8 Original Counties (Burke, Camden, Chatham, Effingham, Glynn, Liberty, Richmond, Wilkes)',
                    '1805–1832: 6 Land Lotteries distributed western Creek & Cherokee lands (original huge Wilkinson, Baldwin, Wayne, Early, Irwin, Hall, Habersham, Cherokee counties!)',
                    '1831: Original Cherokee County covered ALL of NW Georgia before splitting into 10 counties in Dec 1832',
                ],
            },
        ],
        'key_counties': ['Wilkes', 'Chatham', 'Richmond', 'Burke', 'Cherokee', 'Baldwin', 'Wilkinson', 'Irwin', 'Early', 'Hall', 'Campbell', 'Milton'],
        'warnings': [
            'Campbell County (1828–1931) and Milton County (1857–1931) merged into Fulton County (Atlanta) on 1 Jan 1932!',
            'Watch Georgia\'s 40+ "burned counties" (many deeds re-recorded in surrounding parent/daughter counties or Georgia Archives).',
        ],
    },
    {
        'code': 'TX',
        'aliases': ['TEXAS'],
        'jurisdiction': 'Texas (United States)',
        'summary': 'Spanish/Mexican municipalities -> 1836 Republic of Texas 23 original counties -> huge frontier counties (Bexar, Red River, Fannin, Nacogdoches) split across West Texas.',
        'mother_county_chains': [
            {
                'chain_name': 'Republic of Texas Mother Counties',
                'timeline': [
                    '1824–1836: Coahuila y Tejas municipalities (San Felipe de Austin, Nacogdoches, Bexar, Goliad)',
                    '1836: 23 Original Republic Counties (Bexar covered almost all West Texas & Panhandle; Red River & Fannin covered North Texas)',
                    '1845: Texas statehood; Greer County dispute with Oklahoma settled 1896 (awarded to OK)',
                ],
            },
        ],
        'key_counties': ['Bexar', 'Nacogdoches', 'Red River', 'Fannin', 'Harris', 'Travis', 'Austin', 'Robertson', 'Milam'],
        'warnings': [
            'Greer County, Texas (1860–1896) became Greer, Harmon, Jackson, and part of Beckham counties in OKLAHOMA in 1896 (1900+ OK census!).',
            'Spanish/Mexican-era land grants & Republic Headright certificates sit at the Texas General Land Office (GLO Austin).',
        ],
    },
    {
        'code': 'UK',
        'aliases': ['GB', 'EN', 'ENGLAND', 'WALES', 'GREAT BRITAIN'],
        'jurisdiction': 'England & Wales (1974 Local Government Act & 1965 Greater London)',
        'summary': 'The Local Government Act 1972 (effective 1 April 1974) radically redrew England & Wales county boundaries—NEVER search 19th-century parish/GRO records by post-1974 counties alone!',
        'mother_county_chains': [
            {
                'chain_name': 'Major 1965 & 1974 English & Welsh County Boundary Overhauls',
                'timeline': [
                    'Yorkshire (pre-1974): Divided into East Riding, North Riding, and West Riding -> 1974 split into North Yorkshire, South Yorkshire, West Yorkshire, Humberside (abolished 1996), and Cleveland (abolished 1996)',
                    'Cumbria (1974): Created by merging historic Cumberland + Westmorland + Furness (detached from Lancashire!) + Sedbergh (from West Riding)',
                    'Middlesex (abolished 1965): Most of historic Middlesex became Greater London (alongside parts of Surrey, Kent, Essex, Hertfordshire)',
                    'Rutland (1974–1997): Absorbed into Leicestershire (restored as unitary authority 1997)',
                    'Huntingdonshire (1974): Absorbed into Cambridgeshire (also Soke of Peterborough from Northamptonshire)',
                    'Herefordshire & Worcestershire (1974–1998): Merged into "Hereford and Worcester" (split back 1998)',
                    'Avon (1974–1996): Carved out of Gloucestershire & Somerset around Bristol/Bath (abolished 1996)',
                    'Monmouthshire (1536–1974 ambiguity): Frequently listed in England in historic censuses/indexes before becoming Gwent (Wales) in 1974',
                    'Wales (1974 & 1996): 13 historic counties (Glamorgan, Carmarthenshire, Denbighshire, etc.) -> 8 preserved counties (1974: Clwyd, Dyfed, Gwent, Gwynedd, Powys, South/Mid/West Glamorgan) -> 22 unitary councils (1996)',
                ],
            },
        ],
        'key_counties': ['Yorkshire', 'West Riding', 'North Riding', 'East Riding', 'Cumberland', 'Westmorland', 'Cumbria', 'Lancashire', 'Middlesex', 'Greater London', 'Rutland', 'Huntingdonshire', 'Herefordshire', 'Worcestershire', 'Avon', 'Humberside', 'Cleveland', 'Monmouthshire', 'Glamorgan'],
        'warnings': [
            '1837+ England & Wales Civil Registration (GRO) is organized by Registration District (Poor Law Union), which routinely crossed historic county lines (e.g., Todmorden RD spanned Lancashire & Yorkshire)!',
            'Always distinguish Historic/Ancient County (pre-1974 genealogy standard) from Administrative County (1889–1974) and Ceremonial/Post-1974 County.',
            'For London (pre-1889 County of London / pre-1965 Greater London), search Middlesex (north of Thames, except City of London), Surrey (Southwark/Lambeth/Wandsworth), Kent (Greenwich/Woolwich), and Essex (West/East Ham).',
        ],
    },
    {
        'code': 'SC',
        'aliases': ['SCOTLAND'],
        'jurisdiction': 'Scotland (1975 Local Government Act & Historic Shires)',
        'summary': 'Scotland reorganized 33 historic counties into 9 Regions + 3 Islands (16 May 1975), then 32 Council Areas (1996); genealogy indexes still use the 33 historic counties & parishes.',
        'mother_county_chains': [
            {
                'chain_name': '1975 & 1996 Scottish Reorganization Highlights',
                'timeline': [
                    'Pre-1975: 33 Historic Counties / Shires (Lanarkshire, Midlothian/Edinburghshire, Renfrewshire, Ayrshire, Aberdeenshire, Fife, Perthshire, Inverness-shire, etc.)',
                    '1975–1996: 9 Regions (Strathclyde, Lothian, Grampian, Tayside, Central, Fife, Borders, Dumfries & Galloway, Highland) + 3 Islands',
                    '1996–present: 32 Unitary Council Areas (e.g., Glasgow City, City of Edinburgh, Aberdeenshire, Highland, Argyll & Bute)',
                    'Note Ross & Cromarty (merged 1889), Nairnshire/Morayshire (Elginshire), Kincardineshire, Kirkcudbrightshire, Wigtownshire, Peeblesshire, Selkirkshire, Roxburghshire, Berwickshire',
                ],
            },
        ],
        'key_counties': ['Lanarkshire', 'Midlothian', 'Strathclyde', 'Lothian', 'Grampian', 'Tayside', 'Ayrshire', 'Fife', 'Aberdeenshire', 'Perthshire', 'Inverness-shire', 'Ross and Cromarty', 'Morayshire', 'Elginshire'],
        'warnings': [
            'ScotlandsPeople statutory registers (1855+) and Old Parish Registers (OPRs, pre-1855) are indexed by HISTORIC COUNTY and REGISTRATION DISTRICT/PARISH—never search OPRs by "Strathclyde" or "Lothian"!',
            'Pre-1823 Scottish Commissariot testaments (wills) follow medieval diocesan boundaries rather than shire borders.',
        ],
    },
    {
        'code': 'IE',
        'aliases': ['NI', 'IRELAND', 'NORTHERN IRELAND'],
        'jurisdiction': 'Ireland & Northern Ireland (6-Level Geographic Hierarchy)',
        'summary': 'Irish genealogy requires navigating 6 overlapping administrative layers—Townland, Civil Parish / Catholic Parish, Barony, Poor Law Union (PLU), County, and Province—whose borders do NOT align.',
        'mother_county_chains': [
            {
                'chain_name': 'Ireland\'s 6-Level Hierarchy & Cross-Border Traps',
                'timeline': [
                    '1. Townland (~61,000 tiny rural land divisions, avg ~325 acres): Fundamental rural address unit in Griffith\'s Valuation, Tithe Applotment & 1901/1911 censuses!',
                    '2. Civil Parish (~2,500) vs. Catholic Parish (~1,080): Civil parishes match medieval/Church of Ireland boundaries; Catholic parishes are often larger or differently named (e.g., Civil Parish "Devenish" vs Catholic Parish "Derrygonnelly")!',
                    '3. Barony (~331): Medieval feudal divisions used in Griffith\'s Valuation (1847–1864) and Down Survey.',
                    '4. Poor Law Union (PLU / Superintendent Registrar\'s District, 1838+): 130–163 market-town districts used as CIVIL REGISTRATION DISTRICTS (1845/1864+); routinely crossed county borders!',
                    '5. County (32 historic counties; Tipperary split North/South Ridings for admin 1838–2014; King\'s -> Offaly & Queen\'s -> Laois in 1922)',
                    '6. Province (4: Ulster [9], Leinster [12], Munster [6], Connacht [5])',
                    'Northern Ireland 1973/2015: 6 NI counties replaced for local council governance by 26 districts (1973) -> 11 districts (2015), though 6 counties remain standard for genealogy',
                ],
            },
        ],
        'key_counties': ['Fermanagh', 'Donegal', 'Tyrone', 'Wexford', 'Antrim', 'Armagh', 'Down', 'Londonderry', 'Derry', 'Cavan', 'Monaghan', 'Cork', 'Dublin', 'Galway', 'Mayo', 'Tipperary', 'Offaly', 'Laois'],
        'warnings': [
            'PLU / Registration District Trap: An ancestor born in County Tyrone (e.g. near Strabane or Enniskillen/Irvinestown) or County Wexford/Wicklow may have their 1864+ birth registered in a neighboring county\'s Poor Law Union!',
            'Townland disambiguation: Identical townland names (e.g., Ballymore, Lisnaskea, Kilmore) repeat dozens of times across Ireland—always anchor by Townland + Civil Parish + Barony + County.',
            'Pre-1922 name shifts: King\'s County = Offaly, Queen\'s County = Laois, Queenstown = Cobh, Kingstown = Dún Laoghaire, Maryborough = Portlaoise, Parsonstown = Birr.',
        ],
    },
]


def _search_county_entry(entry: dict, q_fold: str) -> bool:
    parts = [
        entry['code'],
        ' '.join(entry['aliases']),
        entry['jurisdiction'],
        entry['summary'],
        ' '.join(entry['key_counties']),
        ' '.join(entry['warnings']),
    ]
    for ch in entry['mother_county_chains']:
        parts.append(ch['chain_name'])
        parts.extend(ch['timeline'])
    return q_fold in fold_text(' | '.join(parts))


def cmd_county_boundary_warning(args: argparse.Namespace) -> dict:
    if args.list:
        listing = [
            {
                'code': e['code'],
                'aliases': e['aliases'],
                'jurisdiction': e['jurisdiction'],
                'summary': e['summary'],
            }
            for e in COUNTY_BOUNDARY_DB
        ]
        return {
            'command': 'county-boundary-warning',
            'mode': 'list',
            'total_jurisdictions': len(listing),
            'jurisdictions': listing,
        }

    if not args.state and not args.county:
        raise ValueError('Specify --list, --state <code/name>, or --county <name>.')

    candidates = COUNTY_BOUNDARY_DB
    if args.state:
        st_q = args.state.strip().upper()
        matched_state = [
            e for e in COUNTY_BOUNDARY_DB
            if e['code'] == st_q or st_q in [a.upper() for a in e['aliases']]
        ]
        if not matched_state:
            # Allow substring match on jurisdiction name as friendly fallback
            st_fold = fold_text(args.state)
            matched_state = [e for e in COUNTY_BOUNDARY_DB if st_fold in fold_text(e['jurisdiction'])]
        if not matched_state:
            avail = ', '.join(e['code'] for e in COUNTY_BOUNDARY_DB)
            raise ValueError(f'No boundary profile for state {args.state!r}. Available codes: {avail}')
        candidates = matched_state

    if args.county:
        c_fold = fold_text(args.county.strip())
        county_matches = []
        for e in candidates:
            if _search_county_entry(e, c_fold):
                # Highlight specific matching timeline lines / warnings
                matching_lines = []
                for ch in e['mother_county_chains']:
                    for line in ch['timeline']:
                        if c_fold in fold_text(line):
                            matching_lines.append(line)
                for w in e['warnings']:
                    if c_fold in fold_text(w):
                        matching_lines.append(w)
                item = dict(e)
                item['county_query'] = args.county
                item['matching_highlights'] = matching_lines
                county_matches.append(item)
        return {
            'command': 'county-boundary-warning',
            'mode': 'county-lookup',
            'state_filter': args.state,
            'county_query': args.county,
            'count': len(county_matches),
            'results': county_matches,
        }

    return {
        'command': 'county-boundary-warning',
        'mode': 'state-lookup',
        'state_query': args.state,
        'count': len(candidates),
        'results': candidates,
    }


# ---------------------------------------------------------------------------
# Argument Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Historical Geopolitics, Place-Name Exonym & Boundary-Shift Resolver CLI',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. wikidata-place
    p_wd = sub.add_parser(
        'wikidata-place',
        help='Resolve place names & 18+ historical/genealogical exonyms via Wikidata MediaWiki API',
    )
    p_wd.add_argument('--place', required=True, help='Place name to search (e.g. "Lviv", "Strasbourg", "Lemberg")')
    p_wd.add_argument('--lang', default='en', help='Search language code (default: en)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max search entities (1-20, default: 5)')
    p_wd.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 2. nominatim-place
    p_nom = sub.add_parser(
        'nominatim-place',
        help='Geocode & inspect modern admin hierarchy + multilingual namedetails via OSM Nominatim',
    )
    p_nom.add_argument('--place', required=True, help='Place or address query (e.g. "Eboli, Italy")')
    p_nom.add_argument('--country-code', default='', help='Optional ISO 3166-1alpha2 filter (e.g. "it", "pl")')
    p_nom.add_argument('--limit', type=int, default=5, help='Max results (1-20, default: 5)')
    p_nom.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 3. gnd-place
    p_gnd = sub.add_parser(
        'gnd-place',
        help='Query lobid.org DNB GND PlaceOrGeographicName authority records & historical variants',
    )
    p_gnd.add_argument('--place', required=True, help='Historical or modern place name (e.g. "Breslau")')
    p_gnd.add_argument('--limit', type=int, default=5, help='Max results (1-20, default: 5)')
    p_gnd.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 4. border-shift-timeline
    p_bst = sub.add_parser(
        'border-shift-timeline',
        help='Query 20 shifting borderlands with sovereignty timelines, record languages & split-archive warnings',
    )
    p_bst.add_argument('--region', default=None, help='Region slug (e.g. "galicia", "alsace-lorraine")')
    p_bst.add_argument('--search', default=None, help='Keyword/city search (e.g. "Czernowitz", "Pressburg")')
    p_bst.add_argument('--list', action='store_true', help='List all 20 shifting borderland profiles')
    p_bst.add_argument('--year', type=int, default=None, help='Optional target year (e.g. 1895) to isolate ruling empire & language')
    p_bst.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 5. county-boundary-warning
    p_cbw = sub.add_parser(
        'county-boundary-warning',
        help='Inspect US mother-county/state splits, UK 1974/75 county reorgs & Irish PLU/townland hierarchies',
    )
    p_cbw.add_argument('--state', default=None, help='2-letter state/region code (e.g. PA, VA, WV, ME, UK, SC, IE)')
    p_cbw.add_argument('--county', default=None, help='County/riding/barony name (e.g. "Yorkshire", "Augusta", "Tryon")')
    p_cbw.add_argument('--list', action='store_true', help='List all supported state/jurisdiction boundary profiles')
    p_cbw.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 6. pleiades-place (LIVE Pleiades Ancient/Historical Place JSON)
    p_pl = sub.add_parser(
        'pleiades-place',
        help='LIVE lookup of a Pleiades ancient/historical place JSON record (ancient names, coordinates, attestations & periods)',
    )
    p_pl.add_argument('--id', required=True, help='Numeric Pleiades place ID (e.g., 687928 for Jerusalem, 423025 for Rome, 579885 for Athens)')
    p_pl.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    return parser


def cmd_pleiades_place(args: argparse.Namespace) -> dict:
    pid = re.sub(r'\D+', '', str(args.id))
    if not pid:
        raise ValueError('Provide a numeric Pleiades place ID (e.g., 687928)')
    url = f'https://pleiades.stoa.org/places/{pid}/json'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    names = [
        {
            'romanized': n.get('romanized'),
            'attested': n.get('attested'),
            'language': n.get('nameLanguage'),
            'start': n.get('start'),
            'end': n.get('end'),
        }
        for n in (payload.get('names') or [])[:30]
    ]
    return {
        'tool': 'pleiades-place',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'pleiades_id': pid,
        'title': payload.get('title'),
        'description': payload.get('description'),
        'repr_point': payload.get('reprPoint'),
        'place_types': payload.get('placeTypes') or [],
        'historical_names': names,
        'uri': payload.get('uri') or f'https://pleiades.stoa.org/places/{pid}',
        'companion_historical_gazetteers': [
            'Newberry Atlas of Historical County Boundaries (US 1629-2000 polygons): https://digital.newberry.org/ahcb/',
            'World Historical Gazetteer (Reconciliation API v0.2, free token): https://whgazetteer.org/',
            'GeoNames Bulk Gazetteer Dump (12M+ places & 15M+ exonyms): https://download.geonames.org/export/dump/',
        ],
    }


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'wikidata-place':
            data = cmd_wikidata_place(args)
        elif args.command == 'nominatim-place':
            data = cmd_nominatim_place(args)
        elif args.command == 'gnd-place':
            data = cmd_gnd_place(args)
        elif args.command == 'border-shift-timeline':
            data = cmd_border_shift_timeline(args)
        elif args.command == 'county-boundary-warning':
            data = cmd_county_boundary_warning(args)
        elif args.command == 'pleiades-place':
            data = cmd_pleiades_place(args)
        else:
            raise ValueError(f'Unknown command: {args.command}')
        write_output(data, args.output)
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
