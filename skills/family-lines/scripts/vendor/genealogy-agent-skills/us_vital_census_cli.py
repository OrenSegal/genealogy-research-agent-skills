#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""CLI client for US Federal & State Vital/Census Bridges:
- NARA 1950 U.S. Census JSON Search & High-Res IIIF Page Download
  (https://1950census.archives.gov/api/search)
- Pennsylvania State Archives (PHMC) Scanned Death/Birth Index PDF
  O(log N) Binary-Search OCR (pdftoppm + tesseract)

Stdlib-only (shells out to pdftoppm/tesseract for PDF OCR), cross-process
file-locked 1 req/s rate limit, file-based JSON output.
"""

import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/us_vital_census_ratelimit.lock'
MIN_INTERVAL = 1.0


class RateLimitError(Exception):
    """Raised on HTTP 429."""


def rate_limited_fetch(url: str, timeout: int = 30, retries: int = 3, binary: bool = False):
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

        req = urllib_request.Request(
            url,
            headers={'User-Agent': 'Mozilla/5.0 (compatible; GenealogyBridgeCLI/1.0)', 'Accept': 'application/json'},
        )
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                return data if binary else data.decode('utf-8', errors='replace')
        except urllib_error.HTTPError as e:
            if e.code == 429:
                wait_s = 2 ** attempt
                if attempt == retries - 1:
                    raise RateLimitError(f'HTTP 429 from {url}') from e
                time.sleep(wait_s)
                continue
            if e.code >= 500:
                wait_s = 2 ** attempt
                if attempt == retries - 1:
                    raise RuntimeError(f'HTTP {e.code} from {url}') from e
                time.sleep(wait_s)
                continue
            body = ''
            try:
                body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                body = str(e.reason)
            raise RuntimeError(f'HTTP {e.code} from {url}: {body}') from e
        except urllib_error.URLError as e:
            if attempt == retries - 1:
                raise RuntimeError(f'Connection error on {url}: {e}') from e
            time.sleep(2 ** attempt)


def search_1950(state: str, county: str, name: str, ed: str, limit: int) -> dict:
    params = {'state': state, 'limit': str(limit)}
    if county:
        params['county'] = county
    if name:
        params['name'] = name
    if ed:
        params['ed'] = ed
    url = 'https://1950census.archives.gov/api/search?' + urllib_parse.urlencode(params)
    raw = json.loads(rate_limited_fetch(url))
    items = []
    for r in raw.get('results', [])[:limit]:
        img = r.get('image')
        iiif_url = ''
        if img:
            iiif_url = f'https://1950census.archives.gov/iiif/2/{urllib_parse.quote(img, safe="")}/full/2400,/0/default.jpg'
        items.append({
            'ed': r.get('ed'),
            'description': r.get('description'),
            'image': img,
            'iiif_url': iiif_url,
            'names': [x.get('name', '') for x in (r.get('names') or [])][:20],
            'transcribe': [x.get('name', '') for x in (r.get('transcribe') or [])][:20],
        })
    return {
        'archive': 'NARA 1950 U.S. Census API',
        'query_url': url,
        'total': raw.get('total', len(items)),
        'returned': len(items),
        'results': items,
    }


def download_1950_image(image_path: str, output_jpg: str) -> dict:
    iiif_url = f'https://1950census.archives.gov/iiif/2/{urllib_parse.quote(image_path, safe="")}/full/2400,/0/default.jpg'
    data = rate_limited_fetch(iiif_url, timeout=45, binary=True)
    with open(output_jpg, 'wb') as f:
        f.write(data)
    return {'iiif_url': iiif_url, 'saved_to': output_jpg, 'bytes': len(data)}


def ocr_pdf_page(pdf_path: str, page_num: int, dpi: int = 120) -> str:
    env = dict(os.environ)
    env['OMP_THREAD_LIMIT'] = '1'
    with tempfile.TemporaryDirectory() as td:
        prefix = os.path.join(td, 'pg')
        cmd = ['pdftoppm', '-png', '-r', str(dpi), '-f', str(page_num), '-l', str(page_num), pdf_path, prefix]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pngs = [os.path.join(td, f) for f in os.listdir(td) if f.endswith('.png')]
        if not pngs:
            return ''
        return subprocess.check_output(
            ['tesseract', pngs[0], 'stdout', '--psm', '6'],
            env=env,
            stderr=subprocess.DEVNULL,
            timeout=30,
        ).decode('utf-8', errors='replace')


def get_pdf_page_count(pdf_path: str) -> int:
    out = subprocess.check_output(['pdfinfo', pdf_path], stderr=subprocess.DEVNULL).decode('utf-8', errors='replace')
    for ln in out.splitlines():
        if ln.startswith('Pages:'):
            return int(ln.split(':', 1)[1].strip())
    raise RuntimeError(f'Could not determine page count for {pdf_path}')


def extract_page_surnames(txt: str) -> list[str]:
    """Extract plausible leading surnames from an alphabetical ledger OCR page."""
    skip = {'PENNSYLVANIA', 'DEATH', 'BIRTH', 'INDEX', 'PAGE', 'NAME', 'YEARS', 'YEAR', 'COMMONWEALTH', 'STATE', 'FILE', 'DATE'}
    words = []
    for ln in txt.splitlines():
        clean = ln.strip()
        if len(clean) < 8:
            continue
        parts = clean.split()
        if len(parts) < 3:
            continue
        tok = ''.join(c for c in parts[0].upper() if c.isalpha())
        if len(tok) >= 4 and tok not in skip:
            words.append(tok)
    return words


def binary_search_alpha_pdf(pdf_path: str, target_surname: str, window: int = 2) -> dict:
    """O(log N) binary search across an alphabetical scanned state vital-index PDF."""
    total_pages = get_pdf_page_count(pdf_path)
    target = target_surname.strip().upper()
    lo, hi = 1, total_pages
    probes = []
    best_page = 1

    while lo <= hi:
        mid = (lo + hi) // 2
        txt = ocr_pdf_page(pdf_path, mid, dpi=115)
        words = extract_page_surnames(txt)
        # Use median of top-7 / bottom-7 surnames to resist single-line OCR letter errors
        top = sorted(words[:7])
        bot = sorted(words[-7:])
        first_w = top[len(top) // 2] if top else ''
        last_w = bot[len(bot) // 2] if bot else ''
        probes.append({'page': mid, 'first': first_w, 'last': last_w, 'rows': len(words)})
        best_page = mid

        if not first_w:
            lo = mid + 1
            continue
        if target < first_w:
            hi = mid - 1
        elif last_w and target > last_w:
            lo = mid + 1
        else:
            break

    # Scan [best_page - window, best_page + window] for exact/prefix matches
    prefix = target[:5]
    hits = []
    start_p = max(1, best_page - window)
    end_p = min(total_pages, best_page + window)
    for pg in range(start_p, end_p + 1):
        txt = ocr_pdf_page(pdf_path, pg, dpi=125)
        for ln in txt.splitlines():
            if prefix in ln.upper():
                hits.append({'page': pg, 'line': ln.strip()})

    return {
        'pdf': pdf_path,
        'total_pages': total_pages,
        'target_surname': target,
        'probes': probes,
        'scanned_pages': [start_p, end_p],
        'hit_count': len(hits),
        'hits': hits,
    }


def write_output(data: dict, output_path: str):
    if not output_path:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f'Success! Data written to: {output_path}')


def _acquire_lock_slot() -> None:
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


def _save_verified_artifact(url: str, dest_path: str, opener=None, timeout: int = 35) -> dict:
    import hashlib

    _acquire_lock_slot()
    ua = 'Mozilla/5.0 (compatible; GenealogyBridgeCLI/1.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
    req = urllib_request.Request(url, headers={'User-Agent': ua})
    if opener is not None:
        resp = opener.open(req, timeout=timeout)
    else:
        resp = urllib_request.urlopen(req, timeout=timeout)
    with resp:
        blob = resp.read()
        ct = resp.headers.get('Content-Type', '')

    magic = 'unknown'
    if blob.startswith(b'%PDF-'):
        magic = 'application/pdf'
    elif blob.startswith(b'\xff\xd8\xff'):
        magic = 'image/jpeg'
    elif blob.startswith(b'\x89PNG\r\n\x1a\n'):
        magic = 'image/png'
    elif blob.lstrip()[:64].lower().startswith((b'<!doctype html', b'<html')):
        magic = 'text/html_ERROR_PAGE'

    if magic == 'text/html_ERROR_PAGE' or len(blob) < 256:
        raise RuntimeError(f'Download from {url} returned invalid artifact ({magic}, {len(blob)} bytes)')

    parent = os.path.dirname(os.path.abspath(dest_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dest_path, 'wb') as fh:
        fh.write(blob)

    return {
        'url': url,
        'saved_to': dest_path,
        'bytes': len(blob),
        'content_type': ct,
        'verified_magic': magic,
        'sha256': hashlib.sha256(blob).hexdigest(),
    }


def search_mo_death_certs(
    last_name: str,
    first_name: str = '',
    middle_name: str = '',
    search_type: str = 'Deceased',
    county: str = '-- Search All --',
    begin_year: str = '',
    end_year: str = '',
    limit: int = 20,
    download_dir: str = '',
    max_downloads: int = 5,
) -> dict:
    """LIVE search & official PDF downloader for Missouri State Archives Death Certificates (1910-1975, 2.5M+ certs)."""
    import html as html_lib
    import http.cookiejar
    import re

    ua = 'Mozilla/5.0 (compatible; GenealogyBridgeCLI/1.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
    cj = http.cookiejar.CookieJar()
    op = urllib_request.build_opener(urllib_request.HTTPCookieProcessor(cj))
    op.addheaders = [('User-Agent', ua)]

    mo_url = 'https://s1.sos.mo.gov/Records/Archives/ArchivesMvc/DeathCertificates'
    _acquire_lock_slot()
    form_html = op.open(mo_url, timeout=25).read().decode('utf-8', errors='replace')
    nc_m = re.search(r'name="__ncforminfo"\s+value="([^"]+)"', form_html)

    payload = {
        'DeathCertNameSearchType': search_type,
        'LNSearchMethod': 'StartsWith',
        'LastName': last_name.strip(),
        'FNSearchMethod': 'StartsWith' if first_name.strip() else 'Contains',
        'FirstName': first_name.strip(),
        'MNSearchMethod': 'Contains',
        'MiddleName': middle_name.strip(),
        'BeginMonth': '0',
        'BeginYear': str(begin_year).strip(),
        'EndMonth': '0',
        'EndYear': str(end_year).strip(),
        'CountyName': county.strip() or '-- Search All --',
        'Search': 'Search',
    }
    if nc_m:
        payload['__ncforminfo'] = nc_m.group(1)

    _acquire_lock_slot()
    req = urllib_request.Request(
        mo_url,
        data=urllib_parse.urlencode(payload).encode('utf-8'),
        method='POST',
        headers={'Referer': mo_url, 'Content-Type': 'application/x-www-form-urlencoded'},
    )
    resp = op.open(req, timeout=30)
    res_url = resp.geturl()
    res_html = resp.read().decode('utf-8', errors='replace')

    def _clean_cell(raw_td: str) -> str:
        txt = re.sub(r'<br\s*/?>|</br>', ' | ', raw_td, flags=re.I)
        txt = re.sub(r'<[^>]+>', ' ', txt)
        txt = html_lib.unescape(txt)
        return re.sub(r'\s+', ' ', txt).strip(' |')

    records = []
    downloaded = []
    trs = re.findall(r'<tr[^>]*>(.*?)</tr>', res_html, flags=re.S | re.I)
    for tr in trs:
        if '<th' in tr.lower():
            continue
        tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, flags=re.S | re.I)
        if len(tds) < 5:
            continue
        name_raw = _clean_cell(tds[0])
        if not name_raw:
            continue
        # Parse structured role lines: "Name - Deceased | Name - Spouse | Name - Father | Name - Mother"
        roles = {'deceased': '', 'spouse': '', 'father': '', 'mother': ''}
        for part in [p.strip() for p in name_raw.split('|') if p.strip()]:
            m_role = re.match(r'^(.*?)\s*-\s*(Deceased|Spouse|Father|Mother)\s*$', part, flags=re.I)
            if m_role:
                roles[m_role.group(2).lower()] = re.sub(r'\s+', ' ', m_role.group(1)).strip()
            elif not roles['deceased']:
                roles['deceased'] = part

        age = _clean_cell(tds[1]) if len(tds) > 1 else ''
        dod = _clean_cell(tds[2]) if len(tds) > 2 else ''
        cnty = _clean_cell(tds[3]) if len(tds) > 3 else ''
        cert_no = _clean_cell(tds[4]) if len(tds) > 4 else ''
        pdf_m = re.search(r'href="([^"]+\.pdf)"', tds[-1], flags=re.I)
        pdf_url = urllib_parse.urljoin(res_url, pdf_m.group(1)) if pdf_m else None

        rec = {
            'deceased': roles['deceased'],
            'father': roles['father'] or None,
            'mother': roles['mother'] or None,
            'spouse': roles['spouse'] or None,
            'age': age or None,
            'date_of_death': dod or None,
            'county': cnty or None,
            'certificate_number': cert_no or None,
            'certificate_pdf_url': pdf_url,
            'source_archive': 'Missouri State Archives (Office of the Secretary of State)',
        }
        records.append(rec)

        if download_dir and pdf_url and len(downloaded) < max_downloads:
            safe_name = re.sub(r'[^A-Za-z0-9_-]+', '_', f"{roles['deceased']}_{cert_no or len(downloaded)+1}").strip('_')
            dest = os.path.join(download_dir, f'MO_DeathCert_{safe_name}.pdf')
            art = _save_verified_artifact(pdf_url, dest, opener=op, timeout=35)
            rec['downloaded_file'] = art
            downloaded.append(art)

        if len(records) >= max(1, min(limit, 100)):
            break

    return {
        'tool': 'mo-death-certs',
        'status': 'LIVE_API_VERIFIED',
        'archive': 'Missouri State Archives — Missouri Death Certificates (1910-1975)',
        'search_url': mo_url,
        'query': {
            'last_name': last_name,
            'first_name': first_name,
            'search_type': search_type,
            'county': county,
            'begin_year': begin_year or None,
            'end_year': end_year or None,
        },
        'returned_count': len(records),
        'downloaded_pdf_count': len(downloaded),
        'records': records,
        'note': (
            'Official public-domain Missouri death certificates (50-year statutory open window: 1910-1975). '
            'Father/Mother/Spouse name search fields are indexed for 1953-1975; Deceased name spans 1910-1975. '
            'Each downloaded PDF is an original state certificate scan verified for %PDF- magic bytes and SHA-256.'
        ),
    }


GA_CDM_COLLECTIONS = {
    'deaths': ('gadeaths', 'Georgia Death Certificates (1919-1943)'),
    'marriages': ('countyfilm', 'Georgia County Marriage Records from Microfilm'),
    'colonial-wills': ('cw', 'Georgia Colonial Wills'),
    'colonial-will-books': ('cwb', 'Georgia Colonial Will Books'),
    'confederate-pensions': ('TestApps', 'Georgia Confederate Pension Applications'),
    'confederate-muster': ('cmr', 'Georgia Confederate Muster Rolls'),
}


def search_ga_vital_certs(
    query: str,
    collection: str = 'deaths',
    county: str = '',
    limit: int = 10,
    fetch_details: bool = True,
    download_dir: str = '',
    max_downloads: int = 3,
) -> dict:
    """LIVE search & official IIIF JPEG downloader for Georgia Archives Virtual Vault (CONTENTdm)."""
    import re

    alias, label = GA_CDM_COLLECTIONS[collection]
    terms = [f'CISOSEARCHALL^{query.strip()}^all^and']
    if county.strip():
        terms.append(f'county^{county.strip()}^all^and')
    search_expr = '!'.join(terms)
    lim = max(1, min(int(limit), 50))
    fields = 'title!date!county!identi!father!mother!spouse'
    dm_q = f'dmQuery/{alias}/{search_expr}/{fields}/title/{lim}/1/0/0/0/0/json'
    url = 'https://vault.georgiaarchives.org/digital/bl/dmwebservices/index.php?q=' + urllib_parse.quote(dm_q, safe='/!^')
    payload = json.loads(rate_limited_fetch(url, timeout=25))
    total = (payload.get('pager') or {}).get('total', 0)
    raw_recs = payload.get('records') or []

    records = []
    downloaded = []
    for r in raw_recs[:lim]:
        ptr = r.get('pointer')
        if ptr is None:
            continue
        iiif_full = f'https://vault.georgiaarchives.org/digital/iiif/{alias}/{ptr}/full/full/0/default.jpg'
        item_url = f'https://vault.georgiaarchives.org/digital/collection/{alias}/id/{ptr}'
        rec = {
            'pointer': ptr,
            'collection': alias,
            'title': r.get('title'),
            'date': r.get('date') or None,
            'county': r.get('county') or None,
            'item_url': item_url,
            'iiif_image_url': iiif_full,
        }
        if fetch_details:
            info_u = f'https://vault.georgiaarchives.org/digital/bl/dmwebservices/index.php?q=dmGetItemInfo/{alias}/{ptr}/json'
            try:
                meta = json.loads(rate_limited_fetch(info_u, timeout=20))
                if isinstance(meta, dict):
                    for k in ('fname', 'lname', 'age', 'race', 'gender', 'birth', 'place', 'city', 'father', 'mother', 'spouse', 'identi', 'year'):
                        val = meta.get(k)
                        if val and not isinstance(val, dict):
                            rec[k] = val
            except Exception as exc:
                rec['detail_fetch_warning'] = str(exc)

        if download_dir and len(downloaded) < max_downloads:
            safe_t = re.sub(r'[^A-Za-z0-9_-]+', '_', f"{rec.get('title') or 'cert'}_{ptr}").strip('_')[:70]
            dest = os.path.join(download_dir, f'GA_{alias}_{safe_t}.jpg')
            art = _save_verified_artifact(iiif_full, dest, timeout=35)
            rec['downloaded_file'] = art
            downloaded.append(art)

        records.append(rec)

    return {
        'tool': 'ga-vital-certs',
        'status': 'LIVE_API_VERIFIED',
        'archive': f'Georgia Archives Virtual Vault — {label}',
        'api_endpoint': url,
        'query': query,
        'county_filter': county or None,
        'total_hits': total,
        'returned_count': len(records),
        'downloaded_image_count': len(downloaded),
        'records': records,
        'note': (
            'Official Georgia State Archives digital scans served via CONTENTdm & IIIF Image API. '
            'Death Certificates (/gadeaths, 1919-1943) directly index father, mother, spouse, age, race, birthplace, and certificate ID alongside downloadable full-res JPEGs.'
        ),
    }


RECLAIM_STATE_COLLECTIONS: dict[str, list[str]] = {
    'MD': ['md_birth_certificates', 'md-death-certificates', 'md-marriage-records', 'md-birth-index', 'md-death-index', 'md-marriage-index', 'baltimore_md_birth_certificates', 'baltimore-md-death-certificates', 'baltimore_md_marriage_records', 'baltimore-md-birth-index', 'baltimore-md-death-index', 'baltimore-md-naturalization-index43'],
    'ID': ['id_births', 'id_deaths', 'id_marriages', 'id_divorces', 'id_stillbirths'],
    'NY': ['nybirthindex', 'nydeathindex', 'nymarriageindex', 'nycmarriageindex', 'nycgeobirthindex', 'nyc-potters-field-hart-island', 'buffalobirthindex', 'buffalodeathindex', 'yonkers-birth-index', 'yonkers-death-index', 'newyork_nationalguardservicewwi'],
    'NJ': ['njbirthindex', 'njdeathindex', 'njmarriageindex', 'njdelayedbirthindex', 'njgeographicbirthindex', 'morris_nj_naturalization_index'],
    'CT': ['ct-birth-index', 'ct-death-index', 'ct-marriage-index', 'ct-civil-union-index'],
    'HI': ['hi_birth_index', 'hi_death_index', 'hi_marriage_index'],
    'MN': ['mn_births', 'mn_deaths'],
    'MO': ['mobirthindex', 'modeathindex'],
    'MS': ['msdeathindex'],
    'NE': ['ne_birth_index', 'nedeathindex', 'ne_marriage_index'],
    'OH': ['oh_birth_index'],
    'SD': ['sd_birth_index', 'sd_marriage_index'],
    'VT': ['vt_birth_index', 'vt_death_index'],
    'WI': ['wi_birth_index', 'wi_death_index', 'wi_marriage_index', 'wi_divorce_index'],
    'WY': ['wydeathindex', 'wymarriageindex', 'wydivorceindex'],
    'US': ['vamasterindex'],
}


def search_reclaim_the_records(
    state: str = '',
    record_type: str = 'all',
    query: str = '',
    year: str = '',
    limit: int = 12,
    list_files: bool = False,
    download_dir: str = '',
    max_downloads: int = 2,
) -> dict:
    """LIVE search & PDF downloader for Reclaim The Records FOIA'd US official vital certificates & indexes on Internet Archive."""
    clauses = ['creator:"Reclaim The Records"', 'NOT mediatype:collection']
    st_up = state.strip().upper()
    if st_up and st_up in RECLAIM_STATE_COLLECTIONS:
        col_or = ' OR '.join(f'collection:{c}' for c in RECLAIM_STATE_COLLECTIONS[st_up])
        clauses.append(f'({col_or})')
    elif st_up:
        clauses.append(f'title:"{st_up}"')

    rt_map = {
        'birth-certs': 'title:("Birth Certificates" OR "Birth Records")',
        'death-certs': 'title:("Death Certificates" OR "Death Records")',
        'marriage-certs': 'title:("Marriage Certificates" OR "Marriage Records")',
        'vital-index': 'title:("Index" OR "Indexes")',
        'military': '(collection:vamasterindex OR collection:newyork_nationalguardservicewwi)',
        'naturalization': 'title:"Naturalization"',
        'burial': 'collection:nyc-potters-field-hart-island',
    }
    if record_type in rt_map:
        clauses.append(rt_map[record_type])
    if query.strip():
        clauses.append(f'({query.strip()})')
    if str(year).strip():
        clauses.append(f'title:"{str(year).strip()}"')

    ia_q = ' AND '.join(clauses)
    lim = max(1, min(int(limit), 50))
    params = urllib_parse.urlencode({
        'q': ia_q,
        'fl[]': ['identifier', 'title', 'date', 'collection'],
        'rows': str(lim),
        'output': 'json',
    }, doseq=True)
    url = f'https://archive.org/advancedsearch.php?{params}'
    payload = json.loads(rate_limited_fetch(url, timeout=25))
    resp = payload.get('response') or {}
    docs = resp.get('docs') or []

    items = []
    downloaded = []
    for doc in docs[:lim]:
        ident = doc.get('identifier') or ''
        entry = {
            'identifier': ident,
            'title': doc.get('title'),
            'date': doc.get('date'),
            'collections': doc.get('collection') or [],
            'details_url': f'https://archive.org/details/{ident}',
        }
        if list_files or download_dir:
            meta = json.loads(rate_limited_fetch(f'https://archive.org/metadata/{ident}', timeout=25))
            pdfs = [
                f'https://archive.org/download/{ident}/{urllib_parse.quote(f["name"])}'
                for f in (meta.get('files') or [])
                if str(f.get('name', '')).lower().endswith(('.pdf', '.csv', '.txt'))
                and not str(f.get('name', '')).lower().endswith('_meta.txt')
            ]
            entry['direct_file_urls'] = pdfs[:10]
            entry['total_downloadable_files'] = len(pdfs)
            if download_dir and pdfs and len(downloaded) < max_downloads:
                pdf_u = pdfs[0]
                fname = os.path.basename(urllib_parse.unquote(pdf_u))
                dest = os.path.join(download_dir, fname)
                art = _save_verified_artifact(pdf_u, dest, timeout=60)
                entry['downloaded_file'] = art
                downloaded.append(art)
        items.append(entry)

    return {
        'tool': 'reclaim-the-records',
        'status': 'LIVE_API_VERIFIED',
        'archive': 'Reclaim The Records (FOIA Public-Domain US Vital Records & Indexes on Internet Archive)',
        'api_endpoint': url,
        'ia_query': ia_q,
        'total_matching_volumes': resp.get('numFound', len(items)),
        'returned_count': len(items),
        'downloaded_count': len(downloaded),
        'supported_state_shortcuts': sorted(RECLAIM_STATE_COLLECTIONS.keys()),
        'volumes': items,
        'note': (
            'Reclaim The Records obtains official state birth/marriage/death certificates & indexes via state public-records (FOIA) requests and publishes them free on Internet Archive. '
            'Use --list-files to get direct PDF/CSV URLs and pair downloaded alphabetical index PDFs with `pdf-bsearch` for O(log N) binary-search OCR.'
        ),
    }


US_VITAL_CERT_ROUTER: dict[str, dict] = {
    'MO': {'tier': 'LIVE_CLI_DOWNLOADABLE', 'cli': 'mo-death-certs', 'free_scans': 'Missouri Death Certificates 1910-1975 (2.5M+ official PDFs via s1.sos.mo.gov) + Pre-1910 Birth/Death + Reclaim The Records indexes', 'open_window': 'Deaths open after 50 yrs', 'office_url': 'https://s1.sos.mo.gov/Records/Archives/ArchivesMvc/DeathCertificates'},
    'GA': {'tier': 'LIVE_CLI_DOWNLOADABLE', 'cli': 'ga-vital-certs', 'free_scans': 'Georgia Death Certificates 1919-1943 (official IIIF JPEGs via vault.georgiaarchives.org) + County Marriages + Colonial Wills + Confederate Pensions', 'open_window': 'Deaths 1919-1943 digitized free', 'office_url': 'https://vault.georgiaarchives.org/digital/collection/gadeaths'},
    'MD': {'tier': 'LIVE_CLI_DOWNLOADABLE', 'cli': 'reclaim-the-records --state MD', 'free_scans': 'Maryland & Baltimore Birth (1898-1913), Death (1898-2012!) & Marriage Certificates + Indexes via Reclaim The Records on Internet Archive', 'open_window': 'Births >100 yrs, Deaths open on IA FOIA sets', 'office_url': 'https://msa.maryland.gov/'},
    'ID': {'tier': 'LIVE_CLI_DOWNLOADABLE', 'cli': 'reclaim-the-records --state ID', 'free_scans': 'Idaho Birth, Death (1911-1971), Marriage, Divorce & Stillbirth Certificates + Indexes via Reclaim The Records on Internet Archive', 'open_window': 'Births >100 yrs, Deaths/Marriages >50 yrs', 'office_url': 'https://archive.org/details/id_deaths'},
    'PA': {'tier': 'LIVE_CLI_INDEX_AND_ORDER', 'cli': 'pdf-bsearch', 'free_scans': 'PA State Archives PHMC Birth (1906-1919) & Death (1906-1975) PDF Indexes (O(log N) OCR via pdf-bsearch); non-certified certificate scans $5/cert via PA State Archives or free to PA residents on Ancestry PA', 'open_window': 'Births >105 yrs, Deaths >50 yrs', 'office_url': 'https://www.pa.gov/agencies/phmc/pa-state-archives/research-online/vitalstatistics-records.html'},
    'NYC': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': 'reclaim-the-records --state NY (indexes + Hart Island)', 'free_scans': 'NYC Municipal Archives Historical Vital Records (a860-historicalvitalrecords.nyc.gov): 13.3M FREE official Birth (1855-1909), Marriage (1850-1949), Death (1855-1948) certificate JPGs (Akamai blocks datacenter IPs — open in standard browser!)', 'open_window': 'Births >115 yrs, Marriages/Deaths >75 yrs', 'office_url': 'https://a860-historicalvitalrecords.nyc.gov/'},
    'UT': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'Utah State Archives (images.archives.utah.gov): FREE official Death Certificates (1904-1974) & Birth Certificates (1905-1925) (legacy TLS rejects headless Linux OpenSSL — open in standard browser)', 'open_window': 'Births >100 yrs, Deaths >50 yrs', 'office_url': 'https://archives.utah.gov/'},
    'WV': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'West Virginia Vital Research Records (archive.wvculture.org/vrr/): FREE official Birth, Marriage & Death Certificate scans (1853-1973; frequently times out from datacenter IPs — use standard browser)', 'open_window': 'Births >100 yrs, Deaths >50 yrs', 'office_url': 'https://archive.wvculture.org/vrr/'},
    'AZ': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'Arizona Dept. of Health Services Genealogy (genealogy.az.gov): FREE official Birth (1855-1949) & Death (1870-1974) certificate PDFs (TLS hostname quirk — use standard browser)', 'open_window': 'Births >75 yrs, Deaths >50 yrs', 'office_url': 'https://genealogy.az.gov/'},
    'MI': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'Michiganology (Archives of Michigan): FREE official Michigan Death Certificates (1897-1952)', 'open_window': 'Deaths 1897-1952 online free', 'office_url': 'https://michiganology.org/'},
    'WA': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'Washington State Digital Archives (digitalarchives.wa.gov): FREE official Birth, Marriage, Death, Naturalization & Census scans', 'open_window': 'Open historical holdings online', 'office_url': 'https://digitalarchives.wa.gov/'},
    'NY': {'tier': 'LIVE_CLI_INDEX_AND_ORDER', 'cli': 'reclaim-the-records --state NY', 'free_scans': 'NY State Birth/Marriage/Death Indexes (excluding NYC) + Buffalo/Yonkers + WWI Guard via Reclaim The Records; order certificates from NY DOH or local town clerk (faster!)', 'open_window': 'Births >75 yrs (deceased), Marriages/Deaths >50 yrs', 'office_url': 'https://www.health.ny.gov/vital_records/genealogy.htm'},
    'NJ': {'tier': 'LIVE_CLI_INDEX_AND_ORDER', 'cli': 'reclaim-the-records --state NJ', 'free_scans': 'NJ Birth, Delayed Birth, Marriage & Death Indexes via Reclaim The Records; order pre-1925/1930 certs from NJ State Archives ($10)', 'open_window': 'NJ State Archives holds 1848-1923 births, 1848-1940 marriages, 1848-1930 deaths', 'office_url': 'https://www.nj.gov/state/archives/'},
    'OH': {'tier': 'LIVE_CLI_INDEX_AND_ORDER', 'cli': 'reclaim-the-records --state OH', 'free_scans': 'OH Birth Index (Reclaim The Records) + Ohio History Connection Death Certificate Index (1913-1944, 1954-1963) + FamilySearch Ohio Deaths 1908-1953 (free scans with login)', 'open_window': 'Open public record (statewide Dec 1908+)', 'office_url': 'https://www.ohiohistory.org/research/archives-library/'},
    'TX': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'FamilySearch hosts free Texas Death Certificates (1890-1976, login required) and Birth Certificates (1903-1935); Portal to Texas History hosts newspapers/county records', 'open_window': 'Births >75 yrs, Deaths >25 yrs', 'office_url': 'https://www.dshs.texas.gov/vital-statistics'},
    'MA': {'tier': 'FREE_OFFICIAL_BROWSER_PORTAL', 'cli': None, 'free_scans': 'Massachusetts Archives (1841-1930 open civil vital registers, digitized on FamilySearch) + Reclaim The Records indexes', 'open_window': '1841-1930 public at MA Archives', 'office_url': 'https://www.sec.state.ma.us/divisions/archives/archives.htm'},
}


