#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Iberian (Spanish & Portuguese) & Atlantic Island Genealogy.

Subcommands:
  pt-geo                      Resolve Portuguese freguesias, municipios & distritos/ilhas (json.geoapi.pt)
  wikidata-iberia             Resolve Iberian parishes/municipios/places & historical persons (Wikidata API)
  europeana-iberia            Search Spanish & Portuguese digitized archival collections (Europeana API v2)
  arquivo-pt                  Search Portuguese web archive for parish/genealogy heritage (Arquivo.pt API)
  ia-iberian                  Search Internet Archive Iberian genealogies, nobiliarios & histories
  decode-iberian-manuscript   Deterministic 70+ term Spanish/Portuguese/Basque/Catalan/Galician paleography decoder
  route-iberia                Deterministic archive & emigration-bridge router (Spain, Portugal, Azores, Madeira)

Uses cross-process fcntl 1 req/s rate limiting (/tmp/iberian_ratelimit.lock) on all HTTP calls,
never bypasses CAPTCHAs/paywalls/logins, and writes structured UTF-8 JSON to --output.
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

LOCK_FILE = '/tmp/iberian_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'Mozilla/5.0 (compatible; GenealogyIberianCLI/1.0; '
    '+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

PT_GEOAPI_BASE = 'https://json.geoapi.pt'
WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
ARQUIVO_PT_SEARCH_URL = 'https://arquivo.pt/textsearch'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_token(text: str) -> str:
    s = strip_accents(text.strip().lower())
    s = re.sub(r'\s+', ' ', s)
    return s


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
# Portuguese District / Island -> Archive Portal Routing Map
# =============================================================================
PT_DISTRICT_ARCHIVES = {
    '01': ('Aveiro', 'Arquivo Distrital de Aveiro (ADAVR — Digitarq)', 'https://digitarq.adavr.arquivos.pt'),
    '02': ('Beja', 'Arquivo Distrital de Beja (ADBJA — Digitarq)', 'https://digitarq.adbja.arquivos.pt'),
    '03': ('Braga', 'Arquivo Distrital de Braga (ADB — Univ. do Minho)', 'https://pesquisa.adb.uminho.pt'),
    '04': ('Bragança', 'Arquivo Distrital de Bragança (ADBG — Digitarq)', 'https://digitarq.adbgc.arquivos.pt'),
    '05': ('Castelo Branco', 'Arquivo Distrital de Castelo Branco (ADCTB — Digitarq)', 'https://digitarq.adctb.arquivos.pt'),
    '06': ('Coimbra', 'Arquivo da Universidade de Coimbra (AUC)', 'https://pesquisa.auc.uc.pt'),
    '07': ('Évora', 'Arquivo Distrital de Évora (ADEVR — Digitarq)', 'https://digitarq.adevr.arquivos.pt'),
    '08': ('Faro', 'Arquivo Distrital de Faro (ADFAR — Digitarq)', 'https://digitarq.adfar.arquivos.pt'),
    '09': ('Guarda', 'Arquivo Distrital da Guarda (ADGRD — Digitarq)', 'https://digitarq.adgrd.arquivos.pt'),
    '10': ('Leiria', 'Arquivo Distrital de Leiria (ADLRA — Digitarq)', 'https://digitarq.adlra.arquivos.pt'),
    '11': ('Lisboa', 'Arquivo Nacional da Torre do Tombo (ANTT — Digitarq)', 'https://digitarq.arquivos.pt'),
    '12': ('Portalegre', 'Arquivo Distrital de Portalegre (ADPTG — Digitarq)', 'https://digitarq.adptg.arquivos.pt'),
    '13': ('Porto', 'Arquivo Distrital do Porto (ADPRT — Digitarq)', 'https://pesquisa.adporto.arquivos.pt'),
    '14': ('Santarém', 'Arquivo Distrital de Santarém (ADSTR — Digitarq)', 'https://digitarq.adstr.arquivos.pt'),
    '15': ('Setúbal', 'Arquivo Distrital de Setúbal (ADSTB — Digitarq)', 'https://digitarq.adstb.arquivos.pt'),
    '16': ('Viana do Castelo', 'Arquivo Distrital de Viana do Castelo (ADVCT — Digitarq)', 'https://digitarq.advct.arquivos.pt'),
    '17': ('Vila Real', 'Arquivo Distrital de Vila Real (ADVRL — Digitarq)', 'https://digitarq.advrl.arquivos.pt'),
    '18': ('Viseu', 'Arquivo Distrital de Viseu (ADVIS — Digitarq)', 'https://digitarq.advis.arquivos.pt'),
    '31': ('Ilha da Madeira', 'Arquivo e Biblioteca da Madeira (ABM — free indexed portal)', 'https://arquivo-abm.madeira.gov.pt'),
    '32': ('Ilha de Porto Santo', 'Arquivo e Biblioteca da Madeira (ABM — free indexed portal)', 'https://arquivo-abm.madeira.gov.pt'),
    '41': ('Ilha de Santa Maria (Açores)', 'CCA — Centro de Conhecimento dos Açores (Ponta Delgada)', 'https://culturacores.azores.gov.pt/ig'),
    '42': ('Ilha de São Miguel (Açores)', 'CCA — Centro de Conhecimento dos Açores (Ponta Delgada)', 'https://culturacores.azores.gov.pt/ig'),
    '43': ('Ilha Terceira (Açores)', 'CCA — Centro de Conhecimento dos Açores (Angra do Heroísmo)', 'https://culturacores.azores.gov.pt/ig'),
    '44': ('Ilha da Graciosa (Açores)', 'CCA — Centro de Conhecimento dos Açores (Angra do Heroísmo)', 'https://culturacores.azores.gov.pt/ig'),
    '45': ('Ilha de São Jorge (Açores)', 'CCA — Centro de Conhecimento dos Açores (Angra do Heroísmo)', 'https://culturacores.azores.gov.pt/ig'),
    '46': ('Ilha do Pico (Açores)', 'CCA — Centro de Conhecimento dos Açores (Horta)', 'https://culturacores.azores.gov.pt/ig'),
    '47': ('Ilha do Faial (Açores)', 'CCA — Centro de Conhecimento dos Açores (Horta)', 'https://culturacores.azores.gov.pt/ig'),
    '48': ('Ilha das Flores (Açores)', 'CCA — Centro de Conhecimento dos Açores (Horta)', 'https://culturacores.azores.gov.pt/ig'),
    '49': ('Ilha do Corvo (Açores)', 'CCA — Centro de Conhecimento dos Açores (Horta)', 'https://culturacores.azores.gov.pt/ig'),
}


def _pt_archive_hint(codigoine: str | None) -> dict:
    code = (codigoine or '').strip()
    prefix = code[:2]
    info = PT_DISTRICT_ARCHIVES.get(prefix)
    if not info:
        return {
            'region': 'Portugal (Unknown District/Island Code)',
            'primary_archive': 'Tombo.pt Parish Finder + Digitarq (Torre do Tombo)',
            'portal_url': 'https://tombo.pt',
            'notes': 'Registo Civil started 1911; search parish books (baptismos, casamentos, óbitos), Passaportes & Róis de Confessados.',
        }
    dist_name, archive_name, archive_url = info
    if prefix in ('31', '32'):
        bridge = 'Madeira ABM (DOCUMENTED): free indexed baptisms/marriages/deaths, Passaportes & Róis de Confessados; key bridge to Hawaii, Guyana, Trinidad, Brazil & South Africa.'
    elif prefix.startswith('4'):
        bridge = 'Azores CCA (DOCUMENTED): free digitized parish registers, Passaportes & Róis de Confessados; key bridge to New England, California, Hawaii & Southern Brazil.'
    else:
        bridge = 'Continental Portugal (DOCUMENTED): pair Tombo.pt (parish finder) with the Arquivo Distrital Digitarq portal for Baptismos/Casamentos/Óbitos (pre-1911), Passaportes (1835–1960s) & Róis de Confessados.'
    return {
        'district_or_island_code': prefix,
        'district_or_island_name': dist_name,
        'primary_archive': archive_name,
        'primary_archive_url': archive_url,
        'tombo_pt_finder': 'https://tombo.pt',
        'civil_registration_note': 'Mandatory Portuguese Registo Civil began in 1911 (Conservatória do Registo Civil). Pre-1911 records are Catholic parish registers (usually >100 years old online).',
        'guidance': bridge,
    }


# =============================================================================
# Subcommand 1: Live Portuguese GeoAPI (json.geoapi.pt)
# =============================================================================
def cmd_pt_geo(args: argparse.Namespace) -> dict:
    if args.freguesia:
        encoded = urllib_parse.quote(args.freguesia.strip())
        url = f'{PT_GEOAPI_BASE}/freguesia/{encoded}'
        raw = rate_limited_get_json(url)
        items = raw if isinstance(raw, list) else [raw]
        cleaned = []
        for item in items[: args.limit]:
            if not isinstance(item, dict):
                continue
            code = str(item.get('codigoine') or item.get('dtmnfr') or '')
            centros = item.get('centros') or {}
            cleaned.append({
                'freguesia': item.get('nome') or item.get('freguesia'),
                'concelho_municipio': item.get('municipio') or item.get('Concelho'),
                'distrito_ilha': item.get('distrito_ilha') or item.get('Distrito'),
                'codigoine': code or None,
                'dtmnfr': item.get('dtmnfr'),
                'centroid_lon_lat': centros.get('centroide') or centros.get('centro'),
                'codigopostal': item.get('codigopostal'),
                'censos2021': item.get('censos2021'),
                'censos2011': item.get('censos2011'),
                'archive_routing': _pt_archive_hint(code),
            })
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Portuguese GeoAPI (json.geoapi.pt)',
            'query_mode': 'freguesia',
            'query': args.freguesia,
            'query_url': url,
            'returned': len(cleaned),
            'total_matches': len(items),
            'results': cleaned,
            'administrative_trap': '2013 Portugal parish reform (Reorganização Administrativa das Freguesias) merged many freguesias into "União das Freguesias de...". Pre-1911 parish books remain filed under each historic parish name on Tombo.pt / Digitarq!',
        }

    if args.municipio:
        encoded = urllib_parse.quote(args.municipio.strip())
        url_m = f'{PT_GEOAPI_BASE}/municipio/{encoded}'
        m_data = rate_limited_get_json(url_m)
        if not isinstance(m_data, dict):
            raise RuntimeError(f'Unexpected response type from {url_m}')
        url_f = f'{PT_GEOAPI_BASE}/municipio/{encoded}/freguesias'
        f_data = rate_limited_get_json(url_f)
        freguesias = f_data.get('freguesias', []) if isinstance(f_data, dict) else []
        code = str(m_data.get('codigoine') or m_data.get('dtmn') or '')
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Portuguese GeoAPI (json.geoapi.pt)',
            'query_mode': 'municipio',
            'query': args.municipio,
            'query_urls': [url_m, url_f],
            'municipio': m_data.get('nome'),
            'distrito_ilha': m_data.get('distrito_ilha') or m_data.get('distrito'),
            'codigoine': code or None,
            'dtmn': m_data.get('dtmn'),
            'codigopostal': m_data.get('codigopostal'),
            'censos2021': m_data.get('censos2021'),
            'censos2011': m_data.get('censos2011'),
            'freguesia_count': len(freguesias),
            'freguesias': freguesias,
            'archive_routing': _pt_archive_hint(code),
            'administrative_trap': 'Check historic pre-2013 parish boundaries on Tombo.pt if a merged "União das Freguesias" appears.',
        }

    if args.distrito:
        encoded = urllib_parse.quote(args.distrito.strip())
        url_d = f'{PT_GEOAPI_BASE}/distrito/{encoded}'
        d_data = rate_limited_get_json(url_d)
        if not isinstance(d_data, dict):
            raise RuntimeError(f'Unexpected response type from {url_d}')
        municipios = d_data.get('municipios', [])
        first_code = str(municipios[0].get('codigoine') or '') if municipios else ''
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Portuguese GeoAPI (json.geoapi.pt)',
            'query_mode': 'distrito_or_island',
            'query': args.distrito,
            'query_url': url_d,
            'distrito_ilha': d_data.get('distrito'),
            'municipio_count': len(municipios),
            'municipios': municipios,
            'archive_routing': _pt_archive_hint(first_code),
        }

    raise ValueError('Provide one of --freguesia, --municipio, or --distrito.')


# =============================================================================
# Subcommand 2: Live Wikidata Action API (Iberian Places & Historical Persons)
# =============================================================================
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
            return {'latitude': val.get('latitude'), 'longitude': val.get('longitude')}
    return None


def _pick_label(entity: dict, langs: tuple[str, ...]) -> str | None:
    labels = entity.get('labels', {})
    for lang in langs:
        if lang in labels:
            return labels[lang].get('value')
    if labels:
        first_key = next(iter(labels))
        return labels[first_key].get('value')
    return None


def _pick_desc(entity: dict, langs: tuple[str, ...]) -> str | None:
    descs = entity.get('descriptions', {})
    for lang in langs:
        if lang in descs:
            return descs[lang].get('value')
    if descs:
        first_key = next(iter(descs))
        return descs[first_key].get('value')
    return None


