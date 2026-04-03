#!/usr/bin/env python3
"""
download_and_clean_books.py
Downloads a book from Anna's Archive then removes copyright text from it (PDF only).
Combines book_downloader.py and pdf_cleaner.py into a single workflow.
"""

import sys
import argparse
from pathlib import Path

# ── shared imports ────────────────────────────────────────────────────────────
try:
    import requests
    from bs4 import BeautifulSoup
    from tqdm import tqdm
    from playwright.sync_api import sync_playwright
except ImportError as e:
    print(f"Missing dependency: {e}")
    print("Run: pip install requests beautifulsoup4 tqdm playwright")
    sys.exit(1)

# ── import logic from sibling scripts ────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

from book_downloader import (
    make_session,
    get_working_mirror,
    search_books,
    get_slow_download_links,
    resolve_slow_download,
    download_file,
    display_results,
    prompt_int,
    _sanitize,
)

from pdf_cleaner import process_pdf


# ── combined workflow ─────────────────────────────────────────────────────────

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

    # 4. Select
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

    if not args.auto:
        if input("\nDownload this book? [y/N]: ").strip().lower() != "y":
            print("Cancelled.")
            sys.exit(0)

    # 5. Get slow download links
    print("\nFetching download links...")
    slow_links = get_slow_download_links(session, base_url, book["md5"])
    if not slow_links:
        print("No slow download links found.")
        print(f"Open manually: {book['url']}")
        sys.exit(1)
    print(f"Found {len(slow_links)} slow download source(s).")

    # 6. Download
    ext = book["format"].lower() if book["format"] != "?" else ""
    safe_title = _sanitize(book["title"])[:60]
    suggested = f"{safe_title}.{ext}" if ext else safe_title
    downloaded = None

    for i, slow_url in enumerate(slow_links, 1):
        print(f"\n[{i}/{len(slow_links)}] Opening slow download page...")
        print(f"  {slow_url}")
        print("  Waiting for 'Download now' link (a browser window will open briefly)...")

        dl_url = resolve_slow_download(slow_url, timeout_s=90)
        if not dl_url:
            print("  'Download now' link did not appear. Trying next source...")
            continue

        print(f"  Got download URL: {dl_url[:80]}")
        downloaded = download_file(session, dl_url, dest_dir, suggested_name=suggested)
        if downloaded:
            break
        print("  Download failed. Trying next source...")

    if not downloaded:
        print("\nAll sources failed. Open manually:")
        print(f"  {book['url']}")
        sys.exit(1)

    print(f"\nDownloaded: {downloaded}")

    # 7. Remove copyright (PDF only)
    if downloaded.suffix.lower() != ".pdf":
        print(f"\nSkipping copyright removal — not a PDF ({downloaded.suffix}).")
        print(f"Done! File saved to: {downloaded}")
        return

    print("\n── Removing copyright text ──────────────────────────────────────────")
    try:
        summary = process_pdf(
            input_path=str(downloaded),
            verbose=args.verbose,
        )
        cleaned = downloaded.parent / f"{downloaded.stem}_cleaned.pdf"
        print(f"\nCopyright removal: {summary['items_removed']} item(s) removed "
              f"across {summary['pages_affected']} page(s).")
        print(f"Done! Cleaned file saved to: {cleaned}")
    except Exception as e:
        print(f"\nCopyright removal failed: {e}")
        print(f"Original download still available at: {downloaded}")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Download a book from Anna's Archive and remove copyright text (PDF only)."
        )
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
                        help="Auto-select top result and download without prompts")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Print each removed copyright item")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
