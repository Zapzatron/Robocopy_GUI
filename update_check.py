"""
Robocopy_GUI
Copyright (C) 2026-Present Klochay Alexander

This file is part of Robocopy_GUI.
It is licensed under the GNU General Public License v3.0 or later.
See the LICENSE file for details.
"""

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
        release = json.load(response)

    tag = release.get("tag_name") if isinstance(release, dict) else None
    if not isinstance(tag, str) or not tag.strip():
        raise ValueError("У последнего релиза нет корректного тега версии.")

    return tag if parse_version(tag) > current else None