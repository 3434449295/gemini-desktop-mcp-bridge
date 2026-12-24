# Offline RawView fixtures. Extract functions only; never start the worker.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
$src=Get-Content "$PSScriptRoot\gemini_desktop.ps1" -Raw -Encoding UTF8
$ast=[Management.Automation.Language.Parser]::ParseInput($src,[ref]$null,[ref]$null)
foreach($def in $ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -match '^(md[A-Z]|markdownReply)'},$true)){
    . ([scriptblock]::Create($def.Extent.Text.Replace('[Windows.Automation.TreeWalker]::RawViewWalker','$fakeWalker')))
}
function check($actual,$expected){
    if(![string]::Equals($actual,$expected,[StringComparison]::Ordinal)){throw "Expected <$expected> got <$actual>"}
}
function node($kind,$name='',$kids=@(),$local='',$weight=400,$cls=''){
    $n=[pscustomobject]@{Current=@{ControlType=@{ProgrammaticName="ControlType.$kind"};ClassName=$cls;Name=$name;LocalizedControlType=$local};Kids=@($kids);Weight=$weight;Next=$null}
    if($n.Kids.Count){$n.Kids[-1].Next=$null}
    for($i=1;$i -lt $n.Kids.Count;$i++){$n.Kids[$i-1].Next=$n.Kids[$i]}
    $n | Add-Member ScriptMethod GetAttributeValue {param($id) $this.Weight}
    $n | Add-Member ScriptMethod GetCurrentPattern {param($id) $this}
    return $n
}
$fakeWalker=[pscustomobject]@{}
$fakeWalker | Add-Member ScriptMethod GetFirstChild {param($n) if($n.Current.Name -eq 'boom'){throw 'stale'}; $n.Kids[0]}
$fakeWalker | Add-Member ScriptMethod GetNextSibling {param($n) $n.Next}
$tp=[pscustomobject]@{}
$tp | Add-Member ScriptMethod RangeFromChild {param($n) $n}
function elements($n){$n.Kids}
function val($n){$n}
function render($kids,$raw='fallback'){
    $root=node Group '' $kids -cls 'markdown main'
    markdownReply @($root) $raw
}
function inlineCode($s){node Text '' (node Text $s) '代码'}
function block($s,$lang='text'){
    $container=node Group '' @((node Text $s),(node Button '複製代碼')) -cls "code-container language-$lang"
    node Group '' @((node Text Python),(node Button '下載程式碼'),$container) -cls 'code-block foo'
}
$paragraph=node Group '' @((node Text 'A '),(node Text bold -weight 700),(node Text "!$([char]65532)"))
check (render @((node Text Intro -local 标题 -weight 380),$paragraph,(node Text End -local heading -weight 470),(node Text More -local 標題))) "## Intro`n`nA **bold**!`n`n### End`n`n### More"
check (render (node Group '' $paragraph '引用标记')) '> A **bold**!'
$link=node Hyperlink url
foreach($url in 'https://test','http://test','mailto:a@b'){
    $link.Current.Value=$url
    check (render $link) "[url]($url)"
}
$link.Current.Value='javascript:alert(1)'
check (render $link) url
$sub=node List '' (node ListItem '' (node Text nested))
$item=node ListItem '' @((node Text),(node Group '' (node Text one)),$sub)
check (render (node List '' @($item,(node ListItem '' @((node Text),(node Group '' (node Text two))))))) "1. one`n   - nested`n2. two"
function cell($i,$j,$kid){
    $c=node DataItem '' $kid
    $c.Current.Row=$i;$c.Current.Column=$j
    $c
}
$r0=node DataItem '' @((cell 0 1 (node Text B)),(cell 0 0 (node Text A)))
$r1=node DataItem '' @((cell 1 0 (node Text 'a|b')),(cell 1 1 (inlineCode '$x|y$')))
check (render @((node Table '' @($r0,$r1)),(node Button 更多選項))) ('| A | B |'+"`n| --- | --- |`n"+'| a\|b | $x\vert y$ |')
check (render (block ('  x```'+"`n  y") python)) ('````python'+"`n"+'  x```'+"`n  y`n"+'````')
check (render (inlineCode '$x^2$')) '$x^2$'
foreach($s in '$HOME','$a','$x = $y;','echo $a$','$$x$$',' $x$'){check (render (inlineCode $s)) ('`'+$s+'`')}
check (render (block "%%math`nx^2")) ('$$'+"`nx^2`n"+'$$')
check (render (block "%%diagram:mermaid`ngraph TD")) ('```mermaid'+"`ngraph TD`n"+'```')
foreach($lang in 'tex','latex','math','python'){check (render (block "%%math`nx" $lang)) ('```'+$lang+"`n%%math`nx`n"+'```')}
foreach($body in "%%diagram:a!`nx","%%diagram:A`nx","code`n%%math`nx",'%%math'){check (render (block $body)) ('```text'+"`n$body`n"+'```')}
foreach($raw in 'DSH_C','DSH_CALL_0123456789abcdef01234567 {','```text DSH_CALL_0123456789abcdef01234567 {"x":"$x$"} ```','I seem to be encountering an error.'){
    check (render (block "%%math`nx") $raw) $raw
}
check (render (node Text boom)) fallback
check (render (node Image unsupported)) unsupported
$title=node Text Title -local heading
$odd=node Table 'wrong name' (node Text unsupported)
$odd | Add-Member ScriptMethod GetText {param($limit) "raw$([char]65532) table"}
check (render @($title,$odd,$sub)) "### Title`n`nraw table`n`n- nested"
check (render (node Group '' @((node Text 'See '),(node Custom x),(node Text ' here')))) 'See x here'
check (render (node List '' (node ListItem '' @((node Text 'Use '),(inlineCode foo),(node Text ' now'))))) '- Use `foo` now'
check (render @($title,(node Separator),$sub)) "### Title`n`n---`n`n- nested"
check (render @($title,(node Group named (node Custom)),$sub)) fallback
check (render @($title,(node Group named (node Text boom)),$sub)) fallback
check (render (node Group)) fallback
'OK RawView Markdown and fenced source conversion'

