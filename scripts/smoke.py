#!/usr/bin/env python
"""Parse one file through a running docparse server and report what happened."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=pathlib.Path)
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="server base URL")
    parser.add_argument("--markdown", action="store_true", help="print the extracted markdown")
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()

    if not args.file.is_file():
        print(f"no such file: {args.file}", file=sys.stderr)
        return 2

    try:
        response = httpx.put(
            f"{args.url.rstrip('/')}/process",
            content=args.file.read_bytes(),
            headers={"X-Filename": args.file.name},
            timeout=args.timeout,
        )
    except httpx.HTTPError as exc:
        print(f"request failed: {exc}", file=sys.stderr)
        return 1

    if response.status_code != 200:
        detail = response.json().get("detail", response.text)
        print(f"HTTP {response.status_code}: {detail}", file=sys.stderr)
        return 1

    body = response.json()
    metadata = body["metadata"]
    print(f"engine            {metadata['engine']}")
    print(f"pages             {metadata['pages_total']}")
    print(f"read by parse     {metadata['pages_parse']}")
    print(f"read by pymupdf   {metadata['pages_pymupdf']}")
    print(f"characters        {len(body['page_content'])}")
    print(f"elapsed           {metadata['elapsed_seconds']}s")
    print(f"complete          {metadata['all_pages_extracted']}")
    for page in metadata["page_results"]:
        note = f" ({page['error']})" if page.get("error") else ""
        print(f"  page {page['page']:>3}  {page['engine']:<10} {page['chars']:>6} chars{note}")

    if args.markdown:
        print("\n" + body["page_content"])

    if not metadata["all_pages_extracted"]:
        print(json.dumps(metadata["page_results"], indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
