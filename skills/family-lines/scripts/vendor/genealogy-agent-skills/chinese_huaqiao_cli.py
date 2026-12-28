#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Chinese, Taiwanese & Overseas Chinese (Huaqiao) Genealogy.

Live HTTP API subcommands:
  nara-chinese-exclusion    Query US National Archives Catalog (/proxy/v3/records/search)
                            scoped to RG 85 Chinese Exclusion Act Case Files (1882-1943),
                            Angel Island interrogations, Return Certificates & arrival lists.
  digitalnz-chinese         Query DigitalNZ Open v3 API (api.digitalnz.org/v3/records.json)
                            for NZ Chinese poll-tax, goldfield & Papers Past newspaper hits
                            (handles anonymous daily quota HTTP 403 gracefully; supports
                            optional DIGITALNZ_API_KEY / --api-key).
  ia-chinese-diaspora       Query Internet Archive (archive.org/advancedsearch.php) for
                            Chinese diaspora directories, clan associations, Jiapu guides &
                            Qing/Republican histories.
  wikidata-ancestral-villages
                            Resolve ancestral counties/villages (Siyi, Zhongshan, Quanzhou,
                            Zhangzhou, Chaozhou, Meizhou, Taiwan) via Wikidata MediaWiki API
                            across zh-hant, zh-hans, yue, nan, hak & en + P625 coordinates.

Deterministic forensic & archival tools:
  dialect-romanize          Reverse-engineer 65+ Chinese surnames across Hanzi (Trad/Simp),
                            Mandarin Pinyin, Wade-Giles, Cantonese/Taishanese, Hokkien/Minnan,
                            Teochew & Hakka, plus Filipino-Chinese compounded (-co) surnames
                            and Indonesian 1966 Decree 127/U/Kep/12/1966 assimilated names.
  chinese-era-convert       Exact Qing Dynasty reign years (Shunzhi 1644 -> Xuantong 1911),
                            ROC Minguo (Minguo + 1911 = Gregorian), and 60-year Ganzhi
                            Stem-Branch cycle converter.
  route-chinese-lineage     Regional archival & documentary playbooks across 6 Huaqiao
                            and mainland/Taiwanese research corridors.

Stdlib-only, cross-process fcntl 1 req/s rate limit (/tmp/chinese_huaqiao_ratelimit.lock),
UTF-8 JSON output via --output.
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
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

LOCK_FILE = '/tmp/chinese_huaqiao_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'ChineseHuaqiaoGenealogyCLI/1.0 '
    '(https://github.com/ItIsCuthNotCup/genealogy-agent-skills; genealogy-research)'
)


def rate_limited_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> tuple[str, dict[str, str]]:
    """Perform HTTP GET with cross-process fcntl 1 req/s rate limit and backoff."""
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
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read().decode('utf-8', errors='replace')
                return body, resp_headers
        except urllib_error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = e.read().decode('utf-8', errors='replace')[:800]
            except OSError:
                err_body = str(e.reason)
            raise RuntimeError(f'HTTP {e.code} for {url}: {err_body}') from e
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
    """Fetch JSON over HTTP GET, verifying the payload is JSON rather than HTML."""
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    text, resp_headers = rate_limited_get(url, headers=hdrs, timeout=timeout)
    ctype = resp_headers.get('content-type', '').lower()
    stripped = text.lstrip()
    if 'html' in ctype or stripped.startswith('<!doctype') or stripped.startswith('<html'):
        raise RuntimeError(
            f'Endpoint returned HTML instead of JSON (content-type={ctype!r}) for {url}'
        )
    if not stripped:
        raise RuntimeError(f'Endpoint returned empty body for {url}')
    return json.loads(text)


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<style[^>]*>.*?</style>', ' ', str(text), flags=re.S | re.I)
    cleaned = re.sub(r'<script[^>]*>.*?</script>', ' ', cleaned, flags=re.S | re.I)
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)
    return re.sub(r'\s+', ' ', html_lib.unescape(cleaned)).strip()


# ---------------------------------------------------------------------------
# 1. Live HTTP 200 API: NARA Catalog v3 — RG 85 Chinese Exclusion Act Files
# ---------------------------------------------------------------------------

def cmd_nara_chinese_exclusion(args: argparse.Namespace) -> dict:
    """Query NARA Catalog /proxy/v3/records/search scoped to RG 85 Chinese Exclusion records."""
    params: dict[str, str] = {
        'recordGroupNumber': '85',
        'limit': str(min(max(args.limit, 1), 100)),
        'page': str(max(args.page, 1)),
    }
    focus = (args.focus or 'all').strip().lower()
    if args.naid:
        params['naId_is'] = str(args.naid).strip()
    elif args.query:
        q = args.query.strip()
        focus_suffix = {
            'all': '',
            'exclusion': 'Chinese Exclusion',
            'angel-island': 'Angel Island',
            'return-certificate': 'Return Certificate',
            'arrival-list': 'Arrival',
        }.get(focus, '')
        if focus_suffix and focus_suffix.lower() not in q.lower():
            q = f'{q} {focus_suffix}'.strip()
        params['q'] = q
    else:
        raise ValueError('Provide either --query or --naid for nara-chinese-exclusion')

    if args.online_only:
        params['availableOnline'] = 'true'

    url = 'https://catalog.archives.gov/proxy/v3/records/search?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url, timeout=30)

    hits_box = raw.get('body', {}).get('hits', {})
    total_obj = hits_box.get('total') or {}
    total_val = total_obj.get('value') if isinstance(total_obj, dict) else int(total_obj or 0)

    records = []
    for hit in (hits_box.get('hits') or [])[: args.limit]:
        rec = (hit.get('_source') or {}).get('record') or {}
        naid = rec.get('naId')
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
                'designator': obj.get('objectDesignator'),
                'description': obj.get('objectDescription'),
                'url': obj.get('objectUrl'),
            }
            for obj in dig_objs[:5]
        ]
        records.append({
            'naId': naid,
            'catalog_url': f'https://catalog.archives.gov/id/{naid}' if naid else None,
            'title': rec.get('title'),
            'level_of_description': rec.get('levelOfDescription'),
            'scope_note': strip_html(rec.get('scopeAndContentNote'))[:600],
            'ancestors': ancestors,
            'digital_objects_count': len(dig_objs),
            'sample_digital_objects': sample_objects,
        })

    return {
        'archive': 'US National Archives Catalog — RG 85 (INS / Chinese Exclusion Act Case Files 1882-1943)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'query': params.get('q'),
        'naid': args.naid,
        'focus': focus,
        'total_found': total_val,
        'page': args.page,
        'returned': len(records),
        'records': records,
        'research_note': (
            'RG 85 Chinese Exclusion files are held across NARA San Bruno (San Francisco / Angel Island), '
            'Seattle, Boston, New York, Chicago, and Riverside. Case files often contain verbatim family '
            'interrogations, village maps, witness affidavits, and photographs. For post-1943 / 1956-1965 '
            'Chinese Confession Program bridges, file a USCIS FOIA / Genealogy A-File request.'
        ),
    }


# ---------------------------------------------------------------------------
# 2. Live HTTP API: DigitalNZ Open v3 (NZ Chinese Poll Tax & Papers Past)
# ---------------------------------------------------------------------------

def cmd_digitalnz_chinese(args: argparse.Namespace) -> dict:
    """Query DigitalNZ Open v3 API for NZ Chinese poll-tax, goldfield & Papers Past hits."""
    limit = min(max(args.limit, 1), 100)
    params: list[tuple[str, str]] = [
        ('text', args.query.strip()),
        ('per_page', str(limit)),
        ('page', str(max(args.page, 1))),
    ]
    api_key = (args.api_key or os.environ.get('DIGITALNZ_API_KEY', '')).strip()
    if api_key:
        params.append(('api_key', api_key))

    if args.category and args.category.lower() != 'all':
        cat_map = {
            'newspapers': 'Newspapers',
            'archives': 'Archives',
            'images': 'Images',
            'books': 'Books',
            'manuscripts': 'Manuscripts',
        }
        params.append(('and[category][]', cat_map.get(args.category.lower(), args.category)))
    if args.century:
        params.append(('and[century][]', str(args.century)))

    url = 'https://api.digitalnz.org/v3/records.json?' + urllib_parse.urlencode(params)
    redacted_url = url.replace(api_key, '***') if api_key else url
    try:
        raw = rate_limited_get_json(url, timeout=25)
    except RuntimeError as exc:
        msg = str(exc)
        if 'HTTP 403' in msg:
            return {
                'archive': 'DigitalNZ Open v3 API (National Library of New Zealand: Papers Past, Archives NZ)',
                'status': 'DOCUMENTED_HTTP_403_ANONYMOUS_QUOTA_EXHAUSTED',
                'query_url': redacted_url,
                'query': args.query.strip(),
                'error_detail': msg[:500],
                'returned': 0,
                'records': [],
                'workaround_and_browser_portals': [
                    'Set DIGITALNZ_API_KEY (or pass --api-key) from https://digitalnz.org/developers/api-docs-v3 to bypass the shared anonymous daily quota.',
                    'Papers Past NZ newspapers (1839-1950+): https://paperspast.natlib.govt.nz/newspapers',
                    'Archives NZ Chinese Poll Tax Register & Immigration Files: https://collections.archives.govt.nz/',
                ],
            }
        raise

    search_box = raw.get('search') or {}
    results = []
    for item in (search_box.get('results') or [])[:limit]:
        results.append({
            'id': item.get('id'),
            'title': item.get('title'),
            'description': strip_html(item.get('description'))[:600] if item.get('description') else None,
            'category': item.get('category'),
            'content_partner': item.get('content_partner'),
            'collection': item.get('collection'),
            'date': item.get('date'),
            'landing_url': item.get('landing_url'),
            'source_url': item.get('source_url'),
        })

    return {
        'archive': 'DigitalNZ Open v3 API (Papers Past, Archives NZ, Turnbull Library)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': redacted_url,
        'query': args.query.strip(),
        'category_filter': args.category,
        'century_filter': args.century,
        'total_hits': search_box.get('result_count', len(results)),
        'returned': len(results),
        'records': results,
    }


# ---------------------------------------------------------------------------
# 3. Live HTTP 200 API: Internet Archive Chinese Diaspora Texts
# ---------------------------------------------------------------------------

def cmd_ia_chinese_diaspora(args: argparse.Namespace) -> dict:
    """Query Internet Archive Advanced Search for Chinese diaspora directories & guides."""
    topic_filters = {
        'all': '',
        'directory': ' AND (directory OR "Chinese business" OR almanac OR hong)',
        'jiapu': ' AND (jiapu OR zupu OR genealogy OR clan OR surname)',
        'exclusion': ' AND ("Chinese Exclusion" OR "Angel Island" OR immigration OR "head tax")',
        'nanyang': ' AND (Singapore OR Malaya OR Straits OR Nanyang OR Batavia OR Manila OR Sarawak OR Borneo)',
        'history': ' AND (Chinese OR China OR Canton OR Kwangtung OR Fukien OR Taiwan)',
    }
    topic = (args.topic or 'all').strip().lower()
    extra = topic_filters.get(topic, '')
    solr_q = f'({args.query.strip()}){extra} AND mediatype:texts'
    limit = min(max(args.limit, 1), 100)
    params = [
        ('q', solr_q),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'date'),
        ('fl[]', 'year'),
        ('fl[]', 'language'),
        ('fl[]', 'description'),
        ('rows', str(limit)),
        ('page', str(max(args.page, 1))),
        ('output', 'json'),
    ]
    url = 'https://archive.org/advancedsearch.php?' + urllib_parse.urlencode(params)
    raw = rate_limited_get_json(url, timeout=30)
    resp = raw.get('response') or {}
    docs = []
    for d in (resp.get('docs') or [])[:limit]:
        ident = d.get('identifier')
        desc = d.get('description')
        if isinstance(desc, list):
            desc = ' '.join(str(x) for x in desc)
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'creator': d.get('creator'),
            'date': d.get('date') or d.get('year'),
            'language': d.get('language'),
            'description': strip_html(desc)[:500] if desc else None,
            'archive_url': f'https://archive.org/details/{ident}' if ident else None,
            'ocr_txt_url': f'https://archive.org/download/{ident}/{ident}_djvu.txt' if ident else None,
        })

    return {
        'archive': 'Internet Archive Digitized Chinese Diaspora Texts, Directories & Histories',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': url,
        'solr_query': solr_q,
        'topic': topic,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# ---------------------------------------------------------------------------
# 4. Live HTTP 200 API: Wikidata Ancestral Counties & Villages (Multilingual + P625)
# ---------------------------------------------------------------------------

WD_LANGS = ['en', 'zh-hant', 'zh-hans', 'zh', 'yue', 'nan', 'hak']


def _extract_wd_claims(claims: dict, prop: str) -> tuple[list[str], list[str], list[dict]]:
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
                'precision': val.get('precision'),
            })
    return vals, qids, coords


