#!/usr/bin/env python3
"""Find UNM graduate program pages, student profiles, and public email links.

Crawl stages:
    program -> program_gschool -> program_profile
    program_profile -> people, or about if no People link is found
    people -> graduate
    about -> graduate if present, otherwise people
    graduate -> grad_profile when no mailto links are found on the listing

The crawler starts from the UNM Graduate Studies directory. It only follows
program links found there, the explicitly labelled "click here to visit" link,
and stage-appropriate navigation on those pages.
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
    "https://grad.unm.edu/graduate-programs/"
    "degrees-advisors-instructions.html"
)
OUTPUT = "nm-graduate-students.csv"
PROFILES_OUTPUT = "nm-student-profiles.csv"
EMAIL_FIELDS = ("name", "department", "position", "email", "source")
PROFILE_FIELDS = (
    "name",
    "department",
    "position",
    "profile_url",
    "description",
    "source",
)
USER_AGENT = "UNMGraduateStudentPageFinder/1.0 (polite public-page research crawler)"

STAGE_PROGRAM = "program"
STAGE_PROGRAM_GSCHOOL = "program_gschool"
STAGE_PROGRAM_PROFILE = "program_profile"
STAGE_PEOPLE = "people"
STAGE_ABOUT = "about"
STAGE_GRADUATE = "graduate"
STAGE_GRAD_PROFILE = "grad_profile"

VALID_STAGES = frozenset(
    {
        STAGE_PROGRAM,
        STAGE_PROGRAM_GSCHOOL,
        STAGE_PROGRAM_PROFILE,
        STAGE_PEOPLE,
        STAGE_ABOUT,
        STAGE_GRADUATE,
        STAGE_GRAD_PROFILE,
    }
)

# Each key is the current stage; each value lists allowed next stages.
ALLOWED_NEXT_STAGES = {
    STAGE_PROGRAM: {STAGE_PROGRAM_GSCHOOL},
    STAGE_PROGRAM_GSCHOOL: {STAGE_PROGRAM_PROFILE},
    STAGE_PROGRAM_PROFILE: {STAGE_PEOPLE, STAGE_ABOUT},
    STAGE_PEOPLE: {STAGE_ABOUT, STAGE_GRADUATE},
    STAGE_ABOUT: {STAGE_PEOPLE, STAGE_GRADUATE},
    STAGE_GRADUATE: {STAGE_GRAD_PROFILE},
    STAGE_GRAD_PROFILE: set(),
}

PROGRAM_HINTS = (
    "(MA)",
    "(MS)",
    "(PhD)",
    "(MA and PhD)",
    "(MS and PhD)",
    "(MWR)",
    "(MEME or MEME/MBA)",
    "(MEng, MS, and PhD)",
    "(MSAT)",
    "(EdD)",
    "(MHA)",
    "(MPH)",
    "(MPA)",
    "(MARCH)",
    "(MCRP)",
    "(MLA)",
    "(MOT)",
    "(OTD)",
    "(DPT)",
    "(MSW)",
)
PROGRAM_GSCHOOL_HINT = "click here to visit"
PEOPLE_HINT = "people"
ABOUT_HINTS = (
    "about us",
    "about the department",
    "about the program",
)
GRADUATE_HINTS = (
    "graduate student",
    "graduate students",
    "grad student",
    "grad students",
    "doctoral student",
    "phd student",
    "ph.d. student",
)
PROFESSIONAL_HINTS = (
    "professional program",
    "professional programs",
    "professional degree",
)
MAX_PROFILE_LINKS_PER_PAGE = 100
LOG = logging.getLogger(__name__)


def is_unm_host(hostname):
    """Return whether a hostname belongs to unm.edu."""
    hostname = (hostname or "").lower().rstrip(".")
    return hostname == "unm.edu" or hostname.endswith(".unm.edu")


def normalize_http_url(url, base_url):
    """Normalize an HTTP(S) URL without restricting its hostname."""
    absolute, _ = urldefrag(urljoin(base_url, url or ""))
    parts = urlsplit(absolute)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        return None
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path or "/", parts.query, "")
    )


def normalize_crawl_url(url, base_url, allowed_hosts):
    """Normalize a URL if it is UNM or on this program's approved host."""
    normalized = normalize_http_url(url, base_url)
    if not normalized:
        return None

    hostname = urlsplit(normalized).hostname
    if is_unm_host(hostname) or hostname.lower().rstrip(".") in allowed_hosts:
        return normalized
    return None


