# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
from PySide6.QtCore import QCoreApplication


class TimelineValidator:
    def message(self, plants) -> str:
        """Return the timeline problems as one message."""
        return "\n".join(self.validator(plants))

    def validator(self, plants) -> list[str]:
        """Return one message for each invalid plant timeline."""
        found = []
        for name, start_text, end_text in plants:
            try:
                start = int(start_text or 0)
                end = int(end_text or 0)
            except (TypeError, ValueError):
                found.append(
                    QCoreApplication.translate(
                        "TimelineValidator", "%1: Start and end must be whole numbers."
                    ).replace("%1", str(name))
                )
                continue
            if start < 0:
                found.append(
                    QCoreApplication.translate(
                        "TimelineValidator", "%1: The start year is negative."
                    ).replace("%1", str(name))
                )
            if start > end:
                found.append(
                    QCoreApplication.translate(
                        "TimelineValidator", "%1: The start year is later than the end year."
                    ).replace("%1", str(name))
                )
            elif start == end:
                found.append(
                    QCoreApplication.translate(
                        "TimelineValidator", "%1: The end year must be later than the start year."
                    ).replace("%1", str(name))
                )
        return found
