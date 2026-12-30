# The ledger

The ledger is the project. The tree is an output of it. An agent that finds a record and does not log it has done nothing, because the next agent will open the same book.

**Look before the first search: `family.py brief`, then `family.py brief . NAME`. Log each finding as it happens.** If the session is interrupted, what is in the ledger is all that survives.

## The files

| File | Holds | Grows |
|---|---|---|
| `docs/method.md` | The rules this project works by, and the owner's dated rulings | Rarely, and only with a ruling |
| `docs/sources.md` | **Index.** One row per site: what it has, access, how to search it well, which log entries used it. One row per person: what is documented, what is missing, what was really searched, and what is worth repeating and how | Every round |
| `docs/results.md` | The full log: one numbered entry per search session, with exact queries, links, quotes, translations, what fits and what does not | Every round, append only |
| `searches.md` | The coverage matrix: place × site, one status word per cell (below) | Every round |
| `tree.json` | People, facts, sources and links, each link with its grade. `family.py check` works out what holds | Every round |
| `docs/links.md` | Only without Python: one row per link, with grade, why, and whether everything below it holds | When a grade changes |
| `doubts.md` | What does not fit, both versions, which is stronger, and the one paper or answer that would settle it | When a conflict appears or closes |
| `docs/archives.md` | Archives and record sets not yet used, with what they hold and how to reach them | When one is found or exhausted |
| `docs/regions/<place>.md` | Per-region guide: which records exist for that place and era, where they are, what they are called locally | When a new region opens |
| `docs/lanes.md` | The parallel work plan and the claims table, which `family.py take` and `drop` keep | Every session that starts or stops |
| `docs/rejected.md` | Candidates looked at and rejected, and the namesake registry, with the reason for each and what would reopen it | When one is rejected |
| `docs/ask-owner.md` | The queue of lookups only the owner can run, in order, and the paid queue with prices | Every round |
| `docs/friction.md` | Workflow failures, not findings: the ignored filter, the file that was a login page | When one bites |
| `originals/`, `docs/moving.json` | Old work that was brought in, and the state of each file. `moving.py` keeps the list: `references/moving.md` | When old work comes in |
| `docs/inbox/<lane>.md` | One file per lane, written by that lane's session, merged later | Per lane |

Small project: the same content in fewer files is fine. What is not optional is the **negative log** and the **per-site "how to search it well"** column.

## The three columns people skip

**"Not a real negative."** A zero result has four causes: the record is not there, the record is there but the index does not cover it, your query was wrong, or this kind of record would never have named the person. A land tax roll lists the taxpayer, so its silence about his wife says nothing. Write which one you believe and why. Mark a zero that cannot be trusted as *partial*, and write what would make it a real negative (sign in, read the images, test with a known hit). A site that is known to hide known graves can never return a trustworthy zero.

**"How to search it well."** Per site, the behaviour that cost you an hour: filters that are silently ignored, a two-word query that returns a false zero, a wildcard form that works, a URL shape that beats the search box, a wait time under which the site returns an empty page, an error code that means "it did not run" rather than "nothing found". This column is the single most valuable thing in the ledger.

**"Later entry replaces earlier."** When a new entry overrides an older one, say so explicitly with both numbers. Otherwise two contradictory entries sit in the log forever and the next reader picks the wrong one.

## One line per page opened

A downloaded register that nobody read is not a searched register. **Every page you open gets a line, including the pages that say nothing**: film or book id, the page or image range, what was on it, and what you were looking for. Thirty lists downloaded and left unread look identical in a repository to thirty lists that were read.

A results list is a set of pages too. Log how much of it you read: "first page, 20 of 134" is *partial*. Check that page two really shows different rows, because some sites ignore the page setting in the address and serve page one again.

For a long browse, log the range covered and the range left: "images 1 to 120 of the first parish read, 121 to 300 of the second not". The next session continues instead of starting over.

## Entry shape

`scripts/family.py log` writes the frame of an entry and its number. Give `--for` the id of the person whose parents you were after, so that `family.py next` can show it. Add the quote and the reasoning under it.

```
### 12. FamilySearch, civil births of the county, 28 Dec 2026
Query: surname `Almási`, place Bodrogfalva, 1880 to 1890, no exact on parents.
Opened: film 1234567, images 40 to 96 (Bodrogfalva).
Found: Margit Almási, b. 3 May 1884, father Mór, mother Vilma Varga.
  Quote: "<as written>" / <translation>.
Fits: town, father's name, the 1881 marriage (entry 6).
Does not fit: the family says the next village, not this one; mother's trade absent.
Not found: no Almási or Varga marriage 1900 to 1920. Zero trusted: yes, the
  control query `Alma*` returned 14 rows on the same film.
Grade effect: Margit to Mór stays C. The marriage record would make it B.
```

