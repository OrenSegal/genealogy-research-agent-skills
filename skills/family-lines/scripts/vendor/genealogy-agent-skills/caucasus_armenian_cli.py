#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Armenian, Assyrian/Syriac, Georgian, Azerbaijani & North Caucasus Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  wikidata-caucasus-places   Resolve multilingual historical/modern village & city names
                             across hy, hyw, ka, az, ru, tr, ar, ku, en, fa, ce, os, arc + P625 coords
  nara-caucasus-near-east    Search NARA Catalog v3 scoped to Armenian/Assyrian/Caucasus
                             immigration, Near East Relief, 1915-1930 consular & naturalization records
  ia-caucasus-levant         Search Internet Archive for Kavkazskiy kalendar, Near East Relief
                             reports, diaspora directories & Ottoman vilayet studies
  europeana-caucasus         Search Europeana v2 for Armenian, Georgian, Assyrian, Circassian &
                             Caucasus diaspora collections across Europe

Deterministic offline forensic & routing subcommands:
  decode-caucasus-names      Decode Armenian, Assyrian/Syriac/Chaldean, Georgian, Azerbaijani
                             & North Caucasus surname morphology, prefixes, stems & mutations
  route-group                Deep VERIFIED vs DOCUMENTED archival playbooks across all 6 groups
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

LOCK_FILE = '/tmp/caucasus_armenian_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyCaucasusArmenianCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def strip_html(text: str | None) -> str:
    if not text:
        return ''
    cleaned = re.sub(r'<[^>]+>', ' ', str(text))
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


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


def rate_limited_get_json(
    url: str,
    timeout: int = 25,
    retries: int = 3,
) -> dict[str, Any] | list[Any]:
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
# 1. wikidata-caucasus-places (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'en', 'hy', 'hyw', 'ka', 'az', 'ru', 'tr', 'ar', 'ku', 'fa', 'ce', 'os', 'arc', 'fr', 'de',
)

HISTORICAL_PLACE_CONTEXT: dict[str, dict[str, str]] = {
    'harput': {
        'historical_names': 'Harput / Kharpert (Խարբերդ) / Mezire (Մեզիրէ) / Mamuretülaziz / modern Elazığ',
        'archival_note': (
            'Twin hill-fortress (Harput) and plain administrative town (Mezire/Elazığ); '
            'major Armenian Apostolic, Armenian Protestant (Euphrates College) & Syriac hub in Mamuretülaziz Vilayet.'
        ),
    },
    'elazig': {
        'historical_names': 'Mamuretülaziz / Mezire (Մեզիրէ) / Harput / Kharpert (Խարբերդ)',
        'archival_note': 'See Harput/Kharpert Ottoman Nüfus, Houshamadyan Mamuretülaziz & US Near East Relief records.',
    },
    'tbilisi': {
        'historical_names': 'Tbilisi (თბილისი) / Tiflis (Тифлисъ / Թիֆլիս)',
        'archival_note': (
            'Imperial Viceroyalty of the Caucasus capital until 1917; held multi-confessional metrical books '
            '(Georgian Orthodox, Armenian Apostolic, Catholic, Assyrian Orthodox, Lutheran, Jewish) & Kavkazskiy Kalendar HQ.'
        ),
    },
    'tiflis': {
        'historical_names': 'Tiflis (Тифлисъ / Թիֆլիս) / modern Tbilisi (თბილისი)',
        'archival_note': 'Use "Tiflis" for all pre-1936 Russian, Armenian, Georgian, and US ship-manifest searches.',
    },
    'urmia': {
        'historical_names': 'Urmia (ܐܘܪܡܝܐ / ارومیه / Ուրմիա) / Rezaiyeh (1926–1979)',
        'archival_note': (
            'Core Assyrian, Chaldean & Iranian-Armenian plateau; check Rezaiyeh for Pahlavi-era Iranian records, '
            'Urmia missionary rolls (Presbyterian/Lazarist/Russian Orthodox), and 1918–1921 Baqubah refugee lists.'
        ),
    },
    'van': {
        'historical_names': 'Van (Վան / وان) / Tosp / Vaspurakan',
        'archival_note': 'Capital of Van Vilayet; massive 1915 displacement to Yerevan/Tiflis/Etchmiadzin and Aleppo.',
    },
    'gyumri': {
        'historical_names': 'Gyumri (Գյումրի) / Kumayri / Alexandropol (1837–1924) / Leninakan (1924–1990)',
        'archival_note': (
            'Search Alexandropol for Tsarist Erivan Governorate metrical books and 1919–1929 Near East Relief '
            'Polygon/Seversky/Kazachi Post orphanages (20,000+ children).'
        ),
    },
    'ganja': {
        'historical_names': 'Ganja (Gəncə / Գանձակ / განჯა) / Elisabethpol / Yelizavetpol (1804–1918) / Kirovabad (1935–1989)',
        'archival_note': 'Capital of Elisabethpol Governorate; key Azerbaijan ARDTA & 1886 Family List hub.',
    },
    'shushi': {
        'historical_names': 'Shusha / Shushi (Շուշի / Şuşa / Шуша)',
        'archival_note': 'Historic Karabakh cultural center in Elisabethpol Governorate; check 1886 Family Lists & ARDTA Baku.',
    },
    'mardin': {
        'historical_names': 'Mardin (ܡܪܕܝܢ / ماردين / Մարդին) / Tur Abdin region',
        'archival_note': 'Heartland of Syriac Orthodox (Suryoyo), Chaldean & Syriac Catholic parishes; Mor Gabriel / Deyrulzafaran monasteries.',
    },
    'grozny': {
        'historical_names': 'Grozny (Грозный / Соьлжа-ГӀала / Sölƶa-Ġala) / Fortress Groznaya (1818–1870)',
        'archival_note': 'Terek Oblast / Chechen-Ingush ASSR capital; key for 1944 Operation Lentil deportation departure records.',
    },
    'derbent': {
        'historical_names': 'Derbent (Дербент / Dərbənd / Дарбанд / Դերբենդ)',
        'archival_note': 'Dagestan Oblast (CGARD Makhachkala); multi-ethnic Lezgin, Azerbaijani, Mountain Jewish, Armenian & Russian port.',
    },
}


def _extract_claim_qids(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'wikibase-entityid':
            qid = dv.get('value', {}).get('id')
            if qid:
                out.append(str(qid))
    return out


def _extract_claim_monolingual(claims: dict[str, Any], prop: str) -> list[dict[str, str]]:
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


def _extract_claim_times(claims: dict[str, Any], prop: str) -> list[str]:
    out: list[str] = []
    for c in claims.get(prop, []):
        dv = c.get('mainsnak', {}).get('datavalue', {})
        if dv.get('type') == 'time':
            t = dv.get('value', {}).get('time')
            if t:
                out.append(str(t).lstrip('+'))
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


def cmd_wikidata_caucasus_places(args: argparse.Namespace) -> dict[str, Any]:
    lang = (args.language or 'en').strip() or 'en'
    limit = max(1, min(15, args.limit))
    search_limit = min(25, max(limit * 3, 10))
    search_params = urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'format': 'json',
        'limit': str(search_limit),
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    search_data = rate_limited_get_json(search_url)
    hits = search_data.get('search', []) if isinstance(search_data, dict) else []
    qids = [str(h['id']) for h in hits if isinstance(h, dict) and 'id' in h]

    norm_q = strip_accents(args.query.strip()).lower()
    hist_hint = HISTORICAL_PLACE_CONTEXT.get(norm_q)

    if not qids:
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'query': args.query,
            'language': lang,
            'kind': args.kind,
            'historical_context': hist_hint,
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
            'languages': f'{lang}|en|hy|ka|az|ru|tr|ar|ku|fa',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        ref_ents = ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}
        for r_qid, r_ent in ref_ents.items():
            lbl = _pick_label(r_ent, (lang, 'en', 'hy', 'ka', 'az', 'ru', 'tr', 'ar', 'ku', 'fa'))
            if lbl:
                ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict[str, str | None]]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = tuple(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    results: list[dict[str, Any]] = []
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

        labels_dict = ent.get('labels', {})
        multilingual_names = {
            lc: labels_dict[lc]['value']
            for lc in WIKIDATA_LANGS
            if lc in labels_dict and labels_dict[lc].get('value')
        }
        aliases_dict = ent.get('aliases', {})
        historical_aliases: dict[str, list[str]] = {}
        for lc in WIKIDATA_LANGS:
            vals = [a.get('value') for a in aliases_dict.get(lc, []) if a.get('value')]
            if vals:
                historical_aliases[lc] = vals[:8]

        sitelinks = ent.get('sitelinks', {})
        wiki_urls: dict[str, str] = {}
        for sk in ('enwiki', 'hywiki', 'hywwiki', 'kawiki', 'azwiki', 'ruwiki', 'trwiki', 'arwiki', 'kuwiki', 'fawiki', 'cewiki', 'oswiki'):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_lang = sk.replace('wiki', '')
                title_enc = urllib_parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
                wiki_urls[sk] = f'https://{wiki_lang}.wikipedia.org/wiki/{title_enc}'

        item_out: dict[str, Any] = {
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': _pick_label(ent, lang_order),
            'description': _pick_desc(ent, lang_order),
            'entity_kind': 'person' if is_human else 'place_or_concept',
            'multilingual_names': multilingual_names,
            'historical_and_local_aliases': historical_aliases,
            'native_labels_p1705': _extract_claim_monolingual(claims, 'P1705')[:8],
            'official_names_p1448': _extract_claim_monolingual(claims, 'P1448')[:8],
            'instance_of_p31': fmt_qids(p31[:6]),
            'country_p17': fmt_qids(p17[:6]),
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
        'api': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
        'query': args.query,
        'language': lang,
        'kind': args.kind,
        'historical_context': hist_hint,
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# 2. nara-caucasus-near-east (NARA Catalog v3)
# =============================================================================
NARA_SCOPE_PRESETS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Armenian, Assyrian, Georgian & Caucasus records across NARA',
        'query_suffix': '(Armenian OR Assyrian OR Caucasus OR Georgia OR Azerbaijan OR Circassian OR "Near East Relief")',
        'default_rg': '',
    },
    'near-east-relief': {
        'label': 'Near East Relief orphanages, relief & State Dept correspondence (1915–1930)',
        'query_suffix': '"Near East Relief"',
        'default_rg': '59',
    },
    'consular-1915-1930': {
        'label': 'US State Department 1915–1930 consular dispatches (Harput, Tiflis, Constantinople, Aleppo, Tabriz, Urmia)',
        'query_suffix': '(Armenian OR Assyrian OR Caucasus OR Tiflis OR Harput OR Urmia)',
        'default_rg': '59',
    },
    'immigration-naturalization': {
        'label': 'US INS ship manifests, border crossings & District Court naturalizations',
        'query_suffix': '(Armenian OR Assyrian OR Georgian OR Syrian OR "Turkey in Asia")',
        'default_rg': '85',
    },
    'caucasus-diplomatic': {
        'label': '1918–1924 Caucasus Republics, Russian Civil War & Transcaucasia diplomatic files',
        'query_suffix': '(Caucasus OR Tiflis OR Baku OR Erivan OR Batum OR Transcaucasia)',
        'default_rg': '59',
    },
}


