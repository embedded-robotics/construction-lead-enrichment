"""Opens web pages and PDFs, first the simple way and then in a real browser."""
import base64
import io
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

from . import settings as S
from .core import PageError, SetupError, cached, store

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LeadEnrichment/1.0)",
           "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.8"}
MAX_BYTES = 80_000_000
PDF_LOCK = threading.Lock()         # the PDF library can only do one thing at a time
REFUSED = re.compile(r"access denied|verify (that )?you are (a )?human|are you a robot|captcha|"
                     r"attention required|unusual traffic|enable javascript and cookies|just a moment", re.I)


def host(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def page_key(url):
    """The same for http/https, with or without www, and with or without a final slash."""
    p = urlparse(url)
    return f"{host(url)}{p.path.rstrip('/')}" + (f"?{p.query}" if p.query else "")


def on_site(url, sites):
    h = host(url)
    return any(h == s or h.endswith("." + s) for s in sites)


class Pages:
    def __init__(self):
        self._pw = self._browser = self._context = self._kept = None
        self._robots = {}
        self._chrome = ThreadPoolExecutor(1)    # the browser must always be used from the same thread

    # ---- public ------------------------------------------------------------
    def open(self, url):
        """{'parts': [text, ...], 'links': [[label, url], ...], 'pdf': bool}"""
        page = cached("page", url)
        if page:
            return page
        if on_site(url, S.NEVER_OPEN):
            raise PageError("people-search and data-broker sites are never opened", final=True)
        if S.FOLLOW_ROBOTS_TXT and not self._robots_allow(url):
            raise PageError("the site asks automated tools to stay out", final=True)
        try:
            page = self._parse(*self._simple(url))
        except PageError as e:
            if e.final or not S.USE_BROWSER:
                raise
            body = self._chrome.submit(self._in_browser, url).result()
            try:
                page = self._parse(*body)
            except PageError as e2:         # it opened, so opening it again changes nothing
                raise PageError(str(e2), final=True, refused=e2.refused) from None
        store("page", url, page)
        return page

    def search_box(self, url, term):
        """Type a term into a site's own search box and return the results page."""
        key = f"box|{url}|{term}"
        page = cached("page", key)
        if page:
            return page
        if not S.USE_BROWSER:
            raise PageError("the site's search box needs the browser", final=True)
        page = self._chrome.submit(self._use_search_box, url, term).result()
        store("page", key, page)
        return page

    def _use_search_box(self, url, term):
        tab = self._tab()
        try:
            self._goto(tab, url)
            box = None
            for css in ("input[type=search]", "input[name*=search i]", "input[id*=search i]",
                        "input[placeholder*=search i]", "input[aria-label*=search i]"):
                for one in tab.locator(css).all()[:6]:
                    if one.is_visible() and one.is_enabled():
                        box = one
                        break
                if box:
                    break
            if not box:
                raise PageError("no search box found", final=True)
            box.fill(term)
            box.press("Enter")
            self._settle(tab)
            return self._html(tab.content().encode(), tab.url)
        except PageError:
            raise
        except Exception as e:
            raise PageError(f"the search box did not work ({type(e).__name__})") from None
        finally:
            self._done(tab)

    def close(self):
        self._chrome.submit(self._quit).result()
        self._chrome.shutdown()

    def _quit(self):
        for thing in (self._browser, self._pw):
            try:
                if thing:
                    thing.close() if thing is self._browser else thing.stop()
            except Exception:
                pass
        self._pw = self._browser = self._context = self._kept = None

    # ---- the simple way ----------------------------------------------------
    def _simple(self, url):
        try:
            with requests.get(url, headers=HEADERS, timeout=(10, 45), stream=True) as r:
                if r.status_code in (404, 410):
                    raise PageError(f"the page does not exist ({r.status_code})", final=True)
                if not r.ok:
                    raise PageError(f"the site answered with error {r.status_code}")
                body = b""
                for chunk in r.iter_content(262_144):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise PageError("the file is too large", final=True)
                return body, r.headers.get("Content-Type", "").lower(), r.url
        except requests.RequestException as e:
            raise PageError(f"could not connect ({type(e).__name__})") from None

    # ---- the browser -------------------------------------------------------
    @staticmethod
    def _mode():
        """How the browser is shown: LEAD_BROWSER if it is set, otherwise the choice in settings.py."""
        if os.getenv("LEAD_HEADLESS") == "1":
            return "hidden"
        mode = (os.getenv("LEAD_BROWSER") or S.BROWSER).strip().lower()
        if mode not in ("visible", "minimized", "hidden"):
            raise SetupError(f"The browser setting must be visible, minimized or hidden, not '{mode}'.")
        return mode

    def _tab(self):
        mode = self._mode()
        if self._browser and not self._browser.is_connected():      # someone quit it: start again
            self._quit()
        if not self._context:
            try:
                from playwright.sync_api import sync_playwright
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch(headless=mode == "hidden")
                self._context = self._browser.new_context()
            except Exception as e:
                self._quit()
                raise SetupError("The browser could not start. Run: playwright install chromium\n"
                                 f"({str(e).splitlines()[0][:160]})") from None
        if mode != "minimized":
            return self._context.new_page()
        # One tab for every page. A new tab each time would open a new window in front of your work.
        if not self._kept or self._kept.is_closed():
            self._kept = self._context.new_page()
            self._kept.on("popup", lambda extra: extra.close())
        self._minimize(self._kept)
        return self._kept

    def _done(self, tab):
        """Close the tab, or empty it if it is the one we keep."""
        if tab is not self._kept:
            tab.close()
            return
        try:
            try:
                tab.goto("about:blank", timeout=10_000)
            except Exception:   # an error page was still loading over it
                tab.wait_for_timeout(500)
                tab.goto("about:blank", timeout=10_000)
            self._minimize(tab)
        except Exception:       # stuck or crashed: the next page gets a new tab
            self._kept = None
            try:
                tab.close()
            except Exception:
                pass

    def _minimize(self, tab):
        try:
            cdp = self._context.new_cdp_session(tab)
            window = cdp.send("Browser.getWindowForTarget")
            if window["bounds"].get("windowState") != "minimized":
                cdp.send("Browser.setWindowBounds",
                         {"windowId": window["windowId"], "bounds": {"windowState": "minimized"}})
            cdp.detach()
        except Exception:       # only a convenience: the page can still be read
            pass

    @staticmethod
    def _settle(tab):
        try:
            tab.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            pass

    def _goto(self, tab, url):
        resp = tab.goto(url, wait_until="domcontentloaded", timeout=45_000)
        self._settle(tab)
        return resp

    def _in_browser(self, url):
        tab = self._tab()
        try:
            is_file = False
            try:
                resp = self._goto(tab, url)
                kind = (resp.headers.get("content-type", "") if resp else "").lower()
                is_file = "pdf" in kind or "octet-stream" in kind
            except Exception as e:
                if "ownload" not in str(e) and "ERR_ABORTED" not in str(e):
                    raise PageError(f"the browser could not open it ({type(e).__name__})") from None
                is_file = True
            if is_file:
                return self._file_in_browser(tab, url)
            if resp and resp.status in (404, 410):
                raise PageError(f"the page does not exist ({resp.status})", final=True)
            text = tab.inner_text("body")
            if len(text) < 1500 and REFUSED.search(text):
                raise PageError("the site refused access", refused=True)
            if resp and resp.status in (401, 402, 403, 429):
                raise PageError(f"the site refused access ({resp.status})", refused=True)
            if resp and resp.status >= 400:
                raise PageError(f"the site answered with error {resp.status}")
            return tab.content().encode(), "text/html", tab.url
        except (PageError, SetupError):
            raise
        except Exception as e:
            raise PageError(f"the browser could not read it ({str(e).splitlines()[0][:90]})") from None
        finally:
            self._done(tab)

    @staticmethod
    def _file_in_browser(tab, url):
        """Download a PDF from inside the browser, as a click on the link would."""
        p = urlparse(url)
        try:
            tab.goto(f"{p.scheme}://{p.netloc}/", wait_until="domcontentloaded", timeout=45_000)
            if tab.url.startswith("https:"):        # an https page may not load an http file
                url = url.replace("http://", "https://", 1)
            data = Pages._fetch_from(tab, url)
        except Exception:
            data = "blocked by the page"
        if not data.startswith("data:"):            # the file may live on another site: ask for it directly
            r = tab.context.request.get(url, timeout=60_000)
            if not r.ok:
                raise PageError(f"the file could not be downloaded ({r.status})", refused=r.status in (401, 403, 429))
            return r.body(), r.headers.get("content-type", "").lower(), url
        return base64.b64decode(data[5:]), "application/pdf", url

    @staticmethod
    def _fetch_from(tab, url):
        return tab.evaluate(
            """async (u) => { const r = await fetch(u); if (!r.ok) return 'status ' + r.status;
               const b = new Uint8Array(await r.arrayBuffer()); let s = '';
               for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768));
               return 'data:' + btoa(s); }""", url)

    # ---- reading -----------------------------------------------------------
    def _parse(self, body, kind, url):
        if body[:1024].lstrip().startswith(b"%PDF-"):
            page = self._pdf(body)
        elif "html" in kind or "text" in kind or not kind:
            page = self._html(body, url)
        else:
            raise PageError(f"this file type is not supported ({kind.split(';')[0]})", final=True)
        size = sum(map(len, page["parts"]))
        if size < 80 and page["pdf"]:
            raise PageError("the PDF is a scan and could not be read. Is Tesseract installed?", final=True)
        if size < 80:
            raise PageError("no readable text on the page")
        if size < 1500 and REFUSED.search(" ".join(page["parts"])):
            raise PageError("the site refused access")
        return page

    @staticmethod
    def _html(body, base):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(body, "lxml")
        links, contact = [], []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            label = " ".join(dict.fromkeys(filter(None, (
                a.get_text(" ", strip=True), a.get("aria-label", ""), a.get("title", "")))))[:200]
            if href.lower().startswith(("mailto:", "tel:")):
                contact.append(f"{label}: {href.split(':', 1)[1].split('?')[0]}")
            else:
                full = urljoin(base, href).split("#")[0]
                if full.startswith("http"):
                    links.append([label, full])
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        text = re.sub(r"[ \t\xa0]+", " ", soup.get_text("\n"))
        text = re.sub(r"\s*\n\s*", "\n", text).strip()
        if contact:
            text += "\nContact links on this page:\n" + "\n".join(dict.fromkeys(contact))
        return {"parts": [text[i:i + 3000] for i in range(0, len(text), 3000)] or [""],
                "links": links[:600], "pdf": False}

    @staticmethod
    def _pdf(body):
        import pymupdf
        parts, links, scans = [], [], {}
        with PDF_LOCK:
            try:
                doc = pymupdf.open(stream=body, filetype="pdf")
            except Exception:
                raise PageError("the PDF is damaged", final=True) from None
            if doc.needs_pass:
                raise PageError("the PDF is password protected", final=True)
            for page in doc:
                text = page.get_text().strip()
                if len(text) < 40 and len(scans) < S.MAX_OCR_PAGES:
                    scans[len(parts)] = page.get_pixmap(dpi=200).tobytes("png")
                parts.append(text)
                for link in page.get_links():
                    if str(link.get("uri", "")).startswith("http"):
                        label = " ".join(page.get_textbox(link["from"]).split())[:200]
                        links.append([label, link["uri"]])
        for n, picture in scans.items():
            parts[n] = Pages._ocr(picture) or parts[n]
        return {"parts": parts, "links": links[:600], "pdf": True}

    @staticmethod
    def _ocr(png):
        try:
            import pytesseract
            from PIL import Image
            return pytesseract.image_to_string(Image.open(io.BytesIO(png))).strip()
        except Exception:       # OCR is optional: without Tesseract, scans stay unread
            return ""

    def _robots_allow(self, url):
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self._robots:
            rp = RobotFileParser()
            try:
                r = requests.get(root + "/robots.txt", headers=HEADERS, timeout=10)
                rp.parse(r.text.splitlines() if r.ok else [])
            except requests.RequestException:
                rp.parse([])
            self._robots[root] = rp
        return self._robots[root].can_fetch("LeadEnrichment", url)


def relevant_text(page, words):
    """The whole page, or for a very long one only the parts that mention the given words."""
    parts = page["parts"]
    mark = (lambda i: f"\n[page {i + 1}]\n") if page["pdf"] else (lambda i: "")
    if sum(map(len, parts)) <= S.MAX_PAGE_CHARS:
        return "".join(mark(i) + p for i, p in enumerate(parts))
    words = {w.lower() for w in words if len(w) > 2}
    score = [sum(p.lower().count(w) for w in words) for p in parts]
    wanted, size = set(), 0
    for hit in [0] + sorted((i for i, n in enumerate(score) if n), key=lambda i: -score[i]):
        for i in (hit, hit + 1, hit - 1):
            if 0 <= i < len(parts) and i not in wanted and size + len(parts[i]) <= S.MAX_PAGE_CHARS:
                wanted.add(i)
                size += len(parts[i])
    return "".join(mark(i) + parts[i] for i in sorted(wanted))
