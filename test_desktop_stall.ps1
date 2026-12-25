# Replay the minimized seventh-turn stall without sending, navigating or touching Gemini.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'safeReadback','toolStub','ownedToolReply'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if($def){. ([scriptblock]::Create($def.Extent.Text))}
}
$start=$src.IndexOf('        if($flat -and $queryCount -eq $before+1 -and $u -match')
$end=$src.IndexOf('        if($queryCount -ne $before+1',$start)
if($start -lt 0 -or $end -le $start){throw 'missing recovery gate'}
$gate=[scriptblock]::Create('do{'+$src.Substring($start,$end-$start)+'}while($false)')
$flat=$true;$before=6;$queryCount=$answerCount=7
$u=$lockedUrl=$address='https://gemini.google.com/app/test'
$marker='DSH_CALL_0123456789abcdef01234567'
$r=@{toolMarker=$marker;prompt=$marker+' {"name":"function_name","arguments":{"parameter":"value"}}';paths=@()}
$stub=$marker+' {"name":'
$queries=@(@{Current=@{Name='original'}})
$edit=@{Current=@{ClassName='ql-editor ql-blank'}}
$blankValue="問問 Gemini`n";$picker=$true;$owned=$true;$attachment=$false
$stop=@{Current=@{Name='Stop response';IsEnabled=$true;ControlType=@{ProgrammaticName='ControlType.Button'}}}
$nodes=@($stop)
function val($e){@{Current=@{Value=$draftValue}}}
function urlNow {$address}
function byName($rx){if($attachment){'Remove file'}}
function sameQuestion($q,$p){$owned}
function idleEditor {$false}
function reloadEmptyTurn($url,$stalled){$script:reads++;return $true}
function traceDelivery($stage){}
function reportStage($stage){}
function press($e){if($e -ne $stop){throw 'wrong control'};$script:stops++}
function refresh {if($change){$script:address='other'}}
function answerText($items){$actual}
$draftValue=$blankValue
$reads=$stops=$recoveryChecks=0
$idleSeconds=66
foreach($last in 'ordinary answer',($marker+' {"name":"read"}'),'DSH_CALL_aaaaaaaaaaaaaaaaaaaaaaaa {"name":'){
    & $gate
    if($reads){throw 'early navigation on unrelated response'}
}
$actual=$last=$stub
. $gate
if($reads -ne 1 -or !$strictReadback){throw 'missed busy tool stub at 66 seconds'}
$last=$stub;$strictReadback=$false
$idleSeconds=211
. $gate
if($reads -ne 2 -or !$strictReadback){throw 'missed late readback'}
$afterSubmit=$src.Substring($src.IndexOf('    traceDelivery invoked'),$src.IndexOf("    throw 'timeout'")-$src.IndexOf('    traceDelivery invoked')) -replace 'press \$mcpAllow\b',''
if($src -match 'stopStalledTool' -or $afterSubmit -match 'press\s|\.Invoke\(|\.SetValue\('){throw 'active interaction after submission'}
'OK stalled tool readback without stop'
$start=$src.IndexOf('        if(![string]::Equals($last,$reply,[StringComparison]::Ordinal)){')
$end=$src.IndexOf("    throw 'timeout'",$start)
if($start -lt 0 -or $end -le $start){throw 'missing progress gate'}
$progress=[scriptblock]::Create('do{'+$src.Substring($start,$end-$start)+'while($false)')
function emit($kind,$value){$script:emitted++}
function Start-Sleep($Milliseconds){}
$emitted=$stops=$reads=0
$lastProgressText=$reply=$stub;$last='';$lastChange=[DateTime]::UtcNow.AddSeconds(-212)
$stamp=$lastChange
. $progress
if($lastChange -ne $stamp -or $emitted -or $last -cne $stub){throw 'duplicate renewed timeout'}
. $progress
if($stops -or $reads -or $emitted){throw 'stalled stub must stay passive'}
$deferReply=$true;$r.snapshotProgress=$true
function emit($kind,$value){if($kind -ne 'snapshot'){throw 'leaked partial answer'};$script:emitted++}
$reply='new content'
. $progress
if($lastChange -le $stamp -or $emitted -ne 1){throw 'missed real progress'}
'OK unchanged readback deadline and deferred progress'
