
"""Runs the agent graph and turns its plan into validated, editable data."""

import json
import math
import re
import uuid

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, ValidationError
from langchain_core.messages import HumanMessage
from langgraph.types import Command

import agents
import graph


CATEGORIES = [
    "transport",
    "accommodation",
    "food",
    "activities",
    "local_transport",
    "misc",
]

MAX_DAILY_ACTIVITY_HOURS = 12
MAX_DISTANCE_KM = 100
BUDGET_TOLERANCE = 0.10

FLIGHT_CONNECTION_BUFFERS = {
    ("domestic", "domestic"): 90,
    ("domestic", "international"): 180,
    ("international", "domestic"): 180,
    ("international", "international"): 180,
}


# ============================================================
# DATA MODELS
# ============================================================

class Activity(BaseModel):
    time: str = ""
    name: str
    hours: float = Field(default=1, ge=0, le=24)
    notes: str = ""

    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)

    activity_type: str = ""
    origin_airport: str = ""
    destination_airport: str = ""
    flight_scope: str = ""

    departure_timezone: str = ""
    arrival_timezone: str = ""


class Day(BaseModel):
    date: str
    destination: str
    activities: list[Activity]
    transport: str = ""
    food: str = ""
    stay: str = ""
    notes: str = ""
    cost: float = Field(default=0, ge=0)


class Plan(BaseModel):
    currency: str
    days: list[Day] = Field(min_length=1)
    budget: dict[str, float]


# ============================================================
# COMMON VALIDATION HELPERS
# ============================================================

def _valid_number(value):
    """Return True for finite numeric values, excluding booleans."""

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _valid_travelers(value):
    """Validate the number of travellers."""

    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= 1
    )


def _valid_limit(value):
    """Validate a non-negative numeric budget limit."""

    return _valid_number(value) and value >= 0


def _get_days(plan):
    """Return the itinerary days after basic validation."""

    if not isinstance(plan, dict):
        raise ValueError("The plan must be an object.")

    days = plan.get("days")

    if not isinstance(days, list) or not days:
        raise ValueError("The plan must contain at least one day.")

    for number, day in enumerate(days, start=1):
        if not isinstance(day, dict):
            raise ValueError(f"Day {number} must be an object.")

        activities = day.get("activities")

        if not isinstance(activities, list):
            raise ValueError(
                f"Day {number} must contain an activities list."
            )

        for activity in activities:
            if not isinstance(activity, dict):
                raise ValueError(
                    f"Day {number} contains an invalid activity."
                )

    return days


def _activity_name(activity):
    return str(activity.get("name") or "Unnamed activity")


# ============================================================
# STRUCTURED AI RESPONSE
# ============================================================

def ask(prompt, model, check=None):
    """Call the LLM and validate its structured response.

    One corrective retry is allowed if the first response is invalid.
    """

    system = (
        "You are a structured JSON generation assistant. "
        "Return exactly ONE complete JSON object matching the supplied schema. "
        "Never return only a nested object, a budget object, or a partial result. "
        "Do not omit required fields. "
        "Do not include Markdown fences or explanatory text. "
        "The top-level object must contain every required field.\n\n"
        "JSON SCHEMA:\n"
        + json.dumps(model.model_json_schema())
    )

    error = ""
    last_error = None

    for attempt in range(2):
        response_text = agents._llm_text(
            system,
            prompt + error,
        )

        try:
            parsed = agents._json_from_llm(response_text)
            result = model.model_validate(parsed)
            if check:
                check(result)
            return result

        except (ValueError, ValidationError) as exc:
            last_error = exc

            print(
                f"\n[PLAN VALIDATION ERROR - Attempt {attempt + 1}/2]"
            )
            print(str(exc))
            print("\n[AI RESPONSE PREVIEW]")
            print(response_text[:1500])

            error = (
                "\nYour previous answer was invalid. "
                "Correct these errors and return only valid JSON: "
                + str(exc)[:1000]
            )

    raise ValueError(
        "The AI returned an unreadable plan after 2 attempts. "
        f"Last error: {last_error}"
    )


