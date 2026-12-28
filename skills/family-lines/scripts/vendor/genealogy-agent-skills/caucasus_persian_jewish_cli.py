#!/usr/bin/env python3
# Copyright 2026 Jacob Cuthbertson (@ItsCuthulhu)
# Licensed under the Apache License, Version 2.0 (see LICENSE and NOTICE).
#
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Stdlib-only CLI for Azerbaijani/Mountain Jewish (Juhuro) & Persian/Iranian Jewish genealogy.

Designed specifically for researchers who have already exhausted Soviet WWII/repression
databases (Pamyat Naroda, OBD Memorial, OpenList) and hit a brick wall.

Subcommands:
  7dorim-graves       Live search of 7Dorim Iranian Jewish Cemetery Memorial (9,300+ graves)
  sfira-epigraphy     Live query of SEFER SFIRA Caucasus & Mountain Jewish cemetery epigraphy
  aiu-library         Live query of Paris Alliance Israélite Universelle Digital Library
  ia-persian-caucasus Live Internet Archive search for Caucasus/Persian Jewish primary texts
  convert-dates       Exact Solar Hijri (Shamsi), Lunar Hijri (Qamari), Hebrew, Julian & Gregorian
  expand-names-traps  Soviet Tat/Jew trap, Juhuro Russification, 1925 Reza Shah & Mashhadi Anusim
  route-community     Exhaustive VERIFIED vs DOCUMENTED archival escalation playbooks
