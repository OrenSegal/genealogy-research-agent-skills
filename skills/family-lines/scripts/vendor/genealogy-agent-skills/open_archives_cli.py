#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""CLI client for free, zero-paywall global open archives, digital libraries & primary-pointer extractors:
- OpenArchieven.nl JSON API (260M+ Dutch, Belgian & Rhineland-border DTB/civil records)
- Internet Archive Full-Text Inside-Book OCR Search (40M+ digitized books, histories, directories)
- Internet Archive Reverse Street-Address Search (bypasses garbled immigrant surnames)
- Official London, Edinburgh & Belfast Gazette JSON API (1665-present probate, military & estate notices)
- Europeana Pan-European Cultural & Archival API (thousands of European archives & libraries)
- Wikidata SPARQL Read-Only Entity & Place Verifier (boundary history & historical figure verification)
- Open Library, HathiTrust (OCLC), Wellcome Collection, Zenodo Open Datasets & Multilingual Wikisource
- Global WikiTree Public API Primary-Archive Pointer Extractor (wikitree-source-leads — strictly secondary lead!)
- 5 US State Digital Archive Hubs (state-digital-hubs: Digital Commonwealth MA, Digital Library of Georgia,
  Illinois Digital Archives, State Historical Society of Missouri, and South Carolina Digital Library)

