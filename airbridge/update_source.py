"""Version metadata and the upstream source shared by the update tools."""

import re
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree


STATE_FILE = Path("/var/lib/airbridge-updates/status.json")
REVISION_FILE = Path(__file__).with_name("revision")
GITHUB_COMMIT_FEED = "https://github.com/naamah75/AIRbridge/commits/main.atom"


def valid_revision(value: str) -> str | None:
    return value if re.fullmatch(r"[a-f0-9]{40}", value) else None


def read_revision(path: Path) -> str | None:
    try:
        return valid_revision(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def installed_revision() -> str | None:
    return read_revision(REVISION_FILE)


def latest_revision() -> str | None:
    request = Request(GITHUB_COMMIT_FEED, headers={"User-Agent": "AIRbridge-update-check"})
    try:
        with urlopen(request, timeout=8) as response:
            feed = ElementTree.fromstring(response.read(1024 * 1024))
            entry_id = feed.findtext("{http://www.w3.org/2005/Atom}entry/{http://www.w3.org/2005/Atom}id") or ""
            return valid_revision(entry_id.rsplit("/", 1)[-1])
    except (OSError, ValueError, ElementTree.ParseError):
        return None
