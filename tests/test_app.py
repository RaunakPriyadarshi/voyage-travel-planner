
import json
import sys
import asyncio
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
config.DATABASE_URL = None

import agents
import graph
import mcp_client

from langgraph.types import Command


class LLM:
    allowed, dest = True, "Goa"

    def invoke(self, msgs):
        t = msgs[-1].content

        out = (
            json.dumps({
                "allowed": self.allowed,
                "reason": "no",
                "selected_agents": list(graph.AGENT_ORDER),
                "trip_constraints": {"destination": self.dest},
            })
            if "You supervise" in t
            else (
                "REVISED"
                if "did not approve" in t
                else "DRAFT"
            )
        )

        return type("R", (), {"content": out})()


async def boom(*a, **k):
    raise TimeoutError


def run(thread, llm=None):
    agents.llm = llm or LLM()

    for n in (
        "list_airports",
        "list_airlines",
        "current_weather",
        "forecast",
        "tavily_search",
    ):
        setattr(agents, n, boom)

    cfg = {"configurable": {"thread_id": thread}}

    return (
        graph.app.invoke(
            {"user_query": "trip", "messages": []},
            cfg,
        ),
        cfg,
    )


# ============================================================
# EXISTING GRAPH TESTS
# ============================================================

def test_approve_despite_api_failures():
    out, cfg = run("a")

    assert "__interrupt__" in out
    assert "unavailable" in out["weather_results"]

    result = graph.app.invoke(
        Command(resume={"approved": True}),
        cfg,
    )

    assert result["final_response"] == "DRAFT"


def test_revision():
    """Requesting changes pauses again; only approval finishes."""

    _, cfg = run("b")

    revised = graph.app.invoke(
        Command(
            resume={
                "approved": False,
                "feedback": "cheaper",
            }
        ),
        cfg,
    )

    assert "__interrupt__" in revised
    assert revised["itinerary"] == "REVISED"
    assert not revised.get("final_response")

    result = graph.app.invoke(Command(resume={"approved": True}), cfg)

    assert result["final_response"] == "REVISED"


def test_return_date_cannot_precede_departure():
    from datetime import date
    import trip_dates

    start = date(2027, 1, 10)

    for previous in (None, date(2027, 1, 9), date(2027, 3, 1)):
        low, high, value = trip_dates.return_window(start, previous)
        assert low == start and high == date(2027, 1, 23)
        assert value == date(2027, 1, 13)

    assert trip_dates.return_window(start, start)[2] == start


def test_new_table_rows_are_cleaned():
    import planner

    rows = [
        {"name": "Fort", "time": None, "hours": float("nan")},
        {"name": None, "time": "10:00"},
    ]

    assert planner.clean_activities(rows) == [{"name": "Fort"}]
    planner.Activity.model_validate(planner.clean_activities(rows)[0])


def test_failed_conversion_can_be_retried(monkeypatch):
    import planner

    _, cfg = run("retry")
    trip = {"start": "2027-01-01", "end": "2027-01-01", "currency": "INR"}
    plan = planner.Plan(
        currency="INR",
        budget={},
        days=[{"date": "x", "destination": "Goa", "activities": []}],
    )

    def broken(*a, **k):
        raise ValueError("bad JSON")

    monkeypatch.setattr(planner, "ask", broken)

    with pytest.raises(ValueError):
        planner.finish(cfg, trip)

    monkeypatch.setattr(planner, "ask", lambda *a, **k: plan)

    assert planner.finish(cfg, trip)["days"][0]["date"] == "2027-01-01"


def test_rejected_and_missing_destination_reset_old_trip():
    run("c")

    for attr, val in (
        ("allowed", False),
        ("dest", ""),
    ):
        llm = LLM()
        setattr(llm, attr, val)

        out, _ = run("c", llm)

        assert out["itinerary"] == ""
        assert out["final_response"]


def test_real_mcp_servers_start():
    import importlib

    config.AVIATION_STACK_API_KEY = "dummy"
    config.OPENWEATHER_API_KEY = "dummy"

    m = importlib.reload(mcp_client)

    tools = asyncio.run(
        m.get_tools("aviationstack")
    )

    assert any(
        t.name == "list_airports"
        for t in tools
    )

    tools = asyncio.run(
        m.get_tools("weather")
    )

    assert any(
        t.name == "get_forecast"
        for t in tools
    )


# ============================================================
# EXISTING PLANNER TESTS
# ============================================================

def test_budget_totals():
    import planner

    result = planner.totals(
        {
            "budget": {
                "food": 300,
                "misc": 100,
            },
            "days": [1, 2],
        },
        2,
        500,
    )

    assert (
        result["total"],
        result["per_person"],
        result["per_day"],
        result["remaining"],
    ) == (400, 200, 200, 100)


