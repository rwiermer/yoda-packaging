"""Stop in a debugger (VS Code, PyCharm, any DAP client) inside the Yoda ruleset or portal.

Development only: `./yoda dev debugpy` installs debugpy and this module where the ruleset
(provider) and the portal can import it. Put this where you want to stop:

    import yoda_debug; yoda_debug.breakpoint()

and attach your debugger to localhost:5678 (ruleset) or localhost:5679 (portal).
See docs/development.md.
"""
import shutil
import sys

import debugpy

PORT = 5678          # inside the container; compose.dev.yml publishes it
_listening = False


def listen() -> None:
    """Start the debug server in this process (once). The ruleset runs in one iRODS agent
    process per connection: the first agent that gets here owns the port until it exits."""
    global _listening
    if _listening:
        return
    # Inside iRODS and mod_wsgi, sys.executable is not a Python interpreter.
    python = shutil.which("python3") or shutil.which("python3.12")
    debugpy.configure(python=python, subProcess=False)
    try:
        debugpy.listen(("0.0.0.0", PORT))
    except Exception as e:  # port taken by another agent process that is still running
        print(f"yoda_debug: cannot listen on {PORT}: {e}", file=sys.stderr)
        return
    _listening = True


def breakpoint(wait: bool = True) -> None:
    """Wait for a debugger to attach (unless wait is False), then stop here."""
    listen()
    if not _listening:
        return
    if wait and not debugpy.is_client_connected():
        print(f"yoda_debug: waiting for a debugger on port {PORT}", file=sys.stderr)
        debugpy.wait_for_client()
    debugpy.breakpoint()
