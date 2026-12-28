"""Tests the web app's backend with stand-in services. Needs no keys and costs nothing.

    python tests/test_server.py
"""
import io
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_offline as offline  # noqa: E402  (starts the stand-in services)

os.environ["LEAD_OUTPUT_DIR"] = str(offline.TMP / "web-output")
import openpyxl  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def excel(rows, heads=("Lead", "Project", "Street address", "City", "State", "ZIP", "What is planned")):
    book = openpyxl.Workbook()
    for row in (heads, *rows):
        book.active.append(list(row))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


TWO = excel([(1, "Exampleton Self-Storage", "100 Sample Rd", "Exampleton", "OH", "00000", "300 units"),
             (2, "Second", "5 Other St", "Exampleton", "OH", "00000", "Storage")])


class Web(unittest.TestCase):
    def setUp(self):
        offline.MODE.update(found=True, bad_key=False)
        for f in offline.CACHE.rglob("*.json"):
            f.unlink()
        self.web = TestClient(server.app)

    def upload(self, data=TWO, name="My leads.xlsx"):
        return self.web.post("/api/runs", files={"file": (name, data, XLSX)})

    def wait(self, run_id, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            run = self.web.get(f"/api/runs/{run_id}").json()
            if run["state"] != "running":
                return run
            self.assertLessEqual(sum(x["state"] == "running" for x in run["leads"]), 1, "only one lead at a time")
            time.sleep(0.1)
        self.fail("the run did not finish")

    def test_upload_run_and_read(self):
        run = self.upload().json()
        self.assertEqual((run["file"], run["state"], len(run["leads"])), ("My leads.xlsx", "ready", 2))
        url = f"/api/runs/{run['id']}"
        self.assertEqual(self.web.get(url + "/leads/0").status_code, 404)
        self.assertEqual(self.web.post(url + "/start").status_code, 200)
        self.assertEqual(self.web.post(url + "/start").status_code, 409)        # already running
        done = self.wait(run["id"])
        self.assertEqual([x["state"] for x in done["leads"]], ["done", "done"])
        self.assertLessEqual(done["leads"][0]["finished"], done["leads"][1]["started"])
        r = self.web.get(url + "/leads/0").json()
        self.assertEqual(r["answer"]["contact_person"], "Dana Example")
        self.assertEqual(r["contacts"][0]["value"], "dana@demodev.example")
        self.assertTrue(r["evidence_for"][0]["quote"])
        self.assertIn("# Lead 1", self.web.get(url + "/leads/0/report").text)
        self.assertEqual(self.web.get(url + "/leads/9").status_code, 404)
        self.assertEqual(self.web.post(url + "/start").status_code, 409)        # nothing left to do
        server.runs.clear()                                                     # as after a restart
        server.load_all()
        self.assertEqual(self.web.get(url).json()["state"], "done")

    def test_stop_and_continue(self):
        run_id = self.upload().json()["id"]
        self.web.post(f"/api/runs/{run_id}/start")
        self.assertEqual(self.web.post(f"/api/runs/{run_id}/stop").status_code, 200)
        run = self.wait(run_id)
        self.assertEqual(run["state"], "stopped")
        self.assertNotIn("running", [x["state"] for x in run["leads"]])
        self.web.post(f"/api/runs/{run_id}/start")
        self.assertEqual(self.wait(run_id)["state"], "done")

    def test_clear_errors(self):
        self.assertIn(".xlsx", self.upload(b"x", "notes.txt").json()["detail"])
        self.assertIn("Could not open", self.upload(b"not excel").json()["detail"])
        self.assertIn("heading row", self.upload(excel([(1, 2)], ("A", "B"))).json()["detail"])
        self.assertEqual(self.web.get("/api/runs/nope").status_code, 404)
        self.assertEqual(self.web.get("/api/runs/..%2F..%2F.env").status_code, 404)
        offline.MODE["bad_key"] = True
        run_id = self.upload().json()["id"]
        self.web.post(f"/api/runs/{run_id}/start")
        run = self.wait(run_id)
        self.assertEqual(run["state"], "stopped")
        self.assertIn("SERPER_API_KEY", run["error"])

    def test_one_failed_lead_does_not_stop_the_rest(self):
        real, calls = server.enrich, []

        def sometimes(lead, say):
            calls.append(lead["number"])
            if lead["number"] == "1" and calls.count("1") == 1:
                raise RuntimeError("test failure")
            return real(lead, say=say)
        server.enrich = sometimes
        try:
            run_id = self.upload().json()["id"]
            self.web.post(f"/api/runs/{run_id}/start")
            self.assertEqual([x["state"] for x in self.wait(run_id)["leads"]], ["failed", "done"])
            self.web.post(f"/api/runs/{run_id}/start")          # tries only the failed one again
            self.assertEqual([x["state"] for x in self.wait(run_id)["leads"]], ["done", "done"])
            self.assertEqual(calls, ["1", "2", "1"])
        finally:
            server.enrich = real

    def test_other_websites_are_refused_and_keys_stay_hidden(self):
        self.assertEqual(self.web.get("/api/runs", headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.web.get("/api/runs", headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(self.web.get("/api/status").json(), {"missing_keys": [], "active_run": None})
        self.assertNotIn("ANTHROPIC_API_KEY=", self.web.get("/.env").text)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "Web"], verbosity=1)