def test_dates_and_checks():
    import planner

    stop = lambda lat: {
        "hours": 7,
        "lat": lat,
        "lon": 73.8,
    }

    plan = {
        "budget": {"food": 50},
        "days": [{
            "cost": 90,
            "activities": [
                stop(15),
                stop(20),
            ],
        }],
    }

    assert len(
        planner.checks(plan, 1, 10)
    ) == 4

    trip = {
        "start": "2027-01-01",
        "end": "2027-01-01",
    }

    assert (
        planner.fix_dates(plan, trip)["days"][0]["date"]
        == "2027-01-01"
    )

    with pytest.raises(ValueError):
        planner.fix_dates(
            plan,
            {
                **trip,
                "end": "2027-01-02",
            },
        )


# ============================================================
# EXISTING UI TEST
# ============================================================

def test_ui_login_screen_and_saved_trip(monkeypatch):
    from streamlit.testing.v1 import AppTest
    import store

    app = lambda: AppTest.from_file(
        str(ROOT / "app.py"),
        default_timeout=30,
    )

    assert not app().run().exception

    day = {
        "date": "2027-01-01",
        "destination": "Goa",
        "cost": 10,
        "transport": "",
        "food": "",
        "stay": "",
        "notes": "",
        "activities": [{
            "time": "9",
            "name": "Fort",
            "hours": 1,
            "notes": "",
            "lat": 15.5,
            "lon": 73.8,
        }],
    }

    row = {
        "id": "1",
        "title": "Goa",
        "trip": {
            "travelers": 2,
            "budget": 100,
        },
        "plan": {
            "currency": "INR",
            "days": [day],
            "budget": {"food": 10},
        },
    }

    saved = []

    monkeypatch.setattr(
        store,
        "list_trips",
        lambda sb: [row],
    )

    monkeypatch.setattr(
        store,
        "save",
        lambda sb, u, r: saved.append(r),
    )

    at = app()

    at.session_state["user"] = {
        "id": "u",
        "email": "a@b.c",
    }

    at.session_state["sb"] = None

    at.run()

    at.sidebar.radio[0].set_value(
        "My trips"
    ).run()

    next(
        b for b in at.button
        if b.label == "Save edits"
    ).click().run()

    assert not at.exception
    assert not at.error
    assert saved


# ============================================================
# EXPORT TEST
# ============================================================

def test_exports():
    import export

    day = {
        "date": "2027-01-31",
        "destination": "गोवा, India",
        "activities": [{
            "time": "9",
            "name": '₹ “Fort” ' + "x" * 200,
        }],
    }

    assert export.pdf(
        "# गोवा\n\n" + "y" * 300
    ).startswith(b"%PDF")

    out = export.ics({
        "plan": {
            "days": [day],
        },
    })

    assert (
        "DTEND;VALUE=DATE:20270201"
        in out.replace("\r\n ", "")
    )

    assert max(
        len(line.encode())
        for line in out.split("\r\n")
    ) <= 75


# ============================================================
# EXISTING TRAVEL FEASIBILITY TESTS
# ============================================================

def test_invalid_activity_time_warning():
    import planner

    day = {
        "activities": [{
            "time": "29:75",
            "name": "Museum visit",
            "hours": 2,
        }],
    }

    warnings = planner.check_schedule(day, 1)

    assert any(
        "invalid time" in warning.lower()
        for warning in warnings
    )


def test_domestic_to_international_connection_buffer():
    import planner

    day = {
        "activities": [
            {
                "time": "08:00",
                "name": "Pokhara to Kathmandu",
                "hours": 1,
                "activity_type": "flight",
                "origin_airport": "PKR",
                "destination_airport": "KTM",
                "flight_scope": "domestic",
            },
            {
                "time": "10:30",
                "name": "Kathmandu to Bengaluru",
                "hours": 3,
                "activity_type": "flight",
                "origin_airport": "KTM",
                "destination_airport": "BLR",
                "flight_scope": "international",
            },
        ],
    }

    warnings = planner.check_flight_connections(day, 1)

    assert any(
        "buffer" in warning.lower()
        for warning in warnings
    )


def test_sufficient_flight_connection_buffer():
    import planner

    day = {
        "activities": [
            {
                "time": "08:00",
                "name": "Pokhara to Kathmandu",
                "hours": 1,
                "activity_type": "flight",
                "origin_airport": "PKR",
                "destination_airport": "KTM",
                "flight_scope": "domestic",
            },
            {
                "time": "12:00",
                "name": "Kathmandu to Bengaluru",
                "hours": 3,
                "activity_type": "flight",
                "origin_airport": "KTM",
                "destination_airport": "BLR",
                "flight_scope": "international",
            },
        ],
    }

    warnings = planner.check_flight_connections(day, 1)

    assert not any(
        "buffer" in warning.lower()
        for warning in warnings
    )


