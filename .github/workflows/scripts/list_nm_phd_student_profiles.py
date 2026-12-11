#!/usr/bin/env python3
"""Find UNM graduate-student profile links from CSV rows marked No.

Usage:
    python .github/workflows/scripts/list_nm_phd_student_profiles.py
    python .github/workflows/scripts/list_nm_phd_student_profiles.py \
        --input nm-graduate-student-links.csv \
        --output nm-graduate-student-profiles.csv
"""

import argparse
import csv
import io
import logging
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

USER_AGENT = "UNMGraduateStudentProfileFinder/1.0 (polite public-page research crawler)"
LOG = logging.getLogger(__name__)

DEFAULT_INPUT_URL = (
    "https://raw.githubusercontent.com/ademaske-uri/"
    "grad-email-finder-prototype/main/nm-graduate-student-links.csv"
)

SKIP_URL = "https://laii.unm.edu/people/students/index.html"
REPLACEMENT_URL = "https://laii.unm.edu/people/students/las-graduates/index.html"


def replace_skipped_url(url, base_url=None):
    """Replace the LAII general students index with its graduate index."""
    absolute, _ = urldefrag(urljoin(base_url or url, url))
    parts = urlsplit(absolute)

    if (
        (parts.hostname or "").lower() == "laii.unm.edu"
        and parts.path.rstrip("/") == urlsplit(SKIP_URL).path.rstrip("/")
    ):
        return REPLACEMENT_URL

    return absolute


def is_unm_profile_url(href, base_url):
    """Return a canonical matching UNM student-page URL, or None."""
    absolute, _ = urldefrag(urljoin(base_url, href))
    parts = urlsplit(absolute)
    hostname = (parts.hostname or "").lower()
    path = parts.path.lower()

    is_people_path = (
        path.startswith("/about-us/people/")
        or path.startswith("/people/")
        or path.startswith("/about/people/")
    )

    if (
        parts.scheme not in ("http", "https")
        or not (hostname == "unm.edu" or hostname.endswith(".unm.edu"))
        or not is_people_path
        or not path.endswith(".html")
        or not any(term in path for term in ("grad", "student"))
    ):
        return None

    return urlunsplit(("https", parts.netloc, parts.path, "", ""))


def read_input_csv(input_value, parser):
    """Read CSV text from an HTTP(S) URL or local file."""
    if input_value.startswith(("http://", "https://")):
        try:
            response = requests.get(input_value, timeout=30)
            response.raise_for_status()
        except requests.RequestException as error:
            parser.error(f"could not fetch input CSV {input_value}: {error}")

        return csv.DictReader(
            io.StringIO(response.content.decode("utf-8-sig"), newline="")
        )

    try:
        with open(input_value, encoding="utf-8-sig", newline="") as source:
            return csv.DictReader(io.StringIO(source.read(), newline=""))
    except OSError as error:
        parser.error(f"could not read input CSV {input_value}: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    repo_root = Path(__file__).resolve().parents[3]

    parser.add_argument(
        "--input",
        default=DEFAULT_INPUT_URL,
        help="Input CSV path or URL (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        default=repo_root / "nm-graduate-student-profiles.csv",
        help="CSV output path (default: %(default)s)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    reader = read_input_csv(str(args