# ============================================================
# GRAPH EXECUTION
# ============================================================

def start(query):
    """Start a new travel-planning graph execution."""

    if not isinstance(query, str) or not query.strip():
        raise ValueError("A travel request is required.")

    cfg = {
        "configurable": {
            "thread_id": uuid.uuid4().hex
        }
    }

    out = graph.app.invoke(
        {
            "user_query": query,
            "messages": [HumanMessage(content=query)],
        },
        cfg,
    )

    return out, cfg


def revise(cfg, feedback):
    """Send the human's feedback to the graph and return the new draft.

    The graph pauses again for approval afterwards.
    """

    if not isinstance(feedback, str) or not feedback.strip():
        raise ValueError("Describe the changes you want.")

    if not graph.app.get_state(cfg).next:
        raise ValueError("This draft is no longer awaiting review.")

    out = graph.app.invoke(
        Command(resume={"approved": False, "feedback": feedback.strip()}),
        cfg,
    )

    if out.get("revision_error"):
        raise ValueError(out["revision_error"])

    return out["itinerary"]


def finish(cfg, trip):
    """Record the human's approval and convert the approved draft to a Plan.

    Safe to call again after a failure: the checkpoint is only deleted
    once the conversion has succeeded.
    """

    if not isinstance(trip, dict):
        raise ValueError("Trip details must be an object.")

    if any(not trip.get(field) for field in ("start", "end", "currency")):
        raise ValueError(
            "Trip details are incomplete. Start date, end date "
            "and currency are required."
        )

    state = graph.app.get_state(cfg)

    if state.next:
        out = graph.app.invoke(
            Command(resume={"approved": True, "feedback": ""}),
            cfg,
        )
    else:
        out = state.values

    final_response = out.get("final_response")

    if not final_response:
        raise ValueError(
            "This draft has expired. Please generate the plan again."
        )

    prompt = f"""
Convert this complete travel itinerary into the following structure:

{{
  "currency": "INR",
  "days": [
    {{
      "date": "YYYY-MM-DD",
      "destination": "City name",
      "activities": [
        {{
          "time": "09:00",
          "name": "Activity name",
          "hours": 2,
          "notes": "Details",
          "lat": null,
          "lon": null,
          "activity_type": "",
          "origin_airport": "",
          "destination_airport": "",
          "flight_scope": "",
          "departure_timezone": "",
          "arrival_timezone": ""
        }}
      ],
      "transport": "Transport details",
      "food": "Food details",
      "stay": "Hotel details",
      "notes": "Additional details",
      "cost": 1000
    }}
  ],
  "budget": {{
    "transport": 0,
    "accommodation": 0,
    "food": 0,
    "activities": 0,
    "local_transport": 0,
    "misc": 0
  }}
}}

IMPORTANT:
- Return the complete object, not just the budget.
- Include every date from the trip start to the trip end.
- Include all six budget categories.
- All monetary amounts must be numeric.
- Use the requested currency.
- Do not invent bookings.
- Keep each day geographically compact.
- Do not schedule overlapping activities.
- Keep daily activity hours realistic.
- Use null for coordinates when unsure.
- Day costs represent the total for all travellers that day.
- Budget category amounts represent the total for the entire trip.
- Never claim anything is booked.

FLIGHT METADATA:
- Set activity_type to "flight" for flight activities.
- Provide origin_airport and destination_airport using IATA airport codes when known.
- Set flight_scope to "domestic" or "international" when known.
- Use IANA time-zone identifiers for departure_timezone and arrival_timezone when known.
- Do not invent airport codes or time zones. Use empty strings when uncertain.
- For non-flight activities, activity_type can remain empty.

Trip request: {json.dumps(trip)}

One entry per date from start to end.
All amounts are estimates in {trip['currency']}.
Budget keys: {CATEGORIES}.

PLAN:
{final_response}
"""

    plan = ask(
        prompt,
        Plan,
        # A wrong number of days gets a corrective retry too.
        check=lambda p: fix_dates(p.model_dump(), trip),
    ).model_dump()

    plan = fix_dates(plan, trip)
    validate_plan_structure(plan)

    try:
        graph.app.checkpointer.delete_thread(cfg["configurable"]["thread_id"])
    except Exception as exc:
        print(f"[CHECKPOINTER CLEANUP WARNING] {exc}")

    return plan


