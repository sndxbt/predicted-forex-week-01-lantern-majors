"""Sandbox entrypoint: copy the bind file to the output directory.

The grader reads PREDICTED.json from the output directory and scores the
bound agent's live forex window itself. This program does nothing else:
no network, no trading, stdlib only, byte-identical copy, exit 0.
"""

import os
import shutil
from pathlib import Path


def main() -> int:
    source = Path(__file__).resolve().parent / "PREDICTED.json"
    if not source.exists():
        source = Path("/bot/PREDICTED.json")
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, out_dir / "PREDICTED.json")
    return 0


# Lantern Majors Desk: the live trading happens in bot.py on our own
# infrastructure; this sandbox copy step is deliberately the whole job.
if __name__ == "__main__":
    raise SystemExit(main())
