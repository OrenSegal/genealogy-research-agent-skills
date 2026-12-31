# The family page

The research is for the family, not for the researcher. A log nobody opens has not told anyone where they come from. Build the page early: it is also the best audit of the data, because a page cannot hide a person with no sources.

## The engine

`python3 <skill folder>/scripts/page.py FOLDER OUT` makes a small website from `tree.json`. It is one long page, and the menu goes to a part of it: a fan that turns to ancestors or descendants of anyone, a map of everyone, a list of all the people, a chart of uncles and cousins, how two people are related, and lifelines. Each person has a card. Search finds people, places and journeys from any view, and the family line you choose holds on the tree, the map, the people and the timeline. People marked living in `tree.json` show only as "Living". The files you add below go out as written: the build stops when one has a living person's name, but it cannot see who is in a photo, or a name with a Hebrew prefix. `--wide` hides the parents of living people too, for anyone beyond close family. `--with-living` shows everyone, with sources, and is for the family's own eyes.

OUT is a folder: a small `index.html`, `engine.css`, `engine.js`, the data files and `img/`. Publish the whole folder the first time. After that send only the files with a new date, because the build rewrites just what changed; `changed()` in `page.py` compares with a saved record if you call `build()` from your own script. Do not read or paste the built files: that is what makes an update expensive.

The page asks nothing of the internet: no web fonts, no scripts, no counters. Nobody learns that a relative opened it. Only a tap on a link leaves it: a source, or an answer by WhatsApp. It prints on landscape paper, the fan on the first sheet.

## The map

The map shows each person at every place that their facts, journeys and events name. A circle is a place, with the number of people. Play the years to see where each person who was alive was last known to be. People with no known place are counted above the map and listed, not dropped.

It needs coordinates, so add the places to `tree.json`: `"places": {"Kelenfalva": [46.92, 17.31]}`. Write the name as the facts write it. Look the coordinates up, do not guess them. A place that you know only as a region gets no entry. The shared copy keeps only the places that a visible person's facts name.

The outline that comes with the page covers Europe, the Mediterranean, the Near East and the east of North America. The build names each place outside it: the pin shows, on an empty background. For a tree that needs more, set `world` in `story.js`: the SVG paths `land` and `b` (borders), in the same scale as `page/world.json`.

## Links

The address keeps what is on the screen, and the back button works. `#map?year=1929` opens the map in that year. `line`, `place`, `who`, `journey` and `person` work in the same way. The addresses hold ids and not names.

## Who is reading, and how they answer

When nobody is hidden on the page, the first visit asks "Who are you?". The reader writes a name, and the fan, the relatives and the words of each card turn to their side: "Your great-grandmother". The answer stays on their device, "Just looking" is always there, and the button in the bar changes it. The start offers only people with no date of death. A copy that hides living people does not ask. An address that opens a person or a view skips the start.

Each question has a button that opens WhatsApp with the question and the reader's name in the text. There is no phone number in the page: the reader chooses who gets it. Copy is the second way.

`doubts` shows a fact with two versions, and a tap sends the version that the reader knows. The page counts nothing. Write each answer in the tree as told by that person, with the date, beside the other versions. Ten relatives who heard one story are one source, and no number of them beats a record. Word a question for the person's children: ask for a year, and do not point at what an odd date could mean.

## Put it on the web

OUT is plain files, so any host for static files can serve it, and it also opens from a folder with no server. Before you upload, ask the owner who may see it. On most free hosts, anyone with the address can open the page. If it shows living people, use a host that asks for a password or a sign-in. A hard address is not protection. The page asks search engines not to list it, and that is not protection either.

One way that costs nothing for a family: Cloudflare, static files, with Cloudflare Access in front. A relative types an email and gets a code. The owner does the steps that need the account.

1. `npx wrangler login`. In the private project write `hosting/wrangler.json`: `{"name": "NAME", "compatibility_date": "2026-01-01", "workers_dev": true, "preview_urls": false, "assets": {"directory": "../OUT"}}`.
2. `scripts/deploy.py hosting/wrangler.json --empty` puts up an empty page.
3. In the dashboard: Zero Trust, add **One-time PIN** as a login method. Then on the Worker, protect **all traffic**, with one rule: Include, Emails, and the list of relatives. A rule on the login method alone lets in everybody. The list of emails stays there, never in the project.
4. Open the address in a private window. It must ask for an email, and an email that is not on the list must get no code.
5. `scripts/deploy.py hosting/wrangler.json https://NAME.ACCOUNT.workers.dev` puts up the page, now and at each update. It asks the address as a stranger before and after, and stops when it is open.

