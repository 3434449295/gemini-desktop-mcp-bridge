# Offline: Gemini's unfinished native turn must renew the relay, and nothing else may.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'beginTurnLog','readTurnEvents','turnEventAt','startedByThisSend','nativeTurnComplete','nativeTurnRunning','reportNativeTurn','byName','staleStop'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
function emit($kind,$data){if($kind -ne 'preview' -or $data){throw 'metadata only'};$script:emitted++}
function traceDelivery($stage){$script:traces+=$stage}
function line($at,$phase){'['+$at.ToString('yyyy-MM-ddTHH:mm:ss.fffZ')+"] [INFO] [turn_lifecycle] Received a web turn-lifecycle emit; phase and clientTools: $phase false`n"}
function check($case,$expected){
    $script:emitted=0
    $script:nextNativeCheck=[DateTime]::MinValue
    reportNativeTurn
    if($emitted -ne $expected){throw "failed: $case ($emitted)"}
}
$file=[IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($file,(line ([DateTime]::UtcNow.AddMinutes(-1)) 'start'))
    $turnLog=beginTurnLog $file
    $r=@{watchPreview=$true}
    $acknowledged=$true
    $traces=@()
    $pollState='turns:2/3'
    $previewState='none'
    $nextNativeTrace=[DateTime]::MinValue
    check 'older start is not ours' 0
    [IO.File]::AppendAllText($file,"[noise] other line`n")
    check 'no lifecycle line' 0
    [IO.File]::AppendAllText($file,(line $turnLog.since.AddMilliseconds(400) 'start'))
    check 'running turn renews even when the window is unreadable' 1
    if($traces.Count -ne 1 -or $traces[0] -cne 'native_running poll=turns:2/3 preview=none'){throw 'missing reason'}
    $emitted=0
    reportNativeTurn
    if($emitted){throw 'throttle'}
    check 'renews again after the interval' 1
    if($traces.Count -ne 1){throw 'trace flood'}
    $acknowledged=$false
    check 'unconfirmed question' 0
    $acknowledged=$true
    $r.watchPreview=$false
    check 'standalone worker' 0
    $r.watchPreview=$true
    $since=$turnLog.since
    $turnLog.since=$since.AddMinutes(-21)
    check 'start outside this send' 0
    $turnLog.since=$since
    [IO.File]::AppendAllText($file,'[partial')
    check 'half-written log' 0
    [IO.File]::AppendAllText($file,"]`n"+(line ([DateTime]::UtcNow) 'complete'))
    check 'finished turn stops renewing' 0
    $turnLog.minAge=0
    Start-Sleep -Milliseconds 20
    # A complete at the clock's current instant must not precede its start in this fixture.
    $since=[DateTime]::UtcNow.AddSeconds(-60)
    [IO.File]::WriteAllText($file,(line $since.AddSeconds(1) 'start'))
    $turnLog.offset=0
    $turnLog.since=$since
    check 'same turn without completion' 1
    [IO.File]::AppendAllText($file,(line $since.AddSeconds(50) 'complete'))
    if(!(nativeTurnComplete $turnLog)){throw 'completion still recognized'}
    $traces=@()
    $nextNativeTrace=[DateTime]::MinValue
    check 'completed turn never renews' 0
    if($traces.Count -ne 1 -or $traces[0] -cne 'native_finished poll=turns:2/3 preview=none'){throw 'missing finish reason'}
    foreach($case in @(@(21,0),@(19,1))){
        $since=[DateTime]::UtcNow.AddMinutes(-$case[0])
        [IO.File]::WriteAllText($file,(line $since.AddSeconds(1) 'start'))
        $turnLog.since=$since
        check "turn running $($case[0]) minutes" $case[1]
    }
    [IO.File]::AppendAllText($file,(line ([DateTime]::UtcNow) 'start'))
    check 'another turn makes ownership ambiguous' 0
    $turnLog=$null
    check 'no log' 0
    # A Stop button left behind by a finished turn must not block a new chat forever.
    foreach($case in 'finished','recent','running','unpaired','later','partial','missing','draft','file','nostop','action','nopicker'){
        $old=[DateTime]::UtcNow.AddMinutes(-10)
        $text="[noise] line`n"+(line $old 'start')+(line $old.AddSeconds(80) 'complete')
        if($case -eq 'recent'){$text=(line $old 'start')+(line ([DateTime]::UtcNow.AddSeconds(-30)) 'complete')}
        if($case -eq 'running'){$text=(line $old 'start')}
        if($case -eq 'unpaired'){$text=(line $old 'complete')}
        if($case -eq 'later'){$text+=(line $old.AddMinutes(5) 'start')}
        if($case -eq 'partial'){$text+='[partial'}
        [IO.File]::WriteAllText($file,$text)
        $r=@{action=if($case -eq 'action'){'menu'}}
        $picker=$case -ne 'nopicker'
        $edit=@{Current=@{ClassName=if($case -eq 'draft'){'ql-editor'}else{'ql-editor ql-blank'}}}
        $nodes=@(@{Current=@{Name=if($case -eq 'nostop'){'other'}else{'Stop response'}}})
        if($case -eq 'file'){$nodes+=@{Current=@{Name='Remove file'}}}
        $path=if($case -eq 'missing'){"$file.none"}else{$file}
        if([bool](staleStop $path) -ne ($case -eq 'finished')){throw "stale Stop: $case"}
    }
    $use=$src.IndexOf('if(!(staleStop ')
    if($use -lt 0 -or $use -gt $src.IndexOf("`$phase='new'")){throw 'stale Stop is not checked before the new chat'}
    'OK stale Stop accepted only with a finished native turn, blank editor and no attachment'
}finally{Remove-Item -LiteralPath $file}
$loop=$src.IndexOf('while($r.watchPreview')
$renew=$src.IndexOf('        reportNativeTurn',$loop)
if($loop -lt 0 -or $renew -lt 0 -or $renew -gt $src.IndexOf('if(!(pollOriginal)){continue}',$loop)){throw 'must renew before any poll can skip'}
'OK native running turn renews, bounded and metadata only'
