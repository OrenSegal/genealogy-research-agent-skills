#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Celtic Britain & Brittany Genealogy.

Covers Scottish Highlands & Hebrides (Gàidhealtachd), Wales (Cymru),
Cornwall (Kernow), Isle of Man (Ellan Vannin), and Brittany (Breizh).

Live verified HTTP 200 API subcommands:
  uk-gazette-celtic    Query The Gazette (London & Edinburgh, 1665-present) JSON API
                       scoped to Highland estates/regiments, Welsh estates/mines,
                       Cornish mining/stannary notices, and Isle of Man notices
  dnb-celtic           Query Dictionary of National Biography (1885-1900 & Supplements)
                       via English Wikisource MediaWiki API
  wikidata-celtic      Resolve Celtic parishes, glens, townships & islands across
                       gd, cy, kw, gv, br, and en + P625 coordinates via Wikidata API
  ia-celtic-diaspora   Query Internet Archive primary volumes scoped to Highland
                       Clearances, Cape Breton/NS, Welsh Patagonia, Cornish mining,
                       Manx & Breton diaspora records

Deterministic onomastic, diaspora-bridge & archival routing tools:
  decode-celtic-names              Decode Welsh ap/ab/ferch mutations, Scottish Gaelic
                                   given names & sloinneadh, Manx Qu/K/C Mac-drops,
                                   Cornish Tre/Pol/Pen & Breton Ker-/Plou- names
  highland-clearance-and-mining-bridge
                                   Map Highland estates/islands, Welsh coal/slate
                                   counties & Cornish parishes to global diaspora hubs
  route-celtic                     Deep 6-topic archival & anti-myth router with explicit
                                   VERIFIED vs DOCUMENTED source grading

Stdlib-only, cross-process fcntl 1 req/s rate limit (/tmp/celtic_britain_ratelimit.lock),
explicit User-Agent, UTF-8 JSON output.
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
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/celtic_britain_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'CelticBritainGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)

GAZETTE_URL = 'https://www.thegazette.co.uk/all-notices/notice/data.json'
WIKISOURCE_API_URL = 'https://en.wikisource.org/w/api.php'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'


# ---------------------------------------------------------------------------
# HTTP / Rate Limiting / Text Utilities
# ---------------------------------------------------------------------------

def rate_limited_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> str:
    """Perform an HTTP GET with cross-process fcntl 1 req/s rate limiting and backoff."""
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
                return resp.read().decode('utf-8', errors='replace')
        except urllib_error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            body = ''
            try:
                body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(e.reason)
            raise RuntimeError(f'HTTP {e.code} for {url}: {body}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {e}') from e
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
) -> dict[str, Any]:
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    text = rate_limited_get(url, headers=hdrs, timeout=timeout)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise RuntimeError(f'Expected JSON object from {url}')
    return data


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', text, flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    return re.sub(r'\s+', ' ', html_lib.unescape(cleaned)).strip()


def fold_diacritics(text: str) -> str:
    nfd = unicodedata.normalize('NFD', text)
    return ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')


def norm_key(text: str) -> str:
    s = fold_diacritics(text).lower().strip()
    s = re.sub(r'[^a-z0-9\s-]', '', s)
    return re.sub(r'\s+', ' ', s).strip()


# ---------------------------------------------------------------------------
# 1. Live HTTP 200 API: Official UK Gazettes (London & Edinburgh)
# ---------------------------------------------------------------------------

GAZETTE_REGION_TERMS: dict[str, str] = {
    'all': '',
    'highlands': 'Highland',
    'wales': 'Wales',
    'cornwall': 'Cornwall',
    'isle-of-man': 'Isle of Man',
}

GAZETTE_TOPIC_TERMS: dict[str, str] = {
    'all': '',
    'estates-probate': 'deceased',
    'highland-regiments': 'Highlanders',
    'mining-stannary': 'Stannaries',
    'bankruptcy-insolvency': 'bankrupt',
    'name-change': 'surname',
}