def cmd_wikidata_ancestral_villages(args: argparse.Namespace) -> dict:
    """Resolve Chinese/Taiwanese ancestral counties & villages across dialects + P625 coords."""
    limit = min(max(args.limit, 1), 15)
    search_lang = (args.search_lang or 'en').strip()
    s_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': search_lang,
        'type': 'item',
        'limit': str(limit),
        'format': 'json',
    })
    sdata = rate_limited_get_json(s_url)
    hits = sdata.get('search') or []
    ids = [h['id'] for h in hits if h.get('id')]
    if not ids:
        return {
            'archive': 'Wikidata Multilingual Chinese/Taiwanese Ancestral Geography API',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'query_url': s_url,
            'query': args.query.strip(),
            'returned': 0,
            'records': [],
        }

    e_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(ids),
        'props': 'labels|descriptions|claims|sitelinks',
        'languages': '|'.join(WD_LANGS),
        'format': 'json',
    })
    edata = rate_limited_get_json(e_url)
    entities = edata.get('entities') or {}

    ref_qids: set[str] = set()
    for qid in ids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ('P31', 'P131', 'P17'):
            _, qlist, _ = _extract_wd_claims(claims, prop)
            ref_qids.update(qlist[:6])

    ref_labels: dict[str, dict[str, str]] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        r_url = 'https://www.wikidata.org/w/api.php?' + urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'props': 'labels',
            'languages': 'en|zh-hant|zh-hans|zh',
            'format': 'json',
        })
        rdata = rate_limited_get_json(r_url)
        for rqid, rent in (rdata.get('entities') or {}).items():
            lbls = rent.get('labels') or {}
            ref_labels[rqid] = {
                lang: lbls[lang]['value']
                for lang in ('en', 'zh-hant', 'zh-hans', 'zh')
                if lang in lbls
            }

    records = []
    for qid in ids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        lbls = ent.get('labels') or {}
        descs = ent.get('descriptions') or {}
        multilingual_labels = {
            lang: lbls[lang]['value']
            for lang in WD_LANGS
            if lang in lbls
        }
        _, _, coords = _extract_wd_claims(claims, 'P625')
        _, p31_qids, _ = _extract_wd_claims(claims, 'P31')
        _, p131_qids, _ = _extract_wd_claims(claims, 'P131')
        _, p17_qids, _ = _extract_wd_claims(claims, 'P17')
        geonames_ids, _, _ = _extract_wd_claims(claims, 'P1566')
        cn_admin_codes, _, _ = _extract_wd_claims(claims, 'P442')

        def _fmt_refs(qlist: list[str]) -> list[dict]:
            out = []
            for rq in qlist[:6]:
                rl = ref_labels.get(rq, {})
                out.append({
                    'qid': rq,
                    'en': rl.get('en'),
                    'zh_hant': rl.get('zh-hant') or rl.get('zh'),
                    'zh_hans': rl.get('zh-hans'),
                })
            return out

        sitelinks = ent.get('sitelinks') or {}
        wiki_links = {}
        for sk, url_base in (
            ('enwiki', 'https://en.wikipedia.org/wiki/'),
            ('zhwiki', 'https://zh.wikipedia.org/wiki/'),
            ('zh_yuewiki', 'https://zh-yue.wikipedia.org/wiki/'),
            ('zh_min_nanwiki', 'https://zh-min-nan.wikipedia.org/wiki/'),
        ):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_links[sk] = url_base + urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))

        records.append({
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'labels_by_language': multilingual_labels,
            'description_en': (descs.get('en') or {}).get('value'),
            'description_zh_hant': (descs.get('zh-hant') or descs.get('zh') or {}).get('value'),
            'coordinates_P625': coords[:2],
            'instance_of_P31': _fmt_refs(p31_qids),
            'located_in_admin_P131': _fmt_refs(p131_qids),
            'country_P17': _fmt_refs(p17_qids),
            'china_admin_code_P442': cn_admin_codes,
            'geonames_P1566': geonames_ids,
            'wikipedia_sitelinks': wiki_links,
        })

    return {
        'archive': 'Wikidata Multilingual Ancestral Counties & Villages API (zh-hant, zh-hans, yue, nan, hak, en + P625)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_url': s_url,
        'query': args.query.strip(),
        'search_lang': search_lang,
        'returned': len(records),
        'records': records,
    }


# ---------------------------------------------------------------------------
# 5. Deterministic: dialect-romanize (65+ Chinese Surnames + PH -co + ID 1966)
# ---------------------------------------------------------------------------