def cmd_wikidata_iberia(args: argparse.Namespace) -> dict:
    lang = args.language
    limit = max(1, min(15, args.limit))
    search_params = urllib_parse.urlencode({
        'action': 'wbsearchentities',
        'search': args.query.strip(),
        'language': lang,
        'uselang': lang,
        'format': 'json',
        'limit': min(20, max(limit * 2, 8)),
    })
    search_url = f'{WIKIDATA_API_URL}?{search_params}'
    search_data = rate_limited_get_json(search_url)
    hits = search_data.get('search', []) if isinstance(search_data, dict) else []
    qids = [h['id'] for h in hits if 'id' in h][:limit]

    if not qids:
        return {
            'status': 'VERIFIED_LIVE_HTTP_200',
            'api': 'Wikidata Action API (www.wikidata.org/w/api.php)',
            'query': args.query,
            'query_url': search_url,
            'returned': 0,
            'results': [],
        }

    ent_params = urllib_parse.urlencode({
        'action': 'wbgetentities',
        'ids': '|'.join(qids),
        'languages': f'{lang}|es|pt|gl|ca|eu|en',
        'props': 'labels|descriptions|claims|sitelinks',
        'format': 'json',
    })
    ent_url = f'{WIKIDATA_API_URL}?{ent_params}'
    ent_data = rate_limited_get_json(ent_url)
    entities = ent_data.get('entities', {}) if isinstance(ent_data, dict) else {}

    # Collect referenced QIDs for human-readable label hydration in one batched call
    ref_qids: set[str] = set()
    ref_props = ('P31', 'P131', 'P17', 'P485', 'P19', 'P20', 'P22', 'P25', 'P27')
    for qid in qids:
        claims = entities.get(qid, {}).get('claims', {})
        for prop in ref_props:
            ref_qids.update(_extract_claim_qids(claims, prop)[:5])

    ref_labels: dict[str, str] = {}
    ref_list = sorted(ref_qids)[:50]
    if ref_list:
        ref_params = urllib_parse.urlencode({
            'action': 'wbgetentities',
            'ids': '|'.join(ref_list),
            'languages': f'{lang}|es|pt|en',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        for r_qid, r_ent in (ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}).items():
            lbl = _pick_label(r_ent, (lang, 'es', 'pt', 'en'))
            if lbl:
                ref_labels[r_qid] = lbl

    def fmt_qids(qs: list[str]) -> list[dict]:
        return [{'qid': q, 'label': ref_labels.get(q)} for q in qs]

    lang_order = (lang, 'es', 'pt', 'gl', 'ca', 'eu', 'en')
    country_filter = args.country
    kind_filter = args.kind

    spain_qids = {'Q29', 'Q217196', 'Q179293', 'Q764396', 'Q193714', 'Q1246519', 'Q497518', 'Q172579'}
    portugal_qids = {'Q45', 'Q45670', 'Q2298910', 'Q184775', 'Q2085199', 'Q629032'}

    results = []
    for qid in qids:
        ent = entities.get(qid, {})
        claims = ent.get('claims', {})
        p31 = _extract_claim_qids(claims, 'P31')
        p17 = _extract_claim_qids(claims, 'P17')
        p27 = _extract_claim_qids(claims, 'P27')
        is_human = 'Q5' in p31

        if kind_filter == 'person' and not is_human:
            continue
        if kind_filter == 'place' and is_human:
            continue
        country_set = set(p17) | set(p27)
        if country_filter == 'spain' and not (country_set & spain_qids):
            continue
        if country_filter == 'portugal' and not (country_set & portugal_qids):
            continue

        item_out = {
            'qid': qid,
            'wikidata_url': f'https://www.wikidata.org/wiki/{qid}',
            'label': _pick_label(ent, lang_order),
            'description': _pick_desc(ent, lang_order),
            'entity_kind': 'person' if is_human else 'place_or_concept',
            'instance_of': fmt_qids(p31[:5]),
            'country': fmt_qids(p17[:3]),
            'admin_territory_p131': fmt_qids(_extract_claim_qids(claims, 'P131')[:5]),
            'coordinates': _extract_coord(claims),
            'archives_at_p485': fmt_qids(_extract_claim_qids(claims, 'P485')[:5]),
            'ine_spain_code_p772': _extract_claim_strings(claims, 'P772')[:2],
            'ine_portugal_code_p4344': _extract_claim_strings(claims, 'P4344')[:2],
        }
        if is_human:
            item_out['person_claims'] = {
                'date_of_birth': _extract_claim_times(claims, 'P569')[:2],
                'place_of_birth': fmt_qids(_extract_claim_qids(claims, 'P19')[:3]),
                'date_of_death': _extract_claim_times(claims, 'P570')[:2],
                'place_of_death': fmt_qids(_extract_claim_qids(claims, 'P20')[:3]),
                'father': fmt_qids(_extract_claim_qids(claims, 'P22')[:2]),
                'mother': fmt_qids(_extract_claim_qids(claims, 'P25')[:2]),
                'citizenship': fmt_qids(p27[:3]),
                'dbe_rah_spain_id_p4459': _extract_claim_strings(claims, 'P4459')[:2],
                'pares_authority_id_p4813': _extract_claim_strings(claims, 'P4813')[:2],
            }
        results.append(item_out)

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Wikidata Action API (www.wikidata.org/w/api.php)',
        'note': 'Uses Wikidata Action API (wbsearchentities + wbgetentities) rather than WDQS SPARQL.',
        'filters': {'kind': kind_filter, 'country': country_filter, 'language': lang},
        'query': args.query,
        'query_urls': [search_url, ent_url],
        'returned': len(results),
        'results': results,
    }


