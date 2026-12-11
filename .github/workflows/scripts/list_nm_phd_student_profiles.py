#!/usr/bin/env python3
"""Find UNM graduate-student profile links from rows without a mailto link.

Usage:
    python scripts/list_nm_graduate_student_profiles.py
    python scripts/list_nm_graduate_student_profiles.py \
        --input nm-graduate-student-links.csv \
        --output nm-graduate-student-profiles.csv
"""

import argparse
import csv
import logging
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

USER_AGENT = "UNMGraduateStudentProfileFinder/1.0 (polite public-page research crawler)"
LOG = logging.getLogger(__name__)
SKIP_URL = "https://laii.unm.edu/people/students/index.html"
REPLACEMENT_URL = "https://laii.unm.edu/people/students/las-graduates/index.html"

def is_unm_profile_url(href, base_url):
    """Return a canonical URL for a matching UNM student profile, or None."""
    absolute, _ = urldefrag(urljoin(base_url, href))
    parts = urlsplit(absolute)
    hostname = (parts.hostname or "").lower()
    path = parts.path.lower()

    if (
        parts.scheme not in ("http", "https")
        or not (hostname == "unm.edu" or hostname.endswith(".unm.edu"))
        or not path.startswith("/about-us/people/")
        or not path.endswith(".html")
        or not any(term in path for term in ("grad", "student"))
    ):
        return None

    return urlunsplit(("https", parts.netloc, parts.path, "", ""))

def replace_skipped_url(url, base_url=None):
    """Use the LAII graduates page instead of its general students index."""
    absolute, _ = urldefrag(urljoin(base_url or url, url))
    parts = urlsplit(absolute)

    if (
        (parts.hostname or "").lower() == "laii.unm.edu"
        and parts.path.rstrip("/") == urlsplit(SKIP_URL).path.rstrip("/")
    ):
        return REPLACEMENT_URL

    return absolute

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    repo_root = Path(__file__).resolve().parents[1]
    parser.add_argument(
        "--input",
        default=repo_root / "nm-graduate-student-links.csv",
        help="Input CSV (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        default=repo_root / "nm-graduate-student-profiles.csv",
        help="CSV output path (default: %(default)s)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    with open(args.input, newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        required_columns = {"url", "has_mailto"}
        if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
            parser.error("input CSV must contain 'url' and 'has_mailto' columns")
        source_urls = [
            row["url"].strip()
            for row in reader
            if row.get("has_mailto", "").strip().lower() == "no"
            and row.get("url", "").strip()
        ]
    
    queued_urls = [replace_skipped_url(url) for url in source_urls]
    
    profile_urls = set()
        queued_urls = [replace_skipped_url(url) for url in source_urls]
    crawled_urls = set()
    profile_urls = set()

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})

        while queued_urls:
            source_url = queued_urls.pop(0)
            canonical_source = source_url.rstrip("/")

            if canonical_source in crawled_urls:
                continue
            crawled_urls.add(canonical_source)

            try:
                response = session.get(source_url, timeout=30)
                response.raise_for_status()
            except requests.RequestException as error:
                LOG.warning("Could not fetch %s: %s", source_url, error)
                continue

            soup = BeautifulSoup(response.content, "html.parser")

            for anchor in soup.find_all("a", href=True):
    linked_url = replace_skipped_url(anchor["href"], response.url)

    # The specified students index is replaced by the graduates index.
    if linked_url == REPLACEMENT_URL:
        if linked_url not in crawled_urls:
            queued_urls.append(linked_url)
        continue

    url = is_unm_profile_url(linked_url, response.url)
       if (
        parts.scheme not in ("http", "https")
        or not (hostname == "unm.edu" or hostname.endswith(".unm.edu"))
        or "/people/" not in path
        or not path.endswith(".html")
        or not any(term in path for term in ("grad", "student"))
    ):
        return None

    profile_urls.add(url)
    if url.rstrip("/") not in crawled_urls:
        queued_urls.append(url)
        
            LOG.info("Scanned URL %d: %s", len(crawled_urls), source_url)

    rows = [{"url": url} for url in sorted(profile_urls)]
    with open(args.output, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=("url",))
        writer.writeheader()
        writer.writerows(rows)

    LOG.info(
        "Found %d unique UNM profile URLs from %d source rows; saved to %s",
        len(rows),
        len(source_urls),
        args.output,
    )
    for row in rows:
        print(row["url"])


if __name__ == "__main__":
    main()