# ============================================================
# DATE VALIDATION
# ============================================================

def fix_dates(plan, trip):
    """Normalize itinerary dates to the requested trip dates."""

    if not isinstance(plan, dict):
        raise ValueError("The generated plan must be an object.")

    if not isinstance(trip, dict):
        raise ValueError("Trip details must be an object.")

    try:
        first = date.fromisoformat(trip["start"])
        last = date.fromisoformat(trip["end"])

    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "The trip must contain valid ISO start and end dates."
        ) from exc

    if last < first:
        raise ValueError(
            "Trip end date cannot be before start date."
        )

    days = plan.get("days")

    if not isinstance(days, list):
        raise ValueError("The generated plan has an invalid days list.")

    count = (last - first).days + 1

    if len(days) != count:
        raise ValueError(
            f"Plan has {len(days)} days, expected {count}."
        )

    for index, day in enumerate(days):
        if not isinstance(day, dict):
            raise ValueError(
                f"Day {index + 1} must be an object."
            )

        day["date"] = str(
            first + timedelta(days=index)
        )

    return plan


def clean_activities(rows):
    """Tidy rows from the table editor (new rows contain empty cells)."""

    cleaned = []

    for row in rows:
        row = {
            key: value
            for key, value in row.items()
            if value is not None
            and not (isinstance(value, float) and math.isnan(value))
        }

        if str(row.get("name", "")).strip():
            cleaned.append(row)

    return cleaned