def cmd_nara_caucasus_near_east(args: argparse.Namespace) -> dict[str, Any]:
    scope = (args.scope or 'all').strip().lower()
    preset = NARA_SCOPE_PRESETS[scope]
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)

    params: dict[str, str] = {
        'limit': str(limit),
        'page': str(page),
    }
    raw_query = (args.query or '').strip()
    if args.naid:
        params['naId_is'] = str(args.naid).strip()
    elif raw_query:
        suffix = preset['query_suffix']
        if scope == 'all':
            # Only append broad scope if user didn't already mention a core group/keyword
            low = raw_query.lower()
            markers = ('armenian', 'assyrian', 'caucasus', 'georgia', 'azerbaijan', 'chechen', 'circassian', 'near east relief', 'harput', 'urmia', 'tiflis')
            params['q'] = raw_query if any(m in low for m in markers) else f'{raw_query} {suffix}'
        elif suffix.strip('"').lower() not in raw_query.lower():
            params['q'] = f'{raw_query} {suffix}'
        else:
            params['q'] = raw_query
    else:
        raise ValueError('Provide --query (or --naid) for nara-caucasus-near-east')

    rg = (args.record_group if args.record_group is not None else preset['default_rg']).strip()
    if rg:
        params['recordGroupNumber'] = rg
    if args.online_only:
        params['availableOnline'] = 'true'

    url = f'{NARA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url, timeout=30)
    if not isinstance(raw, dict):
        raise RuntimeError('Unexpected non-object response from NARA Catalog v3')

    hits_box = raw.get('body', {}).get('hits', {})
    total_obj = hits_box.get('total') or {}
    total_val = total_obj.get('value') if isinstance(total_obj, dict) else int(total_obj or 0)

    records: list[dict[str, Any]] = []
    for hit in (hits_box.get('hits') or [])[:limit]:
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
                'description': obj.get('objectDescription'),
                'url': obj.get('objectUrl'),
            }
            for obj in dig_objs[:5]
        ]
        microforms = [
            {
                'publication': m.get('microformPublicationId'),
                'title': m.get('note'),
            }
            for m in (rec.get('microformPublications') or [])
        ]
        records.append({
            'naId': naid,
            'catalog_url': f'https://catalog.archives.gov/id/{naid}' if naid else None,
            'title': rec.get('title'),
            'level_of_description': rec.get('levelOfDescription'),
            'scope_note': strip_html(rec.get('scopeAndContentNote'))[:600],
            'ancestors': ancestors,
            'microform_publications': microforms,
            'digital_objects_count': len(dig_objs),
            'sample_digital_objects': sample_objects,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'US National Archives Catalog (/proxy/v3/records/search)',
        'scope': scope,
        'scope_description': preset['label'],
        'record_group_filter': rg or None,
        'query_url': url,
        'query': params.get('q'),
        'naid': args.naid,
        'total_found': total_val,
        'page': page,
        'returned': len(records),
        'records': records,
    }


# =============================================================================
# 3. ia-caucasus-levant (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '(Armenian OR Armenia OR Assyrian OR Syriac OR Chaldean OR Georgia OR Georgian OR '
        'Azerbaijan OR Caucasus OR Transcaucasia OR Circassian OR Chechen OR Dagestan OR '
        '"Kavkazskiy kalendar" OR "Кавказский календарь" OR "Near East Relief" OR Harput OR Urmia)'
    ),
    'kavkazskiy-kalendar': '("Kavkazskiy kalendar" OR "Кавказский календарь" OR "Кавказскій календарь" OR kavkazskijkalendar*)',
    'near-east-relief': '("Near East Relief" OR "American Committee for Armenian and Syrian Relief" OR orphanage OR Aleppo OR Alexandropol)',
    'diaspora-directories': '(Armenian OR Assyrian OR Syrian OR Georgian OR Fresno OR Watertown OR Worcester OR Chicago OR Turlock OR directory)',
    'caucasus-ethnography': '(Caucasus OR Transcaucasia OR Georgia OR Circassian OR Chechen OR Dagestan OR Ossetian OR "Posemeynye spiski" OR ethnography)',
    'ottoman-vilayets': '(Ottoman OR Anatolia OR vilayet OR Harput OR Mamuretulaziz OR Van OR Erzurum OR Bitlis OR Diyarbakir OR Mardin OR Trebizond OR Cilicia)',
}


