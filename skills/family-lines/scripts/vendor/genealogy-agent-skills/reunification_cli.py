#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Universal stdlib-only CLI for ethical, trauma-informed family reunification & tracing.

Subcommands:
  last-seen         Live Omeka REST JSON query of Last Seen: Finding Family After Slavery (informationwanted.org)
  find-and-connect  Live query of Australia's Find & Connect (Stolen Generations / institutional records locator)
  ia-missing        Live Internet Archive full-text OCR search for historical missing-relatives notices
  route-crisis      Route any of 10 global separation crises to verified mediated tracing bureaus & archives
  consent-checklist Generate a mandatory zero-doxxing, trauma-informed consent & contact protocol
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

LOCK_PATH = '/tmp/reunification_cli_ratelimit.lock'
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


# --- 1. Live Last Seen: Finding Family After Slavery (Omeka REST API) ---
def cmd_last_seen(args):
    params = {'search': args.query, 'per_page': str(args.limit), 'page': str(args.page)}
    url = 'https://informationwanted.org/api/items?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
    items = json.loads(urllib.request.urlopen(req, timeout=20).read().decode('utf-8', 'replace'))
    records = []
    for it in items:
        fields = {}
        for et in it.get('element_texts') or []:
            ename = (et.get('element') or {}).get('name', '')
            val = (et.get('text') or '').strip()
            if not ename or not val:
                continue
            if ename in fields:
                fields[ename] = fields[ename] + ' | ' + val
            else:
                fields[ename] = val
        item_id = it.get('id')
        records.append({
            'id': item_id,
            'web_url': f'https://informationwanted.org/items/show/{item_id}' if item_id else '',
            'title': fields.get('Title', ''),
            'date': fields.get('Date', ''),
            'source_newspaper': fields.get('Source', ''),
            'coverage_location': fields.get('Coverage', ''),
            'relation_location': fields.get('Relation', ''),
            'description': fields.get('Description', ''),
            'transcription': fields.get('Transcription', ''),
            'transcription_status': fields.get('Transcription Status', ''),
        })
    return {
        'source': 'Last Seen: Finding Family After Slavery (Villanova University & Mother Bethel AME — Omeka REST API)',
        'status': 'VERIFIED_LIVE_API',
        'query': args.query,
        'page': args.page,
        'returned': len(records),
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
            'source': 'Find & Connect Australia (Stolen Generations, Forgotten Australians & Former Child Migrants Record Locator)',
            'status': 'BOT_CHALLENGE_DETECTED',
            'query': args.query,
            'state_filter': args.state or 'all',
            'search_url': url,
            'returned': 0,
            'note': 'Find & Connect presented an anti-bot rate interstitial. Do NOT retry rapidly or bypass; open search_url directly in an interactive browser.',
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
        hits.append({'institution_or_entity': label, 'url': eurl})
        if len(hits) >= args.limit:
            break
    for h in hits[: max(0, args.fetch_details)]:
        try:
            h['details'] = fetch_fc_detail(h['url'])
        except Exception as exc:
            h['details_error'] = str(exc)
    return {
        'source': 'Find & Connect Australia (Stolen Generations, Forgotten Australians & Former Child Migrants Record Locator)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'query': args.query,
        'state_filter': args.state or 'all',
        'search_url': url,
        'returned': len(hits),
        'records': hits,
    }


# --- 3. Live Internet Archive Historical Missing-Relatives Full-Text OCR ---
def cmd_ia_missing(args):
    params = {
        'user_query': args.query,
        'hits_per_page': str(args.limit),
        'page': '1',
    }
    url = 'https://archive.org/services/search/beta/page_production/?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    data = json.loads(urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'replace'))
    body = (data.get('response') or {}).get('body') or {}
    hits_obj = body.get('hits') or {}
    records = []
    for h in hits_obj.get('hits') or []:
        f = h.get('fields') or {}
        ident = f.get('identifier', '')
        records.append({
            'identifier': ident,
            'title': f.get('title', ''),
            'date': f.get('date', ''),
            'mediatype': f.get('mediatype', ''),
            'creator': f.get('creator', ''),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })
    return {
        'source': 'Internet Archive Full-Text OCR Search (Missing Friends, Information Wanted & Refugee Bulletins)',
        'status': 'VERIFIED_LIVE_API',
        'query': args.query,
        'total_hits': hits_obj.get('total', len(records)),
        'returned': len(records),
        'records': records,
    }


# --- 4. Global 10-Crisis Mediated Humanitarian Tracing Router ---
CRISES = {
    'holocaust-nazi': {
        'title': 'Holocaust, Nazi Camps, Forced Labor, Hidden Children & Kindertransport (1933–1951)',
        'mediated_bureaus': [
            {'name': 'Arolsen Archives (Free Formal Inquiry + 64,000+ Child Search Branch Files & Aug–Sep 2026 CZA Reunion)', 'url': 'https://arolsen-archives.org/en/search-explore/inquiries/', 'status': 'VERIFIED'},
            {'name': 'Magen David Adom International Tracing Unit (Israel — successor to Search Bureau for Missing Relatives)', 'url': 'https://www.mdais.org/en/redcross/tracing-services', 'status': 'VERIFIED'},
            {'name': 'ICRC Central Tracing Agency / Restoring Family Links (Geneva WWII Archives)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'German Red Cross Tracing Service (DRK Suchdienst)', 'url': 'https://www.drk-suchdienst.de/', 'status': 'VERIFIED'},
            {'name': 'Yad Vashem Central Database (Page of Testimony Submitter Reverse-Tracing)', 'url': 'https://www.yadvashem.org/remembrance/names-recovery-project/why-collect-names.html', 'status': 'VERIFIED'},
            {'name': 'JDC Archives (700k+ assisted persons) & World Jewish Relief (Kindertransport)', 'url': 'https://search.archives.jdc.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'jewish-holocaust-and-diaspora-genealogy',
        'key_tip': 'NEVER stop at an empty online Arolsen search — submit a free formal tracing request. Always log Yad Vashem submitters!',
    },
    'slavery-emancipation': {
        'title': 'Transatlantic Slavery & Post-Emancipation Family Separation (US, Caribbean, Suriname, Latin America)',
        'mediated_bureaus': [
            {'name': 'Last Seen: Finding Family After Slavery (Live CLI: last-seen — 5,000+ ads)', 'url': 'https://informationwanted.org/', 'status': 'VERIFIED'},
            {'name': 'FamilySearch Freedmen’s Bureau & Full-Text Search (2B+ unindexed deeds/probate)', 'url': 'https://www.familysearch.org/en/search/full-text', 'status': 'DOCUMENTED'},
            {'name': 'OpenArchieven.nl Suriname & Dutch Caribbean Emancipation/Slavenregisters', 'url': 'https://api.openarch.nl/1.0/records/search.json', 'status': 'VERIFIED'},
            {'name': 'Enslaved.org & SlaveVoyages (Historical Reconnection Research)', 'url': 'https://enslaved.org/', 'status': 'VERIFIED'},
        ],
        'companion_skill': 'african-american-and-african-diaspora-genealogy',
        'key_tip': 'Search Last Seen ads by BOTH formerly enslaved names AND former enslaver surnames + counties!',
    },
    'indigenous-boarding-stolen': {
        'title': 'Indigenous Boarding Schools (US/Canada) & Australia Stolen Generations',
        'mediated_bureaus': [
            {'name': 'Australia Link-Up Services & AIATSIS Family History Unit (Mediated Tracing & Support)', 'url': 'https://aiatsis.gov.au/family-history', 'status': 'DOCUMENTED'},
            {'name': 'Find & Connect Australia (Live CLI: find-and-connect — Institutional Records Locator)', 'url': 'https://www.findandconnect.gov.au/', 'status': 'VERIFIED'},
            {'name': 'Carlisle Indian School Digital Resource Center (US Federal Boarding School Files)', 'url': 'https://carlisleindian.dickinson.edu/student_records', 'status': 'VERIFIED'},
            {'name': 'National Native American Boarding School Healing Coalition (NABS) & Canada NCTR', 'url': 'https://nctr.ca/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'indigenous-native-american-and-first-nations-genealogy',
        'key_tip': 'Coordinate with Tribal/First Nations registrars and Link-Up counselors; NEVER use commercial DNA to claim tribal enrollment.',
    },
    'dictatorship-disappeared': {
        'title': 'Latin American Military Dictatorship Disappeared Children (Argentina 1976–83, Operation Condor)',
        'mediated_bureaus': [
            {'name': 'Abuelas de Plaza de Mayo (Grandmothers of Plaza de Mayo)', 'url': 'https://www.abuelas.org.ar/', 'status': 'DOCUMENTED'},
            {'name': 'CONADI (Comisión Nacional por el Derecho a la Identidad, Argentina) & BNDG Genetic Bank', 'url': 'https://www.argentina.gob.ar/derechoshumanos/conadi', 'status': 'DOCUMENTED'},
            {'name': 'ICRC Restoring Family Links (Regional Southern Cone)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'latin-american-caribbean-and-hispanic-genealogy',
        'key_tip': 'CONADI & Abuelas provide confidential, free legal and DNA identity verification against the National Genetic Data Bank of relatives of the disappeared.',
    },
    'korean-war-and-adoptees': {
        'title': 'Korean War Separated Families (1950–53) & Korean Overseas Adoptees',
        'mediated_bureaus': [
            {'name': 'National Center for the Rights of the Child (NCRC — Single-Window Adoption Archive since July 19, 2025!)', 'url': 'https://www.ncrc.or.kr/ncrc_en/main.do', 'status': 'VERIFIED'},
            {'name': 'Republic of Korea Adoption Portal (KAdoption — Disclosure Petitions)', 'url': 'https://www.kadoption.or.kr/en/', 'status': 'VERIFIED'},
            {'name': 'Korean Red Cross & Ministry of Unification Separated Families Registry (Video Letters & Reunions)', 'url': 'https://unikorea.go.kr/', 'status': 'VERIFIED'},
        ],
        'companion_skill': 'east-and-southeast-asian-genealogy',
        'key_tip': 'As of July 19, 2025, Korean adoption agency records transferred to the public NCRC — file Adoption Information Disclosure Petitions through NCRC/KAdoption!',
    },
    'indochina-boat-people': {
        'title': 'Vietnamese, Cambodian, Lao & Hmong War Refugees & Boat People (1975–1995)',
        'mediated_bureaus': [
            {'name': 'ICRC Restoring Family Links & National Red Cross Tracing', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'UNHCR Archives & Refugee Records Inquiry (Pulau Bidong, Galang, Phanat Nikhom, Ban Vinai, Khao-I-Dang)', 'url': 'https://www.unhcr.org/', 'status': 'DOCUMENTED'},
            {'name': 'International Social Service (ISS — Cross-Border Family Tracing)', 'url': 'https://www.iss-ssi.org/', 'status': 'DOCUMENTED'},
            {'name': 'USCIS Genealogy / FOIA A-File Request (ODP & Refugee Resettlement Files)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'east-and-southeast-asian-genealogy',
        'key_tip': 'Obtain the exact UNHCR boat/camp case number from a relative’s US/Canadian/Australian/French immigration A-File first!',
    },
    'partition-south-asia': {
        'title': '1947 Partition of British India (India, Pakistan & Bangladesh)',
        'mediated_bureaus': [
            {'name': 'ICRC / Indian Red Cross / Pakistan Red Crescent / Bangladesh Red Crescent', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'National Archives of India & State Evacuee Property / RL-2 Refugee Claims', 'url': 'https://nationalarchives.nic.in/', 'status': 'DOCUMENTED'},
            {'name': 'Partition Museum Amritsar & 1947 Partition Archive (Oral History Leads)', 'url': 'https://www.partitionmuseum.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'indian-south-asian-genealogy',
        'key_tip': 'Track the exact pre-1947 tehsil/village and post-1947 refugee colony or evacuee claim (RL-2) allotment district.',
    },
    'armenian-ottoman-1915': {
        'title': '1915–1923 Armenian, Assyrian & Anatolian/Pontic Greek Genocide & Population Exchange',
        'mediated_bureaus': [
            {'name': 'Houshamadyan Open Digital Archive (Ottoman Armenian Village Reconstruction)', 'url': 'https://www.houshamadyan.org/home.html', 'status': 'VERIFIED'},
            {'name': 'French OFPRA (Nansen Passport & Stateless Refugee Files, 1922–1950s)', 'url': 'https://www.ofpra.gouv.fr/', 'status': 'DOCUMENTED'},
            {'name': 'Near East Relief Historical Society & ICRC WWI Prisoners/Civilians Archives', 'url': 'https://grandeguerre.icrc.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'middle-eastern-armenian-romani-and-post-soviet-genealogy',
        'key_tip': 'Match orphanage admission rolls (Aleppo, Beirut, Jerusalem, Athens) and 1920s Nansen certificates back to the pre-1915 Ottoman vilayet/village.',
    },
    'soviet-cold-war-deportation': {
        'title': 'Soviet Repression, Gulag/Siberian Deportations, Ostarbeiter & Iron Curtain Separations',
        'mediated_bureaus': [
            {'name': 'Arolsen Archives (Ostarbeiter Forced Laborers & Postwar DP Files)', 'url': 'https://arolsen-archives.org/en/search-explore/inquiries/', 'status': 'VERIFIED'},
            {'name': 'German Red Cross Tracing Service (DRK Suchdienst — Eastern Europe & POWs)', 'url': 'https://www.drk-suchdienst.de/', 'status': 'VERIFIED'},
            {'name': 'ICRC Central Tracing Agency & International Memorial / OpenList (3M+ Repression Biographies)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'middle-eastern-armenian-romani-and-post-soviet-genealogy',
        'key_tip': 'Search under Cyrillic patronymics AND German phonetic transliterations used on wartime Ostarbeiter/EWZ cards.',
    },
    'modern-conflict-refugee': {
        'title': 'Modern Armed Conflict, Migration & Humanitarian Family Separation',
        'mediated_bureaus': [
            {'name': 'ICRC Restoring Family Links (411,500+ active missing cases worldwide; Trace the Face)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'Local National Red Cross / Red Crescent Society Tracing Office', 'url': 'https://familylinks.icrc.org/en/Pages/home.aspx', 'status': 'DOCUMENTED'},
            {'name': 'UNHCR & International Social Service (ISS)', 'url': 'https://www.iss-ssi.org/', 'status': 'DOCUMENTED'},
        ],
        'companion_skill': 'family-reunification-and-tracing-bridge',
        'key_tip': 'Never post personal details of missing vulnerable refugees publicly on social media — register confidentially through Red Cross / Red Crescent RFL.',
    },
}


def cmd_route_crisis(args):
    c = dict(CRISES[args.crisis])
    c['crisis'] = args.crisis
    if args.surname:
        c['target_surname'] = args.surname
    c['mandatory_safeguard'] = (
        'ZERO-DOXXING RULE: Never expose living personal contact data. Always initiate living-relative '
        'contact through mediated official tracing agencies or opt-in consent registries.'
    )
    return c


# --- 5. Trauma-Informed Consent & Zero-Doxxing Checklist ---
def cmd_consent_checklist(args):
    base = [
        '1. ZERO LIVING PII EXPOSURE: Redact birthdates, street addresses, phone numbers, and emails of all living people from any public tree, repo, or report.',
        '2. VERIFY BEFORE REACHING OUT: Confirm documentary convergence across >=2 independent sources before assuming two people share a biological or historical tie.',
        '3. USE MEDIATED OFFICIAL CHANNELS FIRST: Whenever a case involves war, genocide, adoption, state removal, or dictatorship appropriation, let a trained intermediary (ICRC, MDA, Arolsen, DRK, Link-Up, NCRC, CONADI) make the first contact and check whether the other party consents.',
        '4. NO UNANNOUNCED AMBUSHES OR PUBLIC REVEALS: Never message a living person’s employer, spouse, or children with sensitive family secrets or post speculative claims on social media.',
        '5. RESPECT AN IMMEDIATE "NO CONTACT" BOUNDARY: A living relative has an absolute ethical right to decline contact or ask for medical/historical facts only without an ongoing relationship.',
    ]
    extra = {
        'hidden-child-or-adoptee': [
            '6. IDENTITY-DISCOVERY CARE: The recipient may NOT know they were adopted, hidden during the Holocaust, or born to different biological parents. First contact must be private, gentle, non-demanding, and ideally mediated by a specialist (OSE, MDA, NCRC, or licensed adoption/trauma counselor).',
        ],
        'stolen-generations-or-boarding-school': [
            '6. CULTURAL & ELDER SAFETY: Engage Indigenous-led reunion services (Link-Up Australia, AIATSIS, Tribal Historic Preservation Officers) so trauma support, cultural protocols, and Elder consent lead every step.',
        ],
        'dictatorship-disappeared': [
            '6. LEGAL & FORENSIC PROTECTION: Route suspected identity-appropriation cases directly through Abuelas de Plaza de Mayo / CONADI so the person’s legal safety, psychological support, and genetic verification are protected.',
        ],
        'general-displaced': [
            '6. GENTLE OPT-IN OUTREACH: Keep any direct inquiry (only via opt-in genealogy registries like JewishGen Family Finder) brief, factual, and low-pressure, sharing your own ancestor’s town/era rather than demanding immediate personal disclosures.',
        ],
    }
    return {
        'case_type': args.case_type,
        'protocol': 'Trauma-Informed Consent, Mediation & Living-Privacy Safeguard Checklist',
        'mandatory_rules': base + extra[args.case_type],
    }


def main():
    p = argparse.ArgumentParser(description='Universal ethical family reunification & tracing CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('last-seen', help='Live query of Last Seen: Finding Family After Slavery (informationwanted.org API)')
    p1.add_argument('--query', required=True)
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('find-and-connect', help='Live query of Australia Find & Connect (Stolen Generations institutional locator)')
    p2.add_argument('--query', required=True)
    p2.add_argument('--state', default='all', help='all, NSW, VIC, QLD, WA, SA, TAS, NT, ACT')
    p2.add_argument('--limit', type=int, default=10)
    p2.add_argument('--fetch-details', type=int, default=0, dest='fetch_details')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('ia-missing', help='Live Internet Archive full-text OCR search for missing-relatives notices')
    p3.add_argument('--query', required=True)
    p3.add_argument('--limit', type=int, default=10)
    p3.add_argument('--output', required=True)

    p4 = sub.add_parser('route-crisis', help='Route a historical/modern separation crisis to official mediated tracing bureaus')
    p4.add_argument('--crisis', required=True, choices=list(CRISES.keys()))
    p4.add_argument('--surname', default='')
    p4.add_argument('--output', required=True)

    p5 = sub.add_parser('consent-checklist', help='Generate a trauma-informed zero-doxxing consent & contact protocol')
    p5.add_argument(
        '--case-type',
        required=True,
        dest='case_type',
        choices=['hidden-child-or-adoptee', 'stolen-generations-or-boarding-school', 'dictatorship-disappeared', 'general-displaced'],
    )
    p5.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {
        'last-seen': cmd_last_seen,
        'find-and-connect': cmd_find_and_connect,
        'ia-missing': cmd_ia_missing,
        'route-crisis': cmd_route_crisis,
        'consent-checklist': cmd_consent_checklist,
    }
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
