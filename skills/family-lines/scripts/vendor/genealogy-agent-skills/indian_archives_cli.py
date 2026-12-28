#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Live stdlib-only CLI for Indian & South Asian genealogy research.

Subcommands:
  fibis           Live query of FIBIS (2M+ British India Office records)
  suriname        Live JSON query of Dutch National Archives Suriname Hindostani Contract Laborers (1873–1916)
  route-subgroup  Route any South Asian or diaspora family subgroup to verified archives & access warnings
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

LOCK_PATH = '/tmp/indian_archives_ratelimit.lock'
MIN_INTERVAL = 1.0
UA = 'Mozilla/5.0 (compatible; GenealogyAgentSkills/1.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'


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
    return re.sub(r'\s+', ' ', html_lib.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


# --- 1. Live FIBIS Quick Surname Search ---
def cmd_fibis(args):
    form = urllib.parse.urlencode({
        'FrontisKeyword2': args.surname,
        'FormsButton1': 'Go',
    }).encode('utf-8')
    url = 'https://search.fibis.org/bin/simplesearchsummarycat.php?mode=q'
    polite_wait()
    req = urllib.request.Request(url, data=form, headers={'User-Agent': UA})
    raw = urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'replace')

    datasets = []
    seen = set()
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', raw, re.S | re.I):
        link_m = re.search(r'href=["\']([^"\']*searchcategory=[^"\']+)["\']', tr, re.I)
        tds = [strip_tags(td) for td in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S | re.I)]
        tds = [t for t in tds if t]
        if len(tds) >= 2 and tds[-1].isdigit():
            title = tds[-2]
            count = int(tds[-1])
            key = (title, count)
            if key in seen or title.lower().startswith('search '):
                continue
            seen.add(key)
            href = html_lib.unescape(link_m.group(1)) if link_m else ''
            full_url = urllib.parse.urljoin('https://search.fibis.org/bin/', href) if href else ''
            datasets.append({'dataset': title, 'matches': count, 'url': full_url})

    datasets.sort(key=lambda x: (-x['matches'], x['dataset']))
    return {
        'source': 'FIBIS — Families in British India Society Database (2M+ names, free index)',
        'status': 'VERIFIED_LIVE_PORTAL',
        'surname': args.surname,
        'total_datasets_matched': len(datasets),
        'total_matches': sum(d['matches'] for d in datasets),
        'datasets': datasets[: args.limit],
        'note': 'Cross-check FIBIS hits against FamilySearch & Findmypast using IOR and LDS film numbers. Note: old indiafamily.bl.uk is unavailable after the British Library cyber attack.',
    }


# --- 2. Live Suriname Hindostani Contract Laborers (1873–1916) via OpenArchieven.nl ---
def cmd_suriname(args):
    params = {
        'name': args.name,
        'eventplace': 'Suriname',
        'number_show': str(args.limit),
    }
    url = 'https://api.openarch.nl/1.0/records/search.json?' + urllib.parse.urlencode(params)
    polite_wait()
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    data = json.loads(urllib.request.urlopen(req, timeout=25).read().decode('utf-8', 'replace'))
    resp = data.get('response') or {}
    docs = resp.get('docs') or []
    records = []
    for d in docs:
        records.append({
            'personname': d.get('personname', ''),
            'archive': d.get('archive', ''),
            'sourcetype': d.get('sourcetype', ''),
            'eventtype': d.get('eventtype', ''),
            'eventplace': d.get('eventplace', ''),
            'eventdate': d.get('eventdate') or {},
            'url': d.get('url', ''),
        })
    return {
        'source': 'Nationaal Archief (Netherlands) Suriname Hindostani Contract Laborers (1873–1916) via OpenArchieven.nl API',
        'status': 'VERIFIED_LIVE_API',
        'query': args.name,
        'total_found': resp.get('number_found', len(records)),
        'returned': len(records),
        'records': records,
        'guide_url': 'https://www.nationaalarchief.nl/onderzoeken/zoekhulpen/hindostaanse-contractarbeiders-in-suriname-1873-1916',
        'tip': 'Extract the Calcutta ship muster number + ship + arrival year from the Nationaal Archief detail card to bridge back to Indian archives. Remember: given names often became surnames in Suriname.',
    }


