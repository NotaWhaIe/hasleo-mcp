"""Event-driven retirement of a single prior, local-manifest-pinned full image."""
import json
import os
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timedelta


def ensure(ok, why):
    if not ok:
        raise RuntimeError("Очистка Hasleo остановлена. " + why)


def identity(path):
    s = path.lstat()
    ensure(stat.S_ISREG(s.st_mode) and not s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
           "Путь не является обычным файлом")
    return dict(name=path.name, id=s.st_ino, bytes=s.st_size, modified=s.st_mtime_ns)


def recent(url, task):
    with closing(sqlite3.connect(url, uri=True, timeout=5)) as db:
        return db.execute("""SELECT o.id,operation_type,operation_time,operation_status,operation_result,additional_data
        FROM operation o JOIN task t ON o.task_id=t.id WHERE lower(t.guid)=?
        ORDER BY o.id DESC LIMIT 4""", (task,)).fetchall()[::-1]


def validate(source, guard, pattern, task, old, rows, checked, minimum):
    ensure(len(rows)==4 and [r[1] for r in rows]==[1,24,25,2] and
           all(r[3:5]==(0,0) for r in rows), "Нет завершённой успешной проверки")
    ensure(rows[0][0]>old["event"] and old["task"]==task, "Старые события")
    ensure(str(source).casefold()==rows[0][5].decode("utf-16le").split("\0")[0].casefold(), "Другая папка")
    start, verification, end, finish = [datetime.fromisoformat(r[2]) for r in rows]
    ensure(datetime.fromisoformat(old["checked"]) < start < verification < end <= finish and
           end==checked, "Время проверки не совпадает")
    state_path=guard/"verified.json"
    identity(state_path)
    state=json.loads(state_path.read_text(encoding="utf-8"))
    ensure(state["task"]==task and state["checked"]==end.isoformat() and
           len(state["protected"])==1,"Новая защитная ссылка не подтверждена")
    before=old["image"]
    after=state["protected"][0]
    om, nm = pattern.fullmatch(before["name"]),pattern.fullmatch(after["name"])
    ensure(om and nm and om[3]==nm[3]=="1" and int(nm[2])>int(om[2]) and
           after["id"]!=before["id"], "Нет нового независимого полного образа")
    previous, current = source/before["name"],source/after["name"]
    link=guard/after["name"]
    ensure(identity(previous)==before and previous.stat().st_nlink==1,
           "Изменилась предыдущая копия или число ссылок")
    new=identity(current)
    ensure(new==identity(link) and os.path.samefile(current,link) and current.stat().st_nlink==2 and
           all(new[k]==after[k] for k in ("name","id","bytes")) and new["bytes"]>=minimum,
           "Новая копия не совпала с защитной ссылкой")
    margin=timedelta(seconds=2)
    ensure(abs(datetime.fromtimestamp(current.stat().st_mtime)-verification)<=margin,
           "Файл изменён вне времени проверки")
    candidates=[]
    for f in source.glob("*.DBI"):
        item=identity(f)
        match=pattern.fullmatch(item["name"])
        ensure(match and match[3]=="1" and int(match[2])<=int(nm[2]), "Есть части или зависимые образы")
        created=datetime.fromtimestamp(f.stat().st_ctime)
        if created>=start-margin:
            candidates.append(f)
    ensure(candidates==[current] and datetime.fromtimestamp(current.stat().st_ctime)<=verification+margin,
           "Неоднозначный образ текущего запуска")
    return previous,dict(task=task,event=rows[-1][0],checked=end.isoformat(),image=new)


def rotate(home,source,guard,pattern,task,url,checked,check_volume,log,minimum=1024**3):
    local=home/"Hasleo-Rotation.json"
    identity(local)
    old=json.loads(local.read_text(encoding="utf-8"))
    rows=recent(url,task)
    if not rows or rows[-1][0]<=old["event"]:
        return
    check_volume()
    path,new=validate(source,guard,pattern,task,old,rows,checked,minimum)
    log("Подтверждена проверка нового образа. К удалению только предыдущий " + path.name)
    check_volume()
    ensure(recent(url,task)==rows,"Журнал изменился")
    ensure(validate(source,guard,pattern,task,old,rows,checked,minimum)==(path,new),"Файлы изменились")
    # Advance first. A crash or sharing violation may leave an extra image but cannot retarget a retry.
    tmp=home/"Hasleo-Rotation.json.new"
    with tmp.open("x", encoding="utf-8") as out:
        json.dump(new,out,ensure_ascii=False,indent=2)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp,local)
    check_volume()
    ensure(identity(source/new["image"]["name"])==new["image"] and
           identity(guard/new["image"]["name"])==new["image"] and
           recent(url,task)==rows and identity(path)==old["image"] and path.stat().st_nlink==1,
           "Не удалось повторно подтвердить файлы")
    path.unlink()
    log("Удалён предыдущий проверенный образ " + path.name)
