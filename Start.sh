#!/bin/bash
cd "$(dirname "$0")/app" || exit 1
python3 start.py || { echo; echo "Could not start. Install Python 3.9+ (and python3-venv) and try again."; }
