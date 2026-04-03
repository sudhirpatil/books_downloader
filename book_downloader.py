#!/usr/bin/env python3
"""
Book Downloader
Searches Anna's Archive and downloads books interactively.
Uses Playwright (real Chrome) to bypass DDoS-Guard on slow download pages.
"""

import re
import sys
import shutil
import tempfile
import argparse
import time
from pathlib import Path
from urllib.parse import urljoin, urlencode, unquote

try:
    import requests
    from bs4 import BeautifulSoup
    from tqdm import tqdm
except ImportError as e:
    print(f"Missing dependency: {e}")
    print("Run: pip install requests beautifulsoup4 tqdm playwright")
    sys.exit(1)

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MIRRORS = [
    "https://annas-archive.gl",
    "https://annas-archive.pk",
    "https://annas-archive.gd",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "keep-alive",
}

# macOS Chrome profile location — used to reuse solved DDoS-Guard cookies
CHROME_PROFILE = Path.home() / "Library/Application Support/Google/Chrome/Default"

# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def get_working_mirror(session: requests.Session) -> str | None:
    for mirror in MIRRORS:
        try:
            resp = session.get(mirror, timeout=10, allow_redirects=True)
            if resp.status_code == 200:
                print(f"  Mirror: {mirror}")
                return mirror
        except requests.RequestException:
            continue
    return None


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def search_books(
    session: requests.Session,
    base_url: str,
    query: str,
    ext: str = "",
    lang: str = "en",
    limit: int = 20,
) -> list[dict]:
    params = {"q": query, "lang": lang, "ext": ext, "content": "", "src": ""}
    url = f"{base_url}/search?" + urlencode(params)
    try:
        resp = session.get(url, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  Search failed: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    results = []
    rows = soup.select("div.flex.pt-3.pb-3.border-b")

    for row in rows:
        # Two /md5/ links per row: [0]=cover image, [1]=title link
        md5_links = row.find_all("a", href=re.compile(r"^/md5/"))
        a_tag = next((a for a in md5_links if a.get_text(strip=True)), None)
        if not a_tag:
            continue
        md5 = a_tag["href"].split("/md5/")[-1].split("?")[0].strip()
        if not md5:
            continue

        title = a_tag.get_text(strip=True)
        author_tag = row.find("a", href=re.compile(r"^/search\?q="))
        author = author_tag.get_text(strip=True) if author_tag else "Unknown"
        search_links = row.find_all("a", href=re.compile(r"^/search\?q="))
        publisher_text = search_links[1].get_text(strip=True) if len(search_links) > 1 else ""
        all_text = list(row.stripped_strings)
        meta = next(
            (t for t in all_text if "·" in t and re.search(r"\d+(\.\d+)?(KB|MB|GB)", t, re.I)), ""
        )
        fmt = _extract_format(meta)

        # Client-side filters — Anna's Archive doesn't strictly enforce these server-side
        if ext and fmt.lower() != ext.lower():
            continue
        if lang and _extract_language(meta).lower() != lang.lower():
            continue

        results.append({
            "title": title,
            "author": author,
            "publisher": publisher_text,
            "format": fmt,
            "size": _extract_size(meta),
            "year": _extract_year(meta) or _extract_year(publisher_text),
            "language": _extract_language(meta),
            "downloads": _fetch_download_count(session, base_url, md5),
            "md5": md5,
            "url": urljoin(base_url, a_tag["href"]),
        })
        if len(results) >= limit:
            break

    # Sort by downloads descending, then year descending
    def sort_key(r: dict) -> tuple:
        dl = r["downloads"]
        try:
            dl_val = float(dl.rstrip("KkMm")) * (1_000_000 if dl.endswith(("M", "m")) else 1_000 if dl.endswith(("K", "k")) else 1)
        except (ValueError, AttributeError):
            dl_val = 0
        try:
            yr_val = int(r["year"])
        except (ValueError, TypeError):
            yr_val = 0
        return (-dl_val, -yr_val)

    results.sort(key=sort_key)
    return results


def _fetch_download_count(session: requests.Session, base_url: str, md5: str) -> str:
    """Call the /dyn/md5/inline_info/ API for the real download count."""
    try:
        r = session.get(
            f"{base_url}/dyn/md5/inline_info/{md5}",
            headers={"Accept": "text/css"},  # required by site
            timeout=5,
        )
        if r.status_code == 200:
            data = r.json()
            val = int(data.get("downloads_total", 0))
            if val >= 1_000_000:
                return f"{val/1_000_000:.1f}M"
            if val >= 1_000:
                return f"{val/1_000:.0f}K"
            return str(val)
    except Exception:
        pass
    return "?"


def _extract_format(text: str) -> str:
    for fmt in ["epub", "pdf", "mobi", "azw3", "djvu", "fb2", "cbz", "cbr"]:
        if fmt in text.lower():
            return fmt.upper()
    return "?"


def _extract_size(text: str) -> str:
    m = re.search(r"(\d+(?:\.\d+)?\s*(?:KB|MB|GB))", text, re.IGNORECASE)
    return m.group(1) if m else "?"


def _extract_year(text: str) -> str:
    m = re.search(r"\b(19|20)\d{2}\b", text)
    return m.group(0) if m else "?"


def _extract_language(text: str) -> str:
    m = re.search(r"\[([a-z]{2,3})\]", text)
    return m.group(1).upper() if m else "?"


# ---------------------------------------------------------------------------
# Slow-download links from md5 detail page
# ---------------------------------------------------------------------------


def get_slow_download_links(
    session: requests.Session, base_url: str, md5: str
) -> list[str]:
    """Return /slow_download/... hrefs from the book's detail page."""
    try:
        resp = session.get(f"{base_url}/md5/{md5}", timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  Could not fetch detail page: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    links = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=re.compile(r"^/slow_download/")):
        href = a["href"]
        if href not in seen:
            seen.add(href)
            links.append(urljoin(base_url, href))
    return links


# ---------------------------------------------------------------------------
# Playwright browser helper — resolves DDoS-Guard, waits for "Download now"
# ---------------------------------------------------------------------------


def _make_browser_profile() -> tuple[object, Path]:
    """
    Copy just the cookies from the user's Chrome profile into a temp dir.
    Returns (tmp_dir_path_str, tmp_dir_path) — caller must clean up.
    """
    tmp = Path(tempfile.mkdtemp(prefix="aa_dl_"))
    default_dst = tmp / "Default"
    default_dst.mkdir(parents=True)

    if CHROME_PROFILE.exists():
        for item in ["Cookies", "Local Storage", "Extension Cookies", "Preferences"]:
            src = CHROME_PROFILE / item
            dst = default_dst / item
            try:
                if src.is_file():
                    shutil.copy2(src, dst)
                elif src.is_dir():
                    shutil.copytree(src, dst)
            except Exception:
                pass
    return tmp


def resolve_slow_download(slow_url: str, timeout_s: int = 120) -> str | None:
    """
    Open a slow_download URL in a headless-ish Playwright Chrome, pass the
    DDoS-Guard JS challenge (using copied real-browser cookies), then wait
    for the "Download now" link to appear and return its href.

    Returns None if the link does not appear within timeout_s seconds.
    """
    if not PLAYWRIGHT_AVAILABLE:
        print("  Playwright not installed — run: pip install playwright && playwright install chromium")
        return None

    tmp_profile = _make_browser_profile()
    result_url = None

    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=str(tmp_profile),
                headless=False,       # visible window — needed to pass DDoS-Guard
                channel="chrome",     # use the user's installed Chrome for authenticity
                args=["--disable-blink-features=AutomationControlled"],
                viewport={"width": 1280, "height": 800},
            )
            page = ctx.new_page()

            # Navigate to the slow_download page
            page.goto(slow_url, wait_until="domcontentloaded", timeout=30_000)

            def _is_ddos_page() -> bool:
                try:
                    return "DDoS" in page.title() or "Guard" in page.title()
                except Exception:
                    return False  # navigation in progress — assume resolving

            # Phase 1: wait for DDoS-Guard challenge to auto-resolve (up to 20s)
            ddos_deadline = time.time() + 20
            while time.time() < ddos_deadline:
                if not _is_ddos_page():
                    break
                time.sleep(1)

            if _is_ddos_page():
                print("  DDoS-Guard challenge did not resolve automatically.")
                print("  Please complete the check in the browser window that opened.")
                ddos_deadline2 = time.time() + 60
                while time.time() < ddos_deadline2:
                    if not _is_ddos_page():
                        break
                    time.sleep(2)

            if _is_ddos_page():
                print("  Could not pass DDoS-Guard. Skipping this source.")
                ctx.close()
                return None

            # Phase 2: wait for "Download now" link to appear (countdown + JS).
            # The real download link sits inside a parent with class "text-xl font-bold".
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                try:
                    # Primary: look for the bold "📚 Download now" anchor
                    candidates = page.eval_on_selector_all(
                        "a[href]",
                        """els => els
                            .map(e => ({
                                href: e.href,
                                text: e.textContent.trim(),
                                parentCls: e.parentElement ? e.parentElement.className : ''
                            }))
                            .filter(l =>
                                l.href.startsWith('http') &&
                                !l.href.includes('annas-archive') &&
                                (
                                    l.parentCls.includes('text-xl') ||
                                    l.parentCls.includes('font-bold')
                                ) &&
                                (
                                    l.text.toLowerCase().includes('download') ||
                                    l.text.toLowerCase().includes('get')
                                )
                            )
                        """,
                    )
                    if candidates:
                        result_url = candidates[0]["href"]
                        break

                    # Fallback: any external link whose text is exactly "Download now"
                    fallback = page.eval_on_selector_all(
                        "a[href]",
                        """els => els
                            .map(e => ({href: e.href, text: e.textContent.trim()}))
                            .filter(l =>
                                l.href.startsWith('http') &&
                                !l.href.includes('annas-archive') &&
                                /download\\s*now/i.test(l.text)
                            )
                        """,
                    )
                    if fallback:
                        result_url = fallback[0]["href"]
                        break
                except Exception:
                    pass
                time.sleep(2)

            ctx.close()
    finally:
        shutil.rmtree(tmp_profile, ignore_errors=True)

    return result_url


