# Replay the real post-submit loop. Never load the desktop worker or touch a window.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'failedResponse','ownedToolReply','incompleteToolReply','canPaintEmpty','reportPreview'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
$start=$src.IndexOf("    traceDelivery invoked")
$end=$src.IndexOf("    throw 'timeout'",$start)
if($start -lt 0 -or $end -le $start){throw 'poll loop missing'}
$loop=[scriptblock]::Create($src.Substring($start,$end-$start).Replace('exit 0','break'))
function node($cls,$name=''){
    $n=[pscustomobject]@{Current=@{ClassName=$cls;Name=$name;ControlType=@{ProgrammaticName='ControlType.Button'}}}
    $n | Add-Member -MemberType ScriptMethod -Name GetRuntimeId -Value {42}
    return $n
}
function Start-Sleep($Milliseconds){}
function traceDelivery($stage){}
function reportStage($stage){
    if($stage -eq 'sent'){$script:receipts+=@($index)}
}
function urlNow {$r.url}
function byName($rx){}
function byClass($rx){'mic'}
function idleEditor {$state -ne 'busy'}
function val($e){@{Current=@{Value=if($state -eq 'draft'){'edit'}else{$blankValue}}}}
function sameQuestion($label,$prompt){$state -ne 'wrong'}
function safeReadback($url,$count){$url -ceq $r.url -and $count -eq 1}
function nativeTurnComplete($cursor){$native}
function paintCompletedTurn {$script:paints++;$script:paintAttempted=$true}
function answerText($nodes){
    switch($state){
        empty {return ''}
        prefix {return 'short'}
        stub {return $marker+' {"name":'}
        frozen {return $marker+' {"name":'}
        nested {return $marker+' {"name":"read","arguments":{}'}
        default {return $expected}
    }
}
function emit($kind,$text,$count){
    if($kind -eq 'snapshot'){$script:snapshots++;$script:latest=$text;return}
    if($kind -ne 'done' -or $count -ne 1 -or $text -cne $r.url -or $latest -cne $expected){throw "unsafe event $kind"}
    $script:finished=$index
}
function pollOriginal {
    if($index -ge $frames.Count){throw "never completed: $frames"}
    $script:state=$frames[$index]
    $script:index++
    $script:turnItems=@($queries[0],$answers[0],(node 'markdown main'),(node 'hotline-card-live-region'),(node 'button' 'Good response'))
    if($state -in 'animate','frozen'){$turnItems[2].Current.ClassName+=' animate'}
    if($state -eq 'frozen'){
        $script:reloaded=$true
        $script:savedLabel=$queries[0].Current.Name
        $script:lastChange=[DateTime]::UtcNow.AddSeconds(-15)
    }
    return $state -ne 'away'
}
$marker='DSH_CALL_0123456789abcdef01234567'
$r=@{url='https://gemini.google.com/app/test';prompt=$marker+' {"name":"function_name"}';toolMarker=$marker;snapshotProgress=$true}
$flat=$true;$turnLog=@{};$before=0;$queryCount=$answerCount=1
$blankValue='placeholder';$queries=@((node 'query' $r.prompt));$answers=@((node 'answer'))
$expected='verified'
foreach($gap in 'empty','busy','draft','wrong','away','animate','prefix','stub','nested'){
    $frames=@('ready',$gap,'ready','ready')
    $index=$finished=$paints=$snapshots=0
    . $loop
    if($finished -ne 4 -or $paints -or ($gap -eq 'empty' -and $snapshots -ne 1)){throw "bad confirmation across $gap"}
}
'OK two consecutive verified polls required; repeated text after empty is not progress'
$expected=$marker+' {"name":"read","arguments":{}}'
foreach($native in $false,$true){
    $frames=@('stub','frozen','stub','stub','ready','ready')
    $index=$finished=$paints=$snapshots=0
    . $loop
    if($finished -ne 6 -or $paints -ne [int]$native -or $snapshots -ne 2){throw "bad tool recovery: $native"}
}
'OK owned tool prefix can trigger repaint only; no incomplete payload released'

$receipts=@();$frames=@('wrong','away','ready','ready')
$index=$finished=$paints=$snapshots=0
. $loop
if($receipts.Count -ne 1 -or $receipts[0] -ne 3){throw 'premature or missing send receipt'}
'OK sent only after full question match in the new turn'