def cmd_ia_caucasus_levant(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    geo_clause = IA_SCOPE_CLAUSES[args.scope]
    low_q = user_q.lower()
    if args.scope == 'kavkazskiy-kalendar' and ('kavkaz' in low_q or 'кавказ' in low_q):
        full_q = f'{geo_clause} AND mediatype:texts'
    else:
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
    if args.sort == 'downloads':
        params.append(('sort[]', 'downloads desc'))
    elif args.sort == 'date':
        params.append(('sort[]', 'date asc'))

    url = f'{IA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    resp = raw.get('response', {}) if isinstance(raw, dict) else {}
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
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'query': args.query,
        'scope': args.scope,
        'sort': args.sort,
        'page': page,
        'query_url': url,
        'num_found': resp.get('numFound'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 4. europeana-caucasus (Europeana Search API v2)
# =============================================================================
EUROPEANA_GROUP_CLAUSES: dict[str, str] = {
    'all': '(Armenian OR Armenia OR Georgian OR Georgia OR Assyrian OR Syriac OR Circassian OR Caucasus OR Chechen OR Azerbaijan)',
    'armenian': '(Armenian OR Armenia OR Armenien OR Armeno OR Armenisch)',
    'georgian': '(Georgian OR Georgia OR Georgien OR Georgiano OR Georgisch OR Tiflis OR Tbilisi)',
    'assyrian': '(Assyrian OR Syriac OR Chaldean OR "Tur Abdin" OR Urmia OR Nestorian)',
    'circassian': '(Circassian OR Adyghe OR Tscherkessen OR Tcherkess OR Kabardian)',
    'caucasus': '(Caucasus OR Kaukasus OR Caucase OR Transcaucasia OR Dagestan OR Chechen OR Azerbaijan)',
}


def cmd_europeana_caucasus(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    group_clause = EUROPEANA_GROUP_CLAUSES[args.group]

    low_q = user_q.lower()
    group_terms = ('armen', 'georg', 'assyr', 'syriac', 'circass', 'caucas', 'chechen', 'azerbaij', 'tiflis', 'tbilisi', 'urmia', 'harput')
    if args.group == 'all' and any(t in low_q for t in group_terms):
        final_q = user_q
    else:
        final_q = f'({user_q}) AND {group_clause}'

    params: list[tuple[str, str]] = [
        ('wskey', 'api2demo'),
        ('query', final_q),
        ('rows', str(limit)),
        ('profile', 'standard'),
    ]
    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Europeana: {type(raw)}')

    items_out: list[dict[str, Any]] = []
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
        'group': args.group,
        'media_type': args.media_type,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# 5. decode-caucasus-names (Deterministic Surname & Onomastic Forensics)
# =============================================================================
ARMENIAN_STEMS: dict[str, dict[str, str]] = {
    'kuyumj': {'meaning': 'goldsmith (Ottoman Turkish kuyumcu)', 'variants': 'Kuyumjian, Kouyoumjian, Kouyoumdjian, Kuyumcuyan'},
    'kouyoumj': {'meaning': 'goldsmith (Ottoman Turkish kuyumcu, French/Western orthography)', 'variants': 'Kouyoumjian, Kuyumjian, Kouyoumdjian'},
    'demirj': {'meaning': 'blacksmith (Ottoman Turkish demirci)', 'variants': 'Demirjian, Demirdjian, Demirciyan, Temirjian'},
    'boyaj': {'meaning': 'dyer / painter (Ottoman Turkish boyacı)', 'variants': 'Boyajian, Boyadjian, Boyaciyan'},
    'terz': {'meaning': 'tailor (Ottoman Turkish terzi)', 'variants': 'Terzian, Terziyan, Derzian'},
    'kazanj': {'meaning': 'coppersmith / cauldron-maker (Ottoman Turkish kazancı)', 'variants': 'Kazanjian, Kazandjian, Ghazanchyan'},
    'nalbant': {'meaning': 'farrier / horseshoer (Ottoman Turkish nalbant)', 'variants': 'Nalbantian, Nalbandian, Nalbandyan'},
    'nalband': {'meaning': 'farrier / horseshoer (Ottoman Turkish nalbant)', 'variants': 'Nalbandian, Nalbantian, Nalbandyan'},
    'papaz': {'meaning': 'priest / priest\'s son (Ottoman Turkish papaz; parallel to Armenian Der-/Ter-)', 'variants': 'Papazian, Papazyan, Pappas (US truncation)'},
    'cholak': {'meaning': 'one-armed / maimed-hand nickname (Ottoman Turkish çolak)', 'variants': 'Cholakian, Tcholakian, Cholakyan'},
    'tcholak': {'meaning': 'one-armed / maimed-hand nickname (French/Western spelling of çolak)', 'variants': 'Tcholakian, Cholakian, Cholakyan'},
    'topal': {'meaning': 'lame / limping nickname (Ottoman Turkish topal)', 'variants': 'Topalian, Topalyan'},
    'keshish': {'meaning': 'priest / monk (Ottoman Turkish keşiş)', 'variants': 'Keshishian, Kechichian, Keshishyan'},
    'kechich': {'meaning': 'priest / monk (French-influenced Western Armenian spelling)', 'variants': 'Kechichian, Keshishian'},
    'bakirj': {'meaning': 'coppersmith (Ottoman Turkish bakırcı)', 'variants': 'Bakirjian, Bakirdjian'},
    'tashj': {'meaning': 'stonecutter / mason (Ottoman Turkish taşçı)', 'variants': 'Tashjian, Tachdjian'},
    'tachdj': {'meaning': 'stonecutter / mason (French-influenced spelling)', 'variants': 'Tachdjian, Tashjian'},
    'altun': {'meaning': 'gold (Turkish altın)', 'variants': 'Altunian, Altounian, Altynyan'},
    'altoun': {'meaning': 'gold (French/Western spelling)', 'variants': 'Altounian, Altunian'},
    'saraf': {'meaning': 'moneychanger / banker (Ottoman Turkish sarraf)', 'variants': 'Sarafian, Sarrafian, Sarafyan'},
    'ekmekj': {'meaning': 'baker (Turkish ekmekçi)', 'variants': 'Ekmekjian, Ekmekdjian'},
    'kundakj': {'meaning': 'gunstock-maker / cradle-maker (Turkish kundakçı)', 'variants': 'Kundakjian, Koundakjian'},
    'pehlivan': {'meaning': 'wrestler / champion (Turkish/Persian pehlivan)', 'variants': 'Pehlivanian, Pahlavuni (separate noble stem check)'},
    'sarkis': {'meaning': 'from Sargis / Sergius (Western k↔g Eastern shift)', 'variants': 'Sarkisian, Sarkissian, Sargsyan, Sarkisov (Russified)'},
    'sargs': {'meaning': 'from Sargis / Sergius (Eastern Armenian)', 'variants': 'Sargsyan, Sarkisian, Sarkisov'},
    'krikor': {'meaning': 'from Grigor / Gregory (Western Armenian k↔g shift)', 'variants': 'Krikorian, Grigorian, Grigoryan, Grigoryev'},
    'grigor': {'meaning': 'from Grigor / Gregory (Eastern Armenian)', 'variants': 'Grigoryan, Grigorian, Krikorian, Grigoryev'},
    'hagop': {'meaning': 'from Hakob / Jacob (Western Armenian h/g/p shift)', 'variants': 'Hagopian, Hakobyan, Akopian, Akopov'},
    'hakob': {'meaning': 'from Hakob / Jacob (Eastern Armenian)', 'variants': 'Hakobyan, Hagopian, Akopyan, Akopov'},
    'garabed': {'meaning': 'from Karapet ("forerunner" = John the Baptist; Western g↔k, b↔p, d↔t)', 'variants': 'Garabedian, Karapetyan, Karapetian'},
    'karapet': {'meaning': 'from Karapet (Eastern Armenian)', 'variants': 'Karapetyan, Garabedian, Karapetov'},
    'boghos': {'meaning': 'from Poghos / Paul (Western b↔p shift)', 'variants': 'Boghosian, Poghosyan, Pogosian, Pogosov'},
    'poghos': {'meaning': 'from Poghos / Paul (Eastern Armenian)', 'variants': 'Poghosyan, Boghosian, Pogosov'},
    'harutyun': {'meaning': 'from Harutyun ("Resurrection")', 'variants': 'Harutyunyan, Haroutounian, Harootunian, Arutyunov'},
    'arutyun': {'meaning': 'Russified drop of initial H- in Harutyun', 'variants': 'Arutyunov, Arutyunyan, Harutyunyan, Haroutounian'},
    'mardiros': {'meaning': 'from Martiros ("martyr"; Western d↔t)', 'variants': 'Mardirosian, Martirosyan, Martirosov, Martin (US)'},
    'martiros': {'meaning': 'from Martiros ("martyr"; Eastern)', 'variants': 'Martirosyan, Mardirosian, Martirosov'},
    'stepan': {'meaning': 'from Stepan / Stephen', 'variants': 'Stepanian, Stepanyan, Der Stepanian, Stephens (US)'},
    'hovhannis': {'meaning': 'from Hovhannes / John', 'variants': 'Hovhannisyan, Ohanian, Ohanesian, Oganesov, Hovnanian'},
    'ohan': {'meaning': 'contracted Western/Eastern form of Hovhannes', 'variants': 'Ohanian, Ohannessian, Oganov, Hovhannisyan'},
    'khachatur': {'meaning': 'from Khachatur ("given by the Cross")', 'variants': 'Khachaturian, Khachatryan, Khachaturov, Hatcher (US)'},
    'khachatr': {'meaning': 'contracted Eastern stem of Khachatur', 'variants': 'Khachatryan, Khachaturian, Khachaturov'},
}

ASSYRIAN_STEMS: dict[str, dict[str, str]] = {
    'odisho': {'meaning': 'Servant of Jesus (Syriac ܥܒܕܝܫܘܥ / Abdisho)', 'variants': 'Odisho, Awdisho, Abdisho, Esho, Ishoo'},
    'awdisho': {'meaning': 'Servant of Jesus (classical reading)', 'variants': 'Awdisho, Odisho, Abdisho'},
    'shamon': {'meaning': 'Simon / Simeon (Syriac ܫܡܥܘܢ)', 'variants': 'Shamon, Shimun, Shimon, Simon, Bar-Shimon, Bet-Shimon'},
    'shimun': {'meaning': 'Simon / Patriarchal Mar Shimun stem', 'variants': 'Shimun, Shamon, Shimon, Simonov (Russified)'},
    'shimon': {'meaning': 'Simon / Simeon', 'variants': 'Shimon, Shamon, Shimun, Simon'},
    'yonan': {'meaning': 'Jonah / Dove (Syriac ܝܘܢܢ)', 'variants': 'Yonan, Younan, Yonanov (Russified), Jonah'},
    'younan': {'meaning': 'Jonah / Dove (Western/French transliteration)', 'variants': 'Younan, Yonan, Younanian'},
    'yohannan': {'meaning': 'John (Syriac ܝܘܚܢܢ)', 'variants': 'Yohannan, Yuhannon, Youkhanna, Yonan'},
    'gorgis': {'meaning': 'George (Syriac ܓܝܘܪܓܝܣ)', 'variants': 'Gorgis, Giwargis, Gewargis, Georgis, George, Georgizov'},
    'giwargis': {'meaning': 'George (classical Eastern Syriac)', 'variants': 'Giwargis, Gewargis, Gorgis'},
    'gewargis': {'meaning': 'George (variant transliteration)', 'variants': 'Gewargis, Giwargis, Gorgis'},
    'sargis': {'meaning': 'Sergius (shared Christian Syriac/Armenian stem)', 'variants': 'Sargis, Sarkis, Sergis, Sargisov (Russified)'},
    'tamraz': {'meaning': 'Tamraz (classic Urmia/Hakkari Assyrian clan & given name)', 'variants': 'Tamraz, Tamaraz, Tamrazov, Bet-Tamraz'},
    'baba': {'meaning': 'Baba / Father / Elder (often Urmia or Soviet Caucasus Assyrian Russified to Babayev)', 'variants': 'Baba, Babayev, Babayeff, Babajan, Babaoff'},
    'dinkha': {'meaning': 'Epiphany / Sunrise (Syriac ܕܢܚܐ)', 'variants': 'Dinkha, Denha, Dinkho'},
    'khamis': {'meaning': 'Thursday / Fifth (Syriac/Arabic Khamis)', 'variants': 'Khamis, Khamees, Khamo'},
    'ashur': {'meaning': 'Asshur / modern Assyrian heritage surname', 'variants': 'Ashur, Assur, Ashoor'},
    'hormuz': {'meaning': 'Hormizd (Persian-Syriac heritage name)', 'variants': 'Hormuz, Hormizd, Hormis, Hormoz'},
    'sliwa': {'meaning': 'Cross (Syriac ܨܠܝܒܐ)', 'variants': 'Sliwa, Slivo, Slewa, Saliba (Levantine Arabic cognate)'},
    'yacoub': {'meaning': 'Jacob (Syriac ܝܥܩܘܒ)', 'variants': 'Yacoub, Yaqo, Yakoub, Yaqubov'},
    'nwiya': {'meaning': 'Prophet (Syriac ܢܒܝܐ)', 'variants': 'Nwiya, Nweya, Nwia'},
    'eshaya': {'meaning': 'Isaiah (Syriac ܐܫܥܝܐ)', 'variants': 'Eshaya, Ishaya, Shaya'},
}

GEORGIAN_SURNAME_PATTERNS: list[tuple[str, str, str]] = [
    ('shvili', 'East Georgia (Kartli, Kakheti, Meskheti) — "child of"', 'Most common East Georgian suffix (also adopted by some Georgian Jews & Armenians/Ossetians in Georgia).'),
    ('dze', 'West Georgia (Imereti, Guria, Adjara, Racha) — "son of"', 'Classic West Georgian patronymic (e.g. Beridze, Abashidze, Geladze).'),
    ('ia', 'Samegrelo (Mingrelia, West Georgia)', 'Mingrelian clan suffix (e.g. Beria, Gamsakhurdia, Kvaratskhelia, Jikia).'),
    ('ava', 'Samegrelo (Mingrelia, West Georgia)', 'Mingrelian suffix (e.g. Kuchava, Gvasalia/Gogava, Bokuchava).'),
    ('ua', 'Samegrelo (Mingrelia, West Georgia)', 'Mingrelian suffix (e.g. Todua, Shengelia vs Chkhikvadze, Khodava, Kobalia/Gogua).'),
    ('iani', 'Svaneti highlands (also Racha/Lechkhumi & select noble houses)', 'Svanetian lineage suffix (e.g. Dadeshkeliani, Gelovani, Avaliani, Kipiani).'),
    ('uri', 'Northeast Georgian Highlands (Khevsureti, Pshavi, Tusheti, Mtiuleti)', 'Mountain clan suffix (e.g. Gigauri, Tsiklauri, Gogolauri).'),
    ('uli', 'Northeast Georgian Highlands (Khevsureti, Tusheti)', 'Mountain clan suffix (e.g. Arabuli, Chincharauli, Shetekauri).'),
    ('eli', 'Toponymic / noble origin across Georgia', 'Derived from place/estate of origin (e.g. Tsereteli, Rustaveli, Kazbegi/Chavchavadze exception).'),
    ('teli', 'Toponymic origin across Georgia', 'Place-derived Georgian surname (e.g. Tsereteli).'),
]

AZERBAIJANI_TRAPS: dict[str, str] = {
    'ov': 'Sovietized Russian patronymic suffix (1920s–1991); post-1991 Azerbaijan passports often revert -ov/-ev to -li/-lu, -zade, or -soy.',
    'ev': 'Sovietized Russian patronymic suffix after soft/palatalized or vowel stems (e.g. Aliyev, Huseynov, Hajiyev).',
    'yev': 'Sovietized Russian patronymic suffix (e.g. Aliyev, Babayev, Ismayilov).',
    'zade': 'Persianate "-zade" ("born of"); traditional pre-Soviet & post-Soviet intellectual/merchant form (e.g. Mammadzade, Akhundzade).',
    'zadeh': 'Iranian Azerbaijani / English transliteration of "-zade" (e.g. Tabriz, Ardabil, Tehran records).',
    'beyli': 'Denotes descent from or territory of a "Bey" (landed notable), e.g. Behbudbeyli, Sultanbeyli.',
    'bayli': 'Modern Azerbaijani orthography of "-beyli" (bəyli).',
    'khanli': 'Denotes descent from or clan of a "Khan" (e.g. Javanshir-khanli, Nakhchivanli).',
    'li': 'Turkic associative suffix ("from/belonging to" clan, tribe, or village), e.g. Mammadli, Shikhli.',
    'lu': 'Turkic associative suffix (back-vowel harmony: -lu/-lü), e.g. Afsharlu, Qajarlu, Shamlu.',
    'soy': 'Post-Soviet Azerbaijani civic suffix ("lineage/clan of").',
}

NORTH_CAUCASUS_MARKERS: dict[str, dict[str, str]] = {
    'ossetian_ty': {
        'group': 'Ossetian (Iron / Digor)',
        'note': 'Ossetian plural genitive clan ending -ty / -tæ (e.g. Khetagkaty, Dzagoyty, Plity, Kokoity); frequently Russified to -ov/-ev (Khetagurov, Dzagoev, Pliev).',
    },
    'chechen_ingush': {
        'group': 'Chechen / Ingush',
        'note': (
            'Soviet passports affixed -ov/-ev to a father\'s or grandfather\'s given name (e.g. Dudayev, Aushev, Maskhadov, Kadyrov). '
            'Because multiple unrelated lineages share Islamic given-name surnames, you MUST pair the surname with the family\'s Teip (clan), '
            'Vird (Naqshbandi/Qadiri Sufi brotherhood), and pre-1944 highland/lowland village before searching Memorial/OpenList or Kazakh deportation lists.'
        ),
    },
    'circassian': {
        'group': 'Circassian (Adyghe — Kabardian, Shapsug, Abzakh, Bzhedug, Ubykh)',
        'note': (
            'Three completely divergent surname paths after the 1864 Exile (Tsitsekun): '
            '(1) Caucasus USSR: Adyghe clan name + Russian -ov/-ev (e.g. Kardanov, Shogenov, Tkhakushinov); '
            '(2) Turkey: 1934 Soyadı Kanunu forced ethnic Turkish surnames (e.g. Kafkas, Canpolat, Özdemir), obscuring original Adyghe clan & Tamga; '
            '(3) Jordan/Syria/Palestine: Arabicized nisba surnames (Shishani, Sharkasi, Cherkes, Qabartay, Abaza).'
        ),
    },
    'dagestan': {
        'group': 'Dagestani (Avar, Dargin, Lezgin, Lak, Kumyk, Tabasaran)',
        'note': (
            'Extreme surname collision in Russian -ov/-ev forms (Magomedov, Aliev, Gadzhiev, Omarov, Kurbanov). '
            'Always anchor to the specific mountain aul (village), okrug/rayon, father\'s name (otchestvo), and village tukhum (clan group).'
        ),
    },
}

KNOWN_SURNAME_EXAMPLES: dict[str, dict[str, Any]] = {
    'beridze': {
        'group': 'georgian',
        'subregion': 'West Georgia (Imereti / Guria / Adjara)',
        'meaning': 'From Georgian beri ("monk" or "elder") + West Georgian -dze ("son of").',
    },
    'kuyumjian': {
        'group': 'armenian',
        'subregion': 'Western Armenian / Ottoman Anatolia',
        'meaning': 'From Ottoman Turkish kuyumcu ("goldsmith") + Western Armenian -ian.',
    },
    'mammadzade': {
        'group': 'azerbaijani',
        'subregion': 'Azerbaijan / South Caucasus / Iranian Azerbaijan',
        'meaning': 'From Arabic/Azerbaijani Mammad (Muhammad) + Persianate -zade ("born of"); Soviet-era siblings often recorded as Mammadov / Mamedov.',
    },
    'odisho': {
        'group': 'assyrian-syriac',
        'subregion': 'Assyrian (Hakkari / Urmia / Nineveh Plains)',
        'meaning': 'From Classical Syriac Abdisho / Awdisho ("Servant of Jesus").',
    },
}


def _detect_script(text: str) -> list[str]:
    scripts: set[str] = set()
    for ch in text:
        cp = ord(ch)
        if 0x0530 <= cp <= 0x058F:
            scripts.add('Armenian')
        elif 0x10A0 <= cp <= 0x10FF or 0x1C90 <= cp <= 0x1CBF:
            scripts.add('Georgian')
        elif 0x0400 <= cp <= 0x04FF:
            scripts.add('Cyrillic')
        elif 0x0700 <= cp <= 0x074F:
            scripts.add('Syriac')
        elif 0x0600 <= cp <= 0x06FF:
            scripts.add('Arabic/Persian')
        elif ('A' <= ch <= 'Z') or ('a' <= ch <= 'z') or ch in 'əƏğĞşŞçÇöÖğüÜıİ':
            scripts.add('Latin')
    return sorted(scripts) or ['Unknown']


def _armenian_variants(norm: str, orig: str) -> list[str]:
    variants = {orig}
    if norm.endswith('ian'):
        variants.add(orig[:-3] + 'yan')
        variants.add(orig[:-3] + 'yants')
        variants.add(orig[:-3] + 'iants')
    elif norm.endswith('yan'):
        variants.add(orig[:-3] + 'ian')
        variants.add(orig[:-3] + 'yants')
    elif norm.endswith(('yants', 'iants')):
        variants.add(orig[:-5] + 'yan')
        variants.add(orig[:-5] + 'ian')

    # Common Ter-/Der-, Haji- prefixes
    for pfx in ('der ', 'der-', 'ter ', 'ter-', 'haji ', 'haji-', 'khadzhi ', 'khadzhi-', 'melik ', 'melik-'):
        if norm.startswith(pfx):
            rest = orig[len(pfx):].strip()
            variants.add(rest)
            variants.add('Ter-' + rest)
            variants.add('Der ' + rest)

    # Western <-> Eastern consonant pairs
    swaps = [
        ('kuyumj', 'kouyoumj'), ('kouyoumj', 'kuyumj'),
        ('demirj', 'demirdj'), ('boyaj', 'boyadj'), ('kazanj', 'kazandj'),
        ('bedros', 'petros'), ('petros', 'bedros'),
        ('garabed', 'karapet'), ('karapet', 'garabed'),
        ('krikor', 'grigor'), ('grigor', 'krikor'),
        ('hagop', 'hakob'), ('hakob', 'hagop'),
        ('boghos', 'poghos'), ('poghos', 'boghos'),
        ('mardiros', 'martiros'), ('martiros', 'mardiros'),
        ('haroutoun', 'harutyun'), ('harutyun', 'arutyun'),
    ]
    low = norm
    for a, b in swaps:
        if a in low:
            variants.add(low.replace(a, b).title())
    return sorted(v for v in variants if v)[:14]


def cmd_decode_caucasus_names(args: argparse.Namespace) -> dict[str, Any]:
    raw_surname = args.surname.strip()
    if not raw_surname:
        raise ValueError('--surname must not be empty')
    group = args.group
    norm = strip_accents(raw_surname).lower().replace('ə', 'a').replace('ı', 'i')
    # Normalize spaces/hyphens for suffix matching
    compact = re.sub(r'[\s\-]+', '', norm)
    scripts = _detect_script(raw_surname)

    analyses: list[dict[str, Any]] = []
    search_variants: set[str] = {raw_surname}
    traps: list[str] = []

    if compact in KNOWN_SURNAME_EXAMPLES:
        ex = KNOWN_SURNAME_EXAMPLES[compact]
        analyses.append({
            'matched_pattern': f'Curated exemplar ({ex["group"]})',
            'subregion': ex['subregion'],
            'meaning': ex['meaning'],
        })

    # --- Armenian ---
    if group in ('all', 'armenian'):
        arm_hits: list[str] = []
        if norm.startswith(('ter-', 'ter ', 'der-', 'der ')):
            arm_hits.append(
                'Prefix Ter-/Der- (Eastern Ter-, Western Der-): hereditary marker of descent from a '
                'married Armenian Apostolic priest (kahanay/der hayr), NOT feudal nobility. Frequently '
                'dropped on US arrival manifests & naturalizations (e.g. Der Stepanian -> Stepanian / Stephens).'
            )
            traps.append('US/Diaspora Prefix Truncation: always search both WITH and WITHOUT Ter-/Der-.')
        if norm.startswith(('haji-', 'haji ', 'khadzhi-', 'khadzhi ')):
            arm_hits.append(
                'Prefix Haji-/Khadzhi-: denotes an ancestor who completed a Christian pilgrimage to Jerusalem '
                '(Mahdesi/Haji); high-prestige pre-1915 Ottoman/Caucasus family marker.'
            )
        if norm.startswith(('melik-', 'melik ', 'bek-', 'beg-')):
            arm_hits.append(
                'Prefix Melik-/Bek-: Karabakh, Syunik/Zangezur, or Lori hereditary district lordship (melikdom).'
            )

        if compact.endswith(('yants', 'iants', 'ents', 'unts')):
            arm_hits.append(
                'Suffix -yants / -iants / -ents / -unts: classic Karabakh/Artsakh, Syunik, Baku, Tiflis & '
                'Iranian-Armenian (New Julfa/Urmia) clan patronymic; Soviet passports often standardized to -yan.'
            )
        elif compact.endswith(('uni', 'ouni')):
            arm_hits.append(
                'Suffix -uni / -ouni: ancient Armenian nakharar / noble or classical learned surname pattern '
                '(e.g. Bagratuni, Amatuni, Rshtuni, Pahlavuni).'
            )
        elif compact.endswith('ian'):
            arm_hits.append(
                'Suffix -ian: standard Western Armenian, Ottoman Anatolian & North American/French diaspora '
                'spelling (often interchangeable with Eastern Armenian -yan in modern catalogs).'
            )
        elif compact.endswith('yan'):
            arm_hits.append(
                'Suffix -yan: standard Eastern Armenian, Tsarist/Soviet & Republic of Armenia passport '
                'transliteration (interchangeable with Western -ian).'
            )
        elif compact.endswith(('ov', 'ev')) and any(s in compact for s in ('arutyun', 'oganes', 'sarkis', 'akop', 'grigor', 'martiros', 'ter', 'melik')):
            arm_hits.append(
                'Russified Caucasus Armenian -ov/-ev (e.g. Ter-Oganesov, Arutyunov, Akopov, Melikov): common in '
                '19th-c. Tiflis, Baku, Astrakhan & Imperial Russian military/civil lists.'
            )

        for stem, info in ARMENIAN_STEMS.items():
            if stem in compact:
                arm_hits.append(f'Stem "{stem}": {info["meaning"]}. Common variants: {info["variants"]}.')
                for v in info['variants'].split(','):
                    search_variants.add(v.split('(')[0].strip())

        if arm_hits or group == 'armenian':
            for v in _armenian_variants(norm, raw_surname):
                search_variants.add(v)
            traps.append(
                'Western vs Eastern Armenian Phonetic Shift: b<->p, d<->t, g<->k, j<->ch, dz<->ts '
                '(e.g. Bedrosian/Petrosyan, Garabedian/Karapetyan, Krikorian/Grigoryan, Hagopian/Hakobyan).'
            )
            traps.append(
                'US Manifest "Turkey in Asia" Trap: pre-1923 Ottoman Armenians were usually recorded under '
                '"Turkey", "Turkey in Asia", or "Armenia", and clerks dropped Ter-/Der- or Anglicized stems.'
            )
            analyses.append({
                'group': 'armenian',
                'findings': arm_hits or ['No explicit Armenian suffix/stem matched; check -ian/-yan/-yants/Ter-/Der- variants.'],
            })

    # --- Assyrian / Syriac / Chaldean ---
    if group in ('all', 'assyrian-syriac'):
        asy_hits: list[str] = []
        if re.match(r'^(bet|beth|beit|be)[\s\-]', norm):
            asy_hits.append(
                'Prefix Bet-/Beth-/Beit- ("House of"): denotes extended Assyrian/Syriac tribal household or clan '
                '(e.g. Bet-Shimon, Beth-Gorgis, Bet-Tamraz).'
            )
        if re.match(r'^bar[\s\-]', norm):
            asy_hits.append('Prefix Bar- ("Son of"): Aramaic/Syriac patronymic (e.g. Bar-Shimon, Bar-Yonan).')
        if re.match(r'^mar[\s\-]', norm):
            asy_hits.append('Prefix Mar- ("Lord / Saint / Bishop"): ecclesiastical or patriarchal lineage marker (e.g. Mar-Shimon).')
        if re.match(r'^(qasha|kasha|malik|malek|shamasha|raban)[\s\-]', norm) or compact.startswith(('qasha', 'kasha', 'malik', 'malek')):
            asy_hits.append(
                'Ecclesiastical / Tribal Title Stem (Qasha/Kasha = priest, Malik = Hakkari Ashirat tribal chieftain, '
                'Shamasha = deacon, Raban = monk).'
            )
        for stem, info in ASSYRIAN_STEMS.items():
            if stem in compact:
                asy_hits.append(f'Assyrian/Syriac Stem "{stem}": {info["meaning"]}. Variants: {info["variants"]}.')
                for v in info['variants'].split(','):
                    search_variants.add(v.split('(')[0].strip())

        if compact.endswith(('ov', 'ev', 'off')) and any(s in compact for s in ('baba', 'yonan', 'sargis', 'shimun', 'georg', 'yaqub', 'tamraz')):
            asy_hits.append(
                'Iranian/Soviet-Assyrian Russification (-ov/-ev/-off): Urmia Assyrians who fled to Tbilisi, '
                'Armenia (Arzni, Dimitrov, Verin Dvin), or Russia (Krasnodar/Urmiya) adopted Russian -ov/-ev endings '
                '(e.g. Babayev, Yonanov, Sargisov).'
            )

        if asy_hits or group == 'assyrian-syriac':
            traps.append(
                'Eastern (Madnhaya) vs Western (Serto/Turoyo) Syriac Vowel & Consonant Shift: a<->o '
                '(Qasha/Qasho, Awdisho/Abdisho/Odisho, Yohannan/Yuhannon); also US manifests often list Assyrians as '
                '"Syrian", "Persian", "Turkish", or "Chaldean".'
            )
            analyses.append({
                'group': 'assyrian-syriac',
                'findings': asy_hits or ['Check Assyrian/Syriac prefixes (Bet-/Bar-/Mar-/Qasha-/Malik-) and Urmia/Hakkari clan names.'],
            })

    # --- Georgian ---
    if group in ('all', 'georgian'):
        geo_hits: list[str] = []
        for sfx, region, desc in GEORGIAN_SURNAME_PATTERNS:
            if compact.endswith(sfx):
                geo_hits.append(f'Suffix -{sfx}: {region}. {desc}')
                if sfx in ('shvili', 'dze', 'iani', 'ia'):
                    # Provide 19th-c Russian spelling variant
                    search_variants.add(raw_surname + ' (Russian: -швили/-дзе/-иани)')
        if compact.endswith(('ov', 'ev')) and any(k in compact for k in ('bagrat', 'tsitsian', 'barat', 'andronik', 'chavchavadz', 'amirejib')):
            geo_hits.append('19th-c. Tsarist Russified Georgian noble surname (-ov/-ev for -shvili/-dze/-i).')
        if geo_hits or group == 'georgian':
            traps.append(
                'Georgian Script & Consonants: Georgian (Mkhedruli) has no uppercase/lowercase and distinguishes ejective '
                'stops (k/q, t/t\', p/p\', ts/ts\', ch/ch\'); historical Russian records drop ejectives and render ჯ as dzh and ყ as k/kh.'
            )
            analyses.append({
                'group': 'georgian',
                'findings': geo_hits or ['Check regional Georgian endings: -shvili (East), -dze (West), -ia/-ava/-ua (Mingrelian), -iani (Svan), -uri/-uli (Highland).'],
            })

    # --- Azerbaijani & Turkic ---
    if group in ('all', 'azerbaijani'):
        az_hits: list[str] = []
        for sfx, desc in AZERBAIJANI_TRAPS.items():
            if compact.endswith(sfx):
                az_hits.append(f'Suffix -{sfx}: {desc}')
                if sfx == 'ov':
                    base = raw_surname[:-2]
                    search_variants.update({base + 'zade', base + 'zadeh', base + 'li', base + 'ly'})
                elif sfx in ('zade', 'zadeh'):
                    base = raw_surname[:-len(sfx)]
                    search_variants.update({base + 'ov', base + 'ev', base + 'li', base + 'zade', base + 'zadeh'})
        if 'oglu' in compact or 'ogly' in compact or 'qizi' in compact or 'kyzy' in compact:
            az_hits.append(
                'Pre-Soviet Patronymic (oğlu / ogly = "son of", qızı / kyzy = "daughter of"): standard in 1886 '
                'Transcaucasian Family Lists and Tsarist metric books before 1920s–30s -ov/-ev consolidation.'
            )
        if any(t in compact for t in ('karbalai', 'kerbalai', 'mashadi', 'meshedi', 'haji', 'gadzh', 'akhund', 'mirza')):
            az_hits.append(
                'Pilgrimage / Honorific Prefix (Karbalai, Mashadi, Haji, Akhund, Mirza): routinely prefixed to fathers\' '
                'names in 19th-c. Muslim registers and retained or dropped unpredictably in Soviet passports.'
            )
        if az_hits or group == 'azerbaijani':
            traps.append(
                '4-Alphabet Shift (Arabic pre-1929 -> Yanalif Latin 1929-39 -> Cyrillic 1939-91 -> Modern Latin 1991+): '
                'ə/a/e, ğ/gh/г, ş/sh/ш, ç/ch/ч, x/kh/х, q/g/г shift across records (e.g. Məmmədov / Мамедов / Mamedov / Mammadov).'
            )
            traps.append(
                'Iranian vs Republic of Azerbaijan Split: Iranian Azerbaijanis (Tabriz/Ardabil/Urmia) follow Iran\'s '
                '1925 Sajl-e Ahval surname law (-i, -pour, -zadeh), NOT Soviet -ov/-ev.'
            )
            analyses.append({
                'group': 'azerbaijani',
                'findings': az_hits or ['Check Soviet -ov/-ev <-> -zade/-li/-beyli/-khanli and pre-Soviet oglu/qizi patronymics.'],
            })

    # --- North Caucasus ---
    if group in ('all', 'north-caucasus'):
        nc_hits: list[str] = []
        if compact.endswith(('ty', 'tae', 'ta')) or any(k in compact for k in ('khetag', 'dzago', 'gass', 'pliev', 'tskhovreb', 'koko')):
            nc_hits.append(f'{NORTH_CAUCASUS_MARKERS["ossetian_ty"]["group"]}: {NORTH_CAUCASUS_MARKERS["ossetian_ty"]["note"]}')
            if compact.endswith('ty'):
                search_variants.add(raw_surname[:-2] + 'ov')
            elif compact.endswith(('ov', 'ev')):
                search_variants.add(raw_surname[:-2] + 'ty')
        if any(k in compact for k in ('shishani', 'sharkasi', 'cherkes', 'qabartay', 'kardan', 'shogen', 'tkhakush', 'kambek', 'canpolat', 'kafkas')):
            nc_hits.append(f'{NORTH_CAUCASUS_MARKERS["circassian"]["group"]}: {NORTH_CAUCASUS_MARKERS["circassian"]["note"]}')
        if any(k in compact for k in ('kadyr', 'duda', 'maskhad', 'aush', 'zyazik', 'basay', 'gela', 'arsan', 'umalat', 'benoy')):
            nc_hits.append(f'{NORTH_CAUCASUS_MARKERS["chechen_ingush"]["group"]}: {NORTH_CAUCASUS_MARKERS["chechen_ingush"]["note"]}')
        if any(k in compact for k in ('magomed', 'gadzh', 'omar', 'kurban', 'abdul', 'rabadan', 'ramazan', 'gamzat', 'aliev')):
            nc_hits.append(f'{NORTH_CAUCASUS_MARKERS["dagestan"]["group"]}: {NORTH_CAUCASUS_MARKERS["dagestan"]["note"]}')
        if not nc_hits and group == 'north-caucasus':
            nc_hits.extend([
                f'{NORTH_CAUCASUS_MARKERS["chechen_ingush"]["group"]}: {NORTH_CAUCASUS_MARKERS["chechen_ingush"]["note"]}',
                f'{NORTH_CAUCASUS_MARKERS["circassian"]["group"]}: {NORTH_CAUCASUS_MARKERS["circassian"]["note"]}',
                f'{NORTH_CAUCASUS_MARKERS["ossetian_ty"]["group"]}: {NORTH_CAUCASUS_MARKERS["ossetian_ty"]["note"]}',
                f'{NORTH_CAUCASUS_MARKERS["dagestan"]["group"]}: {NORTH_CAUCASUS_MARKERS["dagestan"]["note"]}',
            ])
        if nc_hits:
            analyses.append({
                'group': 'north-caucasus',
                'findings': nc_hits,
            })

    return {
        'status': 'DETERMINISTIC_ONOMASTIC_ANALYSIS',
        'input_surname': raw_surname,
        'normalized_stem': norm,
        'detected_scripts': scripts,
        'target_group_filter': group,
        'morphological_analyses': analyses,
        'search_variants_to_query': sorted(search_variants),
        'critical_traps': traps,
    }


# =============================================================================
# 6. route-group (Deep VERIFIED vs DOCUMENTED Archival Playbooks)
# =============================================================================
GROUP_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'western-armenian-ottoman': {
        'title': 'Western Armenian (Ottoman Empire / Anatolia / Cilicia & Global Diaspora)',
        'historical_geography': (
            'Six Eastern Vilayets (Erzurum, Van, Bitlis, Mamuretülaziz/Harput, Diyarbakır, Sivas), Trebizond, '
            'Cilicia/Adana, Constantinople, Smyrna/İzmir, and post-1915 refugee hubs in Aleppo, Beirut/Antelias, '
            'Jerusalem, Athens/Syros, Marseille/Lyon/Paris, and US hubs (Fresno, Watertown, Worcester, Providence, Detroit).'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Ottoman vilayet/kaza/village names across hy, hyw, tr, ar, ku, en + coords',
            'nara-caucasus-near-east: query NARA RG 59 State Dept consular files (Harput, Constantinople, Aleppo, Trebizond) & RG 85 manifests',
            'ia-caucasus-levant: search Near East Relief reports, Armenian-American directories & Ottoman vilayet studies',
            'europeana-caucasus: search European museum, photographic & library holdings for Western Armenian collections',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Houshamadyan (houshamadyan.org)',
                'status': 'DOCUMENTED',
                'coverage': 'Vilayet-by-vilayet memory-book reconstruction, 1840s–1914 Ottoman village lists, family photos & dialects.',
            },
            {
                'name': 'OFPRA France — Armenian Stateless Refugee Dossiers (Nansen Passports)',
                'status': 'DOCUMENTED (Access-restricted to descendants / formal request)',
                'coverage': '~65,000+ stateless Armenian refugees in France (1920s–1950s); dossiers frequently contain hand-drawn family histories, Nansen passport photos, parents\' names & exact Ottoman birth villages.',
            },
            {
                'name': 'Near East Relief (NER) Orphanage Files (1915–1930 — Rockefeller Archive Center / NARA / Aleppo & Antelias)',
                'status': 'DOCUMENTED',
                'coverage': '132,000+ Armenian, Greek & Assyrian orphans across Aleppo, Beirut, Antelias, Jerusalem, Athens/Syros & Alexandropol (Gyumri); intake logs record hometown & murdered/missing parents.',
            },
            {
                'name': 'Ottoman Archives (BOA, Istanbul) & Nüfus Defterleri (1830s–1914)',
                'status': 'DOCUMENTED (Onsite / researcher / e-Devlet for Turkish citizens)',
                'coverage': 'Ottoman household population registers organized by kaza, mahalle/village & millet (Ermeni = Apostolic, Katolik, Protestan).',
            },
            {
                'name': 'Armenian Apostolic Patriarchate of Constantinople & Jerusalem + Mekhitarist Archives (Venice/Vienna)',
                'status': 'DOCUMENTED',
                'coverage': 'Surviving pre-1915 parish registers, 1913–14 Patriarchate census statistics, and diaspora parish records (US Eastern/Western Dioceses & Prelacies).',
            },
        ],
        'key_traps': [
            'US manifests before 1923 say "Turkey", "Turkey in Asia", or "Syria" rather than "Armenia".',
            'Dual Ottoman village names: Armenian name (e.g. Kharpert/Mezire, Chunkush, Palu, Everek) vs Ottoman/modern Turkish name.',
            'Ter-/Der- prefix dropped or Americanized on arrival; always query both forms via decode-caucasus-names.',
        ],
    },
    'eastern-armenian-caucasus': {
        'title': 'Eastern Armenian (Russian Empire, Soviet Armenia, Georgia, Azerbaijan & Iran)',
        'historical_geography': (
            'Erivan Governorate (Yerevan, Alexandropol/Gyumri, Etchmiadzin, Kars Oblast 1878–1918), Tiflis & Baku '
            'Governorates, Elisabethpol Governorate (Ganja, Shushi/Karabakh, Zangezur), and Iranian Armenia (Tabriz, Urmia, Salmas, New Julfa/Isfahan).'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Tsarist/Soviet/Armenian town shifts (Alexandropol <-> Leninakan <-> Gyumri; Karaklis <-> Kirovakan <-> Vanadzor)',
            'ia-caucasus-levant: search digitized Kavkazskiy Kalendar (1845–1917) & Tsarist Caucasus directories',
            'nara-caucasus-near-east: query 1918–1924 Caucasus diplomatic & Alexandropol Near East Relief files',
            'europeana-caucasus: search European collections on Tiflis, Erivan & Caucasus Armenians',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'National Archives of Armenia (armarchive.am, Yerevan)',
                'status': 'DOCUMENTED (Written request / onsite / Armenian Apostolic metrical books)',
                'coverage': 'Armenian Apostolic Church metrical books (1830s–1920), 1831–1873 Kameralnye opisaniya (tax/family surveys), 1886 Family Lists, Kars Oblast & Van/Erzurum 1915 refugee registration lists.',
            },
            {
                'name': '1886 Transcaucasian Family Lists (Posemeynye spiski)',
                'status': 'DOCUMENTED (Held in National Archives of Armenia, Georgia & Azerbaijan ARDTA)',
                'coverage': 'Village-by-village household census across Erivan, Tiflis, Baku, Elisabethpol, Kutaisi & Kars naming every male household member, ages, and sometimes women/estates.',
            },
            {
                'name': 'Kavkazskiy Kalendar (1845–1917) & OpenList / Pamyat Naroda',
                'status': 'VERIFIED (Kavkazskiy Kalendar via IA CLI) / DOCUMENTED (OpenList/Pamyat Naroda)',
                'coverage': 'Tsarist civil/military officials, merchants & teachers + WWII Red Army (Armenian 89th Taman Division) & 1937–38/1949 Soviet deportations.',
            },
            {
                'name': 'National Archives of Georgia (archive.gov.ge) & Azerbaijan ARDTA (milliarxiv.gov.az)',
                'status': 'DOCUMENTED',
                'coverage': 'Essential for huge pre-1920 Armenian communities in Tiflis, Baku, Shushi, Ganja, Shamakhi & Batumi (including Armenian Apostolic & Catholic metrical books held locally).',
            },
        ],
        'key_traps': [
            'Julian Old Style calendar used in Russian Empire metrical books until Feb 1918 (+12 days 19th c., +13 days 20th c.).',
            'Karabakh/Baku/Tiflis Armenians frequently carried -yants/-iants or Russified -ov/-ev forms alongside -yan.',
            '1949 Stalinist deportation of Dashnak-suspects & Western Armenian repatriates ("axparner") from Soviet Armenia to Altai Krai (check OpenList & Armenia archive files).',
        ],
    },
    'assyrian-syriac-chaldean': {
        'title': 'Assyrian, Syriac (Suryoyo) & Chaldean Lineages (Hakkari, Urmia, Tur Abdin, Nineveh & Diaspora)',
        'historical_geography': (
            'Urmia & Salmas Plains (NW Iran), Hakkari Mountains (Ashirat districts: Tyari, Tkhuma, Baz, Jilu, Diz), '
            'Tur Abdin & Mardin/Diyarbakır (SE Turkey), Nineveh Plains (Mosul, Alqosh, Tel Keppe), Soviet Caucasus '
            '(Armenia, Georgia, Krasnodar "Urmiya"), and diaspora hubs (Chicago, Turlock, Detroit, Yonkers, Sydney, Södertälje).'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Syriac (arc), Arabic (ar), Kurdish (ku), Turkish (tr), Persian (fa) & Armenian (hy) village names',
            'nara-caucasus-near-east: search US consular dispatches from Urmia, Tabriz, Harpoot & Mosul + Near East Relief logs',
            'ia-caucasus-levant: search American Presbyterian Urmia mission reports, Archbishop of Canterbury Mission & travelogues',
            'europeana-caucasus: search European Syriac manuscript & missionary holdings',
        ],
        'documented_archives_and_portals': [
            {
                'name': '1918–1921 Baqubah Refugee Camp Lists (Iraq — UK TNA FO/CO & British India Office IOR)',
                'status': 'DOCUMENTED',
                'coverage': '~40,000–50,000 Assyrian & Armenian survivors evacuated from Urmia/Hakkari to British-administered Baqubah and Mindan camps; nominal rolls & tribal breakdowns.',
            },
            {
                'name': 'Urmia Mission Archives (Presbyterian Historical Society Philadelphia, French Lazarist Paris, Russian Orthodox Tiflis)',
                'status': 'DOCUMENTED',
                'coverage': '1835–1918 church registers, college rosters (Urmia College / Fiske Seminary), medical & relief lists.',
            },
            {
                'name': 'Tur Abdin & Nineveh Plains Church Registers (Syriac Orthodox / Chaldean Catholic / Church of the East)',
                'status': 'DOCUMENTED (Parish / Patriarchate custody)',
                'coverage': 'Baptism, marriage & ordination books in Midyat, Mardin, Deyrulzafaran, Mor Gabriel, Alqosh, Tel Keppe & Baghdad; diaspora registers in Chicago (Mar Sargis), Turlock, Detroit & Södertälje.',
            },
            {
                'name': 'Soviet Assyrians (Arzni/Dimitrov/Verin Dvin in Armenia, Gardabani in Georgia, Urmiya in Krasnodar) — OpenList',
                'status': 'DOCUMENTED',
                'coverage': '1937–38 Great Terror & 1949–50 deportations to Siberia/Kazakhstan under nationality "ассириец" or "айсор" (Aisor — crucial pre-1930s Soviet ethnonym!).',
            },
        ],
        'key_traps': [
            'Pre-1930s Russian/Soviet documents use the exonym "Айсор" (Aisor) instead of "Ассириец" (Assirian).',
            'US manifests list Assyrians from Iran/Turkey/Iraq as "Persian", "Syrian", "Turkish", or "Chaldean" rather than "Assyrian".',
            'Iranian Assyrians adopted fixed surnames under Iran\'s 1925 Sajl-e Ahval (sometimes splitting brothers across tribal vs father\'s-name surnames).',
        ],
    },
    'georgian': {
        'title': 'Georgian (Kartli, Kakheti, Imereti, Guria, Samegrelo, Svaneti, Adjara & Mountain Provinces)',
        'historical_geography': (
            'Tiflis & Kutaisi Governorates, Batum Oblast (1878–1918), Sukhumi Okrug (Abkhazia), South Ossetia, and '
            'post-1921 Paris/Leuville Georgian political diaspora.'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Georgian (ka), Russian (ru), Turkish (tr) & Armenian (hy) town names & admin hierarchy',
            'ia-caucasus-levant: search Kavkazskiy Kalendar (1845–1917), Tiflis nobility lists & Caucasus travelogues',
            'nara-caucasus-near-east: search 1918–1921 Democratic Republic of Georgia diplomatic & Batum consular records',
            'europeana-caucasus: search Leuville/Paris/European Georgian manuscript & photo holdings',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'National Archives of Georgia (archive.gov.ge, Tbilisi & regional Kutaisi/Batumi/Gori archives)',
                'status': 'DOCUMENTED (Portal + paid/formal archival request)',
                'coverage': 'Georgian Orthodox, Armenian Apostolic, Catholic, Lutheran & Jewish metrical books (1820s–1921), 1886 Family Lists, Kameralnye opisaniya (1804–1873), Noble Assembly (Dvoryanskoye sobraniye) pedigrees & opened Soviet KGB/NKVD files.',
            },
            {
                'name': 'Georgian Noble Genealogy & Tsarist Military Service Files (RGVIA Moscow / Tbilisi)',
                'status': 'DOCUMENTED',
                'coverage': '19th-c. Tavadi (princely) & Aznauri (petty noble) confirmation dossiers with multi-generation pedigrees.',
            },
            {
                'name': 'OFPRA France & Leuville-sur-Orge (1921 Democratic Republic of Georgia Émigrés)',
                'status': 'DOCUMENTED',
                'coverage': 'Nansen stateless files for Georgian Menshevik & military refugees in France.',
            },
        ],
        'key_traps': [
            'Region is encoded in the suffix (-shvili East, -dze West, -ia/-ava/-ua Mingrelia, -iani Svaneti, -uri/-uli Highlands).',
            'Julian calendar in Orthodox metrical books until 1918 (+12/+13 days).',
            'Adjara / Batumi / Artvin (Laz/Muslim & Christian Georgian) were under Ottoman control until 1878 (check Ottoman registers pre-1878, Batum Oblast 1878–1918).',
        ],
    },
    'azerbaijani-turkic': {
        'title': 'Azerbaijani & South Caucasus Turkic (Republic of Azerbaijan, Borchali/Georgia, Derbent & Iranian Azerbaijan)',
        'historical_geography': (
            'Baku Governorate (Baku, Quba, Shamakhi, Lankaran, Javad, Goychay), Elisabethpol Governorate (Ganja, Shushi, '
            'Gazakh, Nukha/Shaki, Zangezur), Nakhchivan & Erivan uyezds, Borchali (Georgia), Derbent (Dagestan), and Tabriz/Ardabil/Urmia (Iran).'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Azerbaijani (az), Russian (ru), Armenian (hy), Persian (fa) & Turkish (tr) place shifts (Yelizavetpol <-> Ganja)',
            'ia-caucasus-levant: search Kavkazskiy Kalendar (1845–1917) & Tsarist Transcaucasian statistical collections',
            'europeana-caucasus: search European Orientalist & Baku/Caucasus photo/text archives',
            'nara-caucasus-near-east: search 1918–1920 Baku consular & oil-field relief records',
        ],
        'documented_archives_and_portals': [
            {
                'name': 'Azerbaijan State Historical Archive — ARDTA (milliarxiv.gov.az, Baku)',
                'status': 'DOCUMENTED (Formal archival inquiry / onsite)',
                'coverage': '1886 Transcaucasian Family Lists (Posemeynye spiski), Kameralnye opisaniya (1831–1873), Transcaucasian Spiritual Boards (Sunni & Shia) marriage/birth/death registers, Baku City Duma & multi-confessional funds.',
            },
            {
                'name': 'Pamyat Naroda, OBD Memorial & OpenList',
                'status': 'DOCUMENTED',
                'coverage': 'WWII Red Army soldiers (416th Taganrog Division etc.) & 1937–38 Stalinist repression / 1948–53 resettlement records.',
            },
            {
                'name': 'Iranian Civil Registration (Sabt-e Ahval) & Qajar-era Endowments (for Iranian Azerbaijan / South Azerbaijan)',
                'status': 'DOCUMENTED',
                'coverage': 'Post-1925 Shenasnameh identity books in Tabriz, Ardabil, Urmia, Khoy & Zanjan.',
            },
        ],
        'key_traps': [
            'Pre-1920 Muslim records use "oglu" / "qizi" patronymics rather than fixed surnames, and Tsarist clerks frequently entered all Turkic Muslims as "Татарин" (Tatar / Caucasian Tatar) before "Азербайджанец" standardized in the 1930s!',
            'Four alphabet shifts (Arabic -> Yanalif Latin -> Cyrillic -> Modern Latin) mutate spellings dramatically.',
            'Cross-border families between Baku/Nakhchivan/Astara and Tabriz/Ardabil were split in 1937–38 ("Iranian Operation").',
        ],
    },
    'chechen-ingush-circassian-dagestan': {
        'title': 'North Caucasus (Chechen, Ingush, Circassian/Adyghe, Ossetian & Dagestani Peoples)',
        'historical_geography': (
            'Terek Oblast (Grozny, Vladikavkaz, Nazran, Nalchik), Kuban Oblast (Maykop, Krasnodar), Dagestan Oblast '
            '(Temir-Khan-Shura/Buynaksk, Derbent, Petrovsk/Makhachkala), 1944–1957 Kazakh/Kyrgyz deportation settlements, '
            'and post-1864 Ottoman Muhacir settlements (Turkey, Jordan, Syria, Israel Kfar Kama/Rehaniya).'
        ),
        'verified_cli_tools': [
            'wikidata-caucasus-places: resolve Chechen (ce), Ossetian (os), Russian (ru), Turkish (tr) & Arabic (ar) place names + coords',
            'ia-caucasus-levant: search Kavkazskiy Kalendar, Terek/Kuban/Dagestan statistical yearbooks & 19th-c Caucasus ethnography',
            'europeana-caucasus: search European Circassian, Chechen & Dagestan collections',
            'nara-caucasus-near-east: search post-WWII DP, North Caucasus & Ottoman consular mentions',
        ],
        'documented_archives_and_portals': [
            {
                'name': '1944 Operation Lentil (Chechevitsa) Deportation & Special Settlement Files (Kazakhstan, Kyrgyzstan & GARF Moscow)',
                'status': 'DOCUMENTED (Archival request; partial indexing in OpenList / Memorial)',
                'coverage': '~496,000+ Chechens & Ingush deported Feb 23, 1944 (plus Karachays & Balkars in 1943–44) to Pavlodar, Karaganda, Akmola, Almaty & Bishkek/Osh; special commandant (spetskomendatura) family lists preserve 3 generations.',
            },
            {
                'name': '1864 Circassian Exile (Tsitsekun / Muhacir) — Ottoman Muhacirin Komisyonu (BOA Istanbul) & Jordan/Syria Registers',
                'status': 'DOCUMENTED',
                'coverage': 'Ottoman Refugee Commission ship & settlement ledgers tracking Adyghe, Abkhaz & Ubykh clans landing at Trabzon, Samsun, Sinop & Varna, settled across Anatolia, Jordan (Amman, Jerash, Wadi al-Sir) & Syria (Golan/Quneitra).',
            },
            {
                'name': 'CGARD Dagestan (Makhachkala), Archive Service of Chechen Republic (Grozny), North Ossetia (Vladikavkaz) & Kabardino-Balkaria (Nalchik)',
                'status': 'DOCUMENTED',
                'coverage': '1886 Dagestan/Terek family lists, mountain aul (village) tax/household books, Tsarist Kabardian/Ossetian nobility rolls & ZAGS vital registries (1920s+, 75/100-year privacy locks).',
            },
            {
                'name': 'Pamyat Naroda & OBD Memorial',
                'status': 'DOCUMENTED',
                'coverage': 'WWII Red Army service records for Dagestani, Ossetian, Circassian, Chechen & Ingush soldiers (including pre-1944 conscripts).',
            },
        ],
        'key_traps': [
            'Chechen & Ingush surnames are mostly 20th-c. patronymics in -ov/-ev; you MUST record the Teip (clan) and Vird (Sufi brotherhood) to separate homonyms.',
            'Turkic/Caucasian Muslims in Tsarist records may be labeled "Горцы" (Mountaineers / Gortsy) or by tribe rather than modern republic names.',
            'Turkish Circassians lost Adyghe clan names under the 1934 Soyadı Kanunu — recover the original l\'aqo/tamga via elder oral history and village origin (köy) before searching Caucasus or Ottoman records.',
        ],
    },
}