def cmd_uk_gazette_celtic(args: argparse.Namespace) -> dict[str, Any]:
    raw_query = args.query.strip()
    if not raw_query:
        raise ValueError('Provide --query for uk-gazette-celtic.')

    ed = (args.edition or 'all').strip().lower()
    ed_map = {
        'all': '',
        'london': 'London',
        'edinburgh': 'Edinburgh',
    }
    if ed not in ed_map:
        raise ValueError(f'Invalid edition {args.edition!r}; choose all, london, or edinburgh.')

    tokens = [raw_query]
    reg_term = GAZETTE_REGION_TERMS.get(args.region, '')
    if reg_term and reg_term.lower() not in raw_query.lower():
        tokens.append(reg_term)
    topic_term = GAZETTE_TOPIC_TERMS.get(args.topic, '')
    if topic_term and topic_term.lower() not in raw_query.lower():
        tokens.append(topic_term)

    effective_query = ' '.join(tokens)
    limit = min(max(args.limit, 1), 100)
    page = max(args.page, 1)

    params: dict[str, str] = {
        'text': effective_query,
        'results-page-size': str(limit),
        'results-page': str(page),
    }
    if ed_map[ed]:
        params['edition'] = ed_map[ed]
    if args.start_year:
        params['start-publish-date'] = f'{args.start_year:04d}-01-01'
    if args.end_year:
        params['end-publish-date'] = f'{args.end_year:04d}-12-31'

    url = f'{GAZETTE_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    entries = raw.get('entry') or []
    if isinstance(entries, dict):
        entries = [entries]

    records: list[dict[str, Any]] = []
    for e in entries[:limit]:
        links = e.get('link') or []
        if isinstance(links, dict):
            links = [links]
        pdf_url = ''
        for lk in links:
            href = lk.get('@href', '')
            if href.endswith('.pdf'):
                pdf_url = href if href.startswith('http') else f'https://www.thegazette.co.uk{href}'
                break
        records.append({
            'id': e.get('id'),
            'title': e.get('title'),
            'published': e.get('published'),
            'updated': e.get('updated'),
            'pdf_url': pdf_url,
            'snippet': strip_html(e.get('content'))[:600],
        })

    return {
        'source': 'The Gazette Official JSON API (London 1665+, Edinburgh 1699+)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'query': raw_query,
        'effective_query': effective_query,
        'edition': ed,
        'region': args.region,
        'topic': args.topic,
        'date_filter': {
            'start_year': args.start_year,
            'end_year': args.end_year,
        },
        'total_found': int(raw.get('f:total', len(records)) or 0),
        'page': page,
        'returned': len(records),
        'coverage_note': (
            'Edinburgh Gazette (1699+) covers Scottish sequestrations, Highland estates, '
            'crofters/commissioners, and Scottish regimental notices; London Gazette (1665+) '
            'covers Wales, Cornwall (incl. Stannary Court mining cost-books/windings-up), '
            'Isle of Man crown appointments/estates, and British military commissions.'
        ),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP 200 API: English Wikisource Dictionary of National Biography
# ---------------------------------------------------------------------------

DNB_REGION_KEYWORDS: dict[str, str] = {
    'all': '',
    'scotland-highland': 'Highland',
    'wales': 'Wales',
    'cornwall': 'Cornwall',
    'isle-of-man': 'Man',
    'brittany': 'Brittany',
}


def _fetch_wikisource_dnb_text(page_title: str, max_chars: int = 2400) -> str:
    url = f'{WIKISOURCE_API_URL}?' + urllib_parse.urlencode({
        'action': 'parse',
        'page': page_title,
        'prop': 'text',
        'format': 'json',
    })
    raw = rate_limited_get_json(url)
    html_body = raw.get('parse', {}).get('text', {}).get('*', '')
    txt = strip_html(html_body)
    marker = re.search(r'\b(18\d\d|19\d\d)\s+([A-Z][^\s]+\s+){1,4}', txt)
    if marker and marker.start() < 400:
        txt = txt[marker.start():]
    return txt[:max_chars]


def cmd_dnb_celtic(args: argparse.Namespace) -> dict[str, Any]:
    if args.page_title.strip():
        title = args.page_title.strip()
        text = _fetch_wikisource_dnb_text(title, max_chars=args.extract_chars)
        return {
            'source': 'Dictionary of National Biography (1885-1900 & Supplements, Wikisource API)',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'page_title': title,
            'url': 'https://en.wikisource.org/wiki/' + urllib_parse.quote(title.replace(' ', '_')),
            'extract': text,
        }

    q = args.query.strip()
    if not q:
        raise ValueError('Provide --query or --page-title for dnb-celtic.')

    reg_kw = DNB_REGION_KEYWORDS.get(args.region, '')
    parts = q.split()
    queries_to_try: list[str] = []
    if len(parts) == 2 and ',' not in q:
        inverted = f'{parts[1]}, {parts[0]}'
        queries_to_try.append(f'intitle:"Dictionary of National Biography" intitle:"{inverted}"')
    if reg_kw and reg_kw.lower() not in q.lower():
        queries_to_try.append(f'intitle:"Dictionary of National Biography" {q} {reg_kw}')
    queries_to_try.append(f'intitle:"Dictionary of National Biography" {q}')

    seen_titles: set[str] = set()
    merged_hits: list[dict[str, Any]] = []
    total_hits = 0
    last_url = ''
    fetch_cap = min(max(args.limit * 2, 10), 30)

    for srsearch in queries_to_try:
        params = {
            'action': 'query',
            'list': 'search',
            'srsearch': srsearch,
            'srlimit': str(fetch_cap),
            'format': 'json',
        }
        url = f'{WIKISOURCE_API_URL}?{urllib_parse.urlencode(params)}'
        last_url = url
        raw = rate_limited_get_json(url)
        total_hits = max(
            total_hits,
            int(raw.get('query', {}).get('searchinfo', {}).get('totalhits', 0) or 0),
        )
        for h in raw.get('query', {}).get('search') or []:
            title = str(h.get('title', ''))
            if re.search(r'/Vol\s+\d+\b', title, re.I):
                continue
            if title and title not in seen_titles:
                seen_titles.add(title)
                merged_hits.append(h)

    limit = min(max(args.limit, 1), 25)
    records: list[dict[str, Any]] = []
    for idx, h in enumerate(merged_hits[:limit]):
        title = str(h.get('title', ''))
        rec: dict[str, Any] = {
            'title': title,
            'pageid': h.get('pageid'),
            'wordcount': h.get('wordcount'),
            'url': 'https://en.wikisource.org/wiki/' + urllib_parse.quote(title.replace(' ', '_')),
            'snippet': strip_html(h.get('snippet', '')),
        }
        if args.fetch_extract and idx == 0 and title:
            rec['extract'] = _fetch_wikisource_dnb_text(title, max_chars=args.extract_chars)
        records.append(rec)

    return {
        'source': 'Dictionary of National Biography (1885-1900 & Supplements, Wikisource API)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': last_url,
        'query': q,
        'region': args.region,
        'total_hits': total_hits or len(records),
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: Wikidata Celtic Place & Language Resolver (MediaWiki API)
# ---------------------------------------------------------------------------

CELTIC_LANGS = ('en', 'gd', 'cy', 'kw', 'gv', 'br', 'sco', 'fr')
# Bounding box covering Scotland, Wales, Cornwall, Isle of Man, and Brittany
# Lat: 47.0 (southern Brittany) to 61.0 (Shetland/Hebrides)
# Lon: -8.7 (Outer Hebrides/St Kilda) to 1.0 (eastern Scotland/Brittany border)
CELTIC_BBOX_LAT = (47.0, 61.0)
CELTIC_BBOX_LON = (-8.7, 1.0)


def _extract_claim_qids(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'wikibase-entityid':
            qid = dv.get('value', {}).get('id')
            if qid:
                out.append(str(qid))
    return out


def _extract_claim_strings(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'string' and isinstance(dv.get('value'), str):
            out.append(dv['value'])
    return out


def _extract_coord(claims: dict[str, Any]) -> dict[str, float] | None:
    for c in claims.get('P625', []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'globecoordinate':
            val = dv.get('value', {})
            lat = val.get('latitude')
            lon = val.get('longitude')
            if lat is not None and lon is not None:
                return {'latitude': float(lat), 'longitude': float(lon)}
    return None


def _in_celtic_bbox(coords: dict[str, float] | None) -> bool:
    if not coords:
        return False
    lat = coords['latitude']
    lon = coords['longitude']
    return (
        CELTIC_BBOX_LAT[0] <= lat <= CELTIC_BBOX_LAT[1]
        and CELTIC_BBOX_LON[0] <= lon <= CELTIC_BBOX_LON[1]
    )


def _pick_label(entity: dict[str, Any], langs: tuple[str, ...]) -> str | None:
    labels = entity.get('labels', {})
    for lang in langs:
        if lang in labels and labels[lang].get('value'):
            return str(labels[lang]['value'])
    for val in labels.values():
        if isinstance(val, dict) and val.get('value'):
            return str(val['value'])
    return None


def _pick_desc(entity: dict[str, Any], langs: tuple[str, ...]) -> str | None:
    descs = entity.get('descriptions', {})
    for lang in langs:
        if lang in descs and descs[lang].get('value'):
            return str(descs[lang]['value'])
    for val in descs.values():
        if isinstance(val, dict) and val.get('value'):
            return str(val['value'])
    return None


def cmd_wikidata_celtic(args: argparse.Namespace) -> dict[str, Any]:
    query = args.query.strip()
    if not query:
        raise ValueError('Provide --query for wikidata-celtic.')

    lang = (args.language or 'en').strip() or 'en'
    limit = min(max(args.limit, 1), 15)
    search_limit = min(25, max(limit * 4, 15))

    search_params = urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': query,
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'format': 'json',
        'limit': str(search_limit),
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    sdata = rate_limited_get_json(search_url)
    hits = sdata.get('search', [])
    qids = [str(h['id']) for h in hits if isinstance(h, dict) and h.get('id')]

    if not qids:
        return {
            'source': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'query': query,
            'language': lang,
            'query_urls': [search_url],
            'returned': 0,
            'results': [],
        }

    lang_list = '|'.join(dict.fromkeys((lang,) + CELTIC_LANGS))
    ent_params = urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids[:25]),
        'languages': lang_list,
        'props': 'labels|aliases|descriptions|claims|sitelinks',
        'format': 'json',
    })
    ent_url = f'{WIKIDATA_API_URL}?{ent_params}'
    edata = rate_limited_get_json(ent_url)
    entities = edata.get('entities', {})

    ref_qids: set[str] = set()
    for qid in qids[:25]:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P31', 'P131', 'P17', 'P279'):
            ref_qids.update(_extract_claim_qids(claims, prop)[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:60]
    if ref_list:
        ref_params = urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': 'en|gd|cy|kw|gv|br|fr',
            'props': 'labels',
            'format': 'json',
        })
        rdata = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        for rqid, rent in rdata.get('entities', {}).items():
            lbl = _pick_label(rent, ('en', 'gd', 'cy', 'kw', 'gv', 'br', 'fr'))
            if lbl:
                ref_labels[rqid] = lbl

    candidates: list[tuple[int, dict[str, Any]]] = []
    for pos, qid in enumerate(qids[:25]):
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p31_qids = _extract_claim_qids(claims, 'P31')

        if args.place_only and 'Q5' in p31_qids:
            continue

        coords = _extract_coord(claims)
        in_bbox = _in_celtic_bbox(coords)
        if args.celtic_only and not in_bbox:
            # Allow items explicitly mentioning Celtic countries in P17/P131 even without coords
            p17_qids = set(_extract_claim_qids(claims, 'P17'))
            if not (p17_qids & {'Q145', 'Q142', 'Q9676', 'Q22', 'Q25'}):
                continue

        labels_obj = ent.get('labels', {})
        multilingual_labels = {
            lc: labels_obj[lc]['value']
            for lc in ('en', 'gd', 'cy', 'kw', 'gv', 'br', 'sco', 'fr')
            if lc in labels_obj and labels_obj[lc].get('value')
        }
        aliases_obj = ent.get('aliases', {})
        multilingual_aliases = {
            lc: [a.get('value') for a in aliases_obj[lc] if a.get('value')]
            for lc in ('en', 'gd', 'cy', 'kw', 'gv', 'br')
            if lc in aliases_obj and aliases_obj[lc]
        }

        sitelinks = ent.get('sitelinks', {})
        wiki_links = {
            sk: f'https://{sk[:-4]}.wikipedia.org/wiki/' + urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
            for sk in ('enwiki', 'gdwiki', 'cywiki', 'kwwiki', 'gvwiki', 'brwiki')
            if sk in sitelinks and sitelinks[sk].get('title')
        }

        celtic_label_count = sum(1 for lc in ('gd', 'cy', 'kw', 'gv', 'br') if lc in multilingual_labels)
        exact_langs = dict.fromkeys(('en', 'gd', 'cy', 'kw', 'gv', 'br', lang))
        exact_label_bonus = 60 if any(
            lc in multilingual_labels and norm_key(multilingual_labels[lc]) == norm_key(query)
            for lc in exact_langs
        ) else 0
        score = (100 if in_bbox else 0) + exact_label_bonus + (30 if coords else 0) + celtic_label_count * 5 - pos

        rec = {
            'qid': qid,
            'label_en': multilingual_labels.get('en') or _pick_label(ent, CELTIC_LANGS),
            'description': _pick_desc(ent, (lang, 'en', 'gd', 'cy', 'kw', 'gv', 'br')),
            'multilingual_labels': multilingual_labels,
            'aliases': multilingual_aliases,
            'coordinates_P625': coords,
            'in_celtic_britain_brittany_bbox': in_bbox,
            'instance_of_P31': [ref_labels.get(q, q) for q in p31_qids[:5]],
            'located_in_P131': [ref_labels.get(q, q) for q in _extract_claim_qids(claims, 'P131')[:5]],
            'country_P17': [ref_labels.get(q, q) for q in _extract_claim_qids(claims, 'P17')[:4]],
            'external_ids': {
                'geonames_P1566': _extract_claim_strings(claims, 'P1566'),
                'insee_commune_P374': _extract_claim_strings(claims, 'P374'),
                'os_grid_P613': _extract_claim_strings(claims, 'P613'),
                'oxford_dnb_P1415': _extract_claim_strings(claims, 'P1415'),
                'uk_national_archives_P3029': _extract_claim_strings(claims, 'P3029'),
            },
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'wikipedia_sitelinks': wiki_links,
        }
        candidates.append((score, rec))

    candidates.sort(key=lambda item: item[0], reverse=True)
    results = [item[1] for item in candidates[:limit]]

    return {
        'source': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': query,
        'language': lang,
        'place_only': args.place_only,
        'celtic_only': args.celtic_only,
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Internet Archive Celtic Diaspora & Primary Volumes
# ---------------------------------------------------------------------------

IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '(Highland OR Hebrides OR Skye OR Sutherland OR Gaelic OR "Cape Breton" OR '
        '"Nova Scotia" OR Wales OR Welsh OR Patagonia OR Chubut OR Cornwall OR Cornish OR '
        '"Isle of Man" OR Manx OR Brittany OR Breton)'
    ),
    'highland-clearances-gaelic': (
        '("Highland" OR "Highlands" OR "Hebrides" OR "Skye" OR "Sutherland" OR '
        '"Crofters" OR "Clearances" OR "Gaelic" OR "Inverness" OR "Argyll") AND '
        '(Scotland OR Scottish OR emigrant OR parish OR clan)'
    ),
    'cape-breton-nova-scotia-diaspora': (
        '("Cape Breton" OR "Pictou" OR "Nova Scotia" OR "Glengarry" OR '
        '"Prince Edward Island" OR "Cape Fear" OR "Waipu" OR "Otago") AND '
        '(Highland OR Scottish OR Gaelic OR emigrant OR pioneers)'
    ),
    'wales-capel-patagonia': (
        '(Wales OR Welsh OR Cymru OR "Patagonia" OR Chubut OR "Wladfa" OR '
        'Nonconformist OR Glamorgan OR Carmarthen OR Merioneth OR "Lewis" OR "Cambrian")'
    ),
    'cornwall-cousin-jack-mining': (
        '(Cornwall OR Cornish OR Stannaries OR Redruth OR Camborne OR "Cousin Jack" OR '
        '"Keweenaw" OR "Mineral Point" OR "Grass Valley" OR Moonta OR Pachuca)'
    ),
    'isle-of-man-manx': (
        '("Isle of Man" OR Manx OR Mona OR Douglas OR Castletown OR Peel OR Ramsey OR Tynwald)'
    ),
    'brittany-breizh': (
        '(Brittany OR Bretagne OR Breton OR Finistere OR Morbihan OR "Cotes-du-Nord" OR '
        '"Cotes-d\'Armor" OR Quimper OR Brest OR Vannes)'
    ),
}


def cmd_ia_celtic_diaspora(args: argparse.Namespace) -> dict[str, Any]:
    user_q = args.query.strip()
    if not user_q:
        raise ValueError('Provide --query for ia-celtic-diaspora.')

    limit = min(max(args.limit, 1), 50)
    page = max(args.page, 1)
    scope_clause = IA_SCOPE_CLAUSES[args.scope]
    full_q = f'({user_q}) AND {scope_clause} AND mediatype:texts'

    params: list[tuple[str, str]] = [
        ('q', full_q),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'year'),
        ('fl[]', 'date'),
        ('fl[]', 'language'),
        ('fl[]', 'subject'),
        ('rows', str(limit)),
        ('page', str(page)),
        ('output', 'json'),
    ]
    if args.sort == 'downloads':
        params.append(('sort[]', 'downloads desc'))
    elif args.sort == 'date':
        params.append(('sort[]', 'date asc'))

    url = f'{IA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=25)
    resp = raw.get('response', {})
    docs = resp.get('docs', [])

    items_out: list[dict[str, Any]] = []
    for d in docs:
        ident = d.get('identifier')
        items_out.append({
            'identifier': ident,
            'title': d.get('title'),
            'creator': d.get('creator'),
            'year': d.get('year') or d.get('date'),
            'language': d.get('language'),
            'subject': d.get('subject'),
            'details_url': f'https://archive.org/details/{ident}' if ident else None,
            'inside_text_search_url': (
                f'https://archive.org/details/{ident}?q={urllib_parse.quote(user_q)}'
                if ident else None
            ),
        })

    return {
        'source': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': user_q,
        'scope': args.scope,
        'sort': args.sort,
        'page': page,
        'query_url': url,
        'num_found': resp.get('numFound'),
        'returned': len(items_out),
        'items': items_out,
    }


# ---------------------------------------------------------------------------
# 5. Deterministic: Multi-Celtic Onomastic Decoder (decode-celtic-names)
# ---------------------------------------------------------------------------

