# Builds a single-file Windows program: dist\EpubConverter.exe
#   .\build.ps1                 - normal build (no console window)
#   .\build.ps1 -Console        - debug build that prints errors to a console
#   .\build.ps1 -Out C:\temp\x  - put the exe somewhere else
param(
    [switch]$Console,
    [string]$Out = "$PSScriptRoot\dist"
)

$root = $PSScriptRoot
Set-Location $root

& py -3 -m pip install -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

$mode = if ($Console) { '--console' } else { '--windowed' }
$excludes = 'matplotlib', 'numpy', 'scipy', 'pandas', 'IPython', 'pytest', 'doctest', 'pydoc'
$args = @(
    '--noconfirm', '--clean', '--onefile', $mode,
    '--name', 'EpubConverter',
    '--icon', "$root\assets\app.ico",
    '--add-data', "$root\assets\app.ico;assets",
    '--collect-all', 'tkinterdnd2',
    '--copy-metadata', 'markdown',
    '--collect-submodules', 'markdown.extensions',
    '--specpath', "$root\build",
    '--workpath', "$root\build\work",
    '--distpath', $Out
)
foreach ($m in $excludes) { $args += @('--exclude-module', $m) }
$args += "$root\app.py"

& py -3 -m PyInstaller @args
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$exe = Join-Path $Out 'EpubConverter.exe'
"{0}  ({1:N1} MB)" -f $exe, ((Get-Item $exe).Length / 1MB)
