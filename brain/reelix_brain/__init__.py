"""Reelix local brain.

Everything here runs on this machine: no cloud AI APIs. The Rust CLI talks to
this package through `python -m reelix_brain.cli <command> --project <dir>` and
reads one JSON document from stdout.
"""

__version__ = "0.1.0"
