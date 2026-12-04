#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $PSScriptRoot 'outvoice-demo.wav'),
    [switch]$PassThru
)

$ErrorActionPreference = 'Stop'
$target = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $target) { throw "File already exists: $target. Choose another -Destination." }
$temporary = [IO.Path]::Combine([IO.Path]::GetDirectoryName($target), ([Guid]::NewGuid().ToString('N') + '.wav'))
$speaker = New-Object -ComObject SAPI.SpVoice
$stream = New-Object -ComObject SAPI.SpFileStream
try {
    $voices = $speaker.GetVoices('Language=409')
    if ($voices.Count -eq 0) { $voices = $speaker.GetVoices() }
    if ($voices.Count -eq 0) { throw 'Install a Windows speech voice to generate the demo.' }
    $lines = @(
        'When will the prototype be ready for testing?',
        'I will send the prototype on Friday. It includes the new search screen.',
        'Great. I will invite two people to try it on Monday.',
        'Let us review their feedback together next week.'
    )
    $stream.Format.Type = 22  # 22.05 kHz, 16-bit mono PCM
    $stream.Open($temporary, 3, $false)
    try {
        $speaker.AudioOutputStream = $stream
        for ($i = 0; $i -lt $lines.Length; $i++) {
            $speaker.Voice = $voices.Item($i % [Math]::Min(2, $voices.Count))
            $null = $speaker.Speak($lines[$i], 0)
        }
    } finally { $stream.Close() }
    [IO.File]::Move($temporary, $target)
    if ($PassThru) {
        [pscustomobject]@{ Path = $target; VoiceCount = [Math]::Min(2, $voices.Count) }
    } else {
        Write-Output "Import this English demo in OutVoice: $target"
    }
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
}
