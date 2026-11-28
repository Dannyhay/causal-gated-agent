#!/bin/zsh
# Runs and scores the 2022 heatwave afternoons at ES-LM2 (13-17 July).
# 15 July is skipped: three afternoon shortwave half-hours are gap-filled and the pilot requires measured radiation.
set -eu
cd "${0:A:h}"
py="${MAJADAS_PYTHON:-$HOME/miniconda3/bin/python}"
pkg="${MAJADAS_CLASS:-$HOME/Documents/Work_Station/CLASS4GL/CLASS_Local_Package}"
archive="${MAJADAS_ARCHIVE:-$HOME/Documents/Codex/2026-08-29/do/outputs/fluxnet-2025/archives/EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip}"
dirs=()
for day in 2022-07-13 2022-07-14 2022-07-16 2022-07-17; do
  out="runs/ES-LM2_${day//-/}"
  [[ -d "$out" ]] || "$py" pilot_pair.py "$pkg" "$archive" profiles "$out" --day "$day"
  dirs+=("$out")
done
"$py" score_g6.py "$archive" runs/g6.json
"$py" score_gates.py "${dirs[@]}" --archive "$archive" --g6 runs/g6.json \
  --exclude "2022-07-15=three of its afternoon shortwave half-hours (14:00-15:00 UTC) are gap-filled, and the pilot requires measured radiation" \
  --out runs/event_2022-07
