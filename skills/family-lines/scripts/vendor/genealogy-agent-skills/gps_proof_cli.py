#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Genealogical Proof Standard (GPS) evidence analysis,
Evidence Explained layered citation formatting & auditing, GEDCOM 5.5.1/7.0
forensic sanity & privacy inspection, and GPS research log / proof scaffolding.

Subcommands:
  classify-evidence  Evaluate Source x Information x Evidence (3x3 BCG map) & A/B/C/D ceiling
  format-citation    Generate Evidence Explained layered citations + provenance layer audit
  gedcom-inspect     Parse GEDCOM 5.5.1/7.0 and run biological, graph, privacy & citation audits
  research-log       Generate GPS Research Log entries & 5-element Proof Argument scaffolds
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import deque
from typing import Any


# =============================================================================
# Constants & Taxonomies
# =============================================================================
PROOF_TIERS = {
    'A': 'A · Direct account',
    'B': 'B · Probable',
    'C': 'C · Possible',
    'D': 'D · Unresolved',
}

SOURCE_META = {
    'original': {
        'label': 'Original',
        'definition': (
            'Material in its first recorded form (or an unaltered digital/microfilm image '
            'of that first recorded form) created at or near the event by the original clerk, '
            'informant, or agency.'
        ),
        'examples': 'Original register entry, unabstracted civil certificate image, probate packet, original deed book.',
        'risk': 'Low transcription risk, though clerical slips, misheard names, or informant bias can still occur.',
    },
    'derivative': {
        'label': 'Derivative',
        'definition': (
            'Material produced by copying, abstracting, indexing, transcribing, translating, '
            'or compiling information from an original or prior derivative record.'
        ),
        'examples': 'Online database index without image, published parish transcript, typed county abstract, OCR extract.',
        'risk': 'Elevated error risk from misread handwriting, skipped lines, column-shifted OCR, or omitted marginalia.',
    },
    'authored': {
        'label': 'Authored',
        'definition': (
            'A synthesized narrative or analytical work in which an author interprets, '
            'combines, or draws conclusions from multiple underlying sources.'
        ),
        'examples': 'Compiled family history, county mugbook biography, online user tree, published genealogical article.',
        'risk': 'Depends entirely on the author’s research quality and citations; uncited assertions are clues only.',
    },
}

INFO_META = {
    'primary': {
        'label': 'Primary',
        'definition': (
            'Information supplied by an informant who had direct, firsthand, eyewitness '
            'or participant knowledge of the specific fact at the time it occurred.'
        ),
        'examples': 'Attending physician/parent on a birth record; bride/groom on their own marriage license; testator naming living children.',
        'risk': 'Generally high reliability for the witnessed fact, though self-interest (e.g., age on draft/marriage records) can introduce bias.',
    },
    'secondary': {
        'label': 'Secondary',
        'definition': (
            'Information supplied by someone who did NOT witness the event firsthand '
            'and learned of it later by hearsay, family tradition, or estimation.'
        ),
        'examples': 'Adult child reporting deceased parent’s birthplace/parents on a death certificate; census age reported by a neighbor; obituary.',
        'risk': 'Prone to memory drift, swapped generations, and guessed birthplaces; must be corroborated by primary records.',
    },
    'indeterminate': {
        'label': 'Indeterminate',
        'definition': (
            'Information whose informant cannot be identified, making it impossible to '
            'verify whether the supplier had firsthand knowledge.'
        ),
        'examples': 'Unattributed census household entry, undated gravestones, unsourced compiled entries, clerk-only register without informant name.',
        'risk': 'Cannot be weighed as primary without external proof of who supplied the data.',
    },
}

EVIDENCE_META = {
    'direct': {
        'label': 'Direct',
        'definition': (
            'Evidence that explicitly states an answer to the specific research question '
            'on its face without requiring inference from other facts.'
        ),
        'examples': 'Birth certificate naming both parents when the question is "Who were X’s parents?"',
        'risk': 'Direct does NOT automatically mean accurate or primary — an authored tree or secondary death cert can still be wrong!',
    },
    'indirect': {
        'label': 'Indirect',
        'definition': (
            'Evidence that does not state the answer directly, but when combined and '
            'correlated with other evidence supports a logical inference.'
        ),
        'examples': 'Same-household census entry (pre-1850/1880), adjacent land patent, shared probate bondsman, matching burial plot.',
        'risk': 'Requires rigorous correlation across independent records and exclusion of alternative hypotheses (e.g., homonyms).',
    },
    'negative': {
        'label': 'Negative',
        'definition': (
            'An inference drawn from the verified absence of an expected record after '
            'reasonably exhaustive research in surviving, indexed/browsed sources.'
        ),
        'examples': 'Missing adult male from surviving consecutive tax/muster rolls confirming prior death or departure.',
        'risk': 'Valid ONLY when record survival is confirmed and positive controls prove the search method works; otherwise merely Absence of Evidence.',
    },
}

KNOWN_PROVIDERS = {
    'familysearch': 'FamilySearch',
    'ancestry': 'Ancestry',
    'findmypast': 'Findmypast',
    'myheritage': 'MyHeritage',
    'newspapers.com': 'Newspapers.com',
    'fold3': 'Fold3',
    'findagrave': 'Find a Grave',
    'find a grave': 'Find a Grave',
    'billiongraves': 'BillionGraves',
    'genealogybank': 'GenealogyBank',
    'americanancestors': 'American Ancestors',
    'jewishgen': 'JewishGen',
    'openarchieven': 'OpenArchieven',
    'matricula': 'Matricula Online',
    'archive.org': 'Internet Archive',
    'internet archive': 'Internet Archive',
    'banq': 'Bibliothèque et Archives nationales du Québec (BAnQ)',
    'genealogiequebec': 'GénéalogieQuébec (Institut généalogique Drouin)',
    'prdh': 'PRDH-IGD (Université de Montréal)',
    'bms2000': 'BMS2000 (Sociétés de généalogie du Québec)',
    'fichierorigine': 'Fichier Origine (FQSG)',
    'chronicling america': 'Library of Congress Chronicling America',
    'loc.gov': 'Library of Congress',
    'reclaim the records': 'Reclaim The Records (Internet Archive)',
    'georgiaarchives': 'Georgia Archives Virtual Vault',
    'sos.mo.gov': 'Missouri State Archives (Missouri Digital Heritage)',
}

USER_TREE_PATTERNS = [
    re.compile(r'ancestry\.[a-z.]+/family-tree', re.I),
    re.compile(r'ancestry\.[a-z.]+/trees', re.I),
    re.compile(r'geni\.com', re.I),
    re.compile(r'myheritage\.[a-z.]+/site-family-tree', re.I),
    re.compile(r'myheritage\s+smart\s+match', re.I),
    re.compile(r'familysearch\.org/tree', re.I),
    re.compile(r'wikitree\.com', re.I),
    re.compile(r'\bwikitree\b', re.I),
    re.compile(r'nosorigines\.qc\.ca', re.I),
    re.compile(r'\bnos\s*origines\b', re.I),
    re.compile(r'geneanet\.org', re.I),
    re.compile(r'\bgeneanet\s+(?:family\s+)?tree\b', re.I),
    re.compile(r'\brootsweb\s+worldconnect\b', re.I),
    re.compile(r'\bancestry family trees?\b', re.I),
    re.compile(r'\bpublic member trees?\b', re.I),
    re.compile(r'\bgeni world family tree\b', re.I),
    re.compile(r'\bmyheritage family trees?\b', re.I),
    re.compile(r'\bfamilysearch family tree\b', re.I),
    re.compile(r'\bfilae\s+(?:family\s+)?tree\b', re.I),
]