## Requests that are out

An archive can take months to answer, and then nobody remembers the question. So `family.py log --status asked` wants two more things: `--why`, what the answer will decide, and `--next`, what to do when it comes. `family.py brief .` shows every open request until it is answered, the oldest first.

When the answer comes, run `family.py asked . NUMBER`. It shows the request and where those people stand now. Then log what the answer says, with `--answers NUMBER`. "We have nothing" is an answer too: log it `partial`, unless they say exactly what they searched. If lanes are merged and an entry gets a new number, change the `Answers:` line that points to it.

## Rejected matches

Keep a list of every candidate you looked at and rejected, with the reason: a stone number, a row id, the father's name that did not match. Without it, the same candidate is re-found and re-argued every few weeks, and eventually someone accepts it.

## A tree file as well as a log

Keep the tree itself in one machine-readable file (JSON or GEDCOM) with, per person, the fact marks and a source id per fact, so the page and the exports are generated from it rather than hand-maintained. Keep two exports when any living person is in it: a private one and a shareable one with living people's names and dates removed. `scripts/family.py share` makes the second one.

## One set of status words

The same six words everywhere, in the matrix cell, the log entry and the coverage row:

| | Means |
|---|---|
| **read** | Every relevant line was inspected. The only status that supports "not there". |
| **found** | Read, and something useful came out. |
| **partial** | Some of it was read, or the zero cannot be trusted. Say which, and what would make it *read*. |
| **blocked** | The site, the account or the paywall refused. Not the same as "not found". |
| **not searched** | Never opened. Includes "the set exists but is not filmed". |
| **asked** | A letter, request or paid order is out. It is waiting, not missing: do not order or search the same thing again. Add who, when and what was asked. See "Requests that are out". |

Where a set is read and genuinely does not cover those years, write **gap confirmed** beside *read*: it closes the question permanently rather than inviting a repeat.

Check what you actually saved. A sign-in wall or a bot check is often saved as a `.jpg` or a `.pdf` that looks like a record until you open it. Hashing saved files catches the same page downloaded twice under two names.

## Citations attach to the claim

A citation belongs to the assertion it supports, not to the person as a whole. "Birth date: 3 May 1884 [entry 6]" is a citation; a person with a list of six sources at the bottom is not, because nobody can tell which source said what, and when one of the six is disproved, nothing can be undone cleanly.