def validate_plan_structure(plan):
    """Check basic structural and numeric consistency."""

    if not isinstance(plan, dict):
        raise ValueError(
            "The generated plan must be an object."
        )

    days = _get_days(plan)

    if not isinstance(plan.get("currency"), str) or not plan["currency"].strip():
        raise ValueError(
            "The generated plan has no valid currency."
        )

    for index, day in enumerate(days, start=1):

        try:
            date.fromisoformat(day["date"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"Day {index} has an invalid date."
            ) from exc

        if (
            not isinstance(day.get("destination"), str)
            or not day["destination"].strip()
        ):
            raise ValueError(
                f"Day {index} has no valid destination."
            )

        cost = day.get("cost", 0)

        if not _valid_number(cost) or cost < 0:
            raise ValueError(
                f"Day {index} has an invalid cost."
            )

        for activity in day["activities"]:

            if (
                not isinstance(activity.get("name"), str)
                or not activity["name"].strip()
            ):
                raise ValueError(
                    f"Day {index} contains an activity without a name."
                )

            hours = activity.get("hours", 1)

            if (
                not _valid_number(hours)
                or hours < 0
                or hours > 24
            ):
                raise ValueError(
                    f"Day {index} contains an invalid activity duration."
                )

            for field, minimum, maximum in (
                ("lat", -90, 90),
                ("lon", -180, 180),
            ):
                value = activity.get(field)

                if value is not None and (
                    not _valid_number(value)
                    or not minimum <= value <= maximum
                ):
                    raise ValueError(
                        f"Day {index} contains invalid {field} coordinates."
                    )

    budget = plan.get("budget", {})

    if not isinstance(budget, dict):
        raise ValueError(
            "The plan budget must be an object."
        )

    for category, amount in budget.items():

        if not isinstance(category, str) or not category.strip():
            raise ValueError(
                "The plan contains an invalid budget category."
            )

        if not _valid_number(amount) or amount < 0:
            raise ValueError(
                f"Invalid budget amount for category: {category}."
            )

    return True


# ============================================================
# GEOGRAPHIC DISTANCE
# ============================================================

def km(a, b):
    """Calculate approximate straight-line distance between coordinates."""

    for point in (a, b):
        if not isinstance(point, dict):
            raise ValueError("Coordinates must be dictionaries.")

        lat = point.get("lat")
        lon = point.get("lon")

        if (
            not _valid_number(lat)
            or not _valid_number(lon)
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
        ):
            raise ValueError("Invalid geographic coordinates.")

    la1, lo1, la2, lo2 = map(
        math.radians,
        (
            a["lat"],
            a["lon"],
            b["lat"],
            b["lon"],
        ),
    )

    h = (
        math.sin((la2 - la1) / 2) ** 2
        + math.cos(la1)
        * math.cos(la2)
        * math.sin((lo2 - lo1) / 2) ** 2
    )

    h = min(1.0, max(0.0, h))

    return 12742 * math.asin(math.sqrt(h))


# ============================================================
# SCHEDULE VALIDATION
# ============================================================

def parse_time(value):
    """Parse an activity start time in HH:MM or H:MM format."""

    if not value or not isinstance(value, str):
        return None

    value = value.strip()

    if not re.fullmatch(r"\d{1,2}:\d{2}", value):
        return None

    try:
        return datetime.strptime(
            value,
            "%H:%M",
        )
    except ValueError:
        return None


def check_schedule(day, day_number):
    """Return schedule warnings for one day."""

    if not isinstance(day, dict):
        return [
            f"Day {day_number}: invalid day data."
        ]

    activities = day.get("activities", [])

    if not isinstance(activities, list):
        return [
            f"Day {day_number}: invalid activities list."
        ]

    warnings = []
    total_hours = 0.0

    for activity in activities:

        if not isinstance(activity, dict):
            warnings.append(
                f"Day {day_number}: an activity has invalid data."
            )
            continue

        duration = activity.get("hours", 0) or 0

        if not _valid_number(duration) or duration < 0:
            warnings.append(
                f"Day {day_number}: activity "
                f"'{_activity_name(activity)}' has an invalid duration."
            )
            continue

        total_hours += duration

    if total_hours > MAX_DAILY_ACTIVITY_HOURS:
        warnings.append(
            f"Day {day_number}: more than "
            f"{MAX_DAILY_ACTIVITY_HOURS} hours of activities."
        )

    scheduled = []

    for activity in activities:

        if not isinstance(activity, dict):
            continue

        if activity.get("activity_type") == "flight":
            continue

        time_value = activity.get("time", "")
        start = parse_time(time_value)

        if start is None:
            if time_value:
                warnings.append(
                    f"Day {day_number}: activity "
                    f"'{_activity_name(activity)}' "
                    f"has an invalid time: '{time_value}'."
                )
            continue

        duration = activity.get("hours", 0) or 0

        if not _valid_number(duration) or duration <= 0:
            continue

        start_minutes = start.hour * 60 + start.minute
        end_minutes = start_minutes + duration * 60

        if end_minutes > 24 * 60:
            warnings.append(
                f"Day {day_number}: activity "
                f"'{_activity_name(activity)}' "
                "extends beyond midnight."
            )
            continue

        scheduled.append((
            start_minutes,
            end_minutes,
            _activity_name(activity),
        ))

    scheduled.sort(key=lambda item: item[0])

    for previous, current in zip(
        scheduled,
        scheduled[1:],
    ):
        if current[0] < previous[1]:
            warnings.append(
                f"Day {day_number}: possible schedule overlap "
                f"between '{previous[2]}' and '{current[2]}'."
            )

    return warnings


# ============================================================
# FLIGHT TIME-ZONE HELPERS
# ============================================================

def _flight_datetime(day_date, time_value, timezone_name):
    """Convert a local flight departure time into UTC."""

    parsed = parse_time(time_value)

    if parsed is None:
        raise ValueError("Invalid departure time.")

    try:
        local_timezone = ZoneInfo(timezone_name)

    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid time zone: {timezone_name}"
        ) from exc

    local_datetime = datetime.combine(
        day_date,
        parsed.time(),
    ).replace(tzinfo=local_timezone)

    return local_datetime.astimezone(timezone.utc)


