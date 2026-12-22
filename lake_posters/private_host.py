"""Temporary download links for print files in the private lake-poster-printfiles repo.

GitHub's contents API returns a download_url with a short-lived token for a private file. Printful fetches
the file once and keeps its own copy, after which the link expires by itself; the repo stays private.
The tokened URL is never written to disk or printed."""
from __future__ import annotations

import json
import subprocess

from .publish import HOST_SLUG


def temp_url(url: str) -> str:
    """raw.githubusercontent.com/<repo>/<branch>/<file> -> a temporary tokened download URL for that file."""
    prefix = f"https://raw.githubusercontent.com/{HOST_SLUG}/"
    assert url.startswith(prefix), url
    branch, name = url[len(prefix):].rsplit("/", 1)
    out = subprocess.run(["gh", "api", f"repos/{HOST_SLUG}/contents/{name}?ref={branch}"],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)["download_url"]
