"""The 11 steps of the method (version 12). One Enricher handles one lead."""
import datetime as dt
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlparse

from . import settings as S
from .claude import form
from .core import PageError, SetupError
from .pages import host, on_site, page_key, relevant_text

PROJECT_ROLES = ("developer", "applicant", "client", "landowner", "past_owner", "parent_company", "manager_or_member",
                 "representative", "construction_lead", "executive", "builder", "engineer", "architect",
                 "attorney", "broker", "registered_agent", "tenant_or_brand", "government", "other")
OFFICIAL = ("application", "staff_report", "minutes", "agenda", "notice", "permit", "property_record", "registry")
DOC_TYPES = OFFICIAL + ("company_site", "news", "directory", "listing", "other")
STATUSES = ("under_construction", "approved", "approved_with_pending", "active", "refused", "for_sale", "stalled",
            "unknown")
GAPS = ("project", "developer", "real_company", "person", "contact", "status")
HIGH = ("High", "Medium", "Low", "Not found", "Unknown")

LEAD_FORM = form(county=str, road_name=str, street_number=str, use=str, size_or_units=str, short_address=str)
LABEL_FORM = form(results=[{"n": int, "keep": bool, "same_project": bool, "priority": int}])
PICK_FORM = form(n=int, reason=str)
READ_FORM = form(
    same_site=bool, same_project=bool, matching_quote=str, doc_type=DOC_TYPES, doc_date=str,
    people=[{"name": str, "is_company": bool, "role": PROJECT_ROLES, "job_title": str, "employer": str, "quote": str}],
    events=[{"date": str, "what": str, "quote": str}],
    contacts=[{"belongs_to": str, "kind": ("email", "phone"), "value": str,
               "use": ("work", "company_general", "personal")}],
    follow=[int])
IDENTIFY_FORM = form(
    main_candidate=str,
    basis=("developer", "applicant", "client", "landowner_buying_or_building", "owner_only", "none"),
    real_company=str, link=("proven", "partly_proven", "unproven", "not_needed", "none"),
    people_behind=[str], landowner=str, applicant=str, engineer=str, reason=str)
