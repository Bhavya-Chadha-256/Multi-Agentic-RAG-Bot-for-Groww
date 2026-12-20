"""Build the source index into pipeline.db (Implementation tasks 2.3 to 2.5). Run on a laptop, once.

python -m jobs.sources        # fetch the sources (optional; raw files may also be added by hand)
python -m jobs.index          # parse, chunk, embed and store
"""

from __future__ import annotations

import json

from jobs.common import data_dir, open_pipeline
from rag.index import build_index


def main() -> int:
    store = open_pipeline(data_dir())
    print(json.dumps(build_index(store.conn), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
