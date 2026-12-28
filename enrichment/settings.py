"""Every limit in one place. Loosen or tighten here; no other file needs to change."""

# ---- Totals per lead -------------------------------------------------------
MAX_SEARCHES = 42          # 40, plus 2 kept for looking up the main person by name
MAX_PAGES = 43             # pages that really opened: 40, plus 3 for the main person
MAX_FAILED_PAGES = 40      # failed attempts, counted separately
RESULTS_PER_SEARCH = 20    # Serper charges 1 credit for every 10 results
BASE_SEARCHES = 10         # how many of the ten standard searches to run

# ---- Most (searches, pages) per step ---------------------------------------
STEP_LIMITS = {
    "search": (11, 0),     # the ten searches, plus one for a parcel number
    "agenda": (3, 4),      # find the agenda site, then search it twice
    "owner": (2, 2),
    "confirm": (0, 10),
    "behind": (8, 8),
    "status": (5, 6),
    "person": (3, 3),
    "contact": (8, 8),
    "gaps": (6, 6),
    "by_name": (4, 6),     # two rounds, in case the chosen person changes
}
# Kept back so that early steps cannot use up what later steps need.
RESERVE = {"status": (3, 3), "person": (2, 2), "contact": (5, 5), "by_name": (2, 3)}
GAP_ROUNDS = 2             # extra rounds to fill gaps at the end

# ---- Working in parallel (still one lead at a time) -------------------------
PARALLEL = 4               # searches, pages and Claude readings at the same time; 1 = one after another
PAGES_PER_SITE = 2         # pages open on one website at the same time

# ---- Models ----------------------------------------------------------------
READ_MODEL = "claude-haiku-5-5"      # labels search results and reads pages
DECIDE_MODEL = "claude-sonnet-5-6"   # weighs the evidence and decides
MAX_OUTPUT_TOKENS = 16_000
MAX_PAGE_CHARS = 120_000             # longest text sent to the reader per page

# US dollars per million tokens (input, output), only for the cost estimate.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-5-5:long": (0.50, 2.50),    # prompts over 100,000 tokens
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}
SERPER_PRICE_PER_CREDIT = 0.001

# ---- Pages -----------------------------------------------------------------
USE_BROWSER = True          # open a page in a real browser if it does not load normally
BROWSER = "minimized"       # "minimized" (kept out of the way), "visible" (opens in front)
                            # or "hidden" (no window at all; some sites then refuse to load)
FOLLOW_ROBOTS_TXT = False   # True skips pages whose site asks automated tools to stay out
MAX_OCR_PAGES = 40          # scanned pages to read per PDF
CACHE_DAYS = 7              # a repeat run reuses searches and pages for this long

# People-search and data-broker sites are never opened.
NEVER_OPEN = (
    "spokeo.com", "whitepages.com", "peoplefinders.com", "beenverified.com", "intelius.com",
    "truepeoplesearch.com", "fastpeoplesearch.com", "radaris.com", "mylife.com", "nuwber.com",
    "ussearch.com", "zoominfo.com", "rocketreach.co", "contactout.com", "signalhire.com",
    "lusha.com", "apollo.io", "clustrmaps.com", "ownerly.com", "thatsthem.com", "peekyou.com",
    "instantcheckmate.com", "publicrecords.com", "addresses.com", "searchpeoplefree.com",
)
REFUSALS_PER_SITE = 2       # skip a site for the rest of the lead after it refuses this often
# Opened only when nothing better is left.
LAST_RESORT_SITES = ("facebook.com", "instagram.com", "x.com", "twitter.com", "tiktok.com", "youtube.com",
                     "pinterest.com", "nextdoor.com")
# Redirect links that never open for a tool. Their search previews are still used.
REDIRECT_LINKS = ("google.com/goto", "google.com/url", "l.facebook.com/")
MAX_PREVIEWS_PER_STEP = 12  # previews read per step, for pages that would not open
AI_SUMMARY_SITES = ("citizenportal.ai",)    # good for clues, weak as proof
PERSONAL_EMAIL_DOMAINS = (
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com", "msn.com",
    "comcast.net", "live.com", "att.net", "verizon.net", "me.com", "ymail.com", "sbcglobal.net",
)
