"""Launcher: the GUI by default, `--cli` runs the command line converter (also the PyInstaller entry point)."""
import sys


def run() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from epubconv.__main__ import main as cli

        sys.exit(cli(sys.argv[2:]))
    from epubconv.gui import main

    main(sys.argv[1:])


if __name__ == "__main__":
    run()
