
"""PDF and calendar downloads for VOYAGE AI.

Supports Windows, Linux and macOS.
For Unicode PDF output, a TrueType Unicode font is required.

Optional environment variables:
    VOYAGE_PDF_FONT_REGULAR
    VOYAGE_PDF_FONT_BOLD
"""

import hashlib
import os
import uuid

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fpdf import FPDF


# ============================================================
# FONT CONFIGURATION
# ============================================================

def _font_paths():
    """Return platform-specific regular and bold font candidates."""

    custom_regular = os.getenv("VOYAGE_PDF_FONT_REGULAR")
    custom_bold = os.getenv("VOYAGE_PDF_FONT_BOLD")

    regular_candidates = []
    bold_candidates = []

    if custom_regular:
        regular_candidates.append(Path(custom_regular))

    if custom_bold:
        bold_candidates.append(Path(custom_bold))

    # Windows
    regular_candidates.extend([
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\calibri.ttf"),
    ])

    bold_candidates.extend([
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\calibrib.ttf"),
    ])

    # Linux
    regular_candidates.extend([
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ])

    bold_candidates.extend([
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ])

    # macOS
    regular_candidates.extend([
        Path("/Library/Fonts/Arial.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ])

    bold_candidates.extend([
        Path("/Library/Fonts/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ])

    return regular_candidates, bold_candidates


def _find_font(candidates, description):
    """Find the first available font file."""

    for path in candidates:
        if path.is_file():
            return path

    raise FileNotFoundError(
        f"Could not find a Unicode-compatible {description} font. "
        "Install DejaVu Sans or Arial, or configure "
        "VOYAGE_PDF_FONT_REGULAR / VOYAGE_PDF_FONT_BOLD."
    )


# ============================================================
# PDF EXPORT
# ============================================================

def pdf(text: str) -> bytes:
    """Generate a Unicode-compatible PDF itinerary."""

    if not isinstance(text, str):
        raise TypeError("PDF content must be a string.")

    regular_candidates, bold_candidates = _font_paths()

    try:
        regular_font = _find_font(regular_candidates, "regular")
        bold_font = _find_font(bold_candidates, "bold")
        family = "VoyageUnicode"
    except FileNotFoundError as exc:
        # Still produce a PDF; unsupported characters become "?".
        print(f"PDF font fallback: {exc}")
        family = "Helvetica"
        text = text.encode("latin-1", "replace").decode("latin-1")

    doc = FPDF()

    # Page configuration
    doc.set_auto_page_break(auto=True, margin=15)
    doc.set_margins(
        left=15,
        top=15,
        right=15,
    )

    # Register Unicode fonts
    if family == "VoyageUnicode":
        doc.add_font(family=family, style="", fname=str(regular_font))
        doc.add_font(family=family, style="B", fname=str(bold_font))

    doc.add_page()
    doc.set_font(
        family,
        size=11,
    )

    # Render each line independently
    for line in text.splitlines():

        line = line.replace("\t", "    ")

        # Main heading
        if line.startswith("# "):
            doc.ln(3)
            doc.set_font(
                family,
                style="B",
                size=16,
            )

            doc.multi_cell(
                w=0,
                h=9,
                text=line[2:],
                new_x="LMARGIN",
                new_y="NEXT",
            )

            doc.set_font(
                family,
                size=11,
            )

        # Secondary heading
        elif line.startswith("## "):
            doc.ln(2)
            doc.set_font(
                family,
                style="B",
                size=13,
            )

            doc.multi_cell(
                w=0,
                h=8,
                text=line[3:],
                new_x="LMARGIN",
                new_y="NEXT",
            )

            doc.set_font(
                family,
                size=11,
            )

        # Tertiary heading
        elif line.startswith("### "):
            doc.ln(2)
            doc.set_font(
                family,
                style="B",
                size=12,
            )

            doc.multi_cell(
                w=0,
                h=7,
                text=line[4:],
                new_x="LMARGIN",
                new_y="NEXT",
            )

            doc.set_font(
                family,
                size=11,
            )

        # Activity bullet points
        elif line.startswith("- "):
            doc.set_x(doc.l_margin)

            doc.multi_cell(
                w=0,
                h=7,
                text="- " + line[2:],
                new_x="LMARGIN",
                new_y="NEXT",
            )

        # Blank lines
        elif not line.strip():
            doc.ln(3)

        # Normal text
        else:
            doc.set_x(doc.l_margin)

            doc.multi_cell(
                w=0,
                h=6,
                text=line,
                new_x="LMARGIN",
                new_y="NEXT",
            )

    return bytes(doc.output())


# ============================================================
# ICALENDAR TEXT ESCAPING
# ============================================================

def _esc(value: str) -> str:
    """Escape special characters for iCalendar text fields."""

    text = str(value)

    # Normalize line endings before escaping.
    text = text.replace("\r\n", "\n")
    text = text.replace("\r", "\n")

    # Escape backslashes before other special characters.
    text = text.replace("\\", "\\\\")
    text = text.replace(";", "\\;")
    text = text.replace(",", "\\,")
    text = text.replace("\n", "\\n")

    return text


# ============================================================
# ICALENDAR LINE FOLDING
# ============================================================

def _fold_ics_line(line: str) -> list[str]:
    """Fold an iCalendar line without breaking UTF-8 characters.

    RFC 5545 limits content lines to 75 octets.
    Continuation lines begin with one space.
    """

    folded = []
    current = ""
    current_bytes = 0

    for character in line:
        char_bytes = len(character.encode("utf-8"))

        if current_bytes + char_bytes > 75:
            folded.append(current)

            # The continuation space counts as one octet.
            current = " " + character
            current_bytes = 1 + char_bytes

        else:
            current += character
            current_bytes += char_bytes

    folded.append(current)

    return folded


# ============================================================
# STABLE EVENT UID
# ============================================================

def _event_uid(row: dict, day_data: dict) -> str:
    """Create a stable event UID for repeated calendar exports."""

    trip_id = row.get("id")

    if trip_id:
        identity = f"{trip_id}:{day_data['date']}"
    else:
        identity = (
            f"{row.get('title', '')}:"
            f"{day_data['date']}:"
            f"{day_data.get('destination', 'Trip')}"
        )

    namespace = uuid.UUID(
        "7f1c8b6a-6d30-4d61-9a55-2b2b50d9c831"
    )

    return f"{uuid.uuid5(namespace, identity)}@voyage-ai"


# ============================================================
# CALENDAR EXPORT
# ============================================================

def ics(row: dict) -> str:
    """Generate an iCalendar file for a saved trip."""

    if not isinstance(row, dict):
        raise TypeError("Trip data must be a dictionary.")

    plan = row.get("plan")

    if not isinstance(plan, dict):
        raise ValueError(
            "The saved trip does not contain a valid plan."
        )

    days = plan.get("days")

    if not isinstance(days, list):
        raise ValueError(
            "The trip plan does not contain a valid days list."
        )

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//VOYAGE AI//Travel Planner//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]

    for day_data in days:

        if not isinstance(day_data, dict):
            raise ValueError(
                "Each itinerary day must be a dictionary."
            )

        raw_date = day_data.get("date")

        if not raw_date:
            raise ValueError(
                "An itinerary day is missing its date."
            )

        try:
            trip_date = date.fromisoformat(raw_date)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid itinerary date: {raw_date!r}"
            ) from exc

        activities = day_data.get("activities", [])

        if not isinstance(activities, list):
            raise ValueError(
                f"Activities for {raw_date} must be a list."
            )

        about = "\n".join(
            f"{activity.get('time', '')} "
            f"{activity.get('name', '')}"
            for activity in activities
            if isinstance(activity, dict)
        )

        destination = day_data.get(
            "destination",
            "Trip",
        )

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{_event_uid(row, day_data)}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{trip_date:%Y%m%d}",
            (
                "DTEND;VALUE=DATE:"
                f"{trip_date + timedelta(days=1):%Y%m%d}"
            ),
            f"SUMMARY:{_esc(destination)}",
            f"DESCRIPTION:{_esc(about)}",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")

    folded_lines = []

    for line in lines:
        folded_lines.extend(
            _fold_ics_line(line)
        )

    return "\r\n".join(folded_lines) + "\r\n"