# =============================================================================
# Subcommand 3: Live Europeana Spain & Portugal Search
# =============================================================================
def cmd_europeana_iberia(args: argparse.Namespace) -> dict:
    rows = max(1, min(50, args.rows))
    params: list[tuple[str, str]] = [
        ('wskey', 'api2demo'),
        ('query', args.query.strip()),
        ('rows', str(rows)),
        ('profile', 'standard'),
    ]
    if args.country == 'spain':
        params.append(('qf', 'COUNTRY:spain'))
    elif args.country == 'portugal':
        params.append(('qf', 'COUNTRY:portugal'))
    else:
        params.append(('qf', 'COUNTRY:spain OR COUNTRY:portugal'))

    if args.media_type != 'ALL':
        params.append(('qf', f'TYPE:{args.media_type}'))

    url = f'{EUROPEANA_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Europeana: {type(raw)}')

    items_out = []
    for it in raw.get('items', []):
        items_out.append({
            'id': it.get('id'),
            'title': it.get('title', [None])[0] if isinstance(it.get('title'), list) else it.get('title'),
            'country': it.get('country'),
            'data_provider': it.get('dataProvider'),
            'provider': it.get('provider'),
            'creator': it.get('dcCreator'),
            'year': it.get('year'),
            'type': it.get('type'),
            'language': it.get('dcLanguage') or it.get('language'),
            'description': (it.get('dcDescription') or [None])[0] if isinstance(it.get('dcDescription'), list) else it.get('dcDescription'),
            'europeana_url': it.get('guid'),
            'source_record_url': (it.get('edmIsShownAt') or [None])[0] if isinstance(it.get('edmIsShownAt'), list) else it.get('edmIsShownAt'),
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Europeana Search API v2 (wskey=api2demo)',
        'query': args.query,
        'country_filter': args.country,
        'media_type': args.media_type,
        'query_url': url,
        'total_results': raw.get('totalResults'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 4: Live Arquivo.pt Portuguese Web Archive
# =============================================================================
def cmd_arquivo_pt(args: argparse.Namespace) -> dict:
    limit = max(1, min(50, args.limit))
    params: dict[str, str] = {
        'q': args.query.strip(),
        'maxItems': str(limit),
    }
    if args.from_year:
        params['from'] = f'{args.from_year}0101000000'
    if args.to_year:
        params['to'] = f'{args.to_year}1231235959'
    if args.site_search:
        params['siteSearch'] = args.site_search.strip()

    url = f'{ARQUIVO_PT_SEARCH_URL}?{urllib_parse.urlencode(params)}'
    raw = rate_limited_get_json(url)
    if not isinstance(raw, dict):
        raise RuntimeError(f'Unexpected response from Arquivo.pt: {type(raw)}')

    items_out = []
    for it in raw.get('response_items', []):
        snippet = re.sub(r'<[^>]+>', '', it.get('snippet') or '')
        snippet = re.sub(r'\s+', ' ', snippet).strip()
        items_out.append({
            'title': it.get('title'),
            'timestamp': it.get('tstamp'),
            'original_url': it.get('originalURL'),
            'archive_url': it.get('linkToArchive'),
            'extracted_text_url': it.get('linkToExtractedText'),
            'mime_type': it.get('mimeType'),
            'collection': it.get('collection'),
            'snippet': snippet,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Arquivo.pt — Portuguese Web Archive (arquivo.pt/textsearch)',
        'query': args.query,
        'filters': {
            'from_year': args.from_year,
            'to_year': args.to_year,
            'site_search': args.site_search or None,
        },
        'query_url': url,
        'estimated_total_results': raw.get('estimated_nr_results'),
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 5: Live Internet Archive Iberian Books, Nobiliarios & Histories
# =============================================================================
def cmd_ia_iberian(args: argparse.Namespace) -> dict:
    rows = max(1, min(50, args.rows))
    page = max(1, args.page)
    user_q = args.query.strip()
    if args.country == 'spain':
        geo_clause = '(Spain OR España OR Castilla OR Aragón OR Galicia OR Andalucía OR Cataluña OR Vascongadas OR Canarias)'
    elif args.country == 'portugal':
        geo_clause = '(Portugal OR Lisboa OR Porto OR Coimbra OR Braga OR Açores OR Azores OR Madeira OR Alentejo OR Minho)'
    else:
        geo_clause = '(Spain OR España OR Portugal OR Galicia OR Cataluña OR Andalucía OR Azores OR Açores OR Madeira)'

    full_q = f'({user_q}) AND {geo_clause} AND mediatype:texts'
    params: list[tuple[str, str]] = [
        ('q', full_q),
        ('fl[]', 'identifier'),
        ('fl[]', 'title'),
        ('fl[]', 'creator'),
        ('fl[]', 'date'),
        ('fl[]', 'language'),
        ('fl[]', 'subject'),
        ('fl[]', 'mediatype'),
        ('rows', str(rows)),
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
            'date': d.get('date'),
            'language': d.get('language'),
            'subject': d.get('subject'),
            'archive_org_url': f'https://archive.org/details/{ident}' if ident else None,
        })

    return {
        'status': 'VERIFIED_LIVE_HTTP_200',
        'api': 'Internet Archive Advanced Search (archive.org/advancedsearch.php)',
        'query': args.query,
        'country_scope': args.country,
        'effective_query': full_q,
        'query_url': url,
        'num_found': resp.get('numFound'),
        'page': page,
        'returned': len(items_out),
        'items': items_out,
    }


# =============================================================================
# Subcommand 6: Deterministic Iberian Paleography & Abbreviation Decoder (70+ terms)
# =============================================================================
PALEOGRAPHY_GLOSSARY: list[dict] = [
    # --- Classic Given Name Abbreviations ---
    {
        'term': 'Xptobal / Xpobal / Xpoual / Christoval',
        'aliases': ['xptobal', 'xpobal', 'xpoual', 'xptoval', 'xptovao', 'xpovao'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation (Christogram ΧΡ-)',
        'expansion': 'Cristóbal (ES) / Cristóvão (PT)',
        'meaning': 'Christopher. Derived from the Greek Christogram Chi-Rho (ΧΡ -> Xp) + -tobal/-tovão.',
        'genealogy_warning': 'NEVER transcribe literally as "Xpobal" or assume a "Z/X" surname/name! Index under Cristóbal / Cristóvão.',
    },
    {
        'term': 'Xpto / Xpo',
        'aliases': ['xpto', 'xpo', 'xpiano', 'xptiano'],
        'language': 'Spanish / Portuguese / Latin',
        'category': 'Religious Abbreviation (Christogram ΧΡ-)',
        'expansion': 'Cristo / Cristiano / Cristão',
        'meaning': 'Christ / Christian (used in invocation formulas like "en el nombre de Xpto").',
        'genealogy_warning': 'Standard scribal Chi-Rho ligature, not an initial.',
    },
    {
        'term': 'Mª / M.a / Ma',
        'aliases': ['mª', 'm.a', 'ma.', 'mria'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'María (ES) / Maria (PT)',
        'meaning': 'Maria (extremely common first component of compound female names like Mª Antonia, Mª Josefa, Mª da Conceição).',
        'genealogy_warning': 'In Iberian Catholic parishes, multiple sisters often shared "María" as first name and went by their second name (e.g. Mª Dolores vs Mª Carmen)!',
    },
    {
        'term': 'Jph / Jph. / Jh / J.h',
        'aliases': ['jph', 'jph.', 'jh', 'j.h', 'joseph', 'jos.'],
        'language': 'Spanish / Portuguese / Catalan',
        'category': 'Given Name Abbreviation',
        'expansion': 'José / Joseph (ES) / José (PT) / Josep (CA)',
        'meaning': 'Joseph. Pre-1850 scribes routinely wrote "Jph" or "Joseph".',
        'genealogy_warning': 'Do not confuse Jph (José) with Jº (which in Portuguese is usually João, or in some Spanish hands Jacinto/Jerónimo).',
    },
    {
        'term': 'Jº / Jo. / J.o / Joam',
        'aliases': ['jº', 'j.o', 'jo.', 'joam', 'joaõ'],
        'language': 'Portuguese (and archaic Spanish)',
        'category': 'Given Name Abbreviation',
        'expansion': 'João (PT) / Juan or Jacinto (ES, context-dependent)',
        'meaning': 'John (PT: João, historically spelled Joam / Joaõ).',
        'genealogy_warning': 'In Portuguese registers, "Jº" with a tilde or superscript "o" is almost always João; verify gender & context.',
    },
    {
        'term': 'Antº / Ant.o / Anto',
        'aliases': ['antº', 'ant.o', 'anto', 'ant.a', 'antª'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Antonio / António (Antª = Antonia / Antónia)',
        'meaning': 'Anthony / Antonia.',
        'genealogy_warning': 'Check superscript vowel (-º masculine vs -ª feminine).',
    },
    {
        'term': 'Fran.co / Fr.co / Fco / Franco',
        'aliases': ['fran.co', 'fr.co', 'fco', 'f.co', 'fran.ca', 'fca', 'f.ca'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Francisco / Francisca',
        'meaning': 'Francis / Frances. Wait for "Franco" — as a standalone surname it exists, but "Fran.co" with superscript/period is Francisco!',
        'genealogy_warning': 'Avoid mistaking abbreviated "Fran.co" for the surname Franco!',
    },
    {
        'term': 'B.me / Bmē / Barth.me',
        'aliases': ['b.me', 'bme', 'bmē', 'barth.me', 'bart.me'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Bartolomé (ES) / Bartolomeu (PT)',
        'meaning': 'Bartholomew.',
        'genealogy_warning': None,
    },
    {
        'term': 'Mig.l / Mgl',
        'aliases': ['mig.l', 'mgl', 'migl'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Miguel',
        'meaning': 'Michael.',
        'genealogy_warning': None,
    },
    {
        'term': 'Man.l / M.el / Mel',
        'aliases': ['man.l', 'm.el', 'mel', 'manoel'],
        'language': 'Portuguese / Spanish',
        'category': 'Given Name Abbreviation',
        'expansion': 'Manuel / Manoel',
        'meaning': 'Emmanuel / Manuel (historically spelled Manoel in Portuguese prior to 1911/1945 reforms).',
        'genealogy_warning': None,
    },
    {
        'term': 'G.mo / Gmo / Geron.o / Jeron.o',
        'aliases': ['g.mo', 'gmo', 'geron.o', 'jeron.o'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Jerónimo / Gerónimo (ES) / Jerónimo (PT)',
        'meaning': 'Jerome.',
        'genealogy_warning': None,
    },
    {
        'term': 'Seb.n / Sebast.n / Seb.am',
        'aliases': ['seb.n', 'sebast.n', 'seb.am', 'sebastiam'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Sebastián (ES) / Sebastião (PT)',
        'meaning': 'Sebastian.',
        'genealogy_warning': None,
    },
    {
        'term': 'D.go / Dgo / Diº',
        'aliases': ['d.go', 'dgo', 'diº', 'di.o'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Diego (ES) / Diogo (PT)',
        'meaning': 'James/Jacob cognate (Diego/Diogo).',
        'genealogy_warning': 'Do not confuse "D.go" (Diego) with "D.n" (Don) or "Dho" (Dicho).',
    },
    {
        'term': 'Dom.o / Dom.os / D.os',
        'aliases': ['dom.o', 'dom.os', 'd.os', 'domingos'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Domingo (ES) / Domingos (PT)',
        'meaning': 'Dominic.',
        'genealogy_warning': None,
    },
    {
        'term': 'Cath.a / Cat.a / Chatarina',
        'aliases': ['cath.a', 'cat.a', 'catª', 'cathª', 'chatarina'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Abbreviation',
        'expansion': 'Catalina (ES) / Catarina (PT)',
        'meaning': 'Catherine.',
        'genealogy_warning': None,
    },
    {
        'term': 'Ysabel / Ysavel / Is.l',
        'aliases': ['ysabel', 'ysavel', 'is.l', 'izabel'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name Orthography',
        'expansion': 'Isabel',
        'meaning': 'Elizabeth/Isabel. Pre-1800 clerks routinely used initial "Y-" for "I-" (Ygnacio, Ysabel, Ynés).',
        'genealogy_warning': 'Always search alphabetical indexes under BOTH I and Y (e.g., Ignacio/Ygnacio, Isabel/Ysabel)!',
    },
    {
        'term': 'B.ta / Bapt.a / Bap.ta',
        'aliases': ['b.ta', 'bapt.a', 'bap.ta', 'baut.a'],
        'language': 'Spanish / Portuguese',
        'category': 'Given Name / Sacrament Abbreviation',
        'expansion': 'Bautista (ES) / Baptista (PT)',
        'meaning': 'Baptist (as in Juan Bautista / João Baptista) or baptism.',
        'genealogy_warning': None,
    },

    # --- CRITICAL 7bre / 8bre / 9bre / Xbre MONTH TRAP ---
    {
        'term': '7bre / 7bro / VIIbre / Sept.e',
        'aliases': ['7bre', '7bro', 'viibre', 'viibro', 'sept.e', '7.bre', '7.bro'],
        'language': 'Spanish / Portuguese / Catalan / Latin',
        'category': 'CRITICAL MONTH-TRAP (NOT July!)',
        'expansion': 'September (Septiembre / Setembro / Setembre)',
        'meaning': 'Month 9 (September)! Derived from Latin "Septem" (7th month of the old Roman March-new-year calendar).',
        'genealogy_warning': 'FATAL MONTH TRAP: 7bre/7bro is ALWAYS SEPTEMBER (09), NEVER July (07)!',
    },
    {
        'term': '8bre / 8bro / VIIIbre / Oct.e',
        'aliases': ['8bre', '8bro', 'viiibre', 'viiibro', 'oct.e', '8.bre', '8.bro'],
        'language': 'Spanish / Portuguese / Catalan / Latin',
        'category': 'CRITICAL MONTH-TRAP (NOT August!)',
        'expansion': 'October (Octubre / Outubro / Octubre)',
        'meaning': 'Month 10 (October)! Derived from Latin "Octo" (8th Roman month).',
        'genealogy_warning': 'FATAL MONTH TRAP: 8bre/8bro is ALWAYS OCTOBER (10), NEVER August (08)!',
    },
    {
        'term': '9bre / 9bro / IXbre / Nov.e',
        'aliases': ['9bre', '9bro', 'ixbre', 'ixbro', 'nov.e', '9.bre', '9.bro'],
        'language': 'Spanish / Portuguese / Catalan / Latin',
        'category': 'CRITICAL MONTH-TRAP (NOT September!)',
        'expansion': 'November (Noviembre / Novembro / Novembre)',
        'meaning': 'Month 11 (November)! Derived from Latin "Novem" (9th Roman month).',
        'genealogy_warning': 'FATAL MONTH TRAP: 9bre/9bro is ALWAYS NOVEMBER (11), NEVER September (09)!',
    },
    {
        'term': 'Xbre / Xbro / 10bre / 10bro / X.bre',
        'aliases': ['xbre', 'xbro', '10bre', '10bro', 'x.bre', 'x.bro', 'dec.e', 'diz.e'],
        'language': 'Spanish / Portuguese / Catalan / Latin',
        'category': 'CRITICAL MONTH-TRAP (NOT October!)',
        'expansion': 'December (Diciembre / Dezembro / Desembre)',
        'meaning': 'Month 12 (December)! Roman numeral X (10) from Latin "Decem" (10th Roman month).',
        'genealogy_warning': 'FATAL MONTH TRAP: Xbre/10bre is ALWAYS DECEMBER (12), NEVER October (10)!',
    },

    # --- Core Parish, Residency, Kinship & Notarial Abbreviations ---
    {
        'term': 'Dho / Dha / Dhos / Dhas / Dto / Dta',
        'aliases': ['dho', 'dha', 'dhos', 'dhas', 'd.ho', 'd.ha', 'dto', 'dta'],
        'language': 'Spanish / Portuguese',
        'category': 'Reference Abbreviation',
        'expansion': 'Dicho / Dicha (ES) / Dito / Dita (PT)',
        'meaning': 'Said / aforementioned (e.g., "en dho día" = on the said day; "los dhos padres" = the said parents).',
        'genealogy_warning': 'Trace back to the previous sentence to verify which person or date is referenced.',
    },
    {
        'term': 'Vecº / Vº / Vzº / Vec.o',
        'aliases': ['vecº', 'vº', 'vzº', 'vec.o', 'vecina', 'vezinho', 'vizinho'],
        'language': 'Spanish / Portuguese',
        'category': 'Residency / Legal Status',
        'expansion': 'Vecino / Vecina (ES) / Vizinho / Vizinha (PT)',
        'meaning': 'Legal resident / householder of a municipality or parish (distinct from transient "morador" or birthplace "natural").',
        'genealogy_warning': 'IMPORTANT: "Vecino de X" means CURRENT legal residence, NOT birthplace! Birthplace is marked by "Natural de Y".',
    },
    {
        'term': 'Mor.or / Mor.a / Morador',
        'aliases': ['mor.or', 'mor.a', 'morador', 'moradora', 'estante'],
        'language': 'Portuguese / Spanish',
        'category': 'Residency / Legal Status',
        'expansion': 'Morador / Moradora (dweller/inhabitant)',
        'meaning': 'Dweller or resident in a parish/hamlet (often followed by "no lugar de..." or "na rua de...").',
        'genealogy_warning': 'In Portuguese registers, "morador na freguesia de X" identifies current parish; always check whether "natural de..." names a DIFFERENT birth parish!',
    },
    {
        'term': 'Natl / N.al / Nat.l',
        'aliases': ['natl', 'n.al', 'nat.l', 'natural de'],
        'language': 'Spanish / Portuguese',
        'category': 'Origin vs. Legitimacy',
        'expansion': 'Natural (de)',
        'meaning': '1) Native of [place] ("natural de..." = birthplace!). 2) Before a child ("hijo/filho natural"), means born out of wedlock to unmarried parents.',
        'genealogy_warning': 'Context-critical: "natural de Braga" = born in Braga; "filho natural" = child born out of wedlock (parents could have married each other).',
    },
    {
        'term': 'Fº / Fª / F.o / F.a',
        'aliases': ['fº', 'fª', 'f.o', 'f.a', 'f.os'],
        'language': 'Portuguese / Galician',
        'category': 'Kinship Abbreviation',
        'expansion': 'Filho / Filha / Filhos (PT) or Fillo / Filla (GL)',
        'meaning': 'Son / Daughter / Children ("Fº leg.mo de..." = legitimate son of...).',
        'genealogy_warning': None,
    },
    {
        'term': 'Hº / Hª / H.o / H.a',
        'aliases': ['hº', 'hª', 'h.o', 'h.a', 'hijo', 'hija', 'hermano'],
        'language': 'Spanish',
        'category': 'Kinship Abbreviation',
        'expansion': 'Hijo / Hija (or Hermano / Hermana — check context)',
        'meaning': 'Son/daughter (most common in baptisms: "hº legítimo") or brother/sister (in wills/witness lists).',
        'genealogy_warning': None,
    },
    {
        'term': 'L.mo / L.ma / Leg.mo / Leg.ma',
        'aliases': ['l.mo', 'l.ma', 'leg.mo', 'leg.ma', 'legitimo', 'legitima'],
        'language': 'Spanish / Portuguese',
        'category': 'Legal Status',
        'expansion': 'Legítimo / Legítima',
        'meaning': 'Born within canonical Catholic wedlock.',
        'genealogy_warning': None,
    },
    {
        'term': 'Hijo natural vs. Hijo legítimo (Filho natural vs. legítimo)',
        'aliases': ['hijo natural', 'hija natural', 'filho natural', 'filha natural', 'espurio', 'adulterino', 'sacrilego'],
        'language': 'Spanish / Portuguese',
        'category': 'Canon Law Legitimacy Distinction',
        'expansion': 'Natural child (out of wedlock, parents free to marry) vs. Legitimate child (born in wedlock)',
        'meaning': 'Under Iberian canon law, "natural" meant parents were unmarried but had NO canonical impediment to marry (often later legitimized by subsequent marriage!). By contrast, "espúrio/adulterino/sacrílego" indicated an impediment.',
        'genealogy_warning': 'CHECK LATER MARRIAGES: Many "hijos/filhos naturais" were legitimized ("legitimado por subsequente matrimónio") when their parents married years later — check the margin of the baptism!',
    },
    {
        'term': 'Exposto / Expósito / Engeitado / Hijo de la Iglesia / De padres no conocidos',
        'aliases': ['exposto', 'exposita', 'exposito', 'expositos', 'engeitado', 'hijo de la iglesia', 'padres no conocidos', 'pais incognitos', 'roda dos expostos', 'inclusa'],
        'language': 'Spanish / Portuguese',
        'category': 'Foundling / Abandoned Infant',
        'expansion': 'Abandoned infant placed in the parish wheel (Roda dos Expostos / Inclusa) or at a door',
        'meaning': 'Foundling whose biological parents were not publicly named at baptism. Often given surnames like "Exposto", "da Cruz", "dos Santos", "de Jesús", "Conceição", or "Roda".',
        'genealogy_warning': 'GOLDMINE WORKAROUND: Check municipal/hospital "Livros de Matrícula de Expostos" (Roda / Misericórdia / Inclusa)! They frequently preserve attached fabric tokens, handwritten notes ("sinais"), wet-nurse ("ama de leite") payments, and later parental reclamation!',
    },
    {
        'term': 'Digo (Inline Clerk Correction)',
        'aliases': ['digo'],
        'language': 'Spanish / Portuguese',
        'category': 'Paleographic Scribal Convention',
        'expansion': '"I mean to say..." / Scribal self-correction',
        'meaning': 'Instead of erasing an ink error, Iberian priests and notaries wrote "digo" followed by the corrected word (e.g., "hija de Juan, digo, de Pedro").',
        'genealogy_warning': 'CRITICAL READING TRAP: The word BEFORE "digo" is WRONG; the word IMMEDIATELY AFTER "digo" is the true fact! Also check "vale" / "enmendado" / "testado" at the end of notarial deeds.',
    },
    {
        'term': 'A rogo de / A ruego de',
        'aliases': ['a rogo de', 'a ruego de', 'por no saber firmar', 'nao saber escrever', 'não sabe assinar'],
        'language': 'Portuguese / Spanish',
        'category': 'Literacy & Signature Convention',
        'expansion': '"At the request of..." (proxy signature)',
        'meaning': 'A literate witness signed the deed/register because the principal party could not write ("por no saber escribir/assinar").',
        'genealogy_warning': 'Do NOT assume the signer named after "a rogo de" is the ancestor or a relative—he is often a clerk, sexton, or neighbor; check whether he later appears as a witness in unrelated acts.',
    },
    {
        'term': 'Padrinos / Padrinhos / Compadres',
        'aliases': ['padrinos', 'padrino', 'madrina', 'padrinhos', 'padrinho', 'madrinha', 'compadres', 'testigos', 'testemunhas'],
        'language': 'Spanish / Portuguese',
        'category': 'Godparents & FAN-Club Kinship',
        'expansion': 'Godparents (Baptism/Confirmation) & Marriage Witnesses',
        'meaning': 'Ritual co-parents. In Iberia, godparents (padrinos/padrinhos) were most often maternal/paternal grandparents, aunts/uncles, or older siblings (and created canonical "parentesco espiritual" barring later marriage!).',
        'genealogy_warning': 'FAN-CLUB SUPERPOWER: Always transcribe godparents and their residence/marital status—they frequently identify an elusive married sister or maternal grandparent!',
    },
    {
        'term': 'Velaciones / Velados / Bênçãos Nupciais',
        'aliases': ['velaciones', 'velacion', 'velados', 'velaron', 'desposorio', 'bencaos nupciais'],
        'language': 'Spanish / Portuguese',
        'category': 'Marriage Liturgy Distinction',
        'expansion': 'Nuptial Mass / Veiling Ceremony (distinct from the betrothal/marriage exchange)',
        'meaning': 'During prohibited liturgical seasons (Advent and Lent), couples could marry ("desposorio / matrimonio") in a simple ceremony and receive the solemn Nuptial Blessing ("velaciones") weeks or months later!',
        'genealogy_warning': 'Do NOT create two separate marriages if you find a marriage entry AND a "velaciones" margin/book entry for the same couple months apart!',
    },
    {
        'term': 'Dispensa de parentesco / Dispensa matrimonial / Terceiro ou Quarto Grau',
        'aliases': ['dispensa de parentesco', 'dispensa de consanguinidad', 'dispensa matrimonial', 'impedimento', 'consanguinidad', 'afinidad', 'tercero grado', 'cuarto grado', 'terceiro grau', 'quarto grau', '3º grau', '4º grau', '3o grau', '4o grau'],
        'language': 'Spanish / Portuguese',
        'category': 'BRICK-WALL SUPERPOWER: Canonical Dispensation',
        'expansion': 'Diocesan marriage dispensation for 2nd/3rd/4th-degree consanguinity or affinity',
        'meaning': 'Canon law required a formal bishop/papal dispensation when bride and groom shared a great-grandparent (3rd degree) or great-great-grandparent (4th degree), or had affinity/spiritual kinship.',
        'genealogy_warning': 'GENEALOGICAL JACKPOT: Every "dispensa" mention in a marriage entry corresponds to a separate Diocesan "Expediente Matrimonial / Processo de Dispensa" containing a full 3- to 5-generation family tree ("árbol genealógico") proving how the couple were cousins!',
    },
    {
        'term': 'Proclamas / Amonestaciones / Banhos',
        'aliases': ['proclamas', 'amonestaciones', 'banhos', 'corridos os banhos', 'sin impedimento'],
        'language': 'Spanish / Portuguese',
        'category': 'Marriage Preliminaries',
        'expansion': 'Marriage banns read on three consecutive Sundays/feast days',
        'meaning': 'If bride or groom had lived in another parish for >6 months, banns had to be read in BOTH parishes—creating "Expedientes Matrimoniales / Processos de Casamento" with witness depositions on prior residence!',
        'genealogy_warning': 'When a marriage took place in the bride\'s parish, the "banhos/amonestaciones" dossier often names the groom\'s exact home parish and migration history.',
    },
    {
        'term': 'D. / Dª / D.n / Dom / Dona',
        'aliases': ['d.n', 'dª', 'd.a', 'dom', 'dona', 'don', 'doña'],
        'language': 'Spanish / Portuguese',
        'category': 'Honorific / Social Status',
        'expansion': 'Don / Doña (ES) / Dom / Dona (PT)',
        'meaning': 'Honorific title. Before ~1780, reserved for clergy ("Don" for priests), hidalgos/fidalgos, military officers, and university graduates; by the late 19th century, used broadly as a polite courtesy title.',
        'genealogy_warning': 'In 16th–17th c. records, "Don/Dona" is a strong indicator of hidalgo/fidalgo/clergy status; do not expand "D." automatically without checking whether it is "Don", "Dicho", or "De".',
    },
    {
        'term': 'Avós pat. / Avós mat. / Abuelos paternos y maternos',
        'aliases': ['avos paternos', 'avos maternos', 'abuelos paternos', 'abuelos maternos', 'neto paterno', 'nieto'],
        'language': 'Portuguese / Spanish',
        'category': '4-Grandparent Naming Convention',
        'expansion': 'Paternal & Maternal Grandparents (named directly in baptisms!)',
        'meaning': 'Spanish and Portuguese baptisms (especially from ~1700 onward, and widely in Spain/Portugal/Azores/Madeira) routinely name ALL FOUR grandparents ("abuelos paternos... y maternos...") right inside the infant\'s baptism entry!',
        'genealogy_warning': 'A single baptismal act often jumps TWO full generations immediately.',
    },
    {
        'term': 'Dif.to / Def.to / F.do / Q.e.p.d. / Faleceu',
        'aliases': ['dif.to', 'def.to', 'difunto', 'defunto', 'f.do', 'falecido', 'faleceu', 'obito', 'entierro', 'sepultura'],
        'language': 'Spanish / Portuguese',
        'category': 'Death / Burial Vocabulary',
        'expansion': 'Difunto / Defunto (Deceased) / Falecido / Óbito / Sepultura',
        'meaning': 'Deceased person or burial record. Early parish death books record burial ("se enterró / foi sepultado") and whether the deceased left a will ("testó / fez testamento") or died intestate ("abintestato")!',
        'genealogy_warning': 'Always read the last two lines of a burial record: "testó ante [notary]" gives you the exact notary and year to pull the will!',
    },
    {
        'term': 'Testó / Fez testamento / Abintestato / Cumplió',
        'aliases': ['testo', 'fez testamento', 'abintestato', 'ab intestato', 'cumplio', 'testamento', 'codicilo', 'inventarios'],
        'language': 'Spanish / Portuguese',
        'category': 'Probate Clue in Burial Registers',
        'expansion': 'Left a will / Died intestate / Estate masses fulfilled',
        'meaning': 'Burial entries explicitly report whether the deceased made a will ("hizo testamento / testó ante el escribano N.") or died intestate ("murió abintestato").',
        'genealogy_warning': 'Use the named "escribano / tabelião" (notary) in provincial Archivo Histórico de Protocolos or Arquivo Distrital to retrieve the full will naming every living & deceased child.',
    },
    {
        'term': 'Recibió los Santos Sacramentos / Sacramentos (P.E.U.)',
        'aliases': ['santos sacramentos', 'penitencia', 'viatico', 'extremauncion', 'confesion', 'murió de repente'],
        'language': 'Spanish / Portuguese',
        'category': 'Burial Sacraments & Sudden Death Clue',
        'expansion': 'Received Penance, Viaticum (Eucharist) & Extreme Unction',
        'meaning': 'Indicates a lingering illness prior to death; conversely, "no recibió por morir de repente" indicates sudden death/accident (often accompanied by an inquest!).',
        'genealogy_warning': None,
    },
    {
        'term': 'Esc.no / Ess.no / Esc.am / Tab.am',
        'aliases': ['esc.no', 'ess.no', 'esc.am', 'escribano', 'tab.am', 'tabeliao', 'notario'],
        'language': 'Spanish / Portuguese',
        'category': 'Official / Notary Abbreviation',
        'expansion': 'Escribano (ES) / Tabelião (PT) — Royal/Public Notary',
        'meaning': 'Notary who drafted wills, dowries, land sales, emancipation letters, and powers of attorney.',
        'genealogy_warning': None,
    },
    {
        'term': 'P.e / P.dro / Cura / Pároco / Prior / Vigário / Abade',
        'aliases': ['p.e', 'cura', 'paroco', 'vigario', 'abade', 'coadjutor', 'economo', 'de licencia'],
        'language': 'Spanish / Portuguese',
        'category': 'Clergy Titles',
        'expansion': 'Padre / Cura párroco / Vigário / Abade / Coadjutor',
        'meaning': 'Officiating priest ("de licencia parochi" = with the parish priest\'s permission, often signed by a visiting priest who might be a relative!).',
        'genealogy_warning': None,
    },
    {
        'term': 'Test.os / T.os / Tt.as',
        'aliases': ['test.os', 't.os', 'tt.as', 'ttos'],
        'language': 'Spanish / Portuguese',
        'category': 'Legal Abbreviation',
        'expansion': 'Testigos (ES) / Testemunhas (PT)',
        'meaning': 'Witnesses.',
        'genealogy_warning': None,
    },
    {
        'term': 'Casam.to / Mat.o / Bmo / Bapt.o / Ób.o',
        'aliases': ['casam.to', 'mat.o', 'bmo', 'bapt.o', 'ob.o'],
        'language': 'Portuguese / Spanish',
        'category': 'Register Type Abbreviation',
        'expansion': 'Casamento / Matrimonio / Baptismo / Óbito',
        'meaning': 'Marriage / Baptism / Death.',
        'genealogy_warning': None,
    },
    {
        'term': 'B.no / B.na / S.or / S.ra / Ill.mo / R.do / Mag.d / S.M.',
        'aliases': ['s.or', 's.ra', 'ill.mo', 'r.do', 'mag.d', 's.m.', 'v.m.', 'v.md', 'v.exa'],
        'language': 'Spanish / Portuguese',
        'category': 'Honorific & Royal Abbreviations',
        'expansion': 'Señor/a, Ilustrísimo, Reverendo, Su Majestad, Vuestra Merced',
        'meaning': 'Standard notarial and crown formulas ("V.md" = Vuestra Merced; "S.M." = Su Majestad).',
        'genealogy_warning': None,
    },
    {
        'term': 'Fha / F.ha / Tpo / Nro / Nra / Algº / Q.do / P.a / P.r',
        'aliases': ['fha', 'f.ha', 'tpo', 'nro', 'nra', 'algº', 'q.do', 'p.a', 'p.r', 'p.q', 'porq'],
        'language': 'Spanish / Portuguese',
        'category': 'Common Scribal Contractions',
        'expansion': 'Fecha (date), Tiempo (time), Nuestro/a, Alguno, Cuando, Para, Por, Porque',
        'meaning': 'High-frequency contractions in 16th–18th c. court and notarial hands.',
        'genealogy_warning': None,
    },
    {
        'term': 'M.r / Mug.r / Mulher / Consorte / Esposa',
        'aliases': ['m.r', 'mug.r', 'muger', 'mulher', 'consorte', 'su legitima mujer'],
        'language': 'Spanish / Portuguese',
        'category': 'Marital Relationship',
        'expansion': 'Mujer (archaic: muger) / Mulher / Consorte (Wife)',
        'meaning': 'Legitimate wife. Note archaic spelling "muger" (g for j) in pre-1815 Spanish.',
        'genealogy_warning': None,
    },
    {
        'term': 'Viudo / Viúvo / Viuda / Viúva / Relicta',
        'aliases': ['viudo', 'viuvo', 'viuda', 'viuva', 'relicta', 'viudo de', 'viuvo de'],
        'language': 'Spanish / Portuguese / Latin',
        'category': 'Marital Status',
        'expansion': 'Widower / Widow (Latin: relicta = widow of)',
        'meaning': 'Identifies prior marriage(s)! Marriage entries for a widow/widower almost always name the deceased prior spouse.',
        'genealogy_warning': 'When an ancestor remarries, check the prior spouse\'s burial date to bracket when they moved or when half-siblings were born.',
    },
    {
        'term': 'Limpieza de sangre / Santo Oficio / Familiar / Habilitación',
        'aliases': ['limpieza de sangre', 'santo oficio', 'familiar del santo oficio', 'habilitacion', 'habilitacoes', 'cristao novo', 'cristiano nuevo', 'judaizante'],
        'language': 'Spanish / Portuguese',
        'category': 'Inquisition & Purity Dossiers',
        'expansion': 'Genealogical purity investigation (PARES Inquisición / Torre do Tombo Habilitações do Santo Ofício)',
        'meaning': 'Applicants for Inquisition posts ("Familiares"), military orders (Santiago, Calatrava, Alcántara, Ordem de Cristo), or cathedral posts had to prove 4-grandparent Old Christian ancestry via witness depositions.',
        'genealogy_warning': 'ARCHIVAL GOLDMINE: Surviving "Habilitações" (Portugal, digitized on Digitarq!) and "Expedientes de Limpieza de Sangre" (PARES) include multi-generation genealogies and village interviews!',
    },
    {
        'term': 'Hidalgo / Hijosdalgo / Fidalgo / Padrón de Hidalgos / Pleito de Hidalguía',
        'aliases': ['hidalgo', 'hijosdalgo', 'fidalgo', 'padron', 'padrones', 'pleito de hidalguia', 'ejecutoria', 'chancilleria'],
        'language': 'Spanish / Portuguese',
        'category': 'Tax-Exempt Petty Nobility & Censuses',
        'expansion': 'Tax-exempt noble status ("estado noble" vs "estado llano / pechero")',
        'meaning': 'To claim tax exemption in Castile, families proved three generations of noble descent before the Real Chancillería of Valladolid (north of Tagus) or Granada (south of Tagus). Municipal "Padrones" list every household by estate!',
        'genealogy_warning': 'In Biscay (Vizcaya) and Gipuzkoa, "hidalguía universal" meant virtually all native Basques claimed hidalgo status — generating huge parish-verified genealogies when migrating to Madrid, Seville, or the Americas!',
    },
    {
        'term': 'Catastro de Ensenada / Interrogatorio / Respuestas Particulares / Memoriales',
        'aliases': ['catastro de ensenada', 'ensenada', 'respuestas generales', 'respuestas particulares', 'memoriales', 'vecindario'],
        'language': 'Spanish (Crown of Castile, 1749–1756)',
        'category': '18th-Century Census Superpower',
        'expansion': 'Complete mid-18th-century household, age, occupation & property census of Castile (including Galicia, Asturias, León, Extremadura, Andalusia, Murcia)',
        'meaning': 'Lists every head of household, spouse, children with EXACT AGES, servants, livestock, houses, and land parcels across ~15,000 Castilian towns.',
        'genealogy_warning': 'Available on PARES (Respuestas Generales) and provincial Archivo Histórico Provincial (Respuestas Particulares / Libros de lo Personal). Note: Aragon, Catalonia, Valencia, Navarre & Basque provinces were EXCLUDED from Ensenada (check Catalan Cadastre de Patiño instead).',
    },
    {
        'term': 'Rol de Confessados / Róis de Confessados / Desobriga / Matrícula de Cumplimiento Pascual',
        'aliases': ['rol de confessados', 'rois de confessados', 'desobriga', 'cumplimiento pascual', 'padron parroquial', 'confessados'],
        'language': 'Portuguese / Spanish',
        'category': 'Annual Parish Household Census Superpower',
        'expansion': 'Annual Easter Confession & Communion Roll listing every household resident',
        'meaning': 'Priests went house-by-house every Lent/Easter listing every occupant by name, relationship (cabeça de casal, mulher, filhos, criados), and age/confession status ("C" = confessed, "M" = minor).',
        'genealogy_warning': 'INVALUABLE IN PORTUGAL, AZORES & MADEIRA: Bridges missing baptisms, tracks exact year a child emigrated or died, and shows multi-generational households year by year!',
    },
    {
        'term': 'Passaporte / Registo de Passaportes / Carta de Chamada',
        'aliases': ['passaporte', 'passaportes', 'registo de passaportes', 'carta de chamada', 'emigrante', 'passajero', 'pasajeros a indias'],
        'language': 'Portuguese / Spanish',
        'category': 'Emigration & Passport Bridge',
        'expansion': 'District Governor Passport Registers (PT 1835–1960s) / Casa de la Contratación Passengers (ES 1509–1790)',
        'meaning': 'Portuguese district passport books ("Livros de Passaportes" at Arquivos Distritais, CCA Azores, ABM Madeira) record age, parents, civil status, parish, destination, ship, and sometimes physical traits or "Carta de Chamada" (sponsor letter from Brazil/US/Hawaii).',
        'genealogy_warning': 'Never jump straight to Brazil/US/Hawaii censuses without pulling the Portuguese "Processo de Passaporte" — it often names the sponsor relative already abroad!',
    },
    {
        'term': 'Quintas / Mozo de Quinta / Alistamiento / Filiación',
        'aliases': ['quintas', 'quinto', 'alistamiento', 'filiacion', 'sorteo', 'reemplazo'],
        'language': 'Spanish',
        'category': 'Military Conscription Records',
        'expansion': 'Spanish municipal military draft rolls (18th–20th c.)',
        'meaning': 'Municipal draft ledgers ("Actas de Quintas / Expedientes de Reemplazo") record every young man turning ~19–21, parents, physical height, medical exemptions ("corto de talla", "hijo de viuda pobre"), and whether he emigrated!',
        'genealogy_warning': 'Municipal archives hold "Quintas" rolls even when parish books burned in the 1936–1939 Spanish Civil War!',
    },

    # --- Regional Basque, Catalan, Galician & Portuguese Alcunha / Dialect Rules ---
    {
        'term': 'Basque Caserío / Baserri House-Name & Euskara Patronymics',
        'aliases': ['caserio', 'baserri', 'etxe', 'etxebarria', 'echeverria', 'mendizabal', 'zabala', 'goikoetxea', 'azkue', 'jauregi', 'vizcaya', 'gipuzkoa', 'navarra'],
        'language': 'Basque (Euskara) / Spanish',
        'category': 'Regional Basque Onomastic Warning',
        'expansion': 'Farmstead house-name (caserío / baserri) functioning as surname or residential identifier',
        'meaning': 'In rural Bizkaia, Gipuzkoa, Álava, and northern Navarre, families were identified by their ancestral stone farmstead ("caserío"), e.g., "Etxebarria" (new house), "Goikoetxea" (upper house), "Zubiaurre" (in front of the bridge).',
        'genealogy_warning': 'BASQUE TRAP: Tenants who moved into a different "caserío" sometimes adopted or appended the house-name in parish books! Conversely, check "Archivo Histórico Eclesiástico de Bizkaia" (AHEB/DOKUKLIK) and Navarre\'s digitized diocesan indexes, and watch Spanish-vs-Batua spelling shifts (`Echeverría` <-> `Etxeberria`, `Chávarri` <-> `Etxabarri`).',
    },
    {
        'term': 'Catalan / Valencian / Balearic Parish & Notarial Terms (Fill, Muller, Renom, Capítols)',
        'aliases': ['fill', 'filla', 'muller', 'vehi', 'vehina', 'nat', 'nada', 'renom', 'cal', 'capitols matrimonials', 'fogatge', 'joan', 'josep', 'francesc', 'pere', 'jordi'],
        'language': 'Catalan (Català / Valencià / Mallorquí)',
        'category': 'Regional Catalan Onomastic & Archive Warning',
        'expansion': 'Catalan parish terms: fill/a (son/daughter), muller (wife), vehí (resident), renom/cal (house nickname), capítols matrimonials (notarial marriage contract)',
        'meaning': 'Catalan, Valencian, and Balearic registers were kept in Catalan or Latin (switching toward Castilian after 1716 Nueva Planta decrees, though parishes often kept Catalan!). "Cal [X]" or "renom" denotes a hereditary house alias.',
        'genealogy_warning': 'CATALAN/BALEARIC SUPERPOWER: Pull "Capítols matrimonials" in notarial archives (Arxius Comarcals / Històrics) — they name parents, dowry, and heir ("hereu" / "pubilla")! Watch Castilianized vs Catalan names (`Joan`/`Juan`, `Josep`/`José`, `Francesc`/`Francisco`, `Pere`/`Pedro`, `Ximénez`/`Jiménez`).',
    },
    {
        'term': 'Galician Parish & Land Terms (Fillo, Veciño, Casal, Foro, Minho Border)',
        'aliases': ['fillo', 'filla', 'vecino', 'veciño', 'casal', 'foro', 'foros', 'xose', 'xoan', 'teixeira', 'teijeira', 'ourense', 'pontevedra', 'lugo', 'coruna'],
        'language': 'Galician (Galego) / Spanish',
        'category': 'Regional Galician Onomastic & Archive Warning',
        'expansion': 'Galician parish & hereditary lease terms ("foro" / "casal"), plus Galician-Castilian orthography shifts',
        'meaning': 'While post-1563 Galician parishes mostly wrote in Castilian Spanish, rural place-names ("lugar / parroquia / feligresía") and notarial "foros" (perpetual agrarian leases) preserve Galician forms (`x` <-> `j`, `b` <-> `v`, `Teixeira`/`Teijeira`, `Freire`/`Freyre`, `Seijas`/`Seixas`).',
        'genealogy_warning': 'GALICIAN BORDER & EMIGRATION TRAP: Southern Galicia (Ourense/Pontevedra) shared heavy cross-border marriage and labor migration with Northern Portugal (Minho / Trás-os-Montes). In Cuba, Argentina, and Uruguay, ALL Spaniards were colloquially called "gallegos" — verify actual parish ("feligresía") before assuming Galicia!',
    },
    {
        'term': 'Portuguese Alcunha (Village / Hereditary Nickname Alias)',
        'aliases': ['alcunha', 'alcunhas', 'vulgo', 'por alcunha', 'chamado', 'conhecido por', 'o ferreiro', 'o ruivo', 'da fonte'],
        'language': 'Portuguese (Continental, Azores & Madeira)',
        'category': 'Regional Portuguese Onomastic Warning',
        'expansion': 'Village or family nickname ("por alcunha...", "vulgo...") used to disambiguate identical names',
        'meaning': 'Because tiny Portuguese, Azorean, and Madeiran parishes had dozens of men named "Manuel Silva" or "João Ferreira", clerks added inherited nicknames ("alcunhas") like "o Ruivo", "Perna Torto", "da Rocha", or "do Outeiro".',
        'genealogy_warning': 'PORTUGUESE ALCUNHA TRAP: Over two generations, an alcunha often REPLACED the original surname—especially among emigrants to Brazil, New England, California, and Hawaii! Always record "por alcunha..." and check if descendants naturalized under the alcunha.',
    },
    {
        'term': 'Portuguese / Azorean / Madeiran Naming Drift (Maternal-First / Compound / Patronymic)',
        'aliases': ['sobrenome', 'apelido', 'de jesus', 'da conceicao', 'do espirito santo', 'das neves', 'dos anjos', 'maria da'],
        'language': 'Portuguese',
        'category': 'Portuguese Surname Inheritance Rule',
        'expansion': 'Flexible surname transmission in pre-1911 Portugal (often mother\'s surname before father\'s, or daughters taking mother\'s religious epithet)',
        'meaning': 'Unlike modern rigid Spanish "Paterno + Materno" order, pre-20th-century Portuguese children frequently took ONLY the mother\'s surname, switched surname order between siblings, or bore devotional epithets ("de Jesus", "da Conceição", "do Espírito Santo")!',
        'genealogy_warning': 'NEVER assume two Portuguese siblings with different surnames had different fathers—check their parents\' names and 4 grandparents in the baptismal entry!',
    },
    {
        'term': 'Spanish Dual-Surname Order (Apellido Paterno + Apellido Materno)',
        'aliases': ['apellido paterno', 'apellido materno', 'segundo apellido', 'primer apellido', 'apellidos'],
        'language': 'Spanish',
        'category': 'Spanish Surname Inheritance Rule',
        'expansion': 'Standard Spanish dual surname: Father\'s 1st surname + Mother\'s 1st surname',
        'meaning': 'Institutionalized across Spain by the 1870/1871 Registro Civil (and common in educated/urban classes earlier, though pre-1750 rural villagers sometimes switched surnames freely).',
        'genealogy_warning': 'US/UK/AUSTRALIA RECORD TRAP: Anglophone clerks routinely misread a Spaniard\'s "Apellido Paterno" as a middle name and indexed the person under their "Apellido Materno" (mother\'s maiden name)! Always search BOTH surnames in US/UK/Australian manifests and censuses.',
    },

    # --- Phonetic / Orthographic Letter Substitutions in 16th-19th c. Iberian Hands ---
    {
        'term': 'b <-> v / u <-> v / i <-> y <-> j / x <-> j <-> g / ç <-> z <-> s / f <-> h',
        'aliases': ['orthography', 'spelling drift', 'b/v', 'u/v', 'i/y', 'x/j', 'ç', 'cedilla', 'ss', 'll/y', 'ph/f'],
        'language': 'Spanish / Portuguese / Galician / Catalan',
        'category': 'Iberian Paleographic Orthography Rules',
        'expansion': 'Systematic 16th–19th century consonant & vowel equivalences',
        'meaning': (
            'Key pre-modern swaps: (1) b/v betacism (Bázquez/Vázquez, Rivera/Ribera, Álvares/Álbares); '
            '(2) i/y & j/x/g (Ybarra/Ibarra, Ximénez/Jiménez, Mexía/Mejía, Xavier/Javier, Araújo/Araúxo); '
            '(3) ç/z/s/ss (Sousa/Souza, Fonseca/Fonçeca, Nogueira/Nogueyra, Dias/Díaz, Fernandes/Fernández); '
            '(4) double consonants & ph/th/ch (Catharina/Catarina, Manoel/Manuel, Philippa/Filipa, Mattos/Matos); '
            '(5) silent initial h- or f->h shift (Furtado/Hurtado, Ferreira/Herrera).'
        ),
        'genealogy_warning': 'Always search parish & civil indexes using phonetic variants (especially Portuguese -es vs Spanish -ez patronymics: Rodrigues/Rodríguez, Lopes/López, Mendes/Méndez, Gomes/Gómez, Nunes/Núñez).',
    },
    {
        'term': 'q.e.p.d. / q.D.g. / D.E.P. / Q.S.G.H.',
        'aliases': ['q.e.p.d', 'qepd', 'q.d.g', 'qdg', 'd.e.p', 'dep', 'q.s.g.h'],
        'language': 'Spanish / Portuguese',
        'category': 'Devotional / Epitaph Abbreviations',
        'expansion': 'Que en paz descanse / Que Dios guarde / Descanse en paz / Que Santa Gloria Haya',
        'meaning': 'Standard funeral, obituary, and epistolary devotional formulas.',
        'genealogy_warning': None,
    },
    {
        'term': 'N.S. / N.S.a / Nª Sª / SS.ma / Esp. S.to',
        'aliases': ['n.s.', 'n.s.a', 'nª sª', 'ss.ma', 'esp. s.to', 'nuestra senora', 'nossa senhora'],
        'language': 'Spanish / Portuguese',
        'category': 'Parish & Marian Invocation Abbreviations',
        'expansion': 'Nuestra Señora / Nossa Senhora (Our Lady), Santísima, Espíritu Santo',
        'meaning': 'Identifies parish dedications (e.g., "Parroquia de Nª Sª de la Asunción" / "Freguesia de N. S.ª da Conceição") and Marian compound surnames.',
        'genealogy_warning': None,
    },
    {
        'term': 'Capellán / Capellanía / Obra Pía / Vínculo / Mayorazgo / Morgadio',
        'aliases': ['capellan', 'capellania', 'obra pia', 'vinculo', 'mayorazgo', 'morgadio', 'morgado'],
        'language': 'Spanish / Portuguese',
        'category': 'Entailed Estate & Endowed Mass Foundations',
        'expansion': 'Endowed family chapel/trust (Capellanía) & entailed estate (Mayorazgo ES / Morgadio PT)',
        'meaning': 'Wealthy and middling families endowed perpetual masses ("capellanías") restricted to blood kin of the founder; claimants filed multi-generation pedigrees to prove kinship!',
        'genealogy_warning': 'Check diocesan archives and PARES/Torre do Tombo for "Capellanías" and "Vínculos/Morgadios" — they contain sworn 5- to 8-generation lineages!',
    },
    {
        'term': 'Tercio / Cuarto / Quinto / Sexto / Séptimo / Octavo / Noveno / Décimo (Ordinal Months & Dates)',
        'aliases': ['1º', '2º', '3º', '4º', 'ultimo', 'proximo pasado', 'del corriente', 'corrente', 'mes passado', 'ut supra', 'ut retro'],
        'language': 'Spanish / Portuguese / Latin',
        'category': 'Dating Formulas',
        'expansion': '"del corriente" (this month), "próximo pasado" (last month), "ut supra" (as above), "ut retro" (as on reverse)',
        'meaning': 'Clerks avoided repeating the month or year across entries on the same page by writing "dho mes" or "ut supra".',
        'genealogy_warning': 'ALWAYS turn back to the top of the page (or previous folio!) to verify the year and month when an entry says "ut supra" or "del corriente"!',
    },
    {
        'term': 'Folio / F.o / Vto / Vta / Recto / Verso (f. 12v / f. 12 rº)',
        'aliases': ['vto', 'vta', 'recto', 'verso', 'f.o', 'fol.', 'vuelta', 'frente'],
        'language': 'Spanish / Portuguese / Latin',
        'category': 'Archival Citation Notation',
        'expansion': 'Folio recto (front) vs. Folio vuelto / verso (back of leaf)',
        'meaning': 'Iberian parish and notarial books number LEAVES (folios), not pages! "f. 14v" or "fol. 14 vto" means the back of leaf 14.',
        'genealogy_warning': None,
    },
    {
        'term': 'Cédula / Bilhete de Identidade / Cartilla / Fe de Bautismo / Certidão de Nascimento',
        'aliases': ['cedula', 'bilhete de identidade', 'fe de bautismo', 'certidao', 'partida', 'asiento', 'assento'],
        'language': 'Spanish / Portuguese',
        'category': 'Vital Record Document Types',
        'expansion': 'Partida / Assento (register entry), Fe de bautismo / Certidão (certified extract)',
        'meaning': 'Distinguish a primary "assento/partida" in the parish book from a later "certidão/fe" extracted for marriage or emigration.',
        'genealogy_warning': None,
    },
    {
        'term': 'M.d / Mag.d / R.l / R.s / Maravedís / Reais / Escudos / Pesetas',
        'aliases': ['maravedis', 'reais', 'reis', 'escudos', 'pesetas', 'duros', 'cruzados', 'fanegas', 'arrobas', 'alqueires'],
        'language': 'Spanish / Portuguese',
        'category': 'Currency & Measure Terms in Probate/Catastro',
        'expansion': 'Historical Iberian currencies & agricultural land/grain measures',
        'meaning': 'Appear in Catastro de Ensenada, wills, and dowry contracts ("fanegas / alqueires" measure seed/land area; "maravedís / reais / cruzados" measure wealth).',
        'genealogy_warning': None,
    },
    {
        'term': 'Bautismo de socorro / Água de socorro / Sub conditione',
        'aliases': ['bautismo de socorro', 'agua de socorro', 'sub conditione', 'en peligro de muerte', 'por necessidade'],
        'language': 'Spanish / Portuguese / Latin',
        'category': 'Emergency Midwife Baptism',
        'expansion': 'Emergency baptism by midwife/father for a newborn in danger of death',
        'meaning': 'If the baby survived, the priest later performed the "óleo y crisma" ceremony in church ("suplieron las ceremonias")—creating an apparent duplicate entry days or weeks later!',
        'genealogy_warning': 'Watch for midwife-delivered emergency baptisms ("por necessidade / de socorro") followed by ceremonial confirmation at the font.',
    },
    {
        'term': 'Soltero / Solteiro / Casado / Desposado / Emancipado / Menor',
        'aliases': ['soltero', 'solteiro', 'soltera', 'solteira', 'casado', 'desposado', 'menor', 'menor de edad'],
        'language': 'Spanish / Portuguese',
        'category': 'Civil & Age Status',
        'expansion': 'Single / Married / Betrothed / Legal Minor (<25 in Ancien Régime Castile/Portugal!)',
        'meaning': 'Under historic Castilian and Portuguese law (Siete Partidas / Ordenações Filipinas), legal majority was often age **25** (or marriage/emancipation), so "menor de 25 años" still meant an adult aged 18–24 needing a guardian ("curador")!',
        'genealogy_warning': 'Do NOT assume "menor" in a 17th–19th c. will or deed means under age 18—check whether the threshold was 25!',
    },
    {
        'term': 'Criado / Criada / Mozo / Moça / Agregado / Jornaleiro / Labrador / Lavrador',
        'aliases': ['criado', 'criada', 'mozo', 'moca', 'agregado', 'jornaleiro', 'labrador', 'lavrador', 'seareiro'],
        'language': 'Spanish / Portuguese',
        'category': 'Occupation & Household Status',
        'expansion': 'Servant/farmhand ("criado"), day-laborer ("jornaleiro"), independent smallholder/farmer ("labrador/lavrador")',
        'meaning': 'Appear in Catastro de Ensenada, Róis de Confessados, and parish entries. Note: "criado" can also mean a foster child raised in the household ("criado em casa de...").',
        'genealogy_warning': None,
    },
    {
        'term': 'S. E. / Salvo Error / Rubrica / Ante mí / Por ante mí',
        'aliases': ['ante mi', 'por ante mi', 'rubrica', 'salvo error', 'doy fe', 'dou fe'],
        'language': 'Spanish / Portuguese',
        'category': 'Notarial Authentication Clauses',
        'expansion': '"Before me..." / Sworn signature flourish ("rúbrica") / "I attest"',
        'meaning': 'Closing formula before the notary\'s signature and distinctive pen-flourish ("rúbrica").',
        'genealogy_warning': None,
    },
    {
        'term': 'Pbro. / Presb.º / Pbro / Lic.do / Dr. / Fr. / Fray / Frei / Sor / Sóror',
        'aliases': ['pbro', 'presb', 'lic.do', 'licenciado', 'fray', 'frei', 'soror'],
        'language': 'Spanish / Portuguese',
        'category': 'Ecclesiastical & Academic Titles',
        'expansion': 'Presbítero (ordained priest), Licenciado (university graduate), Fray/Frei (friar), Sor/Sóror (nun)',
        'meaning': 'Distinguishes secular parish priests ("presbítero") from monastic orders ("Fray/Frei").',
        'genealogy_warning': None,
    },
    {
        'term': 'Igreja Matriz / Sé / Freguesia / Anexo / Curato / Lugar / Aldea / Caserío / Barrio',
        'aliases': ['igreja matriz', 'matriz', 'freguesia', 'anexo', 'curato', 'feligresia', 'aldea', 'barrio', 'lugar'],
        'language': 'Portuguese / Spanish',
        'category': 'Ecclesiastical & Settlement Hierarchy',
        'expansion': 'Mother parish church ("Matriz"), cathedral ("Sé"), parish ("Freguesia/Feligresía"), chapel-of-ease ("Anexo/Curato"), hamlet ("Lugar/Aldea")',
        'meaning': 'Residents of a small "lugar" or "anexo" were frequently baptized in the Mother Parish ("Igreja Matriz") miles away!',
        'genealogy_warning': 'If a tiny hamlet has no parish book of its own, check the neighboring "Igreja Matriz" or "Curato" parent parish!',
    },
    {
        'term': 'S.to / S.ta / S.n / S. / Sta. / Sto. (San / Santo / Santa / São)',
        'aliases': ['s.to', 's.ta', 's.n', 'sto.', 'sta.', 'sao', 'são'],
        'language': 'Spanish / Portuguese',
        'category': 'Saint & Place-Name Prefix',
        'expansion': 'San / Santo / Santa (ES) / São / Santo / Santa (PT)',
        'meaning': 'Used in both parish names and compound personal names.',
        'genealogy_warning': 'Watch Portuguese "São" <-> "S." and Spanish "San" <-> "Sn." in index sorting.',
    },
    {
        'term': 'En el margen / Nota marginal / À margem / Averbação',
        'aliases': ['nota marginal', 'averbacao', 'averbamento', 'a margem', 'en el margen'],
        'language': 'Portuguese / Spanish',
        'category': 'Margin Annotations (Vital Cross-Links)',
        'expansion': 'Margin annotation ("averbamento" in Portugal/Brazil, "nota marginal" in Spain)',
        'meaning': 'Especially from the late 19th century onward (and in 1911+ Portuguese civil acts and post-1871 Spanish civil acts), later marriages, legitimations, name changes, and deaths were written in the margin of the birth/baptism entry!',
        'genealogy_warning': 'ALWAYS read the left/right margins of every baptism or birth certificate—clerks often entered marriage and death dates decades later!',
    },
    {
        'term': 'Sub conditione / Suplidas las ceremonias / Bautismo solemne',
        'aliases': ['suplidas las ceremonias', 'bautismo solemne', 'oleo e crisma'],
        'language': 'Spanish / Portuguese',
        'category': 'Sacramental Completion',
        'expansion': 'Solemn rites supplied after an earlier emergency home baptism',
        'meaning': 'Look for the exact birth date embedded inside the text ("nació el día... y fue bautizado en casa por necesidad").',
        'genealogy_warning': None,
    },
    {
        'term': 'Procurador / Poder / Apoderado / Procuração',
        'aliases': ['procurador', 'poder', 'apoderado', 'procuracao'],
        'language': 'Spanish / Portuguese',
        'category': 'Power of Attorney (Migration & Marriage by Proxy)',
        'expansion': 'Legal power of attorney ("poder" / "procuração")',
        'meaning': 'Emigrants in the Americas regularly sent a "poder / procuração" back to a brother or father in Spain/Portugal to sell land, claim inheritances, or even marry a bride by proxy ("casamento por procuração")!',
        'genealogy_warning': 'PROCURAÇÕES SUPERPOWER: Notarial powers of attorney in coastal Spanish/Portuguese/Azorean ports frequently reveal the EXACT city in Brazil, Cuba, California, or New England where an emigrant settled!',
    },
    {
        'term': 'Carta de Alforria / Liberto / Pardo / Moreno / Esclavo / Escravo',
        'aliases': ['alforria', 'liberto', 'esclavo', 'escravo', 'forro', 'manumision'],
        'language': 'Spanish / Portuguese',
        'category': 'Enslaved & Freedpersons Records in Iberia',
        'expansion': 'Manumission charter ("alforria" / "ahorro"), freedperson ("liberto" / "forro"), enslaved person ("esclavo" / "escravo")',
        'meaning': '15th–18th century port cities (Seville, Cádiz, Lisbon, Lagos, Madeira, Canary Islands) held substantial enslaved and freed African and Moorish populations recorded in parish baptisms, marriages, "irmandades" (black confraternities like Rosário dos Pretos), and notarial manumissions.',
        'genealogy_warning': None,
    },
    {
        'term': 'S.to Cristo / N. P. Jesús / S.ta Cruz / Esp. S.to (Devotional Surnames)',
        'aliases': ['espiritu santo', 'espirito santo', 'santa cruz', 'cruz', 'dos reis', 'das dores', 'da piedade'],
        'language': 'Spanish / Portuguese',
        'category': 'Devotional Surname Convention',
        'expansion': 'Devotional/feast-day surnames common in Portugal, Azores, Madeira & Canary Islands',
        'meaning': 'Often taken from the saint/feast of baptism, foundling hospital, or maternal devotion—NOT indicative of a single blood clan across different parishes.',
        'genealogy_warning': None,
    },
    {
        'term': 'G.de / D.s g.e / Dios guarde / Deos guarde',
        'aliases': ['d.s g.e', 'dios guarde', 'deos guarde', 'g.de'],
        'language': 'Spanish / Portuguese',
        'category': 'Epistolary Closing Formula',
        'expansion': 'Dios/Deos guarde muchos años (May God keep you many years)',
        'meaning': 'Standard closing in passports, official letters, and parish petitions.',
        'genealogy_warning': None,
    },
    {
        'term': 'S.ria / S.ª / Señoría / Ilustrísima',
        'aliases': ['s.ria', 's.ª', 'senoria', 'ilustrisima'],
        'language': 'Spanish / Portuguese',
        'category': 'Judicial / Noble Style',
        'expansion': 'Su Señoría / Vuestra Señoría',
        'meaning': 'Form of address in judicial and ecclesiastical petitions.',
        'genealogy_warning': None,
    },
    {
        'term': 'T.do / Testado / Entre renglones / Vale / No vale',
        'aliases': ['testado', 'entre renglones', 'entrelinhado', 'vale', 'no vale', 'enmendado'],
        'language': 'Spanish / Portuguese',
        'category': 'Notarial Errata Attestation',
        'expansion': 'Crossed out ("testado"), interlined ("entre renglones"), valid ("vale"), void ("no vale")',
        'meaning': 'At the bottom of notarial deeds and civil entries, clerks formally certified which crossed-out words are void and which interlined words are valid.',
        'genealogy_warning': None,
    },
    {
        'term': 'D.n / D.a / S.to / V.e (Abbreviated Months: Eno, Feb, Mzo, Abl, Myo, Jun, Jul, Agto)',
        'aliases': ['eno', 'enº', 'feb', 'febº', 'mzo', 'abl', 'myo', 'jun', 'jul', 'agto', 'ag.to'],
        'language': 'Spanish / Portuguese',
        'category': 'Standard Abbreviated Months (Jan–Aug)',
        'expansion': 'Enero/Janeiro, Febrero/Fevereiro, Marzo/Março, Abril, Mayo/Maio, Junio/Junho, Julio/Julho, Agosto',
        'meaning': 'Standard abbreviations for months 1–8 (unlike 7bre/8bre/9bre/Xbre for months 9–12!).',
        'genealogy_warning': None,
    },
    {
        'term': 'C.a / Comp.a / Cía / Companhia / Navio / Vapor',
        'aliases': ['companhia', 'navio', 'vapor', 'bergantim', 'fragata', 'bordo'],
        'language': 'Portuguese / Spanish',
        'category': 'Maritime & Passport Vocabulary',
        'expansion': 'Shipping company / sailing vessel ("navio/bergantim") / steamship ("vapor")',
        'meaning': 'Appears in Passaportes, Pasajeros a Indias, and consular registers.',
        'genealogy_warning': None,
    },
    {
        'term': 'Cartório / Conservatória / Registro Civil / Juzgado Municipal',
        'aliases': ['cartorio', 'conservatoria', 'registro civil', 'registo civil', 'juzgado municipal'],
        'language': 'Portuguese / Spanish',
        'category': 'Civil Registry Offices',
        'expansion': 'Conservatória do Registo Civil (PT 1911+) / Registro Civil & Juzgado Municipal (ES 1871+)',
        'meaning': 'Civil registration authorities distinct from Catholic parish archives ("Arquivo Diocesano / Distrital").',
        'genealogy_warning': None,
    },
]

# Verify we have 55+ glossary entries
assert len(PALEOGRAPHY_GLOSSARY) >= 55, f'Expected >=55 entries, got {len(PALEOGRAPHY_GLOSSARY)}'


def _match_glossary_entries(text: str) -> list[dict]:
    raw_lower = text.lower()
    norm_text = normalize_token(text)
    tokens = set(re.findall(r'[\wªº\.]+', raw_lower))
    norm_tokens = set(re.findall(r'[\w\.]+', norm_text))

    matched = []
    seen_terms = set()
    for entry in PALEOGRAPHY_GLOSSARY:
        hits = []
        for alias in entry['aliases']:
            al_raw = alias.lower()
            al_norm = normalize_token(alias)
            if ' ' in al_norm:
                if al_norm in norm_text or al_raw in raw_lower:
                    hits.append(alias)
            else:
                # Word-boundary or exact token match
                if al_raw in tokens or al_norm in norm_tokens:
                    hits.append(alias)
                elif re.search(rf'(?<![a-z0-9]){re.escape(al_norm)}(?![a-z0-9])', norm_text):
                    hits.append(alias)
        if hits and entry['term'] not in seen_terms:
            seen_terms.add(entry['term'])
            matched.append({
                'matched_triggers': sorted(set(hits)),
                'term': entry['term'],
                'language': entry['language'],
                'category': entry['category'],
                'expansion': entry['expansion'],
                'meaning': entry['meaning'],
                'genealogy_warning': entry['genealogy_warning'],
            })
    return matched


def _month_trap_audit(text: str) -> list[dict]:
    findings = []
    checks = [
        (r'\b(?:7|vii)[\.\s\-]*(?:bre|bro)\b', '7bre / 7bro / VIIbre', 'September (09)', 'NOT July!'),
        (r'\b(?:8|viii)[\.\s\-]*(?:bre|bro)\b', '8bre / 8bro / VIIIbre', 'October (10)', 'NOT August!'),
        (r'\b(?:9|ix)[\.\s\-]*(?:bre|bro)\b', '9bre / 9bro / IXbre', 'November (11)', 'NOT September!'),
        (r'\b(?:x|10)[\.\s\-]*(?:bre|bro)\b', 'Xbre / Xbro / 10bre / 10bro', 'December (12)', 'NOT October!'),
    ]
    norm = normalize_token(text)
    for pat, label, month_en, not_msg in checks:
        for m in re.finditer(pat, norm):
            findings.append({
                'detected_token': m.group(0),
                'pattern': label,
                'true_month': month_en,
                'firewall_alert': f'{label} is ALWAYS {month_en} — {not_msg}',
            })
    return findings


def cmd_decode_iberian_manuscript(args: argparse.Namespace) -> dict:
    if args.list_all:
        return {
            'mode': 'full_glossary_export',
            'term_count': len(PALEOGRAPHY_GLOSSARY),
            'month_trap_rule': '7bre/7bro = September (09), 8bre/8bro = October (10), 9bre/9bro = November (11), Xbre/10bre = December (12) — NEVER July–October!',
            'terms': PALEOGRAPHY_GLOSSARY,
        }

    if args.lookup:
        q = normalize_token(args.lookup)
        matches = []
        for entry in PALEOGRAPHY_GLOSSARY:
            haystack = ' '.join([entry['term'], entry['expansion'], entry['meaning'], ' '.join(entry['aliases'])])
            if q in normalize_token(haystack):
                matches.append(entry)
        return {
            'mode': 'term_lookup',
            'query': args.lookup,
            'glossary_size': len(PALEOGRAPHY_GLOSSARY),
            'matches_found': len(matches),
            'matches': matches,
        }

    if args.text:
        matched = _match_glossary_entries(args.text)
        month_traps = _month_trap_audit(args.text)
        warnings = [m['genealogy_warning'] for m in matched if m.get('genealogy_warning')]
        return {
            'mode': 'manuscript_decode',
            'input_text': args.text,
            'glossary_size': len(PALEOGRAPHY_GLOSSARY),
            'terms_detected': len(matched),
            'month_trap_alerts': month_traps,
            'decoded_terms': matched,
            'critical_warnings': warnings,
        }

    raise ValueError('Provide one of --text "...", --lookup <term>, or --list-all.')


# =============================================================================
# Subcommand 7: Deterministic Iberian Archive & Emigration-Bridge Router
# =============================================================================
IBERIAN_PLAYBOOKS = {
    'spain-peninsular': {
        'region_label': 'Peninsular Spain (Crown of Castile, Aragon, Andalusia, Extremadura, León, Asturias, Murcia, Castile)',
        'civil_registration_start': '1871-01-01 (Ley Provisional del Registro Civil de 1870 — nationwide mandatory civil births, marriages & deaths!)',
        'record_classes': [
            {
                'record_class': 'Registro Civil (1871–present)',
                'status': 'DOCUMENTED',
                'where': 'Local Juzgados Municipales / Registros Civiles & Sede Electrónica del Ministerio de Justicia (free certificate requests when exact date/municipio known).',
                'power_features': [
                    'Mandatory nationwide from 1 Jan 1871 (earlier municipal trials exist in Madrid/Barcelona ~1837–1870).',
                    'Full certificates name BOTH parents, ALL FOUR grandparents, exact birthplace, and often carry margin annotations (notas marginales) for marriage!',
                ],
            },
            {
                'record_class': 'Catholic Diocesan & Parish Archives (1500s–1900s)',
                'status': 'DOCUMENTED',
                'where': 'Diocesan Archives (Archivos Diocesanos / Históricos Diocesanos), FamilySearch Spain Catholic Church Records, and surviving local parish books.',
                'power_features': [
                    'Mandated across the Catholic world after the Council of Trent (1563), with many Spanish parishes starting 1510s–1540s.',
                    'Baptisms & marriages routinely name ALL FOUR grandparents (abuelos paternos y maternos).',
                    'Look for separate "Expedientes Matrimoniales / Dispensas" in Diocesan Archives when a marriage mentions "tercero/cuarto grado" consanguinity!',
                ],
            },
            {
                'record_class': 'PARES — Portal de Archivos Españoles (pares.cultura.gob.es)',
                'status': 'DOCUMENTED',
                'where': 'https://pares.cultura.gob.es (free national portal for AGI Sevilla, AHN Madrid, Archivo Histórico de la Nobleza Toledo, Real Chancillería de Valladolid & Granada, Simancas).',
                'power_features': [
                    'Pasajeros a Indias (1509–1790, Archivo General de Indias — Catálogo de Pasajeros & Informaciones y Licencias): passenger licenses naming birthplace, parents, witnesses & destination in the Americas!',
                    'Catastro de Ensenada (1749–1756): COMPLETE household census of the Crown of Castile (~15,000 towns) — Respuestas Generales digitized on PARES; Respuestas Particulares (every person + age + house/land) in Archivo Histórico Provincial!',
                    'Real Chancillería de Valladolid (north of Tagus) & Granada (south of Tagus): Pleitos de Hidalguía (multi-generation nobility lawsuits).',
                    'Inquisición & Expedientes de Limpieza de Sangre / Órdenes Militares: 4-grandparent sworn pedigrees.',
                ],
            },
            {
                'record_class': 'Quintas (Military Drafts), Padrones Municipales & Ley de Memoria Democrática',
                'status': 'DOCUMENTED',
                'where': 'Municipal Archives (Ayuntamientos) for Quintas & Padrones de Habitantes; Archivos Militares (Segovia, Guadalajara, Ávila, Ferrol); Consular Registers for Ley de Memoria Democrática / 1936–1975 exile.',
                'power_features': [
                    'Municipal Quintas (military drafts) often survived the 1936–1939 Spanish Civil War even when the local parish archive burned!',
                    'BNE Hemeroteca Digital (hemerotecadigital.bne.es) & Gazeta de Madrid (BOE histórico) cover historical Spanish newspapers & official decrees.',
                ],
            },
        ],
        'critical_traps': [
            '1936–1939 Spanish Civil War Burned Parishes: When a parish burned, pivot IMMEDIATELY to (a) Diocesan duplicate copies / Expedientes Matrimoniales, (b) Municipal Quintas & Padrones, (c) Archivo Histórico de Protocolos (notarial wills), and (d) Registro Civil (1871+) if post-1871.',
            'Catastro de Ensenada Scope: Covers the Crown of Castile (including Galicia, Asturias, León, Extremadura, Andalusia, Murcia, Castile) — does NOT cover Crown of Aragon (Catalonia, Aragon, Valencia, Balearics), Navarre, or Basque provinces!',
            'Dual-Surname Indexing Trap: Anglophone records frequently drop or misfile the paternal/maternal surname order (Father 1st + Mother 1st).',
        ],
    },
    'canary-islands': {
        'region_label': 'Canary Islands (Gran Canaria, Tenerife, La Palma, Lanzarote, Fuerteventura, La Gomera, El Hierro)',
        'civil_registration_start': '1871-01-01 (Spanish Registro Civil)',
        'record_classes': [
            {
                'record_class': 'Canarian Diocesan & Parish Archives (1500s–1900s)',
                'status': 'DOCUMENTED',
                'where': 'Archivo Histórico Diocesano de San Cristóbal de La Laguna (Nivariense: Tenerife, La Palma, La Gomera, El Hierro) & Archivo Histórico Diocesano de Canarias (Las Palmas: Gran Canaria, Lanzarote, Fuerteventura), plus FamilySearch.',
                'power_features': [
                    'Exceptionally complete island parish runs starting shortly after the 1496 conquest, frequently naming grandparents and Portuguese/Castilian/Guanche roots.',
                ],
            },
            {
                'record_class': 'Canarian Emigration Bridge (Cuba, Venezuela, Puerto Rico, Uruguay & Louisiana "Isleños")',
                'status': 'DOCUMENTED',
                'where': 'Archivos Históricos Provinciales (Santa Cruz de Tenerife & Las Palmas — notarial "licencias" & passaportes), Cuban/Venezuelan/Uruguayan passenger lists, and 1778–1783 Spanish Crown "Isleños" lists (St. Bernard/Valenzuela/Galveztown LA, San Antonio TX).',
                'power_features': [
                    'Canarian notarial protocols hold thousands of 18th–20th c. emigration contracts, dowries, and powers of attorney ("poderes") sent back from Havana, Caracas, and Montevideo.',
                ],
            },
        ],
        'critical_traps': [
            'Island-Hopping & Portuguese Settler Roots: 16th-century Canary Islands absorbed heavy Portuguese/Azorean/Madeiran settlement (e.g., Machado, Borges, Bettencourt, Teixeira) — watch Portuguese surname drift in early La Palma and Tenerife books.',
        ],
    },
    'basque-catalan-galician': {
        'region_label': 'Basque Country/Navarre, Catalonia/Valencia/Balearics & Galicia (Regional Languages & Special Archives)',
        'civil_registration_start': '1871-01-01 (Spanish Registro Civil)',
        'record_classes': [
            {
                'record_class': 'Basque Country (Euskadi) & Navarre (Nafarroa)',
                'status': 'DOCUMENTED',
                'where': 'DOKUKLIK / Archivo Histórico Eclesiástico de Bizkaia (AHEB, Derio — digitized!), Archivo Histórico Diocesano de San Sebastián (Gipuzkoa), Archivo Diocesano de Vitoria (Álava), and Archivo Real y General de Navarra.',
                'power_features': [
                    'Hidalguía Universal (Bizkaia & Gipuzkoa): Expedientes de hidalguía contain sworn multi-generation pedigrees proving native Basque origin.',
                    'Basque Caserío (Baserri) House-Names: Families often carried their farmstead\'s Euskara name alongside or in place of a patronymic.',
                ],
            },
            {
                'record_class': 'Catalonia, Valencia & Balearic Islands',
                'status': 'DOCUMENTED',
                'where': 'Arxius Diocesans (Barcelona, Girona, Tarragona, Lleida, Vic, Mallorca, Valencia), Arxiu de la Corona d\'Aragó (ACA via PARES), and Arxius Comarcals (notarial protocols).',
                'power_features': [
                    'Capítols Matrimonials (notarial marriage contracts) & Fogatges (medieval/early-modern hearth censuses) & Cadastre de Patiño (1716+).',
                    'Watch Catalan vs Castilian given-name/surname pairs (Joan/Juan, Josep/José, Pere/Pedro, Francesc/Francisco, Jordi/Jorge) and "Cal / Renoms" house aliases.',
                ],
            },
            {
                'record_class': 'Galicia (A Coruña, Lugo, Ourense, Pontevedra)',
                'status': 'DOCUMENTED',
                'where': 'Arquivo do Reino de Galicia (ARG, A Coruña), Diocesan Archives (Santiago de Compostela, Lugo, Mondoñedo-Ferrol, Ourense, Tui-Vigo), and Catastro de Ensenada (1752–53).',
                'power_features': [
                    'Minho–Galicia cross-border marriage/labor links with Northern Portugal.',
                    'Notarial "Foros" (perpetual hereditary land leases) trace peasant families on the same "casal" across centuries!',
                ],
            },
        ],
        'critical_traps': [
            'BASQUE CASERÍO TRAP: Moving to a new farmstead ("baserri") could alter the descriptive surname in older parish records.',
            'THE "GALLEGO" IN LATIN AMERICA TRAP: In Cuba, Argentina, and Uruguay, ALL Spaniards (Asturians, Castilians, Catalans, Basques) were nicknamed "gallegos" — verify actual parish ("feligresía") before searching Galicia!',
        ],
    },
    'portugal-continental': {
        'region_label': 'Continental Portugal (18 Distritos: Minho, Trás-os-Montes, Douro, Beiras, Lisboa/Estremadura, Alentejo, Algarve)',
        'civil_registration_start': '1911-04-01 (Código do Registo Civil de 18 Feb 1911 — 40 years LATER than Spain!)',
        'record_classes': [
            {
                'record_class': 'Registo Civil (1911–present) & Registo Civil Opcional (1878+)',
                'status': 'DOCUMENTED',
                'where': 'Conservatórias do Registo Civil / Portal Civil Online (pre-1911 civil books are rare except non-Catholic 1878–1911 books).',
                'power_features': [
                    'Mandatory nationwide civil registration started ONLY in **1911** (NOT 1871 like Spain!).',
                    '1911+ birth acts carry margin annotations ("averbamentos") linking to marriage and death!',
                ],
            },
            {
                'record_class': 'Tombo.pt + Arquivos Distritais / Digitarq (Torre do Tombo ANTT)',
                'status': 'DOCUMENTED',
                'where': 'https://tombo.pt (free parish-to-book index) -> links directly to Digitarq (digitarq.arquivos.pt & 16 regional Arquivos Distritais, plus ADB Braga & AUC Coimbra).',
                'power_features': [
                    'Baptismos, Casamentos, Óbitos (1500s–1911, subject to ~100-year privacy window on births).',
                    'Habilitações do Santo Ofício (Torre do Tombo — widely digitized!): 4-grandparent sworn lineages!',
                ],
            },
            {
                'record_class': 'Livros de Passaportes (1835–1960s) — HUGE Emigration Bridge',
                'status': 'DOCUMENTED',
                'where': 'Arquivos Distritais (Governos Civis fonds on Digitarq / ADB / AUC).',
                'power_features': [
                    'Before emigrating to Brazil, the US, or Hawaii, Portuguese citizens applied for a district passport ("Processo de Passaporte").',
                    'Records exact freguesia, age, parents, civil status, ship, destination port, AND often attached "Cartas de Chamada" (sponsor letters from kin already in Rio, São Paulo, Pará, Fall River, or Honolulu)!',
                ],
            },
            {
                'record_class': 'Róis de Confessados (Annual Parish Easter Confession Rolls)',
                'status': 'DOCUMENTED',
                'where': 'Arquivos Distritais / Diocesan Archives (especially Northern Portugal, Minho, Beiras, Azores & Madeira).',
                'power_features': [
                    'SUPERPOWER: Priests walked house-to-house every Easter listing EVERY resident by name, household role, and age/communion status year after year!',
                    'Solves missing baptisms, proves exact year an emigrant left home, and tracks servants/foster children.',
                ],
            },
        ],
        'critical_traps': [
            '2013 "União das Freguesias" Reform: Modern Portugal merged many civil parishes; pre-1911 church registers remain cataloged under the historic parish name (use `pt-geo` + Tombo.pt).',
            'Portuguese Surname Flexibility: Pre-1911 siblings could take maternal surnames, switch order, or adopt a village "alcunha" (nickname) or devotional surname ("de Jesus", "da Conceição")!',
        ],
    },
    'azores': {
        'region_label': 'Azores (Açores — 9 Islands: São Miguel, Terceira, Pico, Faial, São Jorge, Graciosa, Santa Maria, Flores, Corvo)',
        'civil_registration_start': '1911-04-01 (Portuguese Registo Civil)',
        'record_classes': [
            {
                'record_class': 'CCA — Centro de Conhecimento dos Açores (culturacores.azores.gov.pt)',
                'status': 'DOCUMENTED',
                'where': 'https://culturacores.azores.gov.pt/ig (FREE high-resolution scans across all 9 islands, grouped by district archives of Ponta Delgada, Angra do Heroísmo & Horta).',
                'power_features': [
                    'Free online images of Baptismos, Casamentos, Óbitos (from 1500s–1911) + Róis de Confessados + Processos de Casamento + Passaportes!',
                    'Azorean parish entries consistently name all 4 grandparents (avós paternos e maternos) and island/freguesia of origin.',
                ],
            },
            {
                'record_class': 'Azorean Emigration Bridge (New England, California, Hawaii, Bermuda & Brazil)',
                'status': 'DOCUMENTED',
                'where': 'CCA Passaportes (Angra, Ponta Delgada, Horta) + US New England/California/Hawaii manifests + Santa Catarina / Rio Grande do Sul (1748–1756 "Casais Açorianos" settlers!).',
                'power_features': [
                    'New England (New Bedford, Fall River, Providence, Taunton) & California (San Leandro, Tulare, Artesia) whaling/dairy/mill communities overwhelmingly trace to specific Azorean freguesias (Pico, Faial, São Jorge, São Miguel, Terceira).',
                    '1878–1913 Hawaii sugar-plantation contract ships carried thousands of São Miguel & Terceira families alongside Madeirans.',
                ],
            },
        ],
        'critical_traps': [
            'US Census "Portugal / Western Islands / Fayal" Trap: 19th-century US records frequently list Azoreans as born in "Western Islands", "Fayal", or "St. Michaels" rather than Portugal.',
            'Azorean Surname Swaps & Alcunhas: Early US immigrants sometimes adopted their mother\'s surname, a maternal devotional name ("Machado" vs "Mello" vs "da Rosa"), or Anglicized (`Pereira` -> `Perry`, `Silveira` -> `Silver/Sylvia`, `Correia` -> `Corey`, `Oliveira` -> `Oliver`, `Freitas` -> `Fraytas`).',
        ],
    },
    'madeira': {
        'region_label': 'Madeira & Porto Santo (Arquipélago da Madeira)',
        'civil_registration_start': '1911-04-01 (Portuguese Registo Civil)',
        'record_classes': [
            {
                'record_class': 'ABM — Arquivo e Biblioteca da Madeira (arquivo-abm.madeira.gov.pt)',
                'status': 'DOCUMENTED',
                'where': 'https://arquivo-abm.madeira.gov.pt (FREE, deeply indexed online portal with transcribed names + attached parish register & passport images!).',
                'power_features': [
                    'One of the world\'s finest indexed regional archives: searchable by personal name across Baptismos, Casamentos, Óbitos, Passaportes, Róis de Confessados, and Wills!',
                    'Directly bridges 19th-century Madeiran emigrants to their exact freguesia (Funchal, Câmara de Lobos, Ponta do Sol, Calheta, Machico, Santa Cruz, Santana, Porto Santo).',
                ],
            },
            {
                'record_class': 'Madeiran Global Diaspora Bridge (Hawaii, Guyana, Trinidad, Brazil, Venezuela, South Africa)',
                'status': 'DOCUMENTED',
                'where': 'ABM Passaportes & Emigrant Indexes + Hawaii State Archives Portuguese Immigration Cards + UK Colonial/Guyana (Demerara) & Trinidad Presbyterian/Catholic registers + South Africa Cape Archives.',
                'power_features': [
                    '1846–1850s religious & famine emigration sent thousands of Madeirans (including Dr. Robert Reid Kalley\'s Protestant converts!) to Trinidad, British Guiana (Demerara), Antigua, St. Kitts, and Illinois (Jacksonville/Springfield)!',
                    '1878–1913 Hawaii contract labor ships (*Priscilla*, *Ravenscrag*, *Thomas Bell*, *Monarch*) carried thousands from Madeira & São Miguel.',
                ],
            },
        ],
        'critical_traps': [
            '1846–1853 Protestant Madeiran Refugees: If Madeiran ancestors settled in Trinidad, Guyana, or Jacksonville/Springfield Illinois, search BOTH Catholic Madeira parish baptisms (pre-1846) and Dr. Kalley\'s Free Church of Scotland/Presbyterian refugee rolls!',
            'Hawaii Anglophone Spellings: Watch `Gouveia` -> `Goveia`, `Câmara` -> `Camara`, `Fernandes` -> `Fernandez`, `Jardim` -> `Jardine`, `Pestana`, `Freitas`, `De Ponte`.',
        ],
    },
}

DIASPORA_BRIDGES = {
    'brazil': 'Brazil Bridge: Pair Portuguese/Galician/Spanish Passaportes (Arquivos Distritais, CCA, ABM) with Brazil Museu da Imigração (São Paulo Hospedaria dos Imigrantes), Arquivo Nacional (Rio — Entrada de Estrangeiros / RNE), and 1748–1756 Azorean "Casais" settlements in Santa Catarina & Rio Grande do Sul.',
    'us-new-england': 'US New England Bridge: Pair Azores CCA & Madeira ABM Passaportes with New Bedford/Fall River/Providence/Boston manifests, Naturalization Declarations (often naming exact freguesia + ship!), and US Portuguese-language newspapers (Diário de Notícias, A Alvorada).',
    'california': 'California Bridge: Pair Azores CCA (especially Pico, Faial, São Jorge, Terceira, Flores, São Miguel) & Mainland Passaportes with California county naturalizations, Portuguese fraternal societies (UPEC, IDES, SPRSI), and whaling crew lists.',
    'hawaii': 'Hawaii Bridge (1878–1913): Pair Madeira ABM & Azores CCA Passaportes with Hawaii State Archives Immigration Cards (Portuguese contract ships: Priscilla 1878, Ravenscrag 1879, Thomas Bell, etc.) and Honolulu/Hilo Catholic parish books.',
    'cuba': 'Cuba Bridge: Pair Canary Islands, Galicia, Asturias, Catalonia & Santander records with Spanish consular "Registro de Nacionalidad", Cuban church/civil acts, and Havana passenger lists ("Lista de Pasajeros").',
    'argentina': 'Argentina Bridge: Pair Galicia, Basque, Catalonia, Andalusia & Castile records with Buenos Aires arrival databases (CEMLA — note CAPTCHA on web UI), 1869/1895 censuses, and Spanish mutual-aid societies (Centro Gallego / Laurak Bat).',
    'venezuela': 'Venezuela Bridge: Pair Canary Islands, Madeira (ABM) & Galicia 20th-c. passports/consular files with Venezuelan Registro Civil & DIEX/SAIME naturalizations.',
    'caribbean': 'Caribbean Bridge (Trinidad, Guyana, Antigua, Puerto Rico, DR): For 1846–50s Madeiran migration to Guyana/Trinidad, pair ABM Madeira Passaportes with Trinidad/Demerara estate & Presbyterian/Catholic registers; for Puerto Rico/DR, pair Canary Islands & Andalusia.',
    'south-africa': 'South Africa Bridge: Pair Madeira ABM Passaportes (especially 20th-c. market-gardening/fishing families) with Cape/Transvaal immigration files.',
}


def _year_routing_notes(year: int | None, region: str) -> list[str]:
    if year is None:
        return []
    notes = []
    if year < 1563:
        notes.append(f'{year}: Pre-Council of Trent — surviving parish registers are rare (a few start ~1510s–1540s in Spain/Portugal); rely on royal charters, noble "tombos", and early municipal/notarial archives.')
    elif year < 1749:
        notes.append(f'{year}: Early modern parish era — search Catholic Baptisms/Marriages/Burials, "Habilitações do Santo Ofício" (Portugal), "Pasajeros a Indias" (Spain, 1509+), and "Pleitos de Hidalguía" (Valladolid/Granada).')
    elif year <= 1790:
        notes.append(f'{year}: Prime window for Castilian **Catastro de Ensenada** (1749–1756 complete household census!), Pasajeros a Indias (through 1790), parish Róis de Confessados, and 1748–1756 Azorean emigration to Southern Brazil.')
    elif year < 1871:
        notes.append(f'{year}: Pre-civil registration in BOTH Spain (starts 1871) and Portugal (starts 1911) — rely on Catholic parish registers, Róis de Confessados, Spanish Quintas military drafts, and Portuguese Livros de Passaportes (1835+).')
    elif year < 1911:
        notes.append(f'{year}: CRITICAL DIVERGENCE — Spain HAS mandatory nationwide **Registro Civil (1871+)**, whereas Portugal STILL relies on **Catholic parish registers (until 1911)** + Passaportes + Róis de Confessados!')
    else:
        notes.append(f'{year}: Civil registration active in BOTH Spain (1871+) and Portugal (1911+) — request civil birth acts for "averbamentos / notas marginales" (marriages & deaths), while remembering ~100-year privacy closures on online births.')
    return notes


def _surname_routing_notes(surname: str) -> list[str]:
    s = surname.strip()
    if not s:
        return []
    norm = normalize_token(s)
    notes = [
        f'Check Spanish (-ez: Rodríguez, Fernández, López, Martínez) vs. Portuguese/Galician (-es: Rodrigues, Fernandes, Lopes, Martins) patronymic spelling variants, plus b/v, s/ss/z/ç, and x/j/g shifts.'
    ]
    if any(norm.startswith(p) or p in norm for p in ('etx', 'ech', 'zabal', 'mendi', 'agui', 'goiko', 'urri', 'azk', 'ibarr')):
        notes.append(f'Basque-patterned surname ({s}): check Bizkaia/Gipuzkoa/Navarre "caserío" (baserri) house-name attachment and DOKUKLIK / AHEB hidalguía universal records.')
    if any(w in norm for w in ('jesus', 'conceicao', 'espirito santo', 'cruz', 'anjos', 'neves', 'rosario')):
        notes.append(f'Devotional Portuguese surname ({s}): very common across Continental Portugal, Azores, and Madeira; prioritize exact parish/freguesia & 4-grandparent linkage over surname-alone matching.')
    notes.append('ANTI-MYTH CHECK: Never treat any Spanish or Portuguese surname as proof of Sephardic/Converso ancestry or noble coat-of-arms entitlement without primary parish/notarial/Inquisition linkage.')
    return notes


def cmd_route_iberia(args: argparse.Namespace) -> dict:
    region = args.region
    if region == 'all':
        selected = IBERIAN_PLAYBOOKS
    else:
        selected = {region: IBERIAN_PLAYBOOKS[region]}

    return {
        'region_requested': region,
        'filters': {
            'year': args.year,
            'surname': args.surname or None,
            'province_or_island': args.province_or_island or None,
            'diaspora': args.diaspora or None,
        },
        'targeted_guidance': {
            'timeline_guidance': _year_routing_notes(args.year, region),
            'surname_guidance': _surname_routing_notes(args.surname) if args.surname else [],
            'diaspora_bridge': DIASPORA_BRIDGES.get(args.diaspora) if args.diaspora else None,
        },
        'playbooks': selected,
    }


# =============================================================================
# Output Writer & Argument Parser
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
        description='Iberian (Spanish & Portuguese) & Atlantic Island Genealogy CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. pt-geo
    p_geo = sub.add_parser(
        'pt-geo',
        help='Resolve Portuguese freguesias, municipios & distritos/ilhas (json.geoapi.pt)',
    )
    grp_geo = p_geo.add_mutually_exclusive_group(required=True)
    grp_geo.add_argument('--freguesia', help='Freguesia (parish) name, e.g. "Madalena", "Sé", "Ribeira Grande"')
    grp_geo.add_argument('--municipio', help='Municipio/Concelho name, e.g. "Braga", "Ponta Delgada", "Funchal"')
    grp_geo.add_argument('--distrito', help='Distrito or Island name, e.g. "Braga", "Ilha de São Miguel", "Ilha da Madeira"')
    p_geo.add_argument('--limit', type=int, default=15, help='Max results for freguesia matches (default 15)')
    p_geo.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. wikidata-iberia
    p_wd = sub.add_parser(
        'wikidata-iberia',
        help='Resolve Iberian parishes/municipios/places & historical persons via Wikidata API',
    )
    p_wd.add_argument('--query', required=True, help='Place or person name, e.g. "Ribadavia", "Angra do Heroísmo", "Cervantes"')
    p_wd.add_argument('--kind', default='any', choices=['any', 'place', 'person'], help='Filter entity type (default any)')
    p_wd.add_argument('--country', default='any', choices=['any', 'spain', 'portugal'], help='Filter country (default any)')
    p_wd.add_argument('--language', default='es', choices=['es', 'pt', 'gl', 'ca', 'eu', 'en'], help='Primary search language (default es)')
    p_wd.add_argument('--limit', type=int, default=5, help='Max results (1-15, default 5)')
    p_wd.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. europeana-iberia
    p_eu = sub.add_parser(
        'europeana-iberia',
        help='Search Spain & Portugal digitized archival records via Europeana API v2',
    )
    p_eu.add_argument('--query', required=True, help='Search terms, e.g. "genealogia", "hidalguia", "bautismos"')
    p_eu.add_argument('--country', default='both', choices=['spain', 'portugal', 'both'], help='Country facet (default both)')
    p_eu.add_argument('--media-type', default='ALL', choices=['ALL', 'TEXT', 'IMAGE'], help='Europeana TYPE filter (default ALL)')
    p_eu.add_argument('--rows', type=int, default=10, help='Max items (1-50, default 10)')
    p_eu.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. arquivo-pt
    p_arq = sub.add_parser(
        'arquivo-pt',
        help='Search Arquivo.pt Portuguese web archive for parish & diaspora heritage',
    )
    p_arq.add_argument('--query', required=True, help='Search query, e.g. "genealogia Açores" or "passaportes Madeira"')
    p_arq.add_argument('--from-year', type=int, default=None, help='Optional start year (e.g. 1996)')
    p_arq.add_argument('--to-year', type=int, default=None, help='Optional end year (e.g. 2024)')
    p_arq.add_argument('--site-search', default='', help='Optional domain filter, e.g. "tombo.pt" or "madeira.gov.pt"')
    p_arq.add_argument('--limit', type=int, default=10, help='Max items (1-50, default 10)')
    p_arq.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. ia-iberian
    p_ia = sub.add_parser(
        'ia-iberian',
        help='Search Internet Archive for Iberian genealogies, nobiliarios & provincial histories',
    )
    p_ia.add_argument('--query', required=True, help='Search keywords, e.g. "nobiliario" or "Diccionario geografico Madoz"')
    p_ia.add_argument('--country', default='both', choices=['spain', 'portugal', 'both'], help='Geographic scope (default both)')
    p_ia.add_argument('--rows', type=int, default=10, help='Max items (1-50, default 10)')
    p_ia.add_argument('--page', type=int, default=1, help='Result page (default 1)')
    p_ia.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 6. decode-iberian-manuscript
    p_dec = sub.add_parser(
        'decode-iberian-manuscript',
        help='Deterministic 55+ term Iberian paleography, abbreviation & month-trap decoder',
    )
    grp_dec = p_dec.add_mutually_exclusive_group(required=True)
    grp_dec.add_argument('--text', help='Manuscript transcript snippet to decode and audit')
    grp_dec.add_argument('--lookup', help='Look up a specific abbreviation or legal term (e.g. "Xptobal", "7bre", "digo", "exposto")')
    grp_dec.add_argument('--list-all', action='store_true', help='Export the complete 55+ term Iberian paleography glossary')
    p_dec.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 7. route-iberia
    p_rt = sub.add_parser(
        'route-iberia',
        help='Route Peninsular Spain, Canary Islands, Basque/Catalan/Galician, Portugal, Azores & Madeira archives',
    )
    p_rt.add_argument(
        '--region',
        required=True,
        choices=['spain-peninsular', 'canary-islands', 'basque-catalan-galician', 'portugal-continental', 'azores', 'madeira', 'all'],
        help='Iberian / Atlantic archive region',
    )
    p_rt.add_argument('--year', type=int, default=None, help='Optional event year for civil-vs-parish timeline routing')
    p_rt.add_argument('--surname', default='', help='Optional surname for orthographic/Basque/devotional guidance')
    p_rt.add_argument('--province-or-island', default='', help='Optional Spanish province or Portuguese district/island')
    p_rt.add_argument(
        '--diaspora',
        default='',
        choices=['', 'brazil', 'us-new-england', 'california', 'hawaii', 'cuba', 'argentina', 'venezuela', 'caribbean', 'south-africa'],
        help='Optional diaspora destination bridge',
    )
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'pt-geo':
            data = cmd_pt_geo(args)
        elif args.command == 'wikidata-iberia':
            data = cmd_wikidata_iberia(args)
        elif args.command == 'europeana-iberia':
            data = cmd_europeana_iberia(args)
        elif args.command == 'arquivo-pt':
            data = cmd_arquivo_pt(args)
        elif args.command == 'ia-iberian':
            data = cmd_ia_iberian(args)
        elif args.command == 'decode-iberian-manuscript':
            data = cmd_decode_iberian_manuscript(args)
        elif args.command == 'route-iberia':
            data = cmd_route_iberia(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
