#!/bin/bash
set -e
cd "$(dirname "$0")"

# 1) create venv if not exists
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

# 2) activate
source .venv/bin/activate

# 3) install deps
pip install -r requirements.txt

# 4) run local test on ./eml_samples (first 20)
python3 run_local_test.py --input ./eml_samples --limit 20
