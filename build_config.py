# build_config.example.py
# Настройки конкретного проекта. Файл лежит рядом с version.txt.
# Пути к файлам проекта указываются относительно его корня.


# === Обязательные настройки ===

# Название продукта в свойствах EXE и в установщике.
PRODUCT_NAME = "Robocopy_GUI"

# Главный файл проекта: .py или .pyw.
# Можно указать подпапку, например "src/main.py".
MAIN_PYTHON_FILE = "Robocopy_GUI.pyw"


# === Метаданные EXE ===

# Имя выходного файла, без пути. Если убрать строку — "<PRODUCT_NAME>.exe".
OUTPUT_FILENAME = "Robocopy_GUI.exe"

# Если убрать строку — пустая строка.
COPYRIGHT = "© 2026 Klochay Alexander"

# Описание в свойствах EXE. Если убрать строку — PRODUCT_NAME.
FILE_DESCRIPTION = "GUI для копирования данных через robocopy"


# === Nuitka ===

# "onefile"    — один EXE;
# "standalone" — папка с EXE и зависимостями (режим по умолчанию).
# Установщик можно собрать в обоих режимах.
MODE = "onefile"

# Плагины Nuitka. Для проекта без tkinter можно оставить [].
PLUGINS_TO_ENABLE = [
    "tk-inter",
]

# Папки с ресурсами. Сборщик сохраняет их относительные пути в дистрибутиве.
DIRS_TO_INCLUDE = [
    "images",
    # "assets/templates",
]

# Отдельные файлы с ресурсами. version.txt добавляется автоматически.
FILES_TO_INCLUDE = [
    # "settings.json",
    # "docs/help.pdf",
]

# Имена Python-пакетов для явного включения, например при динамическом импорте.
# Здесь указываются имена пакетов, а не пути к ним.
PACKAGES_TO_INCLUDE = [
    # "my_package",
]

# Дополнительные аргументы Nuitka. Каждый элемент — один аргумент.
# Если особых аргументов не нужно, оставить "Windows": [].
PLATFORM_ARGS = {
    "Windows": [
        "--windows-icon-from-ico=images/free-icon-copy-document-15221832_www.flaticon.com.ico",
        "--windows-console-mode=disable",  # Для GUI; для консольной программы убрать.
    ],
}


# === Параметры, встраиваемые в приложение ===

# Если словарь не пуст, сборщик на время компиляции создаёт auto_build_config.py.
# Чтобы использовать значения, приложение должно импортировать их из этого модуля.
# Если параметры не нужны, оставь {}.
AUTO_BUILD_CONFIG = {
    # "IS_RELEASE_BUILD": True,
    # "DEFAULT_LANGUAGE": "ru",
    # "SUPPORTED_EXTENSIONS": [".txt", ".csv"],
}


# === Inno Setup ===

# None — использовать универсальный .iss из папки общего сборщика.
# Для своего установщика указать путь к .iss относительно корня проекта:
# ISS_FILE = "installers/build_dist_installer.iss"
ISS_FILE = None