# Replay the real post-submit loop. Never load the desktop worker or touch a window.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'failedResponse','ownedToolReply','incompleteToolReply','canPaintEmpty','reportPreview','reportNativeTurn','mdRawOnly','mdPublish','markdownReply'){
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
function revealFinished{$false}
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
function nativeTurnRunning($cursor){$running}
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

# The user types into the box while the answer is being written: still delivered, once Stop is gone.
$blankEditor=$edit
$edit=node 'ql-editor textarea'
function idleEditor {$false}
function byName($rx){if($state -eq 'stopping' -and 'Stop response' -match $rx){'Stop response'}}
$frames=@('ready','stopping','wrong','ready','ready')
$index=$finished=$paints=$snapshots=0
. $loop
if($finished -ne 5 -or $paints){throw "draft blocked the answer: $finished"}
$edit=$blankEditor
function idleEditor {$state -ne 'busy'}
function byName($rx){}
'OK a later draft neither blocks nor completes the answer by itself'

# A new chat has no ID until its reply starts. Confirm there, publish only at the assigned address.
function urlNow {if($state -in 'home','home-wrong'){$target}elseif($state -eq 'foreign'){'https://gemini.google.com/app/other'}else{$savedUrl}}
function sameQuestion($label,$prompt){$state -notin 'wrong','home-wrong','foreign'}
$savedUrl=$r.url;$target='https://gemini.google.com/app';$priorUrl=$target;$r.url=''
function emit($kind,$text,$count){
    if($kind -eq 'snapshot'){$script:snapshots++;$script:latest=$text;return}
    if($kind -ne 'done' -or $text -cne $savedUrl -or $latest -cne $expected){throw "unsafe event $kind $text"}
    $script:finished=$index
}
$receipts=@();$frames=@('home-wrong','home','home','foreign','foreign','ready','ready')
$index=$finished=$paints=$snapshots=0
. $loop
if($receipts.Count -ne 1 -or $receipts[0] -ne 2 -or $finished -ne 7){throw "new chat: receipts=$receipts done=$finished"}
# Gemini ends that turn with no text and no saved chat: say so after a minute, never before.
$native=$true
$def=[scriptblock]::Create($loop.ToString().Replace('[DateTime]::UtcNow','$now'))
$oldAnswer=${function:answerText};$oldSleep=${function:Start-Sleep}
function Start-Sleep($Milliseconds){$script:now=$now.AddSeconds(5)}
function answerText($nodes){$shownText}
function elements($n){if($n.Current.ClassName -eq 'query'){node 'screen-reader-user-query-label' $r.prompt}else{$n}}
$flat=$false
foreach($case in 'empty','text','stop','running','wrong'){
    $now=[DateTime]::UtcNow
    $native=$case -ne 'running'
    $shownText=if($case -eq 'text'){'visible'}
    function byName($rx){if($case -eq 'stop' -and 'Stop response' -match $rx){'Stop response'}}
    $frames=@('home')+@($(if($case -eq 'wrong'){'home-wrong'}else{'home'}))*20
    $index=0;$receipts=@();$phase='response';$ended=''
    try{. $def}catch{$ended="$_"}
    if($case -eq 'empty'){
        if($phase -ne 'empty-turn' -or $index -lt 12 -or $index -gt 16){throw "empty turn: $phase at $index ($ended)"}
    }elseif($phase -eq 'empty-turn'){throw "false empty turn: $case"}
}
function byName($rx){}
${function:answerText}=$oldAnswer;${function:Start-Sleep}=$oldSleep
$native=$false;$flat=$true
$r.url=$savedUrl
function sameQuestion($label,$prompt){$state -ne 'wrong'}
'OK an empty finished turn is reported after a minute, only when nothing is shown'
'OK new chat confirmed before it has an address; another chat is never adopted'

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
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'reportNativeTurn'},$true)
. ([scriptblock]::Create($def.Extent.Text.Replace('[DateTime]::UtcNow','$now')))
$timedLoop=[scriptblock]::Create($loop.ToString().Replace('[DateTime]::UtcNow','$now'))
function Start-Sleep($Milliseconds){$script:now=$now.AddSeconds(15)}
function toolStub($value){return $false}
function reloadEmptyTurn($url,$stalled){return $true}
function traceDelivery($stage){if($stage -eq 'preview' -or $stage -match '^native_running poll=away '){$script:traces++}}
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
foreach($mode in 'busy','animate','away'){
    # 'away' is an unreadable window: only Gemini's own unfinished turn keeps it alive.
    $running=$mode -eq 'away'
    $frames=@($mode)*48+@('ready','ready')
    # Two bounded in-place re-reads happen first when the window becomes readable again.
    if($running){$frames[0]='busy';$frames+=@('ready','ready')}
    $total=$frames.Count
    $control=if($mode -eq 'busy'){'Stop response'}else{''}
    function byName($rx){if($state -eq 'busy' -and $control -match $rx){$control}}
    function answerText($nodes){if($state -eq 'busy'){return ''};if($state -eq 'animate'){return 'unchanged'};return 'verified'}
    $address=$r.url;$queryCount=$answerCount=1;$native=$false
    $now=$epoch=$lastSignal=[DateTime]::UtcNow
    $index=$finished=$traces=$renewals=$paints=0
    . $timedLoop
    if($finished -ne $total -or $renewals -lt 45 -or $traces -gt 13 -or $paints -or ($now-$epoch).TotalSeconds -ne 15*$total){
        throw "long preview failed ($mode): done=$finished signals=$renewals traces=$traces"
    }
}
$running=$false
# Gemini finished, but the window kept Stop and never drew the reply (seen 2026-12-25).
$frames=@('busy')*40
$control='Stop response';$native=$true;$phase='';$finishedAt=$null
$oldElements=${function:elements};$flat=$false
function elements($n){if($n.Current.ClassName -eq 'query'){node 'screen-reader-user-query-label' $r.prompt}elseif($n -eq $answers[-1]){$turnItems[2..4]}else{$n}}
$now=$epoch=$lastSignal=[DateTime]::UtcNow
$index=$finished=$traces=$renewals=$paints=0
$ended=''
try{. $timedLoop}catch{$ended=$_.Exception.Message}
if($phase -ne 'blank-turn' -or $finished -or $renewals -gt 6 -or ($now-$epoch).TotalSeconds -gt 120){
    throw "blank finished turn: $phase at $index renewals=$renewals ($ended)"
}
# A blank panel that fills in within the minute is still delivered once.
$frames=@('busy')*3+@('ready','ready')
$phase='';$finishedAt=$null
$now=$epoch=$lastSignal=[DateTime]::UtcNow
$index=$finished=$traces=$renewals=$paints=0
. $timedLoop
if($finished -ne 5 -or $phase -eq 'blank-turn'){throw "late paint lost: $finished $phase"}
$native=$false;$finishedAt=$null;$control='';$flat=$true
${function:elements}=$oldElements
'OK a finished turn with a stale Stop button is reported within two minutes; late text is still delivered'
'OK 750s supervised loop: no text with Stop, static preview, unreadable window with a native turn; all complete exactly once'