# Progressive delivery uses the same fake walker and the real Markdown renderer.
function urlNow {'thread'}
function emit($kind,$data){$script:events+=@($kind+':'+$data)}
function traceDelivery($stage){$script:traces+=@($stage)}
function pollBlocks($kids,$raw='ordinary'){
    $prior=$state.pending
    $state.pending=$null
    $root=node Group '' $kids -cls 'markdown main'
    mdPublish @($root) $raw $state $prior
}
$lockedUrl='thread';$acknowledged=$true;$flat=$deferReply=$false
$events=$traces=@();$state=@{}
$code=block 'a=1' python
$kids=@($title,$paragraph,$sub,$code,(node Group 'tail'))
$final=render $kids
pollBlocks @($title,(node Button copy))
pollBlocks @($title,(node Button copy))
check $events.Count 0
for($i=1;$i -lt $kids.Count;$i++){
    $slice=$kids[0..$i]
    $want=render $kids[0..($i-1)]
    pollBlocks $slice
    check $events.Count ($i-1)
    pollBlocks $slice
    check $events.Count $i
    check $events[-1] ('blocks:'+$want)
    check $final.StartsWith($want,[StringComparison]::Ordinal) True
    # A re-render of an already committed node would now throw.
    $old=$kids[$i-1].Current.Name
    $kids[$i-1].Current.Name='boom'
    pollBlocks $slice
    check $events.Count $i
    $kids[$i-1].Current.Name=$old
}
check ($traces -join ',') firstPublish
check (render $kids) $final
$events=@();$state=@{}
$changing=node Group 'old'
$pair=@($changing,(node Group 'tail'))
pollBlocks $pair
$changing.Current.Name='new '
pollBlocks $pair
check $events.Count 0
pollBlocks $pair
check $events[-1] 'blocks:new'
$changing.Current.Name='boom'
pollBlocks @($changing,$title,$sub)
pollBlocks @($changing,$title,$sub)
check $events[-1] "blocks:new `n`n### Title"
$changing.Current.Name='new'
$events=@()
foreach($front in (node Text inline),(node Hyperlink),(node Image),(node Custom),(node Group),(node Group boom)){
    $state=@{}
    1..2 | ForEach-Object {pollBlocks @($front,$title,$sub)}
}
check (render @((node Group boom),$title)) fallback
foreach($raw in 'DSH_C','DSH_CALL','raw DSH_CALL_123 {}','I seem to be encountering an error.',
        ('```json'+"`nDSH_C`n"+'```'),('```'+"`nDSH_CALL_123 {}`n"+'```')){
    $state=@{}
    1..2 | ForEach-Object {pollBlocks $pair $raw}
}
foreach($mode in 'flat','deferReply'){
    $state=@{}
    Set-Variable $mode $true
    1..2 | ForEach-Object {pollBlocks $pair}
    Set-Variable $mode $false
}
check $events.Count 0
'OK progressive blocks'
