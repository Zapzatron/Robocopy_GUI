"""
Robocopy_GUI
Copyright (C) 2026-Present Klochay Alexander

This file is part of Robocopy_GUI.
It is licensed under the GNU General Public License v3.0 or later.
See the LICENSE file for details.
"""

import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from robocopy_core import DEFAULTS, build_command, validate_copy_paths


class CopyPathTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.src = self.base / "source"
        self.parent = self.base / "destination"
        self.src.mkdir()
        self.parent.mkdir()

    def validate(self, parent, *, use_source_name):
        return validate_copy_paths(
            str(self.src), str(parent), use_source_name=use_source_name
        )

    def test_unchecked_copies_into_selected_folder(self):
        """Без галочки итоговый путь совпадает с выбранной папкой назначения."""
        self.assertEqual(
            self.validate(self.parent, use_source_name=False),
            (self.src, self.parent),
        )

    def test_checked_uses_same_subfolder_on_repeat(self):
        """С галочкой имя источника добавляется один раз, даже если подпапка уже есть."""
        expected = self.parent / self.src.name

        self.assertFalse(expected.exists())
        self.assertEqual(
            self.validate(self.parent, use_source_name=True),
            (self.src, expected),
        )
        self.assertFalse(expected.exists())  # Проверка сама не создаёт папку.

        expected.mkdir()  # Имитируем результат первого запуска.
        self.assertEqual(
            self.validate(self.parent, use_source_name=True),
            (self.src, expected),
        )

    def test_final_destination_cannot_equal_source(self):
        """Запуск запрещён, если итоговая папка совпадает с источником."""
        with self.assertRaisesRegex(ValueError, "не вложенными"):
            self.validate(self.src, use_source_name=False)

        # Родитель отличается от источника, но галочка даёт тот же путь.
        with self.assertRaisesRegex(ValueError, "не вложенными"):
            self.validate(self.src.parent, use_source_name=True)

    def test_final_destination_cannot_be_inside_source(self):
        """Запуск запрещён, если итоговая папка вложена в источник, даже если её ещё нет."""
        child = self.src / "child"
        child.mkdir()
        with self.assertRaisesRegex(ValueError, "не вложенными"):
            self.validate(child, use_source_name=False)

        # Итоговая подпапка ещё не существует, но тоже находится в источнике.
        with self.assertRaisesRegex(ValueError, "не вложенными"):
            self.validate(self.src, use_source_name=True)

    def test_final_destination_cannot_contain_source(self):
        """Запуск запрещён, если итоговая папка содержит источник."""
        with self.assertRaisesRegex(ValueError, "не вложенными"):
            self.validate(self.src.parent, use_source_name=False)


class CommandTests(unittest.TestCase):
    def test_copy_modes_and_forbidden_flags(self):
        """/XC, /XN и /XO есть только в режиме без замены; удаления и перемещения нет в обоих режимах."""
        no_replace = {"/XC", "/XN", "/XO"}
        forbidden = {"/MIR", "/PURGE", "/MOVE", "/MOV"}

        for replace in (False, True):
            with self.subTest(replace=replace):
                command = build_command(
                    "robocopy.exe", "source", "destination",
                    {**DEFAULTS, "replace": replace}, "copy.log",
                )
                flags = {arg.split(":", 1)[0].upper() for arg in command[3:]}

                self.assertEqual(
                    flags & no_replace, set() if replace else no_replace
                )
                self.assertFalse(flags & forbidden)


@unittest.skipUnless(os.name == "nt", "Требуется Windows")
class RobocopyIntegrationTests(unittest.TestCase):
    def test_add_only_then_replace(self):
        """Robocopy добавляет новый файл без замены, а в режиме замены обновляет существующий."""
        system_root = os.environ.get("SystemRoot")
        if not system_root:
            self.skipTest("Не задан SystemRoot")

        exe = Path(system_root) / "System32" / "robocopy.exe"
        if not exe.is_file():
            self.skipTest("Не найден robocopy.exe")

        with TemporaryDirectory() as temp:
            base = Path(temp)
            src, dst = base / "source", base / "destination"
            src.mkdir()
            dst.mkdir()
            src, dst = validate_copy_paths(
                str(src), str(dst), use_source_name=False
            )

            src_conflict = src / "existing.txt"
            dst_conflict = dst / "existing.txt"
            src_conflict.write_bytes(b"new")
            dst_conflict.write_bytes(b"old")
            (src / "added.txt").write_bytes(b"added")
            (dst / "extra.txt").write_bytes(b"keep")

            # Размер одинаковый, но источник новее на сутки.
            older = 1_700_000_000
            newer = older + 86_400
            os.utime(dst_conflict, (older, older))
            os.utime(src_conflict, (newer, newer))
            original_mtime = dst_conflict.stat().st_mtime_ns

            def run_copy(*, replace):
                log = base / ("replace.log" if replace else "add-only.log")
                command = build_command(
                    exe, src, dst,
                    {**DEFAULTS, "replace": replace}, log,
                )
                result = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                if not 0 <= result.returncode < 8:
                    details = (
                        log.read_text(encoding="utf-16", errors="replace")
                        if log.is_file() else "Журнал не создан."
                    )
                    self.fail(f"Robocopy: код {result.returncode}\n{details}")

            run_copy(replace=False)
            self.assertEqual((dst / "added.txt").read_bytes(), b"added")
            self.assertEqual(dst_conflict.read_bytes(), b"old")
            self.assertEqual(dst_conflict.stat().st_mtime_ns, original_mtime)
            self.assertEqual((dst / "extra.txt").read_bytes(), b"keep")

            run_copy(replace=True)
            self.assertEqual(dst_conflict.read_bytes(), b"new")
            self.assertEqual((dst / "extra.txt").read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()