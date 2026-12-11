"""Collect mailto links and their anchor labels from NM directory/profile pages."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

OUTPUT = "nm-graduate-students.csv"
LINKS_CSV_NAME = "nm-graduate-student-links.csv"
PROFILES_CSV_NAME = "nm-student-profiles.csv"

FIELDS = ("name", "anchor_label", "department", "position", "email", "source")
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def find_repository_root():
    """Find the directory containing both input CSVs."""
    for parent in Path(__file__).resolve().parents:
        if (parent / LINKS_CSV_NAME).is_file() and (parent / PROFILES_CSV_NAME).is_file():
            return parent

    raise FileNotFoundError(
        f"Could not find {LINKS_CSV_NAME} and {PROFILES_CSV_NAME} "
        "in the script's parent directories."
    )


REPOSITORY_ROOT = find_repository_root()
LINKS_CSV = REPOSITORY_ROOT / LINKS_CSV_NAME
PROFILES_CSV = REPOSITORY_ROOT / PROFILES_CSV_NAME


def is_nm_url(url):
    """Accept only HTTPS URLs on unm.edu domains."""
    parts = urlsplit(url)
    hostname = (parts.hostname or "").lower()
    return (
        parts.scheme.lower() == "https"
        and (hostname == "unm.edu" or hostname.endswith(".unm.edu"))
    )


def department_from_url(url):
    """Use the first non-www hostname component as a department label."""
    hostname = (urlsplit(url).hostname or "").lower()
    parts = [part for part in hostname.split(".") if part and part != "www"]
    return parts[0].replace("-", " ").title() if parts else ""


def load_targets():
    """Load qualifying graduate-directory URLs and all student-profile URLs."""
    targets = {}

    with LINKS_CSV.open(newline="", encoding="utf-8") as links:
        for row in csv.DictReader(links):
            if (row.get("has_mailto") or "").strip().lower() != "yes":
                continue

            # In this CSV, the graduate-page column is named "graduate".
            url = (row.get("graduate") or "").strip()
            if url and is_nm_url(url):
                targets[url] = department_from_url(url)
            elif url:
                LOG.warning("Skipping invalid NM graduate URL: %s", url)

    with PROFILES_CSV.open(newline="", encoding="utf-8") as profiles:
        for row in csv.DictReader(profiles):
            url = (row.get("url") or "").strip()
            if url and is_nm_url(url):
                targets.setdefault(url, department_from_url(url))
            elif url:
                LOG.warning("Skipping invalid NM profile URL: %s", url)

    LOG.info("Loaded %d unique URLs", len(targets))
    return targets


def scrape_page(url, department):
    """Fetch one page and extract data only from anchors with mailto: hrefs."""
    try:
        response = requests.get(
            url,
            timeout=30,
            headers={"User-Agent": "NM directory research scraper"},
        )
        response.raise_for_status()
    except requests.RequestException:
        LOG.exception("Could not fetch %s", url)
        return []

    soup = BeautifulSoup(response.text, "html.parser")
    records = []

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href.lower().startswith("mailto:"):
            continue

        # urlsplit() returns the address in the path for mailto: links.
        address = unquote(urlsplit(href).path).removeprefix("mailto:").strip()
        if not address:
            continue

        label = anchor.get_text(" ", strip=True)
        records.append(
            {
                "name": "" if "@" in label else label,
                "anchor_label": label,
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
    targets = load_targets()
    records = []

    if targets:
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(targets))) as pool:
            futures = {
                pool.submit(scrape_page, url, department): url
                for url, department in targets.items()
            }
            for future in as_completed(futures):
                records.extend(future.result())

    unique = {
        (row["email"].lower(), row["source"]): row
        for row in records
    }
    rows = sorted(
        unique.values(),
        key=lambda row: (
            row["department"],
            row["name"],
            row["email"].lower(),
            row["source"],
        ),
    )

    output_path = REPOSITORY_ROOT / OUTPUT
    with output_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Wrote %d records to %s", len(rows), output_path)


if __name__ == "__main__":
    main()
