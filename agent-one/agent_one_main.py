"""Standalone PyInstaller entry point for Agent One (AgentOne.exe)."""

from __future__ import annotations

import sys

from agent_one.cli import main

if __name__ == "__main__":
    sys.exit(main())