# Each entry:
#   trad, simp, pinyin, wade_giles, cantonese (incl. Taishanese), hokkien, teochew, hakka,
#   id_1966 (Indonesian 1966 Decree shifts), ph_compounded (Filipino-Chinese compounded examples), notes
SURNAME_DB: list[dict] = [
    {
        'trad': '陳', 'simp': '陈', 'pinyin': 'Chen', 'wade_giles': "Ch'en / Chen",
        'cantonese': ['Chan', 'Chin'], 'hokkien': ['Tan', 'Ding', 'Ting', 'Ching', 'Tanh'],
        'teochew': ['Tan', 'Tang', 'Dang'], 'hakka': ['Chin', 'Chen', 'Chhin'],
        'id_1966': ['Tanuwijaya', 'Tanjung', 'Tanoto', 'Tanu', 'Santoso', 'Tandiono', 'Tanasal', 'Tanadi'],
        'ph_compounded': ['Tanjuatco', 'Tanco', 'Tan'],
        'notes': 'Most common Huaqiao surname in Southeast Asia (Tan in Hokkien/Teochew; Chan in Cantonese; Chin in Taishanese/Hakka).',
    },
    {
        'trad': '林', 'simp': '林', 'pinyin': 'Lin', 'wade_giles': 'Lin',
        'cantonese': ['Lam', 'Lum'], 'hokkien': ['Lim', 'Liem'],
        'teochew': ['Lim', 'Na'], 'hakka': ['Lim', 'Liem', 'Lam'],
        'id_1966': ['Salim', 'Halim', 'Liem', 'Limanto', 'Limantara', 'Liman', 'Budiman', 'Alim'],
        'ph_compounded': ['Limjap', 'Lim', 'Limcaoco'],
        'notes': 'Lam/Lum in Cantonese & Taishanese; Lim/Liem in Hokkien/Teochew/Hakka. Very frequently shifted to Salim/Halim in 1966 Indonesia.',
    },
    {
        'trad': '黃', 'simp': '黄', 'pinyin': 'Huang', 'wade_giles': 'Huang',
        'cantonese': ['Wong', 'Wang', 'Vong'], 'hokkien': ['Ng', 'Ooi', 'Wee', 'Uy', 'Oei', 'Bong'],
        'teochew': ['Ng', 'Ung', 'Ui'], 'hakka': ['Wong', 'Vong', 'Bong', 'Ng'],
        'id_1966': ['Widjaja', 'Wijaya', 'Wibowo', 'Winata', 'Wongso', 'Wongsowidjojo', 'Darwis'],
        'ph_compounded': ['Uy', 'Uytengsu', 'Ong'],
        'notes': 'CRITICAL COLLISION: Wong overlaps 王; Ng overlaps 吳/伍/阮; Oei/Uy in Indonesia/Philippines is Hokkien 黃.',
    },
    {
        'trad': '張', 'simp': '张', 'pinyin': 'Zhang', 'wade_giles': 'Chang',
        'cantonese': ['Cheung', 'Chong', 'Cheong'], 'hokkien': ['Teo', 'Tio', 'Thio', 'Tiu', 'Chiong'],
        'teochew': ['Teo', 'Tie', 'Tio'], 'hakka': ['Chong', 'Cheong', 'Chang'],
        'id_1966': ['Susanto', 'Setyo', 'Tjahjadi', 'Candra', 'Teja', 'Tiong'],
        'ph_compounded': ['Tiu', 'Chiong', 'Chiongbian'],
        'notes': 'In Taiwan/early US records, Wade-Giles Chang collides with 章/常. In Nanyang, Teo/Tio/Thio = 張.',
    },
    {
        'trad': '李', 'simp': '李', 'pinyin': 'Li', 'wade_giles': 'Li',
        'cantonese': ['Lee', 'Li', 'Lei'], 'hokkien': ['Lee', 'Li', 'Lie', 'Dy'],
        'teochew': ['Lee', 'Li'], 'hakka': ['Lee', 'Li'],
        'id_1966': ['Riady', 'Liyanto', 'Ali', 'Darmali', 'Liem', 'Lie'],
        'ph_compounded': ['Lichauco', 'Dy', 'Dee', 'Lee'],
        'notes': 'Collides with 黎/利/呂 under Lee/Li; Dy/Dee in the Philippines often represents Hokkien 李 (or 鄭).',
    },
    {
        'trad': '王', 'simp': '王', 'pinyin': 'Wang', 'wade_giles': 'Wang',
        'cantonese': ['Wong', 'Vong'], 'hokkien': ['Ong', 'Heng', 'Bong'],
        'teochew': ['Heng', 'Ong', 'Uang'], 'hakka': ['Wong', 'Vong'],
        'id_1966': ['Ongkowijaya', 'Ongko', 'Wangsadinata', 'Wangsa', 'Dharmawan'],
        'ph_compounded': ['Ongpin', 'Ong', 'Ongsiako'],
        'notes': 'Wong in Cantonese collides with 黃; Ong in Hokkien/Philippines/Indonesia is 王 (or occasionally 黃 in Singapore/Penang).',
    },
    {
        'trad': '吳', 'simp': '吴', 'pinyin': 'Wu', 'wade_giles': 'Wu',
        'cantonese': ['Ng', 'Eng', 'Woo', 'Ung'], 'hokkien': ['Goh', 'Go', 'Ngo', 'Ng'],
        'teochew': ['Goh', 'Ng', 'Gou'], 'hakka': ['Ng', 'Wu', 'Ngo'],
        'id_1966': ['Gunawan', 'Gozali', 'Gautama', 'Wijaya', 'Goswami', 'Gondo'],
        'ph_compounded': ['Gokongwei', 'Go', 'Gochuico', 'Gosiengfiao'],
        'notes': 'Taishanese often yields Eng or Ng; Cantonese Ng collides with 黃/伍; Hokkien/PH/ID Goh/Go.',
    },
    {
        'trad': '劉', 'simp': '刘', 'pinyin': 'Liu', 'wade_giles': 'Liu',
        'cantonese': ['Lau', 'Liew', 'Low'], 'hokkien': ['Lau', 'Low', 'Lao', 'Liau', 'Lauw'],
        'teochew': ['Lau', 'Lao'], 'hakka': ['Liew', 'Liu', 'Law'],
        'id_1966': ['Lauw', 'Muljono', 'Liauw', 'Laksana', 'Lovian'],
        'ph_compounded': ['Lao', 'Lau'],
        'notes': 'Lau/Low in Cantonese & Hokkien; Liew in Hakka (Malaysia/Borneo).',
    },
    {
        'trad': '蔡', 'simp': '蔡', 'pinyin': 'Cai', 'wade_giles': "Ts'ai / Tsai",
        'cantonese': ['Choi', 'Choy', 'Tsoi'], 'hokkien': ['Chua', 'Chuah', 'Choa', 'Tjoa', 'Tsai'],
        'teochew': ['Chua', 'Choa', 'Tjoa'], 'hakka': ['Chai', 'Choi', 'Choy'],
        'id_1966': ['Tjahjadi', 'Tjahjono', 'Cahya', 'Cahyadi', 'Sucipto'],
        'ph_compounded': ['Choa', 'Chua'],
        'notes': 'Tsai in Taiwan (Wade-Giles); Choi/Choy in HK/Canton; Chua/Choa/Tjoa in Hokkien/Teochew/Indonesia/Philippines.',
    },
    {
        'trad': '楊', 'simp': '杨', 'pinyin': 'Yang', 'wade_giles': 'Yang',
        'cantonese': ['Yeung', 'Young', 'Yong'], 'hokkien': ['Yeo', 'Yeoh', 'Yong', 'Yu', 'Njoo'],
        'teochew': ['Yeo', 'Yong', 'Io'], 'hakka': ['Yong', 'Yeung', 'Yang'],
        'id_1966': ['Nugroho', 'Suryo', 'Yuwono', 'Inyo', 'Njoo'],
        'ph_compounded': ['Yangco', 'Yuchengco', 'Yuico', 'Yu', 'Yutivo'],
        'notes': 'Cantonese Yeung/Young; Hokkien Yeo/Yeoh (SG/MY) and Yu/Yang in PH; Dutch-era Indonesia Njoo/Njo.',
    },
    {
        'trad': '許', 'simp': '许', 'pinyin': 'Xu', 'wade_giles': 'Hsu / Hsü',
        'cantonese': ['Hui', 'Huey', 'Hoi'], 'hokkien': ['Koh', 'Khor', 'Khaw', 'Ko', 'Co', 'Kho'],
        'teochew': ['Koh', 'Khoh', 'Khor'], 'hakka': ['Hii', 'Hee', 'Hui', 'Kho'],
        'id_1966': ['Kosasih', 'Komala', 'Kurnia', 'Kurniawan'],
        'ph_compounded': ['Cojuangco', 'Co', 'Coseteng', 'Conjuangco'],
        'notes': 'Hsu in Taiwan; Hui in HK/US; Koh/Khor/Khaw in SG/MY; Co in Philippines (famous Cojuangco = 許寰哥); Kho in Indonesia.',
    },
    {
        'trad': '鄭', 'simp': '郑', 'pinyin': 'Zheng', 'wade_giles': 'Cheng',
        'cantonese': ['Cheng', 'Cheang', 'Chang'], 'hokkien': ['Tay', 'Teh', 'Tee', 'The', 'Ty'],
        'teochew': ['Tay', 'Teh', 'Teng'], 'hakka': ['Chang', 'Chin', 'Tang'],
        'id_1966': ['Tedja', 'Tedjokoesoemo', 'Theodorus', 'Tirtamarta'],
        'ph_compounded': ['Teehankee', 'Ty', 'Tee'],
        'notes': 'Cheng in Cantonese/Wade-Giles collides with 程/成; Tay/Teh in SG/MY; Tee/Ty in PH; The in Dutch-era Indonesia.',
    },
    {
        'trad': '謝', 'simp': '谢', 'pinyin': 'Xie', 'wade_giles': 'Hsieh',
        'cantonese': ['Tse', 'Cheah', 'Tsie', 'Der'], 'hokkien': ['Chia', 'Seah', 'Cheah', 'Sia', 'Tjia'],
        'teochew': ['Sia', 'Chia', 'Zia'], 'hakka': ['Chia', 'Cheah', 'Tse'],
        'id_1966': ['Cahyadi', 'Surya', 'Tjahja', 'Tjia', 'Siahaan'],
        'ph_compounded': ['Sia', 'Tanchanco'],
        'notes': 'Taishanese pronunciation yields Der/Dea in US Exclusion files! Hsieh in Taiwan; Chia/Seah/Sia in Nanyang.',
    },
    {
        'trad': '周', 'simp': '周', 'pinyin': 'Zhou', 'wade_giles': 'Chou',
        'cantonese': ['Chow', 'Chau', 'Jau'], 'hokkien': ['Chew', 'Chiu', 'Chio', 'Tjioe', 'Cheo'],
        'teochew': ['Chew', 'Chiu', 'Ziu'], 'hakka': ['Chau', 'Chew', 'Chiu'],
        'id_1966': ['Tjokro', 'Cokro', 'Juana', 'Tjioe', 'Chandra'],
        'ph_compounded': ['Chiu', 'Choa'],
        'notes': 'Chow/Chau in Cantonese; Chou in Taiwan; Chew in SG/MY; Tjioe in Dutch-era Indonesia.',
    },
    {
        'trad': '梁', 'simp': '梁', 'pinyin': 'Liang', 'wade_giles': 'Liang',
        'cantonese': ['Leung', 'Leong', 'Leng', 'Liong'], 'hokkien': ['Neo', 'Nio', 'Neoh', 'Leong', 'Niu'],
        'teochew': ['Neo', 'Nio', 'Liang'], 'hakka': ['Leong', 'Liong', 'Nio'],
        'id_1966': ['Nio', 'Liang', 'Nugraha', 'Nehemia'],
        'ph_compounded': ['Leong', 'Liongson'],
        'notes': 'Leung/Leong in Cantonese/Taishanese; Neo/Nio in Hokkien/Teochew (Singapore/Indonesia).',
    },
    {
        'trad': '郭', 'simp': '郭', 'pinyin': 'Guo', 'wade_giles': 'Kuo',
        'cantonese': ['Kwok', 'Kok', 'Quok'], 'hokkien': ['Quek', 'Kwek', 'Kwik', 'Koay', 'Kuok'],
        'teochew': ['Quek', 'Kwek', 'Koeh'], 'hakka': ['Kwok', 'Kok', 'Kuo'],
        'id_1966': ['Kwik', 'Kusuma', 'Kurniawan', 'Kuok'],
        'ph_compounded': ['Que', 'Kuok'],
        'notes': 'Kwok in Cantonese; Kuo in Taiwan; Quek/Kwek/Koay in SG/MY; Kwik in Indonesia.',
    },
    {
        'trad': '何', 'simp': '何', 'pinyin': 'He', 'wade_giles': 'Ho',
        'cantonese': ['Ho', 'Hor'], 'hokkien': ['Ho', 'Hor', 'Hoh'],
        'teochew': ['Ho', 'Oa'], 'hakka': ['Ho', 'Hoh'],
        'id_1966': ['Harsono', 'Honoris', 'Hidayat', 'Hartono'],
        'ph_compounded': ['Ho', 'Hofilena'],
        'notes': 'Nearly universal Ho across dialects, colliding with 胡/賀/侯 in English.',
    },
    {
        'trad': '高', 'simp': '高', 'pinyin': 'Gao', 'wade_giles': 'Kao',
        'cantonese': ['Ko', 'Kow', 'Go', 'Gou'], 'hokkien': ['Koh', 'Ko', 'Kau', 'Kow'],
        'teochew': ['Ko', 'Koh', 'Gao'], 'hakka': ['Ko', 'Kau'],
        'id_1966': ['Kosasih', 'Kohar', 'Kurnia'],
        'ph_compounded': ['Go', 'Co'],
        'notes': 'Ko/Koh in Cantonese & Hokkien collides with 許/柯; Kao in Taiwan.',
    },
    {
        'trad': '羅', 'simp': '罗', 'pinyin': 'Luo', 'wade_giles': 'Lo',
        'cantonese': ['Law', 'Lo', 'Loh', 'Lor'], 'hokkien': ['Lo', 'Loh', 'Law', 'Loo'],
        'teochew': ['Lo', 'Loh'], 'hakka': ['Lo', 'Loh', 'Law'],
        'id_1966': ['Lohanda', 'Lokman', 'Lo'],
        'ph_compounded': ['Lo', 'Locsin'],
        'notes': 'Law/Lo/Loh across Cantonese, Hakka & Hokkien; Lo in Taiwan.',
    },
    {
        'trad': '胡', 'simp': '胡', 'pinyin': 'Hu', 'wade_giles': 'Hu',
        'cantonese': ['Wu', 'Woo', 'Foo', 'Hu'], 'hokkien': ['Oh', 'Ow', 'Ouw', 'Hu', 'Oo'],
        'teochew': ['Ow', 'Oh', 'Ou'], 'hakka': ['Fu', 'Foo', 'Wu'],
        'id_1966': ['Ouw', 'Utama', 'Husada', 'Hu'],
        'ph_compounded': ['Hu', 'Oh'],
        'notes': 'Woo/Wu in Cantonese/Taishanese (collides with 吳); Oh/Ow/Ouw in Hokkien/Teochew; Foo in Hakka.',
    },
    {
        'trad': '朱', 'simp': '朱', 'pinyin': 'Zhu', 'wade_giles': 'Chu',
        'cantonese': ['Chu', 'Chue', 'Jue'], 'hokkien': ['Choo', 'Chu', 'Tju', 'Tiu'],
        'teochew': ['Choo', 'Chu', 'Zu'], 'hakka': ['Chu', 'Choo'],
        'id_1966': ['Tjuatja', 'Juanda', 'Tju'],
        'ph_compounded': ['Chu', 'Chua'],
        'notes': 'Chu in Cantonese/Taiwan; Choo in SG/MY; Tju in Indonesia.',
    },
    {
        'trad': '余', 'simp': '余', 'pinyin': 'Yu', 'wade_giles': 'Yü / Yu',
        'cantonese': ['Yee', 'Yu', 'Yue'], 'hokkien': ['Ee', 'Yu', 'Ie', 'E'],
        'teochew': ['Ee', 'Yu', 'U'], 'hakka': ['Yee', 'Yu', 'Yi'],
        'id_1966': ['Ie', 'Yuwono', 'Yu'],
        'ph_compounded': ['Yu', 'Yuico', 'Yuchengco'],
        'notes': 'Taishanese Yee is iconic in US Exclusion files (collides with 俞/于); Ee in Hokkien/Teochew.',
    },
    {
        'trad': '譚', 'simp': '谭', 'pinyin': 'Tan', 'wade_giles': "T'an / Tan",
        'cantonese': ['Tam', 'Tom', 'Hom', 'Ham'], 'hokkien': ['Tam', 'Tham', 'Tan'],
        'teochew': ['Tam', 'Tham'], 'hakka': ['Tam', 'Tham'],
        'id_1966': ['Thamrin', 'Tamara', 'Tam'],
        'ph_compounded': ['Tam', 'Tan'],
        'notes': 'Taishanese Hom/Tom vs. Cantonese Tam vs. Mandarin Tan (collides with 陳 in Hokkien!).',
    },
    {
        'trad': '鄧', 'simp': '邓', 'pinyin': 'Deng', 'wade_giles': 'Teng',
        'cantonese': ['Tang', 'Dang', 'Ong'], 'hokkien': ['Teng', 'Tang', 'Ting', 'Theng'],
        'teochew': ['Teng', 'Tang'], 'hakka': ['Then', 'Ten', 'Tang', 'Teng'],
        'id_1966': ['Tenggara', 'Tengger', 'Teng'],
        'ph_compounded': ['Teng', 'Tengco'],
        'notes': 'Cantonese Tang collides with 湯/唐; Hakka Then/Ten.',
    },
    {
        'trad': '葉', 'simp': '叶', 'pinyin': 'Ye', 'wade_giles': 'Yeh',
        'cantonese': ['Yip', 'Ip', 'Yap'], 'hokkien': ['Yap', 'Yeap', 'Iap', 'Yp'],
        'teochew': ['Yap', 'Iap'], 'hakka': ['Yap', 'Yip', 'Yep'],
        'id_1966': ['Yaputra', 'Yapto', 'Japhar', 'Yap'],
        'ph_compounded': ['Yap', 'Yaptinchay'],
        'notes': 'Yip/Ip in HK/Canton; Yap/Yeap in Nanyang/Malaysia/Indonesia/Philippines; Yeh in Taiwan.',
    },
    {
        'trad': '蘇', 'simp': '苏', 'pinyin': 'Su', 'wade_giles': 'Su',
        'cantonese': ['So', 'Soo', 'Sou'], 'hokkien': ['Soh', 'So', 'Soo', 'Souw'],
        'teochew': ['Soh', 'So', 'Sou'], 'hakka': ['So', 'Soh', 'Su'],
        'id_1966': ['Suharto', 'Soewondo', 'Susilo', 'Surya', 'Souw'],
        'ph_compounded': ['So', 'Sotto'],
        'notes': 'So/Soo in Cantonese; Soh/So in Hokkien/Teochew; Souw in Dutch-era Indonesia.',
    },
    {
        'trad': '潘', 'simp': '潘', 'pinyin': 'Pan', 'wade_giles': "P'an / Pan",
        'cantonese': ['Poon', 'Pun', 'Pon'], 'hokkien': ['Phua', 'Pua', 'Phoa', 'Phan'],
        'teochew': ['Phua', 'Pua', 'Puan'], 'hakka': ['Phan', 'Pan', 'Pun'],
        'id_1966': ['Panjaitan', 'Poernomo', 'Phoa', 'Phan'],
        'ph_compounded': ['Pempengco', 'Pua', 'Panlilio'],
        'notes': 'Poon/Pun in Cantonese; Phua/Pua in Hokkien/Teochew; Phoa in Indonesia.',
    },
    {
        'trad': '曾', 'simp': '曾', 'pinyin': 'Zeng', 'wade_giles': 'Tseng',
        'cantonese': ['Tsang', 'Chan', 'Chang'], 'hokkien': ['Chan', 'Cheng', 'Tjan', 'Cheang'],
        'teochew': ['Chan', 'Cheng'], 'hakka': ['Chen', 'Chan', 'Chhin'],
        'id_1966': ['Tjahyadi', 'Chandra', 'Tjan'],
        'ph_compounded': ['Chan', 'Chanco'],
        'notes': 'CRITICAL COLLISION: Chan in Hakka/Hokkien collides with Cantonese 陳 (Chan)!',
    },
    {
        'trad': '方', 'simp': '方', 'pinyin': 'Fang', 'wade_giles': 'Fang',
        'cantonese': ['Fong', 'Fung'], 'hokkien': ['Png', 'Pung', 'Hong', 'Hng', 'Pang'],
        'teochew': ['Png', 'Pung', 'Hng'], 'hakka': ['Fong', 'Fung'],
        'id_1966': ['Fang', 'Fong', 'Pangestu'],
        'ph_compounded': ['Hong', 'Fong'],
        'notes': 'Fong in Cantonese/Taishanese (collides with 馮/鄺 in some shifts); Png/Pung/Hng in Hokkien/Teochew.',
    },
    {
        'trad': '馬', 'simp': '马', 'pinyin': 'Ma', 'wade_giles': 'Ma',
        'cantonese': ['Ma', 'Mar', 'Mah'], 'hokkien': ['Beh', 'Bey', 'Ma', 'Be'],
        'teochew': ['Beh', 'Be', 'Ma'], 'hakka': ['Ma', 'Mah'],
        'id_1966': ['Ma', 'Mahadi', 'Marzuki'],
        'ph_compounded': ['Ma', 'Mar'],
        'notes': 'Mar/Mah in US Cantonese records; Beh/Be in Hokkien/Teochew (Penang/SG).',
    },
    {
        'trad': '趙', 'simp': '赵', 'pinyin': 'Zhao', 'wade_giles': 'Chao',
        'cantonese': ['Chiu', 'Chew', 'Chio', 'Jiu'], 'hokkien': ['Teo', 'Tio', 'Chao', 'Tiu'],
        'teochew': ['Tio', 'Teo'], 'hakka': ['Chau', 'Chiu'],
        'id_1966': ['Tio', 'Cokro', 'Chandra'], 'ph_compounded': ['Chiu'],
        'notes': 'Chiu/Chew in Cantonese (collides with 周/招); Chao in Taiwan.',
    },
    {
        'trad': '錢', 'simp': '钱', 'pinyin': 'Qian', 'wade_giles': "Ch'ien",
        'cantonese': ['Chin', 'Chien', 'Tsin'], 'hokkien': ['Chee', 'Chien', 'Chian'],
        'teochew': ['Chi', 'Chian'], 'hakka': ['Chien', 'Chin'],
        'id_1966': ['Chandra'], 'ph_compounded': [],
        'notes': 'Chin in Cantonese collides with 陳/秦.',
    },
    {
        'trad': '孫', 'simp': '孙', 'pinyin': 'Sun', 'wade_giles': 'Sun',
        'cantonese': ['Suen', 'Sun', 'Soon'], 'hokkien': ['Soon', 'Sng', 'Sun', 'Suan'],
        'teochew': ['Sng', 'Soon'], 'hakka': ['Sun', 'Soon'],
        'id_1966': ['Sunarto', 'Sunjaya', 'Sng'], 'ph_compounded': ['Suntay', 'Sun'],
        'notes': 'Soon/Sng in Hokkien/Teochew; Suen in HK.',
    },
    {
        'trad': '馮', 'simp': '冯', 'pinyin': 'Feng', 'wade_giles': 'Feng',
        'cantonese': ['Fung', 'Fong'], 'hokkien': ['Pang', 'Phang', 'Hong', 'Bong'],
        'teochew': ['Pang', 'Phang'], 'hakka': ['Fung', 'Phung', 'Fong'],
        'id_1966': ['Pangestu', 'Fung'], 'ph_compounded': ['Fung'],
        'notes': 'Fung/Fong in Cantonese; Pang/Phang in Hokkien/Teochew.',
    },
    {
        'trad': '沈', 'simp': '沈', 'pinyin': 'Shen', 'wade_giles': 'Shen',
        'cantonese': ['Sum', 'Sham', 'Shum', 'Sim'], 'hokkien': ['Sim', 'Siam', 'Tjoem'],
        'teochew': ['Sim', 'Siam'], 'hakka': ['Shim', 'Sim', 'Sum'],
        'id_1966': ['Simanjuntak', 'Sim', 'Sumitro'], 'ph_compounded': ['Sim'],
        'notes': 'Sim in Hokkien/Teochew/SG/MY; Sum/Shum/Sham in Cantonese.',
    },
    {
        'trad': '韓', 'simp': '韩', 'pinyin': 'Han', 'wade_giles': 'Han',
        'cantonese': ['Hon', 'Han'], 'hokkien': ['Han', 'Hang', 'Huan'],
        'teochew': ['Hang', 'Han'], 'hakka': ['Hon', 'Han'],
        'id_1966': ['Handoko', 'Hanafi', 'Han'], 'ph_compounded': ['Han'],
        'notes': 'Hon in Cantonese & Hakka.',
    },
    {
        'trad': '蔣', 'simp': '蒋', 'pinyin': 'Jiang', 'wade_giles': 'Chiang',
        'cantonese': ['Cheung', 'Chong', 'Jeung'], 'hokkien': ['Chiang', 'Chiong', 'Chiu'],
        'teochew': ['Chiang', 'Chiong'], 'hakka': ['Chong', 'Chiang'],
        'id_1966': ['Chiang'], 'ph_compounded': ['Chiong'],
        'notes': 'Chiang Kai-shek (Wade-Giles); Cheung in Cantonese collides with 張.',
    },
    {
        'trad': '盧', 'simp': '卢', 'pinyin': 'Lu', 'wade_giles': 'Lu',
        'cantonese': ['Lo', 'Loo', 'Lou'], 'hokkien': ['Loo', 'Lo', 'Loh', 'Lou'],
        'teochew': ['Loo', 'Lo'], 'hakka': ['Loo', 'Lo', 'Lu'],
        'id_1966': ['Lukman', 'Luhur', 'Lo'], 'ph_compounded': ['Lu'],
        'notes': 'Loo/Lo in Cantonese & Hokkien collides with 羅/呂.',
    },
    {
        'trad': '呂', 'simp': '吕', 'pinyin': 'Lu / Lyu', 'wade_giles': 'Lü',
        'cantonese': ['Lui', 'Loi', 'Lou'], 'hokkien': ['Loo', 'Lu', 'Loh', 'Li', 'Lee'],
        'teochew': ['Lu', 'Loo'], 'hakka': ['Lui', 'Li'],
        'id_1966': ['Luhur', 'Lui'], 'ph_compounded': ['Lu', 'Luy'],
        'notes': 'Lui in Cantonese; Loo/Lu in Hokkien.',
    },
    {
        'trad': '施', 'simp': '施', 'pinyin': 'Shi', 'wade_giles': 'Shih',
        'cantonese': ['Sze', 'Si', 'See'], 'hokkien': ['Sy', 'See', 'Si', 'Sih'],
        'teochew': ['Si', 'See'], 'hakka': ['Si', 'Sze'],
        'id_1966': ['Siswanto', 'Sie'], 'ph_compounded': ['SyCip', 'Sy', 'Sychangco', 'See'],
        'notes': 'Sy/See is one of the largest Jinjiang/Fujian Hokkien clans in the Philippines (e.g. SyCip, Henry Sy).',
    },
    {
        'trad': '魏', 'simp': '魏', 'pinyin': 'Wei', 'wade_giles': 'Wei',
        'cantonese': ['Ngai', 'Wai', 'Ngoy'], 'hokkien': ['Gwee', 'Ngwee', 'Gui', 'Ngoei'],
        'teochew': ['Gwee', 'Gui'], 'hakka': ['Ngui', 'Ngai', 'Gui'],
        'id_1966': ['Wijaya', 'Gunawan', 'Ngoei'], 'ph_compounded': ['Gui'],
        'notes': 'Ngai in Cantonese; Gwee/Gui in Hokkien/Teochew; Ngui in Sabah/Borneo Hakka.',
    },
    {
        'trad': '曹', 'simp': '曹', 'pinyin': 'Cao', 'wade_giles': "Ts'ao",
        'cantonese': ['Cho', 'Tso', 'Chao', 'Tsao'], 'hokkien': ['Cho', 'Choa', 'Tjo'],
        'teochew': ['Cho', 'Chau'], 'hakka': ['Cho', 'Chau'],
        'id_1966': ['Tjo', 'Candra'], 'ph_compounded': ['Choa'],
        'notes': 'Cho/Tso in Cantonese & Taishanese.',
    },
    {
        'trad': '鍾', 'simp': '钟', 'pinyin': 'Zhong', 'wade_giles': 'Chung',
        'cantonese': ['Chung', 'Chong', 'Jung'], 'hokkien': ['Chiong', 'Cheng', 'Chung', 'Chong'],
        'teochew': ['Cheng', 'Chong'], 'hakka': ['Chong', 'Chung'],
        'id_1966': ['Chandra', 'Chung'], 'ph_compounded': ['Chong'],
        'notes': 'Very common Hakka surname (Chong/Chung); Chung in HK/Canton.',
    },
    {
        'trad': '徐', 'simp': '徐', 'pinyin': 'Xu', 'wade_giles': 'Hsü',
        'cantonese': ['Tsui', 'Chui', 'Chee'], 'hokkien': ['Choo', 'Chee', 'Chhu', 'Tjhie'],
        'teochew': ['Chhu', 'Choo'], 'hakka': ['Chui', 'Tsui', 'Chhi'],
        'id_1966': ['Tjhie', 'Surya'], 'ph_compounded': ['Chiu'],
        'notes': 'Tsui/Chui in Cantonese; Choo/Chee in SG/MY.',
    },
    {
        'trad': '邱', 'simp': '丘', 'pinyin': 'Qiu', 'wade_giles': "Ch'iu",
        'cantonese': ['Yau', 'Chau', 'Hiu'], 'hokkien': ['Khoo', 'Khu', 'Khew', 'Khoe'],
        'teochew': ['Khu', 'Khoo'], 'hakka': ['Hiu', 'Hew', 'Khew'],
        'id_1966': ['Khoe', 'Kusuma', 'Kho'], 'ph_compounded': ['Chiu', 'Kho'],
        'notes': 'Note Qing taboo replacement 丘 -> 邱! Khoo in Penang/SG Hokkien; Yau in Cantonese; Hew/Hiu in Hakka.',
    },
    {
        'trad': '江', 'simp': '江', 'pinyin': 'Jiang', 'wade_giles': 'Chiang',
        'cantonese': ['Kong', 'Kwong', 'Gong'], 'hokkien': ['Kang', 'Kong'],
        'teochew': ['Kang', 'Gang'], 'hakka': ['Kong', 'Kang'],
        'id_1966': ['Kang', 'Kangiras'], 'ph_compounded': ['Kang'],
        'notes': 'Kong in Cantonese/Hakka (collides with 鄺); Kang in Hokkien/Teochew.',
    },
    {
        'trad': '廖', 'simp': '廖', 'pinyin': 'Liao', 'wade_giles': 'Liao',
        'cantonese': ['Liu', 'Lew', 'Liew'], 'hokkien': ['Liow', 'Liau', 'Leow', 'Liao'],
        'teochew': ['Liau', 'Liao'], 'hakka': ['Liew', 'Liau', 'Liu'],
        'id_1966': ['Liauw', 'Liao'], 'ph_compounded': ['Liao'],
        'notes': 'Major Hakka & Taiwanese Zhangzhou surname (Liew/Liau/Liu).',
    },
    {
        'trad': '賴', 'simp': '赖', 'pinyin': 'Lai', 'wade_giles': 'Lai',
        'cantonese': ['Lai', 'Loi'], 'hokkien': ['Lua', 'Lai', 'Loa'],
        'teochew': ['Lua', 'Lai'], 'hakka': ['Lai', 'Loi'],
        'id_1966': ['Laimena', 'Lai'], 'ph_compounded': ['Lai'],
        'notes': 'Lai in Cantonese/Hakka/Taiwan; Lua/Loa in Hokkien/Teochew.',
    },
    {
        'trad': '莊', 'simp': '庄', 'pinyin': 'Zhuang', 'wade_giles': 'Chuang',
        'cantonese': ['Chong', 'Jong', 'Chuang'], 'hokkien': ['Chng', 'Chuang', 'Ching', 'Tjoang'],
        'teochew': ['Chng', 'Zeng'], 'hakka': ['Chong', 'Chong'],
        'id_1966': ['Tjoang', 'Chandra'], 'ph_compounded': ['Ching', 'Chuang'],
        'notes': 'Chng in SG/MY Hokkien; Chuang in Taiwan; Chong in Cantonese/Hakka (often shares lineage with 嚴 due to Han taboo).',
    },
    {
        'trad': '洪', 'simp': '洪', 'pinyin': 'Hong', 'wade_giles': 'Hung',
        'cantonese': ['Hung', 'Hong'], 'hokkien': ['Ang', 'Ong', 'Hong', 'Hung'],
        'teochew': ['Ang', 'Hung'], 'hakka': ['Fung', 'Hung', 'Fong'],
        'id_1966': ['Anggara', 'Angkasa', 'Ang'], 'ph_compounded': ['Ang', 'Angangco'],
        'notes': 'Ang in Hokkien/Philippines/SG/MY; Hung in Cantonese/Taiwan.',
    },
    {
        'trad': '蕭', 'simp': '萧', 'pinyin': 'Xiao', 'wade_giles': 'Hsiao',
        'cantonese': ['Siu', 'Shiu', 'Siow'], 'hokkien': ['Seow', 'Siau', 'Siaw', 'Siow'],
        'teochew': ['Siau', 'Seow'], 'hakka': ['Siau', 'Siow', 'Siu'],
        'id_1966': ['Siauw', 'Susilo', 'Siaw'], 'ph_compounded': ['Siao', 'Siao'],
        'notes': 'Siu in HK; Seow/Siow in SG/MY; Hsiao in Taiwan.',
    },
    {
        'trad': '丁', 'simp': '丁', 'pinyin': 'Ding', 'wade_giles': 'Ting',
        'cantonese': ['Ting', 'Ding'], 'hokkien': ['Ting', 'Teng', 'Ding'],
        'teochew': ['Teng', 'Ting'], 'hakka': ['Ten', 'Ting'],
        'id_1966': ['Tenggara', 'Ting'], 'ph_compounded': ['Ting'],
        'notes': 'Ting/Ding; watch Quanzhou/Chendai Hui-descent Ting clans in Taiwan/Philippines.',
    },
    {
        'trad': '姚', 'simp': '姚', 'pinyin': 'Yao', 'wade_giles': 'Yao',
        'cantonese': ['Yiu', 'Yau', 'Yeow'], 'hokkien': ['Yeo', 'Io', 'Yau', 'Yao'],
        'teochew': ['Io', 'Yeo'], 'hakka': ['Yau', 'Yao'],
        'id_1966': ['Yauw', 'Yuwono'], 'ph_compounded': ['Yao'],
        'notes': 'Yiu in HK; Yeo in SG/MY (collides with 楊).',
    },
    {
        'trad': '戴', 'simp': '戴', 'pinyin': 'Dai', 'wade_giles': 'Tai',
        'cantonese': ['Tai', 'Dai'], 'hokkien': ['Tay', 'Tai', 'Te'],
        'teochew': ['Te', 'Tai'], 'hakka': ['Tai', 'Thai'],
        'id_1966': ['Tai', 'Tirtayasa'], 'ph_compounded': ['Tee', 'Tay'],
        'notes': 'Tai in Cantonese/Hakka/Taiwan; Tay in Hokkien (collides with 鄭).',
    },
    {
        'trad': '宋', 'simp': '宋', 'pinyin': 'Song', 'wade_giles': 'Sung',
        'cantonese': ['Sung', 'Song'], 'hokkien': ['Song', 'Sng', 'Sung'],
        'teochew': ['Song', 'Sng'], 'hakka': ['Sung', 'Song'],
        'id_1966': ['Song', 'Sungkowo'], 'ph_compounded': ['Songco', 'Sung'],
        'notes': 'Sung in Cantonese/Taiwan; Song in Hokkien.',
    },
    {
        'trad': '杜', 'simp': '杜', 'pinyin': 'Du', 'wade_giles': 'Tu',
        'cantonese': ['To', 'Do', 'Tou'], 'hokkien': ['Toh', 'To', 'Tu', 'Tho'],
        'teochew': ['To', 'Tou'], 'hakka': ['Thu', 'Tu', 'To'],
        'id_1966': ['Toh', 'Toto'], 'ph_compounded': ['Tuason', 'To'],
        'notes': 'To in Cantonese; Toh in Hokkien.',
    },
    {
        'trad': '董', 'simp': '董', 'pinyin': 'Dong', 'wade_giles': 'Tung',
        'cantonese': ['Tung', 'Dung'], 'hokkien': ['Tang', 'Tung', 'Tong'],
        'teochew': ['Tang', 'Tong'], 'hakka': ['Tung', 'Tong'],
        'id_1966': ['Tung', 'Tong'], 'ph_compounded': ['Tung', 'Tang'],
        'notes': 'Tung in Cantonese/Taiwan; Tang in Hokkien.',
    },
    {
        'trad': '程', 'simp': '程', 'pinyin': 'Cheng', 'wade_giles': "Ch'eng",
        'cantonese': ['Ching', 'Cheng'], 'hokkien': ['Thia', 'Tia', 'Cheng', 'Teng'],
        'teochew': ['Thia', 'Tia'], 'hakka': ['Chin', 'Chhin'],
        'id_1966': ['Thia', 'Candra'], 'ph_compounded': ['Cheng'],
        'notes': 'Ching/Cheng in Cantonese; Thia/Tia in Hokkien.',
    },
    {
        'trad': '陸', 'simp': '陆', 'pinyin': 'Lu', 'wade_giles': 'Lu',
        'cantonese': ['Luk', 'Look', 'Lok'], 'hokkien': ['Loke', 'Lek', 'Lok', 'Liok'],
        'teochew': ['Lek', 'Lok'], 'hakka': ['Liuk', 'Luk'],
        'id_1966': ['Lukman', 'Lukas'], 'ph_compounded': ['Lukban', 'Lok'],
        'notes': 'Luk/Look in Cantonese/US Exclusion files; Loke in Hokkien/MY.',
    },
    {
        'trad': '傅', 'simp': '傅', 'pinyin': 'Fu', 'wade_giles': 'Fu',
        'cantonese': ['Fu', 'Foo'], 'hokkien': ['Poh', 'Po', 'Foo', 'Poo'],
        'teochew': ['Poh', 'Po'], 'hakka': ['Fu', 'Foo'],
        'id_1966': ['Poh', 'Purnomo'], 'ph_compounded': ['Po', 'Poh'],
        'notes': 'Fu/Foo in Cantonese/Hakka; Poh in Hokkien.',
    },
    {
        'trad': '伍', 'simp': '伍', 'pinyin': 'Wu', 'wade_giles': 'Wu',
        'cantonese': ['Ng', 'Eng', 'Ung', 'Woo'], 'hokkien': ['Ng', 'Goh', 'Go'],
        'teochew': ['Ng', 'Gou'], 'hakka': ['Ng', 'Wu'],
        'id_1966': ['Ng', 'Gunawan'], 'ph_compounded': ['Go', 'Ng'],
        'notes': 'Very large Taishan/Siyi clan (Ng/Eng in US/Canada); collides with 吳 and 黃 under Ng!',
    },
    {
        'trad': '關', 'simp': '关', 'pinyin': 'Guan', 'wade_giles': 'Kuan',
        'cantonese': ['Kwan', 'Quon', 'Quan', 'Kwon'], 'hokkien': ['Kuan', 'Kwan', 'Koan'],
        'teochew': ['Kuan', 'Kuang'], 'hakka': ['Kwan', 'Kuan'],
        'id_1966': ['Kwan', 'Kurnia'], 'ph_compounded': ['Guan', 'Quan'],
        'notes': 'Major Kaiping/Enping/Taishan Siyi surname (Kwan/Quon/Quan in US/Canada).',
    },
    {
        'trad': '司徒', 'simp': '司徒', 'pinyin': 'Situ', 'wade_giles': "Ssu-t'u",
        'cantonese': ['Szeto', 'Seto', 'Soo Hoo', 'Soohoo'], 'hokkien': ['Su-to', 'Sito'],
        'teochew': ['Su-tou'], 'hakka': ['Su-thu', 'Szeto'],
        'id_1966': ['Seto'], 'ph_compounded': [],
        'notes': 'Famous Kaiping/Chikan compound surname: Szeto/Seto (Cantonese) and Soo Hoo / Soohoo (Taishanese in US)!',
    },
    {
        'trad': '歐陽', 'simp': '欧阳', 'pinyin': 'Ouyang', 'wade_giles': 'Ou-yang',
        'cantonese': ['Au-Yeung', 'Auyeung', 'Owyoung', 'Owyang'], 'hokkien': ['Au-iong', 'Auyong'],
        'teochew': ['Au-ie'], 'hakka': ['Eu-yong', 'Auyeung'],
        'id_1966': ['Ouyang'], 'ph_compounded': [],
        'notes': 'Compound surname: Au-Yeung in HK; Owyoung/Owyang in US Cantonese records.',
    },
    {
        'trad': '鄺', 'simp': '邝', 'pinyin': 'Kuang', 'wade_giles': "K'uang",
        'cantonese': ['Kwong', 'Fong', 'Quong', 'Kwang'], 'hokkien': ['Kong', 'Kuang'],
        'teochew': ['Kuang'], 'hakka': ['Kwong', 'Kong'],
        'id_1966': ['Kwong'], 'ph_compounded': [],
        'notes': 'Major Taishan/Siyi surname: Taishanese Fong/Kwong/Quong (Fong collides with 方!).',
    },
    {
        'trad': '梅', 'simp': '梅', 'pinyin': 'Mei', 'wade_giles': 'Mei',
        'cantonese': ['Mui', 'Moy', 'Moy'], 'hokkien': ['Mui', 'Bui', 'Boey'],
        'teochew': ['Bue', 'Mui'], 'hakka': ['Moi', 'Mui'],
        'id_1966': ['Mui', 'Budi'], 'ph_compounded': ['Moy'],
        'notes': 'Duanfen/Taishan Siyi surname: Moy (Taishanese, iconic in Chicago/US) & Mui (Cantonese).',
    },
    {
        'trad': '溫', 'simp': '温', 'pinyin': 'Wen', 'wade_giles': 'Wen',
        'cantonese': ['Wan', 'Wan', 'Wen'], 'hokkien': ['Oon', 'Un', 'Wen', 'Boon'],
        'teochew': ['Ung', 'Un'], 'hakka': ['Vun', 'Bun', 'Wen'],
        'id_1966': ['Winata', 'Wen'], 'ph_compounded': [],
        'notes': 'Wan in HK; Vun/Bun in Sabah/Borneo Hakka; Oon in Penang Hokkien.',
    },
    {
        'trad': '麥', 'simp': '麦', 'pinyin': 'Mai', 'wade_giles': 'Mai',
        'cantonese': ['Mak', 'Mark', 'Mack', 'Mok'], 'hokkien': ['Beh', 'Meh', 'Mai'],
        'teochew': ['Meh'], 'hakka': ['Mak', 'Mat'],
        'id_1966': ['Makmur'], 'ph_compounded': ['Mak'],
        'notes': 'Mak/Mark/Mack in Cantonese/Taishanese US records.',
    },
    {
        'trad': '顏', 'simp': '颜', 'pinyin': 'Yan', 'wade_giles': 'Yen',
        'cantonese': ['Ngan', 'Gan', 'Yan'], 'hokkien': ['Gan', 'Goh', 'Ngan', 'Ngian'],
        'teochew': ['Ngan', 'Gan'], 'hakka': ['Ngan', 'Ngian'],
        'id_1966': ['Gan', 'Gunawan'], 'ph_compounded': ['Gan', 'Gancayco'],
        'notes': 'Gan in Hokkien/Singapore/Philippines (collides with 顏 vs 吳 Go); Ngan in Cantonese.',
    },
    {
        'trad': '康', 'simp': '康', 'pinyin': 'Kang', 'wade_giles': "K'ang",
        'cantonese': ['Hong', 'Kong'], 'hokkien': ['Khng', 'Kang', 'Kong'],
        'teochew': ['Kng', 'Kang'], 'hakka': ['Khong', 'Hong'],
        'id_1966': ['Kang', 'Kurnia'], 'ph_compounded': ['Kang'],
        'notes': 'Khng in SG/MY Hokkien; Hong in Cantonese.',
    },
]

