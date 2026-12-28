#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Sub-Saharan African & Horn of Africa Genealogy.

Live verified HTTP 200 API subcommands:
  uk-gazette-africa         Query Official UK Gazettes (London/Edinburgh/Belfast) scoped
                            to British colonial Africa (Nigeria, Gold Coast/Ghana, Sierra
                            Leone, Kenya, Uganda, Tanganyika, Nyasaland, Rhodesia, South
                            Africa/Cape/Natal — estates, colonial civil & KAR/RWAFF notices).
  ia-african-archives       Query Internet Archive (archive.org/advancedsearch.php) for
                            British Colonial Blue Books, American Colonization Society
                            (ACS) Liberian emigrant rolls, CMS/Basel/LMS mission reports,
                            Cape/South African registers, and oral-history/clan volumes.
  europeana-africa          Query Europeana v2 API for European-held African colonial
                            collections (French AOF/AEF, Portuguese Angola/Mozambique/
                            Cabo Verde, German East/SW Africa, Belgian Congo, Italian Horn).
  wikidata-africa-places    Query Wikidata MediaWiki API (wbsearchentities + wbgetentities)
                            resolving colonial <-> Indigenous African place names, admin
                            hierarchies, and P625 coordinates.

Deterministic calendar, onomastic & archival-routing tools:
  ethiopian-calendar-convert  Exact bijective Ethiopian (Ge'ez / Amete Mihret) <->
                            Gregorian calendar converter (13 months, Pagume 5/6 leap
                            rule year % 4 == 3, JDN epoch 1724221).
  decode-african-naming     Analyze African naming traditions & orthography shifts:
                            Ethiopian/Eritrean 3-to-7-gen patronymics (no surname),
                            Somali Abtirsi clan chains, Akan day-names & matrilineal
                            Abusua, Yoruba Oriki / Igbo Umunna / Senegambian-Mande Jammu,
                            Sierra Leone Krio & Liberated Africans / Americo-Liberians,
                            Cape Colony van de Kaap / Slavenregisters & Izithakazelo,
                            and East African Swahili bin/binti & Highland/Lake lineages.
  route-african-region      Deep archival playbooks across 7 Sub-Saharan & Horn regions.

Stdlib-only, cross-process file-locked 1 req/s rate limit
(/tmp/sub_saharan_african_ratelimit.lock), UTF-8 JSON output via --output.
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

LOCK_FILE = '/tmp/sub_saharan_african_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'SubSaharanAfricanGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)

ETH_EPOCH = 1724221  # Meskerem 1, 1 EC = 29 August 8 CE (Julian)


# ---------------------------------------------------------------------------
# Polite HTTP Client (fcntl 1 req/s cross-process lock)
# ---------------------------------------------------------------------------

