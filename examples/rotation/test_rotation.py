from contextlib import closing
import json,os,runpy,sqlite3,tempfile,time,unittest
from datetime import datetime
from pathlib import Path
src=Path(__file__).resolve().parent
guard=runpy.run_path(str(src/"Protect-HasleoImage.py"))
util=runpy.run_path(str(src/"rotate_verified.py"))


class TestRotation(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.source=self.root/"images"
        self.links=self.root/"links"
        self.source.mkdir()
        self.task=guard["GUID"]
        self.old=self.source/(guard["TASK"]+"_20240101_Full_V2_1.DBI")
        self.new=self.source/(guard["TASK"]+"_20240108_Full_V3_1.DBI")
        self.old.write_bytes(b"old")
        self.start=int(time.time())
        import ctypes,msvcrt
        created=ctypes.c_longlong((self.start-3600+11644473600)*10**7)
        with self.old.open("r+b") as f:
            handle=ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno()))
            if not ctypes.windll.kernel32.SetFileTime(handle,ctypes.byref(created),None,None):
                raise ctypes.WinError()
        self.dt=lambda offset:datetime.fromtimestamp(self.start+offset)
        self.old_checked=self.dt(-120)
        guard["protect"](self.links,self.old_checked,[self.old])
        self.state=self.root/"Hasleo-Rotation.json"
        self.state.write_text(json.dumps(dict(task=self.task,event=17,checked=self.old_checked.isoformat(),image=util["identity"](self.old))))
        self.new.write_bytes(b"new")
        os.utime(self.new,(self.start+10,self.start+10))
        self.db=self.root/"db.sqlite"
        self.url=self.db.as_uri()+"?mode=ro"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript("create table task(id,guid);create table operation(id,task_id,operation_type,operation_time,operation_status,operation_result,additional_data);")
            c.execute("insert into task values(1,?)",(self.task,))
            for i,(kind,offset) in enumerate([(1,0),(24,10),(25,20),(2,20)]):
                c.execute("insert into operation values(?,1,?,?,0,0,?)",(18+i,kind,str(self.dt(offset)),str(self.source).encode("utf-16le")))
        self.checked=self.dt(20)
        guard["protect"](self.links,self.checked,[self.new])
        self.volume=lambda:None
    def execute(self):
        guard["rotate"](self.root,self.source,self.links,guard["FULL"],self.task,self.url,self.checked,self.volume,lambda _:None,1)
    def sql(self,s):
        with closing(sqlite3.connect(self.db)) as c, c:c.execute(s)
    def blocked(self):
        try:self.execute()
        except RuntimeError:pass
        self.assertTrue(self.old.exists() and self.new.exists())
    def test_failed(self):
        self.sql("update operation set operation_status=1 where id=20")
        self.blocked()
    def test_incomplete(self):
        self.sql("delete from operation where id=20")
        self.blocked()
    def test_unrelated_error_inside(self):
        self.sql("insert into operation values(19.5,1,31,'',2,1,null)")
        self.blocked()
    def test_unrelated_error_after(self):
        self.sql("insert into operation values(22,1,31,'',2,1,null)")
        self.blocked()
    def test_new_start(self):
        self.sql("insert into operation values(22,1,1,'',0,0,null)")
        self.blocked()
    def test_swapped(self):
        self.old.rename(self.root/"original")
        self.old.write_bytes(b"old")
        self.blocked()
    def test_changed_disk(self):
        self.volume=lambda:util["ensure"](False,"volume")
        self.blocked()
    def test_parts(self):
        self.new.with_name(self.new.name.replace("V3_1","V3_2")).write_bytes(b"part")
        self.blocked()
    def test_delta(self):
        (self.source/"delta.DBI").write_bytes(b"delta")
        self.blocked()
    def test_new_link(self):
        link=self.links/self.new.name
        link.unlink()
        link.write_bytes(b"new")
        self.blocked()
    def test_wrong_task(self):
        self.sql("update task set guid='foreign'")
        self.blocked()
    def test_historical(self):
        self.sql("update operation set id=id-4")
        self.blocked()
    def test_success(self):
        extra=self.source/self.old.name.replace("V2_1","V1_1")
        os.link(self.old,extra)
        self.blocked()
        extra.unlink()
        self.execute()
        self.assertFalse(self.old.exists())
        self.assertTrue(os.path.samefile(self.new,self.links/self.new.name))
        self.execute()
        self.assertTrue(self.new.exists())


if __name__=="__main__":unittest.main()
