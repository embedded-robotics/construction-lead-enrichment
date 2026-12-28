"""Run the lead enrichment.

    python run.py input/leads.xlsx              every lead, one after another
    python run.py input/leads.xlsx --lead 4     one lead only
"""
import argparse
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from enrichment import report
from enrichment.core import ROOT, Budget, SetupError
from enrichment.leads import read_leads


def enrich(lead, owner_note="", say=print):
    """Process one lead and return its full result. A UI can call this directly."""
    from enrichment.claude import Claude
    from enrichment.pages import Pages
    from enrichment.search import Search
    from enrichment.steps import Enricher
    keys = {}
    for name in ("SERPER_API_KEY", "ANTHROPIC_API_KEY"):
        keys[name] = os.getenv(name, "").strip()
        if not keys[name]:
            raise SetupError(f"{name} is missing. Add it to the .env file in this folder.")
    budget, pages = Budget(), Pages()
    try:
        return Enricher(lead, Search(keys["SERPER_API_KEY"], budget), pages, Claude(keys["ANTHROPIC_API_KEY"], budget),
                        budget, owner_note, say).run()
    finally:
        pages.close()


def main():
    p = argparse.ArgumentParser(description="Find the person in charge of each construction lead.")
    p.add_argument("excel", help="the Excel file with the leads")
    p.add_argument("--lead", help="run only this lead number")
    p.add_argument("--output", default=str(ROOT / "output"), help="folder for the reports")
    p.add_argument("--owner-note", default="", help="with --lead: owner details you looked up in the county record")
    args = p.parse_args()
    load_dotenv(ROOT / ".env")
    folder = Path(args.output)
    failed = 0
    try:
        leads = read_leads(args.excel)
        if args.lead:
            leads = [x for x in leads if x["number"] == args.lead]
            if not leads:
                raise SetupError(f"There is no lead number {args.lead} in the file.")
        elif args.owner_note:
            raise SetupError("Use --owner-note together with --lead.")
        for i, lead in enumerate(leads, 1):
            print(f"\n=== Lead {lead['number']} ({i} of {len(leads)}): {lead['project']}, {lead['city']} {lead['state']} ===",
                  flush=True)
            start = time.time()
            try:
                result = enrich(lead, args.owner_note, lambda s: print("  " + s, flush=True))
            except SetupError:
                raise
            except Exception as e:      # one bad lead must not stop the others
                failed += 1
                print(f"  This lead failed: {type(e).__name__}: {e}")
                continue
            path = report.save(result, folder)
            run = result["run"]
            print(f"\n  RESULT: {report.headline(result)}")
            print(f"  {run['searches']} searches, {run['pages']} pages, {run['failed_pages']} failed attempts, "
                  f"about ${run['cost_usd']:.2f}, {(time.time() - start) / 60:.1f} minutes")
            print(f"  Report: {path}")
            report.summary(folder)
    except SetupError as e:
        print(f"\nStopped: {e}")
        return 2
    except KeyboardInterrupt:
        print("\nStopped by you. Finished leads are saved, and the next run reuses what was already read.")
        return 130
    if (folder / "summary.md").exists():
        print(f"\nAll results: {folder / 'summary.md'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
