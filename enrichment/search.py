"""Google search through Serper. To use another service, replace this file only."""
import os
import time

import requests

from . import settings as S
from .core import SetupError, cached, store


class Search:
    def __init__(self, key, budget):
        self.key, self.budget = key, budget
        self.url = os.getenv("SERPER_URL", "https://google.serper.dev/search")

    def run(self, query):
        found = []
        for page in range(1, max(1, -(-S.RESULTS_PER_SEARCH // 10)) + 1):
            data = cached("search", f"{query}|{page}")
            if data is None:
                data = self._call(query, page)
                store("search", f"{query}|{page}", data)
                self.budget.credits += 1
                self.budget.cost += S.SERPER_PRICE_PER_CREDIT
            organic = data.get("organic") or []
            found += organic
            if len(organic) < 8:       # nothing more to fetch
                break
        return [{"title": r.get("title", ""), "url": r["link"], "date": r.get("date", ""),
                 "snippet": r.get("snippet", "")}
                for r in found if str(r.get("link", "")).startswith("http")][:S.RESULTS_PER_SEARCH]

    def _call(self, query, page):
        for attempt in range(3):
            try:
                resp = requests.post(self.url, timeout=30, headers={"X-API-KEY": self.key},
                                     json={"q": query, "gl": "us", "hl": "en", "page": page})
            except requests.RequestException:
                time.sleep(2 * attempt + 1)
                continue
            if resp.status_code in (401, 403):
                raise SetupError("Serper rejected the key. Check SERPER_API_KEY in your .env file.")
            if resp.status_code == 400:
                if "credit" in resp.text.lower():
                    raise SetupError("Your Serper account has no credits left.")
                return {"organic": []}
            if resp.ok:
                return resp.json()
            time.sleep(2 * attempt + 1)
        raise RuntimeError("Serper did not answer after three tries")
