# Lead enrichment

Give it an Excel file of construction leads. For each one it finds who is really developing the project, the person in charge, how to reach them, and the proof. If it can't find them, it says so.

## Set up from scratch (once)

Run these in Terminal on a Mac or Linux. On Windows, use Anaconda Prompt and type `copy` instead of `cp`.

**1. Install the tools**

- [Git](https://git-scm.com/downloads)
- [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/install), which provides Python. Close and reopen Terminal after installing it.

You don't need Node.js to run the app, because the built pages are already in `frontend/dist`. To change the pages, see [Change the pages](#change-the-pages).

**2. Get the code**

```bash
git clone https://github.com/embedded-robotics/construction-lead-enrichment.git
cd construction-lead-enrichment
```

If the repository is private, sign in with a GitHub account that has been given access.

**3. Create the Python environment**

```bash
conda create -n lead-enrichment -c conda-forge python=3.12 tesseract -y
conda activate lead-enrichment
pip install -r requirements.txt
playwright install chromium
```

Tesseract reads scanned PDFs, and Playwright's Chromium opens pages that don't load the simple way.

**4. Add your keys**

```bash
cp .env.example .env
```

Open `.env` in a text editor and paste each key after its `=` sign:

- `SERPER_API_KEY`: from [serper.dev](https://serper.dev), for Google searches
- `ANTHROPIC_API_KEY`: from the [Claude Console](https://platform.claude.com), for reading and deciding. The account needs API credit; a Claude subscription doesn't cover it.

Never commit or share `.env`. Git already ignores it.

**5. Check that it works**

```bash
python tests/test_offline.py
python tests/test_server.py
```

Both should end with `OK`. They use an invented lead, need no keys and cost nothing.

## Run the web app

```bash
conda activate lead-enrichment      # in every new Terminal window
python server.py
```

Open http://127.0.0.1:8000, choose an Excel file, such as `input/leads.xlsx`, and press Start. Leads run one after another, and you can stop and continue at any time. A new lead takes about 10 to 20 minutes and costs up to about $0.70. Press Ctrl+C in Terminal to close the app.
 Finished results stay on the page after a restart. Results made with `run.py` appear as "Earlier results".

The app only answers on this computer. It has no login, so don't put it on a public server as it is.

## Send the results to someone

```bash
python export_html.py --output output/lead-results.html
```

This saves `output/lead-results.html`: the same result pages in one file. It opens with a double-click and needs no server, keys or internet. For a file run in the web app, add `--run` and the id at the end of its address.

## Run from Terminal instead

```bash
python run.py input/leads.xlsx --lead 1     # one lead
python run.py input/leads.xlsx              # every lead, one after another
```

The first sheet needs these headings: Lead, Project, Street address, City, State, ZIP, What is planned.

Each lead opens and reads up to four pages at once. To change that, set `PARALLEL` in `enrichment/settings.py`; 1 means one after another.

Chrome opens minimized for pages that don't load the simple way. It may flash up for a moment. Leave it alone; it closes by itself. To show or hide it, add one of these to the start of either command:

```bash
LEAD_BROWSER=visible python server.py     # opens in front, so you can watch
LEAD_BROWSER=hidden python server.py      # no window at all; some sites then refuse to load
```

On Windows, run `set LEAD_BROWSER=visible` first, then the command.

To make it permanent, change `BROWSER` in `enrichment/settings.py`.

## Results

- `output/summary.md`: one line per lead
- `output/lead-1-.../report.md`: the answer, how sure it is, evidence for and against, and every search and page
- `output/lead-1-.../data.json`: everything, used by the web app
- `output/runs/`: the same for files run in the web app

If a report lists "Owner to look up by hand", look it up and run that lead again. Earlier searches and pages are reused:

```bash
python run.py input/leads.xlsx --lead 1 --owner-note "Owner: ... Sales: ... Mailing name: ..."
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

## Change the pages

You only need this to change how the app looks. It needs Node.js 22.12 or newer.

**1. Install Node.js** in the same environment:

```bash
conda activate lead-enrichment
conda install -c conda-forge "nodejs>=22.12" -y
node --version
```

Or install the LTS version from [nodejs.org](https://nodejs.org).

**2. Get the packages** (once):

```bash
cd frontend
npm install
```

**3. See your changes live.** Keep `python server.py` running in another Terminal window, then run this and open the address it shows:

```bash
npm run dev
```

**4. Build the pages** when you're happy with them. This updates `frontend/dist`, which `python server.py` serves. Reload the page to see the new version.

```bash
npm run build
```
