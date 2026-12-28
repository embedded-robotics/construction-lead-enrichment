"""Runs the whole tool on an invented lead with stand-in services. Needs no keys and costs nothing.

    python tests/test_offline.py
"""
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = Path(tempfile.mkdtemp())
os.environ.update(LEAD_CACHE_DIR=str(TMP / "cache"), LEAD_HEADLESS="1", SERPER_API_KEY="x", ANTHROPIC_API_KEY="x")

import openpyxl  # noqa: E402
import pymupdf  # noqa: E402

CALLS = {"search": 0, "claude": 0, "plain_refused": 0}
MODE = {"found": True, "bad_key": False}


def pdf(lines, link=None):
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((50, 60 + 20 * i), line, fontsize=10)
    if link:
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(45, 50 + 20 * (len(lines) - 1), 400, 66 + 20 * (len(lines) - 1)), "uri": link})
    return doc.tobytes()


REPORT = ["Staff report, 14 May 2026. 100 Sample Rd, self-storage, 300 units in three buildings.",
          "Applicant: Sample Storage LLC. Owner: Old Farm Trust.", "Engineer: Example Engineering."]
TEAM = ("<h1>Demo Development Group</h1><p>Dana Example, Director of Construction, leads our Sample Storage LLC project at "
        "Exampleton. Reach her below.</p><a href='mailto:dana@demodev.example'>Email Dana Example</a>"
        "<p>Main office (555) 555-0100. Personal: dana.example@gmail.com</p>" + "<p>filler text</p>" * 20)
NONE = {"score": "High", "reason": "test"}


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def send(self, body, kind="text/html", code=200):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/") or "/"
        plain = "LeadEnrichment" in self.headers.get("User-Agent", "")
        if path.startswith("/AgendaCenter") and plain:
            CALLS["plain_refused"] += 1
            return self.send("Access Denied", code=403)          # only a real browser gets in
        if path == "/AgendaCenter/Search":
            return self.send("<p>You searched for Sample</p>" + "<p>filler</p>" * 30 +
                             "<a href='/AgendaCenter/ViewFile/Agenda/_05142026-10' aria-label='May 14, 2026, Planning Commission "
                             "Regular Meeting. View Agenda'></a><a href='/AgendaCenter/ViewFile/Agenda/_06012026-11'>Jun 1, 2026 "
                             "Parks & Recreation Board agenda</a>")
        if path == "/AgendaCenter/ViewFile/Agenda/_05142026-10":
            return self.send(pdf(["Planning Commission agenda, 14 May 2026", "PC 6: 100 Sample Rd, self-storage, 300 units",
                                  "Complete packet for Sample Rd"], f"{BASE}/packet.pdf"), "application/pdf")
        if path == "/moved.pdf":        # refuses simple tools, and sends browsers to another site
            if plain:
                return self.send("Access Denied", code=403)
            self.send_response(302)
            self.send_header("Location", f"{BLOCKED}/files/packet.pdf")
            self.end_headers()
            return
        if path in ("/packet.pdf", "/files/packet.pdf"):
            return self.send(pdf(REPORT), "application/pdf")
        if path == "/team":
            return self.send(TEAM)
        if path.startswith("/blocked"):
            return self.send("Access Denied. Verify you are human", code=403)
        self.send("<h1>Town of Exampleton</h1>" + "<p>Welcome to the town.</p>" * 20)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/search":
            CALLS["search"] += 1
            if MODE["bad_key"]:
                return self.send("{}", "application/json", 403)
            q, hits = data["q"], []
            if MODE["found"]:
                hits = [{"title": "Agenda Center", "link": f"{BASE}/AgendaCenter", "snippet": "Town of Exampleton agendas"},
                        {"title": "Blocked news", "link": f"{BLOCKED}/blocked1", "snippet": "Storage on Sample Rd"},
                        {"title": "Blocked news", "link": f"{BLOCKED}/blocked2", "snippet": "Storage on Sample Rd"},
                        {"title": "Blocked minutes", "link": f"{BLOCKED}/blocked3", "snippet": "Hidden Applicant LLC c/o Pat Preview "
                         "(Applicant) 100 Sample Rd storage"}]
                if "Sample Storage LLC" in q or "Demo" in q:
                    hits += [{"title": "Demo Development Group team", "link": f"{BASE}/team{end}", "snippet": "Dana Example"}
                             for end in ("", "/")]      # the same page under two links
            return self.send(json.dumps({"organic": hits}), "application/json")
        CALLS["claude"] += 1
        prompt = data["messages"][0]["content"]
        assert data["output_config"]["format"]["type"] == "json_schema"
        text = json.dumps(brain(prompt))
        events = [("message_start", {"type": "message_start", "message": {
                      "id": "m", "type": "message", "role": "assistant", "model": data["model"], "content": [],
                      "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 1}}}),
                  ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
                  ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}),
                  ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                  ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                     "usage": {"output_tokens": 200}}),
                  ("message_stop", {"type": "message_stop"})]
        self.send("".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events), "text/event-stream")


