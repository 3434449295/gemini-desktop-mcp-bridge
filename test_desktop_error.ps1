$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'failedResponse'},$true)
. ([scriptblock]::Create($def.Extent.Text))
$start=$src.IndexOf('        # A failed minimized response')
$end=$src.IndexOf('        # A frozen partial answer',$start)
$gate=[scriptblock]::Create($src.Substring($start,$end-$start))
function idleEditor { !$busy }
function safeReadback($url,$count) { $owned }
foreach($case in 'busy','switched','short','other','partial','rated','actual'){
    $flat=$true;$done=$false;$busy=$false;$owned=$true;$idleSeconds=6
    $reply=$last='I seem to be encountering an error.'
    $items=@()
    switch($case){
        busy {$busy=$true}
        switched {$owned=$false}
        short {$idleSeconds=1}
        other {$reply=$last='I seem to be encountering an error. Here is why.'}
        partial {$last='I seem'}
        rated {$items=@(@{Current=@{Name='Good response'}})}
    }
    $failed=$false
    try{& $gate}catch{
        if($_.Exception.Message -ne 'Gemini response failed'){throw}
        $failed=$true
    }
    if($failed -ne ($case -eq 'actual')){throw "incorrect detection $case"}
}
'OK stable Gemini error and ownership'
# Simulate the minimized renderer holding the first sentence and Stop.
$flat=$true;$busy=$true;$owned=$true;$before=2;$answerCount=3
$lockedUrl='thread';$queries=@(@{Current=@{Name='original'}})
$items=@(@{Current=@{ClassName='markdown animate';Name=''}})
$short='I seem to be encountering an error.'
$full=$short+' Can I try something else for you?'
function byName($rx){if($busy -and 'Stop response' -match $rx){'Stop response'}}
function answerText($nodes){$actual}
function reloadEmptyTurn($url,$stalled){
    if($url -ne 'thread' -or !$stalled){throw 'wrong destination'}
    $script:reads++
    return $true
}
function reportStage($stage){if($stage -ne 'reload'){throw 'wrong progress'}}
$loop=[scriptblock]::Create('do{'+$src.Substring($start,$end-$start)+'}while($false)')
foreach($case in 'early','changed','other','otherTurn','visible','rated','repeated','image','different','stale','complete'){
    $flat=$owned=$true;$answerCount=3;$reads=0;$idleSeconds=12
    $errorRead=$strictReadback=$reloaded=$false
    $r=@{paths=@()};$last=$reply=$actual=$short
    $items=@(@{Current=@{ClassName='markdown animate';Name=''}})
    switch($case){
        early {$idleSeconds=4}
        changed {$owned=$false}
        other {$reply=$actual=$last=$short+' ...'}
        otherTurn {$answerCount=4}
        visible {$flat=$false}
        rated {$items+=@{Current=@{Name='Good response'}}}
        repeated {$errorRead=$true}
        image {$r.paths=@('test.png')}
        different {$actual='new text'}
        complete {$reply=$actual=$last=$full}
    }
    . $loop
    if($case -in 'stale','complete'){
        if($reads -ne 1 -or !$strictReadback -or !$errorRead -or !$reloaded -or $last){throw "missed recovery: $case"}
    }elseif($reads){throw "unsafe recovery: $case"}
}
'OK stale error with Stop: guarded readback'
