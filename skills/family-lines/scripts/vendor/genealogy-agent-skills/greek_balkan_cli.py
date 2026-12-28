#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Greek, Balkan & Central/Eastern Mediterranean Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  wikidata-balkans         Resolve Greek, Balkan, Cypriot & Maltese villages/figures
                           with multilingual historical names, coords & admin hierarchy
  europeana-mediterranean  Search digitized Mediterranean/Balkan collections (Europeana v2)
  ia-balkans               Search Internet Archive directories, Ottoman/Balkan gazetteers,
                           Asia Minor refugee lists & Cypriot/Maltese registers

Deterministic offline forensic & routing subcommands:
  balkan-julian-convert    Exact Julian <-> Gregorian JDN converter with country-by-country
                           adoption rules (Greece 1923, Serbia 1919, Romania 1919,
                           Bulgaria 1916, Russia/Bessarabia 1918, Cyprus, Ottoman Rumi)
  greek-surname-decode     Regional suffix origin, masculine/feminine genitive pairs,
                           Greek-to-Latin transliteration variants, Americanizations &
                           Greek patronymic middle-name explanation
  balkan-route             Concrete archival playbooks for Greece, Asia Minor/Pontus,
                           Cyprus, Malta, Croatia/Dalmatia, Serbia/Montenegro,
                           Romania, Bulgaria & Albania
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

LOCK_FILE = '/tmp/greek_balkan_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyGreekBalkanCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


# =============================================================================
# Cross-Process Rate-Limited HTTP Client (1 req/s via fcntl)
# =============================================================================
class RateLimitError(Exception):
    """Raised when an upstream API persistently returns HTTP 429."""


def _acquire_rate_limit_slot() -> None:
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


def rate_limited_get_json(
    url: str,
    timeout: int = 25,
    retries: int = 3,
) -> dict | list:
    for attempt in range(retries):
        _acquire_rate_limit_slot()
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
        }
        req = urllib_request.Request(url, headers=headers, method='GET')
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8', errors='replace'))
        except urllib_error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:600]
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


# =============================================================================
# Subcommand 1: wikidata-balkans (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'en', 'el', 'tr', 'sr', 'hr', 'bs', 'bg', 'mk', 'ro', 'sq', 'mt', 'it', 'de', 'fr', 'ru',
)

WIKIDATA_COUNTRY_QIDS: dict[str, set[str]] = {
    'greece': {'Q41', 'Q209065', 'Q12544', 'Q12560', 'Q172579'},
    'cyprus': {'Q229', 'Q12544', 'Q12560', 'Q145'},
    'malta': {'Q233', 'Q145'},
    'croatia': {'Q224', 'Q28513', 'Q131964', 'Q36704'},
    'serbia': {'Q403', 'Q36704', 'Q241748', 'Q12560'},
    'romania': {'Q218', 'Q184775', 'Q28513', 'Q12560'},
    'bulgaria': {'Q219', 'Q12560'},
    'albania': {'Q222', 'Q12560'},
    'bosnia': {'Q225', 'Q28513', 'Q36704', 'Q12560'},
    'turkey': {'Q43', 'Q12560', 'Q12544'},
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


def cmd_wikidata_balkans(args: argparse.Namespace) -> dict:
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

    # Hydrate labels for P31, P131, P17, P485, P19, P20, P22, P25, P27, P1376 in one batch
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
            'languages': f'{lang}|en|el|tr|sr|hr|ro|bg|sq|mt|it',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        for r_qid, r_ent in (ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}).items():
            lbl = _pick_label(r_ent, (lang, 'en', 'el', 'tr', 'sr', 'hr', 'ro', 'bg', 'sq', 'mt', 'it'))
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

        # Multilingual labels & historical/native aliases
        labels_dict = ent.get('labels', {})
        multilingual_names = {
            lc: labels_dict[lc]['value']
            for lc in WIKIDATA_LANGS
            if lc in labels_dict and labels_dict[lc].get('value')
        }
        aliases_dict = ent.get('aliases', {})
        historical_aliases: dict[str, list[str]] = {}
        for lc in ('en', 'el', 'tr', 'sr', 'hr', 'bg', 'ro', 'sq', 'mt', 'it', 'de', 'fr'):
            vals = [a.get('value') for a in aliases_dict.get(lc, []) if a.get('value')]
            if vals:
                historical_aliases[lc] = vals[:6]

        sitelinks = ent.get('sitelinks', {})
        wiki_urls = {}
        for sk in ('enwiki', 'elwiki', 'trwiki', 'hrwiki', 'srwiki', 'rowiki', 'bgwiki', 'sqwiki', 'mtwiki', 'itwiki'):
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
# Subcommand 2: europeana-mediterranean (Europeana Search API v2)
# =============================================================================
EUROPEANA_COUNTRIES = {
    'greece': 'Greece',
    'cyprus': 'Cyprus',
    'malta': 'Malta',
    'croatia': 'Croatia',
    'serbia': 'Serbia',
    'romania': 'Romania',
    'bulgaria': 'Bulgaria',
    'albania': 'Albania',
}