def mailto_address(href):
    """Return a valid address from a mailto link."""
    if not href or not href.lower().startswith("mailto:"):
        return None

    address = href[7:].strip().split("?", 1)[0].strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", address):
        return None
    return address


def clean_name(text):
    """Normalize a short name-like string."""
    text = re.sub(r"\s+", " ", text or "").strip(" \t\r\n-|–—")
    if not text or "@" in text or len(text) > 100:
        return ""
    return text


def has_hint(text, hints):
    """Case-insensitively match any hint in text."""
    text = (text or "").casefold()
    return any(hint.casefold() in text for hint in hints)


def link_parts(anchor, base_url, allowed_hosts):
    """Return an allowed URL, normalized anchor label, and path."""
    href = normalize_crawl_url(
        anchor.get("href", ""),
        base_url,
        allowed_hosts,
    )
    label = " ".join(anchor.get_text(" ", strip=True).split())
    path = urlsplit(href).path.casefold() if href else ""
    return href, label, path


def directory_program_links(soup, base_url):
    """Find program links in directory rows containing one of PROGRAM_HINTS."""
    programs = []

    for anchor in soup.find_all("a", href=True):
        row = anchor.find_parent("tr")
        if not row:
            continue

        row_text = " ".join(row.get_text(" ", strip=True).split())
        if has_hint(row_text, PROFESSIONAL_HINTS):
            continue
        if not has_hint(row_text, PROGRAM_HINTS):
            continue

        label = " ".join(anchor.get_text(" ", strip=True).split())
        if PROGRAM_GSCHOOL_HINT in label.casefold():
            continue

        href = normalize_crawl_url(anchor.get("href", ""), base_url, set())
        if not href or href == base_url:
            continue

        name = clean_name(label)
        if name:
            programs.append((name, href))

    # Preserve directory order while removing duplicate name/URL pairs.
    return list(dict.fromkeys(programs))


def extract_mailtos(soup, source_url, department):
    """Create email records from mailto links on a page."""
    records = []

    for anchor in soup.find_all("a", href=True):
        email = mailto_address(anchor.get("href", "").strip())
        if not email:
            continue

        name = clean_name(anchor.get_text(" ", strip=True))
        if not name:
            parent = anchor.find_parent(["li", "p", "td", "dd", "div"])
            if parent:
                name = clean_name(parent.get_text(" ", strip=True))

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


def is_event_url(url):
    """Reject event URLs even when they are on an otherwise allowed host."""
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    path = parts.path.casefold()
    return host == "events.unm.edu" or "/event/" in path or "/events/" in path


def looks_like_person_name(label):
    """Heuristic for name links on graduate-student listing pages."""
    name = clean_name(label)
    if not name:
        return False

    words = name.split()
    if not 2 <= len(words) <= 5:
        return False
    if any(char.isdigit() for char in name):
        return False

    # Navigation labels and common non-name phrases are not profile names.
    excluded = {
        "about us",
        "contact us",
        "graduate students",
        "current students",
        "faculty and staff",
        "click here",
        "read more",
        "view profile",
    }
    return name.casefold() not in excluded


def profile_name(soup, fallback):
    """Get a profile name from its first heading, title, or listing link."""
    heading = soup.find(["h1", "h2"])
    if heading:
        name = clean_name(heading.get_text(" ", strip=True))
        if name:
            return name

    if soup.title:
        name = clean_name(soup.title.get_text(" ", strip=True))
        if name:
            return name

    return clean_name(fallback)


def profile_description(soup):
    """Return the page's meta description, if present."""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    return " ".join((meta.get("content") or "").split()) if meta else ""


