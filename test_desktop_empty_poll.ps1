# Exercise the actual polling branch, including timers across a successful UIA re-read.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'canPaintEmpty'},$true)
$branch=$ast.Find({param($n) $n -is [Management.Automation.Language.IfStatementAst] -and $n.Extent.Text.StartsWith('if(!$reply){')},$true)
if(!$def -or !$branch){throw 'missing empty reply branch'}
. ([scriptblock]::Create($def.Extent.Text.Replace('[DateTime]::UtcNow','$now')))
function idleEditor { $true }
function safeReadback($url,$count){$url -eq 'thread' -and $count -eq 1}
function nativeTurnComplete($cursor){$elapsed -ge $completeAt}
function answerText($items){''}
function byClass($rx){'mic'}
function reportStage($stage){}
function reloadEmptyTurn($url){$script:reads++;return $true}
function paintCompletedTurn { $script:paints++; $script:paintAttempted=$true }
$loop=[scriptblock]::Create('foreach($elapsed in 0,8,9,10,11,65,180,188,190,200){
    $now=$epoch.AddSeconds($elapsed)
    $previousEmpty=$emptySince;$emptySince=$null
    $strictReadback=$false
    '+$branch.Extent.Text.Replace('[DateTime]::UtcNow','$now')+'
}')
$epoch=[DateTime]::UtcNow
$before=0;$turnLog=@{};$r=@{};$flat=$true;$answerCount=1;$lockedUrl='thread'
$q=@{Current=@{Name='test'}}
$items=$turnItems=@(@{Current=@{ClassName='markdown main animate'}},@{Current=@{ClassName='hotline-card-live-region'}})
foreach($prior in '','partial','DSH_CALL_','I seem to be encountering an error.'){
foreach($completeAt in 5,188,250){
    $last=$lastProgressText=$prior;$emptyReadFor=$null
    $eligible=$prior -in '','partial'
    $emptySince=$null;$reads=$paints=0;$reloaded=$prior -eq 'partial';$paintAttempted=$false
    . $loop
    if($reads -ne 1 -or $paints -ne [int]($eligible -and $completeAt -le 200)){
        throw "completeAt=$completeAt reads=$reads paints=$paints"
    }
}
}
'OK empty polling across early re-read, late completion and absent completion'