def cmd_europeana_mediterranean(args: argparse.Namespace) -> dict:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    country = args.country

    notes: list[str] = []
    if country == 'bosnia':
        # Europeana COUNTRY:"Bosnia and Herzegovina" currently has 0 partner records;
        # Bosnia-Herzegovina holdings sit under Austria, Hungary, Serbia, Croatia & Slovenia.
        scoped_q = f'({user_q}) AND (Bosnia OR Herzegovina OR Sarajevo OR Mostar OR "Banja Luka")'
        params: list[tuple[str, str]] = [
            ('wskey', 'api2demo'),
            ('query', scoped_q),
            ('rows', str(limit)),
            ('profile', 'standard'),
        ]
        notes.append(
            'Europeana COUNTRY facet has 0 direct Bosnia-partner records; scoped query text '
            'to Bosnia/Herzegovina/Sarajevo/Mostar/Banja Luka across Habsburg/Balkan providers.'
        )
    else:
        params = [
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
        'notes': notes,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 3: ia-balkans (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES = {
    'all': (
        '(Greece OR Greek OR Hellas OR Balkans OR Ottoman OR Anatolia OR Smyrna OR '
        'Pontus OR Cyprus OR Malta OR Dalmatia OR Croatia OR Serbia OR Montenegro OR '
        'Romania OR Bulgaria OR Albania)'
    ),
    'greek-diaspora': (
        '(Greek OR Greece OR Hellas OR Hellenes OR "Greek-American" OR "Greek American" '
        'OR Greek-Americans OR AHEPA OR "National Herald" OR Atlantis)'
    ),
    'ottoman-gazetteers': (
        '(Ottoman OR Turkey OR Salname OR Anatolia OR Rumelia OR Smyrna OR Constantinople OR '
        'Salonika OR Thessaly OR Epirus OR Macedonia OR Thrace)'
    ),
    'asia-minor-refugees': (
        '("Asia Minor" OR Smyrna OR Pontus OR Trebizond OR Cappadocia OR Ionia OR '
        '"population exchange" OR refugee OR refugees OR Greek OR Ottoman)'
    ),
    'cyprus-malta': (
        '(Cyprus OR Cypriot OR Nicosia OR Famagusta OR Limassol OR Malta OR Maltese OR '
        'Valletta OR Gozo)'
    ),
    'balkans': (
        '(Serbia OR Croatia OR Dalmatia OR Bosnia OR Herzegovina OR Montenegro OR '
        'Romania OR Wallachia OR Moldavia OR Transylvania OR Bulgaria OR Albania)'
    ),
}


def cmd_ia_balkans(args: argparse.Namespace) -> dict:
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
            'inside_text_search_url': f'https://archive.org/details/{ident}?q={urllib_parse.quote(user_q)}' if ident else None,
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
# Subcommand 4: balkan-julian-convert (Exact Proleptic Julian <-> Gregorian JDN)
# =============================================================================
WEEKDAYS = (
    'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'
)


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
        day
        + (153 * m_adj + 2) // 5
        + 365 * y_adj
        + y_adj // 4
        - y_adj // 100
        + y_adj // 400
        - 32045
    )


def julian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y_adj = year + 4800 - a
    m_adj = month + 12 * a - 3
    return (
        day
        + (153 * m_adj + 2) // 5
        + 365 * y_adj
        + y_adj // 4
        - 32083
    )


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


COUNTRY_CALENDAR_ADOPTIONS = {
    'greece': {
        'label': 'Kingdom of Greece',
        'last_julian_civil_date': '1923-02-15',
        'first_gregorian_civil_date': '1923-03-01',
        'julian_equivalent_of_first_gregorian': '1923-02-16',
        'skipped_civil_dates': '1923-02-16 through 1923-02-28 (never existed in Greek civil law)',
        'church_notes': (
            'Last European country to adopt the civil Gregorian calendar (16 Feb 1923 Jul -> 1 Mar 1923 Greg). '
            'Church of Greece adopted Revised Julian (Milankovic) for fixed feasts in March 1924, while '
            'Eastern Orthodox Pascha (Easter) and Mount Athos / Old Calendarists remain on the Julian Paschalion.'
        ),
        'genealogy_impact': (
            'CRITICAL for 1900-1923 Greek births/baptisms vs US immigration/naturalization records: expect a '
            '+13 day shift (1900-1923) or +12 day shift (1800-1899). Also check if northern Greece (Macedonia, '
            'Epirus, Thrace, Crete, Aegean islands) was still Ottoman before 1912-1913 (Rumi + Julian).'
        ),
    },
    'bulgaria': {
        'label': 'Kingdom of Bulgaria',
        'last_julian_civil_date': '1916-03-31',
        'first_gregorian_civil_date': '1916-04-14',
        'julian_equivalent_of_first_gregorian': '1916-04-01',
        'skipped_civil_dates': '1916-04-01 through 1916-04-13',
        'church_notes': (
            'Bulgarian Orthodox Church continued using Julian until December 1968 (when fixed feasts moved to '
            'Revised Julian), and Pascha (Easter) remains on the Julian Paschalion.'
        ),
        'genealogy_impact': (
            'Civil records switched 31 Mar -> 14 Apr 1916, whereas Bulgarian Orthodox parish registers (matriki) '
            'frequently continued recording Julian or double-dates through 1916-1968.'
        ),
    },
    'romania': {
        'label': 'Romania (Old Kingdom: Wallachia & Moldavia; see regional split!)',
        'last_julian_civil_date': '1919-03-31',
        'first_gregorian_civil_date': '1919-04-14',
        'julian_equivalent_of_first_gregorian': '1919-04-01',
        'skipped_civil_dates': '1919-04-01 through 1919-04-13',
        'church_notes': (
            'Romanian Orthodox Church adopted Revised Julian for fixed feasts on 1 Oct 1924; Pascha remains Julian.'
        ),
        'genealogy_impact': (
            'REGIONAL SPLIT: Wallachia & Moldavia (Old Kingdom) switched 31 Mar -> 14 Apr 1919. '
            'Transylvania, Banat, Crisana, Maramures & Bukovina were ALREADY Gregorian under Habsburg/Hungarian rule '
            '(since 1582-1590, though Romanian Orthodox church registers there often kept Julian/double-dates until 1919/1924). '
            'Bessarabia switched 31 Jan -> 14 Feb 1918 under the Russian decree (confirmed under Romania in 1919).'
        ),
    },
    'serbia': {
        'label': 'Serbia (Kingdom of Serbs, Croats & Slovenes)',
        'last_julian_civil_date': '1919-01-14',
        'first_gregorian_civil_date': '1919-01-28',
        'julian_equivalent_of_first_gregorian': '1919-01-15',
        'skipped_civil_dates': '1919-01-15 through 1919-01-27',
        'church_notes': (
            'Serbian Orthodox Church NEVER adopted the Revised Julian calendar: ALL fixed feasts, parish registers '
            '(maticne knjige) in church usage, and Pascha remain Julian!'
        ),
        'genealogy_impact': (
            'REGIONAL SPLIT: Kingdom of Serbia & Montenegro switched 14 Jan -> 28 Jan 1919. '
            'Croatia, Slavonia, Dalmatia & Slovenia were ALREADY Gregorian since 1582-1587 (Habsburg/Venetian rule), '
            'and Vojvodina civil registers (1895+ Hungarian) were Gregorian while Orthodox parish books remained Julian.'
        ),
    },
    'montenegro': {
        'label': 'Montenegro (Kingdom of Serbs, Croats & Slovenes)',
        'last_julian_civil_date': '1919-01-14',
        'first_gregorian_civil_date': '1919-01-28',
        'julian_equivalent_of_first_gregorian': '1919-01-15',
        'skipped_civil_dates': '1919-01-15 through 1919-01-27',
        'church_notes': (
            'Serbian Orthodox / Metropolitanate of Montenegro parish books and Pascha remain on the Julian calendar.'
        ),
        'genealogy_impact': (
            'Civil transition occurred 14 Jan -> 28 Jan 1919 upon unification into the Kingdom of Serbs, Croats & Slovenes. '
            'Note Venetian/Austrian coastal Cattaro (Kotor) & Budva used Gregorian earlier under Habsburg/Venetian rule.'
        ),
    },
    'russia': {
        'label': 'Russian Empire / Soviet Russia / Bessarabia',
        'last_julian_civil_date': '1918-01-31',
        'first_gregorian_civil_date': '1918-02-14',
        'julian_equivalent_of_first_gregorian': '1918-02-01',
        'skipped_civil_dates': '1918-02-01 through 1918-02-13',
        'church_notes': (
            'Russian Orthodox Church remains on the Julian calendar for both fixed feasts and Pascha.'
        ),
        'genealogy_impact': (
            'Crucial for Bessarabia (Moldova), Russian-ruled Black Sea Greek/Bulgarian colonies (Odessa, Mariupol, Crimea), '
            'and Russian-occupied territories before 1918.'
        ),
    },
    'cyprus': {
        'label': 'Cyprus (Ottoman pre-1878 -> British Administration 1878-1960)',
        'last_julian_civil_date': '1878-07-11',
        'first_gregorian_civil_date': '1878-07-12',
        'julian_equivalent_of_first_gregorian': '1878-06-30',
        'skipped_civil_dates': 'No single national skip; British civil administration (from July 1878) used Gregorian while Orthodox Church used Julian until 1924',
        'church_notes': (
            'Church of Cyprus adopted Revised Julian for fixed feasts in 1924; Pascha remains on the Julian Paschalion.'
        ),
        'genealogy_impact': (
            'From 1878 to 1924, British colonial civil/passport/court dates in Cyprus were Gregorian, while Greek Orthodox '
            'baptism/marriage records followed Julian (+12/+13 day shift). Pre-1878 Ottoman registers used Hijri & Rumi dates.'
        ),
    },
}


def _ottoman_rumi_note(g_year: int, g_month: int, g_day: int) -> dict:
    """Compute Ottoman Rumi calendar context when relevant (1840-1925)."""
    # Rumi fiscal calendar: until 1917, Rumi year began 1 Mart (Julian March 1, i.e. March 13/14 Greg)
    # and Rumi year = Gregorian year - 584 (from March) or - 585 (Jan-Feb before 1917).
    # On 1 Mart 1333 (1917-03-01), Ottoman Empire dropped the 13-day Julian lag so Rumi matched Gregorian days;
    # on 1 Jan 1918 (1334), New Year moved to 1 January. Turkey adopted Gregorian 1 Jan 1926.
    if 1839 <= g_year <= 1925:
        if g_year < 1917 or (g_year == 1917 and g_month < 3):
            approx_rumi = g_year - 584 if (g_month > 3 or (g_month == 3 and g_day >= 14)) else g_year - 585
            regime = (
                'Pre-1917 Ottoman Rumi calendar: year = Gregorian - 584 (from 1 Mart / ~14 Mar Greg) or - 585 '
                '(Jan to early Mar); days followed Julian calendar (+12/+13 day shift vs Gregorian).'
            )
        elif g_year == 1917:
            approx_rumi = 1333
            regime = (
                '1917 Ottoman Rumi reform (1 Mart 1333 = 1 Mar 1917): 13-day Julian gap dropped so days match '
                'Gregorian, while year 1333 ran Mar-Dec 1917 (10-month year).'
            )
        else:
            approx_rumi = g_year - 584
            regime = (
                '1918-1925 Ottoman/Early Turkish Rumi calendar: days & 1 Jan New Year match Gregorian; '
                'Rumi year = Gregorian year - 584 (until Turkey adopted Gregorian year numbering on 1 Jan 1926).'
            )
        return {
            'in_ottoman_rumi_era': True,
            'approx_rumi_year': approx_rumi,
            'rumi_formula': 'Rumi year ≈ Gregorian year - 584 (or -585 in Jan-Feb pre-1917)',
            'warning': regime,
        }
    return {
        'in_ottoman_rumi_era': False,
        'rumi_formula': 'Rumi year ≈ Gregorian year - 584 (used 1840-1925 in Ottoman civil/fiscal & nufus records)',
        'warning': (
            'Ottoman Rumi calendar warning: if tracing ancestors in Ottoman Macedonia, Epirus, Thrace, '
            'Asia Minor, Crete, or Cyprus (1840-1925), civil/fiscal years are Rumi (Gregorian - 584), '
            'using Julian days until 1 Mar 1917 and Gregorian days from 1 Mar 1917 onward.'
        ),
    }


def cmd_balkan_julian_convert(args: argparse.Namespace) -> dict:
    cal_in = args.from_cal
    year, month, day = _parse_ymd(args.date, cal_in)

    if cal_in == 'julian':
        jdn = julian_to_jdn(year, month, day)
        j_tuple = (year, month, day)
        g_tuple = jdn_to_gregorian(jdn)
    else:
        jdn = gregorian_to_jdn(year, month, day)
        g_tuple = (year, month, day)
        j_tuple = jdn_to_julian(jdn)

    j_str = f'{j_tuple[0]:04d}-{j_tuple[1]:02d}-{j_tuple[2]:02d}'
    g_str = f'{g_tuple[0]:04d}-{g_tuple[1]:02d}-{g_tuple[2]:02d}'
    # Compute calendar day offset: (Gregorian Y-M-D treated naively vs Julian Y-M-D)
    naive_g_as_jul = julian_to_jdn(*g_tuple)
    day_offset = naive_g_as_jul - jdn  # e.g., +13 in 1900-2099, +12 in 1800-1899

    country_info = COUNTRY_CALENDAR_ADOPTIONS[args.country]
    first_greg = country_info['first_gregorian_civil_date']
    last_jul = country_info['last_julian_civil_date']

    # Determine civil calendar status for the converted Gregorian date
    if args.country == 'cyprus':
        if g_str < '1878-07-12':
            civil_status = 'OTTOMAN_PRE_1878_ERA (Ottoman Hijri/Rumi civil; Orthodox church Julian)'
        elif g_str < '1924-03-01':
            civil_status = 'BRITISH_GREGORIAN_CIVIL / ORTHODOX_CHURCH_JULIAN'
        else:
            civil_status = 'GREGORIAN_CIVIL (Church fixed feasts Revised Julian; Pascha remains Julian)'
    else:
        if g_str < first_greg:
            civil_status = f'PRE_ADOPTION_JULIAN_CIVIL (civil date in {args.country} was Julian: {j_str})'
        else:
            civil_status = f'POST_ADOPTION_GREGORIAN_CIVIL (civil date in {args.country} was Gregorian: {g_str})'

    skipped_warning = None
    if args.country != 'cyprus' and cal_in == 'gregorian' and last_jul < g_str < first_greg:
        skipped_warning = (
            f'Note: {g_str} falls inside the skipped civil transition gap for {country_info["label"]} '
            f'({country_info["skipped_civil_dates"]}).'
        )

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'input': {'date': args.date, 'from_calendar': cal_in, 'country': args.country},
        'julian_date': j_str,
        'gregorian_date': g_str,
        'julian_day_number': jdn,
        'day_of_week': WEEKDAYS[jdn % 7],
        'julian_to_gregorian_shift_days': day_offset,
        'double_date_notation': f'{j_str} (O.S.) / {g_str} (N.S.)',
        'civil_regime_at_date': civil_status,
        'skipped_gap_warning': skipped_warning,
        'country_adoption': country_info,
        'eastern_orthodox_paschalion_note': (
            'All Eastern Orthodox churches (Greece, Cyprus, Bulgaria, Romania, Serbia, Russia, Constantinople) '
            'calculate Easter (Pascha) and movable feasts (Pentecost, Lent) using the Julian Paschalion — even after '
            'civil Gregorian adoption or the 1924 Revised Julian fixed-feast reform.'
        ),
        'ottoman_rumi_context': _ottoman_rumi_note(*g_tuple),
    }