FILIPINO_COMPOUNDED_SURNAMES: dict[str, dict] = {
    'cojuangco': {'root_hanzi': '許', 'hokkien_clan': 'Co (Kho)', 'decomposition': 'Co (許) + Huan (寰) + -co (哥, elder brother)', 'origin': 'Hongjian / Zhangzhou / Quanzhou, Fujian -> Tarlac/Manila, Philippines'},
    'tanjuatco': {'root_hanzi': '陳', 'hokkien_clan': 'Tan', 'decomposition': 'Tan (陳) + Juat + -co (哥)', 'origin': 'Fujian -> Rizal/Manila, Philippines'},
    'gokongwei': {'root_hanzi': '吳', 'hokkien_clan': 'Go', 'decomposition': 'Go (吳) + Kong-wei (full given name)', 'origin': 'Fujian -> Cebu/Manila, Philippines'},
    'sycip': {'root_hanzi': '施', 'hokkien_clan': 'Sy', 'decomposition': 'Sy (施) + Cip (given name)', 'origin': 'Jinjiang/Quanzhou, Fujian -> Manila, Philippines'},
    'yuico': {'root_hanzi': '楊 / 余', 'hokkien_clan': 'Yu', 'decomposition': 'Yu (楊 or 余) + i + -co (哥)', 'origin': 'Fujian -> Philippines'},
    'ongpin': {'root_hanzi': '王', 'hokkien_clan': 'Ong', 'decomposition': 'Ong (王) + Pin (彬)', 'origin': 'Jinjiang, Fujian -> Binondo, Manila (Roman Ongpin)'},
    'teehankee': {'root_hanzi': '鄭', 'hokkien_clan': 'Tee', 'decomposition': 'Tee (鄭) + Han-kee (漢琪)', 'origin': 'Fujian -> Manila, Philippines'},
    'yuchengco': {'root_hanzi': '楊', 'hokkien_clan': 'Yu', 'decomposition': 'Yu (楊) + Cheng + -co (哥)', 'origin': 'Nanan/Quanzhou, Fujian -> Manila, Philippines'},
    'pempengco': {'root_hanzi': '潘 / 彭', 'hokkien_clan': 'Pen / Peng', 'decomposition': 'Hokkien given name + -co (哥)', 'origin': 'Fujian -> Laguna/Manila, Philippines'},
    'lichauco': {'root_hanzi': '李', 'hokkien_clan': 'Li', 'decomposition': 'Li (李) + Chau + -co (哥)', 'origin': 'Fujian -> Manila, Philippines'},
    'yangco': {'root_hanzi': '楊', 'hokkien_clan': 'Yang', 'decomposition': 'Yang (楊) + -co (哥)', 'origin': 'Fujian -> Cavite/Manila, Philippines'},
    'tanco': {'root_hanzi': '陳', 'hokkien_clan': 'Tan', 'decomposition': 'Tan (陳) + -co (哥)', 'origin': 'Fujian -> Philippines'},
    'limjap': {'root_hanzi': '林', 'hokkien_clan': 'Lim', 'decomposition': 'Lim (林) + Jap', 'origin': 'Fujian -> Binondo, Manila'},
    'uytengsu': {'root_hanzi': '黃', 'hokkien_clan': 'Uy', 'decomposition': 'Uy (黃) + Teng-su', 'origin': 'Fujian -> Cebu, Philippines'},
    'suntay': {'root_hanzi': '孫', 'hokkien_clan': 'Sun', 'decomposition': 'Sun (孫) + Tay', 'origin': 'Fujian -> Bulacan/Manila, Philippines'},
    'gancayco': {'root_hanzi': '顏', 'hokkien_clan': 'Gan', 'decomposition': 'Gan (顏) + Cay + -co (哥)', 'origin': 'Fujian -> Bataan/Manila, Philippines'},
    'ongsiako': {'root_hanzi': '王', 'hokkien_clan': 'Ong', 'decomposition': 'Ong (王) + Sia + -ko (哥)', 'origin': 'Fujian -> Manila, Philippines'},
    'songco': {'root_hanzi': '宋', 'hokkien_clan': 'Song', 'decomposition': 'Song (宋) + -co (哥)', 'origin': 'Fujian -> Pampanga, Philippines'},
    'tengco': {'root_hanzi': '鄧', 'hokkien_clan': 'Teng', 'decomposition': 'Teng (鄧) + -co (哥)', 'origin': 'Fujian -> Bulacan/Manila, Philippines'},
}