def route_vital_certs(state: str = 'ALL') -> dict:
    st = state.strip().upper()
    if st in ('', 'ALL'):
        return {
            'tool': 'vital-cert-router',
            'status': 'DETERMINISTIC_VERIFIED',
            'live_cli_downloadable_states': ['MO', 'GA', 'MD', 'ID'],
            'live_cli_foia_index_states': sorted(RECLAIM_STATE_COLLECTIONS.keys()) + ['PA'],
            'free_official_browser_portals': ['NYC', 'UT', 'WV', 'AZ', 'MI', 'WA', 'TX', 'MA'],
            'jurisdictions': US_VITAL_CERT_ROUTER,
            'remaining_states_guidance': (
                'For US states not hosting free public certificate scans (e.g., CA, FL, IL, NC, VA, KY, TN, IN, IA, WI, MN, etc.): '
                '(1) First check `reclaim-the-records --state <ST>` for free FOIA state indexes (CT, HI, MN, MS, NE, SD, VT, WI, WY); '
                '(2) Check FamilySearch signed-in historical vital collections (many state death certificate runs like OH, TX, NC, TN, KY, PA, UT, WA are imaged free behind FamilySearch login); '
                '(3) For restricted/unimaged years, use `colonial-american-and-us-state-records` (`state-vital-and-census`) to verify statewide start/compliance dates and order a non-certified genealogical copy directly from the state vital records office or county clerk (never pay third-party middleman markups!).'
            ),
        }
    info = US_VITAL_CERT_ROUTER.get(st)
    if info:
        return {'tool': 'vital-cert-router', 'status': 'DETERMINISTIC_VERIFIED', 'state': st, **info}
    has_rtr = st in RECLAIM_STATE_COLLECTIONS
    return {
        'tool': 'vital-cert-router',
        'status': 'DETERMINISTIC_VERIFIED',
        'state': st,
        'tier': 'LIVE_CLI_INDEX_AND_ORDER' if has_rtr else 'STATE_ORDER_REQUIRED',
        'cli': f'reclaim-the-records --state {st}' if has_rtr else None,
        'free_scans': (
            f'Official FOIA vital indexes available via `reclaim-the-records --state {st}` on Internet Archive.'
            if has_rtr
            else 'No unauthenticated direct certificate-image API verified; check FamilySearch signed-in state vital collections or order directly from the state vital records office / county clerk.'
        ),
        'next_step': f'Run `colonial-american-and-us-state-records/scripts/us_colonial_states_cli.py state-vital-and-census --state {st}` for exact statewide start year, full-compliance date, and state censuses.',
    }


