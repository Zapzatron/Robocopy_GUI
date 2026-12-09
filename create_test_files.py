from pathlib import Path

# amount_of_files = 10000
amount_of_files = 1000
# 1 МБ = 1048576; 1 КБ = 1024
size_in_bytes = 1048576
# size_in_bytes = 1024
# size_in_bytes = 1

steps_to_log = amount_of_files * 25 // 100

output_dir = Path("local/test_files")
output_dir.mkdir(parents=True, exist_ok=True)

# Создаём буфер заданного размера
buffer = bytes(size_in_bytes)

# Генерируем файлы
for i in range(1, amount_of_files + 1):
    if amount_of_files > 10000 and i % 2500 == 0:
        print(f"Создано {i} файлов из {amount_of_files}")
    elif i % steps_to_log == 0:
        print(f"Создано {i} файлов из {amount_of_files}")

    file_path = output_dir / f"file_{i}.txt"
    file_path.write_bytes(buffer)

copy_dir = Path("local/test_files_copy")
try:
    copy_dir.rmdir()
except FileNotFoundError:
    pass
copy_dir.mkdir(parents=True, exist_ok=True)