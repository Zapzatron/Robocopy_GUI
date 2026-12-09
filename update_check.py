import json
import re
from urllib.request import Request, urlopen


def parse_version(text):
    match = re.fullmatch(r"v?([0-9]+(?:\.[0-9]+){0,3})", text.strip())
    if not match:
        raise ValueError(f"Неподдерживаемый формат версии: {text!r}")
    parts = tuple(map(int, match[1].split(".")))
    return parts + (0,) * (4 - len(parts))


def find_update(repo, current_version):
    current = parse_version(current_version)
    request = Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "DesktopUpdateCheck"},
    )
    with urlopen(request, timeout=5) as response:
        release_name = json.load(response).get("name")

    if not release_name:
        raise ValueError("У последнего релиза не указано название.")

    return release_name if parse_version(release_name) > current else None