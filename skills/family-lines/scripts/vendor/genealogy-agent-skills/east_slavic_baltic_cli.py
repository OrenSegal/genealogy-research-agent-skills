#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Russian, Ukrainian, Belarusian, Carpatho-Rusyn & Baltic Genealogy.

Live HTTP-200 API subcommands (cross-process fcntl 1 req/s rate-limited):
  wikidata-slavic-baltic
      Resolve historical guberniya/uezd/town renames across ru, uk, be, lt, lv, et,
      pl, de, en (plus rue/sk/hu/yi) with P625 coordinates and archive links.
  europeana-baltic-slavic
      Search Europeana Search API v2 (wskey=api2demo) scoped to Baltic & East Slavic
      archival records, newspapers, portraits, and historical maps.
  ia-east-slavic
      Search Internet Archive for Pamyatnye knizhki, Vsya Rossiya, Baltic Adreßbücher,
      and Russian/Ukrainian/Belarusian/Carpatho-Rusyn/Baltic directories & registers.
  nara-slavic-baltic
      Search US National Archives Catalog v3 (/proxy/v3/records/search) with clean
      WAF-safe queries for Russian/Ukrainian/Baltic consular, INS & WWII DP records.

Deterministic offline forensic & routing subcommands:
  decode-slavic-baltic-names
      Decode East Slavic patronymics, gendered inflections, Soslovie social estates,
      pre-1918 Old Russian orthography (ѣ/і/ъ/ѳ/ѵ), Lithuanian male/unmarried/married
      suffixes (-as/-is/-us vs -aitė/-ytė/-utė vs -ienė), Latvian Germanized spellings,
      Estonian 1816-1835/Eestistamine shifts, and Carpatho-Rusyn manifest drift.
  convert-julian-east-slavic
      Exact bijective Julian Old Style <-> Gregorian New Style converter with century
      offsets (+10/+11/+12/+13), pre-1700 Russian Anno Mundi, and territory cutovers.
  route-east-slavic-baltic
      Deep VERIFIED vs DOCUMENTED 7-corridor archival playbooks across Russia, Ukraine,
      Belarus, Lithuania, Latvia, Estonia, and Carpatho-Rusyn / Old Believer communities.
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

LOCK_FILE = '/tmp/east_slavic_baltic_ratelimit.lock'
MIN_INTERVAL = 1.0
USER_AGENT = (
    'GenealogyEastSlavicBalticCLI/1.0 '
    '(+https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'
)

WIKIDATA_API_URL = 'https://www.wikidata.org/w/api.php'
EUROPEANA_SEARCH_URL = 'https://api.europeana.eu/record/v2/search.json'
IA_SEARCH_URL = 'https://archive.org/advancedsearch.php'
NARA_SEARCH_URL = 'https://catalog.archives.gov/proxy/v3/records/search'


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
    retries: int = 4,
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
# 1. wikidata-slavic-baltic (Wikidata MediaWiki Action API)
# =============================================================================
WIKIDATA_LANGS = (
    'ru', 'uk', 'be', 'lt', 'lv', 'et', 'pl', 'de', 'en',
    'be-tarask', 'rue', 'sk', 'hu', 'yi', 'fr',
)

HISTORICAL_PLACE_CONTEXT: dict[str, dict[str, str]] = {
    'vilnius': {
        'historical_names': 'Vilnius (lt) / Wilno (pl) / Вильна (ru) / Вільня (be) / Vilna (yi) / Wilna (de)',
        'archival_note': (
            'Capital of Russian Empire Vilna Governorate (1795–1915, spanning parts of modern Lithuania AND Belarus!), '
            'interwar Polish Wilno Voivodeship (1922–1939), and Lithuanian SSR/Republic. Check LVIA (Vilnius) for '
            'Vilna & Kaunas metric books, and NIAB (Minsk/Grodno) for eastern Vilna uyezds (Vileika, Disna, Oshmyany).'
        ),
    },
    'wilno': {
        'historical_names': 'Wilno (pl) / Vilnius (lt) / Вильна (ru) / Вільня (be)',
        'archival_note': 'Polish interwar and historical name for Vilnius; see Vilnius.',
    },
    'lviv': {
        'historical_names': 'Lviv / Львів (uk) / Lwów (pl) / Lemberg (de) / Львов (ru) / לעמבערג (yi)',
        'archival_note': (
            'Capital of Austrian Crownland of Galicia and Lodomeria (1772–1918), interwar Polish Lwów Voivodeship, '
            'and Ukrainian SSR/Ukraine. Primary Greek Catholic, Roman Catholic, Lutheran & Jewish metrical books '
            'sit in TsDIAL (Central State Historical Archive in Lviv) and Warsaw AGAD (Zabuzhanski collection).'
        ),
    },
    'lwow': {
        'historical_names': 'Lwów (pl) / Lviv (uk) / Lemberg (de)',
        'archival_note': 'Polish name for Lviv; see Lviv.',
    },
    'lemberg': {
        'historical_names': 'Lemberg (de) / Lwów (pl) / Lviv (uk)',
        'archival_note': 'Austrian Habsburg German name for Lviv (1772–1918); see Lviv.',
    },
    'tartu': {
        'historical_names': 'Tartu (et) / Dorpat (de/sv) / Юрьев / Yuryev (ru 1893–1918) / Дерпт / Derpt (ru pre-1893)',
        'archival_note': (
            'Livonia Governorate university hub (Imperial University of Dorpat/Yuryev). Search "Dorpat" in Baltic '
            'German Lutheran church books (Saaga), "Derpt" in pre-1893 Russian records, "Yuryev" (Юрьев) in '
            '1893–1918 Tsarist files, and "Tartu" post-1918. National Archives of Estonia (Rahvusarhiiv) headquarters!'
        ),
    },
    'dorpat': {
        'historical_names': 'Dorpat (de) / Derpt / Yuryev (ru) / Tartu (et)',
        'archival_note': 'German/Swedish historical name for Tartu; see Tartu.',
    },
    'tallinn': {
        'historical_names': 'Tallinn (et) / Reval (de/sv) / Ревель (ru pre-1918) / Колывань (archaic ru)',
        'archival_note': (
            'Estland (Estonia) Governorate capital. Search "Reval" in German church books and Baltic Adreßbücher, '
            '"Ревель" in pre-1918 Imperial Russian naval/port/census files, and "Tallinn" from 1918 onward in Saaga.'
        ),
    },
    'reval': {
        'historical_names': 'Reval (de/ru) / Tallinn (et)',
        'archival_note': 'Historical German/Tsarist name for Tallinn; see Tallinn.',
    },
    'riga': {
        'historical_names': 'Rīga / Riga (lv/de/en) / Рига (ru)',
        'archival_note': (
            'Capital of Imperial Russian Livonia (Livland) Governorate and Republic of Latvia. Check Raduraksti '
            '(LVVA) for Lutheran, Orthodox, Catholic, Old Believer & Jewish metrical books, 1897 Census pockets, '
            '1811–1858 Revizskie skazki (Dvēseļu revīzijas), and Riga police house-books (Rīgas pilsētas pasu grāmatas).'
        ),
    },
    'kaunas': {
        'historical_names': 'Kaunas (lt) / Kowno (pl) / Ковно / Kovno (ru) / קאָװנע (yi)',
        'archival_note': (
            'Capital of Kovno Governorate (1843–1915) and interwar Provisional Capital of Lithuania (1919–1940). '
            'Check LVIA (Vilnius) for pre-1915 Kovno church/revision books and Kaunas Regional State Archive for interwar files.'
        ),
    },
    'kyiv': {
        'historical_names': 'Kyiv / Київ (uk) / Kiev / Киев (ru) / Kijów (pl)',
        'archival_note': (
            'Capital of Kiev Governorate (Right-Bank Ukraine) and Ukraine. Major repositories: TsDIAK (historical '
            'metrical books, Cossack Compendiums, Revizskie skazki) and DAKO (Kiev Oblast Archive, including '
            'large surviving 1897 All-Russian Census pockets for Kiev Governorate!).'
        ),
    },
    'kiev': {
        'historical_names': 'Kiev (ru/en) / Kyiv / Київ (uk) / Kijów (pl)',
        'archival_note': 'See Kyiv.',
    },
    'minsk': {
        'historical_names': 'Minsk / Мінск / Менск (be) / Минск (ru) / Mińsk (pl)',
        'archival_note': (
            'Capital of Minsk Governorate and Belarus. NIAB (National Historical Archive of Belarus, Minsk) holds '
            'Revizskie skazki, noble Dvoryanstvo assembly files, and Orthodox/Catholic/Uniate/Jewish metrical books.'
        ),
    },
    'grodno': {
        'historical_names': 'Hrodna / Гродна (be) / Grodno / Гродно (ru/pl) / Gardinas (lt)',
        'archival_note': (
            'Capital of Grodno Governorate (spanning western Belarus and parts of Podlaskie/Białystok, Poland). '
            'Historical records sit in NIAB Grodno (NIAB v g. Grodno).'
        ),
    },
    'hrodna': {
        'historical_names': 'Hrodna / Grodno / Gardinas',
        'archival_note': 'See Grodno.',
    },
    'odesa': {
        'historical_names': 'Odesa / Одеса (uk) / Odessa / Одесса (ru)',
        'archival_note': (
            'Kherson Governorate Black Sea port (founded 1794, New Russia). State Archive of Odesa Oblast (DAOO) '
            'holds dense multi-ethnic Orthodox, Jewish, German Lutheran/Catholic, Greek & Bulgarian metrical books.'
        ),
    },
    'odessa': {
        'historical_names': 'Odessa / Odesa / Одеса',
        'archival_note': 'See Odesa.',
    },
    'kharkiv': {
        'historical_names': 'Kharkiv / Харків (uk) / Kharkov / Харьков (ru)',
        'archival_note': (
            'Sloboda Ukraine & Kharkov Governorate center. State Archive of Kharkiv Oblast (DAKhO) preserves '
            'extensive 1897 Census pockets, Sloboda Cossack rolls, and Revizskie skazki.'
        ),
    },
    'uzhhorod': {
        'historical_names': 'Uzhhorod / Ужгород (uk/rue) / Ungvár (hu) / Užhorod (sk/cs)',
        'archival_note': (
            'Historic Ung County capital in Kingdom of Hungary (until 1918), Czechoslovak Subcarpathian Rus '
            '(1919–1938), Hungary (1938–1944), and Ukraine (Zakarpattia Oblast). Search "Ungvár" in pre-1918 '
            'Hungarian civil (1895+) & Mukachevo Greek Catholic registers.'
        ),
    },
    'chernivtsi': {
        'historical_names': 'Chernivtsi / Чернівці (uk) / Czernowitz (de) / Cernăuți (ro) / Czerniowce (pl)',
        'archival_note': (
            'Capital of Austrian Duchy of Bukovina (1775–1918) and Romanian Bukovina (1918–1940/44). '
            'DACO (Chernivtsi Oblast Archive) holds rich Austrian German/Romanian/Ukrainian/Jewish registers.'
        ),
    },
    'daugavpils': {
        'historical_names': 'Daugavpils (lv) / Dünaburg (de) / Dvinsk / Двинск (ru 1893–1920) / Dyneburg (pl)',
        'archival_note': (
            'Latgale (Vitebsk Governorate pre-1917, NOT Courland/Livonia!). Key hub for Latgalian Catholics, '
            'Old Believers, and Vitebsk Jews. Check Raduraksti (Latvia) AND NIAB/Vitebsk archives!'
        ),
    },
    'liepaja': {
        'historical_names': 'Liepāja (lv) / Libau (de) / Либава (ru)',
        'archival_note': (
            'Courland (Kurland) Baltic port and major 1890–1914 Russian Empire emigration port (Russian American Line)! '
            'Search "Libau" on US/UK indirect transmigration manifests and Raduraksti Courland registers.'
        ),
    },
    'chernihiv': {
        'historical_names': 'Chernihiv / Чернігів (uk) / Chernigov / Чернигов (ru)',
        'archival_note': (
            'Left-Bank Cossack Hetmanate & Chernigov Governorate center. State Archive of Chernihiv Oblast (DAChO) '
            'holds the famous 1765–1769 Rumyantsev General Description of Little Russia and 1897 Census pockets.'
        ),
    },
    'kaliningrad': {
        'historical_names': 'Kaliningrad / Калининград (ru, post-1946) / Königsberg (de, pre-1946) / Karaliaučius (lt) / Królewiec (pl)',
        'archival_note': (
            'East Prussia capital until 1945 (German Protestant/civil Standesamt records -> Berlin Landesarchiv / '
            'EZAB / GStA PK; post-1946 Soviet Kaliningrad Oblast). Essential for Lithuania Minor (Prussian Lithuanians).'
        ),
    },
    'saint petersburg': {
        'historical_names': 'Saint Petersburg (en) / Санкт-Петербург (ru) / Petrograd (1914–1924) / Leningrad (1924–1991)',
        'archival_note': (
            'Imperial Russian capital. TsGIA SPb holds city parish/merchant/university files; RGIA holds central '
            'Imperial Ministry, Heraldry (Dvoryanstvo), and Synod records.'
        ),
    },
    'moscow': {
        'historical_names': 'Moscow / Москва (ru)',
        'archival_note': (
            'Central Tsarist/Soviet archival hub: RGADA (pre-1800 Muscovite Boyar/land/1st–3rd Revizskie skazki), '
            'GARF (Soviet central state, White Émigré & repression files), RGVA/TsAMO (military), TsGA Moskvy (city metrics).'
        ),
    },
    'harbin': {
        'historical_names': 'Harbin / Харбин (ru) / 哈尔滨 (zh)',
        'archival_note': (
            'Chinese Eastern Railway & White Russian Émigré metropolis (Manchuria). Search BREM (Bureau of Russian '
            'Emigrants in Manchuria, 1934–1945, State Archive of Khabarovsk Krai GAKhK) & US/Shanghai consular files.'
        ),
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


def cmd_wikidata_slavic_baltic(args: argparse.Namespace) -> dict[str, Any]:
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
            'languages': f'{lang}|en|ru|uk|be|lt|lv|et|pl|de',
            'props': 'labels',
            'format': 'json',
        })
        ref_data = rate_limited_get_json(f'{WIKIDATA_API_URL}?{ref_params}')
        ref_ents = ref_data.get('entities', {}) if isinstance(ref_data, dict) else {}
        for r_qid, r_ent in ref_ents.items():
            lbl = _pick_label(r_ent, (lang, 'en', 'ru', 'uk', 'be', 'lt', 'lv', 'et', 'pl', 'de'))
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
        for sk in (
            'enwiki', 'ruwiki', 'ukwiki', 'bewiki', 'be_x_oldwiki',
            'ltwiki', 'lvwiki', 'etwiki', 'plwiki', 'dewiki',
        ):
            if sk in sitelinks and sitelinks[sk].get('title'):
                wiki_lang = 'be-tarask' if sk == 'be_x_oldwiki' else sk.replace('wiki', '')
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
# 2. europeana-baltic-slavic (Europeana Search API v2)
# =============================================================================
EUROPEANA_GROUP_CLAUSES: dict[str, str] = {
    'all': (
        '(Estonia OR Tallinn OR Dorpat OR Tartu OR Latvia OR Riga OR Kurland OR Livonia OR '
        'Lithuania OR Vilnius OR Wilno OR Kovno OR Ukraine OR Galicia OR Lviv OR Kiev OR '
        'Belarus OR Minsk OR Russia OR Russian OR Ruthenian OR Rusyn)'
    ),
    'baltic': (
        '(Estonia OR Tallinn OR Tartu OR Dorpat OR Reval OR Latvia OR Riga OR Livonia OR '
        'Kurland OR Courland OR Lithuania OR Vilnius OR Wilno OR Kaunas OR Kovno)'
    ),
    'estonia': '(Estonia OR Eesti OR Tallinn OR Reval OR Tartu OR Dorpat OR Narva OR Pernau OR Saaremaa)',
    'latvia': '(Latvia OR Latvija OR Riga OR Livonia OR Livland OR Kurland OR Courland OR Liepaja OR Daugavpils)',
    'lithuania': '(Lithuania OR Lietuva OR Vilnius OR Wilno OR Kaunas OR Kovno OR Klaipeda OR Memel)',
    'ukraine-galicia': '(Ukraine OR Ukrainian OR Kiev OR Kyiv OR Lviv OR Lwow OR Lemberg OR Galicia OR Odessa OR Kharkov)',
    'belarus': '(Belarus OR Byelorussia OR Minsk OR Grodno OR Vitebsk OR Mogilev OR Brest)',
    'russia': '(Russia OR Russian OR Petersburg OR Petrograd OR Moscow OR Siberia OR Odessa OR Kazan)',
    'carpatho-rusyn': '(Ruthenian OR Rusyn OR Carpathian OR Lemko OR Galicia OR Bukovina OR Ungvar OR Uzhorod)',
}


