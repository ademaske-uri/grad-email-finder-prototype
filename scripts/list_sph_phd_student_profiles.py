#!/usr/bin/env python3
"""List student profile URLs linked from Emory's Rollins PhD directory page.

Usage:
    python grad-email-finder-prototype/scripts/list_sph_phd_student_profiles.py
    python grad-email-finder-prototype/scripts/list_sph_phd_student_profiles.py --output sph-phd-student-profiles.csv
"""

import argparse
import csv
import logging
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

DIRECTORY_URL = "https://sph.emory.edu/phd-student-directory"
PROFILE_PREFIX = "https://sph.emory.edu/profile/phd-student/"
USER_AGENT = "EmoryGraduateStudentPageFinder/1.0 (polite public-page research crawler)"
LOG = logging.getLogger(__name__)


def profile_url(href, base_url):
    """Return a canonical profile URL only if it matches the expected Emory path."""
    absolute = urljoin(base_url, href)
    absolute, _ = urldefrag(absolute)
    parts = urlsplit(absolute)
    if (parts.scheme not in ("http", "https")
            or parts.hostname != "sph.emory.edu"
            or not parts.path.startswith("/profile/phd-student/")):
        return None
    # Drop query strings and fragments to deduplicate tracking variants.
    return urlunsplit(("https", "sph.emory.edu", parts.path.rstrip("/"), "", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="sph-phd-student-profiles.csv",
                        help="CSV output path (default: sph-phd-student-profiles.csv)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        response = requests.get(
            DIRECTORY_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        parser.error(f"could not fetch {DIRECTORY_URL}: {error}")

    soup = BeautifulSoup(response.content, "html.parser")
    urls = {
        url
        for anchor in soup.find_all("a", href=True)
        if (url := profile_url(anchor["href"], response.url))
        and url != PROFILE_PREFIX.rstrip("/")
    }
    rows = [{"url": url} for url in sorted(urls)]

    with open(args.output, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=("url",))
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Found %d profile URLs; saved to %s", len(rows), args.output)
    for row in rows:
        print(row["url"])


if __name__ == "__main__":
    main()
