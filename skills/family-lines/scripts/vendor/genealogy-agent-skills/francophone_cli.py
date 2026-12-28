#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for French, Belgian & Francophone Diaspora Genealogy.

Subcommands:
  insee-deaths       Query live MatchID INSEE French Death Index API (1970-present, 27M+ records)
  communes           Query live French Government GeoAPI for communes, INSEE codes & merged communes
  republican-date    Exact bidirectional French Republican <-> Gregorian converter (An I - An XIV)
  route-francophone  Route France (AD/ANOM), Belgium, Quebec/Acadia (dit-names), Romandy & Huguenots

Uses cross-process fcntl 1 req/s rate limiting (/tmp/francophone_ratelimit.lock) on all HTTP calls
and writes structured UTF-8 JSON to --output.
"""

from __future__ import annotations

import argparse
import datetime as dt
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

LOCK_FILE = '/tmp/francophone_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'Mozilla/5.0 (compatible; GenealogyFrancophoneCLI/1.0; '
    '+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

MATCHID_SEARCH_URL = 'https://deces.matchid.io/deces/api/v1/search'
GEOAPI_COMMUNES_URL = 'https://geo.api.gouv.fr/communes'
GEOAPI_MERGED_URL = 'https://geo.api.gouv.fr/communes_associees_deleguees'

# =============================================================================
# French Republican Calendar (22 Sep 1792 / 1 Vendemiaire An I - 31 Dec 1805 / 10 Nivose An XIV)
# Historical astronomical equinox leap years (Annees sextiles): An III, An VII, An XI.
# =============================================================================
REP_EPOCH = dt.date(1792, 9, 22)
REP_END_GREGORIAN = dt.date(1805, 12, 31)
REP_LEAP_YEARS = {3, 7, 11}

ROMAN_YEARS = {
    1: 'I', 2: 'II', 3: 'III', 4: 'IV', 5: 'V',
    6: 'VI', 7: 'VII', 8: 'VIII', 9: 'IX', 10: 'X',
    11: 'XI', 12: 'XII', 13: 'XIII', 14: 'XIV',
}
ROMAN_TO_INT = {v: k for k, v in ROMAN_YEARS.items()}

REP_MONTHS = [
    (1, 'Vendémiaire', 'vendemiaire', 'Autumn (Vintage)'),
    (2, 'Brumaire', 'brumaire', 'Autumn (Fog)'),
    (3, 'Frimaire', 'frimaire', 'Autumn (Frost)'),
    (4, 'Nivôse', 'nivose', 'Winter (Snow)'),
    (5, 'Pluviôse', 'pluviose', 'Winter (Rain)'),
    (6, 'Ventôse', 'ventose', 'Winter (Wind)'),
    (7, 'Germinal', 'germinal', 'Spring (Germination)'),
    (8, 'Floréal', 'floreal', 'Spring (Flower)'),
    (9, 'Prairial', 'prairial', 'Spring (Meadow)'),
    (10, 'Messidor', 'messidor', 'Summer (Harvest)'),
    (11, 'Thermidor', 'thermidor', 'Summer (Heat)'),
    (12, 'Fructidor', 'fructidor', 'Summer (Fruit)'),
    (13, 'Jours Complémentaires (Sansculottides)', 'jours complementaires', 'Complementary Epagomenal Days'),
]

SANSCULOTTIDES_NAMES = {
    1: 'Jour de la Vertu',
    2: 'Jour du Génie',
    3: 'Jour du Travail',
    4: "Jour de l'Opinion",
    5: 'Jour des Récompenses',
    6: 'Jour de la Révolution',
}


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize('NFKD', text)
    return ''.join(ch for ch in nfkd if not unicodedata.combining(ch))


def is_rep_leap_year(rep_year: int) -> bool:
    return rep_year in REP_LEAP_YEARS


def rep_year_length(rep_year: int) -> int:
    return 366 if is_rep_leap_year(rep_year) else 365


def rep_to_gregorian(rep_year: int, month: int, day: int) -> dt.date:
    if not (1 <= rep_year <= 14):
        raise ValueError(f'Republican year must be between 1 (An I) and 14 (An XIV); got {rep_year}.')
    if not (1 <= month <= 13):
        raise ValueError(f'Republican month must be 1..13; got {month}.')
    if month <= 12:
        if not (1 <= day <= 30):
            raise ValueError(f'Month {month} ({REP_MONTHS[month - 1][1]}) has days 1..30; got {day}.')
    else:
        max_comp = 6 if is_rep_leap_year(rep_year) else 5
        if not (1 <= day <= max_comp):
            raise ValueError(
                f'An {ROMAN_YEARS[rep_year]} has {max_comp} Jours Complémentaires; got day {day}.'
            )

    offset = sum(rep_year_length(y) for y in range(1, rep_year))
    offset += (month - 1) * 30 + (day - 1)
    gdate = REP_EPOCH + dt.timedelta(days=offset)
    if gdate > REP_END_GREGORIAN:
        raise ValueError(
            f'Date falls after 10 Nivôse An XIV (1805-12-31), when the Republican calendar was abolished: {gdate.isoformat()}.'
        )
    return gdate


def gregorian_to_rep(gdate: dt.date) -> dict:
    if gdate < REP_EPOCH or gdate > REP_END_GREGORIAN:
        raise ValueError(
            f'Gregorian date {gdate.isoformat()} is outside the official Republican Calendar window '
            f'({REP_EPOCH.isoformat()} to {REP_END_GREGORIAN.isoformat()}).'
        )
    remaining = (gdate - REP_EPOCH).days
    rep_year = 1
    while rep_year <= 14:
        ylen = rep_year_length(rep_year)
        if remaining < ylen:
            break
        remaining -= ylen
        rep_year += 1

    month = (remaining // 30) + 1
    day = (remaining % 30) + 1
    roman = ROMAN_YEARS[rep_year]
    m_num, m_french, _, m_season = REP_MONTHS[month - 1]
    comp_name = SANSCULOTTIDES_NAMES.get(day) if month == 13 else None
    day_str = '1er' if day == 1 else str(day)
    if month == 13:
        formatted = f'{day_str} Jour Complémentaire ({comp_name}) An {roman}'
    else:
        formatted = f'{day_str} {m_french} An {roman}'

    return {
        'gregorian_date': gdate.isoformat(),
        'weekday_en': gdate.strftime('%A'),
        'republican_formatted': formatted,
        'republican_year': rep_year,
        'republican_year_roman': f'An {roman}',
        'is_annee_sextile': is_rep_leap_year(rep_year),
        'month_number': m_num,
        'month_name': m_french,
        'season': m_season,
        'day': day,
        'complementary_day_name': comp_name,
    }


def parse_republican_string(raw: str) -> tuple[int, int, int]:
    cleaned = strip_accents(raw.strip()).lower()
    cleaned = re.sub(r'\s+', ' ', cleaned)

    # Extract year at end: "an viii", "an 8", or trailing roman/digits
    ymatch = re.search(r'(?:\ban\s+)([ivx]+|\d{1,2})\b\s*$', cleaned)
    if not ymatch:
        raise ValueError(f'Could not parse Republican year ("An I".."An XIV") in: {raw!r}')
    y_tok = ymatch.group(1).upper()
    if y_tok.isdigit():
        rep_year = int(y_tok)
    elif y_tok in ROMAN_TO_INT:
        rep_year = ROMAN_TO_INT[y_tok]
    else:
        raise ValueError(f'Invalid Republican year token {y_tok!r}; expected I..XIV or 1..14.')

    head = cleaned[:ymatch.start()].strip()

    # Check named Sansculottides without explicit number, e.g. "Jour de la Revolution An VII"
    for comp_day, cname in SANSCULOTTIDES_NAMES.items():
        if strip_accents(cname).lower() in head:
            return rep_year, 13, comp_day

    dmatch = re.match(r'^(\d{1,2})(?:er|e|eme)?\s+(.+)$', head)
    if not dmatch:
        raise ValueError(f'Could not parse day and month in: {raw!r}')
    day = int(dmatch.group(1))
    m_tok = dmatch.group(2).strip()

    month_aliases = {
        'vendemiaire': 1, 'brumaire': 2, 'frimaire': 3,
        'nivose': 4, 'pluviose': 5, 'ventose': 6,
        'germinal': 7, 'floreal': 8, 'prairial': 9,
        'messidor': 10, 'thermidor': 11, 'fructidor': 12,
        'sansculottide': 13, 'sansculottides': 13,
        'sans-culottide': 13, 'sans-culottides': 13,
        'jour complementaire': 13, 'jours complementaires': 13,
        'complementaire': 13, 'complementaires': 13,
    }
    month = month_aliases.get(m_tok)
    if month is None:
        for alias, mnum in month_aliases.items():
            if m_tok.startswith(alias):
                month = mnum
                break
    if month is None:
        raise ValueError(f'Unrecognized Republican month {m_tok!r} in: {raw!r}')
    return rep_year, month, day


def cmd_republican_date(args: argparse.Namespace) -> dict:
    benchmarks = [
        ('1 Vendémiaire An I', '1792-09-22'),
        ('14 Thermidor An VII', '1799-08-01'),
        ('18 Brumaire An VIII', '1799-11-09'),
        ('10 Nivôse An XIV', '1805-12-31'),
    ]
    if args.benchmark:
        checks = []
        for rep_str, expected_iso in benchmarks:
            ry, rm, rd = parse_republican_string(rep_str)
            g_actual = rep_to_gregorian(ry, rm, rd).isoformat()
            rev = gregorian_to_rep(dt.date.fromisoformat(expected_iso))
            assert g_actual == expected_iso, f'Forward mismatch for {rep_str}: {g_actual} != {expected_iso}'
            assert (rev['republican_year'], rev['month_number'], rev['day']) == (ry, rm, rd), (
                f'Reverse mismatch for {expected_iso}: {rev}'
            )
            checks.append({
                'input_republican': rep_str,
                'expected_gregorian': expected_iso,
                'computed_gregorian': g_actual,
                'roundtrip_republican': rev['republican_formatted'],
                'is_annee_sextile': rev['is_annee_sextile'],
                'passed': True,
            })
        # Also verify the 3 historical leap years (An III, An VII, An XI) have 6 Jours Complementaires
        leap_checks = []
        for ly in (3, 7, 11):
            d6 = rep_to_gregorian(ly, 13, 6)
            next_ny = rep_to_gregorian(ly + 1, 1, 1)
            assert (next_ny - d6).days == 1
            leap_checks.append({
                'year': f'An {ROMAN_YEARS[ly]}',
                '6e_jour_complementaire': d6.isoformat(),
                'next_1_vendemiaire': next_ny.isoformat(),
                'passed': True,
            })
        return {
            'mode': 'benchmark_verification',
            'window': {'start': '1792-09-22 (1 Vendémiaire An I)', 'end': '1805-12-31 (10 Nivôse An XIV)'},
            'historical_leap_years': [f'An {ROMAN_YEARS[y]}' for y in sorted(REP_LEAP_YEARS)],
            'benchmark_assertions': checks,
            'leap_year_assertions': leap_checks,
            'all_passed': True,
        }

    if args.gregorian:
        gdate = dt.date.fromisoformat(args.gregorian.strip())
        res = gregorian_to_rep(gdate)
        res['mode'] = 'gregorian_to_republican'
        return res

    if args.republican:
        ry, rm, rd = parse_republican_string(args.republican)
        gdate = rep_to_gregorian(ry, rm, rd)
        res = gregorian_to_rep(gdate)
        res['mode'] = 'republican_to_gregorian'
        res['input_republican'] = args.republican
        return res

    raise ValueError('Provide one of --gregorian YYYY-MM-DD, --republican "18 Brumaire An VIII", or --benchmark.')


# =============================================================================
# Cross-Process Rate-Limited HTTP Client (1 req/s via fcntl)
# =============================================================================
class RateLimitError(Exception):
    """Raised when upstream API persistently returns HTTP 429."""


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


def rate_limited_request_json(
    url: str,
    method: str = 'GET',
    payload: dict | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> dict | list:
    body_bytes = json.dumps(payload).encode('utf-8') if payload is not None else None
    for attempt in range(retries):
        _acquire_rate_limit_slot()
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
        }
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib_request.Request(url, data=body_bytes, headers=headers, method=method)
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8', errors='replace'))
        except urllib_error.HTTPError as exc:
            if exc.code == 429 and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            if exc.code >= 500 and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:800]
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
# Subcommand 1: MatchID INSEE French Death Index API (1970-present, 27M+ records)
# =============================================================================
def _normalize_matchid_date(val: str) -> str:
    s = val.strip()
    if not s:
        return ''
    if re.fullmatch(r'\d{4}', s):
        return f'{s}-{s}'
    if re.fullmatch(r'\d{4}-\d{4}', s):
        return s
    m_iso = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m_iso:
        return f'{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}'
    if re.fullmatch(r'\d{2}/\d{2}/\d{4}', s):
        return s
    raise ValueError(
        f'Invalid date filter {val!r}; expected YYYY, YYYY-YYYY, YYYY-MM-DD, or DD/MM/YYYY.'
    )


def _format_insee_yyyymmdd(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if re.fullmatch(r'\d{8}', s):
        return f'{s[0:4]}-{s[4:6]}-{s[6:8]}'
    return s


def _department_portal_hint(dept_code: str | None) -> str:
    if not dept_code:
        return 'If born in France >100 years ago, search the birth department Archives Départementales (FranceArchives).'
    if dept_code == '75':
        return (
            'Dept 75 (Paris): Archives de Paris (archives.paris.fr). Pre-1860 registers burned in 1871 '
            '(check Actes Reconstitués & Minutier Central).'
        )
    if dept_code in {'57', '67', '68'}:
        return (
            f'Dept {dept_code} (Alsace-Moselle): 1871-1918 civil records are German Standesamt registers '
            '(often Kurrent script); check 1871 Optants lists.'
        )
    if dept_code in {'971', '972', '973', '974', '976', '99'}:
        return (
            f'Code {dept_code} (Overseas / Foreign-born): Check ANOM (anom.archivesnationales.culture.gouv.fr) '
            'or Nantes Service Central d\'État Civil (MAE) for French citizens born abroad/former colonies.'
        )
    return (
        f'Dept {dept_code}: Search Archives Départementales ({dept_code}) Tables Décennales & État Civil '
        '(births >100 yrs online), or request Acte de Naissance intégral with Mentions Marginales from the birth mairie.'
    )


def cmd_insee_deaths(args: argparse.Namespace) -> dict:
    payload: dict[str, object] = {'size': min(max(args.limit, 1), 100)}
    if args.query:
        payload['q'] = args.query.strip()
    if args.last_name:
        payload['lastName'] = args.last_name.strip()
    if args.first_name:
        payload['firstName'] = args.first_name.strip()
    if args.birth_date:
        payload['birthDate'] = _normalize_matchid_date(args.birth_date)
    if args.death_date:
        payload['deathDate'] = _normalize_matchid_date(args.death_date)
    if args.birth_city:
        payload['birthCity'] = args.birth_city.strip()
    if args.death_city:
        payload['deathCity'] = args.death_city.strip()
    if args.sex:
        payload['sex'] = args.sex.upper()
    if args.exact:
        payload['fuzzy'] = 'false'

    if not any(k in payload for k in ('q', 'lastName', 'firstName')):
        raise ValueError('Provide at least --last-name, --first-name, or --query.')

    raw = rate_limited_request_json(MATCHID_SEARCH_URL, method='POST', payload=payload)
    resp = raw.get('response', {}) if isinstance(raw, dict) else {}
    persons = resp.get('persons') or []

    records = []
    for p in persons[:payload['size']]:
        name_obj = p.get('name') or {}
        birth = p.get('birth') or {}
        b_loc = birth.get('location') or {}
        death = p.get('death') or {}
        d_loc = death.get('location') or {}
        b_dept = b_loc.get('departmentCode')
        b_country_code = b_loc.get('countryCode')
        records.append({
            'matchid_id': p.get('id'),
            'last_name': name_obj.get('last'),
            'first_names': name_obj.get('first') or [],
            'sex': p.get('sex'),
            'birth_date_iso': _format_insee_yyyymmdd(birth.get('date')),
            'birth_city': b_loc.get('city'),
            'birth_insee_code': b_loc.get('code'),
            'birth_insee_history': b_loc.get('codeHistory'),
            'birth_department': b_dept,
            'birth_country': b_loc.get('country'),
            'death_date_iso': _format_insee_yyyymmdd(death.get('date')),
            'death_age': death.get('age'),
            'death_certificate_id': death.get('certificateId'),
            'death_city': d_loc.get('city'),
            'death_insee_code': d_loc.get('code'),
            'death_department': d_loc.get('departmentCode'),
            'death_country': d_loc.get('country'),
            'insee_source_file': p.get('source'),
            'insee_source_line': p.get('sourceLine'),
            'match_score': p.get('score'),
            'links': p.get('links') or {},
            'genealogical_next_steps': _department_portal_hint(
                b_dept if b_country_code == 'FRA' else ('99' if b_country_code and b_country_code != 'FRA' else b_dept)
            ),
        })

    return {
        'archive': 'MatchID INSEE French Death Index (Fichier des personnes décédées, 1970-present)',
        'endpoint': MATCHID_SEARCH_URL,
        'query_payload': payload,
        'total_matches': resp.get('total', len(records)),
        'returned': len(records),
        'notes': [
            'INSEE death records omit parents\' names; use birth_date_iso + birth_insee_code to pull the birth certificate (Acte de naissance intégral) which DOES name both parents and carries Mentions Marginales.',
            'French birth acts are public in Archives Départementales after 100 years (or via mairie/service-public.fr with proof of lineage or deceased status).',
        ],
        'records': records,
    }


# =============================================================================
# Subcommand 2: French GeoAPI Communes & Merged Historical Communes
# =============================================================================
def cmd_communes(args: argparse.Namespace) -> dict:
    limit = min(max(args.limit, 1), 50)
    params: dict[str, str] = {
        'fields': 'nom,code,codesPostaux,siren,codeDepartement,departement,codeRegion,region,population,centre',
        'limit': str(limit),
    }
    if args.name:
        params['nom'] = args.name.strip()
        params['boost'] = 'population'
    if args.code:
        params['code'] = args.code.strip()
    if args.postal:
        params['codePostal'] = args.postal.strip()
    if args.dept:
        params['codeDepartement'] = args.dept.strip().upper()

    if not any(k in params for k in ('nom', 'code', 'codePostal', 'codeDepartement')):
        raise ValueError('Provide at least one of --name, --code (INSEE), --postal, or --dept.')

    url = GEOAPI_COMMUNES_URL + '?' + urllib_parse.urlencode(params)
    raw_communes = rate_limited_request_json(url, method='GET')
    communes_out = []
    for c in raw_communes[:limit]:
        dept_obj = c.get('departement') or {}
        reg_obj = c.get('region') or {}
        dcode = c.get('codeDepartement') or dept_obj.get('code')
        communes_out.append({
            'name': c.get('nom'),
            'insee_code': c.get('code'),
            'postal_codes': c.get('codesPostaux') or [],
            'department_code': dcode,
            'department_name': dept_obj.get('nom'),
            'region_code': c.get('codeRegion') or reg_obj.get('code'),
            'region_name': reg_obj.get('nom'),
            'population': c.get('population'),
            'coordinates_lon_lat': (c.get('centre') or {}).get('coordinates'),
            'archives_departementales_guidance': _department_portal_hint(dcode),
        })

    merged_out = []
    merged_url = None
    if not args.no_merged and any(k in params for k in ('nom', 'code', 'codeDepartement')):
        m_params: dict[str, str] = {'fields': 'nom,code,chefLieu,type,codeDepartement'}
        if args.name:
            m_params['nom'] = args.name.strip()
        if args.code:
            m_params['code'] = args.code.strip()
        if args.dept:
            m_params['codeDepartement'] = args.dept.strip().upper()
        merged_url = GEOAPI_MERGED_URL + '?' + urllib_parse.urlencode(m_params)
        raw_merged = rate_limited_request_json(merged_url, method='GET')
        for m in raw_merged[:limit]:
            merged_out.append({
                'former_or_associated_name': m.get('nom'),
                'historical_insee_code': m.get('code'),
                'status_type': m.get('type'),
                'parent_chef_lieu_insee': m.get('chefLieu'),
                'department_code': m.get('codeDepartement'),
                'genealogy_warning': (
                    'Historical État Civil (1792+) and BMS parish books before the merger are indexed '
                    'under this former commune name, NOT only the modern commune nouvelle!'
                ),
            })

    return {
        'archive': 'French Government GeoAPI (geo.api.gouv.fr)',
        'communes_query_url': url,
        'merged_communes_query_url': merged_url,
        'communes_returned': len(communes_out),
        'communes': communes_out,
        'associated_or_delegated_communes_returned': len(merged_out),
        'associated_or_delegated_communes': merged_out,
    }


# =============================================================================
# Subcommand 4: Deterministic Francophone Regional & Diaspora Router
# =============================================================================
FRANCOPHONE_PLAYBOOKS = {
    'france': {
        'region_label': 'Metropolitan France & Overseas Territories (DOM-TOM / Former Colonies)',
        'record_classes': [
            {
                'record_class': 'État Civil (Civil Births, Marriages, Deaths — 20 Sep 1792 to present)',
                'status': 'VERIFIED/DOCUMENTED',
                'where': 'Free online at each department\'s Archives Départementales (AD) portal; post-1925 births via mairie / service-public.fr.',
                'power_features': [
                    'Tables Décennales (1802 / An XI onward): 10-year alphabetical surname indexes by commune — ALWAYS check these first before paging register images!',
                    'Mentions Marginales (margin annotations on birth acts): Marriage date/spouse annotated since 17 Aug 1897; death date/place annotated since 29 Mar 1945; also divorce/PACS/adoption.',
                    '1792–1805 (An I – 10 Nivôse An XIV) entries use the French Republican Calendar — convert with `republican-date`.',
                ],
            },
            {
                'record_class': 'Registres Paroissiaux / BMS (Baptêmes, Mariages, Sépultures — pre-20 Sep 1792)',
                'status': 'DOCUMENTED',
                'where': 'Archives Départementales (AD) online portals (series E-dépôt / 5 Mi / 3 E).',
                'power_features': [
                    'Mandated by Ordonnance de Villers-Cotterêts (1539, French language) and tightened by Code Louis (1667, dual copies).',
                    'Marriage acts regularly name both sets of parents and prior spouses; godparents (parrain/marraine) are typically uncles, aunts, or grandparents.',
                ],
            },
            {
                'record_class': 'Registres Matricules Militaires (Series 1 R / R — male cohorts age 20–46)',
                'status': 'DOCUMENTED',
                'where': 'Grand Mémorial (culture.gouv.fr) & Archives Départementales (public ~120 years after birth).',
                'power_features': [
                    'Lists parents\' full names, birthplace, occupation, literacy, exact physical description (height, hair, eyes, scars), AND every change of address from age 20 to 46!',
                    'Crucial when a brother disappeared from home village — his military fiche traces where he moved across France or abroad.',
                ],
            },
            {
                'record_class': 'Recensements de Population (1836–1936 quinquennial censuses)',
                'status': 'DOCUMENTED',
                'where': 'Archives Départementales (Series 6 M) — free online.',
                'power_features': [
                    'Taken every 5 years 1836–1936 (except 1872 instead of 1871; 1916 skipped due to WWI). 1921–1936 censuses often record exact birthplace and nationality.',
                ],
            },
            {
                'record_class': 'Actes Notariés, Enregistrement (TSA) & ANOM Overseas Archives',
                'status': 'DOCUMENTED',
                'where': 'AD Series 3 Q (Tables des successions et absences — estate/death indexes 1791–1968), Series 3 E (notaries), and ANOM (anom.archivesnationales.culture.gouv.fr).',
                'power_features': [
                    'ANOM holds Algeria (1830–1962), French Caribbean/Reunion/Guyana, Pondicherry, Indochina, and Bagne penal registers.',
                ],
            },
        ],
        'critical_traps': [
            'Paris (75) 1871 Commune Fire: Pre-1860 Paris État Civil burned! Check Actes Reconstitués (~1/3 rebuilt), Paris Catholic parish reconstitutions, and Minutier Central notarial contracts.',
            'Alsace-Moselle (57, 67, 68): Annexed by Germany 1871–1918 — civil registers are German Standesamt acts in Kurrent/Sütterlin script; check 1871 Optants lists if family left for France.',
            'Merged Communes: Check `communes` for `communes_associees_deleguees` — pre-merger acts sit under the historical commune name.',
            'INSEE 1970+ Privacy Trap: MatchID (`insee-deaths`) covers deaths in France (and French citizens abroad registered via consulates) since 1970; living people and pre-1970 deaths are NOT in MatchID.',
        ],
    },
    'belgium': {
        'region_label': 'Belgium (Wallonia, Flanders & Brussels-Capital)',
        'record_classes': [
            {
                'record_class': 'Rijksarchief / Archives de l\'État en Belgique (agatha.arch.be)',
                'status': 'DOCUMENTED',
                'where': 'https://agatha.arch.be (free account required for high-resolution register images).',
                'power_features': [
                    'Civil Registration (État Civil / Burgerlijke Stand) introduced by France in 1796 (An IV/V), with 10-year tables (Tables Décennales).',
                    'Pre-1796 Catholic Parish Registers (Registres Paroissiaux / Parochieregisters — typically Latin).',
                ],
            },
            {
                'record_class': 'Registres de Population / Bevolkingsregisters (1846+)',
                'status': 'DOCUMENTED',
                'where': 'Municipal archives, Rijksarchief microfilms, and FamilySearch Belgian civil/population collections.',
                'power_features': [
                    'One of Europe\'s richest continuous household tracking systems: records every household member\'s birth date/place, occupation, military status, and exact move-in / move-out dates and destination communes!',
                ],
            },
            {
                'record_class': 'OpenArchieven.nl & Flemish/Walloon Civil Indexes',
                'status': 'DOCUMENTED',
                'where': 'https://www.openarchieven.nl (select Belgian municipal/state indexes; note live API access may vary by environment) & Geneanet/FamilySearch.',
                'power_features': [
                    'Essential for Flanders–Zeeland/Limburg and Wallonia–Northern France cross-border coal/textile labor migration.',
                ],
            },
        ],
        'critical_traps': [
            '1796–1815 Republican Calendar & Language Shift: Belgian acts from 1796–1805 use the French Republican Calendar (convert with `republican-date`). Pre-1796 parish books are in Latin; 19th-century Flanders civil acts may be in French OR Dutch depending on regime and municipal elite.',
            '1839 Partition of Luxembourg & Limburg: Verify whether a pre-1839 ancestor\'s village is now in Belgian Luxembourg/Limburg vs. Grand Duchy of Luxembourg / Dutch Limburg.',
        ],
    },
    'quebec-acadia': {
        'region_label': 'Quebec, Acadia & Francophone North America',
        'record_classes': [
            {
                'record_class': 'BAnQ Numérique (Bibliothèque et Archives nationales du Québec)',
                'status': 'DOCUMENTED',
                'where': 'https://numerique.banq.qc.ca (free digitized civil/notarial/census records and Quebec newspapers).',
                'power_features': [
                    'Dual-copy Catholic parish/civil registers (Registres de l\'état civil) kept by parish priests and deposited at district protonotaires.',
                ],
            },
            {
                'record_class': 'PRDH-IGD & Collection Drouin',
                'status': 'DOCUMENTED',
                'where': 'PRDH-IGD (prdh-igd.com, Univ. of Montreal — reconstituted St. Lawrence Valley population 1621–1849) & Drouin / Généalogie Québec (1621–1967, paid/institutional).',
                'power_features': [
                    'Reconstitutes virtually every Catholic family in early New France back to the French immigrant pioneer\'s exact parish of origin in Normandy, Perche, Poitou, Aunis, or Île-de-France.',
                ],
            },
            {
                'record_class': 'Acadian & Grand Dérangement (1755+) Archives',
                'status': 'DOCUMENTED',
                'where': 'Centre d\'études acadiennes Anselme-Chiasson (Moncton), Stephen A. White Dictionnaire généalogique des familles acadiennes, and French AD (Belle-Île-en-Mer, Poitou, Nantes, La Rochelle) + ANOM (Saint-Pierre-et-Miquelon).',
                'power_features': [
                    'Tracks Acadians deported in 1755 to Virginia/England/France/Maryland/Massachusetts and their 1765–1785 re-settlements in Louisiana (Cajuns), Quebec, and New Brunswick.',
                ],
            },
        ],
        'critical_traps': [
            'MANDATORY QUEBEC "DIT" NAMES FIREWALL: Early settlers & Carignan-Salières soldiers carried secondary aliases (`Roy dit Desjardins`, `Gauthier dit Landreville`, `Boucher dit Desrosiers`, `Hébert dit Manuel`). Descendants often dropped one half completely! Always search BOTH the primary surname and the `dit` name, and verify via notarial marriage contracts (contrats de mariage).',
            'US Census "French Canadian" Anglicizations: In New England mill towns (Lowell, Fall River, Manchester, Woonsocket), `Lacroix` became `Cross`, `Desrosiers` -> `Rose`, `Leblanc` -> `White`, `Boulanger` -> `Baker`, `Charpentier` -> `Carpenter`, `Gagnon` -> `Gonyea`.',
        ],
    },
    'switzerland': {
        'region_label': 'Switzerland — Romandy (Geneva, Vaud, Valais, Fribourg, Neuchâtel, Jura, Bernese Jura)',
        'record_classes': [
            {
                'record_class': 'Cantonal Archives & Registres des Familles (Lieu d\'Origine / Heimatort)',
                'status': 'DOCUMENTED',
                'where': 'Archives d\'État de Genève (ge.ch/archives), Archives cantonales vaudoises (vd.ch/acv), Archives de l\'État du Valais, Fribourg, Neuchâtel, and Répertoire des noms de famille suisses (hls-dhs-dss.ch / family-name register).',
                'power_features': [
                    'Swiss civil status is anchored to the family\'s Commune d\'Origine (bourgeoisie / Heimatort) — NOT the birthplace! Every birth, marriage, or passport names the commune d\'origine, unlocking centuries of family registers in that canton.',
                ],
            },
            {
                'record_class': 'Federal Civil Registration (1876+) & Pre-1876 Parish Books',
                'status': 'DOCUMENTED',
                'where': 'Cantonal civil registry offices (strict ~100–120 yr closure on recent births) & digitized pre-1876 cantonal parish registers.',
                'power_features': [
                    'Geneva (annexed by France 1798–1813, Dept du Léman) also uses the Republican Calendar in 1798–1805 civil acts!',
                ],
            },
        ],
        'critical_traps': [
            'Searching by Birthplace Instead of Lieu d\'Origine: A family living in Lausanne for three generations may still hold bourgeoisie in a tiny Vaud or Valais mountain village — always extract the `originaire de [commune]` clause first!',
        ],
    },
    'huguenot': {
        'region_label': 'Huguenot Refugees (1598–1685 Édit de Nantes & Post-1685 Revocation Corridors)',
        'record_classes': [
            {
                'record_class': 'Pre-1685 French Protestant Registers & Registres du Désert',
                'status': 'DOCUMENTED',
                'where': 'Archives Départementales (often filed separately from Catholic BMS, or in AN series TT for seized Protestant property) & Société de l\'Histoire du Protestantisme Français (SHPF, Paris).',
                'power_features': [
                    'After the 1685 Revocation (Édit de Fontainebleau), secret "Églises du Désert" kept clandestine baptisms/marriages; meanwhile, coerced "Nouveaux Convertis" sometimes appear in Catholic parish books.',
                ],
            },
            {
                'record_class': 'Refugee Escape Corridor 1: Dutch Republic (Waalse Kerken / Bibliothèque Wallonne)',
                'status': 'DOCUMENTED',
                'where': 'Card index of the Walloon Churches (Leiden, Amsterdam, Rotterdam, Middelburg, Haarlem) — widely indexed on FamilySearch & OpenArchieven.nl.',
                'power_features': [
                    'Walloon church témoignages (church transfer certificates) and baptism/marriage acts explicitly record the refugee\'s French origin province/town!',
                ],
            },
            {
                'record_class': 'Refugee Escape Corridor 2: England, Ireland, Prussia, Switzerland & Americas',
                'status': 'DOCUMENTED',
                'where': (
                    'England/Ireland: Threadneedle St. London, Spitalfields, Canterbury, Portarlington, Huguenot Society Quarto Series, UK TNA Denizations. '
                    'Prussia: 1685 Édit de Potsdam, Französischer Dom Berlin, Deutsche Hugenotten-Gesellschaft. '
                    'Switzerland: Geneva/Vaud Bourses françaises relief rolls. '
                    'Americas/South Africa: New Rochelle NY, Charleston SC, Manakintown VA, Cape Colony (Franschhoek).'
                ),
                'power_features': [
                    'Refugees frequently paused 5–20 years in the Netherlands, England, or Geneva before sailing to North America or South Africa — check transit-country Walloon/French church books!',
                ],
            },
        ],
        'critical_traps': [
            'Romanticized "Huguenot Ancestry" Family Lore Without Pre-1685 Linkage: Never claim Huguenot descent from a French-sounding English/American surname alone — prove continuous linkage to a documented Protestant temple, Walloon church témoignage, denization roll, or Édit de Potsdam colony list.',
            'Huguenot Surname Translation: Watch `Le Blanc` -> `White`, `Charpentier` -> `Carpenter`, `D\'Aubigné` -> `Dabney`, `De la Noye` -> `Delano`, `Rivoire` -> `Revere`, `Benoît` -> `Bennett`.',
        ],
    },
}


def _year_timeline_guidance(year: int | None) -> list[str]:
    if year is None:
        return []
    notes = []
    if year < 1539:
        notes.append(f'{year}: Pre-Villers-Cotterêts — surviving parish registers are rare; rely on notarial, manorial (terriers), and royal/papal charters.')
    elif year < 1792:
        notes.append(f'{year}: Pre-Revolutionary Ancien Régime — search Catholic BMS parish registers (or Protestant registers pre-1685 / Désert) + notarial marriage contracts.')
    elif year <= 1805:
        notes.append(f'{year}: French Republican Calendar era (1792–1805, and up to 1805 in French-annexed Belgium/Geneva/Rhineland) — convert dates using `republican-date`!')
    elif year < 1897:
        notes.append(f'{year}: Post-1806 Gregorian État Civil — start with Tables Décennales (1802+) and quinquennial Recensements (1836+); check Registres Matricules Militaires for males born ~1847+.')
    elif year < 1945:
        notes.append(f'{year}: Birth acts carry Mentions Marginales for marriage (1897+); check 1921–1936 Recensements (birthplace listed) and WWI/WWII military matricules.')
    elif year < 1970:
        notes.append(f'{year}: Birth acts carry Mentions Marginales for BOTH marriage (1897+) and death (1945+). Deaths before 1970 are NOT in MatchID INSEE.')
    else:
        notes.append(f'{year}: Post-1970 death window — query `insee-deaths` (MatchID) first to obtain exact birth date & birth INSEE commune code!')
    return notes


def _surname_francophone_notes(surname: str) -> list[str]:
    s = surname.strip()
    if not s:
        return []
    notes = []
    lower = s.lower()
    if ' dit ' in lower or lower.startswith('dit '):
        parts = re.split(r'\s+dit\s+', s, flags=re.IGNORECASE)
        notes.append(
            f'Detected Quebec/Acadian "dit" alias ({parts[0]} / {parts[-1]}): search registers under BOTH halves independently and together!'
        )
    else:
        notes.append(
            f'Check Quebec "dit" names and French particles (de, du, des, le, la) — clerks often alphabetized "De Gaulle" under G or D, and "Le Blanc" as "Leblanc" or "White".'
        )
    return notes


def cmd_route_francophone(args: argparse.Namespace) -> dict:
    region = args.region.lower()
    if region == 'all':
        selected = FRANCOPHONE_PLAYBOOKS
    else:
        selected = {region: FRANCOPHONE_PLAYBOOKS[region]}

    year_notes = _year_timeline_guidance(args.year)
    surname_notes = _surname_francophone_notes(args.surname) if args.surname else []
    dept_notes = [_department_portal_hint(args.department.strip().upper())] if args.department else []

    return {
        'region_requested': region,
        'filters': {
            'department': args.department or None,
            'surname': args.surname or None,
            'year': args.year,
        },
        'targeted_guidance': {
            'timeline_guidance': year_notes,
            'department_guidance': dept_notes,
            'surname_guidance': surname_notes,
        },
        'playbooks': selected,
    }


# =============================================================================
# Subcommand 5: LIVE IdRef / ABES French Authority Records (idref-authorities)
# Bridges directly to BnF ARK (catalogue.bnf.fr) and VIAF authority IDs!
# =============================================================================
IDREF_SOLR_URL = 'https://www.idref.fr/Sru/Solr'


def _clean_solr_term(text: str) -> str:
    return re.sub(r'["\\()\[\]{}:^~*?]+', ' ', text).strip()


def cmd_idref_authorities(args: argparse.Namespace) -> dict:
    clauses = []
    if args.surname:
        clean_sn = _clean_solr_term(args.surname)
        if clean_sn:
            clauses.append(f'nom_t:"{clean_sn}"')
    if args.first_name:
        clean_fn = _clean_solr_term(args.first_name)
        if clean_fn:
            clauses.append(f'prenom_t:"{clean_fn}"')
    if args.query:
        clean_q = _clean_solr_term(args.query)
        if clean_q:
            clauses.append(f'all:"{clean_q}"')
    if not clauses:
        raise ValueError('Provide at least --surname or --query for idref-authorities.')
    if not args.all_types:
        clauses.append('recordtype_z:a')

    solr_q = ' AND '.join(clauses)
    limit = min(max(1, int(args.limit)), 50)
    params = urllib_parse.urlencode({
        'q': solr_q,
        'wt': 'json',
        'rows': str(limit),
    })
    url = f'{IDREF_SOLR_URL}?{params}'
    payload = rate_limited_request_json(url, method='GET')
    resp = (payload.get('response') or {}) if isinstance(payload, dict) else {}
    docs = resp.get('docs') or []

    records = []
    for d in docs:
        ppn = d.get('ppn_z') or ''
        ext_ids = d.get('idsext_s') or []
        if isinstance(ext_ids, str):
            ext_ids = [ext_ids]
        bnf_urls = [u for u in ext_ids if 'bnf.fr' in str(u).lower()]
        viaf_urls = [u for u in ext_ids if 'viaf.org' in str(u).lower()]
        other_ids = [u for u in ext_ids if u not in bnf_urls and u not in viaf_urls][:8]
        records.append({
            'ppn': ppn or None,
            'idref_url': f'https://www.idref.fr/{ppn}' if ppn else None,
            'display_label': d.get('affcourt_z'),
            'record_type': d.get('recordtype_z'),
            'surnames': d.get('nom_s') or [],
            'first_names': d.get('prenom_s') or [],
            'country_codes': d.get('pays_s') or [],
            'bnf_ark_urls': bnf_urls,
            'viaf_urls': viaf_urls,
            'other_external_ids': other_ids,
        })

    return {
        'tool': 'idref-authorities',
        'status': 'LIVE_API_VERIFIED',
        'api_endpoint': url,
        'solr_query': solr_q,
        'total_hits': resp.get('numFound', len(records)),
        'returned_count': len(records),
        'records': records,
        'research_tips': [
            'IdRef (ABES, French national academic/library authority file) frequently carries exact life dates, professions, and direct BnF ARK / VIAF cross-links for 17th-20th c. French notables, physicians, clergy, officers, printers, and authors.',
            'Always treat authority life dates as a secondary lead (B-/B) until corroborated against primary Etat Civil / parish registers.',
            'Additional French archival pivots (browser/manual portals): Leonore (Legion d\'honneur dossiers), Memoire des Hommes (WWI/WWII), Archives de Paris (indexed 1926-1936 censuses), Tables des Successions et Absences (Serie 3 Q), Hypotheques, and municipal Convois funebres.',
        ],
    }


# =============================================================================
# Output Writer & Argument Parser
# =============================================================================
def write_output(data: dict, output_path: str) -> None:
    if not output_path:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    print(f'Success! Data written to: {output_path}')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='French, Belgian & Francophone Diaspora Genealogy CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. insee-deaths
    p_insee = sub.add_parser(
        'insee-deaths',
        help='Query live MatchID INSEE French Death Index API (1970-present, 27M+ records)',
    )
    p_insee.add_argument('--last-name', default='', help='Deceased last name (nom de naissance)')
    p_insee.add_argument('--first-name', default='', help='Deceased first name(s)')
    p_insee.add_argument('--query', default='', help='Optional free-text q search across fields')
    p_insee.add_argument('--birth-date', default='', help='YYYY, YYYY-YYYY, YYYY-MM-DD, or DD/MM/YYYY')
    p_insee.add_argument('--death-date', default='', help='YYYY, YYYY-YYYY, YYYY-MM-DD, or DD/MM/YYYY')
    p_insee.add_argument('--birth-city', default='', help='Birth commune name')
    p_insee.add_argument('--death-city', default='', help='Death commune name')
    p_insee.add_argument('--sex', default='', choices=['', 'M', 'F', 'm', 'f'], help='Sex (M or F)')
    p_insee.add_argument('--exact', action='store_true', help='Disable fuzzy matching in MatchID')
    p_insee.add_argument('--limit', type=int, default=20, help='Max results (1-100, default 20)')
    p_insee.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 2. communes
    p_com = sub.add_parser(
        'communes',
        help='Resolve official French communes, INSEE codes & merged communes via geo.api.gouv.fr',
    )
    p_com.add_argument('--name', default='', help='Commune name (e.g., Lyon, Jarnac, Hellemmes)')
    p_com.add_argument('--code', default='', help='5-digit INSEE commune code (e.g., 69123)')
    p_com.add_argument('--postal', default='', help='5-digit postal code (e.g., 69001)')
    p_com.add_argument('--dept', default='', help='Department code (e.g., 69, 2A, 971)')
    p_com.add_argument('--no-merged', action='store_true', help='Skip associated/delegated commune lookup')
    p_com.add_argument('--limit', type=int, default=15, help='Max results (1-50, default 15)')
    p_com.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 3. republican-date
    p_rep = sub.add_parser(
        'republican-date',
        help='Exact bidirectional French Republican <-> Gregorian date converter (An I - An XIV)',
    )
    grp = p_rep.add_mutually_exclusive_group(required=True)
    grp.add_argument('--gregorian', help='Gregorian date YYYY-MM-DD (1792-09-22 to 1805-12-31)')
    grp.add_argument('--republican', help='Republican date, e.g. "14 Thermidor An VII" or "18 Brumaire An VIII"')
    grp.add_argument('--benchmark', action='store_true', help='Verify all 4 historical benchmarks & leap years')
    p_rep.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 4. route-francophone
    p_rt = sub.add_parser(
        'route-francophone',
        help='Route Metropolitan France/ANOM, Belgium, Quebec/Acadia, Romandy & Huguenots',
    )
    p_rt.add_argument(
        '--region',
        required=True,
        choices=['france', 'belgium', 'quebec-acadia', 'switzerland', 'huguenot', 'all'],
        help='Francophone archive region or diaspora corridor',
    )
    p_rt.add_argument('--department', default='', help='Optional French department code (e.g., 75, 67, 59)')
    p_rt.add_argument('--surname', default='', help='Optional surname for dit-name/particle/translation checks')
    p_rt.add_argument('--year', type=int, default=None, help='Optional event year for timeline layer routing')
    p_rt.add_argument('--output', required=True, help='Output UTF-8 JSON file path')

    # 5. idref-authorities (LIVE HTTP 200 ABES IdRef Solr JSON API)
    p_idref = sub.add_parser(
        'idref-authorities',
        help='Query live French IdRef/ABES Authority Solr JSON API (returns PPN, dates, BnF ARK & VIAF links)',
    )
    p_idref.add_argument('--surname', default='', help='Person surname (nom_t), e.g. Pasteur, Hugo, Curie')
    p_idref.add_argument('--first-name', default='', help='Optional given name (prenom_t), e.g. Louis')
    p_idref.add_argument('--query', default='', help='Optional free-text query across all fields')
    p_idref.add_argument('--all-types', action='store_true', help='Include non-person authorities (places, corporate bodies)')
    p_idref.add_argument('--limit', type=int, default=10, help='Max results (1-50, default 10)')
    p_idref.add_argument('--output', default='', help='Optional UTF-8 JSON file path (defaults to stdout)')

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'insee-deaths':
            data = cmd_insee_deaths(args)
        elif args.command == 'communes':
            data = cmd_communes(args)
        elif args.command == 'republican-date':
            data = cmd_republican_date(args)
        elif args.command == 'route-francophone':
            data = cmd_route_francophone(args)
        elif args.command == 'idref-authorities':
            data = cmd_idref_authorities(args)
        else:
            sys.exit(1)
        write_output(data, args.output)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