def cmd_europeana_baltic_slavic(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    user_q = args.query.strip()
    group_clause = EUROPEANA_GROUP_CLAUSES[args.group]

    low_q = user_q.lower()
    markers = (
        'estonia', 'tallinn', 'tartu', 'dorpat', 'reval', 'latvia', 'riga', 'kurland',
        'livonia', 'lithuania', 'vilnius', 'wilno', 'kaunas', 'kovno', 'ukraine', 'kiev',
        'kyiv', 'lviv', 'lwow', 'lemberg', 'galicia', 'belarus', 'minsk', 'grodno',
        'russia', 'russian', 'petersburg', 'moscow', 'ruthenian', 'rusyn',
    )
    if args.group == 'all' and any(m in low_q for m in markers):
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
# 3. ia-east-slavic (Internet Archive Advanced Search)
# =============================================================================
IA_SCOPE_CLAUSES: dict[str, str] = {
    'all': (
        '("Pamyatnaya knizhka" OR "Памятная книжка" OR "Vsya Rossiya" OR "Вся Россия" OR '
        '"Adressbuch" OR "Adreßbuch" OR Riga OR Reval OR Dorpat OR Tallinn OR Tartu OR '
        'Vilnius OR Wilno OR Kovno OR Kiev OR Lviv OR Lemberg OR Galicia OR Ruthenian OR '
        'Belarus OR Minsk OR Grodno OR Harbin OR "Список населенных мест" OR guberniya)'
    ),
    'pamyatnye-vsya-rossiya': (
        '("Pamyatnaya knizhka" OR "Памятная книжка" OR "Vsya Rossiya" OR "Вся Россия" OR '
        '"Весь Петербург" OR "Вся Москва" OR "Адрес-календарь" OR "Список населенных мест" OR '
        '"Памятная книжка губернии" OR guberniya)'
    ),
    'baltic-adressbuch': (
        '("Adressbuch" OR "Adreßbuch" OR Riga OR Reval OR Dorpat OR Livland OR Kurland OR '
        'Estland OR Tallinn OR Tartu OR Liepaja OR Libau OR Kovno OR Vilnius OR Wilno OR Baltic)'
    ),
    'ukraine-galicia-rusyn': (
        '(Ukraine OR Ukrainian OR Kiev OR Kyiv OR Lviv OR Lwow OR Lemberg OR Galicia OR '
        'Galician OR Ruthenian OR Rusyn OR Carpatho OR Bukovina OR Odessa OR Kharkov OR Volhynia)'
    ),
    'belarus-litva': (
        '(Belarus OR Byelorussia OR Minsk OR Grodno OR Vitebsk OR Mogilev OR Vilna OR '
        'Wilno OR Lithuania OR Kovno OR "Памятная книжка Виленской" OR "Памятная книжка Минской")'
    ),
    'diaspora-harbin-emigre': (
        '(Harbin OR Харбин OR Manchuria OR "Russian emigre" OR "White Russian" OR '
        '"Ukrainian directory" OR "Lithuanian directory" OR "Estonian" OR "Latvian" OR diaspora)'
    ),
}


def cmd_ia_east_slavic(args: argparse.Namespace) -> dict[str, Any]:
    limit = max(1, min(50, args.limit))
    page = max(1, args.page)
    user_q = args.query.strip()
    geo_clause = IA_SCOPE_CLAUSES[args.scope]
    low_q = user_q.lower()

    direct_markers = (
        'vsya rossiya', 'вся россия', 'pamyatnaya knizhka', 'памятная книжка',
        'адрес-календарь', 'adressbuch', 'adreßbuch', 'harbin', 'харбин',
    )
    if args.scope in ('pamyatnye-vsya-rossiya', 'baltic-adressbuch') and any(m in low_q for m in direct_markers):
        full_q = f'({user_q}) AND mediatype:texts'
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
# 4. nara-slavic-baltic (NARA Catalog v3 — clean WAF-safe keywords)
# =============================================================================
NARA_SCOPE_PRESETS: dict[str, dict[str, str]] = {
    'all': {
        'label': 'Russian, Ukrainian, Belarusian, Carpatho-Rusyn & Baltic records across NARA',
        'query_suffix': '(Russia OR Ukraine OR Estonia OR Latvia OR Lithuania)',
        'default_rg': '',
    },
    'russia-consular': {
        'label': 'US State Department & Consular files (Petrograd, Moscow, Odessa, Kiev, Vladivostok, Harbin)',
        'query_suffix': '(Russia OR Petrograd OR Odessa OR Harbin OR Vladivostok)',
        'default_rg': '59',
    },
    'ukraine-galicia': {
        'label': 'US diplomatic, consular & immigration files on Ukraine, Galicia & Ruthenia',
        'query_suffix': '(Ukraine OR Kiev OR Galicia OR Ruthenia OR Lemberg)',
        'default_rg': '',
    },
    'baltic-states': {
        'label': 'US State Department, diplomatic & immigration files for Estonia, Latvia & Lithuania',
        'query_suffix': '(Estonia OR Latvia OR Lithuania OR Riga OR Tallinn OR Kovno OR Vilna)',
        'default_rg': '59',
    },
    'immigration-naturalization': {
        'label': 'US INS passenger manifests, border crossings & naturalization files (RG 85)',
        'query_suffix': '(Russia OR Russian OR Ukraine OR Lithuania OR Latvia OR Estonia OR Ruthenian)',
        'default_rg': '85',
    },
    'wwii-dp-iro': {
        'label': 'WWII Displaced Persons (DP), IRO, UNRRA & US military occupation records',
        'query_suffix': '(Displaced OR Refugee OR Ukraine OR Baltic OR Latvia OR Estonia OR Lithuania)',
        'default_rg': '',
    },
}


def cmd_nara_slavic_baltic(args: argparse.Namespace) -> dict[str, Any]:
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
        # Clean WAF-safe keywords without embedded quote tricks
        clean_q = re.sub(r'["<>]', ' ', raw_query).strip()
        low = clean_q.lower()
        markers = (
            'russia', 'russian', 'ukraine', 'ukrainian', 'belarus', 'byelorussia',
            'lithuania', 'latvia', 'estonia', 'baltic', 'ruthenian', 'rusyn',
            'galicia', 'riga', 'tallinn', 'vilnius', 'vilna', 'kovno', 'kiev',
            'odessa', 'harbin', 'petrograd', 'libau', 'dorpat', 'reval',
        )
        if scope == 'all' and any(m in low for m in markers):
            params['q'] = clean_q
        elif any(m in low for m in markers):
            params['q'] = clean_q
        else:
            params['q'] = f'{clean_q} {preset["query_suffix"]}'
    else:
        raise ValueError('Provide --query (or --naid) for nara-slavic-baltic')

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
# 5. decode-slavic-baltic-names (Deterministic Name & Orthography Engine)
# =============================================================================
SOSLOVIE_GLOSSARY: dict[str, dict[str, str]] = {
    'дворянин': {'translit': 'dvoryanin', 'meaning': 'Hereditary or personal nobleman (Dvoryanstvo); check RGIA Fond 1343 (Department of Heraldry) and provincial Dvoryanskoe Deputatskoe Sobranie.'},
    'дворянка': {'translit': 'dvoryanka', 'meaning': 'Noblewoman (feminine of dvoryanin).'},
    'мещанин': {'translit': 'meshchanin', 'meaning': 'Townsmen / urban commoner estate (Meshchanstvo); check town magistrate revizskie skazki, meshchanskie upravy & house lists.'},
    'мещанка': {'translit': 'meshchanka', 'meaning': 'Townswoman (feminine of meshchanin).'},
    'крестьянин': {'translit': 'krestyanin', 'meaning': 'Peasant (Krestyanstvo) — note qualifier: казенный/государственный (state peasant), удельный (appanage/crown), помещичий/крепостной (serf of named landowner!), or временнообязанный (post-1861).'},
    'крестьянка': {'translit': 'krestyanka', 'meaning': 'Peasant woman (feminine of krestyanin).'},
    'купец': {'translit': 'kupets', 'meaning': 'Merchant (1st, 2nd, or 3rd guild — Купечество); check merchant guild lists & Pamyatnye knizhki.'},
    'однодворец': {'translit': 'odnodvorets', 'meaning': 'Single-homestead descendant of 16th–17th c. southern border servitors (mainly Kursk, Voronezh, Tambov, Oryol, Belgorod, Sloboda Ukraine); retained freeholder status until 1866.'},
    'казак': {'translit': 'kazak', 'meaning': 'Cossack (Kazachestvo) — Zaporozhian/Malorossian, Don, Kuban, Terek, Ural, Orenburg, Siberian; check stanitsa & regimental lists (komput/reestr/posemeinye spiski).'},
    'священник': {'translit': 'svyashchennik', 'meaning': 'Orthodox priest (Dukhovenstvo clerical estate); check Eparchial Vedomosti, seminary lists & Klirichnye vedomosti (clergy service records — huge genealogical goldmine!).'},
    'дьячок': {'translit': 'dyachok', 'meaning': 'Church reader / sacristan (Dukhovenstvo); check Klirichnye vedomosti.'},
    'пономарь': {'translit': 'ponomar', 'meaning': 'Sexton / altar server (Dukhovenstvo); check Klirichnye vedomosti.'},
    'разночинец': {'translit': 'raznochinets', 'meaning': 'Person of mixed/non-standard social rank (educated commoner, minor official\'s child outside hereditary nobility).'},
    'инородец': {'translit': 'inorodets', 'meaning': 'Imperial legal category for non-Slavic/indigenous steppe, Siberian, Central Asian & nomadic subjects.'},
    'шляхтич': {'translit': 'shlyakhtich', 'meaning': 'Polish-Lithuanian petty nobility (Szlachta); after 1831/1863 Polish uprisings many unconfirmed szlachta in Ukraine/Belarus/Lithuania were reclassified as odnodvortsy or grazhdane.'},
    'солдат': {'translit': 'soldat', 'meaning': 'Imperial Russian soldier / retired soldier (отставной солдат / бессрочноотпускной); children were often registered as солдатские дети / кантонисты.'},
    'колонист': {'translit': 'kolonist', 'meaning': 'Foreign colonist (German, Mennonite, Bulgarian, Greek settler in New Russia / Volga / Volhynia); check Guardianship Committee (Kontora Opekunstva) rolls.'},
}

SOSLOVIE_LATIN_TO_CYR: dict[str, str] = {
    'dvoryanin': 'дворянин', 'dvoryanka': 'дворянка', 'dvoryanstvo': 'дворянин',
    'meshchanin': 'мещанин', 'meschanin': 'мещанин', 'meshchanka': 'мещанка',
    'krestyanin': 'крестьянин', 'krestianin': 'крестьянин', 'krestyanka': 'крестьянка',
    'kupets': 'купец', 'kupchestvo': 'купец',
    'odnodvorets': 'однодворец', 'odnodvortsy': 'однодворец',
    'kazak': 'казак', 'kozak': 'казак', 'cossack': 'казак',
    'svyashchennik': 'священник', 'dukhovenstvo': 'священник',
    'dyachok': 'дьячок', 'ponomar': 'пономарь',
    'raznochinets': 'разночинец', 'raznochintsy': 'разночинец',
    'inorodets': 'инородец', 'inorodtsy': 'инородец',
    'shlyakhtich': 'шляхтич', 'szlachcic': 'шляхтич', 'szlachta': 'шляхтич',
    'soldat': 'солдат', 'kolonist': 'колонист',
}

CYR_TO_LATIN_TABLE: dict[str, str] = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'ґ': 'g', 'д': 'd', 'е': 'e',
    'ё': 'yo', 'є': 'ye', 'ж': 'zh', 'з': 'z', 'и': 'i', 'і': 'i', 'ї': 'yi',
    'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p',
    'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ў': 'u', 'ф': 'f', 'х': 'kh',
    'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch', 'ъ': '', 'ы': 'y', 'ь': '',
    'э': 'e', 'ю': 'yu', 'я': 'ya', 'ѣ': 'e', 'ѳ': 'f', 'ѵ': 'i',
}


