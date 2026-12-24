# Run only the real preflight and new-chat/model selection, never the writer or a live window.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'byName','byClass','idleEditor','pickerlessCandidate','recoverFreshPicker','waitForIdleEditor'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
$start=$src.IndexOf('    $readyUntil=')
$target=$src.IndexOf('    $target=urlNow',$start)
$end=$src.IndexOf('    if($r.paths){',$target)
if($target -lt 0 -or $end -lt $target -or $end -gt $src.IndexOf('    traceDelivery writing',$target)){throw 'unsafe slice'}
if($start -lt 0 -or $end -le $start){throw 'preflight changed'}
$loop=[scriptblock]::Create($src.Substring($start,$end-$start).Replace('$tp=$doc.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)','$tp=$null').Replace('[DateTime]::UtcNow','$script:now'))
function node($name,$type,$cls=''){
    $x=[pscustomobject]@{Current=@{Name=$name;ControlType=@{ProgrammaticName="ControlType.$type"};ClassName=$cls;IsEnabled=$true}}
    $x|Add-Member -MemberType ScriptMethod -Name GetRuntimeId -Value {42}
    $x
}
function val($x){@{Current=@{Value=if($x -eq $docNode){urlNow}elseif($case -in 'hiddenDraft','homeHidden' -or ($case -eq 'lateDraft' -and $script:n -ge 6)){'draft'}elseif($case -in 'placeholder','homePlaceholder'){([char]0x554F).ToString()*2+' Gemini'}else{"`n"}}}}
function elements($x){
    if($case -eq 'bounded' -and $now -lt $epoch.AddSeconds(117)){return}
    $docNode
}
function urlNow {
    if($clicks -and ($case -eq 'bounded' -or ($case -in 'slow','last' -and $now -lt $clicked.AddSeconds($limit)))){return 'https://gemini.google.com/app/aa'}
    if($case -eq 'homeSlash'){return 'https://gemini.google.com/u/1/app/?test=1'}
    if($case -eq 'homeChange' -and $paints){'https://gemini.google.com/app/bb'}elseif($script:clicks -or $case -like 'home*'){'https://gemini.google.com/app'}elseif($case -eq 'switch' -and $script:n -gt 1){'https://gemini.google.com/app/bb'}else{'https://gemini.google.com/app/aa'}}
