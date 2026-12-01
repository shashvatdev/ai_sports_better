#!/bin/bash
# Double-click to open the dashboard locally (serves the docs/ folder).
cd "$(dirname "$0")"
(sleep 1; open "http://127.0.0.1:8765") &
python3 -m http.server 8765 --bind 127.0.0.1 --directory docs
