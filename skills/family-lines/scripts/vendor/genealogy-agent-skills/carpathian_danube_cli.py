#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Hungarian, Romanian, Moldovan & Carpathian Basin Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  matricula-danube      Search Matricula Online (data.matricula-online.eu/en/suchen/)
                        for Burgenland, Vojvodina/Subotica & Danube-border registers
  wikidata-carpathian   Resolve Carpathian/Danube places & figures across hu, ro, de,
                        sk, sr, uk, hr, en + P625 coords via Wikidata MediaWiki API
  europeana-danube      Search Europeana v2 digitized collections for Hungary, Romania,
                        Moldova, Austria, Slovakia, Serbia, Croatia & Ukraine
  ia-danube-swabian     Search Internet Archive for Ortsfamilienbücher, 1873/1913
                        Helységnévtár gazetteers & Transylvanian/Banat/Romanian works

Deterministic offline forensic & routing subcommands:
  decode-danube-names      Hungarian SURNAME Given reversal warnings, -né married-woman
                           trap parser, 1815-1945 Névváltoztatások Magyarization map,
                           Romanian/Moldovan Cyrillic & Saxon/Danube Swabian variants
  convert-carpathian-dates Exact Julian <-> Gregorian JDN converter with Romania Old
                           Kingdom (1919), Bessarabia/Moldova (1918/1919), Serbia/Banat
                           (1919) & Habsburg/Hungarian calendar context
  route-carpathian         Deep 6-region archival router with VERIFIED vs DOCUMENTED tags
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
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/carpathian_danube_ratelimit.lock'
MIN_INTERVAL = 1.0  # polite 1 req/s ceiling across concurrent processes
CURRENT_YEAR = 2026
USER_AGENT = (
    'GenealogyCarpathianDanubeCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

MATRICULA_SEARCH_URL = 'https://data.matricula-online.eu/en/suchen/'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def strip_tags(s: str) -> str:
    return re.sub(r'\s+', ' ', html_lib.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


# =============================================================================
# Cross-Process Rate-Limited HTTP Client (1 req/s via fcntl)
# =============================================================================
class RateLimitError(Exception):
    """Raised when an upstream API persistently returns HTTP 429."""


def _acquire_rate_limit_slot() -> None:
    lock_dir = os.path.dirname(LOCK_FILE)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)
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


def rate_limited_fetch(
    url: str,
    timeout: int = 30,
    retries: int = 3,
    accept: str = 'application/json, text/html, */*',
) -> str:
    """Polite cross-process fcntl-locked 1 req/s HTTP GET with exponential backoff."""
    for attempt in range(retries):
        _acquire_rate_limit_slot()
        req = urllib_request.Request(
            url,
            headers={
                'User-Agent': USER_AGENT,
                'Accept': accept,
                'Accept-Language': 'en-US,en;q=0.9,hu;q=0.8,ro;q=0.8,de;q=0.7',
            },
            method='GET',
        )
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode('utf-8', errors='replace')
                if 'Making sure you&#39;re not a bot!' in body or '_Incapsula_Resource' in body:
                    raise RuntimeError(
                        f'Upstream anti-bot gate encountered at {url}; inspect interactively without bypassing.'
                    )
                return body
        except urllib_error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                wait_s = 2 ** attempt
                print(f'HTTP {exc.code} on {url}, retrying in {wait_s}s...', file=sys.stderr)
                time.sleep(wait_s)
                continue
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:500]
            except OSError:
                err_body = str(exc.reason)
            if exc.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {err_body}') from exc
            raise RuntimeError(f'HTTP {exc.code} from {url}: {err_body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(url: str, timeout: int = 30, retries: int = 3) -> dict | list:
    raw = rate_limited_fetch(url, timeout=timeout, retries=retries, accept='application/json')
    return json.loads(raw)


# =============================================================================
# Subcommand 1: matricula-danube (Live Matricula Online)
# =============================================================================
MATRICULA_DIOCESE_ALIASES = {
    'burgenland-rk': '24',       # Burgenland: Rk. Pfarren | Österreich
    'burgenland-ev': '340',      # Burgenland: Ev. Kirchen A.B. und H.B. | Österreich
    'subotica': '11',            # Subotica (Суботица), Istorijski arhiv | Serbien
    'vojvodina': '406',          # Arhiv Vojvodine | Serbien
    'wien-rk': '2',              # Wien/Niederösterreich (Osten): Rk. Erzdiözese Wien
    'wien-ev-ab': '14',          # Wien: Ev. Kirche A.B.
    'wien-ev-hb': '19',          # Wien: Ev. Kirche H.B.
    'graz-seckau': '8',          # Steiermark: Rk. Diözese Graz-Seckau
}


def parse_matricula_parish_books(parish_url: str) -> dict:
    """Fetch a Matricula parish page and extract register signature, type, date span & external links."""
    html = rate_limited_fetch(parish_url, accept='text/html')
    books: list[dict] = []
    pattern = re.compile(
        r'<tr>\s*<td[^>]*>.*?href="([^"]+)"[^>]*>.*?</a>.*?</td>\s*'
        r'<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>'
        r'(?:\s*<tr class="collapse"[^>]*>\s*<td[^>]*>(.*?)</td>\s*</tr>)?',
        re.S,
    )
    for m in pattern.finditer(html):
        viewer_path = m.group(1).strip()
        signature = strip_tags(m.group(2))
        register_type = strip_tags(m.group(3))
        date_range = strip_tags(m.group(4))
        details_html = m.group(5) or ''
        details: dict[str, str] = {}
        for dt_m in re.finditer(r'<dt>(.*?)</dt>\s*<dd>(.*?)</dd>', details_html, re.S):
            k = strip_tags(dt_m.group(1))
            v = strip_tags(dt_m.group(2))
            if k:
                details[k] = v
        books.append({
            'signature': signature,
            'register_type': register_type,
            'date_range': date_range,
            'viewer_url': urllib_parse.urljoin('https://data.matricula-online.eu', viewer_path),
            'details': details,
        })

    external_links: list[dict[str, str]] = []
    if not books:
        skip_hosts = (
            'enable-javascript.com',
            'icar-us.eu',
            'wikimedia.at',
            'matricula-online.eu',
            'googletagmanager.com',
        )
        for ext_m in re.finditer(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', html, re.S):
            href = ext_m.group(1).strip()
            if any(h in href for h in skip_hosts):
                continue
            label = strip_tags(ext_m.group(2))
            if label:
                external_links.append({'label': label, 'url': href})

    return {'books': books, 'external_archive_links': external_links}


def cmd_matricula_danube(args: argparse.Namespace) -> dict:
    place = args.place.strip()
    diocese_raw = args.diocese.strip()
    diocese = MATRICULA_DIOCESE_ALIASES.get(diocese_raw.lower(), diocese_raw)
    if not place and not diocese:
        raise ValueError('Provide at least --place or --diocese (e.g., --place "Eisenstadt" or --diocese subotica).')

    limit = max(1, min(args.limit, 50))
    fetch_books = max(0, min(args.fetch_books, 5))
    params = {'place': place, 'diocese': diocese}
    url = MATRICULA_SEARCH_URL + '?' + urllib_parse.urlencode(params)
    html = rate_limited_fetch(url, accept='text/html')

    item_re = re.compile(
        r'<a class="list-group-item list-group-item-action" href="([^"]+)"[^>]*>(.*?)</a>',
        re.S,
    )
    results: list[dict] = []
    for m in item_re.finditer(html):
        href = m.group(1).strip()
        inner = m.group(2)
        title_m = re.search(r'<span class="text-primary">(.*?)</span>', inner, re.S)
        meta_m = re.search(r'<span class="text-muted">(.*?)</span>', inner, re.S)
        title = strip_tags(title_m.group(1)) if title_m else strip_tags(inner)
        meta = strip_tags(meta_m.group(1)) if meta_m else ''
        full_url = urllib_parse.urljoin('https://data.matricula-online.eu', href)
        results.append({
            'parish': title,
            'jurisdiction_diocese': meta,
            'url': full_url,
            'path': href,
        })
        if len(results) >= limit:
            break

    books_fetched = 0
    for rec in results:
        if books_fetched >= fetch_books:
            break
        parsed = parse_matricula_parish_books(rec['url'])
        rec['books'] = parsed['books']
        rec['book_count'] = len(parsed['books'])
        if parsed['external_archive_links']:
            rec['external_archive_links'] = parsed['external_archive_links']
        books_fetched += 1

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'portal': 'Matricula Online (ICARUS)',
        'query': {'place': place, 'diocese': diocese, 'diocese_input': diocese_raw},
        'search_url': url,
        'diocese_aliases': MATRICULA_DIOCESE_ALIASES,
        'returned_count': len(results),
        'books_fetched_parishes': books_fetched,
        'results': results,
        'coverage_note': (
            'Matricula Online provides live digitized registers for Burgenland (pre-1921 Western Hungary: '
            'Ev. A.B./H.B. & Rk. Pfarren), Subotica/Szabadka & Bajmok/Nagelsdorf (Bács-Bodrog / Vojvodina), '
            'and Austrian border dioceses. Core Hungary (1895+ civil & church books), Transylvania/Banat (ANR), '
            'Moldova (ANRM), and Slovakia (Štátne archívy) are NOT hosted on Matricula and sit in DOCUMENTED portals.'
        ),
    }


# =============================================================================
# Subcommand 2: wikidata-carpathian (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = ('hu', 'ro', 'de', 'sk', 'sr', 'uk', 'hr', 'en', 'ru', 'pl', 'la', 'yi')

WIKIDATA_COUNTRY_QIDS: dict[str, set[str]] = {
    'hungary': {'Q28', 'Q171150', 'Q28513', 'Q131964', 'Q533534'},
    'romania': {'Q218', 'Q184775', 'Q171150', 'Q28513', 'Q131964', 'Q12560'},
    'moldova': {'Q217', 'Q218', 'Q34266', 'Q15180', 'Q170895'},
    'slovakia': {'Q214', 'Q171150', 'Q28513', 'Q33946'},
    'serbia': {'Q403', 'Q171150', 'Q28513', 'Q36704', 'Q12560'},
    'austria': {'Q40', 'Q28513', 'Q131964', 'Q171150'},
    'ukraine': {'Q212', 'Q171150', 'Q28513', 'Q34266', 'Q15180', 'Q33946'},
    'croatia': {'Q224', 'Q171150', 'Q28513', 'Q131964', 'Q36704'},
}


def _extract_claim_qids(claims: dict, prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'wikibase-entityid':
            qid = dv.get('value', {}).get('id')
            if qid:
                out.append(qid)
    return out


def _extract_claim_strings(claims: dict, prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'string':
            val = dv.get('value')
            if val:
                out.append(str(val))
    return out


def _extract_claim_monolingual(claims: dict, prop: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'monolingualtext':
            val = dv.get('value', {})
            text = val.get('text')
            lang = val.get('language')
            if text:
                out.append({'language': str(lang or ''), 'text': str(text)})
    return out


def _extract_claim_times(claims: dict, prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'time':
            t = dv.get('value', {}).get('time')
            if t:
                out.append(t.lstrip('+'))
    return out


def _extract_coord(claims: dict) -> dict | None:
    for c in claims.get('P625', []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'globecoordinate':
            val = dv.get('value', {})
            return {
                'latitude': val.get('latitude'),
                'longitude': val.get('longitude'),
            }
    return None


def _pick_label(entity: dict, langs: tuple[str, ...]) -> str | None:
    labels = entity.get('labels', {})
    for lang in langs:
        if lang in labels:
            return labels[lang].get('value')
    if labels:
        return labels[next(iter(labels))].get('value')
    return None


def _pick_desc(entity: dict, langs: tuple[str, ...]) -> str | None:
    descs = entity.get('descriptions', {})
    for lang in langs:
        if lang in descs:
            return descs[lang].get('value')
    if descs:
        return descs[next(iter(descs))].get('value')
    return None


def cmd_wikidata_carpathian(args: argparse.Namespace) -> dict:
    lang = args.language.strip() or 'en'
    limit = max(1, min(15, args.limit))
    search_limit = min(25, max(limit * 3, 10))
    search_params = urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'format': 'json',
        'limit': search_limit,
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    search_data = rate_limited_get_json(search_url)
    hits = search_data.get('search', []) if isinstance(search_data, dict) else []
    qids = [h['id'] for h in hits if 'id' in h]

    if not qids:
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities; avoids WDQS SPARQL 429s)',
            'query': args.query,
            'filters': {'kind': args.kind, 'country': args.country, 'language': lang},
            'query_urls': [search_url],
            'returned': 0,
            'results': [],
        }

    lang_list = '|'.join(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    ent_params = urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids[:25]),
        'languages': lang_list,
        'props': 'labels|aliases|descriptions|claims|sitelinks',
        'format': 'json',
    })
    ent_url = f'{WIKIDATA_API_URL}?{ent_params}'
    ent_data = rate_limited_get_json(ent_url)
    entities = ent_data.get('entities', {}) if isinstance(ent_data, dict) else {}

    ref_qids: set[str] = set()
    ref_props = ('P31', 'P131', 'P17', 'P485', 'P19', 'P20', 'P22', 'P25', 'P27')
    for qid in qids[:25]:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ref_props:
            ref_qids.update(_extract_claim_qids(claims, prop)[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_params = urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': f'{lang}|en|hu|ro|de|sk|sr|uk|hr',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        for r_qid, r_ent in (ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}).items():
            lbl = _pick_label(r_ent, (lang, 'en', 'hu', 'ro', 'de', 'sk', 'sr', 'uk', 'hr'))
            if lbl:
                ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = tuple(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    target_country_qids = WIKIDATA_COUNTRY_QIDS.get(args.country, set())

    results = []
    for qid in qids:
        if len(results) >= limit:
            break
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p31 = _extract_claim_qids(claims, 'P31')
        p17 = _extract_claim_qids(claims, 'P17')
        p27 = _extract_claim_qids(claims, 'P27')
        is_human = 'Q5' in p31

        if args.kind == 'person' and not is_human:
            continue
        if args.kind == 'place' and is_human:
            continue
        if args.country != 'any' and target_country_qids:
            country_set = set(p17) | set(p27)
            if country_set and not (country_set & target_country_qids):
                continue

        labels_dict = ent.get('labels', {})
        multilingual_names = {
            lc: labels_dict[lc]['value']
            for lc in ('hu', 'ro', 'de', 'sk', 'sr', 'uk', 'hr', 'en', 'ru')
            if lc in labels_dict and labels_dict[lc].get('value')
        }
        aliases_dict = ent.get('aliases', {})
        historical_aliases: dict[str, list[str]] = {}
        for lc in ('hu', 'ro', 'de', 'sk', 'sr', 'uk', 'hr', 'en', 'ru'):
            vals = [a.get('value') for a in aliases_dict.get(lc, []) if a.get('value')]
            if vals:
                historical_aliases[lc] = vals[:6]

        sitelinks = ent.get('sitelinks', {})
        wiki_urls = {}
        for sk in ('enwiki', 'huwiki', 'rowiki', 'dewiki', 'skwiki', 'srwiki', 'ukwiki', 'hrwiki'):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_lang = sk.replace('wiki', '')
                title_enc = urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
                wiki_urls[sk] = f'https://{wiki_lang}.wikipedia.org/wiki/{title_enc}'

        item_out = {
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': _pick_label(ent, lang_order),
            'description': _pick_desc(ent, lang_order),
            'entity_kind': 'person' if is_human else 'place_or_concept',
            'multilingual_names': multilingual_names,
            'historical_and_local_aliases': historical_aliases,
            'native_labels_p1705': _extract_claim_monolingual(claims, 'P1705')[:6],
            'official_names_p1448': _extract_claim_monolingual(claims, 'P1448')[:6],
            'instance_of_p31': fmt_qids(p31[:6]),
            'country_p17': fmt_qids(p17[:5]),
            'admin_hierarchy_p131': fmt_qids(_extract_claim_qids(claims, 'P131')[:8]),
            'coordinates_p625': _extract_coord(claims),
            'geonames_id_p1566': _extract_claim_strings(claims, 'P1566')[:2],
            'archives_at_p485': fmt_qids(_extract_claim_qids(claims, 'P485')[:5]),
            'wikipedia_urls': wiki_urls,
        }
        if is_human:
            item_out['person_claims'] = {
                'date_of_birth_p569': _extract_claim_times(claims, 'P569')[:2],
                'place_of_birth_p19': fmt_qids(_extract_claim_qids(claims, 'P19')[:3]),
                'date_of_death_p570': _extract_claim_times(claims, 'P570')[:2],
                'place_of_death_p20': fmt_qids(_extract_claim_qids(claims, 'P20')[:3]),
                'father_p22': fmt_qids(_extract_claim_qids(claims, 'P22')[:2]),
                'mother_p25': fmt_qids(_extract_claim_qids(claims, 'P25')[:2]),
                'citizenship_p27': fmt_qids(p27[:4]),
            }
        results.append(item_out)

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities; avoids WDQS SPARQL 429s)',
        'query': args.query,
        'filters': {'kind': args.kind, 'country': args.country, 'language': lang},
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# Subcommand 3: europeana-danube (Europeana Search API v2)
# =============================================================================
EUROPEANA_COUNTRIES = {
    'hungary': 'Hungary',
    'romania': 'Romania',
    'moldova': 'Moldova',
    'austria': 'Austria',
    'slovakia': 'Slovakia',
    'serbia': 'Serbia',
    'croatia': 'Croatia',
    'ukraine': 'Ukraine',
}


def cmd_europeana_danube(args: argparse.Namespace) -> dict:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    country = args.country

    params: list[tuple[str, str]] = [
        ('wskey', 'api2demo'),
        ('query', user_q),
        ('rows', str(limit)),
        ('profile', 'standard'),
    ]
    if country == 'all':
        all_clause = ' OR '.join(f'COUNTRY:{val}' for val in EUROPEANA_COUNTRIES.values())
        params.append(('qf', all_clause))
    else:
        params.append(('qf', f'COUNTRY:{EUROPEANA_COUNTRIES[country]}'))

    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Europeana: {type(raw)}')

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
            'description': desc_val[0] if isinstance(desc_val, list) and desc_val else desc_val,
            'europeana_url': it.get('guid'),
            'source_record_url': shown_at[0] if isinstance(shown_at, list) and shown_at else shown_at,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Europeana Search API v2 (wskey=api2demo)',
        'query': args.query,
        'country': country,
        'media_type': args.media_type,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 4: ia-danube-swabian (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES = {
    'all': (
        '(Hungary OR Hungarian OR Magyar OR Romania OR Romanian OR Moldova OR Bessarabia OR '
        'Transylvania OR Siebenbürgen OR Banat OR Donauschwaben OR "Danube Swabian" OR '
        'Ortsfamilienbuch OR Helységnévtár OR Bukovina OR Slovakia OR Carpathian OR Ruthenia)'
    ),
    'danube-swabian-ofb': (
        '(Donauschwaben OR "Danube Swabian" OR "Danube Swabians" OR Ortsfamilienbuch OR '
        'Sippenbuch OR Ortssippenbuch OR Siebenbürgen OR Banat OR Batschka OR Bácska OR '
        'Tolna OR Baranya OR Sathmar OR Schwäbische)'
    ),
    'hungary-gazetteers': (
        '(Helységnévtár OR Magyarország OR "Magyarország helységnévtára" OR Hungary OR '
        'Hungarian OR Vármegye OR Budapest OR Családtörténet OR "Hungarian-American")'
    ),
    'transylvania-banat': (
        '(Transylvania OR Erdély OR Siebenbürgen OR Ardeal OR Banat OR Temesvár OR '
        'Timișoara OR Kolozsvár OR Cluj OR Klausenburg OR Brassó OR Brașov OR Kronstadt OR '
        'Hermannstadt OR Sibiu OR Crișana OR Maramureș)'
    ),
    'romania-moldova': (
        '(Romania OR Wallachia OR Moldavia OR Moldova OR Bessarabia OR Basarabia OR '
        'Chișinău OR Kishinev OR Bucharest OR București OR Iași OR Bukovina OR Czernowitz OR Dobruja)'
    ),
    'upper-hungary-ruthenia': (
        '(Slovakia OR Felvidék OR Oberungarn OR "Upper Hungary" OR Pozsony OR Pressburg OR '
        'Bratislava OR Kassa OR Košice OR Ruthenia OR Carpathian OR Subcarpathian OR '
        'Kárpátalja OR Ungvár OR Uzhhorod OR Munkács)'
    ),
}


def cmd_ia_danube_swabian(args: argparse.Namespace) -> dict:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    geo_clause = IA_SCOPE_CLAUSES[args.scope]
    full_q = f'({user_q}) AND {geo_clause} AND mediatype:texts'

    params: list[tuple[str, str]] = [
        ('q', full_q),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'year'),
        ('fl[]', 'date'),
        ('fl[]', 'language'),
        ('fl[]', 'subject'),
        ('fl[]', 'mediatype'),
        ('rows', str(limit)),
        ('page', str(page)),
        ('output', 'json'),
    ]
    url = f'{IA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    resp = raw.get('response', {}) if isinstance(raw, dict) else {}
    docs = resp.get('docs', [])

    items_out = []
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
                f'https://archive.org/details/{ident}?q={urllib_parse.quote(user_q)}' if ident else None
            ),
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'query': args.query,
        'scope': args.scope,
        'page': page,
        'query_url': url,
        'num_found': resp.get('numFound'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 5: decode-danube-names (Deterministic Forensic Name Analyzer)
# =============================================================================
# Bidirectional Magyarization / Névváltoztatások mapping (1815-1945)
MAGYARIZATION_GROUPS: list[dict] = [
    {
        'meaning': 'Tailor',
        'hungarian': ['Szabó'],
        'german': ['Schneider'],
        'romanian': ['Croitoru', 'Croitor'],
        'slavic': ['Krajčír', 'Kravčuk', 'Kravets', 'Krawiec'],
        'note': 'Extremely common 1881-1945 Névváltoztatás translation Schneider -> Szabó.',
    },
    {
        'meaning': 'Blacksmith / Smith',
        'hungarian': ['Kovács', 'Kováts'],
        'german': ['Schmidt', 'Schmitt', 'Schmied'],
        'romanian': ['Fieraru', 'Covaci'],
        'slavic': ['Kováč', 'Koval', 'Kovalenko', 'Kowalski'],
        'note': 'Schmidt/Schmied/Kohn -> Kovács; note Czech/Slovak Kováč and Hungarian Kovács share Slavic root.',
    },
    {
        'meaning': 'Black',
        'hungarian': ['Fekete'],
        'german': ['Schwarz', 'Schwartz'],
        'romanian': ['Negru', 'Negrea'],
        'slavic': ['Čierny', 'Černý', 'Cherny'],
        'note': 'Classic Jewish & Danube Swabian Magyarization Schwarz/Schwartz -> Fekete.',
    },
    {
        'meaning': 'White',
        'hungarian': ['Fehér', 'Fejér'],
        'german': ['Weiss', 'Weiß'],
        'romanian': ['Albu'],
        'slavic': ['Biely', 'Bílý', 'Belý'],
        'note': 'Classic Magyarization Weiss/Weiß -> Fehér or Fejér.',
    },
    {
        'meaning': 'Small / Little',
        'hungarian': ['Kis', 'Kiss'],
        'german': ['Klein'],
        'romanian': ['Micu'],
        'slavic': ['Malý', 'Maly'],
        'note': 'Classic Magyarization Klein -> Kis / Kiss.',
    },
    {
        'meaning': 'Big / Great',
        'hungarian': ['Nagy'],
        'german': ['Gross', 'Groß'],
        'romanian': ['Mare'],
        'slavic': ['Veľký', 'Velký', 'Veliki'],
        'note': 'Classic Magyarization Gross/Groß -> Nagy.',
    },
    {
        'meaning': 'Fisherman / Fisher',
        'hungarian': ['Halász'],
        'german': ['Fischer'],
        'romanian': ['Pescaru'],
        'slavic': ['Rybár', 'Rybář', 'Ribar'],
        'note': 'Fischer -> Halász was a top-20 19th/20th-c. Magyarization pair.',
    },
    {
        'meaning': 'Miller',
        'hungarian': ['Molnár'],
        'german': ['Müller', 'Mueller', 'Miller'],
        'romanian': ['Moraru', 'Morariu', 'Molnar'],
        'slavic': ['Mlynár', 'Mlynář', 'Mlinar'],
        'note': 'Müller -> Molnár; also adapted across Slovak/Romanian villages as Molnar/Mlynár.',
    },
    {
        'meaning': 'Weaver',
        'hungarian': ['Takács', 'Takáts'],
        'german': ['Weber'],
        'romanian': ['Țesătoru'],
        'slavic': ['Tkáč', 'Tkač', 'Tkach'],
        'note': 'Weber -> Takács; also Slavic Tkáč <-> Takács.',
    },
    {
        'meaning': 'Priest (Orthodox/Greek Catholic)',
        'hungarian': ['Papp', 'Pap'],
        'german': ['Pfaff'],
        'romanian': ['Pop', 'Popa', 'Popescu'],
        'slavic': ['Popov', 'Popovič', 'Popović', 'Popovich'],
        'note': 'Romanian/Ruthenian Pop/Popa frequently Magyarized or recorded as Papp/Pap in Hungarian registers.',
    },
    {
        'meaning': 'Shoemaker / Cobbler',
        'hungarian': ['Varga', 'Csizmadia'],
        'german': ['Schuster', 'Schuhmacher'],
        'romanian': ['Cismaru', 'Cebotaru', 'Ciubotaru'],
        'slavic': ['Švec', 'Ševčík', 'Chebotarev', 'Šuster'],
        'note': 'Schuster -> Varga; Romanian Cismaru/Cebotaru vs. Moldovan Russianized Chebotarev.',
    },
    {
        'meaning': 'Carpenter',
        'hungarian': ['Ács'],
        'german': ['Zimmermann'],
        'romanian': ['Tâmplaru', 'Dulgheru'],
        'slavic': ['Tesár', 'Tesař'],
        'note': 'Zimmermann -> Ács.',
    },
    {
        'meaning': 'Baker',
        'hungarian': ['Pék'],
        'german': ['Becker', 'Bäcker'],
        'romanian': ['Brutaru'],
        'slavic': ['Pekár', 'Pekař'],
        'note': 'Becker/Bäcker -> Pék.',
    },
    {
        'meaning': 'Butcher',
        'hungarian': ['Mészáros'],
        'german': ['Fleischer', 'Metzger', 'Fleischmann'],
        'romanian': ['Măcelaru'],
        'slavic': ['Mäsiar', 'Řezník', 'Mesar'],
        'note': 'Fleischer/Fleischmann -> Mészáros.',
    },
    {
        'meaning': 'Locksmith',
        'hungarian': ['Lakatos'],
        'german': ['Schlosser', 'Schloßer'],
        'romanian': ['Lăcătuș'],
        'slavic': ['Zámečník', 'Ključar'],
        'note': 'Schlosser -> Lakatos.',
    },
    {
        'meaning': 'Shepherd',
        'hungarian': ['Juhász', 'Pásztor'],
        'german': ['Schäfer', 'Schaefer', 'Hirt'],
        'romanian': ['Ciobanu', 'Păcuraru'],
        'slavic': ['Pastier', 'Ovčiar', 'Choban'],
        'note': 'Schäfer -> Juhász; Hirt -> Pásztor.',
    },
    {
        'meaning': 'Gardener',
        'hungarian': ['Kertész'],
        'german': ['Gärtner', 'Gaertner'],
        'romanian': ['Grădinaru'],
        'slavic': ['Záhradník', 'Zahradník'],
        'note': 'Gärtner -> Kertész.',
    },
    {
        'meaning': 'Cooper / Barrelmaker',
        'hungarian': ['Kádár', 'Bodnár'],
        'german': ['Böttcher', 'Binder', 'Fassbinder'],
        'romanian': ['Dogaru', 'Butnaru'],
        'slavic': ['Bednár', 'Bodnar'],
        'note': 'Binder/Böttcher -> Kádár or Bodnár.',
    },
    {
        'meaning': 'Potter',
        'hungarian': ['Fazekas'],
        'german': ['Töpfer', 'Hafner'],
        'romanian': ['Olaru', 'Olariu'],
        'slavic': ['Hrnčiar', 'Hrnčíř'],
        'note': 'Töpfer/Hafner -> Fazekas.',
    },
    {
        'meaning': 'Hunter',
        'hungarian': ['Vadász'],
        'german': ['Jäger', 'Jaeger'],
        'romanian': ['Vânătoru'],
        'slavic': ['Poľovník', 'Myslivec', 'Lovec'],
        'note': 'Jäger -> Vadász.',
    },
    {
        'meaning': 'Judge / Magistrate',
        'hungarian': ['Bíró'],
        'german': ['Richter'],
        'romanian': ['Jude', 'Vornicu'],
        'slavic': ['Richtár', 'Sudca'],
        'note': 'Richter -> Bíró.',
    },
    {
        'meaning': 'Furrier',
        'hungarian': ['Szűcs', 'Szücs'],
        'german': ['Kürschner'],
        'romanian': ['Cojocaru'],
        'slavic': ['Kožušník', 'Kožuchar'],
        'note': 'Kürschner -> Szűcs.',
    },
    {
        'meaning': 'Cartwright / Wagoner',
        'hungarian': ['Szekeres', 'Kocsis'],
        'german': ['Wagner', 'Kutscher'],
        'romanian': ['Rotaru', 'Căruțașu'],
        'slavic': ['Kolár', 'Kočiš'],
        'note': 'Wagner -> Szekeres; Kutscher -> Kocsis.',
    },
    {
        'meaning': 'Joiner / Cabinetmaker',
        'hungarian': ['Asztalos'],
        'german': ['Tischler', 'Schreiner'],
        'romanian': ['Tâmplaru'],
        'slavic': ['Stolár', 'Truhlář'],
        'note': 'Tischler/Schreiner -> Asztalos.',
    },
    {
        'meaning': 'Brown / Red / Green',
        'hungarian': ['Barna', 'Vörös', 'Veres', 'Zöld'],
        'german': ['Braun', 'Roth', 'Rot', 'Grün', 'Gruen'],
        'romanian': ['Roșu', 'Verde'],
        'slavic': ['Hnedý', 'Červený', 'Zelený'],
        'note': 'Braun -> Barna; Roth -> Vörös/Veres; Grün -> Zöld.',
    },
    {
        'meaning': 'King',
        'hungarian': ['Király'],
        'german': ['König', 'Koenig'],
        'romanian': ['Crai', 'Craiu'],
        'slavic': ['Kráľ', 'Král', 'Kralj', 'Korol'],
        'note': 'König / Kráľ -> Király.',
    },
    {
        'meaning': 'New / Newman',
        'hungarian': ['Új', 'Újváry', 'Újvári'],
        'german': ['Neumann'],
        'romanian': ['Nou'],
        'slavic': ['Novák', 'Novak'],
        'note': 'Neumann / Novák -> Új / Újváry.',
    },
    {
        'meaning': 'Merchant / Shopkeeper',
        'hungarian': ['Kalmár', 'Szatócs'],
        'german': ['Krämer', 'Kraemer', 'Kaufmann'],
        'romanian': ['Neguțătoru'],
        'slavic': ['Kupec', 'Kramár'],
        'note': 'Krämer/Kaufmann -> Kalmár.',
    },
    {
        'meaning': 'Wolf / Lion / Bear',
        'hungarian': ['Farkas', 'Oroszlán', 'Lővei', 'Medve'],
        'german': ['Wolf', 'Wolff', 'Löw', 'Löwy', 'Bär'],
        'romanian': ['Lupu', 'Ursu'],
        'slavic': ['Vlk', 'Vuk', 'Lev', 'Medveď'],
        'note': 'Wolf -> Farkas; Löw/Löwy -> Oroszlán/Lővei.',
    },
    {
        'meaning': 'Ethnonym (Croat / Slovak / German / Romanian / Serb / Pole / Hungarian)',
        'hungarian': ['Horváth', 'Tóth', 'Németh', 'Oláh', 'Rácz', 'Lengyel', 'Magyar'],
        'german': ['Kroat', 'Windisch', 'Deutsch', 'Walach', 'Raatz', 'Polak', 'Ungar'],
        'romanian': ['Horvat', 'Tăutu', 'Neamțu', 'Ungureanu', 'Munteanu', 'Moldovan'],
        'slavic': ['Horvat', 'Tót', 'Nemec', 'Vlach', 'Rac', 'Poliak', 'Maďar'],
        'note': 'Ethnonymic surnames in Hungary reflect historical origin or bilingual border status, not always strict modern ethnicity.',
    },
]

HUNGARIAN_COMMON_GIVEN_NAMES = {
    'jános', 'istván', 'józsef', 'lászló', 'ferenc', 'györgy', 'mihály', 'andrás', 'imre',
    'béla', 'sándor', 'kálmán', 'zoltán', 'pál', 'péter', 'lajos', 'antónia', 'antal',
    'gábor', 'jenő', 'krisztián', 'dániel', 'tamás', 'tibor', 'viktor', 'miklós', 'mátyás',
    'mária', 'erzsébet', 'katalin', 'anna', 'ilona', 'margit', 'julianna', 'zsófia',
    'rozália', 'klára', 'borbála', 'magdolna', 'teréz', 'terézia', 'ágnes', 'eszter',
    'zsóka', 'gizella', 'irén', 'emma', 'etelka', 'sarolta', 'piroska', 'aranka',
    'szilvia', 'anita', 'éva', 'judit', 'rachel', 'sára', 'rebeka',
}

HUNGARIAN_COMMON_SURNAMES = {
    'nagy', 'kovács', 'tóth', 'szabó', 'horváth', 'varga', 'kiss', 'kis', 'molnár',
    'németh', 'farkas', 'balogh', 'papp', 'pap', 'takács', 'juhász', 'lakatos',
    'mészáros', 'oláh', 'simon', 'rácz', 'fekete', 'fehér', 'fejér', 'szűcs', 'kocsis',
    'bognár', 'király', 'katona', 'lászló', 'balázs', 'jakab', 'bodnár', 'kádár',
    'fazekas', 'szekeres', 'asztalos', 'vadász', 'bíró', 'halász', 'pásztor', 'lengyel',
    'magyar', 'barna', 'vörös', 'veres', 'zöld', 'pék', 'ács', 'kalmár', 'erdős',
    'mező', 'váradi', 'szegedi', 'budai', 'keleti', 'nyári', 'török', 'magyari',
}

CYRILLIC_TO_LATIN_RO = {
    'А': 'A', 'а': 'a', 'Б': 'B', 'б': 'b', 'В': 'V', 'в': 'v', 'Г': 'G', 'г': 'g',
    'Д': 'D', 'д': 'd', 'Е': 'E', 'е': 'e', 'Ж': 'J', 'ж': 'j', 'Ӂ': 'G', 'ӂ': 'g',
    'З': 'Z', 'з': 'z', 'И': 'I', 'и': 'i', 'Й': 'I', 'й': 'i', 'К': 'C', 'к': 'c',
    'Л': 'L', 'л': 'l', 'М': 'M', 'м': 'm', 'Н': 'N', 'н': 'n', 'О': 'O', 'о': 'o',
    'П': 'P', 'п': 'p', 'Р': 'R', 'р': 'r', 'С': 'S', 'с': 's', 'Т': 'T', 'т': 't',
    'У': 'U', 'у': 'u', 'Ф': 'F', 'ф': 'f', 'Х': 'H', 'х': 'h', 'Ц': 'Ț', 'ц': 'ț',
    'Ч': 'C', 'ч': 'c', 'Ш': 'Ș', 'ш': 'ș', 'Щ': 'Șt', 'щ': 'șt', 'Ы': 'Â', 'ы': 'â',
    'Ь': '', 'ь': '', 'Э': 'Ă', 'э': 'ă', 'Ю': 'Iu', 'ю': 'iu', 'Я': 'Ia', 'я': 'ia',
    'Ё': 'Io', 'ё': 'io', 'І': 'I', 'і': 'i', 'Ї': 'Ii', 'ї': 'ii', 'Є': 'Ie', 'є': 'ie',
}


def _transliterate_cyrillic_moldovan(text: str) -> str:
    # Context-sensitive Moldovan Cyrillic -> Romanian Latin heuristics (че/чи -> ce/ci, ге/ги -> ghe/ghi, кэ/ку -> că/cu)
    out = text
    repl_pairs = [
        ('че', 'ce'), ('Че', 'Ce'), ('чи', 'ci'), ('Чи', 'Ci'),
        ('кя', 'chea'), ('Кя', 'Chea'), ('кё', 'cheo'), ('Кё', 'Cheo'),
        ('ке', 'che'), ('Ке', 'Che'), ('ки', 'chi'), ('Ки', 'Chi'),
        ('ге', 'ghe'), ('Ге', 'Ghe'), ('ги', 'ghi'), ('Ги', 'Ghi'),
        ('дж', 'g'), ('Дж', 'G'),
        ('ш', 'ș'), ('Ш', 'Ș'), ('ц', 'ț'), ('Ц', 'Ț'),
    ]
    for src, dst in repl_pairs:
        out = out.replace(src, dst)
    res = []
    for ch in out:
        res.append(CYRILLIC_TO_LATIN_RO.get(ch, ch))
    return ''.join(res)


def _lookup_magyarization(token: str) -> list[dict]:
    norm = strip_accents(token).lower()
    matches = []
    for grp in MAGYARIZATION_GROUPS:
        all_forms = (
            grp['hungarian'] + grp['german'] + grp['romanian'] + grp['slavic']
        )
        all_norms = {strip_accents(x).lower() for x in all_forms}
        if norm in all_norms:
            matches.append(grp)
    return matches


def _generate_phonetic_and_orthographic_variants(surname: str) -> dict:
    clean = surname.strip()
    ascii_form = strip_accents(clean)
    variants: set[str] = {clean, ascii_form}

    # Hungarian digraphs & historical double consonants
    hu_rules = [
        ('sz', 's'), ('sz', 'ss'), ('sz', 'z'),
        ('cs', 'ch'), ('cs', 'tsch'), ('cs', 'c'),
        ('cz', 'c'), ('cz', 'tz'), ('cz', 'cs'),
        ('ts', 'cs'), ('zs', 'zh'), ('zs', 'j'),
        ('gy', 'dj'), ('gy', 'g'), ('ny', 'nj'), ('ny', 'n'),
        ('ly', 'j'), ('ly', 'l'), ('y', 'i'),
        ('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ő', 'o'), ('ű', 'u'),
        ('ß', 'ss'), ('dt', 't'), ('ck', 'k'), ('tz', 'z'), ('sch', 's'),
    ]
    low = clean.lower()
    for a, b in hu_rules:
        if a in low:
            variants.add(re.sub(re.escape(a), b, low, flags=re.IGNORECASE).title())
        if b in low and len(b) >= 2:
            variants.add(re.sub(re.escape(b), a, low, flags=re.IGNORECASE).title())

    # Romanian diacritic & French-influenced -o vs -u
    ro_ascii = (
        clean.replace('ș', 'sh').replace('Ș', 'Sh')
        .replace('ț', 'ts').replace('Ț', 'Ts')
        .replace('ă', 'a').replace('Ă', 'A')
        .replace('â', 'a').replace('Â', 'A')
        .replace('î', 'i').replace('Î', 'I')
    )
    variants.add(ro_ascii)
    if low.endswith('escu'):
        variants.add(clean[:-1] + 'o')  # Popescu -> Popesco (pre-1920 French/English passports)
        variants.add(clean[:-4] + 'esku')
    if low.endswith('eanu'):
        variants.add(clean[:-1])        # Munteanu -> Muntean
        variants.add(clean[:-4] + 'anu')
    if low.endswith('ov') or low.endswith('ev'):
        variants.add(clean[:-2])        # Moldovan Russianized Cebotarev -> Cebotar / Cebotaru
        variants.add(clean[:-2] + 'u')

    # Saxon / Swabian umlaut expansions
    de_exp = (
        clean.replace('ä', 'ae').replace('Ä', 'Ae')
        .replace('ö', 'oe').replace('Ö', 'Oe')
        .replace('ü', 'ue').replace('Ü', 'Ue')
        .replace('ß', 'ss')
    )
    variants.add(de_exp)

    return {
        'input': clean,
        'ascii_stripped': ascii_form,
        'search_variants': sorted(v for v in variants if v),
    }


def cmd_decode_danube_names(args: argparse.Namespace) -> dict:
    raw_name = re.sub(r'\s+', ' ', args.name.strip())
    if not raw_name:
        raise ValueError('--name cannot be empty.')

    has_cyrillic = bool(re.search(r'[\u0400-\u04FF]', raw_name))
    cyrillic_translit = _transliterate_cyrillic_moldovan(raw_name) if has_cyrillic else None
    working_name = cyrillic_translit if cyrillic_translit else raw_name

    # Check widow / Sr. / Jr. / Dr. prefixes and "sz." / "szül." / "született" maiden clause
    widow_flag = False
    maiden_clause = None
    main_part = working_name

    if re.match(r'^(?:özv\.?|özvegy)\s+', main_part, flags=re.IGNORECASE):
        widow_flag = True
        main_part = re.sub(r'^(?:özv\.?|özvegy)\s+', '', main_part, flags=re.IGNORECASE).strip()

    maiden_split = re.split(
        r'\s+(?:sz\.?|szül\.?|született|née|geb\.?)\s+',
        main_part,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(maiden_split) == 2:
        main_part = maiden_split[0].strip()
        maiden_clause = maiden_split[1].strip()

    # Strip genealogical prefixes id. (idősebb = Sr.), ifj. (ifjabb = Jr.), dr.
    honorifics: list[str] = []
    while True:
        m_pref = re.match(r'^(id\.|ifj\.|dr\.|nemes|báró|gróf)\s+', main_part, flags=re.IGNORECASE)
        if not m_pref:
            break
        honorifics.append(m_pref.group(1))
        main_part = main_part[m_pref.end():].strip()

    tokens = main_part.split()
    ne_analysis: dict | None = None
    hungarian_order_analysis: dict | None = None
    primary_surname_candidates: list[str] = []

    # Detect Hungarian "-né" married-woman pattern (e.g. "Kovács Jánosné" or "Nagy Ferencné")
    ne_token_idx = None
    for idx, tok in enumerate(tokens):
        if tok.lower().endswith('né') and len(tok) > 3 and idx >= 1:
            ne_token_idx = idx
            break

    if ne_token_idx is not None:
        husband_surname = ' '.join(tokens[:ne_token_idx])
        husband_given = tokens[ne_token_idx][:-2]  # strip "né"
        primary_surname_candidates.append(husband_surname)
        if maiden_clause:
            maiden_tokens = maiden_clause.split()
            if maiden_tokens:
                primary_surname_candidates.append(maiden_tokens[0])
        ne_analysis = {
            'is_hungarian_ne_married_form': True,
            'widow_ozvegy_prefix': widow_flag,
            'literal_meaning': f'Mrs. {husband_given} {husband_surname} (wife/widow of {husband_surname} {husband_given})',
            'husband_surname': husband_surname,
            'husband_given_name': husband_given,
            'woman_own_given_name': (
                ' '.join(maiden_clause.split()[1:]) if maiden_clause and len(maiden_clause.split()) > 1 else None
            ),
            'woman_maiden_surname': maiden_clause.split()[0] if maiden_clause else None,
            'maiden_name_missing': maiden_clause is None,
            'critical_trap_warning': (
                'HUNGARIAN -NÉ MARRIED-WOMAN TRAP: In Hungarian civil, parish, and tombstone records, '
                f'"{main_part}" encodes the HUSBAND\'s full name ("{husband_surname} {husband_given}" + "-né"). '
                + (
                    f'A maiden clause ("{maiden_clause}") was provided, giving her birth name.'
                    if maiden_clause
                    else 'Her own given name and maiden surname (leánykori név) are ABSENT from this string! '
                         'To recover them, retrieve: (1) her marriage entry (post-1895 civil or church), '
                         '(2) any child\'s post-1895 civil birth record ("anyja leánykori neve"), or '
                         '(3) her civil death certificate ("születési / leánykori neve").'
                )
            ),
        }
    elif len(tokens) >= 2:
        t0_norm = strip_accents(tokens[0]).lower()
        t1_norm = strip_accents(tokens[1]).lower()
        t0_is_hu_given = tokens[0].lower() in HUNGARIAN_COMMON_GIVEN_NAMES
        t1_is_hu_given = tokens[1].lower() in HUNGARIAN_COMMON_GIVEN_NAMES
        t0_is_hu_sur = tokens[0].lower() in HUNGARIAN_COMMON_SURNAMES or bool(_lookup_magyarization(tokens[0]))
        t1_is_hu_sur = tokens[1].lower() in HUNGARIAN_COMMON_SURNAMES or bool(_lookup_magyarization(tokens[1]))

        likely_eastern = False
        reason = ''
        if t1_is_hu_given and not t0_is_hu_given:
            likely_eastern = True
            reason = f'Token 2 ("{tokens[1]}") is a Hungarian given name, indicating Eastern Order (SURNAME Given).'
        elif t0_is_hu_sur and not t1_is_hu_sur:
            likely_eastern = True
            reason = f'Token 1 ("{tokens[0]}") matches a Hungarian/Danube surname, indicating Eastern Order (SURNAME Given).'
        elif any(ch in raw_name for ch in 'áéíóöőúüűÁÉÍÓÖŐÚÜŰ') and not t0_is_hu_given:
            likely_eastern = True
            reason = 'Hungarian orthography detected; Hungarian civil & church registers use Eastern Order (SURNAME Given).'

        if likely_eastern:
            sur_cand = tokens[0]
            giv_cand = ' '.join(tokens[1:])
            primary_surname_candidates.append(sur_cand)
            hungarian_order_analysis = {
                'detected_order': 'EASTERN_SURNAME_GIVEN (likely)',
                'reason': reason,
                'parsed_surname': sur_cand,
                'parsed_given_name': giv_cand,
                'western_reversed_form': f'{giv_cand} {sur_cand}',
                'us_manifest_warning': (
                    f'In Hungarian records this person is filed alphabetically under "{sur_cand}" (Surname), '
                    f'whereas US ship manifests, naturalizations & censuses reverse it to "{giv_cand} {sur_cand}" '
                    f'(often anglicizing "{giv_cand}" e.g. János->John, István->Stephen, József->Joseph, Mária->Mary).'
                ),
            }
        else:
            primary_surname_candidates.extend([tokens[0], tokens[-1]])
            hungarian_order_analysis = {
                'detected_order': 'AMBIGUOUS_OR_WESTERN',
                'reason': (
                    f'Could be Western Order (Given="{tokens[0]}", Surname="{tokens[-1]}") '
                    f'or Hungarian Eastern Order (Surname="{tokens[0]}", Given="{" ".join(tokens[1:])}").'
                ),
                'test_both_orders': [
                    {'surname': tokens[0], 'given': ' '.join(tokens[1:]), 'system': 'Hungarian Eastern Order'},
                    {'surname': tokens[-1], 'given': ' '.join(tokens[:-1]), 'system': 'Romanian / German / US Western Order'},
                ],
            }
    else:
        primary_surname_candidates.append(tokens[0])

    # Deduplicate surname candidates preserving order
    seen_cand: set[str] = set()
    unique_candidates: list[str] = []
    for c in primary_surname_candidates:
        if c not in seen_cand:
            seen_cand.add(c)
            unique_candidates.append(c)

    # Run Magyarization, Romanian/Moldovan suffix, and Saxon/Swabian analysis per candidate
    candidate_analyses = []
    for sur in unique_candidates:
        mag_hits = _lookup_magyarization(sur)
        low_s = sur.lower()
        ro_md_clues: list[str] = []
        if low_s.endswith('escu') or low_s.endswith('esco'):
            ro_md_clues.append('Romanian patronymic suffix "-escu" ("son/descendant of"); check pre-1920 "-esco" spelling in French-style passports.')
        if low_s.endswith(('eanu', 'anu', 'ean')):
            ro_md_clues.append('Romanian/Moldovan toponymic origin suffix ("-eanu"/"-anu"/"-ean", "person from <place>"); e.g. Ardeleanu=Transylvanian, Munteanu=Wallachian/highlander, Moldovan=Moldavian.')
        if low_s.endswith(('aru', 'ariu', 'oiu')):
            ro_md_clues.append('Romanian occupational ("-aru/-ariu") or augmentative patronymic ("-oiu") suffix.')
        if low_s.endswith(('ov', 'ev')) and re.search(r'(cebot|cibot|rotar|cojocar|morar|ol[ae]r|rus)', low_s):
            ro_md_clues.append('Moldovan/Bessarabian Russianized suffix ("-ov/-ev" appended to Romanian root); search both Russian "-ov/-ev" and Romanian "-u" forms!')

        de_clues: list[str] = []
        if re.search(r'(ä|ö|ü|ß|sch|tz|dt|ck|mann|bach|berg|stein|hauer|müller|schneider|schmidt)', low_s):
            de_clues.append('Germanic orthography consistent with Danube Swabian (Donauschwaben) or Transylvanian Saxon (Siebenbürger Sachsen) heritage; check AKdFF Ortsfamilienbücher & 1815-1945 Hungarian Névváltoztatások.')

        noble_or_hu_note: list[str] = []
        if low_s.endswith(('y', 'yi', 'ffy')) and len(sur) > 3 and not has_cyrillic:
            noble_or_hu_note.append(
                'Archaic "-y" / "-yi" / "-ffy" ending: common in historical Hungarian orthography and noble predicates, '
                'but NOT automatic proof of nobility — verify against MNL Királyi Könyvek (Libri Regii) or county noble censuses.'
            )

        candidate_analyses.append({
            'surname': sur,
            'magyarization_nevváltoztatások_matches': mag_hits,
            'romanian_moldovan_clues': ro_md_clues,
            'german_saxon_swabian_clues': de_clues,
            'hungarian_orthography_notes': noble_or_hu_note,
            'variants': _generate_phonetic_and_orthographic_variants(sur),
        })

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'input': raw_name,
        'cyrillic_detected': has_cyrillic,
        'cyrillic_to_romanian_latin': cyrillic_translit,
        'honorifics_stripped': honorifics,
        'ne_married_woman_analysis': ne_analysis,
        'hungarian_name_order': hungarian_order_analysis,
        'surname_analyses': candidate_analyses,
        'archival_verification_checklist': [
            'If Magyarization is suspected (e.g. Schneider->Szabó, Schmidt->Kovács, Pop->Papp), check MNL / Arcanum "Névváltoztatások" (1815-1945) AND marginal notes on the post-1895 civil birth entry.',
            'For "-né" married women, never stop at the husband-derived name; trace the maiden surname via the marriage entry or a child\'s post-1895 civil birth act (anyja leánykori neve).',
            'For Bessarabia/Moldova, search Romanian Latin, Moldovan Cyrillic, and Imperial Russian Cyrillic (-ov/-ev) forms.',
        ],
    }


# =============================================================================
# Subcommand 6: convert-carpathian-dates (Exact Julian <-> Gregorian JDN)
# =============================================================================
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def _is_julian_leap(year: int) -> bool:
    return year % 4 == 0


def _is_gregorian_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _days_in_month(year: int, month: int, calendar: str) -> int:
    if month in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if month in (4, 6, 9, 11):
        return 30
    if month == 2:
        is_leap = _is_julian_leap(year) if calendar == 'julian' else _is_gregorian_leap(year)
        return 29 if is_leap else 28
    raise ValueError(f'Invalid month: {month}')


def _parse_ymd(date_str: str, calendar: str) -> tuple[int, int, int]:
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', date_str.strip())
    if not m:
        raise ValueError(f'Date must be YYYY-MM-DD, got: {date_str!r}')
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12):
        raise ValueError(f'Month out of range (1-12): {month}')
    max_d = _days_in_month(year, month, calendar)
    if not (1 <= day <= max_d):
        raise ValueError(
            f'Day {day} invalid for {year:04d}-{month:02d} in {calendar} calendar '
            f'(max {max_d}; note 1700/1800/1900 are leap years in Julian but NOT Gregorian).'
        )
    return year, month, day


def gregorian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y_adj = year + 4800 - a
    m_adj = month + 12 * a - 3
    return (
        day + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - y_adj // 100 + y_adj // 400 - 32045
    )


def julian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y_adj = year + 4800 - a
    m_adj = month + 12 * a - 3
    return day + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - 32083


def jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d_val = (4 * c + 3) // 1461
    e = c - (1461 * d_val) // 4
    m_val = (5 * e + 2) // 153
    day = e - (153 * m_val + 2) // 5 + 1
    month = m_val + 3 - 12 * (m_val // 10)
    year = 100 * b + d_val - 4800 + (m_val // 10)
    return year, month, day


def jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    c = jdn + 32082
    d_val = (4 * c + 3) // 1461
    e = c - (1461 * d_val) // 4
    m_val = (5 * e + 2) // 153
    day = e - (153 * m_val + 2) // 5 + 1
    month = m_val + 3 - 12 * (m_val // 10)
    year = d_val - 4800 + (m_val // 10)
    return year, month, day


CARPATHIAN_CALENDAR_RULES = {
    'romania-old-kingdom': {
        'label': 'Romania — Old Kingdom (Regat: Wallachia, Moldavia, Northern Dobruja)',
        'last_julian_civil_date': '1919-03-31',
        'first_gregorian_civil_date': '1919-04-14',
        'julian_equivalent_of_first_gregorian': '1919-04-01',
        'skipped_civil_dates': '1919-04-01 through 1919-04-13 (13 days skipped by Decree-Law 1053/1919)',
        'church_notes': (
            'Romanian Orthodox Church adopted the Revised Julian calendar for fixed feasts on 1 Oct 1924; '
            'Pascha (Easter) remains Julian. Civil Stare Civilă (1865+) used Julian until 31 Mar 1919.'
        ),
        'genealogy_impact': (
            'All Old Kingdom births/marriages/deaths from 1865 to March 1919 are recorded in JULIAN! '
            'Add +12 days (1800-1899) or +13 days (1900-1919) to match US naturalization or Gregorian records.'
        ),
    },
    'moldova-bessarabia': {
        'label': 'Moldova / Bessarabia (Russian Empire 1812-1917 -> Romania 1918-1940 -> MSSR -> Moldova)',
        'last_julian_civil_date': '1918-01-31',
        'first_gregorian_civil_date': '1918-02-14',
        'julian_equivalent_of_first_gregorian': '1918-02-01',
        'skipped_civil_dates': '1918-02-01 through 1918-02-13 (Russian decree; harmonized with Romania Apr 1919)',
        'church_notes': (
            'Russian Empire Metricheskie knigi (1812-1917) and Bessarabian Revision Lists are purely JULIAN. '
            'Russian Orthodox parishes under Moscow Patriarchate continue Julian liturgical usage.'
        ),
        'genealogy_impact': (
            'Expect +12 days (1800-1899) and +13 days (1900-1918) between Bessarabian birth records and '
            'US/Canadian/German EWZ resettlement records.'
        ),
    },
    'serbia-vojvodina-banat': {
        'label': 'Serbia, Vojvodina (Bács-Bodrog / Bácska) & Serbian Banat',
        'last_julian_civil_date': '1919-01-14',
        'first_gregorian_civil_date': '1919-01-28',
        'julian_equivalent_of_first_gregorian': '1919-01-15',
        'skipped_civil_dates': '1919-01-15 through 1919-01-27 (Kingdom of Serbs, Croats & Slovenes)',
        'church_notes': (
            'CRITICAL SPLIT: Vojvodina & Banat were part of Hungary until 1918, so Catholic/Lutheran/Reformed/Jewish '
            'registers and 1895+ Hungarian civil acts were ALREADY GREGORIAN! Meanwhile, Serbian Orthodox Church '
            'registers (and pre-1919 Kingdom of Serbia civil/church records) used JULIAN — and the Serbian Orthodox '
            'Church STILL uses Julian for all feasts today.'
        ),
        'genealogy_impact': (
            'Check denomination first: a 1905 Catholic/Swabian entry in Subotica or Zrenjanin is Gregorian, '
            'while a 1905 Serbian Orthodox entry in the same town is Julian (+13 days) or double-dated!'
        ),
    },
    'transylvania-banat-hungary': {
        'label': 'Kingdom of Hungary, Transylvania, Eastern Banat, Crișana, Maramureș & Slovakia',
        'last_julian_civil_date': '1587-10-21',
        'first_gregorian_civil_date': '1587-11-01',
        'julian_equivalent_of_first_gregorian': '1587-10-22',
        'skipped_civil_dates': '1587-10-22 through 1587-10-31 (Hungarian Diet adoption, 21 Oct -> 1 Nov 1587)',
        'church_notes': (
            'Civilly and in Catholic/Reformed/Lutheran/Jewish records, Hungary & Transylvania were GREGORIAN from '
            'late 1587 onward (Austria/Bohemia/Graz adopted 1583-1584; Transylvanian Diet 1590). '
            'HOWEVER, Romanian/Serbian/Ruthenian Orthodox and some Greek-Catholic parishes in Transylvania, Banat, '
            'and Maramureș frequently recorded Julian or dual dates (e.g. 12/25 Martie) until 1919/1924!'
        ),
        'genealogy_impact': (
            '1895+ Hungarian state civil registration is ALWAYS Gregorian. For pre-1919 Transylvanian Orthodox '
            'parish books, inspect whether dates are Julian or slash-written dual Julian/Gregorian.'
        ),
    },
    'bukovina': {
        'label': 'Bukovina (Austrian Duchy 1775-1918 -> Romania 1918-1940 -> Split Romania/Ukraine)',
        'last_julian_civil_date': '1584-01-06',
        'first_gregorian_civil_date': '1584-01-17',
        'julian_equivalent_of_first_gregorian': '1584-01-07',
        'skipped_civil_dates': 'Habsburg Gregorian civil standard from annexation (1775) onward',
        'church_notes': (
            'Austrian civil administration, Catholic, Lutheran, and Jewish Bukovina books are Gregorian; '
            'Romanian and Ruthenian Orthodox parishes often kept Julian or double-dates until 1919/1924.'
        ),
        'genealogy_impact': (
            'Check religion on Czernowitz/Suceava/Rădăuți records before applying a 12/13-day shift.'
        ),
    },
    'ukraine-carpathian-rus': {
        'label': 'Carpathian Ruthenia / Subcarpathian Rus (Kárpátalja -> Czechoslovakia -> USSR/Ukraine)',
        'last_julian_civil_date': '1587-10-21',
        'first_gregorian_civil_date': '1587-11-01',
        'julian_equivalent_of_first_gregorian': '1587-10-22',
        'skipped_civil_dates': 'Hungarian civil Gregorian (1587+); Greek-Catholic Ruthenian parishes often Julian/dual',
        'church_notes': (
            'Under Hungary until 1918 (Gregorian civilly since 1895; earlier Greek-Catholic parishes often Julian '
            'or double-dated); Czechoslovakia 1919-1938 (Gregorian); USSR 1945-1991 (Gregorian civilly).'
        ),
        'genealogy_impact': (
            'Compare Greek-Catholic parish date vs. 1895+ Hungarian civil date (e.g., Ung, Bereg, Ugocsa, Máramaros) '
            'to spot any 12/13-day Julian offset in pre-1920 parish transcriptions.'
        ),
    },
}


def cmd_convert_carpathian_dates(args: argparse.Namespace) -> dict:
    rule = CARPATHIAN_CALENDAR_RULES[args.jurisdiction]
    y, m, d = _parse_ymd(args.date, args.from_cal)
    jdn = julian_to_jdn(y, m, d) if args.from_cal == 'julian' else gregorian_to_jdn(y, m, d)
    jy, jm, jd = jdn_to_julian(jdn)
    gy, gm, gd = jdn_to_gregorian(jdn)
    jul_str = f'{jy:04d}-{jm:02d}-{jd:02d}'
    greg_str = f'{gy:04d}-{gm:02d}-{gd:02d}'
    weekday = WEEKDAYS[jdn % 7]

    julian_to_gregorian_day_shift = julian_to_jdn(gy, gm, gd) - gregorian_to_jdn(gy, gm, gd)
    last_jul = rule['last_julian_civil_date']
    first_greg = rule['first_gregorian_civil_date']

    if greg_str < first_greg:
        historical_status = (
            f'On this date, civil records in {rule["label"]} normally used the JULIAN calendar '
            f'(switch occurred after {last_jul} -> {first_greg}), EXCEPT where Habsburg/Hungarian civil '
            'law already mandated Gregorian — check denomination!'
        )
    else:
        historical_status = (
            f'On this date, civil records in {rule["label"]} used the GREGORIAN calendar '
            f'(adopted {first_greg}). Check Orthodox parish registers separately for Julian or dual dating.'
        )

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'input': {'date': args.date, 'from_calendar': args.from_cal, 'jurisdiction': args.jurisdiction},
        'julian_day_number': jdn,
        'weekday': weekday,
        'julian_date': jul_str,
        'gregorian_date': greg_str,
        'double_dated_notation': f'{jul_str} (O.S.) / {greg_str} (N.S.)',
        'julian_to_gregorian_day_shift': julian_to_gregorian_day_shift,
        'historical_civil_regime_note': historical_status,
        'jurisdiction_rules': rule,
    }


# =============================================================================
# Subcommand 7: route-carpathian (6-Region Archival Router)
# =============================================================================
CARPATHIAN_ROUTES: dict[str, dict] = {
    'hungary-core-1895': {
        'region_name': 'Hungary (Core Kingdom & Post-1920 Trianon Hungary)',
        'sovereignty_timeline': [
            'Kingdom of Hungary within Habsburg Empire (1526–1867) -> Austro-Hungarian Dual Monarchy (1867–1918).',
            'Treaty of Trianon (4 June 1920): Hungary retained central counties; ~72% of pre-1918 territory transferred to Romania, Czechoslovakia, Yugoslavia & Austria.',
        ],
        'civil_and_parish_milestones': [
            '1 Oct 1895: Mandatory state civil registration (Állami anyakönyvek: births, marriages, deaths) across ALL of Greater Hungary.',
            'Pre-1895: Denominational parish books — Roman Catholic (Latin/Hungarian), Greek Catholic, Reformed/Calvinist (Református), Lutheran (Evangélikus), Orthodox, and Jewish (Izraelita, 1850s+/1869+).',
            '1869 Hungarian Census (most surviving sheets are in Slovakia/Croatia/Transylvania; partial in core Hungary) + 1715 & 1720 Regnicolaris Conscriptio + 1828 Land/Tax Census (MNL).',
        ],
        'naming_and_script_traps': [
            'Eastern Name Order (SURNAME Given): "Kovács János" = surname Kovács, given János.',
            'The "-né" Married-Woman Trap: "Kovács Jánosné" = Mrs. János Kovács; pull marriage record or child\'s post-1895 civil birth ("anyja leánykori neve") to get her maiden name.',
            '1815–1945 Névváltoztatások (Magyarization): German/Jewish/Slavic/Romanian surnames translated or replaced (Schneider->Szabó, Schmidt->Kovács, Schwarz->Fekete).',
        ],
        'portal_status': [
            {'portal': 'FamilySearch Hungary Civil Registration (1895–1980) & Church Books', 'status': 'DOCUMENTED (login required; many post-1895/parish images restricted to FS Centers)'},
            {'portal': 'MACSE (macse.hu — Hungarian Society for Family History)', 'status': 'DOCUMENTED (member login / indexed extracts)'},
            {'portal': 'MNL Hungarian National Archives (adatbazisokonline.mnl.gov.hu)', 'status': 'DOCUMENTED (interactive web portals: 1715/1720/1828 censuses, Névváltoztatások)'},
            {'portal': 'Hungaricana & Arcanum (hungaricana.hu / adt.arcanum.com)', 'status': 'DOCUMENTED (Hungaricana free browser; Arcanum subscription newspapers & directories)'},
            {'portal': 'Wikidata / Europeana / Internet Archive (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
    'transylvania-banat-crisana-maramures': {
        'region_name': 'Transylvania (Erdély / Siebenbürgen), Banat, Crișana & Maramureș',
        'sovereignty_timeline': [
            'Principality of Transylvania / Habsburg Military Frontier & Kingdom of Hungary until Dec 1918 / 1920 Treaty of Trianon.',
            'Union with Romania (1918/1920); Northern Transylvania returned to Hungary 1940–1944 (Second Vienna Award), then Romania 1945–present.',
            'Western Banat & Bácska/Batschka went to Yugoslavia (Serbia/Croatia) in 1918/1920.',
        ],
        'civil_and_parish_milestones': [
            '1 Oct 1895–1919: Hungarian state civil registration (Állami anyakönyvek, Hungarian language); continued as Romanian Stare Civilă post-1919.',
            'Pre-1895: Multi-ethnic church books — Romanian Orthodox & Greek Catholic (Cyrillic Romanian until ~1860s, Latin Romanian/Hungarian/Latin), Hungarian Reformed/Unitarian/Catholic (Hungarian/Latin), Transylvanian Saxon Lutheran (German, often 1600s/1700s!), Banat Swabian Catholic (Latin/German).',
            'Vienna Hofkammerarchiv (Banater Akten / Impopulationsakten 1718–1787) for Banat colonist origins!',
        ],
        'naming_and_script_traps': [
            'TRILINGUAL PLACE-NAME RULE: Every town has Hungarian, Romanian, and often German/Serbian names (Kolozsvár = Cluj-Napoca = Klausenburg; Temesvár = Timișoara = Temeschwar; Brassó = Brașov = Kronstadt; Nagyvárad = Oradea = Großwardein).',
            '1920 Treaty of Trianon Archive-Splitting: Pre-1920 vital registers stayed in Romanian County Archives (DJAN) or Serbian archives (e.g. Subotica on Matricula!), while central Budapest ministries stayed in MNL.',
            'Romanian Orthodox parishes often kept Julian or double dates until 1919/1924 despite Hungarian Gregorian civil law.',
        ],
        'portal_status': [
            {'portal': 'Arhivele Naționale ale României (arhivelenationale.ro / DJAN county branches)', 'status': 'DOCUMENTED (Portalul Arhivelor / official archive requests; ~100-year privacy)'},
            {'portal': 'FamilySearch Romania / Hungary Civil & Transylvania Parish Microfilms', 'status': 'DOCUMENTED (login required; affiliate viewing on many reels)'},
            {'portal': 'Matricula Online — Subotica / Bajmok (Vojvodina / Bács-Bodrog)', 'status': 'VERIFIED (live HTTP 200 via matricula-danube)'},
            {'portal': 'Vienna Hofkammerarchiv / Banater Akten & AKdFF OFBs', 'status': 'DOCUMENTED (onsite/printed/AKdFF catalog)'},
            {'portal': 'Wikidata / Europeana / Internet Archive (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
    'wallachia-moldavia-dobruja': {
        'region_name': 'Romania — Old Kingdom (Regat: Wallachia, Western Moldavia & Dobruja)',
        'sovereignty_timeline': [
            'Principalities of Wallachia & Moldavia (Ottoman suzerainty) united 1859 -> Kingdom of Romania (1881).',
            'Northern Dobruja joined 1878; Southern Dobruja (Cadrilater) held 1913–1940 (transferred to Bulgaria 1940).',
        ],
        'civil_and_parish_milestones': [
            '1865 (Codul Civil Cuza): Mandatory civil registration (Stare Civilă: Nașteri, Căsătorii, Decese) in Romanian!',
            'Pre-1865: Orthodox parish registers (Mitrici, mostly from ~1830s Regulamentul Organic onward; Romanian Cyrillic until ~1860 transitional alphabet) + 1838 Wallachian Catagrafia (census).',
            '31 March / 14 April 1919: Old Kingdom civil switch from Julian to Gregorian calendar!',
        ],
        'naming_and_script_traps': [
            'All 1865–March 1919 Stare Civilă acts are dated in JULIAN (+12 days 1800s / +13 days 1900–1919).',
            'Pre-1860 parish records use Romanian Cyrillic (grafia chirilică română), NOT Russian!',
            'US manifests often mislabel Wallachian/Moldavian immigrants as "Austria", "Hungary", "Russia", or "Turkey" depending on border/port.',
        ],
        'portal_status': [
            {'portal': 'Arhivele Naționale ale României (ANR) & County DJAN Stare Civilă (1865–~1925)', 'status': 'DOCUMENTED (official requests / Portalul Arhivelor / Descoperă)'},
            {'portal': 'Local Primăria (Starea Civilă) for records under ~100 years', 'status': 'DOCUMENTED (official vital-record request by direct descendants)'},
            {'portal': 'Wikidata / Europeana / Internet Archive (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
    'moldova-bessarabia': {
        'region_name': 'Republic of Moldova & Historical Bessarabia (incl. Budjak / Southern Bessarabia)',
        'sovereignty_timeline': [
            '1812 Treaty of Bucharest: Eastern Moldavia annexed by Russian Empire as Bessarabia Governorate (Bessarabskaya Guberniya).',
            '1918–1940 & 1941–1944: Union with Kingdom of Romania.',
            '1940–1941 & 1944–1991: Moldavian SSR (Soviet Union); southern Budjak & northern Khotyn transferred to Ukrainian SSR (now Odesa/Chernivtsi Oblasts).',
            '1991–present: Independent Republic of Moldova (Transnistria de facto separate).',
        ],
        'civil_and_parish_milestones': [
            '1812–1917: Russian Cyrillic Metricheskie knigi (Orthodox, Catholic, Lutheran, Jewish), Revision Lists (Revizskie skazki 1835, 1850, 1858) & 1897 Census fragments at ANRM Chișinău.',
            '1918–1940: Romanian Stare Civilă (Latin script). Julian switched 1 Feb -> 14 Feb 1918.',
            '1940–1991 Deportations & Resettlements: June 1941 & July 1949 (Operation South / Yug) mass Soviet deportations -> ANRM Cartea Memoriei & OpenList; 1940 Bessarabian German Umsiedlung -> EWZ Sippenfragebogen!',
        ],
        'naming_and_script_traps': [
            '4-REGIME NAME & SCRIPT SHIFTS: Romanian "Cebotaru" -> Russian "Chebotarev" -> Moldovan Cyrillic "Чеботару" -> Romanian Latin "Cebotaru".',
            'US manifests before 1918 list Bessarabians as "Russia" (often Kishinev, Orhei, Soroca, Bălți, Akkerman, Ismail); 1920–1940 as "Romania".',
        ],
        'portal_status': [
            {'portal': 'ANRM — National Archives Agency of Moldova (arhiva.gov.md)', 'status': 'DOCUMENTED (digitized fond indexes / official requests)'},
            {'portal': 'FamilySearch Moldova/Bessarabia Orthodox, Jewish & German Registers', 'status': 'DOCUMENTED (login required; many reels restricted to FS Centers)'},
            {'portal': 'Bundesarhiv / FamilySearch EWZ Files (1940 Bessarabiendeutsche)', 'status': 'DOCUMENTED (login / archive request)'},
            {'portal': 'Wikidata / Europeana / Internet Archive (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
    'danube-swabian-saxon': {
        'region_name': 'Danube Swabians (Donauschwaben) & Transylvanian Saxons (Siebenbürger Sachsen)',
        'sovereignty_timeline': [
            'Transylvanian Saxons: Invited 12th–13th c. (Königsboden / Fundus Regius: Sibiu/Hermannstadt, Brașov/Kronstadt, Sighișoara/Schäßburg, Bistrița/Bistritz, Mediaș/Mediasch).',
            'Danube Swabians: 18th-c. Schwabenzüge (1722–1726, 1763–1773, 1782–1787) via Ulmer Schachteln down the Danube into Banat, Batschka, Schwäbische Türkei (Tolna/Baranya/Somogy), Sathmar & Syrmia.',
            '1944–1948 Displacement: Evacuation/flight, Yugoslav internment camps (1944–1948), Soviet Malenkij Robot deportation (1945), resettlement to Germany/Austria/US/Brazil/Argentina.',
        ],
        'civil_and_parish_milestones': [
            'Transylvanian Saxon Lutheran parishes: Outstanding survival back to late 1500s/1600s + Honterus/Teutsch publications & Siebenbürgische Familienforschung.',
            'Vienna Hofkammerarchiv (Banater Akten / Impopulations-Haupttabellen 1764–1772, Wilhelm & Kallbrunner Quellen): Links Banat/Batschka colonists back to specific southwest German/Alsace/Lorraine origin villages!',
            'AKdFF (Arbeitskreis donauschwäbischer Familienforscher) Ortsfamilienbücher (OFBs) reconstruct whole multi-generation villages.',
            'Post-1944 Displacement: Heimatortskartei (Kirchlicher Suchdienst / Bayreuth Lastenausgleichsarchiv), Arolsen Archives, and DRK Suchdienst.',
        ],
        'naming_and_script_traps': [
            '1895–1918 Hungarian civil registers Magyarized given names (Johann->János, Jakob->Jakab, Katharina->Katalin) and often surnames (Müller->Molnár, Schneider->Szabó).',
            'Village names shifted across German, Hungarian, Romanian, and Serbian (e.g. Hatzfeld = Zsombolya = Jimbolia; Werschetz = Versec = Vršac; Apatin; Filipowa = Bački Gračac).',
        ],
        'portal_status': [
            {'portal': 'AKdFF (akdff.de — Danube Swabian OFBs & Sindelfingen archive)', 'status': 'DOCUMENTED (catalog & library / printed OFBs)'},
            {'portal': 'Vienna Hofkammerarchiv / Banater Akten', 'status': 'DOCUMENTED (onsite / Wilhelm & Kallbrunner volumes)'},
            {'portal': 'Heimatortskartei / Bundesarchiv Lastenausgleichsarchiv Bayreuth', 'status': 'DOCUMENTED (formal written family inquiry)'},
            {'portal': 'Matricula Online — Burgenland & Subotica/Bajmok (Serbia)', 'status': 'VERIFIED (live HTTP 200 via matricula-danube)'},
            {'portal': 'Internet Archive / Wikidata / Europeana (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
    'upper-hungary-slovakia-carpathian-rus': {
        'region_name': 'Upper Hungary (Felvidék / Slovakia), Burgenland (Őrvidék) & Carpathian Ruthenia (Kárpátalja)',
        'sovereignty_timeline': [
            'Northern counties of Kingdom of Hungary (Pozsony, Nyitra, Trencsén, Árva, Turóc, Liptó, Szepes, Sáros, Zemplén, Abaúj-Torna, Ung, Bereg, Ugocsa, Máramaros) until 1918/1920.',
            '1918–1939: Czechoslovakia (Slovakia + Subcarpathian Rus); 1921: Western Sopron/Vas/Moson became Austrian Burgenland.',
            '1938–1945: First Vienna Award returned southern strip to Hungary; Carpathian Ruthenia annexed by USSR (1945) -> Ukraine (1991, Zakarpattia Oblast).',
        ],
        'civil_and_parish_milestones': [
            '1 Oct 1895–1918: Hungarian state civil registration (for Slovakia, kept in municipal Matričný úrad / regional archives; privacy closures ~100 years).',
            'Pre-1895: Slovak State Archives (Štátne archívy: Bratislava, Nitra, Banská Bystrica, Žilina, Levoča, Košice, Prešov) — Roman Catholic, Lutheran, Reformed, Greek-Catholic (Rusyn!), and Jewish registers (mostly digitized on FamilySearch!).',
            '1869 Hungarian Census: Best survival rate in Upper Hungary/Slovakia (especially Szepes, Sáros, Zemplén, Ung, Bereg)!',
            'Burgenland: Live Catholic & Protestant books on Matricula Online!',
        ],
        'naming_and_script_traps': [
            'Surnames appear in Latinized, Hungarianized, and Slavicized forms simultaneously (Kováč/Kovács, Horváth/Charvát, Szabó/Krajčír, Molnár/Mlynár).',
            'US manifests before 1918 list Slovaks & Rusyns as "Hungary" (or "Austria-Hungary"), NOT "Czechoslovakia" or "Ukraine"!',
            'Rusyn/Greek-Catholic villages in northeastern Slovakia (Prešov/Sáros/Zemplén) and Zakarpattia used Cyrillic/Church Slavonic or Latin/Hungarian scripts across adjacent decades.',
        ],
        'portal_status': [
            {'portal': 'Slovak State Archives (minv.sk) & FamilySearch Slovakia Church & Synagogue Books (1592–1930)', 'status': 'DOCUMENTED (login required; broad free FamilySearch indexing)'},
            {'portal': 'Matricula Online — Burgenland (Rk. Pfarren & Ev. A.B./H.B.)', 'status': 'VERIFIED (live HTTP 200 via matricula-danube)'},
            {'portal': 'State Archives of Zakarpattia Oblast (Berehove/Uzhhorod)', 'status': 'DOCUMENTED (onsite / FamilySearch microfilms)'},
            {'portal': 'Wikidata / Europeana / Internet Archive (this CLI)', 'status': 'VERIFIED (live HTTP 200 via carpathian_danube_cli.py)'},
        ],
    },
}


def cmd_route_carpathian(args: argparse.Namespace) -> dict:
    region_key = args.region
    route = dict(CARPATHIAN_ROUTES[region_key])
    year_guidance = None
    if args.year is not None:
        yr = args.year
        notes: list[str] = []
        if region_key == 'hungary-core-1895':
            if yr < 1895:
                notes.append(f'Year {yr}: Pre-civil Hungary! Use denominational parish books (Catholic, Reformed, Lutheran, Greek-Catholic, Orthodox, Jewish), plus 1869 Census or 1715/1720/1828 MNL tax censuses.')
            elif yr <= 1920:
                notes.append(f'Year {yr}: Hungarian state civil registration active (1 Oct 1895+) in Eastern Order (SURNAME Given); check "-né" married names and Névváltoztatások.')
            else:
                notes.append(f'Year {yr}: Post-Trianon Hungary; civil acts subject to privacy rules (FamilySearch films end ~1980 with viewing restrictions; recent acts require direct descendant proof).')
        elif region_key == 'transylvania-banat-crisana-maramures':
            if yr < 1895:
                notes.append(f'Year {yr}: Pre-civil Transylvania/Banat; search Hungarian, Romanian, German & Latin parish names via Wikidata, plus Vienna Hofkammerarchiv for Banat colonists.')
            elif yr <= 1919:
                notes.append(f'Year {yr}: Hungarian state civil registration (1895+) in Hungarian; Roman/Serb Orthodox parishes may still use Julian or dual dates.')
            else:
                notes.append(f'Year {yr}: Romanian Stare Civilă (1919+ — except Northern Transylvania 1940–1944 Hungarian); ~100-year privacy closure applies at DJAN/Primăria.')
        elif region_key == 'wallachia-moldavia-dobruja':
            if yr < 1865:
                notes.append(f'Year {yr}: Pre-1865 Old Kingdom civil code; use Orthodox Mitrici (~1830+), Wallachian 1838 Catagrafia, and Romanian Cyrillic paleography.')
            elif yr < 1919:
                notes.append(f'Year {yr}: Old Kingdom Stare Civilă (1865+) active AND dated in JULIAN! Convert +12/+13 days via convert-carpathian-dates.')
            else:
                notes.append(f'Year {yr}: Gregorian Stare Civilă (post 14 Apr 1919); check ~100-year ANR/DJAN transfer cutoff.')
        elif region_key == 'moldova-bessarabia':
            if yr < 1812:
                notes.append(f'Year {yr}: Pre-1812 Principality of Moldavia; rely on rare church chronicles, boyar deeds & Ottoman-era fiscal lists.')
            elif yr <= 1917:
                notes.append(f'Year {yr}: Russian Empire Bessarabia! Search Russian Cyrillic Metricheskie knigi (Julian!), 1835/1850/1858 Revision Lists, and 1897 Census fragments.')
            elif yr <= 1944:
                notes.append(f'Year {yr}: Interwar/WWII Romania (Latin Stare Civilă), interrupted by 1940–41 Soviet occupation, June 1941 deportations, and 1940 German EWZ Umsiedlung.')
            else:
                notes.append(f'Year {yr}: Moldavian SSR / post-1991 Moldova; check 1949 Operation South deportation rolls (Cartea Memoriei) & ANRM / ASP civil offices.')
        elif region_key == 'danube-swabian-saxon':
            if yr < 1790:
                notes.append(f'Year {yr}: Era of the 3 Schwabenzüge (1722–1787) or Saxon parish books; check Vienna Hofkammerarchiv Banater Akten & Wilhelm/Kallbrunner.')
            elif yr < 1895:
                notes.append(f'Year {yr}: Check Catholic/Lutheran parish books, AKdFF Ortsfamilienbücher, and Subotica/Burgenland on Matricula Online.')
            elif yr <= 1944:
                notes.append(f'Year {yr}: Check Hungarian civil acts (1895–1918), Yugoslav/Romanian civil records (1919–1944), and watch for 1895–1918 Magyarized given names/surnames.')
            else:
                notes.append(f'Year {yr}: Post-1944 expulsion/internment; trace via Heimatortskartei (Bayreuth), Lastenausgleichsarchiv, Arolsen Archives, and DRK Suchdienst.')
        elif region_key == 'upper-hungary-slovakia-carpathian-rus':
            if yr < 1895:
                notes.append(f'Year {yr}: Pre-civil Upper Hungary; check Slovak State Archives / FamilySearch (1592–1930), 1869 Census (strong survival in northern counties!), and Burgenland on Matricula Online.')
            elif yr <= 1918:
                notes.append(f'Year {yr}: Hungarian state civil acts (1895–1918); US manifests say "Hungary", NOT "Slovakia" or "Ukraine"!')
            else:
                notes.append(f'Year {yr}: Post-1918 Czechoslovakia (or 1921 Burgenland Austria / 1945 USSR Zakarpattia); check privacy closures (~100 years births).')
        year_guidance = {'target_year': yr, 'notes': notes}

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'region': region_key,
        'religion_filter': args.religion,
        'year_guidance': year_guidance,
        'playbook': route,
    }


# =============================================================================
# Output & CLI Parser
# =============================================================================
def write_output(data: dict, output_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    print(f'Success! Data written to: {output_path}')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Hungarian, Romanian, Moldovan & Carpathian Basin Genealogy CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. matricula-danube
    p_mat = sub.add_parser(
        'matricula-danube',
        help='Live query of Matricula Online (Burgenland, Subotica/Vojvodina, Austrian border parishes)',
    )
    p_mat.add_argument('--place', default='', help='Place/parish name, e.g. "Eisenstadt", "Subotica", "Rust"')
    p_mat.add_argument('--diocese', default='', help='Optional diocese ID or alias (burgenland-rk, burgenland-ev, subotica, vojvodina, wien-rk, graz-seckau)')
    p_mat.add_argument('--fetch-books', type=int, default=2, help='Fetch register book tables for top N parishes (0-5, default 2)')
    p_mat.add_argument('--limit', type=int, default=10, help='Max parishes (1-50, default 10)')
    p_mat.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. wikidata-carpathian
    p_wd = sub.add_parser(
        'wikidata-carpathian',
        help='Resolve Carpathian/Danube places & figures across hu, ro, de, sk, sr, uk, hr, en + P625 coords',
    )
    p_wd.add_argument('--query', required=True, help='Place or person name, e.g. "Kolozsvár", "Temesvár", "Chișinău"')
    p_wd.add_argument('--kind', default='any', choices=['any', 'place', 'person'], help='Entity kind filter (default any)')
    p_wd.add_argument(
        '--country',
        default='any',
        choices=['any', 'hungary', 'romania', 'moldova', 'slovakia', 'serbia', 'austria', 'ukraine', 'croatia'],
        help='Optional modern/historical country filter (default any)',
    )
    p_wd.add_argument('--language', default='en', help='Primary Wikidata search language (default en)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15, default 5)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. europeana-danube
    p_eu = sub.add_parser(
        'europeana-danube',
        help='Search Europeana v2 digitized collections for Hungary, Romania, Moldova & Carpathian Basin',
    )
    p_eu.add_argument('--query', required=True, help='Search terms, e.g. "Transylvania", "Bessarabia", "Banat"')
    p_eu.add_argument(
        '--country',
        default='all',
        choices=['all', 'hungary', 'romania', 'moldova', 'austria', 'slovakia', 'serbia', 'croatia', 'ukraine'],
        help='Country scope (default all)',
    )
    p_eu.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'], help='Europeana TYPE filter (default ALL)')
    p_eu.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_eu.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. ia-danube-swabian
    p_ia = sub.add_parser(
        'ia-danube-swabian',
        help='Search Internet Archive for Ortsfamilienbücher, 1873/1913 Helységnévtár & regional directories',
    )
    p_ia.add_argument('--query', required=True, help='Search query, e.g. "Helységnévtár", "Banat", "Siebenbürgen"')
    p_ia.add_argument(
        '--scope',
        default='all',
        choices=[
            'all', 'danube-swabian-ofb', 'hungary-gazetteers',
            'transylvania-banat', 'romania-moldova', 'upper-hungary-ruthenia',
        ],
        help='Regional/topic scope filter (default all)',
    )
    p_ia.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_ia.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. decode-danube-names
    p_nam = sub.add_parser(
        'decode-danube-names',
        help='Decode Hungarian SURNAME Given, -né married-woman trap, Névváltoztatások, Romanian/Moldovan & Saxon/Swabian names',
    )
    p_nam.add_argument('--name', required=True, help='Full name or surname, e.g. "Kovács Jánosné", "Schneider", "Popescu Ion", "Чеботару"')
    p_nam.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 6. convert-carpathian-dates
    p_dt = sub.add_parser(
        'convert-carpathian-dates',
        help='Exact Julian <-> Gregorian JDN converter for Romania (1919), Moldova/Bessarabia (1918), Serbia/Banat (1919) & Habsburg lands',
    )
    p_dt.add_argument('--date', required=True, help='Date in YYYY-MM-DD format')
    p_dt.add_argument('--from', dest='from_cal', required=True, choices=['julian', 'gregorian'], help='Input calendar system')
    p_dt.add_argument(
        '--jurisdiction', '--country',
        dest='jurisdiction',
        default='romania-old-kingdom',
        choices=list(CARPATHIAN_CALENDAR_RULES.keys()),
        help='Historical jurisdiction context (default romania-old-kingdom)',
    )
    p_dt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 7. route-carpathian
    p_rt = sub.add_parser(
        'route-carpathian',
        help='Deep 6-region archival router with honest VERIFIED vs DOCUMENTED tags',
    )
    p_rt.add_argument(
        '--region',
        required=True,
        choices=list(CARPATHIAN_ROUTES.keys()),
        help='Target Carpathian/Danube region',
    )
    p_rt.add_argument('--year', type=int, default=None, help='Optional event year for border/calendar/civil-start guidance')
    p_rt.add_argument(
        '--religion',
        default='any',
        choices=['any', 'roman-catholic', 'greek-catholic', 'reformed', 'lutheran', 'orthodox', 'jewish'],
        help='Optional denomination context (default any)',
    )
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'matricula-danube':
            data = cmd_matricula_danube(args)
        elif args.command == 'wikidata-carpathian':
            data = cmd_wikidata_carpathian(args)
        elif args.command == 'europeana-danube':
            data = cmd_europeana_danube(args)
        elif args.command == 'ia-danube-swabian':
            data = cmd_ia_danube_swabian(args)
        elif args.command == 'decode-danube-names':
            data = cmd_decode_danube_names(args)
        elif args.command == 'convert-carpathian-dates':
            data = cmd_convert_carpathian_dates(args)
        elif args.command == 'route-carpathian':
            data = cmd_route_carpathian(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