WELSH_PATRONYMIC_MUTATIONS: list[dict[str, Any]] = [
    {'modern': 'Price', 'aliases': ['prys', 'ap rhys', 'ap rees'], 'origin': 'ap Rhys', 'english_sense': 'son of Rhys', 'notes': 'ap + Rhys -> Prys/Price.'},
    {'modern': 'Powell', 'aliases': ['ap hywel', 'ap howell'], 'origin': 'ap Hywel', 'english_sense': 'son of Hywel', 'notes': 'ap + Hywel -> Powell.'},
    {'modern': 'Pritchard', 'aliases': ['prichard', 'ap rhisiart', 'ap richard'], 'origin': 'ap Rhisiart / Richard', 'english_sense': 'son of Richard', 'notes': 'ap + Rhisiart -> Pritchard.'},
    {'modern': 'Pugh', 'aliases': ['pew', 'ap huw', 'ap hugh'], 'origin': 'ap Huw / Hugh', 'english_sense': 'son of Hugh', 'notes': 'ap + Huw -> Pugh.'},
    {'modern': 'Bowen', 'aliases': ['ab owain', 'ab owen'], 'origin': 'ab Owain', 'english_sense': 'son of Owain', 'notes': 'ab + Owain -> Bowen.'},
    {'modern': 'Bevan', 'aliases': ['beavans', 'ab ieuan', 'ab evan'], 'origin': 'ab Ieuan / Evan', 'english_sense': 'son of Ieuan/Evan', 'notes': 'ab + Ieuan -> Bevan.'},
    {'modern': 'Parry', 'aliases': ['ap harry'], 'origin': 'ap Harri / Harry', 'english_sense': 'son of Harry', 'notes': 'ap + Harri -> Parry.'},
    {'modern': 'Probert', 'aliases': ['ap robert'], 'origin': 'ap Robert', 'english_sense': 'son of Robert', 'notes': 'ap + Robert -> Probert.'},
    {'modern': 'Bethel', 'aliases': ['bithell', 'bythell', 'ab ithel'], 'origin': 'ab Ithel', 'english_sense': 'son of Ithel', 'notes': 'ab + Ithel -> Bethel/Bithell.'},
    {'modern': 'Pumphrey', 'aliases': ['ap humphrey'], 'origin': 'ap Humphrey', 'english_sense': 'son of Humphrey', 'notes': 'ap + Humphrey -> Pumphrey.'},
    {'modern': 'Breeze', 'aliases': ['breese', 'ab rhys'], 'origin': 'ab Rhys', 'english_sense': 'son of Rhys', 'notes': 'Denbigh/Montgomeryshire ab + Rhys -> Breeze/Breese.'},
    {'modern': 'Upjohn', 'aliases': ['apjohn', 'ap john', 'ap sion'], 'origin': 'ap Siôn / John', 'english_sense': 'son of John', 'notes': 'ap + John -> Upjohn/Apjohn.'},
    {'modern': 'Gwilliam', 'aliases': ['gwillym', 'williams', 'ap gwilym'], 'origin': 'ap Gwilym', 'english_sense': 'son of William', 'notes': 'Gwilym -> Gwilliam or Anglicized Williams.'},
    {'modern': 'Davies', 'aliases': ['davis', 'ap dafydd'], 'origin': 'ap Dafydd', 'english_sense': 'son of David', 'notes': 'Top-5 Welsh surname; Dafydd -> Davies/Davis.'},
    {'modern': 'Jones', 'aliases': ['johnes', 'ap sion', 'ap ioan'], 'origin': 'ap Siôn / Ioan', 'english_sense': 'son of John', 'notes': 'Most common Welsh surname; stabilized only 1700s-1830s.'},
    {'modern': 'Williams', 'aliases': ['ap gwilym', 'ap william'], 'origin': 'ap Gwilym / William', 'english_sense': 'son of William', 'notes': 'Top-3 Welsh surname; requires tyddyn/chapel triangulation.'},
    {'modern': 'Evans', 'aliases': ['evan', 'ap ieuan'], 'origin': 'ap Ieuan', 'english_sense': 'son of Ieuan', 'notes': 'Ieuan/Ifan Anglicized as Evan/Evans.'},
    {'modern': 'Thomas', 'aliases': ['ap tomos', 'thomas'], 'origin': 'ap Tomos', 'english_sense': 'son of Thomas', 'notes': 'Extremely common in South Wales coal & Carmarthenshire parishes.'},
    {'modern': 'Prothero', 'aliases': ['protheroe', 'prytherch', 'ap rhydderch'], 'origin': 'ap Rhydderch', 'english_sense': 'son of Rhydderch', 'notes': 'ap + Rhydderch -> Prothero / Prydderch.'},
    {'modern': 'Prodger', 'aliases': ['proger', 'ap rosier', 'ap roger'], 'origin': 'ap Rosier / Roger', 'english_sense': 'son of Roger', 'notes': 'ap + Rosier -> Prodger/Proger.'},
    {'modern': 'Bloyd', 'aliases': ['lloyd', 'floyd', 'llwyd'], 'origin': 'ab Llwyd / Llwyd', 'english_sense': 'grey/brown-haired (epithet)', 'notes': 'Llwyd -> Lloyd / Floyd (phonetic ll) / Bloyd (ab Llwyd).'},
    {'modern': 'Bunner', 'aliases': ['bonner', 'ab ynyr'], 'origin': 'ab Ynyr', 'english_sense': 'son of Ynyr', 'notes': 'ab + Ynyr -> Bunner/Bonner.'},
    {'modern': 'Bellis', 'aliases': ['ab elis', 'ellis'], 'origin': 'ab Elis', 'english_sense': 'son of Ellis', 'notes': 'ab + Elis -> Bellis (North-East Wales).'},
    {'modern': 'Bennion', 'aliases': ['benyon', 'beynon', 'ab einion'], 'origin': 'ab Einion', 'english_sense': 'son of Einion', 'notes': 'ab + Einion -> Bennion / Beynon.'},
    {'modern': 'Beddoes', 'aliases': ['beddows', 'ab eddow'], 'origin': 'ab Ednyfed / Eddow', 'english_sense': 'son of Ednyfed', 'notes': 'Welsh Marches patronymic fusion.'},
    {'modern': 'Prosser', 'aliases': ['ap rosser'], 'origin': 'ap Rosser', 'english_sense': 'son of Rosser', 'notes': 'ap + Rosser -> Prosser (Monmouthshire/Brecon).'},
    {'modern': 'Prichard', 'aliases': ['pritchard'], 'origin': 'ap Rhisiart', 'english_sense': 'son of Richard', 'notes': 'Variant spelling of Pritchard.'},
    {'modern': 'Pryce', 'aliases': ['price', 'ap rhys'], 'origin': 'ap Rhys', 'english_sense': 'son of Rhys', 'notes': 'Montgomeryshire/Radnorshire spelling of Price.'},
    {'modern': 'Vaughan', 'aliases': ['fychan', 'vychan'], 'origin': 'fychan (lenited bychan)', 'english_sense': 'the younger / junior', 'notes': 'Descriptor like "Jr.", became hereditary surname Vaughan.'},
    {'modern': 'Gough', 'aliases': ['goch', 'coch'], 'origin': 'goch / coch', 'english_sense': 'red-haired / ruddy', 'notes': 'Descriptive epithet; became Gough in English records.'},
    {'modern': 'Wynne', 'aliases': ['wynn', 'wyn', 'gwyn'], 'origin': 'gwyn / wyn', 'english_sense': 'fair / white / blessed', 'notes': 'Descriptive epithet; Gwyn -> Wynne/Wynn.'},
    {'modern': 'Morgan', 'aliases': ['morgans', 'ap morgan'], 'origin': 'ap Morgan', 'english_sense': 'sea-born / great brightness', 'notes': 'Glamorgan & Monmouthshire staple.'},
    {'modern': 'Griffiths', 'aliases': ['griffith', 'gruffydd', 'ap gruffydd'], 'origin': 'ap Gruffydd', 'english_sense': 'son of Gruffydd', 'notes': 'Gruffydd -> Griffith / Griffiths.'},
]

