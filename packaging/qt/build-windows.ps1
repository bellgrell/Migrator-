param(
  [string]$QtBin = "C:\Qt\6.8.0\msvc2022_64\bin",
  [string]$BuildDir = "build-qt"
)
$ErrorActionPreference = "Stop"
cmake -S . -B $BuildDir -DBUILD_QT_GUI=ON -DCMAKE_BUILD_TYPE=Release
cmake --build $BuildDir --config Release -j 4
$out = "dist\Migrator-Qt-windows-x64"
New-Item -ItemType Directory -Force -Path $out | Out-Null
Copy-Item "$BuildDir\Release\migrator_gui.exe" "$out\"
& "$QtBin\windeployqt.exe" --release --no-translations --compiler-runtime "$out\migrator_gui.exe"
Write-Host "Portable app: $out"
Write-Host "Installer: iscc /DAppDir=$out packaging\qt\MigratorQt.iss"
