#!/usr/bin/env python3
"""List student profile URLs from all 14 pages of Emory's Rollins PhD directory.

Usage:
    python scripts/list_sph_phd_student_profiles.py
    python scripts/list_sph_phd_student_profiles.py --output sph-phd-student-profiles.csv
"""

import argparse
import csv
import logging
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

DIRECTORY_URL = "https://sph.emory.edu/phd-student-directory"
PAGE_COUNT = 14  # Directory pages ?page=0 through ?page=13
PROFILE_PREFIX = "https://sph.emory.edu/profile/phd-student/"
USER_AGENT = "EmoryGraduateStudentPageFinder/1.0 (polite public-page research crawler)"
LOG = logging.getLogger(__name__)


def profile_url(href, base_url):
    """Return a canonical profile URL only if it matches the expected Emory path."""
    absolute, _ = urldefrag(urljoin(base_url, href))
    parts = urlsplit(absolute)
    if (parts.scheme not in ("http", "https")
            or parts.hostname != "sph.emory.edu"
            or not parts.path.startswith("/profile/phd-student/")):
        return None
    return urlunsplit(("https", "sph.emory.edu", parts.path.rstrip("/"), "", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_output = Path(__file__).resolve().parents[1] / "sph-phd-student-profiles.csv"
    parser.add_argument("--output", default=default_output,
                        help=f"CSV output path (default: {default_output})")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    urls = set()
    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})
        for page in range(PAGE_COUNT):
            page_url = f"{DIRECTORY_URL}?page={page}"
            try:
                response = session.get(page_url, timeout=30)
                response.raise_for_status()
            except requests.RequestException as error:
                parser.error(f"could not fetch page {page} ({page_url}): {error}")

            soup = BeautifulSoup(response.content, "html.parser")
            for anchor in soup.find_all("a", href=True):
                url = profile_url(anchor["href"], response.url)
                if url and url != PROFILE_PREFIX.rstrip("/"):
                    urls.add(url)
            LOG.info("Scanned directory page %d of %d", page + 1, PAGE_COUNT)

    rows = [{"url": url} for url in sorted(urls)]
    with open(args.output, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=("url",))
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Found %d unique profile URLs across %d pages; saved to %s",
             len(rows), PAGE_COUNT, args.output)
    for row in rows:
        print(row["url"])


if __name__ == "__main__":
    main()
