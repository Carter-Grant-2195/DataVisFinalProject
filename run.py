"""Sets everything up and launches the web prototype.

How to run (from anywhere):
    python run.py                 # install anything missing, start the app, open it in the browser
    python run.py --port 8000     # use a specific port
    python run.py --no-browser    # don't open a browser tab
    python run.py --no-install    # only report missing packages, don't install them
    python run.py --debug         # Flask debug mode: auto-reload when you edit a file

What it does:
    1. Checks the Python version and, if any package in requirements.txt is missing, runs
       pip install -r requirements.txt with the Python running this file.
    2. Finds a free port (on macOS, 5000 is often taken by AirPlay Receiver), starts the
       Flask app from app.py, and opens it in your browser.

The individual pieces can still be run on their own; see README.md.
"""

import argparse
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import webbrowser

REPO_FOLDER = os.path.dirname(os.path.abspath(__file__))
MIN_PYTHON = (3, 9)

REQUIREMENTS_FILE = os.path.join(REPO_FOLDER, "requirements.txt")


def read_requirements():
    """Returns the package names listed in requirements.txt (also their import names here)."""
    with open(REQUIREMENTS_FILE, encoding="utf-8") as file:
        return [line.split("#")[0].strip() for line in file if line.split("#")[0].strip()]


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
def check_python():
    """Stops with a message if this Python is too old."""
    if sys.version_info < MIN_PYTHON:
        version = ".".join(map(str, MIN_PYTHON))
        sys.exit(f"Python {version}+ is needed, but this is {sys.version.split()[0]} ({sys.executable}).")


def missing_packages():
    """Returns the required packages that can't be imported."""
    return [name for name in read_requirements() if importlib.util.find_spec(name) is None]


def install_packages(install=True):
    """Installs missing packages with pip (or just reports them if install is False)."""
    missing = missing_packages()
    if not missing:
        print("Packages: all installed.")
        return

    command = [sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS_FILE]
    if not install:
        sys.exit(f"Missing packages: {', '.join(missing)}\nInstall them with:\n  {' '.join(command)}")

    print(f"Installing missing packages: {', '.join(missing)}")
    if subprocess.run(command).returncode != 0 or missing_packages():
        sys.exit("Install failed; try running this yourself:\n  " + " ".join(command))


def find_free_port(host, preferred):
    """Returns preferred if nothing is using it, otherwise the next free port after it."""
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if probe.connect_ex((host, port)) != 0:  # nothing answered, so the port is free
                return port
    sys.exit(f"No free port found between {preferred} and {preferred + 49}.")


# ---------------------------------------------------------------------------
# Launch
# ---------------------------------------------------------------------------
def launch_app(host, port, open_browser, debug):
    """Starts the Flask app (blocks until Ctrl+C)."""
    # imported here, after the packages are known to be installed
    os.chdir(REPO_FOLDER)
    sys.path.insert(0, REPO_FOLDER)
    from app import app

    url = f"http://{host}:{port}"
    # in debug mode Flask restarts this file in a child process; only the first one prints/opens
    first_process = os.environ.get("WERKZEUG_RUN_MAIN") != "true"
    if first_process:
        print(f"\nApp running at {url}  (Ctrl+C to stop)\n")
        if open_browser:
            threading.Timer(1.0, webbrowser.open, args=[url]).start()

    app.run(host=host, port=port, debug=debug)


def main():
    parser = argparse.ArgumentParser(description="Set up and launch the pie color web prototype.")
    parser.add_argument("--host", default="127.0.0.1", help="address to serve on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="preferred port (default 5000)")
    parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    parser.add_argument("--no-install", action="store_true", help="don't pip install missing packages")
    parser.add_argument("--debug", action="store_true", help="Flask debug mode (auto-reload on edits)")
    args = parser.parse_args()

    # in debug mode's restarted child process, setup has already been done
    # (the port the parent picked is passed down, since the child gets the original arguments)
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        launch_app(args.host, int(os.environ["RUN_PY_PORT"]), open_browser=False, debug=True)
        return

    check_python()
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    install_packages(install=not args.no_install)
    port = find_free_port(args.host, args.port)
    if port != args.port:
        print(f"Port {args.port} is busy; using {port}.")
    os.environ["RUN_PY_PORT"] = str(port)
    launch_app(args.host, port, open_browser=not args.no_browser, debug=args.debug)


if __name__ == "__main__":
    main()