Stdlib-only, cross-process file-locked 1 req/s rate limit, JSON output to --output or stdout.
"""

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import sys
import time
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/open_archives_books_ratelimit.lock'
MIN_INTERVAL = 1.0


class RateLimitError(Exception):
    """Raised on HTTP 429."""


def rate_limited_get_json(url: str, timeout: int = 25, retries: int = 3, extra_headers: dict | None = None) -> dict:
    for attempt in range(retries):
        with open(LOCK_FILE, 'a+') as lf:
            fcntl.flock(lf, fcntl.LOCK_EX)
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
            fcntl.flock(lf, fcntl.LOCK_UN)

        headers = {
            'User-Agent': 'Mozilla/5.0 (compatible; GenealogyOpenArchivesCLI/2.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)',
            'Accept': 'application/json',
        }
        if extra_headers:
            headers.update(extra_headers)
        req = urllib_request.Request(url, headers=headers)
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8', errors='replace'))
        except urllib_error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            if e.code >= 500 and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            body = ''
            try:
                body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(e.reason)
            if e.code == 429:
                raise RateLimitError(f'HTTP 429 from {url}: {body}') from e
            raise RuntimeError(f'HTTP {e.code} from {url}: {body}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {e}') from e
            time.sleep(2 ** attempt)


def strip_html(s: str) -> str:
    return re.sub(r'\s+', ' ', html_lib.unescape(re.sub(r'<[^>]+>', ' ', str(s or '')))).strip()


def search_openarch(name: str, place: str, eventtype: str, limit: int) -> dict:
    """Query OpenArchieven.nl (api.openarch.nl/1.0/records/search.json)."""
    params = {'name': name, 'number_show': str(min(max(limit, 1), 100))}
    if place:
        params['eventplace'] = place
    if eventtype:
        params['eventtype'] = eventtype
    url = 'https://api.openarch.nl/1.0/records/search.json?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    resp = raw.get('response', {})
    docs = []
    for d in (resp.get('docs') or [])[:limit]:
        docs.append({
            'personname': d.get('personname'),
            'eventtype': d.get('eventtype'),
            'eventdate': d.get('eventdate'),
            'eventplace': d.get('eventplace'),
            'archive': d.get('archive'),
            'sourcetype': d.get('sourcetype'),
            'url': d.get('url'),
        })
    return {
        'archive': 'OpenArchieven.nl (Dutch / Belgian / Rhineland DTB & Civil)',
        'query_url': url,
        'number_found': resp.get('number_found', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


def search_ia_fulltext(query: str, limit: int) -> dict:
    """Query Internet Archive Full-Text Inside-Book OCR Search API."""
    params = {
        'service_backend': 'fts',
        'hits_per_page': str(min(max(limit, 5), 50)),
        'user_query': query,
    }
    url = 'https://archive.org/services/search/beta/page_production/?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    hits_box = raw.get('response', {}).get('body', {}).get('hits', {})
    hits = []
    for h in (hits_box.get('hits') or [])[:limit]:
        fields = h.get('fields') or {}
        ident = fields.get('identifier') or h.get('id', '')
        hits.append({
            'identifier': ident,
            'title': fields.get('title'),
            'creator': fields.get('creator'),
            'date': fields.get('date') or fields.get('year'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
            'snippets': [strip_html(s) for s in (h.get('highlight') or {}).get('text', [])[:3]],
        })
    return {
        'archive': 'Internet Archive Full-Text Inside-Book OCR Search',
        'query_url': url,
        'query': query,
        'total_hits': hits_box.get('total', len(hits)),
        'returned': len(hits),
        'results': hits,
    }


def search_ia_address(street_number: str, street_name: str, city: str, limit: int) -> dict:
    """Reverse street-address full-text OCR search on Internet Archive.

    Bypasses surname garbling by searching house number + street name + city
    (using unquoted tokens since IA's FTS backend rejects quoted numeric phrases).
    """
    num = street_number.strip()
    st = re.sub(r'\b(street|st\.?|avenue|ave\.?|road|rd\.?|lane|ln\.?)\b', '', street_name, flags=re.I).strip()
    city_part = f' {city.strip()}' if city.strip() else ''
    expr = f'{num} {st}{city_part}'
    res = search_ia_fulltext(expr, limit)
    if not res.get('results') and city.strip():
        alt_res = search_ia_fulltext(f'{num} {st}', limit)
        if alt_res.get('results'):
            res = alt_res
    res['archive'] = 'Internet Archive Reverse Street-Address Full-Text Search'
    res['address_query'] = {'street_number': num, 'street_name': st, 'city': city.strip()}
    return res


def search_uk_gazette(query: str, edition: str, start_year: str, end_year: str, limit: int) -> dict:
    """Query the Official London, Edinburgh & Belfast Gazette JSON API (1665-present).

    Finds statutory probate creditor notices (naming executors & exact death dates),
    bankruptcies, military commissions, awards, and name changes across England,
    Scotland, and Northern Ireland.
    """
    ed = (edition or 'all').strip().lower()
    ed_prefix = {
        'all': 'all-notices',
        'london': 'London',
        'edinburgh': 'Edinburgh',
        'belfast': 'Belfast',
    }.get(ed, 'all-notices')

    params = {
        'text': query,
        'results-page-size': str(min(max(limit, 1), 100)),
        'results-page': '1',
    }
    if start_year:
        params['start-publish-date'] = f'{start_year}-01-01'
    if end_year:
        params['end-publish-date'] = f'{end_year}-12-31'

    # The unified all-notices endpoint supports text + edition filtering reliably
    url = f'https://www.thegazette.co.uk/all-notices/notice/data.json?{urllib_parse.urlencode(params)}'
    if ed_prefix != 'all-notices':
        url += '&' + urllib_parse.urlencode({'edition': ed_prefix})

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
            'snippet': strip_html(e.get('content'))[:450],
        })
    return {
        'archive': 'The Gazette (Official London, Edinburgh & Belfast Gazettes, 1665-present)',
        'query_url': url,
        'query': query,
        'edition': edition,
        'total_found': int(raw.get('f:total', len(records))),
        'returned': len(records),
        'records': records,
    }


def search_europeana(query: str, country: str, limit: int) -> dict:
    """Query Europeana Pan-European Cultural & Archival API."""
    params = {
        'wskey': os.environ.get('EUROPEANA_API_KEY', 'apidemo'),
        'query': query,
        'rows': str(min(max(limit, 1), 100)),
    }
    if country.strip():
        params['qf'] = f'COUNTRY:{country.strip().lower()}'
    url = 'https://api.europeana.eu/record/v2/search.json?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url)
    items = []
    for it in (raw.get('items') or [])[:limit]:
        items.append({
            'id': it.get('id'),
            'title': (it.get('title') or [''])[0] if isinstance(it.get('title'), list) else it.get('title'),
            'country': (it.get('country') or [''])[0] if isinstance(it.get('country'), list) else it.get('country'),
            'data_provider': (it.get('dataProvider') or [''])[0] if isinstance(it.get('dataProvider'), list) else it.get('dataProvider'),
            'year': (it.get('year') or [''])[0] if isinstance(it.get('year'), list) else it.get('year'),
            'type': it.get('type'),
            'url': it.get('guid') or f"https://www.europeana.eu/item{it.get('id', '')}",
        })
    return {
        'archive': 'Europeana Pan-European Archival & Library API',
        'query_url': url.replace(params['wskey'], '***'),
        'query': query,
        'country_filter': country,
        'total_results': raw.get('totalResults', len(items)),
        'returned': len(items),
        'items': items,
    }


def query_wikidata(entity_label: str, sparql: str, limit: int) -> dict:
    """Run a read-only Wikidata SPARQL lookup for historical entities, places, or deeds."""
    if sparql.strip():
        q = sparql.strip()
    else:
        safe = entity_label.replace('"', '\\"').strip()
        q = (
            'SELECT ?item ?itemLabel ?itemDescription ?birth ?death WHERE { '
            f'?item rdfs:label "{safe}"@en . '
            'OPTIONAL { ?item wdt:P569 ?birth . } '
            'OPTIONAL { ?item wdt:P570 ?death . } '
            'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } '
            f'}} LIMIT {min(max(limit, 1), 50)}'
        )
    url = 'https://query.wikidata.org/sparql?' + urllib_parse.urlencode({'format': 'json', 'query': q})
    raw = rate_limited_get_json(url, extra_headers={'Accept': 'application/sparql-results+json'})
    rows = []
    for b in (raw.get('results', {}).get('bindings') or [])[:limit]:
        rows.append({k: v.get('value') for k, v in b.items()})
    return {
        'archive': 'Wikidata SPARQL Knowledge Graph',
        'sparql': q,
        'returned': len(rows),
        'results': rows,
    }


def write_output(data: dict, output_path: str | None):
    if not output_path:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f'Success! Data written to: {output_path}')


def search_open_library(query: str, limit: int) -> dict:
    lim = max(1, min(int(limit), 50))
    url = f'https://openlibrary.org/search.json?{urllib_parse.urlencode({"q": query.strip(), "limit": str(lim)})}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    docs = []
    for d in payload.get('docs') or []:
        oclc_list = d.get('oclc') or []
        docs.append({
            'title': d.get('title'),
            'authors': (d.get('author_name') or [])[:4],
            'first_publish_year': d.get('first_publish_year'),
            'publishers': (d.get('publisher') or [])[:3],
            'oclc': oclc_list[:3],
            'ia_ids': (d.get('ia') or [])[:3],
            'openlibrary_url': f"https://openlibrary.org{d.get('key')}" if d.get('key') else '',
        })
    return {
        'tool': 'open-library',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'query': query,
        'total_found': payload.get('numFound', len(docs)),
        'returned': len(docs),
        'books': docs,
    }


def lookup_hathitrust_oclc(oclc: str) -> dict:
    clean = re.sub(r'\D+', '', str(oclc))
    if not clean:
        raise ValueError('Provide a numeric OCLC identifier')
    url = f'https://catalog.hathitrust.org/api/volumes/brief/oclc/{clean}.json'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    return {
        'tool': 'hathitrust-oclc',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'oclc': clean,
        'record_count': len(payload.get('records') or {}),
        'item_count': len(payload.get('items') or []),
        'records': payload.get('records') or {},
        'items': payload.get('items') or [],
    }


def search_wellcome(query: str, limit: int) -> dict:
    lim = max(1, min(int(limit), 50))
    url = f'https://api.wellcomecollection.org/catalogue/v2/works?{urllib_parse.urlencode({"query": query.strip(), "pageSize": str(lim)})}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    works = []
    for w in payload.get('results') or []:
        wid = w.get('id', '')
        works.append({
            'id': wid,
            'title': w.get('title'),
            'work_type': (w.get('workType') or {}).get('label'),
            'physical_description': w.get('physicalDescription'),
            'catalogue_url': f'https://wellcomecollection.org/works/{wid}' if wid else '',
        })
    return {
        'tool': 'wellcome',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'query': query,
        'total_results': payload.get('totalResults', len(works)),
        'returned': len(works),
        'works': works,
        'note': 'Wellcome Collection holds digitized London/Glasgow Bills of Mortality, historical hospital/asylum registers, colonial medical reports, and IIIF manuscripts.',
    }


def search_zenodo_datasets(query: str, limit: int) -> dict:
    lim = max(1, min(int(limit), 50))
    url = f'https://zenodo.org/api/records?{urllib_parse.urlencode({"q": query.strip(), "size": str(lim), "sort": "bestmatch"})}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    recs = []
    for r in (payload.get('hits') or {}).get('hits') or []:
        meta = r.get('metadata') or {}
        files = r.get('files') or []
        recs.append({
            'record_id': r.get('id'),
            'title': meta.get('title'),
            'publication_date': meta.get('publication_date'),
            'doi': r.get('doi'),
            'license': (meta.get('license') or {}).get('id'),
            'url': (r.get('links') or {}).get('self_html') or f"https://zenodo.org/records/{r.get('id')}",
            'file_count': len(files),
            'files_preview': [{'key': f.get('key'), 'size_bytes': f.get('size')} for f in files[:5]],
        })
    return {
        'tool': 'zenodo-datasets',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'query': query,
        'total_hits': (payload.get('hits') or {}).get('total', len(recs)),
        'returned': len(recs),
        'records': recs,
        'notable_genealogy_datasets': [
            'CompGen FOKO (1.28M German surname-town-denomination records): https://zenodo.org/records/61683',
            'Cape Historical Data Repository (South Africa/Huguenot/Dutch/enslaved): https://zenodo.org/records/23935169',
            'Historically Irish Surnames (492 root/variant clusters): https://zenodo.org/records/20985',
            'Middlesex Vagrant Lives 1777-1786 (14,789 records): https://zenodo.org/records/13103',
            'PARESv3 French Historical Parish HTR dataset: https://zenodo.org/records/15719530',
            'Ancient DNA on the Map (burial coordinates & haplogroups): https://zenodo.org/records/24136690',
        ],
    }


def search_wikisource(query: str, lang: str, limit: int) -> dict:
    lim = max(1, min(int(limit), 50))
    safe_lang = re.sub(r'[^a-z\-]', '', lang.lower()) or 'en'
    params = urllib_parse.urlencode({
        'action': 'query',
        'list': 'search',
        'srsearch': query.strip(),
        'srlimit': str(lim),
        'format': 'json',
    })
    url = f'https://{safe_lang}.wikisource.org/w/api.php?{params}'
    req = urllib_request.Request(url, headers={'User-Agent': 'GenealogyAgentSkills/1.0'})
    with urllib_request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    qobj = payload.get('query') or {}
    hits = []
    for s in qobj.get('search') or []:
        title = s.get('title', '')
        snippet = re.sub(r'<[^>]+>', '', str(s.get('snippet') or ''))
        hits.append({
            'title': title,
            'pageid': s.get('pageid'),
            'wordcount': s.get('wordcount'),
            'snippet': html_lib.unescape(snippet),
            'url': f"https://{safe_lang}.wikisource.org/wiki/{urllib_parse.quote(title.replace(' ', '_'))}",
        })
    return {
        'tool': 'wikisource',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'language': safe_lang,
        'query': query,
        'total_hits': (qobj.get('searchinfo') or {}).get('totalhits', len(hits)),
        'returned': len(hits),
        'hits': hits,
    }


WIKITREE_API_URL = 'https://api.wikitree.com/api.php'
WIKITREE_APP_ID = 'GenealogyAgentSkills'


def _extract_global_primary_pointers(bio_text: str) -> dict:
    """Parse WikiTree biography wikitext into 12 global free primary-archive pointer buckets vs secondary mirrors."""
    buckets: dict[str, list] = {
        'familysearch_arks_and_films': [],
        'uk_free_and_official_refs': [],
        'ireland_free_official_refs': [],
        'canada_quebec_refs': [],
        'france_and_benelux_refs': [],
        'dach_central_europe_refs': [],
        'italy_iberia_latam_refs': [],
        'nordic_archive_refs': [],
        'us_and_commonwealth_refs': [],
        'holocaust_and_reunification_refs': [],
        'other_primary_or_archival_refs': [],
        'secondary_tree_mirrors_do_not_cite_as_proof': [],
    }

    def _add(bucket: str, val: str):
        if val and val not in buckets[bucket] and len(buckets[bucket]) < 20:
            buckets[bucket].append(val)

    # Extract FamilySearch ARKs, GS/FHL film numbers & PRDH templates explicitly first
    for m in re.finditer(r'https?://(?:www\.)?familysearch\.org/ark:/[^\s\]|<>"]+', bio_text, re.I):
        _add('familysearch_arks_and_films', m.group(0).rstrip('.,;'))
    for m in re.finditer(r'\b(?:FHL|GS)\s+(?:micro)?film\s*(?:no\.?|#)?\s*\d[\d,\s-]{4,25}', bio_text, re.I):
        _add('familysearch_arks_and_films', re.sub(r'\s+', ' ', m.group(0)).strip())
    for m in re.finditer(r'\{\{\s*PRDH\s*\|([^}]+)\}\}', bio_text, re.I):
        _add('canada_quebec_refs', f'{m.group(0)} (FREE remotely with Quebec BAnQ library card)')
    for m in re.finditer(r'fichierorigine\.com[^\s\]|<>"]*', bio_text, re.I):
        _add('canada_quebec_refs', m.group(0).rstrip('.,;'))

    raw_refs = re.findall(r'<ref[^>]*>(.*?)</ref>', bio_text, re.I | re.S)
    src_split = re.split(r'==\s*Sources\s*==', bio_text, maxsplit=1, flags=re.I)
    if len(src_split) == 2:
        for ln in src_split[1].splitlines():
            s = ln.strip()
            if s.startswith('*'):
                raw_refs.append(s.lstrip('*').strip())

    secondary_kw = (
        'ancestry family tree', 'public member tree', 'ancestry.com/family-tree', 'myheritage family tree',
        'geni.com', 'geneanet', 'nosorigines', 'tanguay', 'rootsweb', 'oneworldtree', 'millennium file',
        'family data collection', 'gedcom', 'unsourced family tree',
    )
    rules: list[tuple[str, tuple[str, ...]]] = [
        ('familysearch_arks_and_films', ('familysearch.org', 'familysearch', 'fhl microfilm', 'gs film', 'ark:/61903')),
        ('uk_free_and_official_refs', ('freebmd', 'freereg', 'freecen', 'gro.gov.uk', 'general register office', 'nationalarchives.gov.uk', 'scotlandspeople', 'proni', 'england and wales', 'england births', 'scotland births', 'wales parish', 'parish register', 'england & wales')),
        ('ireland_free_official_refs', ('irishgenealogy.ie', 'registers.nli.ie', 'national library of ireland', 'census.nationalarchives.ie', 'griffith', 'irishdeedsindex', 'historicgraves', 'civil registration, ireland')),
        ('canada_quebec_refs', ('banq', 'advitam', 'prdh', 'fichierorigine', 'fichier origine', 'bac-lac.gc.ca', 'library and archives canada', 'drouin', 'genealogiequebec', 'bms2000', 'notaire', 'greffe', 'recensement du canada')),
        ('france_and_benelux_refs', ('archives départementales', 'archives departementales', 'matchid', 'openarch.nl', 'openarchieven', 'wiewaswie', 'delpher', 'rijksarchief', 'arch.be', 'état civil', 'etat civil')),
        ('dach_central_europe_refs', ('matricula', 'archion', 'compgen', 'kirchenbuch', 'standesamt', 'szukajwarchiwach', 'geneteka', 'actapublica', 'portafontium', 'kramerius', 'metrika', 'ortsfamilienbuch')),
        ('italy_iberia_latam_refs', ('antenati', 'stato civile', 'archivio di stato', 'tombo.pt', 'digitarq', 'pares.mcu.es', 'registro civil', 'cartório', 'cartorio', 'parroquia')),
        ('nordic_archive_refs', ('riksarkivet', 'digitalarkivet', 'arkivalieronline', 'sa.dk', 'hiski', 'digihakemisto', 'kyrkobok', 'kirkebok', 'bygdebok', 'husförhörslängd')),
        ('holocaust_and_reunification_refs', ('yad vashem', 'arolsen', 'jri-poland', 'jewishgen', 'litvaksig', 'gesher galicia', 'holocaust.cz', 'doew.at', 'cdec.it')),
        ('us_and_commonwealth_refs', ('archives.gov', 'nara', 'united states census', 'u.s. census', 'chronicling america', 'reclaim the records', 'find a grave', 'findagrave', 'trove.nla.gov.au', 'paperspast', 'digitalnz', 'naa.gov.au', 'death certificate', 'birth certificate', 'marriage certificate', 'draft registration', 'social security', 'ssdi', 'numident')),
        ('other_primary_or_archival_refs', ('baptism', 'baptême', 'mariage', 'marriage', 'burial', 'sépulture', 'probate', 'will of', 'deed', 'census', 'passenger list', 'manifest', 'church record', 'vital record', 'cemetery', 'headstone', 'gravestone', 'obituary')),
    ]

    for r in raw_refs:
        clean = re.sub(r'\s+', ' ', strip_html(r)).strip()[:300]
        if not clean:
            continue
        low = clean.lower()
        if any(k in low for k in secondary_kw):
            _add('secondary_tree_mirrors_do_not_cite_as_proof', clean)
            continue
        matched = False
        for bucket, kws in rules:
            if any(k in low for k in kws):
                _add(bucket, clean)
                matched = True
                break
        if not matched and ('http://' in low or 'https://' in low):
            _add('other_primary_or_archival_refs', clean)

    non_empty = {k: v for k, v in buckets.items() if v}
    primary_count = sum(len(v) for k, v in buckets.items() if k != 'secondary_tree_mirrors_do_not_cite_as_proof')
    return {
        'primary_pointer_count': primary_count,
        'secondary_mirror_count': len(buckets['secondary_tree_mirrors_do_not_cite_as_proof']),
        'pointers_by_archive_family': non_empty,
    }


def search_wikitree_global(
    wikitree_id: str = '',
    last_name: str = '',
    first_name: str = '',
    birth_date: str = '',
    birth_location: str = '',
    limit: int = 5,
    max_bios: int = 2,
    fetch_bios: bool = True,
) -> dict:
    """GLOBAL LIVE WikiTree Public API lookup extracting primary-archive citation pointers worldwide."""
    wt_id = wikitree_id.strip()
    ln = last_name.strip()
    if not wt_id and not ln:
        raise ValueError('Provide either --wikitree-id (e.g., Lincoln-1) or --last-name.')

    fields = 'Id,Name,FirstName,LastNameAtBirth,LastNameCurrent,BirthDate,DeathDate,BirthLocation,DeathLocation,DataStatus,Privacy'
    profiles: list[dict] = []
    mode = 'profile_lookup' if wt_id else 'person_search'

    def _wt_call(params: dict):
        q = dict(params)
        q['appId'] = WIKITREE_APP_ID
        q['format'] = 'json'
        url = f'{WIKITREE_API_URL}?{urllib_parse.urlencode(q)}'
        return rate_limited_get_json(url, timeout=20)

    if wt_id:
        resp = _wt_call({'action': 'getProfile', 'key': wt_id, 'fields': fields, 'resolveRedirect': 1})
        item = resp[0] if isinstance(resp, list) and resp else {}
        prof = item.get('profile') if isinstance(item, dict) else None
        if isinstance(prof, dict) and prof.get('Name'):
            profiles.append(prof)
    else:
        lim = max(1, min(int(limit), 15))
        params: dict = {'action': 'searchPerson', 'LastName': ln, 'limit': lim, 'fields': fields}
        if first_name.strip():
            params['FirstName'] = first_name.strip()
        if birth_date.strip():
            params['BirthDate'] = birth_date.strip()
        if birth_location.strip():
            params['BirthLocation'] = birth_location.strip()
        resp = _wt_call(params)
        item = resp[0] if isinstance(resp, list) and resp else {}
        for m in (item.get('matches') or [])[:lim]:
            if isinstance(m, dict) and m.get('Name'):
                profiles.append(m)

    bio_budget = 0 if not fetch_bios else (1 if wt_id else min(len(profiles), max(0, int(max_bios))))
    enriched = []
    for idx, p in enumerate(profiles):
        pid = str(p.get('Name') or '')
        privacy_lvl = p.get('Privacy')
        # Strict Living-Privacy Firewall: never emit private/living profiles (Privacy < 50)
        if isinstance(privacy_lvl, int) and privacy_lvl < 50:
            continue
        entry: dict = {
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
        if idx < bio_budget and pid:
            try:
                bio_resp = _wt_call({'action': 'getBio', 'key': pid, 'resolveRedirect': 1})
                bio_item = bio_resp[0] if isinstance(bio_resp, list) and bio_resp else {}
                bio_txt = str(bio_item.get('bio') or '')
                if bio_txt:
                    entry['extracted_primary_archive_pointers'] = _extract_global_primary_pointers(bio_txt)
            except Exception as exc:
                entry['bio_fetch_note'] = f'Could not fetch public bio ({exc})'
        enriched.append(entry)

    return {
        'tool': 'wikitree-source-leads',
        'scope': 'GLOBAL (Free Zero-Key WikiTree Public API)',
        'status': 'LIVE_API_VERIFIED',
        'mode': mode,
        'api_endpoint': WIKITREE_API_URL,
        'returned_count': len(enriched),
        'profiles': enriched,
        'free_first_verification_rule': (
            'Use WikiTree strictly to harvest primary-archive pointers (FamilySearch ARKs/films, FreeBMD/FreeREG, '
            'IrishGenealogy/NLI, BAnQ/PRDH, Antenati, Matricula, Riksarkivet/Digitalarkivet, OpenArchieven, NARA). '
            'Then inspect the FREE original act directly and run `gps_proof_cli.py free-research-handoff --region <region>` '
            'to cross-verify at least TWO independent primary sources before upgrading to Grade A/B.'
        ),
    }


STATE_DIGITAL_HUBS = {
    'ma': {
        'name': 'Digital Commonwealth Massachusetts (200+ MA libraries, archives & historical societies)',
        'engine': 'blacklight_dc',
        'base_url': 'https://www.digitalcommonwealth.org',
    },
    'ga': {
        'name': 'Digital Library of Georgia (GALILEO / 60+ GA cultural & archival institutions)',
        'engine': 'blacklight_dlg',
        'base_url': 'https://dlg.usg.edu',
    },
    'il': {
        'name': 'Illinois Digital Archives (Illinois State Library / 250+ IL libraries & societies)',
        'engine': 'contentdm',
        'base_url': 'https://www.idaillinois.org',
    },
    'mo': {
        'name': 'State Historical Society of Missouri Digital Collections (SHSMO)',
        'engine': 'contentdm',
        'base_url': 'https://digital.shsmo.org',
    },
    'sc': {
        'name': 'South Carolina Digital Library (University of South Carolina & statewide partners)',
        'engine': 'contentdm',
        'base_url': 'https://digital.tcl.sc.edu',
    },
}


def _query_one_state_hub(hub_code: str, query: str, limit: int) -> dict:
    meta = STATE_DIGITAL_HUBS[hub_code]
    lim = max(1, min(int(limit), 25))
    q_clean = query.strip()
    engine = meta['engine']
    base = meta['base_url']

    if engine == 'blacklight_dc':
        url = f'{base}/search.json?' + urllib_parse.urlencode({'q': q_clean, 'per_page': str(lim)})
        raw = rate_limited_get_json(url, timeout=20)
        total = ((raw.get('meta') or {}).get('pages') or {}).get('total_count', 0)
        recs = []
        for d in (raw.get('data') or [])[:lim]:
            attrs = d.get('attributes') or {}
            oid = d.get('id', '')
            recs.append({
                'id': oid,
                'title': attrs.get('title_info_primary_tsi') or attrs.get('id'),
                'date': attrs.get('date_tsim') or attrs.get('date_start_dtsi') or None,
                'collection': (attrs.get('related_item_host_ssim') or [None])[0] if isinstance(attrs.get('related_item_host_ssim'), list) else attrs.get('related_item_host_ssim'),
                'institution': (attrs.get('physical_location_ssim') or [None])[0] if isinstance(attrs.get('physical_location_ssim'), list) else attrs.get('physical_location_ssim'),
                'genre': attrs.get('genre_basic_ssim') or [],
                'item_url': (d.get('links') or {}).get('self') or (f'{base}/search/{oid}' if oid else ''),
                'preview_url': attrs.get('identifier_uri_preview_ss') or None,
            })
        return {'hub': hub_code, 'archive': meta['name'], 'api_endpoint': url, 'total_hits': total, 'returned': len(recs), 'records': recs}

    if engine == 'blacklight_dlg':
        url = f'{base}/records.json?' + urllib_parse.urlencode({'q': q_clean, 'per_page': str(lim)})
        raw = rate_limited_get_json(url, timeout=20)
        resp = raw.get('response') or {}
        total = (resp.get('pages') or {}).get('total_count', 0)
        recs = []
        for d in (resp.get('docs') or [])[:lim]:
            oid = d.get('id', '')
            desc = d.get('dcterms_description') or []
            recs.append({
                'id': oid,
                'title': d.get('title'),
                'date': d.get('dc_date') or [],
                'collection': d.get('collection_title'),
                'spatial': (d.get('dcterms_spatial') or [])[:3],
                'creator': (d.get('dcterms_creator') or [])[:3],
                'description': strip_html(desc[0])[:300] if isinstance(desc, list) and desc else '',
                'item_url': d.get('edm_is_shown_at') or (f'{base}/record/{oid}' if oid else ''),
                'iiif_manifest_url': d.get('iiif_manifest_url_ss') or None,
            })
        return {'hub': hub_code, 'archive': meta['name'], 'api_endpoint': url, 'total_hits': total, 'returned': len(recs), 'records': recs}

    # CONTENTdm JSON API (IL, MO, SC)
    dm_q = f'dmQuery/all/CISOSEARCHALL^{q_clean}^all^and/title!date!descri!subjec!creato/nosort/{lim}/1/0/0/0/0/json'
    url = f'{base}/digital/bl/dmwebservices/index.php?q=' + urllib_parse.quote(dm_q, safe='/!^')
    raw = rate_limited_get_json(url, timeout=20)
    total = (raw.get('pager') or {}).get('total', 0)
    recs = []
    for r in (raw.get('records') or [])[:lim]:
        col = str(r.get('collection') or '').lstrip('/')
        ptr = r.get('pointer')
        recs.append({
            'collection': col,
            'pointer': ptr,
            'title': r.get('title'),
            'date': r.get('date') or None,
            'creator': r.get('creato') or None,
            'subject': r.get('subjec') or None,
            'description': strip_html(r.get('descri'))[:300] if r.get('descri') else None,
            'item_url': f'{base}/digital/collection/{col}/id/{ptr}' if col and ptr is not None else None,
            'iiif_image_url': f'{base}/digital/iiif/{col}/{ptr}/full/full/0/default.jpg' if col and ptr is not None else None,
        })
    return {'hub': hub_code, 'archive': meta['name'], 'api_endpoint': url, 'total_hits': total, 'returned': len(recs), 'records': recs}


def search_state_digital_hubs(hub: str, query: str, limit: int = 5) -> dict:
    """LIVE unified zero-key JSON search across 5 verified US State & Regional Open Digital Archive Hubs."""
    h = (hub or 'all').strip().lower()
    targets = list(STATE_DIGITAL_HUBS.keys()) if h == 'all' else [h]
    if any(t not in STATE_DIGITAL_HUBS for t in targets):
        raise ValueError(f'Unknown --hub {hub!r}; choose from all, {", ".join(STATE_DIGITAL_HUBS.keys())}')

    hub_results = []
    errors = []
    for code in targets:
        try:
            hub_results.append(_query_one_state_hub(code, query, limit))
        except Exception as exc:
            errors.append({'hub': code, 'archive': STATE_DIGITAL_HUBS[code]['name'], 'error': str(exc)})

    return {
        'tool': 'state-digital-hubs',
        'status': 'LIVE_API_VERIFIED',
        'cost': '$0 — 100% Free Public Libraries, State Archives & University Consortiums',
        'query': query,
        'hubs_queried': targets,
        'total_returned': sum(r.get('returned', 0) for r in hub_results),
        'hub_results': hub_results,
        'errors': errors,
    }


def search_loc_sru(query: str = '', title: str = '', author: str = '', subject: str = '', limit: int = 10) -> dict:
    """ZERO-CLOUDFLARE LIVE query of the Official Library of Congress MARC21 Catalog SRU API (lx2.loc.gov/sru/lcdb)."""
    import xml.etree.ElementTree as ET

    cql_parts: list[str] = []
    if query.strip():
        safe = query.strip().replace('"', '')
        cql_parts.append(f'cql.anywhere="{safe}"' if ' ' in safe else f'cql.anywhere={safe}')
    if title.strip():
        safe = title.strip().replace('"', '')
        cql_parts.append(f'dc.title="{safe}"' if ' ' in safe else f'dc.title={safe}')
    if author.strip():
        safe = author.strip().replace('"', '')
        cql_parts.append(f'dc.creator="{safe}"' if ' ' in safe else f'dc.creator={safe}')
    if subject.strip():
        safe = subject.strip().replace('"', '')
        cql_parts.append(f'dc.subject="{safe}"' if ' ' in safe else f'dc.subject={safe}')
    if not cql_parts:
        raise ValueError('Provide at least one of --query, --title, --author, or --subject for loc-sru.')

    cql = ' and '.join(cql_parts)
    lim = max(1, min(int(limit), 50))
    params = {
        'version': '1.1',
        'operation': 'searchRetrieve',
        'query': cql,
        'maximumRecords': str(lim),
        'recordSchema': 'marcxml',
    }
    url = 'https://lx2.loc.gov/sru/lcdb?' + urllib_parse.urlencode(params)

    # Rate-limit via shared lock
    with open(LOCK_FILE, 'a+', encoding='utf-8') as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            lf.seek(0)
            raw_ts = lf.read().strip()
            last_ts = float(raw_ts) if raw_ts else 0.0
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

    req = urllib_request.Request(
        url,
        headers={
            'User-Agent': 'GenealogyOpenArchivesCLI/2.0 (+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)',
            'Accept': 'application/xml, text/xml',
        },
    )
    with urllib_request.urlopen(req, timeout=25) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    ns = {
        'zs': 'http://www.loc.gov/zing/srw/',
        'diag': 'http://www.loc.gov/zing/srw/diagnostic/',
        'marc': 'http://www.loc.gov/MARC21/slim',
    }
    diags = [
        ' '.join(
            p for p in (
                d.findtext('diag:message', default='', namespaces=ns).strip(),
                d.findtext('diag:details', default='', namespaces=ns).strip(),
            ) if p
        )
        for d in root.findall('.//diag:diagnostic', ns)
    ]
    if diags and root.find('.//zs:numberOfRecords', ns) is None:
        raise RuntimeError(f'LoC SRU diagnostic error for query "{cql}": {"; ".join(diags)}')
    total_str = root.findtext('.//zs:numberOfRecords', default='0', namespaces=ns)
    records = []
    for rec in root.findall('.//marc:record', ns)[:lim]:
        def _subfields(tag: str, codes: tuple[str, ...]) -> list[str]:
            out = []
            for df in rec.findall(f'marc:datafield[@tag="{tag}"]', ns):
                parts = [sf.text.strip() for sf in df.findall('marc:subfield', ns) if sf.get('code') in codes and sf.text and sf.text.strip()]
                if parts:
                    out.append(' '.join(parts))
            return out

        titles = _subfields('245', ('a', 'b'))
        creators = _subfields('100', ('a', 'd')) + _subfields('110', ('a', 'b'))
        pub = _subfields('260', ('a', 'b', 'c')) + _subfields('264', ('a', 'b', 'c'))
        subjects = _subfields('650', ('a', 'x', 'z')) + _subfields('651', ('a', 'x'))
        lccn_list = _subfields('010', ('a',))
        lccn = re.sub(r'\s+', '', lccn_list[0]) if lccn_list else ''
        online_urls = _subfields('856', ('u',))
        records.append({
            'title': titles[0] if titles else None,
            'creators': creators[:3],
            'publication': pub[0] if pub else None,
            'subjects': subjects[:6],
            'lccn': lccn or None,
            'lccn_url': f'https://lccn.loc.gov/{lccn}' if lccn else None,
            'online_urls': online_urls[:4],
        })

    return {
        'tool': 'loc-sru',
        'status': 'LIVE_API_VERIFIED',
        'cost': '$0 — Official Library of Congress MARC21 Catalog SRU API (ZERO Cloudflare, ZERO API Key!)',
        'api_endpoint': url,
        'cql_query': cql,
        'total_records': int(total_str) if total_str.isdigit() else len(records),
        'returned': len(records),
        'records': records,
    }


def main():
    parser = argparse.ArgumentParser(
        description='Free Open European, British Gazette, Europeana, Wikidata, Open Library, HathiTrust, Wellcome, Zenodo, Wikisource, Global WikiTree, LoC SRU & US State Digital Hubs CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p_oa = sub.add_parser('openarch', help='Search OpenArchieven.nl (260M+ Dutch/Belgian/Rhineland records)')
    p_oa.add_argument('--name', required=True, help='Person name or surname (keep town separate in --place!)')
    p_oa.add_argument('--place', default='', help='Optional town/place filter (e.g., Hoek, Meeden, Dinteloord)')
    p_oa.add_argument('--eventtype', default='', help='Optional Dutch event type (Doop, Trouwen, Begraven, Geboorte, Overlijden)')
    p_oa.add_argument('--limit', type=int, required=True, help='Maximum records to return')
    p_oa.add_argument('--output', required=True, help='Output JSON path')

    p_ia = sub.add_parser('ia-fulltext', help='Full-text inside-book OCR search across 40M+ Internet Archive books & histories')
    p_ia.add_argument('--query', required=True, help='Boolean/phrase query (e.g., \'"Drumlongfield" Cuthbertson\')')
    p_ia.add_argument('--limit', type=int, required=True, help='Maximum book hits to return')
    p_ia.add_argument('--output', required=True, help='Output JSON path')

    p_addr = sub.add_parser('ia-address', help='Reverse street-address full-text OCR search (bypasses surname garbling)')
    p_addr.add_argument('--number', required=True, help='House number (e.g., 437, 5527, 5745)')
    p_addr.add_argument('--street', required=True, help='Street name (e.g., Woodlawn, Baynton, Vine)')
    p_addr.add_argument('--city', default='', help='Optional city filter (e.g., Philadelphia)')
    p_addr.add_argument('--limit', type=int, required=True, help='Maximum book/directory hits to return')
    p_addr.add_argument('--output', required=True, help='Output JSON path')

    p_gz = sub.add_parser('uk-gazette', help='Search Official London, Edinburgh & Belfast Gazette JSON API (1665-present)')
    p_gz.add_argument('--query', required=True, help='Search text (e.g., "Cuthbertson Fermanagh", "Fyffe Tyrone")')
    p_gz.add_argument('--edition', default='all', choices=['all', 'London', 'Edinburgh', 'Belfast'], help='Gazette edition')
    p_gz.add_argument('--start-year', default='', help='Optional start year YYYY')
    p_gz.add_argument('--end-year', default='', help='Optional end year YYYY')
    p_gz.add_argument('--limit', type=int, required=True, help='Maximum notices to return')
    p_gz.add_argument('--output', required=True, help='Output JSON path')

    p_eu = sub.add_parser('europeana', help='Search Europeana Pan-European Cultural & Archival API')
    p_eu.add_argument('--query', required=True, help='Search query (surname, town, or historical figure)')
    p_eu.add_argument('--country', default='', help='Optional country filter (e.g., netherlands, italy, germany, france)')
    p_eu.add_argument('--limit', type=int, required=True, help='Maximum items to return')
    p_eu.add_argument('--output', required=True, help='Output JSON path')

    p_wd = sub.add_parser('wikidata', help='Query Wikidata SPARQL for historical figure / place verification')
    p_wd.add_argument('--entity', default='', help='Exact English label to look up (e.g., "Drumlongfield")')
    p_wd.add_argument('--sparql', default='', help='Optional custom read-only SPARQL query (overrides --entity)')
    p_wd.add_argument('--limit', type=int, required=True, help='Maximum rows to return')
    p_wd.add_argument('--output', required=True, help='Output JSON path')

    p_ol = sub.add_parser('open-library', help='LIVE search of Open Library (county histories, genealogies, OCLC IDs for HathiTrust pivot)')
    p_ol.add_argument('--query', required=True, help='Book/genealogy/county search query')
    p_ol.add_argument('--limit', type=int, default=10, help='Max books (1-50, default 10)')
    p_ol.add_argument('--output', required=True, help='Output JSON path')

    p_ht = sub.add_parser('hathitrust-oclc', help='LIVE lookup of HathiTrust Digital Library volumes by OCLC number (18M+ digitized books)')
    p_ht.add_argument('--oclc', required=True, help='Numeric OCLC identifier (e.g., from open-library output)')
    p_ht.add_argument('--output', required=True, help='Output JSON path')

    p_wc = sub.add_parser('wellcome', help='LIVE search of Wellcome Collection (Bills of Mortality, hospital registers, colonial medical reports)')
    p_wc.add_argument('--query', required=True, help='Search query (e.g., "bills of mortality", "asylum register")')
    p_wc.add_argument('--limit', type=int, default=10, help='Max works (1-50, default 10)')
    p_wc.add_argument('--output', required=True, help='Output JSON path')

    p_zen = sub.add_parser('zenodo-datasets', help='LIVE search of Zenodo open CC historical demography, surname, parish HTR & archival datasets')
    p_zen.add_argument('--query', required=True, help='Dataset search query (e.g., "FOKO", "parish register", "Irish surnames", "Cape Historical")')
    p_zen.add_argument('--limit', type=int, default=10, help='Max datasets (1-50, default 10)')
    p_zen.add_argument('--output', required=True, help='Output JSON path')

    p_ws = sub.add_parser('wikisource', help='LIVE search of multilingual Wikisource digitized biographical dictionaries & primary texts')
    p_ws.add_argument('--query', required=True, help='Search query (e.g., surname, historical place, or DNB/ADB biography)')
    p_ws.add_argument('--lang', default='en', help='Wikisource language edition (default en; also de, fr, it, pl, es, ru, nl)')
    p_ws.add_argument('--limit', type=int, default=10, help='Max hits (1-50, default 10)')
    p_ws.add_argument('--output', required=True, help='Output JSON path')

    p_wt = sub.add_parser('wikitree-source-leads', help='GLOBAL LIVE WikiTree Public API extracting free primary-archive pointers worldwide (strictly secondary lead!)')
    p_wt.add_argument('--wikitree-id', default='', help='Direct WikiTree ID (e.g., Lincoln-1, Tremblay-156)')
    p_wt.add_argument('--last-name', default='', help='Surname to search worldwide')
    p_wt.add_argument('--first-name', default='', help='Optional given name')
    p_wt.add_argument('--birth-date', default='', help='Optional birth year (e.g., 1809)')
    p_wt.add_argument('--birth-location', default='', help='Optional birth location substring (e.g., Scotland, Kentucky, Quebec)')
    p_wt.add_argument('--limit', type=int, default=5, help='Max search hits (1-15, default 5)')
    p_wt.add_argument('--max-bios', type=int, default=2, help='Max public bios to parse for primary citation pointers (default 2)')
    p_wt.add_argument('--no-bios', action='store_true', help='Skip getBio calls and return search metadata only')
    p_wt.add_argument('--output', default='', help='Optional output JSON path (stdout if omitted)')

    p_sh = sub.add_parser('state-digital-hubs', help='LIVE zero-key search across 5 US State Digital Hubs (MA Digital Commonwealth, GA DLG, IL IDA, MO SHSMO, SC SCDL)')
    p_sh.add_argument('--hub', default='all', choices=['all', 'ma', 'ga', 'il', 'mo', 'sc'], help='State hub code or "all" (default: all)')
    p_sh.add_argument('--query', required=True, help='Surname, town, or keyword')
    p_sh.add_argument('--limit', type=int, default=5, help='Max records per hub (1-25, default 5)')
    p_sh.add_argument('--output', default='', help='Optional output JSON path (stdout if omitted)')

    p_sru = sub.add_parser('loc-sru', help='ZERO-CLOUDFLARE LIVE Library of Congress MARC21 SRU Catalog API (lx2.loc.gov/sru/lcdb — county histories, genealogies & directories)')
    p_sru.add_argument('--query', default='', help='Anywhere keyword/phrase (e.g., "Cuthbertson" or "Bucks County genealogy")')
    p_sru.add_argument('--title', default='', help='Optional title filter')
    p_sru.add_argument('--author', default='', help='Optional author/creator filter')
    p_sru.add_argument('--subject', default='', help='Optional subject filter (e.g., "Pennsylvania Genealogy")')
    p_sru.add_argument('--limit', type=int, default=10, help='Max catalog records (1-50, default 10)')
    p_sru.add_argument('--output', default='', help='Optional output JSON path (stdout if omitted)')

    args = parser.parse_args()
    try:
        if args.command == 'openarch':
            data = search_openarch(args.name, args.place, args.eventtype, args.limit)
        elif args.command == 'ia-fulltext':
            data = search_ia_fulltext(args.query, args.limit)
        elif args.command == 'ia-address':
            data = search_ia_address(args.number, args.street, args.city, args.limit)
        elif args.command == 'uk-gazette':
            data = search_uk_gazette(args.query, args.edition, args.start_year, args.end_year, args.limit)
        elif args.command == 'europeana':
            data = search_europeana(args.query, args.country, args.limit)
        elif args.command == 'wikidata':
            if not args.entity and not args.sparql:
                raise ValueError('Provide either --entity or --sparql')
            data = query_wikidata(args.entity, args.sparql, args.limit)
        elif args.command == 'open-library':
            data = search_open_library(args.query, args.limit)
        elif args.command == 'hathitrust-oclc':
            data = lookup_hathitrust_oclc(args.oclc)
        elif args.command == 'wellcome':
            data = search_wellcome(args.query, args.limit)
        elif args.command == 'zenodo-datasets':
            data = search_zenodo_datasets(args.query, args.limit)
        elif args.command == 'wikisource':
            data = search_wikisource(args.query, args.lang, args.limit)
        elif args.command == 'wikitree-source-leads':
            data = search_wikitree_global(
                args.wikitree_id,
                args.last_name,
                args.first_name,
                args.birth_date,
                args.birth_location,
                args.limit,
                args.max_bios,
                not args.no_bios,
            )
        elif args.command == 'state-digital-hubs':
            data = search_state_digital_hubs(args.hub, args.query, args.limit)
        elif args.command == 'loc-sru':
            data = search_loc_sru(args.query, args.title, args.author, args.subject, args.limit)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
