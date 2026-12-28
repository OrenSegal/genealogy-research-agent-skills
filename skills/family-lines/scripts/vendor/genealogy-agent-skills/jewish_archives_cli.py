#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Global stdlib-only CLI for Jewish genealogy, Nazi-persecution tracing & family reunification.

Subcommands:
  doew          Live query of Austria's DÖW Victims Database JSON API (Shoah, Gestapo, Political)
  cdec          Live query of Italy's CDEC Digital Library (Italian, Rhodes & Libyan Jewish records)
  holocaust-cz  Live query of Czech/Slovak/Terezín Holocaust.cz Victims Database (birth, address, transports)
  openarch-nl   Live query of OpenArchieven.nl Dutch Jewish & Sephardi/Suriname archives (JSON API)
  dm-soundex    Compute official 6-digit multi-branch Daitch-Mokotoff Soundex codes
  route-region  Route ANY of 18 global Jewish regions to verified archives & Nazi/displacement traps
  reunify-plan  Build a trauma-informed Holocaust / displaced Jewish family reunification action plan
"""

import argparse
import fcntl
import html as html_lib
import http.cookiejar
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request

LOCK_PATH = '/tmp/jewish_archives_ratelimit.lock'
MIN_INTERVAL = 1.0
UA = 'Mozilla/5.0 (compatible; GenealogyAgentSkills/2.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'


def polite_wait():
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    with open(LOCK_PATH, 'a+', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        raw = f.read().strip()
        last = float(raw) if raw else 0.0
        now = time.time()
        if now - last < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - (now - last))
        f.seek(0)
        f.truncate()
        f.write(f'{time.time():.6f}')
        fcntl.flock(f, fcntl.LOCK_UN)


def strip_tags(s: str) -> str:
    s = re.sub(r'<br\s*/?>', ' | ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


# --- 1. Live Austria DÖW Victims Database JSON API ---
def cmd_doew(args):
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [('User-Agent', UA)]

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
    if args.phonetic:
        init_params['phonetisch'] = 'on'

    polite_wait()
    opener.open('https://www.doew.at/personensuche?' + urllib.parse.urlencode(init_params), timeout=20).read()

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
        'iDisplayLength': str(args.limit),
        'sEcho': '1',
    }
    if args.phonetic:
        ajax_params['phonetisch'] = '1'

    url = 'https://www.doew.at/ajaxsearch?' + urllib.parse.urlencode(ajax_params)
    polite_wait()
    data = json.loads(opener.open(url, timeout=20).read().decode('utf-8', 'replace'))
    records = []
    for row in data.get('aaData') or []:
        if not isinstance(row, list) or len(row) < 6:
            continue
        records.append({
            'first_name': strip_tags(str(row[0] or '')),
            'last_name': strip_tags(str(row[1] or '')),
            'birth_date': strip_tags(str(row[2] or '')),
            'birth_place': strip_tags(str(row[3] or '')),
            'last_residence': strip_tags(str(row[4] or '')).strip(' |'),
            'doew_id': str(row[5] or ''),
            'detail_url': f'https://www.doew.at/result?id={row[5]}&cat=1' if row[5] else '',
        })
    return {
        'source': 'DÖW — Dokumentationsarchiv des österreichischen Widerstandes (Opferdatenbank)',
        'status': 'VERIFIED_LIVE_API',
        'query': {k: v for k, v in ajax_params.items() if k in ('lastname', 'firstname', 'birthplace', 'residence', 'phonetisch') and v},
        'total_records': data.get('iTotalDisplayRecords', len(records)),
        'returned': len(records),
        'records': records,
    }


# --- 2. Live Italy, Rhodes & Libya CDEC Digital Library Person Search ---
def fetch_cdec_detail(url: str) -> dict:
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    raw = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')
    body = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', raw, flags=re.S | re.I)
    text = re.sub(r'<[^>]+>', '\n', body)
    lines = [html_lib.unescape(l).strip() for l in text.splitlines() if l.strip()]

    info = {'url': url}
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

    rel_lines = []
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


def cmd_cdec(args):
    params = {'query': args.query}
    url = 'https://digital-library.cdec.it/cdec-opac/search/person?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    page = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')

    seen = set()
    hits = []
    for m in re.finditer(r'href="(/cdec-opac/person/detail/[^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        href = m.group(1)
        if href in seen:
            continue
        name = strip_tags(m.group(2))
        if not name:
            continue
        seen.add(href)
        hits.append({'name': name, 'detail_url': 'https://digital-library.cdec.it' + href})
        if len(hits) >= args.limit:
            break

    for h in hits[: max(0, args.fetch_details)]:
        try:
            h['details'] = fetch_cdec_detail(h['detail_url'])
        except Exception as exc:
            h['details_error'] = str(exc)

    return {
        'source': 'Fondazione CDEC Digital Library (Milan — Italian, Rhodes & Libyan Jewish Authority Files & Shoah Database)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'query': args.query,
        'search_url': url,
        'returned': len(hits),
        'records': hits,
    }


# --- 3. Live Czech/Slovak/Terezín Holocaust.cz Victims Database ---
def fetch_holocaust_cz_detail(url: str, name: str) -> dict:
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    raw = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')
    idx = raw.find(name)
    idx2 = raw.find(name, idx + len(name)) if idx != -1 else -1
    chunk = raw[idx2: idx2 + 3500] if idx2 != -1 else raw[len(raw) // 3: len(raw) // 3 + 3500]
    chunk = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', chunk, flags=re.S | re.I)
    lines = [html_lib.unescape(l).strip() for l in re.sub(r'<[^>]+>', '\n', chunk).splitlines() if l.strip()]

    info = {'url': url, 'transports': []}
    for line in lines[:25]:
        if line.lower().startswith('related documents') or line == 'Print':
            break
        if line.startswith('Born '):
            info['birth_date'] = line.replace('Born ', '', 1).strip()
        elif line.startswith('Last residence before deportation:'):
            info['last_residence'] = line.split(':', 1)[1].strip()
        elif line.startswith('Address/place of registration'):
            info['protectorate_address'] = line.split(':', 1)[1].strip()
        elif line.startswith('Transport '):
            info['transports'].append(line.replace('\xa0', ' '))
        elif line in ('Murdered', 'Survived', 'Perished'):
            info['fate'] = line
    return info


def cmd_holocaust_cz(args):
    params = {
        'searchSurname': args.surname or '',
        'searchFirstname': args.firstname or '',
        'searchPlaceBirth': args.birthplace or '',
        'searchPlaceLast': args.residence or '',
        'searchSubmit': 'Search',
    }
    url = 'https://www.holocaust.cz/en/database-of-victims/?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    page = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')

    # Isolate the main search results block (avoiding sidebar/featured victims where possible)
    seen = set()
    hits = []
    needle = (args.surname or args.firstname or '').strip().lower()
    for m in re.finditer(
        r'href="(https://www\.holocaust\.cz/en/database-of-victims/victim/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S | re.I,
    ):
        vurl = m.group(1)
        label = strip_tags(m.group(2))
        if not label or label.lower() in ('more', 'more…', 'detail'):
            continue
        if vurl in seen:
            continue
        # Filter out homepage/sidebar featured widgets when a surname/firstname was supplied
        if needle and needle not in label.lower() and needle not in vurl.lower():
            continue
        seen.add(vurl)
        hits.append({'name': label, 'detail_url': vurl})
        if len(hits) >= args.limit:
            break

    for h in hits[: max(0, args.fetch_details)]:
        try:
            h['details'] = fetch_holocaust_cz_detail(h['detail_url'], h['name'])
        except Exception as exc:
            h['details_error'] = str(exc)

    return {
        'source': 'Holocaust.cz — Institut Terezínské iniciativy (Czech, Bohemian, Moravian & Terezín Victims Database)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'query': {k: v for k, v in params.items() if k != 'searchSubmit' and v},
        'search_url': url,
        'returned': len(hits),
        'records': hits,
    }


# --- 4. Live OpenArchieven.nl Dutch Jewish & Sephardi/Suriname Archives JSON API ---
def cmd_openarch_nl(args):
    params = {'number_show': str(args.limit), 'lang': 'en'}
    if args.name:
        params['name'] = args.name
    if args.place:
        params['eventplace'] = args.place
    if args.archive_code:
        params['archive_code'] = args.archive_code
    url = 'https://api.openarch.nl/1.0/records/search.json?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace'))
    resp = data.get('response', {})
    docs = []
    for d in resp.get('docs', []):
        docs.append({
            'personname': d.get('personname', ''),
            'archive': d.get('archive', ''),
            'sourcetype': d.get('sourcetype', ''),
            'eventtype': d.get('eventtype', ''),
            'eventplace': d.get('eventplace', ''),
            'eventdate': d.get('eventdate'),
            'url': d.get('url', ''),
            'pid': d.get('pid', ''),
        })
    return {
        'source': 'OpenArchieven.nl JSON API (Dutch Jewish, Amsterdam Stadsarchief, Westerbork, Western Sephardi & Suriname/Curaçao)',
        'status': 'VERIFIED_LIVE_API',
        'query': params,
        'total_found': resp.get('number_found', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# --- 5. Official Multi-Branch Daitch-Mokotoff Soundex (1985) ---
DM_VOWELS = set('AEIOUJY')
DM_RULES = [
    ('SCHTSCH', '2', '4', '4'), ('SCHTSH', '2', '4', '4'), ('SCHTCH', '2', '4', '4'),
    ('SHTCH', '2', '4', '4'), ('SHCH', '2', '4', '4'), ('SHTSH', '2', '4', '4'),
    ('STCH', '2', '4', '4'), ('STSCH', '2', '4', '4'), ('STRZ', '2', '4', '4'),
    ('STRS', '2', '4', '4'), ('STSH', '2', '4', '4'),
    ('SZCZ', '2', '4', '4'), ('SZCS', '2', '4', '4'),
    ('SCHT', '2', '43', '43'), ('SCHD', '2', '43', '43'),
    ('TSCH', '4', '4', '4'), ('TTCH', '4', '4', '4'), ('TTSCH', '4', '4', '4'),
    ('TCH', '4', '4', '4'), ('DZH', '4', '4', '4'), ('DZS', '4', '4', '4'),
    ('SCH', '4', '4', '4'), ('SHT', '2', '43', '43'), ('SHD', '2', '43', '43'),
    ('SZT', '2', '43', '43'), ('SZD', '2', '43', '43'),
    ('CHS', '5', '54', '54'), ('CSZ', '4', '4', '4'), ('CZS', '4', '4', '4'),
    ('DRZ', '4', '4', '4'), ('DRS', '4', '4', '4'), ('TRZ', '4', '4', '4'), ('TRS', '4', '4', '4'),
    ('TSH', '4', '4', '4'), ('TTS', '4', '4', '4'), ('TTZ', '4', '4', '4'),
    ('ZHD', '2', '43', '43'), ('ZDZ', '2', '4', '4'), ('ZDS', '2', '4', '4'),
    ('AI', '0', '1', ''), ('AJ', '0', '1', ''), ('AY', '0', '1', ''),
    ('AU', '0', '7', ''), ('EI', '0', '1', ''), ('EJ', '0', '1', ''), ('EY', '0', '1', ''),
    ('EU', '1', '1', ''), ('IA', '1', '', ''), ('IE', '1', '', ''), ('IO', '1', '', ''),
    ('IU', '1', '', ''), ('OI', '0', '1', ''), ('OJ', '0', '1', ''), ('OY', '0', '1', ''),
    ('UI', '0', '1', ''), ('UJ', '0', '1', ''), ('UY', '0', '1', ''),
    ('CH', ('5', '4'), ('5', '4'), ('5', '4')),
    ('CK', ('5', '45'), ('5', '45'), ('5', '45')),
    ('CS', '4', '4', '4'), ('CZ', '4', '4', '4'), ('DS', '4', '4', '4'),
    ('DZ', '4', '4', '4'), ('DT', '3', '3', '3'), ('FB', '7', '7', '7'),
    ('KH', '5', '5', '5'), ('KS', '5', '54', '54'), ('MN', '', '66', '66'),
    ('NM', '', '66', '66'), ('PF', '7', '7', '7'), ('PH', '7', '7', '7'),
    ('RZ', ('94', '4'), ('94', '4'), ('94', '4')), ('RS', ('94', '4'), ('94', '4'), ('94', '4')),
    ('SC', '2', '4', '4'), ('SH', '4', '4', '4'), ('ST', '2', '43', '43'),
    ('SD', '2', '43', '43'), ('SZ', '4', '4', '4'), ('TC', '4', '4', '4'),
    ('TH', '3', '3', '3'), ('TS', '4', '4', '4'), ('TZ', '4', '4', '4'),
    ('ZD', '2', '43', '43'), ('ZH', '4', '4', '4'), ('ZS', '4', '4', '4'),
    ('A', '0', '', ''), ('E', '0', '', ''), ('I', '0', '', ''), ('O', '0', '', ''),
    ('U', '0', '', ''), ('Y', '1', '', ''),
    ('B', '7', '7', '7'), ('C', ('5', '4'), ('5', '4'), ('5', '4')),
    ('D', '3', '3', '3'), ('F', '7', '7', '7'), ('G', '5', '5', '5'),
    ('H', '5', '5', ''), ('J', ('1', '4'), ('', '4'), ('', '4')),
    ('K', '5', '5', '5'), ('L', '8', '8', '8'), ('M', '6', '6', '6'),
    ('N', '6', '6', '6'), ('P', '7', '7', '7'), ('Q', '5', '5', '5'),
    ('R', '9', '9', '9'), ('S', '4', '4', '4'), ('T', '3', '3', '3'),
    ('V', '7', '7', '7'), ('W', '7', '7', '7'), ('X', '5', '54', '54'),
    ('Z', '4', '4', '4'),
]


def dm_soundex(word: str) -> list[str]:
    clean = unicodedata.normalize('NFKD', word).encode('ascii', 'ignore').decode().upper()
    clean = re.sub(r'[^A-Z]', '', clean)
    if not clean:
        return []
    states = [('', '')]
    i = 0
    n = len(clean)
    while i < n:
        matched = None
        for rule in DM_RULES:
            if clean.startswith(rule[0], i):
                matched = rule
                break
        if not matched:
            i += 1
            continue
        pat, c_start, c_bv, c_other = matched
        next_pos = i + len(pat)
        if i == 0:
            choice = c_start
        elif next_pos < n and clean[next_pos] in DM_VOWELS:
            choice = c_bv
        else:
            choice = c_other
        options = choice if isinstance(choice, tuple) else (choice,)
        new_states = []
        for code, prev_raw in states:
            for opt in options:
                if not opt:
                    new_states.append((code, ''))
                elif opt == prev_raw and pat not in ('MN', 'NM'):
                    new_states.append((code, opt))
                else:
                    new_states.append(((code + opt)[:6], opt))
        states = list(dict.fromkeys(new_states))
        i = next_pos
    return sorted({(c + '000000')[:6] for c, _ in states})


def cmd_dm_soundex(args):
    names = [s.strip() for s in args.surnames.split(',') if s.strip()]
    return {
        'algorithm': 'Daitch-Mokotoff Soundex (1985 multi-branch, 6-digit)',
        'results': [{'surname': n, 'codes': dm_soundex(n)} for n in names],
    }


# --- 6. Global 18-Region Jewish Archive & Nazi-Persecution Routing Matrix ---
ROUTES = {
    'germany': {
        'jurisdiction_note': 'Covers German Reich (1937 borders, incl. Silesia/Breslau, Pomerania, East Prussia, Posen -> check Polish State Archives post-1945). Strip Nazi-imposed forced middle names "Israel"/"Sara" (Aug 1938) for pre-1938 records.',
        'surname_adoption_year': '1807–1834 (Prussia 1812, Bavaria 1813, Baden 1809, Württemberg 1828)',
        'primary_archives': [
            {'name': 'Bundesarchiv Gedenkbuch (~176,475 murdered Jews)', 'url': 'https://www.bundesarchiv.de/gedenkbuch/', 'status': 'DOCUMENTED', 'holds': 'Victims of Nazi persecution from Germany (1937 borders), birth/residence/deportation/fate'},
            {'name': 'Mapping the Lives (1939 German Minority Census)', 'url': 'https://www.mappingthelives.org/', 'status': 'VERIFIED', 'holds': 'May 1939 census street-level addresses, household members & birthplaces'},
            {'name': 'BEG Wiedergutmachung Restitution Files (Landesämter)', 'url': 'https://www.bundesarchiv.de/', 'status': 'DOCUMENTED', 'holds': 'Postwar sworn multi-generation pedigrees, heir affidavits & property claims'},
            {'name': 'World Jewish Relief / Central British Fund & UK TNA HO 294', 'url': 'https://celebratingjewisharchives.org/archives/world-jewish-relief-archives/', 'status': 'DOCUMENTED', 'holds': 'Kindertransport (~10,000 children 1938–39) & German/Austrian refugee case files'},
            {'name': 'Arolsen Archives, Yad Vashem & Leo Baeck Institute DigiBaeck', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Camp/DP cards, Child Search Branch, communal memoirs & Aufbau'},
        ],
    },
    'austria': {
        'jurisdiction_note': 'Disambiguate pre-1918 "Austria": Vienna/Lower Austria vs Galicia (Poland/Ukraine) vs Bukovina (Romania/Ukraine) vs Bohemia/Moravia (Czechia).',
        'surname_adoption_year': '1787 (Austrian Empire Patent of Joseph II)',
        'primary_archives': [
            {'name': 'DÖW Opferdatenbank (Live JSON CLI: doew)', 'url': 'https://www.doew.at/personensuche', 'status': 'VERIFIED', 'holds': '64,630+ Shoah, 6,535+ Gestapo, 8,232+ political victims; exact Vienna addresses & birthplaces'},
            {'name': 'ANNO Austrian National Library Newspapers', 'url': 'https://anno.onb.ac.at/anno-suche/', 'status': 'VERIFIED', 'holds': 'Neue Freie Presse Todesanzeigen (multi-gen family trees), Wiener Zeitung, Czernowitzer Tagblatt'},
            {'name': 'Wienbibliothek Lehmann Wiener Adressbuch (1859–1942)', 'url': 'https://www.digital.wienbibliothek.at/', 'status': 'VERIFIED', 'holds': 'Annual Vienna street addresses, occupations, widow switches, post-1938 disappearance'},
            {'name': 'IKG Wien Cemeteries & Archives (GenTeam.at index)', 'url': 'https://www.ikg-wien.at/en/rabbinate/cemeteries', 'status': 'VERIFIED', 'holds': 'Burials <=1945 at secure.ikg-wien.at; surviving Matriken 1784–1938'},
            {'name': 'Findbuch / ÖStA 1938 Vermögensanmeldungen & WStLA Meldezettel', 'url': 'https://www.findbuch.at/genealogy', 'status': 'VERIFIED', 'holds': 'April 1938 forced asset declarations & Vienna residency registration cards'},
        ],
    },
    'poland-galicia': {
        'jurisdiction_note': 'Run Routes to Roots FIRST — one town often splits across Ukraine (Lviv), Poland (AGAD Fond 300), and local USC civil registries (100-yr birth / 80-yr marriage & death closure). Galician religious-only marriages often put children under the mother surname.',
        'surname_adoption_year': '1787 (Galicia/Austria); 1821 (Congress Poland)',
        'primary_archives': [
            {'name': 'Routes to Roots Archival Survival Inventory', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'VERIFIED', 'holds': 'Town-by-town surviving books & exact fond/opis/delo or zespol/sygnatura'},
            {'name': 'JRI-Poland Legacy Search (6.1M+ index entries)', 'url': 'https://legacy.jri-poland.org/jriplfaq.htm', 'status': 'VERIFIED', 'holds': 'Index ONLY (use Legacy, not new test search) — pair with Szukaj w Archiwach / AGAD scans'},
            {'name': 'Gesher Galicia All Galicia DB & Cadastral Map Room', 'url': 'https://maps.geshergalicia.org/datamap/', 'status': 'VERIFIED', 'holds': '982k+ records + 1820s–1860s house-number cadastral overlays matching vital registers'},
            {'name': 'Yad Vashem & Arolsen Archives (incl. Siberian/Kazakhstan evacuation trails)', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'VERIFIED', 'holds': '5M Shoah names, Pages of Testimony submitters & 17.5M+ Arolsen records'},
        ],
    },
    'lithuania': {
        'jurisdiction_note': 'Historical Kovno, Vilna, and Suwałki provinces span modern Lithuania, Belarus, and Poland.',
        'surname_adoption_year': '1804 / 1835 / 1845 (Russian Pale edicts)',
        'primary_archives': [
            {'name': 'LitvakSIG All Lithuania Database (2.8M+ records)', 'url': 'https://www.litvaksig.org/', 'status': 'VERIFIED', 'holds': 'Revision lists, vital records, tax/voter lists, internal passports (1795–1940)'},
            {'name': 'Routes to Roots Inventory', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'VERIFIED', 'holds': 'Exact LVIA / Kaunas / Vilnius archive references'},
            {'name': 'Yad Vashem, Arolsen, JOWBR & SA-SIG (South Africa bridge)', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Holocaust fate, Litvak emigrant communities (US/South Africa) & Yizkor necrologies'},
        ],
    },
    'belarus-ukraine-ussr': {
        'jurisdiction_note': 'Hundreds of thousands of Soviet & Polish Jews survived ONLY via 1941–42 Soviet evacuation to Uzbekistan/Kazakhstan/Urals or 1940 NKVD deportation to Siberia. Always check ChGK lists, Soviet evacuation cards, and Red Army casualty databases (Pamyat Naroda) alongside metrical books!',
        'surname_adoption_year': '1804 / 1835 / 1845 (Russian Pale edicts)',
        'primary_archives': [
            {'name': 'Routes to Roots Foundation (fond/opis/delo map)', 'url': 'https://www.rtrfoundation.org/archdta1b.shtml', 'status': 'VERIFIED', 'holds': 'Archive holdings across Ukraine, Belarus, Moldova, Russia & Latvia'},
            {'name': 'Yad Vashem ChGK & 1941–42 Soviet Evacuation Lists', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'VERIFIED', 'holds': 'Soviet Extraordinary State Commission lists & Tashkent/Central Asia evacuee cards'},
            {'name': 'JewishGen Ukraine (2M+) & Belarus (1M+) Databases', 'url': 'https://www.jewishgen.org/databases/', 'status': 'VERIFIED', 'holds': 'Revision lists, metrical books, voter rolls & Holocaust records'},
            {'name': 'OpenList / Memorial Soviet Political Terror DB (3M+ biographies)', 'url': 'https://www.tandfonline.com/doi/full/10.1080/09668136.2026.2641124', 'status': 'DOCUMENTED', 'holds': 'NKVD arrests & 1940–41 Siberian deportations (often how Polish-Jewish families survived the Shoah!)'},
        ],
    },
    'czechia-slovakia': {
        'jurisdiction_note': 'Protectorate of Bohemia & Moravia (Terezín) vs Slovak Republic (1942 deportations). Female Czech surnames add -ová. Search German, Czech, and Hungarian town names.',
        'surname_adoption_year': '1787 (Habsburg Empire)',
        'primary_archives': [
            {'name': 'Holocaust.cz Victims Database (Live CLI: holocaust-cz)', 'url': 'https://www.holocaust.cz/en/database-of-victims/', 'status': 'VERIFIED', 'holds': 'Bohemian, Moravian & Terezín victims with Protectorate address, exact transport codes & fate'},
            {'name': 'Prague Police Registration Cards (Národní archiv)', 'url': 'https://www.nacr.cz/', 'status': 'DOCUMENTED', 'holds': 'Household residency cards (1850–1914) naming parents, birthplaces & children'},
            {'name': 'Arolsen Archives, Yad Vashem & JewishGen Czech/Slovakia', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Slovak 1942 Jewish census/deportations, Terezín & Auschwitz transport rolls'},
        ],
    },
    'hungary': {
        'jurisdiction_note': 'Pre-1918 Hungary included Slovakia, Transylvania, Carpathian Ruthenia (Ukraine), and Vojvodina. Watch for Magyarized surnames (Klein->Kis, Weiss->Fehér) in official Névváltoztatások lists.',
        'surname_adoption_year': '1787 (Habsburg); civil registration from Oct 1895',
        'primary_archives': [
            {'name': 'DEGOB 1945–46 Survivor Protocols (~5,000 survivors, 3,500+ digitized)', 'url': 'https://degob.org/', 'status': 'DOCUMENTED', 'holds': 'Immediate postwar Hungarian-Jewish witness testimonies naming families, ghettos & camps'},
            {'name': 'JewishGen Hungary Database (1.7M+ records)', 'url': 'https://www.jewishgen.org/databases/', 'status': 'VERIFIED', 'holds': 'Pre-1895 Jewish anyakönyvek, 1848 Census, Magyarizations & Holocaust records'},
            {'name': 'Munkaszolgálat Forced Labor & 1944 Budapest Yellow-Star Houses', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'DOCUMENTED', 'holds': 'Eastern Front forced-labor battalion losses & June 1944 Budapest residence lists'},
        ],
    },
    'romania': {
        'jurisdiction_note': 'CRITICAL 4-Jurisdiction Border-Jump: (1) Old Kingdom/Regat (civil reg 1865+, pre-1919 stateless/foreign protégés); (2) Bukovina (Austrian <=1918 -> ANNO + Czernowitz-L); (3) Transylvania/Banat (Hungarian <=1918 -> JewishGen Hungary + tri-lingual town names); (4) Bessarabia (Russian <=1918 -> Russian/Hebrew Revision Lists).',
        'surname_adoption_year': '1870s (Old Kingdom); 1787 (Bukovina/Transylvania); 1804–1845 (Bessarabia)',
        'primary_archives': [
            {'name': 'JewishGen Romania Database (1.2M+ records)', 'url': 'https://www.jewishgen.org/databases/romania/', 'status': 'VERIFIED', 'holds': '1942 Tabele Barbatilor (20,296 men), Arad/Tecuci/Bucharest censuses, Bessarabia 124k+ births'},
            {'name': 'Romanian Transnistria Deportation Lists (JewishGen)', 'url': 'https://www.jewishgen.org/databases/holocaust/RomaniatoTransnistriaDeportations.html', 'status': 'VERIFIED', 'holds': 'Bukovina & Bessarabia deportations to Transnistria (1941–44)'},
            {'name': 'Czernowitz-L, ANNO & GenealogyIndexer', 'url': 'https://czernowitz.ehpes.com/', 'status': 'VERIFIED', 'holds': 'Bukovina directories, Czernowitzer Tagblatt, Bucharest/Iași/Kishinev directories'},
            {'name': 'JDC Archives & Central Zionist Archives', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': 'Postwar relief & ~300,000 Romanian Jews making Aliyah (1948–89)'},
        ],
    },
    'netherlands-belgium': {
        'jurisdiction_note': 'Netherlands has exceptionally complete household cards (Amsterdam Archiefkaarten/Gezinskaarten) and Joods Monument; in Belgium most deported Jews were interwar Polish/German immigrants documented in Police des Étrangers alien files!',
        'surname_adoption_year': '1811 (Napoleonic Civil Registry); Western Sephardim hereditary pre-1600',
        'primary_archives': [
            {'name': 'OpenArchieven.nl JSON API (Live CLI: openarch-nl)', 'url': 'https://api.openarch.nl/1.0/records/search.json', 'status': 'VERIFIED', 'holds': 'Stadsarchief Amsterdam Archiefkaarten, Gezinskaarten, Paspoortaanvragen, Westerbork, PIG Sephardim'},
            {'name': 'Joods Monument (Digital Jewish Monument NL)', 'url': 'https://www.joodsmonument.nl/en/', 'status': 'VERIFIED', 'holds': 'Households, street addresses, photos & fates of ~104,000 murdered Dutch Jews'},
            {'name': 'Kazerne Dossin (Belgium Mechelen Transports) & Police des Étrangers', 'url': 'https://kazernedossin.eu/', 'status': 'VERIFIED', 'holds': 'Belgian deportation lists, portraits & interwar alien registration dossiers'},
        ],
    },
    'france': {
        'jurisdiction_note': 'Distinguish French-born citizens (État Civil since 1792) from interwar Eastern European refugees and Hidden Children (enfants cachés) who survived under false non-Jewish identities!',
        'surname_adoption_year': '1808 (Napoleonic Bayonne Decree); earlier for Sephardim in Bordeaux/Bayonne & Comtat Venaissin',
        'primary_archives': [
            {'name': 'Mémorial de la Shoah (Paris)', 'url': 'https://ressources.memorialdelashoah.org/', 'status': 'VERIFIED', 'holds': 'Drancy, Pithiviers, Beaune-la-Rolande, Gurs, Fichier Juif & Wall of Names'},
            {'name': 'OSE (Œuvre de Secours aux Enfants) & Hidden Children Files', 'url': 'https://www.ose-france.org/', 'status': 'DOCUMENTED', 'holds': 'False-name-to-birth-name rescue dossiers, foster/convent placements & orphan tracing'},
            {'name': 'Archives Départementales (free online État Civil 1792+) & Arolsen', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Full civil vital acts, naturalization decrees (Journal Officiel) & deportation files'},
        ],
    },
    'italy': {
        'jurisdiction_note': 'Includes mainland Italy (1938 Racial Laws, Fossoli, Risiera di San Sabba), Trieste/Fiume (Austrian <=1918), and Italian-ruled Rhodes/Cos & Libya.',
        'surname_adoption_year': 'Hereditary Italian/Italki/Sephardi surnames centuries old; Stato Civile 1806/1866+',
        'primary_archives': [
            {'name': 'CDEC Digital Library Milan (Live CLI: cdec)', 'url': 'https://digital-library.cdec.it/cdec-opac/search/person', 'status': 'VERIFIED', 'holds': 'Libro della Memoria, arrest/deportation details, family relations & oral histories'},
            {'name': 'Portale Antenati & Comunità Ebraiche (Rome, Milan, Livorno, Venice, Trieste)', 'url': 'https://antenati.cultura.gov.it/', 'status': 'DOCUMENTED', 'holds': 'Civil registers & Jewish community censuses (note: Antenati blocks automated cloud IPs; use browser)'},
        ],
    },
    'greece-balkans': {
        'jurisdiction_note': 'Distinguish Ladino-speaking Sephardim (Salonika, Rhodes, Sarajevo, Monastir) from ancient Greek-speaking Romaniotes (Ioannina, Arta, Chalkis). Rhodes/Cos Jews were Italian subjects deported July 1944 (check CDEC!). Macedonian/Thracian Jews were deported by Bulgaria to Treblinka (Mar 1943).',
        'surname_adoption_year': 'Hereditary Sephardi/Romaniote family names + Ottoman Nüfus patronymics',
        'primary_archives': [
            {'name': 'Yad Vashem, Arolsen & CDEC (for Rhodes/Cos)', 'url': 'https://digital-library.cdec.it/cdec-opac/search/person', 'status': 'VERIFIED', 'holds': 'Salonika 1943, Rhodes 1944, Jasenovac, Belgrade & Bulgarian-zone Treblinka lists'},
            {'name': 'Jewish Museum of Greece, KIS & SephardicGen', 'url': 'https://www.jewishmuseum.gr/', 'status': 'DOCUMENTED', 'holds': 'Salonika/Ioannina/Corfu community registers & survivor testimonies'},
        ],
    },
    'scandinavia': {
        'jurisdiction_note': 'Oct 1943 Rescue evacuated ~7,200 Danish Jews to Sweden (rich Swedish Aliens Commission files!); Norwegian Jews deported Nov 1942 on S/S Donau; Spring 1945 Swedish White Buses brought thousands of camp survivors to Sweden.',
        'surname_adoption_year': 'Early 19th c. (Denmark 1814 Royal Decree)',
        'primary_archives': [
            {'name': 'Riksarkivet (Swedish National Archives — Aliens Commission 1943–45)', 'url': 'https://riksarkivet.se/', 'status': 'DOCUMENTED', 'holds': 'Danish Jewish rescue registration cards & 1945 White Buses survivor files'},
            {'name': 'HL-senteret (Norway) & Danish National Archives (Rigsarkivet)', 'url': 'https://www.hlsenteret.no/', 'status': 'DOCUMENTED', 'holds': 'Norwegian S/S Donau lists & Danish Jewish congregation vital books'},
        ],
    },
    'libya': {
        'jurisdiction_note': 'Libyan Jewish research is done in Rome, London, New York, Jerusalem & Paris — NOT Libya. Key variable: 1938–1951 NATIONALITY (Libyan -> Giado camp; British -> Italy then Bergen-Belsen/Austria; French/Tunisian -> Tunisia/Algeria; Livornese Grana -> Tuscany).',
        'surname_adoption_year': 'Hereditary family names + Hebrew patronymic chains (X ben Y ben Z); Italian Stato Civile 1911–43',
        'primary_archives': [
            {'name': 'CDEC Digital Library Milan (Live CLI: cdec)', 'url': 'https://digital-library.cdec.it/cdec-opac/search/person', 'status': 'VERIFIED', 'holds': 'Italian & Libyan Jewish files, Giado/Bergen-Belsen & 139 Edoth/TRAME interviews'},
            {'name': 'JDC Archives (NY & Jerusalem — richest 1943–51 holding)', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': 'Tripoli office, Giado relief & 1949–51/1967 transit lists to Israel/Italy'},
            {'name': 'Arolsen Archives + NLI CAHJP URO BEG Reparation Files + UK TNA FO 160/1015', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Giado, Bergen-Belsen, M.18 CLI cards, German compensation claims & British protégé files'},
            {'name': 'Israeli Moshav Village-Cluster Bridge & IRO Paris (watch false-origin trap!)', 'url': 'https://sephardicgenealogy.com/jews-of-libya/', 'status': 'DOCUMENTED', 'holds': 'Gharyan->Porat/Alma, Zliten->Zetan/Shalva, Khoms->Ben Zakai; beware 1949 IRO fake European birthplaces'},
        ],
    },
    'maghreb': {
        'jurisdiction_note': 'Algeria (1870 Crémieux Decree -> French citizens on ANOM! 1940–42 Vichy abrogation/Bedeau/Djelfa camps); Tunisia (1942–43 German occupation/labor camps, Grana vs Twansa, Ben Zvi register); Morocco (1940–42 Vichy camps, AIU Paris schools, Operation Yachin).',
        'surname_adoption_year': 'Hereditary Maghrebi/Sephardi surnames + Hebrew patronymics; French État Civil in Algeria from 1830s/1870',
        'primary_archives': [
            {'name': 'ANOM (Archives Nationales d’Outre-Mer — French Algeria/Tunisia)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED', 'holds': 'Digitized Algerian Jewish French civil registers (1830s–1920s); open in browser'},
            {'name': 'Alliance Israélite Universelle (AIU Paris) & JDC Archives', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': 'School/community rolls across Morocco, Tunisia & Algeria + Operation Yachin emigration'},
            {'name': 'Arolsen, Mémorial de la Shoah, Yad Vashem & Ben Zvi Institute', 'url': 'https://collections.arolsen-archives.org/en/search/', 'status': 'VERIFIED', 'holds': 'Vichy North African camps, 1942–43 Tunisian German labor camps & Tunis 1843–54 marriage book'},
        ],
    },
    'levant-iraq-iran-yemen': {
        'jurisdiction_note': 'Covers Egypt (Cairo Rabbinate 1886–1961!), Iraq (Farhud 1941, Operation Ezra & Nehemiah 1950–51), Yemen/Aden (Operation Magic Carpet 1949–50 + declassified ISA Yemenite Children files), Syria/Lebanon/Palestine (Ottoman Nüfus 1876–1917!), Iran & Turkey.',
        'surname_adoption_year': 'Patronymic chains (X ben Y ben Z) + hereditary family/town/craft names; Turkish Surname Law 1934',
        'primary_archives': [
            {'name': 'FamilySearch Collection 4496121 & IGRA (Israel State Archives Ottoman Nüfus 1876–1917)', 'url': 'https://www.familysearch.org/en/search/collection/4496121', 'status': 'VERIFIED', 'holds': 'Digitized Ottoman population registers for Palestine & British Mandate consulate records'},
            {'name': 'Yeshiva Univ. Jamie Lehmann Collection (Cairo Rabbinate 1886–1961)', 'url': 'https://www.cjh.org/', 'status': 'DOCUMENTED', 'holds': 'Cairo births, marriages, divorces & burials (check UK/French/Italian consular lists for Alexandria!)'},
            {'name': 'JDC Archives, Central Zionist Archives & Babylonian Jewry Heritage Center', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': 'Operation Ezra & Nehemiah (Iraq), Operation Magic Carpet (Yemen/Aden), Tehran Children & AIU'},
            {'name': 'Israel State Archives (ISA — incl. Declassified Yemenite/Mizrahi Children Files)', 'url': 'https://www.archives.gov.il/', 'status': 'DOCUMENTED', 'holds': 'Aliyah lists, Mandate files & declassified 1948–54 missing-children inquiry records'},
        ],
    },
    'ethiopia-india': {
        'jurisdiction_note': 'Ethiopia (Beta Israel): 7-generation oral Abba patronymics, Operation Moses (1984) & Operation Solomon (1991). India (Bene Israel, Cochin, Baghdadi): pair with indian-south-asian-genealogy (live FIBIS CLI + Mumbai/Kolkata/Cochin synagogue registers).',
        'surname_adoption_year': 'Ethiopia: patronymic chains prior to Israel; Bene Israel: village -kar surnames; Baghdadi: hereditary Iraqi surnames',
        'primary_archives': [
            {'name': 'Central Zionist Archives (CZA) & JDC Archives', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': 'Operation Moses/Solomon absorption & Sudan transit lists; Indian community files'},
            {'name': 'FIBIS & India Office Ecclesiastical/Military Returns (see indian-south-asian-genealogy)', 'url': 'https://search.fibis.org/', 'status': 'VERIFIED', 'holds': 'Baghdadi & Bene Israel British-era civil/military records in Bombay & Calcutta'},
        ],
    },
    'americas-shanghai-escape': {
        'jurisdiction_note': 'Holocaust escape corridors: Shanghai Ghetto (~18–20k German/Austrian/Polish refugees 1938–49!), Argentina (CEMLA + Baron Hirsch JCA colonies), Brazil (SIAN/Museu da Imigração), Dominican Republic (Sosúa), Cuba (Havana/St. Louis), Australia (Dunera Boys/NAA), South Africa (SA-SIG).',
        'surname_adoption_year': 'European origin surnames (watch Spanish/Portuguese/English phonetic adaptations!)',
        'primary_archives': [
            {'name': 'JDC Archives (Shanghai, Cuba, Sosúa, Lisbon, Latin America)', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED', 'holds': '700,000+ refugee relief, visa & emigration case files across global escape ports'},
            {'name': 'CEMLA Argentina (4M+ arrivals 1800–1960 — CAPTCHA interactive browser search)', 'url': 'https://cemla.com/buscador/', 'status': 'VERIFIED', 'holds': 'Ship arrivals to Buenos Aires; pair with AMIA burials & JCA colonies'},
            {'name': 'National Archives of Australia (NAA) & Brazilian Arquivo Nacional SIAN', 'url': 'https://www.naa.gov.au/', 'status': 'DOCUMENTED', 'holds': 'Dunera Boys internment, Shanghai-to-Australia arrivals & Brazilian immigrant landing cards'},
            {'name': 'OpenArchieven.nl (Live CLI: openarch-nl for Suriname/Curaçao Sephardi colonies)', 'url': 'https://api.openarch.nl/1.0/records/search.json', 'status': 'VERIFIED', 'holds': 'Early Western Sephardi Jewish records in Suriname (Jodensavanne) & Dutch Caribbean'},
        ],
    },
}


def cmd_route(args):
    reg = args.region.lower()
    out = dict(ROUTES[reg])
    out['region'] = reg
    if args.town:
        out['town'] = args.town
    if args.nationality:
        out['nationality_hint'] = args.nationality
        if reg == 'libya':
            nat = args.nationality.lower()
            if 'brit' in nat or 'uk' in nat or 'malt' in nat:
                out['priority_path'] = 'British passport/protégé -> Interned Italy (Jan 1942) -> Bergen-Belsen/Germany/Austria -> Search Arolsen + CDEC + UK TNA FO 160/FO 1015 FIRST.'
            elif 'liby' in nat or 'ital' in nat:
                out['priority_path'] = 'Libyan/Italian status -> 1938 Racial Laws & 1942 Giado camp -> Search CDEC + JDC + Arolsen + NLI CAHJP URO BEG Reparation Files + Livorno/Antenati.'
            elif 'fren' in nat or 'tunis' in nat:
                out['priority_path'] = 'French/Tunisian status -> Transported to Tunisia/Algeria -> Search French/Tunisian archives + AIU Paris + JDC.'
    return out


# --- 7. Holocaust & Displaced Jewish Family Reunification Planner ---
REUNIFY_SCENARIOS = {
    'shoah-europe': {
        'summary': 'Reuniting branches separated by Nazi ghettos, camps, deportations, or postwar DP resettlement across Europe.',
        'ordered_steps': [
            '1. Run Daitch-Mokotoff Soundex (dm-soundex) and list all Yiddish/Hebrew/civil given-name pairs + female surname forms (-ska/-ová).',
            '2. Search Yad Vashem Central Database — record EVERY Page of Testimony submitter name, relationship, year, and city (often unknown surviving cousins!).',
            '3. Search Arolsen Archives online with Synonyms ON, then SUBMIT A FREE FORMAL TRACING INQUIRY (millions of cards remain unindexed online).',
            '4. Open an official mediated tracing case with Magen David Adom International Tracing Unit (mdais.org/en/redcross/tracing-services), ICRC FamilyLinks (familylinks.icrc.org), and/or German Red Cross Suchdienst (drk-suchdienst.de).',
            '5. Check JDC Archives Names Database (700k+ assisted persons), HIAS/Central Location Index (CLI), Central Zionist Archives (Search Bureau for Missing Relatives), and Aufbau ("Gesucht Wird") via DNB Exilpresse / LBI DigiBaeck.',
            '6. Post ancestral surname + town in opt-in JewishGen Family Finder (JGFF) and pair documentary trails with endogamy-aware autosomal DNA (filter by longest shared segment >= 15–20 cM!).',
        ],
    },
    'hidden-child': {
        'summary': 'Tracing hidden children (enfants cachés), stolen/Lebensborn children, or wartime false-name/convent adoptions.',
        'ordered_steps': [
            '1. Document EVERY wartime clue separately from post-war identity: wartime alias, foster/convent/orphanage town, approximate birth window, language/scar memories, and rescue network.',
            '2. Submit a formal inquiry to the Arolsen Archives Child Search Branch (Kinder-Suchdienst — 64,000+ child files 1945–1951, plus Aug–Sep 2026 CZA digital reconnection of Palestine-evacuated orphan files!).',
            '3. Contact country-specific rescue archives: France (OSE & Mémorial de la Shoah), Belgium (Comité de Défense des Juifs / Kazerne Dossin), Poland (Żegota / Jewish Historical Institute Warsaw — Central Committee of Polish Jews child lists), Netherlands (Joods Monument / Red Cross).',
            '4. Request postwar local court identity-restoration or guardianship decrees (e.g., French Tribunal Civil, Polish Sąd Grodzki).',
            '5. Use mediated agencies (MDA Tracing Service, ICRC, DRK Suchdienst) for any living-family contact — strictly respect psychological safety and consent.',
        ],
    },
    'kindertransport': {
        'summary': 'Tracing parents/siblings left behind in Germany, Austria, Czechoslovakia, or Poland by a Kindertransport child (1938–1939).',
        'ordered_steps': [
            '1. Request the child’s original case file from World Jewish Relief Archives (formerly Central British Fund — holds 1930s refugee/Kindertransport cards) and UK National Archives HO 294 / HO 396 alien internment cards.',
            '2. Cross-reference parents’ last 1938–39 address in Mapping the Lives (1939 German Census), Lehmann Wiener Adressbuch / DÖW (Austria), or Holocaust.cz (Czechoslovakia).',
            '3. Search Bundesarchiv Gedenkbuch, Yad Vashem (check for Pages submitted by surviving aunts/uncles!), Arolsen Archives, and German BEG restitution files (which list all surviving heirs!).',
            '4. Check Shanghai, Palestine (CZA), and Latin America (JDC) corridors — many parents escaped separately after sending their child to Britain.',
        ],
    },
    'soviet-evacuation': {
        'summary': 'Tracing Polish, Baltic, Ukrainian, or Belarusian Jewish branches evacuated to Uzbekistan/Kazakhstan/Urals (1941–42) or deported by NKVD (1940–41).',
        'ordered_steps': [
            '1. Search Yad Vashem 1941–42 Soviet Evacuation Lists (Tashkent/Central Asia card indexes) and USHMM evacuation databases under Cyrillic/Polish/Russian spellings + patronymic.',
            '2. Check Polish Anders’ Army & Tehran Children (1942–43) rosters (CZA, JDC, Sikorski Institute) and OpenList/Memorial Soviet political terror database for 1940 NKVD family deportees.',
            '3. Check Red Army casualty/service databases (Pamyat Naroda) and 1945–46 Polish repatriation lists (Central Committee of Polish Jews / CKŻP in Warsaw).',
            '4. Submit mediated tracing requests via Magen David Adom (many evacuated survivors later made Aliyah in 1948–50 or 1970s–90s) and ICRC.',
        ],
    },
    'libya-maghreb': {
        'summary': 'Reuniting Libyan, Tunisian, Algerian, or Moroccan Jewish families separated by 1938–43 camps (Giado, Bergen-Belsen, Vichy), 1948–51 Aliyah, or 1967 exoduses.',
        'ordered_steps': [
            '1. Establish 1938–51 nationality (Libyan/Italian vs British vs French/Tunisian) — this routes straight to CDEC (live CLI: cdec), Arolsen, UK TNA FO 160/1015, or ANOM.',
            '2. Query JDC Archives (NY/Jerusalem) for Tripoli/Tunis/Casablanca/Italian DP transit lists (beware 1949 IRO false European birthplaces!).',
            '3. Use Israeli moshav origin-village clustering (Libyan towns settled together in Porat, Alma, Zetan, Shalva, Ben Zakai, Netanya, Bat Yam) + CZA Aliyah lists.',
            '4. Request mediated contact in Israel or Italy via Magen David Adom Tracing Service (mdais.org/en/redcross/tracing-services) or Comunità Ebraica di Roma/Milano.',
        ],
    },
    'yemen-mizrahi': {
        'summary': 'Tracing Yemenite, Iraqi, Egyptian, Syrian, or Ethiopian Jewish relatives separated during 1948–1991 mass migrations or the Yemenite/Mizrahi Children Affair.',
        'ordered_steps': [
            '1. Check Central Zionist Archives (CZA) and JDC Archives airlift/transit rolls (Operation Magic Carpet 1949–50, Operation Ezra & Nehemiah 1950–51, Operation Moses 1984, Operation Solomon 1991).',
            '2. For 1948–1954 missing-children cases in Israel, search the declassified Israel State Archives (ISA) Yemenite, Mizrahi & Balkan Children files (archives.gov.il).',
            '3. Use Hebrew patronymic chains (X ben Y ben Z) or 7-generation Ethiopian Abba lineages rather than modern Western surnames.',
            '4. Contact Magen David Adom Tracing Service for mediated living-relative searches in Israel.',
        ],
    },
    'shanghai-escape': {
        'summary': 'Tracing refugees who escaped Nazi Europe via Shanghai (1938–49), Lisbon, Cuba, Sosúa, or Latin America.',
        'ordered_steps': [
            '1. Search JDC Archives Names Database (Shanghai office, Lisbon, Havana, Sosúa/DORSA) and the 1944 Shanghai Emigranten Adressbuch (USHMM / Leo Baeck Institute).',
            '2. Trace 1946–51 onward resettlement via Arolsen/IRO DP files, US/Australian/Israeli arrival manifests, and CEMLA (Argentina) / SIAN (Brazil).',
            '3. Cross-check Aufbau ("Gesucht Wird") missing-relatives notices and register the family in JewishGen Family Finder.',
        ],
    },
}


def cmd_reunify_plan(args):
    sc = REUNIFY_SCENARIOS[args.scenario]
    dm = dm_soundex(args.surname) if args.surname else []
    return {
        'scenario': args.scenario,
        'region_hint': args.region or 'global',
        'surname': args.surname or '',
        'dm_soundex_codes': dm,
        'summary': sc['summary'],
        'ethical_privacy_firewall': (
            'NEVER publish, scrape, or cold-ambush living individuals using private addresses. '
            'Route living-family reconnection strictly through mediated official tracing bureaus '
            '(Magen David Adom, ICRC, Arolsen Archives, DRK Suchdienst) or opt-in registries (JewishGen Family Finder).'
        ),
        'ordered_reunification_steps': sc['ordered_steps'],
        'official_tracing_bureaus': [
            {'name': 'Magen David Adom Tracing Service (Israel — successor to Search Bureau for Missing Relatives)', 'url': 'https://www.mdais.org/en/redcross/tracing-services', 'status': 'VERIFIED'},
            {'name': 'Arolsen Archives (Free Formal Inquiry & 64,000+ Child Search Branch Files)', 'url': 'https://arolsen-archives.org/en/search-explore/inquiries/', 'status': 'VERIFIED'},
            {'name': 'ICRC Central Tracing Agency / Restoring Family Links', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'German Red Cross Tracing Service (DRK Suchdienst)', 'url': 'https://www.drk-suchdienst.de/', 'status': 'VERIFIED'},
            {'name': 'Yad Vashem Central Database of Shoah Victims’ Names (Submitter Reverse-Tracing)', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'VERIFIED'},
            {'name': 'JewishGen Family Finder (Opt-In Cousin Matching)', 'url': 'https://www.jewishgen.org/jgff/', 'status': 'VERIFIED'},
        ],
    }


def main():
    p = argparse.ArgumentParser(description='Global Jewish genealogy, Nazi-persecution tracing & reunification CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('doew', help='Search Austria DÖW Victims Database JSON API')
    p1.add_argument('--lastname', default='')
    p1.add_argument('--firstname', default='')
    p1.add_argument('--birthplace', default='')
    p1.add_argument('--residence', default='')
    p1.add_argument('--phonetic', action='store_true')
    p1.add_argument('--limit', type=int, default=20)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('cdec', help='Search Italy/Rhodes/Libya CDEC Digital Library')
    p2.add_argument('--query', required=True)
    p2.add_argument('--limit', type=int, default=15)
    p2.add_argument('--fetch-details', type=int, default=3, dest='fetch_details')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('holocaust-cz', help='Search Czech/Slovak/Terezín Holocaust.cz Victims Database')
    p3.add_argument('--surname', default='')
    p3.add_argument('--firstname', default='')
    p3.add_argument('--birthplace', default='')
    p3.add_argument('--residence', default='')
    p3.add_argument('--limit', type=int, default=15)
    p3.add_argument('--fetch-details', type=int, default=3, dest='fetch_details')
    p3.add_argument('--output', required=True)

    p4 = sub.add_parser('openarch-nl', help='Search OpenArchieven.nl Dutch Jewish & Sephardi/Suriname JSON API')
    p4.add_argument('--name', default='')
    p4.add_argument('--place', default='')
    p4.add_argument('--archive-code', default='', dest='archive_code')
    p4.add_argument('--limit', type=int, default=15)
    p4.add_argument('--output', required=True)

    p5 = sub.add_parser('dm-soundex', help='Compute 6-digit multi-branch Daitch-Mokotoff Soundex codes')
    p5.add_argument('--surnames', required=True, help='Comma-separated surnames')
    p5.add_argument('--output', required=True)

    p6 = sub.add_parser('route-region', help='Route any of 18 global Jewish regions to verified archives')
    p6.add_argument('--region', required=True, choices=list(ROUTES.keys()))
    p6.add_argument('--town', default='')
    p6.add_argument('--nationality', default='')
    p6.add_argument('--output', required=True)

    p7 = sub.add_parser('reunify-plan', help='Build a Holocaust / displaced Jewish family reunification action plan')
    p7.add_argument('--scenario', required=True, choices=list(REUNIFY_SCENARIOS.keys()))
    p7.add_argument('--region', default='')
    p7.add_argument('--surname', default='')
    p7.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {
        'doew': cmd_doew,
        'cdec': cmd_cdec,
        'holocaust-cz': cmd_holocaust_cz,
        'openarch-nl': cmd_openarch_nl,
        'dm-soundex': cmd_dm_soundex,
        'route-region': cmd_route,
        'reunify-plan': cmd_reunify_plan,
    }
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
