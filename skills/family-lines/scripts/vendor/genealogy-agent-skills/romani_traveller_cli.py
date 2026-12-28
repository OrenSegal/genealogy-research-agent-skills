#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Romani, Sinti, Romanichal, Kale, Irish Traveller (Minceir),
Scottish Traveller (Nawken), Manouche, and Gitano Genealogy.

Verified Live HTTP 200 Subcommands:
  doew-porajmos         Query Austria DÖW Opferdatenbank JSON API (Austrian Romani/Sinti Porajmos)
  holocaust-cz-romani   Query Holocaust.cz Victims Database (incl. CT I Lety u Písku Romani camp)
  uk-gazette-traveller  Query Official UK Gazettes (London, Edinburgh, Belfast, 1665-present) JSON API
  ia-romani-traveller   Query Internet Archive (JGLS 1888+, ethnography, robie abolition, fairgrounds)
  europeana-romani      Query Europeana v2 API (European Romani/Sinti/Manouche/Gitano archives)

Deterministic Methodology & Routing Tools:
  decode-naming-patterns  Expand Romani/Sinti/Traveller surnames, customary switching & occupation pivots
  route-community         Route archival research across 7 Romani, Sinti & Traveller communities

All HTTP requests enforce a cross-process fcntl 1 req/s rate limit (/tmp/romani_traveller_ratelimit.lock).
"""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import http.cookiejar
import json
import os
import re
import time
import unicodedata
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/romani_traveller_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'RomaniTravellerGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


def polite_wait() -> None:
    """Enforce a strict cross-process 1 req/s rate limit via fcntl file lock."""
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
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> str:
    """Fetch a URL using cross-process 1 req/s rate limiting and exponential backoff."""
    req_headers = {'User-Agent': USER_AGENT}
    if headers:
        req_headers.update(headers)

    for attempt in range(retries):
        polite_wait()
        req = urllib_request.Request(url, headers=req_headers)
        try:
            if opener is not None:
                with opener.open(req, timeout=timeout) as resp:
                    return resp.read().decode('utf-8', errors='replace')
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode('utf-8', errors='replace')
        except urllib_error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            body = ''
            try:
                body = exc.read().decode('utf-8', errors='replace')[:600]
            except OSError:
                body = str(exc.reason)
            raise RuntimeError(f'HTTP {exc.code} for {url}: {body}') from exc
        except urllib_error.URLError as exc:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error for {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def rate_limited_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 25) -> dict:
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    return json.loads(rate_limited_open(url, headers=hdrs, timeout=timeout))


def strip_tags(text: str | None) -> str:
    if not text:
        return ''
    s = re.sub(r'<script[^>]*>.*?</script>', ' ', text, flags=re.S | re.I)
    s = re.sub(r'<style[^>]*>.*?</style>', ' ', s, flags=re.S | re.I)
    s = re.sub(r'<br\s*/?>', ' | ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


def fold_ascii(s: str) -> str:
    return ''.join(
        ch for ch in unicodedata.normalize('NFKD', s) if not unicodedata.combining(ch)
    )


# ---------------------------------------------------------------------------
# 1. Live HTTP 200 API: Austria DÖW Opferdatenbank (Porajmos & Persecuted)
# ---------------------------------------------------------------------------

def _fetch_doew_detail(opener: urllib_request.OpenerDirector, detail_url: str) -> dict:
    raw = rate_limited_open(detail_url, opener=opener, timeout=20, retries=2)
    clean = re.sub(r'<script[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', raw, flags=re.S | re.I)
    lines = [
        re.sub(r'\s+', ' ', html_lib.unescape(line)).strip()
        for line in re.sub(r'<[^>]+>', '\n', clean).splitlines()
        if line.strip()
    ]
    info: dict[str, str] = {'url': detail_url}
    labels = {
        'Vorname': 'first_name',
        'Nachname': 'last_name',
        'Geburtstag': 'birth_date',
        'Geburtsort': 'birth_place',
        'Wohnort': 'last_residence',
        'Sterbedatum': 'death_date',
        'Sterbeort': 'death_place',
        'Quelle': 'source_collection',
    }
    for idx, line in enumerate(lines):
        if line in labels and idx + 1 < len(lines):
            val = lines[idx + 1]
            if val not in labels and val != 'Zurück zur Suche':
                info[labels[line]] = val
        elif line in ('Nicht überlebt', 'Überlebt'):
            info['survival_status'] = line
    return info


def cmd_doew_porajmos(args: argparse.Namespace) -> dict:
    if not any([args.lastname, args.firstname, args.birthplace, args.residence]):
        raise ValueError('Provide at least one of --lastname, --firstname, --birthplace, or --residence')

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
    init_url = 'https://www.doew.at/personensuche?' + urllib_parse.urlencode(init_params)
    rate_limited_open(init_url, opener=opener, timeout=25)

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
        'iDisplayLength': str(min(max(args.limit, 1), 100)),
        'sEcho': '1',
    }
    ajax_url = 'https://www.doew.at/ajaxsearch?' + urllib_parse.urlencode(ajax_params)
    data = json.loads(rate_limited_open(ajax_url, opener=opener, headers={'Accept': 'application/json'}))

    records = []
    for row in data.get('aaData') or []:
        if not isinstance(row, list) or len(row) < 6:
            continue
        doew_id = str(row[5] or '').strip()
        detail_url = f'https://www.doew.at/result?id={doew_id}&cat=1' if doew_id else ''
        rec: dict[str, object] = {
            'first_name': strip_tags(str(row[0] or '')),
            'last_name': strip_tags(str(row[1] or '')),
            'birth_date': strip_tags(str(row[2] or '')),
            'birth_place': strip_tags(str(row[3] or '')),
            'last_residence': strip_tags(str(row[4] or '')).strip(' |'),
            'doew_id': doew_id,
            'detail_url': detail_url,
        }
        records.append(rec)

    for rec in records[: max(0, args.fetch_details)]:
        durl = str(rec.get('detail_url') or '')
        if not durl:
            continue
        try:
            rec['details'] = _fetch_doew_detail(opener, durl)
        except Exception as exc:
            rec['details_error'] = str(exc)

    return {
        'source': 'DÖW Austria Opferdatenbank JSON API (Austrian Romani/Sinti Porajmos, Lackenbach, Gestapo & Shoah)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': {k: v for k, v in ajax_params.items() if k in ('lastname', 'firstname', 'birthplace', 'residence') and v},
        'total_records': int(data.get('iTotalDisplayRecords') or len(records)),
        'returned': len(records),
        'records': records,
        'methodology_note': (
            'Austrian Romani/Sinti victims (especially from Burgenland, Vienna & Lackenbach) often appear under '
            'Politisch Verfolgte / Gestapo / Shoah. Test both paternal & maternal surnames (e.g. Stojka, Horvath, Sarközi).'
        ),
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP 200 Portal: Holocaust.cz Victims Database (incl. Lety u Písku)
# ---------------------------------------------------------------------------

HOLOCAUST_CZ_CAMPS = {
    'all': '',
    'lety': '8',        # CT I Lety u Písku (Romani internment camp)
    'auschwitz': '15',  # Auschwitz
    'terezin': '22',    # Terezín (Ghetto)
    'mauthausen': '13',
    'dachau': '4',
    'buchenwald': '3',
    'lodz': '9',
}


def _fetch_holocaust_cz_detail(url: str, name: str) -> dict:
    raw = rate_limited_open(url, timeout=25)
    idx = raw.find(name)
    idx2 = raw.find(name, idx + len(name)) if idx != -1 else -1
    chunk = raw[idx2: idx2 + 3800] if idx2 != -1 else raw[len(raw) // 3: len(raw) // 3 + 3800]
    chunk = re.sub(r'<script[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', chunk, flags=re.S | re.I)
    lines = [
        re.sub(r'\s+', ' ', html_lib.unescape(line)).strip()
        for line in re.sub(r'<[^>]+>', '\n', chunk).splitlines()
        if line.strip()
    ]
    info: dict[str, object] = {'url': url, 'transports': [], 'imprisonment_places': []}
    for line in lines[:30]:
        if line.lower().startswith('related documents') or line == 'Print':
            break
        if line.startswith('Born '):
            info['birth'] = line.replace('Born ', '', 1).strip()
        elif line.startswith('Place of imprisonment:'):
            info['imprisonment_places'].append(line.split(':', 1)[1].strip())
        elif line.startswith('Last residence before deportation:'):
            info['last_residence'] = line.split(':', 1)[1].strip()
        elif line.startswith('Address/place of registration'):
            info['protectorate_address'] = line.split(':', 1)[1].strip()
        elif line.startswith('Transport '):
            info['transports'].append(line.replace('\xa0', ' '))
        elif line.startswith('Murdered') or line.startswith('Died') or line in ('Survived', 'Perished'):
            info['fate'] = line
    return info


def cmd_holocaust_cz_romani(args: argparse.Namespace) -> dict:
    if not any([args.surname, args.firstname, args.birthplace, args.residence]) and args.camp == 'all':
        raise ValueError('Provide at least one search filter (--surname, --firstname, --birthplace, --residence, or --camp)')

    params: list[tuple[str, str]] = [
        ('searchFirstname', args.firstname or ''),
        ('searchSurname', args.surname or ''),
        ('searchPlaceBirth', args.birthplace or ''),
        ('searchPlaceLast', args.residence or ''),
        ('searchSubmit', 'Search'),
    ]
    camp_id = HOLOCAUST_CZ_CAMPS[args.camp]
    if camp_id:
        params.append(('searchImprisonmentPlaces[]', camp_id))

    url = 'https://www.holocaust.cz/en/database-of-victims/?' + urllib_parse.urlencode(params)
    page = rate_limited_open(url, timeout=25)

    res_idx = page.find('Search result')
    if res_idx == -1:
        raise RuntimeError('Unexpected Holocaust.cz HTML layout: "Search result" heading not found')

    end_idx = page.find('<script', res_idx)
    res_block = page[res_idx:end_idx] if end_idx != -1 else page[res_idx:res_idx + 25000]

    m_found = re.search(r'<p>\s*Found:\s*(\d+)\s*</p>', res_block, re.I)
    total_found = int(m_found.group(1)) if m_found else 0

    records: list[dict[str, object]] = []
    for m in re.finditer(r'<div class="victims-wrapper">(.*?)</div>', res_block, re.S | re.I):
        card = m.group(1)
        m_link = re.search(
            r'<p>.*?<a href="(https://www\.holocaust\.cz/en/database-of-victims/victim/[^"]+)"[^>]*>(.*?)</a>(.*?)</p>',
            card,
            re.S | re.I,
        )
        if not m_link:
            continue
        detail_url = m_link.group(1)
        name = strip_tags(m_link.group(2))
        summary_lines = [
            strip_tags(part)
            for part in re.split(r'<br\s*/?>', m_link.group(3), flags=re.I)
            if strip_tags(part)
        ]
        rec: dict[str, object] = {
            'name': name,
            'detail_url': detail_url,
            'summary': summary_lines,
        }
        for line in summary_lines:
            if line.startswith('Born '):
                rec['birth'] = line[5:].rstrip('.')
            elif line.startswith(('Murdered', 'Died', 'Perished', 'Survived')):
                rec['fate'] = line.rstrip('.')
        records.append(rec)
        if len(records) >= args.limit:
            break

    for rec in records[: max(0, args.fetch_details)]:
        try:
            rec['details'] = _fetch_holocaust_cz_detail(str(rec['detail_url']), str(rec['name']))
        except Exception as exc:
            rec['details_error'] = str(exc)

    return {
        'source': 'Holocaust.cz Victims Database — Institut Terezínské iniciativy (includes Czech/Moravian Romani & Sinti victims)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'camp_filter': args.camp,
        'query': {
            'surname': args.surname,
            'firstname': args.firstname,
            'birthplace': args.birthplace,
            'residence': args.residence,
        },
        'search_url': url,
        'total_found': total_found,
        'returned': len(records),
        'records': records,
        'coverage_note': (
            'The Romani section on Holocaust.cz covers victims from the territory of the Czech Republic murdered during '
            'Nazi persecution (notably CT I Lety u Písku, camp id 8). It does NOT list survivors or Hodonín-only records '
            'in the same filter; pair with Museum of Romani Culture (Brno) and methodology PDF: '
            'https://c.holocaust.cz/files/old/pdfs/TheDatabaseofVictimsoftheNaziPersecutionofGypsies.pdf'
        ),
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: Official UK Gazettes (London, Edinburgh, Belfast)
# ---------------------------------------------------------------------------

def cmd_uk_gazette_traveller(args: argparse.Namespace) -> dict:
    ed_map = {'all': '', 'london': 'London', 'edinburgh': 'Edinburgh', 'belfast': 'Belfast'}
    query_text = args.query.strip()
    topic_terms = {
        'all': '',
        'hawker-fairground': 'hawker OR showman OR fairground OR caravan',
        'deceased-estates': 'deceased',
        'military': 'regiment OR militia OR medal',
        'insolvency': 'bankrupt OR insolvency',
    }
    extra = topic_terms[args.topic]
    if extra and not any(tok in query_text.lower() for tok in ('hawker', 'showman', 'fairground', 'deceased', 'bankrupt')):
        query_text = f'{query_text} ({extra})' if ' OR ' in extra else f'{query_text} {extra}'

    params: dict[str, str] = {
        'text': query_text,
        'results-page-size': str(min(max(args.limit, 1), 100)),
        'results-page': str(max(args.page, 1)),
    }
    if ed_map[args.edition]:
        params['edition'] = ed_map[args.edition]
    if args.start_year:
        params['start-publish-date'] = f'{args.start_year:04d}-01-01'
    if args.end_year:
        params['end-publish-date'] = f'{args.end_year:04d}-12-31'

    url = 'https://www.thegazette.co.uk/all-notices/notice/data.json?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    entries = raw.get('entry') or []
    if isinstance(entries, dict):
        entries = [entries]

    records = []
    for e in entries[: args.limit]:
        links = e.get('link') or []
        if isinstance(links, dict):
            links = [links]
        pdf_url = ''
        html_url = ''
        for lk in links:
            href = lk.get('@href', '')
            if href.endswith('.pdf') and not pdf_url:
                pdf_url = href if href.startswith('http') else f'https://www.thegazette.co.uk{href}'
            elif 'notice' in href and not href.endswith('.json') and not html_url:
                html_url = href if href.startswith('http') else f'https://www.thegazette.co.uk{href}'
        records.append({
            'id': e.get('id'),
            'title': e.get('title'),
            'published': e.get('published'),
            'html_url': html_url or e.get('id'),
            'pdf_url': pdf_url,
            'snippet': strip_tags(e.get('content'))[:600],
        })

    return {
        'source': 'The Gazette (Official London, Edinburgh & Belfast Gazettes, 1665-present)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'query': query_text,
        'edition': args.edition,
        'topic': args.topic,
        'total_found': int(raw.get('f:total') or len(records)),
        'page': args.page,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Internet Archive (JGLS, Ethnography, Robie, Showmen)
# ---------------------------------------------------------------------------

IA_SCOPE_FILTERS = {
    'all': '("Journal of the Gypsy Lore Society" OR "Gypsy Lore" OR Romani OR Romanichal OR "Irish Travellers" OR Tinkers OR Manouche OR Gitano OR (Wallachia AND slavery) OR (Moldavia AND slavery) OR "Showmen\'s Guild" OR fairground) AND mediatype:texts',
    'jgls': '"Journal of the Gypsy Lore Society" AND mediatype:texts',
    'ethnography': '("Gypsy Lore" OR "Romany" OR "Gypsies" OR "Tinkers" OR "Travellers") AND mediatype:texts',
    'robie-romania': '(Wallachia OR Moldavia OR Romania OR "Principautés" OR Valahia OR Moldova) AND (slavery OR esclavage OR robie OR emancipation OR tsiganes OR tziganes OR gypsies) AND mediatype:texts',
    'fairground-showmen': '("Showmen\'s Guild" OR "fairground" OR "World\'s Fair" OR "travelling showmen" OR "licensed hawker") AND (England OR Britain OR Ireland OR Scotland OR British) AND mediatype:texts',
}


def cmd_ia_romani_traveller(args: argparse.Namespace) -> dict:
    scope_expr = IA_SCOPE_FILTERS[args.scope]
    user_q = (args.query or '').strip()
    if user_q:
        q_expr = f'({user_q}) AND {scope_expr}'
    else:
        q_expr = scope_expr

    if args.year_from and args.year_to:
        q_expr += f' AND year:[{args.year_from} TO {args.year_to}]'
    elif args.year_from:
        q_expr += f' AND year:[{args.year_from} TO 2026]'
    elif args.year_to:
        q_expr += f' AND year:[1500 TO {args.year_to}]'

    params: list[tuple[str, str]] = [
        ('q', q_expr),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'year'),
        ('fl[]', 'mediatype'),
        ('fl[]', 'downloads'),
        ('rows', str(min(max(args.limit, 1), 50))),
        ('page', str(max(args.page, 1))),
        ('output', 'json'),
    ]
    url = 'https://archive.org/advancedsearch.php?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    resp = raw.get('response', {})

    records = []
    for doc in resp.get('docs') or []:
        ident = doc.get('identifier', '')
        records.append({
            'identifier': ident,
            'title': doc.get('title'),
            'creator': doc.get('creator'),
            'year': doc.get('year'),
            'mediatype': doc.get('mediatype'),
            'downloads': doc.get('downloads'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })

    return {
        'source': 'Internet Archive Advanced Search (JGLS 1888+, Romani/Traveller Ethnography, Romanian Robie & Fairground Texts)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'scope': args.scope,
        'query': q_expr,
        'query_url': url,
        'total_found': int(resp.get('numFound') or len(records)),
        'returned': len(records),
        'records': records,
        'caveat': (
            '19th- and early-20th-century ethnography (incl. JGLS) contains authentic pedigrees & family lists alongside '
            'dated Victorian/Edwardian racialized terminology ("Gypsy", "Tinker"). Extract vital & circuit facts critically.'
        ),
    }


# ---------------------------------------------------------------------------
# 5. Live HTTP 200 API: Europeana v2 Search API
# ---------------------------------------------------------------------------

def cmd_europeana_romani(args: argparse.Namespace) -> dict:
    wskey = os.environ.get('EUROPEANA_API_KEY') or 'api2demo'
    params: list[tuple[str, str]] = [
        ('wskey', wskey),
        ('query', args.query.strip()),
        ('rows', str(min(max(args.limit, 1), 50))),
        ('start', str(max(args.start, 1))),
    ]
    if args.country:
        params.append(('qf', f'COUNTRY:{args.country.strip().lower()}'))
    if args.media_type != 'all':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = 'https://api.europeana.eu/record/v2/search.json?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    if not raw.get('success', True):
        raise RuntimeError(f'Europeana API returned error: {raw}')

    records = []
    for it in raw.get('items') or []:
        titles = it.get('title') or []
        title = titles[0] if isinstance(titles, list) and titles else str(titles)
        previews = it.get('edmPreview') or []
        shown_at = it.get('edmIsShownAt') or []
        records.append({
            'id': it.get('id'),
            'title': title,
            'creator': it.get('dcCreator') or [],
            'country': it.get('country') or [],
            'year': it.get('year') or [],
            'type': it.get('type'),
            'data_provider': it.get('dataProvider') or [],
            'europeana_url': it.get('guid') or (f"https://www.europeana.eu/item{it.get('id', '')}" if it.get('id') else ''),
            'source_url': shown_at[0] if isinstance(shown_at, list) and shown_at else '',
            'preview_url': previews[0] if isinstance(previews, list) and previews else '',
        })

    return {
        'source': 'Europeana v2 Search API (European Romani, Sinti, Manouche, Gitano & Traveller Archives)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': args.query.strip(),
        'country_filter': args.country or None,
        'media_type': args.media_type,
        'total_results': int(raw.get('totalResults') or len(records)),
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 6. Deterministic Tool: decode-naming-patterns
# ---------------------------------------------------------------------------

SURNAME_CLUSTERS = {
    'boswell': {
        'groups': ['uk-romanichal-kale', 'americas-romani-diaspora'],
        'variants': ['Boswell', 'Bozwell', 'Boswel', 'Bosville', 'Bosswell', 'Bozel'],
        'circuits': 'East Midlands, Yorkshire, Kent hop-fields, North Wales (Welsh Kale Boswell marriages), US Midwest/Ohio.',
        'notes': 'One of the oldest documented English Romanichal surnames (17th-18th c.); extensive pedigrees in JGLS and RTFHS.',
    },
    'hearn': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Hearn', 'Herne', 'Hearne', 'Hern', 'Heron', 'Ahern'],
        'circuits': 'Home Counties, Buckinghamshire, Oxfordshire, Berkshire, Kent, London.',
        'notes': 'Watch for silent/dropped initial H- in Victorian censuses ("Earn"/"Eorn") and Hearn<->Herne switching across siblings.',
    },
    'herne': {'alias_of': 'hearn'},
    'lee': {
        'groups': ['uk-romanichal-kale', 'americas-romani-diaspora'],
        'variants': ['Lee', 'Lea', 'Leigh', 'Ley'],
        'circuits': 'Southern England, Hampshire/New Forest, Surrey, Kent, East Anglia, Midlands, US South.',
        'notes': 'Ultra-common English surname: NEVER assume a Lee entry is Romanichal without corroborating occupation/abode (hawker/tent/van) & FAN-club witness surnames.',
    },
    'smith': {
        'groups': ['uk-romanichal-kale', 'sinti-central-euro'],
        'variants': ['Smith', 'Smyth', 'Smythe', 'Petulengro'],
        'circuits': 'All England & Wales; in Anglo-Romani lore, Smith translates Romani Petulengro ("horseshoe-maker/smith").',
        'notes': 'Like Lee/Cooper/Gray, surname-only searches flood with non-Romani matches; filter strictly by occupation, abode (van/tent/common), and spouse/witness surnames.',
    },
    'lovel': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Lovel', 'Lovell', 'Lovil', 'Lavelle'],
        'circuits': 'Midlands, Oxfordshire, Wiltshire, Dorset, Somerset, East Anglia.',
        'notes': 'Frequently pairs with Boswell, Draper, and Lee families at seasonal fairs and hop-pickings.',
    },
    'lovell': {'alias_of': 'lovel'},
    'stanley': {
        'groups': ['uk-romanichal-kale', 'americas-romani-diaspora'],
        'variants': ['Stanley', 'Stanly', 'Standley'],
        'circuits': 'Hampshire, New Forest, Sussex, Kent, Midlands, US (incl. Dayton/Ohio & Southern US Romanichal lines).',
        'notes': 'Often intermarried with Cooper, Lee, and Broadway families; verify via occupation & caravan/tent census schedules.',
    },
    'cooper': {
        'groups': ['uk-romanichal-kale', 'americas-romani-diaspora'],
        'variants': ['Cooper', 'Couper', 'Cowper'],
        'circuits': 'Home Counties, East Anglia, Hampshire, Midlands, US.',
        'notes': 'Trade surname (barrel/tub maker); pair with horse-dealing/hawker/tent census clues and FAN-club witnesses.',
    },
    'buckley': {
        'groups': ['uk-romanichal-kale', 'irish-scottish-traveller'],
        'variants': ['Buckley', 'Buckly', 'Bulkley'],
        'circuits': 'Somerset, Devon, South West England, Wales, Ireland (Munster/Leinster).',
        'notes': 'Appears in both West Country Romanichal and Irish lines; check 1851-1911 census birthplace + occupation.',
    },
    'draper': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Draper', 'Drapier'],
        'circuits': 'Berkshire, Oxfordshire, Buckinghamshire, Midlands, Kent.',
        'notes': 'Distinctive English Romanichal cluster intermarried with Lovel, Boswell, and Loveridge.',
    },
    'loveridge': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Loveridge', 'Loveredge', 'Loverage', 'Lovridge', 'Leveridge'],
        'circuits': 'West Country (Devon, Somerset, Dorset, Herefordshire), Wales, Midlands.',
        'notes': 'Classic West Country Romanichal & basket-maker/hawker lineage; watch for Loveridge<->Leveridge clerk drift.',
    },
    'brazil': {
        'groups': ['uk-romanichal-kale', 'irish-scottish-traveller'],
        'variants': ['Brazil', 'Brazell', 'Brazill', 'Brazzel', 'Brassil'],
        'circuits': 'London, Essex, Hertfordshire, Kent, and Midlands; also Irish surname Ó Breasail.',
        'notes': 'Prominent in London/Home Counties Romanichal & showmen directories; check horse-dealer/licensed-hawker records.',
    },
    'chilcott': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Chilcott', 'Chilcot', 'Chillcott', 'Chilcut'],
        'circuits': 'Somerset, Devon, Gloucestershire, South Wales.',
        'notes': 'West Country / Bristol Channel circuit; often in tinware, basket-making, and fairgrounds.',
    },
    'wood': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Wood', 'Woods'],
        'circuits': 'North & Mid Wales (Welsh Kale — descendants of Abram Wood, c.1700-1799), Shropshire, Cheshire, Lancashire.',
        'notes': 'Welsh Kale harpists/fiddlers/hawkers; check Welsh parish books (sometimes bilingual Welsh/English) & NLW probates.',
    },
    'price': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Price', 'Pryce', 'Prys'],
        'circuits': 'Wales, Herefordshire, Shropshire, West Midlands.',
        'notes': 'Note Welsh patronymic origin (ap Rhys); among Welsh Kale, intermarried heavily with Wood, Lovell, and Roberts.',
    },
    'gray': {
        'groups': ['uk-romanichal-kale'],
        'variants': ['Gray', 'Grey'],
        'circuits': 'East Anglia (Norfolk, Suffolk, Cambridgeshire, Essex), Yorkshire.',
        'notes': 'East Anglian Romanichal cluster; cross-check against Smith, Boswell, and Shaw families.',
    },
    'ward': {
        'groups': ['irish-scottish-traveller', 'uk-romanichal-kale'],
        'variants': ['Ward', 'Warde', 'Mac an Bhaird'],
        'circuits': 'Galway, Roscommon, Mayo, Offaly, Dublin, UK Irish Traveller diaspora.',
        'notes': 'One of the core Irish Traveller (Mincéir) surnames; check 1901/1911 Ireland census by tinman/tinsmith/encampment.',
    },
    'mcdonagh': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['McDonagh', 'MacDonagh', 'McDonough', 'McDonaugh', 'Donoghue'],
        'circuits': 'Galway, Mayo, Sligo, Clare, Tipperary, Midlands, England/US.',
        'notes': 'Frequently spelled McDonough in UK/US records and McDonagh in Ireland; check Petty Sessions & Roman Catholic baptisms.',
    },
    'maughan': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Maughan', 'Maugham', 'Mahon', 'Mahan'],
        'circuits': 'Mayo, Galway, Roscommon, Sligo, Dublin, UK.',
        'notes': 'Watch for Maughan <-> Mahon phonetic conflation by English/Irish clerks.',
    },
    'joyce': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Joyce', 'Joice', 'Seoighe'],
        'circuits': 'Galway (Connemara), Mayo, Tipperary, Limerick, UK.',
        'notes': 'Prominent West-of-Ireland Traveller family; check Ballinasloe Horse Fair circuit parishes.',
    },
    'mongans': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Mongans', 'Mongan', 'Mungon', 'Mungons', 'Mangan'],
        'circuits': 'Midlands (Offaly, Westmeath, Longford), Galway, Dublin, UK.',
        'notes': 'Final -s often drops or shifts (Mongan <-> Mongans <-> Mangan) between civil births and 1901/1911 census returns.',
    },
    'mongan': {'alias_of': 'mongans'},
    'connors': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Connors', 'Connor', "O'Connor", "O'Conor", 'Conners'],
        'circuits': 'Munster (Cork, Kerry, Limerick, Tipperary), Wexford, Midlands, UK, US.',
        'notes': 'Drop/restore O\' prefix and final -s across IrishGenealogy.ie and UK GRO.',
    },
    'stokes': {
        'groups': ['irish-scottish-traveller', 'uk-romanichal-kale'],
        'variants': ['Stokes', 'Stoakes', 'Stoaks'],
        'circuits': 'Tipperary, Limerick, Clare, Waterford, Dublin, and England/Wales.',
        'notes': 'Bridges both Irish Traveller (Munster/Midlands) and English/Welsh lines; check birthplace county to separate.',
    },
    'sherlock': {
        'groups': ['irish-scottish-traveller', 'americas-romani-diaspora'],
        'variants': ['Sherlock', 'Scurlock'],
        'circuits': 'Offaly, Westmeath, Meath, Dublin, and US Irish Traveller communities (Georgia/South Carolina/Texas).',
        'notes': 'Important bridge surname into the 19th-century US Southern Irish Traveller migration.',
    },
    'furey': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Furey', 'Fury', 'Fuery', 'Feore'],
        'circuits': 'Roscommon, Galway, Sligo, Leinster, Scotland, England.',
        'notes': 'Famous Irish Traveller musical/uilleann-piping surname (Finbar/Ted Furey tradition); trace across Roscommon/Leinster.',
    },
    'delaney': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Delaney', 'Delany', 'Dulany', 'O\'Dubhslaine'],
        'circuits': 'Laois, Kilkenny, Offaly, Tipperary, Dublin, UK.',
        'notes': 'Drop -e- in pre-1900 registers (Delany).',
    },
    'reilly': {
        'groups': ['irish-scottish-traveller', 'americas-romani-diaspora'],
        'variants': ['Reilly', 'Riley', 'O\'Reilly', 'Reily', 'Ryley'],
        'circuits': 'Cavan, Longford, Westmeath, Midlands, UK, and US Southern Irish Traveller communities (spelled Riley).',
        'notes': 'US Irish Traveller lines almost universally shifted Reilly -> Riley.',
    },
    'riley': {'alias_of': 'reilly'},
    'williamson': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Williamson', 'MacWilliam'],
        'circuits': 'Scottish Highlands & Lowlands (Argyll, Perthshire, Aberdeenshire, Borders) — Scottish Traveller (Nawken).',
        'notes': 'Core Scottish Traveller lineage (e.g., Duncan Williamson oral-history archive at School of Scottish Studies, Edinburgh).',
    },
    'stewart': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['Stewart', 'Stuart', 'Steuart'],
        'circuits': 'Perthshire (Blairgowrie/Alyth berry-picking circuits), Aberdeenshire, Angus, Fife, Highlands (Scottish Nawken).',
        'notes': 'Classic Scottish Traveller (Nawken) cluster; pair with ScotlandsPeople "tinker/hawker/traveller" & School of Scottish Studies.',
    },
    'macphee': {
        'groups': ['irish-scottish-traveller'],
        'variants': ['MacPhee', 'McPhee', 'MacFee', 'McFee', 'MacPhie', 'McPhie'],
        'circuits': 'Highlands, Argyll, Inverness-shire, Perthshire, Glasgow, Lowland Scotland.',
        'notes': 'Historic Scottish Traveller (Nawken) family; search both Mac- and Mc- and -Phee/-Fee/-Phie in ScotlandsPeople.',
    },
    'mcphee': {'alias_of': 'macphee'},
    'stojka': {
        'groups': ['sinti-central-euro', 'eastern-euro-vlax-romani'],
        'variants': ['Stojka', 'Stoica', 'Stojko', 'Stoyka', 'Stojková'],
        'circuits': 'Austria (Burgenland, Vienna), Hungary, Slovakia, Romania (Lovari/Kalderash/Burgenland-Roma).',
        'notes': 'Major Lovari/Burgenland-Roma lineage documented heavily in DÖW Austria (Lackenbach) and Auschwitz Zigeunerfamilienlager.',
    },
    'horvath': {
        'groups': ['sinti-central-euro', 'eastern-euro-vlax-romani'],
        'variants': ['Horvath', 'Horváth', 'Horvat', 'Horváthová', 'Horváthné', 'Chorvat'],
        'circuits': 'Burgenland (Austria), Western Hungary, Slovakia, Czechia, Croatia-Slovenia borderlands.',
        'notes': 'One of the most frequent Romani surnames in the former Kingdom of Hungary & Burgenland; remember Hungarian surname-first order!',
    },
    'sarkozi': {
        'groups': ['sinti-central-euro', 'eastern-euro-vlax-romani'],
        'variants': ['Sarközi', 'Sárközi', 'Sarkozy', 'Sarközy', 'Sárköziné', 'Sárköziová'],
        'circuits': 'Burgenland (Austria), Hungary, Slovakia.',
        'notes': 'Test both ö and o, z and y endings in DÖW Austria and Hungarian/Slovakian archives.',
    },
    'reinhardt': {
        'groups': ['sinti-central-euro', 'french-manouche'],
        'variants': ['Reinhardt', 'Reinhard', 'Reinhart'],
        'circuits': 'Germany (Rhineland, Bavaria, Baden-Württemberg), Alsace-Lorraine, France (Manouche), Belgium, Austria.',
        'notes': 'Core German Sinti & Alsatian/French Manouche surname; check Arolsen, Heidelberg Centre, and French Series M Carnets.',
    },
    'winterstein': {
        'groups': ['sinti-central-euro', 'french-manouche'],
        'variants': ['Winterstein', 'Wintersteyn'],
        'circuits': 'Bavaria, Franconia, Bohemia/Sudetenland, Alsace, France (Manouche).',
        'notes': 'Key Sinti/Manouche surname bridging South Germany, Bohemia, and France.',
    },
    'rose': {
        'groups': ['sinti-central-euro'],
        'variants': ['Rose', 'Rosé', 'Roose'],
        'circuits': 'Germany (Baden, Württemberg, Prussia/Silesia), Austria.',
        'notes': 'Prominent German Sinti lineage; corroborating birthplaces & Bundesarchiv R 165/Arolsen records distinguish from non-Sinti Rose families.',
    },
    'weiss': {
        'groups': ['sinti-central-euro', 'french-manouche'],
        'variants': ['Weiss', 'Weiß', 'Weis', 'Weisz', 'Weiszová'],
        'circuits': 'Germany, Alsace, Austria, Hungary, Czechia, France.',
        'notes': 'Shared by German Sinti, Hungarian Romungro, and Ashkenazi families — always anchor by religion, occupation, and camp/police register.',
    },
    'metzbach': {
        'groups': ['sinti-central-euro'],
        'variants': ['Metzbach', 'Mätzbach', 'Metzpach'],
        'circuits': 'Central Germany, Rhineland, Prussia.',
        'notes': 'German Sinti surname documented in pre-war police "Zigeunerzentrale" (Munich/Berlin) & Arolsen records.',
    },
    'kovacs': {
        'groups': ['eastern-euro-vlax-romani', 'sinti-central-euro'],
        'variants': ['Kovács', 'Kovacs', 'Kováč', 'Kovach', 'Kováčová', 'Kovácsné'],
        'circuits': 'Hungary, Slovakia, Transylvania, Subcarpathian Rus, Vojvodina.',
        'notes': 'Occupational surname ("smith/blacksmith") common across Romungro and Vlax Romani groups in the Carpathian Basin.',
    },
    'lakatos': {
        'groups': ['eastern-euro-vlax-romani', 'sinti-central-euro'],
        'variants': ['Lakatos', 'Lakatoš', 'Lakatosh', 'Lakatošová', 'Lakatosné'],
        'circuits': 'Hungary, Eastern Slovakia, Transylvania, Subcarpathia, Banat.',
        'notes': 'Occupational surname ("locksmith"), very high marker in Hungarian/Slovak/Transylvanian Romani registers.',
    },
    'rostas': {
        'groups': ['eastern-euro-vlax-romani'],
        'variants': ['Rostás', 'Rostas', 'Rostáš', 'Rostášová'],
        'circuits': 'Hungary, Transylvania (Bihor/Cluj/Satu Mare), Eastern Slovakia.',
        'notes': 'Occupational ("sieve-maker"); classic Vlax/Hungarian Romani surname.',
    },
    'ruzicka': {
        'groups': ['sinti-central-euro'],
        'variants': ['Růžička', 'Ruzicka', 'Růžičková', 'Rosicka', 'Ruzitschka'],
        'circuits': 'Bohemia, Moravia (Czech/Moravian Roma — e.g. 60+ victims in Lety u Písku on Holocaust.cz!).',
        'notes': 'One of the largest Czech/Moravian Romani kinship networks in Lety u Písku & Auschwitz B-IIe; test both Růžička and feminine Růžičková.',
    },
    'daniel': {
        'groups': ['sinti-central-euro'],
        'variants': ['Daniel', 'Danielová', 'Danyel'],
        'circuits': 'Bohemia, Moravia, Slovakia, Austria.',
        'notes': 'Prominent Moravian/Bohemian Romani surname (Holomek/Daniel/Růžička/Ištván network); documented in Lety/Hodonín & Brno Museum.',
    },
    'banga': {
        'groups': ['eastern-euro-vlax-romani', 'sinti-central-euro'],
        'variants': ['Banga', 'Bangó', 'Bango', 'Bangová', 'Bangóné'],
        'circuits': 'Slovakia, Hungary, Czechia.',
        'notes': 'Common Slovak/Hungarian Romani musician & craft surname.',
    },
    'kwiek': {
        'groups': ['eastern-euro-vlax-romani', 'americas-romani-diaspora'],
        'variants': ['Kwiek', 'Kwik', 'Kwek', 'Kwieck'],
        'circuits': 'Poland, Romania/Moldavia, Germany, France, UK, US, Brazil, Argentina (Kalderash Vlax Romani).',
        'notes': 'Iconic Kalderash Vlax Romani vitsa/dynastic surname; note that external civil passports sometimes recorded Kalderash men under different civil names while internal kris/community knew them as Kwiek.',
    },
}

OCCUPATION_PIVOTS = {
    'uk-romanichal-kale': {
        'census_occupations': [
            'licensed hawker', 'hawker', 'pedlar', 'peddler',
            'tinman', 'tinker', 'tinsmith', 'brazier',
            'chair bottomer', 'chair mender', 'rush bottomer',
            'basket maker', 'peg maker', 'clothes peg maker',
            'horse dealer', 'horsebreaker', 'knacker',
            'traveller', 'travelling musician', 'showman', 'grindstone / knife grinder',
        ],
        'census_abodes': [
            'living in tent', 'tent', 'van', 'living in van', 'caravan',
            'waggon', 'wagon', 'covered cart', 'travelling van',
            'barn', 'shed', 'common', 'green', 'roadside', 'encampment',
        ],
        'search_strategy': (
            'On 1841–1921 England/Wales & Scotland censuses, search by OCCUPATION + COUNTY (or Registration District) '
            'AND inspect the special end-of-enumeration-district pages labeled "Persons in Barns, Sheds, Tents, Vans, or Open Air" '
            'where clerks often recorded households whose surnames were misheard or omitted!'
        ),
    },
    'irish-scottish-traveller': {
        'census_occupations': [
            'tinman', 'tinker', 'tinsmith', 'whitesmith',
            'pedlar', 'hawker', 'licensed hawker',
            'chimney sweep', 'sweep',
            'horse dealer', 'horse clipper',
            'basket maker', 'horn spoon maker', 'pipers / travelling piper',
            'traveller', 'tramping', 'rag and bone gatherer',
        ],
        'census_abodes': [
            'tent', 'encampment', 'van', 'caravan', 'camp',
            'outhouse', 'barn', 'roadside', 'lodging house',
        ],
        'search_strategy': (
            'On 1901 & 1911 National Archives of Ireland Censuses (free online), keyword-search the Occupation field for '
            '"tinman", "tinsmith", "pedlar", "chimney sweep", or "hawker", and Form B1/House & Building Returns for '
            '"tent", "van", or "encampment". Also search Scottish censuses for "tinker" / "hawker" in Perthshire (berry circuits), '
            'Argyll, and Aberdeenshire.'
        ),
    },
    'sinti-central-euro': {
        'census_occupations': [
            'Musiker / Kapellmeister', 'Pferdehändler (horse dealer)', 'Korbmacher (basket maker)',
            'Schirmmacher / Schirmflicker (umbrella mender)', 'Scherenschleifer (knife grinder)',
            'Kesselflicker / Kupferschmied (coppersmith)', 'Schausteller (showman)', 'Hausierer (peddler)',
        ],
        'census_abodes': ['Wohnwagen (living wagon)', 'Baracke', 'Lager', 'Zigeunerlager (coerced police term)'],
        'search_strategy': (
            'In Austrian, German & Czech records, search parish baptisms & municipal Meldezettel alongside trade/itinerant '
            'permits (Wandergewerbeschein) and police registration lists.'
        ),
    },
    'eastern-euro-vlax-romani': {
        'census_occupations': [
            'Coppersmith / Calderaro / Kalderash (kazandžija, rézműves)',
            'Blacksmith / Fierar / Kovács', 'Locksmith / Lakatos',
            'Musician / Lăutar / Muzikant', 'Sieve-maker / Rostás / Ciurar',
            'Bear-leader / Ursar', 'Brickmaker / Cărămidar', 'Horse trader / Lovar',
        ],
        'census_abodes': ['Șatră / Tábor (camp)', 'Mahala / Margine (edge of village)', 'Caravan / Wagon'],
        'search_strategy': (
            'Vlax Romani sub-group (vitsa) names literally encode ancestral crafts (Kalderash = kettle/coppersmith, '
            'Ursari = bear-trainers, Churari = sieve-makers, Lovari = horse-traders). Pair craft + Hungarian/Romanian/Slavic '
            'surname translations (e.g., Kovács <-> Kovach <-> Fieraru <-> Smith).'
        ),
    },
    'french-manouche-voyageurs': {
        'census_occupations': [
            'Vannier (basket maker)', 'Rémouleur (knife grinder)', 'Chaudronnier / Étameur (coppersmith/tinker)',
            'Forain / Saltimbanque (fairground worker/acrobat)', 'Marchand ambulant / Colporteur (itinerant peddler)',
            'Chiffonnier', 'Musicien',
        ],
        'census_abodes': ['Roulotte (caravan)', 'Voiture', 'Nomade / Sans domicile fixe (administrative label)'],
        'search_strategy': (
            'Pivot directly to French Archives Départementales Series M (1912 Carnet Anthropométrique des Nomades) '
            'and 1940–1946 internment camp registers (Montreuil-Bellay, Jargeau, Saliers, Rivesaltes).'
        ),
    },
    'spanish-gitano': {
        'census_occupations': [
            'Herrero / Fraguero (blacksmith)', 'Esquilador (shearer)', 'Chalán / Tratante de ganado (livestock/horse trader)',
            'Canastero (basket maker)', 'Cantaor / Tocaor (flamenco artist)', 'Vendedor ambulante',
        ],
        'census_abodes': ['Cueva / Barrio', 'Cuadrilla / De paso'],
        'search_strategy': (
            'Search PARES for 1749 Gran Redada and 1783 Pragmática Sanction padrón lists; in local parishes, watch for '
            'administrative tags ("gitano", "castellano nuevo", "avecindado") and both paternal + maternal apellidos.'
        ),
    },
}

GROUP_RULES = {
    'sinti-central-euro': {
        'title': 'Central European Sinti & Burgenland/Czech/Slovak Roma',
        'dual_naming': 'Families frequently maintained an internal Sinti/Romani given name or family nickname alongside a civil Christian baptismal name; police/RHF files sometimes record "genannt" (alias / "called...").',
        'customary_switching': 'Where Austrian/German/Czech authorities refused or delayed civil marriage permits for itinerant families, children often took the MOTHER\'S surname at baptism, then switched to the FATHER\'S surname after later legitimation — producing siblings with two surnames!',
        'vitsa_or_kinship': 'Sinti groups (Estraxaria, Lalleri, Gadjkene Sinti, Piemontesi) & Burgenland/Czech Roma (Horvath, Stojka, Sarközi, Růžička, Daniel). Watch Czech -ová and Hungarian -né feminine endings.',
    },
    'eastern-euro-vlax-romani': {
        'title': 'Eastern European & Vlax Romani (Romania, Hungary, Poland, Balkans)',
        'dual_naming': 'Vlax Romani hold a sacred/internal "Romano nav" (often bestowed at baptism/childhood and used within the vitsa) distinct from their civil "Gadjo" passport/register name.',
        'customary_switching': 'Traditional kris/customary Romani marriages meant children regularly alternated between maternal and paternal civil surnames in pre-WWII state rolls.',
        'vitsa_or_kinship': 'Organized by vitsa (extended clan/occupational confederation): Kalderash (coppersmiths), Lovari (horse-traders), Churari (sieve-makers), Machvaya (from Mačva, Serbia), Ursari, Polska Roma, Bergitka Roma.',
    },
    'uk-romanichal-kale': {
        'title': 'British Romanichal & Welsh Kale',
        'dual_naming': 'Internal Anglo-Romani/Welsh-Romani pet names (e.g., "Lias", "Diddikai/Tawno", "Poley", "Biddy") often convert to standard Biblical or Victorian English names in parish/GRO registers (Elijah, Caroline, Noah, Ambrose, Wisdom, Britannia).',
        'customary_switching': 'Broomstick/customary marriages ("jumping the broom") were common before 20th-century civil registration; children frequently appear under the mother\'s surname in birth registrations and the father\'s surname in later censuses (or vice versa)!',
        'vitsa_or_kinship': 'Recognized core Romanichal & Welsh Kale family clusters: Boswell, Hearn/Herne, Lee, Smith, Lovel/Lovell, Stanley, Cooper, Buckley, Draper, Loveridge, Brazil, Chilcott, Wood, Price, Gray.',
    },
    'irish-scottish-traveller': {
        'title': 'Irish Travellers (Mincéirs / Pavees) & Scottish Travellers (Nawken)',
        'dual_naming': 'Distinctive Shelta/Gammon/Cant nicknames and patronymic/matronymic identifiers alongside traditional Catholic/Presbyterian given names (Michael, Martin, Bridget, Mary, John, Thomas).',
        'customary_switching': 'High rates of customary or unrecorded marriages in 19th-century circuits meant children frequently shifted between mother\'s and father\'s surnames across Petty Sessions, baptisms, and 1901/1911 censuses.',
        'vitsa_or_kinship': 'Core Irish Traveller clusters: Ward, McDonagh, Maughan, Joyce, Mongans, Connors, Stokes, Sherlock, Furey, Delaney, Reilly. Core Scottish Nawken clusters: Williamson, Stewart, MacPhee, Townsley, Higgins, Reid, Robertson.',
    },
    'spanish-gitano': {
        'title': 'Spanish Gitanos (Calé)',
        'dual_naming': 'Strong tradition of apodos (clan/family nicknames, often passed down across generations in Andalusia/Extremadura/Madrid) alongside standard Spanish given names and dual apellidos (paterno + materno).',
        'customary_switching': 'Traditional Gitano weddings (la boda gitana) preceded or occurred independently of Catholic/civil registration in some periods, producing dual-surname shifts or illegitimate/natural annotations in older parish books.',
        'vitsa_or_kinship': 'Extended clan networks anchored in historic barrios (Triana/Seville, Sacromonte/Granada, Jerez, Cádiz, Madrid); dual-surname structure is a massive genealogical advantage once anchored.',
    },
    'french-manouche': {
        'title': 'French Manouches, Sinti & Voyageurs',
        'dual_naming': 'Internal Manouche/Sinti given names & nicknames ("Nino", "Django", "Matelo") alongside French civil names; 1912 Carnet Anthropométrique dossiers explicitly recorded "surnoms / sobriquets" (nicknames/aliases)!',
        'customary_switching': 'Itinerant marriages across cantons sometimes caused children to register under the mother\'s maiden surname in commune état civil while traveling under the father\'s surname on the father\'s Carnet.',
        'vitsa_or_kinship': 'Closely tied to German/Alsatian Sinti families (Reinhardt, Winterstein, Weiss, Hoffman, Adler, Demeter) plus French Yeniche & Voyageur circuits.',
    },
}


def _generate_variants(surname: str) -> list[str]:
    clean = surname.strip()
    if not clean:
        return []
    key = fold_ascii(clean).lower()
    if key in SURNAME_CLUSTERS:
        entry = SURNAME_CLUSTERS[key]
        if 'alias_of' in entry:
            entry = SURNAME_CLUSTERS[entry['alias_of']]
        variants = list(entry['variants'])
        if clean not in variants:
            variants.insert(0, clean)
        return variants

    variants = [clean]
    ascii_v = fold_ascii(clean)
    if ascii_v not in variants:
        variants.append(ascii_v)

    # Strip Central/Eastern European feminine suffixes
    for suf in ('ová', 'ova', 'ówna', 'owna', 'né', 'ne'):
        if clean.lower().endswith(suf) and len(clean) > len(suf) + 2:
            stem = clean[:-len(suf)]
            variants.extend([stem, fold_ascii(stem)])

    # Common UK/Irish/Central European phonetic swaps
    rules = [
        (r'^Mc', 'Mac'), (r'^Mac', 'Mc'),
        (r'^O\'', ''),
        (r'ph', 'f'), (r'f', 'ph'),
        (r'ck', 'k'), (r'sz', 's'), (r'cz', 'c'), (r'tz', 'z'),
        (r'ey$', 'y'), (r'y$', 'ey'),
        (r'll$', 'l'), (r'l$', 'll'),
        (r's$', ''),
    ]
    for pat, rep in rules:
        cand = re.sub(pat, rep, ascii_v, flags=re.I)
        if cand and cand not in variants:
            variants.append(cand)

    dedup: list[str] = []
    seen: set[str] = set()
    for v in variants:
        vl = v.lower()
        if vl not in seen:
            seen.add(vl)
            dedup.append(v)
    return dedup


def cmd_decode_naming_patterns(args: argparse.Namespace) -> dict:
    surname = (args.surname or '').strip()
    key = fold_ascii(surname).lower()
    cluster_info = None
    if key in SURNAME_CLUSTERS:
        entry = SURNAME_CLUSTERS[key]
        if 'alias_of' in entry:
            entry = SURNAME_CLUSTERS[entry['alias_of']]
        cluster_info = entry

    variants = _generate_variants(surname) if surname else []
    selected_groups = (
        list(GROUP_RULES.keys())
        if args.group == 'all'
        else [args.group]
    )

    occ_pivots = {}
    for g in selected_groups:
        if g in OCCUPATION_PIVOTS:
            occ_pivots[g] = OCCUPATION_PIVOTS[g]

    wildcard_queries = []
    for v in variants[:6]:
        if len(v) >= 4:
            wildcard_queries.append(v[:3] + '*')
    wildcard_queries = list(dict.fromkeys(wildcard_queries))

    return {
        'tool': 'decode-naming-patterns',
        'input_surname': surname or None,
        'selected_group': args.group,
        'recognized_cluster': cluster_info,
        'surname_variants': variants,
        'wildcard_queries': wildcard_queries,
        'boolean_query': ' OR '.join(f'"{v}"' for v in variants) if variants else None,
        'universal_naming_traps': {
            'dual_internal_vs_civil_naming': (
                'Romani, Sinti, and Traveller families frequently used an internal community/family given name or '
                'nickname ("Romano nav", Sinti/Manouche "sobriquet", Shelta/Cant nickname) distinct from the civil '
                'baptismal, census, or passport name. Never reject a match solely because the given name differs from family memory.'
            ),
            'customary_marriage_surname_switching': (
                'CRITICAL: When marriages were customary (common-law, broomstick, or kris) rather than civilly/church '
                'registered, children frequently alternated between MOTHER\'S and FATHER\'S surnames across consecutive '
                'censuses, Petty Sessions, and parish baptisms! Always search BOTH parents\' surnames with the child\'s first name and birth year.'
            ),
            'occupation_and_abode_pivot_rule': (
                'High-frequency English/Irish/Hungarian surnames (Lee, Smith, Cooper, Ward, Horvath, Kovács) cannot be '
                'isolated by surname alone. Pivot to OCCUPATION + COUNTY + ABODE ("licensed hawker", "tinman/tinker", '
                '"chair bottomer", "basket maker", "peg maker", "horse dealer", "traveller", "living in tent/van/caravan/wagon") '
                'and check end-of-district special vagrant/tent schedules on 1841–1921 UK and 1901/1911 Irish censuses!'
            ),
        },
        'group_naming_rules': {g: GROUP_RULES[g] for g in selected_groups if g in GROUP_RULES},
        'occupation_and_abode_pivots': occ_pivots,
    }


# ---------------------------------------------------------------------------
# 7. Deterministic Tool: route-community
# ---------------------------------------------------------------------------

COMMUNITIES = {
    'porajmos-dach-czech': {
        'title': 'Nazi Porajmos — Germany, Austria, Protectorate of Bohemia & Moravia, Auschwitz-Birkenau (1933–1945)',
        'historical_context': (
            'Between 1933 and 1945, Nazi Germany and Axis authorities murdered an estimated 220,000–500,000+ Romani and Sinti '
            'people across Europe. Crucially, surviving camp ledgers, Austrian Opferdatenbank entries, and Protectorate/German '
            'police files preserve exact birthplaces, Z-tattoo numbers, and family structures — but racial-bureaucracy records '
            'MUST be handled ethically and stripped of Nazi ideological framing.'
        ),
        'live_cli_queries': [
            'doew-porajmos --lastname "<Surname>" (VERIFIED HTTP 200 — Vienna, Burgenland, Lackenbach, Łódź, Auschwitz)',
            'holocaust-cz-romani --surname "<Surname>" --camp lety (VERIFIED HTTP 200 — CT I Lety u Písku Romani victims)',
            'europeana-romani --query "<Surname> OR Sinti" --country germany',
        ],
        'archives': [
            {
                'name': 'Auschwitz-Birkenau State Museum — Zigeunerfamilienlager (Section B-IIe) Original Hauptbücher',
                'url': 'https://www.auschwitz.org/en/museum/about-the-available-data/sinti-and-roma',
                'status': 'DOCUMENTED',
                'notes': (
                    'Prisoners risked their lives to bury and preserve the two original SS Main Books (Hauptbücher) of '
                    'Section B-IIe (Feb 1943 – Aug 2, 1944), documenting ~20,946 Romani & Sinti men, women, and children '
                    'with Z-tattoo numbers, birth dates, birthplaces, and dates of death. Submit an archival inquiry directly.'
                ),
            },
            {
                'name': 'DÖW Austria Opferdatenbank (Austrian Resistance Archive)',
                'url': 'https://www.doew.at/personensuche',
                'status': 'VERIFIED',
                'notes': 'Live CLI `doew-porajmos` queries Burgenland, Lackenbach camp, Vienna, and Styria Romani/Sinti victims.',
            },
            {
                'name': 'Holocaust.cz Database of Victims (Lety u Písku & Protectorate)',
                'url': 'https://www.holocaust.cz/en/database-of-victims/',
                'status': 'VERIFIED',
                'notes': 'Live CLI `holocaust-cz-romani --camp lety` queries Czech/Moravian Romani victims murdered at Lety u Písku; does NOT include survivors.',
            },
            {
                'name': 'Museum of Romani Culture (Muzeum romské kultury, Brno, Czechia)',
                'url': 'https://www.rommuz.cz/en/',
                'status': 'DOCUMENTED',
                'notes': 'Primary institutional custodian for Lety u Písku and Hodonín u Kunštátu camp reconstructions, survivor testimonies, and Moravian Romani family trees.',
            },
            {
                'name': 'Arolsen Archives (International Center on Nazi Persecution)',
                'url': 'https://arolsen-archives.org/en/search-explore/inquiries/',
                'status': 'DOCUMENTED',
                'notes': 'Online index is only a subset of holdings; submit a free formal inquiry for camp cards, transport lists, and postwar DP/tracing files.',
            },
            {
                'name': 'German Bundesarchiv R 165 (Rassenhygienische Forschungsstelle / RHF) & Heidelberg Documentation Centre',
                'url': 'https://dokuzentrum.sintiundroma.de/en/',
                'status': 'DOCUMENTED',
                'notes': (
                    'ETHICAL & PRIVACY-CONTROLLED ACCESS: RHF bureaucrats compiled coerced multi-generational Sinti/Romani '
                    'genealogies to enforce deportation. Files in Bundesarchiv R 165 are strictly privacy-restricted for direct '
                    'descendants and legitimate researchers; coordinate respectfully with the Documentation and Cultural Centre '
                    'of German Sinti and Roma (Heidelberg) and extract ONLY verifiable vital/geographic facts.'
                ),
            },
        ],
    },
    'romanian-emancipation-balkans': {
        'title': 'Romania (Wallachia & Moldavia Robie Abolition 1855–1856) & Carpathian/Balkan Romani',
        'historical_context': (
            'In the Danubian Principalities of Wallachia (Țara Românească) and Moldavia (Moldova), Romani people were held in '
            'chattel slavery (robie) for roughly 500 years until final abolition in December 1855 (Moldavia) and February 1856 '
            '(Wallachia). Paradoxically, slaveholder inventories (catagrafii) and emancipation compensation rolls create some '
            'of the earliest nominal multi-generation Romani family lists in Europe.'
        ),
        'live_cli_queries': [
            'ia-romani-traveller --scope robie-romania --query "Wallachia OR Moldavia"',
            'europeana-romani --query "Romani OR tziganes OR robie" --country romania',
        ],
        'archives': [
            {
                'name': 'Romanian National Archives (ANR — Arhivele Naționale ale României)',
                'url': 'https://arhivelenationale.ro/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Holds the 1831–1856 catagrafii (fiscal/inventory censuses) of Crown/State (domnești), Monastery (mănăstirești), '
                    'and Boyar (boierești) enslaved Romani families, plus 1855–1856 emancipation registers and 1865+ civil registers '
                    '(starea civilă, 100-year privacy closure).'
                ),
            },
            {
                'name': '1893 Hungarian Gypsy Census (A Magyarországban 1893. január 31-én végrehajtott czigányösszeírás)',
                'url': 'https://library.hungaricana.hu/',
                'status': 'DOCUMENTED',
                'notes': 'Published county-by-county statistical/community survey covering Transylvania, Banat, Slovakia, and Hungary.',
            },
            {
                'name': 'Internet Archive Historical Treatises on Robie & Emancipation',
                'url': 'https://archive.org/',
                'status': 'VERIFIED',
                'notes': 'Live CLI `ia-romani-traveller --scope robie-romania` retrieves Mihail Kogălniceanu, Vaillant, and 19th-c. abolition histories.',
            },
        ],
    },
    'uk-romanichal-kale': {
        'title': 'British Romanichal & Welsh Kale (England & Wales)',
        'historical_context': (
            'English Romanichal and Welsh Kale families followed predictable seasonal agricultural and fairground circuits '
            '(Kent/Herefordshire hop-picking, East Anglian harvest, Appleby/Stow/Epsom/Bampton horse fairs). Because families '
            'moved between parishes and often used customary marriages, standard single-parish searches miss them.'
        ),
        'live_cli_queries': [
            'uk-gazette-traveller --query "<Surname>" --topic hawker-fairground',
            'ia-romani-traveller --scope jgls --query "<Surname>"',
            'ia-romani-traveller --scope fairground-showmen --query "<Surname>"',
        ],
        'archives': [
            {
                'name': 'Romany & Traveller Family History Society (RTFHS)',
                'url': 'https://rtfhs.org.uk/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Premier specialist society indexing Romanichal, Welsh Kale, fairground/showmen, and Traveller baptisms, '
                    'marriages, burials, census tent/van schedules, and Quarter Sessions across Britain.'
                ),
            },
            {
                'name': 'England & Wales Censuses (1841–1921) Special "Vagrants / Tents / Vans / Commons" Schedules',
                'url': 'https://www.nationalarchives.gov.uk/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Always check the final pages of rural enumeration districts where enumerators listed "Persons in Barns, Sheds, '
                    'Tents, Vans, Caravans or Open Air", and search by occupation ("licensed hawker", "tinman", "chair bottomer", '
                    '"peg maker", "basket maker", "horse dealer") + county.'
                ),
            },
            {
                'name': 'Journal of the Gypsy Lore Society (JGLS, 1888–1970s) via Internet Archive',
                'url': 'https://archive.org/',
                'status': 'VERIFIED',
                'notes': 'Live CLI `ia-romani-traveller --scope jgls` finds digitized JGLS volumes containing extensive 19th-c. Romanichal & Kale pedigrees (Boswell, Wood, Hern, Lee, Stanley).',
            },
            {
                'name': 'The Official Gazette (London & Edinburgh) — Hawkers, Fairground & Estates',
                'url': 'https://www.thegazette.co.uk/',
                'status': 'VERIFIED',
                'notes': 'Live CLI `uk-gazette-traveller` searches historical showmen partnerships, insolvencies, military notices & estates back to 1665.',
            },
            {
                'name': 'Quarter Sessions, Petty Sessions & National Library of Wales (Welsh Kale)',
                'url': 'https://www.library.wales/',
                'status': 'DOCUMENTED',
                'notes': 'For Welsh Kale (Wood, Lovell, Price, Roberts), check NLW Welsh Newspapers (1804–1919), Welsh parish baptisms, and Quarter Sessions.',
            },
        ],
    },
    'irish-scottish-travellers': {
        'title': 'Irish Travellers (Mincéirs / Pavees) & Scottish Travellers (Nawken)',
        'historical_context': (
            'Irish Travellers (Mincéirs/Pavees) and Scottish Travellers (Nawken) are distinct indigenous nomadic communities '
            'with deep roots in Ireland and Scotland, separate from Romani ancestry. Their paper trails survive in occupational '
            'census returns, Petty Sessions, Catholic/Scottish parish registers, and extraordinary oral-history archives.'
        ),
        'live_cli_queries': [
            'uk-gazette-traveller --query "<Surname>" --edition belfast',
            'uk-gazette-traveller --query "<Surname>" --edition edinburgh',
            'ia-romani-traveller --scope ethnography --query "Tinkers OR Nawken OR Irish"',
        ],
        'archives': [
            {
                'name': 'National Archives of Ireland — 1901 & 1911 Censuses',
                'url': 'https://www.census.nationalarchives.ie/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Free open census portal: filter by OCCUPATION ("tinman", "tinsmith", "pedlar", "chimney sweep", "hawker") '
                    'and Form B1 dwelling ("tent", "van", "encampment") across Galway, Mayo, Roscommon, Offaly, Tipperary, and Dublin.'
                ),
            },
            {
                'name': 'IrishGenealogy.ie (Civil Births, Marriages & Deaths, 1845/1864+)',
                'url': 'https://www.irishgenealogy.ie/',
                'status': 'DOCUMENTED',
                'notes': 'Free statutory register images (100/75/50-year closure rules). Remember customary surname switching between mother & father!',
            },
            {
                'name': 'NLI Catholic Parish Registers & Irish Petty Sessions Court Order Books',
                'url': 'https://registers.nli.ie/',
                'status': 'DOCUMENTED',
                'notes': 'Petty Sessions often capture traveling families passing through market towns (horse-fair circuits like Ballinasloe) with witnesses and residences.',
            },
            {
                'name': 'School of Scottish Studies Archives (University of Edinburgh) & Tobar an Dualchais',
                'url': 'https://www.tobarandualchais.co.uk/',
                'status': 'DOCUMENTED',
                'notes': 'World-renowned recordings, oral genealogies, and pedigrees of Scottish Travellers (Williamson, Stewart, MacPhee, Higgins) collected from the 1950s onward.',
            },
            {
                'name': 'ScotlandsPeople (Statutory 1855+, OPRs, Censuses 1841–1921)',
                'url': 'https://www.scotlandspeople.gov.uk/',
                'status': 'DOCUMENTED',
                'notes': 'Scottish death certificates (1855+) name both parents (incl. mother\'s maiden surname), solving customary-marriage surname switches!',
            },
        ],
    },
    'french-manouche-voyageurs': {
        'title': 'French Manouches, Sinti & Voyageurs (1912 Carnet Anthropométrique & 1940–1946 Camps)',
        'historical_context': (
            'Under the Third Republic law of 16 July 1912, all itinerant families in France categorized as "nomades" over age 13 '
            'were forced to carry a Carnet Anthropométrique d\'Identité (or Carnet Collectif for families). Those police dossiers, '
            'followed by Vichy/Liberation internment camp registers (1940–1946), contain unmatched biographical detail.'
        ),
        'live_cli_queries': [
            'europeana-romani --query "Manouche OR nomades OR Montreuil-Bellay" --country france',
            'ia-romani-traveller --query "Tsiganes OR Bohemiens France"',
        ],
        'archives': [
            {
                'name': 'French Archives Départementales — Series M (4 M / Police des Nomades, 1912–1969)',
                'url': 'https://francearchives.gouv.fr/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Bittersweet archival goldmine: 1912 Carnet Anthropométrique dossiers include front/profile photographs, exact '
                    'birthplace & birth date, parents\' names, aliases ("sobriquets"), children listed on collective carnets, '
                    'and stamped commune-by-commune visa itineraries!'
                ),
            },
            {
                'name': '1940–1946 French Internment Camps for Nomades (Montreuil-Bellay, Jargeau, Saliers, Rivesaltes)',
                'url': 'https://francearchives.gouv.fr/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Held in respective Archives Départementales (Maine-et-Loire 49 for Montreuil-Bellay, Loiret 45 for Jargeau, '
                    'Bouches-du-Rhône 13 for Saliers, Pyrénées-Orientales 66 for Rivesaltes). Note: France did not release the '
                    'last interned families from Montreuil-Bellay/Les Alliers until 1946!'
                ),
            },
            {
                'name': 'MatchID INSEE French Death Index (1970–present)',
                'url': 'https://deces.matchid.io/',
                'status': 'DOCUMENTED',
                'notes': 'Recovers exact birth date, birth commune INSEE code, and death date/place for 1970+ French Manouche/Voyageur elders (pair with `french-belgian-francophone-genealogy` skill).',
            },
        ],
    },
    'spanish-gitano': {
        'title': 'Spanish Gitanos (Calé) — 1749 Gran Redada, 1783 Pragmática Sanction & Parish Registers',
        'historical_context': (
            'Spanish Gitanos (Calé) have lived in Iberia since the early 15th century. Bourbon state surveillance produced '
            'sweeping nominal censuses in 1749 (the Gran Redada / Great Roundup) and 1783 (Pragmática Sanction of Carlos III), '
            'complementing Spain\'s dual-surname Catholic parish tradition.'
        ),
        'live_cli_queries': [
            'europeana-romani --query "Gitano OR Gitanos" --country spain',
            'ia-romani-traveller --query "Gitanos OR Zincali"',
        ],
        'archives': [
            {
                'name': 'PARES (Portal de Archivos Españoles — AHN Madrid & Archivo General de Simancas)',
                'url': 'https://pares.mcu.es/',
                'status': 'DOCUMENTED',
                'notes': (
                    'Search for 1749 "Gran Redada" / "Prisión General de Gitanos" prison/arsenal lists (Cartagena, Málaga, La Carraca, '
                    'Zaragoza) and 1783 Pragmática Sanction municipal pardons & padrón registers naming families, trades, and barrios.'
                ),
            },
            {
                'name': 'Spanish Diocesan Catholic Parish Archives & Registro Civil (1871+)',
                'url': 'https://www.mjusticia.gob.es/',
                'status': 'DOCUMENTED',
                'notes': 'Dual apellidos (paterno + materno) identify both parents; older parish acts sometimes note "gitano" or "castellano nuevo".',
            },
        ],
    },
    'americas-romani-diaspora': {
        'title': 'Americas Diaspora — Vlax Romani (Kalderash/Lovari/Machvaya), US Romanichal & Southern Irish Travellers',
        'historical_context': (
            'The Americas received three distinct migrations: (1) British Romanichal families (1850s–1910s, settling in Ohio, '
            'Pennsylvania, New England, California); (2) Irish Travellers (mid-19th c., famously clustering in Murphy Village SC, '
            'Georgia, Tennessee, and Texas); and (3) Vlax Romani (Kalderash, Lovari, Machvaya, 1880s–1920s, via Ellis Island, '
            'Canada, Argentina, and Brazil).'
        ),
        'live_cli_queries': [
            'ia-romani-traveller --scope jgls --query "America OR New York OR Chicago OR Brazil"',
            'uk-gazette-traveller --query "<Surname>" --start-year 1850 --end-year 1930',
        ],
        'archives': [
            {
                'name': 'US Federal Censuses (1860–1950), WWI/WWII Draft Cards & 1940 Alien Registration (AR-2)',
                'url': 'https://catalog.archives.gov/',
                'status': 'DOCUMENTED',
                'notes': (
                    'For Vlax Romani arrivals, search occupations ("coppersmith", "tinsmith", "horse trader", "fortune teller") and '
                    'multi-country transit trails (Serbia/Austria-Hungary/Russia -> France/UK/Argentina/Brazil -> US). '
                    'For Murphy Village / US Irish Travellers, search "lace peddler", "mule trader", "linoleum" + SC/GA/TN/TX.'
                ),
            },
            {
                'name': 'Journal of the Gypsy Lore Society (JGLS) American Pedigree Issues',
                'url': 'https://archive.org/',
                'status': 'VERIFIED',
                'notes': 'Live CLI `ia-romani-traveller --scope jgls` finds early-20th-c. fieldwork on New York/Chicago Kalderash, Machvaya, and US Romanichal.',
            },
        ],
    },
}

ZERO_STIGMA_AND_PRIVACY_FIREWALL = [
    'ZERO-STIGMA RULE: Historic police, census, and Nazi RHF/R 165 records routinely contain racist or derogatory labels ("Zigeuner", "vagrant", "nomade", "gypsy", "tinker"). Quote exact archival headings ONLY in strict documentary citation brackets when needed to locate a file; NEVER adopt stigmatizing or pseudoscientific racial terminology as analytical truth.',
    'ANTI-MYTH FIREWALL (NO "GYPSY ROYALTY" / ROMANTICIZED ORIGINS): Debunk fabricated 19th-century newspaper myths of "Gypsy Kings/Queens" or "Egyptian royalty" lineages — Romani origins lie in medieval Northern India (linguistically proven via Romani-Indo-Aryan cognates), while Irish Travellers (Mincéirs) and Scottish Travellers (Nawken) have distinct indigenous Irish and Scottish origins.',
    'STRICT LIVING-PRIVACY FIREWALL: Romani, Sinti, and Traveller families remain vulnerable to real-world discrimination and surveillance. NEVER expose names, exact birthdates, addresses, caravan sites, or identifying details of living individuals. Redact living generations and route any living-family reunification strictly through mediated agencies (ICRC Restoring Family Links, Arolsen Archives, Heidelberg Centre, RTFHS/community intermediaries).',
]


def cmd_route_community(args: argparse.Namespace) -> dict:
    info = dict(COMMUNITIES[args.community])
    info['community'] = args.community
    if args.region:
        info['region_hint'] = args.region
    if args.year_from or args.year_to:
        info['year_window'] = {'from': args.year_from, 'to': args.year_to}
    info['zero_stigma_and_privacy_firewall'] = ZERO_STIGMA_AND_PRIVACY_FIREWALL
    return info


# ---------------------------------------------------------------------------
# Main CLI Entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description='Romani, Sinti, Romanichal, Kale, Irish/Scottish Traveller, Manouche & Gitano genealogy CLI'
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    # 1. doew-porajmos
    p1 = sub.add_parser(
        'doew-porajmos',
        help='Live query of Austria DÖW Opferdatenbank JSON API (Austrian Romani/Sinti Porajmos & Lackenbach)',
    )
    p1.add_argument('--lastname', default='', help='Surname (e.g. Stojka, Horvath, Sarközi)')
    p1.add_argument('--firstname', default='', help='Given name')
    p1.add_argument('--birthplace', default='', help='Birthplace (e.g. Lackenbach, Gols, Stegersbach)')
    p1.add_argument('--residence', default='', help='Last residence (e.g. Wien)')
    p1.add_argument('--fetch-details', type=int, default=0, help='Fetch full detail pages for top N hits')
    p1.add_argument('--limit', type=int, default=15, help='Max results (1-100)')
    p1.add_argument('--output', required=True, help='Output JSON path')

    # 2. holocaust-cz-romani
    p2 = sub.add_parser(
        'holocaust-cz-romani',
        help='Live query of Holocaust.cz Victims Database (incl. CT I Lety u Písku Romani camp)',
    )
    p2.add_argument('--surname', default='', help='Surname (e.g. Růžička, Daniel)')
    p2.add_argument('--firstname', default='', help='Given name')
    p2.add_argument('--birthplace', default='', help='Birthplace')
    p2.add_argument('--residence', default='', help='Address before deportation')
    p2.add_argument(
        '--camp',
        default='all',
        choices=list(HOLOCAUST_CZ_CAMPS.keys()),
        help='Filter by imprisonment place (use "lety" for CT I Lety u Písku Romani camp)',
    )
    p2.add_argument('--fetch-details', type=int, default=0, help='Fetch full victim detail pages for top N hits')
    p2.add_argument('--limit', type=int, default=15, help='Max results')
    p2.add_argument('--output', required=True, help='Output JSON path')

    # 3. uk-gazette-traveller
    p3 = sub.add_parser(
        'uk-gazette-traveller',
        help='Live query of Official UK Gazettes (London, Edinburgh, Belfast) JSON API',
    )
    p3.add_argument('--query', required=True, help='Search text (e.g. "Boswell", "Loveridge", "showman")')
    p3.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'])
    p3.add_argument(
        '--topic',
        default='all',
        choices=['all', 'hawker-fairground', 'deceased-estates', 'military', 'insolvency'],
    )
    p3.add_argument('--start-year', type=int, default=None)
    p3.add_argument('--end-year', type=int, default=None)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--limit', type=int, default=15)
    p3.add_argument('--output', required=True, help='Output JSON path')

    # 4. ia-romani-traveller
    p4 = sub.add_parser(
        'ia-romani-traveller',
        help='Live query of Internet Archive (JGLS, Romani/Traveller ethnography, robie abolition, fairgrounds)',
    )
    p4.add_argument('--query', default='', help='Optional additional search keywords (e.g. "Boswell", "Lackenbach")')
    p4.add_argument('--scope', default='all', choices=list(IA_SCOPE_FILTERS.keys()))
    p4.add_argument('--year-from', type=int, default=None)
    p4.add_argument('--year-to', type=int, default=None)
    p4.add_argument('--page', type=int, default=1)
    p4.add_argument('--limit', type=int, default=15)
    p4.add_argument('--output', required=True, help='Output JSON path')

    # 5. europeana-romani
    p5 = sub.add_parser(
        'europeana-romani',
        help='Live query of Europeana v2 API for European Romani/Sinti/Manouche/Gitano records',
    )
    p5.add_argument('--query', required=True, help='Search query (e.g. "Sinti", "Manouche", "Stojka")')
    p5.add_argument('--country', default='', help='Optional country facet (e.g. germany, france, romania, spain)')
    p5.add_argument('--media-type', default='all', choices=['all', 'IMAGE', 'TEXT', 'SOUND', 'VIDEO'])
    p5.add_argument('--start', type=int, default=1)
    p5.add_argument('--limit', type=int, default=15)
    p5.add_argument('--output', required=True, help='Output JSON path')

    # 6. decode-naming-patterns
    p6 = sub.add_parser(
        'decode-naming-patterns',
        help='Expand Romani/Sinti/Traveller surnames, customary surname switching & census occupation pivots',
    )
    p6.add_argument('--surname', default='', help='Surname to analyze and expand (optional)')
    p6.add_argument(
        '--group',
        default='all',
        choices=[
            'all',
            'sinti-central-euro',
            'eastern-euro-vlax-romani',
            'uk-romanichal-kale',
            'irish-scottish-traveller',
            'spanish-gitano',
            'french-manouche',
        ],
    )
    p6.add_argument('--output', required=True, help='Output JSON path')

    # 7. route-community
    p7 = sub.add_parser(
        'route-community',
        help='Route archival research across 7 Romani, Sinti & Traveller communities',
    )
    p7.add_argument('--community', required=True, choices=list(COMMUNITIES.keys()))
    p7.add_argument('--region', default='', help='Optional region/county/camp hint')
    p7.add_argument('--year-from', type=int, default=None)
    p7.add_argument('--year-to', type=int, default=None)
    p7.add_argument('--output', required=True, help='Output JSON path')

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        'doew-porajmos': cmd_doew_porajmos,
        'holocaust-cz-romani': cmd_holocaust_cz_romani,
        'uk-gazette-traveller': cmd_uk_gazette_traveller,
        'ia-romani-traveller': cmd_ia_romani_traveller,
        'europeana-romani': cmd_europeana_romani,
        'decode-naming-patterns': cmd_decode_naming_patterns,
        'route-community': cmd_route_community,
    }
    result = handlers[args.cmd](args)
    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