PII_PATTERNS = [
    (re.compile(r'\b\d{3}-\d{2}-\d{4}\b'), 'POSSIBLE_SSN'),
    (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'), 'EMAIL_ADDRESS'),
    (re.compile(r'(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)'), 'PHONE_NUMBER'),
    (
        re.compile(
            r'\b\d{1,5}\s+(?:[NSEW]\.?\s+)?[A-Za-z0-9.\'-]+(?:\s+[A-Za-z0-9.\'-]+){0,2}\s+'
            r'(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Ln|Lane|Dr|Drive|Ct|Court|Way|Pl|Place|Pkwy|Parkway)\b\.?',
            re.I,
        ),
        'STREET_ADDRESS',
    ),
]

MONTH_MAP = {
    'JAN': 1, 'JANUARY': 1,
    'FEB': 2, 'FEBRUARY': 2,
    'MAR': 3, 'MARCH': 3,
    'APR': 4, 'APRIL': 4,
    'MAY': 5,
    'JUN': 6, 'JUNE': 6,
    'JUL': 7, 'JULY': 7,
    'AUG': 8, 'AUGUST': 8,
    'SEP': 9, 'SEPT': 9, 'SEPTEMBER': 9,
    'OCT': 10, 'OCTOBER': 10,
    'NOV': 11, 'NOVEMBER': 11,
    'DEC': 12, 'DECEMBER': 12,
}


# =============================================================================
# Output Helper
# =============================================================================
def emit_output(data: dict[str, Any], output_path: str = '') -> None:
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if output_path.lower().endswith('.md') and isinstance(data.get('rendered_markdown'), str):
            with open(output_path, 'w', encoding='utf-8') as fh:
                fh.write(data['rendered_markdown'])
            print(f'Success! Markdown written to: {output_path}')
        else:
            with open(output_path, 'w', encoding='utf-8') as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
            print(f'Success! Data written to: {output_path}')
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


# =============================================================================
# 1. Subcommand: classify-evidence (BCG / Mills 3x3 Matrix)
# =============================================================================
def cmd_classify_evidence(args: argparse.Namespace) -> dict[str, Any]:
    if args.corroborating_count < 0:
        raise ValueError('--corroborating-count must be >= 0')
    if args.conflicts < 0:
        raise ValueError('--conflicts must be >= 0')

    src = args.source
    info = args.info
    ev = args.evidence
    corr = args.corroborating_count
    conflicts = args.conflicts

    blocking_factors: list[str] = []
    if conflicts > 0:
        blocking_factors.append(
            f'{conflicts} unresolved conflict(s) detected: GPS Element 4 strictly prohibits assigning a resolved proof tier until conflicts are analyzed and resolved.'
        )
    if src in ('derivative', 'authored'):
        blocking_factors.append(
            f'Source is {SOURCE_META[src]["label"]}: Tier A (Direct account) is blocked unless the underlying Original record is directly examined.'
        )
    if info != 'primary':
        blocking_factors.append(
            f'Information is {INFO_META[info]["label"]}: informant lacked verified firsthand knowledge of this specific fact, blocking Tier A.'
        )
    if ev == 'negative':
        blocking_factors.append(
            'Evidence is Negative: absence of a record cannot standalone establish Tier A without positive-control verification and multi-record correlation.'
        )
    if ev == 'indirect':
        blocking_factors.append(
            'Evidence is Indirect: requires correlation of multiple independent records in a formal Proof Argument (cannot stand as a single Tier A direct account).'
        )
    if corr == 0:
        blocking_factors.append(
            'Zero independent corroborating items logged: GPS Element 1 & 3 require corroboration across independent sources before assigning Tier A.'
        )

    # Compute Proof-Tier Ceiling
    if conflicts > 0:
        ceiling = PROOF_TIERS['D']
        ceiling_code = 'D'
        can_reach_a = False
    elif src == 'authored':
        can_reach_a = False
        if info == 'primary' and ev == 'direct' and corr >= 1:
            ceiling = PROOF_TIERS['B']
            ceiling_code = 'B'
        else:
            ceiling = PROOF_TIERS['C']
            ceiling_code = 'C'
    elif src == 'derivative':
        can_reach_a = False
        if info == 'primary' and ev in ('direct', 'indirect') and corr >= 1:
            ceiling = PROOF_TIERS['B']
            ceiling_code = 'B'
        else:
            ceiling = PROOF_TIERS['C']
            ceiling_code = 'C'
    else:  # original
        if info == 'primary' and ev == 'direct':
            if corr >= 1:
                ceiling = PROOF_TIERS['A']
                ceiling_code = 'A'
                can_reach_a = True
            else:
                ceiling = PROOF_TIERS['B']
                ceiling_code = 'B'
                can_reach_a = False
        elif info == 'primary' and ev == 'indirect':
            can_reach_a = False
            ceiling = PROOF_TIERS['B'] if corr >= 1 else PROOF_TIERS['C']
            ceiling_code = 'B' if corr >= 1 else 'C'
        elif info == 'secondary':
            can_reach_a = False
            if ev == 'direct' and corr >= 1:
                ceiling = PROOF_TIERS['B']
                ceiling_code = 'B'
            else:
                ceiling = PROOF_TIERS['C']
                ceiling_code = 'C'
        elif info == 'indeterminate':
            can_reach_a = False
            ceiling = PROOF_TIERS['C']
            ceiling_code = 'C'
        else:
            can_reach_a = False
            ceiling = PROOF_TIERS['C']
            ceiling_code = 'C'

        if ev == 'negative':
            can_reach_a = False
            if corr >= 1 and info == 'primary':
                ceiling = PROOF_TIERS['B']
                ceiling_code = 'B'
            else:
                ceiling = PROOF_TIERS['C']
                ceiling_code = 'C'

    # Tailored Next Steps
    next_steps: list[str] = []
    if src == 'derivative':
        next_steps.append(
            'Locate and inspect the Original record image or physical register (check DGS/film number, volume/page, or courthouse/archives box) to eliminate transcription/OCR errors.'
        )
    elif src == 'authored':
        next_steps.append(
            'Deconstruct the authored work’s bibliography and footnotes; retrieve every underlying original record independently and discard uncited claims.'
        )

    if info == 'secondary':
        next_steps.append(
            'Seek a contemporary Original + Primary record whose informant witnessed the event firsthand (e.g., birth/baptism register, marriage license application, or contemporary census for parent-child facts rather than a later death certificate).'
        )
    elif info == 'indeterminate':
        next_steps.append(
            'Identify the informant or record-creation process (e.g., check cover pages, instructions to enumerators, or sexton/clerk ledgers) or corroborate with a known primary informant.'
        )

    if ev == 'indirect':
        next_steps.append(
            'Build an Evidence Correlation Matrix combining at least 2–3 independent Original/Primary indirect items (FAN club, probate, land, tax, census) and draft a formal Proof Argument.'
        )
    elif ev == 'negative':
        next_steps.append(
            'Execute Positive-Control Zero Verification: test the exact search/browse method on a known resident in the same collection/jurisdiction to prove absence is true Negative Evidence rather than an Unverified Zero.'
        )

    if corr == 0:
        next_steps.append(
            'Obtain at least 1–2 independent corroborating records created by different informants for different administrative purposes (e.g., civil vital + church register + probate/census).'
        )
    if conflicts > 0:
        next_steps.append(
            'Inventory every conflict in writing, weigh informant proximity and record creation purpose, test for homonyms or calendar/clerical errors, and document explicit Conflict Resolution (GPS Element 4).'
        )
    if not next_steps:
        next_steps.append(
            'Record meets Tier A criteria: write a complete Evidence Explained layered citation and concise Proof Statement or Proof Summary.'
        )

    combo_label = f'{SOURCE_META[src]["label"]} Source + {INFO_META[info]["label"]} Information + {EVIDENCE_META[ev]["label"]} Evidence'
    return {
        'classification': combo_label,
        'context': args.context,
        'inputs': {
            'source': src,
            'information': info,
            'evidence': ev,
            'corroborating_count': corr,
            'unresolved_conflicts': conflicts,
        },
        'axes': {
            'source': SOURCE_META[src],
            'information': INFO_META[info],
            'evidence': EVIDENCE_META[ev],
        },
        'axis_independence_explanation': (
            'Each axis of the BCG / Elizabeth Shown Mills 3x3 Evidence Analysis Process Map evaluates an '
            'orthogonal property: (1) SOURCE measures physical/form provenance (Original vs. Derivative vs. Authored) '
            'of the artifact itself; (2) INFORMATION measures the informant’s firsthand vs. secondhand knowledge for a '
            'SPECIFIC fact within that artifact (meaning a single Original death certificate yields Primary information '
            'for date/place of death from the attending physician/family present, yet Secondary information for the '
            'deceased’s parents’ names and birthplaces reported decades later by an adult child); and (3) EVIDENCE '
            'measures how that fact answers a specific research question (Direct vs. Indirect vs. Negative). Because '
            'these three axes vary independently, an Original source can still deliver Secondary or Wrong information, '
            'and Direct evidence is not automatically Primary or True.'
        ),
        'proof_tier_ceiling': ceiling,
        'proof_tier_code': ceiling_code,
        'can_reach_tier_A': can_reach_a,
        'blocking_factors': blocking_factors,
        'gps_next_steps': next_steps,
    }


# =============================================================================
# 2. Subcommand: format-citation (Evidence Explained Layered Citations)
# =============================================================================
def _clean_parts(parts: list[str], sep: str = ', ') -> str:
    return sep.join(p.strip() for p in parts if p and p.strip())


def _default_accessed(accessed: str) -> tuple[str, bool]:
    if accessed and accessed.strip():
        return accessed.strip(), True
    now = dt.datetime.now(dt.timezone.utc)
    return f'{now.day} {now.strftime("%B %Y")}', False


def _detect_provider(provider: str, url: str) -> str:
    if provider and provider.strip():
        return provider.strip()
    u = (url or '').lower()
    for key, label in KNOWN_PROVIDERS.items():
        if key in u:
            return label
    return ''


def cmd_format_citation(args: argparse.Namespace) -> dict[str, Any]:
    rec_type = args.type
    jurisdiction = (args.jurisdiction or '').strip()
    collection = (args.collection or '').strip()
    person = (args.person or '').strip()
    event_date = (args.event_date or '').strip()
    item_ref = (args.item_ref or '').strip()
    repository = (args.repository or '').strip()
    url = (args.url or '').strip()
    provider = _detect_provider(args.provider or '', url)
    accessed_str, accessed_explicit = _default_accessed(args.accessed or '')
    author = (args.author or '').strip()
    title = (args.title or '').strip()
    publication = (args.publication or '').strip()
    layer_kind = args.source_layer_kind

    if layer_kind == 'auto':
        if provider or url:
            if rec_type == 'online-db':
                layer_kind = 'index'
            else:
                layer_kind = 'image'
        else:
            layer_kind = 'original-physical'

    # Layer 1: Original Record Layer
    l1_parts: list[str] = []
    if rec_type == 'census':
        l1_parts = [collection or 'Census population schedule', jurisdiction, item_ref, person]
        if event_date:
            l1_parts.append(f'enumerated {event_date}')
    elif rec_type == 'vital-cert':
        person_date = f'{person} ({event_date})'.strip() if (person and event_date) else (f'({event_date})' if event_date else person)
        l1_parts = [jurisdiction, collection or 'Vital Records', item_ref, person_date]
    elif rec_type == 'parish':
        l1_parts = [jurisdiction, collection or 'Parish Register', item_ref, person]
        if event_date:
            l1_parts.append(event_date)
    elif rec_type == 'probate':
        l1_parts = [jurisdiction, collection or 'Probate Records', item_ref, person]
        if event_date:
            l1_parts.append(event_date)
    elif rec_type == 'newspaper':
        paper = f'*{title}*' if title else (f'*{collection}*' if collection else '*[Newspaper Title]*')
        loc = f'({jurisdiction})' if jurisdiction else ''
        art = f'"{person} notice/obituary,"' if person else ''
        l1_parts = [p for p in [art, f'{paper} {loc}'.strip(), event_date, item_ref] if p]
    elif rec_type == 'manifest':
        l1_parts = [jurisdiction, collection or 'Passenger Arrival Manifests', item_ref, person]
        if event_date:
            l1_parts.append(f'arrived {event_date}')
    elif rec_type == 'military':
        l1_parts = [jurisdiction, collection or 'Military Service & Pension Records', item_ref, person]
        if event_date:
            l1_parts.append(event_date)
    elif rec_type == 'grave':
        cem = title or collection or '[Cemetery Name]'
        l1_parts = [cem, jurisdiction, item_ref, f'{person} memorial/marker' if person else '']
        if event_date:
            l1_parts.append(event_date)
    elif rec_type == 'book':
        bk_title = f'*{title or collection or "[Book Title]"}*'
        pub_block = f'({publication})' if publication else ''
        l1_parts = [p for p in [author, f'{bk_title} {pub_block}'.strip(), item_ref, person] if p]
    else:  # online-db
        db_name = f'"{collection or title or "[Database Title]"}"'
        entry = f'entry for {person}' if person else ''
        if event_date and entry:
            entry += f' ({event_date})'
        elif event_date:
            entry = event_date
        l1_parts = [db_name, jurisdiction, entry, item_ref]

    layer1_str = _clean_parts(l1_parts)

    # Layer 2 & 3: Derivative/Image + Provider + Repository provenance
    online_layer = ''
    if provider or url:
        prov_label = f'*{provider}*' if provider else '*[Online Provider]*'
        if layer_kind == 'image':
            kind_prefix = 'digital image, '
        elif layer_kind == 'index':
            kind_prefix = 'database/index, '
        else:
            kind_prefix = ''
        if url:
            online_layer = f'{kind_prefix}{prov_label} ({url} : accessed {accessed_str})'
        else:
            online_layer = f'{kind_prefix}{prov_label} (accessed {accessed_str})'

    repo_layer = ''
    if repository:
        if online_layer:
            repo_layer = f'citing {repository}'
        else:
            repo_layer = repository

    if rec_type == 'online-db' and online_layer:
        note_sections = [layer1_str, online_layer, repo_layer]
    else:
        note_sections = [layer1_str, online_layer, repo_layer] if (online_layer and repo_layer) else [layer1_str, repo_layer or online_layer]

    first_ref_note = _clean_parts(note_sections, '; ') + '.'

    # Subsequent Short Note
    short_parts: list[str] = []
    if rec_type == 'book':
        short_title = title or collection or '[Short Title]'
        short_parts = [author.split(',')[0] if author else '', f'*{short_title}*', item_ref or person]
    elif rec_type == 'newspaper':
        short_parts = [f'*{title or collection or "[Newspaper]"}*', event_date, item_ref, person]
    else:
        short_parts = [
            collection or rec_type.replace('-', ' ').title(),
            jurisdiction,
            item_ref,
            person,
            f'({event_date})' if event_date and not item_ref else '',
        ]
    subsequent_short_note = _clean_parts(short_parts) + '.'

    # Source List Entry (alphabetized by Jurisdiction or Author/Title)
    if rec_type == 'book':
        sl_parts = [author or '[Author Unknown]', f'*{title or collection or "[Book Title]"}*', publication, repository or (f'*{provider}* ({url})' if provider or url else '')]
    elif rec_type == 'newspaper':
        sl_parts = [f'*{title or collection or "[Newspaper]"}*', jurisdiction, repository or (f'*{provider}* ({url})' if provider or url else '')]
    elif rec_type == 'online-db':
        sl_parts = [f'*{provider or "[Provider]"}*', f'"{collection or title or "[Database]"}"', url, repository]
    else:
        sl_parts = [
            jurisdiction or '[Jurisdiction Unknown]',
            collection or rec_type.replace('-', ' ').title(),
            repository or '[Original Repository Not Specified]',
            f'Digital images/index via *{provider}* ({url})' if (provider or url) else '',
        ]
    source_list_entry = _clean_parts(sl_parts, '. ') + '.'

    # Citation Layer Audit
    audit_flags: list[dict[str, str]] = []
    missing_elements: list[str] = []
    remediation_steps: list[str] = []

    combined_prov = f'{provider} {url} {collection}'.lower()
    is_user_tree = any(pat.search(combined_prov) for pat in USER_TREE_PATTERNS)
    if is_user_tree:
        audit_flags.append({
            'code': 'USER_TREE_CLUE_ONLY',
            'severity': 'ERROR',
            'detail': 'Citation points to a collaborative/user-submitted family tree. Under GPS, user trees are CLUES ONLY and cannot serve as documentary proof.',
        })
        remediation_steps.append('Extract the underlying original records cited (or implied) by the user tree and cite those original records directly.')

    has_online = bool(provider or url)
    archival_types = {'census', 'vital-cert', 'parish', 'probate', 'manifest', 'military', 'online-db'}
    if has_online and rec_type in archival_types and not repository:
        audit_flags.append({
            'code': 'MISSING_ORIGINAL_REPOSITORY',
            'severity': 'WARNING',
            'detail': (
                f'Online provider ({provider or url}) cited WITHOUT naming the original holding repository '
                '(e.g., NARA microfilm pub, state archives, county courthouse, or diocesan archive).'
            ),
        })
        missing_elements.append('original_repository')
        remediation_steps.append('Add --repository with the original custodian and microfilm/DGS/series identifier so the Source Layer is complete.')

    if not item_ref and rec_type not in ('book',):
        audit_flags.append({
            'code': 'MISSING_ITEM_REFERENCE',
            'severity': 'WARNING',
            'detail': 'Missing specific item locator (--item-ref: ED/sheet, certificate no., volume/page, folio, or file no.). Without an exact locator, another researcher cannot verify the entry.',
        })
        missing_elements.append('item_ref')
        remediation_steps.append('Supply --item-ref (page, sheet, ED, certificate number, or docket/packet ID).')

    if not jurisdiction and rec_type in ('census', 'vital-cert', 'parish', 'probate', 'manifest', 'grave'):
        audit_flags.append({
            'code': 'MISSING_JURISDICTION',
            'severity': 'WARNING',
            'detail': 'Missing --jurisdiction (county/state/country or parish) needed for geographical disambiguation.',
        })
        missing_elements.append('jurisdiction')

    if not collection and rec_type in ('census', 'vital-cert', 'parish', 'probate', 'manifest', 'military', 'online-db'):
        audit_flags.append({
            'code': 'MISSING_COLLECTION',
            'severity': 'WARNING',
            'detail': 'Missing --collection (exact record series or database title).',
        })
        missing_elements.append('collection')

    if layer_kind == 'index' or (rec_type == 'grave' and 'find a grave' in combined_prov and not item_ref):
        audit_flags.append({
            'code': 'DERIVATIVE_INDEX_ONLY',
            'severity': 'WARNING',
            'detail': 'Citation reflects a derivative index/database transcription rather than a direct reading of the original record image.',
        })
        remediation_steps.append('View and cite the original digital image (or order the original record) before treating facts as Tier A.')

    if url and not url.lower().startswith(('http://', 'https://')):
        audit_flags.append({
            'code': 'NON_HTTP_URL',
            'severity': 'WARNING',
            'detail': 'URL should use http:// or https://.',
        })

    if has_online and not accessed_explicit:
        audit_flags.append({
            'code': 'ACCESSED_DATE_AUTO_FILLED',
            'severity': 'INFO',
            'detail': f'--accessed was omitted; defaulted to today’s UTC date ({accessed_str}).',
        })

    # Score completeness (0-100)
    score = 100
    for f in audit_flags:
        if f['severity'] == 'ERROR':
            score -= 45
        elif f['severity'] == 'WARNING':
            score -= 20
        elif f['severity'] == 'INFO':
            score -= 2
    score = max(0, score)

    if any(f['severity'] == 'ERROR' for f in audit_flags) or (
        has_online and not repository and not item_ref and rec_type in archival_types
    ):
        audit_status = 'FAIL_INCOMPLETE_PROVENANCE_OR_USER_TREE'
    elif any(f['severity'] == 'WARNING' for f in audit_flags):
        audit_status = 'WARN_MISSING_LAYER_ELEMENTS'
    else:
        audit_status = 'PASS_LAYERED'

    return {
        'record_type': rec_type,
        'detected_layer_kind': layer_kind,
        'first_reference_note': first_ref_note,
        'subsequent_short_note': subsequent_short_note,
        'source_list_entry': source_list_entry,
        'layers': {
            'layer_1_original_record': layer1_str,
            'layer_2_3_access_provider': online_layer or None,
            'original_repository_custodian': repository or None,
        },
        'citation_layer_audit': {
            'status': audit_status,
            'layer_completeness_score': score,
            'flags': audit_flags,
            'missing_elements': missing_elements,
            'remediation_steps': remediation_steps,
        },
    }


# =============================================================================
# 3. Subcommand: gedcom-inspect (GEDCOM 5.5.1 / 7.0 Parser & Forensic Auditor)
# =============================================================================
DEMO_GEDCOM = """0 HEAD
1 SOUR SyntheticDemoGenerator
2 VERS 1.0
2 NAME SYNTHETIC DEMO GEDCOM - NOT REAL PEOPLE
1 GEDC
2 VERS 5.5.1
2 FORM LINEAGE-LINKED
1 CHAR UTF-8
1 NOTE SYNTHETIC DEMO DATA: Contains planted anomalies (biological impossibility, unsourced ancestor, user-tree-only source, living-privacy PII leak, and floating disconnected subtree).
0 @S1@ SOUR
1 TITL Pennsylvania Death Certificates, 1906-1975
1 AUTH Pennsylvania Department of Health
1 PUBL Harrisburg, PA: Pennsylvania Historical and Museum Commission
0 @S2@ SOUR
1 TITL Ancestry Family Trees (Public Member Tree #999999)
1 WWW https://www.ancestry.com/family-tree/person/tree/999999/person/1
0 @I1@ INDI
1 NAME Arthur /Demo-Ancestry/
1 SEX M
1 BIRT
2 DATE 14 MAR 1870
2 PLAC Pittsburgh, Allegheny, Pennsylvania, USA
1 DEAT
2 DATE 10 JAN 1910
2 PLAC Pittsburgh, Allegheny, Pennsylvania, USA
1 SOUR @S1@
1 FAMS @F1@
0 @I2@ INDI
1 NAME Clara /Demo-Unsourced/
1 SEX F
1 BIRT
2 DATE 22 JUN 1874
2 PLAC Allegheny, Pennsylvania, USA
1 DEAT
2 DATE 05 NOV 1940
1 FAMS @F1@
0 @I3@ INDI
1 NAME Edward /Demo-Posthumous/
1 SEX M
1 BIRT
2 DATE 15 MAY 1913
2 PLAC Pittsburgh, Allegheny, Pennsylvania, USA
1 NOTE Born 3 years and 4 months after father Arthur's death (planted biological impossibility).
1 DEAT
2 DATE 01 FEB 1999
1 SOUR @S2@
1 FAMC @F1@
1 FAMS @F2@
0 @I4@ INDI
1 NAME Margaret /Demo-Spouse/
1 SEX F
1 BIRT
2 DATE ABT 1955
1 DEAT
2 DATE 12 AUG 2010
1 SOUR @S1@
1 FAMS @F2@
0 @I5@ INDI
1 NAME Jordan /Demo-Living/
1 SEX M
1 BIRT
2 DATE 09 SEP 1988
2 PLAC Columbus, Franklin, Ohio, USA
1 NOTE Lives at 123 Maple Street, email jordan.demo@example.invalid, dummy SSN 000-00-0000
1 SOUR @S1@
1 FAMC @F2@
0 @I90@ INDI
1 NAME Floating /Islander/
1 SEX M
1 BIRT
2 DATE BET 1840 AND 1845
1 DEAT
2 DATE BEF 1910
1 SOUR @S1@
1 FAMS @F90@
0 @I91@ INDI
1 NAME Detached /Relative/
1 SEX F
1 BIRT
2 DATE 12 FEB 1868
1 DEAT
2 DATE 1920
1 SOUR @S1@
1 FAMC @F90@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 DATE 12 FEB 1898
1 CHIL @I3@
0 @F2@ FAM
1 HUSB @I3@
1 WIFE @I4@
1 MARR
2 DATE 1985
1 CHIL @I5@
0 @F90@ FAM
1 HUSB @I90@
1 CHIL @I91@
0 TRLR
"""


class GedcomNode:
    __slots__ = ('level', 'xref', 'tag', 'value', 'children', 'line_no')

    def __init__(self, level: int, xref: str, tag: str, value: str, line_no: int) -> None:
        self.level = level
        self.xref = xref
        self.tag = tag
        self.value = value
        self.children: list[GedcomNode] = []
        self.line_no = line_no

    def full_text(self) -> str:
        """Assemble value plus any CONC/CONT child lines."""
        parts = [self.value]
        for ch in self.children:
            if ch.tag == 'CONC':
                parts.append(ch.value)
            elif ch.tag == 'CONT':
                parts.append('\n' + ch.value)
        return ''.join(parts).strip()

    def first_child(self, tag: str) -> GedcomNode | None:
        for ch in self.children:
            if ch.tag == tag:
                return ch
        return None

    def all_children(self, tag: str) -> list[GedcomNode]:
        return [ch for ch in self.children if ch.tag == tag]


GED_LINE_RE = re.compile(r'^\s*(\d+)\s+(?:(@[^@]+@)\s+)?([A-Za-z0-9_]+)(?: (.*))?$')


def parse_gedcom_records(text: str) -> tuple[list[GedcomNode], list[str]]:
    """Parse GEDCOM 5.5.1 / 7.0 text into hierarchical level-0 records."""
    text = text.lstrip('\ufeff')
    roots: list[GedcomNode] = []
    stack: list[GedcomNode] = []
    parse_warnings: list[str] = []

    for idx, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip('\r\n')
        if not line.strip():
            continue
        m = GED_LINE_RE.match(line)
        if not m:
            parse_warnings.append(f'Line {idx}: unrecognized GEDCOM syntax ignored: {line[:80]}')
            continue
        level = int(m.group(1))
        xref = (m.group(2) or '').strip()
        tag = m.group(3).upper()
        value = m.group(4) if m.group(4) is not None else ''
        node = GedcomNode(level, xref, tag, value, idx)

        if level == 0:
            roots.append(node)
            stack = [node]
        else:
            while stack and stack[-1].level >= level:
                stack.pop()
            if not stack:
                parse_warnings.append(f'Line {idx}: orphan level {level} tag {tag} without parent; attached to root list.')
                roots.append(node)
                stack = [node]
            else:
                stack[-1].children.append(node)
                stack.append(node)

    return roots, parse_warnings


def _parse_single_date_token(raw: str) -> dict[str, Any] | None:
    s = raw.strip()
    if not s:
        return None
    # Strip calendar escape if present
    s = re.sub(r'@#D[^@]+@\s*', '', s, flags=re.I).strip()

    # Check ISO YYYY-MM-DD
    m_iso = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        return {'year': y, 'month': mo, 'day': d}

    # Normalize dual slash year like 1743/4 or 1743/44 or 1743/1744 -> New Style year
    def _slash_repl(match: re.Match[str]) -> str:
        y1_s, y2_s = match.group(1), match.group(2)
        y1 = int(y1_s)
        if len(y2_s) == 4:
            return str(int(y2_s))
        prefix = y1_s[: max(0, 4 - len(y2_s))]
        cand = int(prefix + y2_s)
        if cand < y1:
            cand += 10 ** len(y2_s)
        return str(cand)

    s_norm = re.sub(r'\b(\d{4})/(\d{1,4})\b', _slash_repl, s)

    # DD MON YYYY
    m_dmy = re.match(r'^(\d{1,2})\s+([A-Za-z]+)\s+(\d{3,4})\b', s_norm)
    if m_dmy:
        d = int(m_dmy.group(1))
        mo = MONTH_MAP.get(m_dmy.group(2).upper())
        y = int(m_dmy.group(3))
        if mo:
            return {'year': y, 'month': mo, 'day': d}

    # MON YYYY
    m_my = re.match(r'^([A-Za-z]+)\s+(\d{3,4})\b', s_norm)
    if m_my:
        mo = MONTH_MAP.get(m_my.group(1).upper())
        y = int(m_my.group(2))
        if mo:
            return {'year': y, 'month': mo, 'day': None}

    # MON DD, YYYY
    m_mdy = re.match(r'^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{3,4})\b', s_norm)
    if m_mdy:
        mo = MONTH_MAP.get(m_mdy.group(1).upper())
        d = int(m_mdy.group(2))
        y = int(m_mdy.group(3))
        if mo:
            return {'year': y, 'month': mo, 'day': d}

    # Year only
    m_y = re.search(r'\b(\d{3,4})\b', s_norm)
    if m_y:
        return {'year': int(m_y.group(1)), 'month': None, 'day': None}

    return None


def parse_gedcom_date(raw: str) -> dict[str, Any] | None:
    if not raw or not raw.strip():
        return None
    s = raw.strip()
    calendar = 'GREGORIAN'
    cal_m = re.search(r'@#D([^@]+)@', s, flags=re.I)
    if cal_m:
        calendar = cal_m.group(1).strip().upper()
    s_clean = re.sub(r'@#D[^@]+@\s*', '', s, flags=re.I).strip()

    # Handle BET ... AND ... / FROM ... TO ...
    m_bet = re.match(r'^(?:BET|FROM)\s+(.+?)\s+(?:AND|TO)\s+(.+)$', s_clean, flags=re.I)
    if m_bet:
        d1 = _parse_single_date_token(m_bet.group(1))
        d2 = _parse_single_date_token(m_bet.group(2))
        if d1 and d2:
            return {
                'raw': raw,
                'modifier': 'RANGE',
                'calendar': calendar,
                'year': d1['year'],
                'month': d1['month'],
                'day': d1['day'],
                'year_min': min(d1['year'], d2['year']),
                'year_max': max(d1['year'], d2['year']),
                'end': d2,
            }

    modifier = 'EXACT'
    m_mod = re.match(r'^(ABT|EST|CAL|BEF|AFT|INT)\s+(.+)$', s_clean, flags=re.I)
    if m_mod:
        modifier = m_mod.group(1).upper()
        s_clean = re.sub(r'\([^)]*\)$', '', m_mod.group(2)).strip()

    tok = _parse_single_date_token(s_clean)
    if not tok:
        return None
    return {
        'raw': raw,
        'modifier': modifier,
        'calendar': calendar,
        'year': tok['year'],
        'month': tok['month'],
        'day': tok['day'],
        'year_min': tok['year'],
        'year_max': tok['year'],
        'end': None,
    }


def _to_date_obj(parsed: dict[str, Any] | None) -> dt.date | None:
    if not parsed or not parsed.get('year') or not parsed.get('month') or not parsed.get('day'):
        return None
    y, m, d = parsed['year'], parsed['month'], parsed['day']
    if y < 1 or y > 9999:
        return None
    try:
        return dt.date(y, m, d)
    except ValueError:
        # Fallback for Julian leap-day dates like 1700-02-29 / 1800-02-29
        if m == 2 and d == 29:
            return dt.date(y, 2, 28)
        return None


def _compare_dates(d_earlier: dict[str, Any] | None, d_later: dict[str, Any] | None) -> str | None:
    """Return 'BEFORE', 'AFTER', 'EQUAL', or None (ambiguous/insufficient precision).
    Specifically checks if d_earlier is strictly AFTER d_later (chronological inversion).
    """
    if not d_earlier or not d_later:
        return None
    # Skip strict comparison for open-ended BEF/AFT if uncertain, except clear inversions
    if d_earlier.get('modifier') == 'BEF' or d_later.get('modifier') == 'AFT':
        pass
    o1 = _to_date_obj(d_earlier)
    o2 = _to_date_obj(d_later)
    if o1 and o2:
        if o1 < o2:
            return 'BEFORE'
        if o1 > o2:
            return 'AFTER'
        return 'EQUAL'
    y1_min, y1_max = d_earlier['year_min'], d_earlier['year_max']
    y2_min, y2_max = d_later['year_min'], d_later['year_max']
    if y1_max < y2_min:
        return 'BEFORE'
    if y1_min > y2_max:
        return 'AFTER'
    if y1_min == y2_min and d_earlier.get('month') and d_later.get('month'):
        if d_earlier['month'] < d_later['month']:
            return 'BEFORE'
        if d_earlier['month'] > d_later['month']:
            return 'AFTER'
    return None


def _months_between(d_start: dict[str, Any] | None, d_end: dict[str, Any] | None) -> float | None:
    if not d_start or not d_end:
        return None
    o1 = _to_date_obj(d_start)
    o2 = _to_date_obj(d_end)
    if o1 and o2:
        return (o2 - o1).days / 30.4375
    if d_start.get('month') and d_end.get('month'):
        return float((d_end['year'] - d_start['year']) * 12 + (d_end['month'] - d_start['month']))
    return None


def _extract_event(node: GedcomNode, tag: str) -> dict[str, Any] | None:
    ev = node.first_child(tag)
    if not ev:
        return None
    dnode = ev.first_child('DATE')
    pnode = ev.first_child('PLAC')
    sours = [s.full_text() for s in ev.all_children('SOUR')]
    return {
        'present': True,
        'value': ev.value.strip(),
        'date_raw': dnode.full_text() if dnode else '',
        'date': parse_gedcom_date(dnode.full_text()) if dnode else None,
        'place': pnode.full_text() if pnode else '',
        'sources': sours,
    }


def _collect_all_sours(node: GedcomNode) -> list[str]:
    sours: list[str] = []
    if node.tag == 'SOUR':
        val = node.full_text()
        if val:
            sours.append(val)
    for ch in node.children:
        sours.extend(_collect_all_sours(ch))
    return sours


def _collect_text_blobs(node: GedcomNode, note_map: dict[str, str]) -> list[tuple[str, str]]:
    blobs: list[tuple[str, str]] = []
    if node.tag in ('NOTE', 'ADDR', 'EMAIL', 'PHON', 'RESI', 'WWW', 'SSN', 'IDNO'):
        txt = node.full_text()
        if txt.startswith('@') and txt.endswith('@') and txt in note_map:
            blobs.append((node.tag, note_map[txt]))
        elif txt:
            blobs.append((node.tag, txt))
    for ch in node.children:
        blobs.extend(_collect_text_blobs(ch, note_map))
    return blobs


def cmd_gedcom_inspect(args: argparse.Namespace) -> dict[str, Any]:
    if not args.demo and not args.file:
        raise ValueError('Must specify either --file <path.ged> or --demo')
    if args.demo and args.file:
        raise ValueError('Specify either --file or --demo, not both')

    if args.demo:
        raw_text = DEMO_GEDCOM
        source_label = 'SYNTHETIC_DEMO_GEDCOM'
    else:
        with open(args.file, 'r', encoding='utf-8-sig', errors='replace') as fh:
            raw_text = fh.read()
        source_label = args.file

    roots, parse_warnings = parse_gedcom_records(raw_text)
    current_year = args.current_year

    gedc_version = 'Unknown'
    note_map: dict[str, str] = {}
    sour_map: dict[str, dict[str, Any]] = {}
    indi_nodes: dict[str, GedcomNode] = {}
    fam_nodes: dict[str, GedcomNode] = {}

    for rec in roots:
        if rec.tag == 'HEAD':
            gedc = rec.first_child('GEDC')
            if gedc and gedc.first_child('VERS'):
                gedc_version = gedc.first_child('VERS').full_text()
        elif rec.tag == 'NOTE' and rec.xref:
            note_map[rec.xref] = rec.full_text()
        elif rec.tag == 'SOUR' and rec.xref:
            titl = rec.first_child('TITL')
            auth = rec.first_child('AUTH')
            publ = rec.first_child('PUBL')
            www = rec.first_child('WWW') or rec.first_child('URL')
            blob_parts = [
                titl.full_text() if titl else '',
                auth.full_text() if auth else '',
                publ.full_text() if publ else '',
                www.full_text() if www else '',
                rec.value,
            ]
            combined = ' | '.join(p for p in blob_parts if p)
            sour_map[rec.xref] = {
                'xref': rec.xref,
                'title': titl.full_text() if titl else rec.value,
                'combined_text': combined,
                'is_user_tree': any(pat.search(combined) for pat in USER_TREE_PATTERNS),
            }
        elif rec.tag == 'INDI' and rec.xref:
            indi_nodes[rec.xref] = rec
        elif rec.tag == 'FAM' and rec.xref:
            fam_nodes[rec.xref] = rec

    # Parse individuals
    individuals: dict[str, dict[str, Any]] = {}
    for xref, node in indi_nodes.items():
        name_node = node.first_child('NAME')
        name_str = name_node.full_text().replace('/', '') if name_node else 'Unknown'
        name_str = re.sub(r'\s+', ' ', name_str).strip() or 'Unknown'
        sex_node = node.first_child('SEX')
        sex = sex_node.full_text().upper() if sex_node else 'U'

        birt = _extract_event(node, 'BIRT')
        chr_ev = _extract_event(node, 'CHR') or _extract_event(node, 'BAPM')
        deat = _extract_event(node, 'DEAT')
        buri = _extract_event(node, 'BURI') or _extract_event(node, 'CREM')

        sours = _collect_all_sours(node)
        famc = [c.full_text() for c in node.all_children('FAMC')]
        fams = [c.full_text() for c in node.all_children('FAMS')]
        text_blobs = _collect_text_blobs(node, note_map)

        individuals[xref] = {
            'xref': xref,
            'name': name_str,
            'sex': sex,
            'birt': birt,
            'chr': chr_ev,
            'deat': deat,
            'buri': buri,
            'sours': sours,
            'famc': famc,
            'fams': fams,
            'text_blobs': text_blobs,
        }

    # Parse families
    families: dict[str, dict[str, Any]] = {}
    for xref, node in fam_nodes.items():
        husb_n = node.first_child('HUSB')
        wife_n = node.first_child('WIFE')
        chil_ns = node.all_children('CHIL')
        marr = _extract_event(node, 'MARR')
        div = _extract_event(node, 'DIV')
        families[xref] = {
            'xref': xref,
            'husb': husb_n.full_text() if husb_n else '',
            'wife': wife_n.full_text() if wife_n else '',
            'chil': [c.full_text() for c in chil_ns],
            'marr': marr,
            'div': div,
            'sours': _collect_all_sours(node),
            'text_blobs': _collect_text_blobs(node, note_map),
        }

    # 1. Connected Components (Graph Topology / Floating Subtrees)
    adj: dict[str, set[str]] = {xref: set() for xref in individuals}
    for fx, fam in families.items():
        members = [m for m in ([fam['husb'], fam['wife']] + fam['chil']) if m in individuals]
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                adj[members[i]].add(members[j])
                adj[members[j]].add(members[i])
    # Also bridge via FAMC / FAMS if FAM record omitted back-links
    fam_members_by_id: dict[str, set[str]] = {}
    for xref, ind in individuals.items():
        for fx in ind['famc'] + ind['fams']:
            fam_members_by_id.setdefault(fx, set()).add(xref)
    for members_set in fam_members_by_id.values():
        mlist = list(members_set)
        for i in range(len(mlist)):
            for j in range(i + 1, len(mlist)):
                adj[mlist[i]].add(mlist[j])
                adj[mlist[j]].add(mlist[i])

    visited: set[str] = set()
    components: list[list[str]] = []
    for xref in individuals:
        if xref in visited:
            continue
        comp: list[str] = []
        q = deque([xref])
        visited.add(xref)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        components.append(sorted(comp))
    components.sort(key=len, reverse=True)

    floating_subtrees: list[dict[str, Any]] = []
    if len(components) > 1:
        for idx, comp in enumerate(components[1:], start=2):
            floating_subtrees.append({
                'component_index': idx,
                'size': len(comp),
                'individuals': [
                    {'xref': x, 'name': individuals[x]['name']}
                    for x in comp[:15]
                ],
                'detail': f'Disconnected floating subtree ({len(comp)} individual(s)) not linked to main pedigree component.',
            })

    # 2. Biological & Chronological Sanity Audit
    bio_anomalies: list[dict[str, Any]] = []
    for xref, ind in individuals.items():
        b_ev = ind['birt']
        d_ev = ind['deat']
        b_date = b_ev['date'] if b_ev else None
        d_date = d_ev['date'] if d_ev else None

        if b_date and d_date:
            cmp_bd = _compare_dates(d_date, b_date)
            if cmp_bd == 'BEFORE':
                bio_anomalies.append({
                    'severity': 'ERROR',
                    'type': 'DEATH_BEFORE_BIRTH',
                    'xref': xref,
                    'name': ind['name'],
                    'detail': f'Death ({d_ev["date_raw"]}) precedes birth ({b_ev["date_raw"]}).',
                })
            else:
                age = d_date['year'] - b_date['year']
                if age > 115:
                    bio_anomalies.append({
                        'severity': 'ERROR',
                        'type': 'LIFESPAN_OVER_115',
                        'xref': xref,
                        'name': ind['name'],
                        'detail': f'Implied lifespan {age} years ({b_ev["date_raw"]} – {d_ev["date_raw"]}) exceeds 115 years.',
                    })

    # Family-based parent/child & marriage checks
    for fx, fam in families.items():
        m_ev = fam['marr']
        m_date = m_ev['date'] if m_ev else None
        husb = individuals.get(fam['husb'])
        wife = individuals.get(fam['wife'])

        for role, sp in (('HUSB', husb), ('WIFE', wife)):
            if not sp or not m_date:
                continue
            sp_b = sp['birt']['date'] if sp['birt'] else None
            sp_d = sp['deat']['date'] if sp['deat'] else None
            if sp_d and _compare_dates(sp_d, m_date) == 'BEFORE':
                bio_anomalies.append({
                    'severity': 'ERROR',
                    'type': 'DEATH_BEFORE_MARRIAGE',
                    'xref': sp['xref'],
                    'family_xref': fx,
                    'name': sp['name'],
                    'detail': f'{role} died ({sp["deat"]["date_raw"]}) before marriage ({m_ev["date_raw"]}).',
                })
            if sp_b:
                m_age = m_date['year'] - sp_b['year']
                if m_date.get('month') and sp_b.get('month'):
                    if m_date['month'] < sp_b['month'] or (
                        m_date['month'] == sp_b['month']
                        and m_date.get('day')
                        and sp_b.get('day')
                        and m_date['day'] < sp_b['day']
                    ):
                        m_age -= 1
                if m_age < 12:
                    bio_anomalies.append({
                        'severity': 'ERROR',
                        'type': 'MARRIAGE_UNDER_12',
                        'xref': sp['xref'],
                        'family_xref': fx,
                        'name': sp['name'],
                        'detail': f'{role} age ~{m_age} at marriage ({m_ev["date_raw"]}) is under 12.',
                    })

        for cx in fam['chil']:
            child = individuals.get(cx)
            if not child or not child['birt'] or not child['birt']['date']:
                continue
            cb_raw = child['birt']['date_raw']
            cb_date = child['birt']['date']

            for role_label, parent in (('Father', husb), ('Mother', wife)):
                if not parent:
                    continue
                pb_date = parent['birt']['date'] if parent['birt'] else None
                pd_date = parent['deat']['date'] if parent['deat'] else None

                if pb_date:
                    if _compare_dates(cb_date, pb_date) == 'BEFORE':
                        bio_anomalies.append({
                            'severity': 'ERROR',
                            'type': 'CHILD_BORN_BEFORE_PARENT',
                            'xref': cx,
                            'parent_xref': parent['xref'],
                            'name': child['name'],
                            'detail': f'Child ({cb_raw}) born before {role_label} {parent["name"]} ({parent["birt"]["date_raw"]}).',
                        })
                    else:
                        p_age = cb_date['year'] - pb_date['year']
                        if cb_date.get('month') and pb_date.get('month'):
                            if cb_date['month'] < pb_date['month'] or (
                                cb_date['month'] == pb_date['month']
                                and cb_date.get('day')
                                and pb_date.get('day')
                                and cb_date['day'] < pb_date['day']
                            ):
                                p_age -= 1
                        if role_label == 'Mother':
                            if p_age < 13:
                                bio_anomalies.append({
                                    'severity': 'ERROR',
                                    'type': 'MOTHER_UNDER_13',
                                    'xref': parent['xref'],
                                    'child_xref': cx,
                                    'name': parent['name'],
                                    'detail': f'Mother age ~{p_age} at child {child["name"]} birth ({cb_raw}) is < 13.',
                                })
                            elif p_age > 52:
                                bio_anomalies.append({
                                    'severity': 'WARNING',
                                    'type': 'MOTHER_OVER_52',
                                    'xref': parent['xref'],
                                    'child_xref': cx,
                                    'name': parent['name'],
                                    'detail': f'Mother age ~{p_age} at child {child["name"]} birth ({cb_raw}) exceeds 52.',
                                })
                        else:  # Father
                            if p_age < 13:
                                bio_anomalies.append({
                                    'severity': 'ERROR',
                                    'type': 'FATHER_UNDER_13',
                                    'xref': parent['xref'],
                                    'child_xref': cx,
                                    'name': parent['name'],
                                    'detail': f'Father age ~{p_age} at child {child["name"]} birth ({cb_raw}) is < 13.',
                                })
                            elif p_age > 85:
                                bio_anomalies.append({
                                    'severity': 'WARNING',
                                    'type': 'FATHER_OVER_85',
                                    'xref': parent['xref'],
                                    'child_xref': cx,
                                    'name': parent['name'],
                                    'detail': f'Father age ~{p_age} at child {child["name"]} birth ({cb_raw}) exceeds 85.',
                                })

                if pd_date:
                    if role_label == 'Mother':
                        if _compare_dates(cb_date, pd_date) == 'AFTER':
                            bio_anomalies.append({
                                'severity': 'ERROR',
                                'type': 'BIRTH_AFTER_MOTHER_DEATH',
                                'xref': cx,
                                'parent_xref': parent['xref'],
                                'name': child['name'],
                                'detail': f'Child {child["name"]} born ({cb_raw}) after Mother {parent["name"]} death ({parent["deat"]["date_raw"]}).',
                            })
                    else:
                        mo_diff = _months_between(pd_date, cb_date)
                        if mo_diff is not None and mo_diff > 10.0:
                            bio_anomalies.append({
                                'severity': 'ERROR',
                                'type': 'BIRTH_GT_10MO_AFTER_FATHER_DEATH',
                                'xref': cx,
                                'parent_xref': parent['xref'],
                                'name': child['name'],
                                'detail': f'Child {child["name"]} born ({cb_raw}) ~{mo_diff:.1f} months after Father {parent["name"]} death ({parent["deat"]["date_raw"]}).',
                            })
                        elif mo_diff is None and cb_date['year_min'] > pd_date['year_max'] + 1:
                            bio_anomalies.append({
                                'severity': 'ERROR',
                                'type': 'BIRTH_GT_10MO_AFTER_FATHER_DEATH',
                                'xref': cx,
                                'parent_xref': parent['xref'],
                                'name': child['name'],
                                'detail': f'Child {child["name"]} born ({cb_raw}) >1 year after Father {parent["name"]} death ({parent["deat"]["date_raw"]}).',
                            })

    # 3. Living-Privacy Leak Audit
    living_privacy_risks: list[dict[str, Any]] = []
    pii_pattern_hits: list[dict[str, Any]] = []
    cutoff_year = current_year - 110

    for xref, ind in individuals.items():
        has_death = bool(ind['deat'] or ind['buri'])
        b_ev = ind['birt'] or ind['chr']
        b_year = b_ev['date']['year'] if (b_ev and b_ev.get('date')) else None

        # Scan text blobs for SSN/email/phone/street PII
        found_pii: list[dict[str, str]] = []
        for tag, txt in ind['text_blobs']:
            if tag in ('ADDR', 'EMAIL', 'PHON', 'SSN', 'IDNO'):
                found_pii.append({'tag': tag, 'pattern': f'GEDCOM_{tag}_TAG', 'snippet': txt[:80]})
            for pat, ptype in PII_PATTERNS:
                if pat.search(txt):
                    found_pii.append({'tag': tag, 'pattern': ptype, 'snippet': txt[:80]})
        if found_pii:
            pii_pattern_hits.append({
                'xref': xref,
                'name': ind['name'],
                'findings': found_pii,
            })

        if not has_death and b_year is not None and b_year >= cutoff_year:
            exposed = []
            if ind['birt'] and (ind['birt']['date_raw'] or ind['birt']['place']):
                exposed.append('BIRT')
            if ind['chr'] and (ind['chr']['date_raw'] or ind['chr']['place']):
                exposed.append('CHR/BAPM')
            if found_pii:
                exposed.extend(sorted({f['pattern'] for f in found_pii}))
            living_privacy_risks.append({
                'xref': xref,
                'name': ind['name'],
                'birth_year': b_year,
                'privacy_cutoff_year': cutoff_year,
                'exposed_fields': exposed,
                'detail': (
                    f'Born {b_year} (>= {cutoff_year}) with no DEAT/BURI event: treat as LIVING and strip '
                    'birth dates/places, residences, notes, and PII before publishing or exporting.'
                ),
            })

    # 4. Citation Quality Audit
    unsourced_individuals: list[dict[str, Any]] = []
    user_tree_only_individuals: list[dict[str, Any]] = []

    for xref, ind in individuals.items():
        sours = ind['sours']
        if not sours:
            unsourced_individuals.append({'xref': xref, 'name': ind['name']})
            continue

        all_user_tree = True
        resolved_labels: list[str] = []
        for s in sours:
            if s in sour_map:
                resolved_labels.append(sour_map[s]['title'] or s)
                if not sour_map[s]['is_user_tree']:
                    all_user_tree = False
            else:
                resolved_labels.append(s)
                if not any(pat.search(s) for pat in USER_TREE_PATTERNS):
                    all_user_tree = False
        if all_user_tree:
            user_tree_only_individuals.append({
                'xref': xref,
                'name': ind['name'],
                'sources': resolved_labels,
                'detail': 'Individual is cited SOLELY to unsourced user/collaborative tree(s); cannot verify under GPS.',
            })

    total_indi = len(individuals)
    unsourced_count = len(unsourced_individuals)
    pct_unsourced = round((unsourced_count / total_indi) * 100.0, 2) if total_indi else 0.0

    status = 'PASS_CLEAN'
    if bio_anomalies or living_privacy_risks or pii_pattern_hits:
        status = 'FAIL_CRITICAL_ISSUES_FOUND'
    elif unsourced_individuals or user_tree_only_individuals or len(components) > 1:
        status = 'WARN_GPS_QUALITY_GAPS'

    out: dict[str, Any] = {
        'source': source_label,
        'gedcom_version': gedc_version,
        'audit_status': status,
        'summary': {
            'total_individuals': total_indi,
            'total_families': len(families),
            'total_source_records': len(sour_map),
            'unsourced_individuals_count': unsourced_count,
            'percent_unsourced_individuals': pct_unsourced,
            'user_tree_only_individuals_count': len(user_tree_only_individuals),
            'connected_components_count': len(components),
            'floating_subtrees_count': len(floating_subtrees),
            'biological_chronological_anomalies_count': len(bio_anomalies),
            'living_privacy_risks_count': len(living_privacy_risks),
            'pii_pattern_hits_count': len(pii_pattern_hits),
        },
        'connected_components': [
            {
                'component_index': idx + 1,
                'size': len(comp),
                'sample_individuals': [
                    {'xref': x, 'name': individuals[x]['name']}
                    for x in comp[:5]
                ],
            }
            for idx, comp in enumerate(components)
        ],
        'floating_subtrees': floating_subtrees,
        'biological_chronological_anomalies': bio_anomalies,
        'living_privacy_audit': {
            'current_year': current_year,
            'living_cutoff_year': cutoff_year,
            'living_privacy_risks': living_privacy_risks,
            'suspicious_pii_patterns': pii_pattern_hits,
        },
        'citation_quality_audit': {
            'unsourced_individuals': unsourced_individuals,
            'user_tree_only_individuals': user_tree_only_individuals,
        },
        'parse_warnings': parse_warnings,
    }
    if args.demo:
        out['demo_notice'] = (
            'SYNTHETIC DEMO DATA — intentionally constructed with planted GPS, biological, '
            'living-privacy, citation-quality, and floating-subtree anomalies for verification.'
        )
    return out


# =============================================================================
# 4. Subcommand: research-log (Entry & 5-Element GPS Proof Argument Scaffold)
# =============================================================================
def cmd_research_log(args: argparse.Namespace) -> dict[str, Any]:
    log_date = (args.date or '').strip() or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    target = args.target.strip()
    question = args.question.strip()
    repository = (args.repository or '').strip()
    collection = (args.collection or '').strip()
    query = (args.query or '').strip()
    result = args.result
    pos_ctrl = (args.positive_control or '').strip()
    notes = (args.notes or '').strip()

    warnings: list[str] = []
    if result == 'negative':
        if not pos_ctrl:
            zero_status = 'UNVERIFIED_ZERO'
            can_cite_neg = False
            warnings.append(
                'UNVERIFIED_ZERO: Negative search logged WITHOUT --positive-control. '
                'Per GPS positive-control protocol, this represents Absence of Evidence, NOT Negative Evidence. '
                'Run the exact query syntax against a known indexed individual in this same collection/jurisdiction.'
            )
        else:
            zero_status = 'VERIFIED_NEGATIVE_CANDIDATE'
            can_cite_neg = True
    elif result == 'found':
        zero_status = 'HIT_RECORDED'
        can_cite_neg = False
    else:  # blocked
        zero_status = 'ACCESS_BLOCKED'
        can_cite_neg = False
        warnings.append(
            'ACCESS_BLOCKED: Record/collection could not be inspected directly. Record exact film/DGS/box '
            'reference and route to an alternative archive, library affiliate, or FOIA/vital request without bypassing locks.'
        )

    if args.mode == 'entry':
        md_lines = [
            f'### GPS Research Log Entry — {target}',
            f'- **Date:** {log_date}',
            f'- **Research Question:** {question}',
            f'- **Repository:** {repository or "[Not specified]"}',
            f'- **Collection / Record Series:** {collection or "[Not specified]"}',
            f'- **Exact Query / Browse Parameters:** `{query or "[Not specified]"}`',
            f'- **Result:** `{result.upper()}` (`{zero_status}`)',
            f'- **Positive Control:** {pos_ctrl or ("MISSING — UNVERIFIED_ZERO!" if result == "negative" else "N/A")}',
        ]
        if notes:
            md_lines.append(f'- **Notes:** {notes}')
        if warnings:
            md_lines.append('')
            for w in warnings:
                md_lines.append(f'> **WARNING:** {w}')
        md_lines.extend([
            '',
            '| Date | Target | Repository | Collection | Query | Result | Zero Status | Positive Control |',
            '| --- | --- | --- | --- | --- | --- | --- | --- |',
            f'| {log_date} | {target} | {repository or "—"} | {collection or "—"} | `{query or "—"}` | {result} | `{zero_status}` | {pos_ctrl or ("NONE (UNVERIFIED_ZERO)" if result == "negative" else "—")} |',
        ])
        rendered_md = '\n'.join(md_lines) + '\n'
    else:
        banner = ''
        if zero_status == 'UNVERIFIED_ZERO':
            banner = (
                '> **[!WARNING] UNVERIFIED_ZERO DETECTED**\n'
                '> A negative search result was logged without a `--positive-control`. '
                'Do NOT cite this search as Negative Evidence until positive-control verification passes; '
                'maximum proof grade remains capped at `C · Possible` or `D · Unresolved`.\n\n'
            )
        rendered_md = (
            f'# GPS Proof Argument Scaffold: {target}\n\n'
            f'**Research Question:** {question}  \n'
            f'**Draft Date:** {log_date}  \n'
            f'**Assigned GPS Probability Grade:** `D · Unresolved` *(update to A / B / C only after completing Elements 1–5)*\n\n'
            f'{banner}'
            '---\n\n'
            '## Element 1 — Reasonably Exhaustive Research\n'
            '*Cover every relevant jurisdiction, time window, and record class (civil, ecclesiastical, census, probate, land, tax, military, newspapers, FAN club).*\n\n'
            '| Date | Repository | Collection | Exact Query / Image Range | Result | Zero Status | Positive Control |\n'
            '| --- | --- | --- | --- | --- | --- | --- |\n'
            f'| {log_date} | {repository or "[Repository]"} | {collection or "[Collection]"} | `{query or "[Exact search/browse]"}` | {result} | `{zero_status}` | {pos_ctrl or ("MISSING — UNVERIFIED_ZERO" if result == "negative" else "N/A")} |\n\n'
            '- **Surviving Record Gaps / Boundary Shifts Checked:** `[Note any courthouse fires, civil-registration start dates, or boundary changes]`\n\n'
            '## Element 2 — Complete and Accurate Source Citations\n'
            '*Use layered Evidence Explained First Reference Notes naming Original Record -> Image/Derivative Layer -> Online Provider + URL + Accessed Date.*\n\n'
            '1. `[Insert First Reference Note #1 — Original Source]`\n'
            '2. `[Insert First Reference Note #2 — Independent Corroborating Source]`\n\n'
            '## Element 3 — Analysis and Correlation of Collected Information\n'
            '*Evaluate each source independently on the 3x3 BCG matrix (Source × Information × Evidence) before correlating timelines and FAN-club links.*\n\n'
            '| Fact / Claim | Citation # | Source Type (Orig/Deriv/Auth) | Information (Prim/Sec/Indet) | Evidence (Dir/Indir/Neg) | Notes & FAN-Club Links |\n'
            '| --- | --- | --- | --- | --- | --- |\n'
            '| `[Fact 1]` | `[1]` | `[Original]` | `[Primary]` | `[Direct]` | `[Informant & date proximity]` |\n'
            '| `[Fact 2]` | `[2]` | `[Original]` | `[Secondary]` | `[Indirect]` | `[Corroborates / extends]` |\n\n'
            '## Element 4 — Resolution of Conflicting Evidence\n'
            '*Any unresolved conflict caps the conclusion at `D · Unresolved`. Explain every discrepancy in dates, spellings, ages, or relationships.*\n\n'
            '| Conflict Item | Source A Claim | Source B Claim | Reliability Weighting & Resolution Rationale |\n'
            '| --- | --- | --- | --- |\n'
            '| `[e.g., Birth year 1852 vs 1854]` | `[Census]` | `[Baptism]` | `[Baptism recorded contemporaneously by parents/clergy outweighs later census age rounding]` |\n\n'
            '## Element 5 — Soundly Reasoned, Coherently Written Conclusion\n'
            '*Choose format: **Proof Statement** (simple, direct, unconflicted Original+Primary evidence), **Proof Summary** (multiple direct/indirect items summarized cleanly), or **Proof Argument** (complex indirect correlation or conflict resolution).*\n\n'
            '- **Proof Format Selected:** `[Proof Statement | Proof Summary | Proof Argument]`\n'
            '- **Conclusion:** `[Write clear genealogical conclusion tying Elements 1–4 directly to the Research Question]`\n'
            '- **Final GPS Probability Grade:** `[A · Direct account | B · Probable | C · Possible | D · Unresolved]`\n'
        )

    return {
        'mode': args.mode,
        'date': log_date,
        'target': target,
        'question': question,
        'search_record': {
            'repository': repository,
            'collection': collection,
            'query': query,
            'result': result,
            'positive_control': pos_ctrl or None,
            'notes': notes or None,
        },
        'zero_verification_status': zero_status,
        'can_cite_as_negative_evidence': can_cite_neg,
        'warnings': warnings,
        'gps_elements_addressed': (
            ['Element 1: Reasonably Exhaustive Research', 'Element 2: Complete & Accurate Citations']
            if args.mode == 'entry'
            else [
                'Element 1: Reasonably Exhaustive Research',
                'Element 2: Complete & Accurate Citations',
                'Element 3: Analysis & Correlation',
                'Element 4: Resolution of Conflicting Evidence',
                'Element 5: Soundly Reasoned Written Conclusion',
            ]
        ),
        'rendered_markdown': rendered_md,
    }


# =============================================================================
# CLI Parser
# =============================================================================
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Evidence Citation, GEDCOM Forensic Sanity & GPS Proof Writer CLI'
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # 1. classify-evidence
    p_ce = sub.add_parser(
        'classify-evidence',
        help='Classify evidence on the BCG / Mills 3x3 matrix and compute A/B/C/D proof-tier ceiling',
    )
    p_ce.add_argument('--source', required=True, choices=['original', 'derivative', 'authored'])
    p_ce.add_argument('--info', required=True, choices=['primary', 'secondary', 'indeterminate'])
    p_ce.add_argument('--evidence', required=True, choices=['direct', 'indirect', 'negative'])
    p_ce.add_argument('--corroborating-count', type=int, default=0, help='Independent corroborating evidence count (default 0)')
    p_ce.add_argument('--conflicts', type=int, default=0, help='Unresolved conflicting evidence count (default 0)')
    p_ce.add_argument('--context', default='', help='Optional short description of the record/fact being evaluated')
    p_ce.add_argument('--output', default='', help='Optional UTF-8 JSON output file path (prints JSON to stdout if omitted)')

    # 2. format-citation
    p_fc = sub.add_parser(
        'format-citation',
        help='Format Evidence Explained layered citations and audit provenance layers',
    )
    p_fc.add_argument(
        '--type',
        required=True,
        choices=['census', 'vital-cert', 'parish', 'probate', 'newspaper', 'manifest', 'military', 'grave', 'book', 'online-db'],
    )
    p_fc.add_argument('--jurisdiction', default='', help='County, state, country, or parish')
    p_fc.add_argument('--collection', default='', help='Record series or database title')
    p_fc.add_argument('--person', default='', help='Subject/ancestor name')
    p_fc.add_argument('--event-date', default='', help='Date of event or enumeration')
    p_fc.add_argument('--item-ref', default='', help='Exact locator: ED/sheet, cert no., vol/page, folio, line')
    p_fc.add_argument('--repository', default='', help='Original holding archive, courthouse, or NARA pub')
    p_fc.add_argument('--provider', default='', help='Online platform (e.g., FamilySearch, Ancestry)')
    p_fc.add_argument('--url', default='', help='Direct URL to record or image')
    p_fc.add_argument('--accessed', default='', help='Access date (defaults to today UTC if omitted)')
    p_fc.add_argument('--author', default='', help='Optional author/compiler (for books/articles)')
    p_fc.add_argument('--title', default='', help='Optional book/newspaper/cemetery title')
    p_fc.add_argument('--publication', default='', help='Optional publication info (Place: Publisher, Year)')
    p_fc.add_argument('--source-layer-kind', default='auto', choices=['auto', 'image', 'index', 'original-physical'])
    p_fc.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 3. gedcom-inspect
    p_gi = sub.add_parser(
        'gedcom-inspect',
        help='Parse GEDCOM 5.5.1/7.0 and run biological, topological, living-privacy, and citation audits',
    )
    p_gi.add_argument('--file', default='', help='Path to GEDCOM (.ged) file')
    p_gi.add_argument('--demo', action='store_true', help='Run built-in synthetic demo GEDCOM with planted flaws')
    p_gi.add_argument('--current-year', type=int, default=2026, help='Reference current year for 110-yr privacy check (default 2026)')
    p_gi.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 4. research-log
    p_rl = sub.add_parser(
        'research-log',
        help='Generate GPS Research Log entries and 5-element Proof Argument scaffolds',
    )
    p_rl.add_argument('--mode', required=True, choices=['entry', 'proof-scaffold'])
    p_rl.add_argument('--target', required=True, help='Target ancestor or family unit')
    p_rl.add_argument('--question', required=True, help='Focused genealogical research question')
    p_rl.add_argument('--repository', default='', help='Repository searched')
    p_rl.add_argument('--collection', default='', help='Collection or record group searched')
    p_rl.add_argument('--query', default='', help='Exact query terms or register range browsed')
    p_rl.add_argument('--result', default='found', choices=['found', 'negative', 'blocked'])
    p_rl.add_argument('--positive-control', default='', help='Known indexed relative tested to validate a negative search')
    p_rl.add_argument('--notes', default='', help='Optional observations or follow-up actions')
    p_rl.add_argument('--date', default='', help='Optional ISO date YYYY-MM-DD (defaults to today UTC)')
    p_rl.add_argument('--output', default='', help='Optional output file path (.json or .md)')

    # 5. hash-artifacts (SHA-256 Chain-of-Custody, Duplicate Detection & Fake-HTML-Saved-as-Image Firewall)
    p_ha = sub.add_parser(
        'hash-artifacts',
        help='Compute SHA-256 checksums, detect duplicate saved frames (duplicate_of) & flag HTML error pages saved with .jpg/.pdf extensions',
    )
    p_ha.add_argument('--files', nargs='+', required=True, help='One or more local archival image/PDF/document paths')
    p_ha.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 6. collision-risk (Namesake-Collision Probability & Fellegi-Sunter Log-Likelihood Linkage Scorer)
    p_cr = sub.add_parser(
        'collision-risk',
        help='Score Fellegi-Sunter record-linkage odds & namesake-collision risk (optional US Census 2010 names.csv backing)',
    )
    p_cr.add_argument('--surname', required=True, help='Target surname being linked across two records')
    p_cr.add_argument('--surname-count', type=int, default=None, help='Optional population frequency count (e.g., from US Census 2010 names.csv)')
    p_cr.add_argument('--census-surnames-csv', default='', help='Optional local path to US Census 2010 Names_2010Census.csv (www2.census.gov/topics/genealogy/2010surnames/names.zip)')
    p_cr.add_argument('--given-match', choices=['exact', 'variant', 'initial', 'mismatch'], default='exact')
    p_cr.add_argument('--birth-year-delta', type=int, default=0, help='Absolute difference in stated birth years between records')
    p_cr.add_argument('--place-match', choices=['parish-town', 'county', 'state-country', 'mismatch'], default='county')
    p_cr.add_argument('--spouse-or-parent-match', choices=['both', 'one', 'none', 'mismatch'], default='none')
    p_cr.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 7. gedcom-bottlenecks (Load-Bearing Unsourced/Weak Link Finder on GEDCOM 5.5.1/7.0)
    p_gb = sub.add_parser(
        'gedcom-bottlenecks',
        help='Rank load-bearing parent->child links in a GEDCOM by upstream dependent ancestor count & missing SOUR citations',
    )
    p_gb.add_argument('--file', default='', help='Path to GEDCOM (.ged) file')
    p_gb.add_argument('--demo', action='store_true', help='Run built-in synthetic demo GEDCOM')
    p_gb.add_argument('--root', default='', help='Root INDI xref (e.g. @I1@); defaults to first INDI with parents')
    p_gb.add_argument('--limit', type=int, default=30, help='Max bottlenecks to return (default 30)')
    p_gb.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 8. verify-gedcom-privacy (Hard Post-Export GEDCOM Living-Masking Verifier)
    p_vp = sub.add_parser(
        'verify-gedcom-privacy',
        help='Verify a masked/public GEDCOM leaks zero living names, zero tags on Living/Private records & zero unmasked recent births (exits 1 on leak)',
    )
    p_vp.add_argument('--file', required=True, help='Path to exported GEDCOM (.ged) file')
    p_vp.add_argument('--living-names', nargs='*', default=[], help='Optional explicit list of living full names that must NOT appear in the GEDCOM')
    p_vp.add_argument('--current-year', type=int, default=2026, help='Reference year for 110-year unmasked living rule (default 2026)')
    p_vp.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 9. gedcom-diff-review (Continuous GEDCOM Diff, Citation/Acte-Original Regression Gate & Two-Tier Agent Review Brief)
    p_gd = sub.add_parser(
        'gedcom-diff-review',
        help='Diff two GEDCOM snapshots to catch dropped SOURs, secondary-tree-only additions, bio/privacy regressions, and generate Two-Tier (Hygiene + Deep Directional) review briefs',
    )
    p_gd.add_argument('--old', default='', help='Path to baseline/previous GEDCOM (.ged) file')
    p_gd.add_argument('--new', default='', help='Path to updated/candidate GEDCOM (.ged) file')
    p_gd.add_argument('--demo', action='store_true', help='Run built-in synthetic v1->v2 GEDCOM diff demonstrating all regression gates')
    p_gd.add_argument('--current-year', type=int, default=2026, help='Reference year for 110-year living-privacy regression check (default 2026)')
    p_gd.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    # 10. free-research-handoff (Global Zero-Cost / Free-First Archive, Library-Card & Original-Act Verification Router across 15 Regions)
    p_fr = sub.add_parser(
        'free-research-handoff',
        help='Global Free-First / zero-paywall handoff across 15 worldwide regions: live $0 CLIs, free official/volunteer original-act archives, free library-card & FamilySearch Affiliate unlocks, open-source tools, and region-specific Original-Act checklists',
    )
    p_fr.add_argument(
        '--region',
        default='all',
        choices=[
            'all', 'us', 'canada-quebec', 'canada-other', 'uk', 'ireland',
            'france-belgium', 'dach', 'italy', 'benelux', 'nordics',
            'central-east-europe', 'iberia-latam', 'australia-nz',
            'jewish-holocaust', 'asia-africa-mena',
        ],
        help='Target global region (default: all)',
    )
    p_fr.add_argument('--ancestor', default='', help='Optional target ancestor name')
    p_fr.add_argument('--place', default='', help='Optional target parish, county, town, or province')
    p_fr.add_argument('--year-min', type=int, default=None, help='Optional start year')
    p_fr.add_argument('--year-max', type=int, default=None, help='Optional end year')
    p_fr.add_argument('--output', default='', help='Optional UTF-8 JSON output file path')

    return parser


def _parse_simple_gedcom(raw_text: str) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    indis: dict[str, dict[str, Any]] = {}
    fams: dict[str, dict[str, Any]] = {}
    cur_kind = None
    cur_id = None
    cur_sub = None
    for line in raw_text.splitlines():
        m = re.match(r'^\s*(\d+)\s+(?:(@[^@]+@)\s+)?([A-Z0-9_]+)(?:\s+(.*))?$', line)
        if not m:
            continue
        lvl, xref, tag, val = int(m.group(1)), m.group(2), m.group(3), (m.group(4) or '').strip()
        if lvl == 0:
            cur_sub = None
            if tag == 'INDI' and xref:
                cur_kind, cur_id = 'INDI', xref
                indis[xref] = {'id': xref, 'name': '', 'birth_year': None, 'death_year': None, 'has_deat': False, 'sources': 0, 'raw_tags': []}
            elif tag == 'FAM' and xref:
                cur_kind, cur_id = 'FAM', xref
                fams[xref] = {'id': xref, 'parents': [], 'children': [], 'sources': 0}
            else:
                cur_kind, cur_id = None, None
        elif cur_kind == 'INDI' and cur_id:
            rec = indis[cur_id]
            rec['raw_tags'].append((lvl, tag, val))
            if lvl == 1:
                cur_sub = tag
                if tag == 'NAME' and not rec['name']:
                    rec['name'] = val.replace('/', '').strip()
                elif tag == 'DEAT':
                    rec['has_deat'] = True
                elif tag == 'SOUR':
                    rec['sources'] += 1
            elif lvl == 2 and tag == 'DATE':
                ym = re.search(r'\b(1\d{3}|20\d{2})\b', val)
                if ym:
                    if cur_sub in ('BIRT', 'CHR', 'BAPM') and rec['birth_year'] is None:
                        rec['birth_year'] = int(ym.group(1))
                    elif cur_sub in ('DEAT', 'BURI') and rec['death_year'] is None:
                        rec['death_year'] = int(ym.group(1))
            elif tag == 'SOUR':
                rec['sources'] += 1
        elif cur_kind == 'FAM' and cur_id:
            fam = fams[cur_id]
            if lvl == 1 and tag in ('HUSB', 'WIFE') and val:
                fam['parents'].append(val)
            elif lvl == 1 and tag == 'CHIL' and val:
                fam['children'].append(val)
            elif tag == 'SOUR':
                fam['sources'] += 1
    return indis, fams


def cmd_gedcom_bottlenecks(args: argparse.Namespace) -> dict[str, Any]:
    if not args.demo and not args.file:
        raise ValueError('Specify either --file <path.ged> or --demo')
    raw_text = DEMO_GEDCOM if args.demo else open(args.file, encoding='utf-8-sig', errors='replace').read()
    indis, fams = _parse_simple_gedcom(raw_text)

    parents_of: dict[str, list[tuple[str, int]]] = {}
    for fam in fams.values():
        for ch in fam['children']:
            for par in fam['parents']:
                parents_of.setdefault(ch, []).append((par, fam['sources']))

    root = args.root.strip()
    if not root:
        # Pick the first INDI that actually has parents recorded
        root = next((iid for iid in indis if parents_of.get(iid)), next(iter(indis), ''))
    if root not in indis:
        raise ValueError(f'Root individual {root!r} not found in GEDCOM')

    # Compute upstream unique ancestor set per person (cycle-safe)
    anc_memo: dict[str, set[str]] = {}

    def upstream_set(pid: str, visiting: set[str]) -> set[str]:
        if pid in anc_memo:
            return anc_memo[pid]
        if pid in visiting:
            return set()
        vis = visiting | {pid}
        res = {pid}
        for par, _ in parents_of.get(pid, []):
            res |= upstream_set(par, vis)
        anc_memo[pid] = res
        return res

    # BFS from root to get minimum generation distance and audit each load-bearing parent->child link
    seen_gen: dict[str, int] = {root: 1}
    q = deque([root])
    bottlenecks = []
    visited_edges: set[tuple[str, str]] = set()
    while q:
        child = q.popleft()
        g = seen_gen[child]
        for par, fam_sour in parents_of.get(child, []):
            if par not in seen_gen:
                seen_gen[par] = g + 1
                q.append(par)
            if (par, child) in visited_edges:
                continue
            visited_edges.add((par, child))
            deps = upstream_set(par, set())
            par_rec = indis.get(par, {'name': par, 'sources': 0})
            child_rec = indis.get(child, {'name': child, 'sources': 0})
            total_link_sources = fam_sour + par_rec.get('sources', 0)
            if total_link_sources == 0:
                bottlenecks.append({
                    'generation': g + 1,
                    'parent_id': par,
                    'parent_name': par_rec.get('name', par),
                    'child_id': child,
                    'child_name': child_rec.get('name', child),
                    'dependent_ancestors_count': len(deps),
                    'fam_source_citations': fam_sour,
                    'parent_source_citations': par_rec.get('sources', 0),
                    'priority_reason': (
                        f"Gen {g + 1} link ({par_rec.get('name', par)} -> {child_rec.get('name', child)}) "
                        f"supports {len(deps)} upstream ancestor(s) with ZERO GEDCOM SOUR citations!"
                    ),
                })

    bottlenecks.sort(key=lambda x: (x['generation'], -x['dependent_ancestors_count'], x['parent_id']))
    return {
        'tool': 'gedcom-bottlenecks',
        'status': 'DETERMINISTIC_VERIFIED',
        'root_id': root,
        'root_name': indis[root]['name'],
        'total_individuals': len(indis),
        'total_ancestors_of_root': len(upstream_set(root, set())) - 1,
        'unsourced_bottleneck_count': len(bottlenecks),
        'bottlenecks': bottlenecks[:max(1, args.limit)],
    }


def cmd_verify_gedcom_privacy(args: argparse.Namespace) -> dict[str, Any]:
    raw_text = open(args.file, encoding='utf-8-sig', errors='replace').read()
    indis, _ = _parse_simple_gedcom(raw_text)
    leaks = []
    cutoff = int(args.current_year) - 110

    # 1. Explicit living names must not appear anywhere in raw GEDCOM
    low_ged = raw_text.lower()
    for nm in args.living_names or []:
        clean = nm.strip()
        if len(clean) >= 3 and clean.lower() in low_ged:
            leaks.append({'kind': 'explicit_living_name_leak', 'name': clean})

    # 2. Check masked Living/Private records for leaked vital/contact/relation tags & unmasked recent births
    masked_count = 0
    for iid, rec in indis.items():
        nm = rec['name']
        is_masked = bool(re.search(r'(living\s+private|vivant\s+priv)', nm, re.I))
        if is_masked:
            masked_count += 1
            bad = [
                f'{lvl} {tag} {val}'.strip()
                for lvl, tag, val in rec['raw_tags']
                if tag in {'BIRT', 'DEAT', 'DATE', 'PLAC', 'RESI', 'EMAIL', 'PHON', 'ADDR', 'SSN', 'SEX'}
            ]
            if bad:
                leaks.append({'kind': 'masked_record_tag_leak', 'id': iid, 'tags': bad[:10]})
        else:
            by = rec['birth_year']
            if not rec['has_deat'] and rec['death_year'] is None and by is not None and by >= cutoff:
                leaks.append({
                    'kind': 'unmasked_probable_living_person',
                    'id': iid,
                    'name': nm,
                    'birth_year': by,
                    'reason': f'Born {by} (>= {cutoff} cutoff) with no DEAT tag.',
                })

    passed = len(leaks) == 0
    return {
        'tool': 'verify-gedcom-privacy',
        'file': args.file,
        'total_individuals': len(indis),
        'masked_records_found': masked_count,
        'leak_count': len(leaks),
        'status': 'PASS_ZERO_LEAKS' if passed else 'FAIL_PRIVACY_LEAK_DETECTED',
        'leaks': leaks,
        '_exit_code': 0 if passed else 1,
    }


def _detect_magic(head: bytes) -> str:
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'GIF87a') or head.startswith(b'GIF89a'):
        return 'image/gif'
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    if head.startswith((b'II*\x00', b'MM\x00*')):
        return 'image/tiff'
    low = head.lstrip()[:128].lower()
    if low.startswith((b'<!doctype html', b'<html', b'<?xml')):
        return 'text/html_or_xml'
    return 'unknown_or_text'