def test_transfer_activity_overlap():
    import planner

    day = {
        "activities": [
            {
                "time": "08:00",
                "name": "Road transfer to airport",
                "hours": 2,
            },
            {
                "time": "09:00",
                "name": "Airport check-in",
                "hours": 1,
            },
        ],
    }

    warnings = planner.check_schedule(day, 1)

    assert any(
        "overlap" in warning.lower()
        for warning in warnings
    )


# ============================================================
# NEW GLOBAL FLIGHT VALIDATION TESTS
# ============================================================

def test_overnight_flight_connection():
    import planner

    plan = {
        "days": [
            {
                "date": "2027-01-08",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "New York to London",
                        "time": "22:00",
                        "hours": 4,
                        "origin_airport": "JFK",
                        "destination_airport": "LHR",
                        "flight_scope": "international",
                        "departure_timezone": "America/New_York",
                        "arrival_timezone": "Europe/London",
                    }
                ],
            },
            {
                "date": "2027-01-09",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "London to Frankfurt",
                        "time": "08:00",
                        "hours": 2,
                        "origin_airport": "LHR",
                        "destination_airport": "FRA",
                        "flight_scope": "international",
                        "departure_timezone": "Europe/London",
                        "arrival_timezone": "Europe/Berlin",
                    }
                ],
            },
        ]
    }

    warnings = planner.check_all_flight_connections(plan)

    assert any(
        "Insufficient flight connection buffer" in warning
        for warning in warnings
    )


def test_international_timezone_conversion():
    import planner

    plan = {
        "days": [
            {
                "date": "2027-01-08",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "New York to London",
                        "time": "18:00",
                        "hours": 7,
                        "origin_airport": "JFK",
                        "destination_airport": "LHR",
                        "flight_scope": "international",
                        "departure_timezone": "America/New_York",
                        "arrival_timezone": "Europe/London",
                    }
                ],
            },
            {
                "date": "2027-01-09",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "London to Frankfurt",
                        "time": "10:00",
                        "hours": 2,
                        "origin_airport": "LHR",
                        "destination_airport": "FRA",
                        "flight_scope": "international",
                        "departure_timezone": "Europe/London",
                        "arrival_timezone": "Europe/Berlin",
                    }
                ],
            },
        ]
    }

    warnings = planner.check_all_flight_connections(plan)

    assert not any(
        "Insufficient flight connection buffer" in warning
        or "impossible" in warning
        for warning in warnings
    )


def test_missing_flight_airport_warning():
    import planner

    plan = {
        "days": [
            {
                "date": "2027-01-08",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "Unknown flight",
                        "time": "10:00",
                        "hours": 2,
                        "origin_airport": "",
                        "destination_airport": "",
                        "flight_scope": "international",
                    }
                ],
            }
        ]
    }

    warnings = planner.check_all_flight_connections(plan)

    assert any(
        "missing its origin or destination airport code" in warning
        for warning in warnings
    )


def test_invalid_timezone_warning():
    import planner

    plan = {
        "days": [
            {
                "date": "2027-01-08",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "Invalid timezone flight",
                        "time": "10:00",
                        "hours": 2,
                        "origin_airport": "JFK",
                        "destination_airport": "LHR",
                        "flight_scope": "international",
                        "departure_timezone": "Invalid/Timezone",
                        "arrival_timezone": "Europe/London",
                    }
                ],
            }
        ]
    }

    warnings = planner.check_all_flight_connections(plan)

    assert any(
        "invalid time-zone information" in warning
        for warning in warnings
    )


def test_missing_timezone_warning_for_connection():
    import planner

    plan = {
        "days": [
            {
                "date": "2027-01-08",
                "activities": [
                    {
                        "activity_type": "flight",
                        "name": "Flight A",
                        "time": "08:00",
                        "hours": 2,
                        "origin_airport": "JFK",
                        "destination_airport": "LHR",
                        "flight_scope": "international",
                    },
                    {
                        "activity_type": "flight",
                        "name": "Flight B",
                        "time": "12:00",
                        "hours": 2,
                        "origin_airport": "LHR",
                        "destination_airport": "FRA",
                        "flight_scope": "international",
                    },
                ],
            }
        ]
    }

    warnings = planner.check_all_flight_connections(plan)

    assert any(
        "could not be fully verified" in warning
        for warning in warnings
    )
