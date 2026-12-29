# Living people, consent and release

A tree is other people's lives. The owner can decide what to publish about themselves; they cannot decide it for their cousins.

## Who counts as living

Anyone born within about the last 110 years with no death record is **possibly living** until shown otherwise. Treat them as living. `family.py` works this out for every person, and a guess never makes anyone dead.

## The default

- No living person's name, date, place, document number, address or contact detail in anything published, shared, exported, posted or sent.
- Generate a shareable export with living people reduced to a position in the tree, and a private export for the owner. Run a check over the built files (the page, the GEDCOM, the JSON) that **fails the build** if a living person's details are in the shareable one.
- A ruling from the owner can relax this for a specific, named purpose, for example, typing a living relative's name into a record index when the record needs it. Write the ruling with its date and keep it narrow. A relaxation for searching is not a relaxation for publishing.

## What the scripts stop, and what they cannot

| Stopped | Not stopped |
|---|---|
| `family.py share` and `page.py` copy approved fields only, and write nothing if a living person's name is left in the text | A nickname or a spelling that is not in `names`. A description: "her youngest daughter" |
| `--wide` on both also blanks the parents of living people | A family small enough to guess from the grandparents |
| `lookup.py` and `archives.py` do not send a living person's full name | What you type into a browser or another tool |

**A blanked person can still be found.** "Living, child of two named people who died in a small town" is one person, and a mother's maiden name is still a security question at some banks. For anyone beyond close family use `--wide`, and never put a page on the open web without it.

**Test the net before you trust it.** In a copy of the tree, put a living person's name in a place field, and see that the export stops.

## A part, and what to black out

`family.py share tree.json OUT` takes these together. OUT ends in `.txt` or `.md` to read, `.ged` for other programs, `.json` for another agent.

| Wanted | Add |
|---|---|
| A person and their ancestors | `--up P5` |
| A person, their descendants and the partners | `--down P5` |
| All blood relatives of a person, and the partners | `--kin P5` |
| Other contents. Without this: people and events | `--parts people events sources reasons log doubts`, or `all`. The log and the doubts only in text |
| A person, one fact, a kind of fact, or an event held back | `--redact P5 P3.burial conviction E1` |
| Everything that has a word or a phrase held back | `--redact "Mill Road"` |
| No stop at a living person's name: leave out each item that has one | `--hold-back` |
| Everyone, living too, for the owner alone | `--with-living` |

- A hidden name takes the **whole** fact, reason or log entry with it. With only the name gone, "[...], born 1961 in Haifa" is still that person.
- `--redact` with something that is nowhere in the tree stops, because it is most often a spelling mistake.
- The log was written for you, not for the family. It can describe a living person without a name. Read all of it before you share it, and leave it out for anyone beyond close family.
- What is held back is marked, and a mark can be guessed. When even that is too much, leave the person's branch out.
- For a relative who goes on with their own agent: `--with-living --kin ID --parts all` into a `.json` is a tree that works by itself. It holds living people, so it goes only to someone the owner chose. Disproved links stay behind: tell them.

## DNA is out of scope

Do not ask for DNA results, open them, upload them or work anything out from them: no raw files, match lists, shared segments or ethnicity estimates. A result speaks for relatives who never agreed, and it can show a parentage nobody asked about.

If the owner says "a DNA test showed this", do three things. Log it as something a relative told you. Grade the link C at most, with the paper record that would settle it. Point them to the testing company's own tools or a genetic genealogist. Never write whose test it was in a file that will be shared.

## Where leaks actually happen

Check the whole output, not the visible text: maiden names, transliterations, image captions, **filenames**, source titles, GEDCOM continuation lines, JSON fields the page does not render, and photo metadata (strip it before sharing any image). An unlisted URL is not private: it reaches search engines, link previews, caches and anyone the link is forwarded to. **Test a shared link while logged out** before you call it safe.

## Consent

- The owner's request is not a relative's consent.
- Consent to be recorded is not consent to be quoted publicly, and consent to store a photograph is not consent to display it. Ask for each separately.
- A child's agreement does not count. Ask the parent.
- Never run face matching or reverse-image search on a living person, and never identify someone from a face.

## Sensitive matters

Adoption, a parentage that surprises the family, convictions, persecution, illness: include only where the research needs it, state only what the source says, and in neutral words. Do not speculate about motive or character.

Where the owner has ruled that something hard stays in, follow it: honesty about what a source says is not the same as broadcasting a private matter, and softening a testimony is its own kind of falsification. Where they have ruled that a subject stays off the page, it stays off. Either way record the ruling with its date, and do not reopen it each session.

## Sending anything

No message, letter, form, order or payment goes out without the owner's explicit yes for that specific message. Drafts are written, shown, and left unsent.

## Estimating whether someone is living

With no birth year, estimate it from the youngest known child's birth minus about twelve, and treat the person as living if that estimate falls inside the window. Conflicting dates also mean living until resolved. Err in only one direction.

## Before anything leaves the machine

- Run a scanner over the tree, the staged files **and the git history** against a private list of the family's names before any push to a shared or public place. A name removed in the working tree is still in the history.
- Any AI service you hand a document to receives that document. Strip living people from an export before sending it anywhere, including to another model acting as a second reader, and ask the owner first where the images are family scans.
- Do not pass one relative's answers to another relative without permission. People tell you things they would not tell their cousin.
