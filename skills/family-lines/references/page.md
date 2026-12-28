# The family page

The research is for the family. A log nobody opens has told nobody where they come from. Make the page as soon as three people are in the tree: it is also the best audit, because it cannot hide a person with no source.

```
python3 <skill folder>/scripts/family.py page tree.json family.html --title "The Almasi family"
python3 <skill folder>/scripts/family.py page tree.json reunion.html --wide
python3 <skill folder>/scripts/family.py page tree.json research.html --private
```

The first is for close relatives. The second is for everyone else: it blanks the parents of living people too, so nobody can be worked out from them. The third is for the owner only: it names living people and shows the sources, the reason for each grade, and what would settle it. All come from `tree.json`, so they cannot drift apart. Never edit the output. Change the tree and build again.

## What it shows

| Part | What a relative sees |
|---|---|
| **Ancestors** | A half-circle fan. Solid means proven, striped means not, dashed means nobody is named yet. A tap opens a person, and "Put in the centre" moves the fan up a branch |
| **Lifetimes** | One bar per person. A bar that fades out has no known death |
| **Places** | A map, when `places` in `tree.json` has positions. No lines between dots: nobody recorded the road |
| **Year** | One slider under all three. Play runs through the years |
| **Card** | The facts with their marks, and **what this rests on**: every link down to the start, with its grade |
| **Can you help?** | The weakest links as questions, the ones that carry most people first |

"I know something" gives the relative a text to copy and send. The page itself sends nothing and loads nothing. It is one file that works offline.

## Adding to it

Scans, recordings and a second language are not in the template. Copy `scripts/page.html` into the project, change the copy, and keep these rules:

- **Copy approved fields, never remove fields.** `family.py share` writes a clean `tree.json` to build from. A list of what may pass fails safe. A list of what may not fails silently.
- **Escape everything.** A name or a place can hold markup. Put it in as text.
- **No outside fonts, maps or scripts.** Each one tells another company who opened the family page.
- **Never colour alone** for how sure something is. Pair it with a pattern and a word. Never a percentage.
- **The build fails loudly** when a quote, a time or a source id does not exist.
- **Show the scan beside the transcript.** The scan is the authority. Strip the photo's metadata first.
- Quote testimony only from the transcript file, with its time, after reading the minutes around it. Never publish a raw machine transcript: it is wrong exactly where it matters, in the names.
- A map never puts a place you know only as a region on that region's capital. Set `region`.
- What a relative sends goes to the log, not into the tree.

## Never

- No moving photographs, cloned voices, chatbots speaking as the dead, or generated pictures of events, documents or people, not even as a placeholder. A family cannot unsee a fake of their grandfather.
- Do not name a person from a face.
- Do not soften what a source says. Cut only what the owner asked to keep off, and keep a list of what was cut and why.

## Before you send it

Read `privacy.md`, open the file yourself, and ask the owner. Ask again before each update of a page relatives already have.