def cmd_hash_artifacts(args: argparse.Namespace) -> dict[str, Any]:
    import hashlib

    seen_hashes: dict[str, str] = {}
    items = []
    warnings = []
    for path in args.files:
        if not os.path.isfile(path):
            items.append({'file': path, 'exists': False, 'error': 'File not found'})
            warnings.append(f'Missing file: {path}')
            continue
        h = hashlib.sha256()
        size = 0
        head = b''
        with open(path, 'rb') as fh:
            chunk = fh.read(65536)
            head = chunk[:256]
            while chunk:
                h.update(chunk)
                size += len(chunk)
                chunk = fh.read(65536)
        digest = h.hexdigest()
        magic = _detect_magic(head)
        ext = os.path.splitext(path)[1].lower()
        dup_of = None
        if size > 0 and digest in seen_hashes:
            dup_of = seen_hashes[digest]
            warnings.append(f'DUPLICATE BYTES: {path} is byte-identical to {dup_of} — verify frames before counting coverage!')
        elif size > 0:
            seen_hashes[digest] = path
        if ext in {'.jpg', '.jpeg', '.png', '.gif', '.tif', '.tiff', '.pdf'} and magic == 'text/html_or_xml':
            warnings.append(f'CORRUPT/LOGIN WALL SAVE: {path} has extension {ext} but bytes are HTML/XML (likely 403/login/bot page)!')
        if size == 0:
            warnings.append(f'EMPTY FILE (0 bytes): {path}')
        items.append({
            'file': path,
            'exists': True,
            'size_bytes': size,
            'sha256': digest,
            'detected_magic': magic,
            'duplicate_of': dup_of,
        })
    return {
        'tool': 'hash-artifacts',
        'status': 'DETERMINISTIC_VERIFIED',
        'file_count': len(items),
        'warning_count': len(warnings),
        'warnings': warnings,
        'artifacts': items,
        'epistemic_note': 'Matching SHA-256 proves byte identity (preventing duplicate-frame counting); it does not prove document authenticity or creator.',
    }


