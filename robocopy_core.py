"""
Robocopy_GUI
Copyright (C) 2026-Present Klochay Alexander

This file is part of Robocopy_GUI.
It is licensed under the GNU General Public License v3.0 or later.
See the LICENSE file for details.
"""

from pathlib import Path
import os


# Необязательные папки по умолчанию. "", если выбирать их нужно вручную.
DEFAULT_SOURCE = ""
DEFAULT_DESTINATION = ""

DEFAULTS = {
    "threads": 8,
    "retries": 1,
    "wait": 1,
    "empty_dirs": True,
    "dir_times": True,
    "replace": False,
    "restartable": False,
    "exclude_dirs": "",
}

# Ограничения интерфейса. Для повторов и ожидания они намеренно консервативные, чтобы случайно не настроить очень долгое ожидание.
LIMITS = {
    "threads": (1, 128, "Потоки"),
    "retries": (0, 100, "Повторы"),
    "wait": (0, 300, "Ожидание"),
}


def validate_settings(settings):
    if type(settings) is not dict or settings.keys() != DEFAULTS.keys():
        raise ValueError("Набор параметров не соответствует формату конфигурации.")

    for key, (low, high, label) in LIMITS.items():
        value = settings[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"«{label}»: введите целое число от {low} до {high}.")

    for key, default in DEFAULTS.items():
        if type(default) is bool and type(settings[key]) is not bool:
            raise ValueError(f"Параметр {key!r} должен быть true или false.")

    text = settings["exclude_dirs"]
    if type(text) is not str:
        raise ValueError("Исключения должны быть текстом.")

    names = [name.strip() for name in text.split(";") if name.strip()]
    for name in names:
        if name in {".", ".."} or any(
                c in '\\/:*?"<>|' or ord(c) < 32 for c in name
        ):
            raise ValueError(
                f"Недопустимое имя исключаемой папки: {name!r}.\n"
                "Указывайте имена папок без путей и масок, через «;»."
            )
    return names


def validate_folder_value(value):
    if type(value) is not str or any(ord(c) < 32 or c == '"' for c in value):
        raise ValueError("Некорректный путь к папке.")
    if value and not Path(value).is_absolute():
        raise ValueError("В конфиге нужны абсолютные пути, например F:\\Фото.")
    return os.path.normpath(value) if value else ""


def target_folder(src, parent, *, use_source_name):
    parent = Path(parent)
    return parent / Path(src).name if use_source_name else parent


def validate_copy_paths(source, destination, *, use_source_name):
    if not source or not destination:
        raise ValueError("Выберите обе папки: «Откуда» и «Куда».")

    src = Path(validate_folder_value(source)).resolve(strict=True)
    parent = Path(validate_folder_value(destination)).resolve(strict=True)
    if not src.is_dir() or not parent.is_dir():
        raise ValueError("Выберите две существующие папки.")
    if src == Path(src.anchor):
        raise ValueError("Выберите папку на диске, а не весь диск целиком.")

    dst = target_folder(src, parent, use_source_name=use_source_name).resolve(strict=False)
    if dst.exists() and not dst.is_dir():
        raise ValueError(f"На месте папки назначения уже есть файл:\n{dst}")
    if src == dst or src in dst.parents or dst in src.parents:
        raise ValueError("Папки должны быть разными и не вложенными друг в друга.")

    return src, dst


def build_command(exe, src, dst, settings, log):
    excluded = validate_settings(settings)
    command = [
        str(exe), str(src), str(dst),
        "/E" if settings["empty_dirs"] else "/S",
        f"/MT:{settings['threads']}",
        f"/R:{settings['retries']}",
        f"/W:{settings['wait']}",
        "/XJ",
        "/COPY:DAT",
        "/DCOPY:DAT" if settings["dir_times"] else "/DCOPY:DA",
        "/NP",
        f"/UNILOG:{log}",
    ]
    if not settings["replace"]:
        command += ["/XC", "/XN", "/XO"]
    if settings["restartable"]:
        command.append("/Z")
    if excluded:
        command += ["/XD", *excluded]

    # Журнал не должен копировать сам себя, если он попал в источник.
    command += ["/XF", str(log)]
    return command