HIGHLAND_GAELIC_GIVEN_NAMES: list[dict[str, Any]] = [
    {'gaelic': 'Alasdair', 'genitive': 'Alasdair', 'english': ['Alexander', 'Alistair', 'Alex'], 'notes': 'Very frequent across Argyll, Skye & Lochaber.'},
    {'gaelic': 'Aonghas', 'genitive': 'Aonghais', 'english': ['Angus', 'Aeneas'], 'notes': 'Often Anglicized as Aeneas in 18th-c. Catholic/military rolls!'},
    {'gaelic': 'Cailean', 'genitive': 'Chailein', 'english': ['Colin'], 'notes': 'Campbell & West Highland staple.'},
    {'gaelic': 'Calum', 'genitive': 'Chaluim', 'english': ['Malcolm'], 'notes': 'Lit. "devotee of St Columba" (Gille Calum -> Malcolm).'},
    {'gaelic': 'Coinneach', 'genitive': 'Choinnich', 'english': ['Kenneth'], 'notes': 'Ross-shire / Lewis Mackenzie classic.'},
    {'gaelic': 'Dàibhidh', 'genitive': 'Dhàibhidh', 'english': ['David'], 'notes': ''},
    {'gaelic': 'Dòmhnall', 'genitive': 'Dhòmhnaill', 'english': ['Donald', 'Daniel'], 'notes': 'Donald & Daniel were frequently used interchangeably in US/Canada!' },
    {'gaelic': 'Donnchadh', 'genitive': 'Dhonnchaidh', 'english': ['Duncan'], 'notes': ''},
    {'gaelic': 'Eachann', 'genitive': 'Eachainn', 'english': ['Hector'], 'notes': 'MacLean / Outer Hebrides staple.'},
    {'gaelic': 'Eòghann', 'genitive': 'Eòghainn', 'english': ['Ewan', 'Owen', 'Hugh', 'Eugene'], 'notes': 'Often rendered Hugh or Ewen/Ewan in English.'},
    {'gaelic': 'Eòin', 'genitive': 'Eòin', 'english': ['John', 'Jonathan'], 'notes': 'Biblical/literary John alongside everyday Iain.'},
    {'gaelic': 'Fearchar', 'genitive': 'Fhearchair', 'english': ['Farquhar'], 'notes': ''},
    {'gaelic': 'Fionnlagh', 'genitive': 'Fhionnlaigh', 'english': ['Finlay', 'Findlay'], 'notes': ''},
    {'gaelic': 'Gilleasbaig', 'genitive': 'Ghilleasbaig', 'english': ['Archibald', 'Gillespie'], 'notes': 'Lit. "servant of the bishop"; universally Anglicized Archibald.'},
    {'gaelic': 'Gillebrìghde', 'genitive': 'Ghillebrìghde', 'english': ['Gilbert'], 'notes': ''},
    {'gaelic': 'Iain', 'genitive': 'Iain', 'english': ['John'], 'notes': 'Most common Highland male name.'},
    {'gaelic': 'Lachlann', 'genitive': 'Lachlainn', 'english': ['Lachlan', 'Laughlin'], 'notes': ''},
    {'gaelic': 'Maolruanaidh', 'genitive': 'Mhaolruanaidh', 'english': ['Mulrony', 'Rowland'], 'notes': ''},
    {'gaelic': 'Niall', 'genitive': 'Nèill', 'english': ['Neil', 'Neal'], 'notes': 'Barra & Argyll MacNeil staple.'},
    {'gaelic': 'Pàdraig', 'genitive': 'Phàdraig', 'english': ['Patrick', 'Peter'], 'notes': 'Often switched to Peter in Lowland/emigrant records.'},
    {'gaelic': 'Ràghnall', 'genitive': 'Ràghnaill', 'english': ['Ronald', 'Ranald', 'Reginald'], 'notes': 'MacDonald of Keppoch/Clanranald classic.'},
    {'gaelic': 'Ruairidh', 'genitive': 'Ruairidh', 'english': ['Roderick', 'Rory'], 'notes': ''},
    {'gaelic': 'Seumas', 'genitive': 'Sheumais', 'english': ['James'], 'notes': ''},
    {'gaelic': 'Somhairle', 'genitive': 'Shomhairle', 'english': ['Samuel', 'Sorley'], 'notes': 'Norse Sumarliði -> Gaelic Somhairle -> Sorley/Samuel.'},
    {'gaelic': 'Tearlach', 'genitive': 'Thearlaich', 'english': ['Charles'], 'notes': ''},
    {'gaelic': 'Tòmas', 'genitive': 'Thòmais', 'english': ['Thomas'], 'notes': ''},
    {'gaelic': 'Tormod', 'genitive': 'Thormoid', 'english': ['Norman'], 'notes': 'MacLeod of Skye/Harris classic (Norse Þórmóðr -> Norman).'},
    {'gaelic': 'Uilleam', 'genitive': 'Uilleim', 'english': ['William'], 'notes': ''},
    # Female Highland Gaelic given names
    {'gaelic': 'Cairistìona', 'genitive': 'Chairistìona', 'english': ['Christina', 'Chirsty', 'Kirsty'], 'notes': 'Chirsty/Kirsty is standard in 18th/19th-c. OPRs.'},
    {'gaelic': 'Catrìona', 'genitive': 'Chatrìona', 'english': ['Catherine', 'Kate'], 'notes': ''},
    {'gaelic': 'Fionnghal', 'genitive': 'Fhionnghuala', 'english': ['Flora', 'Fenella'], 'notes': 'Standard Highland Gaelic behind Flora (incl. Flora MacDonald).'},
    {'gaelic': 'Giorsal', 'genitive': 'Ghiorsal', 'english': ['Grace', 'Grizel'], 'notes': ''},
    {'gaelic': 'Màiri', 'genitive': 'Mhàiri', 'english': ['Mary'], 'notes': ''},
    {'gaelic': 'Marsaili', 'genitive': 'Mharsaili', 'english': ['Marjory', 'Marcella'], 'notes': ''},
    {'gaelic': 'Mòrag', 'genitive': 'Mhòraig', 'english': ['Marion', 'Sarah', 'Morag'], 'notes': 'Frequently rendered Marion or Sarah in Scottish statutory/census records!'},
    {'gaelic': 'Oighrig', 'genitive': 'Oighrig', 'english': ['Effie', 'Euphemia', 'Henrietta'], 'notes': 'Oighrig -> Euphemia/Effie in OPRs and Nova Scotia.'},
    {'gaelic': 'Peigi', 'genitive': 'Pheigi', 'english': ['Peggy', 'Margaret'], 'notes': ''},
    {'gaelic': 'Raonaid', 'genitive': 'Raonaid', 'english': ['Rachel'], 'notes': ''},
    {'gaelic': 'Sìne', 'genitive': 'Shìne', 'english': ['Jane', 'Jean', 'Sheena'], 'notes': ''},
    {'gaelic': 'Ùna', 'genitive': 'Ùna', 'english': ['Agnes', 'Winifred', 'Una'], 'notes': 'Often Anglicized Agnes or Winifred.'},
]

MANX_SURNAMES: list[dict[str, str]] = [
    {'surname': 'Qualtrough', 'gaelic': 'Mac Ualtair', 'origin': 'son of Walter', 'notes': 'Classic Manx Q- (Mac-) drop.'},
    {'surname': 'Quilliam', 'gaelic': 'Mac Uilleim', 'origin': 'son of William', 'notes': 'Mac + William -> Quilliam.'},
    {'surname': 'Quirk', 'gaelic': 'Mac Cuirc', 'origin': 'son of Corc', 'notes': 'Very ancient Manx surname.'},
    {'surname': 'Quayle', 'gaelic': 'Mac Phàil / Mac Fhaol', 'origin': 'son of Paul', 'notes': 'One of the most numerous Manx names.'},
    {'surname': 'Quine', 'gaelic': 'Mac Coinn', 'origin': 'son of Conn', 'notes': 'Cognate with Scottish/Irish MacQueen.'},
    {'surname': 'Quiggin', 'gaelic': 'Mac Uiginn', 'origin': 'son of Uiginn / Viking', 'notes': 'Compare Higgins/O\'Huiginn.'},
    {'surname': 'Quay', 'gaelic': 'Mac Aodha', 'origin': 'son of Aodh (Hugh)', 'notes': 'Cognate with MacKay / MacHugh.'},
    {'surname': 'Quillin', 'gaelic': 'Mac Cuilinn', 'origin': 'son of Cuileann', 'notes': 'Cognate with MacQuillan.'},
    {'surname': 'Quane', 'gaelic': 'Mac Bhàin / Mac Dubháin', 'origin': 'son of Bàn / Dubhán', 'notes': 'Peel / German parish staple.'},
    {'surname': 'Kermode', 'gaelic': 'Mac Diarmada', 'origin': 'son of Diarmaid', 'notes': 'Cognate with Irish MacDermott.'},
    {'surname': 'Kneale', 'gaelic': 'Mac Néill', 'origin': 'son of Niall', 'notes': 'Cognate with MacNeil / O\'Neill.'},
    {'surname': 'Kewley', 'gaelic': 'Mac Amhalghaidh', 'origin': 'son of Amhalghaidh', 'notes': 'Cognate with MacAulay.'},
    {'surname': 'Kewin', 'gaelic': 'Mac Eòghainn', 'origin': 'son of Eòghann (Owen)', 'notes': 'Cognate with MacEwan.'},
    {'surname': 'Kissack', 'gaelic': 'Mac Íosóg', 'origin': 'son of Isaac', 'notes': 'Cognate with MacIsaac.'},
    {'surname': 'Karran', 'gaelic': 'Mac Ciaráin', 'origin': 'son of Ciarán', 'notes': 'Also spelled Kerron / Craine.'},
    {'surname': 'Kerrish', 'gaelic': 'Mac Fheorais', 'origin': 'son of Piers', 'notes': 'Cognate with Irish MacFeorais / Bermingham.'},
    {'surname': 'Kneen', 'gaelic': 'Mac Naoidhean', 'origin': 'son of Naoise / Naoidhean', 'notes': 'Northern Manx parishes (Andreas/Bride).'},
    {'surname': 'Kinrade', 'gaelic': 'Mac Conrad', 'origin': 'son of Conrad', 'notes': 'Andreas/Lezayre Manx surname.'},
    {'surname': 'Kelly', 'gaelic': 'Mac Ceallaigh', 'origin': 'son of Ceallach', 'notes': 'Distinct Manx lineage from Irish O\'Kelly.'},
    {'surname': 'Clucas', 'gaelic': 'Mac Lúcáis', 'origin': 'son of Luke', 'notes': 'Mac + Lucas -> Clucas.'},
    {'surname': 'Corlett', 'gaelic': 'Mac Thórljóts', 'origin': 'son of Thorljót (Norse)', 'notes': 'Norse-Gaelic classic in Ballaugh/Michael.'},
    {'surname': 'Cregeen', 'gaelic': 'Mac Creadáin', 'origin': 'son of Creadán', 'notes': 'Also Creggeen; Malew/Rushen.'},
    {'surname': 'Christian', 'gaelic': 'Mac Cristen', 'origin': 'son of Christian', 'notes': 'Prominent Manx Deemster family (incl. Fletcher Christian).'},
    {'surname': 'Shimmin', 'gaelic': 'Mac Síomóin', 'origin': 'son of Simon', 'notes': 'Dropped Mac -> Shimmin.'},
    {'surname': 'Teare', 'gaelic': 'Mac an tSaoir', 'origin': 'son of the carpenter/craftsman', 'notes': 'Cognate with Scottish MacIntyre!'},
    {'surname': 'Cain', 'gaelic': 'Mac Catháin', 'origin': 'son of Cathán', 'notes': 'Also Caine; cognate with MacCann / O\'Kane.'},
    {'surname': 'Cannell', 'gaelic': 'Mac Conaill', 'origin': 'son of Conall', 'notes': 'Cognate with MacConnell.'},
    {'surname': 'Costain', 'gaelic': 'Mac Austeyn', 'origin': 'son of Augustine', 'notes': 'Rushen/Arbory Manx classic.'},
    {'surname': 'Cowley', 'gaelic': 'Mac Amhalghaidh', 'origin': 'son of Amhalghaidh', 'notes': 'Parallel form to Kewley.'},
    {'surname': 'Craine', 'gaelic': 'Mac Craith / Mac Giolla Chríst', 'origin': 'son of Grace / Crathach', 'notes': 'Cognate with MacRae / MacGrath.'},
]

CORNISH_PREFIXES: list[dict[str, str]] = [
    {'prefix': 'Tre', 'meaning': 'homestead / farmstead / settlement', 'examples': 'Trelawney, Trevithick, Tremayne, Tregoning, Trevelyan, Tresidder'},
    {'prefix': 'Pol', 'meaning': 'pool / cove / pit', 'examples': 'Polglase, Polkinghorne, Polwhele, Polgreen, Polmear'},
    {'prefix': 'Pen', 'meaning': 'head / headland / hilltop / end', 'examples': 'Penzance, Penrose, Pengelly, Pendennis, Penberthy, Penhaligon'},
    {'prefix': 'Ros', 'meaning': 'moor / heath / promontory', 'examples': 'Roskruge, Roscorla, Rosewarne, Roseveare, Roskelly'},
    {'prefix': 'Lan', 'meaning': 'sacred enclosure / church-site', 'examples': 'Lanyon, Lanherne, Landewednack, Lanteglos'},
    {'prefix': 'Car', 'meaning': 'fort / enclosed settlement (also Ker-)', 'examples': 'Carbis, Cardew, Carvosso, Carew, Carne, Kernow'},
    {'prefix': 'Bos', 'meaning': 'dwelling / house (also Bod-)', 'examples': 'Bosustow, Boscawen, Bodmin, Bosvargus, Bosanko'},
    {'prefix': 'Chy', 'meaning': 'house / cottage', 'examples': 'Chynoweth ("new house"), Chygwins, Chyandour'},
    {'prefix': 'Nans', 'meaning': 'valley / dingle (also Nan-)', 'examples': 'Nance, Nankivell, Nancarrow, Nanpean'},
    {'prefix': 'Porth', 'meaning': 'cove / harbour / gate', 'examples': 'Porthleven, Porthcurno, Porthmeor, Porthtowan'},
]

