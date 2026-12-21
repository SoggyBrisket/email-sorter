#!/bin/bash
cd "$(dirname "$0")/app"
if ! python3 start.py; then
  echo
  echo "Could not start. Install Python 3.9 or newer from python.org and try again."
  read -n 1 -s -r -p "Press any key to close"
fi
