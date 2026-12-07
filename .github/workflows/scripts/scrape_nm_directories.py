"""Collect mailto links and their anchor labels from New Mexico directory pages."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

OUTPUT = "nm-graduate-students.csv"
DIRECTORIES = {
    "Physics (University of New Mexico)": "https://physics.unm.edu/people/graduate/index.html",
    "Economics (University of New Mexico)": "https://econ.unm.edu/people/graduates/index.html",
    "Biology (University of New Mexico)": "https://biology.unm.edu/people/grad-students/index.html",
    "Chemistry (New Mexico State University)": "https://chemistry.nmsu.edu/students/standard-page.html",
    "Physical Education and Sport (New Mexico State University)": "https://pes.nmsu.edu/graduate/directory.html",
    "Anthropology (University of New Mexico)": "https://anthropology.unm.edu/people/grad-students/index.html",
    "Physics (New Mexico State University)": "https://phys.nmsu.edu/facultydirectory/grad-student-directory.html",
    "Political Science (University of New Mexico)": "https://polisci.unm.edu/people/graduate-students/index.html",
}
FIELDS = ("name", "department", "position", "email", "source")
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

    with ThreadPoolExecutor(
        max_workers=min(MAX_WORKERS, len(DIRECTORIES))
    ) as pool:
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