def cmd_route_group(args: argparse.Namespace) -> dict[str, Any]:
    pb = GROUP_PLAYBOOKS[args.group]
    year_guidance: str | None = None
    if args.year is not None:
        y = args.year
        if args.group == 'western-armenian-ottoman':
            if y < 1915:
                year_guidance = f'{y}: Pre-Genocide Ottoman Empire — check Ottoman Nüfus registers (BOA), Houshamadyan vilayet books & Patriarchate stats.'
            elif 1915 <= y <= 1923:
                year_guidance = f'{y}: Genocide & displacement window — prioritize Near East Relief orphan intake logs (Aleppo/Beirut/Alexandropol/Syros), US Consular dispatches (RG 59), and Aleppo/Beirut transit lists.'
            else:
                year_guidance = f'{y}: Post-1923 Diaspora/Stateless window — prioritize French OFPRA Nansen Passport dossiers, US/South American naturalizations (C-Files/AR-2), and Beirut/Aleppo parish books.'
        elif args.group in ('eastern-armenian-caucasus', 'georgian', 'azerbaijani-turkic'):
            if y < 1918:
                year_guidance = f'{y}: Imperial Russian Empire — dates are Julian Old Style (+12/+13 days); target 1886 Family Lists, Kameralnye opisaniya, church metrical books & Kavkazskiy Kalendar.'
            elif 1918 <= y <= 1921:
                year_guidance = f'{y}: Independent First Republics & Civil War — check NARA Caucasus diplomatic dispatches, early ZAGS/church overlap, and 1921 émigré/Nansen routes.'
            else:
                year_guidance = f'{y}: Soviet era — ZAGS civil vital registries (75–100 yr privacy), Pamyat Naroda (1941–45), and OpenList / state security archives (1937–38 & 1949 deportations).'
        elif args.group == 'assyrian-syriac-chaldean':
            if y < 1915:
                year_guidance = f'{y}: Pre-Sayfo — check Urmia Presbyterian/Lazarist/Russian Orthodox mission lists, Tur Abdin monasteries & Ottoman Nüfus (Mardin/Hakkari).'
            elif 1915 <= y <= 1922:
                year_guidance = f'{y}: Sayfo & Exodus — prioritize 1918–1921 Baqubah/Mindan refugee camp rolls (UK TNA/IOR), NARA Urmia/Tabriz consular files, and Tbilisi/Armenia refugee counts.'
            else:
                year_guidance = f'{y}: Post-1922 — check 1925 Iranian Sajl-e Ahval (Urmia/Rezaiyeh), Iraq 1933 Simele aftermath, Soviet "Aisor/Assirian" OpenList files, and Chicago/Turlock/Detroit/Sydney parish books.'
        elif args.group == 'chechen-ingush-circassian-dagestan':
            if y < 1865:
                year_guidance = f'{y}: Caucasian War & 1864 Circassian Exile (Tsitsekun) — check Ottoman Muhacirin Komisyonu (BOA) & Terek/Kuban Tsarist military lists.'
            elif 1865 <= y <= 1917:
                year_guidance = f'{y}: Tsarist Terek/Kuban/Dagestan Oblasts (Julian OS) — target 1886 Family Lists, Kavkazskiy Kalendar & CGARD Makhachkala.'
            elif 1943 <= y <= 1957:
                year_guidance = f'{y}: 1944 Operation Lentil (Chechevitsa) deportation & Kazakh/Kyrgyz special settlement — check special commandant lists, OpenList & Memorial.'
            else:
                year_guidance = f'{y}: Soviet/Post-Soviet or Turkish/Levantine diaspora — check ZAGS (subject to privacy locks), Pamyat Naroda, or 1934 Turkish Soyadı / Jordan-Syria Adyghe clan histories.'

    return {
        'status': 'DETERMINISTIC_ARCHIVAL_PLAYBOOK',
        'group': args.group,
        'year': args.year,
        'year_specific_guidance': year_guidance,
        'playbook': pb,
        'living_privacy_and_ethics_firewall': [
            'Never publish or expose personal records of living descendants, refugees, or modern ZAGS/OFPRA/deportation survivors without explicit consent.',
            'Never treat Soviet nationality labels ("Tatar", "Aisor", "Mountaineer") or pre-1923 US manifest "Turkey" as biological ethnicity.',
            'Verify every link across independent primary records (GPS standard) before merging homonymous patronymic surnames.',
        ],
    }


