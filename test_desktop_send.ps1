# Standalone regression test: no application or UIA actions.
$ErrorActionPreference='Stop'
$source=Get-Content -Raw -Encoding UTF8 "$PSScriptRoot\gemini_desktop.ps1"
$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$null,[ref]$null)
foreach($fn in 'norm','verifiedSend','byName'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    if(!$def){throw "missing function $fn"}
    . ([scriptblock]::Create($def.Extent.Text))
}
$edit=[pscustomobject]@{}
$edit|Add-Member ScriptMethod GetRuntimeId { @(42,1) }
$picker=@{Current=@{Name='Neon High'}}
$button=@{Current=@{Name='Send message';IsEnabled=$true;ControlType=@{ProgrammaticName='ControlType.Button'}}}
function urlNow { $script:address }
function val($e) { @{Current=@{Value=$script:value}} }
function refresh {
    $script:tick++
    if($case -eq 'slow' -and $tick -eq 1){Start-Sleep -Milliseconds 4100}
    if($tick -eq 2){
        switch($case){
            'draft' {$script:value='changed'}
            'url' {$script:address='other'}
            'turn' {$script:queryCount++}
            'model' {$picker.Current.Name='Other'}
        }
        $script:nodes=@($button)
    }
}
foreach($case in 'draft','url','turn','model','slow'){
    $tick=0;$address='same';$value='test';$nodes=@();$queryCount=1;$answerCount=1;$flat=$true
    $picker.Current.Name='Neon High'
    $caught=$null
    try{$result=verifiedSend 'test' 'same' 1}catch{$caught=$_.Exception.Message}
    if($case -eq 'slow'){
        if($caught -or $result -ne $button -or $tick -ne 2){throw "delayed button: $caught"}
    }elseif($caught -notin 'draft changed','changed','editor changed'){throw "guard failed: $case ($caught)"}
    "OK $case"
}
# Simulate a delayed accessibility tree without sleeping or touching Gemini.
foreach($fn in 'verifiedSend','waitForIdleEditor','idleEditor'){
    $def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $fn},$true)
    . ([scriptblock]::Create($def.Extent.Text.Replace('[DateTime]::UtcNow','$now')))
}
function Start-Sleep($Milliseconds){$script:now=$now.AddSeconds(5)}
$edit | Add-Member NoteProperty Current @{ClassName='ql-editor ql-blank'}
$stop=@{Current=@{Name='Stop response'}}
$file=@{Current=@{Name='Remove file'}}
$r=@{};$blankValue='placeholder'
function refresh {
    $script:tick++
    if($tick -gt 20){throw 'unbounded wait'}
    if($case -eq 'waitBusy'){return}
    if($case -eq 'changedUrl'){$script:address='other'}
    if($case -eq 'draftBusy'){$edit.Current.ClassName='ql-editor'}
    if($case -eq 'lateFile'){$script:nodes=@($file);return}
    if($case -eq 'lateValue' -and $tick -lt 3){return}
    $script:value='test'
    $script:nodes=switch($case){
        duplicate { $button;$button }
        mixed { $button;$stop }
        lateValue { $button }
        default { }
    }
}
foreach($case in 'waitBusy','changedUrl','draftBusy','lateFile','finished'){
    $address='same';$tick=0;$now=[DateTime]::UtcNow;$nodes=@($stop)
    $edit.Current.ClassName='ql-editor ql-blank'
    if([bool](waitForIdleEditor) -ne ($case -eq 'finished')){throw "idle guard: $case"}
    if($tick -gt 3){throw "idle wait too long: $case"}
}
foreach($case in 'lateValue','lateFile','duplicate','mixed'){
    $address='same';$tick=0;$now=[DateTime]::UtcNow;$nodes=@();$value=$blankValue
    $caught=$null
    try{$result=verifiedSend 'test' 'same' 1}catch{$caught=$_.Exception.Message}
    if($case -eq 'lateValue'){
        if($caught -or $result -ne $button -or $tick -ne 3){throw "late value: $caught"}
    }elseif($caught -notin 'attachment changed','not ready'){throw "unsafe send: $case $caught"}
}
'OK bounded idle wait, delayed editor value, attachment and ambiguous controls'