INDONESIAN_1966_EXACT: dict[str, list[dict]] = {
    'salim': [{'hanzi': '林', 'hokkien': 'Lim/Liem', 'note': 'Most famous Suharto-era 127/U/Kep/12/1966 shift for 林 (Liem Sioe Liong -> Sudono Salim).'}],
    'halim': [{'hanzi': '林', 'hokkien': 'Lim/Liem', 'note': 'Common 1966 Indonesian assimilation for 林 (also occasionally chosen by 黃/陳).'}],
    'sudono': [{'hanzi': '林', 'hokkien': 'Liem', 'note': 'Indonesian given/family assimilation associated with Liem (林) families (e.g., Sudono Salim).'}],
    'widjaja': [{'hanzi': '黃', 'hokkien': 'Oei/Ng', 'note': 'Primary 1966 Cabinet Decree 127/U/Kep/12/1966 shift for 黃 (Oei Ek Tjhong -> Eka Tjipta Widjaja); also used by 魏/吳.'}],
    'wijaya': [{'hanzi': '黃', 'hokkien': 'Oei/Ng', 'note': 'Modern EYD spelling of Widjaja (chiefly 黃, also adopted by 吳/魏).'}],
    'wibowo': [{'hanzi': '黃', 'hokkien': 'Oei/Ng', 'note': 'Frequent 1966 assimilation for 黃 (Oei).'}],
    'tanuwijaya': [{'hanzi': '陳', 'hokkien': 'Tan', 'note': 'Classic 1966 Indonesian shift preserving Tan- (陳) + -wijaya.'}],
    'tanjung': [{'hanzi': '陳', 'hokkien': 'Tan', 'note': '1966 Indonesian shift preserving Tan- (陳).'}],
    'tanoto': [{'hanzi': '陳', 'hokkien': 'Tan', 'note': '1966 Indonesian shift preserving Tan- (陳).'}],
    'santoso': [{'hanzi': '陳', 'hokkien': 'Tan', 'note': 'Common 1966 Javanese-style shift adopted by 陳 (Tan) and several other clans; check Akte Kelahiran.'}],
    'gunawan': [{'hanzi': '吳', 'hokkien': 'Go/Goh', 'note': 'Classic 1966 shift matching initial G- of Go (吳); also occasionally 郭/顏.'}],
    'gozali': [{'hanzi': '吳', 'hokkien': 'Go', 'note': '1966 shift preserving Go- (吳).'}],
    'tjahjadi': [{'hanzi': '蔡', 'hokkien': 'Tjoa', 'note': 'Phonetic 1966 shift from Tjoa (蔡) or Tjia (謝) / Tjan (曾).'}],
    'riady': [{'hanzi': '李', 'hokkien': 'Lie', 'note': '1966 shift from Lie (李; e.g., Lie Mo Tie -> Mochtar Riady).'}],
    'kosasih': [{'hanzi': '許 / 高', 'hokkien': 'Kho / Ko', 'note': '1966 shift preserving Ko-/Kho- (許 or 高).'}],
    'kusuma': [{'hanzi': '郭 / 邱', 'hokkien': 'Kwik / Khoe', 'note': '1966 shift preserving K- (郭/邱/許).'}],
    'tedja': [{'hanzi': '鄭', 'hokkien': 'The', 'note': '1966 shift preserving Te-/The (鄭).'}],
    'susanto': [{'hanzi': '張', 'hokkien': 'Thio/Tio', 'note': 'Popular 1966 assimilation for 張 (and several other clans); verify Akte Kelahiran.'}],
    'hartono': [{'hanzi': '黃 / 何', 'hokkien': 'Oei / Ho', 'note': 'Common 1966 Javanese-style surname (e.g., Oei Hwie Tjhong -> Budi Hartono).'}],
    'pangestu': [{'hanzi': '馮 / 方', 'hokkien': 'Phang / Pang', 'note': '1966 shift preserving Pang- (馮/方/彭).'}],
    'anggara': [{'hanzi': '洪', 'hokkien': 'Ang', 'note': '1966 shift preserving Ang- (洪).'}],
}