def modernize_pre1918_cyrillic(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    out = text
    if any(ch in out for ch in ('ѣ', 'Ѣ', 'і', 'І', 'ъ', 'Ъ', 'ѳ', 'Ѳ', 'ѵ', 'Ѵ')):
        notes.append('Detected pre-1918 Old Russian orthography letters (ѣ/і/ъ/ѳ/ѵ).')
    # Replace Old Russian letters
    rep = {
        'ѣ': 'е', 'Ѣ': 'Е',
        'і': 'и', 'І': 'И',
        'ѳ': 'ф', 'Ѳ': 'Ф',
        'ѵ': 'и', 'Ѵ': 'И',
    }
    for old_c, new_c in rep.items():
        out = out.replace(old_c, new_c)
    # Strip word-final hard sign ъ (keep medial hard signs)
    stripped = re.sub(r'([а-яА-ЯёЁіІѣѢѳѲѵѴ])[ъЪ](?=\b|[\s,.;:!?]|$)', r'\1', out)
    if stripped != out:
        notes.append('Stripped pre-1918 word-final hard sign (ъ).')
        out = stripped
    # Pre-1918 genitive/plural adjective endings in surnames/place names
    adj_patterns = [
        (r'аго\b', 'ого', '-аго -> -ого'),
        (r'яго\b', 'его', '-яго -> -его'),
        (r'ыя\b', 'ые', '-ыя -> -ые'),
        (r'ія\b', 'ие', '-ія -> -ие'),
        (r'ия\b', 'ие', '-ия (plural adj) -> -ие'),
    ]
    for pat, repl, desc in adj_patterns:
        if re.search(pat, out):
            notes.append(f'Detected pre-1918 ending ({desc}).')
            out = re.sub(pat, repl, out)
    return out, notes


def cyrillic_to_latin(text: str) -> str:
    res: list[str] = []
    for ch in text:
        low = ch.lower()
        if low in CYR_TO_LATIN_TABLE:
            mapped = CYR_TO_LATIN_TABLE[low]
            if ch.isupper() and mapped:
                mapped = mapped[0].upper() + mapped[1:]
            res.append(mapped)
        else:
            res.append(ch)
    return ''.join(res)


def decode_lithuanian_surname(token: str) -> dict[str, Any] | None:
    """Decompose Lithuanian gendered surname into male root, unmarried, married & neutral forms."""
    low = token.lower()
    # Check longest suffixes first (case/diacritic-tolerant)
    rules: list[tuple[str, str, str, list[str]]] = [
        # Married female
        ('uvienė', 'married_female', '-uvienė (married)', ['us']),
        ('uviene', 'married_female', '-uviene (married, ASCII)', ['us']),
        ('ienė', 'married_female', '-ienė (married)', ['as', 'is', 'us', 'ys', 'a', 'ė']),
        ('iene', 'married_female', '-iene (married, ASCII)', ['as', 'is', 'us', 'ys', 'a', 'e']),
        # Unmarried female (daughter)
        ('iūtė', 'unmarried_female', '-iūtė (unmarried daughter)', ['ius', 'is']),
        ('iute', 'unmarried_female', '-iute (unmarried daughter, ASCII)', ['ius', 'is']),
        ('aitė', 'unmarried_female', '-aitė (unmarried daughter)', ['as', 'a']),
        ('aite', 'unmarried_female', '-aite (unmarried daughter, ASCII)', ['as', 'a']),
        ('ytė', 'unmarried_female', '-ytė (unmarried daughter)', ['is', 'ys', 'ė']),
        ('yte', 'unmarried_female', '-yte (unmarried daughter, ASCII)', ['is', 'ys', 'e']),
        ('utė', 'unmarried_female', '-utė (unmarried daughter)', ['us']),
        ('ute', 'unmarried_female', '-ute (unmarried daughter, ASCII)', ['us']),
        # Male forms
        ('ius', 'male', '-ius (male)', ['ius']),
        ('as', 'male', '-as (male)', ['as']),
        ('is', 'male', '-is (male)', ['is']),
        ('ys', 'male', '-ys (male)', ['ys']),
        ('us', 'male', '-us (male)', ['us']),
        # Post-2003 gender-neutral or base -ė
        ('ė', 'neutral_or_female', '-ė (post-2003 gender-neutral female OR male/base -ė)', ['as', 'is', 'us', 'ė']),
    ]

    matched = None
    for suf, role, label, male_endings in rules:
        if low.endswith(suf) and len(low) > len(suf) + 1:
            matched = (suf, role, label, male_endings)
            break
    if not matched:
        return None

    suf, role, label, male_endings = matched
    stem_orig = token[: len(token) - len(suf)]
    stem_cap = stem_orig[0].upper() + stem_orig[1:] if stem_orig else stem_orig
    # Handle palatalized stem for -ius / -iūtė vs -is / -ytė
    stem_no_i = stem_cap[:-1] if (suf in ('iūtė', 'iute', 'ius') and stem_cap.endswith('i')) else stem_cap

    male_candidates: list[str] = []
    unmarried_candidates: list[str] = []
    married_candidates: list[str] = []
    neutral_candidates: list[str] = []

    if role == 'married_female':
        if suf in ('uvienė', 'uviene'):
            male_candidates.append(f'{stem_cap}us')
            unmarried_candidates.append(f'{stem_cap}utė')
            married_candidates.append(f'{stem_cap}uvienė')
            neutral_candidates.append(f'{stem_cap}ė')
        else:
            # e.g. Kazlauskienė -> Kazlauskas (primary if -sk-/-ck-), Butkienė -> Butkus/Butkis, Jonienė -> Jonas
            if stem_no_i.lower().endswith(('sk', 'ck', 'k', 'n', 'v', 'r', 't', 'd', 'l', 'm', 'b', 'p', 'z', 'ž', 'š')):
                for me in male_endings:
                    male_candidates.append(f'{stem_no_i}{me}')
                # If stem ends in 'k' (like Butkienė -> Butkus, Mickienė -> Mickus/Mickis), also offer -us
                if f'{stem_no_i}us' not in male_candidates:
                    male_candidates.append(f'{stem_no_i}us')
            else:
                for me in male_endings:
                    male_candidates.append(f'{stem_no_i}{me}')
            unmarried_candidates.extend([f'{stem_no_i}aitė', f'{stem_no_i}ytė', f'{stem_no_i}utė'])
            married_candidates.append(f'{stem_cap}ienė')
            neutral_candidates.append(f'{stem_cap}ė')
    elif role == 'unmarried_female':
        if suf in ('aitė', 'aite'):
            male_candidates.extend([f'{stem_cap}as', f'{stem_cap}a'])
            married_candidates.append(f'{stem_cap}ienė')
            unmarried_candidates.append(f'{stem_cap}aitė')
        elif suf in ('ytė', 'yte'):
            male_candidates.extend([f'{stem_cap}is', f'{stem_cap}ys', f'{stem_cap}ė'])
            married_candidates.append(f'{stem_cap}ienė')
            unmarried_candidates.append(f'{stem_cap}ytė')
        elif suf in ('iūtė', 'iute'):
            male_candidates.extend([f'{stem_no_i}ius', f'{stem_no_i}is'])
            married_candidates.extend([f'{stem_no_i}ienė', f'{stem_no_i}uvienė'])
            unmarried_candidates.append(f'{stem_no_i}iūtė')
        else:  # -utė
            male_candidates.append(f'{stem_cap}us')
            married_candidates.extend([f'{stem_cap}ienė', f'{stem_cap}uvienė'])
            unmarried_candidates.append(f'{stem_cap}utė')
        neutral_candidates.append(f'{stem_no_i}ė')
    elif role == 'male':
        male_candidates.append(f'{stem_cap}{suf}')
        if suf == 'as':
            unmarried_candidates.append(f'{stem_cap}aitė')
            married_candidates.append(f'{stem_cap}ienė')
        elif suf in ('is', 'ys'):
            unmarried_candidates.append(f'{stem_cap}ytė')
            married_candidates.append(f'{stem_cap}ienė')
        elif suf == 'ius':
            unmarried_candidates.append(f'{stem_cap}iūtė')
            married_candidates.extend([f'{stem_cap}ienė', f'{stem_cap}uvienė'])
        elif suf == 'us':
            unmarried_candidates.append(f'{stem_cap}utė')
            married_candidates.extend([f'{stem_cap}ienė', f'{stem_cap}uvienė'])
        neutral_candidates.append(f'{stem_cap}ė')
    else:  # neutral -ė
        male_candidates.extend([f'{stem_cap}as', f'{stem_cap}is', f'{stem_cap}us', f'{stem_cap}ė'])
        unmarried_candidates.extend([f'{stem_cap}aitė', f'{stem_cap}ytė', f'{stem_cap}utė'])
        married_candidates.append(f'{stem_cap}ienė')
        neutral_candidates.append(f'{stem_cap}ė')

    # Polonized / Russian Imperial equivalents for -skas / -ckas / -avičius
    historic_equivalents: list[str] = []
    primary_male = male_candidates[0] if male_candidates else token
    pm_low = primary_male.lower()
    if pm_low.endswith(('skas', 'skis', 'ckas', 'ckis')):
        pl_base = primary_male[:-2] + 'i'
        historic_equivalents.extend([pl_base, pl_base[:-1] + 'a'])
        if 'au' in pm_low:
            historic_equivalents.append(primary_male[:-2].replace('ausk', 'owski'))
            historic_equivalents.append(primary_male[:-2].replace('ausk', 'ovskiy'))
    if 'kazlausk' in pm_low:
        historic_equivalents.extend(['Kozłowski', 'Kozlowska', 'Козловский', 'Козловская'])
    if pm_low.endswith(('avicius', 'avičius', 'evicius', 'evičius')):
        historic_equivalents.append(re.sub(r'[ae]vi[cč]ius$', 'owicz', primary_male, flags=re.I))

    return {
        'detected_role': role,
        'suffix_pattern': label,
        'stem': stem_cap,
        'male_root_candidates': list(dict.fromkeys(male_candidates)),
        'unmarried_daughter_forms': list(dict.fromkeys(unmarried_candidates)),
        'married_wife_forms': list(dict.fromkeys(married_candidates)),
        'post_2003_neutral_forms': list(dict.fromkeys(neutral_candidates)),
        'imperial_polish_russian_equivalents': list(dict.fromkeys(historic_equivalents)),
    }


def decode_latvian_germanized(token: str) -> dict[str, Any]:
    """Generate Germanized <-> Modern Latvian orthography variants and male/female forms."""
    low = strip_accents(token).lower()
    variants: set[str] = {token}
    notes: list[str] = []

    # Germanized -> Latvian single-pass conversions
    de_to_lv = {
        'tsch': 'č', 'sch': 'š', 'ee': 'ie', 'eh': 'ē', 'oh': 'ō',
        'ah': 'ā', 'uh': 'ū', 'ih': 'ī', 'z': 'c', 'w': 'v',
    }
    de_pat = re.compile('|'.join(sorted(de_to_lv, key=len, reverse=True)), flags=re.I)

    def _sub_de(m: re.Match[str]) -> str:
        k = m.group(0).lower()
        rep = de_to_lv[k]
        notes.append(f'Germanized Baltic Pastor spelling "{m.group(0)}" -> Latvian "{rep}".')
        return rep.upper() if m.group(0)[0].isupper() else rep

    lv_cand = de_pat.sub(_sub_de, token)
    if lv_cand != token:
        variants.add(lv_cand)

    # Suffix rules
    suf_map = [
        ('neek', 'nieks', 'niece'),
        ('nieks', 'neek', 'niece'),
        ('ingk', 'iņš', 'iņa'),
        ('ing', 'iņš', 'iņa'),
        ('iņš', 'ing', 'iņa'),
        ('ins', 'iņš', 'iņa'),
        ('ait', 'aitis', 'aite'),
        ('ohn', 'ons', 'one'),
        ('sohn', 'sons', 'sone'),
        ('mann', 'manis', 'mane'),
    ]
    for pat, m_form, f_form in suf_map:
        if low.endswith(pat) and len(low) > len(pat) + 1:
            base = token[: len(token) - len(pat)]
            variants.update([base + m_form, base + f_form, base + pat])
            notes.append(f'Latvian/Germanized suffix "{pat}" <-> male "{m_form}" / female "{f_form}".')

    # Modern Latvian -> Germanized single-pass conversion (no chaining corruption)
    lv_to_de = {
        'š': 'sch', 'Š': 'Sch',
        'č': 'tsch', 'Č': 'Tsch',
        'ž': 'sch', 'Ž': 'Sch',
        'ņ': 'n', 'Ņ': 'N',
        'ļ': 'l', 'Ļ': 'L',
        'ķ': 'k', 'Ķ': 'K',
        'ģ': 'g', 'Ģ': 'G',
        'ie': 'ee', 'Ie': 'Ee',
        'ē': 'eh', 'Ē': 'Eh',
        'ā': 'ah', 'Ā': 'Ah',
        'ī': 'ih', 'Ī': 'Ih',
        'ū': 'uh', 'Ū': 'Uh',
        'c': 'z', 'C': 'Z',
        'v': 'w', 'V': 'W',
        'z': 's', 'Z': 'S',
    }
    lv_pat = re.compile('|'.join(sorted(lv_to_de, key=len, reverse=True)))
    de_cand = lv_pat.sub(lambda m: lv_to_de[m.group(0)], token)
    if de_cand != token:
        variants.add(de_cand)
        if token.lower().endswith('iņš'):
            variants.add(lv_pat.sub(lambda m: lv_to_de[m.group(0)], token[:-3]) + 'ing')

    # Gender inflection in Latvian (-s/-š/-is/-us male <-> -a/-e female)
    if low.endswith('is') and len(low) > 3:
        variants.add(token[:-2] + 'e')
    elif low.endswith(('s', 'š', 'us')) and len(low) > 3:
        stem = token[:-2] if low.endswith('us') else token[:-1]
        variants.add(stem + 'a')
    elif low.endswith('a') and len(low) > 3:
        variants.update([token[:-1] + 's', token[:-1] + 'us'])
    elif low.endswith('e') and len(low) > 3:
        variants.add(token[:-1] + 'is')

    return {'variants': sorted(variants), 'notes': list(dict.fromkeys(notes))}


def cmd_decode_slavic_baltic_names(args: argparse.Namespace) -> dict[str, Any]:
    raw_name = args.name.strip()
    group = args.group.strip().lower()
    tokens = [t for t in re.split(r'[\s,;]+', raw_name) if t]
    last_tok = tokens[-1] if tokens else raw_name
    norm_tokens = [strip_accents(t).lower() for t in tokens]

    detections: list[dict[str, Any]] = []
    variants: set[str] = {raw_name}
    firewalls: list[str] = []

    def want(g: str) -> bool:
        return group == 'all' or group == g

    # 1. East Slavic (Russian / Ukrainian / Belarusian) + Pre-1918 Orthography + Soslovie
    if want('east-slavic'):
        mod_cyr, ortho_notes = modernize_pre1918_cyrillic(raw_name)
        mod_tokens = [t for t in re.split(r'[\s,;]+', mod_cyr) if t]
        mod_norm_tokens = [strip_accents(t).lower() for t in mod_tokens]
        if mod_cyr != raw_name:
            variants.add(mod_cyr)
            variants.add(cyrillic_to_latin(mod_cyr))
        if ortho_notes:
            detections.append({
                'group': 'east-slavic',
                'pattern': 'Pre-1918 Old Russian Orthography',
                'modernized_cyrillic': mod_cyr,
                'modernized_latin': cyrillic_to_latin(mod_cyr),
                'notes': ortho_notes,
            })
        elif any('\u0400' <= ch <= '\u04ff' for ch in raw_name):
            variants.add(cyrillic_to_latin(raw_name))

        # Soslovie terms (check modernized Cyrillic + Latin)
        for tok, ntok in zip(mod_tokens, mod_norm_tokens):
            tl = tok.lower()
            if tl in SOSLOVIE_GLOSSARY:
                detections.append({
                    'group': 'east-slavic',
                    'pattern': f'Soslovie (Social Estate): {tok}',
                    'details': SOSLOVIE_GLOSSARY[tl],
                })
            elif ntok in SOSLOVIE_LATIN_TO_CYR:
                cyr_k = SOSLOVIE_LATIN_TO_CYR[ntok]
                detections.append({
                    'group': 'east-slavic',
                    'pattern': f'Soslovie (Social Estate): {tok} ({cyr_k})',
                    'details': SOSLOVIE_GLOSSARY[cyr_k],
                })

        # Patronymics & gendered endings (check modernized tokens + translit)
        for tok in mod_tokens:
            tl = tok.lower()
            lat_tok = cyrillic_to_latin(tok).lower() if any('\u0400' <= ch <= '\u04ff' for ch in tok) else strip_accents(tok).lower()
            if lat_tok.endswith(('ovich', 'evich', 'ich', 'ovna', 'evna', 'ichna')) or tl.endswith(('ович', 'евич', 'ич', 'овна', 'евна', 'ична')):
                detections.append({
                    'group': 'east-slavic',
                    'pattern': f'Patronymic / -ovich surname marker in "{tok}"',
                    'meaning': (
                        'In Russian, "-ovich/-evich/-ovna/-evna" is almost always a middle patronymic (father\'s given name); '
                        'in Belarusian and Ukrainian, "-ovich/-evich/-ich" is frequently a hereditary surname!'
                    ),
                })
            if lat_tok.endswith(('ov', 'ova', 'ev', 'eva', 'in', 'ina', 'skiy', 'skaya', 'sky', 'ska', 'cki', 'cka')):
                stem = re.sub(
                    r'(?:ская|ский|скій|ська|ський|ова|ов|ева|ев|ина|ин|цкая|цкий|skaya|skiy|ska|sky|ova|ov|eva|ev|ina|in|cka|cki)$',
                    '',
                    tok,
                    flags=re.I,
                )
                is_cyr = any('\u0400' <= ch <= '\u04ff' for ch in stem)
                lat_stem = cyrillic_to_latin(stem) if is_cyr else stem
                if len(stem) >= 2:
                    if lat_tok.endswith(('ov', 'ova')):
                        if is_cyr:
                            variants.update([f'{stem}ов', f'{stem}ова'])
                        variants.update([f'{lat_stem}ov', f'{lat_stem}ova', f'{lat_stem}off', f'{lat_stem}ow', f'{lat_stem}owa'])
                    elif lat_tok.endswith(('ev', 'eva')):
                        if is_cyr:
                            variants.update([f'{stem}ев', f'{stem}ева'])
                        variants.update([f'{lat_stem}ev', f'{lat_stem}eva', f'{lat_stem}eff', f'{lat_stem}ew', f'{lat_stem}ewa'])
                    elif lat_tok.endswith(('in', 'ina')):
                        if is_cyr:
                            variants.update([f'{stem}ин', f'{stem}ина'])
                        variants.update([f'{lat_stem}in', f'{lat_stem}ina'])
                    elif lat_tok.endswith(('skiy', 'skaya', 'sky', 'ska')):
                        if is_cyr:
                            variants.update([f'{stem}ский', f'{stem}ская', f'{stem}скій'])
                        variants.update([f'{lat_stem}skiy', f'{lat_stem}skaya', f'{lat_stem}sky', f'{lat_stem}ska', f'{lat_stem}ski'])
                detections.append({
                    'group': 'east-slavic',
                    'pattern': f'Gender-inflected East Slavic surname "{tok}"',
                    'meaning': 'Russian/Slavic adjectival and possessive surnames inflect for gender (-ov/-ova, -skiy/-skaya); search both male and female forms.',
                })
            if lat_tok.endswith(('enko', 'chuk', 'yuk', 'iuk', 'ak', 'uk', 'iv', 'yn', 'ko')):
                detections.append({
                    'group': 'east-slavic',
                    'pattern': f'Characteristic Ukrainian / Belarusian surname ending in "{tok}"',
                    'meaning': (
                        'Ukrainian surnames (-enko, -chuk, -yuk, -uk, -iv) generally do NOT inflect for feminine gender! '
                        'Beware Cyrillic->Latin Ukrainian Г (H vs G: Hryhoriy/Grigoriy) and И/І shifts.'
                    ),
                })
                if ntok.startswith('h'):
                    variants.add('G' + tok[1:])
                elif ntok.startswith('g'):
                    variants.add('H' + tok[1:])

        firewalls.append(
            'EAST SLAVIC PATRONYMIC & PEASANT SURNAME FIREWALL: Russian serfs and many peasants did NOT carry fixed hereditary '
            'surnames in 18th/early-19th c. Revizskie skazki—they appear by Given Name + Father\'s Given Name (or nickname), '
            'adopting fixed surnames often only after 1861 Emancipation! Also check Cossack/Old Believer estate qualifiers.'
        )

    # 2. Lithuanian Gendered Surnames
    if want('lithuanian'):
        lt_res = decode_lithuanian_surname(last_tok)
        if lt_res:
            detections.append({
                'group': 'lithuanian',
                'pattern': f'Lithuanian Gendered Surname ({lt_res["suffix_pattern"]})',
                'decomposition': lt_res,
            })
            for k in (
                'male_root_candidates', 'unmarried_daughter_forms',
                'married_wife_forms', 'post_2003_neutral_forms',
                'imperial_polish_russian_equivalents',
            ):
                variants.update(lt_res[k])
        firewalls.append(
            'LITHUANIAN GENDERED SURNAME FIREWALL: A single Lithuanian family carries THREE distinct surname endings in records: '
            'Male (-as/-is/-ys/-us), Unmarried Daughter (-aitė/-ytė/-utė/-iūtė), and Married Wife (-ienė/-uvienė), plus '
            'post-2003 neutral (-ė). In pre-1918 church books (written in Polish, Latin, or Russian), Lithuanian roots appear '
            'Polonized (-owski/-owicz/-ski) or Russified!'
        )

    # 3. Latvian Germanized Church Spellings
    if want('latvian'):
        lv_res = decode_latvian_germanized(last_tok)
        variants.update(lv_res['variants'])
        if lv_res['notes'] or group == 'latvian':
            detections.append({
                'group': 'latvian',
                'pattern': 'Latvian <-> Baltic German Church Orthography & Gender Inflection',
                'details': lv_res,
            })
        firewalls.append(
            'LATVIAN 1822–1835 EMANCIPATION & PASTOR-GERMAN SPELLING FIREWALL: Latvian serfs received hereditary surnames '
            'only after emancipation (Courland 1817/1822–1834, Livonia 1819/1822–1826, Latgale 1861+!). Pre-1918 German '
            'Lutheran pastors spelled Latvian vowels/consonants in German orthography (ee=ie, eh=ē, sch=š, z=c, w=v).'
        )

    # 4. Estonian 1816–1835 & Eestistamine
    if want('estonian'):
        et_low = strip_accents(last_tok).lower()
        german_rus_markers = ('mann', 'berg', 'stein', 'bach', 'feld', 'thal', 'wald', 'son', 'baum', 'ov', 'ev', 'ski', 'sky', 'berg')
        if any(et_low.endswith(m) for m in german_rus_markers) or group == 'estonian':
            detections.append({
                'group': 'estonian',
                'pattern': 'Estonian Surname Imposition (1816–1835) & 1935–1940 Eestistamine Screening',
                'meaning': (
                    'Between 1935 and 1940, ~200,000 Estonians Estonianized German/Russian/foreign surnames (e.g., Bergmann -> Mägi, '
                    'Ivanov -> Tamm/Jõgi) via official notices in Riigi Teataja Lisa. Search Rahvusarhiiv "Nimede eestistamine" '
                    'index to recover the pre-1935 surname, and Rahvusarhiiv Onomastika to map the 1816–1835 manor parish!'
                ),
            })
        # Common Estonian vowel/consonant variants (w <-> v, ü <-> y, õ <-> o, ä <-> a)
        et_v = last_tok.replace('w', 'v').replace('W', 'V').replace('ü', 'y').replace('õ', 'o').replace('ä', 'a')
        variants.add(et_v)
        firewalls.append(
            'ESTONIAN 1816–1835 & EESTISTAMINE FIREWALL: (1) Estonian peasants had NO surnames before emancipation (Estland 1816/1835, '
            'Livland 1819/1822–1826); Setomaa received surnames only in 1921! (2) Watch for 1935–1940 Eestistamine surname changes '
            'when bridging post-1935 Estonian/DP records back to pre-1935 Saaga church books.'
        )

    # 5. Carpatho-Rusyn / Lemko / Boyko / Hutsul
    if want('carpatho-rusyn'):
        cr_tok = last_tok
        cr_low = strip_accents(cr_tok).lower()
        cr_variants = {
            cr_tok,
            re.sub(r'cs', 'č', cr_tok, flags=re.I),
            re.sub(r'sz', 'š', cr_tok, flags=re.I),
            re.sub(r'zs', 'ž', cr_tok, flags=re.I),
            re.sub(r'cz', 'č', cr_tok, flags=re.I),
            re.sub(r'ly', 'l', cr_tok, flags=re.I),
        }
        if cr_low.endswith(('iak', 'yak', 'ak')):
            b = re.sub(r'(?:iak|yak|ak)$', '', cr_tok, flags=re.I)
            cr_variants.update([f'{b}iak', f'{b}yak', f'{b}ák', f'{b}ak', f'{b}jak'])
        if cr_low.endswith(('ich', 'icz', 'ic')):
            b = re.sub(r'(?:ich|icz|ic)$', '', cr_tok, flags=re.I)
            cr_variants.update([f'{b}ich', f'{b}icz', f'{b}ić', f'{b}ič'])
        variants.update(cr_variants)
        detections.append({
            'group': 'carpatho-rusyn',
            'pattern': 'Carpatho-Rusyn / Lemko / Boyko / Hutsul US Manifest & Orthography Drift',
            'us_manifest_ethnicity_labels': [
                'Ruthenian', 'Rusyn', 'Uhro-Rusyn', 'Austrian', 'Hungarian',
                'Slovak', 'Russian', 'Polish', 'Galician', 'Slavish', 'Czechoslovak',
            ],
            'script_warning': (
                'Same ancestor can appear in Hungarian Latin (cs/sz/zs/ly), Slovak Latin (č/š/ž), Polish Latin (cz/sz/ż/w), '
                'or Greek Catholic Church Slavonic/Cyrillic!'
            ),
        })
        firewalls.append(
            'CARPATHO-RUSYN / GALICIAN MANIFEST IDENTITY FIREWALL: A single Carpatho-Rusyn immigrant frequently appears as '
            '"Austrian" or "Polish" (if from Lemko/Boyko/Hutsul Austrian Galicia) OR "Hungarian" / "Slovak" / "Ruthenian" '
            '(if from Kingdom of Hungary Subcarpathian Rus: Zemplén, Sáros, Ung, Bereg, Ugocsa, Máramaros), and "Russian" '
            'after 1918/1920! Always anchor to exact village + Greek Catholic (Uniate) parish (Mukachevo or Prešov Eparchy).'
        )

    return {
        'status': 'DETERMINISTIC_COMPUTED',
        'input_name': raw_name,
        'group_filter': group,
        'detected_patterns': detections,
        'search_variants': sorted(v for v in variants if v),
        'critical_firewalls': firewalls,
    }


# =============================================================================
# 6. convert-julian-east-slavic (Exact Bijective Julian <-> Gregorian)
# =============================================================================
WEEKDAYS_FROM_JDN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

EAST_SLAVIC_MONTHS: dict[int, dict[str, str]] = {
    1: {'en': 'January', 'ru_old': 'Январь / Генварь', 'uk': 'Січень', 'be': 'Студзень', 'lt': 'Sausis', 'lv': 'Janvāris', 'et': 'Jaanuar'},
    2: {'en': 'February', 'ru_old': 'Февраль', 'uk': 'Лютий', 'be': 'Люты', 'lt': 'Vasaris', 'lv': 'Februāris', 'et': 'Veebruar'},
    3: {'en': 'March', 'ru_old': 'Мартъ', 'uk': 'Березень', 'be': 'Сакавік', 'lt': 'Kovas', 'lv': 'Marts', 'et': 'Märts'},
    4: {'en': 'April', 'ru_old': 'Апрѣль', 'uk': 'Квітень', 'be': 'Красавік', 'lt': 'Balandis', 'lv': 'Aprīlis', 'et': 'Aprill'},
    5: {'en': 'May', 'ru_old': 'Май', 'uk': 'Травень', 'be': 'Май / Травень', 'lt': 'Gegužė', 'lv': 'Maijs', 'et': 'Mai'},
    6: {'en': 'June', 'ru_old': 'Іюнь', 'uk': 'Червень', 'be': 'Чэрвень', 'lt': 'Birželis', 'lv': 'Jūnijs', 'et': 'Juuni'},
    7: {'en': 'July', 'ru_old': 'Іюль', 'uk': 'Липень', 'be': 'Ліпень', 'lt': 'Liepa', 'lv': 'Jūlijs', 'et': 'Juuli'},
    8: {'en': 'August', 'ru_old': 'Августъ', 'uk': 'Серпень', 'be': 'Жнівень', 'lt': 'Rugpjūtis', 'lv': 'Augusts', 'et': 'August'},
    9: {'en': 'September', 'ru_old': 'Сентябрь', 'uk': 'Вересень', 'be': 'Верасень', 'lt': 'Rugsėjis', 'lv': 'Septembris', 'et': 'September'},
    10: {'en': 'October', 'ru_old': 'Октябрь', 'uk': 'Жовтень', 'be': 'Кастрычнік', 'lt': 'Spalis', 'lv': 'Oktobris', 'et': 'Oktoober'},
    11: {'en': 'November', 'ru_old': 'Ноябрь', 'uk': 'Листопад', 'be': 'Лістапад', 'lt': 'Lapkritis', 'lv': 'Novembris', 'et': 'November'},
    12: {'en': 'December', 'ru_old': 'Декабрь', 'uk': 'Грудень', 'be': 'Снежань', 'lt': 'Gruodis', 'lv': 'Decembris', 'et': 'Detsember'},
}

TERRITORY_CALENDAR_REGIMES: dict[str, dict[str, Any]] = {
    'russia-rsfsr': {
        'label': 'Russia (Muscovy / Russian Empire / RSFSR)',
        'last_julian': '1918-01-31',
        'first_gregorian': '1918-02-14',
        'cutover_jdn': 2421639,  # 1918-02-14 Gregorian == 1918-02-01 Julian
        'notes': (
            'Sovnarkom decree: 31 Jan 1918 (OS) was followed by 14 Feb 1918 (NS), skipping Feb 1–13. '
            'White-held Siberia/Far East and remote parish/ZAGS books used Julian into 1919–1920; '
            'pre-1700 Muscovite records used Byzantine Anno Mundi (AM, Sept 1 new year).'
        ),
    },
    'ukraine-unr': {
        'label': 'Ukraine (UNR Central Rada vs. Soviet Eastern Ukraine vs. Galicia)',
        'last_julian': '1918-02-15',
        'first_gregorian': '1918-03-01',
        'cutover_jdn': 2421654,  # 1918-03-01 Gregorian == 1918-02-16 Julian
        'notes': (
            'Ukrainian People\'s Republic (UNR) switched 15 Feb 1918 (OS) -> 1 Mar 1918 (NS); Soviet-controlled '
            'Eastern Ukraine used 31 Jan -> 14 Feb 1918. Western Ukraine (Galicia) switched civilly in Oct 1582 '
            'under Poland-Lithuania (though Greek Catholic church books often kept Julian dates!).'
        ),
    },
    'belarus': {
        'label': 'Belarus (Grand Duchy of Lithuania / Western Krai / BSSR)',
        'last_julian': '1918-01-31',
        'first_gregorian': '1918-02-14',
        'cutover_jdn': 2421639,
        'notes': (
            'Catholic/state records used Gregorian 1582–1795 (Polish-Lithuanian Commonwealth); after 1795 Russian '
            'partitions, Tsarist/Orthodox books used Julian until German Ober Ost (1915 in western Belarus) or '
            '31 Jan -> 14 Feb 1918 (BSSR/eastern Belarus).'
        ),
    },
    'lithuania': {
        'label': 'Lithuania (GDL -> Imperial Russia -> German Ober Ost 1915 / Republic 1918)',
        'last_julian': '1915-11-14',
        'first_gregorian': '1915-11-28',
        'cutover_jdn': 2420830,  # 1915-11-28 Gregorian
        'notes': (
            'Užnemunė/Suwałki (Prussian/Congress Poland) used Gregorian continuously from 1582/1808! '
            'Kovno & Vilna Governorates used Julian 1795–1915, then switched to Gregorian under German Ober Ost '
            'occupation in 1915 (Nov 1915 military decree; May 1915 in earlier occupied pockets).'
        ),
    },
    'latvia': {
        'label': 'Latvia (Courland, Livonia & Latgale)',
        'last_julian': '1918-01-31',
        'first_gregorian': '1918-02-14',
        'cutover_jdn': 2421639,
        'notes': (
            'Courland switched in 1617 then reverted to Julian in 1796; German-occupied Courland (1915) & Riga '
            '(Sept 1917) adopted Gregorian early; remaining Livonia & Latgale switched Feb 1918 (1918–1919).'
        ),
    },
    'estonia': {
        'label': 'Estonia (Estland, Northern Livonia, Saaremaa & Setomaa)',
        'last_julian': '1918-01-31',
        'first_gregorian': '1918-02-14',
        'cutover_jdn': 2421639,
        'notes': (
            'Saaremaa/islands under German occupation switched Oct 1917; mainland Estonia switched 31 Jan 1918 -> '
            '14 Feb 1918; Setomaa (Petseri) Orthodox parishes completed transition 1918–1920.'
        ),
    },
    'galicia-transcarpathia-commonwealth': {
        'label': 'Galicia, Subcarpathian Rus, Bukovina & Congress Poland / Užnemunė',
        'last_julian': '1582-10-04',
        'first_gregorian': '1582-10-15',
        'cutover_jdn': 2299161,
        'notes': (
            'Civilly Gregorian since 1582 (Poland-Lithuania/Galicia), 1587 (Kingdom of Hungary/Subcarpathia), or 1775 '
            '(Habsburg Bukovina), EXCEPT Greek Catholic & Orthodox church registers frequently kept Julian dates!'
        ),
    },
}


def _gregorian_month_days(y: int, m: int) -> int:
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    is_leap = (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0))
    return 29 if is_leap else 28