"""

from __future__ import annotations

import argparse
import fcntl
import html as html_lib
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Any

LOCK_PATH = '/tmp/caucasus_persian_ratelimit.lock'
MIN_INTERVAL = 1.0
UA = 'Mozilla/5.0 (compatible; GenealogyAgentSkills/2.0; +https://github.com/ItIsCuthNotCup/genealogy-agent-skills)'


def polite_wait() -> None:
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    with open(LOCK_PATH, 'a+', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            raw = f.read().strip()
            last = float(raw) if raw else 0.0
            now = time.time()
            if now - last < MIN_INTERVAL:
                time.sleep(MIN_INTERVAL - (now - last))
            f.seek(0)
            f.truncate()
            f.write(f'{time.time():.6f}')
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def http_get_text(url: str, timeout: int = 25) -> tuple[int, str, str]:
    polite_wait()
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9,fa;q=0.8,ru;q=0.8,fr;q=0.8',
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', errors='replace')
        return resp.status, resp.geturl(), raw


def strip_tags(s: str) -> str:
    s = re.sub(r'<br\s*/?>', ' | ', s, flags=re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', html_lib.unescape(s)).strip()


def normalize_digits(s: str) -> str:
    trans = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
    return s.translate(trans)


# =============================================================================
# 1. Exact 5-Calendar Engine: Shamsi, Qamari, Hebrew, Julian, Gregorian
# =============================================================================

JALALI_BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]

SHAMSI_MONTHS = {
    1: ('Farvardin', 'فروردین'),
    2: ('Ordibehesht', 'اردیبهشت'),
    3: ('Khordad', 'خرداد'),
    4: ('Tir', 'تیر'),
    5: ('Mordad', 'مرداد'),
    6: ('Shahrivar', 'شهریور'),
    7: ('Mehr', 'مهر'),
    8: ('Aban', 'آبان'),
    9: ('Azar', 'آذر'),
    10: ('Dey', 'دی'),
    11: ('Bahman', 'بهمن'),
    12: ('Esfand', 'اسفند'),
}

QAMARI_MONTHS = {
    1: ('Muharram', 'محرم'),
    2: ('Safar', 'صفر'),
    3: ('Rabi al-Awwal', 'ربیع‌الاول'),
    4: ('Rabi al-Thani', 'ربیع‌الثانی'),
    5: ('Jumada al-Ula', 'جمادی‌الاول'),
    6: ('Jumada al-Thani', 'جمادی‌الثانی'),
    7: ('Rajab', 'رجب'),
    8: ('Shaban', 'شعبان'),
    9: ('Ramadan', 'رمضان'),
    10: ('Shawwal', 'شوال'),
    11: ('Dhu al-Qadah', 'ذی‌القعده'),
    12: ('Dhu al-Hijjah', 'ذی‌الحجه'),
}

HEBREW_EPOCH_RD = -1373427  # Rata Die of 1 Tishrei 1 AM (RD 1 = 0001-01-01 Gregorian)
HEBREW_MONTHS = {
    1: 'Nisan', 2: 'Iyar', 3: 'Sivan', 4: 'Tammuz', 5: 'Av', 6: 'Elul',
    7: 'Tishrei', 8: 'Cheshvan', 9: 'Kislev', 10: 'Tevet', 11: 'Shevat',
    12: 'Adar', 13: 'Adar II',
}
HEBREW_MONTH_ALIASES = {
    'nisan': 1, 'nissan': 1,
    'iyar': 2, 'iyyar': 2,
    'sivan': 3, 'siwan': 3,
    'tammuz': 4, 'tamuz': 4,
    'av': 5, 'ab': 5,
    'elul': 6,
    'tishrei': 7, 'tishri': 7,
    'cheshvan': 8, 'heshvan': 8, 'marcheshvan': 8, 'marheshvan': 8, 'kheshvan': 8,
    'kislev': 9,
    'tevet': 10, 'teveth': 10, 'tebet': 10,
    'shevat': 11, 'shvat': 11, 'shebat': 11,
    'adar': 12, 'adar i': 12, 'adar 1': 12, 'adar alef': 12, 'adar aleph': 12, 'adar rishon': 12,
    'adar ii': 13, 'adar 2': 13, 'adar bet': 13, 'adar beth': 13, 'adar sheni': 13, 'veadar': 13, 've-adar': 13,
}

WEEKDAYS_FROM_JDN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def _tdiv(a: int, b: int) -> int:
    """C/JS-style integer division truncating toward zero."""
    return int(a / b)


def gregorian_to_jdn(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - y_adj // 100 + y_adj // 400 - 32045


def jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + (m // 10)
    return year, month, day


def julian_to_jdn(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    y_adj = y + 4800 - a
    m_adj = m + 12 * a - 3
    return d + (153 * m_adj + 2) // 5 + 365 * y_adj + y_adj // 4 - 32083


def jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = d - 4800 + (m // 10)
    return year, month, day


def jdn_to_rd(jdn: int) -> int:
    return jdn - 1721425


def rd_to_jdn(rd: int) -> int:
    return rd + 1721425


def _jalali_cal(jy: int) -> tuple[bool, int, int]:
    if jy < JALALI_BREAKS[0] or jy >= JALALI_BREAKS[-1]:
        raise ValueError(f'Shamsi year {jy} outside supported range ({JALALI_BREAKS[0]}..{JALALI_BREAKS[-1] - 1})')
    gy = jy + 621
    leap_j = -14
    jp = JALALI_BREAKS[0]
    jump = 0
    for jm in JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _tdiv(jump, 33) * 8 + _tdiv(jump % 33, 4)
        jp = jm
    n = jy - jp
    leap_j = leap_j + _tdiv(n, 33) * 8 + _tdiv((n % 33) + 3, 4)
    if (jump % 33) == 4 and (jump - n) == 4:
        leap_j += 1
    leap_g = _tdiv(gy, 4) - _tdiv((_tdiv(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + _tdiv(jump + 4, 33) * 33
    leap = (((n + 1) % 33) - 1) % 4
    if leap == -1:
        leap = 4
    return (leap == 0), gy, march


def is_shamsi_leap(jy: int) -> bool:
    return _jalali_cal(jy)[0]


def shamsi_month_days(jy: int, jm: int) -> int:
    if 1 <= jm <= 6:
        return 31
    if 7 <= jm <= 11:
        return 30
    if jm == 12:
        return 30 if is_shamsi_leap(jy) else 29
    raise ValueError(f'Invalid Shamsi month: {jm}')


def shamsi_to_jdn(jy: int, jm: int, jd: int) -> int:
    if not (1 <= jm <= 12):
        raise ValueError(f'Invalid Shamsi month: {jm}')
    max_d = shamsi_month_days(jy, jm)
    if not (1 <= jd <= max_d):
        raise ValueError(f'Invalid Shamsi day {jd} for {jy:04d}-{jm:02d} (max {max_d})')
    _, gy, march = _jalali_cal(jy)
    return gregorian_to_jdn(gy, 3, march) + (jm - 1) * 31 - _tdiv(jm, 7) * (jm - 7) + jd - 1


def jdn_to_shamsi(jdn: int) -> tuple[int, int, int]:
    gy, _, _ = jdn_to_gregorian(jdn)
    jy = gy - 621
    _, _, march = _jalali_cal(jy)
    jdn1f = gregorian_to_jdn(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            return jy, 1 + _tdiv(k, 31), (k % 31) + 1
        k -= 186
    else:
        jy -= 1
        k += 179
        if is_shamsi_leap(jy):
            k += 1
    return jy, 7 + _tdiv(k, 30), (k % 30) + 1


# Islamic Lunar Hijri (Qamari) — Standard Tabular 30-year cycle (ISLAMIC_EPOCH_JDN = 1948440 = 622-07-16 Julian / 622-07-19 Greg)
ISLAMIC_EPOCH_RD = 227015  # Dershowitz-Reingold RD for 1 Muharram 1 AH (622-07-16 Julian)


def is_qamari_leap(iy: int) -> bool:
    return ((11 * iy + 14) % 30) < 11


def qamari_month_days(iy: int, im: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Qamari month: {im}')
    if im % 2 == 1:
        return 30
    if im == 12 and is_qamari_leap(iy):
        return 30
    return 29


def qamari_to_jdn(iy: int, im: int, iday: int) -> int:
    if not (1 <= im <= 12):
        raise ValueError(f'Invalid Qamari month: {im}')
    max_d = qamari_month_days(iy, im)
    if not (1 <= iday <= max_d):
        raise ValueError(f'Invalid Qamari day {iday} for {iy:04d}-{im:02d} (max {max_d})')
    rd = (
        iday
        + (29 * (im - 1) + im // 2)
        + (iy - 1) * 354
        + (3 + 11 * iy) // 30
        + ISLAMIC_EPOCH_RD
        - 1
    )
    return rd_to_jdn(rd)


def jdn_to_qamari(jdn: int) -> tuple[int, int, int]:
    rd = jdn_to_rd(jdn)
    iy = (30 * (rd - ISLAMIC_EPOCH_RD) + 10646) // 10631
    prior_days = rd - jdn_to_rd(qamari_to_jdn(iy, 1, 1))
    im = min(12, (11 * (prior_days + 1) + 330) // 325)
    while prior_days < (jdn_to_rd(qamari_to_jdn(iy, im, 1)) - jdn_to_rd(qamari_to_jdn(iy, 1, 1))):
        im -= 1
    iday = rd - jdn_to_rd(qamari_to_jdn(iy, im, 1)) + 1
    return iy, im, iday


# Hebrew Calendar (Dershowitz-Reingold)
def is_hebrew_leap(y: int) -> bool:
    return ((7 * y + 1) % 19) < 7


def hebrew_elapsed_days(y: int) -> int:
    months = (235 * y - 234) // 19
    parts = 12084 + 13753 * months
    day = 29 * months + parts // 25920
    if (3 * (day + 1)) % 7 < 3:
        day += 1
    return day


def hebrew_new_year_delay(y: int) -> int:
    ny0 = hebrew_elapsed_days(y - 1)
    ny1 = hebrew_elapsed_days(y)
    ny2 = hebrew_elapsed_days(y + 1)
    if ny2 - ny1 == 356:
        return 2
    if ny1 - ny0 == 382:
        return 1
    return 0


def hebrew_new_year_rd(y: int) -> int:
    return HEBREW_EPOCH_RD + hebrew_elapsed_days(y) + hebrew_new_year_delay(y)


def hebrew_days_in_year(y: int) -> int:
    return hebrew_new_year_rd(y + 1) - hebrew_new_year_rd(y)


def last_day_of_hebrew_month(y: int, m: int) -> int:
    if m in (2, 4, 6, 10, 13):
        return 29
    if m == 12 and not is_hebrew_leap(y):
        return 29
    if m == 8 and (hebrew_days_in_year(y) % 10 != 5):
        return 29
    if m == 9 and (hebrew_days_in_year(y) % 10 == 3):
        return 29
    return 30


def hebrew_to_rd(y: int, m: int, d: int) -> int:
    max_m = 13 if is_hebrew_leap(y) else 12
    if not (1 <= m <= max_m):
        raise ValueError(f'Invalid Hebrew month {m} for year {y} (leap={is_hebrew_leap(y)})')
    max_d = last_day_of_hebrew_month(y, m)
    if not (1 <= d <= max_d):
        raise ValueError(f'Invalid Hebrew day {d} for month {m} of {y} (max {max_d})')
    rd = hebrew_new_year_rd(y) + d - 1
    if m < 7:
        for mm in range(7, max_m + 1):
            rd += last_day_of_hebrew_month(y, mm)
        for mm in range(1, m):
            rd += last_day_of_hebrew_month(y, mm)
    else:
        for mm in range(7, m):
            rd += last_day_of_hebrew_month(y, mm)
    return rd


def rd_to_hebrew(rd: int) -> tuple[int, int, int]:
    approx = (rd - HEBREW_EPOCH_RD) * 98496 // 35975351
    year = approx - 1
    while hebrew_new_year_rd(year + 1) <= rd:
        year += 1
    month = 1 if rd >= hebrew_to_rd(year, 1, 1) else 7
    while rd > hebrew_to_rd(year, month, last_day_of_hebrew_month(year, month)):
        month += 1
    day = rd - hebrew_to_rd(year, month, 1) + 1
    return year, month, day


def parse_ymd(date_str: str) -> tuple[int, int, int]:
    s = normalize_digits(date_str.strip())
    m = re.match(r'^(\d{3,4})[-/.](\d{1,2})[-/.](\d{1,2})$', s)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    raise ValueError(f'Expected YYYY-MM-DD (or YYYY/MM/DD), got {date_str!r}')


def parse_hebrew_input(date_str: str) -> tuple[int, int, int]:
    s = re.sub(r'\s+', ' ', normalize_digits(date_str.strip()))
    m = re.match(r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$', s)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    m = re.match(r'^(\d{1,2})\s+([A-Za-z][A-Za-z0-9\s-]*?)\s+(\d{4})$', s, re.I)
    if m:
        tok = re.sub(r'\s+', ' ', m.group(2).strip().lower())
        if tok not in HEBREW_MONTH_ALIASES:
            raise ValueError(f'Unknown Hebrew month {m.group(2)!r}')
        return int(m.group(3)), HEBREW_MONTH_ALIASES[tok], int(m.group(1))
    raise ValueError(f'Could not parse Hebrew date {date_str!r} (use YYYY-MM-DD with Nisan=1..Adar II=13, or "5 Iyar 5708")')


def convert_jdn_all(jdn: int) -> dict[str, Any]:
    gy, gm, gd = jdn_to_gregorian(jdn)
    jy_jul, jm_jul, jd_jul = jdn_to_julian(jdn)
    sy, sm, sd = jdn_to_shamsi(jdn)
    qy, qm, qd = jdn_to_qamari(jdn)
    hy, hm, hd = rd_to_hebrew(jdn_to_rd(jdn))
    h_mname = 'Adar I' if (hm == 12 and is_hebrew_leap(hy)) else HEBREW_MONTHS[hm]
    delta_os = jdn - gregorian_to_jdn(jy_jul, jm_jul, jd_jul)
    # Wait: difference in calendar dates at same JDN:
    # Example: 1917-10-25 Julian = 1917-11-07 Gregorian (+13 days)
    delta_days = gregorian_to_jdn(gy, gm, gd) - gregorian_to_jdn(jy_jul, jm_jul, jd_jul)
    return {
        'jdn': jdn,
        'weekday': WEEKDAYS_FROM_JDN[jdn % 7],
        'gregorian': {
            'iso': f'{gy:04d}-{gm:02d}-{gd:02d}',
            'year': gy, 'month': gm, 'day': gd,
        },
        'julian': {
            'iso': f'{jy_jul:04d}-{jm_jul:02d}-{jd_jul:02d}',
            'year': jy_jul, 'month': jm_jul, 'day': jd_jul,
            'gregorian_minus_julian_days': delta_days,
            'note': 'Imperial Russian Baku/Quba/Derbent metrical books & 1886 Family Lists used Julian Old Style until Feb 1918 (+12 days in 19th c., +13 days in 20th c.).',
        },
        'shamsi': {
            'iso': f'{sy:04d}-{sm:02d}-{sd:02d}',
            'slash': f'{sy}/{sm}/{sd}',
            'year': sy, 'month': sm, 'day': sd,
            'month_en': SHAMSI_MONTHS[sm][0],
            'month_fa': SHAMSI_MONTHS[sm][1],
            'leap_year': is_shamsi_leap(sy),
            'note': 'Iranian Solar Hijri (official civil calendar since 1925 / 1304 SH; used on 7Dorim graves & Iranian Shenasnameh).',
        },
        'qamari': {
            'iso': f'{qy:04d}-{qm:02d}-{qd:02d}',
            'year': qy, 'month': qm, 'day': qd,
            'month_en': QAMARI_MONTHS[qm][0],
            'month_fa': QAMARI_MONTHS[qm][1],
            'tabular_caveat': 'Tabular 30-year arithmetic; actual lunar crescent sighting in Iran/Qajar records can differ by ±1–2 days.',
        },
        'hebrew': {
            'iso': f'{hy:04d}-{hm:02d}-{hd:02d}',
            'formatted': f'{hd} {h_mname} {hy}',
            'year': hy, 'month': hm, 'day': hd,
            'month_name': h_mname,
            'leap_year': is_hebrew_leap(hy),
            'note': 'Numeric month uses Nisan=1..Elul=6, Tishrei=7..Adar=12, Adar II=13 (Dershowitz-Reingold).',
        },
    }


def cmd_convert_dates(args: argparse.Namespace) -> dict[str, Any]:
    src = args.from_cal
    if src == 'gregorian':
        y, m, d = parse_ymd(args.date)
        jdn = gregorian_to_jdn(y, m, d)
    elif src == 'julian':
        y, m, d = parse_ymd(args.date)
        jdn = julian_to_jdn(y, m, d)
    elif src == 'shamsi':
        y, m, d = parse_ymd(args.date)
        jdn = shamsi_to_jdn(y, m, d)
    elif src == 'qamari':
        y, m, d = parse_ymd(args.date)
        jdn = qamari_to_jdn(y, m, d)
    elif src == 'hebrew':
        y, m, d = parse_hebrew_input(args.date)
        jdn = rd_to_jdn(hebrew_to_rd(y, m, d))
    else:
        raise ValueError(f'Unsupported calendar: {src}')

    res = convert_jdn_all(jdn)
    res['input'] = {'calendar': src, 'date': args.date}
    return res


def try_convert_shamsi_text(raw: str) -> dict[str, Any]:
    s = normalize_digits(raw).strip()
    m_full = re.search(r'(\d{3,4})/(\d{1,2})/(\d{1,2})', s)
    if m_full:
        sy, sm, sd = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        try:
            jdn = shamsi_to_jdn(sy, sm, sd)
            gy, gm, gd = jdn_to_gregorian(jdn)
            return {
                'shamsi_raw': raw,
                'shamsi_iso': f'{sy:04d}-{sm:02d}-{sd:02d}',
                'gregorian_iso': f'{gy:04d}-{gm:02d}-{gd:02d}',
                'precision': 'exact_day',
            }
        except ValueError:
            pass
    m_yr = re.search(r'(\d{4})', s)
    if m_yr:
        sy = int(m_yr.group(1))
        if 1200 <= sy <= 1450:
            try:
                g1 = jdn_to_gregorian(shamsi_to_jdn(sy, 1, 1))
                g2 = jdn_to_gregorian(shamsi_to_jdn(sy, 12, shamsi_month_days(sy, 12)))
                return {
                    'shamsi_raw': raw,
                    'shamsi_year': sy,
                    'gregorian_range': f'{g1[0]:04d}-{g1[1]:02d}-{g1[2]:02d} to {g2[0]:04d}-{g2[1]:02d}-{g2[2]:02d}',
                    'precision': 'year_only',
                }
            except ValueError:
                pass
    return {'shamsi_raw': raw, 'precision': 'unparsed'}


# =============================================================================
# 2. Live 7Dorim Iranian Jewish Cemetery Memorial (https://www.7dorim.com/memorial)
# =============================================================================

DORIM_CITY_ALIASES = {
    '': '',
    'all': '',
    'isfahan': 'اصفهان',
    'esfahan': 'اصفهان',
    'ispahan': 'اصفهان',
    'اصفهان': 'اصفهان',
    'shiraz': 'شیراز',
    'chiraz': 'شیراز',
    'شیراز': 'شیراز',
    'giliard': 'گیلیارد',
    'gilard': 'گیلیارد',
    'damavand': 'گیلیارد',
    'گیلیارد': 'گیلیارد',
    'kashan': 'کاشان',
    'cachan': 'کاشان',
    'کاشان': 'کاشان',
}

LATIN_TO_PERSIAN_NAMES: dict[str, list[str]] = {
    'cohen': ['کهن', 'کوهن', 'کاهن', 'کهنیم'],
    'kohn': ['کهن', 'کوهن'],
    'kohen': ['کهن', 'کوهن'],
    'cohenim': ['کهنیم'],
    'levi': ['لوی'],
    'levy': ['لوی'],
    'hakim': ['حکیم', 'حکیمیان'],
    'hakimian': ['حکیمیان', 'حکیم'],
    'shirazi': ['شیرازی', 'شیراز'],
    'shiraz': ['شیرازی', 'شیراز'],
    'kashani': ['کاشانی', 'کاشان'],
    'kashan': ['کاشانی', 'کاشان'],
    'isfahani': ['اصفهانی', 'اصفهان'],
    'esfahani': ['اصفهانی', 'اصفهان'],
    'yazdi': ['یزدی', 'یزد'],
    'hamadani': ['همدانی', 'همدان'],
    'kermanshahi': ['کرمانشاهی', 'کرمانشاه'],
    'mashhadi': ['مشهدی', 'مشهد'],
    'tehrani': ['تهرانی'],
    'golpayegani': ['گلپایگانی'],
    'nahavandi': ['نهاوندی'],
    'mousa': ['موسی'],
    'musa': ['موسی'],
    'moussa': ['موسی'],
    'moshe': ['موشه', 'موسی'],
    'rahim': ['رحیم', 'رحیمیان'],
    'rahimian': ['رحیمیان', 'رحیم'],
    'yaghoub': ['یعقوب', 'یعقوبی'],
    'yaqub': ['یعقوب'],
    'jacob': ['یعقوب'],
    'elias': ['الیاس', 'الیاسی'],
    'elyas': ['الیاس'],
    'mizrahi': ['میزراحی', 'مزراحی'],
    'mizrachi': ['میزراحی', 'مزراحی'],
    'nissim': ['نسیم'],
    'nasim': ['نسیم'],
    'sassoon': ['ساسون'],
    'sasson': ['ساسون'],
    'solomon': ['سلیمان', 'شلومو'],
    'soleiman': ['سلیمان'],
    'shlomo': ['شلومو', 'سلیمان'],
    'yousef': ['یوسف'],
    'yusuf': ['یوسف'],
    'joseph': ['یوسف'],
    'david': ['داود', 'داوود'],
    'davoud': ['داود', 'داوود'],
    'ibrahim': ['ابراهیم'],
    'ebrahim': ['ابراهیم'],
    'abraham': ['ابراهیم'],
    'esther': ['استر'],
    'aster': ['استر'],
    'mordechai': ['مردخای'],
    'mordekhai': ['مردخای'],
    'chaim': ['حییم', 'حائیم'],
    'haim': ['حییم', 'حائیم'],
    'benjamin': ['بنیامین'],
    'binyamin': ['بنیامین'],
    'ezra': ['عزرا'],
    'haroon': ['هارون'],
    'haroun': ['هارون'],
    'aaron': ['هارون'],
    'sara': ['سارا', 'ساره'],
    'sarah': ['سارا', 'ساره'],
    'rachel': ['راحیل', 'راشل'],
    'miriam': ['مریم'],
    'faraj': ['فرج', 'فرج‌پور'],
    'pour': ['پور'],
    'zadeh': ['زاده'],
    'morad': ['مراد', 'مرادی'],
    'moradi': ['مرادی', 'مراد'],
    'nezhad': ['نژاد'],
    'nejad': ['نژاد'],
    'sarraf': ['صراف'],
    'attar': ['عطار'],
    'zargar': ['زرگر'],
    'aghajan': ['آقاجان'],
    'nouri': ['نوری'],
    'khodadad': ['خداداد'],
    'shokrollah': ['شکرالله'],
    'rouhollah': ['روح‌الله'],
    'esmaeel': ['اسماعیل'],
    'ismail': ['اسماعیل'],
    'isaac': ['اسحاق', 'اسحق'],
    'eshaq': ['اسحاق', 'اسحق'],
    'daniel': ['دانیال'],
    'danyal': ['دانیال'],
    'eliyahu': ['الیاهو', 'الیاس'],
    'sion': ['صیون'],
    'zion': ['صیون'],
    'parviz': ['پرویز'],
    'behrouz': ['بهروز'],
    'farrokh': ['فرخ'],
    'manouchehr': ['منوچهر'],
    'gholam': ['غلام'],
}


def has_persian_arabic(s: str) -> bool:
    return bool(re.search(r'[\u0600-\u06FF]', s))


def latin_to_persian_candidates(query: str) -> list[str]:
    q_low = query.strip().lower()
    if not q_low:
        return []
    if q_low in LATIN_TO_PERSIAN_NAMES:
        return LATIN_TO_PERSIAN_NAMES[q_low]
    # Try stripping common Persian/Iranian surname suffixes (-ian, -pour, -zadeh, -i)
    candidates: list[str] = []
    for suf in ('ian', 'iyan', 'pour', 'pur', 'zadeh', 'zada', 'i'):
        if q_low.endswith(suf) and len(q_low) > len(suf) + 2:
            stem = q_low[:-len(suf)]
            if stem in LATIN_TO_PERSIAN_NAMES:
                candidates.extend(LATIN_TO_PERSIAN_NAMES[stem])
    # Try matching whitespace-separated tokens
    for tok in re.split(r'[\s-]+', q_low):
        if tok in LATIN_TO_PERSIAN_NAMES:
            candidates.extend(LATIN_TO_PERSIAN_NAMES[tok])
    # Basic phonetic fallback
    if not candidates:
        s = q_low
        repl = [
            ('kh', 'خ'), ('sh', 'ش'), ('ch', 'چ'), ('gh', 'غ'), ('zh', 'ژ'),
            ('ou', 'و'), ('oo', 'و'), ('ee', 'ی'), ('aa', 'ا'), ('ai', 'ای'),
            ('a', 'ا'), ('b', 'ب'), ('p', 'پ'), ('t', 'ت'), ('j', 'ج'),
            ('h', 'ح'), ('d', 'د'), ('r', 'ر'), ('z', 'ز'), ('s', 'س'),
            ('f', 'ف'), ('q', 'ق'), ('k', 'ک'), ('g', 'گ'), ('l', 'ل'),
            ('m', 'م'), ('n', 'ن'), ('v', 'و'), ('w', 'و'), ('y', 'ی'), ('i', 'ی'), ('e', ''), ('o', ''), ('u', 'و'),
        ]
        out = s
        for src, dst in repl:
            out = out.replace(src, dst)
        if out:
            candidates.append(out)
    # Deduplicate preserving order
    seen = set()
    uniq = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def parse_7dorim_html(raw: str, limit: int) -> dict[str, Any]:
    count_m = re.search(r'<p class="count"[^>]*>(.*?)</p>', raw, re.S)
    count_text = strip_tags(count_m.group(1)) if count_m else ''
    total_m = re.search(r'نتیجهٔ همین جستجو:\s*([\d,]+)', normalize_digits(count_text))
    total_hits = int(total_m.group(1).replace(',', '')) if total_m else None

    graves: list[dict[str, Any]] = []
    community_records: list[dict[str, Any]] = []

    for tbl in re.findall(r'<table.*?</table>', raw, re.S | re.I):
        headers = [strip_tags(th) for th in re.findall(r'<th[^>]*>(.*?)</th>', tbl, re.S | re.I)]
        tbody_m = re.search(r'<tbody>(.*?)</tbody>', tbl, re.S | re.I)
        body = tbody_m.group(1) if tbody_m else tbl
        rows = re.findall(r'<tr\b[^>]*>(.*?)</tr>', body, re.S | re.I)

        if len(headers) >= 6 or 'تصویر قبر' in ' '.join(headers):
            for tr in rows:
                tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S | re.I)
                if len(tds) < 6:
                    continue
                first_name = strip_tags(tds[0])
                surname = strip_tags(tds[1])
                father_name = strip_tags(tds[2])
                death_raw = strip_tags(tds[3])
                cemetery = strip_tags(tds[4])
                href_m = re.search(r'href=["\']([^"\']+)["\']', tds[5], re.I)
                photo_url = html_lib.unescape(href_m.group(1)).strip() if href_m else ''
                if photo_url:
                    # Encode spaces in path cleanly
                    parsed = urllib.parse.urlsplit(photo_url)
                    photo_url = urllib.parse.urlunsplit((
                        parsed.scheme,
                        parsed.netloc,
                        urllib.parse.quote(urllib.parse.unquote(parsed.path), safe='/()_-.,'),
                        parsed.query,
                        parsed.fragment,
                    ))
                graves.append({
                    'first_name': first_name,
                    'surname': surname,
                    'father_name': father_name,
                    'death_date': try_convert_shamsi_text(death_raw),
                    'cemetery_section': cemetery,
                    'photo_url': photo_url,
                })
                if len(graves) >= limit:
                    break
        elif len(headers) == 4 or 'شهر' in ' '.join(headers):
            for tr in rows:
                tds = re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S | re.I)
                if len(tds) < 4:
                    continue
                community_records.append({
                    'first_name': strip_tags(tds[0]),
                    'surname': strip_tags(tds[1]),
                    'city': strip_tags(tds[2]),
                    'year_info': try_convert_shamsi_text(strip_tags(tds[3])),
                })

    return {
        'count_banner': count_text,
        'total_grave_hits': total_hits,
        'graves': graves[:limit],
        'historical_community_entries': community_records[:limit],
    }


def cmd_7dorim_graves(args: argparse.Namespace) -> dict[str, Any]:
    city_key = (args.city or '').strip().lower()
    city_fa = DORIM_CITY_ALIASES.get(city_key, args.city.strip())

    raw_query = args.query.strip()
    is_persian = has_persian_arabic(raw_query)
    queries_to_try = [raw_query] if is_persian else latin_to_persian_candidates(raw_query)
    if not queries_to_try:
        queries_to_try = [raw_query]

    chosen_query = queries_to_try[0]
    parsed: dict[str, Any] = {'graves': [], 'historical_community_entries': [], 'total_grave_hits': 0, 'count_banner': ''}
    final_url = ''

    for q_try in queries_to_try[:3]:
        params = urllib.parse.urlencode({'mode': 'all', 'q': q_try, 'citysel': city_fa})
        url = f'https://www.7dorim.com/memorial?{params}'
        _, final_url, html_raw = http_get_text(url)
        res = parse_7dorim_html(html_raw, args.limit)
        chosen_query = q_try
        parsed = res
        if res['graves'] or res['historical_community_entries']:
            break

    tip = None
    if not is_persian:
        if parsed['graves'] or parsed['historical_community_entries']:
            tip = (
                f'Mapped Latin query {raw_query!r} -> Persian {chosen_query!r} '
                f'(candidates tried/available: {", ".join(queries_to_try)}). '
                '7Dorim searches prefix matches on first name, surname, or father name.'
            )
        else:
            tip = (
                f'Latin query {raw_query!r} (mapped to {queries_to_try}) returned 0 rows. '
                'Try searching directly in Persian script with --query "<persian_prefix>" '
                '(e.g., "کهن", "حکیم", "شیرازی", "کاشانی", "موسی", "یعقوب"), or omit --city.'
            )

    return {
        'source': '7Dorim — Center for Research on the History of Iranian Jews (Tehran/Isfahan/Shiraz/Kashan/Giliard Memorial)',
        'status': 'VERIFIED_LIVE_HTML',
        'input_query': raw_query,
        'persian_query_used': chosen_query,
        'city_filter': city_fa or 'ALL',
        'url': final_url,
        'count_banner': parsed['count_banner'],
        'total_grave_hits': parsed['total_grave_hits'],
        'returned_graves': len(parsed['graves']),
        'graves': parsed['graves'],
        'returned_community_entries': len(parsed['historical_community_entries']),
        'historical_community_entries': parsed['historical_community_entries'],
        'note': tip,
    }


# =============================================================================
# 3. Live SEFER SFIRA Caucasus & Mountain Jewish Epigraphy (https://sfira.org)
# =============================================================================

SFIRA_CEMETERY_ALIASES = {
    'abasava': '31',
    'абасава': '31',
    'aglobi': '21',
    'аглоби': '21',
    'arag': '25',
    'ashaga-arag': '25',
    'араг': '25',
    'karchag': '30',
    'карчаг': '30',
    'kuba': '37',
    'quba': '37',
    'krasnaya-sloboda': '37',
    'qirmizi-qesebe': '37',
    'куба': '37',
    'красная слобода': '37',
    'madzhalis': '32',
    'sanchi': '32',
    'маджалис': '32',
    'mamrach': '29',
    'mamrash': '29',
    'мамрач': '29',
    'nugdi': '27',
    'nyugdi': '27',
    'myushkyur': '27',
    'нюгди': '27',
    'khoshmenzil': '24',
    'rubas': '24',
    'хошмензиль': '24',
}

SFIRA_CAUCASUS_IDS = {'31', '21', '25', '30', '37', '32', '29', '27', '24'}

SFIRA_LATIN_TO_CYRILLIC = {
    'aglobi': 'Аглоби',
    'abasava': 'Абасава',
    'arag': 'Араг',
    'karchag': 'Карчаг',
    'kuba': 'Куба',
    'quba': 'Куба',
    'krasnaya sloboda': 'Красная слобода',
    'madzhalis': 'Маджалис',
    'mamrach': 'Мамрач',
    'nugdi': 'Нюгди',
    'nyugdi': 'Нюгди',
    'khoshmenzil': 'Хошмензиль',
    'derbent': 'Дербент',
    'baku': 'Баку',
    'rakhmilov': 'Рахмилов',
    'rakhmil': 'Рахмил',
    'akaviesko': 'Акавиеско',
    'masholum': 'Машолум',
    'yusuf': 'Юсуф',
    'iosif': 'Иосиф',
    'avraham': 'Авраам',
    'abram': 'Абрам',
    'mordekhai': 'Мордехай',
    'mordechai': 'Мордехай',
    'david': 'Давид',
    'shimon': 'Шимон',
    'meir': 'Меир',
    'yakov': 'Яков',
    'ilya': 'Илья',
    'eliyahu': 'Элиягу',
    'binyamin': 'Биньямин',
    'levi': 'Леви',
    'kohen': 'Коэн',
    'cohen': 'Коэн',
}


def parse_sfira_cemeteries(raw: str) -> list[dict[str, Any]]:
    cemeteries: list[dict[str, Any]] = []
    for m in re.finditer(
        r'<tr[^>]*data-location=["\'](/cemetery/view\?id=(\d+))["\'][^>]*>(.*?)</tr>',
        raw,
        re.S | re.I,
    ):
        loc, cid, body = m.group(1), m.group(2), m.group(3)
        tds = re.findall(r'<td[^>]*>(.*?)</td>', body, re.S | re.I)
        if len(tds) < 9:
            continue
        desc = strip_tags(tds[1])
        name = strip_tags(tds[2])
        country = strip_tags(tds[3])
        dates = strip_tags(tds[4])
        status = strip_tags(tds[5])
        stone_count = strip_tags(tds[6])
        area = strip_tags(tds[7])
        survey_year = strip_tags(tds[8])
        cemeteries.append({
            'cemetery_id': cid,
            'name': name,
            'country': country,
            'is_caucasus': cid in SFIRA_CAUCASUS_IDS,
            'dates': dates or None,
            'status': status,
            'published_tombstone_count': stone_count,
            'area': area,
            'survey_year': survey_year,
            'description_excerpt': desc[:350] + ('...' if len(desc) > 350 else ''),
            'url': f'https://sfira.org{loc}',
        })
    return cemeteries


def parse_sfira_tombstones(raw: str, limit: int) -> dict[str, Any]:
    sum_m = re.search(r'class="filter-search__summ-items"[^>]*>(.*?)</div>', raw, re.S | re.I)
    summary_text = strip_tags(sum_m.group(1)) if sum_m else ''
    tot_m = re.search(r'из\s+(\d+)', summary_text)
    total_hits = int(tot_m.group(1)) if tot_m else None

    records: list[dict[str, Any]] = []
    tbl_m = re.search(r'<table class="table table--separated">(.*?)</table>', raw, re.S | re.I)
    if tbl_m:
        for m in re.finditer(
            r'<tr[^>]*data-location=["\'](/tombstone/view\?id=(\d+))["\'][^>]*>(.*?)</tr>',
            tbl_m.group(1),
            re.S | re.I,
        ):
            loc, tid, body = m.group(1), m.group(2), m.group(3)
            tds = re.findall(r'<td[^>]*>(.*?)</td>', body, re.S | re.I)
            if len(tds) < 7:
                continue
            catalog_num = strip_tags(tds[0])
            img_m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', tds[2], re.I)
            photo_url = img_m.group(1) if img_m else ''

            title_ru_m = re.search(r'class="name-card__title"[^>]*>(.*?)</span>', tds[3], re.S)
            sub_he_m = re.search(r'class="name-card__subtitle[^"]*"[^>]*>(.*?)</span>', tds[3], re.S)
            name_ru = strip_tags(title_ru_m.group(1)) if title_ru_m else strip_tags(tds[3])
            name_he = strip_tags(sub_he_m.group(1)) if sub_he_m else ''

            d_greg_m = re.search(r'class="name-card__title"[^>]*>(.*?)</span>', tds[4], re.S)
            d_heb_m = re.search(r'class="name-card__subtitle[^"]*"[^>]*>(.*?)</span>', tds[4], re.S)
            date_greg = strip_tags(d_greg_m.group(1)) if d_greg_m else strip_tags(tds[4])
            date_heb = strip_tags(d_heb_m.group(1)) if d_heb_m else ''

            cem_link_m = re.search(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', tds[5], re.S | re.I)
            cem_name = strip_tags(cem_link_m.group(2)) if cem_link_m else ''
            cem_url = ('https://sfira.org' + cem_link_m.group(1)) if cem_link_m else ''
            cem_text = strip_tags(tds[5])
            country = cem_text.replace(cem_name, '').strip() if cem_name else cem_text

            records.append({
                'tombstone_id': tid,
                'catalog_num': catalog_num,
                'name_ru': name_ru,
                'name_he': name_he,
                'date_gregorian': date_greg,
                'date_hebrew': date_heb,
                'cemetery': cem_name,
                'country': country,
                'cemetery_url': cem_url,
                'photo_url': photo_url,
                'detail_url': f'https://sfira.org{loc}',
            })
            if len(records) >= limit:
                break

    return {
        'summary_banner': summary_text,
        'total_tombstones': total_hits if total_hits is not None else len(records),
        'tombstones': records,
    }


def cmd_sfira_epigraphy(args: argparse.Namespace) -> dict[str, Any]:
    _, _, cem_html = http_get_text('https://sfira.org/cemetery')
    all_cemeteries = parse_sfira_cemeteries(cem_html)
    caucasus_cemeteries = [c for c in all_cemeteries if c['is_caucasus']]

    cem_arg = (args.cemetery or '').strip().lower()
    raw_query = (args.query or '').strip()
    mapped_query = SFIRA_LATIN_TO_CYRILLIC.get(raw_query.lower(), raw_query) if raw_query else ''

    q_params: list[tuple[str, str]] = []
    target_cem_id = ''
    if cem_arg and cem_arg not in ('all', 'caucasus'):
        target_cem_id = SFIRA_CEMETERY_ALIASES.get(cem_arg, cem_arg if cem_arg.isdigit() else '')
        if target_cem_id:
            q_params.append(('cemetery_id[]', target_cem_id))
    elif not mapped_query and cem_arg in ('', 'caucasus'):
        # Default to Aglobi (id=21, published Caucasus Mountain Jewish catalog) alongside all Caucasus cemetery cards
        target_cem_id = '21'
        q_params.append(('cemetery_id[]', '21'))

    if mapped_query:
        q_params.append(('query[]', mapped_query))

    find_url = 'https://sfira.org/tombstone/find' + ('?' + urllib.parse.urlencode(q_params) if q_params else '')
    _, final_find_url, find_html = http_get_text(find_url)
    parsed_stones = parse_sfira_tombstones(find_html, args.limit)

    # If Latin query mapped to Cyrillic returned 0, fall back to raw_query once
    if mapped_query and mapped_query != raw_query and not parsed_stones['tombstones']:
        fb_params = [(k, raw_query if k == 'query[]' else v) for k, v in q_params]
        fb_url = 'https://sfira.org/tombstone/find?' + urllib.parse.urlencode(fb_params)
        _, final_find_url, find_html = http_get_text(fb_url)
        parsed_stones = parse_sfira_tombstones(find_html, args.limit)
        mapped_query = raw_query

    return {
        'source': 'SEFER Center SFIRA Epigraphic Database (Moscow) — Caucasus & Eastern Europe Jewish Cemeteries',
        'status': 'VERIFIED_LIVE_HTML',
        'query_input': raw_query or None,
        'query_sent': mapped_query or None,
        'cemetery_filter_id': target_cem_id or (cem_arg or 'caucasus'),
        'tombstone_search_url': final_find_url,
        'caucasus_mountain_jewish_cemeteries_count': len(caucasus_cemeteries),
        'caucasus_mountain_jewish_cemeteries': caucasus_cemeteries,
        'tombstone_summary': parsed_stones['summary_banner'],
        'total_tombstones_matched': parsed_stones['total_tombstones'],
        'returned_tombstones': len(parsed_stones['tombstones']),
        'tombstones': parsed_stones['tombstones'],
        'note': (
            'SFIRA has surveyed 9 Caucasus/Mountain Jewish cemeteries (Abasava, Aglobi, Arag, Karchag, '
            'Kuba/Qırmızı Qəsəbə [2025 survey], Madzhalis, Mamrach, Nugdi, Khoshmenzil). Aglobi (id=21, 76 stones) '
            'is fully published online; the other 8 Caucasus surveys are cataloged on /cemetery with status '
            '"Каталог кладбища готовится к публикации" (catalog in preparation — contact SEFER Center for unpublished field sheets).'
        ),
    }


# =============================================================================
# 4. Live Alliance Israélite Universelle Digital Library (Paris)
# =============================================================================

def parse_aiu_html(raw: str, limit: int) -> dict[str, Any]:
    tot_m = re.search(r'<div class="returned_results"[^>]*>(.*?)</div>', raw, re.S | re.I)
    tot_text = strip_tags(tot_m.group(1)) if tot_m else ''
    num_m = re.search(r'([\d\s]+)\s+r[ée]sultat', tot_text, re.I)
    total_hits = int(re.sub(r'\s+', '', num_m.group(1))) if num_m else None

    records: list[dict[str, Any]] = []
    # Split on each navlist_tr item block
    blocks = re.split(r'<div class="navlist_tr[^"]*"[^>]*>', raw)[1:]
    for blk in blocks:
        link_m = re.search(r'<div class="navlist_content">.*?<a[^>]+href=["\']([^"\']+)["\'][^>]*>\s*<h3>(.*?)</h3>', blk, re.S | re.I)
        if not link_m:
            continue
        rel_url = html_lib.unescape(link_m.group(1)).strip()
        full_url = urllib.parse.urljoin('https://www.bibliotheque-numerique-aiu.org', rel_url)
        title = strip_tags(link_m.group(2))

        img_m = re.search(r'<div class="navlist_img_box">.*?<img[^>]+src=["\']([^"\']+)["\']', blk, re.S | re.I)
        thumb_url = urllib.parse.urljoin('https://www.bibliotheque-numerique-aiu.org', html_lib.unescape(img_m.group(1))) if img_m else ''

        metadata: dict[str, list[str]] = {}
        current_dt = ''
        for dl in re.findall(r'<dl class="item-list">(.*?)</dl>', blk, re.S | re.I):
            for tag, val in re.findall(r'<(dt|dd)[^>]*>(.*?)</\1>', dl, re.S | re.I):
                clean_v = strip_tags(val)
                if tag.lower() == 'dt':
                    if clean_v:
                        current_dt = clean_v
                elif tag.lower() == 'dd' and clean_v:
                    key = current_dt or 'Info'
                    metadata.setdefault(key, []).append(clean_v)

        records.append({
            'title': title,
            'url': full_url,
            'thumbnail_url': thumb_url,
            'metadata': {k: (v[0] if len(v) == 1 else v) for k, v in metadata.items()},
        })
        if len(records) >= limit:
            break

    return {
        'total_hits': total_hits,
        'results_banner': tot_text,
        'records': records,
    }


def cmd_aiu_library(args: argparse.Namespace) -> dict[str, Any]:
    perpage = max(5, min(100, args.limit))
    params = urllib.parse.urlencode({
        'search': args.query.strip(),
        'perpage': str(perpage),
        'page': '1',
    })
    url = f'https://www.bibliotheque-numerique-aiu.org/records?{params}'
    _, final_url, raw = http_get_text(url)
    parsed = parse_aiu_html(raw, args.limit)
    return {
        'source': 'Bibliothèque numérique de l\'Alliance Israélite Universelle (Paris)',
        'status': 'VERIFIED_LIVE_HTML',
        'query': args.query.strip(),
        'url': final_url,
        'total_hits': parsed['total_hits'],
        'results_banner': parsed['results_banner'],
        'returned': len(parsed['records']),
        'records': parsed['records'],
        'tip': (
            'AIU records use French spellings! Always test: Teheran, Ispahan, Chiraz, Hamadan, '
            'Kermanchah, Cachan, Yezd, Bakou, Tauris (Tabriz), Perse, Iran.'
        ),
    }


# =============================================================================
# 5. Live Internet Archive Search (Caucasus & Persian Jewish Primary Books)
# =============================================================================

IA_QUERY_EXPANSIONS = {
    'kavkazskiy kalendar': '("Kavkazskiy kalendar" OR "Кавказский календарь" OR kavkazskijkalendarna)',
    'kavkazskii kalendar': '("Kavkazskii kalendar" OR "Кавказский календарь" OR kavkazskijkalendarna)',
    'mountain jews': '("Mountain Jews" OR "Горские евреи" OR "Juhuro" OR "Juifs du Caucase")',
    'jews of iran': '("Jews of Iran" OR "Iranian Jews" OR "Persian Jews" OR "Judeo-Persian")',
    'persian jews': '("Persian Jews" OR "Jews of Iran" OR "Iranian Jews" OR "Judeo-Persian")',
    'baku': '("Baku" OR "Баку" OR "Bakou")',
}


def cmd_ia_persian_caucasus(args: argparse.Namespace) -> dict[str, Any]:
    raw_q = args.query.strip()
    q_low = raw_q.lower()
    if q_low in IA_QUERY_EXPANSIONS:
        base_q = IA_QUERY_EXPANSIONS[q_low]
    elif 'kavkaz' in q_low and 'kalend' in q_low:
        base_q = IA_QUERY_EXPANSIONS['kavkazskiy kalendar']
    else:
        base_q = f'({raw_q})'

    if args.scope == 'caucasus':
        q_full = f'{base_q} AND (Caucasus OR Кавказ OR Baku OR Баку OR Derbent OR Дербент OR Quba OR Куба OR Dagestan OR Дагестан OR Tiflis OR Тифлис)'
    elif args.scope == 'persia':
        q_full = f'{base_q} AND (Iran OR Persia OR Perse OR Teheran OR Tehran OR Isfahan OR Shiraz OR Kashan OR Mashhad OR Judeo-Persian)'
    else:
        q_full = base_q

    if args.mediatype == 'texts':
        q_full = f'{q_full} AND mediatype:texts'

    params = urllib.parse.urlencode(
        {
            'q': q_full,
            'fl[]': ['identifier', 'title', 'creator', 'year', 'date', 'language', 'mediatype'],
            'rows': str(args.limit),
            'page': '1',
            'output': 'json',
        },
        doseq=True,
    )
    url = f'https://archive.org/advancedsearch.php?{params}'
    _, final_url, raw = http_get_text(url)
    data = json.loads(raw)
    resp = data.get('response', {})
    docs = []
    for d in resp.get('docs', []):
        ident = d.get('identifier', '')
        docs.append({
            'identifier': ident,
            'title': d.get('title'),
            'creator': d.get('creator'),
            'year': d.get('year') or d.get('date'),
            'language': d.get('language'),
            'mediatype': d.get('mediatype'),
            'url': f'https://archive.org/details/{ident}' if ident else '',
        })
    return {
        'source': 'Internet Archive Advanced Search (archive.org)',
        'status': 'VERIFIED_LIVE_JSON_API',
        'input_query': raw_q,
        'scope': args.scope,
        'mediatype': args.mediatype,
        'expanded_query': q_full,
        'api_url': final_url,
        'num_found': resp.get('numFound', len(docs)),
        'returned': len(docs),
        'records': docs,
    }


# =============================================================================
# 6. Deterministic Naming & Trap Expander (Soviet Tat / Juhuro / 1925 Iran / Mashhadi)
# =============================================================================

JUHURO_SURNAME_MAP = {
    'yusufov': ['Yusufov', 'Yusupov', 'Iosifov', 'Юсуфов', 'Юсупов', 'Иосифов'],
    'yusupov': ['Yusupov', 'Yusufov', 'Iosifov', 'Юсупов', 'Юсуфов', 'Иосифов'],
    'mordakhayev': ['Mordakhayev', 'Mordukhaev', 'Mordokhaev', 'Мордахаев', 'Мордухаев', 'Мардахаев'],
    'mordukhaev': ['Mordukhaev', 'Mordakhayev', 'Мордухаев', 'Мордахаев', 'Мардахаев'],
    'avramov': ['Avramov', 'Abramov', 'Avraamov', 'Аврамов', 'Абрамов', 'Авраамов'],
    'abramov': ['Abramov', 'Avramov', 'Абрамов', 'Аврамов'],
    'binyaminov': ['Binyaminov', 'Benyaminov', 'Beniaminov', 'Биняминов', 'Беньяминов', 'Бениаминов'],
    'benyaminov': ['Benyaminov', 'Binyaminov', 'Беньяминов', 'Биняминов'],
    'davydov': ['Davydov', 'Davidov', 'Давыдов', 'Давидов'],
    'davidov': ['Davidov', 'Davydov', 'Давидов', 'Давыдов'],
    'nisanov': ['Nisanov', 'Nissonov', 'Нисанов', 'Ниссонов'],
    'izrailov': ['Izrailov', 'Israilov', 'Израилов', 'Исраилов'],
    'shaulov': ['Shaulov', 'Shoulov', 'Шаулов'],
    'gavrilov': ['Gavrilov', 'Gavrielov', 'Гаврилов', 'Гавриэлов'],
    'ilyaguev': ['Ilyaguev', 'Iliyaguev', 'Eliyahu', 'Илягуев', 'Илиягуев', 'Ильягуев'],
    'rabaev': ['Rabaev', 'Rabayev', 'Рабаев'],
    'shalumov': ['Shalumov', 'Shalomov', 'Шалумов', 'Шаломов'],
    'bakhshiev': ['Bakhshiev', 'Bakhshiyev', 'Бахшиев'],
    'yagudaev': ['Yagudaev', 'Yehudayev', 'Iegudaev', 'Ягудаев', 'Иегудаев'],
    'simanduev': ['Simanduev', 'Simanduyev', 'Симандуев'],
    'khanukaev': ['Khanukaev', 'Khanukayev', 'Ханукаев'],
    'agarunov': ['Agarunov', 'Aharonov', 'Агарунов', 'Ааронов'],
    'mishiyeva': ['Mishiyeva', 'Mishiyev', 'Mishaev', 'Мишиева', 'Мишиев', 'Мишаев'],
    'mishiyev': ['Mishiyev', 'Mishiyeva', 'Mishaev', 'Мишиев', 'Мишиева'],
    'rakhmilov': ['Rakhmilov', 'Rahmilov', 'Рахмилов'],
    'ishakov': ['Ishakov', 'Iskhakov', 'Исаков', 'Исхаков'],
    'yakubov': ['Yakubov', 'Yagubov', 'Yakovlev', 'Якубов', 'Ягубов'],
}

AZERBAIJANI_PLACE_SHIFTS = [
    {'canonical': 'Quba / Krasnaya Sloboda', 'variants': ['Quba', 'Kuba', 'Guba', 'Куба', 'Qırmızı Qəsəbə', 'Krasnaya Sloboda', 'Красная Слобода', 'Yevreyskaya Sloboda', 'Еврейская Слобода', 'Feteli-Khan / Kulkaty']},
    {'canonical': 'Oğuz / Vartashen', 'variants': ['Oğuz', 'Oguz', 'Vartashen', 'Варташен', 'Огуз']},
    {'canonical': 'Şamaxı / Shemakha', 'variants': ['Şamaxı', 'Shamakhi', 'Shemakha', 'Шемаха', 'Шемахи']},
    {'canonical': 'Gəncə / Yelizavetpol / Kirovabad', 'variants': ['Gəncə', 'Ganja', 'Yelizavetpol', 'Елизаветполь', 'Kirovabad', 'Кировабад']},
    {'canonical': 'Baku', 'variants': ['Bakı', 'Baku', 'Bakou', 'Баку']},
    {'canonical': 'Derbent (Dagestan)', 'variants': ['Derbent', 'Дербент', 'Darband']},
    {'canonical': 'Aglobi / Madzhalis / Nugdi (Dagestan)', 'variants': ['Aglobi', 'Аглоби', 'Madzhalis', 'Маджалис', 'Nugdi', 'Nyugdi', 'Нюгди', 'Abasava', 'Абасава']},
]

PERSIAN_SURNAME_COMPONENTS = {
    'titles': ['Hakim (physician)', 'Mullah / Molla (rabbi/learned)', 'Agha / Aqa', 'Mirza', 'Haji (Mashhadi Anusim or traveler)', 'Khan', 'Rahnamoon', 'Kashi', 'Rabbi'],
    'trades': ['Sarraf (moneychanger)', 'Attar (spice/apothecary)', 'Bana / Banna (builder)', 'Qassab (butcher)', 'Zargar (goldsmith)', 'Khayyat (tailor)', 'Bazzaz (cloth merchant)', 'Sabbāgh (dyer)'],
    'nisbas': ['Shirazi (Shiraz)', 'Isfahani / Esfahani (Isfahan)', 'Kashani (Kashan)', 'Yazdi (Yazd)', 'Hamadani (Hamadan)', 'Kermanshahi (Kermanshah)', 'Mashhadi (Mashhad)', 'Golpayegani (Golpayegan)', 'Nahavandi (Nahavand)', 'Tehrani (Tehran)', 'Tabrizi (Tabriz)', 'Urmi / Orumiyeh (Nash Didan Neo-Aramaic Jews)'],
    'patronymic_markers': ['ben / bar (Hebrew/Aramaic)', 'ibn (Arabic/Judeo-Persian)', 'zadeh / -zada ("born of")', '-pour / -pur ("son of")', '-ian / -iyan ("family of")', '-i ("belonging to")'],
}

LATIN_TO_CYRILLIC_CHAR = {
    'sh': 'ш', 'ch': 'ч', 'kh': 'х', 'zh': 'ж', 'yu': 'ю', 'ya': 'я', 'yo': 'ё', 'ye': 'е',
    'ts': 'ц', 'dz': 'дз',
    'a': 'а', 'b': 'б', 'v': 'в', 'g': 'г', 'd': 'д', 'e': 'е', 'z': 'з', 'i': 'и', 'y': 'й',
    'k': 'к', 'l': 'л', 'm': 'м', 'n': 'н', 'o': 'о', 'p': 'п', 'r': 'р', 's': 'с', 't': 'т',
    'u': 'у', 'f': 'ф', 'h': 'х', 'j': 'дж',
}


def approx_latin_to_cyrillic(name: str) -> str:
    s = name.strip().lower()
    out = []
    i = 0
    while i < len(s):
        if i + 1 < len(s) and s[i:i + 2] in LATIN_TO_CYRILLIC_CHAR:
            out.append(LATIN_TO_CYRILLIC_CHAR[s[i:i + 2]])
            i += 2
        elif s[i] in LATIN_TO_CYRILLIC_CHAR:
            out.append(LATIN_TO_CYRILLIC_CHAR[s[i]])
            i += 1
        else:
            out.append(s[i])
            i += 1
    return ''.join(out).title()


def cmd_expand_names_traps(args: argparse.Namespace) -> dict[str, Any]:
    raw_name = args.name.strip()
    low = raw_name.lower()
    comm = args.community

    tokens = [t for t in re.split(r'[\s-]+', low) if t]
    cyr_variants: list[str] = []
    latin_variants: list[str] = [raw_name]

    # 1. Mountain Jewish Russification lookup + suffix stripping
    for tok in [low] + tokens:
        if tok in JUHURO_SURNAME_MAP:
            for v in JUHURO_SURNAME_MAP[tok]:
                if re.search(r'[А-Яа-я]', v):
                    cyr_variants.append(v)
                else:
                    latin_variants.append(v)
    if not cyr_variants:
        cyr_guess = approx_latin_to_cyrillic(raw_name)
        cyr_variants.append(cyr_guess)
        # Also test -ov / -ev / -ovich stripping or adding
        if low.endswith(('ov', 'ev')):
            stem = raw_name[:-2]
            cyr_variants.append(approx_latin_to_cyrillic(stem))
            latin_variants.append(stem)

    # Deduplicate
    cyr_variants = list(dict.fromkeys(cyr_variants))
    latin_variants = list(dict.fromkeys(latin_variants))

    # 2. Soviet Nationality Trap queries
    primary_cyr = cyr_variants[0] if cyr_variants else raw_name
    soviet_trap = {
        'trap_name': 'Soviet "Tat" (тат / таты) vs "Jew" (еврей) vs "Iranian" (иранец / перс) Nationality Trap',
        'explanation': (
            'In 1920s–1980s Soviet passports, NKVD arrest cards, and Red Army Pamyat Naroda / OBD Memorial files, '
            'Mountain Jews (Juhuro) from Azerbaijan and Dagestan were frequently recorded under nationality "Тат" (Tat) '
            'or "Горский еврей" rather than "Еврей". Meanwhile, Iranian-born Jews in Baku, Lankaran, Astara, and '
            'Turkmenistan (Mary/Merv) were recorded in 1937–38 NKVD "Iranian Operation" files under nationality '
            '"Иранец" or "Перс" (persidskiy poddannyy). Filtering strictly by "Еврей" misses up to half of all records!'
        ),
        'pamyat_naroda_openlist_queries': [
            f'{primary_cyr} + [NO nationality filter]',
            f'{primary_cyr} + Еврей',
            f'{primary_cyr} + Тат',
            f'{primary_cyr} + Горский еврей',
            f'{primary_cyr} + Иранец',
            f'{primary_cyr} + Перс',
        ],
    }

    # 3. Persian 1925 Reza Shah Law expansion
    persian_expansion = {
        'trap_name': 'Iran 1925 Reza Shah Mandatory Surname Law (Sajl-e Ahval / ثبت احوال) Split-Brother Trap',
        'explanation': (
            'Before ~1925 (1304 SH), Iranian Jews did not carry fixed hereditary surnames — only patronymic chains '
            '(e.g. "Mousa ben Yaghoub Shirazi"). Under the 1925 civil registration law, TWO FULL BROTHERS often picked '
            'COMPLETELY DIFFERENT surnames (one chose his trade "Hakimian", the other his city "Shirazi" or father "Yaghoubi")!'
        ),
        'persian_script_candidates': latin_to_persian_candidates(raw_name),
        'detected_elements': [],
        'stripped_stem_variants': [],
        'structural_components': PERSIAN_SURNAME_COMPONENTS,
    }
    for suf in ('ian', 'iyan', 'pour', 'pur', 'zadeh', 'zada', 'i'):
        if low.endswith(suf) and len(low) > len(suf) + 2:
            stem = raw_name[:-len(suf)]
            persian_expansion['stripped_stem_variants'] = [
                stem, f'{stem}i', f'{stem}ian', f'{stem}zadeh', f'{stem}pour', f'ben {stem}',
            ]
            persian_expansion['detected_elements'].append(f'Suffix -{suf} attached to stem {stem!r}')
            break
    for cat in ('titles', 'trades', 'nisbas'):
        for item in PERSIAN_SURNAME_COMPONENTS[cat]:
            head = item.split('(')[0].split('/')[0].strip().lower()
            if head in low:
                persian_expansion['detected_elements'].append(f'Matched {cat[:-1]}: {item}')

    # 4. Mashhadi Anusim Double-Name Firewall
    mashhadi_firewall = {
        'trap_name': '1839 Mashhadi Anusim (Jadid al-Islam) Double-Name Firewall',
        'explanation': (
            'After the forced conversion of Mashhad\'s Jewish community in 1839 (Allahdad), families lived publicly as '
            'Shi\'a Muslims ("Jadid al-Islam") while practicing Judaism in secret. Every person carried TWO names: '
            '(1) Public Muslim/Iranian name (often Haji, Agha, Mirza, or Arabic-Persian given names on commercial deeds, '
            'Russian border passes, and Muslim marriage contracts) AND (2) Secret Hebrew name (used on secret Mashhadi '
            'ketubot, London/Jerusalem correspondence, and post-escape tombstones).'
        ),
        'corridor_cities': ['Mashhad (Iran)', 'Herat (Afghanistan)', 'Merv / Mary & Ashgabat (Turkmenistan)', 'Bukhara / Samarkand (Uzbekistan)', 'Baku (Azerbaijan)', 'Jerusalem (Bukharim/Mashhadi quarter)', 'London (furs/carpets)', 'Great Neck NY / Milan / Hamburg'],
        'required_action': 'Search BOTH the Muslim/Persian public name (including "Haji" / "Agha" / "Jadid") AND the Hebrew equivalent (e.g., Ibrahim↔Avraham, Ismail↔Shmuel/Yishmael, Musa↔Moshe, Yaqub↔Yaakov, Yusuf↔Yosef, Dawud↔David, Rahim↔Rahamim).',
    }

    out: dict[str, Any] = {
        'input_name': raw_name,
        'community_scope': comm,
        'cyrillic_variants': cyr_variants,
        'latin_variants': latin_variants,
    }
    if comm in ('all', 'mountain-jewish', 'baku-ashkenazi'):
        out['soviet_nationality_trap'] = soviet_trap
        out['azerbaijani_place_shifts'] = AZERBAIJANI_PLACE_SHIFTS
    if comm in ('all', 'persian', 'mashhadi'):
        out['persian_1925_surname_trap'] = persian_expansion
    if comm in ('all', 'mashhadi'):
        out['mashhadi_anusim_firewall'] = mashhadi_firewall
    return out


# =============================================================================
# 7. Community Archival Escalation Router (VERIFIED vs DOCUMENTED)
# =============================================================================

COMMUNITY_ROUTES: dict[str, dict[str, Any]] = {
    'mountain-jews-quba-dagestan': {
        'title': 'Mountain Jews (Juhuro) — Quba / Krasnaya Sloboda (Qırmızı Qəsəbə), Baku & Dagestan (Derbent, Aglobi, Madzhalis, Nalchik)',
        'why_soviet_databases_stalled': [
            '1) Nationality recorded as "Тат" (Tat) or "Горский еврей" instead of "Еврей" in Pamyat Naroda, OBD Memorial, OpenList & NKVD cards.',
            '2) Russification of Judeo-Tat patronymics into -ov/-ev surnames happened late (1880s–1920s); pre-1900 records list patronymics (`X ben Y` or `X оглы` / `сын Y`).',
            '3) Quba / Krasnaya Sloboda sits across Azerbaijan (ARDTA Baku) while Derbent / Aglobi / Nugdi / Madzhalis sit across the Russian border in Dagestan (CGARD Makhachkala).',
        ],
        'verified_live_tools': [
            {'source': 'SEFER Center SFIRA Epigraphy (sfira.org)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py sfira-epigraphy --cemetery caucasus', 'coverage': '9 Caucasus cemeteries surveyed (Abasava, Aglobi [76 published stones], Arag, Karchag, Kuba/Qırmızı Qəsəbə [2025 survey], Madzhalis, Mamrach, Nugdi, Khoshmenzil).'},
            {'source': 'Internet Archive — Kavkazskiy Kalendar (1845–1917)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py ia-persian-caucasus --query "Kavkazskiy kalendar" --scope caucasus', 'coverage': '26+ digitized Tsarist Caucasus almanacs naming local officials, rabbis, merchants & district boundaries.'},
            {'source': 'STMEGI Mountain Jewish Portal & Library (stmegi.com)', 'status': 'VERIFIED', 'coverage': 'Community histories, Krasnaya Sloboda/Derbent/Nalchik family memoirs, WWII soldier biographies & Judeo-Tat materials.'},
            {'source': 'Museum of Mountain Jews (jewish-museum.az)', 'status': 'VERIFIED', 'coverage': 'Krasnaya Sloboda / Quba museum in historic Six-Dome Synagogue; local family/community heritage center.'},
            {'source': 'Forum.j-roots.info Caucasus Subforum (f=130)', 'status': 'VERIFIED', 'coverage': 'Active Russian-language genealogical forum tracking ARDTA Baku & Dagestan archival index discoveries and fond numbers.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'ARDTA — Azerbaijan State Historical Archive (Baku)', 'status': 'DOCUMENTED', 'holdings': 'Baku Synagogue Metrical Books (Marriages 1888–1922, Births 1889–1922, Deaths 1889–1923); 1886 Transcaucasian Family Lists (Posemeynye spiski) & Kameralnye opisaniya for Baku, Quba, Shamakhi & Yelizavetpol uyezds.'},
            {'archive': 'Baku & Quba 2025 Digital Cemetery Survey', 'status': 'DOCUMENTED', 'holdings': '3,000+ Quba / Krasnaya Sloboda headstones surveyed in 2025 (see SFIRA cemetery id=37; contact SEFER Center for unpublished field database).'},
            {'archive': 'CGARD — Central State Archive of the Republic of Dagestan (Makhachkala)', 'status': 'DOCUMENTED', 'holdings': 'Derbent, Temir-Khan-Shura (Buynaksk), Petrovsk-Port (Makhachkala) & Kura/Kaitag-Tabasaran family lists, synagogue records & Tsarist municipal registries.'},
            {'archive': 'CAHJP Jerusalem (Central Archives for the History of the Jewish People)', 'status': 'DOCUMENTED', 'holdings': 'Rabbi Ya\'akov Yitzchaki (Derbent) Mountain Jewish historical archive & Caucasus community correspondence.'},
        ],
        'escalation_order': [
            '1. Re-run Pamyat Naroda & OpenList WITHOUT nationality filter (or with Тат / Горский еврей) via expand-names-traps.',
            '2. Query SFIRA (sfira-epigraphy) for Aglobi & check SEFER status for the 2025 Quba survey.',
            '3. Search STMEGI + forum.j-roots.info (f=130) for town/surname threads & ARDTA fond/opis/delo citations.',
            '4. Convert any Tsarist pre-1918 dates with convert-dates --from julian and request ARDTA 1886 Family Lists / Baku Metrical Books (1888–1923).',
        ],
    },
    'baku-ashkenazi-caucasus': {
        'title': 'Baku & Caucasus Ashkenazi / Georgian / Crimean Jewish Communities (Oil-Boom Migrants 1870s–1920s)',
        'why_soviet_databases_stalled': [
            '1) Ashkenazi oil engineers, physicians, clerks & merchants migrated to Baku, Tiflis, and Batumi from the Pale of Settlement (Ukraine, Belarus, Lithuania, Poland) — their parents\' records lie back in Pale guberniyas, while their children\'s vital acts sit in Baku Synagogue Metrical Books (1888–1923).',
            '2) 1918–1920 Azerbaijan Democratic Republic / Bolshevik shifts created parallel Baku municipal, German-Lutheran (mixed/converted), and Jewish records.',
        ],
        'verified_live_tools': [
            {'source': 'AIU Digital Library (Paris)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py aiu-library --query "Bakou"', 'coverage': 'Correspondence & reports touching Baku, Tiflis & Caucasus schools/relief.'},
            {'source': 'Internet Archive — Kavkazskiy Kalendar & Directories', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py ia-persian-caucasus --query "Baku" --scope caucasus', 'coverage': 'Civil servants, guild merchants, doctors, and lawyers listed annually in Tiflis/Baku directories.'},
            {'source': 'Forum.j-roots.info Caucasus Subforum (f=130)', 'status': 'VERIFIED', 'coverage': 'Shared researcher indexes of Baku Ashkenazi & Mountain Jewish synagogue books.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'ARDTA Baku — Baku Synagogue Metrical Books', 'status': 'DOCUMENTED', 'holdings': 'Exact coverage: Marriages 1888–1922, Births 1889–1922, Deaths 1889–1923 (critical: frequently records Pale hometown/meshchanin registration!).'},
            {'archive': 'Azerbaijan State Archive (ARDA) & ASAN / ZAGS (post-1920)', 'status': 'DOCUMENTED', 'holdings': 'Soviet-era civil ZAGS records (100-year privacy rules apply for recent births) & 1920s Baku housing/workbooks.'},
            {'archive': 'National Archives of Georgia (Tbilisi)', 'status': 'DOCUMENTED', 'holdings': 'Tiflis & Batumi Ashkenazi + Georgian Jewish synagogue metrical books & Tsarist Caucasian Viceroyalty police/passport files.'},
        ],
        'escalation_order': [
            '1. Check Kavkazskiy Kalendar on Internet Archive for merchants, doctors, or officials in Baku/Tiflis/Yelizavetpol.',
            '2. Order/inspect Baku Synagogue Metrical Books (1888–1923) in ARDTA to recover the ancestor\'s Pale of Settlement soslovie hometown (e.g. "Minsk meshchanin").',
            '3. Convert all pre-1918 Julian dates with convert-dates --from julian before bridging back to JewishGen / LitvakSIG / Ukraine.',
        ],
    },
    'iran-persian-cities': {
        'title': 'Persian / Iranian Jews — Tehran, Isfahan, Shiraz, Kashan, Yazd, Hamadan, Kermanshah, Golpayegan, Urmia (Nash Didan)',
        'why_soviet_databases_stalled': [
            '1) Iran had NO nationwide civil surname registration before ~1925 (1304 SH, Reza Shah Sajl-e Ahval). Brothers frequently adopted completely different surnames!',
            '2) Cemetery stones and Shenasnameh identity books use Iranian Solar Hijri (Shamsi) or older Lunar Hijri (Qamari) dates — never Gregorian.',
            '3) Urmia / Salmas / Mahabad Jews spoke Neo-Aramaic (Nash Didan / Lishan Didan), distinct from Judeo-Persian communities of central/southern Iran.',
        ],
        'verified_live_tools': [
            {'source': '7Dorim Memorial Database (7dorim.com/memorial)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py 7dorim-graves --query "Shirazi"', 'coverage': '9,307+ graves & grave photos across Tehran Beheshtiyeh, Isfahan, Shiraz, Kashan, and Giliard (Damavand), with automatic Shamsi->Gregorian conversion.'},
            {'source': 'AIU Digital Library Paris (bibliotheque-numerique-aiu.org)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py aiu-library --query "Ispahan"', 'coverage': '699+ hits for Teheran, 230+ for Ispahan, plus Chiraz, Hamadan, Kermanchah, Cachan, Yezd (1898–1978 school rolls, teacher letters, community censuses).'},
            {'source': 'Internet Archive — Judeo-Persian & AIU Bulletins', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py ia-persian-caucasus --query "Jews of Iran" --scope persia', 'coverage': 'Digitized 19th–20th c. Iranian Jewish texts, Judeo-Persian works & travelogues.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'National Library of Israel (NLI) — Ktiv & Ketubot Collection', 'status': 'HTTP_403_BROWSER_ONLY', 'holdings': 'Isfahan ketubot from 1711+, Mashhad 1831+, Tehran 1839+, Shiraz & Hamadan marriage contracts with full Hebrew patronymics & witnesses (returns HTTP 403 to scripts — browse interactively!).'},
            {'archive': 'JDC Archives Names Database (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holdings': '1942–43 Tehran Children (Polish Jewish orphans in Tehran), 1948–55 Operation Ezra/Cyrus Aliyah airlifts, and 1979–80s Vienna/Rome HIAS/JDC Iranian Jewish refugee case files.'},
            {'archive': 'CAHJP Jerusalem (AIU Iran Microfilms & Community Archives)', 'status': 'DOCUMENTED', 'holdings': 'Microfilmed AIU Iran school rosters, Tehran/Shiraz/Hamadan community ledgers & Montefiore correspondence.'},
            {'archive': 'Center for Iranian Jewish Oral History (CIJOH) / JIMENA / Diarna', 'status': 'DOCUMENTED', 'holdings': 'Oral histories, family-album collections & mapped synagogues/cemeteries across Iran.'},
            {'archive': 'HebrewBooks.org', 'status': 'DOCUMENTED', 'holdings': 'Rabbinic eulogies, halakhic responsa & prenumeranten subscriber lists mentioning Persian/Bukharan rabbis and notables.'},
        ],
        'escalation_order': [
            '1. Run expand-names-traps --community persian to map Latin surnames to Persian stems and strip 1925 suffixes.',
            '2. Query 7dorim-graves (Tehran Beheshtiyeh + Isfahan/Shiraz/Kashan/Giliard) — inspect the actual gravestone photo JPG for Hebrew `X ben Y`!',
            '3. Query aiu-library in French orthography (Teheran, Ispahan, Chiraz, Hamadan, Kermanchah, Cachan, Yezd).',
            '4. Open NLI Ketubot & JDC Archives interactively in a browser (automated bots receive HTTP 403).',
        ],
    },
    'mashhadi-anusim': {
        'title': 'Mashhadi Anusim (Jadid al-Islam, post-1839 Allahdad) — Mashhad, Herat, Merv/Ashgabat, Bukhara, Baku, Jerusalem, London, Great Neck NY',
        'why_soviet_databases_stalled': [
            '1) Every Mashhadi Jew carried a PUBLIC Muslim name ("Haji/Agha X") AND a SECRET Hebrew name ("Y ben Z") from 1839 until well into the 20th century.',
            '2) Endogamous merchant clans operated a tightly connected diaspora triangle across Mashhad ↔ Herat (Afghanistan) ↔ Merv/Ashgabat (Russian Turkmenistan) ↔ Baku ↔ Jerusalem ↔ London.',
        ],
        'verified_live_tools': [
            {'source': '7Dorim Memorial Database', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py 7dorim-graves --query "مشهد"', 'coverage': 'Includes Mashhad historical entries and Tehran Beheshtiyeh burials of Mashhadi-origin families.'},
            {'source': 'AIU Digital Library (Paris)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py aiu-library --query "Meched"', 'coverage': 'Reports on Mashhad, Khorasan & Central Asian trade/refugee movements.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'NLI Ketubot & Ktiv Manuscripts', 'status': 'HTTP_403_BROWSER_ONLY', 'holdings': 'Mashhad secret ketubot (1831+ onward) preserving Hebrew lineages alongside Jadid names.'},
            {'archive': 'Montefiore Censuses (1839–1875) & Ottoman Nüfus (FamilySearch 4496121) / IGRA', 'status': 'DOCUMENTED', 'holdings': 'Mashhadi families who settled early in Jerusalem (Bukharim / Mashhadi quarter) appear in Montefiore & Ottoman registers!'},
            {'archive': 'UK National Archives (TNA) HO 144 Naturalizations & British India (IOR)', 'status': 'DOCUMENTED', 'holdings': 'Mashhadi carpet/fur merchants in London, Bombay & Calcutta (including British protégé passports in Khorasan/Merv).'},
            {'archive': 'Mashhadi Jewish Community of Great Neck NY / Tel Aviv Archive', 'status': 'DOCUMENTED', 'holdings': 'Extensive preserved family trees & clan oral histories documenting the 1839 Mashhad clans.'},
        ],
        'escalation_order': [
            '1. Run expand-names-traps --community mashhadi to pair public Muslim/Iranian names with secret Hebrew names.',
            '2. Trace the 7-city corridor: Mashhad -> Herat -> Merv/Mary & Ashgabat (Soviet Turkmen archives / 1937–38 Iranian Operation) -> Baku -> Jerusalem (Montefiore/Nüfus) -> London (TNA HO 144).',
            '3. Check NLI Ketubot interactively in browser for Mashhad 1831+ marriage contracts.',
        ],
    },
    'iran-baku-turkmenistan-corridor': {
        'title': '1900–1945 Iran ↔ Baku / Lankaran / Astara ↔ Turkmenistan (Mary/Merv/Ashgabat) Border Corridor & 1937–38 "Iranian Operation"',
        'why_soviet_databases_stalled': [
            '1) Tens of thousands of Persian/Iranian Jews migrated north to Baku, Lankaran, Astara, Nakhchivan, and Mary/Ashgabat (Turkmenistan) for oil/rail/cotton commerce (1890s–1920s) while keeping Iranian passports (persidskiy poddannyy).',
            '2) In the 1937–38 Stalinist "Iranian Operation" (NKVD Order No. 00485 / Politburo Jan 1938 decree), Iranian-subject Jews were arrested or deported to Kazakhstan/Siberia OR expelled back to Iran under nationality "Иранец" / "Перс" — NOT "Еврей"!',
            '3) Conversely, in 1942–43, ~1,000 Polish Jewish "Tehran Children" arrived in Iran via Krasnovodsk (Turkmenbashi) -> Bandar Pahlavi -> Tehran!',
        ],
        'verified_live_tools': [
            {'source': '7Dorim Memorial Database', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py 7dorim-graves --query "کهن"', 'coverage': 'Tracks Iranian-side burials of families expelled from Baku/Turkmenistan in 1938 or returning to Tehran.'},
            {'source': 'Internet Archive — Caucasus & Central Asia Directories', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py ia-persian-caucasus --query "Baku" --scope caucasus', 'coverage': 'Pre-1917 Persian-subject merchant listings in Kavkazskiy Kalendar.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'OpenList (openlist.wiki) & Kazakhstan/Uzbekistan Special-Settler Archives', 'status': 'DOCUMENTED', 'holdings': 'Search Cyrillic surnames WITHOUT "Еврей" filter — test nationality "Иранец" / "Перс" and birthplaces "Иран", "Персия", "Тегеран", "Мешхед", "Баку", "Мары", "Ашхабад".'},
            {'archive': 'JDC Archives Names Database (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holdings': '1942–43 Tehran Children & WWII Polish-Jewish refugees in Iran + 1948–55 Tehran transit camps.'},
            {'archive': 'ARDTA Baku & Iranian Foreign Ministry / Consular Registers (Baku / Ashgabat)', 'status': 'DOCUMENTED', 'holdings': '1920s–1938 Soviet residency permits (vid na zhitelstvo dlya inostrantsev) & Persian consulate lists.'},
        ],
        'escalation_order': [
            '1. Run expand-names-traps to generate Cyrillic queries paired with Иранец / Перс / Тат.',
            '2. Check OpenList & regional NKVD/Kazakhstan deportation lists for 1937–38 "Iranian Operation" arrests.',
            '3. Check the Iran side (7Dorim + JDC Tehran lists) for family members expelled south across Astara or Bajgiran in 1938.',
        ],
    },
    'persian-caucasus-to-israel-diaspora': {
        'title': 'Sideways Diaspora Bridge: Israel (1880s–1980s Aliyah), Bombay/Calcutta & UK/US Escape Corridors',
        'why_soviet_databases_stalled': [
            '1) When primary records inside Iran or Azerbaijan/Dagestan are inaccessible, sibling/cousin branches who made Aliyah to Ottoman/Mandate Palestine or Israel (or traded via Bombay/Calcutta/London) left complete accessible records naming BOTH parents and the exact ancestral birth city!',
        ],
        'verified_live_tools': [
            {'source': 'AIU Digital Library (Paris)', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py aiu-library --query "Teheran"', 'coverage': 'Tracks AIU graduates, teachers & emigrants across Iran, Baghdad, Bombay & Jerusalem.'},
            {'source': '7Dorim Memorial Database', 'status': 'VERIFIED', 'cli_command': 'uv run scripts/caucasus_persian_jewish_cli.py 7dorim-graves --query "Hakim"', 'coverage': 'Recover Tehran/Isfahan/Shiraz burial photos of parents who stayed behind while children emigrated.'},
        ],
        'documented_offline_and_restricted_archives': [
            {'archive': 'Israel State Archives (archives.gov.il) & MyHeritage Free Israeli Immigration Lists (1919–1960s)', 'status': 'DOCUMENTED', 'holdings': 'Mandate immigration certificates, border crossings & 1948–1960s Aliyah manifests (Iran, Iraq, USSR/Azerbaijan).'},
            {'archive': 'Montefiore Censuses (1839–1875), Ottoman Nüfus (FamilySearch 4496121) & IGRA', 'status': 'DOCUMENTED', 'holdings': 'Pre-1917 Persian/Shirazi/Mashhadi/Dagestani/Georgian Jewish families in Jerusalem (e.g., Nahalat Shimon, Bukharim, Shevet Tzedek).'},
            {'archive': 'Gravez.me & BillionGraves Israel', 'status': 'DOCUMENTED', 'holdings': 'Israeli headstones (Har HaMenuchot, Holon, Kiryat Shaul, Petah Tikva) engraving Hebrew `X ben Y` + Iranian/Caucasus origin city!'},
            {'archive': 'JDC Archives (search.archives.jdc.org)', 'status': 'HTTP_403_BROWSER_ONLY', 'holdings': '1948–55 Tehran Aliyah camps & 1979–80s Vienna/Rome HIAS/JDC Iranian escape files (browser-only).'},
            {'archive': 'British India Office (FIBIS / BL IOR) & UK TNA HO 144', 'status': 'DOCUMENTED', 'holdings': 'Persian/Shirazi/Mashhadi & Baghdadi commercial corridor through Bombay, Calcutta & London.'},
        ],
        'escalation_order': [
            '1. Trace any cousin/sibling branch that reached Israel (ISA, MyHeritage free Aliyah lists, Gravez.me, IGRA, Montefiore Censuses).',
            '2. Use Hebrew `X ben Y` from Israeli headstones to verify exact father & mother names.',
            '3. Check JDC Vienna/Rome 1979–80s HIAS/JDC transit files (interactive browser) for post-Revolution Iranian emigrants.',
        ],
    },
}


def cmd_route_community(args: argparse.Namespace) -> dict[str, Any]:
    data = COMMUNITY_ROUTES[args.community]
    return {
        'community_key': args.community,
        'status': 'VERIFIED_ROUTING_PLAYBOOK',
        **data,
    }


# =============================================================================
# CLI Entrypoint
# =============================================================================

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description='Azerbaijani / Mountain Jewish (Juhuro) & Persian / Iranian Jewish Genealogy CLI'
    )
    sub = p.add_subparsers(dest='cmd', required=True)

    p1 = sub.add_parser('7dorim-graves', help='Live query of 7Dorim Iranian Jewish Cemetery Memorial')
    p1.add_argument('--query', required=True, help='Persian script or Latin name/surname (e.g. "کهن" or "Shirazi")')
    p1.add_argument('--city', default='', help='Optional city filter: isfahan, shiraz, giliard, kashan, or Persian')
    p1.add_argument('--limit', type=int, default=20)
    p1.add_argument('--output', default='')

    p2 = sub.add_parser('sfira-epigraphy', help='Live query of SEFER SFIRA Caucasus & Mountain Jewish cemetery epigraphy')
    p2.add_argument('--query', default='', help='Optional person/cemetery query (Cyrillic, Hebrew, or Latin)')
    p2.add_argument('--cemetery', default='caucasus', help='Caucasus cemetery ID or slug (aglobi, kuba, abasava, arag, karchag, madzhalis, mamrach, nugdi, khoshmenzil, caucasus, all)')
    p2.add_argument('--limit', type=int, default=20)
    p2.add_argument('--output', default='')

    p3 = sub.add_parser('aiu-library', help='Live query of Paris Alliance Israélite Universelle Digital Library')
    p3.add_argument('--query', required=True, help='French/Latin search term (e.g. Teheran, Ispahan, Chiraz, Hamadan, Bakou)')
    p3.add_argument('--limit', type=int, default=20)
    p3.add_argument('--output', default='')

    p4 = sub.add_parser('ia-persian-caucasus', help='Live Internet Archive search for Caucasus/Persian Jewish primary texts')
    p4.add_argument('--query', required=True, help='Search term (e.g. "Kavkazskiy kalendar", "Jews of Iran")')
    p4.add_argument('--scope', default='all', choices=['all', 'caucasus', 'persia'])
    p4.add_argument('--mediatype', default='texts', choices=['texts', 'all'])
    p4.add_argument('--limit', type=int, default=20)
    p4.add_argument('--output', default='')

    p5 = sub.add_parser('convert-dates', help='Convert dates across Shamsi, Qamari, Hebrew, Julian & Gregorian')
    p5.add_argument('--from', dest='from_cal', required=True, choices=['shamsi', 'qamari', 'hebrew', 'julian', 'gregorian'])
    p5.add_argument('--date', required=True, help='Date as YYYY-MM-DD (or "5 Iyar 5708" for Hebrew)')
    p5.add_argument('--output', default='')

    p6 = sub.add_parser('expand-names-traps', help='Expand Soviet Tat/Jew traps, Juhuro Russification, 1925 Iran & Mashhadi Anusim names')
    p6.add_argument('--name', required=True)
    p6.add_argument('--community', default='all', choices=['mountain-jewish', 'baku-ashkenazi', 'persian', 'mashhadi', 'all'])
    p6.add_argument('--output', default='')

    p7 = sub.add_parser('route-community', help='Get VERIFIED vs DOCUMENTED archival escalation playbook by community')
    p7.add_argument('--community', required=True, choices=list(COMMUNITY_ROUTES.keys()))
    p7.add_argument('--output', default='')

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        '7dorim-graves': cmd_7dorim_graves,
        'sfira-epigraphy': cmd_sfira_epigraphy,
        'aiu-library': cmd_aiu_library,
        'ia-persian-caucasus': cmd_ia_persian_caucasus,
        'convert-dates': cmd_convert_dates,
        'expand-names-traps': cmd_expand_names_traps,
        'route-community': cmd_route_community,
    }
    result = handlers[args.cmd](args)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(payload + '\n')
        print(f'Wrote {args.output} ({args.cmd})')
    else:
        print(payload)


if __name__ == '__main__':
    main()