The names in the dashboard change. If one is not there, read Cloudflare's own help before you choose something near it. Cloudflare can ask for payment details for the free plan of Zero Trust: the owner decides.

With no card: `hosting/gate.js` asks for one family password before it sends any file. It has no list of people, so a password that travels lets in whoever has it. A new password signs everyone out. Instead of steps 1 to 4:

1. Add to `hosting/wrangler.json`: `"main": "PATH/hosting/gate.js"`, `"ratelimits": [{"name": "TRIES", "namespace_id": "1001", "simple": {"limit": 10, "period": 60}}]`, and in `assets` also `"binding": "ASSETS", "run_worker_first": true`.
2. `scripts/deploy.py hosting/wrangler.json --empty`, then wait a minute: the old version can still answer for a moment.
3. The owner runs `npx wrangler secret put PASSWORD --name NAME` and types a password of 12 characters or more, best as four words. With no password nobody gets in. Capitals and extra spaces do not matter.
4. In a private window, a wrong password must fail. Then step 5 above.

## Make it theirs

Ask the owner what the page is for, then write `page.json` beside `tree.json`. Every key is optional, and a wrong one stops the build.

| Key | What it does |
|---|---|
| `title` | The heading. Without it: the surnames of the nearest ancestors that can be shown |
| `sections` | Which parts, in this order: `tree`, `map`, `people`, `known`, `relatives`, `related`, `branches`, `timeline`, `stories`. `tree` is always there. `stories` shows only with a `papers.json`. `map` shows only when a place has coordinates |
| `words` | `{"timeline": ["heading", "text under it"]}` for any section |
| `accent` | One dark colour, `#2f5d3a`, for the buttons and the year line. The dark theme gets a lighter one by itself |
| `lines` | The colours of the family lines, in turn. Give six, or they repeat |
| `fonts` | `{"headings": "Palatino", "text": "Verdana"}`. For a font of your own put `Name.woff2` in `fonts/`, with a licence that allows it, and write `Name` |
| `round` | Corners, 0 to 24 |

`page.css` holds your own styles and comes last, so it wins. Start from the family: the colours of a photograph, a trade, a place. Look at the page on a phone, in the dark theme and on paper before you show it.

"What we know" counts what is proven in each generation and asks about up to six links that a relative could settle. It never asks about anyone hidden.

## Add to it

Put these beside `tree.json`:

- `page.html`: a title and the sections, in place of `page/shell.html`. Keep the ids that the shell has. The settings `title`, `sections` and `words` do nothing then. Add `<section id="map"><div id="maps"></div></section>` for the map and `<div id="tv"></div>` for a filmed testimony.
- `img/`: the photos. Each one also needs `<figure><img src="img/NAME.jpg"></figure>` in `page.html`, or `faces` and `photos` skip it.
- `story.js`: `window.FAMILY={...window.FAMILY, ...}` with any of these keys. A key replaces what the tree gave: to keep the births and deaths, start `events` with `...window.FAMILY.events` and put all of them in order of time.

| Key | Shape |
|---|---|
| `start` | one or two ids in the middle of the fan |
| `lines` | `[[id of an ancestor, name of the line, '#colour'], ...]` |
| `events` | `[[date, text, source, 'd'/'f'/'g', [ids]], ...]`. The text picks the mark on the bar: born, marry, dies or killed, comes or sails or arrives |
| `map` | `{places:{key:[name,lat,lon]}, trips:[[title,[[place,date,text,mark,[ids],film moment,line]]]], areas:[[name,lat,lon,1 for a sea]]}`. `line` is 1 for a curve from the place before, or `[lat,lon]` to bend over the sea |
| `flags`, `moves` | `{code:[name of the state, SVG shapes in a box of 24 by 16]}`, `{id:[from code, to code, year, mark]}`. Two small flags on the person's cell. Draw the flag of the state **at that time**, not of today, and leave the move out when the time is too uncertain to choose one |
| `faces`, `photos` | `{id:['a.jpg',width,height,centre x,centre y,half size]}`, `{id:['a.jpg']}`. Only people the family has named |
| `clips`, `film` | `[{id,clip,at,who:[ids],en:[title,quote],he:[title,quote]}]`, `{url,slide:{clip:number}}` |
| `doubts` | `[{who:id,ask:'When was Dana born?',say:[['1910','title of the source','d'/'f'/'g'],['1912','another source','d']]}]`. One version alone makes it an open question |
| `urls` | `{"title of a source":"https://..."}`, so that the source of a fact opens the record. With `--with-living` the links in `tree.json` are there already; the copy without living people has no sources at all. When one title stands for many records, such as a gravestone site, write `"P4 title"` for each person. Give an address only when it opens the record itself, not the front page of an archive |
| `loose` | `{of:id, title, ids}` for relatives whose exact link is not known |
| `branches`, `heads`, `eyes`, `circle`, `pair`, `eras`, `lands`, `words`, `from` | which people, wars, countries, phrases and first year the page offers first. Each has a default |

