
from psycopg_pool import ConnectionPool
from langgraph.checkpoint.memory import MemorySaver
from psycopg.rows import dict_row

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from agents import (
    budget_agent,
    final_response_agent,
    flight_agent,
    hotel_agent,
    human_approval_agent,
    itinerary_agent,
    revise_itinerary_agent,
    supervisor_agent,
    weather_agent,
)
from config import DATABASE_URL
from state import TravelState


# Fixed execution order for selected specialist agents
AGENT_ORDER = [
    "flight_agent",
    "hotel_agent",
    "weather_agent",
    "budget_agent",
    "itinerary_agent",
]


# Keep the PostgreSQL connection alive while the graph is running.
_checkpointer = None


ROUTE_MAP = {
    "flight_agent": "flight_agent",
    "hotel_agent": "hotel_agent",
    "weather_agent": "weather_agent",
    "budget_agent": "budget_agent",
    "itinerary_agent": "itinerary_agent",
    "final_response": "final_response",
    "end": END,
}


def _selected_agents(state: TravelState) -> list[str]:
    """
    Return only valid agents, preserving the predefined execution order.
    """
    selected = state.get("selected_agents") or []

    return [
        agent
        for agent in AGENT_ORDER
        if agent in selected
    ]


def route_from_supervisor(state: TravelState) -> str:
    """
    Decide where execution goes after the supervisor.

    If the supervisor rejects the request, it may already have
    populated final_response. In that case, end the graph directly.
    """
    selected = _selected_agents(state)

    if not selected and state.get("final_response"):
        return "end"

    if selected:
        return selected[0]

    return "itinerary_agent"


def route_after_agent(current_agent: str):
    """
    Find the next selected agent based on the fixed execution order.
    """

    def route(state: TravelState) -> str:
        selected = _selected_agents(state)

        current_index = AGENT_ORDER.index(current_agent)

        for next_agent in AGENT_ORDER[current_index + 1:]:
            if next_agent in selected:
                return next_agent

        # Once research agents finish, generate the itinerary.
        return "itinerary_agent"

    return route


def route_after_approval(state: TravelState) -> str:
    """Only an explicit approval may finish the plan."""
    return "final_response" if state.get("approved") else "revise_itinerary"


def build_graph():
    global _checkpointer

    graph = StateGraph(TravelState)

    # Register agents
    graph.add_node("supervisor", supervisor_agent)
    graph.add_node("flight_agent", flight_agent)
    graph.add_node("hotel_agent", hotel_agent)
    graph.add_node("weather_agent", weather_agent)
    graph.add_node("budget_agent", budget_agent)
    graph.add_node("itinerary_agent", itinerary_agent)
    graph.add_node("human_approval", human_approval_agent)
    graph.add_node("revise_itinerary", revise_itinerary_agent)
    graph.add_node("final_response", final_response_agent)

    # Supervisor and conditional routing
    graph.add_edge(START, "supervisor")

    graph.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        ROUTE_MAP,
    )

    # Conditional routing between specialist agents
    graph.add_conditional_edges(
        "flight_agent",
        route_after_agent("flight_agent"),
        ROUTE_MAP,
    )

    graph.add_conditional_edges(
        "hotel_agent",
        route_after_agent("hotel_agent"),
        ROUTE_MAP,
    )

    graph.add_conditional_edges(
        "weather_agent",
        route_after_agent("weather_agent"),
        ROUTE_MAP,
    )

    graph.add_conditional_edges(
        "budget_agent",
        route_after_agent("budget_agent"),
        ROUTE_MAP,
    )

    # Itinerary and human approval workflow
    graph.add_edge("itinerary_agent", "human_approval")
    graph.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {
            "final_response": "final_response",
            "revise_itinerary": "revise_itinerary",
        },
    )
    # A revised draft always goes back to the human.
    graph.add_edge("revise_itinerary", "human_approval")
    graph.add_edge("final_response", END)

    # Human approval needs a checkpointer, with or without a database.
    if _checkpointer is None:
        if DATABASE_URL:
            pool = ConnectionPool(
                DATABASE_URL, min_size=1, max_size=5, open=True, timeout=15,
                check=ConnectionPool.check_connection,
                kwargs={"autocommit": True, "row_factory": dict_row,
                        "prepare_threshold": None},
            )
            _checkpointer = PostgresSaver(pool)
            _checkpointer.setup()
        else:
            _checkpointer = MemorySaver()

    return graph.compile(checkpointer=_checkpointer)


# Compile the graph when this module is imported.
app = build_graph()
