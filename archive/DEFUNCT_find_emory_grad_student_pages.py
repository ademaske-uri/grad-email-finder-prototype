#!/usr/bin/env python3
"""Find Emory-hosted pages whose visible text contains all requested terms.

Starts at Emory's public homepage, follows links within emory.edu and its
subdomains, and also checks sitemap URLs advertised by each site's robots.txt.
The crawler is intentionally sequential, rate-limited, and robots.txt-aware.
"""

import argparse
import csv
import logging
import time
import xml.etree.ElementTree as ET
from collections import deque
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

START_URL = "https://www.emory.edu/"
USER_AGENT = "EmoryGraduateStudentPageFinder/1.0 (polite public-page research crawler)"
TERMS = ("emory.edu", "graduate", "student")
LOG = logging.getLogger("emory_page_finder")


def is_emory_host(hostname):
    """Allow the root domain and true subdomains, not lookalike domains."""
    hostname = (hostname or "").lower().rstrip(".")
    return hostname == "emory.edu" or hostname.endswith(".emory.edu")


def normalize_url(url):
    """Drop fragments and normalize a URL for queue/deduplication."""
    url, _fragment = urldefrag(url)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not is_emory_host(parts.hostname):
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def sitemap_locations(xml_text):
    """Return <loc> URLs from either a sitemap or sitemap index."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    return [element.text.strip() for element in root.iter() if element.tag.endswith("}loc") and element.text]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-pages", type=int, default=500,
                        help="maximum HTML pages to fetch (default: 500)")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="minimum seconds between requests (default: 1.0)")
    parser.add_argument("--output", default="emory-graduate-student-pages.csv",
                        help="CSV output path")
    args = parser.parse_args()
    if args.max_pages < 1 or args.delay < 0:
        parser.error("--max-pages must be positive and --delay cannot be negative")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    queue = deque([START_URL])
    queued = {START_URL}
    visited = set()
    robots_cache = {}
    sitemap_queue = deque()
    last_request_at = 0.0

    def get(url):
        """Perform a throttled request and return its response, or None on error."""
        nonlocal last_request_at
        wait = args.delay - (time.monotonic() - last_request_at)
        if wait > 0:
            time.sleep(wait)
        try:
            response = session.get(url, timeout=20, allow_redirects=True)
            last_request_at = time.monotonic()
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            last_request_at = time.monotonic()
            LOG.warning("Skipping %s (%s)", url, error)
            return None

    def robots_for(url):
        """Load and cache robots.txt policy for a page's host."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in robots_cache:
            robots_url = f"{origin}/robots.txt"
            response = get(robots_url)
            robot = RobotFileParser(robots_url)
            if response is None or response.status_code == 404:
                # No published rules were retrievable; do not infer restrictions.
                robot.parse(["User-agent: *", "Allow: /"])
            else:
                robot.parse(response.text.splitlines())
                for sitemap in robot.site_maps() or []:
                    if normalize_url(sitemap):
                        sitemap_queue.append(sitemap)
            robots_cache[origin] = robot
        return robots_cache[origin]

    results = {}
    pages_fetched = 0
    while (queue or sitemap_queue) and pages_fetched < args.max_pages:
        if sitemap_queue:
            candidate = sitemap_queue.popleft()
            # Sitemaps can index other sitemaps; URLs discovered below join the page queue.
            if candidate in visited:
                continue
            visited.add(candidate)
            robot = robots_for(candidate)
            if not robot.can_fetch(USER_AGENT, candidate):
                continue
            response = get(candidate)
            if response is None:
                continue
            locations = sitemap_locations(response.text)
            if locations:
                for location in locations:
                    normalized = normalize_url(urljoin(candidate, location))
                    if normalized and normalized not in queued and normalized not in visited:
                        # XML sitemap locations are candidates for pages or nested sitemaps.
                        if normalized.lower().endswith((".xml", ".xml.gz")):
                            sitemap_queue.append(normalized)
                        else:
                            queue.append(normalized)
                        queued.add(normalized)
            continue

        url = normalize_url(queue.popleft())
        if not url or url in visited:
            continue
        visited.add(url)
        if not robots_for(url).can_fetch(USER_AGENT, url):
            LOG.info("robots.txt disallows %s", url)
            continue

        response = get(url)
        if response is None:
            continue
        final_url = normalize_url(response.url)
        if not final_url:
            LOG.info("Skipping redirect outside emory.edu: %s", response.url)
            continue
        if "text/html" not in response.headers.get("Content-Type", "").lower():
            continue

        pages_fetched += 1
        soup = BeautifulSoup(response.content, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        text = soup.get_text(" ", strip=True).casefold()
        if all(term in text for term in TERMS):
            results[final_url] = {"url": final_url, "title": title}
            LOG.info("Match: %s", final_url)

        for anchor in soup.find_all("a", href=True):
            next_url = normalize_url(urljoin(final_url, anchor["href"]))
            if next_url and next_url not in queued and next_url not in visited:
                queue.append(next_url)
                queued.add(next_url)

    with open(args.output, "w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=("url", "title"))
        writer.writeheader()
        writer.writerows(sorted(results.values(), key=lambda row: row["url"]))

    LOG.info("Fetched %d HTML pages; found %d matches; saved %s",
             pages_fetched, len(results), args.output)
    if queue or sitemap_queue:
        LOG.info("Stopped at --max-pages; run again with a higher limit for broader coverage")


if __name__ == "__main__":
    main()