def _looks_like_file_url(url: str) -> bool:
    return bool(re.search(r"\.(pdf|epub|mobi|azw3|djvu|fb2)(\?|$)", url, re.I))


# ---------------------------------------------------------------------------
# File download
# ---------------------------------------------------------------------------


def download_file(
    session: requests.Session,
    url: str,
    dest_dir: Path,
    suggested_name: str = "",
) -> Path | None:
    try:
        resp = session.get(url, stream=True, timeout=60, allow_redirects=True)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  Download failed: {e}")
        return None

    # Filename from Content-Disposition, then URL, then suggestion
    filename = ""
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r'filename[^;=\n]*=\s*["\']?([^"\';\n]+)', cd)
    if m:
        filename = m.group(1).strip().strip('"\'')
    if not filename:
        url_path = resp.url.split("?")[0]
        filename = unquote(url_path.rstrip("/").split("/")[-1])
    # Always prefer the clean suggested name (title-based) over server filenames
    # which are often long, URL-encoded, or CID hashes.
    if suggested_name:
        filename = suggested_name
    elif not filename or re.fullmatch(r"[A-Za-z0-9]{40,}", filename) or ".ipfs." in filename:
        filename = "book"

    filename = _sanitize(filename)
    dest_path = _unique_path(dest_dir / filename)
    total = int(resp.headers.get("Content-Length", 0))

    print(f"  Saving → {dest_path}")
    with open(dest_path, "wb") as f, tqdm(
        total=total, unit="B", unit_scale=True, unit_divisor=1024,
        desc=filename[:45], disable=(total == 0),
    ) as bar:
        for chunk in resp.iter_content(8192):
            if chunk:
                f.write(chunk)
                bar.update(len(chunk))

    if dest_path.stat().st_size < 5_000:
        print("  Warning: downloaded file is very small — may not be valid.")
    return dest_path