# Simulate 12 minutes in a live preview and verify a fresh check on every lease.
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'reportPreview'},$true)
. ([scriptblock]::Create($def.Extent.Text.Replace('[DateTime]::UtcNow','$now')))
function emit($kind,$text){if($kind -ne 'preview' -or $text){throw 'leaked preview'};$script:renewals++}
function byName($rx){if($control -and $control -match $rx){return $control}}
function urlNow {$address}
$edit=node 'ql-editor ql-blank';$picker=$true;$r.watchPreview=$true
foreach($case in 'text','animate','thinking','stop','pending','empty','wrong','turn','url','file','draft','error','unconfirmed'){
    $acknowledged=$true;$address=$lockedUrl=$r.url;$state='ready';$control=''
    $answerCount=$queryCount=1;$renewals=0;$body='unchanged'
    $panel=@((node 'markdown main'))
    $nextPreviewCheck=[DateTime]::MinValue
    switch($case){
        animate {$body='';$panel[0].Current.ClassName+=' animate'}
        thinking {$body='';$panel[0].Current.ControlType.ProgrammaticName='ControlType.StatusBar';$panel[0].Current.Name='Thinking'}
        stop {$body='';$control='Stop response'}
        pending {$body='';$answerCount=0;$control='Stop response'}
        empty {$body=''}
        wrong {$state='wrong'}
        turn {$queryCount=2}
        url {$address='other'}
        file {$control='Remove file'}
        draft {$state='draft'}
        error {$body='I seem to be encountering an error.'}
        unconfirmed {$acknowledged=$false}
    }
    $now=[DateTime]::UtcNow
    foreach($n in 0..48){
        reportPreview $panel $body
        reportPreview $panel $body
        $now=$now.AddSeconds(15)
    }
    $expected=if($case -in 'text','animate','thinking','stop','pending'){49}else{0}
    if($renewals -ne $expected){throw "invalid preview: $case $renewals"}
}
if(!$src.Contains('while($r.watchPreview -or [DateTime]::UtcNow -lt $until)')){throw 'absolute cutoff still active'}
'OK live preview for 12 simulated minutes; no renewal on missing/foreign UI'

# Exercise the whole supervised loop, not just the preview predicate.
$timedLoop=[scriptblock]::Create($loop.ToString().Replace('[DateTime]::UtcNow','$now'))
function Start-Sleep($Milliseconds){$script:now=$now.AddSeconds(15)}
function toolStub($value){return $false}
function reloadEmptyTurn($url,$stalled){return $true}
function traceDelivery($stage){if($stage -eq 'preview'){$script:traces++}}
function emit($kind,$text,$count){
    switch($kind){
        preview {
            if($text -or ($now-$lastSignal).TotalSeconds -ge 240){throw 'bad preview interval'}
            $script:lastSignal=$now
            $script:renewals++
        }
        snapshot {$script:latest=$text}
        done {
            if($latest -cne 'verified' -or $count -ne 1 -or $text -cne $r.url){throw 'wrong final'}
            $script:finished=$index
        }
        default {throw "unexpected event $kind"}
    }
}
foreach($mode in 'busy','animate'){
    $frames=@($mode)*48+@('ready','ready')
    $control=if($mode -eq 'busy'){'Stop response'}else{''}
    function byName($rx){if($state -eq 'busy' -and $control -match $rx){$control}}
    function answerText($nodes){if($state -eq 'busy'){return ''};if($state -eq 'animate'){return 'unchanged'};return 'verified'}
    $address=$r.url;$queryCount=$answerCount=1;$native=$false
    $now=$epoch=$lastSignal=[DateTime]::UtcNow
    $index=$finished=$traces=$renewals=$paints=0
    . $timedLoop
    if($finished -ne 50 -or $renewals -lt 45 -or $traces -gt 13 -or $paints -or ($now-$epoch).TotalSeconds -ne 750){
        throw "long preview failed ($mode): done=$finished signals=$renewals traces=$traces"
    }
}
'OK 750s supervised loop: no text with Stop, then static preview case; both complete exactly once'