def rate_limited_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> str:
    """Perform HTTP GET with cross-process fcntl 1 req/s rate limiting and backoff."""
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
                body = e.read().decode('utf-8', errors='replace')[:1000]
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
) -> dict:
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    text = rate_limited_get(url, headers=hdrs, timeout=timeout)
    return json.loads(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<[^>]+>', ' ', str(text))
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def fold_ascii(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def write_output(data: dict, output_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


# ---------------------------------------------------------------------------
# 1. Live HTTP 200 API: Official UK Gazettes (British Colonial Africa)
# ---------------------------------------------------------------------------

GAZETTE_AFRICA_REGIONS: dict[str, str] = {
    'all': (
        '(Nigeria OR Lagos OR "Gold Coast" OR Ghana OR "Sierra Leone" OR Freetown '
        'OR Gambia OR Bathurst OR Kenya OR Nairobi OR Mombasa OR Uganda OR Tanganyika '
        'OR Zanzibar OR Nyasaland OR Rhodesia OR Salisbury OR Bulawayo OR "South Africa" '
        'OR "Cape Colony" OR "Cape of Good Hope" OR Natal OR Transvaal OR "Orange River" '
        'OR Sudan OR Khartoum OR "King\'s African Rifles" OR "West African Frontier Force")'
    ),
    'west-africa': (
        '(Nigeria OR Lagos OR Ibadan OR Kano OR "Gold Coast" OR Accra OR Kumasi '
        'OR "Sierra Leone" OR Freetown OR Gambia OR Bathurst OR "West African Frontier Force")'
    ),
    'nigeria': '(Nigeria OR Lagos OR Ibadan OR Calabar OR Kano OR Kaduna OR Abeokuta)',
    'gold-coast-ghana': '("Gold Coast" OR Ghana OR Accra OR Kumasi OR Ashanti OR Cape Coast)',
    'sierra-leone': '("Sierra Leone" OR Freetown OR Bonthe OR Bo)',
    'gambia': '(Gambia OR Bathurst OR Banjul)',
    'east-africa': (
        '(Kenya OR "British East Africa" OR Nairobi OR Mombasa OR Uganda OR Entebbe '
        'OR Kampala OR Tanganyika OR Zanzibar OR "Dar es Salaam" OR "King\'s African Rifles")'
    ),
    'kenya': '(Kenya OR "British East Africa" OR Nairobi OR Mombasa OR Kisumu)',
    'uganda': '(Uganda OR Entebbe OR Kampala OR Buganda)',
    'tanganyika-tanzania': '(Tanganyika OR Zanzibar OR "Dar es Salaam" OR "German East Africa")',
    'rhodesia-nyasaland': (
        '(Rhodesia OR "Southern Rhodesia" OR "Northern Rhodesia" OR Salisbury OR Bulawayo '
        'OR Lusaka OR Nyasaland OR Zomba OR Blantyre)'
    ),
    'south-africa': (
        '("South Africa" OR "Cape Colony" OR "Cape of Good Hope" OR "Cape Town" OR Natal '
        'OR Pietermaritzburg OR Durban OR Transvaal OR Pretoria OR Johannesburg '
        'OR "Orange Free State" OR "Orange River Colony" OR Kimberley)'
    ),
    'sudan': '(Sudan OR Khartoum OR Omdurman OR "Anglo-Egyptian Sudan")',
}


def cmd_uk_gazette_africa(args: argparse.Namespace) -> dict:
    """Query Official London, Edinburgh & Belfast Gazettes scoped to British colonial Africa."""
    region_key = args.region.lower()
    if region_key not in GAZETTE_AFRICA_REGIONS:
        raise ValueError(f'Unsupported Gazette region: {args.region}')
    region_clause = GAZETTE_AFRICA_REGIONS[region_key]
    user_q = args.query.strip()
    full_q = f'({user_q}) AND {region_clause}' if user_q else region_clause

    limit = min(max(args.limit, 1), 100)
    params: dict[str, str] = {
        'text': full_q,
        'results-page-size': str(limit),
        'results-page': str(max(args.page, 1)),
    }
    if args.start_year is not None:
        params['start-publish-date'] = f'{args.start_year}-01-01'
    if args.end_year is not None:
        params['end-publish-date'] = f'{args.end_year}-12-31'

    url = 'https://www.thegazette.co.uk/all-notices/notice/data.json?' + urllib_parse.urlencode(params)
    ed = args.edition.lower()
    if ed != 'all':
        ed_map = {'london': 'London', 'edinburgh': 'Edinburgh', 'belfast': 'Belfast'}
        url += '&' + urllib_parse.urlencode({'edition': ed_map[ed]})

    raw = rate_limited_get_json(url)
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

    total_raw = raw.get('f:total')
    total_found = int(total_raw) if total_raw is not None and str(total_raw).isdigit() else len(records)

    return {
        'archive': 'The Gazette (Official London, Edinburgh & Belfast Gazettes — British Colonial Africa)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'query': full_q,
        'region': region_key,
        'edition': ed,
        'total_found': total_found,
        'returned': len(records),
        'records': records,
        'research_note': (
            'High yield for colonial civil service appointments, naturalisations, statutory '
            'probate/estate notices, and military commissions/gallantry in King\'s African Rifles '
            '(KAR), Royal West African Frontier Force (RWAFF), and Cape/Rhodesian forces.'
        ),
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP 200 API: Internet Archive African Colonial, ACS & Mission Texts
# ---------------------------------------------------------------------------

IA_REGION_CLAUSES: dict[str, str] = {
    'all': (
        '(Africa OR Nigeria OR "Gold Coast" OR Ghana OR "Sierra Leone" OR Liberia '
        'OR Ethiopia OR Abyssinia OR Eritrea OR Somalia OR Kenya OR Uganda OR Tanganyika '
        'OR Congo OR Angola OR Mozambique OR "Cape Colony" OR "South Africa" OR Rhodesia)'
    ),
    'west-africa': (
        '("West Africa" OR Nigeria OR Lagos OR "Gold Coast" OR Ashanti OR Ghana OR "Sierra Leone" '
        'OR Liberia OR Gambia OR Senegal OR Dahomey OR Ashantee)'
    ),
    'horn': '(Ethiopia OR Abyssinia OR Eritrea OR Somalia OR Somaliland OR Djibouti OR Shoa OR Tigre)',
    'east-africa': '(Kenya OR Uganda OR Tanganyika OR Zanzibar OR Nyasaland OR "East Africa")',
    'central-africa': '(Congo OR Kamerun OR Cameroon OR Gabon OR Ubangi OR "Equatorial Africa")',
    'southern-africa': (
        '("South Africa" OR "Cape Colony" OR "Cape of Good Hope" OR Natal OR Transvaal '
        'OR Rhodesia OR Bechuanaland OR Basutoland OR Zululand)'
    ),
    'lusophone': '(Angola OR Mozambique OR Mocambique OR "Cape Verde" OR "Cabo Verde" OR Guinea)',
}

IA_CATEGORY_CLAUSES: dict[str, str] = {
    'all': '',
    'blue-books': '("Blue Book" OR "Colonial Reports" OR "Statistical Register" OR "Colonial Office List")',
    'liberia-acs': '("American Colonization Society" OR "African Repository" OR Liberia OR Monrovia OR "Liberated Africans")',
    'missions': (
        '("Church Missionary Society" OR "Basel Mission" OR "London Missionary Society" '
        'OR "Wesleyan Missionary" OR "Moravian" OR "White Fathers" OR missionary)'
    ),
    'south-africa': '("Cape of Good Hope" OR "South African" OR Slavenregister OR "Dutch Reformed" OR Almanack)',
    'oral-clans': '(genealogy OR lineage OR clan OR "oral history" OR tradition OR Abtirsi OR Kebra OR Tarikh)',
    'directories': '(directory OR almanac OR gazetteer OR handbook OR register)',
}


def cmd_ia_african_archives(args: argparse.Namespace) -> dict:
    """Query Internet Archive advancedsearch.php for African colonial, ACS & mission texts."""
    region_key = args.region.lower()
    cat_key = args.category.lower()
    parts = ['mediatype:texts']
    if args.query.strip():
        parts.append(f'({args.query.strip()})')
    if region_key in IA_REGION_CLAUSES:
        parts.append(IA_REGION_CLAUSES[region_key])
    if IA_CATEGORY_CLAUSES.get(cat_key):
        parts.append(IA_CATEGORY_CLAUSES[cat_key])

    if args.start_year is not None or args.end_year is not None:
        ymin = str(args.start_year if args.start_year is not None else 1500).zfill(4)
        ymax = str(args.end_year if args.end_year is not None else 2026).zfill(4)
        parts.append(f'date:[{ymin}-01-01 TO {ymax}-12-31]')

    full_q = ' AND '.join(parts)
    rows = min(max(args.limit, 1), 100)
    params = {
        'q': full_q,
        'fl[]': ['identifier', 'title', 'date', 'creator', 'collection', 'language', 'description', 'downloads'],
        'rows': str(rows),
        'page': str(max(args.page, 1)),
        'output': 'json',
    }
    url = 'https://archive.org/advancedsearch.php?' + urllib_parse.urlencode(params, doseq=True)
    raw = rate_limited_get_json(url)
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
        'archive': 'Internet Archive — African Colonial Blue Books, ACS Liberia Rolls, Mission Reports & Clan Volumes',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'solr_query': full_q,
        'region': region_key,
        'category': cat_key,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: Europeana v2 (European-Held African Colonial Collections)
# ---------------------------------------------------------------------------

EUROPEANA_AFRICA_SCOPES: dict[str, tuple[str, list[str]]] = {
    'all': (
        '(Africa OR Angola OR Mozambique OR Congo OR Senegal OR "Afrique Occidentale" '
        'OR "Afrique Equatoriale" OR Eritrea OR Somalia OR "Deutsch-Ostafrika" OR Namibia '
        'OR "Cabo Verde" OR Guinea OR Kamerun)',
        [],
    ),
    'french-aof-aef': (
        '("Afrique Occidentale" OR "Afrique Equatoriale" OR Senegal OR Dakar OR Dahomey '
        'OR Soudan OR Cote d\'Ivoire OR Gabon OR Brazzaville OR Madagascar)',
        ['France'],
    ),
    'portuguese-africa': (
        '(Angola OR Mozambique OR Mocambique OR "Cabo Verde" OR "Guine Portuguesa" '
        'OR "Sao Tome" OR Luanda OR "Lourenco Marques")',
        ['Portugal'],
    ),
    'german-africa': (
        '("Deutsch-Ostafrika" OR "Deutsch-Sudwestafrika" OR Kamerun OR Togoland '
        'OR Tanganyika OR Namibia OR Windhoek OR Dar es Salaam)',
        ['Germany'],
    ),
    'belgian-congo': (
        '("Congo Belge" OR "Belgian Congo" OR Leopoldville OR Elisabethville OR Katanga OR Ruanda-Urundi)',
        ['Belgium'],
    ),
    'italian-horn': (
        '(Eritrea OR Somalia OR Abissinia OR Etiopia OR Asmara OR Mogadiscio OR Massaua OR "Africa Orientale")',
        ['Italy'],
    ),
    'british-africa': (
        '(Nigeria OR "Gold Coast" OR "Sierra Leone" OR Kenya OR Uganda OR Rhodesia OR "Cape Colony")',
        ['United Kingdom'],
    ),
}


def cmd_europeana_africa(args: argparse.Namespace) -> dict:
    """Query Europeana Search API v2 for European-held African colonial archives."""
    scope_key = args.scope.lower()
    if scope_key not in EUROPEANA_AFRICA_SCOPES:
        raise ValueError(f'Unsupported Europeana scope: {args.scope}')

    scope_q, countries = EUROPEANA_AFRICA_SCOPES[scope_key]
    user_q = args.query.strip()
    scoped_q = f'({user_q}) AND {scope_q}' if user_q else scope_q

    wskey = (args.api_key or os.environ.get('EUROPEANA_API_KEY') or 'api2demo').strip()
    limit = max(1, min(50, args.limit))
    params: list[tuple[str, str]] = [
        ('wskey', wskey),
        ('query', scoped_q),
        ('rows', str(limit)),
        ('profile', 'standard'),
    ]
    if args.country_filter and countries:
        for c in countries:
            params.append(('qf', f'COUNTRY:"{c}"'))
    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = 'https://api.europeana.eu/record/v2/search.json?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)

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
        'archive': 'Europeana Search API v2 (European-Held African Colonial & Missionary Collections)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'scope': scope_key,
        'media_type': args.media_type,
        'query': scoped_q,
        'query_url': url.replace(wskey, '<wskey>'),
        'total_results': raw.get('totalResults', len(items_out)),
        'returned': len(items_out),
        'items': items_out,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Wikidata Africa Places (Colonial <-> Indigenous Resolution)
# ---------------------------------------------------------------------------

COLONIAL_TOPONYM_CROSSWALK: list[dict[str, str]] = [
    {'colonial': 'Salisbury', 'modern': 'Harare', 'country': 'Zimbabwe', 'era': '1890–1982'},
    {'colonial': 'Fort Victoria', 'modern': 'Masvingo', 'country': 'Zimbabwe', 'era': '1890–1982'},
    {'colonial': 'Umtali', 'modern': 'Mutare', 'country': 'Zimbabwe', 'era': '1897–1982'},
    {'colonial': 'Gwelo', 'modern': 'Gweru', 'country': 'Zimbabwe', 'era': '1894–1982'},
    {'colonial': 'Léopoldville / Leopoldville', 'modern': 'Kinshasa', 'country': 'DR Congo', 'era': '1881–1966'},
    {'colonial': 'Élisabethville / Elisabethville', 'modern': 'Lubumbashi', 'country': 'DR Congo', 'era': '1910–1966'},
    {'colonial': 'Stanleyville', 'modern': 'Kisangani', 'country': 'DR Congo', 'era': '1883–1966'},
    {'colonial': 'Luluabourg', 'modern': 'Kananga', 'country': 'DR Congo', 'era': '1884–1966'},
    {'colonial': 'Costermansville', 'modern': 'Bukavu', 'country': 'DR Congo', 'era': '1927–1952'},
    {'colonial': 'Coquilhatville', 'modern': 'Mbandaka', 'country': 'DR Congo', 'era': '1883–1966'},
    {'colonial': 'Lourenço Marques', 'modern': 'Maputo', 'country': 'Mozambique', 'era': '1782–1976'},
    {'colonial': 'Vila Pery', 'modern': 'Chimoio', 'country': 'Mozambique', 'era': '1916–1975'},
    {'colonial': 'Porto Amélia', 'modern': 'Pemba', 'country': 'Mozambique', 'era': '1904–1976'},
    {'colonial': 'Nova Lisboa', 'modern': 'Huambo', 'country': 'Angola', 'era': '1928–1975'},
    {'colonial': 'Sá da Bandeira', 'modern': 'Lubango', 'country': 'Angola', 'era': '1885–1975'},
    {'colonial': 'São Paulo da Assunção de Loanda', 'modern': 'Luanda', 'country': 'Angola', 'era': '1576–1975'},
    {'colonial': 'Bathurst', 'modern': 'Banjul', 'country': 'The Gambia', 'era': '1816–1973'},
    {'colonial': 'Fort-Lamy', 'modern': "N'Djamena", 'country': 'Chad', 'era': '1900–1973'},
    {'colonial': 'Fort-Archambault', 'modern': 'Sarh', 'country': 'Chad', 'era': '1899–1972'},
    {'colonial': 'Usumbura', 'modern': 'Bujumbura', 'country': 'Burundi', 'era': '1897–1962'},
    {'colonial': 'Astrida', 'modern': 'Butare / Huye', 'country': 'Rwanda', 'era': '1929–1962'},
    {'colonial': 'Broken Hill', 'modern': 'Kabwe', 'country': 'Zambia', 'era': '1902–1966'},
    {'colonial': 'Fort Jameson', 'modern': 'Chipata', 'country': 'Zambia', 'era': '1899–1969'},
    {'colonial': 'Abercorn', 'modern': 'Mbala', 'country': 'Zambia', 'era': '1893–1968'},
    {'colonial': 'Fort Johnston', 'modern': 'Mangochi', 'country': 'Malawi', 'era': '1891–1964'},
    {'colonial': 'Port Herald', 'modern': 'Nsanje', 'country': 'Malawi', 'era': '1890s–1964'},
    {'colonial': 'Santa Isabel', 'modern': 'Malabo', 'country': 'Equatorial Guinea', 'era': '1843–1973'},
    {'colonial': 'Fernando Pó', 'modern': 'Bioko', 'country': 'Equatorial Guinea', 'era': '1472–1973'},
    {'colonial': 'Port Elizabeth', 'modern': 'Gqeberha', 'country': 'South Africa', 'era': '1820–2021'},
    {'colonial': "King William's Town", 'modern': 'Qonce', 'country': 'South Africa', 'era': '1835–2021'},
    {'colonial': 'Grahamstown', 'modern': 'Makhanda', 'country': 'South Africa', 'era': '1812–2018'},
    {'colonial': 'Pietersburg', 'modern': 'Polokwane', 'country': 'South Africa', 'era': '1886–2003'},
    {'colonial': 'Nelspruit', 'modern': 'Mbombela', 'country': 'South Africa', 'era': '1905–2009'},
    {'colonial': 'Mafeking', 'modern': 'Mahikeng', 'country': 'South Africa', 'era': '1885–1980'},
]

WD_LANGS = ['en', 'fr', 'pt', 'am', 'ti', 'so', 'sw', 'yo', 'ig', 'ha', 'zu', 'xh', 'af', 'nl', 'de', 'it', 'ar']


def _wd_extract_claims(claims: dict, prop: str) -> tuple[list[str], list[str], list[dict]]:
    vals: list[str] = []
    qids: list[str] = []
    coords: list[dict] = []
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
        elif dtype == 'globecoordinate' and isinstance(val, dict):
            coords.append({
                'latitude': val.get('latitude'),
                'longitude': val.get('longitude'),
            })
        elif dtype == 'monolingualtext' and isinstance(val, dict):
            txt = val.get('text')
            lang = val.get('language')
            if txt:
                vals.append(f'{txt} ({lang})' if lang else txt)
    return vals, qids, coords


def _match_toponym_crosswalk(query: str) -> list[dict[str, str]]:
    qf = fold_ascii(query).lower().strip()
    matches = []
    for row in COLONIAL_TOPONYM_CROSSWALK:
        if qf in fold_ascii(row['colonial']).lower() or qf in fold_ascii(row['modern']).lower():
            matches.append(row)
    return matches


def cmd_wikidata_africa_places(args: argparse.Namespace) -> dict:
    """Resolve African places (colonial <-> Indigenous) & coordinates via Wikidata MediaWiki API."""
    limit = min(max(args.limit, 1), 15)
    query_str = args.query.strip()
    lang = args.language.strip() or 'en'

    s_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': query_str,
        'language': lang,
        'type': 'item',
        'limit': str(limit),
        'format': 'json',
    })
    sdata = rate_limited_get_json(s_url)
    hits = sdata.get('search') or []
    crosswalk_hits = _match_toponym_crosswalk(query_str)

    query_urls = [s_url]
    ids: list[str] = []
    seen_ids: set[str] = set()

    if crosswalk_hits:
        modern_q = crosswalk_hits[0]['modern'].split('/')[0].strip()
        if fold_ascii(modern_q).lower() != fold_ascii(query_str).lower():
            m_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
                'action': 'wbsearchentities',
                'search': modern_q,
                'language': lang,
                'type': 'item',
                'limit': str(min(limit, 3)),
                'format': 'json',
            })
            query_urls.append(m_url)
            mdata = rate_limited_get_json(m_url)
            for mh in mdata.get('search') or []:
                qid = mh.get('id')
                if qid and qid not in seen_ids:
                    seen_ids.add(qid)
                    ids.append(qid)

    for h in hits:
        qid = h.get('id')
        if qid and qid not in seen_ids:
            seen_ids.add(qid)
            ids.append(qid)
    ids = ids[:limit]

    if not ids:
        return {
            'archive': 'Wikidata MediaWiki Action API — African Toponyms & Historical Coordinates',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'query': query_str,
            'query_urls': query_urls,
            'colonial_toponym_crosswalk_matches': crosswalk_hits,
            'returned': 0,
            'records': [],
        }

    e_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|aliases|descriptions|claims',
        'languages': '|'.join(WD_LANGS),
        'format': 'json',
    })
    query_urls.append(e_url)
    edata = rate_limited_get_json(e_url)
    entities = edata.get('entities') or {}

    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P17', 'P131', 'P31', 'P1366', 'P1365'):
            _, qlist, _ = _wd_extract_claims(claims, prop)
            ref_qids.update(qlist[:4])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        r_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en|fr|pt',
            'format': 'json',
        })
        rdata = rate_limited_get_json(r_url)
        for rqid, rent in (rdata.get('entities') or {}).items():
            lbls = rent.get('labels') or {}
            lbl = (
                lbls.get('en', {}).get('value')
                or lbls.get('fr', {}).get('value')
                or lbls.get('pt', {}).get('value')
            )
            if lbl:
                ref_labels[rqid] = lbl

    records = []
    for qid in ids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        labels_out = {k: v['value'] for k, v in (ent.get('labels') or {}).items() if v.get('value')}
        aliases_out = {}
        for lk, alist in (ent.get('aliases') or {}).items():
            vals_a = [a['value'] for a in alist if a.get('value')]
            if vals_a:
                aliases_out[lk] = vals_a[:8]

        _, p31_qids, _ = _wd_extract_claims(claims, 'P31')
        _, p17_qids, _ = _wd_extract_claims(claims, 'P17')
        _, p131_qids, _ = _wd_extract_claims(claims, 'P131')
        _, _, coords = _wd_extract_claims(claims, 'P625')
        geonames_ids, _, _ = _wd_extract_claims(claims, 'P1566')
        official_names, _, _ = _wd_extract_claims(claims, 'P1448')
        inception, _, _ = _wd_extract_claims(claims, 'P571')

        records.append({
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label_en': labels_out.get('en') or labels_out.get(lang),
            'description': (ent.get('descriptions') or {}).get('en', {}).get('value'),
            'instance_of': [ref_labels.get(x, x) for x in p31_qids[:4]],
            'countries_p17': [ref_labels.get(x, x) for x in p17_qids[:5]],
            'admin_territories_p131': [ref_labels.get(x, x) for x in p131_qids[:5]],
            'coordinates_p625': coords[:1],
            'geonames_id_p1566': geonames_ids[:2],
            'official_names_p1448': official_names[:5],
            'inception_p571': inception[:2],
            'multilingual_labels': labels_out,
            'aliases': aliases_out,
        })

    return {
        'archive': 'Wikidata MediaWiki Action API — African Toponyms & Historical Coordinates',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': query_str,
        'query_urls': query_urls,
        'colonial_toponym_crosswalk_matches': crosswalk_hits,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 5. Deterministic Tool: Ethiopian (Ge'ez / Amete Mihret) <-> Gregorian
# ---------------------------------------------------------------------------

ETH_MONTHS: list[tuple[int, str, str, str]] = [
    (1, 'Meskerem', 'መስከረም', '30 days (New Year / Enkutatash)'),
    (2, 'Tikimt', 'ጥቅምት', '30 days'),
    (3, 'Hidar', 'ኅዳር', '30 days'),
    (4, 'Tahsas', 'ታኅሣሥ', '30 days'),
    (5, 'Tir', 'ጥር', '30 days'),
    (6, 'Yekatit', 'የካቲት', '30 days'),
    (7, 'Megabit', 'መጋቢት', '30 days'),
    (8, 'Miazia', 'ሚያዝያ', '30 days'),
    (9, 'Ginbot', 'ግንቦት', '30 days'),
    (10, 'Sene', 'ሰኔ', '30 days'),
    (11, 'Hamle', 'ሐምሌ', '30 days'),
    (12, 'Nehase', 'ነሐሴ', '30 days'),
    (13, 'Pagume', 'ጳጉሜን', '5 days (6 in leap year when eth_year % 4 == 3)'),
]

# JDN % 7 == 0 is Monday in standard astronomical JDN
WEEKDAYS: list[tuple[str, str, str]] = [
    ('Monday', 'Segno', 'ሰኞ'),
    ('Tuesday', 'Maksegno', 'ማክሰኞ'),
    ('Wednesday', 'Rob', 'ረቡዕ'),
    ('Thursday', 'Hamus', 'ሐሙስ'),
    ('Friday', 'Arb', 'ዓርብ'),
    ('Saturday', 'Kidame', 'ቅዳሜ'),
    ('Sunday', 'Ehud', 'እሑድ'),
]


def is_ethiopian_leap_year(year: int) -> bool:
    return (year % 4) == 3


def is_gregorian_leap_year(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def gregorian_to_jdn(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045


def jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


def jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    b = 0
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


def ethiopian_to_jdn(y: int, m: int, d: int) -> int:
    return ETH_EPOCH + 365 * (y - 1) + (y // 4) + 30 * (m - 1) + (d - 1)


def jdn_to_ethiopian(jdn: int) -> tuple[int, int, int]:
    days = jdn - ETH_EPOCH
    q, r = divmod(days, 1461)
    if r < 365:
        y_off, doy = 0, r
    elif r < 730:
        y_off, doy = 1, r - 365
    elif r < 1096:
        y_off, doy = 2, r - 730
    else:
        y_off, doy = 3, r - 1096
    year = 4 * q + y_off + 1
    month = (doy // 30) + 1
    day = (doy % 30) + 1
    return year, month, day


def _parse_ymd(date_str: str) -> tuple[int, int, int]:
    m = re.fullmatch(r'\s*(\d{1,4})-(\d{1,2})-(\d{1,2})\s*', date_str)
    if not m:
        raise ValueError(f'Date must be YYYY-MM-DD, got: {date_str!r}')
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def cmd_ethiopian_calendar_convert(args: argparse.Namespace) -> dict:
    """Deterministic bijective Ethiopian (Ge'ez / Amete Mihret) <-> Gregorian conversion."""
    cal_from = args.cal_from.lower()
    y, m, d = _parse_ymd(args.date)

    if cal_from == 'ethiopian':
        if y < 1:
            raise ValueError('Ethiopian Amete Mihret year must be >= 1')
        if not (1 <= m <= 13):
            raise ValueError(f'Ethiopian month must be 1..13, got {m}')
        max_day = (6 if is_ethiopian_leap_year(y) else 5) if m == 13 else 30
        if not (1 <= d <= max_day):
            raise ValueError(
                f'Invalid Ethiopian day {d} for month {m} in year {y} (valid: 1..{max_day})'
            )
        jdn = ethiopian_to_jdn(y, m, d)
        ey, em, ed = y, m, d
        gy, gm, gd = jdn_to_gregorian(jdn)
    elif cal_from == 'gregorian':
        if not (1 <= m <= 12):
            raise ValueError(f'Gregorian month must be 1..12, got {m}')
        greg_days = [
            31,
            29 if is_gregorian_leap_year(y) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
        ]
        if not (1 <= d <= greg_days[m - 1]):
            raise ValueError(f'Invalid Gregorian day {d} for {y:04d}-{m:02d}')
        jdn = gregorian_to_jdn(y, m, d)
        if jdn < ETH_EPOCH:
            raise ValueError('Date precedes Ethiopian Amete Mihret epoch (Meskerem 1, 1 EC = 8 CE)')
        gy, gm, gd = y, m, d
        ey, em, ed = jdn_to_ethiopian(jdn)
    else:
        raise ValueError(f'Unsupported calendar: {args.cal_from}')

    jy, jm, jd = jdn_to_julian(jdn)
    wd_en, wd_am, wd_gez = WEEKDAYS[jdn % 7]
    _, em_name, em_gez, em_note = ETH_MONTHS[em - 1]
    eth_leap = is_ethiopian_leap_year(ey)

    return {
        'tool': 'Deterministic Ethiopian (Ge\'ez / Amete Mihret) <-> Gregorian Converter',
        'epoch_jdn': ETH_EPOCH,
        'input_calendar': cal_from,
        'input_date': f'{y:04d}-{m:02d}-{d:02d}',
        'julian_day_number': jdn,
        'weekday': {
            'english': wd_en,
            'amharic_latin': wd_am,
            'geez_script': wd_gez,
        },
        'ethiopian': {
            'date': f'{ey:04d}-{em:02d}-{ed:02d}',
            'year': ey,
            'month': em,
            'month_name': em_name,
            'month_geez': em_gez,
            'month_length_note': em_note,
            'day': ed,
            'formatted': f'{em_name} {ed}, {ey} E.C. ({em_gez} {ed}, {ey})',
            'is_leap_year': eth_leap,
            'pagume_days': 6 if eth_leap else 5,
            'era': 'Amete Mihret (ዓመተ ምሕረት)',
        },
        'gregorian': {
            'date': f'{gy:04d}-{gm:02d}-{gd:02d}',
            'year': gy,
            'month': gm,
            'day': gd,
            'is_leap_year': is_gregorian_leap_year(gy),
        },
        'julian_proleptic': {
            'date': f'{jy:04d}-{jm:02d}-{jd:02d}',
        },
        'genealogical_notes': [
            'Ethiopian calendar has 12 months of 30 days plus 13th month Pagume (5 days, or 6 when eth_year % 4 == 3).',
            'Ethiopian New Year (Meskerem 1) falls on Gregorian September 11 (or September 12 following an Ethiopian leap year, e.g., Meskerem 1, 2016 EC = 2023-09-12; Meskerem 1, 2017 EC = 2024-09-11).',
            'Year offset: 7 years behind Gregorian between Meskerem 1 and Tahsas 22 (Sep 11/12–Dec 31), and 8 years behind Gregorian between Tahsas 23 and Pagume 5/6 (Jan 1–Sep 10/11).',
            'Older Ethiopian Orthodox Tewahedo church manuscripts may also use Amete Alem (Creation Era, +5500 years above Amete Mihret) or Evangelist year cycles (Matewos, Marqos, Luqas, Yohannes).',
        ],
    }


# ---------------------------------------------------------------------------
# 6. Deterministic Tool: African Naming Systems & Orthography Decoder
# ---------------------------------------------------------------------------

ETHIOPIAN_TITLES: dict[str, str] = {
    'ato': 'Mr. / Gentleman (civic honorific — NOT part of given or father name)',
    'woizero': 'Mrs. / Madam (civic honorific — NOT a surname)',
    'w/ro': 'Abbreviation for Woizero (Mrs.)',
    'woizerit': 'Miss / Ms. (civic honorific)',
    'w/t': 'Abbreviation for Woizerit (Miss)',
    'ras': 'Prince / High Duke (traditional noble/military title, e.g., Ras Makonnen)',
    'dejazmach': 'Commander of the Gate (senior politico-military title)',
    'dej': 'Abbreviation for Dejazmach',
    'fitawrari': 'Commander of the Vanguard (traditional military title)',
    'grazmach': 'Commander of the Left Wing (traditional military title)',
    'kegnazmach': 'Commander of the Right Wing (traditional military title)',
    'blatta': 'Court official / scholar title',
    'bitwoded': 'Beloved / Chief Counselor to the Crown',
    'lij': 'Noble youth / royal-descended young man (e.g., Lij Iyasu)',
    'emebet': 'Lady (traditional noble female title)',
    'abba': 'Father / monastic or clerical title (also honorific horse-name prefix)',
    'abuna': 'Bishop / Patriarch (Ethiopian/Eritrean Orthodox title)',
    'qes': 'Priest (Ethiopian/Eritrean Orthodox)',
    'memher': 'Teacher / Abbot (ecclesiastical title)',
    'haleqa': 'Church scholar / administrator',
    'negus': 'King',
    'atse': 'Emperor',
    'itege': 'Empress',
    'sheikh': 'Islamic religious/community title',
    'haji': 'Person who completed the Hajj pilgrimage',
}

ETHIOPIAN_COMPOUND_PARTS: set[str] = {
    'haile', 'gebre', 'wolde', 'welde', 'tekle', 'kidane', 'tesfa', 'tesfaye',
    'tsegaye', 'habte', 'berhane', 'mekonnen', 'makonnen', 'abebe', 'kebede',
    'selassie', 'mariam', 'mikael', 'michael', 'gabriel', 'giorgis', 'haymanot',
    'medhin', 'yesus', 'iyesus', 'kristos', 'egziabher', 'worku', 'alemayehu',
}

AKAN_DAY_NAMES: dict[str, dict[str, str]] = {
    'kwasi': {'day': 'Sunday (Kwasiada)', 'gender': 'Male', 'variants': 'Kwasi, Kwesi, Akwasi, Siisi'},
    'kwesi': {'day': 'Sunday (Kwasiada)', 'gender': 'Male', 'variants': 'Kwasi, Kwesi, Akwasi, Siisi'},
    'akwasi': {'day': 'Sunday (Kwasiada)', 'gender': 'Male', 'variants': 'Kwasi, Kwesi, Akwasi, Siisi'},
    'akosua': {'day': 'Sunday (Kwasiada)', 'gender': 'Female', 'variants': 'Akosua, Esi, Akosiwa'},
    'esi': {'day': 'Sunday (Kwasiada)', 'gender': 'Female', 'variants': 'Akosua, Esi'},
    'kwadwo': {'day': 'Monday (Edwoada)', 'gender': 'Male', 'variants': 'Kwadwo, Kojo, Kodjo, Jojo'},
    'kojo': {'day': 'Monday (Edwoada)', 'gender': 'Male', 'variants': 'Kwadwo, Kojo, Kodjo, Jojo'},
    'kodjo': {'day': 'Monday (Edwoada)', 'gender': 'Male', 'variants': 'Kwadwo, Kojo, Kodjo, Jojo'},
    'adwoa': {'day': 'Monday (Edwoada)', 'gender': 'Female', 'variants': 'Adwoa, Adjoa, Ajua'},
    'adjoa': {'day': 'Monday (Edwoada)', 'gender': 'Female', 'variants': 'Adwoa, Adjoa, Ajua'},
    'kwabena': {'day': 'Tuesday (Benada)', 'gender': 'Male', 'variants': 'Kwabena, Kobina, Ebo, Komla'},
    'kobina': {'day': 'Tuesday (Benada)', 'gender': 'Male', 'variants': 'Kwabena, Kobina, Ebo'},
    'abena': {'day': 'Tuesday (Benada)', 'gender': 'Female', 'variants': 'Abena, Abenaa, Araba'},
    'abenaa': {'day': 'Tuesday (Benada)', 'gender': 'Female', 'variants': 'Abena, Abenaa, Araba'},
    'araba': {'day': 'Tuesday (Benada / Fante)', 'gender': 'Female', 'variants': 'Abena, Araba'},
    'kwaku': {'day': 'Wednesday (Wukuada)', 'gender': 'Male', 'variants': 'Kwaku, Kweku, Abeiku, Kuuku'},
    'kweku': {'day': 'Wednesday (Wukuada)', 'gender': 'Male', 'variants': 'Kwaku, Kweku, Abeiku'},
    'akua': {'day': 'Wednesday (Wukuada)', 'gender': 'Female', 'variants': 'Akua, Ekua, Kukua'},
    'ekua': {'day': 'Wednesday (Wukuada / Fante)', 'gender': 'Female', 'variants': 'Akua, Ekua, Kukua'},
    'yaw': {'day': 'Thursday (Yawoada)', 'gender': 'Male', 'variants': 'Yaw, Yao, Ekow, Kwaw'},
    'yao': {'day': 'Thursday (Yawoada)', 'gender': 'Male', 'variants': 'Yaw, Yao, Ekow, Kwaw'},
    'ekow': {'day': 'Thursday (Yawoada / Fante)', 'gender': 'Male', 'variants': 'Yaw, Ekow'},
    'yaa': {'day': 'Thursday (Yawoada)', 'gender': 'Female', 'variants': 'Yaa, Ya, Aba, Baaba'},
    'aba': {'day': 'Thursday (Yawoada / Fante)', 'gender': 'Female', 'variants': 'Yaa, Aba'},
    'kofi': {'day': 'Friday (Fiada)', 'gender': 'Male', 'variants': 'Kofi, Fiifi, Koffi'},
    'koffi': {'day': 'Friday (Fiada)', 'gender': 'Male', 'variants': 'Kofi, Koffi, Fiifi'},
    'afia': {'day': 'Friday (Fiada)', 'gender': 'Female', 'variants': 'Afia, Afua, Efia, Efua'},
    'afua': {'day': 'Friday (Fiada)', 'gender': 'Female', 'variants': 'Afia, Afua, Efia, Efua'},
    'efua': {'day': 'Friday (Fiada / Fante)', 'gender': 'Female', 'variants': 'Afia, Afua, Efua'},
    'kwame': {'day': 'Saturday (Memeneda)', 'gender': 'Male', 'variants': 'Kwame, Kwamina, Ato, Kwamena'},
    'kwamina': {'day': 'Saturday (Memeneda)', 'gender': 'Male', 'variants': 'Kwame, Kwamina, Ato'},
    'ama': {'day': 'Saturday (Memeneda)', 'gender': 'Female', 'variants': 'Ama, Amma'},
    'amma': {'day': 'Saturday (Memeneda)', 'gender': 'Female', 'variants': 'Ama, Amma'},
}

AKAN_SPECIAL_NAMES: dict[str, str] = {
    'mensah': 'Third consecutive male child (or 3rd child)',
    'mansa': 'Third consecutive female child',
    'anane': 'Fourth child',
    'nkrumah': 'Ninth child (or born to mother after 9th)',
    'nsiah': 'Sixth child',
    'badu': 'Tenth child',
    'panyin': 'Elder of twins',
    'kakra': 'Younger of twins',
    'atta': 'Twin',
    'tawia': 'Child born immediately after twins',
    'nyankomago': 'Second child born after twins',
    'osei': 'Classic Asante/Akan stool/family name',
    'boateng': 'Classic Akan surname',
    'appiah': 'Classic Akan surname',
    'owusu': 'Classic Akan surname',
    'asante': 'Asante / Akan lineage name',
    'agyeman': 'Classic Akan surname (Savior of the nation)',
    'opoku': 'Classic Akan surname',
    'danquah': 'Classic Akan surname',
    'kufuor': 'Classic Akan surname',
}

AKAN_ABUSUA_CLANS: list[str] = [
    'Oyoko (Kumasi royal stool)',
    'Bretuo',
    'Agona',
    'Asakyiri',
    'Asenie',
    'Aduana',
    'Asuna (Asona)',
    'Ekoɔna',
]

MANDE_WOLOF_JAMMU: dict[str, str] = {
    'diop': 'Wolof/Senegambian clan name (Jammu; often Job / Jobe in The Gambia)',
    'ndiaye': 'Wolof/Senegambian clan name (often Njie / N\'Jie in The Gambia)',
    'njie': 'Anglophone Gambian spelling of Wolof Ndiaye',
    'fall': 'Wolof/Senegambian clan name (related to Damel/Cayor lineages)',
    'faye': 'Serer/Senegambian clan name',
    'sarr': 'Serer/Wolof clan name (often Saho/Sarr in Gambia)',
    'seck': 'Wolof clan name',
    'mbaye': 'Wolof clan name',
    'gueye': 'Wolof clan name',
    'thiam': 'Wolof/Toucouleur clan name',
    'diallo': 'Fulani/Pulaar clan name (Jalloh / Jallow in Sierra Leone & The Gambia; Diallo in Guinea/Senegal/Mali)',
    'jalloh': 'Anglophone Sierra Leone/Gambia spelling of Fulani Diallo',
    'jallow': 'Anglophone Gambian spelling of Fulani Diallo',
    'barry': 'Fulani/Pulaar clan name (Bari / Barry)',
    'sow': 'Fulani/Pulaar clan name (also Soh)',
    'ba': 'Fulani/Pulaar clan name (also Bah in Sierra Leone/Liberia)',
    'bah': 'Anglophone Sierra Leone/Gambia/Liberia spelling of Fulani Ba',
    'kane': 'Toucouleur/Fulani clan name',
    'sy': 'Toucouleur/Fulani clan name',
    'traore': 'Mande/Bambara/Malinké clan name (Tarawally in Sierra Leone)',
    'tarawally': 'Anglophone Sierra Leone spelling of Mande Traoré',
    'keita': 'Mande/Malinké royal clan (Sundiata Keita lineage)',
    'toure': 'Mande/Soninke/Songhai clan name (Ture / Turay in Sierra Leone)',
    'turay': 'Anglophone Sierra Leone spelling of Mande Touré',
    'camara': 'Mande/Susu/Malinké clan name (Kamara in Sierra Leone/Liberia)',
    'kamara': 'Anglophone Sierra Leone/Liberia spelling of Mande Camara',
    'cisse': 'Soninke/Mande clerical clan (Sise / Sesay in Sierra Leone)',
    'sesay': 'Anglophone Sierra Leone spelling of Mande Cissé',
    'konate': 'Mande clan name (also Kone / Konneh)',
    'kone': 'Mande/Senufo clan name (Konneh in Liberia/Sierra Leone)',
    'coulibaly': 'Bambara/Mande clan name (Kulibali)',
    'kouyate': 'Mande Jeli / Griot hereditary oral-historian clan',
    'diabate': 'Mande Jeli / Griot hereditary oral-historian clan (Jobarteh in Gambia)',
    'jobarteh': 'Anglophone Gambian spelling of Mande Griot clan Diabaté',
    'sissoko': 'Mande clan name (Sissoko / Cissokho)',
    'sankare': 'Fulani/Mande clan (Sangaré)',
    'sangare': 'Fulani/Mande clan (Sangaré)',
    'sidibe': 'Fulani/Wassoulou clan (Sidibé)',
    'dembele': 'Mande/Bambara clan (Dembélé)',
    'kargbo': 'Temne/Sierra Leone clan name',
    'koroma': 'Temne/Limba/Sierra Leone clan name',
    'conteh': 'Mande/Sierra Leone clan (Konte / Conteh)',
    'bangura': 'Temne/Susu/Sierra Leone clan name',
}

SOMALI_TOKENS: set[str] = {
    'abdi', 'cabdi', 'mohamed', 'maxamed', 'hassan', 'xasan', 'ali', 'cali',
    'farah', 'faarax', 'warsame', 'guleed', 'guled', 'dualeh', 'duale',
    'barre', 'siad', 'samatar', 'osman', 'cusmaan', 'ibrahim', 'ibraahim',
    'yusuf', 'yuusuf', 'ahmed', 'axmed', 'omar', 'cumar', 'ismaaciil', 'ismail',
    'nur', 'nuur', 'mire', 'hirsi', 'xirsi', 'jama', 'jaamac', 'elmi', 'cilmi',
    'shiikh', 'sheikh', 'haji', 'xaaji', 'halima', 'xaliimo', 'fatima', 'faadumo',
    'amina', 'aamina', 'khadija', 'khadiijo', 'reer', 'bah', 'bin', 'ibn',
}

CAPE_TOPONYMIC_SURNAMES: dict[str, str] = {
    'van de kaap': 'Cape-born enslaved or freed person ("of the Cape") in 1658–1834 Cape Colony records',
    'van der kaap': 'Cape-born enslaved or freed person ("of the Cape")',
    'van die kaap': 'Afrikaans spelling of "van de Kaap"',
    'van bengalen': 'Enslaved/freed ancestor brought to Cape Colony from Bengal (Bay of Bengal)',
    'van bengal': 'Variant of van Bengalen',
    'van malabar': 'Enslaved/freed ancestor from Malabar Coast (SW India)',
    'van paliacate': 'Enslaved/freed ancestor from Pulicat (Coromandel Coast, India)',
    'van ceylon': 'Enslaved/freed ancestor from Sri Lanka (VOC Ceylon)',
    'van macassar': 'Enslaved/freed/exiled ancestor from Makassar (Sulawesi, Indonesia)',
    'van makassar': 'Variant of van Macassar',
    'van bougies': 'Enslaved/freed ancestor from Bugis (South Sulawesi, Indonesia)',
    'van boegies': 'Variant of van Bougies',
    'van java': 'Enslaved/freed ancestor from Java (VOC Batavia)',
    'van batavia': 'Enslaved/freed ancestor from Batavia (Jakarta)',
    'van bali': 'Enslaved/freed ancestor from Bali',
    'van timor': 'Enslaved/freed ancestor from Timor',
    'van madagascar': 'Enslaved/freed ancestor brought to Cape Colony from Madagascar',
    'van mosambiek': 'Enslaved/freed ancestor from Mozambique (East African slave trade)',
    'van mozambique': 'Variant of van Mosambiek',
    'van angola': 'Enslaved/freed ancestor from Angola (esp. 1658 Amersfoort / Hasselt arrivals)',
    'van guinee': 'Enslaved/freed ancestor from West African Guinea coast (1658 Hasselt)',
    'van rio de la goa': 'Enslaved/freed ancestor from Delagoa Bay (Maputo, Mozambique)',
}

SOUTH_AFRICAN_SURNAMES: dict[str, str] = {
    'dlamini': 'Swazi/Zulu/Xhosa clan surname (Izithakazelo: Nkosi, Sibalukhulu)',
    'khumalo': 'Zulu/Ndebele royal clan (Mzilikazi lineage; Izithakazelo: Mntungwa)',
    'ndlovu': 'Zulu/Ndebele clan (Gatsheni, Boyabenyathi)',
    'nkosi': 'Zulu/Swazi clan (Dlamini, Ndlangamandla)',
    'mkhize': 'Zulu clan (Khabazela, Gubhela, Mthimkhulu)',
    'buthelezi': 'Zulu clan (Shenge, Sokwalisa, Mnyamana)',
    'zulu': 'Zulu royal clan (Ndabezitha, Mageba, Phunga)',
    'nxumalo': 'Zulu/Ndwandwe clan (Zwide, Mkhatshwa, Ndwandwe)',
    'madiba': 'Thembu Xhosa clan praise name (Nelson Mandela lineage)',
    'tambo': 'Xhosa/Mpondomise lineage',
    'radebe': 'Hlubi/Zulu clan (Mthimkhulu, Bhungane)',
    'mokoena': 'Basotho/Bakoena totem clan (Crocodile)',
    'molefe': 'Tswana/Sotho surname',
    'moyo': 'Shona/Ndebele mutupo (Heart clan, Zimbabwe)',
    'ncube': 'Ndebele/Kalanga totem (Monkey/Baboon)',
    'sibanda': 'Ndebele clan surname',
    'banda': 'Chewa/Ngoni clan (Malawi/Zambia/Zimbabwe)',
    'phiri': 'Chewa clan (Malawi/Zambia/Mozambique)',
    'van der merwe': 'Cape Dutch Stamvader Willem Schalksz van der Merwe (1661)',
    'van zyl': 'Cape Dutch Stamvader Willem van Zyl (c. 1695)',
    'du plessis': 'Cape Huguenot Stamvader Jean Prieur du Plessis (1688)',
    'de villiers': 'Cape Huguenot Stamvader brothers Abraham, Pierre & Jacob de Villiers (1689)',
    'du toit': 'Cape Huguenot Stamvader François & Guillaume du Toit (1686)',
    'le roux': 'Cape Huguenot Stamvader Jean & Gabriel le Roux (1688)',
    'nel': 'Cape Dutch/Huguenot Stamvader Guillaume Néel (1688)',
    'botha': 'Cape Dutch/German Stamvader Friedrich Both (1678)',
    'coetzee': 'Cape Dutch Stamvader Dirk Coetzee (1679)',
    'pretorius': 'Cape Dutch Stamvader Johannes Pretorius (1666)',
    'kruger': 'Cape German Stamvader Jacob Krüger (1713)',
}

KRIO_LIBERIA_SURNAMES: dict[str, str] = {
    'cole': 'Classic Sierra Leone Krio / Liberated African or Nova Scotian surname',
    'coker': 'Classic Sierra Leone Krio surname (also Yoruba-Krio)',
    'caulker': 'Sierra Leone Sherbro-British Afro-European trade family (Corker/Caulker, Plantain Island 1690s+)',
    'cleveland': 'Sierra Leone Banana Islands Afro-British lineage (1700s+)',
    'rogers': 'Sierra Leone Gallinas/Pujehun Afro-British family (1680s+)',
    'tucker': 'Sierra Leone Sherbro/Bonthe Afro-European family',
    'macauley': 'Classic Sierra Leone Krio surname (linked to Zachary Macaulay / Liberated Africans)',
    'easmon': 'Prominent Sierra Leone Krio medical/civil lineage',
    'margai': 'Sierra Leone Mende political lineage',
    'during': 'Classic Sierra Leone Krio surname',
    'decker': 'Classic Sierra Leone Krio surname',
    'metzger': 'Sierra Leone Krio (German Basel/CMS missionary sponsorship origin)',
    'renner': 'Sierra Leone Krio (CMS missionary Melchior Renner sponsorship origin)',
    'barclay': 'Prominent Americo-Liberian surname (Barbadian migration 1865)',
    'tubman': 'Americo-Liberian surname (Georgia ACS origins, Maryland in Liberia)',
    'tolbert': 'Americo-Liberian surname (South Carolina ACS origins)',
    'roberts': 'Americo-Liberian surname (Joseph Jenkins Roberts, Virginia ACS 1829)',
    'russwurm': 'Americo-Liberian surname (John Brown Russwurm, Maryland in Liberia)',
    'roye': 'Americo-Liberian surname (Edward James Roye, Ohio)',
    'benson': 'Americo-Liberian surname (Stephen Allen Benson, Maryland)',
}

YORUBA_PREFIXES = ('ade', 'olu', 'oba', 'ola', 'oye', 'akin', 'bab', 'ogun', 'sango', 'ifa', 'oyin', 'ope', 'temi', 'ayom')
IGBO_DAY_SURNAMES = {
    'okafor': 'Igbo male born on Afor market day (Nwa + Oka + Afor)',
    'okonkwo': 'Igbo male born on Nkwo market day',
    'okeke': 'Igbo male born on Eke market day (also Nweke)',
    'okorie': 'Igbo male born on Orie/Oye market day (also Nworie)',
    'nwafor': 'Igbo child born on Afor market day',
    'nwankwo': 'Igbo child born on Nkwo market day',
    'nweke': 'Igbo child born on Eke market day',
    'nworie': 'Igbo child born on Orie market day',
}

SWAHILI_EAST_AFRICA_TOKENS: dict[str, str] = {
    'bin': 'Arabic/Swahili patrilineal connector ("son of") — separates given name from father\'s given name',
    'binti': 'Arabic/Swahili patrilineal connector ("daughter of")',
    'mwana': 'Swahili/Bantu honorific or "child of" prefix (e.g., Mwanahamisi, Mwanakombo)',
    'mwinyi': 'Coastal Swahili title ("chief/lord")',
    'sharif': 'Swahili/Hadrami Sayyid lineage title (claims descent via Ba-Alawi/Hadramaut corridors)',
    'wasswa': 'Luganda/Buganda elder male twin name (plus younger twin Kato)',
    'kato': 'Luganda/Buganda younger male twin name',
    'babirye': 'Luganda/Buganda elder female twin name (plus younger twin Nakato)',
    'nakato': 'Luganda/Buganda younger female twin name',
    'ochieng': 'Dholuo (Kenya/Uganda/Tanzania) male born when the sun shines (daytime; female Achieng)',
    'achieng': 'Dholuo female born when the sun shines',
    'otieno': 'Dholuo male born at night (female Atieno)',
    'atieno': 'Dholuo female born at night',
    'odhiambo': 'Dholuo male born in the evening (female Adhiambo)',
    'okello': 'Luo/Acholi male born after twins (female Akello)',
    'mwangi': 'Kikuyu age-set/lineage name (Kenya); alternates by grandparent generation!',
    'kamau': 'Classic Kikuyu lineage name (Kenya)',
    'njoroge': 'Classic Kikuyu lineage name (Kenya)',
    'kariuki': 'Kikuyu name ("reborn" — named for deceased ancestor)',
}


def cmd_decode_african_naming(args: argparse.Namespace) -> dict:
    """Decode African naming systems, patronymics, day-names, clan marks & colonial orthography."""
    raw_name = args.name.strip()
    trad = args.tradition.lower()
    folded = fold_ascii(raw_name)
    lower_full = folded.lower()
    tokens = [t.strip(".,;:'\"()") for t in re.split(r'\s+', folded) if t.strip(".,;:'\"()")]
    lower_tokens = [t.lower() for t in tokens]

    detections: list[dict] = []
    search_variants: set[str] = {raw_name, folded}

    run_all = trad == 'all'

    # 1. Ethiopian / Eritrean
    if run_all or trad == 'ethiopian-eritrean':
        found_titles = []
        name_tokens = []
        for tok, ltok in zip(tokens, lower_tokens):
            if ltok in ETHIOPIAN_TITLES:
                found_titles.append({'title': tok, 'meaning': ETHIOPIAN_TITLES[ltok]})
            else:
                name_tokens.append(tok)
        eth_compounds = [t for t in name_tokens if t.lower() in ETHIOPIAN_COMPOUND_PARTS]
        if eth_compounds or found_titles or trad == 'ethiopian-eritrean':
            # Detect compound given/father name pairs like "Haile Selassie" or "Gebre Mariam"
            structure_note = (
                'Ethiopian & Eritrean Tigrinya/Amhara naming follows Given + Father\'s Given + '
                'Grandfather\'s Given (NO hereditary Western surname). Women do NOT change their '
                'names upon marriage.'
            )
            parsed_slots = {}
            if len(name_tokens) == 2:
                if name_tokens[0].lower() in ETHIOPIAN_COMPOUND_PARTS and name_tokens[1].lower() in ETHIOPIAN_COMPOUND_PARTS:
                    parsed_slots = {
                        'interpretation_a': f'Single compound baptismal/personal name "{name_tokens[0]} {name_tokens[1]}" (father\'s name omitted, e.g., Emperor Haile Selassie = Tafari Makonnen)',
                        'interpretation_b': f'Given="{name_tokens[0]}", Father\'s Given="{name_tokens[1]}"',
                    }
                else:
                    parsed_slots = {
                        'given_name': name_tokens[0],
                        'fathers_given_name': name_tokens[1],
                        'grandfathers_given_name': 'Ask elders for 3rd+ generation (Abat -> Ayat -> Qidm-Ayat up to 7 generations)',
                    }
            elif len(name_tokens) >= 3:
                parsed_slots = {
                    'given_name': name_tokens[0],
                    'fathers_given_name': name_tokens[1],
                    'grandfathers_given_name': ' '.join(name_tokens[2:]),
                }
            detections.append({
                'tradition': 'ethiopian-eritrean',
                'titles_stripped': found_titles,
                'name_tokens': name_tokens,
                'parsed_patronymic_chain': parsed_slots,
                'rule': structure_note,
                'pitfall': (
                    'Western immigration, passport, and US Social Security records frequently invert '
                    'or split the father\'s and grandfather\'s given names as fake "middle" and "last" '
                    'names, and siblings often share the same 2nd name ONLY if they share a father '
                    '(never assume a wife or mother shares a husband\'s 2nd name!).'
                ),
            })

    # 2. Somali Abtirsi
    if run_all or trad == 'somali':
        somali_hits = [t for t in lower_tokens if t in SOMALI_TOKENS]
        if somali_hits or trad == 'somali':
            # Generate Somali Latin (1972) <-> Colonial British/Italian variants
            v_lat = lower_full.replace('x', 'h').replace('c', 'a')
            search_variants.add(v_lat.title())
            detections.append({
                'tradition': 'somali',
                'matched_tokens': somali_hits,
                'rule': (
                    'Somali genealogy relies on Abtirsi — oral recitation of 10 to 25+ patrilineal '
                    'ancestors (Given -> Father -> Grandfather -> ... -> founding clan such as '
                    'Darod, Hawiye, Dir, Isaaq, or Rahanweyn/Digil-Mirifle). Women retain their '
                    'father\'s lineage name after marriage.'
                ),
                'orthography_trap': (
                    'Somalia adopted Latin orthography in 1972 where "c" = pharyngeal \'ayn (Ali/Cali, '
                    'Abdi/Cabdi, Omar/Cumar), "x" = voiceless h (Hassan/Xasan, Ahmed/Axmed), "q" = uvular, '
                    'and doubled vowels mark length (Yuusuf, Cabdullaahi). Pre-1972 Italian Somaliland '
                    'and British Somaliland records used Italian (sc/gh/c) or English (sh/h/aa) spellings.'
                ),
            })

    # 3. Akan (Ghana / Cote d'Ivoire)
    if run_all or trad == 'akan-ghana':
        day_hits = []
        special_hits = []
        for tok, ltok in zip(tokens, lower_tokens):
            if ltok in AKAN_DAY_NAMES:
                day_hits.append({'token': tok, **AKAN_DAY_NAMES[ltok]})
                for var in AKAN_DAY_NAMES[ltok]['variants'].split(','):
                    search_variants.add(var.strip())
            if ltok in AKAN_SPECIAL_NAMES:
                special_hits.append({'token': tok, 'meaning': AKAN_SPECIAL_NAMES[ltok]})
        if day_hits or special_hits or trad == 'akan-ghana':
            detections.append({
                'tradition': 'akan-ghana',
                'day_names_detected': day_hits,
                'birth_order_or_lineage_tokens': special_hits,
                'abusua_matrilineal_clans': AKAN_ABUSUA_CLANS,
                'rule': (
                    'Akan naming combines a Kra-din (day-of-week soul name) with an Agya-din '
                    '(father-bestowed family/character name, often honoring a paternal elder) and '
                    'birth-order/circumstance names. However, clan identity, stool succession, and '
                    'inheritance pass MATRILINEALLY through the mother\'s Abusua (clan) and Ntoro '
                    'spirit passes patrilineally!'
                ),
                'pitfall': (
                    'Day-names are NOT inherited surnames: a father named Kwame (Saturday) and son '
                    'named Kofi (Friday) will only share a surname if the family adopted an Agya-din '
                    'or colonial Christian surname in the 19th–20th century.'
                ),
            })

    # 4. Yoruba, Igbo & Senegambian/Mande
    if run_all or trad in ('yoruba-igbo-nigeria', 'senegambian-mande'):
        yoruba_hits = [t for t, lt in zip(tokens, lower_tokens) if any(lt.startswith(p) for p in YORUBA_PREFIXES)]
        igbo_hits = [{'token': t, 'meaning': IGBO_DAY_SURNAMES[lt]} for t, lt in zip(tokens, lower_tokens) if lt in IGBO_DAY_SURNAMES]
        mande_hits = [{'token': t, 'meaning': MANDE_WOLOF_JAMMU[lt]} for t, lt in zip(tokens, lower_tokens) if lt in MANDE_WOLOF_JAMMU]
        if yoruba_hits or igbo_hits or mande_hits or trad in ('yoruba-igbo-nigeria', 'senegambian-mande'):
            detections.append({
                'tradition': 'yoruba-igbo-nigeria & senegambian-mande',
                'yoruba_prefix_tokens': yoruba_hits,
                'igbo_market_day_tokens': igbo_hits,
                'senegambian_mande_jammu_tokens': mande_hits,
                'rule': (
                    'Yoruba families trace lineages through Oriki (personal/lineage praise poetry) '
                    'and Oriki Orile (hometown clan praise, e.g., Oyo, Egba, Ijebu); Igbo lineages '
                    'center on Umunna (patrilineal village-kindred) and 4-market-day names '
                    '(Eke, Orie, Afor, Nkwo); Mande/Wolof families trace through Jammu clan names '
                    'preserved by Griots/Jelis.'
                ),
                'colonial_border_orthography_split': (
                    'The same Mande/Fulani clan is spelled Francophone in Senegal/Guinea/Mali vs '
                    'Anglophone in The Gambia/Sierra Leone/Liberia: Diallo=Jalloh/Jallow, Diop=Job, '
                    'Ndiaye=Njie, Camara=Kamara, Touré=Turay, Cissé=Sesay, Traoré=Tarawally, Ba=Bah.'
                ),
            })

    # 5. Sierra Leone Krio & Liberia Americo-Liberian
    if run_all or trad == 'sierra-leone-liberia':
        krio_hits = [{'token': t, 'note': KRIO_LIBERIA_SURNAMES[lt]} for t, lt in zip(tokens, lower_tokens) if lt in KRIO_LIBERIA_SURNAMES]
        if krio_hits or trad == 'sierra-leone-liberia':
            detections.append({
                'tradition': 'sierra-leone-liberia',
                'matched_surnames': krio_hits,
                'rule': (
                    'Sierra Leone Krio & Americo-Liberian families blend 18th/19th-century English, '
                    'Scottish, or German missionary surnames with West/Central African origins. '
                    'In Freetown (1808–1863), ~100,000+ Liberated Africans rescued by the Royal Navy '
                    'from captured slave ships were entered in Vice-Admiralty Court registers (UK TNA '
                    'FO 84 / CO 267 & african-origins.org) with their ORIGINAL African name, ship, '
                    'estimated origin (Aku/Yoruba, Igbo, Hausa, Kongo, Moko), scarification marks, '
                    'and assigned Christian/English surname.'
                ),
                'liberia_note': (
                    'In Liberia, check 1820–1867 American Colonization Society (ACS) ship rolls and '
                    'The African Repository (searchable via ia-african-archives) for US state of '
                    'origin, emancipation status, and Barbados 1865 migrations (e.g., Barclay).'
                ),
            })

    # 6. South Africa / Cape Colony
    if run_all or trad == 'south-africa-cape':
        cape_topo_hits = []
        for k, v in CAPE_TOPONYMIC_SURNAMES.items():
            if k in lower_full:
                cape_topo_hits.append({'pattern': k, 'meaning': v})
        sa_hits = [{'token': t, 'note': SOUTH_AFRICAN_SURNAMES[lt]} for t, lt in zip(tokens, lower_tokens) if lt in SOUTH_AFRICAN_SURNAMES]
        if cape_topo_hits or sa_hits or trad == 'south-africa-cape':
            detections.append({
                'tradition': 'south-africa-cape',
                'cape_toponymic_enslaved_matches': cape_topo_hits,
                'south_african_clan_or_stamvader_matches': sa_hits,
                'rule': (
                    'Three intersecting systems operate in Southern Africa: (1) Bantu Isibongo & '
                    'Izithakazelo (Zulu/Xhosa/Sotho/Tswana/Shona/Ndebele clan praise-names); '
                    '(2) Cape Malay & enslaved "van [Origin]" toponymic names (van de Kaap, '
                    'van Bengalen, van Mozambique, van Madagascar, van Bougies) documented in '
                    '1816–1834 Cape Slavenregisters (SO 6) and DRC baptism books; and (3) Cape '
                    'Dutch/Huguenot Stamvader surnames paired with strict grandchild-naming rules '
                    '(1st son = paternal grandfather, 2nd son = maternal grandfather).'
                ),
            })

    # 7. East Africa / Swahili Coast
    if run_all or trad == 'east-africa-swahili':
        ea_hits = [{'token': t, 'note': SWAHILI_EAST_AFRICA_TOKENS[lt]} for t, lt in zip(tokens, lower_tokens) if lt in SWAHILI_EAST_AFRICA_TOKENS]
        if ea_hits or trad == 'east-africa-swahili':
            detections.append({
                'tradition': 'east-africa-swahili',
                'matched_tokens': ea_hits,
                'rule': (
                    'East African naming spans Swahili/Hadrami Arabic patrilineal nasab chains '
                    '(Given + bin/binti + Father + Grandfather + Nisba clan/town), Buganda '
                    'totemic ekika clans & twin names (Wasswa/Kato, Babirye/Nakato), Luo '
                    'time-of-day/circumstance prefixes (O- male / A- female), and Kikuyu alternating '
                    'grandparent-generation naming (first son = paternal grandfather, second = '
                    'maternal grandfather).'
                ),
            })

    return {
        'tool': 'African Naming Systems, Clan & Colonial Orthography Analyzer',
        'input_name': raw_name,
        'tradition_filter': trad,
        'tokens': tokens,
        'detections': detections,
        'search_variants': sorted(search_variants),
    }


# ---------------------------------------------------------------------------
# 7. Deterministic Tool: 7-Region African Archival Router
# ---------------------------------------------------------------------------

AFRICAN_REGION_PLAYBOOKS: dict[str, dict] = {
    'west-africa-anglo-franco': {
        'region': 'West Africa (Anglophone & Francophone — Nigeria, Ghana, Senegal, Gambia, Guinea, Mali, Benin, Togo, Côte d\'Ivoire, Burkina Faso, Niger)',
        'colonial_eras': [
            'British West Africa: Gold Coast (1821/1874–1957), Lagos Colony (1861), Southern/Northern Nigeria (1900/1914–1960), The Gambia (1816–1965)',
            'French West Africa (AOF, 1895–1960): Senegal (Four Communes Saint-Louis, Gorée, Rufisque, Dakar had full citoyen civil status from 1848/1916!), Soudan (Mali), Guinée, Côte d\'Ivoire, Dahomey (Benin), Haute-Volta (Burkina Faso), Niger, Mauritanie',
            'German Togoland (1884–1914) -> split into British & French Togoland mandates',
        ],
        'primary_archives': [
            'UK National Archives (TNA, Kew — DOCUMENTED): CO 96 (Gold Coast), CO 147 (Lagos), CO 520/583 (Nigeria), CO 87 (Gambia), CO 554 (West Africa), CO 445 (RWAFF military), WO 372 (WWI Africa medals)',
            'French ANOM (Aix-en-Provence — DOCUMENTED): AOF Governor-General series (GGAOF / Sénégal / Dahomey / Côte d\'Ivoire) and État civil for French citizens / Four Communes of Senegal (1830s–1960)',
            'National Archives of Nigeria (Ibadan, Enugu, Kaduna) & PRAAD (Accra, Ghana — ADM series, Native Court & Gold Coast Colony Blue Books)',
            'Live APIs: uk-gazette-africa (colonial civil, estates, RWAFF) & ia-african-archives (Colonial Blue Books, West African directories)',
        ],
        'mission_archives': [
            'Basel Mission Archives (bmarchives.org — DOCUMENTED): Gold Coast (Ghana) 1828–1917 baptized congregations, Twi/Ga linguistic manuscripts, high-res digitized photos',
            'Church Missionary Society (CMS — Cadbury Research Library, Birmingham — DOCUMENTED): Yoruba/Niger Mission (Abeokuta, Lagos, Onitsha; Samuel Ajayi Crowther papers!)',
            'Wesleyan Methodist (SOAS London) & SMA / White Fathers (Rome/Paris) for Dahomey, Côte d\'Ivoire & Upper Volta',
        ],
        'oral_and_community_bridges': [
            'Akan day-names & matrilineal Abusua stools; Yoruba Oriki & Oriki Orile hometown poetry; Igbo Umunna village-kindreds; Senegambian/Mande Griot/Jeli Jammu lineages',
            'Note the 1967–1970 Nigerian Civil War (Biafra) gap: eastern Nigerian registries suffered severe destruction; trace via pre-1967 parish baptisms, London/Nigerian Gazette notices, and ICRC/Red Cross family tracing.',
        ],
    },
    'sierra-leone-liberia-krio': {
        'region': 'Sierra Leone & Liberia (Krio, Liberated Africans, Nova Scotians, Maroons & Americo-Liberians)',
        'colonial_eras': [
            'Sierra Leone: 1787 Province of Freedom; 1792 Black Loyalists from Nova Scotia; 1800 Jamaican Maroons; 1808 British Crown Colony & Freetown Vice-Admiralty Court',
            'Liberia: 1820–1867 American Colonization Society (ACS) & state societies (Maryland in Liberia, Mississippi in Africa, Pennsylvania); 1847 independence',
        ],
        'primary_archives': [
            'UK TNA FO 84 & CO 267 + Sierra Leone Public Archives (Fourah Bay College, Freetown — DOCUMENTED): Register of Liberated Africans (1808–1863) recording ~100,000+ individuals rescued by the Royal Navy West Africa Squadron — name, age, height, ethnic origin, scarification, slave ship, assigned English name!',
            'African Origins Project (african-origins.org / slavevoyages.org — DOCUMENTED): crowdsourced linguistic identification of Liberated African names in Freetown & Havana registers',
            'US Library of Congress & NARA: American Colonization Society (ACS) papers, ship emigrant rolls, and The African Repository (1825–1892, searchable live via ia-african-archives!)',
            'Indiana University Liberian Collections & Center for National Documents and Records Agency (CNDRA, Monrovia — DOCUMENTED; note 1989–2003 civil war damage to local registries)',
        ],
        'mission_archives': [
            'CMS (Church Missionary Society — Freetown / Fourah Bay College 1827+) & Wesleyan Methodist registers in Freetown, Regent, Gloucester, Kissy, Wellington & Bonthe',
            'Protestant Episcopal & Methodist Episcopal mission reports in Cape Palmas / Sinoe / Monrovia, Liberia',
        ],
        'oral_and_community_bridges': [
            'Check 1791–1792 Book of Negroes / Nova Scotia Clarkson rolls (Sierra Leone) & US county emancipation/manumission deeds (Virginia, Maryland, North Carolina, South Carolina, Georgia, Kentucky, Mississippi) for Americo-Liberian emigrants.',
            'Barbados 1865 brig Cora migration to Crozierville, Liberia (346 Barbadian emigrants incl. Barclay family).',
        ],
    },
    'horn-ethiopia-eritrea-somalia': {
        'region': 'Horn of Africa (Ethiopia, Eritrea, Somalia, Somaliland, Djibouti)',
        'colonial_eras': [
            'Ethiopia: Independent Empire (except 1936–1941 Italian occupation); Ethiopian Orthodox Tewahedo Church & Ge\'ez/Amharic imperial chronicles',
            'Eritrea: Italian Colony (1890–1941) -> British Military Admin (1941–1952) -> Federation/Union with Ethiopia -> Independence (1993)',
            'Somalia & Djibouti: British Somaliland (1884–1960), Italian Somalia (1889–1960, UN Trusteeship 1950–1960), French Somaliland / Côte française des Somalis (Djibouti, 1884–1977)',
        ],
        'primary_archives': [
            'Ethiopian Orthodox Tewahedo Church & Monastery Manuscripts (HMML / vHMML Hill Museum & Manuscript Library — DOCUMENTED): marginalia land-grant charters (Gult/Rist), baptismal & memorial records in Ge\'ez and Amharic',
            'Italian Colonial Archives (ASMAI — Archivio Storico del Ministero dell\'Africa Italiana, Rome; IAO Florence — DOCUMENTED & partially indexed in europeana-africa): Eritrea & Somalia census/civil/military Ascari (Eritrean/Somali colonial troops) rolls',
            'UK TNA CO 535 (British Somaliland) & WO 32/WO 208; French ANOM (Côte française des Somalis / Djibouti)',
            'Use ethiopian-calendar-convert for ALL Ethiopian/Eritrean documents dated in Amete Mihret (7–8 years behind Gregorian)!',
        ],
        'mission_archives': [
            'Swedish Evangelical Mission (EFS, Uppsala — Eritrea 1866+), Comboni / Capuchin Catholic missions (Asmara, Keren, Harar, Mogadishu), SIM (Sudan Interior Mission, southern Ethiopia 1927+)',
        ],
        'oral_and_community_bridges': [
            'Ethiopia/Eritrea: 7-generation oral patronymic chain (Given + Father + Grandfather + ...; NO Western surname; women keep birth/father\'s name!).',
            'Somalia: Abtirsi patrilineal recitation (10–25+ names back to Darod, Hawiye, Dir, Isaaq, Rahanweyn) + 1972 Latin orthography mapping (c/x/q).',
            'Modern displacement (1974–1991 Eritrean/Ethiopian wars, 1991+ Somali civil war): route living separations to ICRC Restoring Family Links (familylinks.icrc.org) & UNHCR.',
        ],
    },
    'east-africa-kenya-uganda-tanzania': {
        'region': 'East Africa (Kenya, Uganda, Tanzania / Tanganyika & Zanzibar, Rwanda, Burundi, South Sudan)',
        'colonial_eras': [
            'Kenya: IBEA Co. (1888) -> East Africa Protectorate (1895) -> Kenya Colony (1920–1963)',
            'Uganda: British Protectorate (1894–1962)',
            'Tanzania: German East Africa / Deutsch-Ostafrika (1885–1918) -> British Tanganyika Mandate (1919–1961) + Sultanate/Protectorate of Zanzibar (1890–1963; union 1964)',
            'Rwanda & Burundi: German East Africa -> Belgian Ruanda-Urundi Mandate (1916–1962)',
        ],
        'primary_archives': [
            'UK TNA (DOCUMENTED): CO 533 (Kenya), CO 536 (Uganda), CO 691 (Tanganyika), CO 618 (Zanzibar), CO 822 (East Africa High Commission), WO 372 & KAR (King\'s African Rifles) war diaries/Carrier Corps WWI rolls!',
            'German Bundesarchiv (Berlin-Lichterfelde, R 1001 Reichskolonialamt — DOCUMENTED & partially in europeana-africa): Deutsch-Ostafrika civil/land/mission files (1885–1918)',
            'Belgian Archives Africaines (Brussels — DOCUMENTED): Ruanda-Urundi administrative/census & mission files',
            'Kenya National Archives (Nairobi — Coast Province / Provincial Commissioner annual reports), Uganda National Archives (Entebbe), Zanzibar National Archives (Arabic/Swahili/English Kadhi & consulate registers)',
            'South Asian East African Diaspora: check British India Office / Kenya & Zanzibar Protectorate Gazettes (uk-gazette-africa) and Uganda 1972 Asian expulsion / UK Home Office records!',
        ],
        'mission_archives': [
            'CMS (Uganda & Mombasa/Rabai 1844+ — Johann Krapf, Buganda 1877+), White Fathers / Missionaries of Africa (Buganda, Tanganyika, Rwanda, Burundi 1878+), Mill Hill Missionaries, Bethel/Berlin/Leipzig Lutheran missions (Kilimanjaro/Usambara), UMCA (Zanzibar/Tanganyika)',
        ],
        'oral_and_community_bridges': [
            'Buganda ekika totemic clans & Lubiri court genealogies; Kikuyu mbari & alternating-grandparent naming; Luo O-/A- time-of-day naming; Coastal Swahili/Hadrami bin/binti nasab chains.',
        ],
    },
    'central-africa-congo-cameroon': {
        'region': 'Central Africa (DR Congo, Republic of the Congo, Cameroon, Gabon, CAR, Chad, Equatorial Guinea)',
        'colonial_eras': [
            'DR Congo: Congo Free State (1885–1908) -> Belgian Congo (1908–1960)',
            'French Equatorial Africa (AEF, 1910–1960): Moyen-Congo (Brazzaville), Gabon, Oubangui-Chari (CAR), Tchad (Fort-Lamy -> N\'Djamena)',
            'Cameroon: German Kamerun (1884–1916) -> split into British Cameroons (administered with Nigeria) & French Cameroun (1919–1960)',
            'Equatorial Guinea: Spanish Guinea (Fernando Pó / Bioko & Río Muni, 1778/1843–1968)',
        ],
        'primary_archives': [
            'Belgian State Archives / Archives Africaines (Ministry of Foreign Affairs, Brussels — DOCUMENTED): État Civil des Européens, Registres de population, Force Publique, and colonial administration dossiers (1885–1960)',
            'Royal Museum for Central Africa (AfricaMuseum, Tervuren — DOCUMENTED): colonial ethnological, missionary, and genealogical collections (searchable in part via europeana-africa)',
            'French ANOM (Aix-en-Provence — DOCUMENTED): AEF series & French Cameroun',
            'German Bundesarchiv R 1001 (Kamerun 1884–1916) & Spanish AGA (Alcalá de Henares — Spanish Guinea)',
        ],
        'mission_archives': [
            'Scheutists (CICM), Jesuits (Kwango/Kisantu), White Fathers (Eastern Congo), Baptist Missionary Society (BMS — Lower/Upper Congo 1878+), American Presbyterian Congo Mission (APCM, Kasai), Basel Mission & Pallottines (Kamerun)',
        ],
        'oral_and_community_bridges': [
            'Verify 1966–1971 Zaïre / DRC colonial-to-Indigenous city renames (Léopoldville -> Kinshasa, Élisabethville -> Lubumbashi, Stanleyville -> Kisangani) and 1971–1997 Authenticité surname shifts (Christian given names replaced by African post-names/clan names).',
        ],
    },
    'southern-africa-cape-zimbabwe': {
        'region': 'Southern Africa (South Africa, Zimbabwe, Zambia, Malawi, Botswana, Namibia, Lesotho, Eswatini)',
        'colonial_eras': [
            'Cape Colony: VOC Dutch East India Company (1652–1795, 1803–1806) -> British Cape Colony (1795–1803, 1806–1910); Natal (1843), Boer Republics (ZAR/Transvaal & Orange Free State, 1850s–1902), Union of South Africa (1910)',
            'BSAC / Rhodesias & Nyasaland: Southern Rhodesia (Zimbabwe, 1890–1980), Northern Rhodesia (Zambia, 1891–1964), Nyasaland (Malawi, 1891–1964)',
            'Namibia: German South-West Africa (Deutsch-Südwestafrika, 1884–1915) -> South African Mandate (1915–1990)',
            'High Commission Territories: Bechuanaland (Botswana), Basutoland (Lesotho), Swaziland (Eswatini)',
        ],
        'primary_archives': [
            'NAAIRS (National Automated Archival Information Retrieval System, South Africa — DOCUMENTED): KAB (Cape Town), TAB (Pretoria/Transvaal), NAB (Pietermaritzburg/Natal), VAB (Bloemfontein/Free State) — especially Master of the Supreme Court Estate/Death Notice files (MOOC 6/9/x from 1834+ listing parents, spouse, birthplaces & ALL children!)',
            'FamilySearch South Africa Collections (DOCUMENTED): South Africa, Cape Province, Probate Records of the Master of the High Court (1834–1937); Dutch Reformed Church (NGK) Registers (1660–1970); Civil Marriages & Deaths',
            'eGGSA (Genealogical Society of South Africa — eggsa.org — DOCUMENTED): Gravestones, VOC muster rolls, Cape Slavenregisters (SO 6, 1816–1834)',
            'National Archives of Zimbabwe (Harare — Salisbury/Bulawayo BSAP & estate files), Zambia (Lusaka), Malawi (Zomba), Namibia (Windhoek — German Kaiserliches Bezirksgericht & Rhenish Mission church books)',
            'Live APIs: uk-gazette-africa (Cape, Natal, Transvaal, Rhodesia, Nyasaland notices) & ia-african-archives (Cape Almanacs, Blue Books, Rhodesia)',
        ],
        'mission_archives': [
            'Moravian Church (Genadendal 1738/1792, Mamre, Elim — oldest surviving mission registers in Southern Africa!), London Missionary Society (LMS — Kuruman, Bethelsdorp, Matabeleland), Rhenish Mission (Namaqualand & Namibia — Herero/Nama registers), Lovedale / Scottish Presbyterian (Eastern Cape & Malawi/Blantyre/Livingstonia), Dutch Reformed (NGK)',
        ],
        'oral_and_community_bridges': [
            'Zulu/Xhosa/Sotho/Tswana Izithakazelo (clan praise names) & Shona/Ndebele Mutupo totems; Cape Malay & enslaved "van [Origin]" lineage tracing through 1816–1834 Slavenregisters (SO 6) and post-1838 emancipation surname adoption.',
            'Indian South African (Natal 1860–1911) indentured & passenger lineages: pair with indian-south-asian-genealogy (Ship Lists of Indian Immigrants, Gandhi-era Natal registers).',
        ],
    },
    'lusophone-angola-mozambique-caboverde': {
        'region': 'Lusophone Africa (Angola, Mozambique, Cabo Verde, Guinea-Bissau, São Tomé e Príncipe)',
        'colonial_eras': [
            'Portuguese Empire (1460s–1975): Cabo Verde (settled 1462), São Tomé e Príncipe (1480s), Angola (Luanda 1576, Benguela 1617), Mozambique (Ilha de Moçambique 1507, Sena/Tete, Lourenço Marques 1782), Guiné Portuguesa',
        ],
        'primary_archives': [
            'Arquivo Histórico Ultramarino (AHU, Lisbon — Resgate / Conselho Ultramarino — DOCUMENTED): petitions, military service patents, royal grants, and colonial census maps (mapas da população) for Angola, Mozambique, Cabo Verde, Guiné, and São Tomé (16th–20th c.)',
            'Cabo Verde Catholic Parish & Civil Registers (Igreja Católica & Arquivo Nacional de Cabo Verde, Praia — DOCUMENTED; some parishes survive back to the 1600s–1700s! Plus US New England whaling & New Bedford/Providence ship manifests for Brava/Fogo/São Vicente Cape Verdean diaspora!)',
            'Torre do Tombo (ANTT, Lisbon — Habilitações do Santo Ofício, Registo Geral de Mercês, Passaportes) & Arquivo Nacional de Angola (Luanda) / Arquivo Histórico de Moçambique (Maputo)',
            'Live APIs: europeana-africa (--scope portuguese-africa) & wikidata-africa-places (Lourenço Marques -> Maputo, Nova Lisboa -> Huambo, Sá da Bandeira -> Lubango)',
        ],
        'mission_archives': [
            'Roman Catholic diocesan/parish books (Padroado Português, Spiritans / CSSp in Angola from 1866, Jesuits in Zambézia, Franciscans in Mozambique) + Swiss Romande Mission (Mission Suisse — southern Mozambique / Lourenço Marques 1875+, rich Tsonga/Ronga baptism registers!)',
        ],
        'oral_and_community_bridges': [
            'Pair with iberian-spanish-portuguese-genealogy for archaic Portuguese paleography (Xptobal, Jph, 7bre–Xbre months, exposto, dispensa) and Cape Verdean/Angolan creole surname & Atlantic whaling/maritime bridges.',
        ],
    },
}


def cmd_route_african_region(args: argparse.Namespace) -> dict:
    """Return deep archival & oral-lineage routing playbook for a target African region."""
    reg = args.region.lower()
    if reg not in AFRICAN_REGION_PLAYBOOKS:
        raise ValueError(f'Unknown African region: {args.region}')
    pb = dict(AFRICAN_REGION_PLAYBOOKS[reg])
    pb['status'] = 'DETERMINISTIC_ARCHIVAL_PLAYBOOK'
    pb['universal_firewalls'] = [
        'Colonial Border Split: Colonial boundaries (1884–1885 Berlin Conference) frequently divided single ethnic groups across two imperial archives (e.g., Ewe in British Gold Coast & French/German Togo; Somali across British, Italian, French & Ethiopian archives; Bakongo across Belgian Congo, French Congo & Portuguese Angola; Yoruba across Nigeria & Dahomey/Benin).',
        'Living-Privacy Firewall: Never publish, scrape, or output unredacted PII (dates of birth, national IDs, asylum/refugee numbers, or medical/adoption files) for living individuals or recent conflict survivors.',
        'DNA Ethnicity Anti-Myth Firewall: Commercial autosomal DNA ("22% Nigerian / 14% Ethiopian") reflects modern reference-panel similarity, NEVER legal tribal/clan membership or proof of a specific historical village without documentary + oral/Y-DNA/mtDNA triangulation.',
    ]
    return pb


# ---------------------------------------------------------------------------
# CLI Argument Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Sub-Saharan African & Horn of Africa Genealogy CLI (Stdlib-Only)'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. uk-gazette-africa
    p_gz = sub.add_parser(
        'uk-gazette-africa',
        help='Query Official UK Gazettes scoped to British colonial Africa',
    )
    p_gz.add_argument('--query', default='', help='Search terms (surname, regiment, town, e.g. "King\'s African Rifles")')
    p_gz.add_argument(
        '--region',
        default='all',
        choices=sorted(GAZETTE_AFRICA_REGIONS.keys()),
        help='British colonial African region scope (default: all)',
    )
    p_gz.add_argument('--edition', default='all', choices=['all', 'london', 'edinburgh', 'belfast'])
    p_gz.add_argument('--start-year', type=int, default=None, help='Optional start year (YYYY)')
    p_gz.add_argument('--end-year', type=int, default=None, help='Optional end year (YYYY)')
    p_gz.add_argument('--page', type=int, default=1)
    p_gz.add_argument('--limit', type=int, default=10, help='Max results (1-100, default 10)')
    p_gz.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 2. ia-african-archives
    p_ia = sub.add_parser(
        'ia-african-archives',
        help='Query Internet Archive for Colonial Blue Books, ACS Liberia rolls, CMS/LMS/Basel & clan volumes',
    )
    p_ia.add_argument('--query', required=True, help='Search terms, e.g. "American Colonization Society", "Cape Colony"')
    p_ia.add_argument(
        '--region',
        default='all',
        choices=sorted(IA_REGION_CLAUSES.keys()),
        help='African region filter (default: all)',
    )
    p_ia.add_argument(
        '--category',
        default='all',
        choices=sorted(IA_CATEGORY_CLAUSES.keys()),
        help='Document category filter (default: all)',
    )
    p_ia.add_argument('--start-year', type=int, default=None)
    p_ia.add_argument('--end-year', type=int, default=None)
    p_ia.add_argument('--page', type=int, default=1)
    p_ia.add_argument('--limit', type=int, default=10, help='Max results (1-100, default 10)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 3. europeana-africa
    p_eu = sub.add_parser(
        'europeana-africa',
        help='Query Europeana v2 for European-held African colonial collections (AOF/AEF, Portuguese, German, Belgian, Italian)',
    )
    p_eu.add_argument('--query', required=True, help='Search terms, e.g. "Angola", "Eritrea", "Congo"')
    p_eu.add_argument(
        '--scope',
        default='all',
        choices=sorted(EUROPEANA_AFRICA_SCOPES.keys()),
        help='Colonial collection scope (default: all)',
    )
    p_eu.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'])
    p_eu.add_argument('--country-filter', action='store_true', help='Also apply Europeana COUNTRY provider facet')
    p_eu.add_argument('--api-key', default=None, help='Optional Europeana API key (defaults to EUROPEANA_API_KEY or api2demo)')
    p_eu.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_eu.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 4. wikidata-africa-places
    p_wd = sub.add_parser(
        'wikidata-africa-places',
        help='Resolve colonial <-> Indigenous African place names & coordinates via Wikidata MediaWiki API',
    )
    p_wd.add_argument('--query', required=True, help='Place name, e.g. "Salisbury", "Kinshasa", "Lourenco Marques", "Freetown"')
    p_wd.add_argument('--language', default='en', help='Primary Wikidata search language (default: en)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max entities (1-15, default 5)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 5. ethiopian-calendar-convert
    p_ec = sub.add_parser(
        'ethiopian-calendar-convert',
        help='Exact bijective Ethiopian (Ge\'ez / Amete Mihret) <-> Gregorian calendar converter',
    )
    p_ec.add_argument('--from', dest='cal_from', required=True, choices=['ethiopian', 'gregorian'], help='Source calendar')
    p_ec.add_argument('--date', required=True, help='Date as YYYY-MM-DD')
    p_ec.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 6. decode-african-naming
    p_dn = sub.add_parser(
        'decode-african-naming',
        help='Decode African naming traditions, patronymics, day-names, clan marks & colonial orthography',
    )
    p_dn.add_argument('--name', required=True, help='Full name or surname to analyze')
    p_dn.add_argument(
        '--tradition',
        default='all',
        choices=[
            'ethiopian-eritrean',
            'somali',
            'akan-ghana',
            'yoruba-igbo-nigeria',
            'senegambian-mande',
            'sierra-leone-liberia',
            'south-africa-cape',
            'east-africa-swahili',
            'all',
        ],
        help='Cultural/regional naming tradition (default: all)',
    )
    p_dn.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    # 7. route-african-region
    p_rt = sub.add_parser(
        'route-african-region',
        help='Deep archival & oral-lineage playbook for 7 Sub-Saharan & Horn of Africa regions',
    )
    p_rt.add_argument(
        '--region',
        required=True,
        choices=[
            'west-africa-anglo-franco',
            'sierra-leone-liberia-krio',
            'horn-ethiopia-eritrea-somalia',
            'east-africa-kenya-uganda-tanzania',
            'central-africa-congo-cameroon',
            'southern-africa-cape-zimbabwe',
            'lusophone-angola-mozambique-caboverde',
        ],
        help='Target African region',
    )
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'uk-gazette-africa':
            data = cmd_uk_gazette_africa(args)
        elif args.command == 'ia-african-archives':
            data = cmd_ia_african_archives(args)
        elif args.command == 'europeana-africa':
            data = cmd_europeana_africa(args)
        elif args.command == 'wikidata-africa-places':
            data = cmd_wikidata_africa_places(args)
        elif args.command == 'ethiopian-calendar-convert':
            data = cmd_ethiopian_calendar_convert(args)
        elif args.command == 'decode-african-naming':
            data = cmd_decode_african_naming(args)
        elif args.command == 'route-african-region':
            data = cmd_route_african_region(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
