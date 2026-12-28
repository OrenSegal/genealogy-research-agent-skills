#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Ashkenazi, Pale of Settlement, Galicia & Litvak Jewish Genealogy.

Live HTTP 200 API subcommands:
  doew-vienna     Search Austria's DÖW Victims Database JSON API (Vienna, Galicia, Bukovina, Bohemia)
  holocaust-cz    Search Czech/Bohemian/Moravian/Terezín Holocaust.cz Victims Database
  kramerius-cz    Search Czech National Library Kramerius 5 public directories & full-text OCR
  shtetl-exonyms  Resolve shtetl names across 12 languages (yi, he, pl, ru, uk, be, lt, de, hu, ro, cs, sk) + coords via Wikidata
  ia-yizkor-pale  Search Internet Archive for Yizkor books, Pale directories (Vsya Rossiya) & Landsmanshaftn

Deterministic offline engines:
  kinnui-and-dm          65+ Ashkenazi Shem HaKodesh <-> Kinnui <-> Slavic/English mapper + 6-digit Daitch-Mokotoff Soundex + Deceased-Grandparent Naming Rule analyzer
  route-ashkenazi-region 7-region archive, surname-law, Revision List, 1897 Census, survival-paradox & anti-myth router

Uses cross-process fcntl 1 req/s rate limiting (/tmp/ashkenazi_pale_ratelimit.lock) on all HTTP calls.
"""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import http.cookiejar
import json
import os
import re
import sys
import time
import unicodedata
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/ashkenazi_pale_ratelimit.lock'
MIN_INTERVAL = 1.0  # strict 1 req/s ceiling across concurrent processes
USER_AGENT = (
    'Mozilla/5.0 (compatible; AshkenaziPaleGenealogyCLI/1.0; '
    '+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

DOEW_PERSONENSUCHE_URL = 'https://www.doew.at/personensuche'
DOEW_AJAX_URL = 'https://www.doew.at/ajaxsearch'
HOLOCAUST_CZ_SEARCH_URL = 'https://www.holocaust.cz/en/database-of-victims/'
KRAMERIUS5_SEARCH_URL = 'https://kramerius5.nkp.cz/search/api/v5.0/search'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
ARCHIVE_SEARCH_URL = 'https://archive.org/advancedsearch.php'

SHTETL_WIKIDATA_LANGS = 'en|yi|he|pl|ru|uk|be|lt|de|hu|ro|cs|sk'
SHTETL_TARGET_LANGS = ['yi', 'he', 'pl', 'ru', 'uk', 'be', 'lt', 'de', 'hu', 'ro', 'cs', 'sk']


class RateLimitError(Exception):
    """Raised when an upstream endpoint returns HTTP 429 after retries."""


def acquire_rate_limit_slot() -> None:
    """Enforce strict cross-process 1 req/s ceiling via fcntl flock."""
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


def rate_limited_open(
    url: str,
    opener: urllib_request.OpenerDirector | None = None,
    timeout: int = 25,
    retries: int = 3,
    accept: str = 'application/json, text/html, */*',
) -> str:
    """Polite fcntl-locked HTTP GET with exponential backoff on 429/5xx and anti-bot guard."""
    for attempt in range(retries):
        acquire_rate_limit_slot()
        req = urllib_request.Request(
            url,
            headers={
                'User-Agent': USER_AGENT,
                'Accept': accept,
                'Accept-Language': 'en-US,en;q=0.9,de;q=0.8,pl;q=0.8,cs;q=0.7',
            },
        )
        try:
            if opener is not None:
                resp_ctx = opener.open(req, timeout=timeout)
            else:
                resp_ctx = urllib_request.urlopen(req, timeout=timeout)
            with resp_ctx as resp:
                body = resp.read().decode('utf-8', errors='replace')
                if (
                    'Making sure you&#39;re not a bot!' in body
                    or '_Incapsula_Resource' in body
                    or 'cf-challenge-running' in body
                ):
                    raise RuntimeError(
                        f'Upstream anti-bot gate encountered at {url}; inspect interactively in browser without bypassing.'
                    )
                return body
        except urllib_error.HTTPError as e:
            if e.code == 429:
                wait_s = 2 ** attempt
                print(f'Rate limited (429) on {url}, retrying in {wait_s}s...', file=sys.stderr)
                if attempt == retries - 1:
                    raise RateLimitError(f'HTTP 429 from {url} (limit {1/MIN_INTERVAL} req/s)') from e
                time.sleep(wait_s)
                continue
            if e.code >= 500:
                wait_s = 2 ** attempt
                print(f'Server error {e.code} on {url}, retrying in {wait_s}s...', file=sys.stderr)
                if attempt == retries - 1:
                    raise RuntimeError(f'HTTP {e.code} from {url} after {retries} retries') from e
                time.sleep(wait_s)
                continue
            body_err = ''
            try:
                body_err = e.read().decode('utf-8', errors='replace')[:400]
            except OSError:
                body_err = str(e.reason)
            raise RuntimeError(f'HTTP {e.code} from {url}: {body_err}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {e}') from e
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Failed to fetch {url} after {retries} retries')


def strip_tags(s: str) -> str:
    s = re.sub(r'<br\s*/?>', ' | ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


def normalize_ascii(text: str) -> str:
    text = text.replace('Ł', 'L').replace('ł', 'l').replace('ß', 'ss')
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


# =============================================================================
# 1. LIVE: Austria DÖW Opferdatenbank (doew-vienna)
# =============================================================================
def cmd_doew_vienna(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 100))
    cj = http.cookiejar.CookieJar()
    opener = urllib_request.build_opener(urllib_request.HTTPCookieProcessor(cj))

    init_params = {
        'lastname': args.lastname or '',
        'firstname': args.firstname or '',
        'birthplace': args.birthplace or '',
        'residence': args.residence or '',
        'shoah': 'on',
        'gestapo': 'on',
        'politisch': 'on',
        'spiegelgrund': 'on',
        'suchen': 'Suchen',
        'lang': 'de',
    }
    if args.phonetic:
        init_params['phonetisch'] = 'on'

    rate_limited_open(
        DOEW_PERSONENSUCHE_URL + '?' + urllib_parse.urlencode(init_params),
        opener=opener,
        accept='text/html',
    )

    ajax_params = {
        'lastname': args.lastname or '',
        'firstname': args.firstname or '',
        'birthplace': args.birthplace or '',
        'residence': args.residence or '',
        'shoah': '1',
        'gestapo': '1',
        'politisch': '1',
        'spiegelgrund': '1',
        'iDisplayStart': '0',
        'iDisplayLength': str(limit),
        'sEcho': '1',
    }
    if args.phonetic:
        ajax_params['phonetisch'] = '1'

    ajax_url = DOEW_AJAX_URL + '?' + urllib_parse.urlencode(ajax_params)
    data = json.loads(rate_limited_open(ajax_url, opener=opener, accept='application/json'))
    records = []
    for row in data.get('aaData') or []:
        if not isinstance(row, list) or len(row) < 6:
            continue
        records.append({
            'first_name': strip_tags(str(row[0] or '')),
            'last_name': strip_tags(str(row[1] or '')),
            'birth_date': strip_tags(str(row[2] or '')),
            'birth_place': strip_tags(str(row[3] or '')),
            'last_residence': strip_tags(str(row[4] or '')).strip(' |'),
            'doew_id': str(row[5] or ''),
            'detail_url': f'https://www.doew.at/result?id={row[5]}&cat=1' if row[5] else '',
        })

    return {
        'source': 'DÖW — Dokumentationsarchiv des österreichischen Widerstandes (Opferdatenbank)',
        'status': 'VERIFIED_HTTP_200',
        'coverage_note': 'Covers Austrian, Viennese, Galician, Bukovinan, and Bohemian/Moravian Jewish victims deported from Vienna/Austria.',
        'query': {
            k: v
            for k, v in ajax_params.items()
            if k in ('lastname', 'firstname', 'birthplace', 'residence', 'phonetisch') and v
        },
        'total_records': data.get('iTotalDisplayRecords', len(records)),
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 2. LIVE: Holocaust.cz Victims Database (holocaust-cz)
# =============================================================================
def _fetch_holocaust_cz_detail(url: str, name: str) -> dict:
    raw = rate_limited_open(url, accept='text/html')
    idx = raw.find(name)
    idx2 = raw.find(name, idx + len(name)) if idx != -1 else -1
    chunk = raw[idx2: idx2 + 3500] if idx2 != -1 else raw[len(raw) // 3: len(raw) // 3 + 3500]
    chunk = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', chunk, flags=re.S | re.I)
    lines = [
        html_lib.unescape(line).strip()
        for line in re.sub(r'<[^>]+>', '\n', chunk).splitlines()
        if line.strip()
    ]

    info: dict = {'url': url, 'transports': []}
    for line in lines[:30]:
        if line.lower().startswith('related documents') or line == 'Print':
            break
        if line.startswith('Born '):
            info['birth_date'] = line.replace('Born ', '', 1).strip()
        elif line.startswith('Last residence before deportation:'):
            info['last_residence'] = line.split(':', 1)[1].strip()
        elif line.startswith('Address/place of registration'):
            info['protectorate_address'] = line.split(':', 1)[1].strip()
        elif line.startswith('Transport '):
            info['transports'].append(line.replace('\xa0', ' '))
        elif line in ('Murdered', 'Survived', 'Perished'):
            info['fate'] = line
    return info


def cmd_holocaust_cz(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 50))
    fetch_details = max(0, min(args.fetch_details, 10))
    params = {
        'searchSurname': args.surname or '',
        'searchFirstname': args.firstname or '',
        'searchPlaceBirth': args.birthplace or '',
        'searchPlaceLast': args.residence or '',
        'searchSubmit': 'Search',
    }
    url = HOLOCAUST_CZ_SEARCH_URL + '?' + urllib_parse.urlencode(params)
    page = rate_limited_open(url, accept='text/html')

    seen: set[str] = set()
    hits: list[dict] = []
    needle = (args.surname or args.firstname or '').strip().lower()
    for m in re.finditer(
        r'href="(https://www\.holocaust\.cz/en/database-of-victims/victim/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S | re.I,
    ):
        vurl = m.group(1)
        label = strip_tags(m.group(2))
        if not label or label.lower() in ('more', 'more…', 'detail'):
            continue
        if vurl in seen:
            continue
        if needle and needle not in label.lower() and needle not in vurl.lower():
            continue
        seen.add(vurl)
        hits.append({'name': label, 'detail_url': vurl})
        if len(hits) >= limit:
            break

    for h in hits[:fetch_details]:
        try:
            h['details'] = _fetch_holocaust_cz_detail(h['detail_url'], h['name'])
        except Exception as exc:
            h['details_error'] = str(exc)

    return {
        'source': 'Holocaust.cz — Institut Terezínské iniciativy (Bohemia, Moravia & Terezín Victims Database)',
        'status': 'VERIFIED_HTTP_200',
        'query': {k: v for k, v in params.items() if k != 'searchSubmit' and v},
        'search_url': url,
        'returned': len(hits),
        'records': hits,
    }


# =============================================================================
# 3. LIVE: Czech National Library Kramerius 5 OCR (kramerius-cz)
# =============================================================================
def _escape_solr_phrase(text: str) -> str:
    return text.replace('\\', '\\\\').replace('"', '\\"')


def cmd_kramerius_cz(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 30))
    phrase = _escape_solr_phrase(args.query.strip())

    if args.mode == 'ocr':
        q_parts = ['dostupnost:public', 'fedora.model:page', f'text_ocr:"{phrase}"']
        if args.title_filter:
            tf = _escape_solr_phrase(args.title_filter.strip())
            q_parts.append(f'root_title:"{tf}"')
        solr_q = ' AND '.join(q_parts)
        params = {
            'q': solr_q,
            'wt': 'json',
            'rows': limit,
            'fl': 'PID,dc.title,rok,datum_str,fedora.model,dostupnost,root_title,root_pid',
            'hl': 'true',
            'hl.fl': 'text_ocr',
            'hl.snippets': 3,
        }
    else:
        q_parts = ['dostupnost:public', '(fedora.model:monograph OR fedora.model:periodical)', f'dc.title:"{phrase}"']
        if args.title_filter:
            tf = _escape_solr_phrase(args.title_filter.strip())
            q_parts.append(f'dc.title:"{tf}"')
        solr_q = ' AND '.join(q_parts)
        params = {
            'q': solr_q,
            'wt': 'json',
            'rows': limit,
            'fl': 'PID,dc.title,dc.creator,rok,datum_str,fedora.model,dostupnost,pages_count,keywords',
        }

    url = KRAMERIUS5_SEARCH_URL + '?' + urllib_parse.urlencode(params)
    data = json.loads(rate_limited_open(url, accept='application/json'))
    resp = data.get('response', {})
    docs = resp.get('docs', [])
    highlighting = data.get('highlighting', {})

    results: list[dict] = []
    for d in docs:
        pid = d.get('PID', '')
        uuid_bare = pid.replace('uuid:', '') if pid.startswith('uuid:') else pid
        hl_snippets = []
        if pid in highlighting:
            raw_snips = highlighting[pid].get('text_ocr', [])
            hl_snippets = [re.sub(r'\s+', ' ', strip_tags(s)).strip() for s in raw_snips]
        entry = {
            'pid': pid,
            'model': d.get('fedora.model', ''),
            'title': d.get('dc.title', ''),
            'root_title': d.get('root_title', ''),
            'root_pid': d.get('root_pid', ''),
            'year': d.get('rok') or d.get('datum_str') or None,
            'creator': d.get('dc.creator', []),
            'pages_count': d.get('pages_count'),
            'availability': d.get('dostupnost', ''),
            'kramerius_url': f'https://kramerius5.nkp.cz/search/handle/{pid}' if pid else '',
            'ndk_url': f'https://ndk.cz/uuid/{uuid_bare}' if uuid_bare else '',
        }
        if hl_snippets:
            entry['ocr_snippets'] = hl_snippets
        results.append(entry)

    return {
        'source': 'National Library of the Czech Republic (Kramerius 5 API)',
        'status': 'VERIFIED_HTTP_200',
        'query': {
            'query': args.query,
            'mode': args.mode,
            'title_filter': args.title_filter or None,
            'solr_q': solr_q,
        },
        'total_matches': resp.get('numFound', 0),
        'result_count': len(results),
        'results': results,
    }


# =============================================================================
# 4. LIVE: Wikidata Shtetl Exonyms & Coordinates (shtetl-exonyms)
# =============================================================================
def _extract_wikidata_coords(claims: dict) -> dict | None:
    p625 = claims.get('P625', [])
    if not p625:
        return None
    mainsnak = p625[0].get('mainsnak', {})
    datavalue = mainsnak.get('datavalue', {})
    val = datavalue.get('value', {})
    if isinstance(val, dict) and 'latitude' in val and 'longitude' in val:
        return {'latitude': val['latitude'], 'longitude': val['longitude']}
    return None


def cmd_shtetl_exonyms(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 10))
    search_params = {
        'action': 'wbsearchentities',
        'search': args.place.strip(),
        'language': args.search_language,
        'uselang': 'en',
        'type': 'item',
        'format': 'json',
        'limit': limit,
    }
    search_url = WIKIDATA_API_URL + '?' + urllib_parse.urlencode(search_params)
    search_data = json.loads(rate_limited_open(search_url, accept='application/json'))
    hits = search_data.get('search', [])

    fallback_lang_used = None
    if not hits and args.search_language == 'en':
        for fb_lang in ('pl', 'uk', 'ru', 'de', 'yi', 'he', 'lt', 'be', 'hu', 'ro', 'cs', 'sk'):
            fb_params = dict(search_params)
            fb_params['language'] = fb_lang
            fb_url = WIKIDATA_API_URL + '?' + urllib_parse.urlencode(fb_params)
            fb_data = json.loads(rate_limited_open(fb_url, accept='application/json'))
            if fb_data.get('search'):
                hits = fb_data['search']
                fallback_lang_used = fb_lang
                break

    qids = [h['id'] for h in hits if 'id' in h]
    entities_out: list[dict] = []

    if qids:
        get_params = {
            'action': 'wbgetentities',
            'ids': '|'.join(qids),
            'props': 'labels|aliases|descriptions|claims',
            'languages': SHTETL_WIKIDATA_LANGS,
            'format': 'json',
        }
        get_url = WIKIDATA_API_URL + '?' + urllib_parse.urlencode(get_params)
        get_data = json.loads(rate_limited_open(get_url, accept='application/json'))
        entities = get_data.get('entities', {})

        for qid in qids:
            ent = entities.get(qid, {})
            raw_labels = ent.get('labels', {})
            labels_by_lang = {
                lang: raw_labels[lang].get('value', '')
                for lang in ['en'] + SHTETL_TARGET_LANGS
                if lang in raw_labels and raw_labels[lang].get('value')
            }
            raw_aliases = ent.get('aliases', {})
            aliases_by_lang = {
                lang: [a.get('value', '') for a in raw_aliases[lang] if a.get('value')]
                for lang in ['en'] + SHTETL_TARGET_LANGS
                if lang in raw_aliases and raw_aliases[lang]
            }
            all_names: list[str] = []
            seen_names: set[str] = set()
            for val in labels_by_lang.values():
                if val not in seen_names:
                    seen_names.add(val)
                    all_names.append(val)
            for arr in aliases_by_lang.values():
                for val in arr:
                    if val not in seen_names:
                        seen_names.add(val)
                        all_names.append(val)

            desc_en = ent.get('descriptions', {}).get('en', {}).get('value', '')
            coords = _extract_wikidata_coords(ent.get('claims', {}))

            entities_out.append({
                'qid': qid,
                'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
                'description_en': desc_en,
                'coordinates_p625': coords,
                'labels_by_language': labels_by_lang,
                'aliases_by_language': aliases_by_lang,
                'unique_search_names': all_names,
            })

    return {
        'source': 'Wikidata MediaWiki API (wbsearchentities + wbgetentities)',
        'status': 'VERIFIED_HTTP_200',
        'target_languages': SHTETL_TARGET_LANGS,
        'query': {
            'place': args.place,
            'search_language': args.search_language,
            'fallback_language_used': fallback_lang_used,
        },
        'result_count': len(entities_out),
        'results': entities_out,
    }


# =============================================================================
# 5. LIVE: Internet Archive Yizkor Books, Pale Directories & Landsmanshaftn
# =============================================================================
IA_SCOPE_FILTERS = {
    'all': (
        '(yizkor OR "sefer zikaron" OR "sefer zikorn" OR "memorial book" OR pinkas OR '
        'landsmanshaft OR landsmanshaftn OR "Vsya Rossiya" OR "Вся Россия" OR '
        '"Jewish Pale" OR JewishGen OR Galizien OR Galicia OR Litvak)'
    ),
    'yizkor': (
        '(yizkor OR yizker OR "sefer zikaron" OR "sefer zikorn" OR "pinkas hakehillot" OR '
        '("memorial book" AND (jewish OR shtetl OR poland OR galicia OR lithuania OR ukraine OR belarus OR hungary OR romania)))'
    ),
    'pale-directories': (
        '("Vsya Rossiya" OR "Вся Россия" OR "Памятная книжка" OR "Адрес-календарь" OR '
        '"Skorowidz" OR "Schematismus" OR "Adresář" OR "Spis ludności")'
    ),
    'landsmanshaftn': (
        '(landsmanshaft OR landsmanshaftn OR landsmannschaft OR "burial society" OR '
        '"di idishe landsmanshaftn" OR "mutual aid" OR chevre OR anshei)'
    ),
    'ashkenazi-genealogy': (
        '(("jewish genealogy" OR "ashkenazi" OR "shtetl" OR "galician" OR "litvak" OR "pale of settlement") '
        'AND (directory OR census OR revision OR register OR cemetery OR names OR history))'
    ),
}


def cmd_ia_yizkor_pale(args: argparse.Namespace) -> dict:
    limit = max(1, min(args.limit, 50))
    q_parts = [f'({args.query.strip()})']
    scope_clause = IA_SCOPE_FILTERS.get(args.scope, '')
    if scope_clause:
        q_parts.append(scope_clause)
    if args.year_from or args.year_to:
        y0 = args.year_from if args.year_from else '*'
        y1 = args.year_to if args.year_to else '*'
        q_parts.append(f'year:[{y0} TO {y1}]')
    q_parts.append('mediatype:texts')
    full_q = ' AND '.join(q_parts)

    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'creator', 'year', 'language', 'description', 'mediatype'],
        'rows': limit,
        'page': 1,
        'output': 'json',
    }
    url = ARCHIVE_SEARCH_URL + '?' + urllib_parse.urlencode(params, doseq=True)
    data = json.loads(rate_limited_open(url, accept='application/json'))
    resp = data.get('response', {})
    docs = resp.get('docs', [])

    results: list[dict] = []
    for d in docs:
        ident = d.get('identifier', '')
        desc = d.get('description', '')
        if isinstance(desc, list):
            desc = ' '.join(str(x) for x in desc)
        results.append({
            'identifier': ident,
            'title': d.get('title', ''),
            'creator': d.get('creator', ''),
            'year': d.get('year', ''),
            'language': d.get('language', ''),
            'description': (str(desc)[:350] + '...') if len(str(desc)) > 350 else str(desc),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })

    return {
        'source': 'Internet Archive (archive.org/advancedsearch.php)',
        'status': 'VERIFIED_HTTP_200',
        'query': {'query': args.query, 'scope': args.scope, 'full_q': full_q},
        'total_matches': resp.get('numFound', 0),
        'result_count': len(results),
        'results': results,
    }


# =============================================================================
# 6. DETERMINISTIC: 65+ Ashkenazi Shem HaKodesh <-> Kinnui Mapper & DM Soundex
# =============================================================================
KINNUI_CLUSTERS: list[dict] = [
    # --- MALE CLUSTERS (36) ---
    {
        'id': 'dov-ber',
        'gender': 'male',
        'shem_hakodesh': 'Dov (דב)',
        'yiddish_kinnuim': ['Ber', 'Berel', 'Beryl', 'Berko', 'Berish', 'Berek', 'Dov Ber'],
        'civil_european': ['Boris', 'Borys', 'Berl', 'Bernhard', 'Berek', 'Borukh'],
        'us_english': ['Bernard', 'Boris', 'Barney', 'Ben', 'Bert'],
        'note': 'Hebrew Dov ("bear") calqued into Yiddish Ber; commonly paired as Dov Ber.',
    },
    {
        'id': 'aryeh-leib',
        'gender': 'male',
        'shem_hakodesh': 'Aryeh (אריה)',
        'yiddish_kinnuim': ['Leib', 'Leyb', 'Leibel', 'Leybl', 'Leibish', 'Aryeh Leib'],
        'civil_european': ['Lev', 'Lew', 'Leo', 'Leon', 'Lejba', 'Lejb', 'Leib'],
        'us_english': ['Louis', 'Leon', 'Leo', 'Lewis', 'Lee'],
        'note': 'Hebrew Aryeh ("lion") calqued into Yiddish Leib/Leyb. Note: Leib is ALSO a kinnui for Yehuda (Genesis 49:9).',
    },
    {
        'id': 'zvi-hirsch',
        'gender': 'male',
        'shem_hakodesh': 'Zvi / Tzvi (צבי)',
        'yiddish_kinnuim': ['Hirsch', 'Hirsh', 'Hersh', 'Hershel', 'Herschel', 'Hershl', 'Tzvi Hirsch'],
        'civil_european': ['Grigory', 'Grigoriy', 'Gersh', 'Hersz', 'Herszek', 'Hersch', 'Hirsz'],
        'us_english': ['Harry', 'Herman', 'Henry', 'Harris', 'Herbert', 'George'],
        'note': 'Hebrew Zvi ("deer/stag") calqued into Yiddish Hirsch/Hersh; in Russian Pale often Russified to Grigory or Gersch.',
    },
    {
        'id': 'zeev-wolf',
        'gender': 'male',
        'shem_hakodesh': 'Zeev / Ze\'ev (זאב)',
        'yiddish_kinnuim': ['Wolf', 'Volf', 'Velvel', 'Welve', 'Zeev Wolf'],
        'civil_european': ['Vladimir', 'Vulf', 'Wulf', 'Wolf', 'Wolff', 'Wolfko'],
        'us_english': ['William', 'Walter', 'Wolf', 'Willie', 'Wally'],
        'note': 'Hebrew Zeev ("wolf") calqued into Yiddish Wolf/Velvel; frequently Russified as Vladimir or Vulf.',
    },
    {
        'id': 'yehuda-yudel-leib',
        'gender': 'male',
        'shem_hakodesh': 'Yehuda (יהודה)',
        'yiddish_kinnuim': ['Yudel', 'Yudl', 'Yudke', 'Yudko', 'Leib', 'Leyb', 'Leibel', 'Yehuda Leib'],
        'civil_european': ['Yuda', 'Judah', 'Juda', 'Iuda', 'Lejb', 'Lejba', 'Gyula'],
        'us_english': ['Julius', 'Louis', 'Leon', 'Judah', 'Julian', 'Leo'],
        'note': 'Tribe of Judah ("Judah is a lion\'s whelp", Gen. 49:9) links Yehuda to both Yudel and Leib.',
    },
    {
        'id': 'mordechai-motl',
        'gender': 'male',
        'shem_hakodesh': 'Mordechai (מרדכי)',
        'yiddish_kinnuim': ['Motl', 'Motele', 'Motke', 'Motye', 'Mordkhe', 'Mordko'],
        'civil_european': ['Mordukh', 'Mordko', 'Mordka', 'Markus', 'Marek', 'Mortko'],
        'us_english': ['Mark', 'Max', 'Marcus', 'Martin', 'Morris', 'Morton'],
        'note': 'Mordechai -> Yiddish Motl/Motele -> American Mark, Max, or Marcus.',
    },
    {
        'id': 'yitzchak-itzik',
        'gender': 'male',
        'shem_hakodesh': 'Yitzchak (יצחק)',
        'yiddish_kinnuim': ['Itzik', 'Itsik', 'Itche', 'Eisik', 'Aizik', 'Yitzhok'],
        'civil_european': ['Isaak', 'Izaak', 'Itzko', 'Icko', 'Izydor', 'Ignacy'],
        'us_english': ['Isaac', 'Isadore', 'Isidore', 'Irving', 'Ike', 'Ira'],
        'note': 'Classic US shift: Yitzchak/Itzik -> Isadore or Irving.',
    },
    {
        'id': 'yaakov-yankel-koppel',
        'gender': 'male',
        'shem_hakodesh': 'Yaakov (יעקב)',
        'yiddish_kinnuim': ['Yankel', 'Yankl', 'Yankele', 'Koppel', 'Kopl', 'Yokel'],
        'civil_european': ['Yakov', 'Jakub', 'Jakob', 'Jankiel', 'Yankel', 'Kuba'],
        'us_english': ['Jacob', 'Jack', 'Jake', 'James', 'Jay'],
        'note': 'Koppel derives from German/Yiddish Jakob -> -kop + -el; Yankel is the classic Eastern Yiddish form.',
    },
    {
        'id': 'avraham-avrom',
        'gender': 'male',
        'shem_hakodesh': 'Avraham (אברהם)',
        'yiddish_kinnuim': ['Avrom', 'Avrum', 'Avremele', 'Avreml', 'Abe', 'Alter'],
        'civil_european': ['Abram', 'Abraham', 'Awraham', 'Abrasha', 'Avram'],
        'us_english': ['Abraham', 'Abe', 'Albert', 'Arthur', 'Al', 'Alan'],
        'note': 'In Russian/Polish records usually Abram (Абрам); in US records frequently Albert or Arthur.',
    },
    {
        'id': 'shlomo-zalman',
        'gender': 'male',
        'shem_hakodesh': 'Shlomo (שלמה)',
        'yiddish_kinnuim': ['Zalman', 'Zelman', 'Shloyme', 'Shloime', 'Shloymele', 'Szloma'],
        'civil_european': ['Solomon', 'Szloma', 'Salomon', 'Zelman', 'Shlioma'],
        'us_english': ['Solomon', 'Sam', 'Samuel', 'Saul', 'Sol', 'Sidney'],
        'note': 'Zalman/Zelman derives from German Salmann/Salomon (kinnui for Shlomo).',
    },
    {
        'id': 'moshe-moishe',
        'gender': 'male',
        'shem_hakodesh': 'Moshe (משה)',
        'yiddish_kinnuim': ['Moishe', 'Moyshe', 'Moishele', 'Mosheke', 'Moshko'],
        'civil_european': ['Moisey', 'Moisei', 'Mojżesz', 'Moszek', 'Moses', 'Moritz'],
        'us_english': ['Morris', 'Maurice', 'Moses', 'Murray', 'Moe', 'Milton'],
        'note': 'Moshe/Moisey overwhelmingly became Morris or Maurice (rarely Moses) in early 20th-c. US records.',
    },
    {
        'id': 'chaim-khaim',
        'gender': 'male',
        'shem_hakodesh': 'Chaim (חיים)',
        'yiddish_kinnuim': ['Khaim', 'Chaimke', 'Khayim', 'Chaiml', 'Khaiml'],
        'civil_european': ['Chaim', 'Khaim', 'Chajm', 'Chaimko', 'Joachim', 'Henryk'],
        'us_english': ['Hyman', 'Herman', 'Charles', 'Harry', 'Henry', 'Hy'],
        'note': 'Chaim ("life") frequently became Hyman, Charles, or Harry in US naturalizations.',
    },
    {
        'id': 'pesach-peysakh',
        'gender': 'male',
        'shem_hakodesh': 'Pesach (פסח)',
        'yiddish_kinnuim': ['Peysakh', 'Pesakh', 'Peysik', 'Pesele'],
        'civil_european': ['Pesakh', 'Peysakh', 'Pejsach', 'Pavel', 'Paweł'],
        'us_english': ['Paul', 'Philip', 'Peter', 'Percy'],
        'note': 'Given to boys born near Passover; frequently Americanized to Paul or Philip.',
    },
    {
        'id': 'shraga-feivel',
        'gender': 'male',
        'shem_hakodesh': 'Shraga (שרגא)',
        'yiddish_kinnuim': ['Feivel', 'Fayvl', 'Feiwel', 'Feibush', 'Fajwel', 'Shraga Feivel'],
        'civil_european': ['Fajwel', 'Feivel', 'Fayvel', 'Philipp', 'Feliks', 'Fayvish'],
        'us_english': ['Philip', 'Felix', 'Frank', 'Fred'],
        'note': 'Aramaic Shraga ("lamp/light") paired with Feivel/Feibush (from Greek Phoebus, "bright/shining").',
    },
    {
        'id': 'menachem-mendel',
        'gender': 'male',
        'shem_hakodesh': 'Menachem (מנחם)',
        'yiddish_kinnuim': ['Mendel', 'Mendl', 'Mendele', 'Menakhem', 'Monish', 'Man'],
        'civil_european': ['Mendel', 'Menachem', 'Mendl', 'Maksymilian', 'Emanuel'],
        'us_english': ['Max', 'Mendel', 'Manny', 'Manuel', 'Milton'],
        'note': 'Menachem Mendel -> Yiddish Mendel -> US Max or Emanuel.',
    },
    {
        'id': 'yosef-yosel',
        'gender': 'male',
        'shem_hakodesh': 'Yosef (יוסף)',
        'yiddish_kinnuim': ['Yosel', 'Yosl', 'Yoske', 'Yosele', 'Yozef'],
        'civil_european': ['Iosif', 'Osip', 'Józef', 'Josef', 'Josel', 'Jossel'],
        'us_english': ['Joseph', 'Joe', 'Jack'],
        'note': 'Yosef -> Yosel/Iosif -> Joseph.',
    },
    {
        'id': 'david-dovid',
        'gender': 'male',
        'shem_hakodesh': 'David (דוד)',
        'yiddish_kinnuim': ['Dovid', 'Dovidl', 'Dudl', 'Tevel', 'Duvid'],
        'civil_european': ['David', 'Dawid', 'Duvid', 'Dudko'],
        'us_english': ['David', 'Dave', 'Daniel'],
        'note': 'Eastern Yiddish Dovid / Duvid.',
    },
    {
        'id': 'shmuel-shmulik',
        'gender': 'male',
        'shem_hakodesh': 'Shmuel (שמואל)',
        'yiddish_kinnuim': ['Shmul', 'Shmulik', 'Shmiel', 'Shmulek', 'Sanvel', 'Zanvil'],
        'civil_european': ['Samuil', 'Shmuil', 'Szmul', 'Samuel', 'Szymon'],
        'us_english': ['Samuel', 'Sam', 'Sidney', 'Saul'],
        'note': 'Russian records write Shmuil/Samuil; Polish records write Szmul.',
    },
    {
        'id': 'yisrael-srul',
        'gender': 'male',
        'shem_hakodesh': 'Yisrael (ישראל)',
        'yiddish_kinnuim': ['Srul', 'Srulik', 'Isser', 'Iser', 'Yisroel', 'Srol'],
        'civil_european': ['Izrail', 'Izrael', 'Szymon', 'Srul', 'Isser'],
        'us_english': ['Israel', 'Irving', 'Isadore', 'Ira', 'Sam'],
        'note': 'Srul/Srulik is the standard Yiddish clipped form of Yisrael.',
    },
    {
        'id': 'shimon-shimen',
        'gender': 'male',
        'shem_hakodesh': 'Shimon (שמעון)',
        'yiddish_kinnuim': ['Shimen', 'Shimeon', 'Shimke', 'Shimonke'],
        'civil_european': ['Semyon', 'Simon', 'Szymon', 'Szymel', 'Szimszon'],
        'us_english': ['Simon', 'Sam', 'Samuel', 'Sidney', 'Seymour'],
        'note': 'Shimon -> Semyon/Szymon -> Simon, Sam, or Seymour.',
    },
    {
        'id': 'reuven-ruvn',
        'gender': 'male',
        'shem_hakodesh': 'Reuven (ראובן)',
        'yiddish_kinnuim': ['Ruvn', 'Ruven', 'Ruvke', 'Reuvele'],
        'civil_european': ['Ruvim', 'Ruben', 'Reuben', 'Rubin'],
        'us_english': ['Reuben', 'Ruby', 'Robert', 'Rubin'],
        'note': 'Often Russified as Ruvim (Рувим) and Americanized as Robert or Ruby.',
    },
    {
        'id': 'levi-levy',
        'gender': 'male',
        'shem_hakodesh': 'Levi (לוי)',
        'yiddish_kinnuim': ['Leyvi', 'Levy', 'Leivik', 'Leyvik'],
        'civil_european': ['Lev', 'Lewek', 'Lejwik', 'Levy', 'Louis'],
        'us_english': ['Louis', 'Levi', 'Leo', 'Lee', 'Lewis'],
        'note': 'Distinct from Aryeh/Leib, though both often become Louis in English.',
    },
    {
        'id': 'yehoshua-shiya',
        'gender': 'male',
        'shem_hakodesh': 'Yehoshua (יהושע)',
        'yiddish_kinnuim': ['Shiya', 'Shiye', 'Shia', 'Heshel', 'Heshl', 'Osher', 'Falk'],
        'civil_european': ['Evsey', 'Szaja', 'Szyja', 'Jozue', 'Josua', 'Osias'],
        'us_english': ['Joshua', 'Charles', 'Harry', 'Jesse', 'Sam', 'Oscar'],
        'note': 'Yiddish Shiya/Shia (Polish Szaja) frequently became Charles or Sam in US.',
    },
    {
        'id': 'asher-anschel',
        'gender': 'male',
        'shem_hakodesh': 'Asher (אשר)',
        'yiddish_kinnuim': ['Anschel', 'Anshel', 'Anshl', 'Osher', 'Lemel'],
        'civil_european': ['Osher', 'Anschel', 'Ascher', 'Oszer', 'Anselm'],
        'us_english': ['Oscar', 'Arthur', 'Asher', 'Albert'],
        'note': 'Anschel/Anshl is the classic German/Yiddish kinnui for Asher; Osher -> Oscar.',
    },
    {
        'id': 'eliezer-lazar',
        'gender': 'male',
        'shem_hakodesh': 'Eliezer (אליעזר)',
        'yiddish_kinnuim': ['Lazar', 'Leyzer', 'Leizer', 'Lazer', 'Lipman', 'Lipa'],
        'civil_european': ['Lazar', 'Elizar', 'Lejzer', 'Łazarz', 'Lazarus'],
        'us_english': ['Louis', 'Lester', 'Lawrence', 'Lazarus', 'Leo'],
        'note': 'Note: Lipman/Lipa is also associated with Eliezer and Yom Tov Lipmann.',
    },
    {
        'id': 'elimelech-melech',
        'gender': 'male',
        'shem_hakodesh': 'Elimelech (אלימלך)',
        'yiddish_kinnuim': ['Melech', 'Meylekh', 'Meilich', 'Melekh'],
        'civil_european': ['Elimelech', 'Melech', 'Meilech', 'Maksymilian'],
        'us_english': ['Max', 'Michael', 'Milton', 'Morris'],
        'note': 'Common in Galician & Polish Hasidic families.',
    },
    {
        'id': 'baruch-bendit',
        'gender': 'male',
        'shem_hakodesh': 'Baruch (ברוך)',
        'yiddish_kinnuim': ['Boruch', 'Borekh', 'Bendit', 'Bendet', 'Borukh'],
        'civil_european': ['Borukh', 'Baruch', 'Benedikt', 'Benedykt', 'Boris'],
        'us_english': ['Bernard', 'Benjamin', 'Barney', 'Benedict', 'Boris'],
        'note': 'Bendit derives from Latin Benedictus ("blessed"), exact calque of Hebrew Baruch.',
    },
    {
        'id': 'binyamin-binem',
        'gender': 'male',
        'shem_hakodesh': 'Binyamin (בנימין)',
        'yiddish_kinnuim': ['Binem', 'Bunem', 'Binyomen', 'Benny', 'Wolf'],
        'civil_european': ['Veniamin', 'Beniamin', 'Binem', 'Bunim'],
        'us_english': ['Benjamin', 'Ben', 'Benny', 'Bernard'],
        'note': 'Genesis 49:27 ("Benjamin is a ravenous wolf") occasionally pairs Binyamin with Wolf.',
    },
    {
        'id': 'ephraim-froyim',
        'gender': 'male',
        'shem_hakodesh': 'Ephraim (אפרים)',
        'yiddish_kinnuim': ['Froyim', 'Froim', 'Efroyim', 'Fischel', 'Fishl'],
        'civil_european': ['Efrem', 'Efraim', 'Froim', 'Fiszel'],
        'us_english': ['Frank', 'Fred', 'Philip', 'Ephraim'],
        'note': 'Fischel ("little fish") links to Ephraim via Jacob\'s blessing ("multiply like fish", Gen. 48:16).',
    },
    {
        'id': 'meir-meyer',
        'gender': 'male',
        'shem_hakodesh': 'Meir (מאיר)',
        'yiddish_kinnuim': ['Meyer', 'Mayer', 'Meirke', 'Meyke'],
        'civil_european': ['Meer', 'Meyer', 'Majer', 'Maier', 'Miron'],
        'us_english': ['Meyer', 'Max', 'Michael', 'Martin', 'Morris'],
        'note': 'Russian records regularly write Meer (Меер).',
    },
    {
        'id': 'nachman-nokhum',
        'gender': 'male',
        'shem_hakodesh': 'Nachman / Nachum (נחמן / נחום)',
        'yiddish_kinnuim': ['Nokhum', 'Nochem', 'Nakhmen', 'Nakhum'],
        'civil_european': ['Naum', 'Nokhum', 'Nachman', 'Nachum'],
        'us_english': ['Nathan', 'Norman', 'Noah', 'Nathaniel'],
        'note': 'Frequently Russified to Naum (Наум) and Americanized to Norman or Nathan.',
    },
    {
        'id': 'nathan-nosson',
        'gender': 'male',
        'shem_hakodesh': 'Natan / Nosson (נתן)',
        'yiddish_kinnuim': ['Nosson', 'Nosn', 'Nute', 'Neta', 'Note', 'Nussen'],
        'civil_european': ['Natan', 'Noson', 'Nuta', 'Note', 'Nusen'],
        'us_english': ['Nathan', 'Nathaniel', 'Nat', 'Ned'],
        'note': 'Eastern Yiddish Nute/Note often causes confusion in Polish/Russian lists.',
    },
    {
        'id': 'pinchas-pini',
        'gender': 'male',
        'shem_hakodesh': 'Pinchas (פינחס)',
        'yiddish_kinnuim': ['Pinkhes', 'Pini', 'Pinye', 'Selig', 'Zelig'],
        'civil_european': ['Pinkhus', 'Pinchas', 'Pinkas', 'Pavel', 'Philipp'],
        'us_english': ['Philip', 'Paul', 'Peter', 'Pinky'],
        'note': 'Pinkhas -> Philip or Paul in US naturalizations.',
    },
    {
        'id': 'tuvia-tevye',
        'gender': 'male',
        'shem_hakodesh': 'Tuvia (טוביה)',
        'yiddish_kinnuim': ['Tevye', 'Tevel', 'Tuvye', 'Tevke'],
        'civil_european': ['Tevya', 'Tobia', 'Tobias', 'Tobiasz', 'Toviy'],
        'us_english': ['Tobias', 'Theodore', 'Thomas', 'Teddy', 'Tom'],
        'note': 'Tevye -> Tobias or Theodore/Thomas.',
    },
    {
        'id': 'yechiel-mikhel',
        'gender': 'male',
        'shem_hakodesh': 'Yechiel (יחיאל)',
        'yiddish_kinnuim': ['Mikhel', 'Mikhl', 'Yekhiel', 'Mekhel'],
        'civil_european': ['Yekhiel', 'Michał', 'Michel', 'Mikhail'],
        'us_english': ['Michael', 'Julius', 'Charles', 'Mike'],
        'note': 'Yechiel Mikhel is a frequent paired Ashkenazi name.',
    },
    {
        'id': 'alexander-sender',
        'gender': 'male',
        'shem_hakodesh': 'Alexander (אלכסנדר)',
        'yiddish_kinnuim': ['Sender', 'Ziskind', 'Aleksander'],
        'civil_european': ['Aleksandr', 'Aleksander', 'Sender', 'Sander'],
        'us_english': ['Alexander', 'Alex', 'Sam', 'Sidney'],
        'note': 'Alexander became a standard Jewish sacred name after Alexander the Great; Yiddish short form Sender.',
    },
    {
        'id': 'simcha-bunim',
        'gender': 'male',
        'shem_hakodesh': 'Simcha (שמחה)',
        'yiddish_kinnuim': ['Simkhe', 'Bunim', 'Bunem'],
        'civil_european': ['Simkha', 'Symcha', 'Simcha', 'Semyon', 'Samuel'],
        'us_english': ['Sam', 'Samuel', 'Sidney', 'Simon'],
        'note': 'Simcha Bunim is a classic Polish/Galician male paired name (also used for females as Simche).',
    },
    {
        'id': 'aharon-aron',
        'gender': 'male',
        'shem_hakodesh': 'Aharon (אהרן)',
        'yiddish_kinnuim': ['Aron', 'Arn', 'Arele', 'Orke'],
        'civil_european': ['Aron', 'Aaron', 'Arkady'],
        'us_english': ['Aaron', 'Harry', 'Arthur', 'Arnold', 'Archie'],
        'note': 'Russian records write Aron (Арон); US immigrants often adopted Harry or Arthur.',
    },
    # --- FEMALE CLUSTERS (30) ---
    {
        'id': 'chava-khave',
        'gender': 'female',
        'shem_hakodesh': 'Chava (חוה)',
        'yiddish_kinnuim': ['Khave', 'Chave', 'Khavke', 'Khavtshe'],
        'civil_european': ['Eva', 'Ewa', 'Chawa', 'Yeva', 'Khava'],
        'us_english': ['Eva', 'Eve', 'Evelyn'],
        'note': 'Hebrew Chava ("Eve").',
    },
    {
        'id': 'chaya-khaye',
        'gender': 'female',
        'shem_hakodesh': 'Chaya (חיה)',
        'yiddish_kinnuim': ['Khaye', 'Chaye', 'Chayke', 'Khayele'],
        'civil_european': ['Chaja', 'Khaya', 'Ida', 'Klara', 'Helena'],
        'us_english': ['Ida', 'Clara', 'Helen', 'Anna', 'Chaya'],
        'note': 'Chaya ("life") overwhelmingly Americanized to Ida or Clara.',
    },
    {
        'id': 'feiga-tzipora',
        'gender': 'female',
        'shem_hakodesh': 'Tzipora (צפורה)',
        'yiddish_kinnuim': ['Feiga', 'Feige', 'Feyge', 'Feygl', 'Tzipke', 'Tzipe'],
        'civil_european': ['Fajga', 'Fejga', 'Feyga', 'Tsipora', 'Cypora'],
        'us_english': ['Fanny', 'Fay', 'Celia', 'Sophie', 'Florence', 'Frances'],
        'note': 'Hebrew Tzipora ("bird") calqued into Yiddish Feige/Feiga ("bird" / Vogel); US Fanny, Fay, Celia, or Sophie.',
    },
    {
        'id': 'gittel-gitele',
        'gender': 'female',
        'shem_hakodesh': 'Tova / Gittel (גיטל)',
        'yiddish_kinnuim': ['Gittel', 'Gitl', 'Gitele', 'Gite', 'Gitke'],
        'civil_european': ['Gitlya', 'Gitel', 'Gitla', 'Gusta', 'Gustawa'],
        'us_english': ['Gertrude', 'Augusta', 'Gussie', 'Grace', 'Gertie'],
        'note': 'Yiddish Gittel ("good" -> calque of Tova) almost universally became Gertrude or Augusta/Gussie in the US.',
    },
    {
        'id': 'shprintza-pauline',
        'gender': 'female',
        'shem_hakodesh': 'Shprintza (שפרינצה)',
        'yiddish_kinnuim': ['Shprintze', 'Shprintsa', 'Sprintza', 'Shprintzl'],
        'civil_european': ['Szprynca', 'Shprintsa', 'Esperanza', 'Paulina'],
        'us_english': ['Pauline', 'Sophie', 'Sylvia', 'Pearl'],
        'note': 'Derived from Romance Esperanza ("hope"); Polish Szprynca; US Pauline.',
    },
    {
        'id': 'breina-bertha',
        'gender': 'female',
        'shem_hakodesh': 'Breina (בריינה)',
        'yiddish_kinnuim': ['Breyne', 'Breine', 'Breindel', 'Breyndl'],
        'civil_european': ['Brajna', 'Brejna', 'Brayna', 'Berta', 'Bronisława'],
        'us_english': ['Bertha', 'Beatrice', 'Bessie', 'Bernice', 'Belle'],
        'note': 'Yiddish Breina/Breindel -> US Bertha or Beatrice.',
    },
    {
        'id': 'rivka-rifka',
        'gender': 'female',
        'shem_hakodesh': 'Rivka (רבקה)',
        'yiddish_kinnuim': ['Rifka', 'Rifke', 'Rivke', 'Rivele'],
        'civil_european': ['Rywka', 'Riwka', 'Rifka', 'Rebekka', 'Regina'],
        'us_english': ['Rebecca', 'Beckie', 'Becky', 'Ruth', 'Regina', 'Rose'],
        'note': 'Polish Rywka / Russian Rifka -> US Rebecca or Beckie.',
    },
    {
        'id': 'malka-molly',
        'gender': 'female',
        'shem_hakodesh': 'Malka (מלכה)',
        'yiddish_kinnuim': ['Malke', 'Malkele', 'Malktse'],
        'civil_european': ['Malka', 'Małka', 'Malwina', 'Amalia'],
        'us_english': ['Molly', 'Mollie', 'Mildred', 'Miriam', 'Mae'],
        'note': 'Hebrew Malka ("queen") -> US Molly/Mollie.',
    },
    {
        'id': 'devorah-dvoyra',
        'gender': 'female',
        'shem_hakodesh': 'Devorah (דבורה)',
        'yiddish_kinnuim': ['Dvoyra', 'Dvoyre', 'Dvora', 'Dvoshe', 'Dvorka'],
        'civil_european': ['Dvojra', 'Dwora', 'Dora', 'Debora'],
        'us_english': ['Dora', 'Dorothy', 'Deborah', 'Doris'],
        'note': 'Yiddish Dvoyra/Dvoshe -> US Dora or Dorothy.',
    },
    {
        'id': 'rachel-rochel',
        'gender': 'female',
        'shem_hakodesh': 'Rachel (רחל)',
        'yiddish_kinnuim': ['Rochel', 'Rokhl', 'Rukhlya', 'Rokhle'],
        'civil_european': ['Rachela', 'Rukhlya', 'Rahel', 'Róża'],
        'us_english': ['Rachel', 'Rose', 'Rae', 'Ray', 'Ruth'],
        'note': 'Russian records use Rukhlya (Рухля); US immigrants frequently adopted Rose or Rae.',
    },
    {
        'id': 'leah-leye',
        'gender': 'female',
        'shem_hakodesh': 'Leah (לאה)',
        'yiddish_kinnuim': ['Leye', 'Leya', 'Leyke', 'Leytshe'],
        'civil_european': ['Lea', 'Leja', 'Leya', 'Elena', 'Helena'],
        'us_english': ['Leah', 'Lena', 'Lillian', 'Lily', 'Lee'],
        'note': 'Yiddish Leye -> US Lena or Lillian.',
    },
    {
        'id': 'esther-etel',
        'gender': 'female',
        'shem_hakodesh': 'Esther (אסתר)',
        'yiddish_kinnuim': ['Etel', 'Etl', 'Estke', 'Esterke', 'Ester'],
        'civil_european': ['Estera', 'Ester', 'Etel', 'Etya', 'Etla'],
        'us_english': ['Esther', 'Estelle', 'Ethel', 'Edna', 'Essie'],
        'note': 'Yiddish Etel/Etl is a standard diminutive for Esther -> US Estelle or Ethel.',
    },
    {
        'id': 'miriam-meryem',
        'gender': 'female',
        'shem_hakodesh': 'Miriam (מרים)',
        'yiddish_kinnuim': ['Meryem', 'Mirele', 'Mirl', 'Mirke', 'Mariam'],
        'civil_european': ['Maryam', 'Miriam', 'Maria', 'Marya', 'Mirjam'],
        'us_english': ['Miriam', 'Mary', 'Marion', 'Mildred', 'Minnie'],
        'note': 'Frequently became Mary or Minnie in US censuses.',
    },
    {
        'id': 'sarah-sora',
        'gender': 'female',
        'shem_hakodesh': 'Sarah (שרה)',
        'yiddish_kinnuim': ['Sora', 'Sore', 'Sorele', 'Surke', 'Sura', 'Tsirel'],
        'civil_european': ['Sura', 'Sara', 'Sora', 'Szura', 'Salomea'],
        'us_english': ['Sarah', 'Sadie', 'Sally', 'Sylvia', 'Sophie'],
        'note': 'Russian Pale records write Sura/Sora; US immigrants overwhelmingly became Sadie or Sally.',
    },
    {
        'id': 'chana-hanna',
        'gender': 'female',
        'shem_hakodesh': 'Chana (חנה)',
        'yiddish_kinnuim': ['Khane', 'Chane', 'Khanke', 'Chantshe', 'Henye'],
        'civil_european': ['Chana', 'Khana', 'Anna', 'Hanna', 'Chancia'],
        'us_english': ['Anna', 'Hannah', 'Annie', 'Ann', 'Henrietta'],
        'note': 'Chana -> Russian Khana -> US Anna or Annie.',
    },
    {
        'id': 'golda-golde',
        'gender': 'female',
        'shem_hakodesh': 'Golda (גולדה)',
        'yiddish_kinnuim': ['Golde', 'Golda', 'Goldele', 'Goldke'],
        'civil_european': ['Golda', 'Gołda', 'Aurelia', 'Olga'],
        'us_english': ['Goldie', 'Golda', 'Gertrude', 'Grace'],
        'note': 'Yiddish "gold" -> Goldie in US.',
    },
    {
        'id': 'bluma-blume',
        'gender': 'female',
        'shem_hakodesh': 'Bluma (בלומה)',
        'yiddish_kinnuim': ['Blume', 'Bluma', 'Blimke', 'Blimele'],
        'civil_european': ['Bluma', 'Blima', 'Flora', 'Berta'],
        'us_english': ['Blanche', 'Bertha', 'Flora', 'Florence', 'Bessie'],
        'note': 'Yiddish Blume ("flower") -> US Blanche or Flora.',
    },
    {
        'id': 'perel-pearl',
        'gender': 'female',
        'shem_hakodesh': 'Perel (פערל)',
        'yiddish_kinnuim': ['Perl', 'Perel', 'Perele', 'Perke'],
        'civil_european': ['Perla', 'Perła', 'Pesia', 'Paulina'],
        'us_english': ['Pearl', 'Pauline', 'Paula'],
        'note': 'Calqued from Yiddish Perl ("pearl") -> Pearl or Pauline.',
    },
    {
        'id': 'shoshana-reizel',
        'gender': 'female',
        'shem_hakodesh': 'Shoshana (שושנה)',
        'yiddish_kinnuim': ['Reizel', 'Reyzl', 'Roza', 'Raisel', 'Rayzl'],
        'civil_european': ['Roza', 'Róża', 'Reyzya', 'Rajzla', 'Rozalia'],
        'us_english': ['Rose', 'Rosalie', 'Rosalind', 'Ray'],
        'note': 'Hebrew Shoshana ("rose/lily") calqued into Yiddish Reizel ("little rose").',
    },
    {
        'id': 'fruma-frumet',
        'gender': 'female',
        'shem_hakodesh': 'Fruma (פרומא)',
        'yiddish_kinnuim': ['Frume', 'Frumet', 'Frimke', 'Frime'],
        'civil_european': ['Fruma', 'Frimet', 'Frymet', 'Franciszka'],
        'us_english': ['Fanny', 'Frances', 'Florence', 'Frieda'],
        'note': 'Yiddish frum ("pious") -> US Fanny or Frances.',
    },
    {
        'id': 'hendel-hinde',
        'gender': 'female',
        'shem_hakodesh': 'Hinda (הינדע)',
        'yiddish_kinnuim': ['Hinde', 'Hindel', 'Hendel', 'Hendl'],
        'civil_european': ['Hinda', 'Hynda', 'Chinda', 'Helena', 'Henrietta'],
        'us_english': ['Hannah', 'Helen', 'Henrietta', 'Hilda', 'Ida'],
        'note': 'Middle High German hinde ("doe/hind").',
    },
    {
        'id': 'kreindel-kreyndl',
        'gender': 'female',
        'shem_hakodesh': 'Kraina (קריינה)',
        'yiddish_kinnuim': ['Kreindel', 'Kreyndl', 'Kraindel', 'Kraine', 'Kreyne'],
        'civil_european': ['Krejndla', 'Kraina', 'Karolina', 'Klara'],
        'us_english': ['Clara', 'Caroline', 'Kate', 'Celia'],
        'note': 'Yiddish kroynd ("crown") -> Kreindel (often calqued from Atarah).',
    },
    {
        'id': 'mindel-minde',
        'gender': 'female',
        'shem_hakodesh': 'Mina / Mindel (מינדל)',
        'yiddish_kinnuim': ['Mindel', 'Minde', 'Mindl', 'Minke', 'Minna'],
        'civil_european': ['Mindla', 'Mina', 'Mincia', 'Minna'],
        'us_english': ['Minnie', 'Mildred', 'Miriam', 'Mina'],
        'note': 'Common Galician/Polish Jewish female name -> US Minnie.',
    },
    {
        'id': 'pesha-pessel',
        'gender': 'female',
        'shem_hakodesh': 'Batya / Pesha (פעשא)',
        'yiddish_kinnuim': ['Pesha', 'Peshe', 'Pessel', 'Pesl', 'Pesye'],
        'civil_european': ['Pesya', 'Pesa', 'Pesia', 'Paulina'],
        'us_english': ['Bessie', 'Pauline', 'Pearl', 'Betty'],
        'note': 'Pesha/Pessel frequently became Bessie or Pauline in the US.',
    },
    {
        'id': 'sheindel-shayndl',
        'gender': 'female',
        'shem_hakodesh': 'Yaffa / Sheindel (שיינדל)',
        'yiddish_kinnuim': ['Sheindel', 'Shayndl', 'Sheyna', 'Shayna', 'Sheindl'],
        'civil_european': ['Szajndla', 'Szejndla', 'Sheyna', 'Sonia', 'Zofia'],
        'us_english': ['Sadie', 'Jennie', 'Jean', 'Charlotte', 'Shirley'],
        'note': 'Yiddish sheyn ("beautiful", calque of Hebrew Yaffa) -> US Jennie or Sadie.',
    },
    {
        'id': 'toba-taube',
        'gender': 'female',
        'shem_hakodesh': 'Tova (טובה)',
        'yiddish_kinnuim': ['Toba', 'Toybe', 'Taube', 'Tauba', 'Toybl'],
        'civil_european': ['Tauba', 'Tojba', 'Toba', 'Teofila'],
        'us_english': ['Tillie', 'Toby', 'Theresa', 'Dora'],
        'note': 'Hebrew Tova ("good") / Yiddish Taube ("dove") -> US Tillie or Toby.',
    },
    {
        'id': 'yenta-yente',
        'gender': 'female',
        'shem_hakodesh': 'Yenta (יענטע)',
        'yiddish_kinnuim': ['Yente', 'Yenta', 'Yentl', 'Yentel'],
        'civil_european': ['Jenta', 'Yenta', 'Jentla', 'Henrietta'],
        'us_english': ['Jennie', 'Etta', 'Henrietta', 'Jean', 'Yetta'],
        'note': 'Derived from Romance Gentile ("noble"); US Jennie, Yetta, or Etta.',
    },
    {
        'id': 'zissel-zisl',
        'gender': 'female',
        'shem_hakodesh': 'Zissel (זיסל)',
        'yiddish_kinnuim': ['Zisl', 'Zissel', 'Zisel', 'Zise'],
        'civil_european': ['Zysla', 'Zisel', 'Zissel', 'Zofia', 'Cecylia'],
        'us_english': ['Celia', 'Sadie', 'Susie', 'Sylvia'],
        'note': 'Yiddish zis ("sweet") -> US Celia or Sadie.',
    },
    {
        'id': 'bayla-beila',
        'gender': 'female',
        'shem_hakodesh': 'Bayla (ביילא)',
        'yiddish_kinnuim': ['Beila', 'Beyle', 'Bayla', 'Baila', 'Beile'],
        'civil_european': ['Bejla', 'Bajla', 'Bela', 'Bella', 'Bronisława'],
        'us_english': ['Bella', 'Belle', 'Bessie', 'Bertha'],
        'note': 'Derived from Romance Bella ("beautiful") -> US Bella or Bessie.',
    },
    {
        'id': 'freida-freyde',
        'gender': 'female',
        'shem_hakodesh': 'Simcha / Freida (פריידא)',
        'yiddish_kinnuim': ['Freyde', 'Freida', 'Freydl', 'Fradel', 'Freidel'],
        'civil_european': ['Frajda', 'Frejda', 'Freyda', 'Frieda', 'Franciszka'],
        'us_english': ['Frieda', 'Freda', 'Frances', 'Fanny'],
        'note': 'Yiddish freyd ("joy", calque of Hebrew Simcha) -> US Frieda/Freda.',
    },
]


# --- Official Multi-Branch Daitch-Mokotoff Soundex (1985) ---
DM_VOWELS = set('AEIOUJY')
DM_RULES = [
    ('SCHTSCH', '2', '4', '4'), ('SCHTSH', '2', '4', '4'), ('SCHTCH', '2', '4', '4'),
    ('SHTCH', '2', '4', '4'), ('SHCH', '2', '4', '4'), ('SHTSH', '2', '4', '4'),
    ('STCH', '2', '4', '4'), ('STSCH', '2', '4', '4'), ('STRZ', '2', '4', '4'),
    ('STRS', '2', '4', '4'), ('STSH', '2', '4', '4'),
    ('SZCZ', '2', '4', '4'), ('SZCS', '2', '4', '4'),
    ('SCHT', '2', '43', '43'), ('SCHD', '2', '43', '43'),
    ('TSCH', '4', '4', '4'), ('TTCH', '4', '4', '4'), ('TTSCH', '4', '4', '4'),
    ('TCH', '4', '4', '4'), ('DZH', '4', '4', '4'), ('DZS', '4', '4', '4'),
    ('SCH', '4', '4', '4'), ('SHT', '2', '43', '43'), ('SHD', '2', '43', '43'),
    ('SZT', '2', '43', '43'), ('SZD', '2', '43', '43'),
    ('CHS', '5', '54', '54'), ('CSZ', '4', '4', '4'), ('CZS', '4', '4', '4'),
    ('DRZ', '4', '4', '4'), ('DRS', '4', '4', '4'), ('TRZ', '4', '4', '4'), ('TRS', '4', '4', '4'),
    ('TSH', '4', '4', '4'), ('TTS', '4', '4', '4'), ('TTZ', '4', '4', '4'),
    ('ZHD', '2', '43', '43'), ('ZDZ', '2', '4', '4'), ('ZDS', '2', '4', '4'),
    ('AI', '0', '1', ''), ('AJ', '0', '1', ''), ('AY', '0', '1', ''),
    ('AU', '0', '7', ''), ('EI', '0', '1', ''), ('EJ', '0', '1', ''), ('EY', '0', '1', ''),
    ('EU', '1', '1', ''), ('IA', '1', '', ''), ('IE', '1', '', ''), ('IO', '1', '', ''),
    ('IU', '1', '', ''), ('OI', '0', '1', ''), ('OJ', '0', '1', ''), ('OY', '0', '1', ''),
    ('UI', '0', '1', ''), ('UJ', '0', '1', ''), ('UY', '0', '1', ''),
    ('CH', ('5', '4'), ('5', '4'), ('5', '4')),
    ('CK', ('5', '45'), ('5', '45'), ('5', '45')),
    ('CS', '4', '4', '4'), ('CZ', '4', '4', '4'), ('DS', '4', '4', '4'),
    ('DZ', '4', '4', '4'), ('DT', '3', '3', '3'), ('FB', '7', '7', '7'),
    ('KH', '5', '5', '5'), ('KS', '5', '54', '54'), ('MN', '', '66', '66'),
    ('NM', '', '66', '66'), ('PF', '7', '7', '7'), ('PH', '7', '7', '7'),
    ('RZ', ('94', '4'), ('94', '4'), ('94', '4')), ('RS', ('94', '4'), ('94', '4'), ('94', '4')),
    ('SC', '2', '4', '4'), ('SH', '4', '4', '4'), ('ST', '2', '43', '43'),
    ('SD', '2', '43', '43'), ('SZ', '4', '4', '4'), ('TC', '4', '4', '4'),
    ('TH', '3', '3', '3'), ('TS', '4', '4', '4'), ('TZ', '4', '4', '4'),
    ('ZD', '2', '43', '43'), ('ZH', '4', '4', '4'), ('ZS', '4', '4', '4'),
    ('A', '0', '', ''), ('E', '0', '', ''), ('I', '0', '', ''), ('O', '0', '', ''),
    ('U', '0', '', ''), ('Y', '1', '', ''),
    ('B', '7', '7', '7'), ('C', ('5', '4'), ('5', '4'), ('5', '4')),
    ('D', '3', '3', '3'), ('F', '7', '7', '7'), ('G', '5', '5', '5'),
    ('H', '5', '5', ''), ('J', ('1', '4'), ('', '4'), ('', '4')),
    ('K', '5', '5', '5'), ('L', '8', '8', '8'), ('M', '6', '6', '6'),
    ('N', '6', '6', '6'), ('P', '7', '7', '7'), ('Q', '5', '5', '5'),
    ('R', '9', '9', '9'), ('S', '4', '4', '4'), ('T', '3', '3', '3'),
    ('V', '7', '7', '7'), ('W', '7', '7', '7'), ('X', '5', '54', '54'),
    ('Z', '4', '4', '4'),
]


def dm_soundex(word: str) -> list[str]:
    clean = normalize_ascii(word).upper()
    clean = re.sub(r'[^A-Z]', '', clean)
    if not clean:
        return []
    states = [('', '')]
    i = 0
    n = len(clean)
    while i < n:
        matched = None
        for rule in DM_RULES:
            if clean.startswith(rule[0], i):
                matched = rule
                break
        if not matched:
            i += 1
            continue
        pat, c_start, c_bv, c_other = matched
        next_pos = i + len(pat)
        if i == 0:
            choice = c_start
        elif next_pos < n and clean[next_pos] in DM_VOWELS:
            choice = c_bv
        else:
            choice = c_other
        options = choice if isinstance(choice, tuple) else (choice,)
        new_states = []
        for code, prev_raw in states:
            for opt in options:
                if not opt:
                    new_states.append((code, ''))
                elif opt == prev_raw and pat not in ('MN', 'NM'):
                    new_states.append((code, opt))
                else:
                    new_states.append(((code + opt)[:6], opt))
        states = list(dict.fromkeys(new_states))
        i = next_pos
    return sorted({(c + '000000')[:6] for c, _ in states})


def _cluster_search_tokens(cluster: dict) -> list[str]:
    tokens = [cluster['shem_hakodesh']]
    tokens.extend(cluster['yiddish_kinnuim'])
    tokens.extend(cluster['civil_european'])
    tokens.extend(cluster['us_english'])
    return tokens


def match_given_name(given: str) -> list[dict]:
    needle_raw = given.strip().lower()
    needle = normalize_ascii(needle_raw)
    if not needle:
        return []
    exact_matches: list[dict] = []
    fuzzy_matches: list[dict] = []
    for cl in KINNUI_CLUSTERS:
        tokens = _cluster_search_tokens(cl)
        exact_hit = False
        sub_hit = False
        for tok in tokens:
            # Strip Hebrew parentheses if comparing ASCII
            tok_clean = normalize_ascii(re.sub(r'\([^)]*\)', '', tok)).strip().lower()
            parts = [p.strip() for p in re.split(r'[/,]', tok_clean) if p.strip()]
            if needle in parts or needle_raw in tok.lower():
                exact_hit = True
                break
            if any(needle == p.rstrip('el') or p.startswith(needle) or needle.startswith(p) for p in parts if len(p) >= 3):
                sub_hit = True
        if exact_hit:
            exact_matches.append({'match_type': 'exact', **cl})
        elif sub_hit:
            fuzzy_matches.append({'match_type': 'stem_or_prefix', **cl})
    return exact_matches if exact_matches else fuzzy_matches


def analyze_deceased_grandparent_rule(
    given: str,
    given_matches: list[dict],
    grandparent_name: str,
    grandparent_alive: bool,
) -> dict:
    analysis: dict = {
        'custom_summary': (
            'ASHKENAZI DECEASED-GRANDPARENT NAMING RULE: Unlike Sephardic custom (which honors LIVING grandparents), '
            'Ashkenazi custom names children strictly after DECEASED ancestors — never a living parent or grandparent. '
            'In 19th-century Eastern Europe, a child bearing a grandparent\'s Shem HaKodesh or Yiddish kinnui is strong '
            'indirect evidence that the grandparent had ALREADY DIED prior to the child\'s birth. In 20th-century US/UK '
            'families, the Hebrew Shem HaKodesh (e.g., Zvi / Hirsch) was kept for ritual/synagogue use while the civil '
            'birth certificate used an English name sharing the initial (Harry, Herman) or meaning.'
        ),
        'sibling_naming_corollaries': [
            'Two living full siblings do not share the same eponymous ancestor; if an older child died in infancy, a younger sibling may inherit the same deceased grandparent\'s name.',
            'First cousins born around the same year who share an identical unusual Hebrew/Yiddish name strongly point to the shared grandparent dying shortly before their births.',
            'Double names (e.g., Dov Ber, Aryeh Leib, Zvi Hirsch) frequently reflect ONE ancestor with a Hebrew+kinnui pair OR TWO deceased ancestors combined.',
        ],
    }

    if given:
        if given_matches:
            eponymous_roots = [m['shem_hakodesh'] for m in given_matches]
            analysis['given_name_eponymous_candidates'] = eponymous_roots
            analysis['research_inference'] = (
                f'If "{given}" was given to an Ashkenazi child in a traditional household, check for a deceased '
                f'grandparent/great-grandparent bearing: {", ".join(eponymous_roots)} (or any Yiddish/civil form in the matched cluster).'
            )
        else:
            initial = normalize_ascii(given).upper()[:1]
            analysis['research_inference'] = (
                f'No direct cluster match for "{given}". In Americanized Ashkenazi families, check deceased grandparents '
                f'whose Hebrew/Yiddish name started with the letter "{initial}" (initial-letter naming rule).'
            )

    if grandparent_name:
        gp_matches = match_given_name(grandparent_name)
        child_ids = {m['id'] for m in given_matches}
        gp_ids = {m['id'] for m in gp_matches}
        shared = child_ids & gp_ids
        c_init = normalize_ascii(given).upper()[:1] if given else ''
        gp_init = normalize_ascii(grandparent_name).upper()[:1]
        same_initial = bool(c_init and gp_init and c_init == gp_init)

        verdict: dict = {
            'grandparent_input': grandparent_name,
            'grandparent_clusters': [m['id'] for m in gp_matches],
            'shared_cluster_match': sorted(shared),
            'shared_initial_match': same_initial,
            'grandparent_reported_alive_at_birth': grandparent_alive,
        }
        if shared or same_initial:
            if grandparent_alive:
                verdict['status'] = 'CONFLICT_WITH_ASHKENAZI_CUSTOM'
                verdict['explanation'] = (
                    f'"{given}" and living grandparent "{grandparent_name}" share an equivalence cluster or initial. '
                    'Under strict Ashkenazi custom, children are NOT named for living grandparents — verify: '
                    '(1) did the grandparent actually die earlier than estimated (or was there a second deceased relative with the same name)? '
                    '(2) Was the family Sephardic/Mizrahi, or highly assimilated secular German/Hungarian/American?'
                )
            else:
                verdict['status'] = 'CONSISTENT_WITH_DECEASED_ANCESTOR_NAMING'
                verdict['explanation'] = (
                    f'"{given}" aligns with "{grandparent_name}" (cluster={sorted(shared) or "initial-only"}), '
                    'supporting a posthumous naming link (or proving the grandparent died before the child\'s birth).'
                )
        else:
            verdict['status'] = 'NO_DIRECT_NAME_OVERLAP'
            verdict['explanation'] = (
                f'"{given}" and "{grandparent_name}" do not share a cluster or initial; look to a different deceased ancestor.'
            )
        analysis['grandparent_comparison'] = verdict

    return analysis


def cmd_kinnui_and_dm(args: argparse.Namespace) -> dict:
    if args.list_all:
        return {
            'cluster_count': len(KINNUI_CLUSTERS),
            'clusters': KINNUI_CLUSTERS,
        }

    out: dict = {
        'tool': 'Ashkenazi Shem HaKodesh <-> Kinnui Mapper, 6-Digit Daitch-Mokotoff Soundex & Deceased-Grandparent Analyzer',
        'total_clusters_indexed': len(KINNUI_CLUSTERS),
    }

    given_matches: list[dict] = []
    if args.given:
        given_matches = match_given_name(args.given)
        out['given_name_query'] = args.given
        out['given_name_matches'] = given_matches

    if args.surname:
        surnames = [s.strip() for s in args.surname.split(',') if s.strip()]
        out['surname_daitch_mokotoff'] = [
            {
                'surname': s,
                'dm_codes_6digit': dm_soundex(s),
                'orthographic_notes': (
                    'Search Polish/German/Russian/Hungarian/English spellings sharing any 6-digit DM branch '
                    '(e.g., Cz/Ch/Sch, W/V, Sz/Sh, Ovich/Owicz/owitz).'
                ),
            }
            for s in surnames
        ]

    out['deceased_grandparent_naming_rule'] = analyze_deceased_grandparent_rule(
        given=args.given,
        given_matches=given_matches,
        grandparent_name=args.grandparent_name,
        grandparent_alive=args.grandparent_alive,
    )
    return out


# =============================================================================
# 7. DETERMINISTIC: 7-Region Ashkenazi Archive, Naming Law & Survival Router
# =============================================================================
SURNAME_ADOPTION_LAWS = {
    'austria_galicia_bohemia_hungary': '1787 (Patent of Emperor Joseph II, 23 July 1787, effective 1 Jan 1788 across Austrian Galicia, Bukovina, Bohemia, Moravia, and Kingdom of Hungary)',
    'russian_pale_of_settlement': '1804 (Statute Concerning the Organization of the Jews), reinforced 1835 & 1844/1845 (mandatory fixed hereditary surnames for Revision Lists & Kahal registers)',
    'prussia_german_states': '1812 (Prussian Emancipation Edict, 11 March 1812); Baden 1809, Bavaria 1813, Württemberg 1828',
    'congress_poland': '1821 (Royal Decree of 27 March 1821; separate Jewish civil-parish books Akta Stanu Cywilnego began 1826 after 1808–1825 inclusion in Catholic civil books)',
    'romania_old_kingdom': '1870s (Old Kingdom/Regat; Bukovina followed Austrian 1787, Transylvania followed Hungarian 1787, Bessarabia followed Russian 1804–1845)',
}

RUSSIAN_TEN_REVISIONS = [
    {'revision': '1st', 'years': '1719–1727', 'jewish_pale_coverage': 'Pre-Partition; essentially no Pale Jewish coverage.'},
    {'revision': '2nd', 'years': '1743–1747', 'jewish_pale_coverage': 'Pre-Partition; essentially no Pale Jewish coverage.'},
    {'revision': '3rd', 'years': '1762–1763', 'jewish_pale_coverage': 'Pre-Partition; essentially no Pale Jewish coverage.'},
    {'revision': '4th', 'years': '1782', 'jewish_pale_coverage': 'Covers eastern Belarus (Mogilev/Vitebsk) annexed in 1st Partition (1772).'},
    {'revision': '5th', 'years': '1795', 'jewish_pale_coverage': 'FIRST major Pale revision after 1793/1795 Partitions; fixed surnames often still absent (patronymics only!).'},
    {'revision': '6th', 'years': '1811', 'jewish_pale_coverage': 'CRITICAL TRAP: MALES ONLY (wartime military/tax roll before 1812 Napoleonic invasion) — no women listed!'},
    {'revision': '7th', 'years': '1816', 'jewish_pale_coverage': 'Full household list (males & females); surnames appearing unevenly across Pale districts.'},
    {'revision': '8th', 'years': '1834', 'jewish_pale_coverage': 'Full household list; hereditary surnames increasingly standardized; cross-references 1816 ages.'},
    {'revision': '9th', 'years': '1850', 'jewish_pale_coverage': 'Full household list after 1844/45 surname enforcement; links directly to 1858 revision.'},
    {'revision': '10th', 'years': '1858', 'jewish_pale_coverage': 'LAST Imperial Revision List (plus supplementary dopolnitelnye skazki in 1860s–1870s for missed households!).'},
]

PRETTY_UGLY_SURNAME_MYTH_FIREWALL = (
    'ANTI-MYTH FIREWALL ("Pretty/Ugly Surnames Bought from Clerks"): Folk stories claim Austrian (1787) or Russian clerks '
    'sold poetic names (Goldberg, Rosenblum, Edelstein) to rich Jews and forced degrading ones (Ochsenschwanz, Eselkopf, '
    'Schwein) onto the poor. Exhaustive onomastic and archival research by Alexander Beider (Dictionary of Jewish Surnames '
    'from Galicia / Russian Empire) and Johannes Czakai (Galicia/Bukovina commissions) proves this is a myth: commissions '
    'worked from standardized German lexical pools, pre-existing kinnuim, occupations, patronymics, and town names; surviving '
    'tax rolls show poor artisans bearing Gold-/Rosen- surnames and wealthy merchants bearing ordinary or animal names.'
)

SOVIET_EVACUATION_SURVIVAL_PARADOX = (
    'SOVIET 1941–42 EVACUATION & 1940 NKVD DEPORTATION SURVIVAL PARADOX: Hundreds of thousands of Soviet Jews and '
    'eastern Polish refugees survived the Holocaust ONLY because they either (a) fled or were officially evacuated east '
    'to Uzbekistan (Tashkent), Kazakhstan, or the Urals in 1941–42, OR (b) were arrested/deported as "class enemies" by the '
    'Soviet NKVD to Siberia/Central Asia in 1940–41 (many later joining Anders\' Army or the 1942–43 Tehran Children). '
    'Always search Yad Vashem 1941–42 Soviet Evacuation Lists, OpenList (openlist.wiki), and Red Army casualty records '
    '(Pamyat Naroda) under Russian patronymics alongside local vital books.'
)

ASHKENAZI_REGIONS = {
    'litvak-lithuania-belarus': {
        'label': 'Litvak Heartland — Lithuania & Belarus (Kovno, Vilna, Grodno, Minsk, Vitebsk, Mogilev, Northern Suwałki)',
        'modern_states': ['Lithuania', 'Belarus', 'Northeastern Poland (Suwałki/Białystok)'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['russian_pale_of_settlement'],
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': RUSSIAN_TEN_REVISIONS,
            'census_1897_survival': (
                'HIGHEST SURVIVAL IN THE PALE: Large sections of the 1897 All-Russian Census survive for Kovno, Vilna, '
                'Grodno, and Minsk guberniyas (indexed heavily in LitvakSIG and JewishGen Belarus) — far better survival '
                'than central Ukraine!'
            ),
        },
        'register_languages_and_calendars': (
            'Jewish metrical books (1835–1917) were kept in parallel Hebrew AND Russian Cyrillic (double-dated Hebrew + '
            'Julian Old Style: +12 days 1800–1899, +13 days 1900–1917). Note northern Suwałki followed Congress Poland '
            '(Polish 1826–1867 -> Russian Cyrillic 1868–1917)!'
        ),
        'archives': [
            {'name': 'Routes to Roots Foundation (rtrfoundation.org)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'DOCUMENTED', 'note': 'Run FIRST to map exact LVIA (Vilnius), Kaunas, NIAB (Minsk/Grodno), or Suwałki fond/opis/delo holdings.'},
            {'name': 'LitvakSIG All Lithuania Database (2.8M+ records)', 'url': 'https://www.litvaksig.org/', 'status': 'DOCUMENTED', 'note': 'Revision lists, tax/voter lists, 1897 Census, 1919–40 Internal Passports; many linked FamilySearch scans are restricted, requiring Lithuanian archive orders.'},
            {'name': 'JewishGen Belarus Database (1M+) & JRI-Poland Legacy (for Suwałki)', 'url': 'https://legacy.jri-poland.org/jriplfaq.htm', 'status': 'DOCUMENTED', 'note': 'Use JRI-Poland Legacy (not new test site) for Suwałki/Grodno border towns.'},
            {'name': 'Yad Vashem & Arolsen Archives + OpenList (Soviet Evacuation / NKVD Siberia)', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'DOCUMENTED', 'note': 'Essential for 1941–42 Soviet evacuation & Kovno/Vilna ghetto lists.'},
            {'name': 'Wikidata Shtetl Exonyms & Internet Archive Yizkor/Directories', 'cli': 'shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED', 'note': 'Live HTTP 200 CLI for Yiddish/Lithuanian/Belarusian/Polish/Russian place names and Yizkor books.'},
        ],
        'critical_traps': [
            'Litvak phonology & South African bridge: Litvak Yiddish pronounces "oi" as "ey" and merges "sh/s" (Sabesdiker losn). Massive Litvak chain migration went to South Africa (check SA-SIG!) as well as the US/UK.',
            '1811 6th Revision List = MALES ONLY; missing females in 1811 is normal.',
            SOVIET_EVACUATION_SURVIVAL_PARADOX,
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'galicia-austria': {
        'label': 'Austrian Galicia & Bukovina (Lemberg/Lviv, Kraków, Brody, Tarnopol, Stanisławów, Czernowitz)',
        'modern_states': ['Southeastern Poland', 'Western Ukraine (Lviv, Ternopil, Ivano-Frankivsk, Chernivtsi Oblasts)'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['austria_galicia_bohemia_hungary'],
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': 'NOT APPLICABLE — Galicia was Austrian Habsburg (1772–1918), NOT Russian Empire! Use Austrian 1857/1869/1880/1890/1900/1910 census fragments, Josephinian/Franciscan Cadastral Maps (1820s–1860s), and House-Number (Hausnummer) tracking instead.',
            'census_1897_survival': 'NOT APPLICABLE (Austrian Crownland).',
        },
        'register_languages_and_calendars': (
            'Austrian Imperial Decree (1784) made Jewish communal metrical books (Metryki izraelickie) legal state registers '
            'with Gregorian dates and mandatory Austrian Hausnummern (house numbers). Languages: German (1784–1870s) shifting '
            'to Polish (1870s–1939), with Latin column headers.'
        ),
        'archives': [
            {'name': 'Routes to Roots Foundation (rtrfoundation.org)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'DOCUMENTED', 'note': 'Essential: Eastern Galician towns split across AGAD Warsaw Fond 300, TsDIAL Lviv, and USC Warszawa-Śródmieście (Zabużańskie).'},
            {'name': 'AGAD Warsaw Fond 300 (4,065 units, Eastern Galicia Jewish Metryki 1789–1945)', 'url': 'https://agad.gov.pl/', 'status': 'DOCUMENTED', 'note': 'Holds evacuated Eastern Galician Jewish vital books; free scans mirrored on Szukaj w Archiwach.'},
            {'name': 'JRI-Poland Legacy Search (legacy.jri-poland.org)', 'url': 'https://legacy.jri-poland.org/jriplfaq.htm', 'status': 'DOCUMENTED', 'note': 'INDEX ONLY — use Legacy Search (6.1M+ entries), NOT the limited new test site; pair with AGAD/Szukaj w Archiwach scans!'},
            {'name': 'Szukaj w Archiwach (Polish State Archives — denomination mojżeszowe)', 'url': 'https://www.szukajwarchiwach.gov.pl/', 'status': 'DOCUMENTED', 'note': 'Behind Incapsula WAF — open interactively in browser; never script around WAF.'},
            {'name': 'Gesher Galicia (All Galicia DB 982k+ & Cadastral Map Room)', 'url': 'https://maps.geshergalicia.org/datamap/', 'status': 'DOCUMENTED', 'note': '1820s–1860s cadastral house maps match Hausnummern in vital records (note: cadastres list property OWNERS, not poor tenants!).'},
            {'name': 'DÖW Vienna Victims Database & Wikidata Shtetl Exonyms / IA Yizkor', 'cli': 'doew-vienna / shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED', 'note': 'Live HTTP 200 CLI! Many Galician Jews fled to Vienna during WWI (1914–18) and appear in DÖW.'},
        ],
        'critical_traps': [
            'GALICIAN RELIGIOUS-ONLY MARRIAGE TRAP ("Mother\'s Maiden Surname"): Because Austrian law required a civil marriage contract/tax-exempted state procedure, most traditional Galician couples married ONLY by chuppah ve-kiddushin. Austrian registrars recorded their children as "illegitimate" (unehelich / nieślubne) under the MOTHER\'S SURNAME! Later records may show "recte [father surname]" or "vel" or US immigrants using the father\'s surname while Galician birth acts list the mother\'s surname.',
            'BATCH / DELAYED BIRTH REGISTRATIONS: Galician families often registered 3–6 children on the same day years later — siblings registered in the same year are NOT automatically twins!',
            'Austrian Hausnummer (house number) links families when surnames repeat in a shtetl.',
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'congress-poland': {
        'label': 'Congress Poland (Warsaw, Łódź, Lublin, Kielce, Radom, Kalisz, Płock, Siedlce)',
        'modern_states': ['Central & Eastern Poland'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['congress_poland'],
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': 'NOT APPLICABLE — Congress Poland used Napoleonic civil-parish registration (1808+) and Księgi Ludności Stałej (Permanent Population Books), NOT Russian Revision Lists!',
            'census_1897_survival': 'Fragmentary 1897 Census survival; compensate with Księgi Ludności Stałej (Resident Books) and 1808–1925 Akta Stanu Cywilnego.',
        },
        'register_languages_and_calendars': (
            '1808–1825: Jews recorded inside Catholic parish civil books (Polish prose paragraphs). 1826–1867: Separate Jewish '
            'Akta Stanu Cywilnego in Polish prose paragraphs (Gregorian dates). **1868–1917: MANDATORY HANDWRITTEN RUSSIAN CYRILLIC** '
            'with Julian/Gregorian double-dates (e.g., 10/22 мая)!'
        ),
        'archives': [
            {'name': 'JRI-Poland Legacy Search (legacy.jri-poland.org)', 'url': 'https://legacy.jri-poland.org/jriplfaq.htm', 'status': 'DOCUMENTED', 'note': 'WARNING: Use Legacy Search (6.1M+ indexed entries across 550+ towns), not the partial new test search; index only, verify against scans!'},
            {'name': 'Szukaj w Archiwach (Polish State Archives)', 'url': 'https://www.szukajwarchiwach.gov.pl/', 'status': 'DOCUMENTED', 'note': 'Incapsula WAF — open in browser for free scans of Akta Stanu Cywilnego & Księgi Ludności Stałej.'},
            {'name': 'Routes to Roots Foundation & YIVO Landsmanshaftn (NYC/Warsaw)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'DOCUMENTED', 'note': 'YIVO holds ~1,000–2,000 Landsmanshaftn society archives & ~1,000 Yizkor books (NO vital records).'},
            {'name': 'Yad Vashem & Arolsen Archives (Warsaw/Łódź ghetto + 1940/41 USSR flight)', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'DOCUMENTED'},
            {'name': 'Wikidata Shtetl Exonyms & Internet Archive Yizkor/Directories', 'cli': 'shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED'},
        ],
        'critical_traps': [
            '1868 RUSSIAN CYRILLIC SWITCH: Every Jewish birth, marriage, and death act in Congress Poland from 1868–1917 is in handwritten Russian Cyrillic (not Polish!) with phonetic Cyrillic spelling (e.g., Szczepański -> Щепанский, Szapiro -> Шапиро).',
            'Napoleonic narrative prose (1808–1917): Numbers, ages, and dates are written out in words inside dense paragraphs — read every line!',
            'Poland closes civil/parish vital books for 100 yrs (births) / 80 yrs (marriages & deaths).',
            SOVIET_EVACUATION_SURVIVAL_PARADOX,
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'pale-ukraine-bessarabia': {
        'label': 'Pale Southern Belt — Ukraine & Bessarabia (Kiev, Berdychiv, Volhynia, Podolia, Odessa, Ekaterinoslav, Poltava, Chernigov, Kishinev)',
        'modern_states': ['Ukraine', 'Moldova (Bessarabia)'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['russian_pale_of_settlement'],
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': RUSSIAN_TEN_REVISIONS,
            'census_1897_survival': (
                'UNEVEN SURVIVAL: Strong 1897 Census survival in Bessarabia (Kishinev) and parts of Kiev/Podolia/Chernigov, '
                'largely lost in several other Ukrainian guberniyas — pair Revision Lists (1795–1858) with Crown Rabbi metrical books (1850s–1918)!'
            ),
        },
        'register_languages_and_calendars': (
            'Parallel Hebrew and Russian Cyrillic columns in Crown Rabbi (*kazyonny ravvin*) metrical books (*metricheskie knigi*), '
            'using Hebrew calendar + Julian Old Style dates (+12 days 1800–1899, +13 days 1900–1917).'
        ),
        'archives': [
            {'name': 'Routes to Roots Foundation (fond/opis/delo inventory)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'DOCUMENTED', 'note': 'Maps surviving Ukrainian (DAKO, TsDIAK, DAZhO, DAVnO, DAOO) and Moldovan (ANRM) fonds.'},
            {'name': 'JewishGen Ukraine (2M+) & Bessarabia/Romania (1.2M+) Databases', 'url': 'https://www.jewishgen.org/databases/', 'status': 'DOCUMENTED', 'note': 'Includes 124k+ Bessarabian vital entries, Revision Lists, and Crown Rabbi metrical indexes.'},
            {'name': 'Yad Vashem ChGK (1943–45 Soviet Extraordinary State Commission) & 1941–42 Soviet Evacuation Lists', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'DOCUMENTED'},
            {'name': 'OpenList / Memorial & Pamyat Naroda (NKVD & Red Army Jewish soldiers)', 'url': 'https://openlist.wiki/', 'status': 'DOCUMENTED'},
            {'name': 'Wikidata Shtetl Exonyms & Internet Archive Yizkor/Pale Directories', 'cli': 'shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED'},
        ],
        'critical_traps': [
            'Many Russian Pale families avoided military conscription (1827–1856 Cantonists) by under-registering sons or switching household registrations — verify ages across multiple Revision Lists.',
            'Odessa, Kishinev, and Kherson ports/towns attracted migrants from Galicia and Lithuania — check family origins ("meshchanin of town X").',
            SOVIET_EVACUATION_SURVIVAL_PARADOX,
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'hungary-carpathia': {
        'label': 'Greater Hungary, Carpathian Ruthenia & Transylvania (Budapest, Miskolc, Munkács/Mukachevo, Ungvár, Pressburg/Bratislava, Nagyvárad, Kolozsvár)',
        'modern_states': ['Hungary', 'Slovakia (Upper Hungary)', 'Ukraine (Zakarpattia)', 'Romania (Transylvania/Banat)', 'Serbia (Vojvodina)'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['austria_galicia_bohemia_hungary'] + '; universal secular civil registration began 1 October 1895 (állami anyakönyvek)',
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': 'NOT APPLICABLE (Habsburg Kingdom of Hungary). Use 1848 Hungarian Jewish Census (Conscriptio Judaeorum), 1828/1857 censuses, and pre-1895 rabbinical anyakönyvek.',
            'census_1897_survival': 'NOT APPLICABLE.',
        },
        'register_languages_and_calendars': (
            'Pre-1840s: Latin/German/Hebrew; 1840s–1894: Hungarian or German; 1895–1918: MANDATORY HUNGARIAN ONLY with **SURNAME FIRST** '
            'order (e.g., Klein Sámuel = surname Klein, given Sámuel). Married women may be written as "[Husband Name]-né"!'
        ),
        'archives': [
            {'name': 'DEGOB Protocols (1945–46 ~5,000 Hungarian-Jewish Survivor Testimonies, 3,500+ digitized)', 'url': 'https://degob.org/', 'status': 'DOCUMENTED', 'note': 'Immediate postwar testimonies naming family members, ghettos, forced-labor battalions & camps.'},
            {'name': 'JewishGen Hungary Database (1.7M+ records)', 'url': 'https://www.jewishgen.org/databases/', 'status': 'DOCUMENTED', 'note': 'Includes 1848 Census, pre-1895 Jewish anyakönyvek, Magyarizations & Holocaust records.'},
            {'name': 'Magyarization Lists (Névváltoztatások) & 1944 Budapest Yellow-Star Houses (Csillagos Házak)', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'DOCUMENTED'},
            {'name': 'Yad Vashem & Arolsen Archives (incl. Munkaszolgálat forced labor on Eastern Front)', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'DOCUMENTED'},
            {'name': 'Wikidata Shtetl Exonyms & Internet Archive Directories', 'cli': 'shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED', 'note': 'Resolves Hungarian/Slovak/Ukrainian/Romanian/Yiddish town names (e.g., Munkács / Mukachevo / מונקאטש).'},
        ],
        'critical_traps': [
            'HUNGARIAN MAGYARIZATION (Névváltoztatások): Between 1848 and 1945 tens of thousands of Hungarian Jews legally changed German/Yiddish surnames to Hungarian ones (Klein -> Kis/Kertész, Weiss -> Fehér, Schwartz -> Fekete, Friedmann -> Békés, Rosenberg -> Rózsahegyi). Search BOTH original and Magyarized names!',
            'SURNAME-FIRST ORDER: In Hungarian records, "Fekete Móric" is surname Fekete, given name Móric (Morris/Moritz).',
            'Pre-1918 Hungary spanned 5 modern countries — look for county names (*vármegye*): Ung, Bereg, Ugocsa, Máramaros, Zemplén, Sáros, Szepes, Bihar.',
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'yekke-germany-bohemia-vienna': {
        'label': 'Yekke / Central European Core — Germany (incl. Posen/Silesia), Bohemia & Moravia, Vienna',
        'modern_states': ['Germany', 'Austria (Vienna)', 'Czech Republic (Bohemia/Moravia)', 'Western Poland (Posen/Silesia)'],
        'surname_adoption_law': SURNAME_ADOPTION_LAWS['prussia_german_states'] + '; Austria/Bohemia ' + SURNAME_ADOPTION_LAWS['austria_galicia_bohemia_hungary'],
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': 'NOT APPLICABLE. Use German Standesamt (Prussia 1 Oct 1874+, Reich 1 Jan 1876+), Prague Police Registration Cards, Lehmann Wiener Adressbuch (1859–1942), and Familiantenbücher (Bohemia/Moravia 1726–1848!).',
            'census_1897_survival': 'NOT APPLICABLE (use 1939 German Minority Census / Mapping the Lives!).',
        },
        'register_languages_and_calendars': (
            'German Kurrentschrift / Fraktur (pre-1941), Czech in Protectorate/Czechia, Latin in older Bohemian matriky. '
            'Familianten law (1726–1848) restricted Jewish legal marriage in Bohemia/Moravia to the eldest son — younger sons '
            'often had religious-only ("secret") marriages recorded under the mother\'s surname!'
        ),
        'archives': [
            {'name': 'DÖW Opferdatenbank (Austria — Live CLI: doew-vienna)', 'cli': 'doew-vienna', 'status': 'VERIFIED', 'note': '64,630+ Shoah, 6,535+ Gestapo, 8,232+ political victims; exact Vienna addresses & birthplaces.'},
            {'name': 'Holocaust.cz Victims Database (Bohemia/Moravia/Terezín — Live CLI: holocaust-cz)', 'cli': 'holocaust-cz', 'status': 'VERIFIED', 'note': 'Birth, Protectorate address, exact transport codes & fate.'},
            {'name': 'Czech National Library Kramerius 5 OCR (Live CLI: kramerius-cz)', 'cli': 'kramerius-cz', 'status': 'VERIFIED', 'note': 'Bohemian/Moravian/Sudeten Jewish directories & periodicals.'},
            {'name': 'Bundesarchiv Gedenkbuch, Mapping the Lives (1939 Census) & BEG Restitution Files', 'url': 'https://www.bundesarchiv.de/gedenkbuch/', 'status': 'DOCUMENTED', 'note': 'Postwar BEG Wiedergutmachung files contain sworn multi-generation pedigrees & heir affidavits.'},
            {'name': 'IKG Wien, ANNO, Lehmann Wiener Adressbuch & Findbuch (1938 Vermögensanmeldungen)', 'url': 'https://www.ikg-wien.at/en/rabbinate/cemeteries', 'status': 'DOCUMENTED'},
            {'name': 'Leo Baeck Institute DigiBaeck & World Jewish Relief (Kindertransport)', 'url': 'https://www.lbi.org/', 'status': 'DOCUMENTED'},
        ],
        'critical_traps': [
            'NAZI FORCED MIDDLE NAMES (Aug 1938): Strip "Israel" / "Sara" when searching pre-1938 German/Austrian records.',
            'CZECH FEMININE `-ová` SUFFIX: Search both Kafka and Kafková; watch Bohemian *Familianten* secret-marriage mother-surname entries pre-1848!',
            'Pre-1945 Posen, Silesia, Pomerania, and East Prussia Standesamt books sit in Polish State Archives (Szukaj w Archiwach) OR Standesamt I in Berlin.',
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
    'baltic-latvia-estonia': {
        'label': 'Baltic Jewry — Latvia (Courland, Livonia/Riga, Latgale/Dvinsk) & Estonia',
        'modern_states': ['Latvia', 'Estonia'],
        'surname_adoption_law': 'Courland 1834–1835 (and early German/Baltic adoption); Latgale (Vitebsk Gub.) followed Russian Pale 1804/1835/1845; Livonia/Estonia small mercantile/university communities under Imperial law',
        'revision_lists_and_1897_census': {
            'revision_lists_1795_1858': RUSSIAN_TEN_REVISIONS,
            'census_1897_survival': (
                'STRONG SURVIVAL IN COURLAND & RIGA: 1897 All-Russian Census and Courland/Riga Revision Lists (1799–1858) '
                'survive extensively in the Latvian State Historical Archive (LVVA) and JewishGen Latvia.'
            ),
        },
        'register_languages_and_calendars': (
            'Courland & Riga: heavily German-speaking / German-script Jewish records alongside Russian Cyrillic & Hebrew; '
            'Latgale (Daugavpils/Dvinsk, Rēzekne, Krāslava): linguistically & culturally Litvak/Belarusian (Vitebsk Gub., '
            'Russian + Hebrew).'
        ),
        'archives': [
            {'name': 'Routes to Roots Foundation (LVVA Riga & Estonian Historical Archive holdings)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'DOCUMENTED'},
            {'name': 'JewishGen Latvia Database & Raduraksti (Latvian State Historical Archives)', 'url': 'https://www.jewishgen.org/databases/latvia/', 'status': 'DOCUMENTED', 'note': 'Courland/Riga/Latgale Revision Lists, 1897 Census, Riga Police & Passport files.'},
            {'name': 'Yad Vashem & Arolsen Archives (Riga Ghetto, Rumbula, Kaiserwald, Stutthof, 1941 Soviet evacuation)', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'DOCUMENTED'},
            {'name': 'Wikidata Shtetl Exonyms & Internet Archive Directories', 'cli': 'shtetl-exonyms / ia-yizkor-pale', 'status': 'VERIFIED', 'note': 'Resolves Latvian/German/Russian/Yiddish names (e.g., Daugavpils / Dünaburg / Dvinsk / דענענבורג).'},
        ],
        'critical_traps': [
            'TWO DIFFERENT WORLDS IN LATVIA: Courland (Mitau/Jelgava, Libau/Liepāja) had German-acculturated Jews ("Kurlanders"), whereas Latgale (Dvinsk/Daugavpils, part of Vitebsk Guberniya until 1920!) had Litvak/Pale Jews — check Vitebsk fonds for pre-1920 Latgale!',
            '1941 Soviet Evacuation & June 1941 NKVD Deportations: Check both Nazi Riga/Kaiserwald lists AND Soviet evacuation/OpenList records.',
            PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        ],
    },
}


def cmd_route_ashkenazi_region(args: argparse.Namespace) -> dict:
    reg = args.region
    data = dict(ASHKENAZI_REGIONS[reg])
    out = {
        'region': reg,
        'town_hint': args.town or None,
        'year_hint': args.year,
        **data,
        'core_anti_myth_firewall': PRETTY_UGLY_SURNAME_MYTH_FIREWALL,
        'soviet_survival_paradox': SOVIET_EVACUATION_SURVIVAL_PARADOX,
        'surname_adoption_timeline_summary': SURNAME_ADOPTION_LAWS,
    }
    if args.year:
        if args.year < 1787 and reg in ('galicia-austria', 'hungary-carpathia', 'yekke-germany-bohemia-vienna'):
            out['year_advisory'] = f'{args.year}: Pre-1787 Joseph II Patent — expect patronymics (X ben Y) rather than fixed hereditary surnames.'
        elif args.year < 1804 and reg in ('litvak-lithuania-belarus', 'pale-ukraine-bessarabia'):
            out['year_advisory'] = f'{args.year}: Pre-1804/1845 Pale surname enforcement — 1795 5th Revision often lists patronymics only.'
        elif 1868 <= args.year <= 1917 and reg == 'congress-poland':
            out['year_advisory'] = f'{args.year}: Congress Poland Russian Cyrillic era (1868–1917) — vital acts are in handwritten Russian Cyrillic with Julian/Gregorian double-dates.'
        elif args.year == 1811 and reg in ('litvak-lithuania-belarus', 'pale-ukraine-bessarabia', 'baltic-latvia-estonia'):
            out['year_advisory'] = '1811: 6th Imperial Revision List recorded MALES ONLY.'
        elif 1938 <= args.year <= 1945:
            out['year_advisory'] = f'{args.year}: Shoah / WWII era — check Yad Vashem, Arolsen, DÖW/Holocaust.cz, ChGK, AND 1941–42 Soviet evacuation / 1940 NKVD Siberia lists.'
    return out


# =============================================================================
# CLI PARSER & OUTPUT
# =============================================================================
def write_output(data: dict, output_path: str | None) -> None:
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f'Wrote {output_path}')
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description='Ashkenazi, Pale of Settlement, Galicia & Litvak Jewish Genealogy CLI (stdlib-only)'
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    # 1. doew-vienna
    p1 = sub.add_parser('doew-vienna', help='Live query: Austria DÖW Victims Database JSON API')
    p1.add_argument('--lastname', default='')
    p1.add_argument('--firstname', default='')
    p1.add_argument('--birthplace', default='')
    p1.add_argument('--residence', default='')
    p1.add_argument('--phonetic', action='store_true')
    p1.add_argument('--limit', type=int, default=20)
    p1.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 2. holocaust-cz
    p2 = sub.add_parser('holocaust-cz', help='Live query: Holocaust.cz Bohemia/Moravia/Terezín Victims Database')
    p2.add_argument('--surname', default='')
    p2.add_argument('--firstname', default='')
    p2.add_argument('--birthplace', default='')
    p2.add_argument('--residence', default='')
    p2.add_argument('--fetch-details', type=int, default=3, dest='fetch_details')
    p2.add_argument('--limit', type=int, default=15)
    p2.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 3. kramerius-cz
    p3 = sub.add_parser('kramerius-cz', help='Live query: Czech National Library Kramerius 5 OCR & Directories')
    p3.add_argument('--query', required=True)
    p3.add_argument('--mode', default='ocr', choices=['ocr', 'title'])
    p3.add_argument('--title-filter', default='', dest='title_filter')
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 4. shtetl-exonyms
    p4 = sub.add_parser('shtetl-exonyms', help='Live query: Wikidata 12-language shtetl exonyms & P625 coordinates')
    p4.add_argument('--place', required=True)
    p4.add_argument('--search-language', default='en', dest='search_language')
    p4.add_argument('--limit', type=int, default=5)
    p4.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 5. ia-yizkor-pale
    p5 = sub.add_parser('ia-yizkor-pale', help='Live query: Internet Archive Yizkor books, Pale directories & Landsmanshaftn')
    p5.add_argument('--query', required=True)
    p5.add_argument('--scope', default='all', choices=list(IA_SCOPE_FILTERS.keys()))
    p5.add_argument('--year-from', type=int, default=None, dest='year_from')
    p5.add_argument('--year-to', type=int, default=None, dest='year_to')
    p5.add_argument('--limit', type=int, default=10)
    p5.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 6. kinnui-and-dm
    p6 = sub.add_parser('kinnui-and-dm', help='Deterministic: 65+ Ashkenazi Kinnui mapper, 6-digit Daitch-Mokotoff Soundex & Deceased-Grandparent analyzer')
    p6.add_argument('--given', default='', help='Optional given name (Hebrew, Yiddish kinnui, Slavic/German, or English)')
    p6.add_argument('--surname', default='', help='Optional surname (or comma-separated list) for 6-digit Daitch-Mokotoff Soundex')
    p6.add_argument('--grandparent-name', default='', dest='grandparent_name', help='Optional grandparent given name to check Deceased-Grandparent rule')
    p6.add_argument('--grandparent-alive', action='store_true', dest='grandparent_alive', help='Set if grandparent was alive when child was born')
    p6.add_argument('--list-all', action='store_true', dest='list_all', help='Output all 65+ Kinnui equivalence clusters')
    p6.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    # 7. route-ashkenazi-region
    p7 = sub.add_parser('route-ashkenazi-region', help='Deterministic: 7-region Ashkenazi archive, surname law, Revision List & trap router')
    p7.add_argument('--region', required=True, choices=list(ASHKENAZI_REGIONS.keys()))
    p7.add_argument('--town', default='')
    p7.add_argument('--year', type=int, default=None)
    p7.add_argument('--output', default='', help='Optional output JSON path (prints to stdout if omitted)')

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        'doew-vienna': cmd_doew_vienna,
        'holocaust-cz': cmd_holocaust_cz,
        'kramerius-cz': cmd_kramerius_cz,
        'shtetl-exonyms': cmd_shtetl_exonyms,
        'ia-yizkor-pale': cmd_ia_yizkor_pale,
        'kinnui-and-dm': cmd_kinnui_and_dm,
        'route-ashkenazi-region': cmd_route_ashkenazi_region,
    }
    try:
        result = handlers[args.cmd](args)
        write_output(result, args.output or None)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
