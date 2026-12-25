using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Threading;
using System.Windows.Automation;
using System.Security.Cryptography;
using System.Xml;
using System.Runtime.InteropServices;
using A=System.Windows.Automation.AutomationElement;

static class Hasleo {
    const string Exe=@"C:\Program Files\Hasleo\Hasleo Backup Suite\bin\BackupMainUI.exe";
    const string Config=@"C:\ProgramData\Hasleo Backup Suite\TaskConfig.xml";
    static readonly string Task="";
    static readonly string Id="";
    static Process app;
    static string staged, baseline;
    static bool owned;
    static string dialog;
    static string pending;
    static A editorButton;
    static string DialogClass(){return dialog=="options"?"CBackupOptionsDlg":"CBackupScheduleOperationDlg";}
    static A[] Dialog(A[] nodes){
        if(dialog==null)throw new Exception("No open settings dialog");
        var dlg=Unique(nodes,e=>e.Current.ClassName==DialogClass(),"Settings dialog");
        return dlg.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<A>().Where(e=>e.Current.ProcessId==app.Id&&!e.Current.IsOffscreen&&!e.Current.IsPassword).ToArray();
    }
    static void CheckOwner(A[] nodes){
        Editor(nodes);
        if(!owned||baseline!=Hash()||!nodes.Any(e=>Automation.Compare(e,editorButton)))throw new Exception("Open a fresh editor via edit_task first");
    }
    static void Tab(A[] nodes,string name){
        if(dialog!="options"||pending!=null)throw new Exception("Open backup options without pending changes");
        var btn=Unique(Dialog(nodes),e=>e.Current.ClassName=="CBackupOptionsButton"&&e.FindAll(TreeScope.Children,Condition.TrueCondition).Cast<A>().Any(l=>l.Current.Name==name&&l.Current.AutomationId.EndsWith("labelOptionsButtonText")),"Options tab");
        if(((TogglePattern)btn.GetCurrentPattern(TogglePattern.Pattern)).Current.ToggleState!=ToggleState.On)Click(btn);
        if(((TogglePattern)btn.GetCurrentPattern(TogglePattern.Pattern)).Current.ToggleState!=ToggleState.On)throw new Exception("Tab not confirmed");
    }
    static void Flag(A[] nodes,string value,bool change){
        CheckOwner(nodes);
        var pair=value.Split('=');
        if(pair.Length!=2||(pair[1]!="on"&&pair[1]!="off"))throw new Exception("Expected flag=on or flag=off");
        string title;
        switch(pair[0]){
            case "delete_on_low_space":title="Удалять старые резервные копии при недостатке места на целевом диске";break;
            case "full_retention":
                if(pair[1]!="off")throw new Exception("Only disabling count/age cleanup supported");
                title="Полный";break;
            case "keep_first":title="Всегда сохранять первую резервную копию";break;
            case "verify":title="Проверять целостность файлов образов с резервными копиями по завершении";break;
            default:throw new Exception("Unsupported flag");
        }
        if(dialog!=(pair[0]=="verify"?"options":"schedule"))throw new Exception("Wrong dialog");
        var box=Unique(Dialog(nodes),e=>e.Current.ClassName=="QCheckBox"&&e.Current.Name.Replace("-"," ").Trim()==title,"Checkbox "+title);
        var toggle=(TogglePattern)box.GetCurrentPattern(TogglePattern.Pattern);
        var target=pair[1]=="on"?ToggleState.On:ToggleState.Off;
        if(toggle.Current.ToggleState!=target&&change&&toggle.Current.ToggleState!=ToggleState.Indeterminate){
            if(!box.Current.IsEnabled)throw new Exception("Inactive setting");
            toggle.Toggle();Thread.Sleep(550);
        }
        if(toggle.Current.ToggleState!=target)throw new Exception("Setting not verified");
    }
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    static A CompressionBox(A[] nodes){
        if(dialog!="options")throw new Exception("Open backup options first");
        return Unique(Dialog(nodes),e=>e.Current.ClassName=="CComboBox"&&e.Current.Name=="Сжатие"&&e.Current.IsEnabled,"Compression");
    }
    static string Compression(A box){
        var choices=new[]{"Слабое","Среднее","Сильное"};
        var value=Value(box);
        if(choices.Contains(value))return value;
        object sel;
        if(box.TryGetCurrentPattern(SelectionPattern.Pattern,out sel)){
            var items=((SelectionPattern)sel).Current.GetSelection();
            if(items.Length==1&&choices.Contains(items[0].Current.Name))return items[0].Current.Name;
        }
        var selected=box.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<A>().Where(item=>{
            object s;
            return choices.Contains(item.Current.Name)&&item.TryGetCurrentPattern(SelectionItemPattern.Pattern,out s)&&((SelectionItemPattern)s).Current.IsSelected;
        }).ToArray();
        return selected.Length==1?selected[0].Current.Name:"";
    }
    static object CompressionInfo(A box){
        var c=box.Current;
        var children=box.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<A>().Take(12).Select(e=>new {label=e.Current.Name,patterns=e.GetSupportedPatterns().Select(p=>p.ProgrammaticName).ToArray()}).ToArray();
        return new {compression=Compression(box),value=Value(box),patterns=box.GetSupportedPatterns().Select(p=>p.ProgrammaticName).ToArray(),children};
    }
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr hwnd,IntPtr hdc,uint flags);
    static string Readout(A[] nodes){
        var box=CompressionBox(nodes);
        var dlg=Unique(nodes,e=>e.Current.ClassName=="CBackupOptionsDlg","Backup options");
        var h=new IntPtr(dlg.Current.NativeWindowHandle);
        int pid; GetWindowThreadProcessId(h,out pid);
        if(pid!=app.Id)throw new Exception("Invalid dialog");
        var r=box.Current.BoundingRectangle;
        var pt=new Point{x=(int)r.Left,y=(int)r.Top};
        if(!ScreenToClient(h,ref pt)||pt.x<0||pt.y<0||r.Width>1800||r.Height>180)throw new Exception("Invalid area");
        var bounds=dlg.Current.BoundingRectangle;
        using(var surface=new System.Drawing.Bitmap((int)bounds.Width,(int)bounds.Height)){
            using(var g=System.Drawing.Graphics.FromImage(surface)){
                var dc=g.GetHdc();try{if(!PrintWindow(h,dc,3))throw new Exception("Readout unavailable");}finally{g.ReleaseHdc(dc);}
            }
            using(var crop=surface.Clone(new System.Drawing.Rectangle(pt.x,pt.y,(int)r.Width,(int)r.Height),surface.PixelFormat))
            using(var ms=new MemoryStream()){crop.Save(ms,System.Drawing.Imaging.ImageFormat.Png);return Convert.ToBase64String(ms.ToArray());}
        }
    }
    static void Maximum(A[] nodes){
        CheckOwner(nodes);
        var box=CompressionBox(nodes);
        string before=Compression(box);
        if(before=="")throw new Exception("Unknown current compression");
        if(before=="Сильное")throw new Exception("Maximum already selected");
        var choices=box.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<A>().ToArray();
        if(!choices.Select(e=>e.Current.Name).Where(s=>s!="").SequenceEqual(new[]{"Слабое","Среднее","Сильное"}))throw new Exception("Unrecognized list");
        var item=Unique(choices,e=>e.Current.Name=="Сильное","Strong");
        object selection;
        if(item.TryGetCurrentPattern(SelectionItemPattern.Pattern,out selection)){
            ((SelectionItemPattern)selection).Select();Thread.Sleep(400);
        }
        if(Compression(CompressionBox(All()))!="Сильное"){
            box.SetFocus();Thread.Sleep(250);
            if(!Automation.Compare(A.FocusedElement,box))throw new Exception("No focus on compression");
            var dlg=Unique(All(),e=>e.Current.ClassName=="CBackupOptionsDlg","Backup options");
            IntPtr h=new IntPtr(dlg.Current.NativeWindowHandle);
            int pid;GetWindowThreadProcessId(h,out pid);
            if(pid!=app.Id||!Automation.Compare(A.FocusedElement,box))throw new Exception("No focus");
            PostMessage(h,0x100,new IntPtr(0x23),new IntPtr(0x014F0001));
            PostMessage(h,0x101,new IntPtr(0x23),new IntPtr(unchecked((int)0xC14F0001)));
            Thread.Sleep(500);
        }
        if(Compression(CompressionBox(All()))!="Сильное")throw new Exception("Maximum not confirmed");
    }
    static string Digest(string path){
        using(var f=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))
        using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","");
    }
    public static string Hash(){return Digest(Config);}
    public static bool ConfigExists(){return File.Exists(Config);}
    public static void CheckBinding(){
        Guid id;
        if(String.IsNullOrWhiteSpace(Task)||!Guid.TryParseExact(Id,"B",out id)||id==Guid.Empty)
            throw new Exception("Set Task and Id in Hasleo.cs and rebuild before starting a session.");
    }
    static void Check(){
        CheckBinding();
        var x=new XmlDocument{XmlResolver=null};
        using(var r=XmlReader.Create(Config,new XmlReaderSettings{DtdProcessing=DtdProcessing.Prohibit,MaxCharactersInDocument=4000000}))x.Load(r);
        var tasks=x.SelectNodes("//task");
        if(tasks.Count!=1||!String.Equals(tasks[0].Attributes["id"].Value,Id,StringComparison.OrdinalIgnoreCase))throw new Exception("Task ID mismatch");
        if(app==null){
            if(Digest(Exe)!="9C37466C2D03553FB1FF5C691B0186C7E1DC4AFBBF25068917D5B1A538834818")throw new Exception("Hasleo version changed");
            int session=Process.GetCurrentProcess().SessionId;
            var found=Process.GetProcessesByName("BackupMainUI").Where(p=>p.SessionId==session).ToArray();
            if(found.Length>1)throw new Exception("Multiple instances");
            if(found.Length==0){
                Process.Start(new ProcessStartInfo(Exe){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(Exe)});
                Thread.Sleep(3500);
                found=Process.GetProcessesByName("BackupMainUI").Where(p=>p.SessionId==session).ToArray();
            }
            app=found.Single();
        }
        if(app.HasExited||!String.Equals(app.MainModule.FileName,Exe,StringComparison.OrdinalIgnoreCase))throw new Exception("Unexpected Hasleo process");
    }
    static A[] All(){
        var windows=A.RootElement.FindAll(TreeScope.Children,new PropertyCondition(A.ProcessIdProperty,app.Id)).Cast<A>();
        return windows.SelectMany(w=>w.FindAll(TreeScope.Subtree,Condition.TrueCondition).Cast<A>())
            .Where(e=>e.Current.ProcessId==app.Id&&!e.Current.IsOffscreen&&!e.Current.IsPassword).ToArray();
    }
    static A Unique(A[] nodes,Func<A,bool> predicate,string title){
        var matches=nodes.Where(predicate).ToArray();
        if(matches.Length!=1)throw new Exception(title+" matches: "+matches.Length);
        return matches[0];
    }
    [StructLayout(LayoutKind.Sequential)] struct Point {public int x,y;}
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref Point p);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,int message,IntPtr wp,IntPtr lp);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    static Hasleo(){SetProcessDPIAware();}
    static void Link(A e){
        if(e.Current.ClassName!="CHyperLinkIconBtn"||!e.Current.IsEnabled||e.Current.IsOffscreen)throw new Exception("Unavailable link");
        var root=Unique(All(),n=>n.Current.ClassName=="CMainWnd","Hasleo");
        IntPtr h=new IntPtr(root.Current.NativeWindowHandle);
        SetForegroundWindow(h);
        Thread.Sleep(400);
        var r=e.Current.BoundingRectangle;
        var pt=new Point{x=(int)(r.Left+r.Width/2),y=(int)(r.Top+r.Height/2)};
        var hit=A.FromPoint(new System.Windows.Point(pt.x,pt.y));
        if(!Automation.Compare(hit,e))throw new Exception("Settings link covered. Bring Hasleo to front.");
        int pid;GetWindowThreadProcessId(h,out pid);
        if(pid!=app.Id||!ScreenToClient(h,ref pt)||pt.x<0||pt.y<0||pt.x>32767||pt.y>32767)throw new Exception("Invalid target");
        var at=new IntPtr(pt.x|(pt.y<<16));
        if(!PostMessage(h,0x201,new IntPtr(1),at)||!PostMessage(h,0x202,IntPtr.Zero,at))throw new Exception("Link unavailable");
        Thread.Sleep(950);
    }
    static void Click(A e){
        Check();
        if(e.Current.ProcessId!=app.Id||!e.Current.IsEnabled||e.Current.IsOffscreen)throw new Exception("Inactive control");
        ((InvokePattern)e.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
        Thread.Sleep(850);
    }
    static string Value(A e){
        object v;
        return e.TryGetCurrentPattern(ValuePattern.Pattern,out v)?((ValuePattern)v).Current.Value:"";
    }
    static object Snapshot(){
        var nodes=All();
        var rows=nodes.Where(e=>e.Current.Name!=""||e.Current.ControlType==ControlType.Edit||e.Current.ControlType==ControlType.Document||e.Current.ControlType==ControlType.CheckBox||e.Current.ClassName.Contains("Edit"))
            .Take(150).Select(e=>{
                var c=e.Current;
                object t;
                string state=e.TryGetCurrentPattern(TogglePattern.Pattern,out t)?((TogglePattern)t).Current.ToggleState.ToString():"";
                return new {kind=c.ClassName,id=c.AutomationId.Split('.').Last(),label=c.Name.Length>180?c.Name.Substring(0,180):c.Name,state,enabled=c.IsEnabled,taskNameMatch=IsText(e)&&Value(e)==Task};
            }).ToArray();
        return new {taskId=Id,sha256=Hash(),dialog,rows};
    }
    static bool IsText(A e){return e.Current.ControlType==ControlType.Edit||e.Current.ControlType==ControlType.Document||e.Current.ClassName.Contains("Edit");}
    static void Editor(A[] nodes){
        Unique(nodes,e=>e.Current.Name=="Сохранить"&&e.Current.ClassName=="CPageButton","Save");
        Unique(nodes,e=>IsText(e)&&Value(e)==Task,"Task name");
    }
    static A Description(A[] nodes){
        Editor(nodes);
        var label=Unique(nodes,e=>e.Current.Name=="Описание:"&&e.Current.ClassName=="QLabel","Description label").Current.BoundingRectangle;
        return Unique(nodes,e=>{
            if(e.Current.ClassName!="CTextEdit"||!e.Current.IsEnabled||Value(e)==Task)return false;
            var r=e.Current.BoundingRectangle;
            return r.Left>=label.Right-2&&r.Top<=label.Bottom&&r.Bottom>=label.Top;
        },"Description");
    }
    static void Edit(A[] nodes){
        Unique(nodes,e=>e.Current.ClassName=="CTaskInfoCtrl","Task card");
        Unique(nodes,e=>e.Current.Name==Task&&e.Current.AutomationId.EndsWith(".labelTaskName"),"Task");
        var button=Unique(nodes,e=>e.Current.ClassName=="CTaskInfoButton"&&e.FindAll(TreeScope.Children,Condition.TrueCondition).Cast<A>().Count(l=>l.Current.Name=="Действия"&&l.Current.AutomationId.EndsWith(".labelTaskInfoButtonTitle"))==1,"Actions");
        Click(button);
        Click(Unique(All(),e=>e.Current.ClassName=="QAction"&&e.Current.Name=="Правка","Edit"));
        for(int i=0;i<30;i++){
            if(All().Any(e=>e.Current.Name=="Сохранить"))break;
            Thread.Sleep(400);
        }
        var page=All();Editor(page);
        editorButton=Unique(page,e=>e.Current.ClassName=="CPageButton"&&e.Current.Name=="Сохранить","Editor");
        owned=true;baseline=Hash();staged=null;pending=null;dialog=null;
    }
    public static object Execute(string cmd,string value){
        Check();
        if(cmd=="inspect")return Snapshot();
        var nodes=All();
        switch(cmd){
            case "compression":return CompressionInfo(CompressionBox(nodes));
            case "compression_readout":return new {png=Readout(nodes)};
            case "maximum":
                if(pending!=null||staged!=null)throw new Exception("Existing draft");
                Maximum(nodes);pending="compression";
                return CompressionInfo(CompressionBox(All()));
            case "edit_task":Edit(nodes);break;
            case "advanced":case "commands":case "filter_view": Tab(nodes,cmd=="commands"?"Команда":cmd=="filter_view"?"Фильтр":"Дополнительно");break;
            case "confirm_discard":
                Editor(nodes);
                if(dialog!=null)throw new Exception("Unexpected settings dialog");
                var msg=Unique(nodes,e=>e.Current.ClassName=="CMyMessageBox","Discard prompt");
                var content=msg.FindAll(TreeScope.Descendants,Condition.TrueCondition).Cast<A>().ToArray();
                Unique(content,e=>e.Current.ClassName=="QLabel"&&e.Current.Name.Trim()=="Все изменения будут отменены. Вы действительно хотите продолжить?","Discard editor only");
                Click(Unique(content,e=>e.Current.Name=="Да"&&e.Current.ClassName=="CWaitBtn","Confirm discard"));
                owned=false;staged=null;pending=null;
                break;
            case "disable_purge":
                if(pending!=null||staged!=null||dialog!="schedule")throw new Exception("Open schedule in a clean editor");
                Flag(nodes,"delete_on_low_space=off",true);
                Flag(All(),"full_retention=off",true);
                Flag(All(),"delete_on_low_space=off",false);
                pending="manual_retention";
                break;
            case "set_flag":
                if(pending!=null||staged!=null)throw new Exception("Only one draft per save");
                Flag(nodes,value,true);pending=value;break;
            case "options":case "schedule":
                Editor(nodes);
                if(dialog!=null)throw new Exception("Close current dialog first");
                Link(Unique(nodes,e=>e.Current.ClassName=="CHyperLinkIconBtn"&&(cmd=="options"?e.Current.Name=="Параметры копирования":e.Current.Name.StartsWith("Расписание:")),"Settings"));
                dialog=cmd;
                var opened=All();
                if(!opened.Any(e=>e.Current.ClassName==DialogClass())){dialog=null;throw new Exception("Dialog not opened");}
                Dialog(opened);
                break;
            case "preview_description": case "description":
                if(dialog!=null||nodes.Any(e=>e.Current.ClassName.EndsWith("Dlg")))throw new Exception("Close dialog first");
                if(value==null||value.Length>160||value.Any(char.IsControl))throw new Exception("Invalid description");
                var field=Description(nodes);
                if(cmd=="preview_description"){
                    string original=Value(field);
                    if(original==null||original.Length>512||value.Length==0||value==original)throw new Exception("Cannot safely test description");
                    var change=(ValuePattern)field.GetCurrentPattern(ValuePattern.Pattern);
                    try{
                        change.SetValue(value);Thread.Sleep(250);
                        if(Value(Description(All()))!=value)throw new Exception("Preview mismatch");
                    }finally{if(Value(field)==value)change.SetValue(original);}
                    Thread.Sleep(250);
                    return new {verified=true,restored=Value(Description(All()))==original,sha256=Hash()};
                }
                CheckOwner(nodes);
                ((ValuePattern)field.GetCurrentPattern(ValuePattern.Pattern)).SetValue(value);
                Thread.Sleep(300);
                if(Value(Description(All()))!=value)throw new Exception("Draft not verified");
                staged=value;
                return new {draftVerified=true,saved=false,sha256=Hash()};
            case "save":
                CheckOwner(nodes);
                if(baseline!=value)throw new Exception("Configuration mismatch");
                if(pending!=null){
                    if(pending=="compression"){
                        if(Compression(CompressionBox(nodes))!="Сильное")throw new Exception("Compression changed");
                    }else if(pending=="manual_retention"){
                        Flag(nodes,"delete_on_low_space=off",false);
                        Flag(nodes,"full_retention=off",false);
                    }else Flag(nodes,pending,false);
                    var ok=Unique(Dialog(nodes),e=>e.Current.ClassName=="CWaitBtn"&&e.Current.Name=="OK","Dialog OK");
                    Click(ok);
                    nodes=All();
                    if(nodes.Any(e=>e.Current.ClassName==DialogClass()))throw new Exception("Dialog still open");
                    pending=null;dialog=null;CheckOwner(nodes);
                }else if(dialog!=null||staged==null||Value(Description(nodes))!=staged)throw new Exception("No matching MCP draft");
                owned=false;staged=null;
                Click(Unique(nodes,e=>e.Current.ClassName=="CPageButton"&&e.Current.Name=="Сохранить","Save"));
                for(int attempt=0;attempt<24&&Hash()==baseline;attempt++)Thread.Sleep(250);
                if(Hash()==baseline)throw new Exception("Config change not confirmed. Reinspect.");
                break;
            case "cancel":
                if(dialog!=null){
                    var dismiss=Unique(Dialog(nodes),e=>e.Current.Name=="Отмена"&&e.Current.IsEnabled&&e.Current.ClassName=="CWaitBtn","Dialog cancel");
                    Click(dismiss);
                    var back=All();Editor(back);
                    if(back.Any(e=>e.Current.ClassName==DialogClass()))throw new Exception("Dialog did not close");
                    dialog=null;pending=null;break;
                }
                CheckOwner(nodes);
                var cancel=Unique(nodes,e=>e.Current.Name=="Отмена"&&e.Current.IsEnabled&&e.Current.ControlType==ControlType.Button,"Cancel");
                if(cancel.Current.ClassName=="CPageButton"){Editor(nodes);owned=false;staged=null;}
                else throw new Exception("Unknown dialog");
                Click(cancel);break;
            default:throw new Exception("Unsupported action");
        }
        return Snapshot();
    }
}
