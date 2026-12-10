"""Find Graduate links and check whether each linked page has mailto links."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
INPUT_CSV = REPOSITORY_ROOT / "nm-graduate-program-links.csv"
OUTPUT = REPOSITORY_ROOT / "nm-graduate-student-links.csv"

FIELDS = ("source", "graduate", "has_mailto")
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def make_session():
    """Create a requests session with retries for temporary connection errors."""
    retry = Retry(
        total=3,
        connect=3,
        read=2,
        status=3,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def load_start_urls():
    """Load unique starting URLs from the input CSV."""
    if not INPUT_CSV.is_file():
        raise FileNotFoundError(f"Input CSV not found: {INPUT_CSV}")

    urls = []
    seen = set()

    with INPUT_CSV.open(newline="", encoding="utf-8") as csv_file:
        for row in csv.DictReader(csv_file):
            # The prior crawler writes "program"; "url" is supported as a fallback.
            url = (row.get("program") or "").strip()
            if url and url not in seen:
                urls.append(url)
                seen.add(url)

    LOG.info("Loaded %d starting URLs from %s", len(urls), INPUT_CSV)
    return urls


def fetch_soup(url):
    """Fetch a page and return its final URL and parsed HTML, or None on failure."""
    try:
        with make_session() as session:
            response = session.get(
                url,
                timeout=(10, 30),
                headers={"User-Agent": "NM directory research scraper"},
            )
            response.raise_for_status()
        return response.url, BeautifulSoup(response.text, "html.parser")
    except requests.exceptions.RequestException:
        LOG.exception("Could not fetch %s", url)
        return None


def normalized_text(anchor):
    return " ".join(anchor.get_text(" ", strip=True).split()).casefold()


def find_graduate_link(start_url):
    """Find Graduate or Students links in About/People dropdowns and pages."""
    pending = [start_url]
    visited = set()
    target_labels = {"graduate", "students", "grad students", "graduate students"}
    menu_labels = {"about", "people"}

    while pending:
        page_url = pending.pop(0)
        if page_url in visited:
            continue
        visited.add(page_url)

        fetched = fetch_soup(page_url)
        if not fetched:
            continue

        final_url, soup = fetched
        visited.add(final_url)

        for menu_anchor in soup.find_all("a", href=True):
            if normalized_text(menu_anchor) not in menu_labels:
                continue

            # Search only dropdown lists belonging to this About/People item.
            menu_item = menu_anchor.find_parent("li")
            if menu_item:
                dropdowns = menu_item.find_all("ul", class_="dropdown-menu")
                for dropdown in dropdowns:
                    for anchor in dropdown.find_all("a", href=True):
                        if normalized_text(anchor) in target_labels:
                            href = anchor["href"].strip()
                            if href:
                                return urljoin(final_url, href)

            # Also visit the About/People page when its link has a destination.
            menu_href = menu_anchor["href"].strip()
            if menu_href:
                linked_url = urljoin(final_url, menu_href)
                if linked_url not in visited:
                    pending.append(linked_url)

    return None


def page_has_mailto(url):
    """Return Yes if the page has at least three mailto links."""
    fetched = fetch_soup(url)
    if not fetched:
        return "Unknown"

    _, soup = fetched
    mailto_count = sum(
        anchor["href"].strip().lower().startswith("mailto:")
        for anchor in soup.find_all("a", href=True)
    )
    return "Yes" if mailto_count >= 3 else "No"


def scrape_start_page(source_url):
    """Find one Graduate link and check its page for mailto links."""
    graduate_url = find_graduate_link(source_url)

    if not graduate_url:
        LOG.info("No Graduate link found from %s", source_url)
        return {
            "source": source_url,
            "graduate": "",
            "has_mailto": "Not found",
        }

    result = {
        "source": source_url,
        "graduate": graduate_url,
        "has_mailto": page_has_mailto(graduate_url),
    }
    LOG.info(
        "Graduate page from %s: %s (mailto: %s)",
        source_url,
        graduate_url,
        result["has_mailto"],
    )
    return result


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    start_urls = load_start_urls()
    records = []

    if start_urls:
        with ThreadPoolExecutor(
            max_workers=min(MAX_WORKERS, len(start_urls))
        ) as pool:
            futures = [
                pool.submit(scrape_start_page, url)
                for url in start_urls
            ]

            for future in as_completed(futures):
                try:
                    records.append(future.result())
                except Exception:
                    LOG.exception("A crawl task failed; continuing with remaining pages")

    rows = sorted(records, key=lambda row: row["source"])

    with OUTPUT.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Wrote %d records to %s", len(rows), OUTPUT)


if __name__ == "__main__":
    main()


if __name__ == "__main__":
    main()