def cmd_dialect_romanize(args: argparse.Namespace) -> dict:
    """Reverse-engineer Chinese surname romanizations + Filipino -co + Indonesian 1966 shifts."""
    raw_input = args.surname.strip()
    norm = re.sub(r"[^a-z0-9\u4e00-\u9fff-]", '', raw_input.lower())
    norm_compact = norm.replace('-', '')

    matches = []
    for row in SURNAME_DB:
        tokens = set()
        tokens.add(row['trad'])
        tokens.add(row['simp'])
        for field in ('pinyin', 'wade_giles'):
            for part in re.split(r'[/,\s]+', row[field]):
                clean = re.sub(r"[^a-z0-9]", '', part.lower())
                if clean:
                    tokens.add(clean)
        for field in ('cantonese', 'hokkien', 'teochew', 'hakka', 'id_1966', 'ph_compounded'):
            for val in row[field]:
                clean = re.sub(r"[^a-z0-9]", '', val.lower())
                if clean:
                    tokens.add(clean)
        if raw_input in (row['trad'], row['simp']) or norm in tokens or norm_compact in tokens:
            matches.append(row)

    filipino_info = FILIPINO_COMPOUNDED_SURNAMES.get(norm_compact)
    if not filipino_info and norm_compact.endswith(('co', 'ko')) and len(norm_compact) >= 5:
        # Heuristic check for uncatalogued Filipino-Chinese -co/-ko compounded surname
        for prefix, clan_hanzi in (
            ('tan', '陳'), ('co', '許'), ('kho', '許'), ('go', '吳'), ('lim', '林'),
            ('uy', '黃'), ('ong', '王'), ('sy', '施'), ('chua', '蔡'), ('chiong', '張/蔣'),
            ('tee', '鄭'), ('yu', '楊/余'), ('li', '李'), ('song', '宋'), ('teng', '鄧'),
        ):
            if norm_compact.startswith(prefix):
                filipino_info = {
                    'root_hanzi': clan_hanzi,
                    'hokkien_clan': prefix.title(),
                    'decomposition': f'Pattern match: Hokkien clan prefix "{prefix}" + ancestral given name + "-co/-ko" (哥, elder brother)',
                    'origin': 'Likely Filipino-Chinese Hokkien compounded surname (verify in Spanish/Philippine parish or Binondo records)',
                    'heuristic_flag': True,
                }
                break

    indonesian_hits = INDONESIAN_1966_EXACT.get(norm_compact, [])
    # Check if any SURNAME_DB row matched via id_1966
    if not indonesian_hits:
        for m in matches:
            if any(re.sub(r'[^a-z0-9]', '', x.lower()) == norm_compact for x in m['id_1966']):
                indonesian_hits.append({
                    'hanzi': m['trad'],
                    'hokkien': '/'.join(m['hokkien'][:2]),
                    'note': f'Matches Indonesian 1966 Cabinet Decree 127/U/Kep/12/1966 shift list for {m["trad"]}.',
                })

    all_query_variants: list[str] = []
    seen: set[str] = set()
    for m in matches:
        for v in (
            [m['trad'], m['simp'], m['pinyin']]
            + m['cantonese']
            + m['hokkien']
            + m['teochew']
            + m['hakka']
        ):
            if v not in seen:
                seen.add(v)
                all_query_variants.append(v)

    collision_warning = None
    if len(matches) > 1:
        hanzi_list = [f"{m['trad']} ({m['pinyin']})" for m in matches]
        collision_warning = (
            f'DIALECT COLLISION ALERT: "{raw_input}" maps to {len(matches)} distinct Hanzi surnames: '
            + ', '.join(hanzi_list)
            + '. Confirm the exact Chinese character from a gravestone, qiaopi, NARA Exclusion file, or family tablet before jumping to a Jiapu!'
        )

    return {
        'input_surname': raw_input,
        'status': 'MATCHED' if (matches or filipino_info or indonesian_hits) else 'NO_EXACT_DB_MATCH',
        'matched_hanzi_count': len(matches),
        'collision_warning': collision_warning,
        'matched_surnames': matches,
        'filipino_compounded_flag': filipino_info,
        'indonesian_1966_decree_flag': {
            'decree': 'Indonesian Cabinet Presidium Decision 127/U/Kep/12/1966 (27 Dec 1966)',
            'hits': indonesian_hits,
            'warning': (
                'Assimilated Indonesian surnames (e.g., Salim, Halim, Widjaja, Santoso, Gunawan) were often '
                'chosen by multiple unrelated clans. Corroborate with Akte Kelahiran (birth record), Dutch-era '
                'Staatsblad spelling, or family cemetery tablets.'
            ),
        } if indonesian_hits else None,
        'combined_search_variants': all_query_variants,
        'siyi_village_romanization_tips': {
            'Taishan (台山)': 'Toishan / Toyshan / Hoisan / Sunning (新寧, pre-1914 name)',
            'Kaiping (開平)': 'Hoiping / Hoyping',
            'Enping (恩平)': 'Yanping / Yenping',
            'Xinhui (新會)': 'Sunwui / Sanwui',
            'Zhongshan (中山)': 'Chungshan / Heungshan (香山, pre-1925 name)',
            'Quanzhou / Zhangzhou (泉州/漳州)': 'Chinchew / Changchew / Amoy (廈門)',
            'Chaozhou (潮州)': 'Teochew / Chiuchow / Swatow (汕頭)',
            'Meizhou (梅州)': 'Moiyen / Kaying (嘉應)',
        },
    }


# ---------------------------------------------------------------------------
# 6. Deterministic: chinese-era-convert (Qing, ROC Minguo, 60-Year Ganzhi)
# ---------------------------------------------------------------------------

QING_REIGNS: dict[str, dict] = {
    'shunzhi': {'hanzi': '順治', 'label': 'Shunzhi (順治)', 'start': 1644, 'end': 1661},
    'kangxi': {'hanzi': '康熙', 'label': 'Kangxi (康熙)', 'start': 1662, 'end': 1722},
    'yongzheng': {'hanzi': '雍正', 'label': 'Yongzheng (雍正)', 'start': 1723, 'end': 1735},
    'qianlong': {'hanzi': '乾隆', 'label': 'Qianlong (乾隆)', 'start': 1736, 'end': 1795},
    'jiaqing': {'hanzi': '嘉慶', 'label': 'Jiaqing (嘉慶)', 'start': 1796, 'end': 1820},
    'daoguang': {'hanzi': '道光', 'label': 'Daoguang (道光)', 'start': 1821, 'end': 1850},
    'xianfeng': {'hanzi': '咸豐', 'label': 'Xianfeng (咸豐)', 'start': 1851, 'end': 1861},
    'tongzhi': {'hanzi': '同治', 'label': 'Tongzhi (同治)', 'start': 1862, 'end': 1874},
    'guangxu': {'hanzi': '光緒', 'label': 'Guangxu (光緒)', 'start': 1875, 'end': 1908},
    'xuantong': {'hanzi': '宣統', 'label': 'Xuantong (宣統)', 'start': 1909, 'end': 1911},
}

HEAVENLY_STEMS = [
    ('甲', 'Jia'), ('乙', 'Yi'), ('丙', 'Bing'), ('丁', 'Ding'), ('戊', 'Wu'),
    ('己', 'Ji'), ('庚', 'Geng'), ('辛', 'Xin'), ('壬', 'Ren'), ('癸', 'Gui'),
]
EARTHLY_BRANCHES = [
    ('子', 'Zi', 'Rat'), ('丑', 'Chou', 'Ox'), ('寅', 'Yin', 'Tiger'),
    ('卯', 'Mao', 'Rabbit'), ('辰', 'Chen', 'Dragon'), ('巳', 'Si', 'Snake'),
    ('午', 'Wu', 'Horse'), ('未', 'Wei', 'Goat'), ('申', 'Shen', 'Monkey'),
    ('酉', 'You', 'Rooster'), ('戌', 'Xu', 'Dog'), ('亥', 'Hai', 'Pig'),
]


def _ganzhi_for_gregorian(gyear: int) -> dict:
    offset = (gyear - 4) % 60
    s_hanzi, s_py = HEAVENLY_STEMS[offset % 10]
    b_hanzi, b_py, zodiac = EARTHLY_BRANCHES[offset % 12]
    return {
        'cycle_index_1_to_60': offset + 1,
        'ganzhi_hanzi': f'{s_hanzi}{b_hanzi}',
        'ganzhi_pinyin': f'{s_py}{b_py.lower()}',
        'zodiac_animal': zodiac,
    }


def _reign_matches_for_gregorian(gyear: int) -> list[dict]:
    matches = []
    for key, spec in QING_REIGNS.items():
        if spec['start'] <= gyear <= spec['end']:
            ry = gyear - spec['start'] + 1
            matches.append({
                'era': key,
                'label': f"{spec['label']} Year {ry}",
                'reign_year': ry,
                'span': f"{spec['start']}-{spec['end']}",
            })
    if gyear >= 1912:
        my = gyear - 1911
        matches.append({
            'era': 'minguo',
            'label': f'Minguo (民國) Year {my}',
            'minguo_year': my,
            'formula': 'Gregorian - 1911',
        })
    elif gyear < 1912:
        matches.append({
            'era': 'minguo_qian',
            'label': f'Min-Qian (民前, Before ROC) Year {1912 - gyear}',
            'formula': '1912 - Gregorian',
        })
    return matches