def write_output(data: dict[str, Any], output_path: str | None) -> None:
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        print(f'Success! Data written to: {output_path}')
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Armenian, Assyrian/Syriac, Georgian, Azerbaijani & North Caucasus Genealogy CLI (stdlib-only, 1 req/s fcntl rate-limited)',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. wikidata-caucasus-places
    p_wd = sub.add_parser(
        'wikidata-caucasus-places',
        help='Resolve multilingual historical/modern village & city names (hy, hyw, ka, az, ru, tr, ar, ku, en, fa, ce, os, arc) + P625 coords',
    )
    p_wd.add_argument('--query', required=True, help='Place or figure name, e.g. "Harput", "Tbilisi", "Urmia", "Gyumri", "Grozny"')
    p_wd.add_argument('--language', default='en', help='Primary search language (default en)')
    p_wd.add_argument('--kind', default='any', choices=['any', 'place', 'person'], help='Filter entity kind (default any)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15, default 5)')
    p_wd.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path (prints JSON to stdout if omitted)')

    # 2. nara-caucasus-near-east
    p_na = sub.add_parser(
        'nara-caucasus-near-east',
        help='Query NARA Catalog v3 scoped to Armenian/Assyrian/Caucasus, Near East Relief, 1915-1930 consular & naturalization records',
    )
    p_na.add_argument('--query', default='', help='Search query, e.g. "Near East Relief", "Harput", "Urmia", "Tiflis"')
    p_na.add_argument('--naid', default=None, help='Optional exact NARA National Archives Identifier')
    p_na.add_argument(
        '--scope',
        default='all',
        choices=list(NARA_SCOPE_PRESETS.keys()),
        help='Domain scope preset (default all)',
    )
    p_na.add_argument('--record-group', default=None, help='Optional NARA Record Group override (e.g. 59, 85, 21)')
    p_na.add_argument('--online-only', action='store_true', help='Filter to records with digitized online objects')
    p_na.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_na.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_na.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 3. ia-caucasus-levant
    p_ia = sub.add_parser(
        'ia-caucasus-levant',
        help='Search Internet Archive for Kavkazskiy kalendar, Near East Relief reports, diaspora directories & Ottoman vilayet works',
    )
    p_ia.add_argument('--query', required=True, help='Search terms, e.g. "Kavkazskiy kalendar", "Near East Relief", "Harput"')
    p_ia.add_argument(
        '--scope',
        default='all',
        choices=list(IA_SCOPE_CLAUSES.keys()),
        help='Domain scope (default all)',
    )
    p_ia.add_argument('--sort', default='relevance', choices=['relevance', 'downloads', 'date'], help='Sort order (default relevance)')
    p_ia.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_ia.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_ia.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 4. europeana-caucasus
    p_eu = sub.add_parser(
        'europeana-caucasus',
        help='Search Europeana v2 for Armenian, Georgian, Assyrian, Circassian & Caucasus diaspora collections across Europe',
    )
    p_eu.add_argument('--query', required=True, help='Search terms, e.g. "Tiflis", "Armenian", "Circassian"')
    p_eu.add_argument(
        '--group',
        default='all',
        choices=list(EUROPEANA_GROUP_CLAUSES.keys()),
        help='Target group scope (default all)',
    )
    p_eu.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'], help='Europeana TYPE filter (default ALL)')
    p_eu.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_eu.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 5. decode-caucasus-names
    p_dn = sub.add_parser(
        'decode-caucasus-names',
        help='Decode Armenian, Assyrian/Syriac, Georgian, Azerbaijani & North Caucasus surname morphology and traps',
    )
    p_dn.add_argument('--surname', required=True, help='Surname in Latin or native script (e.g. "Kuyumjian", "Beridze", "Mammadzade", "Odisho")')
    p_dn.add_argument(
        '--group',
        default='all',
        choices=['all', 'armenian', 'assyrian-syriac', 'georgian', 'azerbaijani', 'north-caucasus'],
        help='Optional group focus (default all)',
    )
    p_dn.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    # 6. route-group
    p_rg = sub.add_parser(
        'route-group',
        help='Deep archival escalation playbooks across all 6 Armenian, Assyrian & Caucasus groups',
    )
    p_rg.add_argument(
        '--group',
        required=True,
        choices=list(GROUP_PLAYBOOKS.keys()),
        help='Target community/archive group',
    )
    p_rg.add_argument('--year', type=int, default=None, help='Optional event year for border/calendar/displacement guidance')
    p_rg.add_argument('--output', default=None, help='Optional output UTF-8 JSON file path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'wikidata-caucasus-places':
            data = cmd_wikidata_caucasus_places(args)
        elif args.command == 'nara-caucasus-near-east':
            data = cmd_nara_caucasus_near_east(args)
        elif args.command == 'ia-caucasus-levant':
            data = cmd_ia_caucasus_levant(args)
        elif args.command == 'europeana-caucasus':
            data = cmd_europeana_caucasus(args)
        elif args.command == 'decode-caucasus-names':
            data = cmd_decode_caucasus_names(args)
        elif args.command == 'route-group':
            data = cmd_route_group(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