# ============================================================
# GLOBAL FLIGHT CONNECTION VALIDATION
# ============================================================

def _collect_flights(plan):
    """Collect and validate flight records across itinerary days."""

    flights = []
    warnings = []

    try:
        days = _get_days(plan)
    except ValueError as exc:
        return [], [str(exc)]

    for day_number, day in enumerate(days, start=1):

        day_flights = [
            activity
            for activity in day["activities"]
            if isinstance(activity, dict)
            and activity.get("activity_type") == "flight"
        ]

        if not day_flights:
            continue

        try:
            day_date = date.fromisoformat(day["date"])

        except (KeyError, TypeError, ValueError):
            warnings.append(
                f"Day {day_number}: cannot validate flight dates "
                "because the day date is invalid."
            )
            continue

        for activity in day_flights:

            name = _activity_name(activity)

            origin = str(
                activity.get("origin_airport") or ""
            ).strip().upper()

            destination = str(
                activity.get("destination_airport") or ""
            ).strip().upper()

            scope = str(
                activity.get("flight_scope") or ""
            ).strip().lower()

            departure_timezone = str(
                activity.get("departure_timezone") or ""
            ).strip()

            arrival_timezone = str(
                activity.get("arrival_timezone") or ""
            ).strip()

            if not origin or not destination:
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    "is missing its origin or destination airport code."
                )
                continue

            if not re.fullmatch(r"[A-Z]{3}", origin):
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    f"has an invalid origin airport code: {origin}."
                )
                continue

            if not re.fullmatch(r"[A-Z]{3}", destination):
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    f"has an invalid destination airport code: "
                    f"{destination}."
                )
                continue

            if scope not in ("domestic", "international"):
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    "has missing or invalid flight scope."
                )
                continue

            parsed_time = parse_time(
                activity.get("time", "")
            )

            if parsed_time is None:
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    "has an invalid departure time."
                )
                continue

            duration = activity.get("hours", 0)

            if (
                not _valid_number(duration)
                or duration <= 0
                or duration > 24
            ):
                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    "has an invalid flight duration."
                )
                continue

            if not departure_timezone and not arrival_timezone:

                departure = datetime.combine(
                    day_date,
                    parsed_time.time(),
                ).replace(tzinfo=timezone.utc)

                time_zone_verified = False

            elif not departure_timezone or not arrival_timezone:

                warnings.append(
                    f"Day {day_number}: flight '{name}' "
                    "has incomplete time-zone information."
                )
                continue

            else:
                try:
                    departure = _flight_datetime(
                        day_date,
                        activity.get("time", ""),
                        departure_timezone,
                    )

                    ZoneInfo(arrival_timezone)

                    time_zone_verified = True

                except (
                    ValueError,
                    ZoneInfoNotFoundError,
                    TypeError,
                ) as exc:
                    warnings.append(
                        f"Day {day_number}: flight '{name}' "
                        f"has invalid time-zone information: {exc}"
                    )
                    continue

            arrival = departure + timedelta(
                hours=duration
            )

            flights.append({
                "departure": departure,
                "arrival": arrival,
                "origin": origin,
                "destination": destination,
                "scope": scope,
                "name": name,
                "day_number": day_number,
                "time_zone_verified": time_zone_verified,
            })

    flights.sort(
        key=lambda item: item["departure"]
    )

    return flights, warnings