def cmd_chinese_era_convert(args: argparse.Namespace) -> dict:
    """Convert Qing reign years, ROC Minguo, 60-year Ganzhi cycle, and Gregorian years."""
    era = args.era.strip().lower()
    year = args.year

    lunar_warning = (
        'LUNAR CALENDAR BOUNDARY WARNING: Traditional Chinese gravestones, Jiapu entries, and Qing/early '
        'Republican dates follow the Chinese lunisolar calendar (New Year falls Jan 21 - Feb 20 Gregorian). '
        'Events in Lunar Months 11-12 frequently fall in January or February of the NEXT Gregorian year!'
    )

    if era == 'gregorian':
        return {
            'input_era': 'Gregorian (C.E.)',
            'gregorian_year': year,
            'ganzhi': _ganzhi_for_gregorian(year),
            'matching_chinese_eras': _reign_matches_for_gregorian(year),
            'lunar_boundary_warning': lunar_warning,
        }

    if era == 'minguo':
        if year == 0:
            raise ValueError('Minguo year cannot be 0 (use 1 for 1912, or negative/pre-1912 via gregorian).')
        gyear = (1911 + year) if year > 0 else (1912 + year)
        return {
            'input_era': 'ROC Minguo (中華民國 / 民國)',
            'minguo_year': year,
            'gregorian_year': gyear,
            'formula': 'Minguo + 1911 = Gregorian' if year > 0 else 'Min-Qian: 1912 - |year|',
            'ganzhi': _ganzhi_for_gregorian(gyear),
            'taiwan_hukou_note': (
                'Still the official civil year in Taiwan household registers (Hukou), ID cards, and post-1945 '
                'vital certificates. For 1905-1945 Japanese-era Taiwan Hukou, records use Meiji (1868+), '
                'Taisho (1912+), and Showa (1926+)!'
            ),
            'lunar_boundary_warning': lunar_warning,
        }

    if era == 'ganzhi':
        if 1 <= year <= 60:
            idx = year - 1
            gz = _ganzhi_for_gregorian(4 + idx)
            # List matching Gregorian years between 1644 and 2043
            matching_years = []
            for gy in range(1644, 2044):
                if (gy - 4) % 60 == idx:
                    matching_years.append({
                        'gregorian_year': gy,
                        'eras': [m['label'] for m in _reign_matches_for_gregorian(gy)],
                    })
            return {
                'input_era': '60-Year Sexagenary Cycle (Ganzhi 干支)',
                'cycle_index_1_to_60': year,
                'ganzhi': gz,
                'matching_gregorian_years_1644_2043': matching_years,
                'lunar_boundary_warning': lunar_warning,
            }
        # Otherwise treat year as a Gregorian year to compute its Ganzhi
        return {
            'input_era': '60-Year Sexagenary Cycle (Ganzhi 干支) from Gregorian Year',
            'gregorian_year': year,
            'ganzhi': _ganzhi_for_gregorian(year),
            'matching_chinese_eras': _reign_matches_for_gregorian(year),
            'lunar_boundary_warning': lunar_warning,
        }

    if era in QING_REIGNS:
        spec = QING_REIGNS[era]
        if year < 1:
            raise ValueError(f'Reign year for {era} must be >= 1')
        gyear = spec['start'] + year - 1
        out: dict[str, object] = {
            'input_era': spec['label'],
            'reign_year': year,
            'gregorian_year': gyear,
            'reign_span': f"{spec['start']}-{spec['end']}",
            'ganzhi': _ganzhi_for_gregorian(gyear),
            'lunar_boundary_warning': lunar_warning,
        }
        if gyear > spec['end']:
            max_ry = spec['end'] - spec['start'] + 1
            out['reign_range_warning'] = (
                f"{spec['label']} formally ended in {spec['end']} (Year {max_ry}). "
                'Check if a private gravestone/jiapu continued an abdicated reign (e.g., Qianlong 61-64 '
                'or Xuantong 4+ in loyalist/overseas memorials) or if a digit was misread!'
            )
        return out

    raise ValueError(
        f'Unsupported --era "{args.era}". Choose from: '
        + ', '.join(list(QING_REIGNS.keys()) + ['minguo', 'ganzhi', 'gregorian'])
    )


# ---------------------------------------------------------------------------
# 7. Deterministic: route-chinese-lineage (6 Playbook Corridors)
# ---------------------------------------------------------------------------

