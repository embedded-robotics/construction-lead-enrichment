"""Writes the result of each lead as a readable report, plus the full data."""
import json
import re

LEVELS = {1: "work, direct", 3: "personal, published for business", 4: "company, general", 5: "go-between"}
LINKS = {"proven": "proven", "partly_proven": "partly proven", "unproven": "not proven", "not_needed": "not needed",
         "none": "none"}
STATUS = {"under_construction": "Under construction", "approved": "Approved",
          "approved_with_pending": "Approved, but something is still pending", "active": "Active, not yet approved",
          "refused": "Refused", "for_sale": "For sale", "stalled": "Stalled", "unknown": "Unknown"}
QUESTIONS = {"project": "Right project?", "company": "Right company?", "person": "Right person?",
             "build": "Will it be built?"}


def action(r):
    """What to do next, by the first rule that applies."""
    a = r["answer"]
    if not a["developer"] and a["landowner"]:
        return "Ask a question first", "Are you developing this site, or do you know who is?"
    if not a["developer"]:
        return "Check a record first", "Ask the local planning office who applied, and look up the property owner"
    if a["status"] == "under_construction" or a["builder_level"] == "named":
        return "Skip this project", "Building has started or a builder is named. Build the relationship for the next one"
    if a["status"] == "refused":
        return "Build the relationship", "The project was refused. Ask whether a new plan or another site is coming"
    if a["status"] in ("for_sale", "stalled"):
        return "Ask a question first", "Is the project still going ahead, and who will build it?"
    if a["status"] == "unknown":
        return "Check a record first", "No recent record was found. Confirm the status with the local planning office"
    if a["builder_level"] == "likely" or a["link"] in ("partly_proven", "unproven") or not a["contact_authority_clear"]:
        return "Ask a question first", "Are you the decision-maker for this project, and have you chosen a builder?"
    return "Pursue", "Contact them about building this project"


def headline(r):
    a = r["answer"]
    if not a["developer"] and not a["landowner"]:
        return "Not found. No reliable source names the developer or the owner."
    who = a["contact_person"] or "No person found"
    if not a["developer"]:
        return f"{who}, for {a['landowner']} (owner, not confirmed as developer)"
    company = a["real_company"] or a["developer"]
    return who if who == company else f"{who}, {company}"


def cell(x):
    return str(x).replace("|", "/").replace("\n", " ").strip() or "Not found"


def contact_line(c):
    text = f"{c['value']} ({LEVELS[c['level']]}{', ' + c['who'] if c['who'] else ''})"
    if c["note"]:
        text += f", {c['note']}"
    return text + (f" [source]({c['url']})" if c["url"].startswith("http") else f" ({c['url']})")


