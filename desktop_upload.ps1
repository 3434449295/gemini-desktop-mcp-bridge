# Select only staged images through a new file dialog belonging to Gemini.
# Native Chromium pickers may be owned by a separate Gemini.exe process.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class GeminiPicker {
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr window, uint which);
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool PostMessage(IntPtr h,uint msg,IntPtr w,IntPtr l);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr h,uint msg,IntPtr w,string l,uint flags,uint ms,out IntPtr result);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr h,uint msg,IntPtr w,StringBuilder l,uint flags,uint ms,out IntPtr result);
    static string Read(IntPtr h) {
        IntPtr result;
        var buf=new StringBuilder(32768);
        if(SendMessageTimeout(h,13,(IntPtr)buf.Capacity,buf,2,1500,out result)==IntPtr.Zero) throw new Exception("picker read");
        return buf.ToString();
    }
    public static void Click(IntPtr dialog,IntPtr button) {
        if(!IsChild(dialog,button) || !PostMessage(button,245,IntPtr.Zero,IntPtr.Zero)) throw new Exception("picker button");
    }
    public static void SelectFiles(IntPtr dialog,IntPtr field,IntPtr button,string files) {
        IntPtr result;
        if(!IsChild(dialog,field)||Read(field)!="") throw new Exception("picker in use");
        if(SendMessageTimeout(field,12,IntPtr.Zero,files,2,1500,out result)==IntPtr.Zero || Read(field)!=files) throw new Exception("picker mismatch");
        Click(dialog,button);
    }
}
'@
function ownedPicker($element) {
    $info=$element.Current
    if($info.ClassName -ne '#32770' -or $info.Name -notmatch '^(打开|開啟|Open)$'){return $false}
    if([GeminiPicker]::GetWindow($info.NativeWindowHandle,4) -ne $p.MainWindowHandle){return $false}
    $proc=Get-Process -Id $info.ProcessId -ErrorAction SilentlyContinue
    return ($proc -and $proc.Path -eq $p.Path)
}
function appDialogs {
    $root=[Windows.Automation.AutomationElement]::RootElement
    $roots=$root.FindAll(2,[Windows.Automation.Condition]::TrueCondition)
    @($roots)+@(elements $win) | Where-Object {ownedPicker $_} | Select-Object -First 1
}
function pickerButton($items,$id){
    $items | Where-Object {$_.Current.AutomationId -eq $id -and $_.Current.ClassName -eq 'Button'} | Select-Object -First 1
}
function Add-Images($paths) {
    if(appDialogs){throw 'dialog already open'}
    $files=foreach($path in $paths){
        $f=Get-Item -LiteralPath $path
        if($f.Directory.Parent.FullName -ne [IO.Path]::GetTempPath().TrimEnd('\') -or
           $f.Directory.Name -notmatch '^dsh-image-[\w-]+$' -or $f.Name -notmatch '^image-[1-8]\.(png|jpeg|webp)$'){throw 'not staged'}
        $f
    }
    $add=byName '^(上傳與工具|上传和工具|Uploads and tools|Add files|新增檔案)$'
    if(!$add){throw 'no add'}
    expandMenu $add
    refresh
    $upload=byName '^(上傳檔案|上传文件|Upload files|從電腦上傳|Upload from computer)([.。 ]|$)'
    if(!$upload){throw 'no upload'}
    press $upload
    for($i=0;$i -lt 30;$i++){
        Start-Sleep -Milliseconds 180
        $dialog=appDialogs
        if($dialog){break}
        if($i -eq 2){
            refresh
            if(byName '^(同意|I agree|Agree)$'){$script:phase='consent';throw 'waiting for user'}
        }
    }
    if(!$dialog){throw 'no picker'}
    $script:dirty=$true
    try {
        for($i=0;$i -lt 16;$i++){
            $items=elements $dialog
            $field=$items | Where-Object {$_.Current.AutomationId -eq '1148' -and $_.Current.ClassName -eq 'Edit'} | Select-Object -First 1
            $ok=pickerButton $items '1'
            if($field -and $ok){break}
            Start-Sleep -Milliseconds 150
        }
        if(!$field -or !$ok){throw 'no controls'}
        $names=($files | ForEach-Object {'"'+$_.FullName+'"'}) -join ' '
        $h=[IntPtr]$dialog.Current.NativeWindowHandle
        if(!(ownedPicker $dialog)){throw 'owner changed'}
        [GeminiPicker]::SelectFiles($h,$field.Current.NativeWindowHandle,$ok.Current.NativeWindowHandle,$names)
    } catch {
        $cancel=pickerButton $items '2'
        if($cancel -and (ownedPicker $dialog)){[GeminiPicker]::Click($dialog.Current.NativeWindowHandle,$cancel.Current.NativeWindowHandle)}

        throw
    }
    for($i=0;$i -lt 50;$i++){
        Start-Sleep -Milliseconds 350
        refresh
        $remove=@($nodes | Where-Object {$_.Current.Name -match '^(移除檔案|移除文件|Remove file|移除附件|Remove attachment)'})
        if($remove.Count -eq $paths.Count){return}
        if($i -eq 6 -and $env:GEMINI_DESKTOP_TEST){
            $nodes | Where-Object {$_.Current.Name -match '移除|刪除|Remove|image-1|上傳'} | ForEach-Object {[Console]::Error.WriteLine($_.Current.Name+' '+$_.Current.ClassName)}
        }
    }
    throw 'attachment not ready'
}
