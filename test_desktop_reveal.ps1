# Offline: a covered window is shown only after Gemini's own completion, and a page
# replacement is followed to an empty chat before anything can be written.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'initWindowPaint','byName','idleEditor','revealFinished','followReload'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text.Replace('[DateTime]::UtcNow','$now')))
}
# The helper must compile, and must refuse a window it does not own.
initWindowPaint
if([GeminiEmptyPaint]::Reveal([IntPtr]::Zero,[uint32]$PID,[Func[bool]]{throw 'touched'})){throw 'foreign window shown'}

$now=[DateTime]'2026-12-25'
function nativeTurnComplete($log){$native}
function revealWindow($ready){$script:shown++}
foreach($case in 'finished','running','minimized','unconfirmed'){
    $native=$case -ne 'running';$flat=$case -eq 'minimized';$acknowledged=$case -ne 'unconfirmed'
    $reveals=$shown=0;$nextReveal=[DateTime]::MinValue
    $start=$now
    while($now -lt $start.AddSeconds(120)){[void](revealFinished);$now=$now.AddSeconds(1)}
    $want=if($case -eq 'finished'){3}else{0}
    if($shown -ne $want){throw "reveal $case shown=$shown"}
}
'OK covered window shown at most three times, only after a confirmed turn finished'

function node($name,$type,$cls='',$id=1){
    $x=[pscustomobject]@{id=$id;Current=@{Name=$name;ControlType=@{ProgrammaticName="ControlType.$type"};ClassName=$cls;IsEnabled=$true}}
    $x|Add-Member -MemberType ScriptMethod -Name GetRuntimeId -Value {$this.id}
    $x|Add-Member -MemberType ScriptMethod -Name GetCurrentPattern -Value {param($k)'pattern'}
    $x
}
function traceDelivery($stage){$script:stages+=@($stage)}
function Start-Sleep($Milliseconds){$script:now=$now.AddMilliseconds($Milliseconds)}
function readTurnEvents($log,$rx){if($case -ne 'none' -and 'x [window_manager] Reloading Gemini shell, force: false' -match $rx){'reload'}}
function geminiDocument {
    if(($now-$begin).TotalSeconds -lt 2){return node 'Gemini' 'Document' '' 1}
    if(($now-$begin).TotalSeconds -lt 3){return}
    node 'Gemini' 'Document' '' $(if($case -eq 'sameId'){1}else{2})
}
function urlNow {if($case -eq 'oldChat' -and !$clicks){'https://gemini.google.com/app/aa'}else{'https://gemini.google.com/app'}}
function press($x){if($x.Current.Name -ne 'New chat'){throw 'unexpected click'};$script:clicks++}
function refresh {
    if($case -eq 'dying' -and ($now-$begin).TotalSeconds -lt 6){throw 'element gone'}
    $script:edit=node 'prompt' 'Edit' $(if($case -eq 'draft'){'ql-editor'}else{'ql-editor ql-blank'})
    $script:picker=if($case -eq 'covered' -and !$shown){$null}else{node 'mode' 'Button'}
    $script:queryCount=$script:answerCount=[int]($case -eq 'oldChat' -and !$clicks)
    $script:nodes=@($edit;(node 'New chat' 'Hyperlink'))
    if($case -eq 'stuck'){$script:nodes+=node 'Stop response' 'Button'}
}
$r=@{}
foreach($case in 'none','fresh','oldChat','covered','dying','sameId','draft','stuck'){
    $begin=$now;$clicks=$shown=0;$stages=@();$doc=$null;$outcome=$null
    try{$outcome="$(followReload @{} '1')"}catch{$outcome="$_"}
    $want=switch($case){none {'False'} draft {'draft'} stuck {'not fresh'} default {'True'}}
    if($outcome -cne $want){throw "reload $case outcome=$outcome"}
    if($clicks -ne [int]($case -eq 'oldChat')){throw "reload $case clicks=$clicks"}
    if($case -eq 'covered' -and $shown -ne 1){throw 'covered page was not shown'}
    if($want -eq 'True' -and !$doc){throw "reload ${case}: old page kept"}
    if(($now-$begin).TotalSeconds -gt 47){throw "reload $case unbounded"}
}
if($src.IndexOf('followReload $reloadLog') -gt $src.IndexOf('    traceDelivery writing')){throw 'must run before writing'}
'OK page replacement followed before writing; drafts and stuck pages refused, one extra click at most'
