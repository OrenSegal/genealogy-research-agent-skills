# The bundled lookup scripts

59 scripts by Jacob Cuthbertson, from [genealogy-agent-skills](https://github.com/ItIsCuthNotCup/genealogy-agent-skills) (Apache-2.0), unchanged. They cover name forms, calendars, old handwriting, record routes by country, and searches in public APIs.

**Always start them through `scripts/lookup.py`.** It enforces rules 2 and 3 of this skill, which the scripts alone do not: some of them read web pages that are not meant for programs, and some try again after "too many requests".

```
python3 <skill folder>/scripts/lookup.py find hungarian
python3 <skill folder>/scripts/lookup.py carpathian_danube_cli decode-danube-names --help
```

Run it from the family project's folder, so that a site that refuses is closed for every agent there (`closed-sites.json`). If you work in several worktrees, set `GENEALOGY_CLOSED_SITES` to one shared file.

| Label | What happens |
|---|---|
| offline | Works from tables inside the script. No network |
| api | Calls a published API |
| owner | Prints the address and stops, exit code 3. Put it in `docs/ask-owner.md` |

Exit code 4 means the site is closed. Exit code 5 means the search holds the full name of a living person in `tree.json`, and nothing was sent. **None of these is a zero.** Log *blocked*. `lookup.py reopen HOST` is only for when the owner says so.

## Good first choices

| You need | Try |
|---|---|
| Spellings of a surname | `surname_variants variants`, and `find names` for one language |
| A date in another calendar | `paleography_dates_cli convert-calendar`, `francophone_cli republican-date`, `find calendar` |
| Which records exist for a place | `find route`, then the word for the region |
| An old word or abbreviation | `paleography_dates_cli decode-archaic-term` |
| Dutch and Belgian records | `open_archives_cli openarch` |
| Deaths in France since 1970 | `francophone_cli insee-deaths` |
| Newspapers | `find newspapers` |
| A place that changed country or name | `place_resolver_cli border-shift-timeline`, `wikidata-place` |
| A second opinion on a GEDCOM file | `gps_proof_cli gedcom-inspect`, then `gedcom-bottlenecks` |

## How far to trust them

- What a script says about a region, a name or a record set is a **lead**, grade D, until you see it in a record or an official page. We did not check the tables.
- An answer from an API is an **index**, never an image. It can support B, not A.
- Their own A to D grades mean something else. Use the grades in `SKILL.md`.
- Test a zero here as you would on a site.
- What you type is sent to the API you call. With the owner's ruling, `--living-ok` before the script name lets a living person's name through. Only full names in `tree.json` are caught, so the rule is still yours to keep.

On 28 December 2026 we ran one real search on each of 35 APIs. 31 answered with real rows. The heritage API of Sweden failed on a certificate on our machine, the German name file (lobid) did not answer, Find & Connect sent a page instead of data and is now on the owner's list, and Wikidata's query service said "too many requests".