def _julian_month_days(y: int, m: int) -> int:
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    return 29 if (y % 4 == 0) else 28


def gregorian_to_jdn(y: int, m: int, d: int) -> int:
    if not (1 <= m <= 12):
        raise ValueError(f'Invalid Gregorian month: {m}')
    max_d = _gregorian_month_days(y, m)
    if not (1 <= d <= max_d):
        raise ValueError(f'Invalid Gregorian day {d} for {y:04d}-{m:02d} (max {max_d})')
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - y_adj // 100 + y_adj // 400 - 32045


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


def julian_to_jdn(y: int, m: int, d: int) -> int:
    if not (1 <= m <= 12):
        raise ValueError(f'Invalid Julian month: {m}')
    max_d = _julian_month_days(y, m)
    if not (1 <= d <= max_d):
        raise ValueError(f'Invalid Julian day {d} for {y:04d}-{m:02d} (max {max_d})')
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - 32083


def jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = d - 4800 + (m // 10)
    return year, month, day


def _parse_iso_ymd(date_str: str) -> tuple[int, int, int]:
    m = re.fullmatch(r'(\d{1,4})[-/](\d{1,2})[-/](\d{1,2})', date_str.strip())
    if not m:
        raise ValueError(f'Expected YYYY-MM-DD (or YYYY/MM/DD) date, got: {date_str!r}')
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def cmd_convert_julian_east_slavic(args: argparse.Namespace) -> dict[str, Any]:
    src = args.source_calendar.strip().lower()
    territory = args.territory.strip().lower()
    y, m, d = _parse_iso_ymd(args.date)

    if src == 'julian':
        jdn = julian_to_jdn(y, m, d)
    elif src == 'gregorian':
        jdn = gregorian_to_jdn(y, m, d)
    else:
        raise ValueError(f'Unsupported calendar: {src}')

    jy, jm, jd = jdn_to_julian(jdn)
    gy, gm, gd = jdn_to_gregorian(jdn)
    weekday = WEEKDAYS_FROM_JDN[jdn % 7]

    # Exact day offset: difference between Gregorian calendar tuple and Julian calendar tuple
    # Using JDN of same Y-M-D interpreted in Gregorian minus JDN of Julian, or simpler:
    # For the same instant (jdn), Gregorian date is ahead of Julian date by:
    # gregorian_to_jdn(gy, gm, gd) - julian_to_jdn(gy, gm, gd)? Wait:
    # Offset = julian_to_jdn(gy, gm, gd) - gregorian_to_jdn(gy, gm, gd)!
    # Check: 1918-02-14 Greg == 1918-02-01 Jul -> 14 - 1 = +13 days.
    # julian_to_jdn(1918, 2, 14) - gregorian_to_jdn(1918, 2, 14) = 13!
    # Check: 1900-03-13 Greg == 1900-02-29 Jul -> julian_to_jdn(1900, 3, 13) - gregorian_to_jdn(1900, 3, 13) = 13.
    # Check: 1850-05-01 Jul == 1850-05-13 Greg -> julian_to_jdn(1850, 5, 13) - gregorian_to_jdn(1850, 5, 13) = 12.
    # Check: 1582-10-05 Jul == 1582-10-15 Greg -> 10.
    offset_days = julian_to_jdn(gy, gm, gd) - gregorian_to_jdn(gy, gm, gd)

    # Pre-1700 Russian Byzantine Anno Mundi (Creation Era: Sept 1 New Year)
    am_year = jy + 5509 if jm >= 9 else jy + 5508

    warnings: list[str] = []
    if (jm == 2 and jd == 29) and jy in (1700, 1800, 1900):
        warnings.append(
            f'Julian century-year leap day trap: {jy} WAS a Julian leap year (Feb 29 existed in the Russian Empire), '
            'so the Julian->Gregorian offset increased by +1 day right after Feb 28/29!'
        )

    terr_list = list(TERRITORY_CALENDAR_REGIMES.keys()) if territory == 'all' else [territory]
    territory_assessments: dict[str, Any] = {}
    for tk in terr_list:
        reg = TERRITORY_CALENDAR_REGIMES[tk]
        cut_jdn = reg['cutover_jdn']
        active_civil = 'Julian (Old Style)' if jdn < cut_jdn else 'Gregorian (New Style)'
        if tk == 'russia-rsfsr' and src == 'gregorian' and gregorian_to_jdn(1918, 2, 1) <= jdn < gregorian_to_jdn(1918, 2, 14):
            warnings.append('RSFSR Feb 1–13, 1918 was skipped when jumping from Jan 31 (OS) to Feb 14 (NS).')
        if tk == 'ukraine-unr' and src == 'gregorian' and gregorian_to_jdn(1918, 2, 16) <= jdn < gregorian_to_jdn(1918, 3, 1):
            warnings.append('UNR Ukraine Feb 16–28, 1918 was skipped when jumping from Feb 15 (OS) to Mar 1 (NS).')
        territory_assessments[tk] = {
            'label': reg['label'],
            'civil_calendar_in_force': active_civil,
            'last_julian_date': reg['last_julian'],
            'first_gregorian_date': reg['first_gregorian'],
            'notes': reg['notes'],
        }

    return {
        'status': 'DETERMINISTIC_COMPUTED',
        'input_calendar': src,
        'input_date': f'{y:04d}-{m:02d}-{d:02d}',
        'julian_day_number': jdn,
        'weekday': weekday,
        'julian_old_style': {
            'iso': f'{jy:04d}-{jm:02d}-{jd:02d}',
            'year': jy,
            'month': jm,
            'day': jd,
            'month_names': EAST_SLAVIC_MONTHS[jm],
            'byzantine_anno_mundi_year': am_year,
            'byzantine_note': 'Used in Muscovite Russia before Peter I\'s 1700-01-01 reform (Sept 1 New Year: AM = AD + 5508/5509).',
        },
        'gregorian_new_style': {
            'iso': f'{gy:04d}-{gm:02d}-{gd:02d}',
            'year': gy,
            'month': gm,
            'day': gd,
            'month_names': EAST_SLAVIC_MONTHS[gm],
        },
        'julian_to_gregorian_offset_days': offset_days,
        'warnings': warnings,
        'territory_regimes': territory_assessments,
    }


# =============================================================================
# 7. route-east-slavic-baltic (Deep VERIFIED vs DOCUMENTED 7-Corridor Playbooks)
# =============================================================================
CORRIDOR_PLAYBOOKS: dict[str, dict[str, Any]] = {
    'russia-imperial-soviet': {
        'title': 'Russia (Muscovy, Imperial Governorates, Siberia, Soviet & Harbin Émigrés)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve historical guberniya/uezd/city renames (Saint Petersburg↔Petrograd↔Leningrad, Tsaritsyn↔Stalingrad↔Volgograd, Vyatka↔Kirov, Königsberg↔Kaliningrad, Harbin).',
            'ia-east-slavic (--scope pamyatnye-vsya-rossiya & --scope diaspora-harbin-emigre): Search Pamyatnye knizhki, Vsya Rossiya, Ves Peterburg/Moskva & Harbin émigré directories.',
            'nara-slavic-baltic (--scope russia-consular): Search US State Dept Petrograd, Moscow, Odessa, Vladivostok & Harbin consular records + RG 85 INS manifests.',
            'europeana-baltic-slavic (--group russia): Search European Imperial Russian & émigré maps, portraits & newspapers.',
        ],
        'documented_archives': [
            {
                'archive': 'Regional Russian State Archives — Metricheskie knigi, Ispovednye vedomosti & 10 Revizskie skazki (1719–1858)',
                'status': 'DOCUMENTED (Regional Archive Portals / FamilySearch Microfilms / Onsite)',
                'coverage': (
                    'Core Tsarist genealogical spine: Orthodox/other-confession Metricheskie knigi (1722–1918), annual '
                    'Orthodox Ispovednye vedomosti household confession lists (1737–1917), and the 10 Revizskie skazki '
                    '(1st 1719–27 through 10th 1857–58). Early 1st–3rd revisions & pre-1700 Scribal Books sit in RGADA (Moscow).'
                ),
            },
            {
                'archive': 'Surviving 1897 All-Russian Census Pockets & Central Archives (RGIA, GARF, TsGIA SPb)',
                'status': 'DOCUMENTED (Regional Archives / RGIA St. Petersburg / GARF Moscow)',
                'coverage': (
                    'Most 1897 census sheets were destroyed after tabulation, EXCEPT major surviving pockets in Tobolsk/Tyumen, '
                    'Perm, Arkhangelsk, Samara, Kursk, Baku & more! RGIA holds Dvoryanstvo Heraldry (Fond 1343) & Synod files; '
                    'GARF holds Soviet central state, White Army & émigré collections.'
                ),
            },
            {
                'archive': 'WWII & Repression Portals — Pamyat Naroda, OBD Memorial, Podvig Naroda & OpenList / Memorial',
                'status': 'DOCUMENTED (Public Web Portals / Regional MVD & FSB Archives)',
                'coverage': (
                    'Pamyat Naroda & OBD Memorial index millions of WWII Red Army service, casualty, POW & award cards; '
                    'OpenList (openlist.wiki) indexes 3M+ Stalinist Great Terror, kulak deportation & GULAG rehabilitation records.'
                ),
            },
            {
                'archive': 'Harbin White Émigré Files — BREM (Bureau of Russian Emigrants in Manchuria, 1934–1945)',
                'status': 'DOCUMENTED (State Archive of Khabarovsk Krai — GAKhK, Fond R-830)',
                'coverage': (
                    'Over 90,000 detailed Russian/Ukrainian/Jewish/Baltic refugee questionnaires from Manchuria (Harbin, '
                    'Chinese Eastern Railway) containing autobiographies, pre-1917 birthplaces, photos & family members.'
                ),
            },
        ],
        'key_firewalls': [
            '1897 Census Destruction Firewall: Do NOT assume 1897 sheets survive uniformly—verify province-by-province survival first!',
            'Russian 75-Year Privacy & Archival Access Law: ZAGS civil registry records (post-1918) under 100 years (or 75 years for archive transfers) require proof of direct kinship.',
            'Fake Nobility / Romanov Survival Myth Firewall: Never extrapolate peasant surnames into Rurikid/Boyar/Romanov lineages without primary RGIA Fond 1343 or guberniya heraldry proof.',
        ],
    },
    'ukraine-all-regions': {
        'title': 'Ukraine (Right-Bank, Left-Bank Cossack, Sloboda, New Russia, Galicia, Bukovina & Zakarpattia)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Ukrainian/Polish/Russian/Austrian/Hungarian town names (Kyiv/Kiev, Lviv/Lwów/Lemberg, Odesa/Odessa, Chernihiv/Chernigov, Ivano-Frankivsk/Stanisławów, Chernivtsi/Czernowitz).',
            'ia-east-slavic (--scope ukraine-galicia-rusyn): Search Galician schematismuses, Ukrainian directories & guberniya yearbooks.',
            'nara-slavic-baltic (--scope ukraine-galicia & --scope wwii-dp-iro): Search US immigration, Kiev/Odessa consular & post-WWII DP camp records.',
            'europeana-baltic-slavic (--group ukraine-galicia): Search European Galician, Bukovinian & Ukrainian historical collections.',
        ],
        'documented_archives': [
            {
                'archive': 'Ukraine State Archives & Historic FamilySearch Digitization Wave (TsDIAK, TsDIAL, DAKO, DAOO, DAKhO, DAChO, DACO)',
                'status': 'DOCUMENTED (Regional Archive Websites / WikiTree & FamilySearch Catalog Digitization)',
                'coverage': (
                    'Massive ongoing digitization of TsDIAK (Kiev Right/Left-Bank metrics, Cossack registers, Revizskie skazki), '
                    'TsDIAL (Lviv Greek Catholic & Austrian Galicia), DAKO (Kiev Oblast — huge 1897 Census pocket!), DAKhO (Kharkiv '
                    '1897 Census & Sloboda Cossacks), DAChO (Chernihiv 1765–69 Rumyantsev Census & 1897 pocket), DAOO (Odesa), DACO (Bukovina).'
                ),
            },
            {
                'archive': 'Open SBU Repression Archives & National Bank of Repressed (Holodomor / Great Terror)',
                'status': 'DOCUMENTED (Declassified Ukrainian SBU / State Archive Portals)',
                'coverage': (
                    'Ukraine opened former KGB/NKVD (SBU) repression dossiers from 1917–1991: declassified criminal files, '
                    '1932–1933 Holodomor victim books, 1937–1938 Great Terror interrogations, and post-WWII deportation records.'
                ),
            },
            {
                'archive': 'Warsaw AGAD Zabuzhanski Collection (Eastern Galicia Greek Catholic, Roman Catholic & Jewish Registers)',
                'status': 'DOCUMENTED (AGAD / Szukaj w Archiwach)',
                'coverage': (
                    'Duplicate Lviv/Przemyśl/Stanisławów/Tarnopol metrical books evacuated to Warsaw after WWII—essential '
                    'companion to TsDIAL Lviv for 1784–1944 Galician families.'
                ),
            },
        ],
        'key_firewalls': [
            'Three-Empire Split Firewall: Pre-1918 Ukraine spanned Russian Empire (Metricheskie knigi, Revizskie skazki, Ispovednye vedomosti), Austrian Galicia/Bukovina (Latin/Polish/German parish Matriken with Hausnummer), and Hungarian Subcarpathia (1895 civil + Greek Catholic)!',
            '1918 Dual Calendar Split: UNR Ukraine switched 15 Feb -> 1 Mar 1918; Soviet Ukraine used 31 Jan -> 14 Feb 1918; Galicia used 1582 Gregorian civilly + Julian church feasts.',
            '75-Year Ukrainian Privacy Rule: Post-1940s ZAGS vital records require kinship proof; pre-1940s archival records are open.',
        ],
    },
    'belarus-niab': {
        'title': 'Belarus (NIAB Minsk/Grodno, Grand Duchy of Lithuania & Interwar Polish Kresy)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Belarusian/Polish/Russian/Lithuanian names (Minsk/Mińsk, Hrodna/Grodno, Brest/Brześć Litewski, Navahrudak/Nowogródek, Pinsk, Polotsk).',
            'ia-east-slavic (--scope belarus-litva): Search Pamyatnye knizhki (Vilna, Minsk, Grodno, Vitebsk, Mogilev) & Kresy directories.',
            'nara-slavic-baltic (--scope immigration-naturalization): Search US ship manifests & naturalizations citing Minsk/Grodno/Vilna/Vitebsk/Brest.',
            'europeana-baltic-slavic (--group belarus): Search European Polish-Lithuanian & Belarusian archival holdings.',
        ],
        'documented_archives': [
            {
                'archive': 'NIAB (National Historical Archive of Belarus — Minsk & Grodno) & Radzima.net',
                'status': 'DOCUMENTED (NIAB Reading Rooms/Paid Requests & Radzima.net Index Portal)',
                'coverage': (
                    'NIAB Minsk holds pre-1917 files for Minsk, Vitebsk, and Mogilev Governorates (Revizskie skazki, '
                    'Orthodox/Catholic/Uniate/Jewish metrical books, Szlachta confirmations); NIAB Grodno holds Grodno Governorate. '
                    'Radzima.net indexes Belarusian parishes, estates & survivor lists.'
                ),
            },
            {
                'archive': 'FamilySearch Belarus Microfilms & Interwar Polish Kresy Archives (1921–1939)',
                'status': 'DOCUMENTED (FamilySearch / Polish State Archives / AGAD)',
                'coverage': (
                    'Western Belarus (Wilno, Nowogródek, Polesie Voivodeships) belonged to the Second Polish Republic in 1921–1939—'
                    'check Polish parish registries, military/Osadnicy files & post-1945 repatriation lists alongside NIAB.'
                ),
            },
        ],
        'key_firewalls': [
            '1839 Polotsk Uniate Abolition Firewall: Greek Catholic (Uniate) parishes in Belarus were forcibly merged into the Russian Orthodox Church in 1839. If a pre-1839 Catholic/Uniate family disappears, switch immediately to Orthodox Metricheskie knigi!',
            '1868 Cyrillic Mandate (Western Krai): Roman Catholic registers in Belarus/Lithuania were forced from Polish/Latin into Russian Cyrillic after the 1863 January Uprising.',
            'Vilna Governorate Overlap: Vilna Governorate spanned modern Lithuania AND northwestern Belarus (Vileika, Disna, Oshmyany, Lida)!',
        ],
    },
    'lithuania-epaveldas-lvia': {
        'title': 'Lithuania (ePaveldas, LVIA, Kovno/Vilna/Suwałki & Klaipėda/Memel)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Lithuanian/Polish/Russian/German place names (Vilnius/Wilno, Kaunas/Kowno, Klaipėda/Memel, Šiauliai/Szawle, Panevėžys/Poniewież).',
            'ia-east-slavic (--scope belarus-litva & --scope baltic-adressbuch): Search Kovno/Vilna Pamyatnye knizhki & Memel Adreßbücher.',
            'nara-slavic-baltic (--scope baltic-states & --scope wwii-dp-iro): Search US Kovno/Kaunas consular files & post-WWII Lithuanian DP camp lists.',
            'europeana-baltic-slavic (--group lithuania): Search European Lithuanian manuscripts, maps & photos.',
        ],
        'documented_archives': [
            {
                'archive': 'ePaveldas (epaveldas.lt) & LVIA (Lithuanian State Historical Archives, Vilnius)',
                'status': 'DOCUMENTED (Free Browse Portals & LVIA Reading Room / Online Viewers)',
                'coverage': (
                    'Digitized Roman Catholic, Evangelical Lutheran, Orthodox, Old Believer & Jewish metrical books from '
                    'Kovno, Vilna & Suwałki Governorates, plus 1795–1858 Revizskie skazki, 1919–1940 passport cards & interwar files.'
                ),
            },
            {
                'archive': 'Klaipėda (Memelland) & Lithuania Minor (East Prussia)',
                'status': 'DOCUMENTED (Klaipėda Archive / German EZAB & GStA PK Berlin)',
                'coverage': (
                    'Memel/Klaipėda belonged to Prussia/Germany until 1923 (and 1939–1945): check German Lutheran Kirchenbücher '
                    'and civil Standesamt (from Oct 1874) rather than Russian Revizskie skazki!'
                ),
            },
        ],
        'key_firewalls': [
            'Lithuanian Gendered Surname Firewall: Always expand Male (-as/-is/-us) <-> Unmarried Daughter (-aitė/-ytė/-utė) <-> Married Wife (-ienė) <-> Polonized (-ski/-owicz)!',
            'Suwałki/Užnemunė Napoleonic Civil Registry (1808+): Unlike Kovno/Vilna, Suwałki Governorate kept Polish-style Napoleonic civil/parish books in Polish (until 1868 Cyrillic) and stayed Gregorian!',
            '1915 Ober Ost Calendar Switch: Kovno & Vilna switched from Julian to Gregorian under German military rule in 1915.',
        ],
    },
    'latvia-raduraksti': {
        'title': 'Latvia (Raduraksti LVVA — Livland, Kurland & Latgale)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Latvian/German/Russian place names (Rīga, Liepāja/Libau, Daugavpils/Dünaburg/Dvinsk, Jelgava/Mitau, Ventspils/Windau, Cēsis/Wenden).',
            'europeana-baltic-slavic (--group latvia): Search European Baltic-German & Latvian heritage collections.',
            'ia-east-slavic (--scope baltic-adressbuch): Search Riga, Mitau, Libau & Livland/Kurland Baltic Adreßbücher.',
            'nara-slavic-baltic (--scope baltic-states & --scope wwii-dp-iro): Search US Riga consular dispatches, Libau emigration & Latvian DP camp files.',
        ],
        'documented_archives': [
            {
                'archive': 'Raduraksti (raduraksti.arhivi.lv) — Latvian State Historical Archives (LVVA)',
                'status': 'DOCUMENTED (Free Registration / Browse Portal)',
                'coverage': (
                    'Exceptional online digitized collection: Lutheran, Catholic, Orthodox, Old Believer, Baptist & Jewish '
                    'metrical books (17th c.–1909+), Soul Revisions (Dvēseļu revīzijas 1782–1858), surviving 1897 All-Russian '
                    'Census pockets (Courland/Livonia), and Riga City Passport/House Books (1890s–1940)!'
                ),
            },
        ],
        'key_firewalls': [
            'Latgale vs. Courland/Livonia Firewall: Latgale (Daugavpils/Rēzekne/Ludza) belonged to Vitebsk Governorate (Catholic, Old Believer & Russian serf emancipation 1861!), NOT Lutheran Livland/Kurland (emancipation 1817–1826)!',
            'Germanized Church Spelling Firewall: Pre-1918 Lutheran pastors wrote Latvian surnames in German (ee=ie, eh=ē, sch=š, z=c, w=v).',
            '1822–1835 Surname Adoption: Latvian serfs had only farmstead names (mājas vārds) + given name before emancipation surname rolls.',
        ],
    },
    'estonia-saaga': {
        'title': 'Estonia (Saaga Rahvusarhiiv, Onomastika, 1816–1835 Manors & 1935–1940 Eestistamine)',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Estonian/German/Russian place names (Tallinn/Reval, Tartu/Dorpat/Derpt/Yuryev, Pärnu/Pernau, Narva, Kuressaare/Arensburg, Valga/Walk).',
            'europeana-baltic-slavic (--group estonia): Search Estonian & Baltic-German archival documents, portraits & maps.',
            'ia-east-slavic (--scope baltic-adressbuch): Search Reval/Dorpat/Estland Baltic Adreßbücher & German-Estonian chronicles.',
            'nara-slavic-baltic (--scope baltic-states & --scope wwii-dp-iro): Search US Tallinn/Reval consular files & post-WWII Estonian DP records.',
        ],
        'documented_archives': [
            {
                'archive': 'Saaga — National Archives of Estonia (ra.ee / Rahvusarhiiv, Tartu & Tallinn)',
                'status': 'DOCUMENTED (Free Registration / Digitized Image Portal + Onomastika & Eestistamine Indexes)',
                'coverage': (
                    'World-class digitized archive: Lutheran Personaalraamatud (parish family books listing whole multi-generation '
                    'households!), Orthodox meetrikaraamatud, Hinge-loendused (Soul Revisions 1782–1858), Rahvusarhiiv '
                    'Onomastika (mapping 1816–1835 imposed surnames by manor), and Nimede eestistamine (1935–1940 surname changes).'
                ),
            },
        ],
        'key_firewalls': [
            '1816–1835 Surname Imposition (Priinimede Panemine) Firewall: Before Estland (1816/1835) and Livland (1819/1822–1826) emancipations, peasants used farmstead name + given name; Setomaa (Petseri) had NO surnames until 1921!',
            '1935–1940 Eestistamine Firewall: ~200,000 Estonians replaced German/Russian surnames with Estonian names via Riigi Teataja Lisa—always check Nimede eestistamine before jumping to pre-1935 church books.',
            'Tartu = Dorpat / Derpt / Yuryev: Search all four names across German, pre-1893 Russian, 1893–1918 Russian, and Estonian eras.',
        ],
    },
    'carpatho-rusyn-old-believers': {
        'title': 'Carpatho-Rusyn (Lemko, Boyko, Hutsul, Subcarpathian) & Old Believer (Staroobryadtsy) Communities',
        'verified_live_cli_steps': [
            'wikidata-slavic-baltic: Resolve Carpathian & Old Believer hubs (Uzhhorod/Ungvár, Mukachevo/Munkács, Prešov/Eperjes, Sanok, Starodub, Vetka, Daugavpils, Peipsi/Mustvee).',
            'ia-east-slavic (--scope ukraine-galicia-rusyn): Search Galician/Carpathian schematismuses, Rusyn & Old Believer histories.',
            'nara-slavic-baltic (--scope immigration-naturalization): Search US manifests with "Ruthenian", "Austrian", "Hungarian", "Slovak" & "Russian" drift.',
            'europeana-baltic-slavic (--group carpatho-rusyn): Search European Ruthenian, Galician, Bukovinian & Carpathian collections.',
        ],
        'documented_archives': [
            {
                'archive': 'Carpatho-Rusyn Greek Catholic Eparchies (Mukachevo / Uzhhorod, Prešov, Przemyśl) & 1947 Akcja Wisła',
                'status': 'DOCUMENTED (State Archive of Zakarpattia DAZO / Štátny archív Prešov / Polish Archives)',
                'coverage': (
                    'Greek Catholic (Uniate) metrical books in Mukachevo/Uzhhorod (DAZO), Prešov/Košice (Slovakia, FamilySearch '
                    'microfilms), and Przemyśl/Sanok (Poland/AGAD); post-1947 Lemko/Boyko families in Poland trace via Akcja Wisła resettlement lists.'
                ),
            },
            {
                'archive': 'Old Believer (Staroobryadtsy) — Post-1874 Police/Volost Registers, Pomorian & Lipovan Archives',
                'status': 'DOCUMENTED (LVVA Raduraksti Latvia, Saaga Peipsi Estonia, NIAB Vetka/Starodub & Russian Archives)',
                'coverage': (
                    'Before April 19, 1874, Old Believers (Bespopovtsy & Popovtsy) had NO state-recognized parish books—check '
                    'Revizskie skazki, merchant/meshchane lists, Raskolnik special registers & sometimes forced Orthodox entries; '
                    'from 1874–1905 check Police/Volost Old Believer metrical books; post-1905 Freedom of Conscience books.'
                ),
            },
        ],
        'key_firewalls': [
            'Carpatho-Rusyn US Manifest Identity Chaos: One village produced "Ruthenian", "Austrian", "Hungarian", "Slovak", "Polish", "Russian", and "Slavish" manifests! Anchor to village + Greek Catholic parish.',
            'Pre-1874 Old Believer Gap Firewall: Do NOT expect pre-1874 Old Believer parish metrical books—use Revizskie skazki, Latgale/Peipsi community ledgers, and Raskolnik fiscal rolls.',
        ],
    },
}