# Re-read the label on fresh frames in both tree shapes; no submission code on retries.
function Start-Sleep($Milliseconds){$script:now=$now.AddMilliseconds($Milliseconds)}
function press($button){$script:sends++;throw 'unexpected resend'}
function traceDelivery($stage){$script:stages+=@($stage)}
function reportStage($stage){if($stage -eq 'search'){$script:searchCount++}}
function byName($rx){}
function elements($n){if($n.Current.ClassName -eq 'query'){$label}else{$panel}}
function answerText($nodes){'verified'}
function markdownReply($items,$raw){$script:walks++;return '### verified'}
function pollOriginal {
    $script:index++
    if($index -gt 14){throw 'unbounded retry'}
    $script:label=$null
    if($case -ne 'missing' -and $index -gt 1){
        $value=if($case -eq 'wrong'){'other'}elseif($index -eq 2){'late'}else{$r.prompt}
        $script:label=node 'screen-reader-user-query-label' $value
    }
    $script:queries=@(if($flat){$label | Where-Object {$_}}else{node query})
    $script:turnItems=@($label,$answers[0])+$panel
    return $true
}
function emit($kind,$text,$count){
    if($kind -eq 'snapshot'){$script:latest=$text;return}
    if($kind -ne 'done' -or $latest -cne '### verified'){throw 'unsafe output'}
    $script:finished=$index
}
$r.prompt='late prompt';$r.watchPreview=$false
$status=node status 'Searching the web...';$status.Current.ControlType.ProgrammaticName='ControlType.StatusBar'
$panel=@((node 'markdown main'),$status,(node 'hotline-card-live-region'),(node button 'Good response'))
foreach($flat in $false,$true){
    foreach($case in 'late','wrong','missing'){
        $now=[DateTime]::UtcNow;$stages=@();$state='ready'
        $sends=$finished=$index=$walks=$searchCount=0
        try{. $timedLoop}catch{if($_.Exception.Message -cne 'query mismatch'){throw}}
        if($sends){throw 'resend'}
        if($case -eq 'late'){
            if($finished -ne 4 -or $walks -ne 1 -or $searchCount -ne 1 -or $stages -notcontains 'native_search_observed=1'){throw "late label or search: $stages"}
        }elseif($finished -or $index -lt 8 -or $walks -or $stages[-1] -notmatch '^label_(missing|mismatch)$'){throw 'incorrect mismatch handling'}
    }
}
'OK late/missing/wrong labels, final-only Markdown, search status with nonempty answer'

