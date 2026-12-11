import json
import os
import queue
import subprocess
import threading
import tkinter as tk

from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

import re
import time
from collections import deque
from tempfile import TemporaryDirectory

import webbrowser
from update_check import find_update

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


class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tipwindow = None

        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)

    def show(self, event=None):
        if self.tipwindow:
            return

        x = self.widget.winfo_rootx() + 10
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5

        self.tipwindow = tk.Toplevel(self.widget)
        self.tipwindow.wm_overrideredirect(True)
        self.tipwindow.wm_geometry(f"+{x}+{y}")

        label = tk.Label(
            self.tipwindow,
            text=self.text,
            justify="left",
            background="#ffffe0",
            relief="solid",
            borderwidth=1,
            padx=5,
            pady=3,
            wraplength=350
        )
        label.pack()

    def hide(self, event=None):
        if self.tipwindow:
            self.tipwindow.destroy()
            self.tipwindow = None


def main():
    root = tk.Tk()
    root.title("Robocopy GUI")

    root.iconbitmap(Path(__file__).parent / "images" / "free-icon-copy-document-15221832_www.flaticon.com.ico")

    if os.name != "nt":
        messagebox.showerror("Robocopy", "Приложение предназначено для Windows.")
        root.destroy()
        return

    root.geometry("840x660")
    root.minsize(700, 610)

    exe = Path(os.environ["SystemRoot"]) / "System32" / "robocopy.exe"
    log_dir = Path(os.environ["LOCALAPPDATA"]) / "RoboCopySimple" / "Logs"

    def new_log_path():
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return log_dir / f"copy_{stamp}_{uuid4().hex[:8]}.txt"

    next_log = new_log_path()
    last_log = None
    busy = False
    results = queue.Queue()
    stop_event = threading.Event()

    class CopyStopped(Exception):
        pass

    def check_stop(process=None):
        if not stop_event.is_set():
            return
        if process is not None:
            if process.poll() is not None:
                return  # Robocopy уже завершился: сохраняем его реальный результат.
            process.terminate()
        raise CopyStopped
    controls = []

    source = tk.StringVar(value=DEFAULT_SOURCE)
    destination = tk.StringVar(value=DEFAULT_DESTINATION)
    status = tk.StringVar(value="Выберите папки «Откуда» и «Куда».")

    mode_details_open = tk.BooleanVar(value=False)

    mode_descriptions = {
        False: (
            "Добавлять только отсутствующие файлы",
            "Файлы, которые уже есть в «Куда», останутся без изменений. "
            "Новые файлы и папки будут добавлены.",
        ),
        True: (
            "Заменять отличающиеся файлы в «Куда» файлами из «Откуда»",
            "Файлы в «Куда» могут быть заменены файлами из «Откуда». "
            "Лишние файлы в «Куда» не удаляются.",
        ),
    }

    # StringVar для чисел позволяет показать понятную ошибку,
    # даже если пользователь временно очистил поле.
    variables = {
        key: tk.BooleanVar(value=value) if type(value) is bool
        else tk.StringVar(value=str(value))
        for key, value in DEFAULTS.items()
    }

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=12, pady=12)
    simple = ttk.Frame(notebook, padding=16)
    advanced = ttk.Frame(notebook, padding=16)
    help_tab = ttk.Frame(notebook, padding=16)
    notebook.add(simple, text="Копирование")
    notebook.add(advanced, text="Продвинутые настройки")
    notebook.add(help_tab, text="Справка")
    simple.columnconfigure(1, weight=1)
    advanced.columnconfigure(1, weight=1)

    try:
        version = Path(__file__).with_name("version.txt").read_text(
            encoding="utf-8-sig"
        ).strip() or "не указана"
    except OSError:
        version = "не указана"

    ttk.Label(help_tab, text=f"Robocopy GUI — версия {version}").pack(anchor="w")
    ttk.Label(
        help_tab,
        text=(
            "Копирует содержимое одной папки в другую с помощью Robocopy.\n"
            "По умолчанию добавляет недостающие файлы, не заменяя существующие.\n"
            "После копирования можно открыть журнал и проверить результат."
        ),
        justify="left",
        wraplength=580,
    ).pack(anchor="w", pady=(10, 0))

    author_frame = ttk.Frame(help_tab)
    author_frame.pack(anchor="w", pady=(5, 0))

    links = [
        ("Github репозиторий Robocopy_GUI", "Перейти на Github репозиторий Robocopy_GUI", "https://github.com/Zapzatron/Robocopy_GUI"),
        ("Последний релиз Robocopy_GUI", "Перейти на последний релиз Robocopy_GUI", "https://github.com/Zapzatron/Robocopy_GUI/releases/latest")
    ]
    for title, tooltip, link in links:
        label = ttk.Label(author_frame, text=title, foreground="blue", cursor="hand2")
        label.pack(side="left", padx=(0, 16))
        label.bind("<Button-1>", lambda event, url=link: webbrowser.open(url))
        ToolTip(label, f"{tooltip}:\n{link}")

    mode_header = ttk.Frame(simple)
    mode_header.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(12, 4))
    mode_header.columnconfigure(0, weight=1)

    mode = tk.StringVar()

    details = ttk.Frame(simple)
    mode_buttons = []

    def toggle_mode_details():
        if mode_details_open.get():
            details.grid(row=4, column=0, columnspan=3, sticky="ew")
            mode_button.configure(text="Скрыть")
        else:
            details.grid_remove()
            mode_button.configure(text="Изменить…")

    ttk.Label(mode_header, textvariable=mode).grid(row=0, column=0, sticky="w")
    mode_button = ttk.Button(mode_header, text="Изменить…")
    mode_button.configure(command=lambda: (
        mode_details_open.set(not mode_details_open.get()),
        toggle_mode_details(),
    ))
    mode_button.grid(row=0, column=1, sticky="e")

    controls.append(mode_button)

    for value, (title, description) in mode_descriptions.items():
        option = ttk.Frame(details)
        option.pack(fill="x", anchor="w", pady=3)

        radio = ttk.Radiobutton(
            option,
            text=title,
            value=value,                    # False или True
            variable=variables["replace"],
        )
        radio.pack(anchor="w")
        mode_buttons.append(radio)
        controls.append(radio)

        ttk.Label(
            option,
            text=description,
            wraplength=590,
        ).pack(anchor="w", padx=(24, 0))

    ttk.Label(
        details,
        text="Файлы сравниваются по размеру и времени изменения, а не по содержимому.",
        wraplength=590,
    ).pack(anchor="w", pady=(4, 0))

    def get_settings():
        settings = {key: var.get() for key, var in variables.items()}
        for key, (_, _, label) in LIMITS.items():
            try:
                settings[key] = int(settings[key])
            except ValueError:
                raise ValueError(f"«{label}»: введите целое число.") from None
        validate_settings(settings)
        return settings

    def target_folder(src, parent):
        parent = Path(parent)
        return parent / Path(src).name if use_source_name.get() else parent

    def build_command(src, dst, settings, log):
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

    def choose_folder(variable, title):
        options = {"parent": root, "title": title, "mustexist": True}
        if variable.get():
            options["initialdir"] = variable.get()
        selected = filedialog.askdirectory(**options)
        if selected:
            variable.set(os.path.normpath(selected))

    use_source_name = tk.BooleanVar(value=False)

    for row, (label, variable) in enumerate(
            (("Откуда:", source), ("Куда:", destination))
    ):
        ttk.Label(simple, text=label).grid(row=row, column=0, sticky="w")
        ttk.Entry(simple, textvariable=variable, state="readonly").grid(
            row=row, column=1, sticky="ew", padx=8, pady=5
        )
        button = ttk.Button(
            simple, text="Выбрать…",
            command=lambda v=variable, t=label: choose_folder(v, t),
        )
        button.grid(row=row, column=2)
        controls.append(button)

    source_name_box = ttk.Checkbutton(
        simple,
        text="Копировать в подпапку с именем исходной папки",
        variable=use_source_name,
    )
    source_name_box.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
    controls.append(source_name_box)

    ttk.Label(simple, textvariable=status, wraplength=610).grid(
        row=6, column=0, columnspan=3, sticky="w", pady=(0, 10)
    )

    actions = ttk.Frame(simple)
    actions.grid(row=7, column=0, columnspan=3, sticky="w")

    details.grid(row=4, column=0, columnspan=3, sticky="ew")
    details.grid_remove()

    progress = ttk.Progressbar(simple, mode="indeterminate")
    progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=8)

    number_rows = [
        ("threads", "/MT — число потоков. Начните с 8."),
        ("retries", "/R — повторные попытки после ошибки. 0 — без повторов."),
        ("wait", "/W — пауза между повторами, в секундах."),
    ]
    for row, (key, description) in enumerate(number_rows):
        low, high, label = LIMITS[key]
        ttk.Label(advanced, text=label).grid(row=row, column=0, sticky="w")
        spin = ttk.Spinbox(
            advanced, from_=low, to=high, width=6, textvariable=variables[key]
        )
        spin.grid(row=row, column=1, sticky="w", padx=8, pady=3)
        ttk.Label(advanced, text=description, wraplength=390).grid(
            row=row, column=2, sticky="w"
        )
        controls.append(spin)

    checkbox_rows = [
        ("empty_dirs", "/E — копировать и пустые папки; иначе /S — только непустые."),
        ("dir_times", "/DCOPY:DAT — сохранять время изменения папок."),
        ("restartable", "/Z — режим с возможностью продолжить прерванное копирование файла."),
    ]
    for row, (key, description) in enumerate(checkbox_rows, start=3):
        box = ttk.Checkbutton(advanced, text=description, variable=variables[key])
        box.grid(row=row, column=0, columnspan=3, sticky="w", pady=3)
        controls.append(box)

    ttk.Label(advanced, text="Исключить папки:").grid(row=7, column=0, sticky="w")
    exclude_entry = ttk.Entry(advanced, textvariable=variables["exclude_dirs"])
    exclude_entry.grid(row=7, column=1, columnspan=2, sticky="ew", padx=(8, 0))
    controls.append(exclude_entry)

    ttk.Label(
        advanced,
        text="/XD — имена через «;», например .idea; .venv; local. "
             "Исключаются папки с этими именами на любом уровне.",
        wraplength=630,
    ).grid(row=8, column=0, columnspan=3, sticky="w", pady=(4, 8))

    config_buttons = ttk.Frame(advanced)
    config_buttons.grid(row=9, column=0, columnspan=3, sticky="w", pady=4)

    ttk.Label(
        advanced,
        text="Всегда:\n/XJ — пропуск точек соединения (защитит от рекурсивного копирования при симлинках);\n"
             "/COPY:DAT — данные, атрибуты и время файлов;\n"
             "/NP — без процентов в журнале;\n"
             "/UNILOG — отдельный журнал Unicode.",
        wraplength=630,
    ).grid(row=10, column=0, columnspan=3, sticky="w", pady=(8, 4))

    ttk.Label(advanced, text="Текущая команда:").grid(
        row=11, column=0, columnspan=3, sticky="w"
    )
    preview = tk.Text(advanced, height=6, wrap="char", state="disabled")
    preview.grid(row=12, column=0, columnspan=3, sticky="nsew", pady=(4, 0))
    advanced.rowconfigure(12, weight=1)

    def show_command(text):
        preview.configure(state="normal")
        preview.delete("1.0", "end")
        preview.insert("1.0", text)
        preview.configure(state="disabled")

    def refresh_preview(*_):
        mode.set(
            "Режим: заменять отличающиеся файлы в «Куда» файлами из «Откуда»."
            if variables["replace"].get()
            else "Режим: добавлять недостающие файлы в «Куда», не заменяя существующие."
        )
        try:
            src_value = source.get()
            parent_value = destination.get()
            dst_value = (
                target_folder(src_value, parent_value)
                if src_value and parent_value else "<Куда>"
            )
            command = build_command(
                src_value or "<Откуда>", dst_value, get_settings(), next_log
            )
            show_command(subprocess.list2cmdline(command))
        except ValueError as exc:
            show_command(f"Команда пока недоступна:\n{exc}")

    def export_config():
        try:
            profile = {
                "version": 1,
                "source": validate_folder_value(source.get()),
                "destination": validate_folder_value(destination.get()),
                "settings": get_settings(),
            }
            filename = filedialog.asksaveasfilename(
                parent=root, title="Экспорт настроек",
                defaultextension=".json", initialfile="robocopy-profile.json",
                filetypes=[("Конфигурация JSON", "*.json")],
            )
            if filename:
                Path(filename).write_text(
                    json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                messagebox.showinfo("Экспорт", "Конфигурация сохранена.", parent=root)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Не удалось экспортировать", str(exc), parent=root)

    def import_config():
        filename = filedialog.askopenfilename(
            parent=root, title="Импорт настроек",
            filetypes=[("Конфигурация JSON", "*.json")],
        )
        if not filename:
            return
        try:
            use_source_name.set(False)
            profile = json.loads(Path(filename).read_text(encoding="utf-8-sig"))
            if (
                    type(profile) is not dict
                    or profile.keys() != {"version", "source", "destination", "settings"}
                    or type(profile["version"]) is not int
                    or profile["version"] != 1
            ):
                raise ValueError("Неизвестный формат или версия конфигурации.")

            src = validate_folder_value(profile["source"])
            dst = validate_folder_value(profile["destination"])
            settings = profile["settings"]
            validate_settings(settings)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Не удалось импортировать", str(exc), parent=root)
            return

        # Меняем форму только после того, как проверили весь файл.
        source.set(src)
        destination.set(dst)
        for key, value in settings.items():
            variables[key].set(value)
        status.set("Профиль загружен. Проверьте папки перед копированием.")
        notebook.select(simple)

    for title, callback in (
            ("Импортировать…", import_config),
            ("Экспортировать…", export_config),
    ):
        button = ttk.Button(config_buttons, text=title, command=callback)
        button.pack(side="left", padx=(0, 8))
        controls.append(button)

    def open_log():
        if last_log is not None:
            try:
                os.startfile(str(last_log))
            except OSError as exc:
                messagebox.showerror("Не удалось открыть журнал", str(exc), parent=root)

    def copy_plan(command, src):
        with TemporaryDirectory() as temp:
            report = Path(temp) / "plan.txt"
            args = [
                arg for arg in command
                if not arg.upper().startswith(("/UNILOG:", "/MT:"))
            ]
            args += [
                "/L", "/BYTES", "/FP", "/NC", "/NDL", "/NJH", "/NJS", "/XX",
                f"/UNILOG:{report}",
            ]

            check_stop()
            with subprocess.Popen(
                    args, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
            ) as process:
                while process.poll() is None:
                    check_stop(process)
                    stop_event.wait(0.1)

                if process.returncode >= 8:
                    return deque()

            files = {}
            with report.open(encoding="utf-16") as stream:
                for line in stream:
                    match = re.fullmatch(r"\s*(\d+)[ \t]+(.+)", line.rstrip("\r\n"))
                    if match:
                        try:
                            relative = Path(match[2]).relative_to(src)
                        except ValueError:
                            continue
                        files[relative] = int(match[1])
            return deque(files.items())

    def worker(command, log, src, dst):
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            try:
                pending = copy_plan(command, src)
            except (OSError, ValueError):
                pending = deque()

            total = len(pending)
            bytes_left = sum(size for _, size in pending)
            started = time.monotonic()
            next_update = started

            check_stop()
            with subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            ) as process:
                results.put(("progress", (total, total, bytes_left)))
                while process.poll() is None:
                    check_stop(process)
                    if not total:
                        stop_event.wait(0.1)
                        continue
                    # Проверяем по кругу, не перечитывая все 60 000 файлов за раз.
                    deadline = time.monotonic() + 0.15
                    for _ in range(min(2000, len(pending))):
                        if time.monotonic() >= deadline:
                            break
                        relative, size = pending.popleft()
                        try:
                            target = (dst / relative).stat()
                            if (
                                    target.st_size == size
                                    and target.st_mtime_ns == (src / relative).stat().st_mtime_ns
                            ):
                                bytes_left -= size
                                continue
                        except OSError:
                            pass
                        pending.append((relative, size))

                    now = time.monotonic()
                    if now >= next_update:
                        left = len(pending)
                        results.put(("progress", (total, left, bytes_left)))
                        next_update = now + 1
                    stop_event.wait(0.1)

                code = process.wait()
            results.put((code, log, None))
        except CopyStopped:
            results.put(("stopped", log, None))
        except (OSError, ValueError) as exc:
            results.put((None, log, str(exc)))

    def poll_result():
        nonlocal busy, last_log, next_log

        try:
            message = results.get_nowait()
        except queue.Empty:
            root.after(200, poll_result)
            return

        if message[0] == "progress":
            if stop_event.is_set():
                root.after(100, poll_result)
                return

            total, left, bytes_left = message[1]
            if not total:
                status.set("Идёт копирование… Оценка остатка недоступна.")
            else:
                if str(progress["mode"]) != "determinate":
                    progress.stop()
                    progress.configure(mode="determinate", maximum=total)
                progress.configure(value=total - left)

                size = float(bytes_left)
                for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
                    if size < 1024 or unit == "ТБ":
                        break
                    size /= 1024
                done = total - left
                status.set(
                    f"Скопировано: ≈ {done} из {total} файлов\n"
                    + (
                        f"Осталось: ≈ {left} файлов · {size:.1f} {unit}"
                        if left else "Завершаем копирование…"
                    )
                )
            root.after(100, poll_result)
            return

        code, log, error = message

        busy = False
        stop_button.state(["disabled"])
        progress.stop()
        for control in controls:
            control.state(["!disabled"])

        last_log = log if log.is_file() else None
        log_button.configure(state="normal" if last_log else "disabled")
        next_log = new_log_path()
        refresh_preview()

        if error is not None:
            status.set("Не удалось запустить копирование.")
            messagebox.showerror("Ошибка запуска", error, parent=root)
        elif code == "stopped":
            status.set("Операция остановлена. Уже внесённые изменения не отменены.")
        elif code == 0:
            status.set("Ничего не скопировано. Если ожидали новые файлы, проверьте журнал.")
        elif code == 1:
            status.set("Копирование завершено без ошибок.")
        elif code == 2:
            status.set("Ничего не скопировано. Лишние файлы или папки в «Куда» оставлены.")
        elif code == 3:
            status.set("Файлы скопированы. Лишние файлы или папки в «Куда» оставлены.")
        elif 2 <= code < 8:
            status.set(f"Ошибок копирования нет (код {code}). Подробности в журнале.")
        else:
            hint = "Откройте журнал." if last_log else "Журнал не был создан."
            status.set(f"Robocopy сообщил об ошибке (код {code}). {hint}")

    def confirm_copy(src, dst, rule):
        dialog = tk.Toplevel(root)
        dialog.withdraw()
        dialog.title("Подтвердите копирование")
        dialog.transient(root)
        dialog.minsize(560, 0)

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        for row, (label, path) in enumerate((("Откуда:", src), ("Куда:", dst))):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w")
            entry = ttk.Entry(frame)
            entry.insert(0, str(path))
            entry.configure(state="readonly")
            entry.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
            entry.xview_moveto(0)

        ttk.Label(frame, text=rule, wraplength=500).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 12)
        )

        confirmed = False

        def accept():
            nonlocal confirmed
            confirmed = True
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="Копировать", command=accept).pack(side="left")
        cancel = ttk.Button(buttons, text="Отмена", command=dialog.destroy)
        cancel.pack(side="left", padx=(8, 0))

        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.update_idletasks()
        width = max(660, dialog.winfo_reqwidth())
        height = dialog.winfo_reqheight()
        x = root.winfo_rootx() + (root.winfo_width() - width) // 2
        y = root.winfo_rooty() + (root.winfo_height() - height) // 2
        dialog.geometry(f"{width}x{height}+{x}+{y}")
        dialog.deiconify()
        dialog.wait_visibility()
        dialog.grab_set()
        cancel.focus_set()
        root.wait_window(dialog)
        return confirmed

    def start():
        nonlocal busy, last_log
        if busy:
            return
        try:
            settings = get_settings()
            if not source.get() or not destination.get():
                raise ValueError("Выберите обе папки: «Откуда» и «Куда».")
            src = Path(validate_folder_value(source.get())).resolve(strict=True)
            parent = Path(validate_folder_value(destination.get())).resolve(strict=True)
            if not src.is_dir() or not parent.is_dir():
                raise ValueError("Выберите две существующие папки.")

            dst = target_folder(src, parent).resolve(strict=False)
            if dst.exists() and not dst.is_dir():
                raise ValueError(f"На месте папки назначения уже есть файл:\n{dst}")
            if src == dst or src in dst.parents or dst in src.parents:
                raise ValueError("Папки должны быть разными и не вложенными друг в друга.")
            if src == Path(src.anchor):
                raise ValueError("Выберите папку на диске, а не весь диск целиком.")
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Проверьте папки и настройки", str(exc), parent=root)
            return

        rule = (
            "ВНИМАНИЕ: отличающиеся файлы в «Куда» могут быть заменены файлами из «Откуда»."
            if settings["replace"]
            else "Существующие файлы в «Куда» изменяться не будут."
        )
        if not confirm_copy(src, dst, rule):
            return

        command = build_command(src, dst, settings, next_log)
        busy = True
        last_log = None
        for control in controls:
            control.state(["disabled"])
        log_button.configure(state="disabled")
        show_command(subprocess.list2cmdline(command))
        status.set("Идёт копирование… Не отключайте диски.")
        status.set("Подсчитываем файлы к копированию…")
        progress.configure(mode="indeterminate", value=0)
        progress.start(12)
        stop_event.clear()
        stop_button.state(["!disabled"])
        threading.Thread(
            target=worker, args=(command, next_log, src, dst), daemon=True
        ).start()
        root.after(200, poll_result)

    def close():
        if busy:
            messagebox.showinfo("Идёт копирование", "Дождитесь завершения операции.", parent=root)
        else:
            root.destroy()

    copy_button = ttk.Button(actions, text="Копировать", command=start)
    copy_button.pack(side="left")
    controls.append(copy_button)

    def request_stop():
        stop_event.set()
        stop_button.state(["disabled"])
        status.set("Останавливаем…")

    stop_button = ttk.Button(
        actions, text="Остановить", command=request_stop, state="disabled"
    )
    stop_button.pack(side="left", padx=(8, 0))

    log_button = ttk.Button(
        actions, text="Открыть журнал", command=open_log, state="disabled"
    )
    log_button.pack(side="left", padx=8)

    for variable in (source, destination, *variables.values()):
        variable.trace_add("write", refresh_preview)
    use_source_name.trace_add("write", refresh_preview)
    refresh_preview()
    root.protocol("WM_DELETE_WINDOW", close)

    repo = "Zapzatron/Robocopy_GUI"
    update_prefs = log_dir.parent / "update_settings.json"
    update_result = queue.Queue()

    try:
        saved = json.loads(update_prefs.read_text(encoding="utf-8"))
        auto_enabled = (
            saved.get("check_on_startup", True) is not False
            if isinstance(saved, dict) else True
        )
    except (OSError, ValueError):
        auto_enabled = True

    auto_update = tk.BooleanVar(value=auto_enabled)

    def save_update_pref():
        try:
            update_prefs.parent.mkdir(parents=True, exist_ok=True)
            update_prefs.write_text(
                json.dumps({"check_on_startup": auto_update.get()}),
                encoding="utf-8",
            )
        except OSError as exc:
            auto_update.set(not auto_update.get())
            messagebox.showerror(
                "Настройки обновлений", f"Не удалось сохранить настройку:\n{exc}",
                parent=root,
            )

    def check_update_worker():
        try:
            update_result.put((find_update(repo, version), None))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # print(exc)
            update_result.put((None, str(exc)))

    def show_update_result(manual):
        if busy:
            root.after(1000, show_update_result, manual)
            return
        try:
            tag, error = update_result.get_nowait()
        except queue.Empty:
            root.after(250, show_update_result, manual)
            return

        try:
            if tag:
                if messagebox.askyesno(
                    "Доступно обновление",
                    f"Вышла версия {tag}. Открыть страницу загрузки?",
                    parent=root,
                ):
                    webbrowser.open(f"https://github.com/{repo}/releases/latest")
            elif manual and error is not None:
                messagebox.showwarning(
                    "Обновления", f"Не удалось проверить обновления:\n{error}",
                    parent=root,
                )
            elif manual:
                messagebox.showinfo("Обновления", "Новой версии нет.", parent=root)
        finally:
            check_button.configure(text="Проверить сейчас", state="normal")

    def start_update_check(manual=False):
        check_button.configure(text="Проверяем…", state="disabled")
        threading.Thread(target=check_update_worker, daemon=True).start()
        root.after(250, show_update_result, manual)

    updates = ttk.LabelFrame(help_tab, text="Обновления", padding=10)
    updates.pack(anchor="w", pady=(16, 0))

    ttk.Checkbutton(
        updates,
        text="Проверять обновления при запуске",
        variable=auto_update,
        command=save_update_pref,
    ).pack(anchor="w")

    check_button = ttk.Button(
        updates, text="Проверить сейчас",
        command=lambda: start_update_check(manual=True),
    )
    check_button.pack(anchor="w", pady=(8, 0))
    controls.append(check_button)

    if auto_update.get():
        root.after_idle(start_update_check)

    root.mainloop()


if __name__ == "__main__":
    main()