def check_all_flight_connections(plan):
    """Validate flight connections across the complete itinerary."""

    flights, warnings = _collect_flights(plan)

    for previous, following in zip(
        flights,
        flights[1:],
    ):

        if previous["destination"] != following["origin"]:
            continue

        key = (
            previous["scope"],
            following["scope"],
        )

        required_buffer = FLIGHT_CONNECTION_BUFFERS.get(key)

        if required_buffer is None:
            continue

        available_buffer = (
            following["departure"] - previous["arrival"]
        ).total_seconds() / 60

        previous_day = previous["day_number"]
        following_day = following["day_number"]

        if available_buffer < 0:
            warnings.append(
                f"Flight connection between "
                f"'{previous['name']}' and "
                f"'{following['name']}' is impossible: "
                "the next flight departs before the previous "
                "flight arrives."
            )
            continue

        if available_buffer < required_buffer:
            warnings.append(
                f"Insufficient flight connection buffer between "
                f"'{previous['name']}' and "
                f"'{following['name']}'. "
                f"Available: {available_buffer:.0f} minutes; "
                f"recommended minimum: {required_buffer} minutes."
                f" (Itinerary days {previous_day} to {following_day})."
            )

        if (
            not previous["time_zone_verified"]
            or not following["time_zone_verified"]
        ):
            warnings.append(
                f"Connection between '{previous['name']}' and "
                f"'{following['name']}' could not be fully "
                "verified because time-zone information is missing."
            )

    return warnings


def check_flight_connections(day, day_number):
    """Backward-compatible single-day flight validation."""

    if not isinstance(day, dict):
        return [
            f"Day {day_number}: invalid day data."
        ]

    temporary_day = dict(day)

    temporary_day.setdefault(
        "date",
        date.today().isoformat(),
    )

    temporary_plan = {
        "days": [temporary_day]
    }

    return check_all_flight_connections(
        temporary_plan
    )


# ============================================================
# PLAN VALIDATION
# ============================================================

def checks(plan, travelers, limit):
    """Run deterministic itinerary sanity checks."""

    if not _valid_travelers(travelers):
        raise ValueError(
            "Travellers must be a positive whole number."
        )

    if not _valid_limit(limit):
        raise ValueError(
            "Budget limit must be a non-negative number."
        )

    days = _get_days(plan)

    found = []

    for number, day in enumerate(days, start=1):

        found.extend(
            check_schedule(day, number)
        )

        points = []

        for activity in day["activities"]:

            lat = activity.get("lat")
            lon = activity.get("lon")

            if (lat is None) != (lon is None):
                found.append(
                    f"Day {number}: activity "
                    f"'{_activity_name(activity)}' "
                    "has incomplete coordinates."
                )
                continue

            if lat is None:
                continue

            if (
                not _valid_number(lat)
                or not _valid_number(lon)
                or not -90 <= lat <= 90
                or not -180 <= lon <= 180
            ):
                found.append(
                    f"Day {number}: activity "
                    f"'{_activity_name(activity)}' "
                    "has invalid coordinates."
                )
                continue

            points.append(activity)

        for first, second in zip(
            points,
            points[1:],
        ):

            distance = km(first, second)

            if distance > MAX_DISTANCE_KM:
                found.append(
                    f"Day {number}: stops are approximately "
                    f"{distance:.1f} km apart. Check travel time."
                )

    found.extend(
        check_all_flight_connections(plan)
    )

    summary = totals(
        plan,
        travelers,
        limit,
    )

    if summary["remaining"] < 0:
        found.append(
            "The estimated category budget is over your budget."
        )

    daily_total = sum(
        float(day.get("cost", 0) or 0)
        for day in days
    )

    category_total = summary["total"]
    difference = abs(
        daily_total - category_total
    )

    if difference > max(category_total, 1) * BUDGET_TOLERANCE:
        found.append(
            "Daily costs and category budget totals differ "
            f"significantly (daily: {daily_total:.2f}, "
            f"categories: {category_total:.2f}). "
            "Review the estimates."
        )

    return found


