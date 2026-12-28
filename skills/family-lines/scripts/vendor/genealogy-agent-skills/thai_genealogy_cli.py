#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only helper CLI for Thai & Chinese-Thai genealogy research.

Subcommands:
  convert-date     Exact Buddhist Era (B.E.) / Rattanakosin Era (R.E.) <-> Western C.E. converter
                   (handles the pre-1941 April 1 Thai New Year shift!)
  analyze-surname  Analyze Thai surname / Chinese sae patterns & 1913/1962 legal rules
  plan-district    Generate an actionable Thai district-office, tabien baan & cremation-volume research plan
"""

import argparse
import json
import os
import re


def cmd_convert_date(args):
    era = args.era.upper()
    y = args.year
    m = args.month

    if era == 'CE':
        if y < 1941 and m is not None and 1 <= m <= 3:
            be = y + 542
            note = 'Pre-1941 Jan–Mar falls at the end of the prior Thai year (year began 1 April): B.E. = C.E. + 542.'
        elif y < 1941 and m is None:
            be = f'{y + 542} (if Jan–Mar) or {y + 543} (if Apr–Dec)'
            note = 'Month not supplied for pre-1941 date; Thai year began on 1 April before 1941.'
        else:
            be = y + 543
            note = 'Standard modern conversion: B.E. = C.E. + 543.'
        re_year = (y - 1781) if (1889 <= y <= 1912) else None
        return {
            'input': {'era': 'CE', 'year': y, 'month': m},
            'buddhist_era': be,
            'rattanakosin_era': re_year,
            'western_ce': y,
            'rule_note': note,
        }

    if era == 'RE':
        # Rattanakosin Era (used officially 1889–1912; R.E. 1 = 1782/B.E. 2325 -> B.E. = R.E. + 2324)
        be = y + 2324
        era_src = f'R.E. {y} -> B.E. {be} (R.E. + 2324)'
    elif era == 'BE':
        be = y
        era_src = f'B.E. {be}'
    else:
        raise SystemExit('Era must be BE, CE, or RE')

    # Convert B.E. to C.E. accounting for pre-1941 April 1 New Year
    # B.E. 2483 ran from 1 Apr 1940 to 31 Dec 1940 (9 months); from B.E. 2484 (1941) onward year starts 1 Jan.
    if be < 2483:
        if m is not None and 1 <= m <= 3:
            ce = be - 542
            note = f'{era_src}; pre-1941 Jan–Mar date -> C.E. = B.E. - 542 (avoiding the classic 1-year off error!).'
        elif m is None:
            ce = f'{be - 543} (if Apr–Dec) or {be - 542} (if Jan–Mar)'
            note = f'{era_src}; month unknown and pre-1941 (Thai year started 1 April), so exact Western year spans two C.E. years.'
        else:
            ce = be - 543
            note = f'{era_src}; Apr–Dec -> C.E. = B.E. - 543.'
    else:
        ce = be - 543
        note = f'{era_src}; 1940/1941 onward -> C.E. = B.E. - 543.'

    return {
        'input': {'era': era, 'year': y, 'month': m},
        'buddhist_era': be,
        'western_ce': ce,
        'rule_note': note,
    }


def cmd_analyze_surname(args):
    rom = (args.romanized or '').strip()
    thai = (args.thai or '').strip()
    signals = []

    if re.match(r'^sae[\-\s]?', rom, re.I) or thai.startswith('แซ่'):
        signals.append('Explicit Chinese-Thai clan prefix ("Sae-" / แซ่) detected -> strong indicator of Chinese clan name (sae). Ask elders/tombstones for the exact Chinese character & dialect group (Teochew/Hakka/Hainanese/Cantonese/Hokkien).')

    if thai:
        # Count base Thai consonants roughly (U+0E01..U+0E2E)
        consonants = [ch for ch in thai if '\u0e01' <= ch <= '\u0e2e']
        if len(consonants) > 10:
            signals.append(f'Contains {len(consonants)} Thai consonant letters (>10) — likely registered before the 1962 Person Name Act 10-letter cap or includes historical/compound elements.')
        else:
            signals.append(f'Contains {len(consonants)} Thai consonant letters (within the 1962 Person Name Act B.E. 2505 cap of 10 base letters).')
    else:
        signals.append('WARNING: Only Latin romanization provided. Thai district registers are indexed strictly in Thai script — obtain the exact Thai spelling from an ID card, tabien baan, or cremation book before contacting any amphoe/khet office!')

    if len(rom) >= 14:
        signals.append('Myth check: Long Thai surnames are a normal result of the legal uniqueness rule (stacking syllables), NOT proof of nobility or a royal grant.')

    return {
        'romanized': rom,
        'thai_script': thai,
        'earliest_possible_surname_date': '1913-07-01 (Surname Act under King Vajiravudh / Rama VI)',
        'governing_statute': 'Person Name Act B.E. 2505 (1962) — uniqueness rule (exact match on an unusual Thai surname is a strong kinship clue; watch pre-1941 duplicates & permitted sharing)',
        'signals': signals,
        'verification_steps': [
            'Break the Thai-script surname with a Thai reader for a tambon/amphoe place suffix, ancestor given name, or Chinese sae translation/phonetic match.',
            'Check name existence (not owner directory!) via BORA Thai checker (stat.bora.dopa.go.th/Wchecklname/#/CheckLname — DOCUMENTED).',
            'Pull Tor Ror 12 (registration history) and Bai Plian Cheu (name change certificate) via an eligible Thai relative at the registration district office.',
        ],
    }


def cmd_plan_district(args):
    steps = [
        {
            'step': 1,
            'method': 'Structured Oral History (in Thai)',
            'goal': 'Collect exact Thai-script registered name (NOT chue len nickname), parents names, event amphoe/khet & tambon, family wat, cremation volume copies, and Chinese sae character if applicable.',
        },
        {
            'step': 2,
            'method': 'Cremation Volume Hunt (nangsue anuson ngan sop)',
            'goal': 'Ask all family branches first, then check Wat Bowonniwet Vihara (11.9k–24k+ vols), Thammasat Pridi Banomyong Library (6.4k–7.6k+ digitized vols & Internet Archive), and National Library of Thailand. WARNING: FamilySearch/Maejo (Mar 2024) was a digitization announcement, NOT a verified published searchable collection.',
        },
        {
            'step': 3,
            'method': 'House Registration (tabien baan — Tor Ror 14 / 14-1 / 12)',
            'goal': 'Photograph every page of family-held blue books (including crossed-out move entries). Have a documented Thai relative request Tor Ror 14/1 and Tor Ror 12 (registration history across addresses & name changes) at the district office.',
        },
        {
            'step': 4,
            'method': f'District Civil Registration ({args.province or "target province"} amphoe{" + Bangkok khet" if args.bangkok_death else ""})',
            'goal': 'Request full register entries & certified copies of birth (Sutibat), marriage (Tabien Somros), death (Morana Bat), and name-change certificates (Bai Plian Cheu). Expect pre-WWII Bangkok and pre-1970 provincial birth gaps (US State Dept reciprocity schedule).',
        },
    ]
    if args.chinese_thai:
        steps.append({
            'step': 5,
            'method': 'Chinese-Thai Sae, Clan Association, Teochew Cemetery & Zupu Bridge',
            'goal': 'Recover exact Chinese sae character & ancestral village in China from ancestral tablet or Chinese cemetery tombstone (e.g. Teochew Cemetery / Wat Don, Bangkok, est. 1899), approach clan/dialect association via family introduction, and trace pre-1913 lines in the village zupu/jiapu.',
        })
    if args.official_or_titled:
        steps.append({
            'step': len(steps) + 1,
            'method': 'National Archives of Thailand + Royal Gazette (Ratchakitchanubeksa)',
            'goal': 'Search Royal Gazette Series B (titles/decorations) & Series C (companies) in Thai script, and request ministry/personnel files at National Archives (foreigners require NRCT permission; annual closure ~15–30 Dec).',
        })
    return {
        'province': args.province,
        'bangkok_death': args.bangkok_death,
        'chinese_thai': args.chinese_thai,
        'official_or_titled': args.official_or_titled,
        'hard_limits': [
            'No public online name-searchable Thai civil registration or census index exists (BORA/ThaID online is self-service for one\'s own records only).',
            'FamilySearch has NO Thailand civil registration collection.',
            'Always convert Buddhist Era dates carefully (pre-1941 Jan–Mar = B.E. - 542, not -543).',
        ],
        'plan': steps,
    }


def main():
    p = argparse.ArgumentParser(description='Thai & Chinese-Thai genealogy helper CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('convert-date', help='Convert B.E. / R.E. / C.E. years (with pre-1941 April-1 shift)')
    p1.add_argument('--era', required=True, choices=['BE', 'CE', 'RE', 'be', 'ce', 're'])
    p1.add_argument('--year', type=int, required=True)
    p1.add_argument('--month', type=int, default=None, help='Optional month 1–12')
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('analyze-surname', help='Analyze Thai surname / Chinese sae structure')
    p2.add_argument('--romanized', default='')
    p2.add_argument('--thai', default='')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('plan-district', help='Generate Thai district, tabien baan & cremation-volume research plan')
    p3.add_argument('--province', default='')
    p3.add_argument('--bangkok-death', action='store_true', dest='bangkok_death')
    p3.add_argument('--chinese-thai', action='store_true', dest='chinese_thai')
    p3.add_argument('--official-or-titled', action='store_true', dest='official_or_titled')
    p3.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'convert-date': cmd_convert_date, 'analyze-surname': cmd_analyze_surname, 'plan-district': cmd_plan_district}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
