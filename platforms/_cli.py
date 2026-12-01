"""Run a platform script through the shared crawler."""

import sys
from pathlib import Path


def run(platform, slug):
    project = Path(__file__).resolve().parents[1]
    if not __package__:
        sys.path.insert(0, str(project))

    from crawler import main

    return main(
        ["--out", str(project / "output" / slug), *sys.argv[1:]],
        platform=platform,
    )
