# Migrator Qt GUI

Qt Widgets front-end for the C++ migration engine.

## Build (Linux)

```bash
cmake -S . -B build-qt -DBUILD_QT_GUI=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build-qt -j4
./build-qt/migrator_gui
```

Qt 6 Widgets is required. On Linux the `qt6-base-dev` package (or an
equivalent Qt installation) provides `Qt6Config.cmake`, `moc` and the headers.

## Build (macOS)

```bash
brew install qt mysql-client libpq
cmake -S . -B build-qt -DBUILD_QT_GUI=ON \
  -DCMAKE_PREFIX_PATH="$(brew --prefix qt)" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build build-qt -j4
```

## Portable Linux directory

```bash
./packaging/qt/build-linux-portable.sh build-qt/migrator_gui
```

This copies Qt runtime libraries and the `xcb` platform plugin into
`release/Migrator-Qt-linux-x86_64/`, then creates a `.tar.gz`. The launcher
sets `LD_LIBRARY_PATH` and `QT_PLUGIN_PATH`, so the target machine does not
need Qt installed.

## Connections

The GUI no longer asks for a raw DSN. Each side has:

- database type (sim / MySQL / PostgreSQL / openGauss / SQL Server / Oracle)
- host, port, username, password, database name
- `Test source connection` / `Test target connection`
- `Discover source tables` after a successful source connection

The UI converts these fields into the engine's internal DSN only at the
boundary. Passwords are kept in the field and are not written to the log.

## Live animation

`qt/migrationview.cpp` renders:

- source/target database nodes
- animated packets along the pipeline
- extraction → transfer → write → verify stages
- current table, rows, rows/s, percentage and errors

It is fed by the existing `Metrics::status_json()` / `tables_json()` data in
`MainWindow::onTick`; it does not use a fake timer-based progress value.


## Installers

- Linux: `./install-linux.sh release/Migrator-Qt-linux-x86_64` installs a launcher under `~/.local`.
- Windows: `build-windows.ps1` runs `windeployqt`; compile `MigratorQt.iss` with Inno Setup.
- macOS: build with `-DBUILD_QT_GUI=ON`, then use `macdeployqt` on the app bundle before zipping/DMG.

The Windows/macOS installers require their native toolchains; the Linux portable
package is the verified artifact in this branch.
