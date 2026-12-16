"""Split locally saved development sources into passages (ADR-01).

Usage (from backend/):
    uv run --frozen python -m scripts.build_dev_passages

Reads .local/dev_sources/manifest.json and the files it names, writes
.local/dev_passages.json. Both live in the git-ignored .local folder. Prints
counts and section names only, never source text. Exits 1 on any error.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from app.services.dev_sources import (
    DEV_PASSAGES_FILE,
    DEV_SOURCES_DIR,
    DevSourceError,
    load_manifest,
    passages_for_source,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", type=Path, default=DEV_SOURCES_DIR)
    parser.add_argument("--out", type=Path, default=DEV_PASSAGES_FILE)
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(args.sources / "manifest.json")
        passages = []
        for source in manifest.sources:
            built = passages_for_source(source, args.sources)
            passages.extend(built)
            print(f"{source.id}: {len(built)} passages")
            for section, count in Counter(p.section for p in built).items():
                print(f"    {count:3d}  {section[:90]}")
    except DevSourceError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    payload = {
        "scope": "development_unreviewed",
        "sources": [s.model_dump(mode="json") for s in manifest.sources],
        "passages": [p.model_dump(mode="json") for p in passages],
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
    print(f"wrote {len(passages)} passages to {args.out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
