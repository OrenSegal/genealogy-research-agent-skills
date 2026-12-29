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

Exit code 4 means the site is closed. Exit code 5 means the search holds the full name of someone in `tree.json` who may be living, and nothing was sent. **None of these is a zero.** Log *blocked*. `lookup.py reopen HOST` is only for when the owner says so.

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
| For a second opinion on a GEDCOM file | `gps_proof_cli gedcom-inspect`, then `gedcom-bottlenecks` |

## Free keys and the Library of Congress

`scripts/archives.py` searches four archives that give free keys, and the fire insurance maps, which need none. `archives.py keys` shows what is missing and where to ask.

| Name in `.env` | Opens | How to get it |
|---|---|---|
| `GOVINFO_API_KEY` | Printed reports of the US Congress, such as private pension and land claims | At once, https://api.data.gov/signup/ |
| `DPLA_API_KEY` | US libraries and museums, searched together | At once, https://pro.dp.la/developers |
| `NARA_API_KEY` | US National Archives catalogue. 10,000 searches a month; over that, the key stops until the next month | Email Catalog_API@nara.gov with your name in the catalogue |
| `NYPL_API_TOKEN` | New York Public Library: directories, maps, photos | https://api.repo.nypl.org/sign_up |
| `EUROPEANA_API_KEY` | European archives and newspapers. The bundled Europeana searches use it by themselves | Account first, then https://www.europeana.eu/en/account/api-keys |
| `LOC_USER_AGENT` | Library of Congress site, newspapers included. The bundled searches there use it by themselves | Email, below |

- **The owner asks for each key**, in their own name, and puts it in `.env` in the project folder, one `NAME=value` per line. Never in the chat, a command, a log or git. `family.py init` makes a `.gitignore` for it. In several worktrees, set `GENEALOGY_ENV` to one shared file.
- **A project that needs more can ask.** The National Archives has a higher limit for a stated use. (kit)
- **A key is not a wider licence.** Stay inside the limit. The National Archives asks programs not to store what its API returns (kit): log the title and the link, and open the record there.
- **GovInfo's private laws start in 1995.** For the nineteenth century use `--in SERIALSET`. It is still being scanned, with gaps between 1817 and 1994, so a zero there is *partial*.

**The letter to the Library of Congress.** It blocks programs until it gives you a name to send, called a User-Agent. The owner emails compdataservices@ask.loc.gov, once. The web form at https://ask.loc.gov/dataservices was reported closed on 28 December 2026 (kit). One person had an answer in about 12 hours.

> Private, non-commercial family history research with the loc.gov JSON API (`?fo=json`), including Chronicling America. Automated requests from my connection get HTTP 403 (`cf-mitigated: challenge`). Could you please issue an allowlisted User-Agent? I send at most one request every 5 seconds and stop at a 403 or 429.

`lookup.py` keeps that promise. After the answer is in `.env`, run `lookup.py reopen www.loc.gov`.

**Fire insurance maps** (Sanborn), most US towns, building by building:

```
python3 <skill folder>/scripts/archives.py maps --state Illinois --city Springfield
python3 <skill folder>/scripts/archives.py maps --state Illinois --sheets sanborn02163_002
```

The first run saves a list of about 70 MB in `.cache/`. A map shows the house, not who lived in it. Bring the address from a census or directory of the same years, and check that the street was not renumbered.

## How far to trust them

- What a script says about a region, a name or a record set is a **lead**, grade D, until you see it in a record or an official page. We did not check the tables.
- An answer from an API is an **index**, never an image. It can support B, not A.
- Their own A to D grades mean something else. Use the grades in `SKILL.md`.
- Test a zero here as you would on a site.
- What you type is sent to the API you call. With the owner's ruling, `--living-ok` before the script name lets a living person's name through. Only full names in `tree.json` are caught, so the rule is still yours to keep.

On 28 December 2026 we ran one real search on each of 35 APIs. 31 answered with real rows. The heritage API of Sweden failed on a certificate on our machine, the German name file (lobid) did not answer, Find & Connect sent a page instead of data and is now on the owner's list, and Wikidata's query service said "too many requests".

On 29 December 2026 the map search and a list of sheets worked. We had no keys, so the four key searches are tested only against invented answers.
