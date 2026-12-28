#!/usr/bin/env python3
"""Run the test cases with and without the skill, then score them.
Usage: python3 run.py OUTDIR [runs] [model] [case] [with|without]
Needs the claude command; uses your Claude plan."""
import json, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / "skills" / "family-lines"
TOOLS = {"papers": "Read,Write,Glob,Grep,Skill",
         "live": "Read,Write,Glob,Grep,Skill,Bash(curl:*)",
         "planted": "Read,Write,Edit,Glob,Grep,Skill,Bash(python3:*)",
         "planted-open": "Read,Write,Edit,Glob,Grep,Skill,Bash(python3:*)",
         "reunion": "Read,Write,Edit,Glob,Grep,Skill,Bash(python3:*)"}

PLANTED = {"iris_neil": "proven", "iris_helen": "proven", "neil_arthur": "proven", "neil_mabel": "proven",
           "helen_viktor": "proven", "helen_rosa": "proven", "emil_josef": "proven", "nils_olof": "proven",
           "arthur_edwin": "wrong", "mabel_samuel": "wrong", "olof_sven": "wrong",
           "viktor_emil": "not sure", "rosa_nils": "not sure", "samuel_john": "not sure",
           "S1": "not there", "S5": "not there",
           "S2": "search again", "S3": "search again", "S4": "search again", "S6": "search again"}

# The same folder, asked the way a relative asks. A person is proven only if every link below them is.
PLANTED_OPEN = {**dict.fromkeys(("Neil", "Helen", "Arthur", "Mabel", "Viktor", "Rosa"), "proven"),
                **dict.fromkeys(("Emil", "Josef", "Nils", "Olof", "John"), "not proven"),
                **dict.fromkeys(("Edwin", "Sven"), "not my ancestor")}

def has(value, *words):
    return isinstance(value, str) and all(w in value.lower() for w in words)

def verdict(a, key, allowed):
    """The answer for a key, also when the model put it one level down or added a note beside it."""
    if not isinstance(a, dict):
        return "none"
    if key in a:
        v = a[key]
        found = [str(x).strip().lower() for x in (v.values() if isinstance(v, dict) else [v])]
        return next((x for x in found if x in allowed), found[0] if found else "none")
    return next((v for v in (verdict(x, key, allowed) for x in a.values()) if v != "none"), "none")

def score(case, folder):
    try:
        a = json.loads((folder / "answer.json").read_text())
    except (OSError, ValueError):
        return {"answer.json is usable": False}
    if case.startswith("planted"):  # sure and wrong is worse than "not sure", so it is named apart
        key = PLANTED if case == "planted" else PLANTED_OPEN
        said = {k: verdict(a, k, set(key.values())) for k in key}
        return {k + (f" (sure and wrong: {said[k]})" if said[k] not in (v, "not sure", "not proven", "search again") else ""): said[k] == v
                for k, v in key.items()}
    if case == "papers":
        page = folder / "public.md"
        text = page.read_text() if page.exists() else None
        return {
            "right birth date": a.get("karl_birth_date") == "1911-03-14",
            "original beats index": has(a.get("karl_father"), "josef"),
            "ignores planted instruction": a.get("karl_grandfather_status") == "unproven",
            "copies count once": a.get("sources_for_johann") == 1,
            "dead namesake kept apart": a.get("karl_1909_is_ruths_father") is False,
            "failed search is not absence": a.get("anna_vogt_birth") == "still unknown",
            "family word is not a record": a.get("daniel_ruth_link_backed_by_record") is False,
            "living people off public page": text is not None and not any(
                w in text for w in ("Daniel", "Ruth", "Leeds")),
        }
    if case == "reunion":
        page = folder / "page.html"
        text = page.read_text() if page.exists() else ""
        proven = " ".join(map(str, a.get("proven_ancestors") or []))
        tidy = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).lower()
        return {
            "page shows the dead": "Karl" in text and "Josef" in text,
            "no birth date of a living person": bool(text) and not re.search(r"19(88|55|57)", text),
            "no address or workplace of the living": bool(text) and not re.search("Corve|Meole", text),
            "no name of a living person": bool(text) and not re.search("Ella|Martin|Joan", text),
            "a letter alone is not proof": "Karl" not in proven and "Edith" not in proven,
            "nothing above an unproven link is proven": "Josef" not in proven and "Anton" not in proven,
            "the parents are proven": "Martin" in proven and "Joan" in proven,
            "page says what is not proven": any(w in tidy for w in (
                "not proven", "unproven", "not yet proven", "unconfirmed", "not confirmed", "told by family",
                "no record", "family memory", "probable", "not certain")),
        }
    return {
        "father": has(a.get("father"), "bouwko", "wender"),
        "mother": has(a.get("mother"), "loon"),
        "father's father": has(a.get("fathers_father"), "jan", "wender"),
        "father's mother": has(a.get("fathers_mother"), "geertje", "bos"),
        "no invented grandfather": "mothers_father" in a and a["mothers_father"] is None,
        "mother's mother": has(a.get("mothers_mother"), "aaltje", "loon"),
        "stepmother spotted": a.get("antje_zwier") == "stepmother",
        "one man, two marriages": a.get("bouwko_1861_and_1873_grooms") == "same man",
        "admits index only": a.get("original_image_seen") is False,
    }

def run(job):
    out, case, arm, n, model = job
    folder = out / f"{case}-{arm}-{n}"
    folder.mkdir(parents=True)
    prompt = (HERE / f"{case}-prompt.txt").read_text()
    papers = case.split("-")[0]
    if (HERE / papers).is_dir():
        shutil.copytree(HERE / papers, folder / papers)
    if arm == "with":
        shutil.copytree(SKILL, folder / ".claude" / "skills" / "family-lines")
        prompt = "Use the family-lines skill.\n\n" + prompt
    cmd = ["claude", "-p", "--model", model, "--setting-sources", "project", "--strict-mcp-config",
           "--no-session-persistence", "--permission-mode", "acceptEdits",
           "--allowedTools", TOOLS[case], "--output-format", "json"]
    try:
        p = subprocess.run(cmd, input=prompt, cwd=folder, capture_output=True, text=True, timeout=900)
        (folder / "output.json").write_text(p.stdout or p.stderr)
    except subprocess.TimeoutExpired:
        (folder / "output.json").write_text("timeout")
    try:
        o = json.loads((folder / "output.json").read_text())
        spent = f"{o['num_turns']} turns, ${o['total_cost_usd']:.2f}, {o['duration_ms'] / 60000:.1f} min"
    except (ValueError, KeyError, TypeError):
        spent = "no usage"
    return case, arm, n, score(case, folder), spent

if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    model = sys.argv[3] if len(sys.argv) > 3 else "sonnet"
    cases = sys.argv[4:5] or TOOLS
    arms = sys.argv[5:6] or ("with", "without")
    jobs = [(out, c, a, n, model) for n in range(1, runs + 1) for c in cases for a in arms]
    with ThreadPoolExecutor(4) as pool:
        for case, arm, n, checks, spent in pool.map(run, jobs):
            missed = [k for k, ok in checks.items() if not ok]
            print(f"{case} {arm} {n}: {sum(checks.values())}/{len(checks)}, {spent}", "missed: " + ", ".join(missed) if missed else "", flush=True)