BRETON_PREFIXES: list[dict[str, str]] = [
    {'prefix': 'Ker', 'meaning': 'village / hamlet / homestead (cognate w/ Cornish Car-, Welsh Caer-)', 'examples': 'Kergoat, Kermarrec, Kerjean, Kerouac, Kerbrat, Kerdoncuff'},
    {'prefix': 'Plou', 'meaning': 'rural parish (Plou- / Plo- / Plé- / Pleu-, from Latin plebs)', 'examples': 'Plougastel, Plouzané, Plouha, Ploërmel, Pléneuf'},
    {'prefix': 'Lan', 'meaning': 'monastic settlement / hermitage (cognate w/ Welsh Llan-)', 'examples': 'Lannion, Landerneau, Landivisiau, Lanmeur'},
    {'prefix': 'Trev', 'meaning': 'sub-parish / hamlet (Tré- / Trév- / Tref-)', 'examples': 'Tréguier, Tréboul, Trévoux, Tréhorenteuc'},
    {'prefix': 'Coat', 'meaning': 'wood / forest (Coat- / Coad- / -goat)', 'examples': 'Coatlosquet, Coadic, Kergoat, Penhoat'},
    {'prefix': 'Pen', 'meaning': 'head / cape / extremity', 'examples': 'Penmarc\'h, Penhoët, Pennarun, Penvénan'},
    {'prefix': 'Loc', 'meaning': 'consecrated place / saint\'s cell', 'examples': 'Locronan, Locmariaquer, Locminé, Loctudy'},
    {'prefix': 'Gou', 'meaning': 'prefix in names / Le- articles (Le Gall, Le Goff, Le Bras, Le Roux)', 'examples': 'Le Goff ("the smith"), Le Gall ("the stranger/Frenchman"), Le Floc\'h ("the page/squire")'},
]


def cmd_decode_celtic_names(args: argparse.Namespace) -> dict[str, Any]:
    raw_name = args.name.strip()
    if not raw_name:
        raise ValueError('Provide --name for decode-celtic-names.')

    culture = args.culture.lower()
    tokens = [t for t in re.split(r'[\s,]+', raw_name) if t]
    folded_tokens = [norm_key(t) for t in tokens]
    full_norm = norm_key(raw_name)

    welsh_hits: list[dict[str, Any]] = []
    gaelic_hits: list[dict[str, Any]] = []
    manx_hits: list[dict[str, Any]] = []
    cornish_hits: list[dict[str, Any]] = []
    breton_hits: list[dict[str, Any]] = []

    if culture in ('auto', 'welsh'):
        for row in WELSH_PATRONYMIC_MUTATIONS:
            candidates = {norm_key(row['modern'])} | {norm_key(a) for a in row['aliases']}
            if full_norm in candidates or any(tok in candidates for tok in folded_tokens):
                welsh_hits.append(row)
        # Check explicit ap / ab / ferch / verch syntax in input
        if re.search(r'\b(ap|ab|ferch|verch|ach)\b', full_norm):
            welsh_hits.append({
                'pattern_detected': 'Explicit Welsh patronymic connector (ap/ab = son of; ferch/verch/ach = daughter of)',
                'input': raw_name,
                'rule': (
                    'Welsh patronymic chains remained fluid into 1750-1830. Extract the father\'s given name after '
                    'ap/ab/ferch and search both patronymic and fused forms (e.g. ap Rhys <-> Price/Prys).'
                ),
            })

    if culture in ('auto', 'scottish-gaelic'):
        for row in HIGHLAND_GAELIC_GIVEN_NAMES:
            g_norm = norm_key(row['gaelic'])
            gen_norm = norm_key(row['genitive'])
            eng_norms = {norm_key(e) for e in row['english']}
            all_forms = {g_norm, gen_norm} | eng_norms
            if full_norm in all_forms or any(tok in all_forms for tok in folded_tokens):
                gaelic_hits.append(row)
        if re.search(r'\b(mac|mhic|nic|ic)\b', full_norm) or any(t.startswith(('mac', 'mc')) for t in folded_tokens):
            gaelic_hits.append({
                'pattern_detected': 'Highland Gaelic Sloinneadh / Mac-patronymic pattern',
                'explanation': (
                    'In Gaelic speech, individuals were identified by multi-generation sloinneadh '
                    '(e.g. "Iain mac Dhòmhnaill mhic Alasdair" = John, son of Donald, son of Alexander) '
                    'plus descriptive bynames (Ruadh=red, Bàn=fair, Dubh=dark, Mòr=big, Òg=young, Beag=little). '
                    'Women used "nic" (inghean mhic = daughter of the son of).'
                ),
            })

    if culture in ('auto', 'manx'):
        for row in MANX_SURNAMES:
            s_norm = norm_key(row['surname'])
            if full_norm == s_norm or s_norm in folded_tokens:
                manx_hits.append(row)

    if culture in ('auto', 'cornish'):
        for row in CORNISH_PREFIXES:
            p = norm_key(row['prefix'])
            for tok in folded_tokens:
                if tok.startswith(p) and len(tok) > len(p) + 1:
                    cornish_hits.append({
                        'matched_token': tok,
                        'prefix': row['prefix'],
                        'meaning': row['meaning'],
                        'comparable_names': row['examples'],
                    })

    if culture in ('auto', 'breton'):
        for row in BRETON_PREFIXES:
            p = norm_key(row['prefix'])
            for tok in folded_tokens:
                if tok.startswith(p) and len(tok) > len(p) + 1:
                    breton_hits.append({
                        'matched_token': tok,
                        'prefix': row['prefix'],
                        'meaning': row['meaning'],
                        'comparable_names': row['examples'],
                    })

    warnings: list[str] = []
    common_welsh = {'jones', 'williams', 'davies', 'davis', 'evans', 'thomas', 'roberts', 'lewis', 'hughes', 'morgan', 'griffiths', 'edwards'}
    if any(t in common_welsh for t in folded_tokens) or welsh_hits:
        warnings.append(
            'WELSH COMMON-SURNAME TRIANGULATION RULE: Because Welsh surnames stabilized late (1600s-1830s) around '
            'tiny patronymic pools (Jones/Williams/Davies/Evans/Thomas), NEVER link two Welsh records by name+year alone. '
            'Always triangulate by (1) exact tyddyn / farm / cottage name, (2) occupation, and (3) Non-Conformist Capel congregation!'
        )

    if gaelic_hits or culture == 'scottish-gaelic':
        warnings.append(
            'CLAN / SEPT / TARTAN ANTI-MYTH FIREWALL: Sharing a Highland surname (MacDonald, Campbell, MacLeod, Stewart, etc.) '
            'or appearing on a modern "clan sept" list does NOT prove biological descent from a clan chief! Tenants commonly took '
            'their landlord\'s or protector\'s surname; 19th-c. Victorian tartan/sept marketing is NOT genealogical evidence.'
        )

    return {
        'input_name': raw_name,
        'culture_mode': culture,
        'matches': {
            'welsh_patronymic_mutations': welsh_hits,
            'scottish_gaelic_equivalents': gaelic_hits,
            'manx_mac_drop_surnames': manx_hits,
            'cornish_toponymic_prefixes': cornish_hits,
            'breton_toponymic_prefixes': breton_hits,
        },
        'reference_catalog_counts': {
            'welsh_patronymic_mutations': len(WELSH_PATRONYMIC_MUTATIONS),
            'scottish_gaelic_given_names': len(HIGHLAND_GAELIC_GIVEN_NAMES),
            'manx_mac_drop_surnames': len(MANX_SURNAMES),
            'cornish_prefixes': len(CORNISH_PREFIXES),
            'breton_prefixes': len(BRETON_PREFIXES),
        },
        'critical_warnings': warnings,
        'hint': 'Pass --culture or test full sample names (e.g. "Price", "Gilleasbaig", "Qualtrough", "Trevithick", "Kergoat") or use --show-tables to inspect full reference dictionaries.' if not any([welsh_hits, gaelic_hits, manx_hits, cornish_hits, breton_hits]) else None,
        'reference_tables': {
            'welsh_patronymic_mutations': WELSH_PATRONYMIC_MUTATIONS,
            'scottish_gaelic_given_names': HIGHLAND_GAELIC_GIVEN_NAMES,
            'manx_mac_drop_surnames': MANX_SURNAMES,
            'cornish_prefixes': CORNISH_PREFIXES,
            'breton_prefixes': BRETON_PREFIXES,
        } if args.show_tables else None,
    }


# ---------------------------------------------------------------------------
# 6. Deterministic: Highland Clearances & Mining Diaspora Bridge
# ---------------------------------------------------------------------------