def profile_links(soup, base_url, allowed_hosts):
    """Find likely individual student profile links on a graduate listing."""
    found = []

    for anchor in soup.find_all("a", href=True):
        href, label, path = link_parts(anchor, base_url, allowed_hosts)
        if not href or is_event_url(href):
            continue

        # Avoid navigation links that lead back to earlier crawl stages.
        if (
            has_hint(label, ABOUT_HINTS)
            or PEOPLE_HINT in label.casefold()
            or has_hint(label, GRADUATE_HINTS)
        ):
            continue

        path_suggests_profile = any(
            marker in path
            for marker in ("/profile/", "/profiles/", "/student/", "/students/")
        )
        if path_suggests_profile or looks_like_person_name(label):
            found.append((href, label))

        if len(found) >= MAX_PROFILE_LINKS_PER_PAGE:
            break

    return list(dict.fromkeys(found))


def write_csv(path, fields, rows):
    """Write rows to a UTF-8 CSV file."""
    with open(path, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=OUTPUT,
        help=f"email CSV output path (default: {OUTPUT})",
    )
    parser.add_argument(
        "--profiles-output",
        default=PROFILES_OUTPUT,
        help=f"profile fallback CSV path (default: {PROFILES_OUTPUT})",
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

    def get(url, allowed_hosts):
        nonlocal last_request_at

        wait = args.delay - (time.monotonic() - last_request_at)
        if wait > 0:
            time.sleep(wait)

        try:
            response = session.get(url, timeout=30, allow_redirects=True)
            last_request_at = time.monotonic()
            response.raise_for_status()

            if "text/html" not in response.headers.get(
                "Content-Type", ""
            ).lower():
                return None

            final_host = (urlsplit(response.url).hostname or "").lower().rstrip(".")
            if not (
                is_unm_host(final_host)
                or final_host in allowed_hosts
            ):
                LOG.warning("Skipping redirect to unapproved host: %s", response.url)
                return None

            return response
        except requests.RequestException as error:
            LOG.warning("Skipping %s: %s", url, error)
            last_request_at = time.monotonic()
            return None

    # Queue entries: URL, stage, department, expected profile name, source page.
    queue = deque(
        [(DIRECTORY_URL, STAGE_PROGRAM, "UNM Graduate Studies", "", "")]
    )
    visited = set()
    email_records = {}
    profile_records = {}
    pages_fetched = 0

    while queue and pages_fetched < args.max_pages:
        url, stage, department, expected_name, source_page = queue.popleft()
        if stage not in VALID_STAGES:
            LOG.warning("Skipping unknown stage %r for %s", stage, url)
            continue

        # Each department gets its own approved external program-site host.
        program_host = (urlsplit(url).hostname or "").lower().rstrip(".")
        allowed_hosts = set()
        if program_host and not is_unm_host(program_host):
            allowed_hosts.add(program_host)

        visit_key = (url, stage, department.casefold())
        if visit_key in visited:
            continue
        visited.add(visit_key)

        response = get(url, allowed_hosts)
        if response is None:
            continue
        pages_fetched += 1

        final_url = response.url
        soup = BeautifulSoup(response.content, "html.parser")
        LOG.info("Stage %s: %s", stage, final_url)

        def enqueue(target_url, target_stage, target_department=department,
                    target_name="", referring_page=final_url):
            """Queue a link only when the stage transition is allowed."""
            if target_stage not in ALLOWED_NEXT_STAGES[stage]:
                return
            queue.append(
                (
                    target_url,
                    target_stage,
                    target_department,
                    target_name,
                    referring_page,
                )
            )

        if stage == STAGE_PROGRAM:
            for program_name, program_url in directory_program_links(
                soup, final_url
            ):
                enqueue(
                    program_url,
                    STAGE_PROGRAM_GSCHOOL,
                    target_department=program_name,
                )
            continue

        if stage == STAGE_PROGRAM_GSCHOOL:
            # The graduate-school profile should contain an explicit
            # "click here to visit" link to the department/program website.
            for anchor in soup.find_all("a", href=True):
                label = " ".join(anchor.get_text(" ", strip=True).split())
                if PROGRAM_GSCHOOL_HINT not in label.casefold():
                    continue

                program_url = normalize_http_url(anchor.get("href", ""), final_url)
                if not program_url or is_event_url(program_url):
                    continue

                # Only this explicitly selected program-site host is added to
                # the allowlist for subsequent pages in this department crawl.
                host = (urlsplit(program_url).hostname or "").lower().rstrip(".")
                if host and not is_unm_host(host):
                    allowed_hosts.add(host)

                enqueue(program_url, STAGE_PROGRAM_PROFILE)
            continue

        if stage == STAGE_PROGRAM_PROFILE:
            people_links = []
            about_links = []

            for anchor in soup.find_all("a", href=True):
                href, label, _ = link_parts(anchor, final_url, allowed_hosts)
                if not href or is_event_url(href):
                    continue

                if PEOPLE_HINT in label.casefold():
                    people_links.append(href)
                elif has_hint(label, ABOUT_HINTS):
                    about_links.append(href)

            # Prefer People; use About Us only when no People link was found.
            selected = (
                (STAGE_PEOPLE, people_links)
                if people_links
                else (STAGE_ABOUT, about_links)
            )
            target_stage, links = selected
            for next_url in dict.fromkeys(links):
                enqueue(next_url, target_stage)
            continue

        if stage == STAGE_PEOPLE:
            for anchor in soup.find_all("a", href=True):
                href, label, _ = link_parts(anchor, final_url, allowed_hosts)
                if (
                    href
                    and not is_event_url(href)
                    and has_hint(label, GRADUATE_HINTS)
                ):
                    enqueue(href, STAGE_GRADUATE)
            continue

        if stage == STAGE_ABOUT:
            graduate_links = []
            people_links = []

            for anchor in soup.find_all("a", href=True):
                href, label, _ = link_parts(anchor, final_url, allowed_hosts)
                if not href or is_event_url(href):
                    continue
                if has_hint(label, GRADUATE_HINTS):
                    graduate_links.append(href)
                if PEOPLE_HINT in label.casefold():
                    people_links.append(href)

            # If a Graduate link exists, prefer it. Otherwise continue via People.
            selected_stage, links = (
                (STAGE_GRADUATE, graduate_links)
                if graduate_links
                else (STAGE_PEOPLE, people_links)
            )
            for next_url in dict.fromkeys(links):
                enqueue(next_url, selected_stage)
            continue

        if stage == STAGE_GRADUATE:
            records = extract_mailtos(soup, final_url, department)
            if records:
                for record in records:
                    key = (record["email"].casefold(), record["source"])
                    email_records[key] = record
                # As in the protocol, use the listing's mailto links when present.
                continue

            for profile_url, name in profile_links(
                soup, final_url, allowed_hosts
            ):
                enqueue(
                    profile_url,
                    STAGE_GRAD_PROFILE,
                    target_name=name,
                    referring_page=final_url,
                )
            continue

        if stage == STAGE_GRAD_PROFILE:
            records = extract_mailtos(soup, final_url, department)
            for record in records:
                key = (record["email"].casefold(), record["source"])
                email_records[key] = record

            name = profile_name(soup, expected_name)
            profile_records[final_url] = {
                "name": name,
                "department": department,
                "position": "Graduate Student",
                "profile_url": final_url,
                "description": profile_description(soup),
                "source": source_page,
            }

    email_rows = sorted(
        email_records.values(),
        key=lambda row: (
            row["department"].casefold(),
            row["name"].casefold(),
            row["email"].casefold(),
        ),
    )
    write_csv(args.output, EMAIL_FIELDS, email_rows)

    if not email_rows:
        profile_rows = sorted(
            profile_records.values(),
            key=lambda row: (
                row["department"].casefold(),
                row["name"].casefold(),
                row["profile_url"].casefold(),
            ),
        )
        write_csv(args.profiles_output, PROFILE_FIELDS, profile_rows)
        LOG.info(
            "No mailto links found; wrote %d student profiles to %s",
            len(profile_rows),
            args.profiles_output,
        )

    LOG.info(
        "Fetched %d pages; found %d unique email/source pairs; saved %s",
        pages_fetched,
        len(email_rows),
        args.output,
    )


if __name__ == "__main__":
    main()
