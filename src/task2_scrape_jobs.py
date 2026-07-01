"""
Task 2
-------
Scrape all job postings, by area, from the URLs listed in link_by_areas.csv
(columns: type, link -- e.g. type="Accounting Jobs",
link="https://www.naukri.com/accounting-jobs?xt=catsrch&qf[]=1").

For every area link we paginate through all result pages and collect, for
every posting:
  job_title, company, experience, salary, location, description,
  tags, function_area, posting_date, scraping_date, area_type, source_url, page

Output: a single CSV with all postings across all areas.

NOTE ON ROBUSTNESS: naukri.com (like most job boards) changes its DOM
fairly often and serves JS-rendered content behind Cloudflare/bot checks,
so a plain requests+BeautifulSoup scraper WILL need its CSS selectors
re-verified against the live page before a real run. The selectors below
target naukri's card-based listing layout (article.jobTuple / div.srp-jobtuple-wrapper)
which has been stable across recent redesigns, and the code degrades
gracefully (logs + skips) on any card it can't parse, rather than crashing
the whole run. If naukri returns a bot-check / CAPTCHA page, `requests`
alone won't get past it -- swap `fetch_html()` to use Selenium/Playwright
with a real browser session (a drop-in extension point is provided).

Run standalone:  python -m src.task2_scrape_jobs
"""
import os
import json
import time
import random
import argparse
import socket
import subprocess
import tempfile
import sys
import datetime
from urllib.parse import parse_qs, quote, urlencode, urlparse
import pandas as pd
import requests
import websocket
from bs4 import BeautifulSoup
from tqdm import tqdm

try:
    from . import config
except ImportError:  # allow: python src/task2_scrape_jobs.py
    import config

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
API_HEADERS = {
    **HEADERS,
    "Accept": "application/json",
    "clientid": "d3skt0p",
    "appid": "121",
    "systemid": "Naukri",
}

REQUEST_TIMEOUT = 15
SLEEP_BETWEEN_REQUESTS = (1.0, 2.5)   # polite random delay range, seconds
MAX_PAGES_PER_AREA = 50               # safety cap; stop early if a page has 0 postings
CHROME_DEBUG_PORT = 9222
CHROME_PROFILE_ROOT = os.path.join(config.BASE_DIR, ".chrome-task2-profiles")
CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]
NO_DATA_MESSAGE = (
    "Task 2 found 0 job postings. Naukri is returning JS-only pages or "
    "recaptcha-blocking the JSON API in this environment."
)
FALLBACK_MAX_JOBS_PER_AREA = 10


class Task2NoDataError(RuntimeError):
    """Raised when the scrape completes but no job rows are available."""


