# Offline regression tests for Normal-mode turn virtualization, pinned resync,
# minimized pinned picker recovery, and non-/app subpage handling.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)

# 1. Test refresh() in Normal (!$flat) mode with off-screen turn-content-visibility.
foreach($fn in 'byClass','refresh'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    $code=$def.Extent.Text.Replace('[Windows.Automation.TreeWalker]::RawViewWalker','$fakeWalker')
    . ([scriptblock]::Create($code))
}
function syncMinimized {}
function mk($cls,$name='',$type='Group',$children=@()){
    $o=[pscustomobject]@{
        Current=@{ClassName=$cls;Name=$name;ControlType=@{ProgrammaticName="ControlType.$type"};IsEnabled=$true}
        Children=@($children)
        First=$null;Next=$null;Parent=$null
    }
    $o | Add-Member -MemberType ScriptMethod -Name GetRuntimeId -Value {42}
    $o
}
function linkChain($parent,$items){
    $parent.First=if($items.Count){$items[0]}else{$null}
    for($i=0;$i -lt $items.Count;$i++){
        $items[$i].Parent=$parent
        $items[$i].Next=if($i+1 -lt $items.Count){$items[$i+1]}else{$null}
    }
}
$fakeWalker=[pscustomobject]@{}
$fakeWalker | Add-Member ScriptMethod GetFirstChild {param($n) $n.First}
$fakeWalker | Add-Member ScriptMethod GetNextSibling {param($n) $n.Next}
$fakeWalker | Add-Member ScriptMethod GetParent {param($n) $n.Parent}
$win=[pscustomobject]@{}
$win | Add-Member ScriptMethod GetCurrentPattern {param($p) @{Current=@{WindowVisualState='Normal'}}}
function elements($root){
    if($root -eq $doc){return $script:docNodes}
    return $root.Children
}
$doc=mk 'doc' 'Gemini' 'Document'
$hist=mk 'chat-history lm'
$t0=mk 'conversation-container turn-content-visibility ng-star-inserted' '' 'Group' @((mk 'screen-reader-user-query-label' 'Q0' 'Text'))
$t1=mk 'conversation-container turn-content-visibility ng-star-inserted' '' 'Group' @((mk 'screen-reader-user-query-label' 'Q1' 'Text'),(mk 'response-container ng' 'R1'))
$t2Resp=mk 'response-container ng' 'R2'
$t2=mk 'conversation-container ng-star-inserted' '' 'Group' @((mk 'screen-reader-user-query-label' 'Q2' 'Text'),$t2Resp)
$tLeave=mk 'conversation-container conversation-container-leave-animation' '' 'Group' @()
linkChain $hist @($t0,$t1,$t2,$tLeave)
$script:docNodes=@($hist,(mk 'ql-editor ql-blank' '' 'Edit'),(mk 'input-area-switch' 'Helium' 'Button'))
refresh
if($queryCount -ne 3 -or $answerCount -ne 3 -or $queries.Count -ne 1 -or $answers.Count -ne 1 -or $answers[0] -ne $t2Resp){
    throw "virtualized Normal count failed: q=$queryCount a=$answerCount qc=$($queries.Count) ac=$($answers.Count)"
}
# New turn submitted before response-container appears -> queryCount=4, answerCount=3.
$t3=mk 'conversation-container ng-star-inserted' '' 'Group' @((mk 'screen-reader-user-query-label' 'Q3' 'Text'))
linkChain $hist @($t0,$t1,$t2,$t3)
refresh
if($queryCount -ne 4 -or $answerCount -ne 3 -or $answers.Count -ne 0){
    throw "new turn before response failed: q=$queryCount a=$answerCount"
}
# Blank /app (no chat-history) -> 0/0.
$script:docNodes=@((mk 'ql-editor ql-blank' '' 'Edit'),(mk 'input-area-switch' 'Helium' 'Button'))
refresh
if($queryCount -ne 0 -or $answerCount -ne 0){throw "blank /app count failed: q=$queryCount a=$answerCount"}
'OK Normal-mode turn counting handles turn-content-visibility and new turns'

