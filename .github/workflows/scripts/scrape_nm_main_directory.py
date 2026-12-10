"""Collect mailto links and their anchor labels from New Mexico directory pages."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

OUTPUT = "nm-graduate-programs.csv"
DIRECTORIES = {
    "Grad Program (University of New Mexico)": "https://grad.unm.edu/graduate-programs/degrees-advisors-instructions.html",
    }
FIELDS = ("source")
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def scrape_directory(department, url):
    """Fetch one page and extract data only from anchors with mailto: hrefs."""
    response = requests.get(
        url,
        timeout=30,
        headers={"User-Agent": "New Mexico directory research scraper"},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    records = []

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href.lower().startswith("mailto:"):
            continue

        address = unquote(urlsplit(href).path.removeprefix("mailto:"))
        if not address:
            continue

        label = anchor.get_text(" ", strip=True)
        name = "" if "@" in label else label
        records.append(
            {
                "source": url,
            }
        )

    LOG.info("Found %d mailto links at %s", len(records), url)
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

    unique = {(row["source"]): row for row in records}
    rows = sorted(
        unique.values(),
        key=lambda row: (row["department"], row["name"], row["email"]),
    )

    with open(OUTPUT, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Wrote %d records to %s", len(rows), OUTPUT)


if __name__ == "__main__":
    main()
