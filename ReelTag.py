#!/usr/bin/env python3
"""Compatibility entry point for the Qt-only Reeltag application."""

from reeltag_core import *  # noqa: F403


def main() -> None:
    from ReelTagQt import main as qt_main

    qt_main()


if __name__ == "__main__":
    main()