# 2-4. Exercise preflight + thread slice (pinned resync, minimized pinned picker, subpage return).
foreach($fn in 'byName','byClass','idleEditor','pickerlessCandidate','recoverFreshPicker','recoverPinnedPicker','waitForIdleEditor'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
$start=$src.IndexOf('    $readyUntil=')
$end=$src.IndexOf('    if($r.paths){',$start)
$loop=[scriptblock]::Create($src.Substring($start,$end-$start).Replace('$tp=$doc.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)','$tp=$null').Replace('[DateTime]::UtcNow','$script:now'))

function node($name,$type,$cls='',$url=''){
    $x=[pscustomobject]@{Current=@{Name=$name;ControlType=@{ProgrammaticName="ControlType.$type"};ClassName=$cls;IsEnabled=$true};Url=$url}
    $x | Add-Member -MemberType ScriptMethod -Name GetRuntimeId -Value {42}
    $x
}
function initWindowPaint {}
$appRoot='C:\none'
function beginTurnLog($path){}
function readTurnEvents($log,$rx){}
function followReload($log,$oldId){$false}
function staleStop($path){$false}
function revealWindow($ready){$script:shown++}
function traceDelivery($stage){$script:stages+=@($stage)}
function reportStage($stage){}
function expandMenu($x){}
function option($rx){}
function repaintPicker($address){$script:paints++}
function Start-Sleep($Milliseconds){
    if((++$script:sleeps) -gt 60){throw 'unbounded loop'}
    $script:now=$now.AddMilliseconds($Milliseconds)
}
function urlNow { $script:currentUrl }
function val($x){
    if($x -eq $appDoc){return @{Current=@{Value=$script:currentUrl}}}
    if($x -eq $subDocNode){return @{Current=@{Value='https://gemini.google.com/customize/connectors'}}}
    if($x.Url){return @{Current=@{Value=$x.Url}}}
    return @{Current=@{Value="`n"}}
}
function elements($x){
    if($x -eq $win){
        if($script:currentUrl -match '/app'){return @($appDoc)}
        return @($subDocNode)
    }
    if($x -eq $subDocNode){return $script:subNodes}
    return @()
}
function press($x){
    $script:clicks++
    if($x.Url -eq 'https://gemini.google.com/app/ee64'){ $script:currentUrl='https://gemini.google.com/app/ee64' }
    elseif($x.Current.Name -eq 'New chat'){ $script:currentUrl='https://gemini.google.com/app'; $script:qCnt=$script:aCnt=0 }
    else{ throw "unexpected press: $($x.Current.Name)" }
}
function refresh {
    $script:flat=($case -eq 'pinnedMinimizedPicker')
    $script:edit=node 'prompt' 'Edit' 'ql-editor ql-blank'
    $script:picker=if($case -eq 'pinnedMinimizedPicker' -and !$script:paints){$null}else{node 'Helium' 'Button' 'input-area-switch'}
    $script:queryCount=$script:qCnt
    $script:answerCount=$script:aCnt
    $script:turnItems=@()
    $script:nodes=@($edit;(node 'New chat' 'Hyperlink' 'mat-mdc-list-item ' 'https://gemini.google.com/app');(node 'mic' 'Button' 'speech_dictation_mic_button'))
}

$appDoc=node 'Gemini' 'Document'
$subDocNode=node 'Connectors' 'Document'
$win=node 'Win' 'Window'
$epoch=[datetime]'2026-12-25'

foreach($case in 'pinnedResync','pinnedLoading','pinnedGenerating','unpinnedMismatch','pinnedMinimizedPicker','subpagePinned','subpageNew','subpageDialog'){
    $script:now=$epoch;$script:sleeps=$script:clicks=$script:paints=$script:shown=0;$script:stages=@()
    $script:currentUrl='https://gemini.google.com/app/ee64'
    $script:qCnt=3;$script:aCnt=3
    $script:subNodes=@(
        (node 'Pinned' 'Hyperlink' 'mat-mdc-list-item ng' 'https://gemini.google.com/app/ee64'),
        (node 'New chat' 'Hyperlink' 'mat-mdc-list-item ng' 'https://gemini.google.com/app')
    )
    $r=@{prompt='喂';model='Helium';pinned=$true;url='https://gemini.google.com/app/ee64';count=2}
    switch($case){
        pinnedLoading { $script:qCnt=0;$script:aCnt=0 }
        pinnedGenerating { $script:qCnt=3;$script:aCnt=2 }
        unpinnedMismatch { $r.pinned=$false }
        pinnedMinimizedPicker { $r.count=3 }
        subpagePinned { $script:currentUrl='https://gemini.google.com/customize/connectors' }
        subpageNew { $script:currentUrl='https://gemini.google.com/customize/connectors'; $r.pinned=$false; $r.url=''; $r.count=0 }
        subpageDialog { $script:currentUrl='https://gemini.google.com/customize/connectors'; $script:subNodes+=node 'MCP' 'Group' 'mat-mdc-dialog-container' }
    }
    $phase='connect';$outcome='ready';$before=-1
    try{ . $loop }catch{ $outcome=$_.Exception.Message }
    switch($case){
        pinnedResync { if($outcome -ne 'ready' -or $before -ne 3 -or $stages -notcontains 'pin_count_resync'){throw "$case failed: $outcome before=$before stages=$stages"} }
        pinnedLoading { if($outcome -ne 'stale'){throw "$case failed: $outcome"} }
        pinnedGenerating { if($outcome -ne 'stale'){throw "$case failed: $outcome"} }
        unpinnedMismatch { if($outcome -ne 'stale'){throw "$case failed: $outcome"} }
        pinnedMinimizedPicker { if($outcome -ne 'ready' -or $paints -ne 1 -or $before -ne 3){throw "$case failed: $outcome paints=$paints before=$before"} }
        subpagePinned { if($outcome -ne 'ready' -or $clicks -ne 1 -or $stages -notcontains 'return_from_subpage'){throw "$case failed: $outcome clicks=$clicks stages=$stages"} }
        subpageNew { if($outcome -ne 'ready' -or $clicks -ne 2 -or $stages -notcontains 'return_from_subpage'){throw "$case failed: $outcome clicks=$clicks stages=$stages"} }
        subpageDialog { if($outcome -ne 'not on chat page' -or $clicks -ne 0 -or $sleeps -gt 10){throw "$case failed: $outcome clicks=$clicks sleeps=$sleeps"} }
    }
    "PASS $case : $outcome before=$before clicks=$clicks paints=$paints"
}
# 5. Post-submit MCP confirmation banner: auto-allows @l and delivers final turn; never clicks other connectors.
$pStart=$src.IndexOf("    traceDelivery invoked")
$pEnd=$src.IndexOf("    throw 'timeout'",$pStart)
$postLoop=[scriptblock]::Create($src.Substring($pStart,$pEnd-$pStart).Replace('exit 0','break'))
foreach($fn in 'failedResponse','ownedToolReply','incompleteToolReply','canPaintEmpty','reportPreview','reportNativeTurn','mdRawOnly','mdPublish','markdownReply'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    . ([scriptblock]::Create($def.Extent.Text))
}
function Start-Sleep($Milliseconds){}
function revealFinished{$false}
function nativeTurnComplete($cursor){$false}
function nativeTurnRunning($cursor){$false}
function sameQuestion($label,$prompt){$label.Current.Name -eq $prompt}
function safeReadback($url,$count){$false}
function byName($rx){}
function byClass($rx){@()}
function idleEditor{$true}
function urlNow{'https://gemini.google.com/app/testmcp'}
function answerText($items,$capture){$script:mockReply}
function elements($n){if($n.Current.ClassName -eq 'query'){$script:mockQLabel}else{$script:mockItems}}
$script:allowClicks=0;$script:clickedNames=@();$script:emitted=@()
function press($btn){
    if($btn.Current.Name -notin '允許','一律允許'){throw "unexpected press $($btn.Current.Name)"}
    $script:allowClicks++
    $script:clickedNames+=@($btn.Current.Name)
}
function emit($kind,$text,$count){$script:emitted+=@("${kind}:${text}:${count}")}
function pollOriginal {
    $script:step++
    if($step -gt 10){throw 'loop limit'}
    if($step -eq 1){
        $script:queryCount=$script:answerCount=4
        $script:mockQLabel=node '@demo 列出桌面' 'Text' 'screen-reader-user-query-label'
        $script:mockReply='Let Gemini use list dir'
        $script:mockItems=@(
            (node '' 'Group' 'gem-banner-container'),
            (node 'demo' 'Text' 'header-text'),
            (node '拒絕' 'Button' 'mdc-button'),
            (node '允許' 'Button' 'mdc-button'),
            (node '答得好' 'Button' 'mdc-icon-button')
        )
    }elseif($step -eq 2){
        $script:queryCount=$script:answerCount=5
        $script:mockQLabel=node '允許' 'Text' 'screen-reader-user-query-label'
        $script:mockReply='Allow Gemini to use run pwsh?'
        $script:mockItems=@(
            (node '' 'Group' 'gem-banner-container'),
            (node 'demo' 'Text' 'header-text'),
            (node '不允許' 'Button' 'mdc-button'),
            (node '允許一次' 'Button' 'mdc-button'),
            (node '一律允許' 'Button' 'mdc-button'),
            (node '答得好' 'Button' 'mdc-icon-button')
        )
    }else{
        $script:queryCount=$script:answerCount=6
        $script:mockQLabel=node '一律允許' 'Text' 'screen-reader-user-query-label'
        $script:mockReply='Desktop files: a.txt'
        $script:mockItems=@(
            (node '' 'Group' 'markdown main'),
            (node '答得好' 'Button' 'mdc-icon-button')
        )
    }
    return $true
}
$r=[pscustomobject]@{url='https://gemini.google.com/app/testmcp';prompt='@demo 列出桌面';toolMarker='';autoAllowConnector='@demo';snapshotProgress=$true;watchPreview=$false;pinned=$true;paths=@()}
$flat=$false;$before=3;$target=$priorUrl=$r.url;$turnLog=$null;$blankValue='p'
$queries=@((node 'q' 'Group' 'query'));$answers=@((node 'a' 'Group' 'answer'))
$step=0;$stages=@()
. $postLoop
if($allowClicks -ne 2 -or ($clickedNames -join ',') -cne '允許,一律允許' -or ($emitted -join '|') -notmatch 'snapshot:Desktop files: a\.txt:\|done:https://gemini\.google\.com/app/testmcp:6'){
    throw "mcp auto-allow failed: clicks=$allowClicks names=$($clickedNames -join ',') stages=$stages emitted=$($emitted -join '|')"
}
'PASS mcpAutoAllow : clicked 允許 then 一律允許 for custom @demo and delivered real turn-6 reply'
'OK all send-fix regression checks passed'