# =============================================================================
# Subcommand 5: greek-surname-decode
# =============================================================================
GREEK_TO_LATIN_MAP = {
    'α': 'a', 'ά': 'a', 'β': 'v', 'γ': 'g', 'δ': 'd', 'ε': 'e', 'έ': 'e',
    'ζ': 'z', 'η': 'i', 'ή': 'i', 'θ': 'th', 'ι': 'i', 'ί': 'i', 'ϊ': 'i', 'ΐ': 'i',
    'κ': 'k', 'λ': 'l', 'μ': 'm', 'ν': 'n', 'ξ': 'x', 'ο': 'o', 'ό': 'o',
    'π': 'p', 'ρ': 'r', 'σ': 's', 'ς': 's', 'τ': 't', 'υ': 'y', 'ύ': 'y', 'ϋ': 'y', 'ΰ': 'y',
    'φ': 'f', 'χ': 'ch', 'ψ': 'ps', 'ω': 'o', 'ώ': 'o',
}

GREEK_DIGRAPHS = (
    ('ου', 'ou'), ('αυ', 'av'), ('ευ', 'ev'), ('μπ', 'b'), ('ντ', 'd'),
    ('γκ', 'g'), ('γγ', 'ng'), ('τζ', 'tz'), ('τσ', 'ts'), ('αι', 'ai'),
    ('ει', 'ei'), ('οι', 'oi'), ('υι', 'yi'),
)


def _greek_script_to_latin(text: str) -> tuple[str, bool]:
    has_greek = any('\u0370' <= ch <= '\u03ff' or '\u1f00' <= ch <= '\u1fff' for ch in text)
    if not has_greek:
        return text, False
    lower = text.lower()
    out: list[str] = []
    i = 0
    while i < len(lower):
        if i + 1 < len(lower):
            pair = lower[i:i + 2]
            matched = False
            for gk, lat in GREEK_DIGRAPHS:
                if pair == gk:
                    out.append(lat)
                    i += 2
                    matched = True
                    break
            if matched:
                continue
        ch = lower[i]
        out.append(GREEK_TO_LATIN_MAP.get(ch, ch))
        i += 1
    res = ''.join(out)
    return res.title(), True


