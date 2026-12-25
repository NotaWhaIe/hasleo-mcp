import subprocess,json,sys,pathlib
exe="HasleoMcp.Retention.exe" if sys.argv[1:2]==["--retention"] else "HasleoMcp.exe"
if exe!="HasleoMcp.exe":sys.argv.pop(1)
p=subprocess.Popen([str(pathlib.Path(__file__).with_name(exe).resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf-8")
def call(m,**params):
    p.stdin.write(json.dumps(dict(jsonrpc="2.0",method=m,params=params,id=1))+"\n")
    p.stdin.flush()
    reply=json.loads(p.stdout.readline())
    return reply['result']
print(call('initialize',protocolVersion='2025-06-18'))
print([t['name'] for t in call('tools/list')['tools']])
def run(cmd):
    name,_,value=cmd.partition(' ')
    reply=call('tools/call',name=name,arguments={'value':value} if _ else {})
    raw=reply['content'][0]['text']
    if reply['isError']:print('ERROR',raw);return
    try:v=json.loads(raw)
    except ValueError: print(raw);return
    rows=v.get('result',{}).pop('rows',[])
    if "png" in v.get("result",{}):
        import base64
        path=pathlib.Path(__file__).with_name('compression.png')
        path.write_bytes(base64.b64decode(v["result"].pop("png"),validate=True))
        print(path)
    print(v)
    for r in rows: print(r['kind'],r['id'],r['label'],r['state'],'TASK' if r['taskNameMatch'] else '', 'disabled' if not r['enabled'] else '')
try:
    if sys.argv[1:]==["--test"]:
        def test(name,expected,**args):
            data=call('tools/call',name=name,arguments=args)
            assert data['isError']==expected,(name,data)
            return data['content'][0]['text']
        status=json.loads(test("status",False))
        assert not status["active"]
        assert status["sha256"] is None or len(status["sha256"])==64
        for name in ("inspect","options","cancel","run","delete","edit_task","schedule","advanced","commands"):
            test(name,True)
        test("save",True,value="0"*64)
        test("session_start",True,extra=True)
        test("description",True,value="bad\ninput")
        test("set_flag",True,value="x"*161)
        test("session_end",False)
        print("PASS")
    else:
        for c in sys.argv[1:]:run(c)
    while sys.argv[1:]!=["--test"]:
        cmd=input('mcp> ')
        if cmd=='quit':break
        run(cmd)
finally:
    p.stdin.close();p.wait(timeout=6)