Give each source its own note, with every identifier it has (archive, collection, film, volume, page, act, URL, the site's own record id). Search those notes before adding a new one. Two records that look alike but are not the same point at each other as distinct.

## Merges and placeholders

- A merge is reversible: keep both names as aliases, redirect the old id, and record what to split back if it turns out wrong.
- Spelling variants you generated to search with are **search aids, never recorded aliases**. Only a form that appears in a real record becomes an alias.
- Where parents are known but one is unnamed, use an explicit placeholder ("unknown wife of X"), and keep one list of children per mother. Never leave children attached to a father alone when the records imply two mothers.

## Guards

Run automated checks after any turn that changed the data: impossible dates, relationship cycles, broken citation ids, duplicate names, leftover merge markers, people with no source. Never silence a warning by resetting the baseline. Fix it, or write down why it is expected.

## Keep the grading out of the prose

The biography of a person states the findings. The grades, the rejected candidates and the process history live in the links file and the log. Mixing them makes the page unreadable and the audit impossible.

## The coverage row

Negative coverage is a record in its own right, with its own id. Per row: repository, place, series, years, the names checked, the **positive control query and its result**, the scope, the date, and one of the six status words above. A negative with no positive control recorded is not a negative.

Keep **not searched (blocked)** apart from **not found**. They lead to completely different next actions.

## Images and frames

Images get two extra words of their own, since a page can be opened and still not read: `contact sheet` (seen small) and `unreadable` (opened, illegible). Both count as *partial* in the matrix. For film and case files, record the frame or column range read and **the frame to resume from**; opening a frame is not reading it. A landmark map of a roll (which frame begins which year) makes the next browse much cheaper, but verify a landmark by eye before trusting it. Re-check a sample of what you rejected from contact sheets.

## Dates and places as stored

- Keep the **raw date string as written**, plus the earliest and latest it could mean. Old-style split years stay as written.
- Store a place under the jurisdiction it had **at the time**, with the modern name in its own field. Keep where an event happened apart from where a person came from.
- Note who the **informant** was on each civil record, where the record says.

## Writing order

Raw observations first, conclusions second, in separate places. And never rewrite a shared data file from a copy you loaded before someone else's change. Re-read it, then apply your delta.

## The shape of tree.json

People hold their own facts. Links are separate, because the grade, the reason and the sources belong to the **link**, not to either person. `scripts/family.py check` reads this shape:

```
{
 "subject": "P1",
 "sources": {"S1": {"title": "Birth act 41", "seen": "image", "link": "https://..."}},
 "places": {"Bodrogfalva": [48.29, 21.44]},
 "people": [{"id": "P3", "name": "Mor Almasi", "surname": "Almasi", "sex": "m", "status": "dead",
   "facts": [{"type": "birth", "date": "1884-05-03", "place": "Bodrogfalva", "mark": "d", "source": "S1"}]}],
 "links": [{"child": "P3", "parent": "P5", "kind": "birth", "grade": "A", "why": "Act 41 names the father",
   "sources": ["S1"], "settles": ""}]
}
```

- `seen` is what was really opened: `image`, `index` (also a transcript or a book), `told`, `compiled` (an online tree or family history). It caps the grade: A needs an image, B needs an image or an index.
- **A search result is not a source.** The few words that a search engine shows under a link are a lead, not `index`: they can be old, cut, or from another person on the same page. Open the page. If it does not open, log the search with `--status blocked`, and give no fact that source.
- A source has a `link`, or `held_by` with who has the paper.
- `status`: `dead`, `living` or `unknown`. Unknown is treated as living, unless a death, a birth or a child's birth shows otherwise. A guess never does.
- `date` stays as the record gives it. `1884-05-03`, `1884` and `about 1884`, `before 1884`, `between 1884 and 1886` are understood. Other words are kept and shown as written.
- `private`: `true` keeps a person off every shared copy, even if they died.
- `names`: every other form that a real record uses. The scripts look for these too when they keep living people out.
- A `marriage` fact goes on one of the two people, with the other's id in `with`.
- `places` is optional: the latitude and longitude of each name that the facts use, for the map. `references/page.md`.
- Use ids like `P12`. The page keeps them, and an id that is a name gives the person away.
- `settles` is the one record that would decide a Bf, C or D link.
- `kind`: `birth`, `adoptive`, `step`, `guardian`. A wrong link stays with the grade `disproved`.
- `private` on one fact or event keeps only that off every shared copy. The copy says that something was withheld, and not what kind.
- Add any other field you need, such as `quote`, `act`, `informant` or `place_now`. The checker ignores it and the shared copy leaves it out.

### Shared events

What happened to several people is written once, in `events`, beside `people` and `links`. The page and the copies show it for everyone in it, and the timeline shows it once.

```
"events": [{"id": "E1", "type": "immigration", "date": "1921-04", "place": "Haifa", "people": ["P3", "P4"], "mark": "d", "source": "S2"}]
```

- `mark` and `source` work as in a fact. They speak for everyone listed, so list only the people whom the source names.
- Birth, baptism, marriage, death and burial are never events. They stay facts of one person: whoever came to a funeral did not die.
- Do not write the same thing as a fact too. An event proves no parent link.
- GEDCOM has no shared event, so an export writes it on each person, with the others in a note.

A complete invented example is in the [skill's repository](https://github.com/OrenSegal/stemfast/blob/main/examples/tree.json).

## Starting a project that has no ledger

```
python3 <skill folder>/scripts/family.py init .
```

It makes `tree.json` and the files above, and keeps any file that exists. Then put the interview into the log as entry 1. From a GEDCOM file, use `family.py import FILE.ged . --subject NAME` instead. It makes the same files, marks every fact `f` (the file says so) and every link D, keeps the file's "private" marks, and lists any third birth parent in `doubts.md`. It does not read notes or photos.

Without Python, make these by hand:

`docs/links.md`

```
| Child | Parent | Kind | Grade | Why | Holds | What would raise it |
|---|---|---|---|---|---|---|
```

`doubts.md`

```
| # | The question | Version A (and its source) | Version B | Stronger, and why | Settles it |
|---|---|---|---|---|---|
```

`searches.md`

```
| Place | Site A | Site B | Site C |
|---|---|---|---|
```
One status word per cell, from the six above.

`docs/lanes.md`

```
| Site or shared file | Claimed by | Since |
|---|---|---|
```

`docs/sources.md`

```
| Site and URL | What it has for this family | Access | How to search it well | Entries |
|---|---|---|---|---|
```
and below it, one row per person:
```
| Person | Documented | Missing | Real negative | Worth repeating, and how |
|---|---|---|---|---|
```

`docs/rejected.md`, `docs/ask-owner.md` and `docs/friction.md` start as plain dated lists.
