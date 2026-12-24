# Exercise the worker's actual recovery and thread polling without Gemini.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($fn in 'reloadEmptyTurn','safeReadback','pollOriginal'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if($def){. ([scriptblock]::Create($def.Extent.Text))}
}
function traceDelivery($stage){}
function reportStage($stage){}
function press {throw 'recovery must not click'}
function threadLink {throw 'recovery must not use the sidebar'}
function urlNow {$address}
function idleEditor {!$busy}
function byName($rx){if($file){'Remove file'}}
function sameQuestion($label,$prompt){$owned}
function refresh {
    $script:reads++
    if($race){$script:address='other'}
    if($changed){$script:owned=$false}
}
function renewTextPattern {$script:renewed++}
$lockedUrl='thread';$before=2;$r=@{prompt='test'}
$queries=@(@{Current=@{Name='question'}})
$nodes=@(@{Current=@{Name='New chat';ControlType=@{ProgrammaticName='ControlType.Hyperlink'}}})
$picker=$true
$blankValue='placeholder'
function val($e){@{Current=@{Value=$draftValue}}}
foreach($case in 'busy','idle','draft','value','file','foreign','turn','wrong','race','changed','visible'){
    $reads=$renewed=0;$address='thread';$flat=$owned=$true;$queryCount=$answerCount=3
    $edit=@{Current=@{ClassName='ql-editor ql-blank'}}
    $draftValue=$blankValue
    $file=$race=$changed=$false;$busy=$true
    switch($case){
        idle {$busy=$false}
        draft {$edit.Current.ClassName='ql-editor'}
        value {$draftValue='draft'}
        file {$file=$true}
        foreign {$address='other'}
        turn {$queryCount++}
        wrong {$owned=$false}
        race {$race=$true}
        changed {$changed=$true}
        visible {$flat=$false}
    }
    $ok=reloadEmptyTurn $lockedUrl $busy
    if($case -in 'busy','idle'){
        if(!$ok -or !$renewed -or !$reads -or $address -ne 'thread'){throw "failed in-place refresh $case"}
    }elseif($ok -or ($case -notin 'race','changed' -and $reads)){throw "unsafe read $case"}
}
'OK in-place refresh without navigation'
$flat=$true;$reads=0;$strictReadback=$false;$away=$false;$address='other'
$last=$lastProgressText='partial';$edit='old'
if((pollOriginal) -or $reads -or !$away){throw 'read unrelated thread'}
$address='thread'
if(!(pollOriginal) -or !$strictReadback -or $away -or $last -or $lastProgressText -ne 'partial'){throw 'missing return verification'}
$race=$true
if((pollOriginal) -or !$away){throw 'accepted switch during refresh'}
$tail=$src.Substring($src.IndexOf('    press $send'))
if($tail -match 'press \$(new|link)|threadLink|SetFocus\('){throw 'navigation after submission'}
'OK manual switch waits for original and requires question verification'
$start=$src.IndexOf('        if(!$lockedUrl -or !$acknowledged -or $flat -or $reloaded -or $strictReadback -or $deferReply -or $r.watchPreview)')
$end=$src.IndexOf('        $lockedUrl=$u',$start)
if($start -lt 0 -or $end -lt $start){throw 'missing question verification'}
$check=[scriptblock]::Create($src.Substring($start,$end-$start))
$r.prompt='shared prefix';$queries[0].Current.Name='shared prefix'
$reloaded=$false;$owned=$false;$strictReadback=$true
try{. $check;throw 'accepted same prefix but different question'}catch{
    if($_.Exception.Message -ne 'recovered question changed'){throw}
}
$owned=$true
. $check
if($strictReadback){throw 'did not resume matching question'}
'OK matching prefix alone cannot resume another turn'
