"""Collect graduate-program links whose anchor text includes a degree label."""

import csv
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

OUTPUT = "nm-graduate-programs.csv"
DIRECTORIES = {
    "Grad Program (University of New Mexico)": (
        "https://grad.unm.edu/graduate-programs/"
        "degrees-advisors-instructions.html"
    ),
}
DEGREE_LABELS = (
    "(MA)",
    "(MS)",
    "(PhD)",
    "(MA and PhD)",
    "(MS and PhD)",
    "(MWR)",
    "(MEME or MEME/MBA)",
    "(MEng, MS, and PhD)",
    "(MSAT)",
    "(EdD)",
    "(MHA)",
    "(MPH)",
    "(MPA)",
    "(MARCH)",
    "(MCRP)",
    "(MLA)",
    "(MOT)",
    "(OTD)",
    "(DPT)",
    "(MSW)",
)
FIELDS = ("source", "program", "degree", "url")
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def scrape_directory(department, url):
    """Fetch a page and collect links with one or more degree labels."""
    response = requests.get(
        url,
        timeout=30,
        headers={"User-Agent": "New Mexico directory research scraper"},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    records = []

    for anchor in soup.find_all("a", href=True):
        label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True))
        matching_labels = [
            degree
            for degree in DEGREE_LABELS
            if degree.casefold() in label.casefold()
        ]
        if not matching_labels:
            continue

        records.append(
            {
                "source": response.url,
                "program": label,
                "degree": "; ".join(matching_labels),
                "url": urljoin(response.url, anchor["href"].strip()),
            }
        )

    LOG.info("Found %d matching links at %s", len(records), response.url)
    return records


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    records = []

    with ThreadPoolExecutor(
        max_workers=min(MAX_WORKERS, len(DIRECTORIES))
    ) as pool:
        futures = {
            pool.submit(scrape_directory, department, url): url
            for department, url in DIRECTORIES.items()
        }
        for future in as_completed(futures):
            records.extend(future.result())

    unique = {row["url"]: row for row in records}
    rows = sorted(
        unique.values(),
        key=lambda row: (row["program"], row["degree"], row["url"]),
    )

    with open(OUTPUT, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Wrote %d records to %s", len(rows), OUTPUT)


if __name__ == "__main__":
    main()
