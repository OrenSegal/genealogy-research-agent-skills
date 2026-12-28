#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Indigenous, Native American, First Nations, Stolen Generations & Māori genealogy.

Subcommands:
  carlisle          Live search of Carlisle Indian School Digital Resource Center (NARA RG 75 student files/cards)
  find-and-connect  Live search of Australia's Find & Connect (Stolen Generations institutional record locator)
  route-nation      Route US Native/Alaska Native, Canada First Nations/Métis/Inuit, Australia, NZ Māori, or LatAm research
"""

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import time
import urllib.parse
import urllib.request

LOCK_PATH = '/tmp/indigenous_archives_ratelimit.lock'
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
    s = re.sub(r'<br\s*/?>', ' ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


# --- 1. Live Carlisle Indian School Digital Resource Center ---
def cmd_carlisle(args):
    params = {'combine': args.query}
    url = 'https://carlisleindian.dickinson.edu/search-student-records?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    page = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')

    seen = set()
    records = []
    # Match rows or student_files links
    for m in re.finditer(r'href="(/student_files/[^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        path = m.group(1)
        if path in seen:
            continue
        title = strip_tags(m.group(2))
        if not title:
            continue
        seen.add(path)
        records.append({
            'title': title,
            'url': 'https://carlisleindian.dickinson.edu' + path,
            'nara_series_hint': 'NARA Record Group 75, Entries 1327–1330 (Carlisle Indian Industrial School, 1879–1918)',
        })
        if len(records) >= args.limit:
            break

    return {
        'source': 'Carlisle Indian School Digital Resource Center (Dickinson College — NARA RG 75)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'query': args.query,
        'search_url': url,
        'returned': len(records),
        'sovereignty_note': 'Search also by Indigenous name, Nation, or entry date; boarding schools frequently altered student names.',
        'records': records,
    }


# --- 2. Live Australia Find & Connect Institutional Locator ---
def fetch_fc_detail(url: str) -> dict:
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    raw = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')
    m = re.search(r'<h1[^>]*>.*?</h1>(.*?)(?:<footer|id="footer")', raw, re.S | re.I)
    chunk = m.group(0) if m else raw[:12000]
    chunk = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', chunk, flags=re.S | re.I)
    lines = [html_lib.unescape(l).strip() for l in re.sub(r'<[^>]+>', '\n', chunk).splitlines() if l.strip()]
    summary_lines = []
    started = False
    for l in lines:
        if l == 'Details':
            started = True
            continue
        if started:
            if l in ('Read more', 'Gallery', 'More info', 'Map'):
                if summary_lines:
                    break
                continue
            if len(l) > 25:
                summary_lines.append(l)
            if len(summary_lines) >= 4:
                break
    return {
        'url': url,
        'summary': ' '.join(summary_lines)[:900],
        'records_tab_hint': url.rstrip('/') + '/#records',
    }


def cmd_find_and_connect(args):
    params = {'query': args.query, 'category': 'all', 'loc': args.state or 'all'}
    url = 'https://www.findandconnect.gov.au/search-results/?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    page = urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace')
    if 'pardon our interruption' in page.lower() or 'incapsula' in page.lower():
        return {
            'source': 'Find & Connect Australia (Stolen Generations & Institutional Care Records Locator)',
            'status': 'BOT_CHALLENGE_DETECTED',
            'query': args.query,
            'state_filter': args.state or 'all',
            'search_url': url,
            'returned': 0,
            'note': 'Find & Connect presented an anti-bot rate interstitial. Do NOT retry rapidly or bypass; open search_url directly in an interactive browser.',
            'support_services': 'Engage state Link-Up Services & AIATSIS Family History Unit for free culturally safe tracing and counseling.',
            'records': [],
        }

    seen = set()
    hits = []
    for m in re.finditer(
        r'href="(https://www\.findandconnect\.gov\.au/entity/[^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S | re.I,
    ):
        eurl = m.group(1)
        label = strip_tags(m.group(2))
        if not label or eurl in seen:
            continue
        seen.add(eurl)
        hits.append({'institution': label, 'url': eurl})
        if len(hits) >= args.limit:
            break

    for h in hits[: max(0, args.fetch_details)]:
        try:
            h['details'] = fetch_fc_detail(h['url'])
        except Exception as exc:
            h['details_error'] = str(exc)

    return {
        'source': 'Find & Connect Australia (Stolen Generations & Institutional Care Records Locator)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'query': args.query,
        'state_filter': args.state or 'all',
        'search_url': url,
        'returned': len(hits),
        'support_services': 'Engage state Link-Up Services & AIATSIS Family History Unit for free culturally safe tracing and counseling.',
        'records': hits,
    }


# --- 3. Sovereignty-First Global Indigenous Archive Router ---
NATION_ROUTES = {
    'us-native-american': {
        'title': 'United States Native American Nations',
        'primary_records': [
            {'name': '1900 & 1910 Special Indian Population Schedules (US Federal Census)', 'url': 'https://www.archives.gov/research/native-americans', 'status': 'DOCUMENTED'},
            {'name': 'BIA Annual Indian Census Rolls (1885–1940, NARA M595)', 'url': 'https://www.archives.gov/research/native-americans/census', 'status': 'DOCUMENTED'},
            {'name': 'Dawes Rolls (Five Civilized Tribes + Freedmen + Rejected Packets), Guion Miller, Baker, Durant & 1928 CA Rolls', 'url': 'https://www.archives.gov/research/native-americans/dawes', 'status': 'DOCUMENTED'},
            {'name': 'BIA Allotment & Heirship Probate Files (NARA RG 75 — sworn multi-generation pedigrees)', 'url': 'https://www.archives.gov/research/native-americans', 'status': 'DOCUMENTED'},
            {'name': 'Carlisle Indian School Digital Resource Center (Live CLI: carlisle) & NABS Healing Coalition', 'url': 'https://carlisleindian.dickinson.edu/student_records', 'status': 'VERIFIED'},
        ],
    },
    'us-alaska-native': {
        'title': 'Alaska Native Peoples (Iñupiat, Yup’ik, Aleut/Unangax̂, Athabascan, Tlingit, Haida, Tsimshian)',
        'primary_records': [
            {'name': 'NARA Seattle — BIA Alaska Division, Reindeer, Native Allotment & School Records', 'url': 'https://www.archives.gov/seattle', 'status': 'DOCUMENTED'},
            {'name': 'Russian Orthodox Church in Alaska Vital Records (Library of Congress / FamilySearch, 1816–1936)', 'url': 'https://www.loc.gov/', 'status': 'DOCUMENTED'},
            {'name': 'ANCSA Regional Corporation & Village Corporation Enrollment Offices', 'url': 'tribal-enrollment-office', 'status': 'DOCUMENTED'},
        ],
    },
    'canada-first-nations-metis-inuit': {
        'title': 'Canada — First Nations, Métis & Inuit',
        'primary_records': [
            {'name': 'LAC RG 10 (Treaty Annuity Paylists, Band Membership, Residential School Registers) & 1901 Canadian Census', 'url': 'https://library-archives.canada.ca/', 'status': 'DOCUMENTED'},
            {'name': 'LAC RG 15 Métis Scrip Applications (1870–1924) & Hudson’s Bay Company Archives (HBCA)', 'url': 'https://www.gov.mb.ca/chc/archives/hbca/', 'status': 'DOCUMENTED'},
            {'name': 'Inuit Disc Numbers (E-/W-Numbers 1941–71) & Project Surname (1969–72) + Mission Registers', 'url': 'https://library-archives.canada.ca/', 'status': 'DOCUMENTED'},
            {'name': 'National Centre for Truth and Reconciliation (NCTR — Residential Schools)', 'url': 'https://nctr.ca/', 'status': 'DOCUMENTED'},
        ],
    },
    'australia-stolen-generations': {
        'title': 'Australia — Aboriginal & Torres Strait Islander Peoples & Stolen Generations',
        'primary_records': [
            {'name': 'Find & Connect Institutional Records Locator (Live CLI: find-and-connect)', 'url': 'https://www.findandconnect.gov.au/', 'status': 'VERIFIED'},
            {'name': 'AIATSIS Family History Unit (Canberra)', 'url': 'https://aiatsis.gov.au/family-history', 'status': 'DOCUMENTED'},
            {'name': 'State Link-Up Services (Free Indigenous-led Mediated Tracing & Reunion Support)', 'url': 'https://www.healingfoundation.org.au/', 'status': 'DOCUMENTED'},
        ],
    },
    'nz-maori-whakapapa': {
        'title': 'Aotearoa New Zealand — Māori Whakapapa',
        'primary_records': [
            {'name': 'Kaumātua, Marae, Hapū & Iwi Whakapapa Registrars (Primary Authority)', 'url': 'iwi-authority', 'status': 'VERIFIED'},
            {'name': 'Māori Land Court Minute Books (1865–present — sworn courtroom whakapapa)', 'url': 'https://www.maorilandcourt.govt.nz/', 'status': 'DOCUMENTED'},
            {'name': 'NZ BDM Historical Records (separate Māori civil registration from 1913) & Mission Books', 'url': 'https://www.bdmhistoricalrecords.dia.govt.nz/', 'status': 'DOCUMENTED'},
        ],
    },
    'latin-america-indigenous': {
        'title': 'Latin America — Indigenous Peoples (Maya, Nahua, Zapotec, Quechua, Aymara, Mapuche, Guaraní, etc.)',
        'primary_records': [
            {'name': 'Colonial Catholic Libros de Indios / Naturales / Castas (FamilySearch digitized parish books)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Padrones & Matrículas de Tributos (AGN Mexico, AGN Peru, AGI Seville)', 'url': 'https://pares.cultura.gob.es/', 'status': 'DOCUMENTED'},
        ],
    },
}


def cmd_route(args):
    out = dict(NATION_ROUTES[args.region])
    out['region'] = args.region
    if args.nation:
        out['nation_hint'] = args.nation
    out['sovereignty_firewall'] = (
        'TRIBAL SOVEREIGNTY RULE: Citizenship/enrollment is determined SOLELY by each sovereign Indigenous Nation’s '
        'enrollment office. Commercial DNA ethnicity tests NEVER establish tribal affiliation or enrollment eligibility.'
    )
    return out


def main():
    p = argparse.ArgumentParser(description='Indigenous, Native American, First Nations, Stolen Generations & Māori CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('carlisle', help='Search Carlisle Indian School Digital Resource Center student records')
    p1.add_argument('--query', required=True)
    p1.add_argument('--limit', type=int, default=15)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('find-and-connect', help='Search Australia Find & Connect Stolen Generations institutional locator')
    p2.add_argument('--query', required=True)
    p2.add_argument('--state', default='all')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--fetch-details', type=int, default=0, dest='fetch_details')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('route-nation', help='Route global Indigenous genealogy research')
    p3.add_argument('--region', required=True, choices=list(NATION_ROUTES.keys()))
    p3.add_argument('--nation', default='')
    p3.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'carlisle': cmd_carlisle, 'find-and-connect': cmd_find_and_connect, 'route-nation': cmd_route}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