# ============================================================
# DAILY ITINERARY REGENERATION
# ============================================================

def regenerate_day(plan, index, wish, trip):
    """Regenerate one day while preserving the original date."""

    days = _get_days(plan)

    if (
        not isinstance(index, int)
        or isinstance(index, bool)
        or not 0 <= index < len(days)
    ):
        raise IndexError(
            "Invalid day selected for regeneration."
        )

    if not isinstance(trip, dict):
        raise ValueError(
            "Trip details must be an object."
        )

    others = [
        activity["name"]
        for i, day in enumerate(days)
        if i != index
        for activity in day["activities"]
        if isinstance(activity, dict)
        and activity.get("name")
    ]

    old = days[index]

    new = ask(
        f"""
Rewrite one day of a trip.

Trip:
{json.dumps(trip)}

Current day:
{json.dumps(old)}

Traveller wish:
{wish or 'something different'}

Do not repeat these activities:
{json.dumps(others)}

Costs are estimates in {plan.get('currency', 'the requested currency')}.

Keep the same date and destination unless the traveller explicitly
requests a destination change. Keep the schedule realistic.
Return only the required JSON object.
""",
        Day,
    ).model_dump()

    # Preserve the existing date.
    new["date"] = old["date"]

    # Validate the newly generated day before returning it.
    validate_plan_structure({
        "currency": plan.get("currency", "INR"),
        "days": [new],
        "budget": plan.get("budget", {}),
    })

    return new


# ============================================================
# BUDGET TOTALS
# ============================================================


def totals(plan, travelers, limit):
    """Calculate budget totals and per-person/per-day estimates."""

    if not _valid_travelers(travelers):
        raise ValueError(
            "Travellers must be a positive whole number."
        )

    if not _valid_limit(limit):
        raise ValueError(
            "Budget limit must be a non-negative number."
        )

    if not isinstance(plan, dict):
        raise ValueError("The plan must be an object.")

    days = plan.get("days")

    if not isinstance(days, list) or not days:
        raise ValueError(
            "Cannot calculate a budget for an empty plan."
        )

    budget = plan.get("budget", {})

    if not isinstance(budget, dict):
        raise ValueError(
            "The plan budget must be an object."
        )

    by_cat = {}

    for category in CATEGORIES:

        amount = budget.get(category, 0)

        if not _valid_number(amount):
            raise ValueError(
                f"Invalid budget amount for {category}."
            )

        if amount < 0:
            raise ValueError(
                f"Budget amount for {category} cannot be negative."
            )

        by_cat[category] = float(amount)

    total_amount = sum(by_cat.values())

    return {
        "by_category": by_cat,
        "total": total_amount,
        "per_person": total_amount / travelers,
        "per_day": total_amount / len(days),
        "remaining": float(limit) - total_amount,
    }



# ============================================================
# BUDGET INSIGHTS
# ============================================================