# --- 3. Subgroup Archive Router ---
SUBGROUPS = {
    'british-india-ecclesiastical': {
        'description': 'European, Anglo-Indian, and Christian families in British India (1698–1948)',
        'archives': [
            {'name': 'FIBIS Database (Live CLI: fibis)', 'url': 'https://search.fibis.org/bin/index.php', 'status': 'VERIFIED'},
            {'name': 'FamilySearch India Church Records', 'url': 'https://www.familysearch.org/en/search/collection/list?fcs=placeId:1927063', 'status': 'DOCUMENTED'},
            {'name': 'Findmypast British India Office (~2.5M records, images for earlier years)', 'url': 'https://www.findmypast.co.uk/search/historical-records?region=world&keywords=india', 'status': 'VERIFIED'},
            {'name': 'British Library Archives & Manuscripts (IOR/N) + UK TNA Discovery', 'url': 'https://searcharchives.bl.uk/', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'Old indiafamily.bl.uk is UNAVAILABLE following the October 2023 British Library cyber attack.',
            'IOR/N ecclesiastical returns relate almost entirely to European/Eurasian Christians (~70–80% survival, dropping sharply after 1930).',
            'Some volumes missing from Findmypast exist on FamilySearch — always check all three (FIBIS, FamilySearch, Findmypast).',
        ],
    },
    'indian-army-civil': {
        'description': 'British Indian Army officers, civil servants, railways, telegraph & pensioners',
        'archives': [
            {'name': 'FIBIS Military / Civil / Railway / Pension categories (Live CLI: fibis)', 'url': 'https://search.fibis.org/bin/index.php', 'status': 'VERIFIED'},
            {'name': 'British Library IOR/L/MIL/14 (30,767 Indian Army Officer Service Files, 1901–1947)', 'url': 'https://searcharchives.bl.uk/', 'status': 'DOCUMENTED'},
            {'name': 'Indian Army List / India Office List / Findmypast Cadet & Pension sets', 'url': 'https://wiki.fibis.org/w/Beginners_Guide', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'UK National Archives at Kew does NOT hold British Indian Army service files.',
            'Indian other ranks (sepoys/sowars) rarely have individual service files — look for muster, medal, casualty, and pension rolls.',
        ],
    },
    'hindu-panda-bahi': {
        'description': 'North Indian Hindu (& pre-1900 Sikh) lineages via pilgrimage priests (pandas)',
        'archives': [
            {'name': 'In-person Panda Bahis (Haridwar, Varanasi, Prayagraj, Gaya, Kurukshetra, Pehowa, Pushkar, Ujjain, Nashik, etc.)', 'url': 'https://en.wikipedia.org/wiki/Bahi_genealogy_registers', 'status': 'VERIFIED'},
            {'name': 'FamilySearch India, Hindu Pilgrimage Records, 1194–2015 (browse-only)', 'url': 'https://www.familysearch.org/en/search/collection/list?fcs=placeId:1927063', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'Requires ancestral village, historical district, community/jati/gotra, and oldest known male ancestor BEFORE searching.',
            'FamilySearch Hindu Pilgrimage Records is NOT a free name-searchable index of all Haridwar ledgers — browse-only, many images restricted to FamilySearch Centres, filming halted 1990.',
            'Most surviving ledgers begin in the 1700s (treat "1,000-year" claims as folklore until dated pages are seen). Weak on women.',
        ],
    },
    'revenue-shajra-nasab': {
        'description': 'Hindu, Muslim & Sikh landowning families via khatauni / jamabandi / 7-12 / shajra nasab',
        'archives': [
            {'name': 'State Bhulekh / Jamabandi / Mahabhulekh portals (current holders)', 'url': 'https://plotpehra.com/blog/khasra-khatauni-jamabandi-explained', 'status': 'DOCUMENTED'},
            {'name': 'Tehsil Record Room / Muhafiz Khana (historical jamabandis, mutations, shajra nasab / kursi nama)', 'url': 'https://en.wikipedia.org/wiki/Shajra', 'status': 'DOCUMENTED'},
            {'name': 'FamilySearch Punjab Moga Land Ownership Pedigrees (1887–1958 — Moga & part of Ferozepur only)', 'url': 'https://en.wikipedia.org/wiki/Gurcharan_Singh_Gill', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'Inheritance mutation registers name widows, daughters, and siblings missing from male-only shajra nasab tables.',
            'Covers landholders — urban families and landless laborers rarely appear; revenue records prove possession/descent as recorded by revenue officers, not legal title deeds.',
        ],
    },
    'indenture-fiji': {
        'description': 'Fiji Indian indentured diaspora (1879–1916 — 60,965 passes freely digitized)',
        'archives': [
            {'name': 'National Library of Australia — Fiji Indian Emigration Passes (1879–1916)', 'url': 'https://www.library.gov.au/research/family-history/family-history-research-guide/indian-emigration-passes-fiji-1879-1916', 'status': 'VERIFIED'},
            {'name': 'National Archives of Fiji (General Register, plantation, death & 1916–1947 repatriation rolls)', 'url': 'https://www.library.gov.au/research/family-history/family-history-research-guide/indian-emigration-passes-fiji-1879-1916', 'status': 'VERIFIED'},
        ],
        'warnings': [
            'ALWAYS start from the Fiji destination side to capture the Pass Number, then decode obsolete zilla/pargana names with old district gazetteers.',
            'Do NOT start in New Delhi — NAI holds policy files, not individual emigration passes.',
        ],
    },
    'indenture-suriname': {
        'description': 'Suriname Hindostani contract laborers (1873–1916 — 34,000+ freely searchable)',
        'archives': [
            {'name': 'Nationaal Archief Suriname Hindostani Index (Live CLI: suriname)', 'url': 'https://www.nationaalarchief.nl/onderzoeken/zoekhulpen/hindostaanse-contractarbeiders-in-suriname-1873-1916', 'status': 'VERIFIED'},
        ],
        'warnings': [
            'Original given names often became hereditary surnames in Suriname (and women sometimes took a father or husband name).',
            'Record the Calcutta ship muster number + ship + year to bridge back to Indian records.',
        ],
    },
    'indenture-mauritius-caribbean-natal': {
        'description': 'Mauritius (1834–1924), Trinidad (1845–1917), Guyana (1838+), Natal (1860–1911)',
        'archives': [
            {'name': 'Mauritius: Mahatma Gandhi Institute (Moka) — 450k+ immigrants & 200k+ photos (~1868–1890)', 'url': 'https://aapravasi.govmu.org/aapravasi/wp-content/uploads/2020/09/AGTF-Newsletter-2013.pdf', 'status': 'DOCUMENTED'},
            {'name': 'Trinidad (Port of Spain), Guyana (Georgetown), Natal (UKZN Gandhi-Luthuli Centre, Durban)', 'url': 'https://mishra.info/articles/tracing-an-indenture-ancestor', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'Unlike Fiji and Suriname, Mauritius, Trinidad, Guyana, and Natal have NO verified free online name catalogue — plan on archive correspondence or an in-person/local researcher.',
            'Pull the first colony-born civil birth/marriage certificate first to obtain the immigrant number or ship name.',
        ],
    },
    'partition-1947': {
        'description': '1947 Partition refugees across Punjab, Bengal, Sindh, Kashmir, Assam & Tripura',
        'archives': [
            {'name': 'State Rehabilitation Departments & District Record Rooms (India claim/allotment + Pakistan RL-2 Register)', 'url': 'https://shajjra.com/articles/patwari-plra-kursi-nama-aks-shajra-nasab-land-record-pakistan', 'status': 'DOCUMENTED'},
            {'name': 'Abhilekh Patal — National Archives of India Digital Repository', 'url': 'https://abhilekh-patal.in/Shared/Home/Faq', 'status': 'DOCUMENTED'},
            {'name': 'National Archives of Pakistan (Islamabad) Refugee Claims Correspondence', 'url': 'https://www.chughtailibrary.com/digital_library/repository_detail.php?id=104257', 'status': 'DOCUMENTED'},
        ],
        'warnings': [
            'No single online Partition database covers ordinary families across India, Pakistan, and Bangladesh.',
            'Landless tenants who filed no evacuee property claim may leave no rehabilitation file; pair with oral history (1947 Partition Archive — label strictly as testimony).',
        ],
    },
    'goa-pondicherry-colonial': {
        'description': 'Portuguese Goa/Daman/Diu & French Pondicherry/Chandernagore Catholic & civil lines',
        'archives': [
            {'name': 'FamilySearch Goa Archdiocese & French Overseas India (1676–1914) Collections', 'url': 'https://www.familysearch.org/en/search/collection/list?fcs=placeId:1927063', 'status': 'DOCUMENTED'},
        ],
        'warnings': ['Do NOT rely only on British India Office IOR/N returns — Portuguese and French settlements maintained separate parish & overseas civil archives.'],
    },
    'electoral-modern': {
        'description': 'Late-20th-century household reconstruction & modern civil records (1951–present)',
        'archives': [
            {'name': 'Election Commission of India Voter Rolls / State CEO e-Roll PDFs', 'url': 'https://www.eci.gov.in/', 'status': 'DOCUMENTED'},
            {'name': 'India 1969 Act Local Registrars / Pakistan Union Council + Nikah Nama + NADRA FRC / Bangladesh Civil Registry', 'url': 'https://familystoryfilm.com/guides/records-by-country/pakistani-genealogy-records/', 'status': 'DOCUMENTED'},
        ],
        'warnings': ['Electoral rolls list living voters — protect living privacy strictly and treat name matches as leads to verify.'],
    },
}


def cmd_route(args):
    sg = args.subgroup.lower()
    if sg not in SUBGROUPS:
        raise SystemExit(f'Unknown subgroup {sg}. Choose from: {", ".join(SUBGROUPS.keys())}')
    out = dict(SUBGROUPS[sg])
    out['subgroup'] = sg
    if args.region:
        out['region'] = args.region
    return out


def main():
    p = argparse.ArgumentParser(description='Indian & South Asian genealogy CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('fibis', help='Search FIBIS British India database by surname')
    p1.add_argument('--surname', required=True)
    p1.add_argument('--limit', type=int, default=30)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('suriname', help='Search Nationaal Archief Suriname Hindostani Contract Laborers (1873–1916)')
    p2.add_argument('--name', required=True)
    p2.add_argument('--limit', type=int, default=20)
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('route-subgroup', help='Route a South Asian subgroup to verified archives & access limits')
    p3.add_argument('--subgroup', required=True, choices=list(SUBGROUPS.keys()))
    p3.add_argument('--region', default='')
    p3.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'fibis': cmd_fibis, 'suriname': cmd_suriname, 'route-subgroup': cmd_route}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