function initWindowPaint {}
$appRoot='C:\none'
function beginTurnLog($path){}
function readTurnEvents($log,$rx){}
function followReload($log,$oldId){$false}
function staleStop($path){$false}
function revealWindow($ready){$script:shown++}
function traceDelivery($stage){}
function repaintPicker {
    if(!$flat -or $n -lt 6){throw 'unsafe repaint'}
    $script:paints++
}
function reportStage($stage){}
function expandMenu($x){if(!$x -or $x -ne $picker){throw 'unexpected menu'}}
function option($rx){@('Hydrogen','High') | Where-Object {$_ -match $rx} | Select-Object -First 1}
function press($x){
    if($case -eq 'homeSelect' -and $x -in 'Hydrogen','High'){
        $script:choices+=$x
        return
    }
    if(!$x -or $x.Current.Name -ne 'New chat'){throw 'unexpected action'}
    $script:clicked=$now
    $script:clicks++
}
function Start-Sleep($Milliseconds){
    if((++$script:sleeps) -gt $cap){throw 'still loading'}
    # Keep short action preflights on the original 26-call guard.
    if(!$r.action){$script:now=$now.AddMilliseconds($Milliseconds)}
}
function refresh {
    $script:n++
    $script:flat=$true
    $script:edit=node 'prompt' 'Edit' 'ql-editor ql-blank'
    $script:picker=$null
    $script:queryCount=$script:answerCount=1
    $script:turnItems=@()
    $script:nodes=@($edit;(node 'New chat' 'Hyperlink');(node 'mic' 'Button' 'speech_dictation_mic_button'))
    if($case -eq 'draft'){$edit.Current.ClassName='ql-editor'}
    if($case -eq 'stop'){$script:nodes+=node 'Stop response' 'Button'}
    if($case -eq 'file'){$script:nodes+=node 'Remove file' 'Button'}
    if($case -eq 'animation'){$script:turnItems=@(node 'generating' 'Group' 'markdown animate')}
    if($case -eq 'switch' -and $n -gt 2){throw 'still loading'}
    if($case -in 'normal','bounded' -or ($script:clicks -and $case -ne 'stuck')){$script:picker=node 'Helium' 'Button' 'input-area-switch'}
    if($script:clicks -or $case -like 'home*'){$script:queryCount=$script:answerCount=0}
    if($case -eq 'afterNew'){
        if(!$clicks -or $paints){$script:picker=node 'Helium' 'Button' 'input-area-switch'}else{$script:picker=$null}
    }
    if($case -eq 'homeVisible' -or ($case -eq 'homeFocus' -and $paints)){$script:flat=$false}
    if($case -in 'homeCompact','homeNoLink' -and !$paints){
        $script:nodes=@($edit;(node 'mic' 'Button' 'speech_dictation_mic_button'))
        if($case -eq 'homeCompact'){$script:nodes+=node 'Open mode picker' 'Button' 'gds-mode-switch-button'}
    }
    if($case -eq 'homeSend'){$script:nodes+=node 'Send message' 'Button'}
    if($case -eq 'homeConsent'){$script:nodes+=node 'Agree' 'Button'}
    if($case -eq 'homeFile'){$script:nodes+=node 'Remove file' 'Button'}
    if($case -eq 'homeStop'){$script:nodes+=node 'Stop response' 'Button'}
    if($case -eq 'homeTurn'){$script:queryCount=$script:answerCount=1}
    if($case -eq 'homeAnimation'){$script:nodes+=node 'busy' 'Group' 'loading-indicator'}
    if($case -like 'home*' -and $paints -and $case -ne 'homeStuck'){$script:picker=node 'Helium' 'Button' 'input-area-switch'}
    if($case -eq 'homeTwice' -and $clicks){$script:picker=$null}
    if($case -eq 'homeDisabled' -and $paints){$picker.Current.IsEnabled=$false}
    if($case -eq 'homeSelect' -and $choices.Count){$picker.Current.Name=$choices -join ' '}
    if($case -like 'covered*'){
        $script:flat=$false
        $script:picker=if(!$clicks -or ($shown -and $case -eq 'covered')){node 'Helium' 'Button' 'input-area-switch'}
    }
    if(($case -eq 'homeDraft' -and $n -ge 6) -or ($case -eq 'homeLate' -and $paints)){$edit.Current.ClassName='ql-editor'}
}
$docNode=node 'Gemini' 'Document'
$epoch=[datetime]'2026-12-24'
foreach($case in 'covered','coveredStuck','slow','last','bounded','missing','normal','placeholder','lateDraft','draft','hiddenDraft','stop','file','animation','menu','thread','switch','stuck','home','homeSlash','homeSelect','homeCompact','homeNoLink','homeVisible','homeFile','homeStop','homeAnimation','homeTurn','homeDraft','homeMenu','homeThread','homeLate','homeFocus','homeStuck','afterNew','homeTwice','homeChange','homeDisabled','homeSend','homeConsent','homeHidden','homePlaceholder','homeCheck'){
    $script:now=$epoch
    $script:clicked=$script:freshReason=$null
    $limit=if($case -eq 'slow'){20}elseif($case -eq 'bounded'){33}else{45}
    $cap=if($case -in 'covered','coveredStuck','slow','last','bounded','homeTwice'){400}else{26}
    $script:choices=@()
    $script:paints=0
    $script:clicks=$script:n=$script:sleeps=$script:shown=0
    $r=@{prompt='test';model='Helium'}
    if($case -eq 'homeSelect'){$r.model='Hydrogen';$r.effort='high'}
    if($case -eq 'homeCheck'){$r.action='check-failure'}
    if($case -in 'menu','homeMenu'){$r.action='menu'}
    if($case -in 'thread','homeThread'){$r.url=urlNow;$r.count=1}
    $phase='connect'
    $outcome='ready'
    try{& $loop}catch{$outcome=$_.Exception.Message}
    if($case -like 'covered*'){
        $elapsed=($now-$clicked).TotalSeconds
        $good=if($case -eq 'covered'){$outcome -eq 'ready' -and $shown -eq 1 -and $elapsed -lt 4}
            else{$outcome -eq 'not fresh' -and $shown -eq 2 -and $elapsed -lt 46}
        if(!$good -or $clicks -ne 1 -or $paints){throw "$case outcome=$outcome shown=$shown clicks=$clicks elapsed=$elapsed"}
        continue
    }
    if($shown -and $flat){throw "$case showed a minimized window"}
    if($case -eq 'homeSelect' -and ($choices -join ' ') -cne 'Hydrogen High'){throw "model/effort: $outcome $choices"}
    $expected=[int]($case -in 'home','homeSlash','homeSelect','homeCompact','homeLate','homeFocus','homeStuck','afterNew','stuck','homeTwice','homeChange','homeDisabled','homePlaceholder')
    if($paints -ne $expected){throw "$case outcome=$outcome repaint=$paints expected=$expected"}
    if($case -in 'slow','last','bounded','homeTwice'){
        $elapsed=($now-$clicked).TotalSeconds
        $reason=if($case -eq 'bounded'){'address'}elseif($case -eq 'homeTwice'){'picker'}
        $want=if($reason){'not fresh'}else{'ready'}
        if($clicks -ne 1 -or $outcome -ne $want -or $freshReason -cne $reason -or $elapsed -lt $limit -or $elapsed -gt $limit+0.23){
            throw "$case outcome=$outcome clicks=$clicks elapsed=$elapsed reason=$freshReason"
        }
    }elseif($case -in 'homeLate','homeFocus','homeStuck','homeChange','homeDisabled'){
        if($clicks -or $outcome -notin 'busy','not ready'){throw "$case unsafe recovery: $outcome"}
    }elseif($case -eq 'homeThread'){
        if($clicks -or $outcome -ne 'stale'){throw "home delta: $outcome"}
    }elseif($case -in 'missing','normal','placeholder','home','homeSlash','homeSelect','homeCompact','afterNew','homePlaceholder'){
        if($outcome -ne 'ready' -or $clicks -ne 1){throw "$case outcome=$outcome clicks=$clicks"}
    }elseif($case -eq 'stuck'){
        if($clicks -ne 1 -or $outcome -notin 'not ready','not fresh'){throw 'failed fresh page accepted or repeated'}
    }elseif($case -eq 'thread'){
        if($clicks -or $outcome -ne 'stale'){throw "delta unsafe: $outcome"}
    }elseif($clicks -or $outcome -notin 'draft','still loading','busy'){throw "$case outcome=$outcome clicks=$clicks"}
    "PASS $case : $outcome clicks=$clicks paints=$paints"
}
