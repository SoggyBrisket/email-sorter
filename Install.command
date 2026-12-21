#!/bin/bash
# macOS: double-click this file (first time: right-click > Open). Same as running ./install.sh
cd "$(dirname "$0")" || exit 1
./install.sh
echo
read -n 1 -s -r -p "Press any key to close"
