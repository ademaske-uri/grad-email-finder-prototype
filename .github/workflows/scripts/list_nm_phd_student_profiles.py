#!/usr/bin/env python3
"""Discover UNM graduate programs and collect mailto: links.

Starts with UNM's graduate-program directory, ignores the Professional Programs
section, crawls program/people/graduate-student pages within unm.edu, and
optionally follows individual profile links.

Usage:
    python .github/workflows/scripts/list_nm_phd_student_profiles.py --output nm-graduate-students.csv
"""

import argparse
import csv
import logging
import re
import time
from collections import deque
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

DIRECTORY_URL = (
    "https://grad.unm.edu/graduate-programs/degrees-advisors-instructions.html"
)
OUTPUT = "nm-graduate-students.csv"
FIELDS = ("name", "department", "position", "email", "source")
USER_AGENT = "UNMGraduateStudentPageFinder/1.0 (polite public-page research crawler)"
GRADUATE_TERMS = ("graduate student", "graduate students", "grad student", "grad students")
MAX_PROFILE_LINKS_PER_PAGE = 100
LOG = logging.getLogger(__name__)


def is_unm_host(hostname):
    """Allow UNM and its subdomains, but not lookalike domains."""
    hostname = (hostname or "").lower().rstrip(".")
    return hostname == "unm.edu" or hostname.endswith(".unm.edu")


def normalize_url(url, base_url):
    """Normalize an HTTP(S) URL within the unm.edu domain."""
    absolute, _ = urldefrag(urljoin(base_url, url))
    parts = urlsplit(absolute)
    if parts.scheme not in ("http", "https") or not is_unm_host(parts.hostname):
        return None
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path or "/", parts.query, "")
    )


def mailto_address(href):
    """Return a trimmed email address from a mailto: link."""
    if not href.lower().startswith("mailto:"):
        return None
    address = href[6:].strip().split("?", 1)[0]
    address = address.strip()
    return address if "@" in address and "." in address.rsplit("@", 1)[-1] else None


def extract_mailtos(soup, source_url, department):
    """Extract name, department, position, email, and source records."""
    records = []
    for anchor in soup.find_all("a", href=True):
        email = mailto_address(anchor["href"].strip())
        if not email:
            continue
        label = anchor.get_text(" ", strip=True)
        name = "" if "@" in label else label
        records.append(
            {
                "name": name,
                "department": department,
                "position": "Graduate Student",
                "email": email,
                "source": source_url,
            }
        )
    return records


def text_is_profile_page(soup):
    """Best-effort detection of an individual profile page."""
    title = soup.title.get_text(" ", strip=True).casefold() if soup.title else ""
    headings = " ".join(
        heading.get_text(" ", strip=True).casefold()
        for heading in soup.find_all(re.compile("^h[1-3]$"))
    )
    return bool(title or headings) and not any(
        term in f"{title} {headings}" for term in GRADUATE_TERMS
)


def graduate_link(anchor, base_url):
    """Identify a likely graduate-student or profile link."""
    href = normalize_url(anchor.get("href", ""), base_url)
    if not href:
        return None
    text = anchor.get_text(" ", strip=True).casefold()
    path = urlsplit(href).path.casefold()
    return href if any(
        term in text or term.replace(" ", "-") in path
        for term in GRADUATE_TERMS
    ) else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=OUTPUT,
        help=f"CSV output path (default: {OUTPUT})",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=500,
        help="maximum pages to fetch (default: 500)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="minimum seconds between requests (default: 0.5)",
    )
    args = parser.parse_args()

    if args.max_pages < 1:
        parser.error("--max-pages must be positive")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    last_request_at = 0.0

    def get(url):
        nonlocal last_request_at
        wait = args.delay - (time.monotonic() - last_request_at)
        if wait > 0:
            time.sleep(wait)
        try:
            response = session.get(url, timeout=30, allow_redirects=True)
            last_request_at = time.monotonic()
            response.raise_for_status()
            if "text/html" not in response.headers.get("Content-Type", "").lower():
                return None
            if not is_unm_host(urlsplit(response.url).hostname):
                LOG.warning("Skipping redirect outside unm.edu: %s", response.url)
                return None
            return response
        except requests.RequestException as error:
            LOG.warning("Skipping %s: %s", url, error)
            last_request_at = time.monotonic()
            return None

    directory_response = get(DIRECTORY_URL)
    if directory_response is None:
        parser.error(f"could not fetch graduate-program directory: {DIRECTORY_URL}")

    directory_soup = BeautifulSoup(directory_response.content, "html.parser")
    programs = []
    professional_section = False

    for element in directory_soup.find_all(["h1", "h2", "h3", "b", "strong", "tr"]):
        heading_text = element.get_text(" ", strip=True).casefold()
        if "professional program" in heading_text:
            professional_section = True
            continue
        if professional_section:
            continue

        if element.name == "tr":
            for anchor in element.find_all("a", href=True):
                url = normalize_url(anchor["href"], directory_response.url)
                if url:
                    name = anchor.get_text(" ", strip=True)
                    if name:
                        programs.append((name, url))
        elif element.name in ("h1", "h2", "h3"):
            professional_section = "professional program" in heading_text

    # Deduplicate programs while preserving the directory order.
    unique_programs = list(dict.fromkeys(programs))

    records = {}
    pages_fetched = 0
    visited = set()

    def visit(url, department):
        nonlocal pages_fetched
        url = normalize_url(url, url)
        if not url or url in visited or pages_fetched >= args.max_pages:
            return
        visited.add(url)

        response = get(url)
        if response is None:
            return
        pages_fetched += 1
        final_url = normalize_url(response.url, response.url)
        soup = BeautifulSoup(response.content, "html.parser")

        for record in extract_mailtos(soup, final_url, department):
            key = (record["email"].casefold(), record["source"])
            records[key] = record

        anchors = soup.find_all("a", href=True)

        # A graduate-students page may contain mailto links directly.
        graduate_pages = []
        profile_pages = []

        for anchor in anchors:
            href = normalize_url(anchor["href"], final_url)
            if not href:
                continue
            label = anchor.get_text(" ", strip=True).casefold()
            path = urlsplit(href).path.casefold()

            graduate_match = any(
                term in label or term.replace(" ", "-") in path
                for term in GRADUATE_TERMS
            )
            if graduate_match:
                graduate_pages.append(href)
            elif text_is_profile_page(soup):
                profile_pages.append(href)

        for graduate_page in graduate_pages:
            visit(graduate_page, department)

        # Link only into profile-like individual pages from a graduate page.
        if any(
            graduate_match
            for graduate_match in (
                any(term in soup.get_text(" ", strip=True).casefold()
                    for term in GRADUATE_TERMS)
            )
        ):
            for anchor in anchors:
                href = normalize_url(anchor["href"], final_url)
                if not href or href in visited:
                    continue
                label = anchor.get_text(" ", strip=True).casefold()
                if "people" not in label and "profile" not in label:
                    continue
                profile_pages.append(href)

            for profile_page in profile_pages[:MAX_PROFILE_LINKS_PER_PAGE]:
                visit(profile_page, department)

    for department, program_url in unique_programs:
        visit(program_url, department)

    rows = sorted(
        records.values(),
        key=lambda row: (
            row["department"].casefold(),
            row["name"].casefold(),
            row["email"].casefold(),
        ),
    )

    with open(args.output, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info(
        "Fetched %d pages; found %d unique email/source pairs; saved %s",
        pages_fetched,
        len(rows),
        args.output,
    )


if __name__ == "__main__":
    main()
