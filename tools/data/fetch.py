"""Download raw source data into data/raw/.

Usage: uv run --group data python tools/data/fetch.py [--refresh] [--accept-new-checksums]

- Files already present in data/raw/ are skipped (unless --refresh).
- A manifest (data/raw/manifest.json) records URL, sha256 and retrieval time for every file;
  build_bundle.py copies it into bundle.json for provenance.
- If a site blocks scripted access, the error message gives the URL to download manually and the
  path to save it at. The build works from data/raw/ alone.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import tomllib
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "tools" / "data" / "sources.toml"
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def combined_sha(hashes: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()


def load_sources() -> dict:
    with SOURCES.open("rb") as f:
        return tomllib.load(f)


def expand(sources: dict) -> list[dict]:
    """Expand each source into a list of concrete file downloads."""
    states = sources["settings"]["states"]
    items = []
    for key, src in sources["sources"].items():
        if src.get("manual"):
            items.append({"key": key, "file": src["file"], "url": None, "manual": True})
        elif "url_template" in src:
            for st in states:
                items.append(
                    {
                        "key": key,
                        "file": src["file_template"].format(state=st),
                        "url": src["url_template"].format(state=st),
                    }
                )
        else:
            items.append({"key": key, "file": src["file"], "url": src["url"]})
    return items


def looks_like_block_page(path: Path) -> bool:
    head = path.read_bytes()[:512].lower()
    return b"request rejected" in head or (b"<html" in head and not path.suffix == ".html")


def download(url: str, dest: Path, ua: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, headers={"User-Agent": ua}, stream=True, timeout=120) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    if looks_like_block_page(tmp):
        tmp.unlink()
        raise RuntimeError("server returned an HTML block page instead of the file")
    tmp.replace(dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-download files already present")
    ap.add_argument(
        "--accept-new-checksums",
        action="store_true",
        help="do not fail when a downloaded file's checksum differs from sources.toml",
    )
    args = ap.parse_args()

    sources = load_sources()
    ua = sources["settings"]["user_agent"]
    manifest: dict = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"files": {}}
    failures: list[str] = []

    for item in expand(sources):
        dest = RAW / item["file"]
        if item.get("manual"):
            status = "present" if dest.exists() else "absent (optional, manual download)"
            print(f"[manual] {item['file']}: {status}")
            if dest.exists():
                manifest["files"][item["file"]] = {
                    "key": item["key"],
                    "url": None,
                    "sha256": sha256_file(dest),
                    "retrieved_at": manifest["files"].get(item["file"], {}).get("retrieved_at")
                    or dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                }
            continue
        if dest.exists() and not args.refresh:
            print(f"[skip]   {item['file']} (already present)")
            if item["file"] not in manifest["files"]:
                manifest["files"][item["file"]] = {
                    "key": item["key"],
                    "url": item["url"],
                    "sha256": sha256_file(dest),
                    "retrieved_at": None,
                }
            continue
        old_sha = sha256_file(dest) if dest.exists() else None
        print(f"[fetch]  {item['url']}")
        try:
            download(item["url"], dest, ua)
        except Exception as e:  # noqa: BLE001 - report every failure with manual instructions
            failures.append(
                f"{item['key']}: {e}\n    Download manually from:\n      {item['url']}\n"
                f"    and save it as:\n      {dest}"
            )
            continue
        sha = sha256_file(dest)
        changed = "" if old_sha is None else (" (unchanged)" if old_sha == sha else " (CHANGED)")
        print(f"         sha256={sha}{changed}")
        manifest["files"][item["file"]] = {
            "key": item["key"],
            "url": item["url"],
            "sha256": sha,
            "retrieved_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }

    # Checksum verification against sources.toml (per source; templated sources use a combined
    # hash over their per-file hashes).
    by_key: dict[str, list[str]] = {}
    for meta in manifest["files"].values():
        by_key.setdefault(meta["key"], []).append(meta["sha256"])
    mismatches = []
    for key, src in sources["sources"].items():
        expected = src.get("sha256")
        if not expected or key not in by_key:
            continue
        actual = by_key[key][0] if len(by_key[key]) == 1 else combined_sha(by_key[key])
        if actual != expected:
            msg = f"{key}: expected sha256 {expected}, got {actual}"
            if src.get("volatile"):
                print(f"[warn]   {msg} (volatile source; continuing)")
            else:
                mismatches.append(msg)
    for key, hashes in by_key.items():
        if len(hashes) > 1:
            manifest.setdefault("combined", {})[key] = combined_sha(hashes)

    RAW.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True))

    if failures:
        print("\nSome downloads failed:\n", file=sys.stderr)
        for f in failures:
            print("  - " + f, file=sys.stderr)
        return 1
    if mismatches and not args.accept_new_checksums:
        print("\nChecksum mismatches (upstream file changed?):", file=sys.stderr)
        for m in mismatches:
            print("  - " + m, file=sys.stderr)
        print("Re-run with --accept-new-checksums after reviewing.", file=sys.stderr)
        return 2
    print("\nAll sources present in", RAW)
    return 0


if __name__ == "__main__":
    sys.exit(main())