def cmd_collision_risk(args: argparse.Namespace) -> dict[str, Any]:
    import csv
    import math

    surname_upper = args.surname.strip().upper()
    freq = args.surname_count
    freq_source = 'manual_arg' if freq is not None else 'heuristic_prior'
    if freq is None and args.census_surnames_csv and os.path.isfile(args.census_surnames_csv):
        with open(args.census_surnames_csv, encoding='utf-8', errors='replace', newline='') as fh:
            for row in csv.DictReader(fh):
                if (row.get('name') or '').strip().upper() == surname_upper:
                    try:
                        freq = int(row.get('count', '0'))
                        freq_source = f'us_census_2010_csv ({args.census_surnames_csv})'
                    except ValueError:
                        pass
                    break

    # Built-in ultra-common surname guard if no CSV provided
    ultra_common = {
        'SMITH': 2442977, 'JOHNSON': 1932812, 'WILLIAMS': 1625252, 'BROWN': 1437026,
        'JONES': 1425470, 'GARCIA': 1166120, 'MILLER': 1161437, 'DAVIS': 1116357,
        'RODRIGUEZ': 1094924, 'MARTINEZ': 1060159, 'WILSON': 801882, 'ANDERSON': 784404,
        'TAYLOR': 751209, 'THOMAS': 756142, 'MOORE': 724374, 'MARTIN': 702625,
        'MULLER': 600000, 'MEYER': 450000, 'COHEN': 280000, 'LEVY': 190000, 'ROSSI': 400000,
    }
    if freq is None and surname_upper in ultra_common:
        freq = ultra_common[surname_upper]
        freq_source = 'builtin_high_frequency_guard'

    # Fellegi-Sunter log2 likelihood-ratio weights (m/u ratios calibrated for genealogical record linkage)
    if freq is not None and freq > 0:
        u_surname = min(0.05, max(1e-6, freq / 294_000_000.0))
        w_surname = math.log2(0.95 / u_surname)
    else:
        w_surname = 8.5  # moderate uncommon prior (~1 in 400)

    given_w = {'exact': 5.0, 'variant': 3.2, 'initial': 1.2, 'mismatch': -6.0}[args.given_match]
    dy = abs(int(args.birth_year_delta))
    year_w = 4.2 if dy == 0 else (3.0 if dy <= 1 else (1.5 if dy <= 3 else (-1.5 if dy <= 6 else -5.5)))
    place_w = {'parish-town': 6.5, 'county': 3.8, 'state-country': 1.0, 'mismatch': -3.5}[args.place_match]
    kin_w = {'both': 8.5, 'one': 4.8, 'none': 0.0, 'mismatch': -7.0}[args.spouse_or_parent_match]

    total_log2_lr = round(w_surname + given_w + year_w + place_w + kin_w, 2)
    collision_tier = (
        'EXTREME_COLLISION_RISK' if (freq or 0) >= 250_000
        else ('HIGH_COLLISION_RISK' if (freq or 0) >= 50_000 else 'MODERATE_OR_LOW_COLLISION_RISK')
    )
    if total_log2_lr >= 22 and args.spouse_or_parent_match != 'mismatch':
        verdict = 'STRONG_CANDIDATE_LINK (ready for GPS corroboration across independent record classes)'
    elif total_log2_lr >= 14:
        verdict = 'PLAUSIBLE_LEAD (do NOT merge without spouse/parent/FAN-club confirmation)'
    else:
        verdict = 'INSUFFICIENT_OR_CONFLICTING (high namesake-conflation danger — keep separate!)'

    return {
        'tool': 'collision-risk',
        'status': 'DETERMINISTIC_COMPUTED',
        'method': 'Fellegi-Sunter log2 likelihood-ratio record linkage + namesake-collision guard',
        'inputs': {
            'surname': surname_upper,
            'surname_frequency': freq,
            'frequency_source': freq_source,
            'given_match': args.given_match,
            'birth_year_delta': dy,
            'place_match': args.place_match,
            'spouse_or_parent_match': args.spouse_or_parent_match,
        },
        'component_log2_weights': {
            'surname_rarity': round(w_surname, 2),
            'given_name': given_w,
            'birth_year': year_w,
            'place_granularity': place_w,
            'spouse_or_parent_anchor': kin_w,
        },
        'total_log2_likelihood_ratio': total_log2_lr,
        'namesake_collision_tier': collision_tier,
        'verdict': verdict,
        'bulk_reference_datasets': [
            'US Census 2010 Surnames (162,253 surnames, Public Domain): https://www2.census.gov/topics/genealogy/2010surnames/names.zip',
            'Splink (Open-Source Fellegi-Sunter EM Record Linkage): https://github.com/moj-analytical-services/splink',
        ],
    }


