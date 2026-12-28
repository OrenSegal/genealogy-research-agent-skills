#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for East & Southeast Asian genealogy and family reunification.

Subcommands:
  convert-jp-era   Convert between Japanese imperial eras (Meiji/Taisho/Showa/Heisei/Reiwa) and Western years
  paper-son-audit  Generate a Chinese Exclusion Act & 1956–65 Confession Program village-recovery checklist
  route-heritage   Route Chinese, Korean, Japanese, Vietnamese/Cambodian/Lao/Hmong, or Filipino research
"""

import argparse
import json
import os

JP_ERAS = {
    'meiji': {'name': 'Meiji (明治)', 'start_year': 1868, 'start_date': '1868-01-25', 'end_year': 1912, 'end_date': '1912-07-30'},
    'taisho': {'name': 'Taishō (大正)', 'start_year': 1912, 'start_date': '1912-07-30', 'end_year': 1926, 'end_date': '1926-12-25'},
    'showa': {'name': 'Shōwa (昭和)', 'start_year': 1926, 'start_date': '1926-12-25', 'end_year': 1989, 'end_date': '1989-01-07'},
    'heisei': {'name': 'Heisei (平成)', 'start_year': 1989, 'start_date': '1989-01-08', 'end_year': 2019, 'end_date': '2019-04-30'},
    'reiwa': {'name': 'Reiwa (令和)', 'start_year': 2019, 'start_date': '2019-05-01', 'end_year': 2099, 'end_date': 'present'},
}


def cmd_convert_jp_era(args):
    era_key = args.era.lower().replace('ō', 'o')
    if era_key == 'western':
        y = args.year
        matches = []
        for k, spec in JP_ERAS.items():
            if spec['start_year'] <= y <= spec['end_year']:
                ey = y - spec['start_year'] + 1
                label = f"{spec['name']} {ey}" + (' (Gannen / Year 1)' if ey == 1 else '')
                matches.append({'era': k, 'era_year': ey, 'label': label, 'span': f"{spec['start_date']} to {spec['end_date']}"})
        return {
            'input_western_year': y,
            'matching_japanese_eras': matches,
            'transition_warning': 'Transition years (1912, 1926, 1989, 2019) belong to TWO eras depending on the exact month and day!',
        }
    if era_key not in JP_ERAS:
        raise SystemExit(f'Unknown era {args.era}. Choose from: {", ".join(list(JP_ERAS.keys()) + ["western"])}')
    spec = JP_ERAS[era_key]
    wy = spec['start_year'] + args.year - 1
    out = {
        'input_era': spec['name'],
        'era_year': args.year,
        'western_year': wy,
        'era_span': f"{spec['start_date']} to {spec['end_date']}",
    }
    if wy > spec['end_year']:
        out['range_warning'] = f"{spec['name']} ended in {spec['end_year']} (Year {spec['end_year'] - spec['start_year'] + 1}); verify original transcription!"
    return out


def cmd_paper_son_audit(args):
    return {
        'paper_surname': args.paper_surname,
        'true_surname': args.true_surname or '(unknown — recover via NARA Exclusion or 1956–65 Confession file)',
        'port_of_entry': args.port or 'San Francisco (Angel Island) / Seattle / Boston / New York',
        'dialect_warning': (
            'Most pre-1965 US/Canadian Chinese immigrants came from Guangdong (Taishan/Toishan, Kaiping, Enping, Xinhui, '
            'Zhongshan) or Fujian — English spellings reflect Cantonese/Toishanese/Hokkien pronunciation, NOT Mandarin Pinyin!'
        ),
        'ordered_steps': [
            f'1. Search NARA Chinese Exclusion Act Case Files (RG 85) at the regional NARA branch for {args.port or "entry port"} under BOTH "{args.paper_surname}" and "{args.true_surname or "alias spellings"}" — pull full interrogation transcripts & coaching diagrams!',
            '2. Request the immigrant’s USCIS A-File / 1956–1965 Chinese Confession Program file (FOIA/Genealogy Program) to bridge the paper identity to the true family surname and ancestral village.',
            '3. Photograph overseas Chinese gravestones & check Chinese Benevolent Association (Six Companies / Huiguan) ledgers and family remittance letters (qiaopi) for the exact Chinese characters of the County (xian) and Village (cun).',
            '4. Once the exact village + clan characters are confirmed, search FamilySearch Chinese Genealogies (Jiapu/Zupu) and the Shanghai Library Genealogy Platform.',
        ],
    }


HERITAGE_ROUTES = {
    'chinese-and-paper-sons': {
        'title': 'Chinese & Overseas Chinese (Huaqiao / Exclusion / Paper Sons)',
        'key_anchors': 'Exact Chinese characters for Ancestral County (xian), Village (cun), Clan Surname & Generation Poem (zibei).',
        'archives': [
            {'name': 'NARA Chinese Exclusion Act Case Files (San Bruno, Seattle, Boston, NY, Riverside)', 'url': 'https://www.archives.gov/research/chinese-americans/guide', 'status': 'VERIFIED'},
            {'name': 'USCIS A-Files & 1956–1965 Chinese Confession Program (Paper Son Bridge)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
            {'name': 'FamilySearch Chinese Genealogies (Jiapu/Zupu) & Overseas Chinese Cemeteries/Huiguan', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
    },
    'korean-and-adoptees': {
        'title': 'Korean Lineages, War-Separated Families & Overseas Adoptees',
        'key_anchors': 'Exact Bon-gwan (clan seat) + Surname + Hangul/Hanja spelling. Watch for forged late-Joseon Jokbo noble links!',
        'archives': [
            {'name': 'National Center for the Rights of the Child (NCRC — Unified Adoption Records Hub since July 19, 2025!)', 'url': 'https://www.ncrc.or.kr/ncrc_en/main.do', 'status': 'VERIFIED'},
            {'name': 'KAdoption Disclosure Petition Portal (Mediated Birth-Family Search)', 'url': 'https://www.kadoption.or.kr/en/', 'status': 'VERIFIED'},
            {'name': 'Korean Red Cross & Ministry of Unification Separated Families Registry', 'url': 'https://unikorea.go.kr/', 'status': 'VERIFIED'},
            {'name': 'Hojeok/Jejeok Deungbon (Korean Municipal Offices) & FamilySearch Korean Jokbo', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
    },
    'japanese-and-nikkei': {
        'title': 'Japanese & Nikkei (US/Canada/Brazil/Peru) Lineages',
        'key_anchors': 'Exact Honseki (legal domicile prefecture/gun/mura) for Koseki/Joseki retrieval; Buddhist Kakocho before 1886.',
        'archives': [
            {'name': 'Densho Family History & Koseki Retrieval Guides (WWII Incarceration)', 'url': 'https://densho.org/collections/family-history/', 'status': 'VERIFIED'},
            {'name': 'NARA RG 210 War Relocation Authority (WRA Form 26 & Camp Evacuee Case Files)', 'url': 'https://www.archives.gov/research/japanese-americans', 'status': 'DOCUMENTED'},
            {'name': 'Municipal Koseki/Joseki Offices (Japan) & Family Buddhist Temple (Kakocho)', 'url': 'https://densho.org/koseki/', 'status': 'VERIFIED'},
        ],
    },
    'vietnamese-cambodian-lao-hmong': {
        'title': 'Vietnamese, Cambodian, Lao & Hmong War Refugees & Traditional Lineages',
        'key_anchors': 'Pull USCIS A-File / destination immigration file FIRST for UNHCR camp/boat numbers (Pulau Bidong, Galang, Phanat Nikhom, Ban Vinai, Khao-I-Dang, Bataan PRPC).',
        'archives': [
            {'name': 'USCIS FOIA/Genealogy A-Files (ODP, Amerasian & Refugee Resettlement Files)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
            {'name': 'UNHCR & ICRC Restoring Family Links (Camp & Boat-People Tracing)', 'url': 'https://familylinks.icrc.org/', 'status': 'DOCUMENTED'},
            {'name': 'French ANOM (Pre-1954 Indochina État Civil) & Documentation Center of Cambodia (DC-Cam)', 'url': 'http://anom.archivesnationales.culture.gouv.fr/', 'status': 'DOCUMENTED'},
            {'name': 'Vietnamese Gia Phả, Hmong 18 Xeem Clans & Elder Oral Lineage Preservation', 'url': 'community-archives', 'status': 'VERIFIED'},
        ],
    },
    'filipino': {
        'title': 'Filipino Lineages & 1849 Clavería Decree',
        'key_anchors': 'FIREWALL: Spanish surnames assigned Nov 21, 1849 (Catálogo Alfabético de Apellidos) do NOT imply Spanish ancestry, and pre-1850 ancestors carried completely different names!',
        'archives': [
            {'name': 'FamilySearch Philippines Catholic Parish Registers (1600s–1980s — often name 4 grandparents!)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Philippine Statistics Authority (PSA) & National Archives of the Philippines (Vecindarios/Padrones)', 'url': 'https://nationalarchives.gov.ph/', 'status': 'DOCUMENTED'},
        ],
    },
}


def cmd_route(args):
    out = dict(HERITAGE_ROUTES[args.group])
    out['group'] = args.group
    if args.subtopic:
        out['subtopic'] = args.subtopic
    return out


def main():
    p = argparse.ArgumentParser(description='East & Southeast Asian genealogy CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('convert-jp-era', help='Convert Japanese imperial era year <-> Western year')
    p1.add_argument('--era', required=True, help='meiji, taisho, showa, heisei, reiwa, or western')
    p1.add_argument('--year', type=int, required=True)
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('paper-son-audit', help='Build a Chinese Exclusion / Paper Son village-recovery plan')
    p2.add_argument('--paper-surname', required=True, dest='paper_surname')
    p2.add_argument('--true-surname', default='', dest='true_surname')
    p2.add_argument('--port', default='')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('route-heritage', help='Route East & Southeast Asian heritage research')
    p3.add_argument('--group', required=True, choices=list(HERITAGE_ROUTES.keys()))
    p3.add_argument('--subtopic', default='')
    p3.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'convert-jp-era': cmd_convert_jp_era, 'paper-son-audit': cmd_paper_son_audit, 'route-heritage': cmd_route}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
