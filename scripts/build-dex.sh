#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-MITNC-1.1
# Rights-Reserved: TDM reserved under EU 2019/790 Art. 4(3), subject to LICENSE
# Convenience wrapper for Linux/macOS. Cross-platform version: scripts/build_dex.py
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/build_dex.py" "$@"