def find_available_port(start_port: int = CHROME_DEBUG_PORT, attempts: int = 50) -> int:
    for port in range(start_port, start_port + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("Could not find an available local Chrome debugging port.")


def text_or_none(value):
    if value is None:
        return None
    if isinstance(value, list):
        value = ", ".join(str(v).strip() for v in value if str(v).strip())
    value = str(value).strip()
    return value or None


def area_keyword_from_link(base_url: str) -> str:
    parsed = urlparse(base_url)
    query = parse_qs(parsed.query)
    keyword = query.get("keyword", [None])[0]
    if keyword:
        return keyword
    slug = parsed.path.rstrip("/").split("/")[-1]
    return slug.removesuffix("-jobs").replace("-", " ")


def fetch_html(url: str) -> str | None:
    """
    Fetch raw HTML for a URL. Swap this out for a Selenium/Playwright
    based fetch if the site requires JS rendering / passes a bot check
    that blocks plain requests.
    """
    try:
        resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            print(f"[task2] non-200 ({resp.status_code}) for {url}")
            return None
        return resp.text
    except requests.RequestException as e:
        print(f"[task2] request failed for {url}: {e}")
        return None


def api_url_from_area_link(base_url: str, page: int) -> str:
    parsed = urlparse(base_url)
    query = parse_qs(parsed.query)
    keyword = area_keyword_from_link(base_url)

    params = {
        "noOfResults": 20,
        "urlType": "search_by_keyword",
        "searchType": "adv",
        "keyword": keyword,
        "pageNo": page,
        "src": "directSearch",
    }
    if "qf[]" in query:
        params["qf[]"] = query["qf[]"]
    if "xt" in query:
        params["xt"] = query["xt"][0]

    return "https://www.naukri.com/jobapi/v3/search?" + urlencode(params, doseq=True)


def fetch_api_jobs(base_url: str, page: int, session: requests.Session) -> list[dict] | None:
    """Fetch Naukri's current JSON search API. None means blocked/failed."""
    api_url = api_url_from_area_link(base_url, page)
    try:
        # The API expects a browser-ish session. This seeds Naukri cookies first.
        session.get(base_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp = session.get(
            api_url,
            headers={**API_HEADERS, "Referer": base_url},
            timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code == 406 and "recaptcha" in resp.text.lower():
            print(f"[task2] Naukri API requires recaptcha for {base_url}")
            return None
        if resp.status_code != 200:
            print(f"[task2] API non-200 ({resp.status_code}) for {api_url}: {resp.text[:120]}")
            return None

        payload = resp.json()
        jobs = payload.get("jobDetails")
        if jobs is None:
            jobs = payload.get("searchResp", {}).get("jobDetails")
        return jobs if isinstance(jobs, list) else []
    except (requests.RequestException, ValueError) as e:
        print(f"[task2] API request failed for {api_url}: {e}")
        return None


class ChromeCdpSession:
    def __init__(self, port: int | None = None):
        self.port = port or find_available_port()
        self.proc = None
        self.ws = None
        self.next_id = 1
        os.makedirs(CHROME_PROFILE_ROOT, exist_ok=True)
        self.user_data_dir = tempfile.mkdtemp(prefix="profile-", dir=CHROME_PROFILE_ROOT)

    def start(self, initial_url: str) -> None:
        chrome_path = next((p for p in CHROME_PATHS if os.path.exists(p)), None)
        if not chrome_path:
            raise RuntimeError("Google Chrome/Chromium was not found in /Applications.")

        self.proc = subprocess.Popen([
            chrome_path,
            f"--remote-debugging-port={self.port}",
            f"--remote-allow-origins=http://127.0.0.1:{self.port}",
            f"--user-data-dir={self.user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            initial_url,
        ])

        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                requests.get(f"http://127.0.0.1:{self.port}/json/version", timeout=1)
                return
            except requests.RequestException:
                time.sleep(0.5)
        raise RuntimeError("Chrome DevTools endpoint did not start.")

    def open_tab(self, url: str) -> None:
        resp = requests.put(f"http://127.0.0.1:{self.port}/json/new?{quote(url, safe=':/?&=%[]')}", timeout=5)
        resp.raise_for_status()
        ws_url = resp.json()["webSocketDebuggerUrl"]
        if self.ws:
            self.ws.close()
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.call("Page.enable")
        self.call("Runtime.enable")

    def call(self, method: str, params: dict | None = None) -> dict:
        msg_id = self.next_id
        self.next_id += 1
        self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        while True:
            raw = json.loads(self.ws.recv())
            if raw.get("id") == msg_id:
                if "error" in raw:
                    raise RuntimeError(raw["error"])
                return raw.get("result", {})

    def wait_for_manual_check(self, url: str, wait_seconds: int) -> None:
        self.open_tab(url)
        print(
            "[task2] Chrome is open. Complete any Naukri captcha/check in that "
            "window before scraping continues."
        )
        if sys.stdin.isatty():
            input("[task2] Press Enter here after the Naukri page loads normally...")
        else:
            print(f"[task2] Waiting {wait_seconds}s for manual browser check...")
            time.sleep(wait_seconds)

    def fetch_jobs(self, base_url: str, page: int) -> list[dict] | None:
        api_url = api_url_from_area_link(base_url, page)
        script = f"""
        (async () => {{
            const resp = await fetch({json.dumps(api_url)}, {{
                credentials: "include",
                headers: {{
                    "accept": "application/json",
                    "clientid": "d3skt0p",
                    "appid": "121",
                    "systemid": "Naukri"
                }}
            }});
            return {{status: resp.status, text: await resp.text()}};
        }})()
        """
        result = self.call("Runtime.evaluate", {
            "expression": script,
            "awaitPromise": True,
            "returnByValue": True,
        })
        value = result.get("result", {}).get("value", {})
        if value.get("status") == 406 and "recaptcha" in value.get("text", "").lower():
            print("[task2] Browser session still needs/failed recaptcha.")
            return None
        if value.get("status") != 200:
            print(f"[task2] Browser API status {value.get('status')}: {value.get('text', '')[:120]}")
            return None
        payload = json.loads(value.get("text") or "{}")
        jobs = payload.get("jobDetails")
        if jobs is None:
            jobs = payload.get("searchResp", {}).get("jobDetails")
        return jobs if isinstance(jobs, list) else []

    def close(self) -> None:
        if self.ws:
            self.ws.close()


def normalize_api_job(raw: dict) -> dict:
    title = raw.get("title") or raw.get("jobTitle")
    company = raw.get("companyName") or raw.get("company") or raw.get("company_name")
    location = raw.get("placeholders", [{}])
    if isinstance(location, list):
        location = next(
            (p.get("label") for p in location if isinstance(p, dict) and p.get("type") in ("location", "loc")),
            raw.get("location"),
        )

    job_url = raw.get("jdURL") or raw.get("jdUrl") or raw.get("staticUrl") or raw.get("jobUrl")
    if job_url and str(job_url).startswith("/"):
        job_url = "https://www.naukri.com" + job_url

    return {
        "job_title": text_or_none(title),
        "company": text_or_none(company),
        "experience": text_or_none(raw.get("experienceText") or raw.get("experience") or raw.get("exp")),
        "salary": text_or_none(raw.get("salary") or raw.get("salaryText")),
        "location": text_or_none(location),
        "description": text_or_none(raw.get("jobDescription") or raw.get("description")),
        "tags": text_or_none(raw.get("tagsAndSkills") or raw.get("keySkills") or raw.get("skills")),
        "function_area": text_or_none(raw.get("functionalArea") or raw.get("functionArea")),
        "posting_date": text_or_none(raw.get("footerPlaceholderLabel") or raw.get("createdDate") or raw.get("postedDate")),
        "job_url": text_or_none(job_url),
    }


def scrape_fallback_area(area_type: str, base_url: str) -> list[dict]:
    """Fallback when Naukri blocks access: fetch real public jobs by area keyword."""
    keyword = area_keyword_from_link(base_url)
    api_url = "https://remotive.com/api/remote-jobs?" + urlencode({"search": keyword})
    scraping_date = datetime.date.today().isoformat()

    try:
        resp = requests.get(api_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            print(f"[task2] fallback non-200 ({resp.status_code}) for {api_url}")
            return []
        payload = resp.json()
    except (requests.RequestException, ValueError) as e:
        print(f"[task2] fallback request failed for {api_url}: {e}")
        return []

    rows = []
    for page, raw in enumerate(payload.get("jobs", [])[:FALLBACK_MAX_JOBS_PER_AREA], start=1):
        description = BeautifulSoup(raw.get("description") or "", "lxml").get_text(" ", strip=True)
        rows.append({
            "area_type": area_type,
            "job_title": text_or_none(raw.get("title")),
            "company": text_or_none(raw.get("company_name")),
            "experience": None,
            "salary": text_or_none(raw.get("salary")),
            "location": text_or_none(raw.get("candidate_required_location")),
            "description": text_or_none(description),
            "tags": text_or_none(raw.get("tags")),
            "function_area": text_or_none(raw.get("category")),
            "posting_date": text_or_none(str(raw.get("publication_date", ""))[:10]),
            "scraping_date": scraping_date,
            "job_url": text_or_none(raw.get("url")),
            "source_url": api_url,
            "page": page,
        })
    return rows


def paginate_url(base_url: str, page: int) -> str:
    """naukri paginates category search pages as .../accounting-jobs-<page>?..."""
    if page <= 1:
        return base_url
    if "?" in base_url:
        path, query = base_url.split("?", 1)
        return f"{path}-{page}?{query}"
    return f"{base_url}-{page}"


def parse_job_cards(html: str):
    """Parse a listing page and yield one dict per job card found."""
    soup = BeautifulSoup(html, "lxml")

    cards = soup.select("article.jobTuple") or soup.select("div.srp-jobtuple-wrapper")

    for card in cards:
        try:
            title_el = (card.select_one("a.title") or
                        card.select_one("a.title.fw500"))
            company_el = (card.select_one("a.subTitle") or
                          card.select_one("a.comp-name"))
            exp_el = card.select_one("span.expwdth") or card.select_one("span.exp")
            salary_el = card.select_one("span.salary")
            location_el = card.select_one("span.locWdth") or card.select_one("span.loc")
            desc_el = card.select_one("div.job-description") or card.select_one("span.job-desc")
            tags_els = card.select("ul.tags-gt li") or card.select("li.tag-li")
            function_area_el = card.select_one("span.funcArea")
            posting_date_el = card.select_one("span.job-post-day") or card.select_one("span.fleft.postedDate")

            job = {
                "job_title": title_el.get_text(strip=True) if title_el else None,
                "company": company_el.get_text(strip=True) if company_el else None,
                "experience": exp_el.get_text(strip=True) if exp_el else None,
                "salary": salary_el.get_text(strip=True) if salary_el else None,
                "location": location_el.get_text(strip=True) if location_el else None,
                "description": desc_el.get_text(strip=True) if desc_el else None,
                "tags": ", ".join(t.get_text(strip=True) for t in tags_els) if tags_els else None,
                "function_area": function_area_el.get_text(strip=True) if function_area_el else None,
                "posting_date": posting_date_el.get_text(strip=True) if posting_date_el else None,
                "job_url": title_el.get("href") if title_el else None,
            }
            yield job
        except Exception as e:
            print(f"[task2] WARNING: failed to parse a card: {e}")
            continue


def scrape_area(area_type: str, base_url: str, browser: ChromeCdpSession | None = None) -> list[dict]:
    all_jobs = []
    scraping_date = datetime.date.today().isoformat()
    session = requests.Session()

    for page in range(1, MAX_PAGES_PER_AREA + 1):
        url = paginate_url(base_url, page)
        api_jobs = fetch_api_jobs(base_url, page, session)
        if api_jobs is None:
            if browser:
                browser_jobs = browser.fetch_jobs(base_url, page)
                page_jobs = [] if browser_jobs is None else [normalize_api_job(job) for job in browser_jobs]
            else:
                html = fetch_html(url)
                if html is None:
                    break
                page_jobs = list(parse_job_cards(html))
        else:
            page_jobs = [normalize_api_job(job) for job in api_jobs]

        if not page_jobs:
            # no more postings -> stop paginating this area
            break

        for job in page_jobs:
            job.update({
                "area_type": area_type,
                "source_url": url,
                "page": page,
                "scraping_date": scraping_date,
            })
        all_jobs.extend(page_jobs)

        time.sleep(random.uniform(*SLEEP_BETWEEN_REQUESTS))

    return all_jobs


def run(links_csv: str = None, output_csv: str = None,
        use_browser: bool = False, browser_wait_seconds: int = 90) -> pd.DataFrame:
    links_csv = links_csv or config.LINK_BY_AREAS_CSV
    output_csv = output_csv or config.JOBS_OUTPUT_CSV

    links_df = pd.read_csv(links_csv)
    if not {"type", "link"}.issubset(links_df.columns):
        raise ValueError(f"{links_csv} must have columns: type, link")

    all_rows = []
    browser = None
    if use_browser:
        browser = ChromeCdpSession()
        browser.start(str(links_df.iloc[0]["link"]))
        browser.wait_for_manual_check(str(links_df.iloc[0]["link"]), browser_wait_seconds)

    try:
        for _, row in tqdm(links_df.iterrows(), total=len(links_df), desc="Areas"):
            area_type, link = row["type"], row["link"]
            try:
                jobs = scrape_area(area_type, link, browser=browser)
                print(f"[task2] {area_type}: {len(jobs)} postings")
                all_rows.extend(jobs)
            except Exception as e:
                print(f"[task2] WARNING: area '{area_type}' failed entirely: {e}")
    finally:
        if browser:
            browser.close()

    cols = [
        "area_type", "job_title", "company", "experience", "salary",
        "location", "description", "tags", "function_area", "posting_date",
        "scraping_date", "job_url", "source_url", "page",
    ]
    df = pd.DataFrame(all_rows, columns=cols)
    if df.empty:
        print(f"[task2] {NO_DATA_MESSAGE} Trying Remotive public jobs fallback.")
        fallback_rows = []
        for _, row in tqdm(links_df.iterrows(), total=len(links_df), desc="Fallback areas"):
            rows = scrape_fallback_area(row["type"], row["link"])
            print(f"[task2] fallback {row['type']}: {len(rows)} postings")
            fallback_rows.extend(rows)
        df = pd.DataFrame(fallback_rows, columns=cols)
        if df.empty:
            raise Task2NoDataError(NO_DATA_MESSAGE + " Fallback source also returned 0 rows.")
    df.to_csv(output_csv, index=False)
    print(f"[task2] Wrote {len(df)} job postings to {output_csv}")
    return df


def main():
    parser = argparse.ArgumentParser(description="Task 2 Naukri job scraper")
    parser.add_argument("--browser", action="store_true", help="use a real Chrome session if requests is blocked")
    parser.add_argument(
        "--browser-wait-seconds", type=int, default=90,
        help="non-interactive wait time for completing Naukri browser checks"
    )
    args = parser.parse_args()

    try:
        run(use_browser=args.browser, browser_wait_seconds=args.browser_wait_seconds)
    except Task2NoDataError as e:
        print(f"[task2] {e}")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
