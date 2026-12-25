"""Keep a second NTFS name for the latest verified Hasleo full image."""
from __future__ import annotations

import ctypes
import json
import os
import re
import runpy
import sqlite3
import stat
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

GUID = "{00000000-0000-0000-0000-000000000000}"
VOLUME = ""
DATABASE = "file:C:/ProgramData/Hasleo%20Backup%20Suite/OperationLog.db?mode=ro"
TASK = "ExampleBackup"
ROOT = Path("E:/BackupDrive")
SOURCE = ROOT / "Hasleo" / TASK
GUARD = ROOT / "LastVerified"
FULL = re.compile(re.escape(TASK) + r"_(\d{8})_Full_V(\d+)_(\d+)\.DBI", re.I)
HOME = Path(__file__).resolve().parent
LOG = HOME / "Hasleo-Guard.log"
LAST = HOME / "Hasleo-LastEvent.txt"
REPORT = HOME / "Последний результат Hasleo.txt"
DB_FOLDER = Path("C:/ProgramData/Hasleo Backup Suite")


def require_plain(path):
    if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise RuntimeError(f"Unexpected reparse point: {path}")


def successful_runs(rows):
    # Events observed on this installation: start, check start, check end, finish.
    run = []
    for row in rows:
        kind, when, status, result, data = row
        if kind == 1:
            run = []
            folder = (data or b"").decode("utf-16le", "replace").split("\0", 1)[0]
            if Path(folder) != SOURCE:
                continue
        if status != 0 or result != 0:
            run = []
            continue
        if kind == 1 or run:
            run.append((kind, datetime.fromisoformat(when)))
        if kind == 2:
            if [event[0] for event in run] == [1, 24, 25, 2]:
                yield run[0][1], run[1][1], run[2][1]
            run = []


def find_verified(rows, folder):
    files = []
    for path in folder.glob("*.DBI"):
        match = FULL.fullmatch(path.name)
        if not match:
            continue
        require_plain(path)
        info = path.stat()
        if info.st_size:
            files.append((path, match, datetime.fromtimestamp(info.st_ctime), datetime.fromtimestamp(info.st_mtime)))

    for start, check_start, checked in reversed(list(successful_runs(rows))):
        matches = [(p, m) for p, m, created, modified in files
                   if start - timedelta(seconds=2) <= created <= check_start + timedelta(seconds=2)
                   and modified <= checked + timedelta(seconds=2)]
        if not matches:
            continue
        versions = {(m[1], m[2]) for _, m in matches}
        if len(versions) != 1 or sorted(int(m[3]) for _, m in matches) != list(range(1, len(matches) + 1)):
            raise RuntimeError("Unexpected image part sequence")
        return checked, [p for p, _ in matches]
    return None, []


def protect(guard, checked, files):
    guard.mkdir(exist_ok=True)
    require_plain(guard)
    state_path = guard / "verified.json"
    old = {}
    if state_path.exists():
        require_plain(state_path)
        old = json.loads(state_path.read_text(encoding="utf-8"))
        if old.get("task") != GUID:
            raise RuntimeError("Unexpected guard ownership")
        if datetime.fromisoformat(old["checked"]) > checked:
            raise RuntimeError("The protected image is newer than the available record.")

    links = []
    for source in files:
        if not FULL.fullmatch(source.name):
            raise RuntimeError("Unexpected image name")
        destination = guard / source.name
        if not destination.exists():
            os.link(source, destination)
        require_plain(destination)
        if not os.path.samefile(source, destination):
            raise RuntimeError("Guard path points to another file")
        info = destination.stat()
        links.append({"name": source.name, "id": info.st_ino, "bytes": info.st_size})

    state = {"task": GUID, "checked": checked.isoformat(), "protected": links}
    if old == state:
        return
    temporary = guard / "verified.json.new"
    if temporary.exists():
        require_plain(temporary)
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, state_path)

    # Release only links we created, after the new version is protected.
    current_names = {item["name"] for item in links}
    for item in old.get("protected", []):
        name = item["name"]
        if not FULL.fullmatch(name) or name in current_names:
            continue
        old_link = guard / name
        if not old_link.exists():
            continue
        require_plain(old_link)
        info = old_link.stat()
        if info.st_ino == item["id"] and info.st_size == item["bytes"] and info.st_nlink > 1:
            old_link.unlink()


def read_events():
    with closing(sqlite3.connect(DATABASE, uri=True, timeout=10)) as db:
        return list(db.execute("""
            SELECT o.operation_type, o.operation_time, o.operation_status,
                   o.operation_result, o.additional_data
            FROM operation AS o JOIN task AS t ON o.task_id = t.id
            WHERE lower(t.guid) = ? AND o.operation_type IN (1, 24, 25, 2)
            ORDER BY o.id
        """, (GUID,)))


def update_guard(rows):
    volume = ctypes.create_unicode_buffer(128)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW("E:\\", volume, len(volume)):
        return None, 0
    if volume.value.lower() != VOLUME.lower():
        return None, 0
    for directory in (ROOT, ROOT / "Hasleo", SOURCE):
        require_plain(directory)
    checked, images = find_verified(rows, SOURCE)
    if images:
        protect(GUARD, checked, images)
    return checked, sum(p.stat().st_size for p in images)


