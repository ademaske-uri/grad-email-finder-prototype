#!/usr/bin/env python3
"""Discover UNM graduate programs and collect graduate-student mailto links.

Starts at the UNM graduate-program directory, skips Professional Programs,
follows People/About Us/Graduate Students navigation, visits student profiles,
and writes de-duplicated records to CSV.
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

DIRECTORY_URL = "https://grad.unm.edu/graduate-programs/degrees-advisors-instructions.html"
OUTPUT = "nm-graduate-students.csv"
FIELDS = ("name", "department", "position", "email", "source")
USER_AGENT = "UNMGraduateStudentPageFinder/1.0 (polite public-page research crawler)"

#NOTE: DIRECTORY_HINTS currently not used & pointing to wrong pg. -LD.
DIRECTORY_HINTS = (
    "click here to visit",
    "visit department",
    "visit program",
    "department website",
    "program website",
)
PEOPLE_HINTS = ("people")
ABOUT_HINTS = ("about us", "about the department", "about the program")
GRADUATE_HINTS = (
    "graduate student",
    "graduate students",
    "grad student",
    "grad students",
    "doctoral student",
    "phd student",
    "ph.d. student",
)
PROFILE_HINTS = ("profile")
PROFESSIONAL_HINTS = (
    "professional program",
    "professional programs",
    "professional degree",
)
MAX_PROFILE_LINKS_PER_PAGE = 100
LOG = logging.getLogger(__name__)

STAGE_PROGRAM = "program"
STAGE_PROGRAM_GSCHOOL = "program_gschool"
STAGE_PROGRAM_PROFILE = "program_profile"
STAGE_PEOPLE = "people"
STAGE_ABOUT = "about"
STAGE_GRADUATE = "graduate"
STAGE_GRAD_PROFILE = "grad_profile"

VALID_STAGES = frozenset({
    STAGE_PROGRAM,
    STAGE_PROGRAM_GSCHOOL,
    STAGE_PROGRAM_PROFILE,
    STAGE_PEOPLE,
    STAGE_ABOUT,
    STAGE_GRADUATE,
    STAGE_GRAD_PROFILE,
})

# Keys are the current page stage; values are the page stages it may link to.
ALLOWED_NEXT_STAGES = {
    STAGE_PROGRAM: {STAGE_PROGRAM_GSCHOOL},
    STAGE_PROGRAM_GSCHOOL: {STAGE_PROGRAM_PROFILE},
    STAGE_PROGRAM_PROFILE: {STAGE_PEOPLE, STAGE_ABOUT},
    STAGE_PEOPLE: {STAGE_ABOUT, STAGE_GRADUATE},
    STAGE_ABOUT: {STAGE_PEOPLE, STAGE_GRADUATE},
    STAGE_GRADUATE: {STAGE_GRAD_PROFILE},
    STAGE_GRAD_PROFILE: set(),
}


def can_follow_stage(current_stage, link_stage):
    """Return whether a link is allowed from the current crawl stage."""
    if current_stage not in VALID_STAGES or link_stage not in VALID_STAGES:
        return False
    return link_stage in ALLOWED_NEXT_STAGES[current_stage]


def visit(url, department, stage=STAGE_PROGRAM):
    """Visit a page, using stage to constrain which links may be followed."""
    if stage not in VALID_STAGES:
        raise ValueError(f"Unknown crawl stage: {stage}")

    # When classifying a link, determine its target stage, then check:
    # if can_follow_stage(stage, target_stage):
    #     visit(link_url, department, target_stage)

def is_unm_host(hostname):
    """Allow UNM and subdomains, while rejecting lookalike domains."""
    hostname = (hostname or "").lower().rstrip(".")
    return hostname == "unm.edu" or hostname.endswith(".unm.edu")


def normalize_url(url, base_url):
    """Normalize an HTTP(S) URL and restrict it to unm.edu."""
    absolute, _ = urldefrag(urljoin(base_url, url or ""))
    parts = urlsplit(absolute)
    if parts.scheme not in ("http", "https") or not is_unm_host(parts.hostname):
        return None
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path or "/", parts.query, "")
    )


def mailto_address(href):
    """Return a valid mailto address, excluding mailto query parameters."""
    if not href or not href.lower().startswith("mailto:"):
        return None
    address = href[7:].strip().split("?", 1)[0].strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", address):
        return None
    return address


def clean_name(label):
    """Clean an anchor label into a plausible person name."""
    label = re.sub(r"\s+", " ", (label or "")).strip(" \t\r\n-|–—")
    if not label or "@" in label or len(label) > 100:
        return ""
    return label


def infer_name(anchor):
    """Infer a name from the link label or nearest container text."""
    name = clean_name(anchor.get_text(" ", strip=True))
    if name:
        return name

    parent = anchor.find_parent(["li", "p", "td", "dd", "div"])
    if not parent:
        return ""

    text = " ".join(parent.get_text(" ", strip=True).split())
    for mailto in parent.find_all("a", href=re.compile(r"^mailto:", re.I)):
        mailto_label = " ".join(mailto.get_text(" ", strip=True).split())
        if mailto_label:
            text = text.replace(mailto_label, "", 1)
    return clean_name(text)


def extract_mailtos(soup, source_url, department):
    """Extract records for all mailto links on a page."""
    records = []
    for anchor in soup.find_all("a", href=True):
        email = mailto_address(anchor.get("href", "").strip())
        if not email:
            continue
        records.append(
            {
                "name": infer_name(anchor),
                "department": department,
                "position": "Graduate Student",
                "email": email,
                "source": source_url,
            }
        )
    return records


def link_text_and_path(anchor, base_url):
    """Return normalized link text and URL path for routing decisions."""
    href = normalize_url(anchor.get("href", ""), base_url)
    text = " ".join(anchor.get_text(" ", strip=True).split()).casefold()
    path = urlsplit(href).path.casefold() if href else ""
    return href, text, path


def is_hint_match(text, path, hints):
    """Match an anchor or URL path against routing hints."""
    return any(hint in text or hint.replace(" ", "-") in path for hint in hints)


def extract_directory_programs(soup, base_url):
    """Extract academic program links and stop at Professional Programs."""
    programs = []
    in_professional_section = False

    for element in soup.find_all(
        ["h1", "h2", "h3", "h4", "table", "tr", "ul", "li"]
    ):
        text = " ".join(element.get_text(" ", strip=True).split()).casefold()

        if element.name in ("h1", "h2", "h3", "h4"):
            if any(hint in text for hint in PROFESSIONAL_HINTS):
                in_professional_section = True
            elif in_professional_section:
                in_professional_section = False

        if in_professional_section:
            continue

        if element.name in ("tr", "li"):
            for anchor in element.find_all("a", href=True):
                url, label, _ = link_text_and_path(anchor, base_url)
                if not url:
                    continue
                name = clean_name(label)
                if name:
                    programs.append((name, url))

    return list(dict.fromkeys(programs))


def page_text(soup):
    """Return normalized visible text for page-level routing decisions."""
    return " ".join(soup.get_text(" ", strip=True).split()).casefold()


def classify_link(anchor, base_url):
    """Classify a link as people, about, graduate-student, or profile navigation."""
    href, text, path = link_text_and_path(anchor, base_url)
    if not href:
        return href, set()

    classes = set()
    combined = f"{text} {path}"

    if is_hint_match(text, path, PEOPLE_HINTS):
        classes.add("people")
    if is_hint_match(text, path, ABOUT_HINTS):
        classes.add("about")
    if is_hint_match(text, path, GRADUATE_HINTS):
        classes.add("graduate")
    if is_hint_match(text, path, PROFILE_HINTS):
        classes.add("profile")

    return href, classes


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
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" not in content_type:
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
        parser.error(
            f"could not fetch graduate-program directory: {DIRECTORY_URL}"
        )

    directory_soup = BeautifulSoup(directory_response.content, "html.parser")
    programs = extract_directory_programs(
        directory_soup,
        directory_response.url,
    )

    records = {}
    pages_fetched = 0
    visited = set()

    def visit(url, department, stage="directory"):
    # Crawl only the next valid stage.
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

        text = page_text(soup)
        has_graduate_listing = any(hint in text for hint in GRADUATE_HINTS)

        navigation = {}
        profile_links = []

        for anchor in soup.find_all("a", href=True):
            href, classes = classify_link(anchor, final_url)
            if not href or href in visited:
                continue

            if "graduate" in classes:
                navigation[href] = "graduate"
            elif "people" in classes:
                navigation[href] = "people"
            elif "about" in classes:
                navigation[href] = "about"

            if role in ("graduate", "people") or has_graduate_listing:
                label = " ".join(
                    anchor.get_text(" ", strip=True).split()
                ).casefold()
                href_path = urlsplit(href).path.casefold()
                if (
                    "profile" in classes
                    or "/profile/" in href_path
                    or "student" in href_path
                    or (label and "student" in label)
                ):
                    if len(profile_links) < MAX_PROFILE_LINKS_PER_PAGE:
                        profile_links.append(href)

        queue = deque(
            (next_url, next_role)
            for next_url, next_role in navigation.items()
        )
        queue.extend((profile_url, "profile") for profile_url in profile_links)

        if not can_follow_stage(stage, target_stage):
            continue
        visit(next_url, department, target_stage)

    #NOTE: Change visit(program,_url to incl. what it needs to when lvls are decided. -LD
    for department, program_url in programs:
        visit(program_url, department, "program")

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