DIASPORA_BRIDGES: list[dict[str, Any]] = [
    # --- Scottish Highlands & Hebrides ---
    {
        'id': 'skye',
        'corridor': 'highland-clearances',
        'origin': 'Isle of Skye (Inverness-shire — Trotternish, Waternish, Duirinish, Sleat, Strath)',
        'key_estates_and_nrs_collections': [
            'MacDonald of Sleat / Lord MacDonald Estate Papers (NRS GD221 / Armadale)',
            'MacLeod of MacLeod Muniments (Dunvegan Castle & NRS NRA(S) 2950)',
            'Highland and Island Emigration Society (HIES) 1852-1857 passenger lists (NRS HD4)',
        ],
        'primary_settlement_hubs': [
            'Cape Breton Island (Inverness County: Mabou, Judique, Port Hood, Lake Ainslie) & Pictou, Nova Scotia',
            'Prince Edward Island (Lord Selkirk 1803 Belfast/Eldon settlers on Polly, Dykes, Oughton)',
            'Cape Fear / Cumberland & Moore Counties, North Carolina (1739-1775, incl. Flora MacDonald 1774)',
            'Victoria & South Australia (1852-1857 HIES ships: Hercules, Georgiana, Priscilla, Marmion)',
        ],
        'bridge_notes': 'Skye OPRs begin mostly c. 1800-1820; use HIES HD4 lists (giving exact parish, township, age & parents) and Cape Breton / PEI census & land petitions to recover the exact Skye township (baile).',
    },
    {
        'id': 'sutherland',
        'corridor': 'highland-clearances',
        'origin': 'Sutherland (Strathnaver, Kildonan, Assynt, Golspie, Lairg, Clyne)',
        'key_estates_and_nrs_collections': [
            'Sutherland Estate Papers (National Library of Scotland Dep. 313 & Staffordshire Record Office D593)',
            'NRS Old Parish Registers & Kirk Session Minutes (Dornoch, Farr, Kildonan, Assynt)',
        ],
        'primary_settlement_hubs': [
            'Red River Settlement (Manitoba, 1811-1815 Kildonan settlers via Hudson\'s Bay Co.)',
            'West Zorra & East Nissouri (Oxford County) & Glengarry, Ontario',
            'Pictou & Earltown, Nova Scotia',
            'Otago, New Zealand & Geelong/Ballarat, Victoria, Australia',
        ],
        'bridge_notes': '1813-1821 Kildonan/Strathnaver clearances by Patrick Sellar & James Loch are uniquely well-documented in estate removal lists and Red River / Zorra Ontario local histories.',
    },
    {
        'id': 'mull',
        'corridor': 'highland-clearances',
        'origin': 'Isle of Mull, Iona & Morvern (Argyllshire — Kilninian, Kilmore, Torosay, Kilfinichen)',
        'key_estates_and_nrs_collections': [
            'Duke of Argyll / Inveraray Castle Papers & Mull Rental Rolls',
            'Maclaine of Lochbuie Papers (NRS GD174)',
            'HIES 1852-1857 lists (NRS HD4)',
        ],
        'primary_settlement_hubs': [
            'Cape Breton (Iona, Washabuck, Sydney Mines) & Antigonish/Pictou, Nova Scotia',
            'Middlesex, Elgin & Bruce Counties, Ontario',
            'Otago & Southland, New Zealand; Victoria, Australia',
        ],
        'bridge_notes': 'Check Mull & Morvern Church of Scotland OPRs (often 1766+) plus Argyllshire estate factor tacksmen rentals.',
    },
    {
        'id': 'lewis-harris',
        'corridor': 'highland-clearances',
        'origin': 'Isle of Lewis & Harris (Ross-shire / Inverness-shire — Stornoway, Lochs, Uig, Barvas, Harris)',
        'key_estates_and_nrs_collections': [
            'Seaforth / Matheson Estate Papers (NRS GD46 / Stornoway Castle)',
            'St Ann\'s Cape Breton & Waipu migration rolls (1817-1860)',
            '1923 Metagama & Marloch Canadian emigration manifests (Stornoway)',
        ],
        'primary_settlement_hubs': [
            'Eastern Townships, Quebec (Lingwick, Winslow, Bury, Scotstown — 1838-1850s Lewis emigrants)',
            'St Ann\'s, Cape Breton, Nova Scotia (1820+) -> Waipu, Northland, New Zealand (1851-1860, 6 ships)',
            'Patagonia / Falkland Islands (shepherds) & 1923 Metagama/Marloch to Ontario/Manitoba',
        ],
        'bridge_notes': 'Lewis families often went to St Ann\'s (Cape Breton) or Lingwick (Quebec) before secondary migration to Waipu, NZ (Norman McLeod\'s congregation).',
    },
    {
        'id': 'barra-uist',
        'corridor': 'highland-clearances',
        'origin': 'Barra, South Uist, North Uist & Benbecula (Outer Hebrides, Inverness-shire)',
        'key_estates_and_nrs_collections': [
            'Clanranald Estate Papers (NRS GD201) & Gordon of Cluny Papers (1851 clearances)',
            'Scottish Catholic Archives / ScotlandsPeople Roman Catholic Registers (RH21 — Barra, Bornish, Ardkenneth)',
        ],
        'primary_settlement_hubs': [
            'Cape Breton (Christmas Island, Barra Strait, Iona, Boisdale, Grand Narrows) & Antigonish, Nova Scotia',
            'Prince Edward Island (1772 Glenaladale settlers on Alexander)',
            'Dunedin / Otago, New Zealand & Queensland/Victoria, Australia',
        ],
        'bridge_notes': 'CRITICAL: Barra and South Uist were predominantly Roman Catholic — OPRs miss most families! Search ScotlandsPeople Roman Catholic Parish Registers (1805+ for Barra/South Uist).',
    },
    {
        'id': 'tiree-coll',
        'corridor': 'highland-clearances',
        'origin': 'Tiree & Coll (Argyllshire)',
        'key_estates_and_nrs_collections': [
            'Argyll Estate Papers (Inveraray Castle — famous 1776 & 1792 inhabitants lists of Tiree!)',
            'Tiree OPR (1766+)',
        ],
        'primary_settlement_hubs': [
            'Brock, Bruce, Huron & Victoria Counties, Ontario (Manilla/Mariposa/Osprey/Tiverton)',
            'Cape Breton & Nova Scotia',
            'Otago, New Zealand & Victoria, Australia',
        ],
        'bridge_notes': 'The 1776 Census of Tiree & Duke of Argyll estate rentals give household-by-household tenant rosters long before 1841.',
    },
    {
        'id': 'lochaber-glengarry',
        'corridor': 'highland-clearances',
        'origin': 'Lochaber, Glengarry, Knoydart & Moidart (Inverness-shire — Kilmonivaig, Kilmallie, Boleskine)',
        'key_estates_and_nrs_collections': [
            'MacDonell of Glengarry & Cameron of Lochiel Papers',
            'NRS Scottish Catholic Registers (Moidart/Morar/Braemar) + Military Fencible Muster Rolls (TNA WO)',
        ],
        'primary_settlement_hubs': [
            'Glengarry & Stormont Counties, Ontario (1784 Loyalist King\'s Royal Regt of NY + 1786 McDonnell ship MacDonald + 1804 Glengarry Fencibles)',
            'Antigonish, Pictou & Cape Breton, Nova Scotia',
            'Mohawk Valley, NY (pre-Revolutionary Sir William Johnson Highlanders)',
        ],
        'bridge_notes': 'Glengarry, Ontario Catholic registers (St. Raphael\'s, Alexandria) often preserve exact Inverness-shire parish of origin.',
    },
    {
        'id': 'ross-shire-kintail',
        'corridor': 'highland-clearances',
        'origin': 'Ross-shire & Wester Ross (Kintail, Lochalsh, Gairloch, Lochbroom, Strathconon)',
        'key_estates_and_nrs_collections': [
            'Seaforth Papers (NRS GD46) & Mackenzie of Gairloch Papers',
            'Lochbroom Hector (1773) passenger reconstructions',
        ],
        'primary_settlement_hubs': [
            'Pictou, Nova Scotia (1773 Ship Hector from Loch Broom/Ullapool) & Cape Breton (Middle River, Baddeck)',
            'Glengarry & Kincardine, Ontario',
            'Otago & Canterbury, New Zealand',
        ],
        'bridge_notes': 'Ship Hector (1773) established the foundational Pictou Gaelic settlement; check Pictou County Probate & Nova Scotia Land Petitions.',
    },
    # --- Wales (Coal, Slate & Y Wladfa Patagonia) ---
    {
        'id': 'glamorgan-merthyr',
        'corridor': 'welsh-coal-slate-patagonia',
        'origin': 'Glamorgan & Monmouthshire Coal/Iron Belt (Merthyr Tydfil, Aberdare, Rhondda, Swansea, Tredegar)',
        'key_estates_and_nrs_collections': [
            'Glamorgan Archives (Cardiff) & Gwent Archives (Ebbw Vale)',
            'TNA RG 4 Non-Conformist Chapels & National Library of Wales (NLW) Llandaff Probate',
        ],
        'primary_settlement_hubs': [
            'Pennsylvania Anthracite & Bituminous Coalfields (Scranton, Wilkes-Barre, Pottsville, Carbondale, Pittsburgh PA)',
            'Y Wladfa (Chubut Valley, Patagonia, Argentina — 1865 Mimosa & 1886 Vesta settlers from Aberdare/Merthyr/Mountain Ash)',
            'Utah (Spanish Fork, Malad ID — Welsh LDS coal-miner converts 1849-1870s)',
            'Newcastle / Hunter Valley coal district, NSW, Australia',
        ],
        'bridge_notes': 'Industrial migration pulled rural Cardiganshire/Carmarthenshire families into Merthyr/Rhondda first, then onward to PA coal towns or Patagonia.',
    },
    {
        'id': 'gwynedd-caernarfon-slate',
        'corridor': 'welsh-coal-slate-patagonia',
        'origin': 'Gwynedd Slate & North Wales Quarries (Caernarfonshire, Blaenau Ffestiniog, Bethesda, Llanberis, Anglesey)',
        'key_estates_and_nrs_collections': [
            'Gwynedd Archives (Caernarfon / Dolgellau) — Penrhyn & Dinorwig Quarry paybooks',
            'NLW Bangor Diocesan Probate (free online at library.wales)',
        ],
        'primary_settlement_hubs': [
            'Slate Valley of Vermont & New York (Poultney VT, Granville NY, Utica/Oneida County NY)',
            'Bangor & Slatington, Northampton County, Pennsylvania',
            'Y Wladfa (Chubut, Patagonia — Bethesda/Gaiman/Trelew chapels)',
        ],
        'bridge_notes': 'Welsh Calvinistic Methodist & Congregationalist Capel transfer letters (llythyrau cymundeb) routinely track quarrymen from Gwynedd straight to Utica NY or Poultney VT.',
    },
    {
        'id': 'ceredigion-carmarthen',
        'corridor': 'welsh-coal-slate-patagonia',
        'origin': 'Ceredigion (Cardiganshire) & Carmarthenshire Rural/Lead Parishes (Aberystwyth, Tregaron, Llanelli, Llandeilo)',
        'key_estates_and_nrs_collections': [
            'NLW Aberystwyth — St Davids Diocesan Probate (free online), Tithe Maps & Great Sessions',
            'Ceredigion Archives & Carmarthenshire Archives',
        ],
        'primary_settlement_hubs': [
            'Jackson & Gallia Counties, Ohio ("Little Wales" — 1818-1850s Oak Hill, Centerville)',
            'Y Wladfa (Chubut & Trevelin / Cwm Hyfryd, Patagonia, Argentina)',
            'Glamorgan / Rhondda internal industrial migration',
        ],
        'bridge_notes': 'Cardiganshire/Carmarthenshire families retained ap/ferch patronymic shifts into the 1810s-1830s; verify farm/tyddyn name on NLW Tithe Maps.',
    },
    # --- Cornwall ("Cousin Jack" Mining Diaspora) ---
    {
        'id': 'redruth-camborne',
        'corridor': 'cornish-mining',
        'origin': 'Redruth, Camborne, Illogan & Gwennap (West Cornwall Copper & Tin Core)',
        'key_estates_and_nrs_collections': [
            'Kresen Kernow (Redruth — parish registers, Methodist circuit books, mine cost-books)',
            'Cornish Online Parish Clerks (cornwall-opc-database.org) — free volunteer transcriptions',
        ],
        'primary_settlement_hubs': [
            'Keweenaw Peninsula / Copper Country, Michigan (Calumet, Houghton, Hancock, Eagle River)',
            'Moonta, Wallaroo & Kadina ("Australia\'s Little Cornwall") & Burra, South Australia (1845-1923)',
            'Grass Valley & Nevada City, California (1850s+ deep-quartz gold mining)',
            'Pachuca & Real del Monte, Hidalgo, Mexico (1824+ silver mines)',
            'Witwatersrand / Johannesburg, South Africa (1886+ deep gold reefs)',
        ],
        'bridge_notes': 'Gwennap, Redruth & Camborne were heavily Wesleyan & Bible Christian Methodist — check Methodist baptism circuits at Kresen Kernow if Anglican registers are blank!',
    },
    {
        'id': 'st-just-penwith',
        'corridor': 'cornish-mining',
        'origin': 'St Just in Penwith, Zennor, Madron & St Ives (West Penwith Tin & Copper)',
        'key_estates_and_nrs_collections': [
            'Kresen Kernow & Cornwall OPC (St Just in Penwith has unusually deep transcriptions)',
            'London Gazette Stannary winding-up notices',
        ],
        'primary_settlement_hubs': [
            'Butte, Montana; Grass Valley, California; Keweenaw County, Michigan',
            'Bendigo, Ballarat & St Arnaud, Victoria, Australia',
            'Mineral Point & Dodgeville, Iowa County, Wisconsin (1830s-1840s lead rush)',
        ],
        'bridge_notes': 'St Just miners frequently circulated back and forth across 3 continents (Cornwall -> Michigan -> South Africa -> Australia) within a single generation!',
    },
    {
        'id': 'st-agnes-breage',
        'corridor': 'cornish-mining',
        'origin': 'St Agnes, Perranzabuloe, Breage, Germoe & Wendron (Mid-West Cornwall Mining)',
        'key_estates_and_nrs_collections': [
            'Kresen Kernow & Cornwall OPC',
            'TNA BT 27 Outward Passenger Lists (Plymouth & Falmouth departures)',
        ],
        'primary_settlement_hubs': [
            'Mineral Point, Linden & Hazel Green, Wisconsin (early 1830s-1850s)',
            'Galena, Illinois & Keweenaw Peninsula, Michigan',
            'Burra & Kapunda, South Australia',
        ],
        'bridge_notes': 'Look for Plymouth & Falmouth departures in BT 27 (1890-1960) and South Australia Assisted Passage schemes (1846-1885).',
    },
    # --- Isle of Man & Brittany ---
    {
        'id': 'isle-of-man-emigration',
        'corridor': 'manx-emigration',
        'origin': 'Isle of Man (Douglas, Peel, Castletown, Ramsey, Andreas, Rushen, Malew)',
        'key_estates_and_nrs_collections': [
            'Manx National Heritage / iMuseum (imuseum.im — free Manx newspapers & Wills indexes)',
            'Manx Parish Registers (1598+) & Manx Civil Registration (1878+ B/D, 1849/1884 M)',
        ],
        'primary_settlement_hubs': [
            'Cleveland, Warrensville, Newburgh & Lake County, Ohio (1826-1870s — largest US Manx colony)',
            'Galena, Illinois & Utah (Manx converts)',
            'Victoria & South Australia goldfields',
        ],
        'bridge_notes': 'Because Isle of Man is NOT in England & Wales GRO, check iMuseum Manx newspapers (which routinely printed obituaries of "Manxmen abroad" in Ohio, Cleveland & Victoria!).',
    },
    {
        'id': 'brittany-diaspora',
        'corridor': 'breton-diaspora',
        'origin': 'Brittany / Breizh (Finistère 29, Morbihan 56, Côtes-d\'Armor 22, Ille-et-Vilaine 35, Loire-Atlantique 44)',
        'key_estates_and_nrs_collections': [
            'Archives départementales (archives.finistere.fr, archives.morbihan.fr, archives.cotesdarmor.fr)',
            'Insee MatchID (1970+ deaths) & Inscription Maritime (Brest, Lorient, Saint-Malo)',
        ],
        'primary_settlement_hubs': [
            'Paris (Montparnasse / 14th arrondissement & Saint-Denis post-1860s)',
            'Saint-Pierre-et-Miquelon & Newfoundland / Quebec (Terre-Neuvas fishing fleets)',
            'New England & New York (late 19th-c. maritime & textile immigrants)',
        ],
        'bridge_notes': 'French État Civil (1792+) always keeps married women under their birth maiden surname and lists parents\' ages/professions.',
    },
]


