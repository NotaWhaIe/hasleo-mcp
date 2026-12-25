param([switch]$SideBySide)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$fx="$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319"
$outputName=if($SideBySide){'HasleoMcp.Retention.exe'}else{'HasleoMcp.exe'}
& "$fx\csc.exe" /nologo /target:exe /platform:x64 /codepage:65001 "/out:$outputName" /r:System.Web.Extensions.dll /r:"$fx\WPF\UIAutomationClient.dll" /r:"$fx\WPF\UIAutomationTypes.dll" /r:"$fx\WPF\WindowsBase.dll" Server.cs Hasleo.cs
if ($LASTEXITCODE) {throw 'Build failed'}
