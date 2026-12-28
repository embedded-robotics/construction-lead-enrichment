# Lead enrichment

Give it an Excel file of construction leads. For each one it finds who is really developing the project, the person in charge, how to reach them, and the proof. If it can't find them, it says so.

## Set up (once)

```bash
conda activate lead-enrichment
pip install -r requirements.txt
playwright install chromium
conda install -c conda-forge tesseract -y    # optional: reads scanned PDFs
cp .env.example .env                         # skip this if you already have a .env file
```

Put your Serper and Claude API keys in `.env`.

## Run the web app

```bash
python server.py
```

Open http://127.0.0.1:8000, choose the Excel file and press Start. Leads run one after another, and you can stop and continue at any time. Finished results stay on the page after a restart. Results made with `run.py` appear as "Earlier results".

The app only answers on this computer. It has no login, so don't put it on a public server as it is.

## Send the results to someone

```bash
python export_html.py
```

This saves `lead-results.html`: the same result pages in one file. It opens with a double-click and needs no server, keys or internet. For a file run in the web app, add `--run` and the id at the end of its address.

## Run from Terminal instead

```bash
python run.py leads.xlsx --lead 1     # one lead
python run.py leads.xlsx              # every lead, one after another
```

The first sheet needs these headings: Lead, Project, Street address, City, State, ZIP, What is planned.

A browser window opens for pages that don't load the simple way. Leave it alone; it closes by itself.

To keep it out of the way, add one of these to the start of either command:

```bash
LEAD_BROWSER=minimized python server.py     # the same browser, minimized to the Dock
LEAD_BROWSER=hidden python server.py        # no window at all; some sites then refuse to load
```

To make it permanent, change `BROWSER` in `enrichment/settings.py`.

## Results

- `output/summary.md`: one line per lead
- `output/lead-1-.../report.md`: the answer, how sure it is, evidence for and against, and every search and page
- `output/lead-1-.../data.json`: everything, used by the web app
- `output/runs/`: the same for files run in the web app

If a report lists "Owner to look up by hand", look it up and run that lead again. Earlier searches and pages are reused:

```bash
python run.py leads.xlsx --lead 1 --owner-note "Owner: ... Sales: ... Mailing name: ..."
```

## How it works

`METHOD.md` describes the 11 steps. The code follows them:

| File | Job |
|---|---|
| `server.py` | The FastAPI backend: upload, start, stop, progress and results |
| `frontend/` | The React pages. `dist` holds the built version that the backend serves |
| `export_html.py` | Saves finished results as one HTML file |
| `run.py` | Runs the leads from Terminal, and holds `enrich(lead)`, which the web app also uses |
| `enrichment/steps.py` | The 11 steps, and the checks on every answer |
| `enrichment/search.py` | Google search through Serper |
| `enrichment/pages.py` | Opens pages and PDFs, in a real browser when needed |
| `enrichment/claude.py` | Calls to Claude |
| `enrichment/report.py` | The reports, scores and next step |
| `enrichment/settings.py` | Every limit, in one place |

The code, not the model, enforces these rules: a quote, name, email or phone number is dropped unless it appears on the page it came from, and scores are capped when official proof is missing.

## Known limits

- It can't search most county property portals by itself, so it tells you what to look up.
- It doesn't get around sites that refuse access. They are listed under "Not checked".
- It doesn't guess email addresses or use people-search sites.

## Test without keys

```bash
python tests/test_offline.py
python tests/test_server.py
```

## Change the pages

You only need Node.js for this, not to run the app.

```bash
cd frontend
npm install
npm run dev      # live preview, with python server.py running as well
npm run build    # updates frontend/dist
```
