#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Latin American, Caribbean & Hispanic genealogy.

Subcommands:
  parse-dual-surname   Parse Spanish or Portuguese/Brazilian dual surnames & emit US-record search traps
  route-country        Route Mexico, PR/Cuba/DR, Brazil, Argentina/Uruguay/Chile, Andes/Central America, or Converso audit
  decode-br-matricula  Decode a 32-digit Brazilian CNJ Civil Registration Matrícula (Provimento CNJ 149/2023 Art. 473)
  cnj-processo         Build or validate a Brazilian CNJ Resolution 65/2008 unified case number (ISO 7064 Mod 97-10)
  br-orthography       Generate ranked archaic Portuguese/Brazilian paleographic variants, wildcards, and accent-free regex

Methodological inspiration for the Brazilian CNJ/orthography workflows includes
the MIT-licensed genealogia-brasil project (github.com/jotage0410/genealogia-brasil).
"""

import argparse
import itertools
import json
import os
import re
import unicodedata

PARTICLES = {'de', 'del', 'la', 'las', 'los', 'y', 'e', 'da', 'das', 'do', 'dos', 'san', 'santa'}

BR_MATRICULA_BOOK_TYPES = {
    '1': 'Birth (Livro A / Nascimento)',
    '2': 'Civil Marriage (Livro B / Casamento)',
    '3': 'Religious Marriage with Civil Effect (Livro B Auxiliar)',
    '4': 'Death (Livro C / Óbito)',
    '5': 'Stillbirth (Livro C Auxiliar / Natimorto)',
    '6': 'Marriage Banns (Livro D / Proclamas)',
    '7': 'Other Acts — Emancipation/Interdiction/etc. (Livro E / Outros)',
}

CNJ_JUSTICE_BRANCHES = {
    '1': 'Supremo Tribunal Federal (STF)',
    '2': 'Conselho Nacional de Justiça (CNJ)',
    '3': 'Superior Tribunal de Justiça (STJ)',
    '4': 'Justiça Federal (Federal Courts)',
    '5': 'Justiça do Trabalho (Labor Courts)',
    '6': 'Justiça Eleitoral (Electoral Courts)',
    '7': 'Justiça Militar da União (Federal Military Courts)',
    '8': 'Justiça Estadual (State Courts — probate inventories, civil & family actions)',
    '9': 'Justiça Militar Estadual (State Military Courts)',
}

# Ordered longest-first archaic Portuguese/Brazilian clerk & OCR substitution rules
BR_ORTHO_RULES = [
    (r'aes$|ais$', ['aes', 'ais']),
    (r'ao$|am$', ['ao', 'am', 'an']),
    (r'es$|ez$', ['es', 'ez', 'is']),
    (r'ph|ff|f', ['f', 'ph', 'ff']),
    (r'th|tt|ct|t', ['t', 'th', 'tt', 'ct']),
    (r'ch', ['ch', 'x', 'c']),
    (r'qu', ['qu', 'cu', 'gu', 'co']),
    (r'ss|ç|c(?=[eiy])|s|z', ['s', 'z', 'ss', 'c']),
    (r'cc|c|k|q', ['c', 'cc', 'k', 'q', 'g']),
    (r'g(?=[eiy])|j', ['g', 'j', 'i']),
    (r'g', ['g', 'q', 'c']),
    (r'x', ['x', 'ch', 's']),
    (r'll|l', ['l', 'll', 'r']),
    (r'rr|r', ['r', 'rr', 'l']),
    (r'nn|n', ['n', 'nn', 'm']),
    (r'mm|m', ['m', 'mm', 'n']),
    (r'pp|p', ['p', 'pp']),
    (r'dd|d', ['d', 'dd']),
    (r'y|i', ['i', 'y', 'e']),
    (r'e', ['e', 'i']),
    (r'o', ['o', 'u']),
    (r'v|w', ['v', 'w', 'u', 'b']),
    (r'u', ['u', 'o', 'v']),
    (r'b', ['b', 'v']),
    (r'h', ['h', '']),
]


def tokenize_name_units(full_name: str) -> list[str]:
    raw_tokens = [t for t in re.split(r'\s+', full_name.strip()) if t]
    units = []
    buf = []
    for tok in raw_tokens:
        if tok.lower() in PARTICLES:
            buf.append(tok)
        else:
            if buf:
                units.append(' '.join(buf + [tok]))
                buf = []
            else:
                units.append(tok)
    if buf:
        units.append(' '.join(buf))
    return units


def cmd_parse_dual(args):
    units = tokenize_name_units(args.full_name)
    trad = args.tradition.lower()
    if len(units) < 2:
        return {'input': args.full_name, 'error': 'Provide at least a given name and surname.'}

    married_husband = ''
    # Detect married Spanish form "... de [Husband]" when >= 4 units and last unit starts with "de "
    if trad == 'spanish' and len(units) >= 4 and units[-1].lower().startswith('de ') and not units[-1].lower().startswith('de la '):
        married_husband = units[-1][3:].strip()
        core = units[:-1]
    else:
        core = units

    if len(core) >= 3:
        s1, s2 = core[-2], core[-1]
        given = ' '.join(core[:-2])
    else:
        given, s1, s2 = core[0], core[1], ''

    if trad == 'spanish':
        paternal = s1
        maternal = s2
    else:  # portuguese/brazilian
        paternal = s2 or s1
        maternal = s1 if s2 else ''

    us_variants = []
    if given and paternal:
        us_variants.append(f'{given} {paternal}')
    if given and maternal:
        us_variants.append(f'{given} {maternal}  (TRAP: US clerk indexed under last token!)')
    if given and paternal and maternal:
        us_variants.append(f'{given} {paternal}-{maternal}')
        us_variants.append(f'{given} {paternal} {maternal}')
    if married_husband:
        us_variants.append(f'{given} {married_husband}  (married form)')

    return {
        'input_name': args.full_name,
        'naming_tradition': trad,
        'given_names': given,
        'paternal_surname': paternal,
        'maternal_maiden_surname': maternal,
        'married_husband_surname_hint': married_husband,
        'us_census_and_index_search_variants': us_variants,
        'tip': (
            'In Spanish records, paternal surname comes FIRST and maternal maiden surname SECOND; '
            'in Portuguese/Brazilian records, maternal surname usually precedes paternal surname. '
            'Always search US records under BOTH surnames!'
        ),
    }


def cmd_decode_br_matricula(args):
    digits = re.sub(r'\D', '', args.matricula)
    if len(digits) != 32:
        return {
            'input': args.matricula,
            'valid_structure': False,
            'error': f'Brazilian CNJ Matrícula must contain exactly 32 digits (got {len(digits)}).',
        }
    service_code = digits[8:10]
    if service_code != '55':
        return {
            'input': args.matricula,
            'valid_structure': False,
            'error': f'Positions 9-10 must be "55" for Civil Registration (got "{service_code}"). Check transcription.',
        }
    book_type_code = digits[14]
    if book_type_code not in BR_MATRICULA_BOOK_TYPES:
        return {
            'input': args.matricula,
            'valid_structure': False,
            'error': f'Unknown civil registry book type digit "{book_type_code}" (expected 1-7).',
        }

    acervo_code = digits[6:8]
    is_own = acervo_code == '01'
    formatted = (
        f'{digits[0:6]} {acervo_code} {service_code} {digits[10:14]} '
        f'{book_type_code} {digits[15:20]} {digits[20:23]} {digits[23:30]} {digits[30:32]}'
    )
    return {
        'valid_structure': True,
        'formatted_matricula': formatted,
        'standard': 'Provimento CNJ 149/2023, Art. 473 (32-digit Brazilian Civil Registration Matrícula)',
        'cns_cartorio_code': digits[0:6],
        'acervo_code': acervo_code,
        'acervo_origin': (
            'Own cartório archive (acervo próprio)'
            if is_own
            else f'Absorbed/incorporated cartório archive ({acervo_code}) — check CNJ Justiça Aberta for custodian!'
        ),
        'service_code': service_code,
        'registration_year': int(digits[10:14]),
        'book_type_code': book_type_code,
        'book_type': BR_MATRICULA_BOOK_TYPES[book_type_code],
        'book_livro': int(digits[15:20]),
        'page_folha': int(digits[20:23]),
        'term_termo': int(digits[23:30]),
        'check_digits_parsed': digits[30:32],
        'check_digits_note': 'Parsed for reference only (not rejected on DV mismatch so legacy/edge certificates still decode).',
        'lookup_tools': [
            'https://transparencia.registrocivil.org.br/cartorios (look up CNS code)',
            'https://www.cnj.jus.br/corregedoriacnj/justica-aberta/ (find custodian of absorbed acervo)',
            'https://www.registrocivil.org.br (request Inteiro Teor certificate)',
        ],
        'privacy_warning': 'A living person\'s matrícula is sensitive personal data (LGPD). NEVER publish living people\'s matrículas.',
    }


def _cnj_mod97_dd(seq: int, year: int, branch: int, court: int, unit: int) -> int:
    body = f'{seq:07d}{year:04d}{branch}{court:02d}{unit:04d}00'
    return 98 - (int(body) % 97)


def _format_cnj(seq: int, dd: int, year: int, branch: int, court: int, unit: int) -> str:
    return f'{seq:07d}-{dd:02d}.{year:04d}.{branch}.{court:02d}.{unit:04d}'


def cmd_cnj_processo(args):
    if args.number:
        m = re.fullmatch(
            r'(\d{7})-?(\d{2})\.?(\d{4})\.?(\d)\.?(\d{2})\.?(\d{4})',
            args.number.strip(),
        )
        if not m:
            return {
                'mode': 'validate',
                'input': args.number,
                'valid_format': False,
                'error': 'Expected CNJ Resolution 65/2008 format NNNNNNN-DD.AAAA.J.TR.OOOO (20 digits).',
            }
        seq, dd, year, branch, court, unit = (int(g) for g in m.groups())
        expected_dd = _cnj_mod97_dd(seq, year, branch, court, unit)
        corrected = _format_cnj(seq, expected_dd, year, branch, court, unit)
        return {
            'mode': 'validate',
            'input': args.number.strip(),
            'valid_format': True,
            'check_digit_valid': dd == expected_dd,
            'given_check_digit': f'{dd:02d}',
            'expected_check_digit': f'{expected_dd:02d}',
            'canonical_number': corrected,
            'components': {
                'sequence_NNNNNNN': f'{seq:07d}',
                'filing_year_AAAA': year,
                'justice_branch_J': str(branch),
                'justice_branch_name': CNJ_JUSTICE_BRANCHES.get(str(branch), 'Unknown justice branch'),
                'court_TR': f'{court:02d}',
                'origin_unit_OOOO': f'{unit:04d}',
            },
            'standard': 'Resolução CNJ 65/2008 (ISO 7064 Mod 97-10)',
        }

    # Build mode
    required = [args.seq, args.year, args.branch, args.court, args.unit]
    if any(v is None for v in required):
        return {
            'mode': 'build',
            'error': 'Provide either --number to validate OR all five parts: --seq --year --branch --court --unit.',
        }
    seq, year, branch, court, unit = (int(args.seq), int(args.year), int(args.branch), int(args.court), int(args.unit))
    if not (0 <= seq <= 9999999 and 1000 <= year <= 9999 and 1 <= branch <= 9 and 0 <= court <= 99 and 0 <= unit <= 9999):
        return {'mode': 'build', 'error': 'One or more numeric components are out of valid CNJ Resolution 65/2008 ranges.'}
    dd = _cnj_mod97_dd(seq, year, branch, court, unit)
    return {
        'mode': 'build',
        'cnj_number': _format_cnj(seq, dd, year, branch, court, unit),
        'check_digit_DD': f'{dd:02d}',
        'justice_branch_name': CNJ_JUSTICE_BRANCHES.get(str(branch), 'Unknown justice branch'),
        'standard': 'Resolução CNJ 65/2008 (ISO 7064 Mod 97-10)',
        'tip': 'Check the state/federal court portal with this number to see parties, dates, and whether case files were archived or eliminated before paying for a file pull.',
    }


def _strip_accents_keep_cedilla(text: str) -> str:
    out = []
    for ch in text.lower():
        if ch == 'ç':
            out.append('ç')
            continue
        out.extend(c for c in unicodedata.normalize('NFD', ch) if not unicodedata.combining(c))
    return ''.join(out)


def _segment_br_name(name: str) -> list[tuple[str, list[str]]]:
    clean = _strip_accents_keep_cedilla(name.strip())
    i, segs = 0, []
    while i < len(clean):
        for pat, repls in BR_ORTHO_RULES:
            m = re.compile(pat).match(clean, i)
            if m and m.group():
                cur = 'c' if m.group() == 'ç' else m.group()
                # Avoid generating doubled consonants at index 0
                filtered = [t for t in repls if t != cur and (i > 0 or len(t) < 2 or t[0] != t[1])]
                segs.append((cur, filtered))
                i = m.end()
                break
        else:
            segs.append((clean[i], []))
            i += 1
    return segs


def _br_segment_weight(seg: str) -> int:
    if seg in ('s', 'ss', 'z', 'c', 'es', 'ez', 'aes', 'ais', 'i', 'y', 'ph', 'th'):
        return 0
    return 2 if seg in ('e', 'o', 'u') else 1


def generate_br_orthography(name: str, include_double: bool = False, limit: int = 40) -> dict:
    segs = _segment_br_name(name)
    base = [tok for tok, _ in segs]
    base_str = ''.join(base)
    seen = {base_str}
    ranked_single = sorted(
        ((rank, idx, repl) for idx, (_, repls) in enumerate(segs) for rank, repl in enumerate(repls)),
        key=lambda x: (x[0] + _br_segment_weight(base[x[1]]), x[1]),
    )
    edit_groups = [[(idx, repl)] for _, idx, repl in ranked_single]
    if include_double:
        top_single = [(idx, repl) for rank, idx, repl in ranked_single if rank == 0]
        edit_groups.extend(
            [list(pair) for pair in itertools.combinations(top_single, 2) if pair[0][0] != pair[1][0]]
        )

    variants = []
    for edits in edit_groups:
        cand_list = list(base)
        for idx, repl in edits:
            cand_list[idx] = repl
        cand = ''.join(cand_list)
        if cand and cand not in seen:
            seen.add(cand)
            variants.append(cand.capitalize())

    wildcards = []
    for idx, (cur, repls) in enumerate(segs):
        if not repls or idx == 0:
            continue
        sym = '?' if all(len(t) == len(cur) for t in repls[:2]) else '*'
        wc = ''.join(sym if j == idx else tok for j, (tok, _) in enumerate(segs))
        if len(re.sub(r'[?*]', '', wc)) >= 3 and wc.capitalize() not in wildcards:
            wildcards.append(wc.capitalize())

    regex_parts = []
    for cur, repls in segs:
        if not repls:
            regex_parts.append(re.escape(cur))
        else:
            opts = [re.escape(x) for x in [cur, *repls] if x]
            optional = '?' if '' in repls else ''
            regex_parts.append('(?:' + '|'.join(opts) + ')' + optional)
    regex_str = ''.join(regex_parts)

    return {
        'input_name': name.strip(),
        'normalized_base': base_str.capitalize(),
        'include_double_swaps': include_double,
        'variant_count_total': len(variants),
        'variants': variants[:limit],
        'wildcards': wildcards,
        'accent_free_regex': regex_str,
        'search_tips': [
            'Also try the surname in the given-name field (frequent indexing inversion).',
            'Search both with and without particles ("de", "da", "dos", "d\'").',
            'For 19th-century parish/civil records, try first name + parents\' names with surname left blank.',
        ],
    }


def cmd_br_orthography(args):
    return generate_br_orthography(args.name, include_double=args.double, limit=args.max)


COUNTRY_ROUTES = {
    'mexico': {
        'title': 'Mexico & US–Mexico Borderlands',
        'archives': [
            {'name': 'Mexican Registro Civil (1859+, nationwide ~1867+ — digitized free on FamilySearch)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': '1930 Mexican National Census (FamilySearch)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Catholic Bautismos & Informaciones Matrimoniales (1500s–1900s — name all 4 grandparents!)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'NARA US–Mexico Border Crossings (1895–1964) & Bracero Program (1942–64)', 'url': 'https://www.archives.gov/', 'status': 'DOCUMENTED'},
        ],
    },
    'puerto-rico-cuba-dr': {
        'title': 'Puerto Rico, Cuba & Dominican Republic',
        'archives': [
            {'name': 'Puerto Rico Registro Civil (1885+) & 1910–1950 US Censuses', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Cuba Registro Civil (1885+), Parish Books, Operation Pedro Pan & Freedom Flights (USCIS A-Files)', 'url': 'https://www.uscis.gov/records/genealogy', 'status': 'DOCUMENTED'},
            {'name': 'Dominican Republic Civil & Parish Registers (+ Sosúa 1940 Jewish colony via JDC)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
    },
    'brazil': {
        'title': 'Brazil (Cartórios, Hemeroteca Digital, Colonial Parishes, Probate & Mass Immigration)',
        'archives': [
            {'name': 'Cartórios de Registro Civil (nationwide 1 Jan 1889; select cities 1874 — digitized free on FamilySearch; always order Inteiro Teor per CNJ Provimento 149/2023 Arts. 113–119)', 'url': 'https://www.registrocivil.org.br/', 'status': 'DOCUMENTED'},
            {'name': 'Portal da Transparência Cartórios & CNJ Justiça Aberta (locate CNS cartório & absorbed registry books)', 'url': 'https://transparencia.registrocivil.org.br/cartorios', 'status': 'DOCUMENTED'},
            {'name': 'Hemeroteca Digital Brasileira (free historic newspapers; CAPTCHA-gated — start via busca por local; progressive collection restoration ongoing as of Dec 2026)', 'url': 'https://memoria.bn.gov.br/hdb/uf.aspx', 'status': 'DOCUMENTED'},
            {'name': 'Diário Oficial da União (appointments, pensions, marriage banns, naturalizations)', 'url': 'https://pesquisa.in.gov.br/imprensa/core/start.action', 'status': 'DOCUMENTED'},
            {'name': 'Museu da Imigração de São Paulo (Hospedaria do Brás 1887+ & Santos ship manifests — Italian/Portuguese/Spanish/Japanese/German/Levantine)', 'url': 'https://acervodigital.museudaimigracao.org.br/', 'status': 'VERIFIED'},
            {'name': 'Arquivo Nacional SIAN & Bases (1875–1987 foreigners, 1808–1842 64k Portuguese arrivals, Rio judiciary "Escravos" & probate)', 'url': 'https://sian.an.gov.br/', 'status': 'DOCUMENTED'},
            {'name': 'State Immigrant Portals (SC 1820–1933, PR, ES imigrantes.es.gov.br, MG siaapm.cultura.mg.gov.br, BA FamilySearch 1928179, Martius-Staden German, Ministry of Justice free Certidão de Naturalização)', 'url': 'https://www.gov.br/pt-br/servicos/obter-certidao-positiva-de-naturalizacao', 'status': 'DOCUMENTED'},
            {'name': 'Projeto Resgate (Lisbon AHU colonial Brazilian papers by captaincy) & Portugal parish hubs (tombo.pt, digitarq.arquivos.pt, nosportugueses.pt)', 'url': 'https://resgate.bn.gov.br/', 'status': 'DOCUMENTED'},
            {'name': 'British Library Endangered Archives (Brazil cartórios/parishes), USP Brasiliana, CBG Links & Memória Estatística do Brasil', 'url': 'https://eap.bl.uk/', 'status': 'DOCUMENTED'},
        ],
    },
    'argentina-uruguay-chile': {
        'title': 'Argentina, Uruguay & Chile (Incl. Dictatorship Disappeared Reunification)',
        'archives': [
            {'name': 'CEMLA Argentina (4M+ arrivals 1800–1960 — CAPTCHA-gated, open in interactive browser!)', 'url': 'https://cemla.com/buscador/', 'status': 'VERIFIED'},
            {'name': '1869 & 1895 Argentine National Censuses + Registro Civil (AR 1886+, UY 1879+, CL 1885+)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'Abuelas de Plaza de Mayo & CONADI / BNDG (1976–1983 Argentine Dictatorship Disappeared Children Reunification)', 'url': 'https://www.abuelas.org.ar/', 'status': 'DOCUMENTED'},
        ],
    },
    'andes-central-america': {
        'title': 'Andes & Central America (Colombia, Peru, Ecuador, Venezuela, Guatemala, El Salvador, Honduras, Nicaragua, Costa Rica, Panama)',
        'archives': [
            {'name': 'FamilySearch Catholic Parish Registers & Dispensas Matrimoniales (1500s–1900s)', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
            {'name': 'PARES Spain (Archivo General de Indias — Pasajeros a Indias & colonial padrones)', 'url': 'https://pares.cultura.gob.es/', 'status': 'DOCUMENTED'},
        ],
    },
    'sephardic-converso-audit': {
        'title': 'Sephardic / Converso Documentary Proof Audit (Anti-Myth Firewall)',
        'firewall': (
            'REJECT viral internet "Sephardic surname lists" — Iberian conversos took standard Christian surnames '
            'shared by millions of Old Christians. Require primary documentary convergence: Inquisition files '
            '(AGN Mexico Ramo Inquisición / PARES / Torre do Tombo Lisbon), Limpieza de Sangre dossiers, or '
            'documented colonial crypto-Jewish lineages.'
        ),
        'archives': [
            {'name': 'PARES Portal de Archivos Españoles (Inquisición & Limpieza de Sangre)', 'url': 'https://pares.cultura.gob.es/', 'status': 'DOCUMENTED'},
            {'name': 'Arquivo Nacional da Torre do Tombo (Lisbon — Portuguese Inquisition trials digitized!)', 'url': 'https://digitarq.arquivos.pt/', 'status': 'DOCUMENTED'},
            {'name': 'AGN Mexico Ramo Inquisición & Monterrey/New Mexico colonial parish dispensations', 'url': 'https://www.familysearch.org/', 'status': 'DOCUMENTED'},
        ],
    },
}


def cmd_route(args):
    out = dict(COUNTRY_ROUTES[args.region])
    out['region'] = args.region
    if args.country:
        out['country_hint'] = args.country
    return out


def main():
    p = argparse.ArgumentParser(description='Latin American, Caribbean & Hispanic genealogy CLI')
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('parse-dual-surname', help='Parse Spanish or Portuguese/Brazilian dual surnames')
    p1.add_argument('--full-name', required=True, dest='full_name')
    p1.add_argument('--tradition', default='spanish', choices=['spanish', 'portuguese'])
    p1.add_argument('--output', required=True)

    p2 = sub.add_parser('route-country', help='Route Latin American, Caribbean & Converso research')
    p2.add_argument('--region', required=True, choices=list(COUNTRY_ROUTES.keys()))
    p2.add_argument('--country', default='')
    p2.add_argument('--output', required=True)

    p3 = sub.add_parser('decode-br-matricula', help='Decode a 32-digit Brazilian CNJ Civil Registration Matrícula')
    p3.add_argument('--matricula', required=True, help='32-digit CNJ matrícula (spaces/hyphens allowed; NEVER pass living people\'s data publicly)')
    p3.add_argument('--output', required=True)

    p4 = sub.add_parser('cnj-processo', help='Build or validate a Brazilian CNJ Resolution 65/2008 unified case number')
    p4.add_argument('--number', default='', help='Existing CNJ number to validate (NNNNNNN-DD.AAAA.J.TR.OOOO)')
    p4.add_argument('--seq', type=int, default=None, help='7-digit sequence number (build mode)')
    p4.add_argument('--year', type=int, default=None, help='4-digit filing year (build mode)')
    p4.add_argument('--branch', type=int, default=None, help='Justice branch J (4=Federal, 5=Labor, 6=Electoral, 8=State)')
    p4.add_argument('--court', type=int, default=None, help='2-digit court/tribunal code TR (build mode)')
    p4.add_argument('--unit', type=int, default=None, help='4-digit originating unit/vara code OOOO (build mode)')
    p4.add_argument('--output', required=True)

    p5 = sub.add_parser('br-orthography', help='Generate ranked archaic Portuguese/Brazilian paleographic variants, wildcards & regex')
    p5.add_argument('--name', required=True, help='Given name or surname to expand')
    p5.add_argument('--double', action='store_true', help='Also generate 2-substitution combinations')
    p5.add_argument('--max', type=int, default=40, help='Maximum variants to include (default 40)')
    p5.add_argument('--output', required=True)

    args = p.parse_args()
    handlers = {
        'parse-dual-surname': cmd_parse_dual,
        'route-country': cmd_route,
        'decode-br-matricula': cmd_decode_br_matricula,
        'cnj-processo': cmd_cnj_processo,
        'br-orthography': cmd_br_orthography,
    }
    result = handlers[args.cmd](args)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Wrote {args.output} ({args.cmd})')


if __name__ == '__main__':
    main()