def cmd_route_east_slavic_baltic(args: argparse.Namespace) -> dict[str, Any]:
    corridor = args.corridor.strip().lower()
    pb = CORRIDOR_PLAYBOOKS[corridor]
    year_note = None
    if args.year is not None:
        y = args.year
        if 1719 <= y <= 1858:
            year_note = (
                f'Year {y} falls inside the 10 Imperial Russian Revizskie skazki era (1719–1858; note Baltic/Right-Bank/Belarusian '
                'territories enter starting with the 4th/5th revisions 1782/1795 and Baltic emancipation 1816–1835).'
            )
        elif y == 1839 and corridor in ('belarus-niab', 'lithuania-epaveldas-lvia', 'ukraine-all-regions'):
            year_note = '1839 Polotsk Synod: Greek Catholic (Uniate) parishes in Belarus/Lithuania/Right-Bank were merged into Russian Orthodoxy.'
        elif y == 1897:
            year_note = '1897 All-Russian Census year: check surviving province pockets (Kiev, Kharkov, Chernihiv, Courland, Livonia, Estland, Tobolsk, Perm, etc.).'
        elif 1915 <= y <= 1920:
            year_note = f'Year {y}: WWI displacement, Ober Ost (1915) vs. Feb 1918 Julian->Gregorian switch (+13 days) & Imperial->Independence transition.'
        elif 1935 <= y <= 1940 and corridor == 'estonia-saaga':
            year_note = f'Year {y}: Peak Estonianization (Eestistamine) surname-change period (1935–1940) — check Riigi Teataja Lisa / Nimede eestistamine!'
        elif 1930 <= y <= 1953:
            year_note = f'Year {y}: Stalinist collectivization/Holodomor (1932–33), Great Terror (1937–38), WWII (Pamyat Naroda) & 1940–49 Baltic/Ukrainian deportations (OpenList/SBU).'
        elif y >= 1950:
            year_note = f'Year {y}: Subject to 75–100 year statutory living-privacy closures across Russia, Ukraine, Belarus & EU/Baltic GDPR.'
        else:
            year_note = f'Target year {y}: cross-check Julian Old Style vs. Gregorian New Style and regional sovereignty shifts.'

    return {
        'status': 'DOCUMENTED_ROUTING_PLAYBOOK',
        'corridor': corridor,
        'title': pb['title'],
        'target_year': args.year,
        'year_specific_guidance': year_note,
        'verified_live_cli_steps': pb['verified_live_cli_steps'],
        'documented_archives': pb['documented_archives'],
        'key_firewalls': pb['key_firewalls'],
    }