DEMO_DIFF_OLD = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @S1@ SOUR
1 TITL Missouri State Archives Death Certificate #29268 (1955)
0 @I1@ INDI
1 NAME Joseph /Tremblay/
1 SEX M
1 BIRT
2 DATE 14 MAY 1872
2 PLAC Baie-Saint-Paul, Charlevoix, Quebec
1 DEAT
2 DATE 10 NOV 1941
2 PLAC Quebec City, Quebec
1 SOUR @S1@
1 FAMS @F1@
0 @I2@ INDI
1 NAME Marie /Bouchard/
1 SEX F
1 BIRT
2 DATE 3 FEB 1875
2 PLAC Les Eboulements, Quebec
1 DEAT
2 DATE 1952
1 SOUR @S1@
1 FAMS @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 DATE 1894
1 SOUR @S1@
0 TRLR
"""

DEMO_DIFF_NEW = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @S1@ SOUR
1 TITL Missouri State Archives Death Certificate #29268 (1955)
0 @S2@ SOUR
1 TITL NosOrigines.qc.ca user tree profile #123456
0 @S3@ SOUR
1 TITL Registre paroissial Saint-Pierre-et-Saint-Paul de Baie-Saint-Paul, Acte original B.14 (1845), BAnQ
0 @I1@ INDI
1 NAME Joseph /Tremblay/
1 SEX M
1 BIRT
2 DATE 14 MAY 1872
2 PLAC Baie-Saint-Paul, Charlevoix, Quebec
1 DEAT
2 DATE 10 NOV 1941
2 PLAC Quebec City, Quebec
1 FAMS @F1@
1 FAMC @F2@
0 @I2@ INDI
1 NAME Marie /Bouchard/
1 SEX F
1 BIRT
2 DATE 3 FEB 1875
2 PLAC Les Eboulements, Quebec
1 DEAT
2 DATE 1952
1 SOUR @S1@
1 FAMS @F1@
0 @I3@ INDI
1 NAME Pierre /Tremblay/
1 SEX M
1 BIRT
2 DATE 1845
2 PLAC Baie-Saint-Paul, Quebec
1 DEAT
2 DATE 1918
1 SOUR @S3@
1 FAMS @F2@
0 @I4@ INDI
1 NAME Adele /Gagnon/
1 SEX F
1 BIRT
2 DATE 1848
1 DEAT
2 DATE 1842
1 SOUR @S2@
1 FAMS @F2@
0 @I5@ INDI
1 NAME Sophie /Tremblay/
1 SEX F
1 BIRT
2 DATE 12 AUG 1995
2 PLAC Montreal, Quebec
1 FAMC @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I5@
1 MARR
2 DATE 1894
1 SOUR @S1@
0 @F2@ FAM
1 HUSB @I3@
1 WIFE @I4@
1 CHIL @I1@
0 TRLR
"""


def _snapshot_gedcom(raw_text: str, current_year: int) -> dict[str, Any]:
    roots, _ = parse_gedcom_records(raw_text)
    cutoff = current_year - 110
    sour_map: dict[str, dict[str, Any]] = {}
    indis: dict[str, dict[str, Any]] = {}
    fams: dict[str, dict[str, Any]] = {}

    for rec in roots:
        if rec.tag == 'SOUR' and rec.xref:
            titl = rec.first_child('TITL')
            auth = rec.first_child('AUTH')
            publ = rec.first_child('PUBL')
            www = rec.first_child('WWW') or rec.first_child('URL')
            combined = ' | '.join(
                p for p in (
                    titl.full_text() if titl else '',
                    auth.full_text() if auth else '',
                    publ.full_text() if publ else '',
                    www.full_text() if www else '',
                    rec.value,
                )
                if p
            )
            sour_map[rec.xref] = {
                'title': titl.full_text() if titl else rec.value,
                'combined': combined,
                'is_user_tree': any(pat.search(combined) for pat in USER_TREE_PATTERNS),
            }
        elif rec.tag == 'INDI' and rec.xref:
            nm_node = rec.first_child('NAME')
            nm = re.sub(r'\s+', ' ', (nm_node.full_text().replace('/', '') if nm_node else 'Unknown')).strip() or 'Unknown'
            birt = _extract_event(rec, 'BIRT')
            deat = _extract_event(rec, 'DEAT')
            sours = _collect_all_sours(rec)
            resolved = []
            user_tree_only = bool(sours)
            for s in sours:
                if s in sour_map:
                    resolved.append(sour_map[s]['title'] or s)
                    if not sour_map[s]['is_user_tree']:
                        user_tree_only = False
                else:
                    resolved.append(s)
                    if not any(pat.search(s) for pat in USER_TREE_PATTERNS):
                        user_tree_only = False
            indis[rec.xref] = {
                'xref': rec.xref,
                'name': nm,
                'birt_raw': birt['date_raw'] if birt else '',
                'birt_place': birt['place'] if birt else '',
                'birt_date': birt['date'] if birt else None,
                'deat_present': bool(deat),
                'deat_raw': deat['date_raw'] if deat else '',
                'deat_place': deat['place'] if deat else '',
                'deat_date': deat['date'] if deat else None,
                'sources': sours,
                'resolved_sources': resolved,
                'source_count': len(sours),
                'user_tree_only': user_tree_only,
            }
        elif rec.tag == 'FAM' and rec.xref:
            husb_n = rec.first_child('HUSB')
            wife_n = rec.first_child('WIFE')
            marr = _extract_event(rec, 'MARR')
            sours = _collect_all_sours(rec)
            fams[rec.xref] = {
                'xref': rec.xref,
                'husb': husb_n.full_text() if husb_n else '',
                'wife': wife_n.full_text() if wife_n else '',
                'chil': sorted(c.full_text() for c in rec.all_children('CHIL')),
                'marr_raw': marr['date_raw'] if marr else '',
                'sources': sours,
                'source_count': len(sours),
            }

    # Biological anomalies & living-privacy leaks
    bio_keys: dict[tuple[str, str], dict[str, Any]] = {}
    privacy_keys: dict[str, dict[str, Any]] = {}
    for xref, ind in indis.items():
        bd = ind['birt_date']
        dd = ind['deat_date']
        if bd and dd:
            if _compare_dates(dd, bd) == 'BEFORE':
                bio_keys[(xref, 'DEATH_BEFORE_BIRTH')] = {
                    'xref': xref, 'name': ind['name'], 'type': 'DEATH_BEFORE_BIRTH',
                    'detail': f'Death ({ind["deat_raw"]}) precedes birth ({ind["birt_raw"]}).',
                }
            elif dd['year'] - bd['year'] > 115:
                bio_keys[(xref, 'LIFESPAN_OVER_115')] = {
                    'xref': xref, 'name': ind['name'], 'type': 'LIFESPAN_OVER_115',
                    'detail': f'Implied lifespan {dd["year"] - bd["year"]} yrs exceeds 115.',
                }
        is_masked = bool(re.search(r'(living\s+private|vivant\s+priv)', ind['name'], re.I))
        if not is_masked and not ind['deat_present'] and bd and bd['year'] >= cutoff:
            privacy_keys[xref] = {
                'xref': xref, 'name': ind['name'], 'birth_year': bd['year'],
                'detail': f'Born {bd["year"]} (>= {cutoff} 110-yr cutoff) with no DEAT tag and unmasked name.',
            }

    for fx, fam in fams.items():
        for cx in fam['chil']:
            child = indis.get(cx)
            if not child or not child['birt_date']:
                continue
            for role, px in (('Father', fam['husb']), ('Mother', fam['wife'])):
                par = indis.get(px)
                if par and par['birt_date'] and _compare_dates(child['birt_date'], par['birt_date']) == 'BEFORE':
                    bio_keys[(cx, f'CHILD_BEFORE_{role.upper()}')] = {
                        'xref': cx, 'parent_xref': px, 'name': child['name'],
                        'type': f'CHILD_BORN_BEFORE_{role.upper()}',
                        'detail': f'Child ({child["birt_raw"]}) born before {role} {par["name"]} ({par["birt_raw"]}).',
                    }

    return {'indis': indis, 'fams': fams, 'bio': bio_keys, 'privacy': privacy_keys}


