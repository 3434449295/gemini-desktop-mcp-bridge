$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'failedResponse'},$true)
. ([scriptblock]::Create($def.Extent.Text))
# Exercise the actual completion gate with a stale minimized UIA snapshot.
$start=$src.IndexOf('        $done=$items')
$end=$src.IndexOf('                traceDelivery completed',$start)
if($start -lt 0 -or $end -le $start){throw 'missing response gate'}
$gate=[scriptblock]::Create('do{'+$src.Substring($start,$end-$start)+'return $true }}}while($false); return $false')
function idleEditor { !$busy }
function byClass($rx) { 'mic' }
function byName($rx) { if($busy){'Stop response'} }
function urlNow { 'thread' }
function node($cls,$name=''){ @{Current=@{Name=$name;ClassName=$cls;ControlType=@{ProgrammaticName='ControlType.Button'}}} }
$flat=$true;$lockedUrl='thread';$last=$reply='partial';$busy=$false
$items=@((node 'markdown markdown-main-panel animate'),(node 'hotline-card-live-region'))
if(& $gate){throw 'accepted partial reply on transient idle'}
$items+=node 'button' 'Copy'
if(& $gate){throw 'accepted animated reply with copy button'}
$items[0]=node 'markdown markdown-main-panel'
if(& $gate){throw 'copy alone is not answer feedback'}
$items+=node 'button' 'Good response'
$items[0]=node 'markdown markdown-main-panel animate'
if(& $gate){throw 'ignored animation with feedback'}
$items[0]=node 'markdown markdown-main-panel'
$lockedUrl='other'
if(& $gate){throw 'accepted switched thread'}
$lockedUrl='thread'
if(!(& $gate)){throw 'missed completed response'}
$busy=$true
if(& $gate){throw 'ignored stop'}
$busy=$false;$reply='changed'
if(& $gate){throw 'accepted unstable text'}
'OK minimized completion gate'
$reply=$last;$idleSeconds=12;$lockedUrl='thread';$before=1;$q=@{Current=@{Name='test'}}
$script:reads=0
function safeReadback($url,$count){ $owned -and $url -eq 'thread' -and $count -eq 2 }
function threadLink($url){ $true }
function reloadEmptyTurn($url,$stalled){ $script:reads++; return $false }
$items=@((node 'markdown markdown-main-panel animate'),(node 'hotline-card-live-region'))
$owned=$false
if((& $gate) -or $reads){throw 'read unrelated turn'}
$owned=$true;$busy=$true
if((& $gate) -or $reads){throw 'early read while generating'}
$busy=$false
if((& $gate) -or $reads -ne 1){throw 'missed guarded readback'}
$reloaded=$true
if((& $gate) -or $reads -ne 1){throw 'repeated early readback'}
'OK readback guards'

# A hidden renderer may keep animate after the native app reports completion.
foreach($fn in 'beginTurnLog','readTurnEvents','turnEventAt','startedByThisSend','nativeTurnComplete','ownedToolReply','incompleteToolReply'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
$file=[IO.Path]::GetTempFileName()
function recordPhase($phase){
    $stamp=[DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    [IO.File]::AppendAllText($file,"[$stamp] [INFO] [turn_lifecycle] Received a web turn-lifecycle emit; phase and clientTools: $phase false" + [Environment]::NewLine)
}
try{
    recordPhase start;recordPhase complete
    $turnLog=beginTurnLog $file
    $answerCount=2;$idleSeconds=14;$reply=$last='CHECK123';$owned=$true;$reloaded=$true
    if(& $gate){throw 'accepted old events'}
    recordPhase start
    if(& $gate){throw 'accepted start alone'}
    recordPhase complete
    $turnLog.since=$turnLog.since.AddSeconds(-14)
    if(nativeTurnComplete $turnLog){throw 'accepted delayed start'}
    $turnLog.since=$turnLog.since.AddSeconds(14)
    $turnLog.minAge=0
    function paintCompletedTurn { $script:painted=$true }
    foreach($case in 'changed','busy','foreign','early','wrongCount','stub','ok','overlap'){
        $busy=$false;$owned=$true;$idleSeconds=14;$answerCount=2;$reply=$last='CHECK123'
        switch($case){
            changed {$reply='new'}
            busy {$busy=$true}
            foreign {$owned=$false}
            early {$idleSeconds=4}
            wrongCount {$answerCount=1}
            stub {$reply=$last='DSH_CALL_0123456789abcdef01234567 {"name":'}
            overlap {recordPhase start}
        }
        $script:painted=$false
        if((& $gate) -or ($painted -ne ($case -eq 'ok'))){throw "bad lifecycle gate: $case"}
    }
    [IO.File]::WriteAllText($file,'')
    if(nativeTurnComplete $turnLog){throw 'accepted truncated log'}
}finally{[IO.File]::Delete($file)}
'OK native completion cross-check'

$deferReply=$true;$turnLog=$null;$r=@{prompt='exact'};$owned=$true
$blankValue=$draft='placeholder'
function val($e){@{Current=@{Value=$draft}}}
function sameQuestion($label,$prompt){$owned}
$items=@((node 'markdown main'),(node 'hotline-card-live-region'),(node 'button' 'Good response'))
$previousReady=$null
if(& $gate){throw 'first feedback accepted without confirmation'}
$previousReady=$reply
if(!(& $gate)){throw 'missed verified feedback after paint'}
$draft='user edit'
if(& $gate){throw 'accepted draft after paint'}
$draft=$blankValue;$owned=$false
if(& $gate){throw 'accepted different question after paint'}
$owned=$true;$flat=$false;$items[2]=node 'button' 'Copy'
if(& $gate){throw 'accepted copy after restore'}
'OK post-paint ownership and feedback'
