"""Interpreter for worker processes and the stdio MCP server on Windows."""
import sys
from pathlib import Path

# Tk can be launched via pythonw.exe. Workers and MCP need standard streams.
PYTHON = Path(sys.executable).with_name("python.exe")