# Replay a growing answer with real root capture, publication and final rendering.
foreach($fn in 'answerText','mdChildren','mdNode','mdInline','mdRun','mdClean','mdPublish','markdownReply'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    . ([scriptblock]::Create($def.Extent.Text.Replace('[Windows.Automation.TreeWalker]::RawViewWalker','$fakeWalker')))
}
$fakeWalker=[pscustomobject]@{}
$fakeWalker | Add-Member ScriptMethod GetFirstChild {param($n) $n.Current.First}
$fakeWalker | Add-Member ScriptMethod GetNextSibling {param($n) $n.Current.Next}
$tp=[pscustomobject]@{}
$tp | Add-Member ScriptMethod RangeFromChild {param($n) $n}
$root=node 'markdown main'
$root | Add-Member ScriptMethod GetText {param($limit) $this.Current.Name}
$parts=@(foreach($name in 'one','two','three'){
    $part=node paragraph $name
    $part.Current.ControlType.ProgrammaticName='ControlType.Group'
    $part
})
$root.Current.First=$parts[0]
function pollOriginal {
    $script:index++
    if($index -gt 4){throw 'missing final reply'}
    if($index -eq 4){$script:panel+=node button 'Good response';return $true}
    if($index -gt 1){$parts[$index-2].Current.Next=$parts[$index-1]}
    $visible=$parts[0..($index-1)]
    $root.Current.Name=$visible.Current.Name -join "`n"
    $script:panel=@($root)+$visible
    return $true
}
function emit($kind,$text,$count){$script:events+=@("${index}:${kind}:$text")}
$flat=$r.snapshotProgress=$false
$label=node 'screen-reader-user-query-label' $r.prompt
$queries=@((node query));$events=@();$index=0
. $timedLoop
if(($events -join '|') -cne "3:blocks:one|4:chunk:one`n`ntwo`n`nthree|4:done:$($r.url)"){throw "bad progressive delivery: $events"}
'OK settled blocks precede exactly one complete Markdown reply'
