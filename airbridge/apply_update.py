"""Apply a requested update through a fixed, privileged systemd job."""

import fcntl
import gzip
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

if __package__:
    from .update_source import REVISION_FILE, installed_revision, latest_revision
else:
    from update_source import REVISION_FILE, installed_revision, latest_revision


ROOT = Path("/usr/local/lib/airbridge")
JOB_DIR = Path("/var/lib/airbridge-update-jobs")
FILES = (
    "discovery.py", "status_web.py", "update_check.py",
    "status_assets/asiair-background.jpg", "status_assets/asiair-favicon.png",
)
OPTIONAL_FILES = ("web_locale.py", "status_assets/alpaca-logo.png")
GATEWAY_UNITS = ("airbridge-status.service", "airbridge-discovery.service")
ARCHIVE_LIMIT = 8 * 1024 * 1024


def atomic_write(path: Path, payload: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(payload)
            file.flush()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def fetch_bundle(revision: str) -> dict[str, bytes]:
    url = f"https://codeload.github.com/naamah75/AIRbridge/tar.gz/{revision}"
    request = Request(url, headers={"User-Agent": "AIRbridge-update"})
    with urlopen(request, timeout=20) as response:
        data = response.read(ARCHIVE_LIMIT + 1)
    if len(data) > ARCHIVE_LIMIT:
        raise ValueError("Archivio AIRbridge troppo grande")
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
        expanded = compressed.read(4 * ARCHIVE_LIMIT + 1)
    if len(expanded) > 4 * ARCHIVE_LIMIT:
        raise ValueError("Archivio AIRbridge decompresso troppo grande")
    bundle = {}
    with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
        for name in (*FILES, *OPTIONAL_FILES):
            try:
                member = archive.getmember(f"AIRbridge-{revision}/airbridge/{name}")
            except KeyError:
                if name in OPTIONAL_FILES:
                    continue
                raise
            if not member.isfile() or not 0 < member.size <= ARCHIVE_LIMIT:
                raise ValueError(f"File AIRbridge non valido: {name}")
            with archive.extractfile(member) as file:
                bundle[name] = file.read()
            if name.endswith(".py"):
                compile(bundle[name], name, "exec")
    return bundle


def update_airbridge() -> str:
    current, target = installed_revision(), latest_revision()
    if not current or not target:
        raise ValueError("Versione installata o versione GitHub non disponibile")
    if current == target:
        return "AIRbridge è già aggiornato."
    bundle = fetch_bundle(target)
    paths = {name: ROOT / name for name in bundle}
    previous = {name: path.read_bytes() if path.exists() else None for name, path in paths.items()}
    changed = []
    try:
        for name, path in paths.items():
            if bundle[name] != previous[name]:
                atomic_write(path, bundle[name])
                changed.append(name)
        units = ["airbridge-status.service"]
        if "discovery.py" in changed:
            units.append("airbridge-discovery.service")
        subprocess.run(["/usr/bin/systemctl", "restart", *units], check=True, timeout=30)
        subprocess.run(["/usr/bin/systemctl", "is-active", *units], check=True, timeout=10)
        atomic_write(REVISION_FILE, f"{target}\n".encode("ascii"))
    except Exception:
        for name in reversed(changed):
            if previous[name] is None:
                paths[name].unlink()
            else:
                atomic_write(paths[name], previous[name])
        subprocess.run(["/usr/bin/systemctl", "restart", *GATEWAY_UNITS], check=False, timeout=30)
        raise
    return f"AIRbridge aggiornato a {target[:7]}."


def update_system() -> str:
    environment = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    subprocess.run(
        ["/usr/bin/apt-get", "-o", "APT::Update::Error-Mode=any", "update"],
        check=True, env=environment,
    )
    subprocess.run(
        ["/usr/bin/apt-get", "-o", "DPkg::Lock::Timeout=60", "-o", "Dpkg::Options::=--force-confdef",
         "-o", "Dpkg::Options::=--force-confold", "--no-remove", "--assume-yes", "upgrade"],
        check=True, env=environment,
    )
    reboot = " È richiesto un riavvio." if Path("/run/reboot-required").exists() else ""
    return "Aggiornamento del sistema completato." + reboot


def main() -> None:
    action = {"airbridge": update_airbridge, "system": update_system}[sys.argv[1]]
    result = JOB_DIR / "result.txt"
    with (JOB_DIR / "apply.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        atomic_write(result, "Aggiornamento in corso…".encode())
        try:
            message = action()
        except Exception:
            atomic_write(result, "Aggiornamento non completato. Verifica il registro del servizio.".encode())
            raise
        atomic_write(result, message.encode())


if __name__ == "__main__":
    main()