CHINESE_CORRIDORS: dict[str, dict] = {
    'siyi-cantonese-us-canada': {
        'title': 'Siyi (Taishan/Kaiping/Enping/Xinhui) & Cantonese Diaspora — US & Canada',
        'primary_origin_counties': [
            'Taishan / Toishan (台山, pre-1914 Sunning 新寧)',
            'Kaiping / Hoiping (開平)',
            'Enping / Yanping (恩平)',
            'Xinhui / Sunwui (新會)',
            'Zhongshan / Heungshan (中山/香山)',
            'Panyu (番禺), Nanhai (南海), Shunde (順德), Dongguan (東莞)',
        ],
        'ordered_research_steps': [
            '1. Run nara-chinese-exclusion (RG 85) under ALL dialect surname variants + Paper Surname to pull Angel Island / Seattle / Boston / NY interrogation transcripts & family village diagrams.',
            '2. Request the immigrant USCIS A-File / 1956-1965 Chinese Confession Program file (FOIA/Genealogy) to bridge any "Paper Son" alias to the true clan surname and true village.',
            '3. Inspect overseas Chinese cemetery headstones (often carved with exact county 縣 + township 鎮/鄉 + village 村 characters!), Chinese Consolidated Benevolent Association (Six Companies / Huiguan) ledgers, and family remittance letters (Qiaopi 僑批).',
            '4. In Canada, check LAC Register of Chinese Immigration / Chinese Head Tax (1885-1923, C.I. 5 / C.I. 45) and C.I. 9 / C.I. 28 return certificates, plus 1901/1911/1931 censuses.',
            '5. Once exact Hanzi for village + clan surname are proven, bridge to FamilySearch digitized Jiapu/Zupu and Shanghai Library.',
        ],
        'archives': [
            {'name': 'NARA Catalog RG 85 Chinese Exclusion Act Case Files (1882-1943)', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED_LIVE_HTTP_200 (via nara-chinese-exclusion)'},
            {'name': 'USCIS Genealogy Program / FOIA A-Files & 1956-1965 Confession Files', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
            {'name': 'Library and Archives Canada (LAC) Chinese Head Tax / Immigration Registers (1885-1949)', 'url': 'https://www.bac-lac.gc.ca/', 'status': 'DOCUMENTED (Cloudflare/Security Check blocks CLI)'},
            {'name': 'National Archives of Australia (NAA) Chinese CEDT Certificates (1901-1958)', 'url': 'https://recordsearch.naa.gov.au/', 'status': 'DOCUMENTED (Cloudflare blocks CLI)'},
            {'name': 'Qiaopi (Overseas Remittance Letters) & Six Companies / Huiguan Ledgers', 'url': 'https://en.wikipedia.org/wiki/Qiaopi', 'status': 'DOCUMENTED (UNESCO Memory of the World; Guangdong/Fujian provincial archives)'},
        ],
        'firewalls': [
            'Paper Son Trap: Pre-1965 US census surnames and ship-manifest names may reflect purchased slots, not biological ancestry.',
            'Taishanese Romanization Trap: Chin (陳), Yee (余), Hom/Tom (譚), Der (謝), Eng/Ng (吳/伍), Moy (梅), Soo Hoo (司徒) look unrecognizable in Mandarin Pinyin!',
        ],
    },
    'hokkien-teochew-nanyang': {
        'title': 'Hokkien & Teochew Nanyang (Singapore, Malaysia, Indonesia, Philippines, Thailand)',
        'primary_origin_counties': [
            'Quanzhou (泉州: Jinjiang 晉江, Nanan 南安, Hui-an 惠安, Anxi 安溪, Tong-an 同安)',
            'Zhangzhou (漳州: Longxi 龍溪, Haicheng 海澄, Zhao-an 詔安)',
            'Chaozhou / Teochew (潮州: Chao-an 潮安, Chenghai 澄海, Chaoyang 潮陽, Jieyang 揭陽, Puning 普寧, Raoping 饒平)',
        ],
        'ordered_research_steps': [
            '1. Run dialect-romanize to reverse Hokkien/Teochew/Malay/Dutch/Spanish spellings (Tan, Lim, Ong, Koh, Tay, Chua, Ng, Yeo, Ang, Goh, Khoo, Phua, Oei, Tjoa, Cojuangco, Salim).',
            '2. Search major Nanyang Chinese cemeteries & registers: Bukit Brown (Singapore), Kwong Wai Siu Peck San Theng, Teochew Wat Don (Bangkok), Binondo / Chinese Cemetery (Manila), and Petamburan/Cikadut (Indonesia) for carved Zuji village characters.',
            '3. Approach Singapore/Malaysia/Philippines dialect & surname Huiguan (Kongsi / Clan Associations — e.g., Hokkien Huay Kuan, Ngee Ann Kongsi, Lim See Tai Chong Soo) which hold ancestral tablets and donated Jiapu copies.',
            '4. In Indonesia, trace post-1966 Decree 127/U/Kep/12/1966 surnames back through Akte Kelahiran, Dutch-era Weeskamer (Orphan Chamber) & Burgerlijke Stand for Chinese (1919+), and Kong Koan (Chinese Council of Batavia) minutes.',
            '5. In the Philippines, check Spanish-era Sangley / Vecindarios / Padrones de Chinos (National Archives of the Philippines) and FamilySearch Catholic parish books for baptized Chinese converts (often named with full Hokkien names or -co compounds).',
        ],
        'archives': [
            {'name': 'Singapore National Archives (NAS) & Bukit Brown Burial Registers', 'url': 'https://www.nas.gov.sg/archivesonline/', 'status': 'DOCUMENTED'},
            {'name': 'Kong Koan (Chinese Council of Batavia) & Dutch East Indies Burgerlijke Stand (1919+)', 'url': 'https://www.nationaalarchief.nl/', 'status': 'DOCUMENTED'},
            {'name': 'National Archives of the Philippines (Padrones de Chinos / Sangley Registers)', 'url': 'https://nationalarchives.gov.ph/', 'status': 'DOCUMENTED'},
            {'name': 'Internet Archive Nanyang & Straits Settlements Directories', 'url': 'https://archive.org/', 'status': 'VERIFIED_LIVE_HTTP_200 (via ia-chinese-diaspora)'},
        ],
        'firewalls': [
            'Indonesian 1966 Surname Trap: Decree 127/U/Kep/12/1966 forced adoption of Indonesian surnames; unrelated clans often picked the same name (e.g., Santoso, Widjaja, Halim).',
            'Filipino -co Compound Trap: Cojuangco, Tanjuatco, Ongsiako, Lichauco fused clan surname + personal name + -co (哥), creating unique Filipino surnames.',
        ],
    },
    'taiwan-japanese-era-hukou': {
        'title': 'Taiwanese Lineages & the 1905–1945 Japanese-Era Hukou (Household Register) Goldmine',
        'primary_origin_counties': [
            'Zhangzhou & Quanzhou (Fujian), Chaozhou & Meizhou/Huizhou (Guangdong Hakka) -> Taiwan',
            'Post-1945/1949 Waishengren (外省人) evacuations from across Mainland China',
        ],
        'ordered_research_steps': [
            '1. Obtain modern & historic Household Registration Transcripts (Huji Tengben 戶籍謄本) at ANY Taiwan Household Registration Office (Huzheng Shiwusuo 戶政事務所) via an eligible lineal descendant (or authorized relative with proof of kinship).',
            '2. Specifically request the 1905–1945 Japanese-era Household Registers (Riju Shiqi Hukou Diaocha Bu 日據時期戶口調查簿)! These are an extraordinary genealogical goldmine: they list 3–5 generations in one household, exact birth/marriage/death/adoption dates, biological vs. adoptive parents, matrilocal (Zhaozhui 招贅) marriages, bound-feet & opium annotations, and EXACT Mainland ancestral origin (Benji / Zuji)!',
            '3. Convert all dates cleanly: Japanese-era Taiwan registers (1895-1945) use Meiji (明治), Taisho (大正), and Showa (昭和); post-1945 ROC registers use Minguo (民國, Minguo + 1911 = Gregorian).',
            '4. Cross-check FamilySearch Taiwan Household & Civil Registration microfilms (where accessible) and Academia Sinica / National Taiwan Library local gazetteers.',
            '5. For post-1949 Waishengren families, pair Taiwan Hukou (which lists native province/county Ji-guan 籍貫!) with ROC military/KMT service rosters and Red Cross family tracing.',
        ],
        'archives': [
            {'name': 'Taiwan Household Registration Offices (Huzheng Shiwusuo — 1905-1945 Japanese Hukou + Post-1945 ROC Registers)', 'url': 'https://www.ris.gov.tw/', 'status': 'DOCUMENTED (Direct/lineal descendant retrieval in person or via POA)'},
            {'name': 'FamilySearch Taiwan Civil & Household Registration Collections', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED (Account / Affiliate Library access)'},
            {'name': 'Taiwan Cemetery / Gongdehui / Ancestral Tablet & Local Gazetteer Collections', 'url': 'https://taiwanmemory.ncl.edu.tw/', 'status': 'DOCUMENTED'},
        ],
        'firewalls': [
            'Two-Calendar Trap in Taiwan: Pre-Oct 1945 records use Japanese Meiji/Taisho/Showa years; post-Oct 1945 records use ROC Minguo years (Minguo 34 = 1945).',
            'Zhaozhui & Sim-pua Trap: Japanese-era Hukou explicitly mark adopted daughters-in-law (Sim-pua / Yangnu 養女) and matrilocal husbands (Zhaozhui 招贅) whose children took the mother’s surname — read the top-left marginal notes!',
        ],
    },
    'hakka-global': {
        'title': 'Hakka (Kejia 客家) Global Lineages (Meizhou, Huizhou, Fujian Tulou, Taiwan, Nanyang, Mauritius, India, Caribbean)',
        'primary_origin_counties': [
            'Meizhou / Jiaying (梅州/嘉應: Meixian, Dabu 大埔, Xingning 興寧, Wuhua 五華, Pingyuan 平遠, Jiaoling 蕉嶺)',
            'Huizhou (惠州), Heyuan (河源), Dongguan/Bao-an (東莞/寶安), Yongding Tulou (永定, Fujian), Taiwan (Miaoli, Hsinchu, Taoyuan, Meinong)',
        ],
        'ordered_research_steps': [
            '1. Run dialect-romanize for Hakka surname pronunciations (Chin/陳, Chong/張/鍾, Liew/劉/廖, Wong/黃/王, Yap/葉, Vun/溫, Hew/邱, Vong/黃, Thong/湯, Chai/蔡).',
            '2. Identify the clan Tanghao (堂號, ancestral hall name — e.g., Yingchuan 穎川 for Chen, Jiangxia 江夏 for Huang, Pengcheng 彭城 for Liu, Longxi 隴西 for Li, Taiyuan 太原 for Wang) carved above doorways, on Tulou/Weilongwu lintels, and on ancestral tablets.',
            '3. Trace global Hakka corridors: Sabah/Sarawak (Basel Mission / Lutheran church records!), Calcutta/Kolkata Tangra Hakka community, Mauritius (Port Louis Kwong Sow / Hakka registers), Tahiti, Jamaica, Trinidad, Guyana, and Suriname.',
            '4. Note Hakka burial customs: Hakka women historically did not bind feet and their tombstones often record both husband’s clan and natal surname + ancestral bone-urn (Jinta 金塔) secondary burials!',
        ],
        'archives': [
            {'name': 'Meizhou / Jiaying Overseas Chinese Museum & Hakka Ancestral Hall (Tanghao) Records', 'url': 'local-archives', 'status': 'DOCUMENTED'},
            {'name': 'Basel Mission Archives (BMArchives — Sabah, Guangdong Meizhou/Lilang/Chonghangkang Christian Hakka)', 'url': 'https://www.bmarchives.org/', 'status': 'DOCUMENTED'},
            {'name': 'FamilySearch Chinese Genealogies (Meizhou, Yongding & Taiwan Hakka Zupu)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
        'firewalls': [
            'Do NOT rely solely on Tanghao (hall name) to link two families — thousands of unrelated branches share the same Tanghao (e.g., Yingchuan Tang for 陳).',
        ],
    },
    'mainland-jiapu-zupu': {
        'title': 'Mainland China Jiapu / Zupu (家譜 / 族譜) & Zibei Generation Poems',
        'primary_origin_counties': [
            'All Mainland Provinces (strongest survival in Fujian, Guangdong, Zhejiang, Anhui/Huizhou, Jiangxi, Hunan, Jiangsu, Sichuan, Shandong)',
        ],
        'ordered_research_steps': [
            '1. NEVER start in a Jiapu without first proving the EXACT Hanzi of (a) Surname, (b) Ancestral County (Xian) + Township + Village (Cun), (c) Ancestor’s generation name / Zibei (字輩) poem character, and (d) Tanghao (堂號) if known.',
            '2. Search FamilySearch’s Chinese Genealogies Collection (35,000+ digitized Jiapu/Zupu titles, heavily indexed by county/surname/Tanghao) and the Shanghai Library Chinese Genealogy Knowledge Service Platform (one of the largest global Jiapu union catalogs).',
            '3. Decode the Zibei (generation poem) and Hui-ming (taboo/formal genealogical name) vs. Hao/Zi (courtesy name) vs. Xiaoming (childhood/everyday name used in immigration papers!).',
            '4. Corroborate the Jiapu revision year (typically every 15–30 years; look for Qing/Republican editions vs. 1990s–2020s reconstructions) against local gazetteers (Difangzhi 地方志), tombstones, and Qiaopi.',
        ],
        'archives': [
            {'name': 'FamilySearch Chinese Genealogies Collection (35,000+ Digitized Jiapu/Zupu)', 'url': 'https://www.familysearch.org/en/wiki/China_Genealogy', 'status': 'DOCUMENTED (Free FamilySearch account; some microfilms restricted to FamilySearch Centers)'},
            {'name': 'Shanghai Library Chinese Genealogy Knowledge Service Platform (上海圖書館中國家譜知識服務平台)', 'url': 'https://jiapu.library.sh.cn/', 'status': 'DOCUMENTED (Interactive portal; exact Hanzi search)'},
            {'name': 'Harvard-Yenching Library / Columbia / University of Utah / National Library of China Zupu Collections', 'url': 'https://library.harvard.edu/', 'status': 'DOCUMENTED'},
        ],
        'firewalls': [
            'Pre-Ming / Song-Tang Aristocratic Claim Firewall: Many Ming/Qing Jiapu graft local peasant lineages onto famous Tang/Song statesmen or royal clans via uncorroborated "founding ancestor" leaps — treat pre-1400/pre-Ming links as legendary unless backed by contemporary steles/gazetteers!',
            'Name-Slot Firewall: Overseas immigrants often traveled under their courtesy name (Zi/Hao), childhood name (Rumimg), or brother’s name rather than the formal Hui-ming recorded inside the Zupu!',
        ],
    },
    'latin-america-caribbean-chinese': {
        'title': 'Latin America & Caribbean Chinese (Peru, Cuba, Jamaica, Trinidad, Guyana, Mexico)',
        'primary_origin_counties': [
            'Siyi / Zhongshan / Dongguan / Bao-an (Cantonese & Hakka -> Peru, Cuba, Jamaica, Trinidad, Guyana, Mexico)',
        ],
        'ordered_research_steps': [
            '1. Peru (Tusán) & Cuba: Trace 1847–1874 Macao-embarkation indentured contracts (Archivo General de la Nación in Lima; Archivo Nacional de Cuba), Catholic baptisms (where Chinese men often took their godfather’s/patron’s Spanish surname!), and Sociedad Central de Beneficencia China / Casino Chung Wah registers.',
            '2. Jamaica, Trinidad & Guyana (British Caribbean): Query UK National Archives (CO series indentured ship rolls), local Registrar General civil birth/marriage/death records, and Hakka surname associations (Caribbean Hakka lineages heavily originate from Dongguan, Bao-an & Huizhou!).',
            '3. Mexico (Sonora, Baja California, Sinaloa, Chihuahua): Check Mexican Registro Civil (1859+), 1930 Mexican National Census, and NARA RG 85 US–Mexico Border Crossings (1895–1964) — especially during the 1911 Torreón massacre and 1931 Sonora anti-Chinese expulsions when families crossed into Arizona/California/El Paso or returned via Macao/HK!',
        ],
        'archives': [
            {'name': 'NARA RG 85 US-Mexico Border Crossings & Chinese Exclusion Transit Files', 'url': 'https://catalog.archives.gov/', 'status': 'VERIFIED_LIVE_HTTP_200 (via nara-chinese-exclusion)'},
            {'name': 'Archivo General de la Nación (Peru) & Archivo Nacional de Cuba (1847-1874 Coolie/Contract Rolls)', 'url': 'local-archives', 'status': 'DOCUMENTED'},
            {'name': 'FamilySearch Catholic Parish & Civil Registries (Peru, Cuba, Mexico, Jamaica, Trinidad)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Internet Archive Latin American & Caribbean Chinese Directories', 'url': 'https://archive.org/', 'status': 'VERIFIED_LIVE_HTTP_200 (via ia-chinese-diaspora)'},
        ],
        'firewalls': [
            'Godfather Spanish-Surname Replacement Firewall: Baptized Chinese immigrants in Peru and Cuba routinely adopted their padrino’s Spanish surname (e.g., Rodríguez, García, Wong-Lee-Chong compounds) — look for the Chinese original name in marriage dispensations, Beneficencia China tomb plaques, or probate inventories!',
        ],
    },
}


def cmd_route_chinese_lineage(args: argparse.Namespace) -> dict:
    """Return structured archival playbook for one or all Chinese/Taiwanese/Huaqiao corridors."""
    corridor = args.corridor.strip().lower()
    if corridor == 'all':
        out = {
            'corridor': 'all',
            'corridors': CHINESE_CORRIDORS,
        }
    else:
        if corridor not in CHINESE_CORRIDORS:
            raise ValueError(f'Unknown corridor "{args.corridor}"')
        out = dict(CHINESE_CORRIDORS[corridor])
        out['corridor'] = corridor
    if args.subtopic:
        out['subtopic'] = args.subtopic.strip()
    return out


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description='Chinese, Taiwanese & Overseas Chinese (Huaqiao) Genealogy CLI (100% stdlib)',
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    # 1. nara-chinese-exclusion
    p1 = sub.add_parser(
        'nara-chinese-exclusion',
        help='Live NARA Catalog v3 search scoped to RG 85 Chinese Exclusion Act Case Files (1882-1943)',
    )
    p1.add_argument('--query', default='', help='Name, case number, ship, or village keyword')
    p1.add_argument('--naid', default='', help='Exact NARA National Archives Identifier (naId)')
    p1.add_argument(
        '--focus',
        default='all',
        choices=['all', 'exclusion', 'angel-island', 'return-certificate', 'arrival-list'],
        help='Optional RG 85 sub-focus filter',
    )
    p1.add_argument('--online-only', action='store_true', help='Only return records with digitized objects online')
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', required=True)

    # 2. digitalnz-chinese
    p2 = sub.add_parser(
        'digitalnz-chinese',
        help='Live DigitalNZ v3 search for NZ Chinese poll-tax, goldfield & Papers Past hits',
    )
    p2.add_argument('--query', required=True)
    p2.add_argument('--category', default='all', help='all, Newspapers, Archives, Images, Books, Manuscripts')
    p2.add_argument('--century', default='', help='Optional century filter e.g. 1800 or 1900')
    p2.add_argument('--api-key', default='', help='Optional DigitalNZ API key (or set DIGITALNZ_API_KEY)')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--page', type=int, default=1)
    p2.add_argument('--output', required=True)

    # 3. ia-chinese-diaspora
    p3 = sub.add_parser(
        'ia-chinese-diaspora',
        help='Live Internet Archive search for Chinese diaspora directories, Jiapu guides & histories',
    )
    p3.add_argument('--query', required=True)
    p3.add_argument('--topic', default='all', choices=['all', 'directory', 'jiapu', 'exclusion', 'nanyang', 'history'])
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--page', type=int, default=1)
    p3.add_argument('--output', required=True)

    # 4. wikidata-ancestral-villages
    p4 = sub.add_parser(
        'wikidata-ancestral-villages',
        help='Live Wikidata MediaWiki lookup for Chinese/Taiwanese ancestral counties & villages + P625 coords',
    )
    p4.add_argument('--query', required=True)
    p4.add_argument('--search-lang', default='en', choices=['en', 'zh', 'zh-hant', 'zh-hans', 'yue', 'nan', 'hak'])
    p4.add_argument('--limit', type=int, default=5)
    p4.add_argument('--output', required=True)

    # 5. dialect-romanize
    p5 = sub.add_parser(
        'dialect-romanize',
        help='Reverse-engineer 65+ Chinese surnames across dialects + Filipino -co + Indonesian 1966 shifts',
    )
    p5.add_argument('--surname', required=True)
    p5.add_argument('--output', required=True)

    # 6. chinese-era-convert
    p6 = sub.add_parser(
        'chinese-era-convert',
        help='Convert Qing reign years (Shunzhi-Xuantong), ROC Minguo, Ganzhi cycle & Gregorian years',
    )
    p6.add_argument(
        '--era',
        required=True,
        choices=list(QING_REIGNS.keys()) + ['minguo', 'ganzhi', 'gregorian'],
    )
    p6.add_argument('--year', type=int, required=True)
    p6.add_argument('--output', required=True)

    # 7. route-chinese-lineage
    p7 = sub.add_parser(
        'route-chinese-lineage',
        help='Return structured archival playbooks for 6 Chinese/Taiwanese/Huaqiao corridors',
    )
    p7.add_argument(
        '--corridor',
        required=True,
        choices=list(CHINESE_CORRIDORS.keys()) + ['all'],
    )
    p7.add_argument('--subtopic', default='')
    p7.add_argument('--output', required=True)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    handlers = {
        'nara-chinese-exclusion': cmd_nara_chinese_exclusion,
        'digitalnz-chinese': cmd_digitalnz_chinese,
        'ia-chinese-diaspora': cmd_ia_chinese_diaspora,
        'wikidata-ancestral-villages': cmd_wikidata_ancestral_villages,
        'dialect-romanize': cmd_dialect_romanize,
        'chinese-era-convert': cmd_chinese_era_convert,
        'route-chinese-lineage': cmd_route_chinese_lineage,
    }
    try:
        result = handlers[args.cmd](args)
    except Exception as exc:
        print(json.dumps({'error': str(exc), 'command': args.cmd}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    out_path = os.path.abspath(args.output)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {out_path} ({args.cmd})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
