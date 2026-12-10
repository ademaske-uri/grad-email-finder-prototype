"""Collect the first 'Click here' link from each URL in the input CSV."""

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import requests
from bs4 import BeautifulSoup

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
INPUT_CSV = REPOSITORY_ROOT / "nm-graduate-programs.csv"
OUTPUT = REPOSITORY_ROOT / "nm-graduate-program-links.csv"

FIELDS = ("source", "program")
MAX_WORKERS = 8
LOG = logging.getLogger(__name__)


def load_directories():
    """Load unique crawl URLs from the input CSV's 'url' column."""
    if not INPUT_CSV.is_file():
        raise FileNotFoundError(f"Input CSV not found: {INPUT_CSV}")

    urls = []
    seen = set()

    with INPUT_CSV.open(newline="", encoding="utf-8") as csv_file:
        for row in csv.DictReader(csv_file):
            url = (row.get("url") or "").strip()
            if url and url not in seen:
                urls.append(url)
                seen.add(url)

    LOG.info("Loaded %d URLs from %s", len(urls), INPUT_CSV)
    return urls


def scrape_directory(url):
    """Return the first 'Click here' link, or skip the page if its request fails."""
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

    try:
        with requests.Session() as session:
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            response = session.get(
                url,
                timeout=(10, 30),
                headers={"User-Agent": "NM directory research scraper"},
            )
            response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        for anchor in soup.find_all("a", href=True):
            strong = anchor.find("strong")
            if not strong:
                continue

            label = " ".join(strong.get_text(" ", strip=True).split())
            if label.casefold() == "click here":
                program_url = urljoin(response.url, anchor["href"].strip())
                LOG.info("Found program link at %s: %s", response.url, program_url)
                return {
                    "source": response.url,
                    "program": program_url,
                }

        LOG.info("No 'Click here' link found at %s", response.url)
        return None

    except requests.exceptions.RequestException:
        LOG.exception("Could not fetch %s; skipping this page", url)
        return None


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    urls = load_directories()
    records = []

    if urls:
        with ThreadPoolExecutor(
            max_workers=min(MAX_WORKERS, len(urls))
        ) as pool:
            futures = [pool.submit(scrape_directory, url) for url in urls]

            for future in as_completed(futures):
                try:
                    record = future.result()
                except Exception:
                    LOG.exception("A crawl task failed; continuing with the remaining pages")
                    continue
            
                if record:
                    records.append(record)

    rows = sorted(records, key=lambda row: row["source"])

    with OUTPUT.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    LOG.info("Wrote %d records to %s", len(rows), OUTPUT)


if __name__ == "__main__":
    main()
