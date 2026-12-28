#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only forensic helper CLI for immigrant name-change investigations.

Subcommands:
  decode-manifest  Decode ship manifest margin marks + verify departure-list survival (Hamburg/Bremen/UK BT 27)
  timeline-audit   Compute informal name-change window vs. formal legal date from dated record events
  plan-search      Generate a targeted One-Step, USCIS Genealogy, SSA SS-5 & court-petition search plan
"""

import argparse
import json
import os


MANIFEST_MARKS = {
    'X': 'Detained at arrival — inspect "Record of Detained Aliens" pages at the end of the ship manifest for receiving relative, address, and clearer name spelling.',
    'D': 'Detained at arrival — check "Record of Detained Aliens" at the end of the manifest.',
    'SI': 'Held for Board of Special Inquiry — check "Record of Aliens Held for Special Inquiry" at the end of the manifest for hearing disposition and alternate spellings.',
    'BSI': 'Board of Special Inquiry — check Special Inquiry pages at the end of the manifest (and NARA exclusion case files if excluded).',
    'NOB': 'Not On Board — passenger did NOT sail on this voyage (explains phantom duplicate arrival records).',
    'NOT SHIPPED': 'Passenger did NOT sail on this voyage (ticket unused or transferred to later vessel).',
    'DID NOT SAIL': 'Passenger did NOT sail on this voyage.',
    'C/A': 'Certificate of Arrival verification annotation — usually written years later in a different hand/ink when the immigrant petitioned for US naturalization (post-1906 C-File pointer!).',
    '505': 'Form 505 / Certificate of Arrival naturalization lookup code (District-File-Form505-Date) — direct pointer to a USCIS C-File / naturalization petition.',
    'LPC': 'Likely to become a Public Charge — common detention/SI reason (often resolved once a US relative met the passenger).',
}


def check_departure_survival(port: str, year: int | None) -> dict:
    p = (port or '').strip().lower()
    if 'hamburg' in p:
        if year is not None and 1915 <= year <= 1919:
            status = 'GAP_WWI'
            note = 'Hamburg Passenger Lists (Ancestry col. 1068, 1850–1934) have a WWI gap for 1915–1919 despite the catalogue title.'
        elif year is not None and (year < 1850 or year > 1934):
            status = 'OUT_OF_RANGE'
            note = 'Hamburg Passenger Lists cover 1850–1934 (with 1915–1919 gap).'
        else:
            status = 'SURVIVES'
            note = 'Hamburg Passenger Lists (~5M records, 1850–1914 & 1920–1934) survive in the Hamburg State Archive (indexed on Ancestry; fallback handwritten indexes 1855–1934).'
        return {'port': 'Hamburg', 'year': year, 'survival': status, 'note': note}

    if 'bremen' in p or 'bremerhaven' in p:
        if year is not None and (year in (1907, 1908, 1913, 1914) or 1920 <= year <= 1939):
            status = 'SURVIVES_LIMITED_RUN'
            note = 'Bremen departure lists survive in complete runs ONLY for 1907–1908, 1913–1914, and 1920–1939 (2,953 lists salvaged via Bernburg salt mine & Moscow; NYPL database).'
        else:
            status = 'MOSTLY_DESTROYED'
            note = 'WARNING: Bremen lists >3 yrs old were routinely destroyed 1875–1908 for space and most post-1908 lists were lost in WWII. Complete runs survive ONLY for 1907–08, 1913–14, and 1920–39. Rely on arrival manifests & Bremen passport registers instead.'
        return {'port': 'Bremen', 'year': year, 'survival': status, 'note': note}

    if any(k in p for k in ('liverpool', 'southampton', 'glasgow', 'london', 'queenstown', 'cobh', 'uk', 'britain', 'england', 'ireland')):
        if year is not None and 1890 <= year <= 1960:
            status = 'SURVIVES_BT27'
            note = 'UK Outward Passenger Lists (TNA series BT 27, 1890–1960) mostly survive (Findmypast & Ancestry). NOTE: excludes transmigrants who joined the ship en route.'
        else:
            status = 'NOT_SURVIVED_OR_CLOSED'
            note = 'UK Outward Lists (BT 27) cover 1890–1960 ONLY; pre-1890 outward lists did not survive (UK National Archives).'
        return {'port': port, 'year': year, 'survival': status, 'note': note}

    return {
        'port': port or 'Unspecified',
        'year': year,
        'survival': 'CHECK_LOCAL_ARCHIVE',
        'note': 'Verify departure-port survival individually; always compare arrival manifest (remember Ellis Island/Foundation 65M DB covers Port of NY 1820–1957 ONLY — check Boston/Philadelphia/Baltimore/Galveston/New Orleans/Canadian border crossings separately).',
    }


def cmd_decode_manifest(args):
    marks = [m.strip().upper() for m in (args.marks or '').split(',') if m.strip()]
    decoded = []
    for m in marks:
        decoded.append({
            'mark': m,
            'meaning': MANIFEST_MARKS.get(m, 'Unrecognized shorthand — check port/year-specific notation guide (Gomoll / Danko) and inspect end-of-manifest detention/SI pages.'),
        })
    return {
        'departure_check': check_departure_survival(args.port, args.year),
        'decoded_marks': decoded,
        'ellis_island_reminder': 'Arrival manifests were compiled abroad at ticket purchase/departure ports. Inspectors checked against the manifest rather than inventing names; crossed-out names were amended legibly, never erased.',
    }


def cmd_timeline_audit(args):
    events = json.loads(args.events)
    if not isinstance(events, list) or not events:
        raise SystemExit('--events must be a non-empty JSON array of {year, source, name, signed?, formal?}')
    events = sorted(events, key=lambda e: int(e.get('year', 0)))
    forms = []
    transitions = []
    prev = None
    for ev in events:
        nm = str(ev.get('name', '')).strip()
        yr = int(ev.get('year', 0))
        forms.append({
            'year': yr,
            'name': nm,
            'source': ev.get('source', ''),
            'self_reported_signed': bool(ev.get('signed', False)),
            'formal_legal_record': bool(ev.get('formal', False)),
        })
        if prev and prev['name'].lower() != nm.lower():
            transitions.append({
                'from_name': prev['name'],
                'to_name': nm,
                'window': f"{prev['year']}–{yr}",
                'formal_dated_change': bool(ev.get('formal', False)),
                'evidence_note': (
                    f"Exact legal change documented in {yr} ({ev.get('source', '')})."
                    if ev.get('formal')
                    else f"Informal/clerk spelling shift bracketed between {prev['year']} ({prev.get('source', '')}) and {yr} ({ev.get('source', '')}); fill gaps with annual city directories and signed records."
                ),
            })
        prev = {'year': yr, 'name': nm, 'source': ev.get('source', '')}

    return {
        'total_dated_records': len(forms),
        'timeline': forms,
        'detected_shifts': transitions,
        'reporting_rule': 'Always report an informal change as a dated WINDOW (last old-name record to first new-name record) and distinguish it from a formal legal petition/naturalization date. Never collapse variants into one "correct" spelling.',
    }


def cmd_plan_search(args):
    yr = args.arrival_year
    nat_yr = args.naturalized_year
    steps = []

    steps.append({
        'step': 1,
        'stage': 'Census & City Directory Timeline',
        'action': 'Extract 1900–1950 federal census immigration year & citizenship codes (Al/Pa/Na; 1920 includes naturalization year) + annual city directories to bracket the informal change window.',
    })

    if nat_yr is None or nat_yr >= 1906:
        steps.append({
            'step': 2,
            'stage': 'Post-1906 US Naturalization & Certificate of Arrival (STRONGEST SOURCE)',
            'action': 'Request USCIS Genealogy Program index search (Form G-1041 -> G-1041A for C-Files 27 Sep 1906 – 31 Mar 1956) AND check parallel NARA federal / local county court petitions (Form 2204). Compare petition name vs. Certificate of Arrival manifest name.',
        })
    else:
        steps.append({
            'step': 2,
            'stage': 'Pre-1906 Naturalization Court File',
            'action': 'Pre-27 Sep 1906 naturalizations are NOT in USCIS C-Files — search the local federal, state, or county court where the immigrant lived (details are sparse; rely heavily on Steps 3–6).',
        })

    if args.female_before_1922:
        steps.append({
            'step': len(steps) + 1,
            'stage': 'Pre-1922 Cable Act Women\'s Citizenship Workaround',
            'action': 'Before 22 Sep 1922, married women derived citizenship via their husband and rarely have their own naturalization petition. Check the husband\'s C-File, her marriage license, 1940–44 AR-2 (if still alien), and SSA Form SS-5.',
        })

    steps.append({
        'step': len(steps) + 1,
        'stage': 'Self-Reported Signed Records (WWI/WWII Draft, SSA SS-5/NUMIDENT, 1940 AR-2)',
        'action': 'Pull WWI Draft Cards (1917–18, free on FamilySearch — inspect the handwritten signature!), 1942 WWII Draft Card (born 1877–97), SSA Form SS-5 ($23 FOIA, Nov 1936+ — gives birth name & parents) or NUMIDENT ($22), and 1940–44 AR-2 (lists other names used for non-citizens).',
    })

    onestep_form = 'Gold Form (NY 1892–1924)' if (yr and 1892 <= yr <= 1924 and 'new york' in (args.port or 'new york').lower()) else 'White Form (NY 1820–1957) or port-specific One-Step form (Boston/Phila/Baltimore/Galveston/New Orleans/SF)'
    steps.append({
        'step': len(steps) + 1,
        'stage': 'Stephen Morse One-Step + Full Manifest Image + Companion Search',
        'action': f'Use stevemorse.org ({onestep_form} — remember One-Step holds NO records itself; it queries Foundation/Ancestry/FamilySearch). Search phonetically (Daitch-Mokotoff/Beider-Morse), by traveling companions, and across all 3 independent transcriptions. Read BOTH manifest pages + Detained/SI pages at the end.',
    })

    steps.append({
        'step': len(steps) + 1,
        'stage': 'Departure List Cross-Check & Standalone Court Petitions',
        'action': 'Compare arrival manifest against surviving departure lists (Hamburg 1850–1934 w/ 1915–19 gap; Bremen ONLY 1907–08, 1913–14, 1920–39; UK BT 27 1890–1960). Also check county clerk court name-change petitions (e.g., NY Session Laws 1861–1912) and NARA RG 85 Entry 26 Bureau of Naturalization Correspondence (1906–1944).',
    })

    return {
        'parameters': {
            'arrival_year': yr,
            'port': args.port,
            'naturalized_year': nat_yr,
            'female_before_1922': args.female_before_1922,
        },
        'plan': steps,
    }


def main():
    p = argparse.ArgumentParser(description='Immigrant name-change forensics helper CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('decode-manifest', help='Decode manifest margin marks & check departure-list survival')
    p1.add_argument('--port', default='')
    p1.add_argument('--year', type=int, default=None)
    p1.add_argument('--marks', default='', help='Comma-separated manifest marks, e.g. X,SI,C/A')
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('timeline-audit', help='Audit a dated JSON name timeline for informal windows vs. formal dates')
    p2.add_argument('--events', required=True, help='JSON array of {year, source, name, signed?, formal?}')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('plan-search', help='Build a sequential name-change research plan')
    p3.add_argument('--arrival-year', type=int, default=None, dest='arrival_year')
    p3.add_argument('--port', default='New York')
    p3.add_argument('--naturalized-year', type=int, default=None, dest='naturalized_year')
    p3.add_argument('--female-before-1922', action='store_true', dest='female_before_1922')
    p3.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {'decode-manifest': cmd_decode_manifest, 'timeline-audit': cmd_timeline_audit, 'plan-search': cmd_plan_search}
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
