# One request per process. Only interact with the installed Gemini window via UI Automation.
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
function emit($kind,$data='',$count=0) {
    [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{type=$kind;text=$data;count=$count}))
    [Console]::Out.Flush()
}
function reportStage($stage) {
    if($r.progress -and !$r.action -and $script:lastStage -ne $stage){
        $script:lastStage=$stage
        emit progress $stage
    }
}
function elements($root) { $root.FindAll(4,[Windows.Automation.Condition]::TrueCondition) }
function val($e) { $e.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern) }
function press($e) {
    if(!$e.Current.IsEnabled){throw 'disabled'}
    $e.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
}
function expandMenu($e) {
    $x=$e.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)
    if($x.Current.ExpandCollapseState.ToString() -eq 'Collapsed'){$x.Expand()}
    Start-Sleep -Milliseconds 260
}
function byName($rx) { $nodes | Where-Object {$_.Current.Name -match $rx} | Select-Object -First 1 }
function byClass($rx) { $nodes | Where-Object {$_.Current.ClassName -match $rx} }
function urlNow { (val $doc).Current.Value }
function norm([string]$s) { $s.Replace([string][char]13,'').Replace([char]160,[char]32).TrimEnd() }
function syncMinimized {
    # Chromium may expose the previous accessibility tree until another action.
    if($win.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Current.WindowVisualState -ne 'Minimized'){return}
    $anchor=$script:edit
    if(!$anchor -or !$anchor.Current.ProcessId){
        $anchor=elements $doc | Where-Object {$_.Current.ClassName -match '^ql-editor\b'} | Select-Object -First 1
    }
    if(!$anchor){return}
    $scroll=$null
    if($anchor.TryGetCurrentPattern([Windows.Automation.ScrollItemPattern]::Pattern,[ref]$scroll)){
        $scroll.ScrollIntoView()
        Start-Sleep -Milliseconds 120
    }
}
function refresh {
    syncMinimized
    $script:nodes=@(elements $doc)
    $script:edit=byClass '^ql-editor\b' | Select-Object -First 1
    $script:picker=byClass '\binput-area-switch\b' | Select-Object -First 1
    $script:flat=$win.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Current.WindowVisualState -eq 'Minimized'
    if(!$flat){
        $script:queries=@(byClass '^query-content\b')
        $script:answers=@(byClass '^response-container ')
        $script:queryCount=$queries.Count
        $script:answerCount=$answers.Count
        return
    }
    # Chromium leaves previous chats in a paused exit animation and virtualizes
    # older turns. Only RawView preserves the enclosing turn and its lifecycle.
    $walker=[Windows.Automation.TreeWalker]::RawViewWalker
    $historyNode=byClass '^chat-history ' | Select-Object -First 1
    if(!$historyNode){
        $historyNode=byClass '\bscreen-reader-user-query-label\b' | Select-Object -Last 1
        if($historyNode){
            while($historyNode -and $historyNode.Current.ClassName -notmatch '^chat-history '){
                $historyNode=$walker.GetParent($historyNode)
            }
            if(!$historyNode){throw 'missing history'}
        }
    }
    $turns=@(if($historyNode){
        for($t=$walker.GetFirstChild($historyNode);$t;$t=$walker.GetNextSibling($t)){
            $cls=$t.Current.ClassName
            if($cls -match '^conversation-container ' -and $cls -notmatch '\bconversation-container-leave-animation\b'){$t}
        }
    })
    $script:turnItems=@(if($turns.Count){elements $turns[-1]})
    $script:queries=@($turnItems | Where-Object {$_.Current.ClassName -match '\bscreen-reader-user-query-label\b'})
    $script:answers=@($turnItems | Where-Object {$_.Current.ClassName -match '\bmodel-response-label-announcer\b'})
    if($queries.Count -gt 1 -or $answers.Count -gt 1){throw 'ambiguous turn'}
    $script:queryCount=$turns.Count
    $script:answerCount=$turns.Count
    if($turns.Count -and (!$queries.Count -or !$answers.Count)){$script:answerCount--}
}
function idleEditor {
    $edit -and $edit.Current.ClassName -match '\bql-blank\b' -and $picker -and
    !(byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating|傳送訊息|发送消息|Send message|移除檔案|移除文件|Remove file)$')
}
function sameQuestion($label,$prompt) {
    # The accessible label truncates at ~100 characters. Its raw parent also
    # holds the complete query, including the unique tool marker and user tail.
    if(!$label -or !$prompt){return $false}
    $parent=[Windows.Automation.TreeWalker]::RawViewWalker.GetParent($label)
    if(!$parent -or $parent.Current.ClassName -notmatch '^query-text\b'){return $false}
    $text=$tp.RangeFromChild($parent).GetText(-1)
    $header=$label.Current.Name
    if(!$header -or !$text.StartsWith($header,[StringComparison]::Ordinal)){return $false}
    $body=($text.Substring($header.Length) -replace '\s+',' ').Trim()
    return [string]::Equals($body,($prompt -replace '\s+',' ').Trim(),[StringComparison]::Ordinal)
}
function safeReadback($url,$count) {
    if(!$flat -or !$edit -or !$picker -or $edit.Current.ClassName -notmatch '\bql-blank\b'){return $false}
    if($queryCount -ne $count -or $queries.Count -ne 1 -or (urlNow) -cne $url){return $false}
    if(byName '^(傳送訊息|发送消息|Send message|移除檔案|移除文件|Remove file)$'){return $false}
    if(!$r.action -and ($null -eq $blankValue -or
       ![string]::Equals((val $edit).Current.Value,$blankValue,[StringComparison]::Ordinal))){return $false}
    return (sameQuestion $queries[-1] $r.prompt) -and (urlNow) -ceq $url
}
function beginTurnLog($path) {
    # Observe only bytes appended after this send; missing logs leave the UI gate unchanged.
    try {
        $f=Get-Item -LiteralPath $path -ErrorAction Stop
        return @{path=$path;offset=$f.Length;created=$f.CreationTimeUtc;since=[DateTime]::UtcNow;minAge=5}
    }catch{return $null}
}
function nativeTurnComplete($cursor) {
    if(!$cursor){return $false}
    try {
        $f=Get-Item -LiteralPath $cursor.path -ErrorAction Stop
        if($f.CreationTimeUtc -ne $cursor.created){return $false}
        $stream=[IO.File]::Open($cursor.path,'Open','Read','ReadWrite,Delete')
        try {
            $size=$stream.Length-$cursor.offset
            if($size -le 0 -or $size -gt 131072){return $false}
            $stream.Position=$cursor.offset
            $data=[byte[]]::new($size)
            if($stream.Read($data,0,$size) -ne $size -or $stream.Position -ne $stream.Length -or $data[-1] -ne 10){return $false}
        }finally{$stream.Dispose()}
        $events=@([Text.Encoding]::UTF8.GetString($data) -split '\r?\n' | Where-Object {$_ -cmatch '\[turn_lifecycle\]'})
        if($events.Count -ne 2){return $false}
        $times=foreach($i in 0,1){
            if($events[$i] -cnotmatch '^\[(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z)\] \[INFO\] \[turn_lifecycle\] Received a web turn-lifecycle emit; phase and clientTools: (start|complete) false$'){return $false}
            if($Matches[2] -cne @('start','complete')[$i]){return $false}
            [DateTimeOffset]::Parse($Matches[1],[Globalization.CultureInfo]::InvariantCulture).UtcDateTime
        }
        return ($times[0] -ge $cursor.since.AddMilliseconds(-1) -and $times[0] -le $cursor.since.AddSeconds(10) -and
                $times[1] -ge $times[0] -and $times[1] -le [DateTime]::UtcNow.AddSeconds(-$cursor.minAge))
    }catch{return $false}
}
function canPaintEmpty {
    return ($flat -and $reloaded -and !$strictReadback -and !$paintAttempted -and
        !$r.paths -and $emptySince -and
        (!$lastProgressText -or ($lastProgressText -cnotmatch 'DSH_CALL_|^I seem to be encountering an error\.' -and
            [string]::Equals($emptyReadFor,$lastProgressText,[StringComparison]::Ordinal))) -and
        [DateTime]::UtcNow -ge $emptySince.AddSeconds(10) -and
        $answerCount -eq $before+1 -and $lockedUrl -and (idleEditor) -and
        (byClass '\bspeech_dictation_mic_button\b') -and
        ($turnItems | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}) -and
        ($turnItems | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'}) -and
        !(answerText $turnItems) -and (nativeTurnComplete $turnLog) -and
        (safeReadback $lockedUrl ($before+1)))
}
function initWindowPaint {
    if(!('GeminiEmptyPaint' -as [type])){
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class GeminiEmptyPaint {
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int command);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint id);
    static bool Owned(IntPtr h,uint pid) {
        uint owner;
        return GetWindowThreadProcessId(h,out owner)!=0 && owner==pid;
    }
    [StructLayout(LayoutKind.Sequential)] struct Input { public uint size,tick; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref Input input);
    static uint LastInput() {
        var input=new Input { size=8 };
        return GetLastInputInfo(ref input) ? input.tick : 0;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Placement {
        public int length,flags,show,minX,minY,maxX,maxY,left,top,right,bottom;
    }
    [DllImport("user32.dll")] static extern bool GetWindowPlacement(IntPtr h,ref Placement placement);
    [DllImport("user32.dll")] static extern bool SetWindowPlacement(IntPtr h,ref Placement placement);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int cx,int cy,uint flags);
    public static void Refresh(IntPtr h,uint pid,Func<bool> painted) {
        Refresh(h,pid,painted,false);
    }
    public static void Refresh(IntPtr h,uint pid,Func<bool> painted,bool picker) {
        if(!Owned(h,pid) || !IsIconic(h)) return;
        // Windows can retain foreground ownership even after minimization.
        var input=GetForegroundWindow()==h ? LastInput() : 0;
        var saved=new Placement { length=Marshal.SizeOf(typeof(Placement)) };
        if(picker && !GetWindowPlacement(h,ref saved)) return;
        bool widened=false;
        try {
            ShowWindow(h,4); // SW_SHOWNOACTIVATE
            // A narrow restored window has only a compact menu, not the desktop picker.
            if(picker && saved.right-saved.left<1190 && Owned(h,pid) && !IsIconic(h)
                && (GetForegroundWindow()!=h || (input!=0 && LastInput()==input))) {
                // NOMOVE | NOZORDER | NOACTIVATE | NOOWNERZORDER
                widened=SetWindowPos(h,IntPtr.Zero,0,0,1190,saved.bottom-saved.top,0x216);
            }
            for(int i=0;i<18 && !IsIconic(h);i++) {
                System.Threading.Thread.Sleep(250);
                if(i>=7 && painted()) break;
            }
        } finally {
            if(Owned(h,pid) && !IsIconic(h) && (GetForegroundWindow()!=h || (input!=0 && LastInput()==input))) {
                ShowWindow(h,7); // SW_SHOWMINNOACTIVE
                if(picker && (widened || (saved.flags & 2)!=0) && Owned(h,pid) && IsIconic(h)) {
                    saved.show=7; // Keep the original restore rectangle without repainting narrow.
                    if(!SetWindowPlacement(h,ref saved)) throw new InvalidOperationException("window placement");
                }
            }
        }
    }
}
'@
    }
}
function paintCompletedTurn {
    initWindowPaint
    refresh
    if($paintAttempted -or !$flat -or !$lockedUrl -or $r.paths -or
       !(idleEditor) -or $answerCount -ne $before+1 -or
       !(byClass '\bspeech_dictation_mic_button\b') -or
       !($turnItems | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}) -or
       !($turnItems | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'}) -or
       !(nativeTurnComplete $turnLog) -or !(safeReadback $lockedUrl ($before+1)) -or
       (answerText $turnItems) -cne $reply -or (urlNow) -cne $lockedUrl){return}
    $script:paintAttempted=$true
    [GeminiEmptyPaint]::Refresh($p.MainWindowHandle,$p.Id,[Func[bool]]{
        if((urlNow) -cne $lockedUrl){return $true}
        $visible=@(elements $doc | Where-Object {$_.Current.ClassName -match '^response-container '})
        if($visible.Count -ne $before+1 -or (urlNow) -cne $lockedUrl){return $true}
        $children=@(elements $visible[-1])
        if($children | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}){return $false}
        return [bool]($children | Where-Object {$_.Current.Name -match '^(答得好|Good response|好的回答|有待加強|有待加强|Bad response|不好的回答)$'})
    })
    renewTextPattern
}
function failedResponse($items,$reply,$last,$elapsed,$url,$count,$checkStop=$false) {
    # Only the two observed, stable, unrated replies qualify. Stop permits readback only.
    if(!$flat -or $elapsed -lt 5 -or $reply -cne $last -or
       $reply -cnotin @('I seem to be encountering an error.', 'I seem to be encountering an error. Can I try something else for you?')){return $false}
    if($items | Where-Object {$_.Current.Name -match '^(答得好|Good response|好的回答|有待加強|有待加强|Bad response|不好的回答)$'}){return $false}
    if($checkStop){
        if($elapsed -lt 10 -or $r.paths -or $answerCount -ne $count -or
           !(byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating)$') -or
           (answerText $turnItems) -cne $reply){return $false}
    }elseif(!(idleEditor)){return $false}
    return (safeReadback $url $count)
}
function ownedToolReply([string]$value) {
    $marker=$r.toolMarker
    return ($marker -cmatch '^DSH_CALL_[0-9a-f]{24}$' -and
        $r.prompt.Contains($marker+' {"name":"function_name"') -and
        ($value -ceq $marker -or $value.StartsWith($marker+' ',[StringComparison]::Ordinal)))
}
function incompleteToolReply([string]$value) {
    # A frozen protocol prefix is not a request to repair or execute a tool.
    # Only check framing here; Python still owns schema and dispatch validation.
    if(!(ownedToolReply $value)){return $false}
    $payload=$value.Substring($r.toolMarker.Length).Trim()
    if(!$payload.StartsWith('{') -or !$payload.EndsWith('}')){return $true}
    try { $null=ConvertFrom-Json -InputObject $payload -ErrorAction Stop }
    catch {return $true}
    return $false
}
function toolStub([string]$value) {
    return (!$r.paths -and $value -cmatch '^DSH_CALL_[0-9a-f]{24}\s+\{\s*"name"\s*:\s*$' -and (ownedToolReply $value))
}
function renewTextPattern {
    $script:tp=$doc.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)
    # Discard the cached editor: refresh will locate it again in the same document.
    $script:edit=$null
}
function reloadEmptyTurn($url,$stalled=$false) {
    # Never navigate to refresh a response. Validate both sides of the UIA read.
    if(!$stalled -and !(idleEditor)){return $false}
    if(!(safeReadback $url ($before+1))){return $false}
    renewTextPattern
    if((urlNow) -cne $url){return $false}
    refresh
    return (safeReadback $url ($before+1))
}
function pollOriginal {
    # While away, only observe the address. The outer watchdog still owns the deadline.
    if($lockedUrl -and (urlNow) -cne $lockedUrl){
        $script:away=$true
        return $false
    }
    if($away){
        renewTextPattern
        $script:strictReadback=$true
        $script:last=''
    }
    refresh
    if($lockedUrl -and (urlNow) -cne $lockedUrl){
        $script:away=$true
        return $false
    }
    $script:away=$false
    return $true
}
function option($rx) {
    $nodes | Where-Object {$_.Current.ControlType.ProgrammaticName -eq 'ControlType.RadioButton' -and $_.Current.Name -match $rx} | Select-Object -First 1
}
function answerText($items) {
    $parts=foreach($m in ($items | Where-Object {$_.Current.ClassName -match '^markdown '})){
        $s=$tp.RangeFromChild($m).GetText(-1)
        foreach($b in (elements $m | Where-Object {$_.Current.ClassName -match '^code-block '})){
            $code=elements $b | Where-Object {$_.Current.ClassName -match '^code-container '} | Select-Object -First 1
            if($code){
                $lang=if($code.Current.ClassName -match '\blanguage-([\w#+-]+)'){$Matches[1]}else{''}
                $body=((elements $code | Where-Object {$_.Current.ControlType.ProgrammaticName -eq 'ControlType.Text'} | ForEach-Object {$_.Current.Name}) -join '')
                $orig=$tp.RangeFromChild($b).GetText(-1)
                if($orig -and $body){ $s=$s.Replace($orig,('```'+$lang+[char]10+$body.TrimEnd()+[char]10+'```'+[char]10)) }
            }
        }
        $s.Replace([string][char]65532,'').Trim()
    }
    ($parts -join [char]10).Trim()
}
function reportPreview($panel,[string]$text) {
    # An actual preview may stay unchanged for minutes. Never renew from a
    # cached chunk, a generic progress label or a background connection ping.
    if(!$r.watchPreview -or !$acknowledged -or !$lockedUrl -or $queryCount -ne $before+1 -or
       [DateTime]::UtcNow -lt $nextPreviewCheck){return}
    $script:nextPreviewCheck=[DateTime]::UtcNow.AddSeconds(15)
    if(!$edit -or !$picker -or $edit.Current.ClassName -notmatch '\bql-blank\b' -or
       $null -eq $blankValue -or ![string]::Equals((val $edit).Current.Value,$blankValue,[StringComparison]::Ordinal) -or
       (byName '^(傳送訊息|发送消息|Send message|移除檔案|移除文件|Remove file)$')){return}
    if($text -cmatch '^I seem to be encountering an error\.'){return}
    $busy=byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating)$'
    $preview=$answerCount -eq $before+1 -and ($text -or ($panel | Where-Object {
        $_.Current.ClassName -match '^markdown .*\banimate\b' -or
        ($_.Current.ControlType.ProgrammaticName -eq 'ControlType.StatusBar' -and
         $_.Current.Name -match '^(正在搜尋網路|正在搜索网络|正在搜索网页|正在搜尋網頁|Searching the web|思考中|正在思考|Thinking)[.…]*$')
    }))
    if(($busy -or $preview) -and (sameQuestion $q $r.prompt) -and (urlNow) -ceq $lockedUrl){
        # Metadata only. Do not reset the local stall/repaint timers or mark success.
        emit preview
        if([DateTime]::UtcNow -ge $nextPreviewTrace){
            traceDelivery preview
            $script:nextPreviewTrace=[DateTime]::UtcNow.AddSeconds(60)
        }
    }
}
function traceDelivery($stage) {
    # Keep only a local worker ID and fixed stages. Never write any UI text or URL.
    try {
        $file=Join-Path $PSScriptRoot 'desktop-delivery.log'
        if((Test-Path -LiteralPath $file) -and (Get-Item -LiteralPath $file).Length -gt 524288){
            Move-Item -LiteralPath $file -Destination "$file.old" -Force
        }
        Add-Content -LiteralPath $file -Encoding UTF8 -Value ("{0:yyyy-MM-ddTHH:mm:ss.fff} worker={1} stage={2} minimized={3}" -f (Get-Date),$PID,$stage,$flat)
    }catch{}
}
# Recheck the empty editor identity across frames and after a minimized home page repaint.
function pickerlessCandidate([switch]$afterPaint) {
    if($r.action -or !$r.prompt -or !$edit -or ($picker -and !$afterPaint) -or !$edit.Current.IsEnabled -or
       $edit.Current.ClassName -notmatch '\bql-blank\b' -or $queryCount -ne $answerCount -or
       !(byClass '\bspeech_dictation_mic_button\b') -or
       (byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating|傳送訊息|发送消息|Send message|移除檔案|移除文件|Remove file)$')){return}
    $address=urlNow
    $fresh=$address -cmatch '^https://gemini\.google\.com/(?:u/\d+/)?app/?(?:\?.*)?$'
    if($fresh){
        if(!$flat -or $queryCount -ne 0 -or $answerCount -ne 0 -or
           (byName '^(同意|I agree|Agree)$') -or ($picker -and !$picker.Current.IsEnabled)){return}
    }elseif($afterPaint -or $address -cnotmatch '^https://gemini\.google\.com/(?:u/\d+/)?app/[\w-]+(?:\?.*)?$'){return}
    $value=(val $edit).Current.Value
    # UIA returns the placeholder as Value even with ql-blank on the live desktop.
    if($null -eq $value -or $value.Trim() -notmatch '^(?:問問 Gemini|问问 Gemini|Ask Gemini)?$'){return}
    $active=if($flat -and !$fresh){$turnItems}else{$nodes}
    if($active | Where-Object {$_.Current.ClassName -match '\banimate\b|thinking-indicator|loading-indicator'}){return}
    $links=@($nodes | Where-Object {$_.Current.IsEnabled -and $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Hyperlink' -and $_.Current.Name -match '^(新對話|新对话|新聊天|New chat)$'})
    $compact=$fresh -and !$picker -and !$links.Count -and
        (byClass '\bgds-mode-switch-button\b' | Where-Object {
            $_.Current.IsEnabled -and $_.Current.Name -match '^(開啟模式挑選器|打开模式选择器|Open mode picker)'
        })
    if((!$compact -and $links.Count -ne 1) -or (urlNow) -cne $address){return}
    return "$address|$queryCount|$($edit.GetRuntimeId() -join ':')|$value"
}
function repaintPicker($address) {
    [GeminiEmptyPaint]::Refresh($p.MainWindowHandle,$p.Id,[Func[bool]]{
        if((urlNow) -cne $address){return $true}
        return [bool](elements $doc | Where-Object {$_.Current.ClassName -match '\binput-area-switch\b'} | Select-Object -First 1)
    },$true)
}
function recoverFreshPicker($expected) {
    # Compile before the final check: the user may take over while Add-Type runs.
    initWindowPaint
    refresh
    if($script:pickerPainted -or $r.url -or !$expected -or
       (pickerlessCandidate -afterPaint) -cne $expected){throw 'busy'}
    if(!$picker){
        $address=urlNow
        if(!$expected.StartsWith($address+'|',[StringComparison]::Ordinal)){throw 'busy'}
        $script:pickerPainted=$true
        traceDelivery picker-repaint
        repaintPicker $address
        Start-Sleep -Milliseconds 250
        refresh
    }
    if((pickerlessCandidate -afterPaint) -cne $expected){throw 'busy'}
    if(!$picker -or !(idleEditor)){throw 'not ready'}
    traceDelivery picker-ready
}
function waitForIdleEditor {
    if(idleEditor){return $true}
    # A late reply may still have Stop. Observe the same editor briefly, never click.
    if($r.action -or !$flat -or !$edit -or !$picker){return $false}
    $url=urlNow
    $count=$queryCount
    $editorId=$edit.GetRuntimeId() -join ':'
    $mode=$picker.Current.Name
    $deadline=[DateTime]::UtcNow.AddSeconds(12)
    do{
        if(!$flat -or !$edit -or !$picker -or (urlNow) -cne $url -or $queryCount -ne $count -or
           $answerCount -ne $count -or ($edit.GetRuntimeId() -join ':') -cne $editorId -or
           $picker.Current.Name -cne $mode -or $edit.Current.ClassName -notmatch '\bql-blank\b' -or
           (byName '^(傳送訊息|发送消息|Send message|移除檔案|移除文件|Remove file)$')){return $false}
        if(idleEditor){return $true}
        if(!(byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating)$')){return $false}
        Start-Sleep -Milliseconds 450
        if((urlNow) -cne $url){return $false}
        refresh
    }while([DateTime]::UtcNow -lt $deadline)
    return $false
}
function verifiedSend($expected,$target,$before) {
    # Minimized Chromium may publish the editor value a minute before its
    # debounced send action. Wait for that control, never repeat SetValue.
    $started=[DateTime]::UtcNow
    $deadline=$started.AddSeconds(4)
    $blankDeadline=$started.AddSeconds(15)
    $editorId=$edit.GetRuntimeId() -join ':'
    $mode=$picker.Current.Name
    $confirmed=$false
    $normalized=norm $expected
    do{
        Start-Sleep -Milliseconds 350
        refresh
        if((urlNow) -cne $target -or $queryCount -ne $before -or $answerCount -ne $before){throw 'changed'}
        if(!$edit -or ($edit.GetRuntimeId() -join ':') -cne $editorId -or $picker.Current.Name -cne $mode){throw 'editor changed'}
        $actual=(val $edit).Current.Value
        $matchesText=[string]::Equals((norm $actual),$normalized,[StringComparison]::Ordinal)
        # The first UIA snapshot may still be the old placeholder. Extra time is
        # safe only while the exact same empty editor remains untouched.
        if(!$confirmed -and !$matchesText -and $flat -and !$r.paths){
            if($null -eq $blankValue -or $edit.Current.ClassName -notmatch '\bql-blank\b' -or
               ![string]::Equals($actual,$blankValue,[StringComparison]::Ordinal)){throw 'draft changed'}
            $deadline=$blankDeadline
        }
        if(!$r.paths -and (byName '^(移除檔案|移除文件|Remove file)$')){throw 'attachment changed'}
        if($confirmed -and !$matchesText){throw 'draft changed'}
        if($matchesText){
            if(!$confirmed -and $flat){$deadline=$started.AddSeconds(70)}
            $confirmed=$true
            $send=@($nodes | Where-Object {$_.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and $_.Current.Name -match '^(傳送訊息|发送消息|Send message)$'} )
            if($send.Count -eq 1 -and $send[0].Current.IsEnabled -and
               !(byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating)$') -and
               [string]::Equals((norm (val $edit).Current.Value),$normalized,[StringComparison]::Ordinal) -and
               (urlNow) -ceq $target){return $send[0]}
        }
        if($confirmed -and $r.progress -and [DateTime]::UtcNow -ge $started.AddSeconds(1)){reportStage waiting}
        if([DateTime]::UtcNow -ge $deadline){throw 'not ready'}
    }while($true)
}
$phase='connect'
$dirty=$false
try {
    $r=[Console]::ReadLine() | ConvertFrom-Json
    reportStage connect
    $appRoot=Join-Path $env:LOCALAPPDATA 'Google\Gemini'
    $exe=Join-Path $appRoot 'Gemini.exe'
    function mainApp { Get-Process -Name Gemini -ErrorAction SilentlyContinue | Where-Object {$_.MainWindowHandle -ne [IntPtr]::Zero -and $_.Path -like "$appRoot\app-*\Gemini.exe"} | Select-Object -First 1 }
    $p=mainApp
    if(!$p -and !$r.action -and (Test-Path -LiteralPath $exe)){
        Start-Process -FilePath $exe -WindowStyle Hidden
        for($i=0;$i -lt 18 -and !$p;$i++){Start-Sleep -Milliseconds 400;$p=mainApp}
    }
    if(!$p){throw 'no app'}
    $win=[Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
    $previousCandidate=$null
    $pickerless=$false
    $stableFrames=0
    $readyUntil=[DateTime]::UtcNow.AddSeconds($(if($r.action){3}else{120}))
    $script:pickerPainted=$false
    do{
        $doc=elements $win | Where-Object {$_.Current.ControlType.ProgrammaticName -eq 'ControlType.Document' -and (val $_).Current.Value -match '^https://gemini\.google\.com/(?:u/\d+/)?app(?:/[a-z0-9_-]*)?(?:\?.*)?$'} | Select-Object -First 1
        if($doc){
            if($r.action -eq 'usage'){
                . "$PSScriptRoot\desktop_usage.ps1"
                exit 0
            }
            refresh
            if((byName '^(同意|I agree|Agree)$') -and (byName '使用限制政策|使用限制规定|Prohibited Use Policy')){
                $phase='consent'
                throw 'waiting for user'
            }
            if($edit -and $edit.Current.ClassName -notmatch '\bql-blank\b'){$phase='busy';throw 'draft'}
            if($edit -and $picker){break}
            $candidate=pickerlessCandidate
            if($candidate -and $previousCandidate -and $candidate -cne $previousCandidate){$phase='busy';throw 'busy'}
            if($candidate -and $candidate -ceq $previousCandidate){
                $stableFrames++
                if($stableFrames -ge 4){
                    # The relay owns full-context fallback for stale deltas before submission.
                    if($r.url){$phase='thread';throw 'stale'}
                    if($candidate -cmatch '^https://gemini\.google\.com/(?:u/\d+/)?app/?(?:\?|\|)'){
                        $phase='loading'
                        recoverFreshPicker $candidate
                        break
                    }
                    $pickerless=$true
                    break
                }
            }else{$stableFrames=0}
            $previousCandidate=$candidate
        }else{$previousCandidate=$null;$stableFrames=0}
        Start-Sleep -Milliseconds 650
    }while([DateTime]::UtcNow -lt $readyUntil)
    if(!$doc -or !$edit -or (!$picker -and !$pickerless)){$phase='loading';throw 'not ready'}
    $phase='busy'
    if(!$pickerless -and !(waitForIdleEditor)){throw 'busy'}
    if($r.action -eq 'check-failure'){
        $phase='check-failure'
        # An identical retry may arrive after Gemini has finally shown its failure.
        # Bind to the original unique marker and full question. Never submit or navigate.
        if(!$flat -or $r.toolMarker -cnotmatch '^DSH_CALL_[a-f0-9]{24}$' -or
           !$r.prompt.Contains($r.toolMarker+' {"name":"function_name"') -or
           !$queryCount -or $answerCount -ne $queryCount){exit 0}
        $tp=$doc.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)
        $url=urlNow
        $count=$queryCount
        if($url -cnotmatch '^https://gemini\.google\.com/(?:u/\d+/)?app/[\w-]+(?:\?.*)?$' -or
           !(safeReadback $url $count)){exit 0}
        $first=answerText $turnItems
        if($first -cnotin @('I seem to be encountering an error.', 'I seem to be encountering an error. Can I try something else for you?')){exit 0}
        $stamp=[DateTime]::UtcNow
        Start-Sleep -Milliseconds 5050
        refresh
        if($answerCount -eq $count -and (failedResponse $turnItems (answerText $turnItems) $first (([DateTime]::UtcNow-$stamp).TotalSeconds) $url $count)){
            emit check-failure confirmed
        }
        exit 0
    }
    if($r.action -eq 'menu'){
        $phase='menu'
        $menu=$picker.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)
        $openedHere=$menu.Current.ExpandCollapseState.ToString() -eq 'Collapsed'
        try {
            if($openedHere){expandMenu $picker}
            refresh
            $rows=@(foreach($row in $nodes){
                if($row.Current.ControlType.ProgrammaticName -ne 'ControlType.RadioButton'){continue}
                $label=$row.Current.Name.Trim()
                $locked=(!$row.Current.IsEnabled -or $label -match '鎖定|锁定|locked|升級|升级|Upgrade')
                $label=$label -replace '^(已選取|已选中|Selected)\s+',''
                $kind='model'
                if($label -match '^(低|中等?|高|Low|Medium|High)(\s|$)'){$name=$Matches[1];$kind='thinking'}
                elseif($label -match '^(自動|自动|Auto)(\s|$)'){$name=$Matches[1]}
                elseif($label -match '(?:^|\s)(氦|氫|氢|[A-Za-z][A-Za-z0-9.+-]*)$'){$name=$Matches[1]}
                else{continue}
                @{kind=$kind;name=$name;locked=$locked}
            })
        }finally{
            if($openedHere){$menu.Collapse()}
        }
        # The caller can terminate the worker as soon as it receives this event.
        emit menu (ConvertTo-Json -InputObject @{ok=($rows.Count -gt 0);models=$rows} -Depth 4 -Compress)
        exit 0
    }
    if($r.action){throw 'unsupported action'}
    $tp=$doc.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)
    $priorUrl=urlNow
    if($r.url){
        $phase='thread'
        reportStage thread
        if((urlNow) -ne $r.url -or $queryCount -ne $r.count -or $answerCount -ne $r.count){throw 'stale'}
    }else{
        $phase='new'
        reportStage new
        if($pickerless){
            refresh
            if((pickerlessCandidate) -cne $previousCandidate){$phase='busy';throw 'busy'}
        }
        $new=$nodes | Where-Object {$_.Current.ControlType.ProgrammaticName -eq 'ControlType.Hyperlink' -and $_.Current.Name -match '^(新對話|新对话|新聊天|New chat)$'} | Select-Object -First 1
        press $new
        $freshCandidate=$null
        $freshFrames=0
        for($i=0;$i -lt 16;$i++){
            Start-Sleep -Milliseconds 230
            refresh
            if($script:pickerPainted -and (!$flat -or (urlNow) -cne $priorUrl)){throw 'busy'}
            if((urlNow) -match '/app/?(?:\?.*)?$' -and !$queryCount -and !$answerCount -and (idleEditor)){
                if($script:pickerPainted -and !(pickerlessCandidate -afterPaint)){throw 'busy'}
                break
            }
            if($script:pickerPainted -or $picker -or !$flat){$freshFrames=0;continue}
            $current=pickerlessCandidate
            if(!$current -or (urlNow) -cnotmatch '/app/?(?:\?.*)?$'){$freshFrames=0;continue}
            if($freshFrames -and $current -cne $freshCandidate){throw 'busy'}
            $freshCandidate=$current
            if((++$freshFrames) -ge 5){
                recoverFreshPicker $current
                break
            }
        }
        if($i -ge 16){throw 'not fresh'}
    }
    $target=urlNow
    $before=$queryCount
    $previousReplyIds=@(byClass '^markdown ' | ForEach-Object {$_.GetRuntimeId() -join ':'})
    $phase='model'
    if($r.model){
        $rx=switch($r.model){
            'Hydrogen' {'(氫|氢|Hydrogen)'}
            'Helium' {'(氦|Helium)'}
            '氦' {'(氦|Helium)'}
            '自動' {'(自動|自动|Auto)'}
            default {[regex]::Escape($r.model)}
        }
        if($picker.Current.Name -notmatch $rx){
            expandMenu $picker
            refresh
            $o=option $rx
            if(!$o){$picker.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern).Collapse();throw 'no model'}
            press $o
            Start-Sleep -Milliseconds 450
            refresh
            if($picker.Current.Name -notmatch $rx){throw 'switch failed'}
        }
    }
    if($r.effort){
        $phase='effort'
        $level=switch($r.effort){'low' {'低|Low'} 'medium' {'中等|中|Medium'} 'high' {'高|High'}}
    }
    if($r.effort -and $picker.Current.Name -notmatch "(?:^|\s)($level)(?:[」']|\s|$)"){
        expandMenu $picker
        refresh
        $levelRx="(^|\s)($level)(\s|$)"
        if(!(option $levelRx)){
            expandMenu (byName '^(思考程度|思考深度|思考级别|Thinking level)$')
            refresh
        }
        press (option $levelRx)
        Start-Sleep -Milliseconds 350
        refresh
        if($picker.Current.Name -notmatch "(?:^|\s)($level)(?:[」']|\s|$)"){throw 'effort switch failed'}
    }
    $phase='editor'
    if((urlNow) -ne $target -or !(idleEditor) -or $queryCount -ne $before -or $answerCount -ne $before){throw 'changed'}
    if($r.paths){
        $phase='upload'
        reportStage upload
        . "$PSScriptRoot\desktop_upload.ps1"
        Add-Images $r.paths
        refresh
        if((urlNow) -ne $target -or $queryCount -ne $before -or $edit.Current.ClassName -notmatch '\bql-blank\b'){throw 'changed'}
    }
    traceDelivery writing
    reportStage verify
    $dirty=$true
    $editorValue=val $edit
    $blankValue=$editorValue.Current.Value
    $editorValue.SetValue($r.prompt)
    $phase='verify'
    $send=verifiedSend $r.prompt $target $before
    $phase='submit'
    emit submitted
    $turnLog=beginTurnLog (Join-Path $appRoot 'logs\gemini.log')
    press $send
    traceDelivery invoked
    $acknowledged=$false
    $phase='response'
    $last=''
    $lastChange=[DateTime]::UtcNow
    $lastProgressText=''
    $errorRead=$false
    $recoveryChecks=0
    $strictReadback=$false
    $searchSeen=$false
    $reloaded=$false
    $emptySince=$null
    $away=$false
    $lockedUrl=$r.url
    $paintAttempted=$false
    $deferReply=$flat
    $readyReply=$null
    $emptyReadFor=$null
    $until=[DateTime]::UtcNow.AddMinutes(9)
    $nextPreviewCheck=$nextPreviewTrace=[DateTime]::MinValue
    # In relay mode watch_stream owns the idle deadline. Keep a standalone
    # worker bounded if it has no supervisor.
    while($r.watchPreview -or [DateTime]::UtcNow -lt $until){
        Start-Sleep -Milliseconds 480
        # Every skipped poll breaks confirmation, including an empty or unrelated tree.
        $previousReady=$readyReply
        $readyReply=$null
        $previousEmpty=$emptySince
        if(!$previousEmpty){$emptyReadFor=$null}
        $emptySince=$null
        if(!(pollOriginal)){continue}
        if($flat){$deferReply=$true}
        $u=urlNow
        if($lockedUrl -and $u -cne $lockedUrl){$away=$true;continue}
        if($queryCount -gt $before+1 -or $answerCount -gt $before+1){throw 'interrupted'}
        # Hidden Chromium can strand a Stop button, an empty panel or a
        # partial response. Recover before the relay's 240 s idle timeout.
        # Readback itself never clicks Send/Stop or clears the editor.
        $idleSeconds=([DateTime]::UtcNow-$lastChange).TotalSeconds
        if($flat -and $queryCount -eq $before+1 -and $u -match '/app/[a-z0-9_-]+' -and
           ($lockedUrl -or $u -cne $priorUrl) -and $recoveryChecks -lt 2 -and
           $idleSeconds -ge @(65,180)[$recoveryChecks]){
            $recoveryChecks++
            $isStub=(toolStub $last) -and $answerCount -eq $before+1 -and (answerText $turnItems) -ceq $last
            if(($recoveryChecks -eq 2 -or $isStub -or (idleEditor)) -and (safeReadback $u ($before+1))){
                $savedLabel=$queries[-1].Current.Name
                if(reloadEmptyTurn $u $true){
                    $lockedUrl=$u
                    $strictReadback=$true
                    $reloaded=$true
                    $last=''
                    reportStage reload
                    continue
                }
            }
        }
        if($queryCount -ne $before+1 -or ($answerCount -ne $before+1 -and !$r.watchPreview)){continue}
        if(!$queries.Count){continue}
        if((urlNow) -cne $u){$away=[bool]$lockedUrl;continue}
        if($u -notmatch '/app/[a-z0-9_-]+'){continue}
        if(!$lockedUrl -and $u -eq $priorUrl){continue}
        if(!$lockedUrl -or !$acknowledged -or $flat -or $reloaded -or $strictReadback -or $deferReply -or $r.watchPreview){
            if($flat){$q=$queries[-1]}else{
                $q=elements $queries[-1] | Where-Object {$_.Current.ClassName -match 'screen-reader-user-query-label'} | Select-Object -First 1
            }
            if($reloaded -and $q.Current.Name -cne $savedLabel){throw 'reloaded query changed'}
            $prefix=($r.prompt -replace '\s+',' ').Trim()
            $prefix=$prefix.Substring(0,[Math]::Min(90,$prefix.Length))
            if(!$q -or !($q.Current.Name -replace '\s+',' ').Contains($prefix)){throw 'query mismatch'}
        }
        if($strictReadback){
            if(!(sameQuestion $q $r.prompt)){throw 'recovered question changed'}
            $strictReadback=$false
        }
        $lockedUrl=$u
        # submitted protects against duplicate attempts. The user-facing receipt
        # requires a new turn and full question, not just a successful Invoke.
        if(!$acknowledged -and $q -and (sameQuestion $q $r.prompt) -and (urlNow) -ceq $lockedUrl){
            $acknowledged=$true
            traceDelivery confirmed
            reportStage sent
        }
        if($answerCount -ne $before+1){
            reportPreview @() ''
            continue
        }
        if($flat){
            $qi=$turnItems.IndexOf($queries[-1])
            $ai=$turnItems.IndexOf($answers[-1])
            if($qi -lt 0 -or $ai -le $qi){continue}
            if($turnItems.Count -le $ai+1){reportPreview @() '';continue}
            $items=$turnItems[($ai+1)..($turnItems.Count-1)]
            if($items | Where-Object {$_.Current.ClassName -match '^markdown ' -and
                $previousReplyIds -contains ($_.GetRuntimeId() -join ':')}){continue}
        }else{
            $items=elements $answers[-1]
        }
        $reply=answerText $items
        reportPreview $items $reply
        if(!$reply){
            # Only match an explicit status in this verified turn, never reply text or a previous turn.
            if($r.progress -and !$searchSeen -and ($items | Where-Object {
                $_.Current.ControlType.ProgrammaticName -eq 'ControlType.StatusBar' -and
                $_.Current.Name -match '^(正在搜尋網路|正在搜索网络|正在搜索网页|正在搜尋網頁|Searching the web)[.…]*$'
            })){
                $searchSeen=$true
                reportStage search
            }
            $last=''
            if($flat -and (idleEditor) -and
               (byClass '\bspeech_dictation_mic_button\b') -and
               ($items | Where-Object {$_.Current.ClassName -match '^markdown '}) -and
               ($items | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'})){
                $emptySince=if($previousEmpty){$previousEmpty}else{[DateTime]::UtcNow}
                if(canPaintEmpty){
                    $savedLabel=$q.Current.Name
                    paintCompletedTurn
                    $strictReadback=$true
                    continue
                }
                # After a partial disappears, require a fresh read of the blank panel.
                $needEmptyRead=!$reloaded -or ($lastProgressText -and
                    $lastProgressText -cnotmatch 'DSH_CALL_|^I seem to be encountering an error\.' -and
                    ![string]::Equals($emptyReadFor,$lastProgressText,[StringComparison]::Ordinal))
                if($needEmptyRead -and [DateTime]::UtcNow -ge $emptySince.AddSeconds(8)){
                    $savedLabel=$q.Current.Name
                    reportStage reload
                    if(reloadEmptyTurn $lockedUrl){
                        $emptyReadFor=$lastProgressText
                        $reloaded=$true
                        $strictReadback=$true
                    }else{$emptySince=$null}
                }
            }else{$emptySince=$null}
            continue
        }
        $emptyReadFor=$null
        $done=$items | Where-Object {
            # In the flat tree, Copy may belong to a code block, not the answer.
            $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and
            ($_.Current.Name -match '^(答得好|Good response|好的回答|有待加強|有待加强|Bad response|不好的回答)$' -or
             (!$flat -and !$deferReply -and $_.Current.Name -match '^(複製|复制|Copy)$'))
        } | Select-Object -First 1
        if($deferReply){
            # A user can take over the window during paint. Copy alone is never proof.
            $done=$done -and $null -ne $blankValue -and !(incompleteToolReply $reply) -and
                !($items | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}) -and
                (idleEditor) -and (sameQuestion $q $r.prompt) -and
                [string]::Equals((val $edit).Current.Value,$blankValue,[StringComparison]::Ordinal)
        }
        if($flat){
            # Mic and live region can appear before Stop. Keep the feedback check.
            $done=$done -and !($items | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}) -and
                (idleEditor) -and (byClass '\bspeech_dictation_mic_button\b') -and
                ($items | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'})
        }
        # A failed minimized response may permanently retain "animate" and never show rating controls.
        # Stop can remain visible on a truncated error even after the saved reply is complete.
        if(!$done -and !$errorRead -and (failedResponse $items $reply $last $idleSeconds $lockedUrl ($before+1) $true)){
            $errorRead=$true
            $savedLabel=$queries[-1].Current.Name
            if(reloadEmptyTurn $lockedUrl $true){
                $strictReadback=$true
                $reloaded=$true
                $last=''
                reportStage reload
                continue
            }
        }
        if(!$done -and (failedResponse $items $reply $last $idleSeconds $lockedUrl ($before+1))){
            $phase='upstream-error'
            throw 'Gemini response failed'
        }
        # A frozen partial answer can look idle for minutes. Read the saved
        # turn once, with the same ownership checks as stalled recovery.
        if($flat -and !$done -and !$reloaded -and $reply -ceq $last -and $idleSeconds -ge 10 -and
           (idleEditor) -and (byClass '\bspeech_dictation_mic_button\b') -and
           ($items | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'}) -and
           (safeReadback $lockedUrl ($before+1))){
            $savedLabel=$q.Current.Name
            if(reloadEmptyTurn $lockedUrl $true){
                $strictReadback=$true
                $reloaded=$true
                $recoveryChecks=1
                $last=''
                reportStage reload
                continue
            }
        }
        # Hidden Chromium may freeze the final animation. Require a native completion
        # pair, an owned re-read and unchanged text; never infer completion from idle alone.
        if(!$done -and !$paintAttempted -and !$r.paths -and $turnLog -and $flat -and $reloaded -and !$strictReadback -and
           $idleSeconds -ge 12 -and $reply -and $reply -ceq $last -and $answerCount -eq $before+1 -and
           ($reply -cnotmatch 'DSH_CALL_|^I seem to be encountering an error\.' -or (ownedToolReply $reply)) -and
           ($items | Where-Object {$_.Current.ClassName -match '^markdown .*\banimate\b'}) -and
           ($items | Where-Object {$_.Current.ClassName -match '^hotline-card-live-region\b'}) -and
           (idleEditor) -and (byClass '\bspeech_dictation_mic_button\b') -and
           (safeReadback $lockedUrl ($before+1)) -and (nativeTurnComplete $turnLog)){
            # Native completion can precede the last rendered characters.
            $savedLabel=$q.Current.Name
            paintCompletedTurn
            $strictReadback=$true
            $last=''
            continue
        }
        if($done -and (urlNow) -ceq $lockedUrl -and !(byName '^(停止回覆|停止生成|停止回答|Stop response|Stop generating)$')){
            $readyReply=$reply
            if([string]::Equals($reply,$last,[StringComparison]::Ordinal) -and
               (!$deferReply -or [string]::Equals($reply,$previousReady,[StringComparison]::Ordinal))){
                traceDelivery completed
                emit done $lockedUrl ($before+1)
                exit 0
            }
        }
        if((urlNow) -cne $lockedUrl){$away=$true;continue}
        if(!$last){reportStage receiving}
        if(![string]::Equals($last,$reply,[StringComparison]::Ordinal)){
            # Reading the same text again does not reset watch_stream's idle deadline.
            if(![string]::Equals($lastProgressText,$reply,[StringComparison]::Ordinal)){
                if(!$lastProgressText){traceDelivery firstText}
                $lastProgressText=$reply
                $lastChange=[DateTime]::UtcNow
                if($deferReply -and $r.snapshotProgress){
                    # Internal snapshots refresh the watchdog, not the SSE content stream.
                    emit snapshot $reply
                }else{emit chunk $reply}
            }
            $last=$reply
        }
    }
    throw 'timeout'
}catch{
    if($env:GEMINI_DESKTOP_TEST){[Console]::Error.WriteLine("phase=$phase line=$($_.InvocationInfo.ScriptLineNumber) code=$($_.FullyQualifiedErrorId)")}
    # The worker's stderr is normally discarded. Keep only bounded metadata.
    $failureLine=$_.InvocationInfo.ScriptLineNumber
    try {
        $log=Join-Path $PSScriptRoot 'desktop-failure.log'
        if((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 524288){
            Move-Item -LiteralPath $log -Destination "$log.old" -Force
        }
        Add-Content -LiteralPath $log -Encoding UTF8 -Value ("{0:s} phase={1} line={2} minimized={3}" -f (Get-Date),$phase,$failureLine,$flat)
    }catch{}
    # Roll back only a verified, unchanged text write before any send attempt.
    if($dirty -and $phase -eq 'verify' -and !$r.paths){
        try {
            refresh
            if((urlNow) -ceq $target -and $queryCount -eq $before -and $answerCount -eq $before -and
               !(byName '^(移除檔案|移除文件|Remove file)$')){
                $editorValue=val $edit
                if([string]::Equals($editorValue.Current.Value,$r.prompt,[StringComparison]::Ordinal)){
                    $editorValue.SetValue('')
                    syncMinimized
                }
            }
        }catch{[Console]::Error.WriteLine('Draft preserved: unable to verify editor ownership')}
    }
    if($dirty){emit error $phase}else{emit unavailable $phase}
    exit 1
}