def report(r):
    x, a = r["lead"], r["answer"]
    facts = {f["id"]: f for f in r["facts"]}
    what, detail = action(r)
    best = a["contacts"][0] if a["contacts"] else None
    owner = " (owner, not confirmed as developer)" if not a["developer"] and a["landowner"] else ""
    rows = [
        ("Project match", a["scores"]["project"]["score"]),
        ("Developer", a["developer"]),
        ("Real company behind it", f"{a['real_company']} (link {LINKS[a['link']]})" if a["real_company"] else ""),
        ("Landowner", a["landowner"] + owner), ("Applicant", a["applicant"]),
        ("**Contact person**", f"**{a['contact_person']}**, {a['contact_role']}" if a["contact_person"] else ""),
        ("Why this person", a["contact_why"]),
        ("Backup", f"{a['backup_person']}, {a['backup_role']}" if a["backup_person"] else ""),
        ("Best contact", contact_line(best) if best else ""),
        ("Other contacts", "; ".join(map(contact_line, a["contacts"][1:8]))),
        ("Status", STATUS[a["status"]] + (f". {a['status_text']}" if a["status_text"] else "")),
        ("Next date", a["next_date"]), ("Ownership change", a["ownership_change"] or "None found"),
        ("Builder", f"{a['builder']} ({a['builder_level'].replace('_', ' ')})" if a["builder"] else "None found"),
    ]
    out = [f"# Lead {x['number']}: {x['project']}", "",
           f"{x['address']}, {x['city']}, {x['state']} {x['zip']}  ", x["description"], "",
           f"**Result:** {headline(r)}", "", f"**Next step: {what}.** {detail}", "",
           "| Field | Answer |", "|---|---|"]
    out += [f"| {k} | {cell(v)} |" for k, v in rows]
    out += ["", "## How sure", "", "| Question | Score | Reason |", "|---|---|---|"]
    out += [f"| {q} | **{a['scores'][k]['score']}** | {cell(a['scores'][k]['reason'])} |" for k, q in QUESTIONS.items()]

    out += ["", "## Evidence for", ""]
    for e in a["evidence_for"]:
        f = facts[e["fact"]]
        out.append(f"- {e['claim']}  \n  \"{f['quote']}\" ([{f['doc_type'].replace('_', ' ')}]({f['url']}), "
                   f"{f['date'] or 'no date'}, grade {f['grade']}{', seen only in a search preview' if f['preview'] else ''})")
    out += [] if a["evidence_for"] else ["None"]
    out += ["", "## Evidence against, or uncertain", ""]
    for e in a["evidence_against"]:
        f = facts.get(e["fact"])
        out.append(f"- {e['claim']}" + (f" ([source]({f['url']}))" if f else ""))
    out += [] if a["evidence_against"] else ["None found"]
    out += ["", "## Rejected names", ""] + ([f"- **{n['name']}:** {n['reason']}" for n in a["rejected"]] or ["None"])
    out += ["", "## Not checked", ""] + ([f"- {n}" for n in r["not_checked"]] or ["Nothing important"])
    if r["removed"]:
        out += ["", "## Removed because the source did not support it", ""] + [f"- {n}" for n in r["removed"][:25]]

    out += ["", "## Documents read", "", "| Document | Type | Date | Same site? | Same project? | Grade |",
            "|---|---|---|---|---|---|"]
    yes = {True: "Yes", False: "No"}
    out += [f"| [{cell(d['title'] or d['url'])[:90].replace('[', '(').replace(']', ')')}]({d['url']}) | "
            f"{'preview of ' if d['preview'] else ''}{d['doc_type'].replace('_', ' ')} | {d['date'] or '–'} | {yes[d['same_site']]} | {yes[d['same_project']]} | "
            f"{d['grade']} |" for d in r["documents"]]
    out += ["", "## Search log", "", "| No. | Step | Search | Useful results | Found the project? |", "|---|---|---|---|---|"]
    out += [f"| {e['n']} | {e['step']} | {cell(e['query'])} | {len(e['useful'])} of {len(e['urls'])} | "
            f"{yes[e['found_project']]} |" for e in r["searches"]]
    out += ["", "## Page log", "", "| Step | Page | Result |", "|---|---|---|"]
    out += [f"| {p['step']} | {cell(p['url'])} | {cell(p['result'])} |" for p in r["pages"]]
    n = r["run"]
    out += ["", f"**Run:** {n['date']}, {n['searches']} searches, {n['pages']} pages opened, {n['failed_pages']} failed "
                f"attempts, about ${n['cost_usd']:.2f}", ""]
    return "\n".join(out)


def folder_name(lead):
    slug = re.sub(r"[^a-z0-9]+", "-", (lead["project"] or lead["address"]).lower()).strip("-")[:50]
    number = re.sub(r"[^A-Za-z0-9]+", "-", lead["number"])
    return f"lead-{number}-{slug}"


def save(result, folder):
    place = folder / folder_name(result["lead"])
    place.mkdir(parents=True, exist_ok=True)
    (place / "report.md").write_text(report(result), "utf-8")
    (place / "data.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), "utf-8")
    return place / "report.md"


def summary(folder):
    """One table for every lead finished so far, read back from the saved data."""
    done = [(f.parent.name, json.loads(f.read_text("utf-8"))) for f in folder.glob("lead-*/data.json")]
    done.sort(key=lambda d: (len(d[1]["lead"]["number"]), d[1]["lead"]["number"]))
    out = ["# Results", "", "| Lead | Project | Result | Best contact | Project / company / person | Status | Next step | Report |",
           "|---|---|---|---|---|---|---|---|"]
    for name, r in done:
        a = r["answer"]
        best = a["contacts"][0]["value"] if a["contacts"] else ""
        scores = " / ".join(a["scores"][k]["score"] for k in ("project", "company", "person"))
        out.append(f"| {r['lead']['number']} | {cell(r['lead']['project'])} | {cell(headline(r))} | {cell(best)} | {scores} | "
                   f"{STATUS[a['status']]} | {action(r)[0]} | [open]({name}/report.md) |")
    path = folder / "summary.md"
    path.write_text("\n".join(out) + "\n", "utf-8")
    return path
