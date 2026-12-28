#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Sephardic, Maghrebi, Mizrahi, Bukharan, Georgian, Ethiopian & Indian Jewish Genealogy.

Live HTTP-200 API / Portal Subcommands (cross-process fcntl 1 req/s rate-limited):
  aiu-search             Live Paris Alliance Israélite Universelle Digital Library
  cdec-mediterranean     Live Italy CDEC Digital Library (Libya, Rhodes & Livorno)
  ia-sephardic-mizrahi   Live Internet Archive primary texts, directories & Ladino works
  wikidata-communities   Live Wikidata MediaWiki API (quarters, synagogues & towns)

Deterministic Forensic & Routing Subcommands:
  expand-sephardic-names Cross-script surname drift, Sephardi living-grandparent rule,
                         Beta Israel 7-gen Abba / Yemenite ben chains & anti-myth firewall
  route-heritage         Deep archive playbooks for all 14 non-Ashkenazi Jewish communities
"""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

LOCK_PATH = '/tmp/sephardic_mizrahi_ratelimit.lock'
MIN_INTERVAL = 1.0
UA = (
    'GenealogySephardicMizrahiCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
AIU_SEARCH_URL = 'https://www.bibliotheque-numerique-aiu.org/records'
CDEC_SEARCH_URL = 'https://digital-library.cdec.it/cdec-opac/search/person'


def polite_wait() -> None:
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    with open(LOCK_PATH, 'a+', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            raw = f.read().strip()
            last_ts = float(raw) if raw else 0.0
            now = time.monotonic()
            if last_ts > now:
                last_ts = 0.0
            wait = MIN_INTERVAL - (now - last_ts)
            if wait > 0:
                time.sleep(wait)
            f.seek(0)
            f.truncate()
            f.write(f'{time.monotonic():.6f}')
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def http_get_text(url: str, timeout: int = 25, accept_json: bool = False) -> tuple[int, str, str]:
    for attempt in range(3):
        polite_wait()
        accept = (
            'application/json'
            if accept_json
            else 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8'
        )
        req = urllib.request.Request(
            url,
            headers={
                'User-Agent': UA,
                'Accept': accept,
                'Accept-Language': 'en-US,en;q=0.9,fr;q=0.8,it;q=0.8,es;q=0.8',
            },
            method='GET',
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                return resp.status, resp.geturl(), raw
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            body = ''
            try:
                body = exc.read().decode('utf-8', errors='replace')[:400]
            except OSError:
                body = str(exc.reason)
            raise RuntimeError(f'HTTP {exc.code} from {url}: {body}') from exc
        except urllib.error.URLError as exc:
            if attempt == 2:
                raise RuntimeError(f'Connection error on {url}: {exc}') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f'Exhausted retries for {url}')


def http_get_json(url: str, timeout: int = 25) -> dict[str, Any] | list[Any]:
    _, _, raw = http_get_text(url, timeout=timeout, accept_json=True)
    return json.loads(raw)


def strip_tags(s: str) -> str:
    s = re.sub(r'<br\s*/?>', ' | ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


def strip_accents(s: str) -> str:
    nfkd = unicodedata.normalize('NFKD', s)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


# =============================================================================
# 1. Live Paris Alliance Israélite Universelle Digital Library (aiu-search)
# =============================================================================

AIU_CITY_MAP = {
    'tangier': 'Tanger',
    'tanger': 'Tanger',
    'tetouan': 'Tetouan',
    'tétouan': 'Tetouan',
    'fez': 'Fes',
    'fes': 'Fes',
    'fès': 'Fes',
    'casablanca': 'Casablanca',
    'marrakesh': 'Marrakech',
    'marrakech': 'Marrakech',
    'mogador': 'Mogador',
    'essaouira': 'Mogador',
    'meknes': 'Meknes',
    'meknès': 'Meknes',
    'rabat': 'Rabat',
    'tunis': 'Tunis',
    'sfax': 'Sfax',
    'sousse': 'Sousse',
    'algiers': 'Alger',
    'alger': 'Alger',
    'oran': 'Oran',
    'constantine': 'Constantine',
    'tlemcen': 'Tlemcen',
    'cairo': 'Caire',
    'caire': 'Caire',
    'le caire': 'Caire',
    'alexandria': 'Alexandrie',
    'alexandrie': 'Alexandrie',
    'baghdad': 'Bagdad',
    'bagdad': 'Bagdad',
    'basra': 'Bassorah',
    'bassorah': 'Bassorah',
    'mosul': 'Mossoul',
    'mossoul': 'Mossoul',
    'aleppo': 'Alep',
    'alep': 'Alep',
    'damascus': 'Damas',
    'damas': 'Damas',
    'beirut': 'Beyrouth',
    'beyrouth': 'Beyrouth',
    'izmir': 'Smyrne',
    'smyrna': 'Smyrne',
    'smyrne': 'Smyrne',
    'istanbul': 'Constantinople',
    'constantinople': 'Constantinople',
    'salonika': 'Salonique',
    'salonica': 'Salonique',
    'thessaloniki': 'Salonique',
    'salonique': 'Salonique',
    'rhodes': 'Rhodes',
    'tripoli': 'Tripoli',
    'jerusalem': 'Jerusalem',
    'jérusalem': 'Jerusalem',
}


def parse_aiu_html(raw: str, limit: int) -> dict[str, Any]:
    tot_m = re.search(r'<div class="returned_results"[^>]*>(.*?)</div>', raw, re.S | re.I)
    tot_text = strip_tags(tot_m.group(1)) if tot_m else ''
    num_m = re.search(r'([\d\s]+)\s+r[ée]sultat', tot_text, re.I)
    total_hits = int(re.sub(r'\s+', '', num_m.group(1))) if num_m else None

    records: list[dict[str, Any]] = []
    blocks = re.split(r'<div class="navlist_tr[^"]*"[^>]*>', raw)[1:]
    for blk in blocks:
        link_m = re.search(
            r'<div class="navlist_content">.*?<a[^>]+href=["\']([^"\']+)["\'][^>]*>\s*<h3>(.*?)</h3>',
            blk,
            re.S | re.I,
        )
        if not link_m:
            continue
        rel_url = html_lib.unescape(link_m.group(1)).strip()
        full_url = urllib.parse.urljoin('https://www.bibliotheque-numerique-aiu.org', rel_url)
        title = strip_tags(link_m.group(2))

        img_m = re.search(
            r'<div class="navlist_img_box">.*?<img[^>]+src=["\']([^"\']+)["\']',
            blk,
            re.S | re.I,
        )
        thumb_url = (
            urllib.parse.urljoin('https://www.bibliotheque-numerique-aiu.org', html_lib.unescape(img_m.group(1)))
            if img_m
            else ''
        )

        metadata: dict[str, Any] = {}
        current_dt = ''
        for dl in re.findall(r'<dl class="item-list">(.*?)</dl>', blk, re.S | re.I):
            for tag, val in re.findall(r'<(dt|dd)[^>]*>(.*?)</\1>', dl, re.S | re.I):
                clean_v = strip_tags(val)
                if tag.lower() == 'dt':
                    if clean_v:
                        current_dt = clean_v
                elif tag.lower() == 'dd' and clean_v:
                    key = current_dt or 'Info'
                    metadata.setdefault(key, []).append(clean_v)

        records.append({
            'title': title,
            'url': full_url,
            'thumbnail_url': thumb_url,
            'metadata': {k: (v[0] if len(v) == 1 else v) for k, v in metadata.items()},
        })
        if len(records) >= limit:
            break

    return {
        'total_hits': total_hits,
        'results_banner': tot_text,
        'records': records,
    }


def cmd_aiu_search(args: argparse.Namespace) -> dict[str, Any]:
    raw_q = (args.query or '').strip()
    raw_city = (args.city or '').strip()
    if not raw_q and not raw_city:
        raise ValueError('Provide --query and/or --city for aiu-search.')

    mapped_city = AIU_CITY_MAP.get(raw_city.lower(), raw_city) if raw_city else ''
    # Also map single-word city query if user passed an English city directly in --query
    if raw_q and not mapped_city and raw_q.lower() in AIU_CITY_MAP:
        sent_query = AIU_CITY_MAP[raw_q.lower()]
    elif raw_q and mapped_city:
        sent_query = raw_q if mapped_city.lower() in raw_q.lower() else f'{raw_q} {mapped_city}'
    else:
        sent_query = raw_q or mapped_city

    perpage = max(5, min(100, args.limit))
    params = urllib.parse.urlencode({
        'search': sent_query,
        'perpage': str(perpage),
        'page': '1',
    })
    url = f'{AIU_SEARCH_URL}?{params}'
    _, final_url, raw = http_get_text(url)
    parsed = parse_aiu_html(raw, args.limit)
    return {
        'source': 'Bibliothèque numérique de l\'Alliance Israélite Universelle (Paris)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query_input': raw_q or None,
        'city_filter': mapped_city or None,
        'query_sent': sent_query,
        'url': final_url,
        'total_hits': parsed['total_hits'],
        'results_banner': parsed['results_banner'],
        'returned': len(parsed['records']),
        'records': parsed['records'],
        'tip': (
            'AIU catalogs use French historical spellings! Use: Tanger, Tetouan, Fes, Mogador, '
            'Caire, Alexandrie, Bagdad, Bassorah, Mossoul, Alep, Damas, Beyrouth, Smyrne, '
            'Constantinople, Salonique, Tripoli.'
        ),
    }


# =============================================================================
# 2. Live Italy CDEC Digital Library (cdec-mediterranean)
# =============================================================================

COMMUNITY_HINT_DEFAULTS = {
    'libya': 'Tripoli',
    'rhodes': 'Rodi',
    'livorno': 'Livorno',
}

COMMUNITY_KEYWORDS = {
    'libya': ('libia', 'tripoli', 'bengasi', 'benga', 'giado', 'bergen', 'bergen-belsen', 'jadu', 'khoms', 'misurata'),
    'rhodes': ('rodi', 'rhodes', 'cos', 'kos', 'dodecaneso', 'egeo', 'auschwitz'),
    'livorno': ('livorno', 'toscana', 'grana'),
}


def fetch_cdec_detail(url: str) -> dict[str, Any]:
    _, _, raw = http_get_text(url, timeout=20)
    body = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', raw, flags=re.S | re.I)
    text = re.sub(r'<[^>]+>', '\n', body)
    lines = [html_lib.unescape(ln).strip() for ln in text.splitlines() if ln.strip()]

    info: dict[str, Any] = {'url': url}
    labels = {
        'tipologia': 'categories',
        'professione': 'profession',
        'biografia': 'biography',
        'Data di nascita': 'birth_date',
        'Luogo di nascita': 'birth_place',
        'Data di morte': 'death_date',
        'Luogo di morte': 'death_place',
        'Luogo di arresto': 'arrest_place',
        'Data di arresto': 'arrest_date',
        'Luogo di deportazione': 'deportation_place',
    }
    stop_keys = set(labels.keys()) | {
        'Relazioni parentali', 'Risorse dalla Digital Library', 'Collegamenti esterni',
        'Fonti', 'Note', 'Condividi', 'Torna ai risultati', 'figlio/figlia di:',
        'fratello/sorella di:', 'coniuge di:', 'genitore di:',
    }

    rel_lines: list[str] = []
    for i, line in enumerate(lines):
        if line in labels:
            vals = []
            for j in range(i + 1, min(len(lines), i + 10)):
                if lines[j] in stop_keys or lines[j].startswith('©'):
                    break
                vals.append(lines[j])
            if vals:
                info[labels[line]] = ' '.join(vals)
        elif line in ('figlio/figlia di:', 'fratello/sorella di:', 'coniuge di:', 'genitore di:'):
            vals = []
            for j in range(i + 1, min(len(lines), i + 10)):
                if lines[j] in stop_keys or lines[j].startswith('©'):
                    break
                if lines[j] != '-':
                    vals.append(lines[j])
            if vals:
                rel_lines.append(f'{line} {", ".join(vals)}')
    if rel_lines:
        info['family_relations'] = rel_lines
    return info


def _detect_mediterranean_tags(text_blob: str) -> list[str]:
    low = text_blob.lower()
    tags: list[str] = []
    for tag, kws in COMMUNITY_KEYWORDS.items():
        if any(kw in low for kw in kws):
            tags.append(tag)
    return tags


def cmd_cdec_mediterranean(args: argparse.Namespace) -> dict[str, Any]:
    hint = (args.community_hint or 'all').lower()
    q = (args.query or '').strip()
    if not q:
        q = COMMUNITY_HINT_DEFAULTS.get(hint, '')
    if not q:
        raise ValueError('Provide --query or a specific --community-hint (libya, rhodes, livorno).')

    url = f'{CDEC_SEARCH_URL}?' + urllib.parse.urlencode({'query': q})
    _, final_url, page = http_get_text(url, timeout=20)

    seen: set[str] = set()
    hits: list[dict[str, Any]] = []
    for m in re.finditer(r'href="(/cdec-opac/person/detail/[^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        href = m.group(1)
        if href in seen:
            continue
        inner = m.group(2)
        h4_m = re.search(r'<h4[^>]*>(.*?)</h4>', inner, re.S | re.I)
        name = strip_tags(h4_m.group(1)) if h4_m else strip_tags(inner)
        if not name:
            continue
        seen.add(href)
        cats = [strip_tags(c) for c in re.findall(r'<li[^>]*>(.*?)</li>', inner, re.S | re.I) if strip_tags(c)]
        data_divs = [strip_tags(d) for d in re.findall(r'<div class="data"[^>]*>(.*?)</div>', inner, re.S | re.I) if strip_tags(d)]
        summary_str = ' '.join(data_divs)
        hits.append({
            'name': name,
            'categories': cats,
            'summary_dates_places': summary_str or None,
            'mediterranean_tags': _detect_mediterranean_tags(f'{name} {" ".join(cats)} {summary_str}'),
            'detail_url': 'https://digital-library.cdec.it' + href,
        })
        if len(hits) >= args.limit:
            break

    for h in hits[: max(0, args.fetch_details)]:
        try:
            det = fetch_cdec_detail(h['detail_url'])
            h['details'] = det
            det_blob = json.dumps(det, ensure_ascii=False)
            merged_tags = sorted(set(h['mediterranean_tags']) | set(_detect_mediterranean_tags(det_blob)))
            h['mediterranean_tags'] = merged_tags
        except Exception as exc:
            h['details_error'] = str(exc)

    return {
        'source': 'Fondazione CDEC Digital Library (Milan — Italian, Libyan Giado/Bergen-Belsen, Rhodes July 1944 & Livorno Grana)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': q,
        'community_hint': hint,
        'search_url': final_url,
        'returned': len(hits),
        'records': hits,
        'note': (
            'Rhodes & Cos (Italian Dodecanese) Jews were deported July 1944 to Auschwitz under Italian jurisdiction '
            '(search Italian spellings like Rodi, Cos, Hasson, Roditi, Soriano, Alhadeff). '
            'Libyan Jews appear under Tripoli, Bengasi, Giado, and Bergen-Belsen (British protégés).'
        ),
    }


# =============================================================================
# 3. Live Internet Archive Search (ia-sephardic-mizrahi)
# =============================================================================

IA_SCOPE_CLAUSES = {
    'all': (
        '(Sephardi OR Sephardic OR Mizrahi OR Ladino OR "Judeo-Spanish" OR Maghrebi OR '
        '"North Africa" OR Morocco OR Tunisia OR Algeria OR Libya OR Egypt OR Baghdad OR '
        'Iraq OR Yemen OR Bukharan OR Bukhara OR Georgia OR "Beta Israel" OR Falasha OR '
        '"Bevis Marks" OR Livorno OR Salonika OR Salonique OR Rhodes)'
    ),
    'maghrebi': (
        '(Morocco OR Maroc OR Tangier OR Tanger OR Tetouan OR Fez OR Mogador OR '
        'Tunisia OR Tunisie OR Tunis OR Algeria OR Algerie OR Oran OR Constantine OR '
        'Libya OR Tripoli OR Maghreb OR Grana) AND (Jews OR Jewish OR Juifs OR Hebreo OR Ketubot OR Alliance)'
    ),
    'ottoman-ladino': (
        '(Ladino OR "Judeo-Spanish" OR Salonika OR Salonique OR Thessaloniki OR Izmir OR '
        'Smyrna OR Constantinople OR Istanbul OR Rhodes OR Sarajevo OR Monastir OR Ottoman OR Sephardi)'
    ),
    'baghdadi-india-shanghai': (
        '(Baghdadi OR Sassoon OR Kadoorie OR "Bene Israel" OR Cochin OR Bombay OR Mumbai OR '
        'Calcutta OR Kolkata OR Shanghai OR Rangoon OR Singapore) AND (Jews OR Jewish OR Synagogue)'
    ),
    'western-sephardi': (
        '("Bevis Marks" OR "Spanish and Portuguese" OR Amsterdam OR Livorno OR Leghorn OR '
        'Suriname OR Jodensavanne OR Curacao OR Barbados OR Jamaica OR "Sephardi" OR "Marrano")'
    ),
    'bukharan-georgian': (
        '(Bukharan OR Bokharan OR Bukhara OR Samarkand OR Tashkent OR "Central Asia" OR '
        'Turkestan OR Georgian OR Georgia OR Tiflis OR Kutaisi OR Kulashi) AND (Jews OR Jewish OR Евреи)'
    ),
    'beta-israel': (
        '("Beta Israel" OR Falasha OR Ethiopian OR Abyssinia OR Gondar OR Tigray) AND (Jews OR Jewish)'
    ),
    'yemen-iraq-syria-egypt': (
        '(Yemen OR Yemenite OR Aden OR Baghdad OR Iraq OR Babylonian OR Aleppo OR Aram OR '
        'Damascus OR Syria OR Cairo OR Alexandria OR Egypt OR Genizah) AND (Jews OR Jewish)'
    ),
}

IA_QUERY_EXPANSIONS = {
    'bevis marks': '("Bevis Marks" OR "Spanish and Portuguese Jews" OR "Sha\'ar HaShamayim")',
    'ladino': '(Ladino OR "Judeo-Spanish" OR "Me\'am Lo\'ez" OR "judeo-espagnol")',
    'salonika': '(Salonika OR Salonique OR Thessaloniki OR "Salonica")',
    'baghdadi': '(Baghdadi OR Baghdad OR Sassoon OR "Bene Israel" OR Bombay OR Calcutta)',
    'bukharan': '(Bukharan OR Bokharan OR Bukhara OR Samarkand OR Turkestan)',
    'beta israel': '("Beta Israel" OR Falasha OR "Ethiopian Jews")',
    'tetouan': '(Tetouan OR Tétouan OR Tanger OR Tangier OR "Haketia")',
    'cairo genizah': '("Cairo Genizah" OR "Geniza" OR "Fostat" OR "Bassatine")',
}


def cmd_ia_sephardic_mizrahi(args: argparse.Namespace) -> dict[str, Any]:
    raw_q = args.query.strip()
    q_low = raw_q.lower()
    base_q = IA_QUERY_EXPANSIONS.get(q_low, f'({raw_q})')

    scope = args.scope
    if scope == 'all':
        # Apply global Sephardic/Mizrahi relevance boost only if query isn't already explicitly scoped
        q_full = base_q if q_low in IA_QUERY_EXPANSIONS else f'{base_q} AND {IA_SCOPE_CLAUSES["all"]}'
    else:
        q_full = f'{base_q} AND {IA_SCOPE_CLAUSES[scope]}'

    if args.mediatype == 'texts':
        q_full = f'{q_full} AND mediatype:texts'

    params = urllib.parse.urlencode(
        {
            'q': q_full,
            'fl[]': ['identifier', 'title', 'creator', 'year', 'date', 'language', 'mediatype'],
            'rows': str(max(1, min(50, args.limit))),
            'page': '1',
            'output': 'json',
        },
        doseq=True,
    )
    url = f'{IA_SEARCH_URL}?{params}'
    data = http_get_json(url)
    resp = data.get('response', {}) if isinstance(data, dict) else {}
    docs = []
    for d in resp.get('docs', []):
        ident = d.get('identifier', '')
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'creator': d.get('creator'),
            'year': d.get('year') or d.get('date'),
            'language': d.get('language'),
            'mediatype': d.get('mediatype'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })
    return {
        'source': 'Internet Archive Advanced Search (archive.org)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'input_query': raw_q,
        'scope': scope,
        'mediatype': args.mediatype,
        'expanded_query': q_full,
        'api_url': url,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# =============================================================================
# 4. Live Wikidata MediaWiki API (wikidata-communities)
# =============================================================================

WIKIDATA_LANGS = (
    'en', 'fr', 'es', 'pt', 'it', 'he', 'lad', 'ar', 'tr', 'el', 'ru', 'ka', 'uz', 'am', 'de', 'nl',
)

REGION_QIDS: dict[str, set[str]] = {
    'maghreb': {'Q1028', 'Q948', 'Q262', 'Q1016', 'Q29', 'Q145', 'Q142'},
    'egypt-levant': {'Q79', 'Q858', 'Q822', 'Q801', 'Q43', 'Q12560', 'Q219060'},
    'iraq-yemen': {'Q796', 'Q805', 'Q668', 'Q145', 'Q12560'},
    'ottoman-balkans': {'Q43', 'Q41', 'Q12560', 'Q225', 'Q219', 'Q403', 'Q221', 'Q38'},
    'central-asia-caucasus': {'Q265', 'Q230', 'Q227', 'Q159', 'Q15180', 'Q34266', 'Q9248'},
    'ethiopia': {'Q115', 'Q801'},
    'india': {'Q668', 'Q145', 'Q129286', 'Q148'},
    'western-sephardi': {'Q55', 'Q145', 'Q183', 'Q730', 'Q25279', 'Q766', 'Q244', 'Q38', 'Q45', 'Q29', 'Q30'},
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


def _extract_coord(claims: dict) -> dict[str, Any] | None:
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


def cmd_wikidata_communities(args: argparse.Namespace) -> dict[str, Any]:
    lang = (args.language or 'en').strip()
    limit = max(1, min(15, args.limit))
    search_limit = min(25, max(limit * 3, 10))
    search_params = urllib.parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': lang,
        'uselang': lang,
        'type': 'item',
        'format': 'json',
        'limit': str(search_limit),
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    search_data = http_get_json(search_url)
    hits = search_data.get('search', []) if isinstance(search_data, dict) else []
    qids = [h['id'] for h in hits if isinstance(h, dict) and 'id' in h]

    if not qids:
        return {
            'source': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
            'status': 'VERIFIED_LIVE_HTTP_200',
            'query': args.query,
            'filters': {'kind': args.kind, 'region': args.region, 'language': lang},
            'query_urls': [search_url],
            'returned': 0,
            'results': [],
        }

    lang_list = '|'.join(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    ent_params = urllib.parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids[:25]),
        'languages': lang_list,
        'props': 'labels|aliases|descriptions|claims|sitelinks',
        'format': 'json',
    })
    ent_url = f'{WIKIDATA_API_URL}?{ent_params}'
    ent_data = http_get_json(ent_url)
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
        ref_params = urllib.parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': f'{lang}|en|fr|es|it|he|ar|tr|el|ru',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = http_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        if isinstance(ref_data, dict):
            for r_qid, r_ent in ref_data.get('entities', {}).items():
                lbl = _pick_label(r_ent, (lang, 'en', 'fr', 'es', 'it', 'he', 'ar', 'tr', 'el', 'ru'))
                if lbl:
                    ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict[str, Any]]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = tuple(dict.fromkeys((lang,) + WIKIDATA_LANGS))
    target_region_qids = REGION_QIDS.get(args.region, set())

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
        if args.region != 'any' and target_region_qids:
            country_set = set(p17) | set(p27)
            if country_set and not (country_set & target_region_qids):
                continue

        labels_dict = ent.get('labels', {})
        multilingual_names = {
            lc: labels_dict[lc]['value']
            for lc in WIKIDATA_LANGS
            if lc in labels_dict and labels_dict[lc].get('value')
        }
        aliases_dict = ent.get('aliases', {})
        historical_aliases: dict[str, list[str]] = {}
        for lc in ('en', 'fr', 'es', 'pt', 'it', 'he', 'lad', 'ar', 'tr', 'el', 'ru', 'de', 'nl'):
            vals = [a.get('value') for a in aliases_dict.get(lc, []) if a.get('value')]
            if vals:
                historical_aliases[lc] = vals[:6]

        sitelinks = ent.get('sitelinks', {})
        wiki_urls = {}
        for sk in ('enwiki', 'frwiki', 'eswiki', 'ptwiki', 'itwiki', 'hewiki', 'ladwiki', 'arwiki', 'trwiki', 'elwiki', 'ruwiki'):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wlang = sk.replace('wiki', '')
                t_enc = urllib.parse.quote(sitelinks[sk]['title'].replace(' ', '_'))
                wiki_urls[sk] = f'https://{wlang}.wikipedia.org/wiki/{t_enc}'

        item_out: dict[str, Any] = {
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
        'source': 'Wikidata MediaWiki Action API (wbsearchentities + wbgetentities)',
        'status': 'VERIFIED_LIVE_HTTP_200',
        'query': args.query,
        'filters': {'kind': args.kind, 'region': args.region, 'language': lang},
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# 5. Deterministic Sephardi / Maghrebi / Mizrahi Name Expander & Anti-Myth Firewall
# =============================================================================

SURNAME_CLUSTERS: list[dict[str, Any]] = [
    # Universal Priestly / Levitical
    {
        'canonical': 'Cohen',
        'traditions': ['all', 'maghrebi', 'ottoman-ladino', 'iraqi-syrian', 'yemenite', 'bukharan', 'georgian', 'western-sephardi'],
        'etymology': 'Hebrew כֹּהֵן (Kohen, priest); Watch for Maghrebi/Italian/Western-Sephardi branches (Cohen-Tanugi, Cohen-Scali, Cohen-Solal, Coen-Cagli).',
        'variants': ['Cohen', 'Coen', 'Kohan', 'Cahan', 'Kohen', 'Kahn', 'Cohn', 'Hacohen', 'Ha-Cohen', 'Koen', 'Cahen', 'Cohan', 'כהן', 'Коган', 'Коэн'],
    },
    {
        'canonical': 'Levi',
        'traditions': ['all', 'maghrebi', 'ottoman-ladino', 'iraqi-syrian', 'yemenite', 'bukharan', 'georgian', 'western-sephardi'],
        'etymology': 'Hebrew לֵוִי (Levi); frequently hyphenated in Sephardi/Maghrebi usage (Levi-Valensi, Levi-Bram, Levi-Alvares, Levy-Soussan).',
        'variants': ['Levi', 'Levy', 'HaLevi', 'Halevy', 'Ha-Levi', 'Levie', 'Lévy', 'Lévi', 'Levita', 'לוי', 'Леви'],
    },
    # Maghrebi (Morocco, Algeria, Tunisia, Libya)
    {
        'canonical': 'Abecassis',
        'traditions': ['maghrebi', 'western-sephardi'],
        'etymology': 'Maghrebi Judeo-Arabic/Berber-Arabic patronymic ("son of Qassis/priest" or Kessous/Kasis); major Moroccan/Algerian/Gibraltar surname.',
        'variants': ['Abecassis', 'Abikasis', 'Abukasis', 'Abekasis', 'Abikhassis', 'Abécassis', 'Abikassis', 'Aboab-Kasis', 'Benkassis', 'אבקסיס', 'אבוקסיס'],
    },
    {
        'canonical': 'Benisty',
        'traditions': ['maghrebi', 'ottoman-ladino'],
        'etymology': 'Iberian-Maghrebi variant of Sephardi Benveniste / Benisti ("well-come / welcome").',
        'variants': ['Benisty', 'Benisti', 'Benishti', 'Bénisty', 'Beniste', 'Benveniste', 'Beneviste', 'בניסטי'],
    },
    {
        'canonical': 'Toledano',
        'traditions': ['maghrebi', 'ottoman-ladino', 'western-sephardi'],
        'etymology': 'Post-1492 Iberian toponymic ("from Toledo, Castile") prominent in Meknes/Tangier/Fes, Salonika, and Jerusalem.',
        'variants': ['Toledano', 'Tolédano', 'Toledanu', 'Toledani', 'טולדנו', 'טולידאנו'],
    },
    {
        'canonical': 'Halfon',
        'traditions': ['maghrebi', 'iraqi-syrian', 'ottoman-ladino'],
        'etymology': 'Arabic/Judeo-Arabic Khalfūn / Khalaf ("successor / compensation for a lost child"); very common in Tunisia, Libya, Morocco & Egypt.',
        'variants': ['Halfon', 'Khalfon', 'Chalfon', 'Khalfoun', 'Halfoun', 'Chalfoun', 'Kalfon', 'Calfon', 'חלפון', 'כלפון'],
    },
    {
        'canonical': 'Mizrahi',
        'traditions': ['ottoman-ladino', 'iraqi-syrian', 'maghrebi', 'yemenite'],
        'etymology': 'Hebrew מִזְרָחִי ("Easterner" — originally a Jew from the Levant/Iraq living in Egypt, Anatolia, or the Balkans, or vice versa).',
        'variants': ['Mizrahi', 'Mizrachi', 'Mizrahy', 'Misrahi', 'Misrahy', 'Mizraki', 'מזרחי'],
    },
    {
        'canonical': 'Azoulay',
        'traditions': ['maghrebi', 'western-sephardi'],
        'etymology': 'Moroccan/Maghrebi Sephardi rabbinic & communal surname (Tamazight izulay / Hebrew acronym tradition); major line of the Chida (R. Hayyim Yosef David Azulai).',
        'variants': ['Azoulay', 'Azulai', 'Azoulai', 'Azulay', 'Azzulay', 'אזולאי'],
    },
    {
        'canonical': 'Benchimol',
        'traditions': ['maghrebi', 'western-sephardi'],
        'etymology': 'Tangier/Tetouan/Gibraltar Judeo-Arabic + Hebrew ("son of Shmuel").',
        'variants': ['Benchimol', 'Benshemol', 'Ben-Shmuel', 'Bensimol', 'Benshmol', 'בן שמואל', 'בנשימול'],
    },
    {
        'canonical': 'Elbaz',
        'traditions': ['maghrebi'],
        'etymology': 'Moroccan Judeo-Arabic ("the falcon"), also spelled Al-Baz / Albaz.',
        'variants': ['Elbaz', 'El-Baz', 'Albaz', 'Al-Baz', 'Elbaze', 'אלבעז', 'אלבז'],
    },
    {
        'canonical': 'Ohana',
        'traditions': ['maghrebi'],
        'etymology': 'Moroccan Judeo-Arabic/Berber ("son of Hanna" or "tent/hospitality").',
        'variants': ['Ohana', 'Ouaknine', 'Ohanna', 'Benhana', 'Ouhana', 'אוחנה'],
    },
    {
        'canonical': 'Ohayon',
        'traditions': ['maghrebi'],
        'etymology': 'Moroccan patronymic ("son of Hayyun / Chaim").',
        'variants': ['Ohayon', 'Ohayoun', 'Ouhayon', 'Ouahayon', 'Benhayoun', 'אוחיון'],
    },
    {
        'canonical': 'Serfaty',
        'traditions': ['maghrebi', 'ottoman-ladino', 'western-sephardi'],
        'etymology': 'Hebrew צָרְפָתִי (Tzarfati, "Frenchman" — medieval French Jews expelled to Spain/Morocco/Ottoman Empire).',
        'variants': ['Serfaty', 'Sarfati', 'Sarfaty', 'Tzarfati', 'Zarfati', 'Serfati', 'צרפתי'],
    },
    {
        'canonical': 'Labi',
        'traditions': ['maghrebi', 'ottoman-ladino'],
        'etymology': 'Major Libyan (Tripoli/Benghazi) and Iberian-Sephardi family name (from Ben Lavi / Ibn Labi, Aragon).',
        'variants': ['Labi', 'Lavi', 'Benlabi', 'Ibn Labi', 'Laby', 'לביא', 'לאבי'],
    },
    {
        'canonical': 'Guetta',
        'traditions': ['maghrebi'],
        'etymology': 'Tunisian and Libyan Jewish surname (Livornese/Tunisian/Tripolitanian corridor).',
        'variants': ['Guetta', 'Ghetta', 'Gueta', 'Geta', 'גואטה', 'גטה'],
    },
    {
        'canonical': 'Fitoussi',
        'traditions': ['maghrebi'],
        'etymology': 'Tunisian/Algerian Jewish surname (Arabic Fittūsī).',
        'variants': ['Fitoussi', 'Fitousi', 'Fetoussi', 'Fitussi', 'פיטוסי'],
    },
    # Iraqi / Baghdadi / Syrian / Egyptian
    {
        'canonical': 'Sassoon',
        'traditions': ['iraqi-syrian', 'western-sephardi'],
        'etymology': 'Baghdadi Jewish merchant-dynasty surname ("joy", Hebrew שָׂשׂוֹן), bridging Baghdad → Bombay → Calcutta → Shanghai → London.',
        'variants': ['Sassoon', 'Sasson', 'Sasoon', 'Sason', 'Shashoua', 'ששון'],
    },
    {
        'canonical': 'Kadoorie',
        'traditions': ['iraqi-syrian'],
        'etymology': 'Baghdadi Judeo-Arabic Khaddūrī (diminutive of Khidr/Elijah), bridging Baghdad → Bombay → Hong Kong → Shanghai.',
        'variants': ['Kadoorie', 'Khedouri', 'Kadouri', 'Khadouri', 'Kedouri', 'Kadoory', 'Kadury', 'כדורי'],
    },
    {
        'canonical': 'Choueka',
        'traditions': ['iraqi-syrian', 'maghrebi'],
        'etymology': 'Aleppo / Syrian Jewish surname (French orthography Choueka in Egypt/Paris vs English Shweka in Brooklyn/Israel).',
        'variants': ['Choueka', 'Shweka', 'Chweka', 'Shoueka', 'Shweika', 'שוויקה', 'שויקה'],
    },
    {
        'canonical': 'Dwek',
        'traditions': ['iraqi-syrian'],
        'etymology': 'Prominent Aleppo (Halabi) rabbinic & merchant surname (Dwek / Douek / Dweck across Syria, Egypt, Brooklyn, Mexico, Brazil).',
        'variants': ['Dwek', 'Douek', 'Dweck', 'Duek', 'Doueck', 'Duwek', 'דוויק', 'דואק'],
    },
    {
        'canonical': 'Gabbai',
        'traditions': ['iraqi-syrian', 'ottoman-ladino', 'maghrebi'],
        'etymology': 'Hebrew גַּבַּאי (synagogue warden / tax collector); major Baghdadi, Ottoman, and Moroccan surname.',
        'variants': ['Gabbai', 'Gabbay', 'Gabai', 'Gabay', 'גבאי'],
    },
    {
        'canonical': 'Somekh',
        'traditions': ['iraqi-syrian'],
        'etymology': 'Baghdadi rabbinic family (R. Abdallah Somekh) across Iraq, India, Singapore & Israel.',
        'variants': ['Somekh', 'Somech', 'Soumekh', 'סומך'],
    },
    {
        'canonical': 'Sutton',
        'traditions': ['iraqi-syrian'],
        'etymology': 'Major Aleppo (Syrian) surname (Sittōn / Sitton in Arabic/French/Latin America, anglicized Sutton in NY/UK).',
        'variants': ['Sutton', 'Sitton', 'Sittone', 'Setton', 'Sittoun', 'סטון', 'סיתון'],
    },
    # Ottoman / Ladino / Balkan
    {
        'canonical': 'Alkalay',
        'traditions': ['ottoman-ladino'],
        'etymology': 'Iberian toponymic ("from Alcalá", Castile/Andalusia) prominent in Belgrade, Sarajevo, Salonika & Bulgaria.',
        'variants': ['Alkalay', 'Alcalay', 'Alkalai', 'Alcalai', 'Alcalá', 'אלקלעי'],
    },
    {
        'canonical': 'Benveniste',
        'traditions': ['ottoman-ladino', 'western-sephardi'],
        'etymology': 'Medieval Catalan/Aragonese ("welcome"), major Salonika/Izmir/Istanbul rabbinic & commercial family.',
        'variants': ['Benveniste', 'Benvenisti', 'Benvenisty', 'Beneviste', 'Benisty', 'בנבנישתי'],
    },
    {
        'canonical': 'Carasso',
        'traditions': ['ottoman-ladino', 'maghrebi'],
        'etymology': 'Salonika / Istanbul Sephardi surname (French/Italian Carasso vs Turkish Karasu).',
        'variants': ['Carasso', 'Carrasso', 'Karasso', 'Karasu', 'קראסו'],
    },
    {
        'canonical': 'Roditi',
        'traditions': ['ottoman-ladino'],
        'etymology': 'Toponymic ("from Rhodes") found in Izmir, Istanbul, Salonika & Italy (CDEC).',
        'variants': ['Roditi', 'Rhoditi', 'Roditti', 'רודיטי'],
    },
    {
        'canonical': 'Soriano',
        'traditions': ['ottoman-ladino', 'western-sephardi'],
        'etymology': 'Toponymic ("from Soria, Castile") prominent in Rhodes, Izmir, Turkey & Egypt.',
        'variants': ['Soriano', 'Suriano', 'Souriano', 'סוריאנו'],
    },
    {
        'canonical': 'Farhi',
        'traditions': ['ottoman-ladino', 'iraqi-syrian'],
        'etymology': 'Damascus, Beirut, Istanbul & Salonika banking/communal dynasty (Arabic Farḥī).',
        'variants': ['Farhi', 'Farhy', 'Farchi', 'Farji', 'פרחי'],
    },
    # Yemenite
    {
        'canonical': 'Sharabi',
        'traditions': ['yemenite'],
        'etymology': 'Yemenite regional nisba from Shar‘ab (southern Yemen), often carried alongside multi-generation `ben` chains.',
        'variants': ['Sharabi', 'Sharaabi', 'Sharaby', 'Al-Sharabi', 'שרעבי'],
    },
    {
        'canonical': 'Madmoni',
        'traditions': ['yemenite'],
        'etymology': 'Yemenite Jewish family name (from Dhamar / central Yemen; also Al-Madmoni).',
        'variants': ['Madmoni', 'Madmuni', 'Al-Madmoni', 'מדמוני'],
    },
    {
        'canonical': 'Kafah',
        'traditions': ['yemenite'],
        'etymology': 'Prominent Sana‘a Yemenite rabbinic family (Qāfiḥ / Kafah / Kapach).',
        'variants': ['Kafah', 'Qafih', 'Kapach', 'Capach', 'Kafih', 'קאפח'],
    },
    # Bukharan (-ov / -ayev Russification)
    {
        'canonical': 'Pinkhasov',
        'traditions': ['bukharan'],
        'etymology': 'Bukharan patronymic from Hebrew פִּינְחָס (Pinhas) + Russian Tsarist/Soviet -ov suffix (Bukhara/Samarkand/Tashkent/Queens NY).',
        'variants': ['Pinkhasov', 'Pinhassov', 'Pinchasov', 'Pinkhas', 'Pinhasov', 'Пинхасов', 'פינחסוב'],
    },
    {
        'canonical': 'Borukhov',
        'traditions': ['bukharan'],
        'etymology': 'Bukharan patronymic from Hebrew בָּרוּךְ (Barukh / Borukh in Bukhori Judeo-Tajik) + Russian -ov suffix.',
        'variants': ['Borukhov', 'Boruchov', 'Barukhov', 'Borukh', 'Baruchov', 'Борухов', 'Барухов', 'בורוכוב'],
    },
    {
        'canonical': 'Kalantarov',
        'traditions': ['bukharan'],
        'etymology': 'Bukharan communal-title surname from *kalontar* (headman/representative of the Bukharan Jewish mahalla) + Russian -ov.',
        'variants': ['Kalantarov', 'Kalontarov', 'Kalantar', 'Калантаров', 'Калонтаров', 'קלנטרוב'],
    },
    {
        'canonical': 'Mullokandov',
        'traditions': ['bukharan'],
        'etymology': 'Bukharan Judeo-Tajik occupational/honorific compound (*Mullo* + *Kand* / Qand) + -ov.',
        'variants': ['Mullokandov', 'Mulokandov', 'Mullakandov', 'Муллокандов', 'מולוקנדוב'],
    },
    {
        'canonical': 'Niyazov',
        'traditions': ['bukharan'],
        'etymology': 'Bukharan Judeo-Tajik/Persian *Niyāz* ("prayer/request", given to a wished-for child) + -ov.',
        'variants': ['Niyazov', 'Niazov', 'Ниязов', 'ניאזוב'],
    },
    # Georgian (-shvili / -dze)
    {
        'canonical': 'Mirilashvili',
        'traditions': ['georgian'],
        'etymology': 'Georgian Jewish (Gurji) surname ending in `-shvili` ("child of Miril" / Meir-El); prominent in Kulashi/Kutaisi/Tbilisi.',
        'variants': ['Mirilashvili', 'Mirilashwili', 'Mirilishvili', 'Мирилашвили', 'მირელაშვილი', 'მირილაშვილი', 'מירילשוילי'],
    },
    {
        'canonical': 'Janashvili',
        'traditions': ['georgian'],
        'etymology': 'Georgian Jewish surname (`Jana` + `-shvili`, "child of Jana/Yochanan"); check Cyrillic `Джанашвили` (`Dzh-`!).',
        'variants': ['Janashvili', 'Dzhanashvili', 'Djanashvili', 'Janashwili', 'Джанашвили', 'ჯანაშვილი', 'ג\'נאשוילי'],
    },
    {
        'canonical': 'Krikheli',
        'traditions': ['georgian'],
        'etymology': 'Georgian Jewish toponymic surname from Krikhi (Racha region near Oni, western Georgia).',
        'variants': ['Krikheli', 'Krikhely', 'Kriheli', 'Крихели', 'კრიხელი', 'קריחלי'],
    },
    {
        'canonical': 'Sepiashvili',
        'traditions': ['georgian'],
        'etymology': 'Georgian Jewish surname (`Sepia` / Yosef + `-shvili`), Kutaisi/Kulashi/Tbilisi.',
        'variants': ['Sepiashvili', 'Sepiashwili', 'Сепиашвили', 'სეფიაშვილი', 'ספיאשוילי'],
    },
    # Indian (Bene Israel -kar)
    {
        'canonical': 'Penkar',
        'traditions': ['indian-bene-israel', 'all'],
        'etymology': 'Bene Israel Konkan village surname: Pen (Raigad district, Maharashtra) + Marathi `-kar` ("from Pen").',
        'variants': ['Penkar', 'Penker', 'פנקר'],
    },
    {
        'canonical': 'Kehimkar',
        'traditions': ['indian-bene-israel', 'all'],
        'etymology': 'Bene Israel village surname from Kihim (Alibaug/Konkan coast, Maharashtra) + `-kar`.',
        'variants': ['Kehimkar', 'Kihimkar', 'Kehimker'],
    },
    # Western Sephardim (Amsterdam / London / Livorno / Caribbean / Americas)
    {
        'canonical': 'Da Costa',
        'traditions': ['western-sephardi'],
        'etymology': 'Portuguese/Western Sephardi hereditary family name (Amsterdam PIG, London Bevis Marks, Suriname, Curaçao, Jamaica).',
        'variants': ['Da Costa', 'Dacosta', 'Costa', 'Acosta', 'de Acosta', 'Mendes da Costa'],
    },
    {
        'canonical': 'Cardozo',
        'traditions': ['western-sephardi'],
        'etymology': 'Portuguese/Sephardi surname across Amsterdam, London, Curaçao, Suriname & New York (Nunez Cardozo, Jessurun Cardozo).',
        'variants': ['Cardozo', 'Cardoso', 'Nunes Cardozo', 'Jessurun Cardozo'],
    },
    {
        'canonical': 'Pereira',
        'traditions': ['western-sephardi'],
        'etymology': 'Portuguese/Western Sephardi surname (Amsterdam/London/Caribbean; *Abendana Pereira*, *Lopez Pereira*). MUST check anti-myth firewall — widely shared with non-Jewish Iberians!',
        'variants': ['Pereira', 'Pereyra', 'Perera', 'Lopez Pereira', 'Abendana Pereira'],
    },
]

ORTHOGRAPHIC_RULES = [
    ('French vs English/Hebrew', [
        ('ou ↔ u/oo', 'Toulédano/Choueka/Douek/Halfoun vs Tuledano/Shweka/Dwek/Halfon'),
        ('ch ↔ sh', 'Choueka/Chalom/Chiche vs Shweka/Shalom/Shish'),
        ('dj / j ↔ g / y', 'Djian/Djerbi/Jacoel vs Gian/Jerbi/Yakoel'),
        ('gu + e/i ↔ g', 'Guetta/Guigui vs Ghetta/Gigi'),
    ]),
    ('Italian (Livorno / Rhodes / Libya) vs Ladino/English', [
        ('ch / gh + e/i ↔ k / g', 'Chiaro/Ghetta vs Kiaro/Getta'),
        ('ci / gi + a/o/u ↔ ch / j', 'Sciaky/Giuda vs Shaki/Juda'),
        ('s ↔ z / ss', 'Lumbroso/Carasso vs Lumbrozo/Caraso'),
    ]),
    ('Spanish / Portuguese / Ladino', [
        ('b ↔ v', 'Abarbanel/Benveniste vs Avarvanel/Benviniste'),
        ('x / j ↔ sh / kh / h', 'Ximenes/Jalfon vs Shimenes/Halfon'),
        ('s / ç / z', 'Cardozo/Nunes vs Cardoso/Nuñez'),
    ]),
    ('Arabic / Judeo-Arabic → Latin', [
        ('kh ↔ ch / h / k', 'Khalfon/Khedouri/Khoury vs Halfon/Chalfon/Kadoorie'),
        ('q ↔ k / g / c', 'Qafih/Qassis vs Kafah/Cassis'),
        ('gh ↔ r / g', 'Gharyan/Ghannam vs Garyan/Rannam'),
    ]),
    ('Russian / Cyrillic (Bukharan & Georgian)', [
        ('Bukharan -ov / -ev / -ayev / -yev', 'Pinkhasov/Borukhov/Kalantarov — drop -ov/-ev to search Hebrew/Judeo-Tajik patronymic stems in pre-1917 Tsarist/Montefiore lists!'),
        ('Georgian -shvili / -dze & ДЖ (dzh)', 'Mirilashvili, Janashvili -> Cyrillic Джанашвили (Dzhanashvili); Georgian script ს/შ/ძ/წ transliterates variably.'),
    ]),
]


def _generate_phonetic_expansions(surname: str) -> list[str]:
    clean = surname.strip()
    low = strip_accents(clean).lower()
    variants = {clean, clean.title()}

    # Lookup in curated clusters (exact or token match)
    for cl in SURNAME_CLUSTERS:
        cand_lows = {strip_accents(v).lower() for v in cl['variants']}
        if low in cand_lows or any(tok in cand_lows for tok in re.split(r'[\s-]+', low)):
            variants.update(cl['variants'])

    # Algorithmic cross-script/orthographic rules
    rules = [
        (r'^ch', 'sh'), (r'^sh', 'ch'),
        (r'ou', 'u'), (r'ou', 'oo'),
        (r'kh', 'h'), (r'kh', 'ch'), (r'kh', 'k'),
        (r'^h(?=[aeiou])', 'kh'),
        (r'ph', 'f'), (r'f', 'ph'),
        (r'z', 's'), (r's', 'z'),
        (r'c(?=[aou])', 'k'), (r'k', 'c'),
        (r'v', 'b'), (r'b', 'v'),
        (r'ee', 'i'), (r'i$', 'y'), (r'y$', 'i'),
        (r'ov$', 'off'), (r'ov$', 'ev'), (r'ayev$', 'aev'),
        (r'shvili$', 'shwili'),
    ]
    for pat, repl in rules:
        sub = re.sub(pat, repl, low)
        if sub != low:
            variants.add(sub.title())

    # Strip Bukharan -ov/-ev/-ayev or Bene Israel -kar or Maghrebi Ben-/El-/Al- prefixes
    for suf in ('ayev', 'yev', 'ov', 'ev', 'shvili', 'kar'):
        if low.endswith(suf) and len(low) > len(suf) + 2:
            variants.add(low[:-len(suf)].title())
    for pref in ('ben ', 'ben-', 'ben', 'abou', 'abu', 'el-', 'el', 'al-', 'al'):
        if low.startswith(pref) and len(low) > len(pref) + 3:
            variants.add(low[len(pref):].strip('- ').title())

    return sorted(variants)


def cmd_expand_sephardic_names(args: argparse.Namespace) -> dict[str, Any]:
    surname = args.surname.strip()
    tradition = args.tradition
    low = strip_accents(surname).lower()

    matched_clusters = []
    for cl in SURNAME_CLUSTERS:
        cand_lows = {strip_accents(v).lower() for v in cl['variants']}
        if low in cand_lows or any(tok in cand_lows for tok in re.split(r'[\s-]+', low)):
            matched_clusters.append(cl)

    expanded = _generate_phonetic_expansions(surname)

    tradition_examples: dict[str, list[str]] = {}
    for cl in SURNAME_CLUSTERS:
        if tradition == 'all' or tradition in cl['traditions']:
            tradition_examples.setdefault(cl['canonical'], cl['variants'][:6])

    return {
        'input_surname': surname,
        'tradition_filter': tradition,
        'expanded_search_variants': expanded,
        'matched_curated_clusters': matched_clusters,
        'cross_script_orthographic_rules': [
            {'axis': axis, 'pairs': [{'pattern': p, 'examples': ex} for p, ex in pairs]}
            for axis, pairs in ORTHOGRAPHIC_RULES
        ],
        'sephardi_living_grandparent_naming_pattern': {
            'rule': 'Sephardi, Maghrebi & many Mizrahi families traditionally name children after LIVING grandparents!',
            'birth_order_template': [
                '1st son -> Paternal Grandfather (EVEN IF LIVING — instant 2-generation link!)',
                '1st daughter -> Paternal Grandmother (even if living)',
                '2nd son -> Maternal Grandfather',
                '2nd daughter -> Maternal Grandmother',
                'Subsequent children -> Uncles, aunts, or deceased distinguished relatives',
            ],
            'critical_contrast_with_ashkenazi': (
                'Ashkenazi custom strictly avoids naming a child after a living relative — meaning two Ashkenazi '
                'first cousins sharing a grandfather\'s name usually proves the grandfather died BEFORE they were born. '
                'In Sephardi/Maghrebi/Mizrahi trees, the opposite is true: a child bearing a grandparent\'s name is '
                'frequently born WHILE that grandparent is alive (and often yields two living cousins with the exact same full name!).'
            ),
        },
        'patronymic_and_non_surname_traditions': {
            'ethiopian_beta_israel_7_gen_abba': (
                'Beta Israel (Ethiopian Jews) did NOT carry fixed hereditary European-style surnames prior to Israeli absorption. '
                'Identity followed an oral 7-generation `Abba` patronymic chain: [Given Name] + [Father] + [Grandfather] + ... '
                '(e.g., Berhanu Desta Abebe Tadesse...). In Israel, a father\'s or grandfather\'s given name was often registered as a surname — '
                'meaning two full cousins may carry different Israeli surnames unless you reconstruct the 7-generation Abba chain!'
            ),
            'yemenite_ben_chains': (
                'Yemenite Jews primarily used long Hebrew patronymic chains (`X ben Y ben Z ben W`) alongside clan/town/trade '
                'epithets (Sharabi, Dhamari, Sanani, Madmoni, Kafah). Always record at least 3–4 patronymic links rather than relying on a single modern surname.'
            ),
            'bukharan_ov_ayev_and_georgian_shvili': (
                'Bukharan Jews adopted Russian Tsarist/Soviet `-ov/-ev/-ayev` endings onto Hebrew/Judeo-Tajik patronymics or '
                'titles (Pinkhasov, Borukhov, Kalantarov, Mullokandov). Georgian (Gurji) Jews use Georgian `-shvili` ("child of") '
                'or `-dze` / toponymic endings (Mirilashvili, Janashvili, Krikheli). Pre-1900 synagogue/Montefiore records list them without `-ov` or `-shvili`!'
            ),
            'indian_bene_israel_kar': (
                'Bene Israel Jews of Maharashtra carry Marathi `-kar` surnames formed from their ancestral Konkan coast village '
                '(Penkar = from Pen, Kehimkar = from Kihim, Awaskar = from Awas, Talkar = from Tal) — completely distinct from Baghdadi surnames (Sassoon, Kadoorie, Ezra).'
            ),
        },
        'anti_myth_firewall_fake_sephardic_surname_lists': {
            'severity': 'CRITICAL_FIREWALL',
            'warning': (
                'IGNORE commercial or viral "5,000 Sephardic Surnames" lists (often sold alongside DNA tests or Spanish/Portuguese '
                'citizenship pitches). Having an Iberian surname such as Silva, Pereira, Rodrigues, Mendes, Cardozo, Lopes, '
                'Garcia, Perez, Torres, or Morales is ZERO genealogical proof of Sephardi or Converso ancestry! '
                'Those surnames were carried by millions of Old Christians and by colonized/enslaved peoples across Spain, '
                'Portugal, Latin America, Goa, and Africa. Valid proof requires a documented paper trail through Jewish '
                'communal registers, ketubot, circumcision/burial books, Inquisition processos, or verified consular/civil records.'
            ),
        },
        'tradition_benchmark_examples': tradition_examples,
    }


# =============================================================================
# 6. 14-Community Heritage & Archive Router (route-heritage)
# =============================================================================

HERITAGE_ROUTES: dict[str, dict[str, Any]] = {
    'morocco': {
        'title': 'Morocco — Tangier, Tetouan (Haketía), Fez, Meknes, Marrakesh, Casablanca & Essaouira (Mogador)',
        'languages_and_scripts': ['French', 'Spanish (Northern Protectorate / Tangier / Tetouan)', 'Hebrew / Solitreo (cursive Judeo-Spanish/Maghrebi!)', 'Judeo-Arabic', 'Haketía'],
        'naming_tradition': 'Sephardi living-grandparent naming; Megorashim (1492 Iberian exiles: Toledano, Benchimol, Abecassis, Laredo, Pinto) vs Toshavim (indigenous Moroccan: Ohana, Ohayon, Elbaz, Amsellem, Bitton).',
        'critical_traps_and_events': [
            '1912–1956 split jurisdiction: French Protectorate (Casablanca, Fes, Meknes, Marrakesh, Mogador) vs Spanish Protectorate (Tetouan, Larache, Alcazarquivir) vs International Zone (Tangier) vs Spanish Plazas (Ceuta, Melilla)!',
            '1940–1942 Vichy French labor camps in Morocco (Bou Arfa, Berguent/Ain Beni Mathar, Kenadsa) interned foreign/refugee Jews & dissidents.',
            '1961–1964 Operation Yachin (HIAS/JDC/Israel) evacuated ~97,000 Moroccan Jews via Casablanca/Tangier -> Marseille -> Israel (many settled in Ashdod, Dimona, Kiryat Shmona, Beer Sheva, or France/Montreal).',
            'Pre-1956 Moroccan Jews rarely appear in universal French civil état civil (unlike Algeria!); primary records are AIU school rolls, ketubot, Bet Din registers, and Spanish/Consular files.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city tangier --limit 15 --output /tmp/aiu_tanger.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --query "Tetouan" --limit 15 --output /tmp/aiu_tetouan.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Mellah of Fez" --region maghreb --output /tmp/wd_fes.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "tetouan" --scope maghrebi --output /tmp/ia_morocco.json',
        ],
        'archives': [
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Massive 1862–1970s school rolls, student lists, teacher letters & relief dossiers for Tanger, Tetouan, Fes, Casablanca, Marrakesh, Mogador, Meknes, Rabat.'},
            {'name': 'NLI Ktiv & Ketubot (nli.org.il)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Rich digitized Moroccan ketubot (Fez, Meknes, Marrakesh, Tangier, Mogador, Debdou) with Solitreo/Hebrew signatures and maternal/paternal chains.'},
            {'name': 'JDC Archives Names Database (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'WWII Tangier/Casablanca refugee lists, 1950s–60s Operation Yachin transit & Marseille Camp Arenes records.'},
            {'name': 'SephardicGen (sephardicgen.com)', 'status': 'DOCUMENTED', 'holds': 'Tangier, Tetouan, Mogador & Casablanca index compilations and consolidated North African surname databases.'},
            {'name': 'CAHJP Jerusalem & Archives du Maroc / Musée du Judaïsme Marocain (Casablanca)', 'status': 'DOCUMENTED', 'holds': 'Bet Din registers, Tangier Junta/community minute books (Actas), and Northern Morocco Spanish civil/consular registers.'},
            {'name': 'Arolsen Archives & Mémorial de la Shoah', 'status': 'VERIFIED', 'holds': '1940–42 Vichy North African internment camps (Bou Arfa, Berguent) and Casablanca refugee transit lists.'},
        ],
        'escalation_order': [
            '1. Determine exact Moroccan zone (French vs Spanish Tetouan vs International Tangier).',
            '2. Query aiu-search for the ancestral city + surname variants from expand-sephardic-names.',
            '3. Inspect NLI Ketubot and JDC Archives interactively in a browser for marriage contracts and 1940s–60s transit files.',
            '4. Cross-check SephardicGen, Israel State Archives / CZA (Operation Yachin), and Marseille/Montreal/Caracas diaspora records.',
        ],
    },
    'algeria': {
        'title': 'Algeria — Algiers, Oran, Constantine, Tlemcen, Ghardaïa (Mzab) & Annaba (Bône)',
        'languages_and_scripts': ['French (État Civil 1830s–1962)', 'Hebrew', 'Judeo-Arabic'],
        'naming_tradition': 'Sephardi living-grandparent naming; French civil records standardized surnames after 1830s–1870.',
        'critical_traps_and_events': [
            '1870 CRÉMIEUX DECREE (HUGE ADVANTAGE): Native Algerian Jews became full French citizens overnight — meaning French civil births, marriages, and deaths (1830s–1900s/1920s) were kept identically to mainland France! (Exception: Southern Mzab/Ghardaïa Jews remained under indigenous status until 1961!).',
            '1940–1942 VICHY ABROGATION: Vichy France repealed the Crémieux Decree (Oct 1940), expelled Jewish teachers/students from schools, and interned Jews in Algerian Sahara camps (Bedeau, Djelfa, Hadjerat M\'Guil, Bossuet).',
            '1962 EXODUS: ~130,000 Algerian Jews departed almost overnight in 1962, primarily to mainland France (Service Central d\'État Civil in Nantes holds post-1900/1962 French repatriate vital acts!).',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city algiers --limit 15 --output /tmp/aiu_alger.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city constantine --limit 15 --output /tmp/aiu_constantine.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Great Mosque Synagogue Oran" --region maghreb --output /tmp/wd_oran.json',
        ],
        'archives': [
            {'name': 'ANOM — Archives Nationales d\'Outre-Mer (anom.archivesnationales.culture.gouv.fr)', 'status': 'DOCUMENTED', 'holds': 'FREE digitized French Algeria État Civil (births, marriages, deaths ~1830–1920s) + French naturalizations; interactive browser required.'},
            {'name': 'Service Central d\'État Civil (Nantes, France — diplomatie.gouv.fr)', 'status': 'DOCUMENTED', 'holds': 'Microfilmed/reconstituted vital acts (1830s–1962) for French citizens born in Algeria (direct family/legal request for post-100-year or recent acts).'},
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Correspondence, Vichy-era exclusion reports & school rolls for Alger, Oran, Constantine, Tlemcen.'},
            {'name': 'Arolsen Archives & Mémorial de la Shoah', 'status': 'VERIFIED', 'holds': '1940–42 Bedeau, Djelfa & Hadjerat M\'Guil camp lists + Vichy Algerian racial census dossiers.'},
            {'name': 'Genealogie Algerie-Maroc-Tunisie (GAMT) & Cercle de Généalogie Juive (Paris)', 'status': 'DOCUMENTED', 'holds': 'Indexed Oran, Algiers, Constantine & Tlemcen civil extracts and Algerian Jewish cemetery transcriptions.'},
        ],
        'escalation_order': [
            '1. Open ANOM interactively in a browser for pre-1920s French Algerian births, marriages, and deaths (check 1870–1875 Crémieux delayed registrations!).',
            '2. Query aiu-search for Alger/Oran/Constantine/Tlemcen context.',
            '3. Check Mémorial de la Shoah / Arolsen for 1940–42 Vichy persecution or Bedeau/Djelfa internment.',
            '4. Request post-1920 vital acts from Service Central d\'État Civil in Nantes.',
        ],
    },
    'tunisia': {
        'title': 'Tunisia — Tunis (Twansa & Grana/Livornese), Djerba, Sfax, Sousse, Nabeul & Bizerte',
        'languages_and_scripts': ['French', 'Italian (Grana / Livornese protégés)', 'Hebrew', 'Judeo-Arabic'],
        'naming_tradition': 'Twansa (indigenous Tunisian Jews: Fitoussi, Haddad, Cohen-Tanugi, Uzan, Taïeb, Zarka) vs Grana / Livornesi (Portuguese-Italian merchants from Livorno holding Tuscan/Italian nationality: Lumbroso, Valensi, Guttierez, Cardoso, Moreno, Enriquez).',
        'critical_traps_and_events': [
            'NOV 1942 – MAY 1943 NAZI OCCUPATION: Germany occupied Tunisia directly for 6 months, forcing ~5,000 Tunisian Jews into forced-labor camps (Bizerte, Sfax, Nabeul, Zaghouan, Cheylus) — many survivors later filed postwar German BEG compensation claims!',
            'NATIONALITY SPLIT: Grana families held Italian (or French) nationality — check BOTH Italian consular / Livorno registers AND French Protectorate ANOM / Nantes records!',
            'Djerba (Hara Kebira & Hara Sghira) preserved deeply intact rabbinic lineages and Hebrew-printed communal books.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city tunis --limit 15 --output /tmp/aiu_tunis.json',
            'uv run scripts/sephardic_mizrahi_cli.py cdec-mediterranean --query "Tunisi" --limit 15 --output /tmp/cdec_tunisia.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "El Ghriba synagogue" --region maghreb --output /tmp/wd_djerba.json',
        ],
        'archives': [
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Extensive AIU school, artisan & communal archives for Tunis, Sfax, Sousse, and Djerba.'},
            {'name': 'CDEC Digital Library (digital-library.cdec.it)', 'status': 'VERIFIED', 'holds': 'Italian-subject Grana Jews in Tunisia and Tunisia/Libya cross-border wartime records.'},
            {'name': 'Yad Ben Zvi Institute / NLI Ketubot (nli.org.il)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Tunis Portuguese Jewish (Grana) marriage register (1843–1854) and Tunis/Djerba ketubot.'},
            {'name': 'Arolsen Archives & Yad Vashem + German BEG Compensation Archives', 'status': 'VERIFIED', 'holds': '1942–43 Nazi Tunisian labor-camp rosters and postwar BEG reparations claims.'},
            {'name': 'ANOM / Nantes Service Central d\'État Civil (French Protectorate 1881–1956)', 'status': 'DOCUMENTED', 'holds': 'French-naturalized and French-registered Tunisian civil vital records.'},
        ],
        'escalation_order': [
            '1. Determine whether the family was Twansa (Tunisian/French Protectorate) or Grana (Italian/Livornese).',
            '2. Query aiu-search (Tunis, Sfax, Sousse) and cdec-mediterranean (if Grana/Italian).',
            '3. Check Arolsen & Yad Vashem for 1942–43 German forced-labor camps and NLI Ketubot in browser.',
        ],
    },
    'libya': {
        'title': 'Libya — Tripoli (Hara), Benghazi, Zliten, Khoms, Misurata & Jebel Nafusa (Gharyan, Yafran, Tigrinna)',
        'languages_and_scripts': ['Italian (1911–1943 Stato Civile)', 'Hebrew', 'Judeo-Arabic', 'French/English (post-1943 BMA)'],
        'naming_tradition': 'Patronymic chains + hereditary family names (Labi, Guetta, Hassan, Fadlun, Nahum, Arbib, Tayar, Raccah, Halfon, Meghnagi).',
        'critical_traps_and_events': [
            'GOLDEN RULE: Libyan Jewish genealogy is researched in ROME, LONDON, NEW YORK, JERUSALEM & PARIS — NOT Libya!',
            '1938–1951 NATIONALITY ROUTING: (a) Libyan/Italian subjects -> 1938 Racial Laws & 1942 desert deportation to GIADO camp (~2,600 Cyrenaica Jews; ~562 died of typhus); (b) British passport/protégés -> interned in Italy Jan 1942 -> deported to BERGEN-BELSEN & Innsbruck/Reichenau; (c) French/Tunisian subjects -> trucked to Tunisia/Algeria.',
            '1948–1951 IRO FALSE-ORIGIN TRAP: To qualify for post-WWII European refugee aid/visas in Italy, some Libyan Jewish DP records falsely listed European birthplaces like "Sofia, Bulgaria"!',
            'ISRAELI MOSHAV VILLAGE CLUSTERS: Whole Libyan villages resettled together in Israel: Gharyan -> Porat/Alma, Zliten -> Zetan/Shalva, Khoms -> Ben Zakai, Tripoli/Benghazi -> Netanya/Bat Yam/Or Yehuda.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py cdec-mediterranean --community-hint libya --limit 15 --output /tmp/cdec_libya.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city tripoli --limit 15 --output /tmp/aiu_tripoli.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Giado concentration camp" --region maghreb --output /tmp/wd_giado.json',
        ],
        'archives': [
            {'name': 'CDEC Digital Library Milan (digital-library.cdec.it)', 'status': 'VERIFIED', 'holds': 'Libyan Jewish Shoah/Giado/Bergen-Belsen dossiers, Livornese Grana links & 139 Edoth/TRAME testimonies.'},
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Tripoli AIU school/community reports (1890s–1930s) before Italian fascist closures.'},
            {'name': 'JDC Archives (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Richest 1943–1951 holding: Tripoli office files, Giado liberation/relief & 1949–51 Aliyah airlift/ship rolls.'},
            {'name': 'NLI Ketubot & CAHJP URO/BEG Reparation Files', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Libyan ketubot (browser) & postwar German Giado compensation/witness claims (CAHJP).'},
            {'name': 'Arolsen Archives + UK TNA FO 160 / FO 1015', 'status': 'VERIFIED', 'holds': 'Bergen-Belsen British-Libyan internees, M.18 cards & British Military Administration Tripoli/Benghazi files.'},
            {'name': 'Or Shalom (Bat Yam, Israel) & Libyan Jewish Heritage Center', 'status': 'DOCUMENTED', 'holds': 'Preserved Tripoli/Benghazi family trees, moshav origin lists & oral histories.'},
        ],
        'escalation_order': [
            '1. Establish 1938–1951 nationality FIRST (Italian/Libyan vs British protégé vs French/Tunisian).',
            '2. Query cdec-mediterranean and aiu-search --city tripoli.',
            '3. Check JDC Archives (browser) & Arolsen for Giado, Bergen-Belsen, and 1949–51 Italy/Israel transit (watch false IRO birthplaces!).',
            '4. Trace village origin sideways via Israeli moshav settlement clusters (Or Shalom / CZA).',
        ],
    },
    'egypt': {
        'title': 'Egypt — Cairo (Haret al-Yahud, Abbasiya, Heliopolis, Maadi), Alexandria, Tanta, Mansoura & Port Said (incl. Karaites)',
        'languages_and_scripts': ['French (lingua franca of Egyptian Jewry)', 'Italian', 'Greek', 'English', 'Arabic', 'Hebrew'],
        'naming_tradition': 'Cosmopolitan mix of autochthonous Musta\'arabi, Maghrebi, Syrian/Halabi, Sephardi-Ottoman, Italian, and Karaite families.',
        'critical_traps_and_events': [
            'FOREIGN NATIONALITY RULE (HUGE BREAKTHROUGH): Until ~1956, a majority of Egyptian Jews held stateless status or FOREIGN passports (British, French, Italian, Greek, Spanish) under the Capitulations — meaning their births/marriages/deaths sit in UK GRO Consular Registers, French Nantes, Italian Consulate/CDEC, or Greek archives!',
            'YESHIVA UNIVERSITY JAMIE LEHMANN MEMORIAL COLLECTION: Holds Cairo Jewish community vital registers (1886–1961) — births, marriages, divorces, circumcisions & Bassatine cemetery records (accessible via Yeshiva Univ. / CJH / Les Fleurs de l\'Orient!).',
            '1948–1957 EXPULSIONS: Egyptian Jews were expelled or fled in waves (1948, 1956 Suez Crisis, 1967) to Israel, France, Italy, Brazil (São Paulo), UK, Australia, and US — check Red Cross (ICRC) laissez-passer & JDC/HIAS transit dossiers!',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city cairo --limit 15 --output /tmp/aiu_caire.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city alexandria --limit 15 --output /tmp/aiu_alex.json',
            'uv run scripts/sephardic_mizrahi_cli.py cdec-mediterranean --query "Alessandria d\'Egitto" --limit 15 --output /tmp/cdec_egypt.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "cairo genizah" --scope yemen-iraq-syria-egypt --output /tmp/ia_egypt.json',
        ],
        'archives': [
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Caire, Alexandrie & Tanta school directories, communal letters & student lists (1890s–1950s).'},
            {'name': 'Yeshiva University — Jamie Lehmann Memorial Collection (Cairo Registers 1886–1961)', 'status': 'DOCUMENTED', 'holds': 'Digitized/microfilmed Cairo Rabbinate birth, marriage, divorce & burial registers (1886–1961).'},
            {'name': 'Les Fleurs de l\'Orient (farhi.org) & Bassatine Cemetery / Nebi Daniel Association', 'status': 'DOCUMENTED', 'holds': 'Major Egyptian-Sephardi/Levantine family trees & Alexandria/Cairo synagogue index reconstructions.'},
            {'name': 'JDC Archives (search.archives.jdc.org) & ICRC Archives', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': '1956–57 Suez expulsion relief, refugee transit lists (Naples/Marseille/Paris) & Red Cross travel files.'},
            {'name': 'UK TNA Foreign Office Consular Registers (Cairo/Alexandria) & French Nantes', 'status': 'DOCUMENTED', 'holds': 'Consular vital events for British, French, Italian & Greek protégés living in Egypt.'},
        ],
        'escalation_order': [
            '1. Determine passport/protégé status in Egypt (British, French, Italian, Greek, Spanish, or stateless).',
            '2. Query aiu-search (Caire / Alexandrie) and cdec-mediterranean (Italian-Egyptians).',
            '3. Check Yeshiva Univ. Jamie Lehmann Cairo Registers (1886–1961) & Les Fleurs de l\'Orient.',
            '4. Trace 1956–57 expulsion transit via JDC Archives (browser) and Marseille/Naples/São Paulo arrival rolls.',
        ],
    },
    'syria-lebanon': {
        'title': 'Syria & Lebanon — Aleppo (Halab / Aram Tzova), Damascus (Sham), Qamishli & Beirut (Wadi Abu Jamil)',
        'languages_and_scripts': ['Arabic / Judeo-Arabic', 'Hebrew', 'French (Mandate & AIU)', 'Ottoman Turkish (pre-1918)', 'Spanish/Portuguese (Americas diaspora)'],
        'naming_tradition': 'Sephardi living-grandparent naming + Halabi/Shami clans (Dwek, Choueka, Sutton, Harari, Gindi, Tawil, Lagnado, Picciotto, Silvera, Farhi, Ades, Kassin, Daye).',
        'critical_traps_and_events': [
            'OTTOMAN NÜFUS & PRE-1920 MANIFEST TRAP: Syrian/Lebanese emigrants arriving in New York, Buenos Aires, Mexico City, or São Paulo before 1922 frequently appear on ship manifests as born in "Turkey" or "Turquie"!',
            'ALEPPO vs DAMASCUS SPLIT: New York\'s Brooklyn community (Magen David / Shaare Zion), Mexico City (Monte Sinai), Panama, Manchester, and São Paulo maintain separate Halabi (Aleppo) and Shami (Damascus) communal marriage/circumcision registers!',
            '1947 ALEPPO POGROM & 1992–94 EXODUS: 1947 riots destroyed parts of Aleppo\'s Great Synagogue (Damascus Keter / Aleppo Codex era); later Beirut (1975–85) and Damascus (1992–94) departures settled in Brooklyn, Israel, France, and Latin America.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city aleppo --limit 15 --output /tmp/aiu_alep.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city damascus --limit 15 --output /tmp/aiu_damas.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city beirut --limit 15 --output /tmp/aiu_beyrouth.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Central Synagogue of Aleppo" --region egypt-levant --output /tmp/wd_aleppo.json',
        ],
        'archives': [
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Alep, Damas, Beyrouth & Saïda AIU school/communal archives (1860s–1960s) + Qamishli notes.'},
            {'name': 'Sephardic Heritage Project / Aleppo & Damascus Community Registries (Brooklyn)', 'status': 'DOCUMENTED', 'holds': 'Magen David / Shaare Zion / Ahaba VeAhva marriage, circumcision & cemetery registers + Halabi genealogy databases.'},
            {'name': 'NLI Ketubot (nli.org.il) & CAHJP Jerusalem', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Aleppo, Damascus & Beirut ketubot and rabbinic community pinkasim.'},
            {'name': 'FamilySearch Collection 4496121 & IGRA (Ottoman Nüfus 1876–1917)', 'status': 'DOCUMENTED', 'holds': 'Digitized Ottoman population registers for Greater Syria/Palestine (Damascus/Beirut vilayets for Jerusalem/Safed/Tiberias/Haifa) — interactive registration required on IGRA/FamilySearch.'},
            {'name': 'JDC Archives (search.archives.jdc.org) & Judy Feld Carr / CZA Files', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': '1940s–90s Beirut & Damascus rescue/emigration assistance.'},
        ],
        'escalation_order': [
            '1. Run expand-sephardic-names to bridge French-Egypt/Beirut spellings (Choueka, Douek) vs US/Israeli spellings (Shweka, Dwek).',
            '2. Query aiu-search for Alep, Damas, and Beyrouth.',
            '3. Bridge sideways to Brooklyn (Sephardic Heritage Project), Mexico City, São Paulo, or Buenos Aires communal records (and check "Turkey" on pre-1922 manifests!).',
        ],
    },
    'iraq-baghdadi': {
        'title': 'Iraq & Baghdadi Global Diaspora — Baghdad, Basra, Mosul, Kirkuk, Erbil (Kurdistani) -> Bombay, Calcutta, Singapore, Shanghai & London',
        'languages_and_scripts': ['Arabic / Judeo-Arabic', 'Hebrew', 'Neo-Aramaic (Kurdistani Jews of Mosul/Zakho/Erbil)', 'English (India/Shanghai/Mandate)', 'French (AIU)'],
        'naming_tradition': 'Patronymic chains (`X ben Y`) in Iraq alongside hereditary mercantile dynasties (Sassoon, Kadoorie, Ezra, Gabbai, Somekh, Hardoon, Elias, Silas, Judah, Shamash, Dangoor, Zilkha).',
        'critical_traps_and_events': [
            '1941 FARHUD & 1950–1951 OPERATION EZRA & NEHEMIAH: Following denaturalization laws (1950), ~120,000 Iraqi Jews were airlifted via Cyprus/Iran to Israel; Iraqi passports/assets were confiscated -> primary departure lists sit at the Babylonian Jewry Heritage Center (Or Yehuda), CZA, and ISA!',
            'THE BAGHDADI INDIAN-OCEAN BRIDGE: Between 1820 and 1945, Baghdad/Basra Jews built tightly linked communities in BOMBAY (Magen David Byculla, Keneseth Eliyahoo), CALCUTTA (Maghen David, Beth El), RANGOON, SINGAPORE (Maghain Aboth), HONG KONG (Ohel Leah), SHANGHAI (Ohel Rachel), and LONDON — generating rich English-language British India, UK TNA & Shanghai Municipal files!',
            'KURDISTANI JEWS (Zakho, Dohuk, Amadiya, Erbil, Kirkuk): Distinct Neo-Aramaic (*Lishana Deni*) rural/mountain communities documented in Israel\'s Kurdistani heritage archives and Oral History divisions.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city baghdad --limit 15 --output /tmp/aiu_bagdad.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city basra --limit 15 --output /tmp/aiu_bassorah.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "baghdadi" --scope baghdadi-india-shanghai --output /tmp/ia_baghdadi.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Keneseth Eliyahoo Synagogue" --region india --output /tmp/wd_bombay.json',
        ],
        'archives': [
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Massive collections for Bagdad (since 1864!), Bassorah, Mossoul & Hillah school/community files.'},
            {'name': 'Babylonian Jewry Heritage Center (Or Yehuda, Israel — babylonjewry.org.il)', 'status': 'DOCUMENTED', 'holds': 'Premier Iraqi Jewish archive: Operation Ezra & Nehemiah files, 1941 Farhud victim lists, Baghdad pinkasim & genealogy database.'},
            {'name': 'Israel State Archives (archives.gov.il) & Central Zionist Archives (CZA)', 'status': 'DOCUMENTED', 'holds': '1950–51 Operation Ezra & Nehemiah Aliyah passenger manifests and British Mandate Iraq-Palestine visa files.'},
            {'name': 'FIBIS & British Library India Office Records (see indian-south-asian-genealogy)', 'status': 'VERIFIED', 'holds': 'Bombay & Calcutta Baghdadi Jewish births, marriages, wills, probate & naturalizations.'},
            {'name': 'JDC Archives (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': '1941 Farhud relief, 1950–51 airlift & Shanghai Baghdadi/Ashkenazi wartime refugee files.'},
            {'name': 'NLI Ketubot (nli.org.il)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Baghdad, Basra, Bombay & Calcutta ketubot.'},
        ],
        'escalation_order': [
            '1. Query aiu-search (Bagdad, Bassorah, Mossoul) and ia-sephardic-mizrahi (--scope baghdadi-india-shanghai).',
            '2. If any branch traded in Bombay/Calcutta/Singapore/Shanghai/London, pair with indian-south-asian-genealogy (live FIBIS CLI) & UK TNA naturalizations.',
            '3. Check Babylonian Jewry Heritage Center, CZA/ISA (Operation Ezra & Nehemiah), and NLI Ketubot in browser.',
        ],
    },
    'yemen-aden': {
        'title': 'Yemen & Aden — Sana‘a, Dhamar, Rada‘a, Shar‘ab, Habban (Hadramaut) & British Crown Colony of Aden',
        'languages_and_scripts': ['Hebrew', 'Judeo-Arabic', 'English (Aden Crown Colony 1839–1967)'],
        'naming_tradition': 'Long Hebrew patronymic chains (`X ben Y ben Z ben W`) + regional/clan names (Sharabi, Madmoni, Kafah, Habshush, Tzadok, Dhamari, Sanani, Mashraki, Gamliel).',
        'critical_traps_and_events': [
            '1949–1950 OPERATION MAGIC CARPET (*On Wings of Eagles*): ~49,000 Yemenite Jews walked to British Aden (Hashed / Geula Camp) and were airlifted by Alaska Airlines/JDC planes to Israel!',
            '1882 EARLY YEMENITE ALIYAH (*E\'eleh BeTamar*): Hundreds of Yemenite families walked/sailed to Jerusalem (Silwan/Kfar HaShiloah, Nahalat Tzvi) and Jaffa decades BEFORE 1948 — check Ottoman Nüfus & Montefiore/Yemenite Quarter records!',
            'ADEN BRITISH CROWN COLONY RECORDS: Aden was governed from British Bombay until 1937 and directly by London until 1967 -> British India Office (IOR) & UK TNA Colonial Office (CO 725) hold Aden Jewish community & 1947 Aden pogrom files!',
            'DECLASSIFIED YEMENITE, MIZRAHI & BALKAN CHILDREN AFFAIR FILES: Israel State Archives (archives.gov.il) declassified thousands of 1948–1954 camp/hospital/inquiry files online!',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "Yemen" --scope yemen-iraq-syria-egypt --output /tmp/ia_yemen.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Aden" --region iraq-yemen --output /tmp/wd_aden.json',
        ],
        'archives': [
            {'name': 'Israel State Archives (archives.gov.il — Magic Carpet & Declassified Inquiry Files)', 'status': 'DOCUMENTED', 'holds': 'Hashed camp lists, 1949–50 airlift manifests, and declassified 1948–54 missing-children inquiry dossiers.'},
            {'name': 'JDC Archives Names Database (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Primary financing & camp administration records for Hashed Camp (Aden) and Operation Magic Carpet.'},
            {'name': 'Central Zionist Archives (CZA) & Association for Society & Culture (E\'eleh BeTamar, Netanya)', 'status': 'DOCUMENTED', 'holds': 'Aliyah lists, Yemenite rabbinic manuscripts & oral village genealogies.'},
            {'name': 'NLI Ketubot & Ktiv Manuscripts (nli.org.il)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Sana‘a, Dhamar, Rada‘a & Aden ketubot with deep `X ben Y ben Z` patronymics.'},
            {'name': 'UK TNA (CO 725 / FO) & British Library IOR (Aden)', 'status': 'DOCUMENTED', 'holds': 'Aden British Colony civil/court/passport records (1839–1967) & 1947 Aden riot dossiers.'},
        ],
        'escalation_order': [
            '1. Reconstruct at least 3–4 generations of the Hebrew `X ben Y ben Z` patronymic chain and exact Yemeni village/region.',
            '2. Check JDC Archives (browser) for Aden Hashed Camp / Operation Magic Carpet transit files.',
            '3. Search Israel State Archives (archives.gov.il) & CZA for 1949–50 airlift rolls (and declassified inquiry files if tracing separated children).',
        ],
    },
    'ottoman-salonika-rhodes': {
        'title': 'Ottoman Sephardi & Romaniote Heartland — Salonika, Rhodes/Cos, Izmir (Smyrna), Istanbul, Edirne, Sarajevo, Monastir & Ioannina',
        'languages_and_scripts': ['Ladino / Judeo-Spanish (Rashi script & Solitreo!)', 'Ottoman Turkish / Modern Turkish', 'Greek', 'French (AIU)', 'Italian (Rhodes & Cos 1912–1943)'],
        'naming_tradition': 'Sephardi living-grandparent naming; SALONIKA 29 KEHALIM KEY: pre-1917 Salonika congregations were organized by 1492 Iberian/Italian origin (Castilla, Aragón, Catalán, Lisboa, Evora, Sicilia, Calabria, Puglia, Provenza) — identifying the *Kahal* recovers the pre-1492 origin!',
        'critical_traps_and_events': [
            '1917 GREAT SALONIKA FIRE & 1943–44 SHOAH: Destroyed 32 synagogues & pre-1917 communal pinkasim; in 1943 ~95% of Salonika\'s ~48,000 Jews were deported to Auschwitz-Birkenau.',
            'RHODES & COS ITALIAN RULE (1912–1943 -> AUSCHWITZ JULY 1944): Rhodes Jews were Italian subjects — meaning pre-1943 vital/passport/Shoah records sit in **Italy\'s CDEC Digital Library** AND Italian archives (`Rodi`/`Cos`), NOT only Greek archives!',
            '1934 TURKISH SURNAME LAW (*Soyadı Kanunu*): Jews in Istanbul, Izmir, and Edirne often kept older Sephardi family names OR adopted Turkish/modified surnames in 1934 (e.g., *Danon*, *Almaleh*, *Pinto*, *Mitrani*, *Karasu*).',
            'MONASTIR / SKOPJE (Vardar Macedonia) & THRACE: Deported by Bulgarian forces in March 1943 to Treblinka.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py cdec-mediterranean --community-hint rhodes --limit 15 --output /tmp/cdec_rhodes.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city salonika --limit 15 --output /tmp/aiu_salonique.json',
            'uv run scripts/sephardic_mizrahi_cli.py aiu-search --city izmir --limit 15 --output /tmp/aiu_smyrne.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "salonika" --scope ottoman-ladino --output /tmp/ia_salonika.json',
        ],
        'archives': [
            {'name': 'CDEC Digital Library Milan (digital-library.cdec.it)', 'status': 'VERIFIED', 'holds': 'Rhodes & Cos July 1944 Auschwitz deportation lists, Italian Aegean registries & Istanbul/Izmir emigrants in Italy.'},
            {'name': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'holds': 'Rich 1864–1940s archives for Salonique, Smyrne, Constantinople, Andrinople (Edirne), Monastir & Rhodes.'},
            {'name': 'Yad Vashem & Arolsen Archives', 'status': 'VERIFIED', 'holds': 'Salonika 1943, Rhodes 1944, Monastir/Skopje 1943 Treblinka & Belgrade/Jasenovac records.'},
            {'name': 'Jewish Museum of Greece / KIS & SephardicGen / JewishGen Greece', 'status': 'DOCUMENTED', 'holds': 'Salonika 1917–1943 reconstruction, Ioannina Romaniote registers & Rhodes survivor indexes.'},
            {'name': 'Quincentennial Foundation Museum of Turkish Jews (Istanbul) & Ottoman Nüfus', 'status': 'DOCUMENTED', 'holds': 'Istanbul Neve Shalom / Izmir Bet Israel registers & Ottoman municipal censuses.'},
        ],
        'escalation_order': [
            '1. Distinguish Sephardi (Ladino) vs Romaniote (Ioannina/Arta/Chalkis) and post-1912 sovereignty (Greece vs Italian Rhodes vs Turkey vs Yugoslavia).',
            '2. Query cdec-mediterranean (for Rhodes/Cos/Izmir-Italy) and aiu-search (Salonique, Smyrne, Constantinople).',
            '3. Pair with greek-balkan-and-mediterranean-genealogy & jewish-holocaust-and-diaspora-genealogy for Yad Vashem/Arolsen/KIS.',
        ],
    },
    'bukharan-central-asia': {
        'title': 'Bukharan / Central Asian Jews — Bukhara, Samarkand, Tashkent, Kokand, Margilan, Shakhrisabz, Dushanbe & Merv (to Queens NY & Israel)',
        'languages_and_scripts': ['Bukhori (Judeo-Tajik, written in Hebrew Rashi/square script until 1929 -> Latin -> Cyrillic 1940!)', 'Russian', 'Uzbek / Tajik', 'Hebrew'],
        'naming_tradition': 'Patronymic chains converted into Russian `-ov/-ev/-ayev` surnames in late 19th–early 20th c. (Pinkhasov, Borukhov, Kalantarov, Mullokandov, Kandkhorov, Davydov, Niyazov, Ishakov, Yadgarov). Watch for Chala (forced Muslim converts in Bukhara!).',
        'critical_traps_and_events': [
            'THE 1941–42 SOVIET EVACUATION OVERLAP: Hundreds of thousands of Ashkenazi Jews evacuated to Tashkent/Samarkand/Bukhara in 1941–42! Distinguish indigenous Bukharan Jews (*tuzemnye evrei* in Tsarist records!) from wartime Ashkenazi evacuees.',
            'SCRIPT SHIFT TRAP: Bukhori switched scripts three times (Hebrew -> 1929 Latin -> 1940 Cyrillic)! Always search Cyrillic (`Пинхасов`, `Борухов`, `Калантаров`), Latin, and Hebrew (`פינחסוב`) spellings.',
            'PRE-1917 BUKHARIM QUARTER JERUSALEM BRIDGE: Wealthy Bukharan families built the Bukharim quarter in Jerusalem starting in the 1890s -> check **Montefiore Censuses**, **Ottoman Nüfus (FamilySearch 4496121)**, and **Har HaZeitim / Har HaMenuchot** graves!',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py expand-sephardic-names --surname "Kalantarov" --tradition bukharan --output /tmp/name_kalantarov.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "Bukharan" --scope bukharan-georgian --output /tmp/ia_bukharan.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Bukhara" --region central-asia-caucasus --output /tmp/wd_bukhara.json',
        ],
        'archives': [
            {'name': 'AskBobo / Bukharan Jewish Genealogy & Bukharian Museum (Queens NY)', 'status': 'DOCUMENTED', 'holds': 'Community family trees, Bukharan-American heritage publications (Bukharian Times) & Samarkand/Bukhara oral pedigrees.'},
            {'name': 'National Library of Israel (NLI) & HebrewBooks.org', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Bukharan ketubot & early 20th-century Bukhori Hebrew-script imprints from Jerusalem & Tashkent (NLI is browser-only).'},
            {'name': 'Montefiore Censuses & Ottoman Nüfus (FamilySearch 4496121) / IGRA', 'status': 'DOCUMENTED', 'holds': '1890s–1917 Bukharim Quarter Jerusalem households naming exact Central Asian origin cities.'},
            {'name': 'Central State Archive of Uzbekistan (Tashkent) & Regional ZAGS + Pamyat Naroda', 'status': 'DOCUMENTED', 'holds': 'Tsarist Turkestan Governor-General *tuzemnye evrei* lists, WWII Red Army records (search without Ashkenazi assumptions!) & post-1920 ZAGS.'},
            {'name': 'Internet Archive (ia-sephardic-mizrahi)', 'status': 'VERIFIED', 'holds': 'Tsarist Turkestan travelogues, Russian Imperial ethnographies & Central Asian directories.'},
        ],
        'escalation_order': [
            '1. Run expand-sephardic-names --tradition bukharan to generate Cyrillic, Latin, and un-Russified patronymic stems.',
            '2. Check AskBobo / Bukharan community registries & Queens/Israel cemetery inscriptions (Gravez.me / BillionGraves).',
            '3. Cross-check Jerusalem Bukharim Quarter records (Montefiore / Ottoman Nüfus / NLI Ketubot in browser) and WWII Pamyat Naroda under Cyrillic spellings.',
        ],
    },
    'georgian-gurji': {
        'title': 'Georgian Jews (Gurji / Qartveli Ebraelebi) — Tbilisi (Tiflis), Kutaisi, Kulashi, Oni, Akhaltsikhe, Gori & Surami',
        'languages_and_scripts': ['Georgian (Mkhedruli script!)', 'Russian / Cyrillic (Tsarist & Soviet)', 'Hebrew'],
        'naming_tradition': 'Georgian `-shvili` ("child of") or toponymic suffixes (Mirilashvili, Janashvili, Krikheli, Sepiashvili, Batiashvili, Elashvili, Kakiashvili, Tsitsuashvili, Gagashvili).',
        'critical_traps_and_events': [
            'TRIPLE-SCRIPT TRAP: Georgian names appear in Georgian Mkhedruli (`ჯანაშვილი`), Cyrillic (`Джанашвили` — note `ДЖ` for Georgian `ჯ`!), and English/Hebrew (`Janashvili` / `Dzhanashvili`).',
            'PRE-1917 GURJI COLONY IN JERUSALEM & 1969 LETTER OF 18 FAMILIES: Georgian Jews settled in Ottoman Jerusalem (1860s–1914) AND spearheaded the 1969–1970s Soviet Aliyah movement (especially from Kutaisi/Kulashi/Tbilisi -> Ashdod, Lod, Beer Sheva, Holon)!',
            'TBILISI ASHKENAZI vs GEORGIAN JEWS: Tiflis had separate Ashkenazi (oil/railway/military) and Georgian (*Gurji*) synagogues & metrical books.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py expand-sephardic-names --surname "Janashvili" --tradition georgian --output /tmp/name_janashvili.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Oni Synagogue" --region central-asia-caucasus --output /tmp/wd_oni.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "Kavkazskiy kalendar" --scope bukharan-georgian --output /tmp/ia_georgia.json',
        ],
        'archives': [
            {'name': 'National Archives of Georgia (Tbilisi — archive.gov.ge)', 'status': 'DOCUMENTED', 'holds': 'Tiflis, Kutaisi, Kulashi, Oni & Akhaltsikhe synagogue metrical books (1870s–1920s, Julian Old Style until 1918!) and Tsarist family lists.'},
            {'name': 'David Baazov Museum of History of Jews of Georgia (Tbilisi)', 'status': 'DOCUMENTED', 'holds': 'Georgian Jewish communal archives, Kulashi/Oni historical records & photographs.'},
            {'name': 'Internet Archive — Kavkazskiy Kalendar (1845–1917)', 'status': 'VERIFIED', 'holds': 'Annual Tsarist Caucasus directories covering Tiflis, Kutaisi & Gori merchants and officials.'},
            {'name': 'Pamyat Naroda & OpenList (search Cyrillic -швили without nationality filter!) + Gravez.me / ISA', 'status': 'DOCUMENTED', 'holds': 'WWII Red Army service, 1970s Aliyah manifests & Israeli headstones engraving Georgian town origins.'},
        ],
        'escalation_order': [
            '1. Run expand-sephardic-names --tradition georgian to generate Georgian, Cyrillic (`Джа-`), and Latin variants.',
            '2. Identify the exact ancestral shtetl/town (Kulashi, Kutaisi, Oni, Akhaltsikhe, Surami, Gori, or Tbilisi).',
            '3. Request Tsarist metrical books from the National Archives of Georgia (convert pre-1918 Julian dates) and check Kavkazskiy Kalendar + Pamyat Naroda.',
        ],
    },
    'ethiopian-beta-israel': {
        'title': 'Ethiopian Jews (Beta Israel) — Gondar, Semien, Tigray, Wogera, Ambover -> Sudan Camps (1984) & Addis Ababa (1991)',
        'languages_and_scripts': ['Amharic / Tigrinya (Ge\'ez script)', 'Hebrew (post-Aliyah)'],
        'naming_tradition': '7-GENERATION ORAL `ABBA` PATRONYMIC CHAINS: No Western fixed hereditary surnames existed in Ethiopia! A person\'s legal identity was `[Given Name] + [Father] + [Grandfather] + ...` up to 7 generations. During Israeli absorption, fathers\' or grandfathers\' given names were converted into Israeli surnames — splitting siblings/cousins across different surnames!',
        'critical_traps_and_events': [
            'DO NOT SEARCH SURNAMES ALONE: Ask living elders immediately for the 4-to-7 generation `Abba` patronymic line AND the exact Ethiopian province/village (*Gondar*, *Wogera*, *Semien*, *Ambover*, *Teda*, *Shire/Tigray*)!',
            '1984–1985 OPERATION MOSES & 1991 OPERATION SOLOMON: Walking journeys to Gedaref/Um Rakuba refugee camps in Sudan (1984) and the May 1991 Addis Ababa airlift (~14,325 people in 36 hours) created absorption files in CZA, JDC, Jewish Agency, and Israel\'s Ministry of Aliyah!',
            'ETHIOPIAN CALENDARS: Ethiopian civil dates use the 13-month Ge\'ez calendar (7–8 years behind Gregorian!).',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Beta Israel" --region ethiopia --output /tmp/wd_ethiopia.json',
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "beta israel" --scope beta-israel --output /tmp/ia_beta_israel.json',
            'uv run scripts/sephardic_mizrahi_cli.py expand-sephardic-names --surname "Abebe" --tradition ethiopian-beta-israel --output /tmp/name_ethiopia.json',
        ],
        'archives': [
            {'name': 'Central Zionist Archives (CZA) & Israel State Archives (archives.gov.il)', 'status': 'DOCUMENTED', 'holds': 'Operation Moses (1984–85), Operation Joshua & Operation Solomon (1991) Aliyah registration & absorption lists.'},
            {'name': 'JDC Archives (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': '1980s–90s Gondar/Addis Ababa relief, medical & emigration files (browse interactively).'},
            {'name': 'Magen David Adom International Tracing Service (mdais.org/en/redcross/tracing-services) & ICRC', 'status': 'VERIFIED', 'holds': 'Mediated family reunification for branches separated during the Sudan trek or Ethiopian civil conflicts.'},
            {'name': 'Bahay / Ethiopian Jewry Heritage Center (Jerusalem) & Oral Kessim Genealogies', 'status': 'DOCUMENTED', 'holds': 'Preserved village/clan oral Abba lineages recorded from Kessim (spiritual leaders) and elders.'},
        ],
        'escalation_order': [
            '1. Record the 7-generation oral `Abba` patronymic chain + exact Gondar/Tigray village from family elders.',
            '2. Trace 1984/1991 transit via CZA, Jewish Agency absorption files & JDC Archives (browser).',
            '3. Use Magen David Adom / ICRC mediated tracing for separated relatives (never cold-contact).',
        ],
    },
    'indian-bene-israel-cochin': {
        'title': 'Indian Jews — Bene Israel (Konkan/Mumbai/Pune), Cochin/Malabar/Paradesi (Kerala) & Baghdadi (Mumbai/Kolkata)',
        'languages_and_scripts': ['Marathi', 'Malayalam', 'English (British India IOR)', 'Hebrew', 'Judeo-Arabic (Baghdadi)'],
        'naming_tradition': 'THREE DISTINCT COMMUNITIES: (1) Bene Israel use Konkan `-kar` village surnames (Penkar, Kehimkar, Awaskar, Talkar) + Hebrew/Marathi given names; (2) Cochin/Paradesi (White & Malabari) use Kerala Hebrew/Portuguese/Malayalam names (Hallegua, Koder, Roby, Cohen, Rahabi); (3) Baghdadi (Sassoon, Kadoorie, Ezra, Musleah).',
        'critical_traps_and_events': [
            'SEPARATE THE THREE INDIAN JEWISH STREAMS: A Bene Israel ancestor in Konkan/Bombay, a Cochin/Paradesi ancestor in Mattancherry/Ernakulam, and a Baghdadi ancestor in Calcutta/Bombay left records in completely different synagogues and archives!',
            'BRITISH INDIA ECCLESIASTICAL & MILITARY BRIDGE: Bene Israel soldiers served extensively in the British Bombay Native Infantry (18th–20th c.) -> check **FIBIS** & British Library India Office Records (`IOR/L/MIL` & `IOR/N`)!',
            'POST-1948 ALIYAH TO ISRAEL: ~70,000 Indian Jews (mostly Bene Israel & Cochin) immigrated to Israel (Ashdod, Dimona, Ramla, Lod, Beer Sheva, Moshav Nevatim for Cochin!) -> check CZA & ISA.',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "Bene Israel" --scope baghdadi-india-shanghai --output /tmp/ia_bene_israel.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Paradesi Synagogue" --region india --output /tmp/wd_cochin.json',
            'uv run scripts/sephardic_mizrahi_cli.py expand-sephardic-names --surname "Penkar" --tradition all --output /tmp/name_penkar.json',
        ],
        'archives': [
            {'name': 'FIBIS (search.fibis.org — pair with `indian-south-asian-genealogy` live CLI!)', 'status': 'VERIFIED', 'holds': '2M+ British India Office military, civil, cemetery & directory records covering Baghdadi & Bene Israel families.'},
            {'name': 'Internet Archive (ia-sephardic-mizrahi)', 'status': 'VERIFIED', 'holds': 'Haeem Samuel Kehimkar\'s *History of the Bene Israel of India* (1937), Cochin chronicles, Bombay/Calcutta directories.'},
            {'name': 'NLI Ketubot (nli.org.il)', 'status': 'HTTP_403_BROWSER_ONLY', 'holds': 'Cochin, Bombay & Calcutta ketubot (browser-only).'},
            {'name': 'Mumbai (Shaare Ratson / Gate of Mercy), Kolkata (Maghen David) & Cochin Synagogue Registers + CZA/ISA', 'status': 'DOCUMENTED', 'holds': 'Circumcision (mohel) books, synagogue registers & post-1948 Israel Aliyah rolls (incl. Moshav Nevatim Cochin archive).'},
        ],
        'escalation_order': [
            '1. Identify stream FIRST: Bene Israel (`-kar` Konkan), Cochin/Paradesi (Kerala), or Baghdadi (Bombay/Kolkata).',
            '2. Run `indian-south-asian-genealogy` FIBIS CLI + `ia-sephardic-mizrahi`.',
            '3. Check NLI Ketubot in browser and Israel Aliyah/Moshav Nevatim records.',
        ],
    },
    'western-sephardi': {
        'title': 'Western Sephardim (Portuguese Nation / Ex-Conversos) — Amsterdam (PIG), London (Bevis Marks), Hamburg/Altona, Livorno, Bordeaux/Bayonne, Suriname (Jodensavanne), Curaçao, Jamaica & Early Americas',
        'languages_and_scripts': ['Portuguese', 'Spanish', 'Dutch', 'Italian (Livorno)', 'English (London/Caribbean/US)', 'French (Bordeaux/Bayonne)', 'Hebrew'],
        'naming_tradition': 'Double identities during Converso escape (Christian Iberian baptismal name vs Synagogue Hebrew alias, e.g. *Diego* ↔ *Abraham*, *Gabriel* ↔ *Moses*); hereditary Portuguese surnames (`Da Costa`, `Cardozo`, `Lopes`, `Pereira`, `Nunes`, `Mendes`, `Fonseca`) + Sephardi living-grandparent naming!',
        'critical_traps_and_events': [
            'ANTI-MYTH FIREWALL: Never assume an Iberian surname (`Silva`, `Pereira`, `Rodrigues`) equals Jewish lineage without synagogue, circumcision, marriage (*ketubah*/*Dota*), or Inquisition proof!',
            'BEVIS MARKS (LONDON) & AMSTERDAM PIG GOLDEN RUNS: Amsterdam\'s Portuguese Jewish Community (*Portugees-Israëlietische Gemeente* — *PIG*, `DTB` / `Stadsarchief`) starts ~1600s and is searchable via **OpenArchieven.nl** (`jewish-holocaust-and-diaspora-genealogy` CLI!); London\'s **Bevis Marks Synagogue** registers start ~1660s (published by the Jewish Historical Society of England)!',
            'CARIBBEAN CORRIDOR (Suriname *Jodensavanne*, Curaçao *Mikvé Israel-Emanuel*, Barbados, Jamaica, Nevis, Newport RI, New York *Shearith Israel*): Early Sephardi families rotated constantly between Amsterdam, London, Suriname, Curaçao, and New York!',
        ],
        'verified_live_cli_commands': [
            'uv run scripts/sephardic_mizrahi_cli.py ia-sephardic-mizrahi --query "bevis marks" --scope western-sephardi --output /tmp/ia_bevis.json',
            'uv run scripts/sephardic_mizrahi_cli.py cdec-mediterranean --community-hint livorno --limit 15 --output /tmp/cdec_livorno.json',
            'uv run scripts/sephardic_mizrahi_cli.py wikidata-communities --query "Portuguese Synagogue Amsterdam" --region western-sephardi --output /tmp/wd_pig.json',
        ],
        'archives': [
            {'name': 'OpenArchieven.nl & Stadsarchief Amsterdam (pair with `jewish-holocaust-and-diaspora-genealogy` `openarch-nl` CLI!)', 'status': 'VERIFIED', 'holds': 'Amsterdam PIG Sephardi marriage banns (*Ondertrouw*), circumcisions, burials (Ouderkerk aan de Amstel) & Suriname/Curaçao colonial records.'},
            {'name': 'Internet Archive — Bevis Marks Records & Western Sephardi Directories', 'status': 'VERIFIED', 'holds': 'Digitized volumes of *Bevis Marks Records* (London births, marriages, circumcisions), *Publications of the American Jewish Historical Society*, and Curaçao/Suriname histories.'},
            {'name': 'CDEC Digital Library (digital-library.cdec.it) & Livorno Comunità Ebraica', 'status': 'VERIFIED', 'holds': 'Livorno (*Leggi Livornine*) Sephardi families across Italy, Tunis & Tripoli.'},
            {'name': 'PARES (pares.mcu.es) & Arquivo Nacional da Torre do Tombo (digitarq.arquivos.pt)', 'status': 'DOCUMENTED', 'holds': 'Spanish & Portuguese Inquisition *processos* (naming 3–4 generations of Converso relatives!) — pair with `iberian-spanish-portuguese-genealogy`.'},
            {'name': 'Bordeaux & Bayonne (Saint-Esprit) Archives Départementales & Shearith Israel (NY)', 'status': 'DOCUMENTED', 'holds': 'French Portuguese-Nation *Nouveaux Chrétiens* & early American Sephardi registers.'},
        ],
        'escalation_order': [
            '1. Run ia-sephardic-mizrahi (--scope western-sephardi) for Bevis Marks, Curaçao, Suriname & early US volumes.',
            '2. Use `openarch-nl` in `jewish-holocaust-and-diaspora-genealogy` for Amsterdam PIG, Ouderkerk, and Suriname/Curaçao records.',
            '3. Bridge Converso Iberian roots via Torre do Tombo / PARES Inquisition dossiers and NEVER rely on commercial surname lists.',
        ],
    },
}


def cmd_route_heritage(args: argparse.Namespace) -> dict[str, Any]:
    comm = args.community
    out = dict(HERITAGE_ROUTES[comm])
    out['community'] = comm
    return out


# =============================================================================
# CLI Entrypoint
# =============================================================================

def main() -> None:
    p = argparse.ArgumentParser(
        description='Sephardic, Maghrebi, Mizrahi, Bukharan, Georgian, Ethiopian & Indian Jewish Genealogy CLI',
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('aiu-search', help='Live search of Paris Alliance Israélite Universelle Digital Library')
    p1.add_argument('--query', default='', help='Search query (French orthography recommended, or surname)')
    p1.add_argument('--city', default='', help='Optional city filter/mapper (e.g. tangier, cairo, baghdad, salonika)')
    p1.add_argument('--limit', type=int, default=15)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('cdec-mediterranean', help='Live search of Italy CDEC Digital Library (Libya, Rhodes, Livorno)')
    p2.add_argument('--query', default='', help='Person, surname, or place query')
    p2.add_argument('--community-hint', default='all', choices=['all', 'libya', 'rhodes', 'livorno'], dest='community_hint')
    p2.add_argument('--limit', type=int, default=15)
    p2.add_argument('--fetch-details', type=int, default=3, dest='fetch_details')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('ia-sephardic-mizrahi', help='Live Internet Archive search for Sephardic/Mizrahi primary works')
    p3.add_argument('--query', required=True)
    p3.add_argument(
        '--scope',
        default='all',
        choices=list(IA_SCOPE_CLAUSES.keys()),
    )
    p3.add_argument('--mediatype', default='texts', choices=['texts', 'all'])
    p3.add_argument('--limit', type=int, default=15)
    p3.add_argument('--output', required=True)

    p4 = sub.add_parser('wikidata-communities', help='Live Wikidata MediaWiki API search for Jewish quarters & towns')
    p4.add_argument('--query', required=True)
    p4.add_argument('--region', default='any', choices=['any'] + list(REGION_QIDS.keys()))
    p4.add_argument('--kind', default='all', choices=['all', 'place', 'person'])
    p4.add_argument('--language', default='en')
    p4.add_argument('--limit', type=int, default=10)
    p4.add_argument('--output', required=True)

    p5 = sub.add_parser('expand-sephardic-names', help='Cross-script surname drift, naming rules & anti-myth firewall')
    p5.add_argument('--surname', required=True)
    p5.add_argument(
        '--tradition',
        default='all',
        choices=[
            'maghrebi', 'ottoman-ladino', 'iraqi-syrian', 'yemenite',
            'bukharan', 'georgian', 'ethiopian-beta-israel', 'western-sephardi', 'all',
        ],
    )
    p5.add_argument('--output', required=True)

    p6 = sub.add_parser('route-heritage', help='Tailored archive playbook for 14 non-Ashkenazi Jewish communities')
    p6.add_argument('--community', required=True, choices=list(HERITAGE_ROUTES.keys()))
    p6.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {
        'aiu-search': cmd_aiu_search,
        'cdec-mediterranean': cmd_cdec_mediterranean,
        'ia-sephardic-mizrahi': cmd_ia_sephardic_mizrahi,
        'wikidata-communities': cmd_wikidata_communities,
        'expand-sephardic-names': cmd_expand_sephardic_names,
        'route-heritage': cmd_route_heritage,
    }
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