- `papers.json`: stories, and records in their own words. The build makes the cards. A text is a string, or `["English", "Hebrew"]`. `more` is flat: `["#p-P3", "English", "Hebrew"]`. In a page of your own, `{{STORIES}}` and `{{RECORDS}}` mark the two places.

```json
{"stories": [{"line": "The Almasi line", "color": "#0f4c6b", "t": "The miller who moved", "p": "He sold the mill in 1884.", "src": [["Birth act 41, Kelenfalva", "d"]], "more": ["#p-P3", "Open his card"]}],
 "records": [{"id": "birth", "t": "A birth in the mill", "lang": "hu", "words": "Született <mark>Almasi Mor</mark>", "tr": ["Born: Mor Almasi", "נולד: מור אלמאשי"],
              "says": "It names both parents.", "not": "That the family owned the mill.", "src": "Birth act 41, Kelenfalva"}]}
```

  Copy `words` from the record, and always write what it does not prove. With `--with-living`, a source opens its record when `tree.json` has the link. The copy without living people has no links, and `urls` in `story.js` does not reach these cards. `tr` with one empty text shows only to readers of the other language.
- `he.json`: `{English: Hebrew}`. The engine has Hebrew for only part of its own words, so start with `{}` in the file, build, and run `uv run --with playwright python <skill folder>/scripts/check_he.py FOLDER/he.json OUT/index.html`. It opens the page in Chrome and lists text with no Hebrew and Hebrew that nothing uses. Build again after each change. Build with `--lang he` to open in Hebrew; names come from `name_he` in the tree. The built-in shell has no button to change the language. Add the two in your own `page.html`: `<div class="lang"><button data-l="he">` and `data-l="en"`.

The engine knows years from 1500. The time line starts at the decade of the earliest date, or at `from`.

`story.js`, `page.html` and `he.json` are yours and may hold HTML. Text from `tree.json` is always shown as plain text. A tree of 4,000 people opened in about a second on a laptop.

A project with its own build calls the same parts: `page.build()` for the site, `page.single()` for one private research page, `papers.Papers(...).fill()` for the cards, `papers.bars()` for "What we know", and `papers.quotes()`, which stops the build when a filmed quote or its time is not in the transcript. Keep only facts, words, photos and settings in that project.

## What earns its place

- **A fan chart.** A half-circle from one person outward reads better than a box tree for ancestry, fits on a phone, and makes the empty wedges obvious. Give each side of the family its own colour. Mark an unproven stretch differently (stripes, a dashed wedge, a lighter fill) so nobody reads a guess as a fact.
- **A card per person**: names in every form, the facts with their mark (`d` / `f` / `g`), the source behind each fact, the scans, and a link to the moment in any recording where they are spoken about.
- **The original pages**, with a transcription and a translation beside them. The scan is the authority; the machine transcript is a draft a person corrects.
- **A timeline and a map.** An event in `events` of `tree.json` stands on the timeline once, with everyone in it. A map with a play control, where the family moves across the years, is the thing relatives actually sit and watch.
- **A confidence mark per person**, visible, not buried in a tooltip. It is derived from the weakest link on their path to the subject, so a well-documented ancestor behind one family-memory link shows as unproven, which is the truth. If the page cannot show that a person is a guess, do not put them on it.
- **An open-questions page**, with an "I know something" control under each question. Say who the person is to the reader, link the paper that raised the question, and ask for one thing that they may have at home: a photo of a grave, an envelope, a ketubah. The questions are the part relatives can answer; some of them will.
- **An empty box you can tap.** If a relative knows who belongs in a gap, let them say so from the page.