def _sanitize(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    i = 1
    while True:
        candidate = path.parent / f"{path.stem}_{i}{path.suffix}"
        if not candidate.exists():
            return candidate
        i += 1


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------


def display_results(results: list[dict]) -> None:
    W = 85
    print(f"\n{'─' * W}")
    print(
        f"  {'#':>2}  {'Title':<32} {'Author':<18}"
        f"  {'Fmt':>5}  {'Size':>7}  {'Year'}  {'Lang':>4}  {'DLs':>6}"
    )
    print(f"{'─' * W}")
    for i, r in enumerate(results, 1):
        title  = (r["title"][:30]  + "…") if len(r["title"])  > 31 else r["title"]
        author = (r["author"][:16] + "…") if len(r["author"]) > 17 else r["author"]
        print(
            f"  {i:>2}.  {title:<32} {author:<18}"
            f"  {r['format']:>5}  {r['size']:>7}  {r['year']:<4}  "
            f"{r['language']:>4}  {r['downloads']:>6}"
        )
    print(f"{'─' * W}")


def prompt_int(prompt: str, lo: int, hi: int) -> int | None:
    while True:
        raw = input(prompt).strip()
        if raw.lower() in ("q", "quit", "exit"):
            return None
        try:
            n = int(raw)
            if lo <= n <= hi:
                return n
        except ValueError:
            pass
        print(f"  Enter {lo}–{hi} or 'q' to quit.")


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------


def run(args) -> None:
    session = make_session()
    dest_dir = Path(args.output).expanduser().resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    # 1. Mirror
    print("\nConnecting to Anna's Archive...")
    base_url = get_working_mirror(session)
    if not base_url:
        print("Error: no mirrors reachable.")
        sys.exit(1)

    # 2. Query
    query = args.query or input("\nBook title / author: ").strip()
    if not query:
        sys.exit(0)

    # 3. Search
    print(f'\nSearching for "{query}"...')
    results = search_books(session, base_url, query, ext=args.format, lang=args.lang)
    if not results:
        print("No results found.")
        sys.exit(0)
    print(f"Found {len(results)} result(s).")

    # 4. Display & pick
    display_results(results)

    if args.auto:
        book = results[0]
        print(f"\nAuto-selecting #1 (highest downloads).")
    else:
        idx = prompt_int("\nSelect a book number (or 'q' to quit): ", 1, len(results))
        if idx is None:
            sys.exit(0)
        book = results[idx - 1]

    print(f'\n  Title     : {book["title"]}')
    print(f'  Author    : {book["author"]}')
    print(f'  Publisher : {book["publisher"]}')
    print(f'  Format    : {book["format"]}  |  Size: {book["size"]}  |  Year: {book["year"]}  |  Lang: {book["language"]}')
    print(f'  Downloads : {book["downloads"]}')

    # 5. Confirm (only in manual mode)
    if not args.auto:
        if input("\nDownload this book? [y/N]: ").strip().lower() != "y":
            print("Cancelled.")
            sys.exit(0)

    # 6. Get slow download links from detail page
    print("\nFetching download links...")
    slow_links = get_slow_download_links(session, base_url, book["md5"])
    if not slow_links:
        print("No slow download links found.")
        print(f"Open manually: {book['url']}")
        sys.exit(1)

    print(f"Found {len(slow_links)} slow download source(s).")

    # 7. Try each slow download link in order
    ext = book["format"].lower() if book["format"] != "?" else ""
    safe_title = _sanitize(book["title"])[:60]
    suggested = f"{safe_title}.{ext}" if ext else safe_title
    saved = None

    for i, slow_url in enumerate(slow_links, 1):
        print(f"\n[{i}/{len(slow_links)}] Opening slow download page...")
        print(f"  {slow_url}")
        print("  Waiting for 'Download now' link (a browser window will open briefly)...")

        dl_url = resolve_slow_download(slow_url, timeout_s=90)

        if not dl_url:
            print("  'Download now' link did not appear. Trying next source...")
            continue

        print(f"  Got download URL: {dl_url[:80]}")
        saved = download_file(session, dl_url, dest_dir, suggested_name=suggested)
        if saved:
            break
        print("  Download failed. Trying next source...")

    if saved:
        print(f"\nDone! Saved to: {saved}")
    else:
        print("\nAll sources failed. Open manually:")
        print(f"  {book['url']}")


def main():
    parser = argparse.ArgumentParser(
        description="Search Anna's Archive and download a book interactively."
    )
    parser.add_argument("query", nargs="?", default=None,
                        help="Book title or author (prompted if omitted)")
    parser.add_argument("-f", "--format", default="", metavar="FMT",
                        help="Format filter: epub, pdf, mobi … (default: any)")
    parser.add_argument("-l", "--lang", default="en", metavar="LANG",
                        help="Language filter (default: en)")
    parser.add_argument("-o", "--output", default="~/Books", metavar="DIR",
                        help="Output directory (default: ~/Books)")
    parser.add_argument("-a", "--auto", action="store_true",
                        help="Auto-select top result and download without prompts (default: manual)")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
