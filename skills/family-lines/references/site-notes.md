# How each site behaves

What cost us an hour on each site, so it does not cost you one. Read the row before the first search. Add what you learn to the project's own `docs/sources.md`.

**Where a note comes from**
- **used**: seen in our own research sessions, December 2026.
- **kit**: reported by the [Ethical Genealogy Agent Kit](https://github.com/starl3xx/ethical-genealogy-agent-kit) (MIT). We did not check it.
- **playbook**: reported in the research notes of another family project. We did not check it.

Sites change. If a note does not match what you see, trust the site and fix the note.

## False zeros

A zero on these sites often means the search did not work.

| Site | What gives a false zero | What works | From |
|---|---|---|---|
| FamilySearch index | "Exact" on a parent. The filter for the mother is often ignored | Surname and a tight range of years, nothing exact on the parents | used |
| FamilySearch films | A name search never reaches a film with no index. Searching the index by film number gives 0 | Open the film from the catalogue. If the catalogue search by place fails, search it by film number | used |
| FamilySearch full text | It does not cover every film | Read one name off an image of that film, then search for it. If it is not found, the film is not covered | used |
| JewishGen | Two words in "Any field" | The surname alone, then open each list. Or the town alone. `*middle*` works with "Is Exactly" | used |
| MyHeritage | The first page without signing in. The filter for the father leaves other rows in | Sign in, and count the pages you read | used |
| National Library of Israel, newspapers | Reading the page too soon. Error 520 means the search did not run | Wait. Take the date from the gravestone and read the next two months | used |
| Yad Vashem names | The place box | An address with `gn_last_name=` and `gn_place=`, each with its `gnt_...=yvSynonym`. Wait about 8 seconds | used |
| Yad Vashem names | Searching only for the person who died | Search also for who sent the page of testimony. They are often family, and name the town | playbook |
| JRI-Poland | The new site's test search covers less | The older site, `legacy.jri-poland.org` | playbook |
| JDC names index | A place in the query, because most rows have none | The name alone, in Latin letters | used |
| Montefiore censuses | A Hebrew spelling that is not the site's own. Old filters stay after "Reset" | Part of the name in Latin letters. Clear the boxes by hand | used |
| Arolsen online collection | `?s=` in the address filters nothing | The search box | used |
| Gravez | Graves that are known to exist are missing | Never treat a zero here as real | used |
| Geni | A place typed in the name box | The name alone. Trees there are leads, grade D | used |
| Find a Grave | `location=` in the address is often ignored | The cemetery's own search | kit |
| Internet Archive, search inside a book | A book that can only be borrowed returns an error that looks like zero | Read the printed index of the book | kit |
| Illinois marriage index | Results stop at 150 with no warning | One county at a time. Its terms forbid automatic searches | kit |

## Reading what you find

- **FamilySearch film viewer.** The page is drawn from tiles. A grey or soft picture is not loaded yet. Wait until every tile is there before you read or save. (used)
- **Index dates are often wrong.** We corrected dates and names from the image more than once. (used)
- **BillionGraves.** Ages and names were typed from the photo, sometimes wrongly. Going back to a stone we already knew gave us parents' names the first look had missed. (used)
- **Marriage acts first.** In the civil acts we read from the Rhineland, one marriage named four parents, with ages. Reading marriages backwards was the fastest way up. (used)
- **Alphabetical lists.** Many ship and voter lists are sorted within each part. Read only the pages of your letter. (used)
- **Consecutive certificate or row numbers** can mean one household. It is a lead, not proof. (used)
- **Printed forms and real pages differ.** A guide said a register's form asked for parents. The real pages did not. Open one page before you plan a long browse. (used)
- **1950 US census.** Several words in the name box mean "any of them". The people on the sample lines were asked more, including where their parents were born. (kit)
- **1880 US Soundex.** Only households with a child of ten or younger have a card. (kit)
- **1925 Iowa census.** It names both parents of each person, on a separate page of the booklet. (kit)
- **Ship arrivals.** The arrival and the oath are often a day or two apart. Check the unnumbered rows for infants. (kit)

## Who may search what

- **FamilySearch.** Its terms limit automatic use. The kit leaves the whole site to people. In our project the owner signed in and let the agent read search lists and film images, one page at a time, and never record or tree pages. The owner decides which, and it goes in `docs/method.md`.
- **FreeBMD, FreeCEN, FreeREG.** Access is "only permitted manually via the search page", and programs that enter the search are "strictly forbidden". Give the owner the words to type, not a ready-made link. (terms read 29 December 2026)
- **Matricula, ScotlandsPeople.** Their terms forbid automatic tools. Matricula names AI agents. The owner opens the pages. (terms read 29 December 2026)
- **Archion, Filae.** The same, reported by the kit.
- **US National Archives catalogue.** Its `robots.txt` forbids tools on the search page (checked 28 December 2026). With a free key, `archives.py nara` may search through the official API. Without one the owner searches.
- **Library of Congress.** It blocks programs that it does not know. How to ask for access, and what is open without it: `references/lookups.md`.
- **A tool's refusal may not be a person's.** Several sites that refused our tools opened normally for the owner. Hand over the address.