SUFFIX_PATTERNS = [
    # Longest regional Greek & Balkan suffixes first
    {
        'suffixes': ('opoulos', 'opoulou', 'opulos', 'opulu'),
        'canonical': '-opoulos / -opoulou',
        'origin_regions': ['Peloponnese (Morea) — primary epicenter', 'Mainland Greece (spread widely)'],
        'tradition': 'Greek patronymic ("son/descendant of"); -opoulou is the feminine genitive.',
        'gender_pair': lambda stem: (f'{stem}opoulos', f'{stem}opoulou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('iadis', 'iadou', 'iades', 'idis', 'idou', 'ides'),
        'canonical': '-idis / -iadis (fem. -idou / -iadou)',
        'origin_regions': [
            'Pontus (Black Sea coast: Trebizond, Samsun, Kerasounta)',
            'Asia Minor / Western Anatolia & Cappadocia',
            'Thrace & Northern Macedonia (including post-1923 refugees)',
        ],
        'tradition': 'Ancient Greek patronymic revived strongly among Pontic & Asia Minor Greeks.',
        'gender_pair': lambda stem: (f'{stem}idis', f'{stem}idou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('oglou', 'oglu', 'oglo'),
        'canonical': '-oglou (Turkish -oğlu)',
        'origin_regions': [
            'Asia Minor / Anatolia (Cappadocia, Smyrna, Konya, Constantinople)',
            'Pontus & Ottoman Greek communities (often Karamanlides / Anatolian refugees)',
        ],
        'tradition': 'Greek root or personal name + Ottoman Turkish -oğlu ("son of"); generally invariant across genders.',
        'gender_pair': lambda stem: (f'{stem}oglou', f'{stem}oglou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('akis', 'aki', 'akes'),
        'canonical': '-akis (fem. -aki)',
        'origin_regions': [
            'Crete — overwhelmingly associated with Crete (diminutive/patronymic)',
            'Also found in Mani, Cyclades & Dodecanese',
        ],
        'tradition': 'Diminutive patronymic ("little son of"); -aki is the feminine genitive.',
        'gender_pair': lambda stem: (f'{stem}akis', f'{stem}aki'),
        'stem_strip': True,
    },
    {
        'suffixes': ('atos', 'atou'),
        'canonical': '-atos (fem. -atou)',
        'origin_regions': ['Cephalonia (Kefalonia) & Ionian Islands (Venetian-influenced -ato)'],
        'tradition': 'Ionian Islands / Cephalonian patronymic/clan ending.',
        'gender_pair': lambda stem: (f'{stem}atos', f'{stem}atou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('akos', 'akou'),
        'canonical': '-akos (fem. -akou)',
        'origin_regions': ['Mani Peninsula & Laconia (Southern Peloponnese)'],
        'tradition': 'Maniot clan surname ending.',
        'gender_pair': lambda stem: (f'{stem}akos', f'{stem}akou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('ellis', 'elli', 'elis', 'eli'),
        'canonical': '-elis / -ellis (fem. -eli / -elli)',
        'origin_regions': ['Lesbos (Mytilene) & Northeast Aegean Islands / Ayvalik coast'],
        'tradition': 'Lesbian / North Aegean regional diminutive surname ending.',
        'gender_pair': lambda stem: (f'{stem}elis', f'{stem}eli'),
        'stem_strip': True,
    },
    {
        'suffixes': ('eas', 'ea'),
        'canonical': '-eas (fem. -ea)',
        'origin_regions': ['Messinia & Outer Mani (Kardamyli / Kalamata area)'],
        'tradition': 'Maniot / Messinian regional surname ending.',
        'gender_pair': lambda stem: (f'{stem}eas', f'{stem}ea'),
        'stem_strip': True,
    },
    {
        'suffixes': ('ovic', 'evic', 'ic'),
        'canonical': '-ić / -ović / -ević',
        'origin_regions': ['Serbia, Croatia, Bosnia & Herzegovina, Montenegro'],
        'tradition': 'South Slavic patronymic ("little son of"); invariant across genders in modern civil use.',
        'gender_pair': lambda stem: None,
        'stem_strip': False,
    },
    {
        'suffixes': ('ovski', 'evski', 'ovska', 'evska', 'ski', 'ska'),
        'canonical': '-ski / -ovski / -evski (fem. -ska)',
        'origin_regions': ['North Macedonia & Bulgaria (also Poland/South Slavic overlaps)'],
        'tradition': 'Macedonian/South Slavic adjectival surname; check 1945 -ov/-ev -> -ski shifts in Vardar Macedonia.',
        'gender_pair': lambda stem: None,
        'stem_strip': False,
    },
    {
        'suffixes': ('escu', 'eanu', 'anu'),
        'canonical': '-escu / -eanu / -anu',
        'origin_regions': ['Romania & Moldova (-escu patronymic; -eanu/-anu toponymic)'],
        'tradition': 'Romanian patronymic or village-origin suffix; invariant across genders.',
        'gender_pair': lambda stem: None,
        'stem_strip': False,
    },
    {
        'suffixes': ('ova', 'eva', 'ov', 'ev'),
        'canonical': '-ov / -ev (fem. -ova / -eva)',
        'origin_regions': ['Bulgaria (also Macedonia, Serbia, Russia)'],
        'tradition': 'Bulgarian patronymic with gendered -ov (m.) / -ova (f.) endings.',
        'gender_pair': lambda stem: None,
        'stem_strip': False,
    },
    {
        'suffixes': ('ou',),
        'canonical': '-ou (DUAL MEANING: Cyprus patronymic OR Mainland Greek feminine genitive!)',
        'origin_regions': [
            'Cyprus (hereditary genitive patronymic used by BOTH men & women, e.g. Georgiou, Christodoulou)',
            'OR Mainland Greece / Peloponnese / Islands feminine genitive of an -os / -is / -opoulos / -idis surname!',
        ],
        'tradition': (
            'CRITICAL AMBIGUITY: If the bearer is male, -ou strongly points to Cyprus (or a fixed genitive like '
            'Vasiliou/Georgiou). If the bearer is female, check both Cypriot heritage AND mainland masculine -os/-is forms!'
        ),
        'gender_pair': lambda stem: (f'{stem}os / {stem}is (if mainland fem.) or {stem}ou (if Cyprus)', f'{stem}ou'),
        'stem_strip': True,
    },
    {
        'suffixes': ('os', 'is', 'as', 'es'),
        'canonical': '-os / -is / -as / -es',
        'origin_regions': ['General Greek (Mainland, Aegean, Ionian, Diaspora)'],
        'tradition': 'Standard Greek masculine nominative endings; feminine genitive drops -s or shifts -os -> -ou.',
        'gender_pair': None,
        'stem_strip': True,
    },
    {
        'suffixes': ('aj',),
        'canonical': '-aj',
        'origin_regions': ['Albania & Kosovo (tribal/clan patronymic plural)'],
        'tradition': 'Albanian clan/patronymic ending (e.g. Gjonaj, Krasniqaj).',
        'gender_pair': lambda stem: None,
        'stem_strip': False,
    },
]

KNOWN_AMERICANIZATIONS = {
    'papadopoulos': ['Papas', 'Pappas', 'Poppas', 'Papadopulos', 'Papadopoulo', 'Papadopolo'],
    'papadopoulou': ['Papas', 'Pappas', 'Papadopulos'],
    'katsaros': ['Kats', 'Katz', 'Catz', 'Katsar', 'Katsaros'],
    'vlachos': ['Blahos', 'Vlahos', 'Vlach', 'Black', 'Vlachos'],
    'vlahos': ['Blahos', 'Vlachos', 'Vlach', 'Black'],
    'mavromatis': ['Mavro', 'Mavros', 'Mavrommatis', 'Mavromates'],
    'mavrommatis': ['Mavro', 'Mavros', 'Mavromatis'],
    'karamanoglou': ['Karaman', 'Caraman', 'Karamanos', 'Karamanoglo'],
    'nikolaidis': ['Nicholas', 'Nichols', 'Nikolas', 'Nicolaides', 'Nickolson'],
    'christodoulou': ['Christos', 'Christy', 'Christ', 'Christodulo', 'Christodoulo'],
    'georgiou': ['George', 'Georges', 'Georgio', 'Georgiu'],
    'petrovic': ['Petrovich', 'Petrovitch', 'Petrovick', 'Peters'],
    'papagiannopoulos': ['Papas', 'Pappas', 'Papagianis', 'Gianopoulos'],
    'kouris': ['Kouri', 'Coures', 'Curis'],
    'alexopoulos': ['Alex', 'Alexis', 'Alexopulos'],
    'constantinidis': ['Constantine', 'Costas', 'Constantinides'],
}


def _generate_translit_variants(base: str) -> list[str]:
    """Generate Greek-to-Latin phonetic/orthographic & Balkan spelling variants."""
    variants: list[str] = [base]
    low = base.lower()

    rules = [
        ('ph', 'f'), ('f', 'ph'),
        ('v', 'b'), ('b', 'v'),
        ('mp', 'b'), ('b', 'mp'),
        ('nt', 'd'), ('d', 'nt'),
        ('gk', 'g'), ('gg', 'ng'), ('g', 'gk'),
        ('ch', 'h'), ('ch', 'x'), ('kh', 'ch'),
        ('ou', 'u'), ('u', 'ou'),
        ('ts', 'c'), ('tz', 'z'), ('tz', 'j'),
        ('y', 'i'), ('i', 'y'), ('ei', 'i'), ('oi', 'i'), ('ai', 'e'),
        ('ks', 'x'), ('x', 'ks'),
        ('pp', 'p'), ('p', 'pp'),
        ('ll', 'l'), ('l', 'll'),
        ('ss', 's'), ('s', 'ss'),
        ('tt', 't'), ('t', 'tt'),
        ('mm', 'm'), ('m', 'mm'),
        ('c', 'k'), ('k', 'c'),
        ('ic', 'ich'), ('ic', 'itch'), ('ich', 'ic'),
    ]
    for src, dst in rules:
        if src in low:
            cand = low.replace(src, dst)
            variants.append(cand.title())

    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for v in variants:
        k = v.lower()
        if k not in seen:
            seen.add(k)
            out.append(v)
    return out[:24]


def _generate_americanizations(norm: str) -> list[str]:
    low = norm.lower()
    out: list[str] = []
    if low in KNOWN_AMERICANIZATIONS:
        out.extend(KNOWN_AMERICANIZATIONS[low])

    # General suffix-drop Americanization heuristics
    for suf in ('opoulos', 'opoulou', 'iadis', 'idis', 'oglou', 'akis', 'akos', 'atos', 'elis', 'eas'):
        if low.endswith(suf) and len(low) > len(suf) + 2:
            stem = low[:-len(suf)]
            if len(stem) >= 3:
                out.append(stem.title())
                out.append(f'{stem}s'.title())
                out.append(f'{stem}os'.title())
            break
    if low.startswith('papa') and len(low) > 6:
        out.extend(['Papas', 'Pappas'])
    if low.endswith('ic') and len(low) > 4:
        out.extend([f'{low}h'.title(), f'{low[:-2]}itch'.title(), f'{low[:-2]}s'.title()])

    seen: set[str] = {low}
    dedup: list[str] = []
    for item in out:
        k = item.lower()
        if k not in seen:
            seen.add(k)
            dedup.append(item)
    return dedup[:12]


def cmd_greek_surname_decode(args: argparse.Namespace) -> dict:
    raw_surname = args.surname.strip()
    if not raw_surname:
        raise ValueError('--surname must not be empty.')

    latinized, was_greek_script = _greek_script_to_latin(raw_surname)
    norm = strip_accents(latinized).strip()
    low = norm.lower()

    matched_rule = None
    matched_suf = ''
    for rule in SUFFIX_PATTERNS:
        for suf in rule['suffixes']:
            if low.endswith(suf) and len(low) > len(suf) + 1:
                matched_rule = rule
                matched_suf = suf
                break
        if matched_rule:
            break

    gender_forms: dict[str, str] = {}
    stem = low[:-len(matched_suf)] if (matched_rule and matched_suf) else low

    if matched_rule:
        if matched_rule['canonical'] == '-os / -is / -as / -es':
            if matched_suf == 'os':
                gender_forms = {'masculine': f'{stem}os'.title(), 'feminine_genitive': f'{stem}ou'.title()}
            elif matched_suf == 'is':
                gender_forms = {'masculine': f'{stem}is'.title(), 'feminine_genitive': f'{stem}i'.title()}
            elif matched_suf in ('as', 'es'):
                gender_forms = {'masculine': f'{stem}{matched_suf}'.title(), 'feminine_genitive': f'{stem}{matched_suf[0]}'.title()}
        elif callable(matched_rule['gender_pair']):
            gp = matched_rule['gender_pair'](stem)
            if gp:
                gender_forms = {'masculine': gp[0].title(), 'feminine_genitive': gp[1].title()}

    # Handle case where user passed female -a / -i / -ou without matching -akis/-opoulos
    if not matched_rule and low.endswith('i') and len(low) > 3:
        gender_forms = {
            'possible_feminine_genitive_of': f'{low[:-1]}is / {low}s'.title(),
            'note': 'Female names in Greek records end in genitive -i / -a / -ou (dropping final -s or shifting -os -> -ou).',
        }

    translit_variants = _generate_translit_variants(norm)
    americanizations = _generate_americanizations(norm)

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'input_surname': raw_surname,
        'detected_greek_script': was_greek_script,
        'romanized_base': norm.title(),
        'regional_origin_analysis': {
            'matched_suffix': f'-{matched_suf}' if matched_suf else None,
            'suffix_group': matched_rule['canonical'] if matched_rule else 'Unclassified / root or truncated surname',
            'likely_regions': matched_rule['origin_regions'] if matched_rule else [
                'May be an occupational/nickname root, truncated Americanization, or non-suffixed Balkan/Mediterranean surname'
            ],
            'tradition_notes': matched_rule['tradition'] if matched_rule else (
                'Check both Greek/Balkan dictionary roots and US census/naturalization truncation.'
            ),
        },
        'grammatical_declension': {
            'gender_forms': gender_forms,
            'explanation': (
                'Greek surnames inflect by gender & grammatical case. Women traditionally took their father\'s '
                '(then husband\'s) surname in the feminine genitive: Papadopoulos -> Papadopoulou, '
                'Nikolaidis -> Nikolaidou, Kazantzakis -> Kazantzaki, Vlahos -> Vlahou.'
            ),
        },
        'transliteration_variants': translit_variants,
        'americanization_and_shortenings': americanizations,
        'greek_patronymic_middle_name_rule': {
            'example': 'Georgios Dimitriou Papadopoulos (or Maria Dimitriou Papadopoulou)',
            'rule': (
                'The middle token ("Dimitriou") is NOT a Western middle name — it is the father\'s given name '
                'in the Greek genitive case ("son/daughter of Dimitrios"). In US records, immigrants often converted '
                'this patronymic into a middle initial ("George D. Pappas") or even adopted it as a surname.'
            ),
        },
    }


# =============================================================================
# Subcommand 6: balkan-route (Comprehensive Archival & Border-Shift Router)
# =============================================================================
BALKAN_ROUTES: dict[str, dict] = {
    'greece': {
        'region_name': 'Greece (Kingdom / Hellenic Republic — Old Greece, Peloponnese, Attica, Ionian, Cyclades, Crete, Macedonia, Epirus, Thrace, Aegean)',
        'sovereignty_and_borders': [
            '1830/1832: Independent Kingdom of Greece (Peloponnese, Sterea Ellada, Cyclades, Euboea).',
            '1864: Ionian Islands (Corfu, Cephalonia, Zakynthos, Lefkada) ceded by Britain.',
            '1881: Thessaly & Arta ceded by Ottoman Empire.',
            '1912-1913 (Balkan Wars): Macedonia, Epirus, Crete, Eastern Aegean (Lesbos, Chios, Samos) join Greece.',
            '1919-1923: Western Thrace joins Greece; 1923 Treaty of Lausanne Population Exchange.',
            '1947: Dodecanese Islands (Rhodes, Kos, Karpathos, Kalymnos, Symi) ceded by Italy.',
        ],
        'calendar_trap': 'Greece adopted civil Gregorian on 16 Feb 1923 (Jul) -> 1 Mar 1923 (Greg). Expect 12-13 day shift on pre-1923 records!',
        'primary_record_classes': [
            'Mitroo Arrenon (Male Registers, 1833+): Birth year, father\'s name, village/demos. CRITICAL even for tracing women via their brothers!',
            'Dimotologio (Municipal Family Rolls, 1920s+ / earlier Demotikoi Katalogoi): Groups parents, children, marriage dates, transfers & military IDs.',
            'Orthodox Metropolis Marriage Licenses (Adeia Gamou) & Parish Registers (Baptism/Marriage/Death): Name parents, godparents (koumbaroi) & home parish.',
            'GAK (General State Archives, Athens & regional branches): 1923 Asia Minor Refugee Compensation Dossiers, Ionian Venetian/British registers, notary deeds.',
            'Mandatory Civil Registration (Lixiarcheia): Began gradually (1856/1925); complete modern Lixiarcheio system nationwide from ~1925-1931.',
        ],
        'us_manifest_traps': [
            'Pre-1912 immigrants from Macedonia, Epirus, Thrace, Crete, or Eastern Aegean were Ottoman subjects and routinely appear on US manifests & censuses as "Turkey" or "Turkey in Europe"!',
            'Dodecanese immigrants (1912-1947) were Italian subjects and may appear as "Italy" or "Dodecanese" or "Rhodes".',
            'Ionian Islanders pre-1864 were under British protectorate ("Ionian Islands").',
        ],
        'portal_status': [
            {'portal': 'Greek GAK Arxeiomnimon (arxeiomnimon.gak.gr)', 'status': 'DOCUMENTED (interactive portal / session-based)'},
            {'portal': 'Greek Ancestry (greekancestry.net)', 'status': 'DOCUMENTED (commercial paywall / login)'},
            {'portal': 'FamilySearch Greece collections', 'status': 'DOCUMENTED (login required; many municipal images restricted)'},
            {'portal': 'MyHeritage Greek records', 'status': 'DOCUMENTED (commercial paywall)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'asia-minor-pontus': {
        'region_name': 'Asia Minor, Smyrna/Ionia, Cappadocia, Pontus & Eastern Thrace (Ottoman -> 1923 Exchange)',
        'sovereignty_and_borders': [
            'Ottoman Empire until 1922/1923 (Greek administration in Smyrna zone 1919-1922; Pontic communities around Trebizond, Samsun, Giresun, Kars/Caucasus).',
            '1923 Treaty of Lausanne: Mandatory Greek-Turkish Population Exchange (~1.2-1.5M Ottoman Orthodox Christians resettled to Macedonia, Thrace, Athens/Piraeus, Peloponnese; ~400k Muslims moved to Turkey).',
        ],
        'calendar_trap': 'Ottoman Rumi fiscal years (Greg - 584) + Julian Orthodox dates until 1917/1923.',
        'primary_record_classes': [
            '1923 Refugee Compensation Dossiers (GAK Athens — Epitropi Apokatastaseos Prosfygon / EAP & Exchangeable Property claims): List exact Anatolian/Pontic village, abandoned houses/land & family heads!',
            'Centre for Asia Minor Studies (KMS, Athens): Oral history testimonies & village monographs for 1,300+ Anatolian settlements.',
            'Ottoman Nufus & Tahrir Defters (Turkish BOA / Devlet Arsivleri): Pre-1923 Ottoman population registers.',
            'Ecumenical Patriarchate / Smyrna & Pontic Metropolis surviving codices (many transferred to Athens/Thessaloniki or lost in Sept 1922 Great Fire of Smyrna).',
            'New settlement Dimotologio & Mitroo Arrenon in Macedonia/Thrace/Attica (annotated "prosfyx ek..." = refugee from...).',
        ],
        'us_manifest_traps': [
            'Anatolian & Pontic Greeks arriving in the US (1890-1922) appear as "Turkey" or "Turkey in Asia", often with Greek/Turkish dual village names (e.g. Smyrna/Izmir, Trebizond/Trabzon, Caesarea/Kayseri, Ayvalik/Kydonies).',
            'Check Russian Black Sea / Caucasus transit (Batumi, Novorossiysk, Odessa) for Pontic Greeks!',
        ],
        'portal_status': [
            {'portal': 'GAK Athens / EAP Refugee Files', 'status': 'DOCUMENTED (offline / GAK interactive catalog)'},
            {'portal': 'Centre for Asia Minor Studies (kms.org.gr)', 'status': 'DOCUMENTED (archival catalog / inquiry)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'cyprus': {
        'region_name': 'Cyprus (Ottoman pre-1878 -> British Rule 1878-1960 -> Republic of Cyprus)',
        'sovereignty_and_borders': [
            'Ottoman Empire (1571-1878); British administration from July 1878 (annexed 1914, Crown Colony 1925); Independence 1960.',
        ],
        'calendar_trap': 'British civil records Gregorian from 1878; Church of Cyprus used Julian until 1924 (Pascha remains Julian).',
        'primary_record_classes': [
            'British Colonial Civil Registration (1878-1960): Births/deaths/marriages, Cyprus Blue Books & Cyprus Gazette.',
            'UK National Archives (TNA CO 67, CO 69, Passports & Colonial Secretary files): Vital for Cypriot migration to UK/Australia/US.',
            'Greek Orthodox Metropolis & Parish Registers (Nicosia, Kition, Kyrenia, Paphos) + Evkaf / Ottoman Sharia & Tahrir Defters for Turkish Cypriots.',
            'Cypriot surname convention: -ou patronymic genitive used by BOTH men and women (e.g. Christodoulou, Georgiou, Michaelidou)!',
        ],
        'us_manifest_traps': [
            'Post-1878 Cypriots often traveled on British passports ("British subject" / "Cyprus"); pre-1878 listed as Ottoman/Turkey.',
        ],
        'portal_status': [
            {'portal': 'Cyprus State Archive / District Civil Registries', 'status': 'DOCUMENTED (in-person / official request)'},
            {'portal': 'UK TNA Discovery (CO 67 / Cyprus Gazette)', 'status': 'DOCUMENTED (catalog / UK archives)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'malta': {
        'region_name': 'Malta & Gozo (Knights of St. John 1530-1798 -> British Crown Colony 1800-1964 -> Republic)',
        'sovereignty_and_borders': [
            'Order of St. John (1530-1798), brief French occupation (1798-1800), British Protectorate/Colony (1800-1964).',
            'Adopted Gregorian calendar immediately in 1582 (Roman Catholic)!',
        ],
        'calendar_trap': 'No 20th-c. Julian trap! Malta adopted Gregorian in 1582. Watch Latin/Italian/Maltese given-name shifts (Guzeppi/Giuseppe/Joseph, Karmnu/Carmelo).',
        'primary_record_classes': [
            'Archdiocese of Malta & Diocese of Gozo Catholic Parish Registers (1539+!): Baptisms, Marriages, Confirmations, Burials & Status Animarum in Latin/Italian.',
            'Public Registry Malta (Insinwa — Civil Registration from 1863): Births, marriages & deaths.',
            'Notarial Archives Valletta (15th c.+): Marriage contracts (doti), wills, ship/ransom deeds.',
            'National Archives of Malta (Rabat): Decennial Censuses (1842-1948) & Passport Applications (1815-1939 — goldmine for migration to UK, Australia, Tunisia, Egypt, US, Canada!).',
        ],
        'us_manifest_traps': [
            'Maltese emigrants frequently traveled via UK/Egypt/Tunisia/Algeria on British passports and appear under British/Mediterranean categories; check Australian & Detroit/San Francisco Maltese colonies.',
        ],
        'portal_status': [
            {'portal': 'Archdiocese of Malta Archives / FamilySearch Malta', 'status': 'DOCUMENTED (login / restricted affiliate viewing)'},
            {'portal': 'National Archives of Malta (Rabat) / Notarial Archives', 'status': 'DOCUMENTED (onsite / request)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'croatia-dalmatia': {
        'region_name': 'Croatia, Slavonia, Dalmatia, Istria & Slovenia (Venetian / Habsburg / Hungarian Split)',
        'sovereignty_and_borders': [
            'HISTORICAL SPLIT: Croatia-Slavonia & Medimurje/Baranja = Kingdom of Hungary (within Habsburg Empire); Dalmatia & Istria = Venice (to 1797) then Austrian Empire (1815-1918); Military Frontier (Vojna Krajina) under Vienna until 1881.',
            '1918: Kingdom of Serbs, Croats & Slovenes / Yugoslavia; 1991+: Croatia & Slovenia.',
        ],
        'calendar_trap': 'Catholic Dalmatia/Croatia/Slovenia adopted Gregorian in 1582-1587! However, Serbian Orthodox parishes in Krajina/Slavonia/Dalmatia kept Julian dates.',
        'primary_record_classes': [
            'Stanje Dusa (Status Animarum — Parish Household Books): Multi-generation family groupings listing parents, children, birth/marriage/death dates & migrations!',
            'Croatian State Archives (HDA Zagreb) & regional archives (Split, Zadar, Dubrovnik, Rijeka, Osijek): Matice (parish registers), Cadastre & Military Frontier rolls.',
            'Civil Registration: 1895 in Hungarian-ruled Medimurje/Baranja; 1946 nationwide across Yugoslavia.',
            'Matricula Online: Covers select Slovenian & Habsburg borderland Catholic dioceses.',
        ],
        'us_manifest_traps': [
            'Pre-1918 emigrants appear on US manifests as "Austria" (if Dalmatia/Istria/Carniola) or "Hungary" (if Croatia-Slavonia), NOT "Croatia" or "Yugoslavia"!',
            'Watch Italian vs Croatian place names along the Adriatic (Spalato=Split, Zara=Zadar, Ragusa=Dubrovnik, Fiume=Rijeka, Pola=Pula).',
        ],
        'portal_status': [
            {'portal': 'FamilySearch Croatia / Slovenia Church Books', 'status': 'DOCUMENTED (login / restricted images)'},
            {'portal': 'ARHiNET (Croatian State Archives)', 'status': 'DOCUMENTED (interactive HTML portal)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'serbia-montenegro': {
        'region_name': 'Serbia, Montenegro & Bosnia-Herzegovina',
        'sovereignty_and_borders': [
            'Ottoman Empire (gradual Serbian autonomy 1815-1878, full independence 1878; Montenegro autonomous/independent 1878; Bosnia-Herzegovina occupied/annexed by Austria-Hungary 1878-1918).',
            'Vojvodina (Backa, Banat, Srem) was part of Kingdom of Hungary until 1918 (Hungarian civil registration 1 Oct 1895+!).',
        ],
        'calendar_trap': 'Serbia & Montenegro switched civil Julian -> Gregorian on 14 Jan -> 28 Jan 1919. Serbian Orthodox Church remains Julian!',
        'primary_record_classes': [
            'Serbian Orthodox Maticne Knjige (Church Vital Registers, 1837+ mandated in Principality of Serbia; earlier in Vojvodina).',
            'State Archives of Serbia / Archives of Vojvodina / Historical Archives of Belgrade & Kotor (Montenegro): 1863 Serbian Census (popis), military rolls & Venetian/Austrian Cattaro records.',
            'Ottoman Tahrir Defters & 19th-c. Nufus registers (for Kosovo, Sandzak, Southern Serbia & Bosnia); Austro-Hungarian Bosnia censuses (1879, 1885, 1895, 1910).',
            'Universal state civil registration in Yugoslavia began 1946 (1895 in Vojvodina).',
        ],
        'us_manifest_traps': [
            'Vojvodina & Bosnian Serbs/Croats arriving pre-1918 are listed as "Hungary" or "Austria"!',
            'Check Cyrillic vs Latin spelling shifts (Djordjevic/Dordevic, Petrović/Petrovich, Božović/Bozovich).',
        ],
        'portal_status': [
            {'portal': 'Archives of Serbia / Vojvodina / Montenegro', 'status': 'DOCUMENTED (onsite / portal)'},
            {'portal': 'FamilySearch Serbia & Vojvodina / Bosnia indexes', 'status': 'DOCUMENTED (login required)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'romania': {
        'region_name': 'Romania & Moldova (Wallachia/Moldavia vs Transylvania/Banat vs Bukovina vs Bessarabia)',
        'sovereignty_and_borders': [
            'CRITICAL FOUR-WAY SPLIT: (1) Wallachia & Moldavia (Old Kingdom, united 1859 -> civil code 1865); (2) Transylvania, Banat, Crisana, Maramures (Kingdom of Hungary until 1918 -> Hungarian civil start 1 Oct 1895); (3) Bukovina (Austrian Empire 1775-1918 -> parish + Hausnummer); (4) Bessarabia / Moldova (Russian Empire 1812-1917 -> Russian Cyrillic Orthodox metricheskie knigi).',
        ],
        'calendar_trap': 'Old Kingdom switched 31 Mar -> 14 Apr 1919; Bessarabia 1918; Transylvania/Bukovina already Gregorian (though Orthodox churches used Julian until 1919/1924).',
        'primary_record_classes': [
            'Arhivele Nationale ale Romaniei (ANR) & County Services (DJAN): Stare Civila (from 1865 in Old Kingdom; 1895 in Transylvania; subject to 100-year privacy closure).',
            'Transylvania Parish Registers: Hungarian Reformed, Lutheran (Transylvanian Saxons), Roman Catholic, Greek Catholic & Orthodox — search under Hungarian, German AND Romanian village names!',
            'Bessarabia (Chisinau / ANRM): Russian Cyrillic Orthodox metricheskie knigi & Revizskie Skazki (tax censuses).',
        ],
        'us_manifest_traps': [
            'Pre-1918 Transylvanian Romanians & Saxons appear on US manifests as "Hungary", Bukovinians as "Austria", and Bessarabians as "Russia"!',
        ],
        'portal_status': [
            {'portal': 'Arhivele Nationale ale Romaniei (arhivelenationale.ro)', 'status': 'DOCUMENTED (portal / county archive requests)'},
            {'portal': 'FamilySearch Romania / Hungaricana (for Transylvania)', 'status': 'DOCUMENTED (login / interactive portal)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'bulgaria': {
        'region_name': 'Bulgaria (Principality 1878 -> Kingdom 1908 -> Republic)',
        'sovereignty_and_borders': [
            'Ottoman Empire until 1878 (Eastern Rumelia joined 1885; Pirin Macedonia & Western Thrace regions shifted 1912-1919).',
        ],
        'calendar_trap': 'Civil Gregorian adopted 31 Mar -> 14 Apr 1916; Bulgarian Orthodox Church fixed feasts stayed Julian until Dec 1968, Pascha remains Julian.',
        'primary_record_classes': [
            'ESGRAON / Municipal Civil Registers (Grazhdanski Registri): Mandated 1893 (urban/wider 1900+), held at local obshtina municipalities (subject to privacy closures).',
            'Bulgarian Orthodox Parish Registers (Tsurkovni Registri) & State Archives Agency (DA Bulgaria): 1880s+ church registers; Ottoman Nufus & Tahrir Defters (Sofia National Library Oriental Dept!).',
            'SURNAME SHIFT WARNING: Under traditional Bulgarian naming, surnames were often the grandfather\'s or father\'s given name + -ov/-ev (e.g. Ivan Petrov -> son Stoyan Ivanov)!',
        ],
        'us_manifest_traps': [
            'Many pre-1912 Macedonian-Bulgarian immigrants listed "Turkey" or "Macedonia" on US manifests before 1913.',
        ],
        'portal_status': [
            {'portal': 'State Archives Agency Bulgaria (archives.government.bg)', 'status': 'DOCUMENTED (interactive / onsite)'},
            {'portal': 'ESGRAON Municipal Civil Offices', 'status': 'DOCUMENTED (in-person / official legal request)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
    'albania': {
        'region_name': 'Albania (Ottoman Empire to 1912 -> Principality/Republic/Kingdom -> Post-1944)',
        'sovereignty_and_borders': [
            'Ottoman Vilayets (Shkodra, Janina, Kosovo, Monastir) until independence declared Nov 1912.',
            '1914/1920s borders established; Italian occupation 1939-1943; Communist era 1944-1991.',
        ],
        'calendar_trap': 'Ottoman Rumi/Hijri + Orthodox Julian until independence/1912-1920s transition to civil Gregorian.',
        'primary_record_classes': [
            'Gjendja Civile (Civil Status Registries, 1923/1930 National Family Registers — Regjistrat Themeltare te Gjendjes Civile): Lists entire multi-generation household with birthdates & parentage!',
            'General Directorate of Archives (AQSH, Tirana): Ottoman registers, pre-1945 Orthodox (Korca, Berat, Gjirokaster), Catholic (Shkodra) & Muslim community records.',
            'Arberesh (Italo-Albanian) diaspora warning: 15th-18th c. Albanian migrants to Southern Italy/Sicily are in Italian State Archives & Catholic/Byzantine-rite parishes!',
        ],
        'us_manifest_traps': [
            'Pre-1912 Albanians appear on US manifests as "Turkey" or "Greece" (especially southern Epirus/Korca/Gjirokaster Orthodox immigrants!).',
        ],
        'portal_status': [
            {'portal': 'General Directorate of Archives Albania (arkiva.gov.al)', 'status': 'DOCUMENTED (portal / request)'},
            {'portal': 'Gjendja Civile Municipal Offices', 'status': 'DOCUMENTED (official family certificate request)'},
            {'portal': 'Wikidata / Europeana / Internet Archive', 'status': 'VERIFIED (live HTTP 200 via this CLI)'},
        ],
    },
}


def cmd_balkan_route(args: argparse.Namespace) -> dict:
    region_key = args.region
    route = dict(BALKAN_ROUTES[region_key])
    year_guidance = None
    if args.year is not None:
        yr = args.year
        notes = []
        if region_key == 'greece':
            if yr < 1833:
                notes.append('Pre-1833: Pre-state or War of Independence era; seek Venetian (Ionian/Aegean) or Ottoman defter/church codices.')
            elif yr < 1912:
                notes.append('1833-1912: Check whether village was already Kingdom of Greece (Mitroo Arrenon exists!) OR still Ottoman (Macedonia/Epirus/Crete/Aegean -> Ottoman nufus & Greek Metropolis registers!).')
            elif yr <= 1923:
                notes.append('1912-1923: Balkan Wars, WWI, Asia Minor Catastrophe & Julian-to-Gregorian shift (1923-03-01). Check both Mitroo Arrenon and 1923 EAP Refugee Dossiers!')
            else:
                notes.append('Post-1923: Check Dimotologio, Lixiarcheio civil offices (1925+), and Mitroo Arrenon.')
        elif region_key == 'asia-minor-pontus':
            if yr <= 1923:
                notes.append(f'Year {yr}: Ottoman-era record; check Metropolis registers, Ottoman nufus/salnames, and 1923 post-exchange EAP refugee claims in GAK Athens.')
            else:
                notes.append(f'Year {yr}: Post-1923 Exchange; trace family in their Greek resettlement Dimotologio / Refugee Compensation Dossiers.')
        elif region_key == 'malta':
            if yr >= 1863:
                notes.append(f'Year {yr}: Both Malta Public Registry civil acts (1863+) AND Catholic parish books (1539+) + 1842-1948 censuses apply!')
            elif yr >= 1539:
                notes.append(f'Year {yr}: Pre-civil Malta; rely on Archdiocese of Malta / Gozo Catholic parish books (1539+) and Notarial Archives Valletta.')
        elif region_key == 'romania':
            if yr < 1865:
                notes.append(f'Year {yr}: Pre-1865 Old Kingdom civil code; use parish registers (Wallachia/Moldavia), Habsburg/Hungarian parishes (Transylvania), or Russian Cyrillic metrical books (Bessarabia).')
            elif yr < 1895:
                notes.append(f'Year {yr}: Old Kingdom has civil registration (1865+); Transylvania still parish-only until 1 Oct 1895.')
            else:
                notes.append(f'Year {yr}: Civil registration active in both Old Kingdom (1865+) and Transylvania (1895+); subject to ~100-year privacy closure.')
        else:
            notes.append(f'Target year {yr}: Cross-check sovereignty timeline & Julian/Gregorian transition for {region_key} above.')
        year_guidance = {'target_year': yr, 'notes': notes}

    return {
        'status': 'DETERMINISTIC_VERIFIED',
        'region': region_key,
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
        description='Greek, Balkan & Central/Eastern Mediterranean Genealogy CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. wikidata-balkans
    p_wd = sub.add_parser(
        'wikidata-balkans',
        help='Resolve Greek, Balkan, Cypriot & Maltese villages/figures via Wikidata Action API',
    )
    p_wd.add_argument('--query', required=True, help='Place or person name, e.g. "Sparta", "Smyrna", "Valletta"')
    p_wd.add_argument('--kind', default='any', choices=['any', 'place', 'person'], help='Filter entity kind (default any)')
    p_wd.add_argument(
        '--country',
        default='any',
        choices=['any', 'greece', 'cyprus', 'malta', 'croatia', 'serbia', 'romania', 'bulgaria', 'albania', 'bosnia', 'turkey'],
        help='Optional country filter (default any)',
    )
    p_wd.add_argument('--language', default='en', help='Primary Wikidata search language (default en)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15, default 5)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. europeana-mediterranean
    p_eu = sub.add_parser(
        'europeana-mediterranean',
        help='Search Europeana v2 digitized collections scoped to Greece, Balkans, Cyprus & Malta',
    )
    p_eu.add_argument('--query', required=True, help='Search terms, e.g. "Peloponnese", "Valletta", "Transylvania"')
    p_eu.add_argument(
        '--country',
        default='all',
        choices=['all', 'greece', 'cyprus', 'malta', 'croatia', 'serbia', 'romania', 'bulgaria', 'albania', 'bosnia'],
        help='Country scope (default all)',
    )
    p_eu.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'], help='Europeana TYPE filter (default ALL)')
    p_eu.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_eu.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. ia-balkans
    p_ia = sub.add_parser(
        'ia-balkans',
        help='Search Internet Archive for Greek-American/Balkan directories, Ottoman gazetteers & refugee lists',
    )
    p_ia.add_argument('--query', required=True, help='Search query, e.g. "Greek directory", "Smyrna", "Malta"')
    p_ia.add_argument(
        '--scope',
        default='all',
        choices=['all', 'greek-diaspora', 'ottoman-gazetteers', 'asia-minor-refugees', 'cyprus-malta', 'balkans'],
        help='Domain scope filter (default all)',
    )
    p_ia.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_ia.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. balkan-julian-convert
    p_jul = sub.add_parser(
        'balkan-julian-convert',
        help='Exact Julian <-> Gregorian JDN converter with Balkan/Greek country adoption rules',
    )
    p_jul.add_argument('--date', required=True, help='Date in YYYY-MM-DD format')
    p_jul.add_argument('--from', dest='from_cal', required=True, choices=['julian', 'gregorian'], help='Input calendar system')
    p_jul.add_argument(
        '--country',
        default='greece',
        choices=['greece', 'serbia', 'romania', 'bulgaria', 'russia', 'montenegro', 'cyprus'],
        help='Country adoption rule context (default greece)',
    )
    p_jul.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. greek-surname-decode
    p_sur = sub.add_parser(
        'greek-surname-decode',
        help='Analyze Greek & Balkan surname suffixes, gender declensions, transliterations & Americanizations',
    )
    p_sur.add_argument('--surname', required=True, help='Surname in Latin or Greek script (e.g. "Papadopoulos", "Karamanoglou", "Nikolaidis", "Petrovic")')
    p_sur.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 6. balkan-route
    p_rt = sub.add_parser(
        'balkan-route',
        help='Archival playbook router for Greece, Asia Minor, Cyprus, Malta & the Balkans',
    )
    p_rt.add_argument(
        '--region',
        required=True,
        choices=[
            'greece', 'asia-minor-pontus', 'cyprus', 'malta',
            'croatia-dalmatia', 'serbia-montenegro', 'romania', 'bulgaria', 'albania',
        ],
        help='Target region',
    )
    p_rt.add_argument('--year', type=int, default=None, help='Optional event year for border/calendar/civil-start guidance')
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'wikidata-balkans':
            data = cmd_wikidata_balkans(args)
        elif args.command == 'europeana-mediterranean':
            data = cmd_europeana_mediterranean(args)
        elif args.command == 'ia-balkans':
            data = cmd_ia_balkans(args)
        elif args.command == 'balkan-julian-convert':
            data = cmd_balkan_julian_convert(args)
        elif args.command == 'greek-surname-decode':
            data = cmd_greek_surname_decode(args)
        elif args.command == 'balkan-route':
            data = cmd_balkan_route(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