# =============================================================================
# CLI Parser & Output Writer
# =============================================================================
def _emit(payload: dict[str, Any], output_path: str | None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if output_path:
        out_dir = os.path.dirname(os.path.abspath(output_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
        summary = {
            'status': payload.get('status'),
            'output_file': output_path,
            'bytes_written': len(text.encode('utf-8')) + 1,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='east_slavic_baltic_cli.py',
        description='Russian, Ukrainian, Belarusian, Carpatho-Rusyn & Baltic Genealogy CLI (100% stdlib).',
    )
    sub = p.add_subparsers(dest='command', required=True)

    # 1. wikidata-slavic-baltic
    wd = sub.add_parser(
        'wikidata-slavic-baltic',
        help='Live Wikidata place/person resolver across ru, uk, be, lt, lv, et, pl, de, en + P625',
    )
    wd.add_argument('--query', required=True, help='Town, guberniya, uezd, or person name')
    wd.add_argument('--language', default='en', help='Initial search language (default: en)')
    wd.add_argument('--kind', choices=['all', 'place', 'person'], default='all')
    wd.add_argument('--limit', type=int, default=5)
    wd.add_argument('--output', help='Optional JSON output path')

    # 2. europeana-baltic-slavic
    eu = sub.add_parser(
        'europeana-baltic-slavic',
        help='Live Europeana v2 search for Baltic & East Slavic archival records, photos & newspapers',
    )
    eu.add_argument('--query', required=True, help='Search terms')
    eu.add_argument(
        '--group',
        choices=['all', 'baltic', 'estonia', 'latvia', 'lithuania', 'ukraine-galicia', 'belarus', 'russia', 'carpatho-rusyn'],
        default='all',
    )
    eu.add_argument('--media-type', choices=['ALL', 'TEXT', 'IMAGE', 'SOUND', 'VIDEO'], default='ALL')
    eu.add_argument('--limit', type=int, default=15)
    eu.add_argument('--output', help='Optional JSON output path')

    # 3. ia-east-slavic
    ia = sub.add_parser(
        'ia-east-slavic',
        help='Live Internet Archive search for Pamyatnye knizhki, Vsya Rossiya, Baltic Adreßbücher & directories',
    )
    ia.add_argument('--query', required=True, help='Search terms')
    ia.add_argument(
        '--scope',
        choices=[
            'all', 'pamyatnye-vsya-rossiya', 'baltic-adressbuch',
            'ukraine-galicia-rusyn', 'belarus-litva', 'diaspora-harbin-emigre',
        ],
        default='all',
    )
    ia.add_argument('--sort', choices=['relevance', 'downloads', 'date'], default='relevance')
    ia.add_argument('--limit', type=int, default=15)
    ia.add_argument('--page', type=int, default=1)
    ia.add_argument('--output', help='Optional JSON output path')

    # 4. nara-slavic-baltic
    nara = sub.add_parser(
        'nara-slavic-baltic',
        help='Live NARA Catalog v3 search for Russian, Ukrainian & Baltic consular, INS & WWII DP files',
    )
    nara.add_argument('--query', default='', help='Search query (required unless --naid)')
    nara.add_argument('--naid', help='Specific NARA ID')
    nara.add_argument(
        '--scope',
        choices=[
            'all', 'russia-consular', 'ukraine-galicia',
            'baltic-states', 'immigration-naturalization', 'wwii-dp-iro',
        ],
        default='all',
    )
    nara.add_argument('--record-group', default=None, help='Override Record Group (e.g. 59, 85)')
    nara.add_argument('--online-only', action='store_true')
    nara.add_argument('--limit', type=int, default=15)
    nara.add_argument('--page', type=int, default=1)
    nara.add_argument('--output', help='Optional JSON output path')

    # 5. decode-slavic-baltic-names
    dec = sub.add_parser(
        'decode-slavic-baltic-names',
        help='Decode East Slavic patronymics/Soslovie/pre-1918 letters, Lithuanian suffixes, Latvian/Estonian & Rusyn drift',
    )
    dec.add_argument('--name', required=True, help='Surname, full name, or Soslovie term')
    dec.add_argument(
        '--group',
        choices=['all', 'east-slavic', 'lithuanian', 'latvian', 'estonian', 'carpatho-rusyn'],
        default='all',
    )
    dec.add_argument('--output', help='Optional JSON output path')

    # 6. convert-julian-east-slavic
    cal = sub.add_parser(
        'convert-julian-east-slavic',
        help='Bijective Julian Old Style <-> Gregorian New Style converter with East Slavic/Baltic cutovers',
    )
    cal.add_argument(
        '--from',
        dest='source_calendar',
        required=True,
        choices=['julian', 'gregorian'],
    )
    cal.add_argument('--date', required=True, help='Date as YYYY-MM-DD')
    cal.add_argument(
        '--territory',
        choices=[
            'all', 'russia-rsfsr', 'ukraine-unr', 'belarus',
            'lithuania', 'latvia', 'estonia', 'galicia-transcarpathia-commonwealth',
        ],
        default='all',
    )
    cal.add_argument('--output', help='Optional JSON output path')

    # 7. route-east-slavic-baltic
    rt = sub.add_parser(
        'route-east-slavic-baltic',
        help='Get VERIFIED vs DOCUMENTED archival playbooks across 7 East Slavic & Baltic corridors',
    )
    rt.add_argument(
        '--corridor',
        required=True,
        choices=[
            'russia-imperial-soviet',
            'ukraine-all-regions',
            'belarus-niab',
            'lithuania-epaveldas-lvia',
            'latvia-raduraksti',
            'estonia-saaga',
            'carpatho-rusyn-old-believers',
        ],
    )
    rt.add_argument('--year', type=int, default=None, help='Optional target year for era-specific notes')
    rt.add_argument('--output', help='Optional JSON output path')

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == 'wikidata-slavic-baltic':
            res = cmd_wikidata_slavic_baltic(args)
        elif args.command == 'europeana-baltic-slavic':
            res = cmd_europeana_baltic_slavic(args)
        elif args.command == 'ia-east-slavic':
            res = cmd_ia_east_slavic(args)
        elif args.command == 'nara-slavic-baltic':
            res = cmd_nara_slavic_baltic(args)
        elif args.command == 'decode-slavic-baltic-names':
            res = cmd_decode_slavic_baltic_names(args)
        elif args.command == 'convert-julian-east-slavic':
            res = cmd_convert_julian_east_slavic(args)
        elif args.command == 'route-east-slavic-baltic':
            res = cmd_route_east_slavic_baltic(args)
        else:
            parser.error(f'Unknown command: {args.command}')
            return 2
        _emit(res, getattr(args, 'output', None))
        return 0
    except RateLimitError as exc:
        print(json.dumps({'status': 'RATE_LIMITED', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'status': 'ERROR', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