def cmd_highland_clearance_and_mining_bridge(args: argparse.Namespace) -> dict[str, Any]:
    origin_q = norm_key(args.origin)
    dest_q = norm_key(args.destination)
    corridor = args.corridor

    matches: list[dict[str, Any]] = []
    for row in DIASPORA_BRIDGES:
        if corridor != 'all' and row['corridor'] != corridor:
            continue
        if origin_q and origin_q != 'list':
            hay = norm_key(
                f"{row['id']} {row['origin']} {' '.join(row['key_estates_and_nrs_collections'])}"
            )
            if origin_q not in hay:
                continue
        if dest_q:
            dest_hay = norm_key(' '.join(row['primary_settlement_hubs']) + ' ' + row['bridge_notes'])
            if dest_q not in dest_hay:
                continue
        matches.append(row)

    return {
        'origin_filter': args.origin or None,
        'corridor_filter': corridor,
        'destination_filter': args.destination or None,
        'matched_count': len(matches),
        'bridges': matches,
        'available_origin_ids': [r['id'] for r in DIASPORA_BRIDGES],
        'tip': 'Use --origin list --corridor all to inspect all 16 Highland, Welsh, Cornish, Manx, and Breton diaspora bridges.',
    }


# ---------------------------------------------------------------------------
# 7. Deterministic: 6-Topic Deep Celtic Archival Router (route-celtic)
# ---------------------------------------------------------------------------

CELTIC_ROUTES: dict[str, dict[str, Any]] = {
    'scottish-highlands-hebrides': {
        'nation': 'Scottish Highlands & Hebrides (Gàidhealtachd)',
        'year_span': '1553–present (practical Highland parish survival mostly 1770s–present)',
        'verified_live_cli_tools': [
            'uk-gazette-celtic --edition edinburgh --region highlands (VERIFIED HTTP 200)',
            'dnb-celtic --region scotland-highland (VERIFIED HTTP 200)',
            'wikidata-celtic (gd/en labels + P625 coordinates, VERIFIED HTTP 200)',
            'ia-celtic-diaspora --scope highland-clearances-gaelic / cape-breton-nova-scotia-diaspora (VERIFIED HTTP 200)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'National Records of Scotland (NRS) — Gifts & Deposits (GD) Estate Papers & HD4 HIES Emigration Lists',
                'status': 'DOCUMENTED',
                'url': 'https://catalogue.nrscotland.gov.uk/',
                'notes': 'Essential for pre-1841 tenants! Factor rentals, croft rolls, tacksmen leases, removal orders, and 1852-1857 Highland & Island Emigration Society lists.',
            },
            {
                'repository': 'ScotlandsPeople (OPRs, Kirk Sessions, Roman Catholic Registers RH21, 1855+ Statutory, 1841–1921 Censuses)',
                'status': 'DOCUMENTED',
                'url': 'https://www.scotlandspeople.gov.uk/',
                'notes': '1855 Golden Year certs & 1855+ death certs (parents\' names + mother\'s maiden surname); Catholic registers crucial for Barra, South Uist, Lochaber, Morar.',
            },
            {
                'repository': 'Napier Commission (1883-1884) & Crofters Commission (1886+)',
                'status': 'DOCUMENTED',
                'url': 'https://www.uhi.ac.uk/',
                'notes': 'Sworn testimony from Hebridean & Highland crofters naming generational tenancies and clearances.',
            },
        ],
        'critical_traps': [
            'Highland OPR gaps: many Hebridean/Highland Church of Scotland registers do not survive before 1790-1820, and burials were rarely recorded.',
            'Gaelic <-> English given-name shifts (Alasdair=Alexander, Aonghas=Angus/Aeneas, Gilleasbaig=Archibald, Mòrag=Marion/Sarah, Oighrig=Effie).',
            'Living-privacy rule: Scottish statutory images on ScotlandsPeople observe 100y Birth / 75y Marriage / 50y Death closures.',
        ],
    },
    'wales-cymru-capel-patagonia': {
        'nation': 'Wales (Cymru) & Y Wladfa (Welsh Patagonia)',
        'year_span': '1542–present',
        'verified_live_cli_tools': [
            'uk-gazette-celtic --edition london --region wales (VERIFIED HTTP 200)',
            'dnb-celtic --region wales (VERIFIED HTTP 200)',
            'wikidata-celtic (cy/en labels + P625 coordinates, VERIFIED HTTP 200)',
            'ia-celtic-diaspora --scope wales-capel-patagonia (VERIFIED HTTP 200)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'National Library of Wales (NLW) — Free Pre-1858 Welsh Probate, Tithe Maps & Welsh Newspapers (1804–1919)',
                'status': 'DOCUMENTED',
                'url': 'https://www.library.wales/',
                'notes': 'Centralized free indexes/images for Bangor, St Asaph, St Davids, Llandaff, Brecon & Hawarden wills + Great Sessions (1542-1830) + newspapers.library.wales.',
            },
            {
                'repository': 'Welsh Non-Conformist (Capel) Registers (TNA RG 4 & NLW / County Archives)',
                'status': 'DOCUMENTED',
                'url': 'https://discovery.nationalarchives.gov.uk/',
                'notes': 'CRITICAL: After ~1780, huge shares of Welsh families left the Anglican Church for Calvinistic Methodist, Independent & Baptist chapels. If Anglican parish books are empty, check TNA RG 4 and NLW chapel registers!',
            },
            {
                'repository': 'Y Wladfa / Chubut Patagonia Archives (Asociación Galesa / Museo Histórico Regional Gaiman / Mimosa 1865)',
                'status': 'DOCUMENTED',
                'url': 'https://www.glaniad.com/',
                'notes': '1865 Mimosa (153 settlers) & subsequent Chubut Valley (Rawson, Gaiman, Trelew, Trevelin) Welsh chapel & civil records.',
            },
        ],
        'critical_traps': [
            'Late patronymic stabilization (ap/ab/ferch): rural Welsh surnames stayed fluid until 1700s-1830s.',
            'Common-surname triangulation: "John Jones" or "David Davies" requires tyddyn (farm/cottage) name + occupation + Capel membership.',
            '1841 Census age rounding (15+ rounded down to nearest 5) & Monmouthshire historical-vs-modern boundary confusion.',
        ],
    },
    'cornwall-kernow-mining': {
        'nation': 'Cornwall (Kernow) & "Cousin Jack" Global Mining Diaspora',
        'year_span': '1538–present',
        'verified_live_cli_tools': [
            'uk-gazette-celtic --edition london --region cornwall --topic mining-stannary (VERIFIED HTTP 200)',
            'dnb-celtic --region cornwall (VERIFIED HTTP 200)',
            'wikidata-celtic (kw/en labels + P625 coordinates, VERIFIED HTTP 200)',
            'ia-celtic-diaspora --scope cornwall-cousin-jack-mining (VERIFIED HTTP 200)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'Cornwall Online Parish Clerks (OPC)',
                'status': 'DOCUMENTED',
                'url': 'https://www.cornwall-opc-database.org/',
                'notes': 'One of the richest FREE volunteer parish transcription databases in Britain (baptisms, marriages, burials, wills, census, militia, bastardy).',
            },
            {
                'repository': 'Kresen Kernow (Redruth — Cornwall Archives & Cornish Studies Library)',
                'status': 'DOCUMENTED',
                'url': 'https://kresenkernow.org/',
                'notes': 'Holds Anglican parish registers, Wesleyan & Bible Christian Methodist circuit registers, mine cost-books & estate records.',
            },
            {
                'repository': 'Cornwall Stannary Courts & Duchy of Cornwall Archives',
                'status': 'DOCUMENTED',
                'url': 'https://www.duchyofcornwall.org/',
                'notes': 'Tinners\' court disputes, mining leases, and London Gazette winding-up notices for Cornish cost-book mines.',
            },
        ],
        'critical_traps': [
            'Heavy Methodism (Wesleyan & Bible Christian): many 1790-1850 Cornish miners married in Anglican church (pre-1837 law) but baptized exclusively in Methodist chapels!',
            'Repeat Cousin Jack migration: a Cornish miner born in Redruth might have children born in Michigan, South Australia, and South Africa before retiring back in Cornwall.',
        ],
    },
    'isle-of-man-manx': {
        'nation': 'Isle of Man (Ellan Vannin)',
        'year_span': '1598–present',
        'verified_live_cli_tools': [
            'uk-gazette-celtic --edition london --region isle-of-man (VERIFIED HTTP 200)',
            'dnb-celtic --region isle-of-man (VERIFIED HTTP 200)',
            'wikidata-celtic (gv/en labels + P625 coordinates, VERIFIED HTTP 200)',
            'ia-celtic-diaspora --scope isle-of-man-manx (VERIFIED HTTP 200)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'iMuseum — Manx National Heritage (Newspapers, Wills, Monumental Inscriptions, Photos)',
                'status': 'DOCUMENTED',
                'url': 'https://www.imuseum.im/',
                'notes': 'FREE searchable digitized Manx newspapers (1790s+) and Manx Archdeaconry/Episcopal wills & probate indexes.',
            },
            {
                'repository': 'Manx Civil Registration (General Registry, Douglas) & Parish Registers (1598+)',
                'status': 'DOCUMENTED',
                'url': 'https://www.gov.im/categories/births-deaths-and-marriages/',
                'notes': 'Crown Dependency EXCLUDED from England & Wales GRO and 1939 RG 101 Register! Civil B/D started 1878; civil marriages 1849 (dissident)/1884 (all).',
            },
        ],
        'critical_traps': [
            'Do NOT expect Manx vital events in England & Wales GRO (FreeBMD/gro.gov.uk) or 1939 RG 101!',
            'Manx Qu-/K-/C- surnames (Qualtrough, Quilliam, Quirk, Quayle, Kermode, Kneale, Clucas) lose "Mac" in Manx Gaelic; watch for rare early "Mac-" or English-phonetic spellings abroad.',
        ],
    },
    'brittany-breizh': {
        'nation': 'Brittany (Breizh — Finistère 29, Morbihan 56, Côtes-d\'Armor 22, Ille-et-Vilaine 35, Loire-Atlantique 44)',
        'year_span': '1500s–present',
        'verified_live_cli_tools': [
            'wikidata-celtic (br/fr/en labels + P625 + INSEE P374 codes, VERIFIED HTTP 200)',
            'ia-celtic-diaspora --scope brittany-breizh (VERIFIED HTTP 200)',
            'dnb-celtic --region brittany (VERIFIED HTTP 200)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'Archives départementales du Finistère (29), Morbihan (56), Côtes-d\'Armor (22), Ille-et-Vilaine (35), Loire-Atlantique (44)',
                'status': 'DOCUMENTED',
                'url': 'https://archives.finistere.fr/',
                'notes': 'Free high-resolution scans of État Civil (1792+), Tables Décennales (10-year indexes), Registres Paroissiaux (pre-1792), Recensements & Matricules Militaires.',
            },
            {
                'repository': 'MatchID INSEE French Death Index (1970–present) & Inscription Maritime (Brest/Lorient/Saint-Malo)',
                'status': 'DOCUMENTED',
                'url': 'https://deces.matchid.io/',
                'notes': 'Also accessible via french-belgian-francophone-genealogy CLI! Maritime inscriptions cover Breton sailors and Terre-Neuvas.',
            },
        ],
        'critical_traps': [
            'Loire-Atlantique (44, Nantes) is administratively in Pays de la Loire today, though historically part of Brittany — search Dept 44 archives separately!',
            '1792–1805 French Republican Calendar dates (An I–An XIV) appear in all Breton État Civil.',
        ],
    },
    'celtic-clan-anti-myth-firewall': {
        'nation': 'Celtic Clan, Sept, Tartan & "Coat of Arms" Anti-Myth Firewall',
        'year_span': 'All eras',
        'verified_live_cli_tools': [
            'decode-celtic-names (deterministic surname & firewall audit)',
        ],
        'documented_primary_repositories': [
            {
                'repository': 'Court of the Lord Lyon (Edinburgh) & National Records of Scotland',
                'status': 'DOCUMENTED',
                'url': 'https://www.courtofthelordlyon.scot/',
                'notes': 'Official heraldic authority proving arms are personal property inherited by specific legal heirs—never "clan" or "surname" crests.',
            },
        ],
        'critical_traps': [
            'MYTH 1 (Surname = Bloodline): Sharing a Highland clan surname (MacDonald, Campbell, MacKenzie) does NOT prove descent from a chief. Tenants adopted protectors\' surnames via feudal allegiance and manrent bonds.',
            'MYTH 2 ("Clan Septs"): Modern commercial sept lists conflate unrelated families who happened to rent land inside a clan territory.',
            'MYTH 3 ("Ancient Clan Tartans"): Standardized clan tartans were largely codified/invented in the 1815-1842 Romantic/Victorian era (1822 George IV visit, Vestiarium Scoticum).',
            'MYTH 4 ("Family Coat of Arms"): No such thing exists in Scottish or English heraldry; coats of arms belong to one individual and specific heirs by grant or matriculation.',
            'MYTH 5 (Welsh "Royal Princes" & Cornish "Norman Knights"): Unverified 19th-century pedigrees skipping 1600s-1700s parish proof must be rejected under GPS standards.',
        ],
    },
}