def cmd_gedcom_diff_review(args: argparse.Namespace) -> dict[str, Any]:
    if args.demo:
        old_raw = DEMO_DIFF_OLD
        new_raw = DEMO_DIFF_NEW
        old_label = 'SYNTHETIC_DEMO_V1'
        new_label = 'SYNTHETIC_DEMO_V2'
    else:
        if not args.old or not args.new:
            raise ValueError('Provide both --old <prev.ged> and --new <curr.ged>, or pass --demo.')
        old_raw = open(args.old, encoding='utf-8-sig', errors='replace').read()
        new_raw = open(args.new, encoding='utf-8-sig', errors='replace').read()
        old_label = args.old
        new_label = args.new

    cur_yr = int(args.current_year)
    s_old = _snapshot_gedcom(old_raw, cur_yr)
    s_new = _snapshot_gedcom(new_raw, cur_yr)

    old_ids = set(s_old['indis'].keys())
    new_ids = set(s_new['indis'].keys())

    added_indis = []
    removed_indis = []
    modified_indis = []
    dropped_source_regressions = []
    unsourced_new_additions = []
    secondary_tree_only_regressions = []

    for x in sorted(new_ids - old_ids):
        rec = s_new['indis'][x]
        added_indis.append({'xref': x, 'name': rec['name'], 'birt': rec['birt_raw'], 'deat': rec['deat_raw'], 'source_count': rec['source_count']})
        if rec['source_count'] == 0:
            unsourced_new_additions.append({
                'xref': x, 'name': rec['name'],
                'detail': 'Newly added individual has ZERO GEDCOM SOUR citations.',
            })
        elif rec['user_tree_only']:
            secondary_tree_only_regressions.append({
                'xref': x, 'name': rec['name'], 'sources': rec['resolved_sources'],
                'detail': 'ORIGINAL ACT GATE: Newly added individual is cited SOLELY to a secondary/crowdsourced tree (NosOrigines/WikiTree/Ancestry Tree/etc.); consult the original act (acte original) before upgrading beyond Grade C/D!',
            })

    for x in sorted(old_ids - new_ids):
        rec = s_old['indis'][x]
        removed_indis.append({'xref': x, 'name': rec['name']})

    for x in sorted(old_ids & new_ids):
        o = s_old['indis'][x]
        n = s_new['indis'][x]
        changes = {}
        for fld in ('name', 'birt_raw', 'birt_place', 'deat_raw', 'deat_place', 'source_count'):
            if o[fld] != n[fld]:
                changes[fld] = {'old': o[fld], 'new': n[fld]}
        if changes:
            modified_indis.append({'xref': x, 'name': n['name'], 'changes': changes})
        if n['source_count'] < o['source_count']:
            dropped_source_regressions.append({
                'xref': x, 'name': n['name'],
                'old_source_count': o['source_count'], 'new_source_count': n['source_count'],
                'detail': f'CITATION REGRESSION: {n["name"]} ({x}) LOST {o["source_count"] - n["source_count"]} SOUR citation(s)!',
            })
        if n['user_tree_only'] and not o['user_tree_only']:
            secondary_tree_only_regressions.append({
                'xref': x, 'name': n['name'], 'sources': n['resolved_sources'],
                'detail': 'ORIGINAL ACT GATE: Citation regressed to secondary/crowdsourced tree only!',
            })

    # Family edge diffs & new unsourced parent->child bottlenecks
    old_fams, new_fams = s_old['fams'], s_new['fams']
    added_fams = sorted(set(new_fams) - set(old_fams))
    removed_fams = sorted(set(old_fams) - set(new_fams))
    new_unsourced_family_links = []
    for fx in added_fams:
        f = new_fams[fx]
        if f['source_count'] == 0:
            new_unsourced_family_links.append({
                'family_xref': fx,
                'parents': [p for p in (f['husb'], f['wife']) if p],
                'children': f['chil'],
                'detail': f'Newly added FAM {fx} links parents->children with ZERO family SOUR citations.',
            })
    for fx in sorted(set(old_fams) & set(new_fams)):
        if new_fams[fx]['source_count'] < old_fams[fx]['source_count']:
            dropped_source_regressions.append({
                'family_xref': fx,
                'old_source_count': old_fams[fx]['source_count'],
                'new_source_count': new_fams[fx]['source_count'],
                'detail': f'CITATION REGRESSION: FAM {fx} lost SOUR citation(s).',
            })

    new_bio_regressions = [v for k, v in s_new['bio'].items() if k not in s_old['bio']]
    resolved_bio_fixes = [v for k, v in s_old['bio'].items() if k not in s_new['bio']]
    new_privacy_regressions = [v for k, v in s_new['privacy'].items() if k not in s_old['privacy']]

    critical_count = len(dropped_source_regressions) + len(new_bio_regressions) + len(new_privacy_regressions)
    warn_count = len(unsourced_new_additions) + len(secondary_tree_only_regressions) + len(new_unsourced_family_links)
    if critical_count > 0:
        gate_status = 'FAIL_CRITICAL_REGRESSIONS'
    elif warn_count > 0:
        gate_status = 'WARN_UNVERIFIED_OR_SECONDARY_ADDITIONS'
    else:
        gate_status = 'PASS_CLEAN_GPS_DIFF'

    # Build Two-Tier Agent Review Brief (Sonnet/Flash Hygiene + Opus/Pro Directional Strategy)
    tier1_hygiene = []
    for item in new_privacy_regressions:
        tier1_hygiene.append(f"[PRIVACY BLOCKER] Mask or verify death for {item['name']} ({item['xref']}): {item['detail']}")
    for item in new_bio_regressions:
        tier1_hygiene.append(f"[BIO BLOCKER] Fix impossible chronology on {item['name']} ({item['xref']}): {item['detail']}")
    for item in dropped_source_regressions:
        tier1_hygiene.append(f"[CITATION REGRESSION] Restore dropped SOUR tag(s): {item['detail']}")
    for item in secondary_tree_only_regressions:
        tier1_hygiene.append(f"[ACTE ORIGINAL GATE] Replace secondary-tree-only citation on {item['name']} ({item['xref']}) ({', '.join(item['sources'])}) with primary original act image.")
    for item in unsourced_new_additions:
        tier1_hygiene.append(f"[MISSING SOUR] Attach Evidence Explained SOUR record to newly added {item['name']} ({item['xref']}).")
    if not tier1_hygiene:
        tier1_hygiene.append('PASS: No hygiene, privacy, chronological, or citation regressions detected in this GEDCOM diff.')

    tier2_directional = []
    for fl in new_unsourced_family_links:
        tier2_directional.append(
            f"Verify parent-child bridge in {fl['family_xref']} (parents={fl['parents']}, children={fl['children']}) "
            "using TWO independent primary record classes (e.g., original parish baptism/marriage act + census/notarial/probate record)."
        )
    for item in secondary_tree_only_regressions:
        tier2_directional.append(
            f"Deep Primary Verification Target: {item['name']} ({item['xref']}) currently leans only on {', '.join(item['sources'])}. "
            "If Quebec/French-Canadian, hand off to human for original acte via FREE BAnQ card (PRDH-IGD) or SGVQ (~$50 CAD/yr -> GénéalogieQuébec/Drouin + BMS2000). "
            "If US/UK/European, pull official state death/birth cert or parish scan before advancing upstream."
        )
    if not tier2_directional:
        tier2_directional.append('Run `gedcom-bottlenecks` on the updated GEDCOM to select the highest-leverage upstream ancestor for the next deep research cycle.')

    out: dict[str, Any] = {
        'tool': 'gedcom-diff-review',
        'status': 'DETERMINISTIC_VERIFIED',
        'review_gate_status': gate_status,
        'old_source': old_label,
        'new_source': new_label,
        'diff_summary': {
            'old_individuals': len(old_ids),
            'new_individuals': len(new_ids),
            'added_individuals_count': len(added_indis),
            'removed_individuals_count': len(removed_indis),
            'modified_individuals_count': len(modified_indis),
            'added_families_count': len(added_fams),
            'removed_families_count': len(removed_fams),
            'critical_regressions_count': critical_count,
            'unverified_or_secondary_warnings_count': warn_count,
            'biological_issues_resolved_count': len(resolved_bio_fixes),
        },
        'entity_changes': {
            'added_individuals': added_indis,
            'removed_individuals': removed_indis,
            'modified_individuals': modified_indis,
            'added_families': added_fams,
            'removed_families': removed_fams,
        },
        'regression_gates': {
            'dropped_source_regressions': dropped_source_regressions,
            'secondary_tree_only_regressions': secondary_tree_only_regressions,
            'unsourced_new_additions': unsourced_new_additions,
            'new_unsourced_family_links': new_unsourced_family_links,
            'new_biological_regressions': new_bio_regressions,
            'resolved_biological_fixes': resolved_bio_fixes,
            'new_privacy_regressions': new_privacy_regressions,
        },
        'two_tier_agent_review_brief': {
            'tier_1_fast_hygiene_review_sonnet_or_flash': tier1_hygiene,
            'tier_2_deep_directional_strategy_opus_or_pro': tier2_directional,
            'human_in_the_loop_archive_rule': (
                'AI agents CANNOT access paywalled or society-gated primary archives (e.g., GénéalogieQuébec/Drouin, BMS2000, '
                'PRDH-IGD, Ancestry, Newspapers.com, Fold3, or Radware/WAF-protected BAnQ/LAC). When a line needs an original act '
                'behind a paywall or library card, stop and hand off exact search parameters to the human researcher — never substitute a user tree!'
            ),
        },
    }
    if args.demo:
        out['demo_notice'] = (
            'SYNTHETIC DEMO DIFF — v1->v2 plants 1 primary-sourced addition (@I3@), 1 dropped SOUR regression (@I1@), '
            '1 NosOrigines-only secondary-tree + death-before-birth error (@I4@), 1 unmasked 1995 living leak (@I5@), and 1 unsourced FAM link (@F2@).'
        )
    return out