def brain(prompt):
    """A stand-in for Claude, with deliberate mistakes that the tool must catch."""
    task = re.match(r"TASK: (\w+)", prompt).group(1)
    if task == "LEAD":
        return {"county": "Example", "road_name": "Sample Rd", "street_number": "100", "use": "self-storage",
                "size_or_units": "300 units", "short_address": "100 Sample Rd"}
    if task == "LABEL":
        rows = re.findall(r"^(\d+)\. (.*)$", prompt.split("search result number.")[-1] if "search result number." in prompt
                          else prompt.split("every result number.")[-1], re.M)
        return {"results": [{"n": int(n), "keep": "team" in t or "Blocked" in t, "same_project": False, "priority": 3} for n, t in rows]}
    if task == "PICK":
        rows = re.findall(r"^(\d+)\. (.*)$", prompt, re.M)
        return {"n": next((int(n) for n, t in rows if "AgendaCenter" in t and "agendas and minutes" in prompt), 0), "reason": ""}
    if task == "READ":
        page = prompt.split("<page>")[1]
        out = {"same_site": False, "same_project": False, "matching_quote": "", "doc_type": "other", "doc_date": "",
               "people": [], "events": [], "contacts": [], "follow": []}
        if "Staff report" in page:
            out.update(same_site=True, same_project=True, matching_quote="100 Sample Rd, self-storage, 300 units", doc_type="staff_report",
                       doc_date="2026-05-14", people=[
                {"name": "Sample Storage LLC", "is_company": True, "role": "applicant", "job_title": "", "employer": "", "quote": "Applicant: Sample Storage LLC"},
                {"name": "Old Farm Trust", "is_company": True, "role": "landowner", "job_title": "", "employer": "", "quote": "Owner: Old Farm Trust"},
                {"name": "Invented Person", "is_company": False, "role": "developer", "job_title": "", "employer": "", "quote": "Developer: Invented Person"}])
        elif "Planning Commission agenda" in page:
            follow = re.search(r"^(\d+)\. Complete packet", prompt, re.M)
            out.update(same_site=True, same_project=True, matching_quote="100 Sample Rd, self-storage, 300 units", doc_type="agenda",
                       doc_date="2026-05-14", follow=[int(follow.group(1))] if follow else [])
        elif "Hidden Applicant LLC" in page:
            out.update(same_site=True, matching_quote="100 Sample Rd storage", doc_type="minutes", people=[
                {"name": "Pat Preview", "is_company": False, "role": "representative", "job_title": "", "employer": "Hidden Applicant LLC",
                 "quote": "Hidden Applicant LLC c/o Pat Preview"}])
        elif "Demo Development Group" in page:
            who = {"is_company": False, "role": "construction_lead", "job_title": "Director of Construction", "employer": "Demo Development Group"}
            out.update(doc_type="company_site", people=[
                {"name": "Dana Example", **who, "quote": "Dana Example, Director of Construction"},
                {"name": "Demo Development Group", "is_company": True, "role": "parent_company", "job_title": "", "employer": "", "quote": "Demo Development Group"}],
                contacts=[{"belongs_to": "Dana Example", "kind": "email", "value": "dana@demodev.example", "use": "work"},
                          {"belongs_to": "Dana Example", "kind": "email", "value": "dana.example@gmail.com", "use": "personal"},
                          {"belongs_to": "Dana Example", "kind": "email", "value": "made.up@demodev.example", "use": "work"},
                          {"belongs_to": "Demo Development Group", "kind": "phone", "value": "(555) 555-0100", "use": "company_general"}])
        return out
    known = "Demo Development Group" in prompt
    if task == "IDENTIFY":
        return {"main_candidate": "Sample Storage LLC", "basis": "applicant", "real_company": "Demo Development Group" if known else "",
                "link": "proven" if known else "unproven", "people_behind": ["Dana Example"] if known else [], "landowner": "Old Farm Trust",
                "applicant": "Sample Storage LLC", "engineer": "", "reason": ""}
    return {"developer": "Sample Storage LLC", "basis": "applicant", "real_company": "Demo Development Group", "link": "proven",
            "landowner": "Old Farm Trust", "applicant": "Sample Storage LLC", "contact_person": "Dana Example",
            "contact_role": "Director of Construction", "contact_why": "Runs construction", "contact_authority_clear": True,
            "backup_person": "Invented Person", "backup_role": "CEO", "status": "active", "status_text": "", "next_date": "",
            "ownership_change": "", "builder": "Ghost Builders", "builder_level": "named",
            "scores": {k: dict(NONE) for k in ("project", "company", "person", "build")},
            "evidence_for": [{"claim": "Applicant named", "fact": 1}, {"claim": "Bad fact", "fact": 999}], "evidence_against": [],
            "rejected": [], "gaps": ["status"], "next_searches": ["Sample Rd news"]}


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
BASE = f"http://127.0.0.1:{server.server_port}"
BLOCKED = f"http://localhost:{server.server_port}"      # a second site, which refuses everyone
os.environ.update(SERPER_URL=f"{BASE}/search", ANTHROPIC_BASE_URL=BASE, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
threading.Thread(target=server.serve_forever, daemon=True).start()

import run  # noqa: E402
from enrichment import report, settings as S  # noqa: E402
from enrichment.core import CACHE, Budget, SetupError  # noqa: E402
from enrichment.leads import read_leads  # noqa: E402
from enrichment.pages import Pages, page_key  # noqa: E402
from enrichment.steps import Enricher, same_name  # noqa: E402

LEAD = {"number": "1", "project": "Exampleton Self-Storage", "address": "100 Sample Rd", "city": "Exampleton", "state": "OH",
        "zip": "00000", "description": "300 self-storage units in three buildings"}


class Offline(unittest.TestCase):
    def setUp(self):
        MODE.update(found=True, bad_key=False)
        for f in CACHE.rglob("*.json"):
            f.unlink()

    def test_whole_run(self):
        r = run.enrich(LEAD, say=lambda s: None)
        a = r["answer"]
        self.assertGreater(CALLS["plain_refused"], 0, "the browser fallback was not exercised")
        self.assertEqual((a["developer"], a["real_company"], a["contact_person"]),
                         ("Sample Storage LLC", "Demo Development Group", "Dana Example"))
        self.assertEqual(a["scores"]["project"]["score"], "High")
        # The ten searches all ran, and the agenda site was searched for the road and the address.
        steps = [e["step"] for e in r["searches"]]
        self.assertEqual(steps[:10], ["search"] * 10)
        self.assertEqual(steps.count("agenda"), 2)
        # The packet was reached only through the link inside the agenda PDF.
        self.assertTrue(any(d["url"].endswith("/packet.pdf") and d["grade"] == "A" for d in r["documents"]))
        # Made-up names, builders, emails and facts are gone.
        text = report.report(r)
        self.assertEqual((a["backup_person"], a["builder"], a["builder_level"]), ("", "", "none_found"))
        self.assertNotIn("made.up@demodev.example", [c["value"] for c in a["contacts"]])
        self.assertEqual([e["fact"] for e in a["evidence_for"]], [1])
        # A page that would not open still counts through its search preview, as weak evidence.
        hidden = [f for f in r["facts"] if f.get("name") == "Pat Preview"]
        self.assertEqual([(f["grade"], f["preview"]) for f in hidden], [("C", True)])
        # Professional contacts first, and no personal one when a professional one exists.
        self.assertEqual([c["value"] for c in a["contacts"]], ["dana@demodev.example", "(555) 555-0100"])
        self.assertEqual(a["scores"]["person"]["score"], "Medium")     # not named in an official record
        self.assertNotIn("parks", json.dumps(r["documents"]).lower())
        # A site that refuses is tried twice in total, never again, and no page is read twice.
        failed = [p["url"] for p in r["pages"] if p["result"].startswith("failed")]
        self.assertEqual((len(failed), len(set(failed))), (2, 2))
        self.assertIn("kept refusing", " ".join(r["not_checked"]))
        opened = [p["url"].rstrip("/") for p in r["pages"] if p["result"] == "opened"]
        self.assertEqual(len(opened), len(set(opened)))
        self.assertIn("Owner to look up by hand", " ".join(r["not_checked"]))
        self.assertGreater(r["run"]["failed_pages"], 0)
        self.assertLessEqual(r["run"]["searches"], S.MAX_SEARCHES)
        self.assertIn("## Search log", text)
        before = CALLS["search"], CALLS["claude"]
        run.enrich(LEAD, say=lambda s: None)
        self.assertEqual(before, (CALLS["search"], CALLS["claude"]), "a repeat run should cost nothing")

    def test_nothing_found(self):
        MODE["found"] = False
        r = run.enrich(LEAD, say=lambda s: None)
        self.assertEqual(r["answer"]["developer"], "")
        self.assertTrue(report.headline(r).startswith("Not found"))
        self.assertEqual(report.action(r)[0], "Check a record first")
        report.report(r)

    def test_bad_key_stops_clearly(self):
        MODE["bad_key"] = True
        with self.assertRaisesRegex(SetupError, "SERPER_API_KEY"):
            run.enrich(LEAD, say=lambda s: None)

    def test_excel_and_summary(self):
        book = openpyxl.Workbook()
        book.active.append(["Lead", "Project", "Street address", "City", "State", "ZIP", "What is planned"])
        book.active.append([1, "Exampleton Self-Storage", "100 Sample Rd", "Exampleton", "NH", 3062, "300 units"])
        book.active.append([2, "Second", "5 Other St", "Exampleton", "OH", "44224", "Storage"])
        book.save(TMP / "leads.xlsx")
        leads = read_leads(TMP / "leads.xlsx")
        self.assertEqual([(x["number"], x["zip"]) for x in leads], [("1", "03062"), ("2", "44224")])
        sys.argv = ["run.py", str(TMP / "leads.xlsx"), "--output", str(TMP / "out")]
        self.assertEqual(run.main(), 0)
        text = (TMP / "out" / "summary.md").read_text()
        self.assertIn("| 1 |", text)
        self.assertIn("| 2 |", text)

    def test_file_on_another_site(self):
        pages = Pages()
        try:
            self.assertIn("Sample Storage LLC", " ".join(pages.open(f"{BASE}/moved.pdf")["parts"]))
        finally:
            pages.close()

    def test_parallel_keeps_order_and_limits(self):
        """Pages load together, in any order, but the result is the same every time and no site gets too many visits."""
        def go():
            now, most, lock = {}, {"all": 0, "site": 0}, threading.Lock()

            class SlowPages:
                def open(self, url):
                    with lock:
                        now[url] = url.split("/")[2]
                        most["all"] = max(most["all"], len(now))
                        most["site"] = max(most["site"], max(map(list(now.values()).count, now.values())))
                    time.sleep(random.uniform(0.01, 0.06))
                    with lock:
                        del now[url]
                    return {"parts": [f"Words from {url}. " * 5], "links": [], "pdf": False}

            class Reader:
                def ask(self, model, prompt, schema):
                    url = re.search(r"https://\S+", prompt.split("PAGE:")[1]).group(0)
                    return {"same_site": True, "same_project": False, "matching_quote": "", "doc_type": "news", "doc_date": "",
                            "people": [], "contacts": [], "follow": [],
                            "events": [{"date": "", "what": url, "quote": f"Words from {url}."}]}

            e = Enricher(LEAD, None, SlowPages(), Reader(), Budget(), say=lambda s: None)
            e.card = {"road_name": "Sample Rd", "short_address": "100 Sample Rd", "use": "self-storage"}
            for n in range(30):
                url = f"https://site{n % 5}.example/{n}"
                e.results[url] = {"title": str(n), "url": url, "date": "", "keep": True, "priority": 5 - n // 6}
            e.pool = ThreadPoolExecutor(S.PARALLEL)
            e.open_best("confirm", lambda r: r["keep"], "test")
            e.pool.shutdown()
            return [f["what"] for f in e.facts], most

        runs = [go() for _ in range(4)]
        self.assertEqual(len(runs[0][0]), S.STEP_LIMITS["confirm"][1])
        self.assertTrue(all(facts == runs[0][0] for facts, _ in runs), "the order must not depend on which page is fastest")
        self.assertTrue(all(1 < m["all"] <= S.PARALLEL and m["site"] <= S.PAGES_PER_SITE for _, m in runs), runs)

    def test_notes_are_removed_from_names(self):
        e = Enricher(LEAD, None, None, None, Budget())
        e.facts = [{"name": n} for n in ("Dana Example", "North Sample LLC", "South Sample LLC")]
        self.assertEqual(e.supported("Dana Example (contact for North Sample LLC; control not shown) [12]"), "Dana Example")
        self.assertEqual(e.supported("Disputed: North Sample, LLC and South Sample, LLC [3]"), "North Sample LLC")
        self.assertEqual(e.supported("North Sample, LLC and South Sample, LLC", several=True), "North Sample LLC; South Sample LLC")
        self.assertEqual(e.supported("Invented Person"), "")

    def test_person_is_looked_up_by_name(self):
        """The person's own company never mentions the project, so it is found only by searching for the name alone."""
        asked = []

        class Web:
            def run(self, query):
                asked.append(query)
                return [{"title": "Our staff", "url": "https://fuel.example/staff", "date": "", "snippet": "Dana Example, owner"}]

            def open(self, url):
                return {"parts": ["Example Fuel Company. Dana Example, owner. Call (555) 555-0142."], "links": [], "pdf": False}

        class Reader:
            def ask(self, model, prompt, schema):
                if prompt.startswith("TASK: LABEL"):
                    about = "even if it does not mention the project" in prompt and "Dana Example" in prompt.split("For each search")[0]
                    return {"results": [{"n": 1, "keep": about, "same_project": False, "priority": 3}]}
                return {"same_site": False, "same_project": False, "matching_quote": "", "doc_type": "company_site", "doc_date": "",
                        "events": [], "follow": [],
                        "people": [{"name": "Dana Example", "is_company": False, "role": "other", "job_title": "owner",
                                    "employer": "Example Fuel Company", "quote": "Dana Example, owner"}],
                        "contacts": [{"belongs_to": "Example Fuel Company", "kind": "phone", "value": "(555) 555-0142",
                                      "use": "company_general"}]}

        web = Web()
        e = Enricher(LEAD, web, web, Reader(), Budget(), say=lambda s: None)
        e.card, e.place = {"road_name": "Sample Rd", "short_address": "100 Sample Rd", "use": "self-storage"}, "Exampleton OH"
        answer = {"contact_person": "Dana Example", "backup_person": "", "developer": "Sample Storage LLC", "real_company": "",
                  "landowner": "", "contacts": []}
        e.pool = ThreadPoolExecutor(S.PARALLEL)
        self.assertTrue(e.look_up(answer))
        self.assertFalse(e.look_up(answer), "the same person should be looked up only once")
        e.pool.shutdown()
        self.assertTrue(asked and not any("Sample Storage" in q for q in asked))
        self.assertEqual([(c["value"], c["who"], bool(c["note"])) for c in e.contacts(answer)],
                         [("(555) 555-0142", "Example Fuel Company", True)])

    def test_browser_choice(self):
        old = dict(os.environ)
        try:
            os.environ.pop("LEAD_HEADLESS")
            os.environ.pop("LEAD_BROWSER", None)
            self.assertEqual(Pages._mode(), "minimized")
            os.environ["LEAD_BROWSER"] = "Visible"
            self.assertEqual(Pages._mode(), "visible")
            os.environ["LEAD_BROWSER"] = "small"
            self.assertRaises(SetupError, Pages._mode)
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_page_order(self):
        self.assertEqual(page_key("http://www.town.gov/a/"), page_key("https://town.gov/a"))
        self.assertNotEqual(page_key("https://town.gov/a?id=1"), page_key("https://town.gov/a?id=2"))
        e = Enricher(LEAD, None, None, None, Budget())
        for url, priority in (("https://www.facebook.com/post", 5), ("https://news.example/story", 1)):
            e.results[url] = {"url": url, "keep": True, "priority": priority, "same_project": True}
        self.assertEqual([r["url"] for r in e.best(lambda r: True)][0], "https://news.example/story")

    def test_names_and_budget(self):
        self.assertTrue(same_name("Sample T. Person, Esq.", "Sample Person"))
        self.assertTrue(same_name("Sample Storage LLC", "Sample Storage"))
        self.assertTrue(same_name("Ann VanSample", "Ann Van Sample"))
        self.assertFalse(same_name("Person", "Sample Person"))
        self.assertFalse(same_name("Sample Storage LLC", "Sample Homes LLC"))
        b = Budget()
        for _ in range(50):
            if b.can_search("behind"):
                b.searched("behind")
        self.assertEqual(b.searches, S.STEP_LIMITS["behind"][0])
        b.failed = S.MAX_FAILED_PAGES
        self.assertFalse(b.can_open("contact"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