ANSWER_FORM = form(
    developer=str, basis=("developer", "applicant", "client", "landowner_buying_or_building", "owner_only", "none"),
    real_company=str, link=("proven", "partly_proven", "unproven", "not_needed", "none"), landowner=str, applicant=str,
    contact_person=str, contact_role=str, contact_why=str, contact_authority_clear=bool,
    backup_person=str, backup_role=str,
    status=STATUSES, status_text=str, next_date=str, ownership_change=str,
    builder=str, builder_level=("named", "likely", "none_found"),
    scores={k: {"score": HIGH, "reason": str} for k in ("project", "company", "person", "build")},
    evidence_for=[{"claim": str, "fact": int}], evidence_against=[{"claim": str, "fact": int}],
    rejected=[{"name": str, "reason": str}], gaps=[GAPS], next_searches=[str])


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def squash(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


NOISE = {"llc", "inc", "ltd", "lp", "llp", "co", "corp", "corporation", "company", "the", "mr", "mrs", "ms", "dr",
         "esq", "jr", "sr", "pe", "aia"}


def tokens(name):
    return [t for t in norm(name).split() if t not in NOISE and len(t) > 1]


def same_name(a, b):
    """'David M. Reed, Esq.' is 'David Reed'; 'Sample Storage LLC' is 'Sample Storage'."""
    if tokens(a) and "".join(tokens(a)) == "".join(tokens(b)):      # VanDeusen is Van Deusen
        return True
    x, y = set(tokens(a)), set(tokens(b))
    small, big = sorted((x, y), key=len)
    return bool(small) and small <= big and (len(small) > 1 or len(big) == 1)


def name_inside(name, text):
    """Where a name of two words or more starts inside a longer text, or -1."""
    n, t = tokens(name), tokens(text)
    return next((i for i in range(len(t) - len(n) + 1) if t[i:i + len(n)] == n), -1) if len(n) > 1 else -1


class Enricher:
    def __init__(self, lead, search, pages, claude, budget, owner_note="", say=print):
        self.lead, self.search, self.pages, self.claude, self.budget = lead, search, pages, claude, budget
        self.owner_note, self.say = owner_note, say
        self.today = dt.date.today()
        self.results = {}          # url -> search result
        self.docs, self.facts, self.removed = [], [], []
        self.search_log, self.page_log, self.not_checked = [], [], []
        self.tried = set()
        self.known = {}            # page key -> the first link seen for that page
        self.refusals = {}         # site -> how often it refused us
        self.unread = set()        # pages that would not open
        self.previewed = set()
        self.targets = []          # names we are looking into
        self.looked_up = []        # people searched for by name alone

    # ======================================================================
    def run(self):
        """Slow work (searches, pages, Claude's reading) overlaps in the pool. Only this thread changes what we know,
        always in the same order, so a repeat run gives the same answer."""
        self.pool = ThreadPoolExecutor(S.PARALLEL)
        try:
            return self.steps()
        finally:
            self.pool.shutdown(cancel_futures=True)

    def steps(self):
        self.say("Step 1   Reading the lead")
        self.step1_lead()
        self.say("Step 2a  Running the ten searches")
        self.step2_searches()
        self.say("Step 2b  Searching the town's official agenda site")
        self.step2_agenda_site()
        self.say("Step 2d  Checking the property owner")
        self.step2_owner()
        self.say("Step 3   Opening the best documents")
        self.step3_confirm()
        if not self.people() or not any(d["same_site"] for d in self.docs):
            self.say("Step 11  Nothing reliable found")
            return self.pack(self.empty_answer())
        self.say("Step 4   Choosing the main candidate")
        who = self.identify()
        self.say(f"         {who['main_candidate'] or 'no developer named yet'}")
        self.say("Step 5   Finding who is behind it")
        who = self.step5_behind(who)
        self.say("Step 6   Checking the newest records")
        self.step6_status(who)
        who = self.identify()
        self.say("Step 7   Choosing the person")
        self.step7_person(who)
        self.say("Step 8   Finding contact details and a builder")
        self.step8_contact(who, self.answer())
        self.say("Step 9   Challenging the answer")
        answer = self.answer()
        if self.look_up(answer):
            answer = self.answer()
        for _ in range(S.GAP_ROUNDS):
            queries = [q for q in answer["next_searches"] if q.strip()][:3]
            if not answer["gaps"] or not queries or not self.budget.can_search("gaps"):
                break
            self.say(f"Step 10  Filling gaps: {', '.join(answer['gaps'])}")
            before = len(self.facts)
            self.research("gaps", queries, "missing facts: " + ", ".join(answer["gaps"]))
            if len(self.facts) == before:
                break
            answer = self.answer()
        answer = self.answer(challenge=answer)
        if self.look_up(answer):            # the last check chose someone else
            answer["contacts"] = self.contacts(answer)
        self.say("Step 11  Writing the report")
        return self.pack(answer)

    # ---- Step 1 -----------------------------------------------------------
    def step1_lead(self):
        got = self.claude.ask(S.READ_MODEL, f"""TASK: LEAD
Split this construction lead into search terms.
{self.lead_text()}

- county: the US county this town or ZIP is in, without the word "County". This is the one field where you may use general geography. Leave it empty if unsure.
- road_name: the main road only, such as "Main Street". No number, no direction words.
- street_number: digits only, or empty.
- use: what is being built, two to four plain words, such as "self-storage" or "medical office".
- size_or_units: the most distinctive size detail, such as "300 units" or "39,000 sq ft", or empty.
- short_address: street number and road name. With no number, use the road name.""", LEAD_FORM)
        self.card = {k: v.strip() for k, v in got.items()}
        self.card["use"] = self.card["use"] or "construction"
        self.card["short_address"] = self.card["short_address"] or self.lead["address"] or self.card["road_name"]
        self.place = f"{self.lead['city']} {self.lead['state']}"

    def lead_text(self):
        x = self.lead
        return (f"Project: {x['project']}\nAddress: {x['address']}, {x['city']}, {x['state']} {x['zip']}\n"
                f"What is planned: {x['description']}")

    # ---- Step 2 -----------------------------------------------------------
    def step2_searches(self):
        c, x, p, year = self.card, self.lead, self.place, self.today.year
        road, use, addr = c["road_name"], c["use"], c["short_address"]
        area = f"{c['county']} County" if c["county"] else ""
        ten = [
            addr and f"{addr} {p} planning commission {use}",
            f"{x['project'] or use} {p} applicant owner site plan",
            addr and f"{addr} {p} {use} {year} minutes agenda",
            road and f"{road} {p} {use} proposed",
            road and f"{road} {p} {use} special use permit conditional use variance",
            road and f"{road} {p} rezoning land development plan site plan",
            road and area and f"{road} {area} {x['state']} {use} planning zoning",
            c["size_or_units"] and f"{c['size_or_units']} {use} {p}",
            f"{p} {use} proposal residents council news",
            road and f"{road} {p} {use} {year - 1} minutes agenda",
        ]
        self.search_all("search", [q for q in ten if q][:S.BASE_SEARCHES])
        self.label("this exact project, or this exact site")

    def step2_agenda_site(self):
        c = self.card
        options = [r for r in self.results.values() if self.looks_like_agenda(r["url"])]
        if not options:
            area = f"{c['county']} County" if c["county"] else ""
            options = self.do_search("agenda", f"{self.place} {area} planning commission agendas minutes official site")
        pick = self.pick(options, f"the official website where {self.lead['city']}, {self.lead['state']} (or the county "
                                  "or township that decides planning for this site) publishes planning agendas and minutes")
        if not pick:
            self.not_checked.append("The town's official agenda site was not found")
            return
        terms = list(dict.fromkeys(t for t in (c["road_name"], c["short_address"]) if t))[:2]
        found = 0
        for term in terms:
            if self.budget.can_search("agenda"):
                found += self.search_agenda_site(pick["url"], term)
        if not found:
            self.meeting_list(pick["url"])

    @staticmethod
    def looks_like_agenda(url):
        return bool(re.search(r"agenda|minutes|granicus|legistar|civicclerk|boarddocs|novusagenda|civicweb|"
                              r"planning", url, re.I)) and not on_site(url, S.AI_SUMMARY_SITES)

    BOARDS = re.compile(r"plann|zoning|council|appeal|supervisor|alder|commission|board|trustee|select", re.I)
    OTHER_BOARDS = re.compile(r"park|recreation|forestry|senior|library|school|cemetery|arts", re.I)
    MEETING = re.compile(r"agenda|minutes|packet|viewfile|metaviewer|staff.?report|hearing", re.I)

    def search_agenda_site(self, url, term):
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        self.budget.searched("agenda")
        entry = {"n": self.budget.searches, "step": "agenda", "query": f"{term} (on {host(url)})", "urls": []}
        self.search_log.append(entry)
        page = None
        if "agendacenter" in url.lower() or "civicplus" in url.lower():
            page = self.fetch("agenda", f"{root}/AgendaCenter/Search/?term={quote(term)}&CIDs=all&startDate=&endDate="
                                        "&dateRange=&dateSelector=")
        if page is None and self.budget.can_open("agenda"):
            page = self.fetch("agenda", url, search_term=term)
        links = (page or {}).get("links", [])
        # A "Minutes" link often has no board name, so borrow it from the agenda of the same meeting.
        meeting = lambda u: (re.search(r"_\d{8}-\d+", u) or [""])[0]
        boards = {meeting(u): l for l, u in links if meeting(u) and self.BOARDS.search(l)}
        kept = 0
        for label, link in links:
            text = f"{label} {link}"
            if not self.MEETING.search(text) or not (host(link) == host(url) or self.looks_like_agenda(link)):
                continue
            board = f"{label} {boards.get(meeting(link), '')}"
            if self.OTHER_BOARDS.search(board) or not self.BOARDS.search(board):
                continue
            link = self.one(link)
            entry["urls"].append(link)
            if link not in self.results:
                self.results[link] = {"title": " ".join(board.split())[:200], "url": link, "snippet": "",
                                      "date": self.date_in(text), "first": entry["n"], "keep": True,
                                      "same_project": False, "from_agenda": True,
                                      "priority": 4 if re.search(r"plann|zoning|appeal", board, re.I) else 3}
                kept += 1
        entry["urls"] = list(dict.fromkeys(entry["urls"]))[:20]
        return kept

    def meeting_list(self, url):
        """No useful search box: keep this year's and last year's planning meetings from the list."""
        if not self.budget.can_open("agenda"):
            return
        page = self.fetch("agenda", url)
        years = (str(self.today.year), str(self.today.year - 1))
        for label, link in (page or {}).get("links", []):
            text = f"{label} {link}"
            if self.MEETING.search(text) and any(y in text for y in years) and \
                    any(squash(w) in squash(text) for w in (self.card["road_name"], self.card["use"]) if w):
                link = self.one(link)
                self.results.setdefault(link, {"title": label, "url": link, "snippet": "", "date": self.date_in(text),
                                               "first": 0, "keep": True, "same_project": False, "priority": 3,
                                               "from_agenda": True})

    @staticmethod
    def date_in(text):
        m = re.search(r"_(\d{2})(\d{2})(20\d{2})\b|_(\d{2})(\d{2})(20\d{2})-", text)
        if m:
            g = [v for v in m.groups() if v]
            return f"{g[2]}-{g[0]}-{g[1]}"
        m = re.search(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (20\d{2})", text)
        if m:
            try:
                return dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date().isoformat()
            except ValueError:
                pass
        return ""

    def step2_owner(self):
        c, x = self.card, self.lead
        if self.owner_note:
            self.read_text(self.owner_note, "supplied by the reader from the county record", "Owner note", "property_record")
            return
        area = f"{c['county']} County" if c["county"] else x["city"]
        a, b = self.search_all("owner", [f"{x['address'] or c['short_address']} {self.place} property owner parcel record",
                                         f"{area} {x['state']} official property search assessor auditor parcel"])
        portal = self.pick(b + a, f"the official government site where anyone can look up property owners in "
                                  f"{area}, {x['state']}")
        self.label("this exact site: its owner, sales or parcel record", only=a)
        self.open_best("owner", lambda r: r in a, "who owns this exact site, and past sales", most=2)
        if not any(d["doc_type"] == "property_record" and d["same_site"] for d in self.docs):
            where = portal["url"] if portal else f"the {area} property records site"
            self.not_checked.append(f"Owner to look up by hand: {where}, address {x['address']}, {x['city']}. Look for "
                                    "the current owner, the sales history and the mailing name")

    # ---- Step 3 -----------------------------------------------------------
    def step3_confirm(self):
        focus = "this exact project: everyone named, their role, what happened and when"
        self.open_best("confirm", lambda r: r.get("keep"), focus)
        self.read_previews(focus)
        # A parcel number found on the way is worth one more search.
        if not any(d["same_project"] for d in self.docs) and self.budget.can_search("search"):
            text = " ".join(f["quote"] for f in self.facts) + " ".join(d["quote"] for d in self.docs if d["same_site"])
            m = re.search(r"parcel[^0-9]{0,25}([0-9][0-9A-Z.\-]{5,20})", text, re.I)
            if m:
                self.do_search("search", f"{m.group(1).strip('.-')} {self.place}")
                self.label("this exact project, or this exact site")
                self.open_best("confirm", lambda r: r.get("keep"), focus, most=3)
                self.read_previews(focus)

    def best(self, test):
        """Unopened results that pass the test: best first, then newest."""
        todo = [r for r in self.results.values() if r["url"] not in self.tried and test(r)
                and not on_site(r["url"], S.NEVER_OPEN) and not self.skipped(r["url"])
                and not any(x in r["url"] for x in S.REDIRECT_LINKS)]
        todo.sort(key=lambda r: r.get("date") or "", reverse=True)
        return sorted(todo, key=lambda r: (on_site(r["url"], S.LAST_RESORT_SITES), -r.get("same_project", False),
                                           -r.get("priority", 0)))

    # ---- Step 4 -----------------------------------------------------------
    def identify(self):
        got = self.claude.ask(S.DECIDE_MODEL, f"""TASK: IDENTIFY
Decide who is developing this project, using only the numbered facts.
{self.lead_text()}

FACTS
{self.fact_sheet()}

Choose main_candidate from facts marked PROJECT, by the first line that applies:
1. named as the developer; 2. the applicant or permit holder, unless they only applied for someone else; 3. the client named on the plans; 4. the landowner, but only if a fact shows they are also buying or building.
If none applies but a current owner of the site is known, set basis to "owner_only" and leave main_candidate empty. The owner may be a seller, a landlord or an investor. Never let the owner replace a named applicant or developer.
A brand on the building may be the owner, the operator or only a licence. Do not assume which.
A fact marked PREVIEW was seen only in a search result, because the page would not open. Alone it is weak, but previews of an official site that agree with each other outweigh a press report. When a source lists owners and an applicant separately, keep them separate.

link says how well the main candidate (or, if there is none, the owner) is tied to the real company behind it:
- not_needed: it is already a normal operating company or a named person
- proven: an official record names the parent company or the person who controls it, or two independent facts point to the same company
- partly_proven: one fact only
- unproven: nothing, or the facts disagree
A law firm's or registered agent's address is not a link. Someone who only speaks for a company does not control it.
people_behind: people tied to the candidate, the real company or the owner. Leave out government staff and the public.
Write each name as it appears in a fact: the name alone, with no notes, brackets, fact numbers or second name. Put doubts in the text fields. Only landowner may hold several names, separated by semicolons.""",
                              IDENTIFY_FORM)
        for k in ("main_candidate", "real_company", "applicant", "engineer"):
            got[k] = self.supported(got[k])
        owners = self.supported(got["landowner"], several=True).split("; ")
        got["landowner"] = owners[0]
        got["focus"] = got["main_candidate"] or got["landowner"]
        # An applicant who is not the main name is still worth following, and so is a second owner.
        behind = []
        for n in [got["applicant"], *map(self.supported, got["people_behind"]), *owners[1:]]:
            if n and not any(same_name(n, x) for x in [got["focus"], *behind]):
                behind.append(n)
        got["people_behind"] = behind[:4]
        return got

    # ---- Step 5 -----------------------------------------------------------
    def step5_behind(self, who):
        name, x, use = who["focus"], self.lead, self.card["use"]
        if not name:
            return who
        self.targets = [n for n in dict.fromkeys([name, who["real_company"], *who["people_behind"]]) if n]
        q = [f'"{name}" {x["state"]} LLC manager member registered agent',
             f'"{name}" {x["city"]} {x["state"]} company contact',
             f'"{name}" {x["state"]} {use} development project planning']
        q += [f'"{p}" {x["city"]} {x["state"]} {use} developer' for p in who["people_behind"][:2] if p != name]
        if who["real_company"] and not same_name(who["real_company"], name):
            q.append(f'"{who["real_company"]}" {use} projects {x["city"]}')
        if who["landowner"] and not same_name(who["landowner"], name):
            q.append(f'"{who["landowner"]}" {x["city"]} {x["state"]}')
        if who["engineer"]:
            q.append(f'{who["engineer"]} "{name}" {use} plan')
        self.research("behind", q, "who owns, manages or stands behind " + ", ".join(self.targets))
        return self.identify()

    # ---- Step 6 -----------------------------------------------------------
    def step6_status(self, who):
        c, x, year = self.card, self.lead, self.today.year
        name = who["focus"]
        q = [f"{x['project'] or c['short_address']} {self.place} {year} approved denied appeal",
             f"{c['short_address']} {self.place} {c['use']} {year} hearing extension building permit construction",
             f"{c['short_address']} {self.place} sold for sale transfer {year}"]
        if name:
            q.append(f'"{name}" {self.place} {year}')
        self.research("status", q, "the newest news on this exact project: approval, refusal, appeal, sale, transfer, "
                                   "extension, delay, financing or construction start")

    # ---- Step 7 -----------------------------------------------------------
    def step7_person(self, who):
        company = who["real_company"] or who["focus"]
        if not company:
            return
        self.targets = [n for n in dict.fromkeys([company, who["focus"], *who["people_behind"]]) if n]
        q = [f"{company} director of construction development team leadership",
             f"{company} {self.lead['state']} about us team owner"]
        q += [f'"{p}" "{company}"' for p in who["people_behind"][:1] if not same_name(p, company)]
        self.research("person", q, f"who runs construction or development at {company}, and who owns or manages it")

    # ---- Step 8 -----------------------------------------------------------
    def step8_contact(self, who, answer):
        company = answer["real_company"] or who["real_company"] or who["focus"]
        people = [p for p in (answer["contact_person"], answer["backup_person"]) if p] or \
                 [p for p in who["people_behind"] if self.is_person(p)][:1]
        self.targets = [n for n in dict.fromkeys([*people, company]) if n]
        if not self.targets:
            return
        q = []
        for i, p in enumerate(people):
            q.append(f'"{p}" {company if not same_name(p, company) else self.place} email phone contact')
            if i == 0:          # the person may also run a company we have not heard of
                q.append(f'"{p}" {self.place} {self.card["use"]} company principal owner')
        if company:
            q += [f"{company} {self.lead['state']} contact us phone email",
                  f"{company} {self.card['use']} general contractor built"]
        q.append(f"{self.card['short_address']} {self.place} {self.card['use']} general contractor awarded")
        self.research("contact", q, "published business email and phone for " + ", ".join(self.targets)
                      + "; any company these people own or run; and the builder or general contractor they use")

    def look_up(self, answer):
        """Search for the main person by name alone, unless we already have their own professional contact.

        Their pages rarely mention a small project company, so a search that includes it hides them.
        """
        p = answer["contact_person"]
        if not p or any(same_name(p, x) for x in self.looked_up) or \
                any(c["level"] == 1 for c in answer["contacts"]) or not self.budget.can_search("by_name"):
            return False
        self.say(f"         Looking up {p} by name")
        self.looked_up.append(p)
        self.targets = [p]
        before = len(self.facts)
        self.research("by_name", [f'"{p}" {self.place} company owner president', f'"{p}" {self.lead["state"]} email phone contact'],
                      f"the company {p} owns, runs or works for, and a published business email or phone for {p} or that company")
        return len(self.facts) > before

    def is_person(self, name):
        return any(f["kind"] == "person" and same_name(f["name"], name) for f in self.facts)

    # ---- Step 9 -----------------------------------------------------------
    def answer(self, challenge=None):
        extra = ""
        if challenge:
            keep = {k: v for k, v in challenge.items() if k != "contacts"}
            extra = f"""
A FIRST ANSWER IS BELOW. Argue against it, then return a corrected answer.
- Is this the right project, or only the same site or a similar name?
- Is this the developer, or a seller, consultant, tenant or brand?
- Could the person be acting for someone else, or have left the company?
- Has the project been sold, refused or replaced?
- Does each fact really say what the answer claims? Remove any claim that fails.
{keep}
"""
        got = self.claude.ask(S.DECIDE_MODEL, f"""TASK: ANSWER
Today is {self.today}. A general contractor wants the person in charge of construction for this project.
{self.lead_text()}

FACTS (grade A = official record, B = company site or press, C = other)
{self.fact_sheet()}
{extra}
Rules for the developer: use PROJECT facts, first line that applies: named developer; applicant or permit holder unless only acting for someone else; client on the plans; landowner only if also buying or building. If only an owner is known, basis is "owner_only", developer stays empty and landowner is filled.
A fact marked PREVIEW was seen only in a search result, because the page would not open. Alone it is weak, but previews of an official site that agree with each other outweigh a press report. When a source lists owners and an applicant separately, keep them separate. "c/o" a person next to an applicant makes that person the contact for the applicant, with authority not confirmed.
Rules for link: not_needed = already an operating company or named person; proven = an official record names who controls it, or two independent facts agree; partly_proven = one fact; unproven = nothing or conflict.

contact_person: a small firm, family or single LLC -> its owner, manager or principal. A larger company -> head of construction or development; the president or CEO only as a fallback. A national brand with a local developer -> the local person leading this project. Prefer someone named on this project. If only an owner is known, choose a person for the owner. Never choose government staff, a member of the public, or an engineer, architect or surveyor. Leave it empty rather than guess.
contact_authority_clear: true only if a fact shows the person owns, manages or runs construction for the company.
status: use the newest dated facts. approved_with_pending = main approval given, but something is still pending. active = moving, no main approval yet. unknown = no recent record.
builder: "named" only if a fact names a contractor on this project; "likely" if the developer owns a construction company or used the same builder before.
scores: project, company, person, build (will it be built). High, Medium, Low, Not found or Unknown, each with one short reason.
Write each name as it appears in a fact: the name alone, with no notes, brackets, fact numbers or second name. Put doubts in the text fields. Only landowner may hold several names, separated by semicolons.
evidence_for: up to five strongest facts, by number. evidence_against: weak points, conflicts and doubts, with a fact number, or 0 if no fact applies.
rejected: other plausible names and why they were not chosen.
gaps: only important things still missing that a search could fix. next_searches: up to three new web searches for those gaps, without repeating these: {[e['query'] for e in self.search_log][-14:]}""", ANSWER_FORM)
        return self.check(got)

    def check(self, a):
        """Rules the code enforces, whatever the model said."""
        for k in ("developer", "real_company", "landowner", "applicant", "contact_person", "backup_person", "builder"):
            a[k] = self.supported(a[k], several=k == "landowner")
        if a["basis"] in ("owner_only", "none"):
            a["developer"] = ""
        elif not a["developer"]:
            a["basis"] = "owner_only" if a["landowner"] else "none"
        if not a["builder"]:
            a["builder_level"] = "none_found"
        if same_name(a["backup_person"], a["contact_person"]):
            a["backup_person"] = a["backup_role"] = ""
        if not a["contact_person"]:
            a["contact_role"] = a["contact_why"] = ""
            a["contact_authority_clear"] = False
        ids = {f["id"]: f for f in self.facts}
        a["evidence_for"] = [e for e in a["evidence_for"] if e["fact"] in ids][:5]

        def cap(key, limit, why):
            order = ("High", "Medium", "Low")
            now = a["scores"][key]
            if limit not in order:
                a["scores"][key] = {"score": limit, "reason": why}
            elif now["score"] in order and order.index(now["score"]) < order.index(limit):
                a["scores"][key] = {"score": limit, "reason": why}

        project_docs = [d for d in self.docs if d["same_site"] and d["same_project"]]
        if not project_docs:
            cap("project", "Low", "Only the site was found. No document describes this project")
        elif not any(d["grade"] == "A" for d in project_docs):
            cap("project", "Medium", "Site and project match, but not in an official record")

        def official(name):
            return any(f["grade"] == "A" and f["same_project"] and same_name(f.get("name", ""), name)
                       for f in self.facts)

        if not a["developer"]:
            if a["landowner"]:
                cap("company", "Low", "Only the owner is known, not confirmed as developer")
            else:
                cap("company", "Not found", "No developer was found")
        elif a["link"] not in ("proven", "not_needed") or not (official(a["developer"]) or official(a["real_company"])):
            cap("company", "Medium", "The company behind it is not fully proven by official records")
        if not a["contact_person"]:
            cap("person", "Not found", "No person was found")
        elif not (official(a["contact_person"]) and a["contact_authority_clear"]):
            cap("person", "Medium", "Not named on this project in an official record, or their authority is unclear")
        a["contacts"] = self.contacts(a)
        return a

    def supported(self, name, several=False):
        """Keep a name only if a checked fact contains it, and drop any notes written around it."""
        name = " ".join(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(name)).split()).strip(" ,;:-")
        if not tokens(name):
            return ""
        known = list(dict.fromkeys(n for f in self.facts for n in (f.get("name"), f.get("employer")) if n and tokens(n)))
        if any(same_name(k, name) and len(tokens(name)) <= len(tokens(k)) for k in known):
            return name
        # Longer than any known name: a note, or several names in one. Keep the known names inside it.
        inside = []
        for k in sorted(known, key=lambda k: -len(tokens(k))):
            if name_inside(k, name) >= 0 and not any(same_name(k, x) for x in inside):
                inside.append(k)
        inside.sort(key=lambda k: name_inside(k, name))
        if inside:
            return "; ".join(inside) if several else inside[0]
        if any(same_name(k, name) for k in known):      # such as an added middle name
            return name
        self.removed.append(f"{name}: no checked source names them")
        return ""

    # ---- contacts ----------------------------------------------------------
    def contacts(self, a):
        people = [p for p in (a["contact_person"], a["backup_person"]) if p]
        firms = [n for n in dict.fromkeys((a["real_company"], a["developer"], a["landowner"])) if n and n not in people]
        # Companies the chosen person works for, even if the project records do not name them.
        others = [f["employer"] for f in self.facts if f["kind"] == "person" and f["employer"]
                  and any(same_name(f["name"], p) for p in people)
                  and not any(same_name(f["employer"], n) for n in firms)]
        between = [f["name"] for f in self.facts if f["kind"] == "person" and f["same_project"]
                   and f["role"] in ("attorney", "representative", "engineer", "architect", "registered_agent")]
        out = {}
        for f in self.facts:
            if f["kind"] != "contact":
                continue
            who, level, note = "", 0, ""
            domain = f["value"].split("@")[-1].lower() if "@" in f["value"] else ""
            personal = f["use"] == "personal" or domain in S.PERSONAL_EMAIL_DOMAINS
            person = next((p for p in people if same_name(p, f["belongs_to"])), "")
            if not person and domain:       # dexample@ matches Dana Example, but the page does not say so
                box = squash(f["value"].split("@")[0])
                person = next((p for p in people if len(tokens(p)) > 1 and len(tokens(p)[-1]) > 2
                               and tokens(p)[-1] in box), "")
                note = "probably theirs: it matches the name, but the page does not say so" if person else ""
            if person:
                who, level = person, 3 if personal else 1
            elif any(same_name(n, f["belongs_to"]) for n in firms):
                who, level = f["belongs_to"], 3 if personal else 4
            elif any(same_name(n, f["belongs_to"]) for n in others):
                who, level = f["belongs_to"], 4
            elif any(same_name(n, f["belongs_to"]) for n in between):
                who, level = f["belongs_to"], 5
            if level in (1, 3, 4) and not f["same_project"] and not any(
                    same_name(n, x) for g in self.facts if g["url"] == f["url"] and g["kind"] in ("person", "company")
                    for x in (g["name"], g["employer"]) if x for n in firms):
                note = "; ".join(filter(None, (note, "the page does not mention this project, so confirm it is the same person")))
            if f["preview"]:
                note = "; ".join(filter(None, (note, "seen only in a search preview")))
            if level and (f["value"] not in out or out[f["value"]]["level"] > level):
                out[f["value"]] = {"value": f["value"], "kind": f["kind_of"], "who": who, "level": level, "note": note,
                                   "url": f["url"], "date": f["date"]}
        found = sorted(out.values(), key=lambda c: (c["level"], c["who"] != a["contact_person"], c["kind"] != "email"))
        if any(c["level"] == 1 for c in found):     # personal details only when no professional one exists
            found = [c for c in found if c["level"] != 3]
        return found

    # ======================================================================
    # Shared tools: search, label, open, read
    # ======================================================================
    def one(self, url):
        """One link per page, so the same page is never read twice."""
        return self.known.setdefault(page_key(url), url)

    def skipped(self, url):
        return self.refusals.get(host(url), 0) >= S.REFUSALS_PER_SITE

    def do_search(self, step, query):
        return self.search_all(step, [query])[0]

    def search_all(self, step, queries):
        """Run searches at the same time. Returns one list of results per query, in the same order."""
        started = []
        for query in queries:
            if not self.budget.can_search(step) or query in [e["query"] for e in self.search_log]:
                started.append(None)
                continue
            self.budget.searched(step)
            entry = {"n": self.budget.searches, "step": step, "query": query, "urls": []}
            self.search_log.append(entry)
            started.append((entry, self.pool.submit(self.search.run, query)))
        return [self.keep_results(*s) if s else [] for s in started]

    def keep_results(self, entry, job):
        query = entry["query"]
        try:
            found = job.result()
        except SetupError:
            raise
        except RuntimeError as e:
            self.not_checked.append(f"Search failed: {query} ({e})")
            return []
        out = []
        for r in found:
            r["url"] = self.one(r["url"])
            entry["urls"].append(r["url"])
            if r["url"] not in self.results:
                self.results[r["url"]] = dict(r, first=entry["n"])
            shown = self.results[r["url"]].setdefault("previews", [])
            if r["snippet"] and r["snippet"] not in shown and len(shown) < 5:
                shown.append(r["snippet"])          # each search shows a different part of the page
            out.append(self.results[r["url"]])
        return out

    def label(self, looking_for, only=None, about_names=False):
        """Ask the reader which results are worth opening. Reads titles and previews only."""
        todo = [r for r in (only if only is not None else self.results.values())
                if "keep" not in r or only is not None and r["url"] not in self.tried]
        batches = [todo[i:i + 40] for i in range(0, len(todo), 40)]

        def ask(batch):
            rows = "\n".join(f"{n}. {r['title']} | {r['url']} | {r['date']} | {r['snippet'][:400]}"
                             for n, r in enumerate(batch, 1))
            names = (f"\nNames we are looking into: {', '.join(self.targets)}. Also keep a page that seems to be about one of these "
                     "people or companies in the same part of the country, even if it does not mention the project: their own "
                     "company, its staff or contact page, a business profile or an article. Give these priority 3 or 4."
                     ) if about_names and self.targets else ""
            return self.claude.ask(S.READ_MODEL, f"""TASK: LABEL
{self.lead_text()}

We are looking for: {looking_for}{names}
For each search result below, using only its title, link and preview:
- keep: true if it may be about that. False for another place, another project, a similar name elsewhere, or a general page. Watch for a same-name town, a different project on the same road, and older projects on the same site.
- same_project: true only if it shows this site or road and also a detail of this project.
- priority: 5 application, plan set or staff report; 4 minutes or agenda about it; 3 public notice, permit, registry or property record, or the company's own page; 2 news; 1 anything else.
Return one entry for every result number.

{rows}""", LABEL_FORM)

        for batch, got in zip(batches, self.pool.map(ask, batches)):
            for item in got["results"]:
                if 1 <= item["n"] <= len(batch):
                    batch[item["n"] - 1].update(keep=item["keep"], same_project=item["same_project"],
                                                priority=max(1, min(5, item["priority"])))
            for r in batch:
                r.setdefault("keep", False)

    def pick(self, options, what):
        options = options[:30]
        if not options:
            return None
        rows = "\n".join(f"{n}. {r['title']} | {r['url']}" for n, r in enumerate(options, 1))
        n = self.claude.ask(S.READ_MODEL, f"TASK: PICK\nWhich one link is {what}? Prefer the page closest to its search or "
                                          f"list. Return 0 if none is.\n\n{rows}", PICK_FORM)["n"]
        return options[n - 1] if 1 <= n <= len(options) else None

    def research(self, step, queries, focus):
        """Search, label the results, then open the best ones while the step has pages left."""
        found = {}
        for results in self.search_all(step, list(dict.fromkeys(queries))):
            found.update({r["url"]: r for r in results})
        self.label(focus, only=[r for r in found.values() if r["url"] not in self.tried], about_names=step != "status")
        self.open_best(step, lambda r: r.get("keep") and r["url"] in found, focus,
                       follow=lambda url: found.update({url: self.results[url]}))
        self.read_previews(focus)

    def read_previews(self, focus):
        """For pages that would not open, use what the search results showed, as weaker evidence."""
        todo = [r for r in self.results.values() if r.get("keep") and r.get("previews") and r["url"] not in self.previewed
                and not on_site(r["url"], S.NEVER_OPEN) and (r["url"] in self.unread or self.skipped(r["url"])
                                                             or any(x in r["url"] for x in S.REDIRECT_LINKS))]
        todo.sort(key=lambda r: (not self.looks_like_agenda(r["url"]), -r.get("priority", 0)))
        jobs = []
        for r in todo[:S.MAX_PREVIEWS_PER_STEP]:
            self.previewed.add(r["url"])
            text = "Search result preview, not the full page:\n" + "\n".join([r["title"], *r["previews"]])
            jobs.append((r, text, self.pool.submit(self.ask_reader, text, r["url"], r["title"], focus, (), self.targets)))
        for r, text, job in jobs:
            self.keep_reading(job.result, text, r["url"], r["title"], preview=True)

    # ---- opening pages -----------------------------------------------------
    def fetch(self, step, url, search_term=None):
        """Open one page now, with one retry. Returns None if it cannot be read."""
        if not self.budget.can_open(step):
            return None
        page, errors = self.load(url, search_term)
        self.log_page(step, url, page, errors, search_term)
        return page

    def load(self, url, search_term=None):
        """Safe to run in the pool: it changes nothing here. Returns the page, or None, and what went wrong."""
        errors = []
        while len(errors) < 2:
            try:
                return (self.pages.search_box(url, search_term) if search_term else self.pages.open(url)), errors
            except PageError as e:
                errors.append(e)
                if e.final:
                    break
        return None, errors

    def log_page(self, step, url, page, errors, search_term=None):
        name = f"{url} (search box: {search_term})" if search_term else url
        for e in errors:
            self.budget.failed += 1
            self.page_log.append({"step": step, "url": name, "result": f"failed: {e}"})
            if e.refused:
                self.refusals[host(url)] = self.refusals.get(host(url), 0) + 1
                if self.skipped(url):
                    self.not_checked.append(f"Any other pages on {host(url)}: skipped, because the site kept refusing")
        if page is not None:
            self.budget.opened(step)
            self.page_log.append({"step": step, "url": name, "result": "opened"})
        elif errors:
            self.not_checked.append(f"{name} ({errors[-1]})")

    def open_best(self, step, test, focus, most=None, follow=None):
        """Open and read the best results, a few at a time, while the step has pages left.

        Pages load together but are used in the order they were started. `follow` is told about links worth opening.
        """
        waiting, started = deque(), 0
        while True:
            while len(waiting) < S.PARALLEL:
                room = self.budget.room(step, len(waiting))
                if most is not None:
                    room = min(room, most - started)
                # Choose only among pages that would be opened anyway, so a busy site never loses its place to a weaker page.
                url = next((r["url"] for r in self.best(test)[:room] if self.site_free(r["url"], waiting)), None)
                if not url:
                    break
                waiting.append(self.start(url, focus))
                started += 1
            if not waiting:
                return
            for link in self.finish(step, *waiting.popleft()):
                if follow:
                    follow(link)

    def site_free(self, url, waiting):
        busy = sum(host(w[0]) == host(url) for w in waiting)
        return busy < S.PAGES_PER_SITE and busy + self.refusals.get(host(url), 0) < S.REFUSALS_PER_SITE

    def start(self, url, focus):
        """Begin loading and reading a page in the pool, with a copy of everything it needs to know."""
        self.tried.add(url)
        title = self.results.get(url, {}).get("title", "")
        words = [self.card["road_name"], self.card["short_address"], self.lead["project"],
                 *tokens(self.card["road_name"]), *self.targets]
        return url, title, self.pool.submit(self.load_and_read, url, title, focus, words, list(self.targets),
                                            set(self.tried), dict(self.known))

    def load_and_read(self, url, title, focus, words, targets, tried, known):
        """Safe to run in the pool: it changes nothing here."""
        page, errors = self.load(url)
        if page is None:
            return None, errors, "", [], None
        text = relevant_text(page, words)
        hit = [squash(w) for w in words if len(squash(w)) > 4]
        links = [(l, u) for l, u in page["links"] if known.get(page_key(u), u) not in tried and l and (
            re.search(r"packet|staff.?report|application|site.?plan|resolution|minutes|team|leadership|about|contact|"
                      r"people|our.?compan", l, re.I) or any(h in squash(l) for h in hit))][:60]
        try:
            got = self.ask_reader(text, url, title, focus, links, targets)
        except SetupError:
            raise
        except Exception as e:
            got = e
        return page, errors, text, links, got

    def finish(self, step, url, title, job):
        """Wait for a page and keep what it says. Returns new links worth following."""
        page, errors, text, links, got = job.result()
        self.log_page(step, url, page, errors)
        if page is None:
            self.unread.add(url)
            return []

        def answer():
            if isinstance(got, Exception):
                raise got
            return got
        return self.keep_reading(answer, text, url, title, links=links)

    # ---- reading -----------------------------------------------------------
    def read_text(self, text, url, title, doc_type=None, focus="who owns this exact site, and past sales"):
        return self.keep_reading(lambda: self.ask_reader(text, url, title, focus, (), self.targets), text, url, title,
                                 doc_type=doc_type)

    def keep_reading(self, answer, text, url, title, doc_type=None, links=(), preview=False):
        try:
            got = answer()
        except SetupError:
            raise
        except Exception as e:
            self.not_checked.append(f"{url} (opened, but could not be read: {type(e).__name__})")
            return []
        return self.keep_facts(got, text, url, title, doc_type, links, preview)

    def ask_reader(self, text, url, title, focus, links, targets):
        """Safe to run in the pool: it changes nothing here."""
        looking = f"\nNames we are looking into: {', '.join(targets)}" if targets else ""
        menu = "\n".join(f"{n}. {l} | {u}" for n, (l, u) in enumerate(links, 1))
        return self.claude.ask(S.READ_MODEL, f"""TASK: READ
{self.lead_text()}{looking}

We are looking for: {focus}

Read the page at the end and report only what it says about this project, this site or the names above. Ignore other projects on the page.
- same_site: true only if the page shows this address, parcel, or this road, town and position.
- same_project: true only if it also matches the planned use and a size, unit count, applicant or date of this project. The road alone, or an older project on the same site, is not enough.
- matching_quote: the exact words that show the match, or empty.
- doc_type and doc_date (YYYY-MM-DD if possible, or empty).
- people: every person and company connected with the project, the site or the names above. role is their role as stated; use "other" if none is stated. employer and job_title only if stated. quote: the exact words naming them.
- events: decisions, hearings, filings, sales, extensions, permits, construction dates. Exact quote for each.
- contacts: every business email and phone shown for these people and companies. belongs_to: the person or company it is shown for. If a page shows it only as the company's general contact, give the company's name. use: "personal" for a private-style address or number the person published for business. Never include home addresses.
- follow: numbers of up to three links below most likely to give the application, staff report, packet, team page or contact page. Empty if none.

LINKS ON THE PAGE
{menu or 'none'}

PAGE: {title}
{url}
<page>
{text}
</page>""", READ_FORM)

    def keep_facts(self, got, text, url, title, doc_type, links, preview=False):
        """Keep only what the page really says: quotes, names and contacts must appear in its text."""
        flat, page_words = squash(text), set(norm(text).split())
        kind = doc_type or got["doc_type"]
        grade = "A" if kind in OFFICIAL else "B" if kind in ("company_site", "news") else "C"
        if preview or on_site(url, S.AI_SUMMARY_SITES):
            grade = "C"
        site = got["same_site"]
        project = site and got["same_project"]
        if got["matching_quote"] and squash(got["matching_quote"]) not in flat:
            self.removed.append(f"Quote not found on the page: \"{got['matching_quote'][:90]}\" ({url})")
            got["matching_quote"] = ""
            project = False         # the match cannot be shown, so do not count it
        doc = {"url": url, "title": title, "doc_type": kind, "date": got["doc_date"], "grade": grade,
               "same_site": site, "same_project": project, "quote": got["matching_quote"], "preview": preview}
        self.docs.append(doc)
        base = {k: doc[k] for k in ("url", "grade", "same_site", "same_project", "date", "doc_type", "preview")}

        def add(kind_of_fact, **fields):
            self.facts.append({"id": len(self.facts) + 1, "kind": kind_of_fact, **base, **fields})

        def real(quote):
            return len(squash(quote)) > 5 and squash(quote) in flat

        for p in got["people"]:
            if not tokens(p["name"]):
                continue
            if not real(p["quote"]) or not set(tokens(p["name"])) <= page_words:
                self.removed.append(f"{p['name']}: the quote or name is not on the page ({url})")
                continue
            employer = p["employer"] if tokens(p["employer"]) and set(tokens(p["employer"])) <= page_words else ""
            add("company" if p["is_company"] else "person", name=p["name"], role=p["role"], job_title=p["job_title"],
                employer=employer, quote=p["quote"])
        for e in got["events"]:
            if real(e["quote"]):
                add("event", when=e["date"], what=e["what"], quote=e["quote"])
        digits = re.sub(r"\D", "", text)
        for c in got["contacts"]:
            value = c["value"].strip()
            ok = value.lower() in text.lower() if c["kind"] == "email" else (
                len(re.sub(r"\D", "", value)) >= 10 and re.sub(r"\D", "", value)[-10:] in digits)
            if ok and (c["kind"] == "phone" or re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", value)):
                add("contact", belongs_to=c["belongs_to"], kind_of=c["kind"], value=value, use=c["use"], quote=value)
            else:
                self.removed.append(f"Contact {value}: not on the page ({url})")
        new = []
        for n in got["follow"][:3]:
            if 1 <= n <= len(links) and self.one(links[n - 1][1]) not in self.tried:
                label, link = links[n - 1][0], self.one(links[n - 1][1])
                r = self.results.setdefault(link, {"title": label, "url": link, "snippet": "", "date": doc["date"],
                                                   "first": 0})
                r.update(keep=True, priority=5, same_project=project)
                new.append(link)
        return new

    def people(self):
        return [f for f in self.facts if f["kind"] in ("person", "company")]

    def fact_sheet(self):
        rows = []
        order = sorted(self.facts, key=lambda f: (not f["same_project"], not f["same_site"], f["grade"]))[:260]
        for f in order:
            where = "PROJECT" if f["same_project"] else "SITE" if f["same_site"] else "BACKGROUND"
            if f["kind"] in ("person", "company"):
                body = f"{f['name']} | role: {f['role']} | {f['job_title']} | works for: {f['employer']}"
            elif f["kind"] == "event":
                body = f"event {f['when']}: {f['what']}"
            else:
                body = f"{f['kind_of']} for {f['belongs_to']}: {f['value']}"
            seen = " PREVIEW" + (" of an official site" if re.search(r"\.gov|\.us/|civicclerk|granicus|legistar|agendacenter",
                                                                     f["url"], re.I) else "") if f["preview"] else ""
            rows.append(f"[{f['id']}] {where} grade {f['grade']}{seen} {f['doc_type']} {f['date']} | {body} | "
                        f"\"{f['quote'][:260]}\" | {f['url']}")
        return "\n".join(rows) or "none"

    def empty_answer(self):
        none = {"score": "Not found", "reason": "No reliable source was found"}
        return {"developer": "", "basis": "none", "real_company": "", "link": "none", "landowner": "", "applicant": "",
                "contact_person": "", "contact_role": "", "contact_why": "", "contact_authority_clear": False,
                "backup_person": "", "backup_role": "", "status": "unknown", "status_text": "", "next_date": "",
                "ownership_change": "", "builder": "", "builder_level": "none_found",
                "scores": {k: dict(none) for k in ("project", "company", "person", "build")}, "evidence_for": [],
                "evidence_against": [], "rejected": [], "gaps": list(GAPS), "next_searches": [], "contacts": []}

    def pack(self, answer):
        for e in self.search_log:
            e["useful"] = [u for u in e["urls"] if self.results.get(u, {}).get("keep")]
            e["found_project"] = any(d["same_project"] and d["url"] in e["urls"] for d in self.docs)
        b = self.budget
        return {"lead": self.lead, "card": self.card, "answer": answer, "documents": self.docs, "facts": self.facts,
                "searches": self.search_log, "pages": self.page_log,
                "removed": list(dict.fromkeys(self.removed)), "not_checked": list(dict.fromkeys(self.not_checked)),
                "run": {"date": str(self.today), "searches": b.searches, "pages": b.pages, "failed_pages": b.failed,
                        "serper_credits": b.credits, "cost_usd": round(b.cost, 3)}}