GLOBAL_FREE_HANDOFF_REGIONS: dict[str, dict[str, Any]] = {
    'us': {
        'label': 'United States (All 50 States + DC + Territories)',
        'step_1_free_live_cli_tools': [
            'us_vital_census_cli.py mo-death-certs (LIVE MO 1910-1975 official Death Cert PDFs)',
            'us_vital_census_cli.py ga-vital-certs (LIVE GA 1919-1943 Death Cert JPEGs, Marriages, Colonial Wills)',
            'us_vital_census_cli.py reclaim-the-records (LIVE 69 FOIA collections: MD & ID actual certs + 16+ state indexes)',
            'us_vital_census_cli.py census1950 + iiif-download + pdf-bsearch (LIVE NARA 1950 Census + O(log N) state index OCR)',
            'newspaper_mining_cli.py loc-chronam + open-oni-news (PA/GA/NE) + ohio-memory-news (LIVE 20M+ US newspaper pages + OCR + IIIF crops)',
            'military_records_cli.py va-master-and-wwi-ny + state-military-archives + nara-search (LIVE 7M+ VA Master Index + GA/AL/NARA)',
            'open_archives_cli.py state-digital-hubs (LIVE MA/GA/IL/MO/SC free state hubs!) + wikitree-source-leads + ia-address',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'FamilySearch.org (100% FREE account): US Federal Censuses 1790-1950, Full-Text Search (2B+ unindexed deeds, probate & wills!), Freedmen\'s Bureau, WWI/WWII drafts, state vital microfilms.',
            'FREE State Official Portals (human browser): NYC Municipal Archives (13.3M B/M/D scans), PA PHMC Birth/Death Indexes, Utah Death Certs, West Virginia Vital Research Records, Arizona Birth/Death PDFs, Michiganology, Washington Digital Archives, FamilySearch Free State Collections.',
            'BLM GLO Records (glorecords.blm.gov): FREE original Federal Land Patents & Homestead records.',
            'USGenWeb & County Volunteer Projects + Reclaim The Records (archive.org): FREE public-domain transcriptions & FOIA scans.',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE US Public Library Card: Grants $0 in-branch (and often remote!) access to Ancestry Library Edition, HeritageQuest Online, Fold3 Library Edition, NewsBank / America\'s GenealogyBank, Newspapers.com Library, and ProQuest Historical Newspapers!',
            'FREE FamilySearch Affiliate Libraries & Centers (6,000+ free locations worldwide): Unlocks restricted original vital, probate, and parish microfilms at $0 cost.',
            'FREE Interlibrary Loan (ILL): Borrow county histories, state archive microfilms, and out-of-print genealogies from state libraries for $0.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Distinguish PRIMARY vs SECONDARY fields on Death Certificates (death date/cause = Primary; parents\' names & birthplaces = Secondary informant memory — ALWAYS verify informant name!).',
            '2. Verify original handwritten census image (never trust OCR indexes — check street address, immigration year, citizenship AL/PA/NA, 1900/1910 children born/living, 1940 circled-X informant).',
            '3. Check loose county probate packets, deeds (grantor/grantee + dower release), and FAN-club neighbors/witnesses — not just index abstracts.',
            '4. Cross-check at least TWO independent primary record classes (e.g., vital cert + census/probate/draft card) before upgrading to GPS Grade A/B.',
        ],
        'optional_paid_or_society_last_resort': 'ONLY if free state portals + free library Ancestry/Fold3/NewsBank + FamilySearch Affiliate Library fail: state non-certified vital copy ($5-$25, e.g., PA State Archives $5), SSA Form SS-5 FOIA, or state genealogical societies (NEHGS, NYG&B, GSP, OGS).',
    },
    'canada-quebec': {
        'label': 'Canada — Quebec / New France (1608–Present)',
        'step_1_free_live_cli_tools': [
            'open_archives_cli.py wikitree-source-leads / acadian_quebec_cajun_cli.py wikitree-source-leads (LIVE WikiTree primary-citation pointer extraction -> PRDH, Fichier Origine, BAnQ, FamilySearch)',
            'acadian_quebec_cajun_cli.py resolve-dit-and-anglicization + nara-franco-american (LIVE St. Albans M1464 border crossings + 88 dit-clusters & 76 calques)',
            'acadian_quebec_cajun_cli.py ia-acadian-quebec + wikidata-new-france + europeana-acadian-france',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'FamilySearch.org (100% FREE): "Quebec, Catholic Parish Registers, 1621-1979" — millions of ORIGINAL handwritten parish register scans free to browse by parish & year!',
            'BAnQ Numérique / Advitam (banq.qc.ca — 100% FREE in human browser): Original civil greffes parish registers, notarial contrats de mariage, inventaires après décès, and seigneurial aveux!',
            'Fichier Origine (fichierorigine.com — 100% FREE worldwide): Peer-reviewed European origin dossiers & French baptismal acts of New France pioneers (FQSG).',
            'Library and Archives Canada / BAC (bac-lac.gc.ca — 100% FREE in human browser): Canadian censuses (1851-1931), WWI CEF dossiers (RG 150), and immigration rolls.',
            'NosOrigines (nosorigines.qc.ca) & WikiTree: FREE secondary starting hypotheses ONLY — NEVER cite as proof without reading the acte original!',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE BAnQ Quebec Library Card (banq.qc.ca — $0 for Quebec residents!): Grants FREE remote access to PRDH-IGD (1621-1849 complete New France parish reconstitution) AND Genealogy databases at BAnQ!',
            'FREE Municipal Public Libraries in Quebec & Canada: Many branches provide free in-library access to GénéalogieQuébec, PRDH, Ancestry Library, and BMS2000.',
            'FREE FamilySearch Affiliate Libraries: Unlock restricted Quebec Catholic & non-Catholic parish microfilms at $0.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Read the handwritten ACTE ORIGINAL (baptême/mariage/sépulture) — record exact parish, register year, act number (B./M./S.), and act date vs. event date.',
            '2. Record full name + dit-alias AND mother\'s MAIDEN surname (Quebec Catholic registers ALWAYS record women under their birth surname!).',
            '3. Note whether parents are living or deceased ("feu/défunt"), residences, godparents (parrain/marraine), witnesses (témoins), and signatures vs. "ont déclaré ne savoir signer".',
            '4. Inspect Catholic dispenses de consanguinité (3e/4e degré) and BAnQ notarial contrats de mariage; cross-reference at least TWO independent primary acts (croiser vos sources)!',
        ],
        'optional_paid_or_society_last_resort': 'ONLY if you want faster indexed searching or hit a gap outside free FamilySearch/BAnQ: local societies like Société généalogique virtuelle du Québec (SGVQ, ~$50 CAD/yr bundling GénéalogieQuébec/Drouin, BMS2000 & MyHeritage) directly support local archivists — never required for free primary research!',
    },
    'canada-other': {
        'label': 'Canada — Maritimes, Ontario, Prairies, BC & Territories',
        'step_1_free_live_cli_tools': [
            'commonwealth_cli.py ia-commonwealth + uk-gazette-commonwealth + wikidata-commonwealth + privacy-window',
            'acadian_quebec_cajun_cli.py nara-franco-american (St. Albans M1464/M1461 border crossings & Red River RG 75)',
            'open_archives_cli.py wikitree-source-leads (extracts PANB, NS Archives, LAC & Ontario RG 80 pointers)',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Library and Archives Canada (bac-lac.gc.ca — 100% FREE in browser): 1851-1931 Censuses (1901/1911 give exact birthdates!), 620k+ WWI CEF dossiers (RG 150), RG 15 Métis Scrip affidavits, British Home Children.',
            'Provincial Archives of New Brunswick (PANB RS141) & Nova Scotia Archives (archives.novascotia.ca): 100% FREE online civil birth/marriage/death scans!',
            'Royal BC Museum Archives, Manitoba Vital Stats Index, Peel\'s Prairie Provinces & Canadiana.ca (CRKN): 100% FREE digitized primary records & newspapers.',
            'FamilySearch.org (100% FREE): Ontario Civil Registration (RG 80, 1869+), county land/probate microfilms.',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE Canadian Public Library Card (Toronto PL, Ottawa PL, Vancouver PL, Calgary PL, Halifax PL, etc.): Unlocks Ancestry Library Edition, ProQuest Historical Canadian Newspapers (Globe & Mail, Toronto Star), and local directories for $0!',
            'FREE FamilySearch Affiliate Libraries unlock restricted Ontario & provincial microfilms.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Cross-check 1901 & 1911 Canadian Censuses (exact birth day/month/year + immigration year!) against provincial civil B/M/D scans.',
            '2. Watch for circular Canada<->US migration across St. Albans (M1464) & Detroit/Port Huron (M1478) manifests.',
            '3. Check WWI CEF Attestation Papers (front AND back!) for exact birth parish, next of kin, and physical description.',
            '4. Cross-check at least TWO independent primary records before upgrading to GPS Grade A/B.',
        ],
        'optional_paid_or_society_last_resort': 'ONLY if free LAC/PANB/NS/FamilySearch/library access is insufficient: provincial societies (OGS Ontario, MGS, SGS, BGS) or provincial archive copy orders.',
    },
    'uk': {
        'label': 'United Kingdom (England, Wales, Scotland, Channel Islands & Isle of Man)',
        'step_1_free_live_cli_tools': [
            'uk_genealogy_cli.py old-bailey (LIVE 203k+ 1674-1913 trials + scan links) + uk-gazette (LIVE 1665+ London/Edinburgh/Belfast) + dnb-search + gro-decode',
            'open_archives_cli.py wellcome (Bills of Mortality/hospital registers) + wikitree-source-leads + open-library',
            'celtic_britain_cli.py decode-celtic-names + highland-clearance-and-mining-bridge',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'FreeUKGEN (100% FREE open-source volunteer projects!): FreeBMD (freebmd.org.uk — 300M+ England & Wales civil B/M/D indexes 1837-1992), FreeREG (freereg.org.uk — original parish baptisms/marriages/burials!), FreeCEN (freecen.org.uk — 1841-1891 censuses!).',
            'GRO England & Wales Online Index (gro.gov.uk — FREE account): Reveals mother\'s maiden surnames back to 1837 (74 years earlier than FreeBMD!) and exact age at death back to 1837!',
            'National Library of Wales (library.wales — 100% FREE): Digitized pre-1858 Welsh probate wills & Welsh Newspapers Online!',
            'NLS Scotland (digital.nls.uk — 100% FREE): 700+ Scottish Post Office Directories (1773-1911), historic OS maps, and Data Foundry.',
            'Online Parish Clerks (Cornwall OPC, Lancashire OPC, Dorset OPC, Sussex OPC, Wiltshire OPC — 100% FREE volunteer original transcriptions!) & FamilySearch UK parish/census microfilms.',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE UK Public Library Card: Nearly every UK county/borough library gives FREE in-library access to Ancestry Library Edition, Findmypast, AND the British Newspaper Archive (BNA)!',
            'FREE National Archives (Kew) & Regional Record Offices: Free on-site access to original PCC wills, WO/ADM military rolls, and local parish registers.',
            'FREE FamilySearch Centers/Affiliate Libraries unlock restricted UK Bishop\'s Transcripts and parish microfilms.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Remember UK 1841 Census age-rounding rule (ages >=15 rounded DOWN to nearest multiple of 5!) and pre-1752 Lady Day double-dating (Scotland switched Jan 1 in 1600; England/Wales in 1752!).',
            '2. Never rely on a FreeBMD/GRO index line alone for parents — verify via original parish baptism/marriage scan (FreeREG/OPC/FamilySearch), census cluster, or certificate.',
            '3. Record father\'s occupation, street/parish residence, marriage witnesses (often siblings/in-laws!), and signature vs. "X mark".',
            '4. Cross-check civil/parish entries against probate calendars, UK Gazettes, and 1851-1911 censuses (exact birth parish!).',
        ],
        'optional_paid_or_society_last_resort': 'ONLY when free FreeREG/OPC/FamilySearch/library portals lack the scan: GRO £3 instant digital PDFs (England & Wales), ScotlandsPeople pay-per-view credits (Scotland statutory & OPR originals), or county Family History Societies.',
    },
    'ireland': {
        'label': 'Ireland (All 32 Counties — Republic & Northern Ireland)',
        'step_1_free_live_cli_tools': [
            'ulster_scots_cli.py proni-wills (LIVE PRONI Will Calendars) + irish-deeds (LIVE 1708-1929 Registry of Deeds fire survivor!) + historic-graves + igp-scan',
            'irish_all32_cli.py historicgraves + uk-gazette-ireland + ia-irish + wikidata-irish-places + decode-irish-hierarchy',
            'open_archives_cli.py wikitree-source-leads',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'IrishGenealogy.ie (100% FREE official government scans!): Original civil Birth (1864+), Marriage (1845+ Prot / 1864+ all), and Death (1864+) register images!',
            'National Library of Ireland Catholic Parish Registers (registers.nli.ie — 100% FREE!): Original pre-1880 Catholic parish microfilm scans for all 32 counties!',
            'National Archives of Ireland (census.nationalarchives.ie — 100% FREE!): Complete 1901 & 1911 Census images, Tithe Applotment Books, Soldiers\' Wills, and 1908 Old Age Pension 1841/1851 Census Search Forms!',
            'AskAboutIreland (askaboutireland.ie — 100% FREE): Complete Griffith\'s Valuation (1847-1864) + mapped townland boundaries!',
            'PRONI eCatalogue & Valuation Revision Books (nidirect.gov.uk — FREE) + Registry of Deeds Index Project (irishdeedsindex.net — FREE volunteer project!) + IGP-Web + HistoricGraves.com!',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE Irish & Northern Irish Public Libraries (Libraries NI, Dublin City Library, etc.): Free in-branch access to Irish Newspaper Archive, Findmypast, and Ancestry!',
            'FREE FamilySearch Affiliate Libraries: Unlock filmed Registry of Deeds memorial volumes (1708-1929) & Petty Sessions order books at $0!',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Lock the exact 6-level hierarchy: Townland -> Civil Parish -> Catholic Parish -> Barony -> Poor Law Union (Registration District) -> County!',
            '2. Always read the ORIGINAL scan on IrishGenealogy.ie or registers.nli.ie — check townland of residence, father\'s occupation, mother\'s maiden surname, informant/witnesses, and baptism sponsors (godparents)!',
            '3. Bridge the 1922 Four Courts fire via 1901/1911 censuses + 1908 Old Age Pension forms + Griffith\'s Valuation + Valuation Revision Books + Registry of Deeds + PRONI Will Calendars.',
            '4. Cross-check at least TWO independent sources (never merge homonyms sharing only a county name like "Cork" or "Tyrone").',
        ],
        'optional_paid_or_society_last_resort': 'ONLY for unindexed pre-1864 Northern/local church transcripts missing from NLI/FamilySearch: GRONI pay-per-view credits (post-1922 NI), RootsIreland (county heritage centers), or Ulster Historical Foundation.',
    },
    'france-belgium': {
        'label': 'France, Belgium (Wallonia & Flanders) & Romandy',
        'step_1_free_live_cli_tools': [
            'francophone_cli.py insee-deaths (LIVE 27M+ 1970-present French deaths w/ exact birth commune!) + communes + idref-authorities + republican-date',
            'benelux_cli.py benelux-places + delpher-sru + europeana-benelux',
            'open_archives_cli.py wikitree-source-leads + openarch',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'French Archives départementales & municipales (100% FREE public right in France!): Nearly all 101 French departments publish ORIGINAL digitized état civil (1792-1920+), registres paroissiaux (1500s-1792), Tables décennales, censuses, and Series 1 R Registres matricules militaires completely FREE online!',
            'Base Léonore (Legion of Honour dossiers — birth certs & service records) & Mémoire des Hommes (WWI/WWII/Napoleonic soldiers) — 100% FREE!',
            'Belgian State Archives (agatha.arch.be — 100% FREE account!): Original digitized Belgian civil & parish registers!',
            'Geneanet (free basic search) & FamilySearch Belgium/France: Use free indexes ONLY to locate exact commune + year + act number, then open the FREE original scan at the Archives départementales or agatha.arch.be!',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE French Municipal & Departmental Reading Rooms (Archives départementales): Free on-site access to notarial minutes (contrats de mariage, inventaires après décès) and Tables des Successions et Absences (3 Q).',
            'FREE Mairie (Town Hall) requests: French citizens/descendants can request public-domain (>75/100 yr) acte intégral copies free by mail/online.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Read the full ACTE ORIGINAL (not a table décennale or Geneanet index!) — record exact commune, date (convert Republican An I-An XIV via republican-date), parents\' ages/professions/residences, and witnesses (témoins).',
            '2. ALWAYS inspect MENTIONS MARGINALES (margin notes added after 1897 for marriages and after 1945 for deaths — one birth act can reveal the entire life timeline!).',
            '3. Check Tables décennales (10-year indexes) first to locate the exact date, then jump straight to that date in the free departmental register.',
            '4. Cross-check birth + marriage (names deceased parents\' death dates!) + recensement (census) + registre matricule (1 R).',
        ],
        'optional_paid_or_society_last_resort': 'ONLY if an index saves time in unindexed 17th-c. parishes: local French cercles généalogiques (FFG / GeneaBank), Filae, or Geneanet Premium — NEVER required because original French/Belgian scans are FREE online!',
    },
    'dach': {
        'label': 'Germany, Austria, Switzerland (DACH) & Former Eastern Territories',
        'step_1_free_live_cli_tools': [
            'dach_archives_cli.py matricula (LIVE Matricula Online Catholic parish books!) + wikisource-bio + gnd-gazetteer + dnb-ofb + foko-lookup + kurrent-variants',
            'paleography_dates_cli.py feast-day (incl. 1700-1775 German Protestant Easter quirk in 1724/1744!) + batch-htr-manifest',
            'open_archives_cli.py wikitree-source-leads + openarch (Rhineland border)',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Matricula Online (data.matricula-online.eu — 100% FREE!): Millions of ORIGINAL Catholic Kirchenbücher scans across Germany, Austria, Poland, Luxembourg, Bosnia & Serbia!',
            'CompGen / Verein für Computergenealogie (genealogy.net — 100% FREE volunteer open-data!): Ortsfamilienbücher (OFB), GOV Historic Gazetteer, FOKO (1.28M surname-town links), WWI Verlustlisten (8.5M entries!), and DES address-book transcriptions!',
            'FREE German State Archives online: LAGIS Hessen (Standesamt civil scans!), Landesarchiv Baden-Württemberg, Arcinsys (Lower Saxony/Hesse), Landesarchiv NRW (DFG-Viewer), Berlin Landesarchiv (via Ancestry/free index crosswalks), and Polish Szukaj w Archiwach (for Silesia/Pomerania/Prussia!).',
            'FREE Austrian ANNO (newspapers), DÖW & Swiss Cantonal Archives (Bern, Zurich, Basel, Vaud, Geneva free scans!).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Affiliate Libraries: Unlock thousands of restricted German/Austrian/Swiss civil & church microfilms (especially Protestant parishes & Standesamt civil registers) at $0!',
            'FREE German & Swiss Municipal Archives / Standesamt inquiries for open records past PStG cutoffs (110 yr births / 80 yr marriages / 30 yr deaths).',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Read original Kurrentschrift/Latin hand directly (watch u-Bogen vs n/e, long-s, feminine -in suffix like "Müllerin", and Antiqua switches for surnames).',
            '2. Convert liturgical feast dates (e.g., "14. p. Trin." — watch the 1724 & 1744 German Protestant 1-week Easter offset!) and double-check Standesamt vs. Kirchenbuch dates.',
            '3. Record Taufpaten (godparents/sponsors — crucial for separating same-name villagers!), house numbers (Hausnummer), confession, and marginal death/marriage annotations.',
            '4. Cross-check Ortsfamilienbücher (secondary compilations!) against original Matricula/Standesamt/FamilySearch scans before grading Tier A.',
        ],
        'optional_paid_or_society_last_resort': 'ONLY for Protestant German Kirchenbücher not filmed on FamilySearch or free state portals: Archion.de (time-limited pass) or regional DAGV societies.',
    },
    'italy': {
        'label': 'Italy (Peninsula, Sicily, Sardinia & Pre-1861 States)',
        'step_1_free_live_cli_tools': [
            'italian_archives_cli.py salerno (LIVE >548k Liste di Leva) + cosenza (LIVE PosterCosenza) + messina + surname-triangulate (Cognomix commune micro-geolocation!)',
            'open_archives_cli.py wikitree-source-leads + europeana',
            'us_vital_census_cli.py census1950 + mo-death-certs + ga-vital-certs (Emigrant-Sibling Bridge to lock exact Italian comune!)',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Portale Antenati (antenati.cultura.gov.it — 100% FREE official Italian State Archives in human browser!): Millions of ORIGINAL Stato Civile (Nati, Matrimoni, Morti, Allegati/Processetti) scans back to 1809/1820! (Cloud IPs get HTTP 403; humans browse completely FREE.)',
            'FamilySearch.org (100% FREE): Massive Italian Stato Civile (Tribunale & State Archive) collections (1809-1940s) + Full-Text Search!',
            'ItalianParishRecords.org (100% FREE volunteer directory) & Provincial Archivi di Stato conscription portals (Salerno, Cosenza, Messina, Udine, Venice, etc.).',
            'Free PEC / email requests directly to Italian Comuni (Ufficio di Stato Civile) & Archivi di Stato for post-1865 acts not yet online.',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Centers & Affiliate Libraries: Unlock locked Italian Tribunale microfilms (1866-1940s) completely FREE!',
            'FREE US/Canadian/Argentine public library cards unlock ship manifests & naturalization records naming the exact Italian comune and frazione.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Read BOTH the front act AND the side MARGIN NOTES (annotazioni marginali — birth acts routinely record the exact date, place, and spouse of marriage AND death decades later!).',
            '2. Always pull Matrimoni ALLEGATI / PROCESSETTI (marriage packets!) — they bundle copies of bride/groom birth acts PLUS parents\' and grandparents\' death acts spanning 3 generations!',
            '3. Note the mother\'s MAIDEN surname (Italian civil acts ALWAYS keep women\'s birth surnames!), exact street/frazione, father\'s age & occupation, and pre-1865 renamed comuni (e.g., Castania -> Castell\'Umberto).',
            '4. Cross-check US/emigrant dates (remember death-cert/SS-5 month conflicts!) directly against the Italian Nati act and Liste di Leva.',
        ],
        'optional_paid_or_society_last_resort': 'Almost ALL Italian civil records are 100% FREE on Antenati, FamilySearch, and State Archives — paid services are rarely needed unless hiring an on-site researcher for unfilmed pre-1809 parish registers.',
    },
    'benelux': {
        'label': 'Netherlands, Flanders & Luxembourg (+ Dutch Colonial Corridors)',
        'step_1_free_live_cli_tools': [
            'open_archives_cli.py openarch (LIVE 260M+ OpenArchieven.nl DTB & civil records!) + wikitree-source-leads',
            'benelux_cli.py delpher-sru (LIVE 100M+ KB Delpher historic newspapers + :ocr!) + benelux-places + dutch-name-analyze',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'OpenArchieven.nl & WieWasWie.nl (100% FREE search): Direct links to original scans at Dutch regional/municipal archives!',
            'Regional Dutch & Flemish Archives (100% FREE original scans!): Stadsarchief Amsterdam, Nationaal Archief (Den Haag — incl. Suriname/Indies Slavenregisters & VOC!), Zeeuws Archief, BHIC, Groninger Archieven, Gelders Archief, Archieven.nl.',
            'KB Delpher (delpher.nl — 100% FREE): 100M+ historic Dutch, Indies & Suriname newspapers (familieberichten!) and books.',
            'FamilySearch Netherlands & Belgium (100% FREE): Huwelijksbijlagen (marriage supplements — goldmine 3-generation packets!) and Bevolkingsregisters (population registers!).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Affiliate Libraries unlock restricted Dutch Huwelijksbijlagen & Belgian civil microfilms at $0.',
            'FREE municipal/regional reading rooms provide Bevolkingsregisters & Notarieel Archief scans.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Always follow OpenArchieven/WieWasWie links to the ORIGINAL scan (Burgerlijke Stand 1811+ or DTB Doop/Trouwen/Begraven pre-1811).',
            '2. Pull HUWELIJKSBIJLAGEN (marriage supplements) and BEVOLKINGSREGISTERS (household registers tracking every address move & child!).',
            '3. Respect pre-1811 patronymic shifts & tussenvoegsels (van, de, van der) and reject the 1811 "Napoleonic protest surname" myth.',
            '4. Respect Dutch 100/75/50 privacy windows and cross-check KB Delpher familieberichten against civil acts.',
        ],
        'optional_paid_or_society_last_resort': 'Almost ALL Dutch/Benelux archives are 100% FREE online; CBG Persoonskaarten (post-1938 deceased individuals) charge a small statutory fee only when ordering post-1938 cards.',
    },
    'nordics': {
        'label': 'Nordic Countries (Sweden, Norway, Denmark, Finland & Iceland)',
        'step_1_free_live_cli_tools': [
            'nordic_archives_cli.py digitalarkivet-no (LIVE National Archives of Norway censuses 1801-1920 & church books!) + riksarkivet-se (LIVE Swedish National Archives CC0!) + nb-no + libris-se + ksamsok-se + nordic-name-shift',
            'arctic_finnic_cli.py riksarkivet-finnic-sami + nb-no-sami-kven + karelian-evacuee-router + finnic-surname-fennicization',
            'newspaper_mining_cli.py nb-no-newspapers (LIVE 3.9M+ Norwegian newspapers) + open_archives_cli.py wikitree-source-leads',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Sweden Riksarkivet (sok.riksarkivet.se — 100% FREE since 2018!): Original digitized kyrkböcker (birth/marriage/death), husförhörslängder (household examination rolls tracking EVERY move!), bouppteckningar (estate inventories), and censuses!',
            'Norway Digitalarkivet (digitalarkivet.no — 100% FREE!): Original digitized kirkebøker, 1801-1920 censuses, emigration protocols, and probate registers (skifteprotokoller)!',
            'Denmark Rigsarkivet Arkivalieronline (sa.dk — 100% FREE!): Complete original Danish & Danish West Indies kirkebøger, censuses, and probate extracts!',
            'Finland Kansallisarkisto Astia (astia.narc.fi — 100% FREE!) + HisKi (hiski.genealogia.fi — FREE volunteer parish index!) + Katiha (Ceded Karelia evacuees!).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE National Library of Norway (nb.no) & Swedish/Danish/Finnish public libraries: Thousands of digitized bygdebøker (local farm histories) and newspapers free online or via Nordic library cards!',
            'FREE FamilySearch Affiliate Libraries unlock restricted Nordic microfilms & US Scandinavian-American parish records.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Track families across HUSFÖRHÖRSLÄNGDER / RIPPIKIRJAT (household examination books!) — always follow the "moved from / moved to" (inflyttad/utflyttad) page references!',
            '2. Never assume a fixed surname before ~1880-1900: separate patronymics (-son/-dotter/-sen/-datter), farm names (gårdsnavn/talonnimi), and Swedish soldier names (soldatnamn)!',
            '3. Check bouppteckningar / skifteprotokoller (probate inventories) — they list every living heir, married daughters\' husbands, and emigrated children in America!',
            '4. Cross-check HisKi / secondary bygdebøker directly against the FREE original scanned church book page (Riksarkivet / Digitalarkivet / sa.dk / Astia)!',
        ],
        'optional_paid_or_society_last_resort': 'Almost ALL official Nordic national archives are 100% FREE online; optional paid color scans (ArkivDigital in Sweden, SSHY/FFHA in Finland) are purely convenience upgrades, never required!',
    },
    'central-east-europe': {
        'label': 'Poland, Czechia, Slovakia, Ukraine, Hungary, Romania & Baltics',
        'step_1_free_live_cli_tools': [
            'central_euro_cli.py matricula + wikidata-placenames + kramerius-cz + archive-gazetteers + partition-router + decode-vital-terms',
            'east_slavic_baltic_cli.py wikidata-slavic-baltic + europeana-baltic-slavic + decode-slavic-baltic-names + convert-julian-east-slavic',
            'carpathian_danube_cli.py matricula-danube + wikidata-carpathian + decode-danube-names + convert-carpathian-dates',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Poland Szukaj w Archiwach (szukajwarchiwach.gov.pl — 100% FREE!) + Geneteka / PTG (geneteka.genealodzy.pl — 100% FREE volunteer index linking straight to free original scans!) + AGAD Warsaw (Eastern Galicia/Bug River!).',
            'Czech Republic Regional Archives (100% FREE original matriky!): ActaPublica (Brno/Moravia), Porta fontium (Plzeň), DigiArchiv (Třeboň), AHMP (Prague), Zámrsk, Opava — zero paywall!',
            'Estonia Saaga (ra.ee/dgs — FREE account), Latvia Raduraksti (raduraksti.arhivi.lv — FREE), Lithuania ePaveldas, FamilySearch Ukraine/Slovakia/Hungary/Romania free civil & church microfilms!',
            'Matricula Online (free Catholic scans for Silesia, Burgenland, Vojvodina/Subotica) & OpenList / Pamyat Naroda (post-Soviet).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Centers & Affiliate Libraries: Essential $0 route to unlock restricted Polish, Slovak, Hungarian, Romanian, and Ukrainian filmed metrical books!',
            'FREE Polish/Czech/Baltic regional volunteer societies (PTG, BaSIA, Poznan Project, PomGenBaza, Lubgens) publish millions of free indexed records.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Fix historical sovereignty & script first (Austrian Latin/German, Prussian German, Russian Cyrillic post-1868 in Congress Poland, Hungarian SURNAME-first & -né married-woman rule!).',
            '2. Convert Julian Old Style vs. Gregorian dates accurately by country/regime (Russia/Ukraine 1918, Romania/Serbia 1919, Greece 1923).',
            '3. Read the ORIGINAL scanned akt/metrika (not just Geneteka/index line) for house number, parents\' ages, mother\'s maiden surname, witnesses, and marginalia.',
            '4. Cross-check Revision Lists (Revizskie skazki), Books of Residents (Księgi ludności), and church registers across at least TWO sources.',
        ],
        'optional_paid_or_society_last_resort': 'Almost ALL Polish, Czech, Baltic, and FamilySearch Central/Eastern European scans are 100% FREE; archive copy fees apply only when ordering unfilmed volumes directly from state archives.',
    },
    'iberia-latam': {
        'label': 'Spain, Portugal, Brazil, Mexico, Caribbean & Latin America',
        'step_1_free_live_cli_tools': [
            'iberian_cli.py pt-geo + wikidata-iberia + europeana-iberia + arquivo-pt + decode-iberian-manuscript + route-iberia',
            'latam_deep_subgroups_cli.py ibge-brazil + inegi-mexico + nara-latam-border + decode-casta-and-orthography + decode-dispensa-and-padron',
            'hispanic_latam_cli.py parse-dual-surname + decode-br-matricula + cnj-processo + br-orthography',
            'caribbean_creole_cli.py delpher-dutch-caribbean + uk-gazette-caribbean + nara-caribbean-panama',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Portugal Tombo.pt + Digitarq (Arquivos Distritais) + Azores CCA + Madeira ABM (100% FREE!): Original digitized parish baptisms, marriages, deaths, and Passaportes!',
            'Spain PARES (pares.mcu.es — 100% FREE!): Pasajeros a Indias, Catastro de Ensenada, royal/military/notarial archives + Hemeroteca Digital BNE.',
            'FamilySearch.org (100% FREE!): Massive digitized Mexico (Registro Civil 1859+ & Catholic parishes), Brazil (Cartórios & parishes), Peru/Bolivia/Colombia/Argentina/Chile/Puerto Rico/Cuba original images + Full-Text Search!',
            'Brazil Hemeroteca Digital (bndigital.bn.gov.br — FREE), Arquivo Nacional SIAN (FREE!), Argentina CEMLA (free passenger search), Danish Rigsarkivet sa.dk (free USVI 1835-1911 censuses), French ANOM (free Antilles 1848).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Affiliate Libraries: Unlock locked Spanish, Mexican, Brazilian, and Latin American parish/civil microfilms for $0!',
            'FREE Municipal/State Archives (Arquivo Público Estadual in Brazil, AGN Mexico, AGI Seville) publish digitized immigrant ship lists & land grants.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Leverage the 4-grandparent Catholic baptism & Informaciones Matrimoniales / Dispensas de Consanguinidad — one original marriage file often proves 3-4 generations!',
            '2. Never mix up Spanish dual-surname order (Paterno + Materno) vs. Luso-Brazilian order (Materno + Paterno) — and remember Latin 7bre/8bre/9bre/Xbre = Sept/Oct/Nov/Dec!',
            '3. Check BOTH Libros de Españoles AND Libros de Indios/Castas/Pardos/Esclavos in pre-1824 colonial parishes; verify OCR written numbers (sessenta vs setenta) directly on the scan.',
            '4. Reject fake commercial "Sephardic surname lists" and verify every link across TWO independent original acts.',
        ],
        'optional_paid_or_society_last_resort': 'Almost ALL Iberian & Latin American archival scans are 100% FREE on Tombo.pt, PARES, SIAN, and FamilySearch; statutory cartório fees apply only for modern Inteiro Teor certificates.',
    },
    'australia-nz': {
        'label': 'Australia & New Zealand',
        'step_1_free_live_cli_tools': [
            'commonwealth_cli.py qld-archives (LIVE QLD Wills, Immigrants, Convicts, Inquests!) + ia-commonwealth + uk-gazette-commonwealth + digitalnz + privacy-window',
            'forced_labor_genealogy_cli.py qld-convicts-indenture (LIVE HO 11 123k+ convict rows!) + old-bailey-transportation',
            'pacific_islander_cli.py qsa-south-sea-islanders + nara-pacific + wikidata-pacific',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'National Archives of Australia (recordsearch.naa.gov.au — 100% FREE!): 376k+ 100%-digitized WWI AIF service files (B2455), WWII files, immigration & naturalization files!',
            'Trove (trove.nla.gov.au — 100% FREE in browser!): Australia\'s extraordinary digitized historic newspapers (1803-1954+), gazettes, and books!',
            'Papers Past (paperspast.natlib.govt.nz — 100% FREE!) + NZ BDM Historical Search (bdmhistoricalrecords.dia.govt.nz — FREE!) + Auckland Museum Online Cenotaph (FREE!).',
            'State Archives & FREE Historical BDM Indexes: Queensland BDM & QSA Open Data, NSW Registry BDM index, Public Record Office Victoria (PROV free digitized wills/probate!), Libraries Tasmania (FREE Convict Conduct Registers & Names Index!).',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE Australian State Library Card (SLNSW, SLV, SLQ, SLSA, SLWA, Libraries Tasmania) & NZ Public Libraries: Grants FREE remote/in-library access to Ancestry Library Edition, Findmypast, British Newspaper Archive, and Gale/ProQuest historical newspapers!',
            'FREE FamilySearch Affiliate Libraries unlock restricted Australian/NZ/UK microfilms at $0.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Cross-check Trove / Papers Past funeral & death notices (often naming siblings & UK/Irish origin parish!) directly against state BDM indexes, PROV digitized wills, and NAA B2455 military files.',
            '2. Check Australian Electoral Rolls (track exact street addresses & adult children!) and Tasmania Names Index / Convict Indents (exact native place & physical marks!).',
            '3. Respect state BDM privacy cutoffs (`commonwealth_cli.py privacy-window`) and Māori Whakapapa / Aboriginal Stolen Generations (Link-Up / AIATSIS) cultural protocols.',
            '4. Corroborate at least TWO independent primary records before upgrading to GPS Grade A/B.',
        ],
        'optional_paid_or_society_last_resort': 'Almost all Australian/NZ newspapers, military files, Tasmanian convicts, and Victorian wills are 100% FREE; state BDM transcript agents or SAG/NZSG are optional only for unindexed post-1856 state certificates.',
    },
    'jewish-holocaust': {
        'label': 'Global Jewish Heritage (Ashkenazi, Sephardi, Mizrahi, Caucasus/Persian) & Holocaust Tracing',
        'step_1_free_live_cli_tools': [
            'jewish_archives_cli.py doew (LIVE Austria DÖW) + holocaust-cz (LIVE Terezín/Bohemia) + cdec (LIVE Italy/Libya/Rhodes) + openarch-nl + dm-soundex + reunify-plan',
            'ashkenazi_pale_cli.py kramerius-cz + shtetl-exonyms + ia-yizkor-pale + kinnui-and-dm',
            'sephardic_mizrahi_cli.py aiu-search (LIVE Paris AIU!) + cdec-mediterranean + expand-sephardic-names',
            'caucasus_persian_jewish_cli.py 7dorim-graves (LIVE 9,307 Iranian Jewish graves!) + sfira-epigraphy (LIVE Caucasus!) + convert-dates',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'Yad Vashem Central Database of Shoah Victims\' Names (5M+ names — 100% FREE!): Read BOTH archival lists AND Pages of Testimony (check submitter name/relationship for living-relative leads!).',
            'Arolsen Archives (collections.arolsen-archives.org — 100% FREE!) + FREE Arolsen Formal Inquiry Service (essential because millions of files are not yet name-indexed online!).',
            'Routes to Roots Foundation (rtrfoundation.org — 100% FREE): Town-by-town surviving metrical-book inventory across Poland, Ukraine, Belarus, Lithuania & Moldova!',
            'JRI-Poland Legacy (legacy.jri-poland.org), LitvakSIG All Lithuania Database, Gesher Galicia, JewishGen free search, Szukaj w Archiwach, AGAD Fond 300, Joods Monument (NL), Mémorial de la Shoah (FR), USHMM — ALL 100% FREE to search!',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE Humanitarian Tracing Bureaus for Family Reunification: Arolsen Child Search Branch, ICRC Restoring Family Links, Magen David Adom, DRK Suchdienst, JDC & HIAS archives — zero charge!',
            'FREE Public Libraries & FamilySearch Affiliate Libraries unlock Yizkor books, US/UK passenger manifests, naturalization petitions, and locked Eastern European metrical films.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Never treat a Yad Vashem Page of Testimony or Yizkor book necrology as an official civil death certificate — cross-check against wartime transport lists, Arolsen, and surviving metrical books!',
            '2. Always obtain the ORIGINAL metrical act image (Szukaj w Archiwach / AGAD / FamilySearch) after hitting a JRI-Poland/LitvakSIG index entry — check parents\' ages, house number, witnesses, and delayed registrations.',
            '3. Separate Ashkenazi (D-M Soundex, Shem HaKodesh/Kinnui, deceased-grandparent naming) from Sephardic/Mizrahi (living-grandparent naming, AIU, CDEC, Ottoman/Maghreb archives) and Soviet "Tat"/"Iranian" traps.',
            '4. Corroborate Hebrew gravestone inscriptions (father\'s patronymic!) against civil/community registers.',
        ],
        'optional_paid_or_society_last_resort': 'Core Holocaust, Routes to Roots, Yad Vashem, Arolsen, JRI-Poland Legacy, LitvakSIG, and Polish state scans are 100% FREE; modest donations to volunteer SIGs or archive copy orders apply only for unfilmed regional holdings.',
    },
    'asia-africa-mena': {
        'label': 'Asia, Pacific Islands, Middle East, North Africa & Sub-Saharan Africa',
        'step_1_free_live_cli_tools': [
            'japanese_korean_cli.py japan-search (LIVE 30M+ items!) + nara-wra-internment + convert-jp-kr-era',
            'chinese_huaqiao_cli.py nara-chinese-exclusion (LIVE 9,700+ RG 85 files!) + dialect-romanize + chinese-era-convert',
            'indian_archives_cli.py fibis (LIVE 2M+ British India!) + suriname (LIVE 34k+ Hindostani!) + south_asian_subgroups_cli.py',
            'se_asian_cli.py delpher-indies (LIVE Dutch East Indies press + :ocr!) + nara-se-asia',
            'arab_mena_cli.py + caucasus_armenian_cli.py + turkic_iranian_ca_cli.py + sub_saharan_african_cli.py + pacific_islander_cli.py',
        ],
        'step_2_free_official_and_volunteer_original_archives': [
            'FamilySearch.org (100% FREE): Digitized Chinese Jiapu/Zupu clan books, Taiwanese 1905-1945 Hukou, Philippines Spanish parishes, South Africa DRC parishes & MOOC Estates, Ottoman Nüfus (Palestine 4496121), Indian Panda Bahi microfilms, Pacific mission books!',
            'French ANOM (anom.archivesnationales.culture.gouv.fr — 100% FREE!): Algeria, Indochina, West/Equatorial Africa (AOF/AEF), French Polynesia & Antilles colonial registers.',
            'NLA Fiji Girmitiya Emigration Passes (60,965 travelers), South Africa eGGSA & NAAIRS, Hawaiʻi Papakilo & Ulukau Nupepa, Houshamadyan (Armenian), Official UK Gazettes (colonial notices) — ALL 100% FREE!',
            'Official Free Mediated Reunification Bureaus: South Korea NCRC (unified adoption hub since July 2025), ICRC Restoring Family Links, UNHCR, Link-Up Australia.',
        ],
        'step_3_free_public_library_and_affiliate_tricks': [
            'FREE FamilySearch Centers & Affiliate Libraries: Critical $0 route for restricted Chinese Jiapu, Indian Panda Bahi, Filipino Spanish parish, and African/Pacific microfilms!',
            'FREE National/University Libraries (Shanghai Library Jiapu, National Library of Thailand cremation volumes, NDL Japan, SOAS/mission archives, MARC Guam) provide free on-site or digitized access.',
        ],
        'step_4_original_act_verification_checklist': [
            '1. Respect regional naming & calendar rules FIRST (Chinese dialect/clan-village, Korean Bon-gwan, Japanese Honseki/Muko-yoshi, Thai 1913 Surname Act, Filipino 1849 Clavería Decree, Ethiopian 7-gen patronymic, Arabic Nasab, Hijri/Shamsi/Rumi/Buddhist/Imperial calendars!).',
            '2. Bridge colonial/diaspora records (NARA Exclusion/WRA, UK Gazettes, ANOM, KB Delpher, Fiji/Suriname passes) back to exact ancestral village/district/parish before querying local archives.',
            '3. Separate elder oral testimony into firsthand vs. heard-told vs. guess buckets; respect Indigenous/Pacific/Tribal sovereignty and living-person consent firewalls.',
            '4. Cross-check compiled clan books (Jiapu, Jokbo, oral pedigrees) against independent civil, gravestone, census, or immigration records.',
        ],
        'optional_paid_or_society_last_resort': 'Almost all foundational digitized diaspora, colonial, and FamilySearch collections are 100% FREE; local civil registry copy fees apply only when direct descendants request closed modern household registers (e.g., Japanese Koseki, Korean Jejeok, Thai Tabien Baan).',
    },
}


