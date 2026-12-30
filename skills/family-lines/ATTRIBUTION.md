# Where this came from

The text of this skill is in our own words, from our own project's method and logs, plus ideas read in the public genealogy skills below. We did not copy passages from any of them. Where a rule here matches one of theirs, the credit is theirs.

## Code by someone else

`scripts/vendor/genealogy-agent-skills/` holds 59 scripts by **Jacob Cuthbertson** ([ItIsCuthNotCup/genealogy-agent-skills](https://github.com/ItIsCuthNotCup/genealogy-agent-skills)), copyright 2026, Apache License 2.0, unchanged, with his `LICENSE` and `NOTICE`. That folder's parent has a README with the version and the two scripts left out. The list in `scripts/catalog.json` takes its descriptions from them.

`scripts/family.py`, `scripts/gedcom.py`, `scripts/lookup.py`, `scripts/archives.py`, `scripts/readings.py`, `scripts/moving.py`, `scripts/plaintext.py` and `scripts/page.py` are ours, MIT.

## Ideas

| Repository | Author | Licence | May its text be adapted? |
|---|---|---|---|
| [nachoiacovino/skills `skills/paper-trail`](https://github.com/nachoiacovino/skills/tree/main/skills/paper-trail) | Nacho Iacovino | MIT | Yes, with the notice |
| [sliday/genealogy-research](https://github.com/sliday/genealogy-research) | Stas Kulesh | MIT | Yes, with the notice. Parts credit MIT `emaynard/claude-family-history-research-skill` |
| [ItIsCuthNotCup/genealogy-agent-skills](https://github.com/ItIsCuthNotCup/genealogy-agent-skills) | Jacob Cuthbertson | Apache-2.0 + NOTICE | Yes, with the licence, the NOTICE and a note of changes |
| [tballard34/family-tree-template](https://github.com/tballard34/family-tree-template) | Trent Ballard | MIT | Yes, with the notice. Ideas only: a fact links to its record, and a question names one thing to look for at home |
| [anihakutin/genealogy-research-skill](https://github.com/anihakutin/genealogy-research-skill) | anihakutin | **None found** | **No.** Link and restate ideas only |
| [Tracery-Genealogy/genealogy-toolkit](https://github.com/Tracery-Genealogy/genealogy-toolkit) | Carsten Hood | MIT | Yes, with the notice |
| [grod220/genealogy-harness](https://github.com/grod220/genealogy-harness) | Gabriel Rodriguez | MIT | Yes, with the notice |
| [0xBreadguy/found](https://github.com/0xBreadguy/found) | 0xBreadguy | MIT (fonts OFL) | Yes, with the notice |
| [mattprusak/autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) | Matt Prusak | MIT | Yes, with the notice |
| [kravtsovd/agentic-genealogy](https://github.com/kravtsovd/agentic-genealogy) | Daniel Kravtsov and contributors | MIT | Yes, with the notice |
| [starl3xx/ethical-genealogy-agent-kit](https://github.com/starl3xx/ethical-genealogy-agent-kit) | starl3xx | MIT | Yes, with the notice |
| [idogoldd/ourfamily.md](https://github.com/idogoldd/ourfamily.md) | OurFamily.md contributors | MIT | Yes, with the notice |
| [steveruizok gist](https://gist.github.com/steveruizok/9741dbc3726334adbc037f7316aa1914) | Steve Ruiz | **None shown** | **No.** Ideas in our own words, with a link |

Nacho Iacovino's published account of growing a family tree is the source of the 76-of-305 figure and of three rules: the shared log, one agent per site, and never rejecting on a date alone. It also led us to an article by Denyse Allen on not trusting a tree an agent built, which prompted the audit section. We have not read that article itself.

The map outline in `page/world.json` is made from [Natural Earth](https://www.naturalearthdata.com), which is in the public domain.

## Checked

Licences and copyright names were read from each repository through the GitHub API on 27 December 2026. Two of them show no licence, so nothing in them may be adapted. The rules were collected from a sample of files in each repository, not every file.

We went back to `kravtsovd/agentic-genealogy` the same day and read its English method chapters except the one on genetics, its formats, and most of its tree checker. From it come: logging how much of a results list was read, the **asked** status, what to demand from a paid searcher, and telling a confirmation from a discovery. We have not run its tree checker.

On 28 December 2026 we read the coordinator script, the archive playbook and part of the workflow guide of `starl3xx/ethical-genealogy-agent-kit`. From it come: one shared stop for a site that refuses, refusing to log a zero with no control search, and the notes marked **kit** in `references/site-notes.md`. We copied none of its code. We ran its own offline tests, which passed, and did not use its tools on a live site.

On 29 December 2026 we read it again at version 1.0.24. From it come: the free keys and the addresses of those APIs, the open storage of the fire insurance maps, the wrong key that looks like an answer, settling one generation before the next, the rules for short lives, the marks for doubtful words with a page where a person reads them, and the list of sites whose terms forbid programs. The code is our own. We read the terms of FreeBMD, FreeCEN, FreeREG, Matricula and ScotlandsPeople ourselves. The years GovInfo covers come from a web search, not from its pages. The wording of the letter to the Library of Congress is lightly changed from one its author published.

The same day the owner gave us a long research prompt. We do not know who wrote it or its licence, so we took ideas only, in our own words: two questions for each link and the weaker answer as the grade, connecting neither of two equal candidates, C at best for a father named only later and for an open conflict, how far to trust a clan book, what a region guide must answer, and what makes a line finished.

Also that day the owner gave us the research playbook of another family's private project. It shows no licence, so we took ideas only, in our own words, and nothing about that family. It builds on `genealogy-harness`, `autoresearch-genealogy` and `genealogy-agent-skills`, all listed above. From it come: writing down what would prove a link wrong, never putting the answer in a question, late registration of a whole family, the notes on gravestones, newspapers, owners' lists and burned courthouses, and two notes marked **playbook**. It also suggested the table of dates in `references/regions.md`. We kept only the dates that a web search supported, and corrected one: Virginia's gap starts about 1897, not 1896.

Also on 29 December 2026 we read the documents, the research log, the publication code and the agent guides of `idogoldd/ourfamily.md` at commit 5833b53. From it come three ideas: one record for an event with several people, a move of old research that ends with a report, and an open request that says what to do next. The code and the words are our own. We did not run it.

## Rules we deliberately did not take

- Publishing a living person because the owner ticked that record. Here a living person is hidden until the owner asks for a private copy.
- Counting what a living relative knows first-hand as proof. Here it is Bf, a strong lead.
- Using DNA matches as evidence. `references/privacy.md` says why.
- Retrying a refused fetch with a different user agent, plain HTTP, or a mirror. A refusal of the tool may not be a refusal of a person, so the owner tries it in their own browser.
- Scripted searching or scraping of search engines and grave sites.
- Deleting answered negatives or superseded notes to keep files tidy.
- Searching the National Archives through the address its own web page uses, when there is no key.
- Deciding a match without the owner's confirmation.
- Stating confidence as a percentage.
- Showing living people's names and birth years in a copy that is shared.
- A script that keeps searching a site through the owner's signed-in browser while nobody watches.