## Two audiences, two pages

Build the family page and the research page from **one source file** with markers for which blocks belong to which, so the two cannot drift apart. The research page holds the open points, the drafts of letters, and anything about living people. Only the family page is shared.

## Rules that are not negotiable

- **Living people**: no names, dates, addresses or document numbers on anything shared, unless the owner has ruled otherwise in writing with a date. Generate a shareable export with them stripped, and a validator that fails the build if one leaks.
- **No invented media.** No moving photographs, no cloned voices, no generated images of historical events, no chatbot speaking as a dead relative. Memorial institutions object to invented victims and invented images for good reason, and a family cannot unsee a fake of their grandfather. Show the real scan, the real recording, the real silence where there is nothing.
- **Do not publish a raw machine transcript.** It is wrong in exactly the places that matter: names.
- **Quote testimony only from the transcript file**, with its timestamp, and read the surrounding minutes before you use a line. A sentence pulled out of a filmed testimony can invert its meaning.
- **Do not soften what a source says** because it is hard to read. Cut only what the owner has asked to keep off the page, and keep a list of what was cut and why.
- **Do not identify a person from a face.**

## Build discipline

- One build step produces every page and export from the source file and the data file. Nothing hand-edited downstream.
- The build fails loudly when a quote, a timestamp or a source id does not exist. A silent fallback puts an unsourced claim in front of the family.
- If the page is translated, keep the second language in its own data file and have a check that lists text with no translation and translations nothing uses.
- Scans get heavy fast. When one file passes a few tens of megabytes, move the images out and link them rather than inlining.
- Ask the owner before each update to anything already shared with relatives.

## Showing uncertainty honestly

- Never colour alone for evidence status: it fails for a colourblind relative and prints as grey. Pair it with a label, a pattern or a word.
- On a map: never pin a place you only know as a region to that region's capital, draw unproven points differently from proven ones, and never draw a straight line as a journey nobody recorded.
- Never generate an image that imitates a document or a portrait, for any purpose, including a placeholder.
- Public demo data uses invented families only, never real relatives.

## Drawing confidence

A meter with a word beside it reads better than a percentage, and it cannot pretend to a precision the evidence does not have. Use one bar per grade (A, B, Bf, C, D), filled to the person's **derived** mark, which is the weakest link between them and the subject, not the grade of their own record. Outline the bars for a candidate, hatch them and strike the label through for a disputed person, and mark a contradiction with a sign of its own. Give every meter a text summary a screen reader can read.

A person's page shows the breakdown, not just the verdict: the grade, how many independent sources, how many of those are original records, and the contradictions listed one by one with what each claims, what would resolve it, and whether it is open.

A mystery card carries: the question in one line, its priority, its era and region, **what would unlock it**, where it stands now, and a control for "I have this record" or "I know this". Sort the cards by priority then by generation, and let a relative filter by both. These cards are the part of the page relatives can act on.

## Releasing

- Build the public bundle by **copying an explicit list of approved fields through one function**, never by removing fields from the full record. A whitelist fails safe; a blacklist fails silently.
- Stamp reviewed text with a hash of itself. Any later edit withholds it until it is reviewed again.
- Scan the built output for contact details, identifiers and living relatives' names, and have the build fail rather than warn.
- Block a photograph from publishing until its metadata is stripped.
- Before a scan goes on a page, write down in the source who holds it and what they allow: the family's own paper, free to show, or link only. An archive that lets you read an image does not always let you copy it. When it is not clear, show your transcription and a link to the original.
- Put a relative's submission (a document, a correction, a new person) in quarantine until someone reviews it. A page that writes straight into the tree is a page that will be vandalised, or worse, politely filled with guesses.
- Write the living-status check twice, independently, and compare the two. It is the one check whose failure cannot be taken back.

## Short lives

A few sentences about a person, for the page or a gift.

- Write one only for a person whose links down to the subject all hold (`family.py check`). For anyone else, say in the first sentence what is not proven.
- Every sentence rests on a fact in `tree.json` or an entry in the log. No invented scenes, feelings, talk or weather. Quotation marks are for words in a document.
- Show the doubt in the sentence: "the register says", "probably, because", "we do not know".
- What life was like in that town and trade needs its own source.
- Living people get no life story without their own yes. `references/privacy.md`.
- Then read it again beside the sources: every name, date, age and relationship.