def cmd_free_research_handoff(args: argparse.Namespace) -> dict[str, Any]:
    """Global Zero-Cost / Free-First research router & Original-Act verification checklist across 15 regions."""
    reg = (args.region or 'all').strip().lower()
    if reg != 'all' and reg not in GLOBAL_FREE_HANDOFF_REGIONS:
        raise ValueError(f'Unknown --region {args.region!r}')

    selected = GLOBAL_FREE_HANDOFF_REGIONS if reg == 'all' else {reg: GLOBAL_FREE_HANDOFF_REGIONS[reg]}
    ymin, ymax = args.year_min, args.year_max
    span = f'{ymin}-{ymax}' if (ymin and ymax) else (f'{ymin}+' if ymin else (f'<={ymax}' if ymax else 'any'))

    return {
        'tool': 'free-research-handoff',
        'status': 'DETERMINISTIC_VERIFIED',
        'philosophy': 'FREE-FIRST, OPEN-SOURCE, ZERO-PAYWALL-REQUIRED — exhaust $0 open APIs, $0 official/volunteer original-act portals, $0 public library cards, and $0 FamilySearch Affiliate Libraries before EVER considering a paid subscription!',
        'target': {
            'region': reg,
            'ancestor': (args.ancestor or '').strip() or None,
            'place': (args.place or '').strip() or None,
            'year_window': span,
        },
        'regions_covered_count': len(GLOBAL_FREE_HANDOFF_REGIONS),
        'returned_regions_count': len(selected),
        'regions': selected,
        'free_open_source_software_stack': [
            {'tool': 'Genealogy Agent Skills (Apache-2.0)', 'url': 'https://github.com/ItIsCuthNotCup/genealogy-agent-skills', 'cost': '$0', 'use': '62 GPS skills & 61 zero-dependency Python 3.10+ CLIs for live open archives, forensic math, HTR manifests & GEDCOM auditing.'},
            {'tool': 'Gramps (GPL-2.0)', 'url': 'https://gramps-project.org/', 'cost': '$0', 'use': 'Full offline open-source desktop & web genealogy manager with rigorous GPS source/citation/event/place modeling.'},
            {'tool': 'Webtrees (GPL-3.0)', 'url': 'https://www.webtrees.net/', 'cost': '$0', 'use': 'Open-source self-hosted collaborative GEDCOM web application with strict living-privacy controls.'},
            {'tool': 'Kraken + eScriptorium & Stanford CHURRO / Qwen-VL', 'url': 'https://kraken.re/ | https://github.com/stanford-oval/Churro', 'cost': '$0 local', 'use': 'Open-source / open-weight historical handwriting recognition (HTR) for parish registers, Kurrentschrift, RTL & cursive scans.'},
            {'tool': 'Splink (MIT)', 'url': 'https://github.com/moj-analytical-services/splink', 'cost': '$0', 'use': 'Open-source Fellegi-Sunter probabilistic record linkage across large census and vital datasets.'},
            {'tool': 'Reclaim The Records & FreeUKGEN (Public Domain / Open Data)', 'url': 'https://www.reclaimtherecords.org/ | https://www.freeukgenealogy.org.uk/', 'cost': '$0', 'use': 'Open FOIA & volunteer efforts liberating millions of official vital/parish/census records into the free public domain.'},
        ],
        'universal_zero_cost_rules': [
            '1. NEVER pay for a commercial subscription until you have exhausted (a) free live CLIs, (b) free government/volunteer original-act archives, (c) your FREE local public library card (unlocking Ancestry/Fold3/NewsBank/Findmypast/PRDH!), and (d) your nearest FREE FamilySearch Affiliate Library/Center.',
            '2. NEVER cite secondary collaborative trees (NosOrigines, WikiTree, Ancestry Member Trees, MyHeritage Smart Matches, FamilySearch Tree, Geneanet) as proof — use them ONLY to harvest exact primary-archive pointers, then inspect the ORIGINAL ACT!',
            '3. Cross-check EVERY genealogical link across at least TWO independent primary sources before grading GPS Tier A/B.',
            '4. Never bypass CAPTCHAs, WAFs, or login walls — hand off browser-only free official portals transparently to the human researcher.',
        ],
    }


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == 'classify-evidence':
            data = cmd_classify_evidence(args)
        elif args.command == 'format-citation':
            data = cmd_format_citation(args)
        elif args.command == 'gedcom-inspect':
            data = cmd_gedcom_inspect(args)
        elif args.command == 'research-log':
            data = cmd_research_log(args)
        elif args.command == 'hash-artifacts':
            data = cmd_hash_artifacts(args)
        elif args.command == 'collision-risk':
            data = cmd_collision_risk(args)
        elif args.command == 'gedcom-bottlenecks':
            data = cmd_gedcom_bottlenecks(args)
        elif args.command == 'verify-gedcom-privacy':
            data = cmd_verify_gedcom_privacy(args)
        elif args.command == 'gedcom-diff-review':
            data = cmd_gedcom_diff_review(args)
        elif args.command == 'free-research-handoff':
            data = cmd_free_research_handoff(args)
        else:
            sys.exit(1)
        exit_code = int(data.pop('_exit_code', 0)) if isinstance(data, dict) else 0
        emit_output(data, args.output)
        if exit_code != 0:
            sys.exit(exit_code)
    except Exception as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
