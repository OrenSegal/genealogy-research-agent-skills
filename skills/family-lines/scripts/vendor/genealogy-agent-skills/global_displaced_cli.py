#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Armenian/Assyrian/Pontic Greek, Romani/Sinti (Porajmos),
Arab/Levantine/Ottoman, and Post-Soviet/Volksdeutsche displaced-lineage research.

Subcommands:
  doew-romani      Live query of Austria's DÖW Opferdatenbank JSON API (incl. Romani/Sinti Porajmos victims)
  route-community  Route research across the 4 major Eurasian/Middle Eastern displaced communities
"""

import argparse
import fcntl
import html as html_lib
import http.cookiejar
import json
import os
import re
import time
import urllib.parse
import urllib.request

LOCK_PATH = '/tmp/global_displaced_ratelimit.lock'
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


# --- 1. Live Austria DÖW Opferdatenbank JSON API (Romani/Sinti & Political/Gestapo/Shoah) ---
def cmd_doew_romani(args):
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
    polite_wait()
    url = 'https://www.doew.at/ajaxsearch?' + urllib.parse.urlencode(ajax_params)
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
        'source': 'DÖW Austria Opferdatenbank JSON API (covers Austrian Romani/Sinti Porajmos, Lackenbach, Gestapo, Political & Shoah victims)',
        'status': 'VERIFIED_LIVE_API',
        'query': {k: v for k, v in ajax_params.items() if k in ('lastname', 'firstname', 'birthplace', 'residence') and v},
        'total_records': data.get('iTotalDisplayRecords', len(records)),
        'returned': len(records),
        'records': records,
    }


# --- 2. Community Routing Matrix ---
COMMUNITIES = {
    'armenian-assyrian-pontic-greek': {
        'title': 'Armenian, Assyrian & Anatolian/Pontic Greek Survivors (1915–1923 Genocide & Population Exchange)',
        'key_traps': 'Pre-1923 emigrants appear on Western manifests as "Turkey" or "Turkey in Asia". Match orphanage/Nansen dossiers back to the exact Ottoman vilayet & village.',
        'archives': [
            {'name': 'Houshamadyan Open Digital Archive (Ottoman Armenian Vilayet/Village Reconstruction)', 'url': 'https://www.houshamadyan.org/home.html', 'status': 'VERIFIED'},
            {'name': 'French OFPRA Stateless Armenian Refugee / Nansen Passport Dossiers (1922–1950s)', 'url': 'https://www.ofpra.gouv.fr/', 'status': 'DOCUMENTED'},
            {'name': 'Near East Relief Orphanage Rolls (Aleppo, Beirut, Jerusalem, Athens, Alexandropol) & ICRC WWI Archives', 'url': 'https://grandeguerre.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'General State Archives of Greece (GAK — 1923 Anatolian/Pontic Greek Refugee Compensation Dossiers)', 'url': 'https://www.gak.gr/', 'status': 'DOCUMENTED'},
        ],
    },
    'romani-sinti-porajmos': {
        'title': 'Romani & Sinti Victims of the Nazi Porajmos (1933–1945)',
        'key_traps': 'Families often alternated maternal/paternal civil surnames alongside internal Romani names — corroborate with exact birth dates & home districts.',
        'archives': [
            {'name': 'Auschwitz-Birkenau State Museum (2 Original Zigeunerfamilienlager Hauptbücher — ~20,946 names!)', 'url': 'https://www.auschwitz.org/en/museum/about-the-available-data/sinti-and-roma', 'status': 'VERIFIED'},
            {'name': 'DÖW Austria Opferdatenbank (Live CLI: doew-romani — Burgenland/Lackenbach/Vienna Romani & Sinti)', 'url': 'https://www.doew.at/personensuche', 'status': 'VERIFIED'},
            {'name': 'Arolsen Archives (Free Formal Inquiry) & Documentation Centre of German Sinti and Roma (Heidelberg)', 'url': 'https://arolsen-archives.org/en/search-explore/inquiries/', 'status': 'VERIFIED'},
            {'name': 'Museum of Romani Culture (Brno — Lety & Hodonín camps) & Holocaust.cz', 'url': 'https://www.holocaust.cz/en/database-of-victims/', 'status': 'VERIFIED'},
        ],
    },
    'arab-levantine-palestinian-mahjar': {
        'title': 'Arab, Levantine, Palestinian & North African Muslim/Christian Lineages',
        'key_traps': 'Pre-1920 Mahjar manifests list Lebanon/Syria/Palestine as "Turkey" or "Syria", and Western clerks frequently converted the father’s given name into the family surname!',
        'archives': [
            {'name': 'FamilySearch Collection 4496121 & IGRA (Israel State Archives Digitized Ottoman Nüfus 1876–1917)', 'url': 'https://www.familysearch.org/en/search/collection/4496121', 'status': 'VERIFIED'},
            {'name': 'UNRWA Palestine Refugee Archives (~30M files covering 6M+ refugees; restricted to registered family requests)', 'url': 'https://www.un.org/unispal/en/document/unrwa-press-release-05sep25', 'status': 'VERIFIED'},
            {'name': 'Maronite, Melkite, Orthodox & Syriac Parish Registers + Americas Mahjar Arrival Portals (CEMLA, Museu da Imigração)', 'url': 'https://acervodigital.museudaimigracao.org.br/', 'status': 'VERIFIED'},
        ],
    },
    'post-soviet-slavic-baltic-volksdeutsche': {
        'title': 'Post-Soviet Repression Deportees, Ostarbeiter & Volksdeutsche (EWZ)',
        'key_traps': 'Search Cyrillic patronymics AND wartime German phonetic spellings. Baltic, Ukrainian & Polish archives are far more open than Russian FSB archives.',
        'archives': [
            {'name': 'International Memorial / OpenList (3M+ Soviet Political Terror Biographies 1917–1991; open via browser/mirrors)', 'url': 'https://www.tandfonline.com/doi/full/10.1080/09668136.2026.2641124', 'status': 'DOCUMENTED'},
            {'name': 'Arolsen Archives (Soviet/Polish/Ukrainian Ostarbeiter Forced Laborers & Postwar DP Files)', 'url': 'https://arolsen-archives.org/en/search-explore/inquiries/', 'status': 'VERIFIED'},
            {'name': 'EWZ Einwandererzentralstelle Sippenfragebogen (4-Generation Volksdeutsche Pedigrees — NARA / Bundesarchiv)', 'url': 'https://www.archives.gov/', 'status': 'DOCUMENTED'},
            {'name': 'Ukrainian SBU, Polish IPN, Lithuanian LYA, Latvian LNA, Estonian Rahvusarhiiv & Pamyat Naroda', 'url': 'https://www.ra.ee/', 'status': 'DOCUMENTED'},
        ],
    },
}


def cmd_route(args):
    out = dict(COMMUNITIES[args.community])
    out['community'] = args.community
    if args.region:
        out['region_hint'] = args.region
    return out


def main():
    p = argparse.ArgumentParser(description='Armenian, Romani/Sinti, Levantine/Arab & Post-Soviet genealogy CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('doew-romani', help='Search Austria DÖW Opferdatenbank JSON API (incl. Romani/Sinti Porajmos)')
    p1.add_argument('--lastname', default='')
    p1.add_argument('--firstname', default='')
    p1.add_argument('--birthplace', default='')
    p1.add_argument('--residence', default='')
    p1.add_argument('--limit', type=int, default=15)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('route-community', help='Route Armenian/Assyrian/Pontic Greek, Romani/Sinti, Arab/Levantine, or Post-Soviet research')
    p2.add_argument('--community', required=True, choices=list(COMMUNITIES.keys()))
    p2.add_argument('--region', default='')
    p2.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'doew-romani': cmd_doew_romani, 'route-community': cmd_route}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
