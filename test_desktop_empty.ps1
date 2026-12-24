$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'canPaintEmpty'},$true)
if(!$def){throw 'missing empty completion recovery'}
. ([scriptblock]::Create($def.Extent.Text))
function idleEditor { !$busy }
function safeReadback($url,$count){$owned -and $url -eq 'thread' -and $count -eq 1}
function nativeTurnComplete($cursor){$complete}
function answerText($items){$text}
function byClass($rx){$mic}
$before=0;$turnLog=@{};$r=@{}
foreach($case in 'valid','busy','foreign','visible','early','nonempty','prior','wrong','missing','already','image','noMic','notRead','unstable','noPanel'){
    $flat=$owned=$complete=$mic=$reloaded=$true
    $paintAttempted=$busy=$strictReadback=$false
    $answerCount=1;$lockedUrl='thread';$lastProgressText=$text='';$r.paths=$null
    $emptySince=[DateTime]::UtcNow.AddSeconds(-11)
    $turnItems=@(@{Current=@{ClassName='markdown main animate'}},@{Current=@{ClassName='hotline-card-live-region'}})
    switch($case){
        busy {$busy=$true}
        foreign {$owned=$false}
        visible {$flat=$false}
        early {$emptySince=[DateTime]::UtcNow}
        nonempty {$text='880'}
        prior {$lastProgressText='8'}
        wrong {$answerCount=2}
        missing {$complete=$false}
        already {$paintAttempted=$true}
        image {$r.paths=@('x')}
        noMic {$mic=$false}
        notRead {$reloaded=$false}
        unstable {$strictReadback=$true}
        noPanel {$turnItems=@()}
    }
    if([bool](canPaintEmpty) -ne ($case -eq 'valid')){throw "empty recovery: $case"}
}
'OK owned empty completed turn only'

# Compile the actual native helper but give it a null handle: no real window is touched.
$init=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'initWindowPaint'},$true)
. ([scriptblock]::Create($init.Extent.Text))
$paint=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'paintCompletedTurn'},$true)
. ([scriptblock]::Create($paint.Extent.Text))
function refresh {}
function renewTextPattern {$script:renewed++}
function urlNow {$address}
$p=@{MainWindowHandle=[IntPtr]::Zero;Id=0}
$turnItems=@(@{Current=@{ClassName='markdown main animate'}},@{Current=@{ClassName='hotline-card-live-region'}})
$reply=$text='';$renewed=0;$address='other'
paintCompletedTurn
if($paintAttempted -or $renewed){throw 'ignored last-moment URL change'}
$address=$lockedUrl
paintCompletedTurn
paintCompletedTurn
if(!$paintAttempted -or $renewed -ne 1){throw 'expected one guarded paint attempt'}
'OK native repaint interop and single attempt'
