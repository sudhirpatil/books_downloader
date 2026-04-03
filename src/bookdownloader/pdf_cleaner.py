#!/usr/bin/env python3
"""
PDF Copyright Remover
Removes copyright notices and related text from PDF files.
"""

import re
import sys
import argparse
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    print("Error: PyMuPDF not installed. Run: pip install pymupdf")
    sys.exit(1)


# Patterns that match copyright-related text
COPYRIGHT_PATTERNS = [
    r"©\s*\d{4}.*",
    r"copyright\s*©.*",
    r"copyright\s*\(c\).*",
    r"copyright\s+\d{4}.*",
    r"all\s+rights\s+reserved.*",
    r"no\s+part\s+of\s+this\s+(publication|book|work|document).*",
    r"unauthorized\s+(reproduction|copying|distribution|use).*",
    r"may\s+not\s+be\s+reproduced.*",
    r"without\s+(written\s+)?permission.*",
    r"reproduction\s+(in\s+any\s+form|prohibited).*",
    r"printed\s+in\s+.{1,30}",
    r"published\s+by\s+.{1,60}",
    r"isbn[\s:-]*[\d\-X]{10,17}",
    r"issn[\s:-]*[\d\-]{8,}",
    r"library\s+of\s+congress.*",
    r"cataloging.in.publication.*",
    r"all\s+trademarks\s+are\s+the\s+property.*",
    r"trademark(s)?\s+of.*",
    r"registered\s+trademark.*",
    r"this\s+(book|document|work)\s+may\s+not.*",
    r"permission\s+must\s+be\s+obtained.*",
    r"for\s+permission\s+(to\s+)?use.*",
    r"rights\s+and\s+permissions.*",
    r"printed\s+and\s+bound\s+in.*",
]

COMPILED_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.DOTALL) for p in COPYRIGHT_PATTERNS
]


def is_copyright_text(text: str) -> bool:
    """Return True if the text matches any copyright pattern."""
    text = text.strip()
    if not text:
        return False
    if "copyright" in text.lower():
        return True
    for pattern in COMPILED_PATTERNS:
        if pattern.search(text):
            return True
    return False


def redact_copyright_blocks(page: fitz.Page, dry_run: bool = False) -> list[dict]:
    """
    Find and redact copyright text blocks on a page.
    Returns list of info dicts about what was removed.
    """
    removed = []
    blocks = page.get_text("blocks")  # (x0, y0, x1, y1, text, block_no, block_type)

    for block in blocks:
        if block[6] != 0:  # skip non-text blocks (images etc.)
            continue
        block_text = block[4]
        if is_copyright_text(block_text):
            rect = fitz.Rect(block[:4])
            removed.append({"rect": rect, "text": block_text.strip()})
            if not dry_run:
                page.add_redact_annot(rect, fill=(1, 1, 1))  # white fill

    if not dry_run and removed:
        page.apply_redactions()

    return removed


def remove_copyright_lines_from_block(
    page: fitz.Page, dry_run: bool = False
) -> list[dict]:
    """
    Fine-grained pass: find individual lines matching copyright patterns
    using word-level bounding boxes.
    """
    removed = []
    # Get text with detailed span info
    blocks = page.get_text("dict")["blocks"]

    rects_to_redact = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_text = " ".join(
                span["text"] for span in line.get("spans", [])
            )
            if is_copyright_text(line_text):
                # Expand the bounding box slightly to cover full line
                bbox = line["bbox"]
                rect = fitz.Rect(bbox)
                rects_to_redact.append(rect)
                removed.append({"rect": rect, "text": line_text.strip()})

    if not dry_run:
        for rect in rects_to_redact:
            page.add_redact_annot(rect, fill=(1, 1, 1))
        if rects_to_redact:
            page.apply_redactions()

    return removed


def process_pdf(
    input_path: str,
    output_path: str = None,
    dry_run: bool = False,
    verbose: bool = False,
) -> dict:
    """
    Process a PDF file and remove copyright-related content.

    Args:
        input_path: Path to the source PDF.
        output_path: Path to write the cleaned PDF (defaults to <name>_cleaned.pdf).
        dry_run: If True, only report what would be removed without modifying.
        verbose: Print details of each removal.

    Returns:
        Summary dict with counts.
    """
    input_path = Path(input_path).resolve()
    if not input_path.exists():
        raise FileNotFoundError(f"File not found: {input_path}")
    if input_path.suffix.lower() != ".pdf":
        raise ValueError(f"Not a PDF file: {input_path}")

    if output_path is None:
        output_path = input_path.parent / f"{input_path.stem}_cleaned.pdf"
    output_path = Path(output_path).resolve()

    doc = fitz.open(str(input_path))
    total_removed = 0
    summary = {"pages_affected": 0, "items_removed": 0, "details": []}

    print(f"Processing: {input_path.name}")
    print(f"Pages: {len(doc)}")
    if dry_run:
        print("[DRY RUN] No changes will be written.\n")

    for page_num, page in enumerate(doc, start=1):
        # Block-level pass
        block_removed = redact_copyright_blocks(page, dry_run=dry_run)
        # Line-level pass (catches lines inside mixed blocks)
        line_removed = remove_copyright_lines_from_block(page, dry_run=dry_run)

        # Deduplicate by text content
        seen_texts = {item["text"] for item in block_removed}
        unique_line_removed = [
            item for item in line_removed if item["text"] not in seen_texts
        ]
        page_items = block_removed + unique_line_removed

        if page_items:
            summary["pages_affected"] += 1
            summary["items_removed"] += len(page_items)
            for item in page_items:
                entry = {"page": page_num, "text": item["text"]}
                summary["details"].append(entry)
                if verbose:
                    print(f"  Page {page_num}: \"{item['text'][:80]}\"")

    total_removed = summary["items_removed"]

    if not dry_run:
        doc.save(str(output_path), garbage=4, deflate=True)
        print(f"\nOutput saved: {output_path.name}")
    else:
        print(f"\nWould remove {total_removed} item(s) across "
              f"{summary['pages_affected']} page(s).")

    doc.close()
    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Remove copyright notices and related text from a PDF file."
    )
    parser.add_argument("pdf_path", help="Path to the input PDF file")
    parser.add_argument(
        "-o", "--output",
        help="Output PDF path (default: <input>_cleaned.pdf)",
        default=None,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would be removed without writing any changes",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Print each removed text item",
    )
    args = parser.parse_args()

    try:
        summary = process_pdf(
            input_path=args.pdf_path,
            output_path=args.output,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
        print(f"\nSummary: {summary['items_removed']} item(s) removed "
              f"across {summary['pages_affected']} page(s).")
    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
