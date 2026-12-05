"""Collect only mailto links and their anchor labels from Emory directory pages."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

OUTPUT = "emory-graduate-students.csv"
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
PROFILE_CSV = REPOSITORY_ROOT / "sph-phd-student-profiles.csv"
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
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def load_directories():
    """Add validated Rollins profile URLs from the generated CSV to DIRECTORIES."""
    directories = dict(DIRECTORIES)

    if not PROFILE_CSV.is_file():
        raise FileNotFoundError(f"Profile URL CSV not found: {PROFILE_CSV}")

    with PROFILE_CSV.open(newline="", encoding="utf-8") as profiles:
        for row in csv.DictReader(profiles):
            url = (row.get("url") or "").strip()
            parts = urlsplit(url)

            if (parts.scheme != "https"
                    or parts.hostname != "sph.emory.edu"
                    or not parts.path.startswith("/profile/phd-student/")):
                LOG.warning("Skipping invalid Rollins profile URL: %s", url)
                continue

            slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
            if slug:
                directories[f"Rollins School of Public Health: {slug}"] = url

    LOG.info(
        "Loaded %d Rollins profile URLs from %s",
        len(directories) - len(DIRECTORIES),
        PROFILE_CSV,
    )
    return directories


def scrape_directory(department, url):
    """Fetch one page and extract data only from anchors with href starting mailto:"""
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
    directories = load_directories()
    records = []

    with ThreadPoolExecutor(
        max_workers=min(MAX_WORKERS, len(directories))
    ) as pool:
        futures = {
            pool.submit(scrape_directory, department, url): url
            for department, url in directories.items()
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
