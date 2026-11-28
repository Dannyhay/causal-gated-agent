#!/bin/zsh
set -eu
cd "${0:A:h}"
py="${MAJADAS_PYTHON:-$HOME/miniconda3/bin/python}"
pkg="${MAJADAS_CLASS:-$HOME/Documents/Work_Station/CLASS4GL/CLASS_Local_Package}"
archive="${MAJADAS_ARCHIVE:-$HOME/Documents/Codex/2026-08-29/do/outputs/fluxnet-2025/archives/EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip}"
# ERA5 from the public ARCO-ERA5 store (no CDS queue). Skips download if the validated pilot files are present.
# CDS fallback: "$py" fetch_profiles.py profiles --pilot-only
"$py" fetch_profiles_arco.py profiles --pilot-only
"$py" pilot_pair.py "$pkg" "$archive" profiles runs/ES-LM2_20220713
"$py" score_gates.py runs/ES-LM2_20220713 "$archive"
