param([Parameter(Mandatory)][string]$Folder, [ValidatePattern("^[a-zA-Z-]+$")][string]$Language="ru",[switch]$Originals)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$as=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1} | Select-Object -First 1
function AwaitResult($op,$t){$as.MakeGenericMethod($t).Invoke($null,@($op)).GetAwaiter().GetResult()}
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Language))
if (-not $engine) { throw "Unavailable OCR language: $Language" }
foreach ($img in Get-ChildItem -LiteralPath $Folder -File) {
 if ($Originals) {
    if ($img.Name -notmatch "\.(png|jpe?g)$") {continue}
 } elseif ($img.Name -notmatch "^[a-f0-9]{20}\.png$") {continue}
 $dst=$img.FullName+"."+$Language+".layout"
 if(Test-Path -LiteralPath $dst){continue}
 $ms=[IO.MemoryStream]::new([IO.File]::ReadAllBytes($img.FullName))
 $st=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
 $dec=AwaitResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($st)) ([Windows.Graphics.Imaging.BitmapDecoder])
 $bm=AwaitResult ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
 $res=AwaitResult ($engine.RecognizeAsync($bm)) ([Windows.Media.Ocr.OcrResult])
 $rows=foreach($line in $res.Lines){$boxes=@($line.Words | ForEach-Object {$_.BoundingRect});$b=$boxes[0];$e=$boxes[-1]; "{0}`t{1}`t{2}`t{3}`t{4}" -f $b.X,$b.Y,($e.X+$e.Width),$b.Height,$line.Text}
 [IO.File]::WriteAllLines($dst+".partial",[string[]]@($rows),[Text.Encoding]::UTF8)
 [IO.File]::Move($dst+".partial",$dst);$st.Dispose();$bm.Dispose()
 }