def cmd_route_celtic(args: argparse.Namespace) -> dict[str, Any]:
    topic = args.topic
    entry = CELTIC_ROUTES[topic]
    return {
        'topic': topic,
        'year_window': {'from': args.year_from, 'to': args.year_to},
        'surname': args.surname.strip() or None,
        'place': args.place.strip() or None,
        **entry,
        'living_privacy_rule': (
            'Do NOT expose PII (exact birth dates, addresses, living parents/spouses) for living persons '
            'or unverified post-1925 births in public trees, reports, or GEDCOM exports.'
        ),
    }


# ---------------------------------------------------------------------------
# Output & CLI Entrypoint
# ---------------------------------------------------------------------------

def write_output(data: dict[str, Any], path: str) -> None:
    out_abs = os.path.abspath(path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(f'Wrote {path}')


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            'Celtic Britain & Brittany Genealogy CLI '
            '(Scottish Highlands & Hebrides, Wales, Cornwall, Isle of Man, Brittany)'
        )
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. uk-gazette-celtic
    p_gaz = sub.add_parser('uk-gazette-celtic', help='Search Official UK Gazettes (London & Edinburgh) JSON API')
    p_gaz.add_argument('--query', required=True, help='Surname, estate, regiment, mine, or parish')
    p_gaz.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh'], help='Gazette edition')
    p_gaz.add_argument(
        '--region',
        default='all',
        choices=['all', 'highlands', 'wales', 'cornwall', 'isle-of-man'],
        help='Optional Celtic regional keyword bias',
    )
    p_gaz.add_argument(
        '--topic',
        default='all',
        choices=['all', 'estates-probate', 'highland-regiments', 'mining-stannary', 'bankruptcy-insolvency', 'name-change'],
        help='Optional statutory notice topic bias',
    )
    p_gaz.add_argument('--start-year', type=int, default=None, help='Optional start year (YYYY)')
    p_gaz.add_argument('--end-year', type=int, default=None, help='Optional end year (YYYY)')
    p_gaz.add_argument('--page', type=int, default=1, help='Results page (default 1)')
    p_gaz.add_argument('--limit', type=int, default=15, help='Max records (1-100)')
    p_gaz.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. dnb-celtic
    p_dnb = sub.add_parser('dnb-celtic', help='Search Dictionary of National Biography via Wikisource API')
    p_dnb.add_argument('--query', default='', help='Person, place, or surname (e.g. "Flora Macdonald", "Owain Glyndwr")')
    p_dnb.add_argument(
        '--region',
        default='all',
        choices=['all', 'scotland-highland', 'wales', 'cornwall', 'isle-of-man', 'brittany'],
        help='Optional regional bias',
    )
    p_dnb.add_argument('--page-title', default='', help='Exact Wikisource DNB page title to fetch directly')
    p_dnb.add_argument('--fetch-extract', action='store_true', help='Fetch plain-text opening extract of top hit')
    p_dnb.add_argument('--extract-chars', type=int, default=2400, help='Max characters for extract')
    p_dnb.add_argument('--limit', type=int, default=10, help='Max search hits (1-25)')
    p_dnb.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. wikidata-celtic
    p_wd = sub.add_parser('wikidata-celtic', help='Resolve Celtic places (gd/cy/kw/gv/br/en) + P625 coords via Wikidata API')
    p_wd.add_argument('--query', required=True, help='Place name (e.g. "Skye", "Aberystwyth", "Redruth", "Peel")')
    p_wd.add_argument('--language', default='en', choices=['en', 'gd', 'cy', 'kw', 'gv', 'br', 'fr'], help='Search language')
    p_wd.add_argument('--place-only', action=argparse.BooleanOptionalAction, default=True, help='Exclude human (Q5) entities (default true)')
    p_wd.add_argument('--celtic-only', action='store_true', help='Filter to Scotland/Wales/Cornwall/Isle of Man/Brittany bbox or country')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. ia-celtic-diaspora
    p_ia = sub.add_parser('ia-celtic-diaspora', help='Search Internet Archive primary volumes for Celtic diaspora & archives')
    p_ia.add_argument('--query', required=True, help='Search terms (surname, island, valley, ship, mine)')
    p_ia.add_argument(
        '--scope',
        default='all',
        choices=list(IA_SCOPE_CLAUSES.keys()),
        help='Archive scope filter',
    )
    p_ia.add_argument('--sort', default='downloads', choices=['relevance', 'downloads', 'date'], help='Sort order')
    p_ia.add_argument('--page', type=int, default=1, help='Page number')
    p_ia.add_argument('--limit', type=int, default=10, help='Max items (1-50)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. decode-celtic-names
    p_dec = sub.add_parser('decode-celtic-names', help='Decode Welsh ap/ab, Gaelic names/sloinneadh, Manx Qu/K/C, Cornish & Breton names')
    p_dec.add_argument('--name', required=True, help='Given name, surname, or full name (e.g. "Price", "Gilleasbaig", "Qualtrough")')
    p_dec.add_argument(
        '--culture',
        default='auto',
        choices=['auto', 'welsh', 'scottish-gaelic', 'manx', 'cornish', 'breton'],
        help='Cultural scope (default auto)',
    )
    p_dec.add_argument('--show-tables', action='store_true', help='Include full reference tables in JSON output')
    p_dec.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 6. highland-clearance-and-mining-bridge
    p_br = sub.add_parser(
        'highland-clearance-and-mining-bridge',
        help='Map Highland estates/islands, Welsh coal/slate counties & Cornish parishes to diaspora hubs',
    )
    p_br.add_argument('--origin', default='list', help='Origin keyword or ID (e.g. "skye", "sutherland", "redruth", "glamorgan", "list")')
    p_br.add_argument(
        '--corridor',
        default='all',
        choices=['all', 'highland-clearances', 'welsh-coal-slate-patagonia', 'cornish-mining', 'manx-emigration', 'breton-diaspora'],
        help='Diaspora corridor filter',
    )
    p_br.add_argument('--destination', default='', help='Optional destination filter (e.g. "Cape Breton", "Patagonia", "Michigan", "Waipu")')
    p_br.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 7. route-celtic
    p_rt = sub.add_parser('route-celtic', help='Route research across 6 Celtic archival topics & anti-myth firewalls')
    p_rt.add_argument(
        '--topic',
        required=True,
        choices=list(CELTIC_ROUTES.keys()),
        help='Target Celtic nation or anti-myth topic',
    )
    p_rt.add_argument('--year-from', type=int, default=1700, help='Start year')
    p_rt.add_argument('--year-to', type=int, default=1940, help='End year')
    p_rt.add_argument('--surname', default='', help='Optional surname')
    p_rt.add_argument('--place', default='', help='Optional parish, island, valley, or town')
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    args = parser.parse_args()
    try:
        if args.command == 'uk-gazette-celtic':
            data = cmd_uk_gazette_celtic(args)
        elif args.command == 'dnb-celtic':
            data = cmd_dnb_celtic(args)
        elif args.command == 'wikidata-celtic':
            data = cmd_wikidata_celtic(args)
        elif args.command == 'ia-celtic-diaspora':
            data = cmd_ia_celtic_diaspora(args)
        elif args.command == 'decode-celtic-names':
            data = cmd_decode_celtic_names(args)
        elif args.command == 'highland-clearance-and-mining-bridge':
            data = cmd_highland_clearance_and_mining_bridge(args)
        elif args.command == 'route-celtic':
            data = cmd_route_celtic(args)
        else:
            raise ValueError(f'Unknown command {args.command}')
        write_output(data, args.output)
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
