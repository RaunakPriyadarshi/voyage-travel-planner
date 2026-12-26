
from typing import Annotated, Any, TypedDict
import operator

from langchain_core.messages import AnyMessage


class TravelState(TypedDict, total=False):
    # Conversation history
    messages: Annotated[list[AnyMessage], operator.add]

    # User information
    user_id: str
    user_query: str

    # Supervisor output
    trip_constraints: dict[str, Any]
    selected_agents: list[str]
    supervisor_reasoning: str

    # Research agent outputs
    flight_results: str
    hotel_results: str
    weather_results: str

    # Planning agent outputs
    budget_results: str
    itinerary: str

    # Human-in-the-loop approval
    approval_request: str
    human_feedback: str
    approved: bool
    revision_error: str

    # Final output and execution tracking
    final_response: str
    llm_calls: int
