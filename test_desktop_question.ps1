# Exercise the real comparison without loading the desktop worker or touching a window.
$ErrorActionPreference='Stop'
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
$def=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'sameQuestion'},$true)
if(!$def){throw 'missing sameQuestion'}
$code=$def.Extent.Text.Replace('[Windows.Automation.TreeWalker]::RawViewWalker.GetParent($label)','$label.Parent')
if($code -ceq $def.Extent.Text){throw 'TreeWalker stub replacement failed'}
. ([scriptblock]::Create($code))

$parent=[pscustomobject]@{Current=@{ClassName='query-text'}}
$label=[pscustomobject]@{Current=@{Name='You said:'};Parent=$parent}
$tp=[pscustomobject]@{}
$tp | Add-Member ScriptMethod RangeFromChild {param($child) $child.Range}
$range=[pscustomobject]@{Text=''}
$range | Add-Member ScriptMethod GetText {param($count) if($count -ne -1){throw 'expected full range'}; $this.Text}
$parent | Add-Member NoteProperty Range $range

function check($case,$shown,$expected,$sent=$original,$header='You said:'){
    $range.Text=$header+$shown
    $result=sameQuestion $label $sent
    if($result -isnot [bool] -or $result -ne $expected){throw "failed: $case"}
}
$original="[DSH_CALL_A7]`nhttps://example.org/repo （1,469 个仓库）"
check 'identical' $original $true
check 'missing space after link' ($original.Replace('repo ','repo')) $true
check 'missing interior space' ($original.Replace('469 个','469个')) $true
check 'collapsed newline' ($original.Replace("`n",' ')) $true
check 'extra whitespace' ($original.Replace(' ',"  `r`n `n")) $true
check 'NBSP' ($original.Replace(' ',[string][char]160)) $true
check 'changed character' ($original.Replace('469','468')) $false
check 'truncated' ($original.Substring(0,$original.Length-1)) $false
check 'trailing text' ($original+'!') $false
check 'different marker' ($original.Replace('A7','B7')) $false
check 'case difference' ($original.Replace('repo','Repo')) $false
$parent.Current.ClassName='other'
check 'wrong parent' $original $false
$parent.Current.ClassName='query-text'
check 'header mismatch' $original $false $original 'you said:'
check 'empty prompt' '' $false ''
check 'whitespace-only prompt' ' ' $false " `t`n"
# Short single-line prompts have no body tail (full == prefixed header).
$label.Current.Name="你說了 允許"
check 'short zh allow' '' $true '允許' "你說了 允許"
$label.Current.Name="你說了 @l 列出桌面目录"
check 'short zh verbatim' '' $true '@l 列出桌面目录' "你說了 @l 列出桌面目录"
check 'short zh mismatch' '' $false '@l 列出别的' "你說了 @l 列出桌面目录"
$label.Current.Name="You said hello"
check 'short en verbatim' '' $true 'hello' "You said hello"
Write-Output 'OK sameQuestion'
