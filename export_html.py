"""Puts finished results into one HTML file that opens by itself: no server, keys or internet needed.

    python export_html.py                     # the results made with run.py
    python export_html.py --run <run id>      # a file run in the web app; the id is at the end of its address
"""
import argparse
import base64
import json
import re
import sys
from pathlib import Path

import server
from enrichment import report

KINDS = {".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png"}


def used(page, assets, kind):
    """The files index.html refers to. Older builds may still be in the folder."""
    return "\n".join((assets / name).read_text("utf-8") for name in re.findall(rf'/assets/([\w.-]+\.{kind})"', page))


def inline_css(page, assets):
    css = used(page, assets, "css")

    def embed(m):
        f = assets / Path(m.group(1)).name
        return f"url(data:{KINDS[f.suffix]};base64,{base64.b64encode(f.read_bytes()).decode()})"
    return re.sub(r"url\([\"']?(/assets/[^)\"']+)[\"']?\)", embed, css)


def build(run_id, title):
    run = server.runs.get(run_id)
    done = [i for i, x in enumerate(run["leads"]) if x["state"] == "done"] if run else []
    if not done:
        raise SystemExit(f"There are no finished results for '{run_id}'. Known runs: {', '.join(server.runs) or 'none'}")
    items = [run["leads"][i] for i in done]
    saved = {
        "run": {"id": "saved", "file": title, "state": "done", "error": "",
                "leads": [{**x, "result": ""} for x in items]},
        "leads": [server.read_lead(run_id, i) for i in done],
        "reports": [{"name": report.folder_name(x["lead"]) + ".md", "text": report.report(server.get_result(run_id, i))}
                    for i, x in zip(done, items)],
    }
    page = (server.PAGES / "index.html").read_text("utf-8")
    assets = server.PAGES / "assets"
    js = used(page, assets, "js").replace("</script", "<\\/script")
    css = inline_css(page, assets)
    data = json.dumps(saved, ensure_ascii=False).replace("<", "\\u003c")
    page = re.sub(r"\s*<script[^>]*src=[^>]*></script>|\s*<link rel=\"stylesheet\"[^>]*>", "", page)
    page = page.replace("</head>", f"<style>{css}</style>\n  </head>")
    return page.replace("</body>", "<noscript>Open this file in a web browser, such as Chrome or Safari, to see the results.</noscript>\n"
                        f"<script>window.__SAVED__={data}</script>\n<script type=\"module\">{js}</script>\n  </body>"), len(done)


def main():
    p = argparse.ArgumentParser(description="Save finished results as one HTML file.")
    p.add_argument("--run", default=server.COMMAND_LINE, help="which run to save")
    p.add_argument("--title", default="Lead results", help="heading shown at the top left")
    p.add_argument("--output", default="lead-results.html", help="the file to write")
    args = p.parse_args()
    page, count = build(args.run, args.title)
    Path(args.output).write_text(page, "utf-8")
    print(f"Saved {count} leads to {args.output} ({len(page.encode()) / 1e6:.1f} MB). Double-click it to open it.")


if __name__ == "__main__":
    sys.exit(main())