def budget_insights(plan, travelers, limit):
    """Produce structured budget insights for the entire trip."""

    summary = totals(
        plan,
        travelers,
        limit,
    )

    days = _get_days(plan)

    category_totals = summary["by_category"]
    category_total = summary["total"]
    budget_limit = float(limit)

    # Category distribution
    category_shares = {}

    for category, amount in category_totals.items():
        category_shares[category] = (
            round(
                (amount / category_total) * 100,
                1,
            )
            if category_total > 0
            else 0.0
        )

    # Daily costs represent all travellers together.
    daily_breakdown = []
    daily_cost_total = 0.0

    for index, day in enumerate(days, start=1):

        amount = day.get("cost", 0) or 0

        if not _valid_number(amount) or amount < 0:
            raise ValueError(
                f"Day {index} has an invalid cost."
            )

        amount = float(amount)
        daily_cost_total += amount

        daily_breakdown.append({
            "day": index,
            "date": day.get("date", ""),
            "destination": day.get(
                "destination",
                "Unknown",
            ),
            "cost": round(amount, 2),
        })

    average_daily_cost = (
        daily_cost_total / len(days)
        if days
        else 0.0
    )

    # Flag days substantially more expensive than average.
    expensive_days = []
    threshold = average_daily_cost * 1.5

    if average_daily_cost > 0:

        for day in daily_breakdown:

            if day["cost"] > threshold:
                expensive_days.append({
                    **day,
                    "average_daily_cost": round(
                        average_daily_cost,
                        2,
                    ),
                    "above_average_by": round(
                        day["cost"] - average_daily_cost,
                        2,
                    ),
                })

    # Overall budget status
    utilization = (
        (category_total / budget_limit) * 100
        if budget_limit > 0
        else None
    )

    if budget_limit <= 0:
        budget_status = "no_budget"

    elif category_total > budget_limit:
        budget_status = "over_budget"

    elif category_total >= budget_limit * 0.9:
        budget_status = "near_limit"

    else:
        budget_status = "within_budget"

    # Missing category estimates
    original_budget = plan.get("budget", {})

    missing_categories = [
        category
        for category in CATEGORIES
        if category not in original_budget
    ]

    data_warnings = []

    if category_total == 0:
        data_warnings.append(
            "No category budget estimates are available yet."
        )

    if missing_categories:
        data_warnings.append(
            "Some budget categories have no explicit estimate: "
            + ", ".join(missing_categories)
            + "."
        )

    if daily_cost_total == 0:
        data_warnings.append(
            "No daily cost estimates are available yet."
        )

    # Compare independent estimates.
    difference = abs(
        daily_cost_total - category_total
    )

    comparison_base = max(
        daily_cost_total,
        category_total,
    )

    estimates_match = (
        comparison_base == 0
        or difference / comparison_base <= BUDGET_TOLERANCE
    )

    if not estimates_match:
        data_warnings.append(
            "Daily cost estimates and category budget estimates differ "
            "by more than the allowed tolerance. Review them for "
            "possible missing costs or double counting."
        )

    # Practical suggestions
    suggestions = []

    if budget_status == "over_budget":
        suggestions.append(
            "The category estimates exceed the trip budget. "
            "Review the largest spending categories and consider "
            "lower-cost alternatives."
        )

    elif budget_status == "near_limit":
        suggestions.append(
            "The estimates are close to the budget limit. "
            "Keep a reserve for unexpected expenses."
        )

    elif budget_status == "within_budget" and category_total > 0:
        suggestions.append(
            "The current category estimates are within budget. "
            "Keep some of the remaining amount available for "
            "unexpected expenses."
        )

    largest_categories = sorted(
        category_totals.items(),
        key=lambda item: item[1],
        reverse=True,
    )

    if category_total > 0 and largest_categories:

        largest_name, largest_amount = largest_categories[0]

        if largest_amount > 0:
            suggestions.append(
                f"{largest_name.replace('_', ' ').title()} is your "
                f"largest estimated spending category "
                f"({category_shares[largest_name]}% of the estimate). "
                "Review this category first when looking for savings."
            )

    if expensive_days:
        suggestions.append(
            "Some days have substantially higher estimated costs "
            "than the trip average. Review those days for opportunities "
            "to reduce transport, accommodation, or activity expenses."
        )

    return {
        "totals": summary,
        "category_shares": category_shares,
        "daily_breakdown": daily_breakdown,
        "daily_cost_total": round(
            daily_cost_total,
            2,
        ),
        "average_daily_cost": round(
            average_daily_cost,
            2,
        ),
        "expensive_days": expensive_days,
        "expensive_day_threshold": round(
            threshold,
            2,
        ),
        "budget_utilization_percent": (
            round(utilization, 1)
            if utilization is not None
            else None
        ),
        "budget_status": budget_status,
        "missing_categories": missing_categories,
        "data_warnings": data_warnings,
        "estimates_match": estimates_match,
        "suggestions": suggestions,
    }