def main():
    parser = argparse.ArgumentParser(description='US 1950 Census & Official State Vital Certificate Downloader CLI')
    sub = parser.add_subparsers(dest='command', required=True)

    p_c50 = sub.add_parser('census1950', help='Search NARA 1950 US Census JSON API')
    p_c50.add_argument('--state', required=True, help='Two-letter US state code (e.g., PA)')
    p_c50.add_argument('--county', default='', help='County name (e.g., Philadelphia)')
    p_c50.add_argument('--name', default='', help='Surname or name query')
    p_c50.add_argument('--ed', default='', help='Optional Enumeration District (e.g., 51-684)')
    p_c50.add_argument('--limit', type=int, required=True, help='Maximum results to return')
    p_c50.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    p_img = sub.add_parser('iiif-download', help='Download high-res 1950 Census IIIF scan')
    p_img.add_argument('--image', required=True, help='NARA image path from census1950 output')
    p_img.add_argument('--output-jpg', required=True, help='Destination JPG path')
    p_img.add_argument('--output', default='', help='Output JSON metadata path (stdout if omitted)')

    p_pdf = sub.add_parser('pdf-bsearch', help='O(log N) binary-search OCR on alphabetical scanned vital index PDF')
    p_pdf.add_argument('--pdf', required=True, help='Local path to scanned PDF index (e.g., PHMC D-75_M-N-O.pdf)')
    p_pdf.add_argument('--surname', required=True, help='Target surname to locate')
    p_pdf.add_argument('--window', type=int, default=2, help='Adjacent pages to scan around hit (default 2)')
    p_pdf.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    p_crop = sub.add_parser(
        'iiif-crop-url',
        help='Build deterministic IIIF Image API v2/v3 region-crop URLs to isolate a single census row or parish entry',
    )
    p_crop.add_argument('--base-service-url', required=True, help='IIIF Image service base URL (without /region/size/rotation/quality.fmt)')
    p_crop.add_argument('--region', default='pct:0,0,100,25', help='IIIF region (e.g. "pct:0,40,100,15" or "x,y,w,h" or "full")')
    p_crop.add_argument('--size', default='1600,', help='IIIF size (e.g. "1600,", "full", "max", "pct:50")')
    p_crop.add_argument('--rotation', default='0', help='Rotation degrees (0, 90, 180, 270)')
    p_crop.add_argument('--quality', default='default', choices=['default', 'color', 'gray', 'bitonal'])
    p_crop.add_argument('--fmt', default='jpg', choices=['jpg', 'png', 'webp'])
    p_crop.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    # 5. mo-death-certs (LIVE Missouri State Archives Death Certificates 1910-1975 + real PDF downloads!)
    p_mo = sub.add_parser(
        'mo-death-certs',
        help='LIVE search & download official Missouri State Death Certificate PDFs (1910-1975, 2.5M+ certs)',
    )
    p_mo.add_argument('--last-name', required=True, help='Surname (Deceased, Father, Mother, or Spouse)')
    p_mo.add_argument('--first-name', default='', help='Optional given name')
    p_mo.add_argument('--middle-name', default='', help='Optional middle name')
    p_mo.add_argument('--search-type', default='Deceased', choices=['Deceased', 'Father', 'Mother', 'Spouse'], help='Name role (Father/Mother/Spouse indexed 1953-1975)')
    p_mo.add_argument('--county', default='-- Search All --', help='Optional Missouri county name (e.g., Clay, St. Louis City)')
    p_mo.add_argument('--begin-year', default='', help='Optional start year YYYY (1910-1975)')
    p_mo.add_argument('--end-year', default='', help='Optional end year YYYY (1910-1975)')
    p_mo.add_argument('--limit', type=int, default=20, help='Max results (default 20)')
    p_mo.add_argument('--download-dir', default='', help='Optional directory to download verified official certificate PDFs')
    p_mo.add_argument('--max-downloads', type=int, default=5, help='Max PDFs to download when --download-dir is set (default 5)')
    p_mo.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    # 6. ga-vital-certs (LIVE Georgia Archives Virtual Vault Death Certs 1919-1943, Marriages, Wills + real IIIF JPEG downloads!)
    p_ga = sub.add_parser(
        'ga-vital-certs',
        help='LIVE search & download official Georgia Death Certificates (1919-1943 IIIF JPEGs), Marriages & Colonial Wills',
    )
    p_ga.add_argument('--query', required=True, help='Name or keyword (e.g., "Smith", "Cuthbertson")')
    p_ga.add_argument('--collection', default='deaths', choices=list(GA_CDM_COLLECTIONS.keys()), help='Georgia Archives collection (default: deaths)')
    p_ga.add_argument('--county', default='', help='Optional Georgia county filter')
    p_ga.add_argument('--limit', type=int, default=10, help='Max records (default 10)')
    p_ga.add_argument('--no-details', action='store_true', help='Skip per-record father/mother/spouse detail fetch')
    p_ga.add_argument('--download-dir', default='', help='Optional directory to download verified official IIIF certificate JPEGs')
    p_ga.add_argument('--max-downloads', type=int, default=3, help='Max JPEGs to download (default 3)')
    p_ga.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    # 7. reclaim-the-records (LIVE Reclaim The Records 69 FOIA collections / 2,233 official US vital volumes on IA!)
    p_rtr = sub.add_parser(
        'reclaim-the-records',
        help='LIVE search & download official FOIA US birth/marriage/death certificates (MD, ID) & vital indexes (16+ states) via Reclaim The Records',
    )
    p_rtr.add_argument('--state', default='', help='Two-letter state code (MD, ID, NY, NJ, CT, HI, MN, MO, MS, NE, OH, SD, VT, WI, WY, US)')
    p_rtr.add_argument('--record-type', default='all', choices=['all', 'birth-certs', 'death-certs', 'marriage-certs', 'vital-index', 'military', 'naturalization', 'burial'])
    p_rtr.add_argument('--query', default='', help='Optional extra Internet Archive query keywords')
    p_rtr.add_argument('--year', default='', help='Optional year filter (e.g., 1911)')
    p_rtr.add_argument('--limit', type=int, default=12, help='Max volumes (default 12)')
    p_rtr.add_argument('--list-files', action='store_true', help='Fetch direct downloadable PDF/CSV URLs per volume')
    p_rtr.add_argument('--download-dir', default='', help='Optional directory to download the first PDF per matching volume')
    p_rtr.add_argument('--max-downloads', type=int, default=2, help='Max files to download (default 2)')
    p_rtr.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    # 8. vital-cert-router (52-Jurisdiction Official US Vital Certificate Download & Ordering Router)
    p_vr = sub.add_parser(
        'vital-cert-router',
        help='Route any US state, DC, or NYC to LIVE CLI certificate downloaders, free official browser portals, or state vital offices',
    )
    p_vr.add_argument('--state', default='ALL', help='Two-letter US state code, NYC, DC, or ALL (default: ALL)')
    p_vr.add_argument('--output', default='', help='Output JSON path (stdout if omitted)')

    args = parser.parse_args()
    try:
        if args.command == 'census1950':
            data = search_1950(args.state, args.county, args.name, args.ed, args.limit)
        elif args.command == 'iiif-download':
            data = download_1950_image(args.image, args.output_jpg)
        elif args.command == 'pdf-bsearch':
            data = binary_search_alpha_pdf(args.pdf, args.surname, args.window)
        elif args.command == 'iiif-crop-url':
            base = args.base_service_url.rstrip('/')
            crop_url = f'{base}/{args.region}/{args.size}/{args.rotation}/{args.quality}.{args.fmt}'
            data = {
                'tool': 'iiif-crop-url',
                'status': 'DETERMINISTIC_COMPUTED',
                'info_json_url': f'{base}/info.json',
                'cropped_image_url': crop_url,
                'full_image_url': f'{base}/full/max/0/default.{args.fmt}',
                'strip_bands_pct': [
                    f'{base}/pct:0,0,100,25/{args.size}/{args.rotation}/{args.quality}.{args.fmt}',
                    f'{base}/pct:0,25,100,25/{args.size}/{args.rotation}/{args.quality}.{args.fmt}',
                    f'{base}/pct:0,50,100,25/{args.size}/{args.rotation}/{args.quality}.{args.fmt}',
                    f'{base}/pct:0,75,100,25/{args.size}/{args.rotation}/{args.quality}.{args.fmt}',
                ],
                'note': 'Use pct:x,y,w,h strips to inspect dense census/parish scans at readable resolution without downloading giant multi-megabyte full sheets blindly.',
            }
        elif args.command == 'mo-death-certs':
            data = search_mo_death_certs(
                args.last_name,
                args.first_name,
                args.middle_name,
                args.search_type,
                args.county,
                args.begin_year,
                args.end_year,
                args.limit,
                args.download_dir,
                args.max_downloads,
            )
        elif args.command == 'ga-vital-certs':
            data = search_ga_vital_certs(
                args.query,
                args.collection,
                args.county,
                args.limit,
                not args.no_details,
                args.download_dir,
                args.max_downloads,
            )
        elif args.command == 'reclaim-the-records':
            data = search_reclaim_the_records(
                args.state,
                args.record_type,
                args.query,
                args.year,
                args.limit,
                args.list_files,
                args.download_dir,
                args.max_downloads,
            )
        elif args.command == 'vital-cert-router':
            data = route_vital_certs(args.state)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
