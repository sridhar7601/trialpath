"""Console logging for the pipeline's command-line entry points."""

from __future__ import annotations

import logging

from rich.logging import RichHandler


def configure_logging() -> None:
    """Show the pipeline's progress and counts on the console."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[RichHandler(show_path=False, show_time=False, markup=False)],
    )
    # One line per request is noise next to the per-page counts.
    logging.getLogger("httpx").setLevel(logging.WARNING)
