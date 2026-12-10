#!/bin/zsh
set -eu
cd -- "${0:A:h}"
python_bin=$(command -v python3)
if [[ -x /opt/homebrew/bin/python3 ]]; then python_bin=/opt/homebrew/bin/python3; fi
"$python_bin" -X utf8 install.py creative
