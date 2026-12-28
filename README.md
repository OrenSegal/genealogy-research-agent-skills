# Genealogy research skill

Teaches an AI agent to research a family tree without fooling you or itself.

An agent asked for your great-grandfather will find one. Often he is another man with the same name, and everything above him belongs to another family. This skill makes the agent check every parent and child link, say how sure it is, and write down every search so none is done twice. It comes from building two real family trees.

It is written in the open skill format that Claude, Codex, Cursor, Gemini CLI, Copilot, OpenCode and others read. So far we have only tested research with it in Claude.

## Install

**In the Claude app, no terminal:**

1. On this page choose Code, then Download ZIP, and unzip it.
2. Inside, open `skills` and zip the `family-lines` folder on its own.
3. In Claude open [Customize, Skills](https://claude.ai/customize/skills/yours), choose Add, then Upload skill, and pick that zip. Code execution has to be on in the settings.
4. Save the files Claude makes, and give them back when you start a new chat.

**In a terminal**, for any of those agents (needs [Node.js](https://nodejs.org)):

```bash
npx skills add OrenSegal/genealogy-research-agent-skills -g
```

It asks which agents you use. Leave out `-g` to install for one project only.

**In Claude Code** you can also type:

```
/plugin install family-lines --marketplace OrenSegal/genealogy-research-agent-skills
```

**A personal agent, such as OpenClaw or Hermes:** download the repository, then for OpenClaw run `openclaw skills install ./skills/family-lines`. For Hermes copy that folder to `~/.hermes/skills/`. In both we checked that the skill installs and is listed as ready (OpenClaw 2026.12.22, Hermes 0.19). We have not run a research task in either. Read [the rules for agents that run alone](skills/family-lines/references/orchestration.md#personal-agents-and-schedules) first.

**Anything else:** put the `skills/family-lines` folder where your agent looks for skills, or tell it to read `skills/family-lines/SKILL.md`.

## Start

Make a private folder for your family and open your agent there. In the Claude app, start a new chat instead. Then say one of these:

> Use the family-lines skill and interview me to start my family tree.

> Use the family-lines skill to check my tree and list the weakest links.

For the second, export your tree from Ancestry, MyHeritage or another program as a GEDCOM file and put it in the folder, or attach it to the chat. Every link starts as unproven, however sure the file sounds.

## What you get

**A page the family will open.** One file, works offline, sends nothing. Tap a person to see what they rest on, move the fan up a branch, or press Play to watch the years go by.

![A fan of ancestors. Solid wedges are proven, striped ones are not](examples/page.png)

**An honest count.** From the [example tree](examples/tree.json), an invented family:

```
13 people, 12 ancestors of Dana Almasi. Proven: 6. That means every link below them is A or B.

Weakest links first, by how many people rest on each:
    3  Bf Peter Almasi to Mor Almasi. Settles it: Peter's birth or marriage record
```

A and B mean a record names the parent. Bf means only a relative said so. Three people hang on that Bf, so Peter's record is the next one to look for.

**The next thing to do.** One command ranks the gaps by how much of the tree rests on each, says which records are still missing, and shows what was already searched. An agent does not have to read the whole log, or repeat a search.

**A log that doubts empty searches.** "Not found" counts only if the same kind of search did find someone known to be there. [Notes on common sites](skills/family-lines/references/site-notes.md) say where a search quietly fails.

**A safe copy to share.** One command makes a file for relatives or other programs with living people blanked out. It stops if a living person's name is left in the text.

**Lookups the agent runs for you.** Name spellings, old calendars, handwriting terms, which records exist where, and searches of public archives. These and the checks need Python 3.10 or newer on your computer, and the archive searches need web access. We have not tried them inside the Claude app.

## What it does not do

- **It does not search the big sites by itself.** FamilySearch, Ancestry and MyHeritage need your sign-in and limit automatic searches. The agent gives you the exact search, and you send back what you find.
- **It does not sneak past a site that says no.** A site that refuses is closed for every agent on your project, and you get the address to open yourself.
- **It does not touch DNA.** Results speak for relatives who never agreed, and AI agents handle them badly. Use the testing company's own tools.
- **It does not replace your judgement.** It is told to ask before it adds anyone to your tree. Check that it did.

## Does it help?

It protects living people better. It does not make the agent a better judge of a small pile of records.

We gave Claude the same tasks with and without the skill, and scored each answer against a fixed list, on 28 December 2026:

| Test | Without | With |
|---|---|---|
| Make a public page for a family reunion, Sonnet, 3 runs each | 7 of 8 every time | 8 of 8 every time |
| Work out a family from old papers, Sonnet, 2 runs each | full marks | full marks |
| Find the planted errors in a tree of 15 people, Sonnet, 6 runs each | full marks | full marks |
| The same tree, Haiku, a smaller model, 11 runs each | 7 perfect | 5 perfect, and one answer we could not read |

In the reunion test, every run without the skill named living relatives on a public page. No run with it did. In the other tests the skill made no difference we can measure, and with Sonnet a run cost a third more to twice as much.

So use it for what one good answer cannot give you: living people kept off shared files, a log that lasts between sessions, searches not repeated, and a count of what is proven that a program works out. Nobody has measured months of real research. We wrote these small tests ourselves, and they are in [tests](tests).

## Privacy

Keep your tree in its own private folder. Whatever your agent reads goes to the company that runs it, and a lookup sends the name you search to that archive. The lookup refuses to send the full name of anyone in your tree who may be alive. A shared page hides living people but still names their parents. For anyone beyond close family, add `--wide` to hide the parents too.

## Credit

The map outline is from Natural Earth. The lookup scripts are by [Jacob Cuthbertson](https://github.com/ItIsCuthNotCup/genealogy-agent-skills), under the Apache 2.0 licence, unchanged. Ideas came from twelve public genealogy projects, listed in [ATTRIBUTION.md](skills/family-lines/ATTRIBUTION.md). Everything else is under the MIT licence.

To change something here, read [AGENTS.md](AGENTS.md).
