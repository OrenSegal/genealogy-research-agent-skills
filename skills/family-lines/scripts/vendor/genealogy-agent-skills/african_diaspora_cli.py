#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for African American & Global African Diaspora genealogy.

Subcommands:
  last-seen         Live query of Last Seen: Finding Family After Slavery (informationwanted.org Omeka REST API)
  openarch-suriname Live query of OpenArchieven.nl Suriname & Dutch Caribbean Emancipation / Slavenregisters / Volkstelling
  brick-wall-1870   Build a concrete step-by-step US pre-1870 brick-wall research plan
  route-diaspora    Route US, British/French/Dutch Caribbean, Canada, Brazil/Latin America, or Africa research
"""

import argparse
import fcntl
import json
import os
import time
import urllib.parse
import urllib.request

LOCK_PATH = '/tmp/african_diaspora_ratelimit.lock'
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
            if ename and val:
                fields[ename] = (fields[ename] + ' | ' + val) if ename in fields else val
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
        })
    return {
        'source': 'Last Seen: Finding Family After Slavery (Villanova Univ. / Mother Bethel AME — Omeka REST API)',
        'status': 'VERIFIED_LIVE_API',
        'query': args.query,
        'returned': len(records),
        'records': records,
    }


def cmd_openarch_suriname(args):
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
        })
    return {
        'source': 'OpenArchieven.nl JSON API (Nationaal Archief Suriname / Dutch Caribbean Emancipation, Slavenregisters & Volkstelling)',
        'status': 'VERIFIED_LIVE_API',
        'query': params,
        'total_found': resp.get('number_found', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


def cmd_brick_wall_1870(args):
    loc = f'{args.county}, {args.state}' if args.county else args.state
    return {
        'ancestor_surname': args.surname,
        'ancestor_given': args.given or '(check all household given names)',
        'target_location': loc,
        'critical_warning': (
            'DO NOT assume the 1870 surname equals the last enslaver’s surname! '
            'Test candidate enslavers geographically from 1870–1880 neighbors, Freedmen’s Bureau labor contracts, '
            'Freedman’s Bank entries, USCT pensions, and death-certificate birthplaces.'
        ),
        'ordered_breakthrough_steps': [
            f'1. Cluster the 1870 & 1880 US Censuses for {loc}: transcribe EVERY household 10 pages before and after {args.surname} (both Black and white neighbors) and note birth states of parents.',
            f'2. Run live CLI `last-seen` for "{args.surname}", "{args.county or args.state}", and candidate former enslaver names to catch post-emancipation newspaper reunification ads.',
            '3. Search Freedmen’s Bureau records (labor contracts 1865–68, marriage/cohabitation registers, ration & claim rolls) and Freedman’s Bank Signature Books (480k+ depositors naming parents, siblings, plantation & former enslaver!).',
            '4. Check USCT Civil War Service & Widow/Dependent Pension Files (NARA) and Southern Claims Commission testimony (1871–80) for every adult male in the FAN-club.',
            f'5. Run FamilySearch Full-Text Search (familysearch.org/en/search/full-text) on unindexed county wills, probate inventories, estate divisions, and chancery suits in {loc} using candidate enslaver surnames + enslaved given names.',
            '6. Cross-check 1850 & 1860 Slave Schedules STRICTLY for age-sex-count consistency against probate/estate inventories — never as standalone identity proof.',
            '7. Test whether the line was Free People of Color pre-1865: check 1790–1860 population censuses, county Free Negro Registers, and manumission deeds.',
        ],
    }


DIASPORA_ROUTES = {
    'us-slavery-1870': {
        'focus': 'African American US Emancipation & Pre-1870 Enslaved / Free People of Color Research',
        'primary_archives': [
            {'name': 'Last Seen: Finding Family After Slavery (Live CLI: last-seen)', 'url': 'https://informationwanted.org/', 'status': 'VERIFIED'},
            {'name': 'FamilySearch Full-Text Search (2B+ unindexed deeds, wills, probate & Freedmen’s Bureau)', 'url': 'https://www.familysearch.org/en/search/full-text', 'status': 'DOCUMENTED'},
            {'name': 'Freedman’s Bank Signature Books (480k+ depositors, 1865–1874)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'NARA USCT Pensions, Southern Claims Commission & Freedmen’s Bureau', 'url': 'https://www.archives.gov/research/african-americans', 'status': 'DOCUMENTED'},
        ],
    },
    'caribbean-british': {
        'focus': 'British West Indies (Jamaica, Barbados, Trinidad, Guyana, Bahamas, Leeward/Windward Islands)',
        'primary_archives': [
            {'name': 'UK National Archives T 71 Slave Registers (1813–1834 — names enslaved individuals & mothers!)', 'url': 'https://www.nationalarchives.gov.uk/', 'status': 'DOCUMENTED'},
            {'name': 'UCL Legacies of British Slavery (estates & compensation claims; open in browser)', 'url': 'https://www.ucl.ac.uk/lbs/', 'status': 'DOCUMENTED'},
            {'name': 'Anglican Parish Registers & Colonial Civil Registration (FamilySearch)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
    },
    'caribbean-french-dutch': {
        'focus': 'Suriname, Curaçao, Aruba, Haiti, Guadeloupe, Martinique, Réunion & French Guiana',
        'primary_archives': [
            {'name': 'OpenArchieven.nl Suriname & Dutch Caribbean (Live CLI: openarch-suriname)', 'url': 'https://api.openarch.nl/1.0/records/search.json', 'status': 'VERIFIED'},
            {'name': 'Nationaal Archief Suriname 1863 Emancipation & Slavenregisters (1830–1863)', 'url': 'https://www.nationaalarchief.nl/', 'status': 'DOCUMENTED'},
            {'name': 'French ANOM 1848 Registres d’Individualité & État Civil (open in browser)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED'},
        ],
    },
    'canada-black-loyalists': {
        'focus': 'Black Loyalists (Nova Scotia/New Brunswick/Sierra Leone) & Underground Railroad (Ontario)',
        'primary_archives': [
            {'name': 'Book of Negroes (1783) & Nova Scotia Archives African Nova Scotian Diaspora', 'url': 'https://archives.novascotia.ca/', 'status': 'DOCUMENTED'},
            {'name': 'Library and Archives Canada (1851–1921 Censuses, Upper Canada Land Petitions)', 'url': 'https://library-archives.canada.ca/', 'status': 'DOCUMENTED'},
        ],
    },
    'brazil-afro-latin': {
        'focus': 'Brazil, Cuba, Puerto Rico, Colombia & Spanish/Portuguese Americas',
        'primary_archives': [
            {'name': 'Catholic Parish Registers (batismos/casamentos de escravos, libros de pardos y morenos — note African ethnonyms!)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Slave Societies Digital Archive (Vanderbilt — Cuba, Brazil, Colombia ecclesiastical books)', 'url': 'https://www.slavesocieties.org/', 'status': 'DOCUMENTED'},
            {'name': 'Enslaved.org & SlaveVoyages (Transatlantic & Intra-American databases)', 'url': 'https://enslaved.org/', 'status': 'VERIFIED'},
        ],
    },
    'africa-modern-oral-mission': {
        'focus': 'Continental African Lineages (West, East, Central, Southern Africa & Returnee Settlements)',
        'primary_archives': [
            {'name': 'Elder Oral Lineage Documentation (clans, praise names, village migration sequence — FIRST PRIORITY!)', 'url': 'local-oral-protocol', 'status': 'VERIFIED'},
            {'name': 'Missionary Society Registers (CMS, Catholic White Fathers, Methodist, Lutheran — 1850s–1950s)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Colonial Archives (UK TNA CO, French ANOM, Portuguese AHU) & Liberia ACS Rolls', 'url': 'https://www.nationalarchives.gov.uk/', 'status': 'DOCUMENTED'},
        ],
    },
}


def cmd_route(args):
    out = dict(DIASPORA_ROUTES[args.region])
    out['region'] = args.region
    if args.island:
        out['location_hint'] = args.island
    return out


def main():
    p = argparse.ArgumentParser(description='African American & Global African Diaspora genealogy CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('last-seen', help='Search Last Seen post-slavery newspaper ads (informationwanted.org Omeka API)')
    p1.add_argument('--query', required=True)
    p1.add_argument('--limit', type=int, default=10)
    p1.add_argument('--page', type=int, default=1)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('openarch-suriname', help='Search OpenArchieven.nl Suriname & Dutch Caribbean records')
    p2.add_argument('--name', default='')
    p2.add_argument('--place', default='Suriname')
    p2.add_argument('--archive-code', default='', dest='archive_code')
    p2.add_argument('--limit', type=int, default=15)
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('brick-wall-1870', help='Generate a step-by-step US pre-1870 brick-wall research plan')
    p3.add_argument('--surname', required=True)
    p3.add_argument('--given', default='')
    p3.add_argument('--state', required=True)
    p3.add_argument('--county', default='')
    p3.add_argument('--output', required=True)

    p4 = sub.add_parser('route-diaspora', help='Route global African diaspora genealogy research')
    p4.add_argument('--region', required=True, choices=list(DIASPORA_ROUTES.keys()))
    p4.add_argument('--island', default='', help='Optional island, state, or country hint')
    p4.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {
        'last-seen': cmd_last_seen,
        'openarch-suriname': cmd_openarch_suriname,
        'brick-wall-1870': cmd_brick_wall_1870,
        'route-diaspora': cmd_route,
    }
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
