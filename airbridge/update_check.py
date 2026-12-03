"""Refresh the read-only update summary displayed by the AIRbridge status page."""

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from .update_source import STATE_FILE, installed_revision, latest_revision, read_revision
else:
    from update_source import STATE_FILE, installed_revision, latest_revision, read_revision


BASE_REVISION_FILE = Path(__file__).with_name("base_revision")


def pending_packages() -> int | None:
    if not any(Path("/var/lib/apt/lists").glob("*_Packages*")):
        return None
    try:
        result = subprocess.run(
            ["/usr/bin/apt-get", "--simulate", "upgrade"],
            env={**os.environ, "LC_ALL": "C"}, capture_output=True, text=True, timeout=45, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return sum(line.startswith("Inst ") for line in result.stdout.splitlines())


def write_status() -> None:
    status = {
        "installed_revision": installed_revision(),
        "base_revision": read_revision(BASE_REVISION_FILE),
        "latest_revision": latest_revision(),
        "pending_packages": pending_packages(),
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with NamedTemporaryFile(dir=STATE_FILE.parent, mode="w", encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(status, file)
            file.flush()
            temporary.chmod(0o644)
            temporary.replace(STATE_FILE)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    write_status()
