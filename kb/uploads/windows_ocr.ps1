# Runs the OCR engine that is part of Windows 10/11 on a list of PNG files. Local only: nothing is sent anywhere.
#   powershell -File windows_ocr.ps1 -List <one path per line> -Out <result.json> [-Language en-US]
param([Parameter(Mandatory)][string]$List, [Parameter(Mandatory)][string]$Out, [string]$Language = '')
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1

function Wait-Operation($Operation, $Type) {
    $task = $asTask.MakeGenericMethod($Type).Invoke($null, @($Operation))
    $task.Wait()
    $task.Result
}

if ($Language) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Language)) }
else { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if ($null -eq $engine) { exit 3 }

$pages = New-Object System.Collections.ArrayList
foreach ($path in [IO.File]::ReadAllLines($List)) {
    $stream = [IO.File]::OpenRead($path)
    try {
        $decoder = Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync(
                [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream))) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Wait-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Wait-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = New-Object System.Collections.ArrayList
        foreach ($line in $result.Lines) {
            $words = New-Object System.Collections.ArrayList
            foreach ($w in $line.Words) {
                $r = $w.BoundingRect
                [void]$words.Add(@($w.Text, [math]::Round($r.X, 1), [math]::Round($r.Y, 1), [math]::Round($r.Width, 1), [math]::Round($r.Height, 1)))
            }
            [void]$lines.Add(@{ words = $words })
        }
        [void]$pages.Add(@{ lines = $lines })
    }
    finally { $stream.Dispose() }
}
$json = ConvertTo-Json -InputObject @{ language = $engine.RecognizerLanguage.LanguageTag; pages = $pages } -Depth 8 -Compress
[IO.File]::WriteAllText($Out, $json, (New-Object System.Text.UTF8Encoding $false))
