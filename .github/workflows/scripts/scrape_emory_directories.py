"""Collect only mailto links and their anchor labels from Emory directory pages."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

OUTPUT = "emory-graduate-students.csv"
DIRECTORIES = {
    "Philosophy": "https://philosophy.emory.edu/graduate/students.html",
    "Economics": "https://economics.emory.edu/people/students.html",
    "History": "https://history.emory.edu/people/graduate-students.html",
    "Rollins School of Public Health": "https://sph.emory.edu/phd-student-directory",
    "Political Science": "https://polisci.emory.edu/people/graduate-students.html",
    "African American Studies": "https://aas.emory.edu/people/graduate-students.html",
    "Mathematics": "https://mathematics.emory.edu/people/grad-students.html",
}
FIELDS = ("name", "department", "position", "email", "source")
LOG = logging.getLogger(__name__)


def scrape_directory(department, url):
    """Fetch one page and extract data only from anchors with href starting mailto:."""
    response = requests.get(
        url,
        timeout=30,
        headers={"User-Agent": "Emory directory research scraper"},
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
                "name": name,
                "department": department,
                "position": "Graduate Student",
                "email": address,
                "source": url,
            }
        )

    LOG.info("Found %d mailto links at %s", len(records), url)
    return records


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    records = []

    with ThreadPoolExecutor(max_workers=len(DIRECTORIES)) as pool:
        futures = {
            pool.submit(scrape_directory, department, url): url
            for department, url in DIRECTORIES.items()
        }
        for future in as_completed(futures):
            records.extend(future.result())

    unique = {(row["email"].lower(), row["source"]): row for row in records}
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