def log(message):
    with LOG.open("a", encoding="utf-8") as out:
        print(datetime.now().astimezone().isoformat(timespec="seconds"), message, file=out)


def notify(message, ok):
    # Acknowledging a message never terminates or blocks the directory watcher.
    threading.Thread(target=ctypes.windll.user32.MessageBoxW, daemon=True,
                     args=(None, message, "BackupDrive — Hasleo", 0x40 if ok else 0x30)).start()


def result_message(rows, checked, size):
    last = rows[-1]
    if last[2] == 1 and last[3] == 0x010C001000000000:
        return "Запуск Hasleo отменён. Новый проверенный образ не создан.", False
    if last[2] or last[3]:
        return f"Задача Hasleo завершилась с ошибкой 0x{last[3]:016X}. Откройте журнал Hasleo.", False
    # Do not use a previous success to confirm a new, unverified backup.
    start = max((i for i, row in enumerate(rows) if row[0] == 1), default=len(rows))
    run = next(successful_runs(rows[start:]), None)
    if not run or not size or checked != run[2]:
        return "Проверка нового полного образа или его защита не подтверждена. Проверьте журнал Hasleo и диск E:.", False
    return (f"Полный образ Windows проверен. Размер {size / 2**30:.2f} ГиБ.\n"
            "На HDD обновлена защитная ссылка LastVerified."), True


def verify_volume():
    volume = ctypes.create_unicode_buffer(128)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW("E:\\", volume, len(volume)) or volume.value.lower() != VOLUME.lower():
        raise RuntimeError("HDD BackupDrive недоступен")
    for folder in (ROOT,ROOT/"Hasleo",SOURCE,GUARD):
        require_plain(folder)


rotate = runpy.run_path(str(HOME / "rotate_verified.py"))["rotate"]


def handle_events():
    rows = read_events()
    checked, size = update_guard(rows)
    if checked:
        log(f"Защищён образ от {checked.isoformat()}, {size} байт.")
    else:
        log("Ожидание HDD BackupDrive или проверенного образа.")
    if not rows or rows[-1][0] != 2:
        return
    stamp = rows[-1][1]
    previous = LAST.read_text(encoding="utf-8").strip() if LAST.exists() else None
    if previous == stamp:
        return
    if previous is not None:
        message, ok = result_message(rows, checked, size)
        if ok:
            try:
                rotate(HOME,SOURCE,GUARD,FULL,GUID,DATABASE,checked,verify_volume,log)
            except Exception as error:
                log("Не подтверждена очистка. " + repr(error))
                message += "\nОчистка предыдущей копии не подтверждена. Проверьте Hasleo-Guard.log."
                ok = False
        REPORT.write_text(stamp + "\n" + message + "\n", encoding="utf-8-sig")
        log(message.replace("\n", " "))
        notify(message, ok)
    # On first installation only, do not announce a historical operation.
    LAST.write_text(stamp, encoding="utf-8")


def on_change():
    # A busy database or a disconnected disk must not end the subscription.
    try:
        handle_events()
    except Exception as error:
        log(f"Повтор после сбоя при обработке события. {error!r}")
        time.sleep(5)
        try:
            handle_events()
        except Exception as retry:
            log(f"Не удалось подтвердить защиту. {retry!r}")
            notify("Не удалось подтвердить защиту образа. Проверьте HDD и журнал\n" + str(LOG), False)


def watch(folder, callback):
    # Wait on a Windows change handle, never on a periodic timer.
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.FindFirstChangeNotificationW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint]
    k.FindFirstChangeNotificationW.restype = ctypes.c_void_p
    k.FindNextChangeNotification.argtypes = [ctypes.c_void_p]
    k.FindCloseChangeNotification.argtypes = [ctypes.c_void_p]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    handle = k.FindFirstChangeNotificationW(str(folder), False, 0x01 | 0x08 | 0x10)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        callback()
        while True:
            if k.WaitForSingleObject(handle, 0xFFFFFFFF) != 0:
                raise ctypes.WinError(ctypes.get_last_error())
            if not k.FindNextChangeNotification(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            time.sleep(3)  # Let Hasleo commit a group of events before reading it.
            callback()
    finally:
        k.FindCloseChangeNotification(handle)


if __name__ == "__main__":
    if not VOLUME or GUID == "{00000000-0000-0000-0000-000000000000}" or TASK == "ExampleBackup":
        sys.exit("Configure GUID, VOLUME, TASK and ROOT before use. Read the rotation notes first.")
    if sys.argv[1:] == ["--watch"]:
        try:
            log(f"Запущена защита Hasleo с очисткой после проверки. PID {os.getpid()}.")
            watch(DB_FOLDER, on_change)
        except Exception as error:
            log(f"Защита остановлена. {error!r}")
            sys.exit(1)  # Task Scheduler can restart the watcher.
    else:
        checked, size = update_guard(read_events())
        if checked:
            print(f"Verified {checked.isoformat()}. Guarded {size} bytes.")
