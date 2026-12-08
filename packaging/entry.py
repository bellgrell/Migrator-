"""PyInstaller entry point for the standalone CLI/server binary."""
from migaudit.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
