# For agents

**Doing family research?** Read `skills/family-lines/SKILL.md` and follow it. Keep the family's files in their own private folder, never in this repository.

**Changing this repository?**

- The product is Stemfast: the repository and the Claude Code plugin (`.claude-plugin/`, `commands/`). The skill inside keeps the name `family-lines`, so that installed copies keep working.
- A command file names the job and points to the skill. It repeats no rule.
- Raise `version` in `.claude-plugin/plugin.json` with each release, or installed plugins do not update.
- The skill is `skills/family-lines/`. It must work when that folder is copied alone, so nothing in it may depend on files outside it.
- Plain words, short sentences. One rule lives in one place; other files point to it.
- Every name and record here is invented. Real relatives, living or dead, never go in, not even in a test or a search example. Nor does research done for one family: a region guide or a finding goes in that family's private folder.
- `skills/family-lines/scripts/vendor/` is other people's work under its own licence. Do not edit it. Put rules in `scripts/lookup.py`.
- To update the vendored scripts, run `python3 tools/vendor.py`, read what changed, then run it with `--apply`. An address new to `APIS` needs its site's terms read first.
- After changing the vendored scripts or the `APIS` list, run `python3 tools/catalog.py`.
- Test: `python3 -m unittest discover -s tests`. It takes about ten seconds and opens no site.
- New idea from another project? Read its licence first and add it to `ATTRIBUTION.md`.
