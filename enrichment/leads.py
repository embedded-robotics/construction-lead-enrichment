"""Reads leads from the Excel file."""
import re

import openpyxl

from .core import SetupError

COLUMNS = {
    "number": ("lead", "lead number", "no", "no.", "number", "#", "id"),
    "project": ("project", "project name", "name"),
    "address": ("street address", "address", "street", "location"),
    "city": ("city", "town"),
    "state": ("state",),
    "zip": ("zip", "zip code", "zipcode", "postal code"),
    "description": ("what is planned", "description", "planned", "details", "scope"),
}


def read_leads(path):
    try:
        book = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as e:
        raise SetupError(f"Could not open the Excel file: {path} ({type(e).__name__})") from None
    rows = [[("" if c is None else str(c).strip()) for c in r] for r in book.worksheets[0].iter_rows(values_only=True)]
    book.close()
    for top, row in enumerate(rows):
        heads = [h.lower() for h in row]
        where = {f: heads.index(n) for f, names in COLUMNS.items() for n in reversed(names) if n in heads}
        if {"city", "state"} <= where.keys() and {"project", "address"} & where.keys():
            break
    else:
        raise SetupError("The first sheet needs a heading row with: Lead, Project, Street address, City, State, "
                         "ZIP, What is planned.")
    leads = []
    for row in rows[top + 1:]:
        lead = {f: (row[where[f]] if f in where and where[f] < len(row) else "") for f in COLUMNS}
        if not (lead["project"] or lead["address"]):
            continue
        lead["number"] = re.sub(r"\.0$", "", lead["number"]) or str(len(leads) + 1)
        lead["zip"] = re.sub(r"\.0$", "", lead["zip"])
        if lead["zip"].isdigit():
            lead["zip"] = lead["zip"].zfill(5)      # Excel drops a leading zero
        leads.append(lead)
    if not leads:
        raise SetupError("No leads were found under the heading row.")
    return leads
