# Loaded by the serialized desktop worker. Never emit until the original URL is back.
function one($prop,$value){
    $doc.FindFirst(4,[Windows.Automation.PropertyCondition]::new($prop,$value))
}
$nameProp=[Windows.Automation.AutomationElement]::NameProperty
$valueProp=[Windows.Automation.ValuePattern]::ValueProperty
$typeProp=[Windows.Automation.AutomationElement]::ControlTypeProperty

function tickUsage {
    Start-Sleep -Milliseconds 110
    if($win.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Current.WindowVisualState -eq 'Minimized'){
        $anchor=one $nameProp '設定'
        if(!$anchor){$anchor=one $nameProp 'Settings'}
        if(!$anchor){$anchor=one $nameProp '设置'}
        if($anchor){
            $anchor.GetCurrentPattern([Windows.Automation.ScrollItemPattern]::Pattern).ScrollIntoView()
            Start-Sleep -Milliseconds 90
        }
    }
}
function returnLink {
    $link=one $valueProp $original
    if($link -and $link.Current.ControlType -eq [Windows.Automation.ControlType]::Hyperlink -and
        $link.Current.ClassName -match '^mat-mdc-list-item ' -and (val $link).Current.Value -ceq $original){return $link}
}
$phase='usage'
$original=urlNow
$usageUrl=$original -replace '/app(?:/[^?]*)?(?:\?.*)?$','/usage'
$edit=one $typeProp ([Windows.Automation.ControlType]::Edit)
if(!$edit -or $edit.Current.ClassName -notmatch '^ql-editor\b'){throw 'no editor'}
syncMinimized
$edit=one $typeProp ([Windows.Automation.ControlType]::Edit)
$nodes=@($doc.FindAll(4,[Windows.Automation.PropertyCondition]::new($typeProp,[Windows.Automation.ControlType]::Button)))
$picker=byClass '\binput-area-switch\b' | Select-Object -First 1
if(!$picker){
    $picker=byName '^(開啟模式挑選器|打开模式选择器|Open mode picker)'
}
if(!(idleEditor)){throw 'busy'}
$settings=$nodes | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::Button -and $_.Current.Name -match '^(設定|设置|Settings)$'} | Select-Object -First 1
if(!$settings -or !(returnLink)){throw 'no safe return'}
$menu=$settings.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)
if($menu.Current.ExpandCollapseState -ne 'Collapsed'){throw 'menu busy'}
$opened=$false
try {
    $menu.Expand()
    tickUsage
    $entry=$doc.FindAll(4,[Windows.Automation.PropertyCondition]::new($typeProp,[Windows.Automation.ControlType]::MenuItem)) |
        Where-Object {$_.Current.Name -match '^(用量限制|使用量限制|使用限额|Usage limits)$'} | Select-Object -First 1
    if(!$entry -or (urlNow) -cne $original -or $edit.Current.ClassName -notmatch '\bql-blank\b'){throw 'not available'}
    press $entry
    $opened=$true
    for($i=0;$i -lt 12;$i++){
        tickUsage
        $here=urlNow
        if($here -ceq $original){continue}
        if($here -cne $usageUrl){throw 'switched'}
        $list=$doc.FindAll(4,[Windows.Automation.PropertyCondition]::new($typeProp,[Windows.Automation.ControlType]::List)) |
            Where-Object {$_.Current.Name -match '^(用量期間|用量期间|使用时段|Usage periods|Usage windows)$'} | Select-Object -First 1
        if(!$list){continue}
        $rows=@(elements $list | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::ListItem} | ForEach-Object {$_.Current.Name})
        if($rows.Count -lt 2){continue}
        $tier=elements $doc | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::Text -and $_.Current.Name -match '^(PRO|PLUS|ULTRA|FREE)$'} | Select-Object -First 1
        $result=@{rows=$rows;tier=$tier.Current.Name}
        break
    }
}finally{
    if(!$opened){$menu.Collapse()}
    elseif((urlNow) -ceq $usageUrl){
        $back=returnLink
        if(!$back -or (urlNow) -cne $usageUrl){throw 'return unavailable'}
        press $back
        for($j=0;$j -lt 12;$j++){
            tickUsage
            if((urlNow) -ceq $original -and (one $typeProp ([Windows.Automation.ControlType]::Edit)).Current.ClassName -match '^ql-editor\b'){break}
        }
        if($j -ge 12){throw 'return timed out'}
    }
}
if(!$result -or (urlNow) -cne $original){throw 'no data'}
emit usage (ConvertTo-Json -InputObject $result -Compress)
