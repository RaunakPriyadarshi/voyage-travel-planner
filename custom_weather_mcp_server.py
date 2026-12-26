import sys
import os
import requests

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP


# =====================================================
# ENVIRONMENT
# =====================================================

load_dotenv()

OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")

if not OPENWEATHER_API_KEY:
    raise ValueError(
        "OPENWEATHER_API_KEY missing in environment"
    )


# =====================================================
# MCP SERVER
def _reason(e):  # exception text can contain the URL, which holds the key
    r = getattr(e, "response", None)
    return f"HTTP {r.status_code}" if r is not None else type(e).__name__
# =====================================================

mcp = FastMCP("Weather Server")


BASE_URL = "https://api.openweathermap.org/data/2.5"


# =====================================================
# CURRENT WEATHER TOOL
# =====================================================

@mcp.tool()
def get_current_weather(city: str):

    """
    Get current weather information for a city.
    """

    print(
    f"Fetching current weather for {city}",
    file=sys.stderr,
    flush=True
    )

    try:

        response = requests.get(

            f"{BASE_URL}/weather",

            params={
                "q": city,
                "appid": OPENWEATHER_API_KEY,
                "units": "metric"
            },

            timeout=15

        )

        response.raise_for_status()

        data = response.json()

        return {

            "city": data["name"],

            "temperature_c": data["main"]["temp"],

            "feels_like_c": data["main"]["feels_like"],

            "humidity": data["main"]["humidity"],

            "condition": data["weather"][0]["description"],

            "wind_speed": data["wind"]["speed"]

        }

    except requests.RequestException as e:

        return {
            "error": f"Weather API request failed: {_reason(e)}"
        }

    except (KeyError, IndexError) as e:

        return {
            "error": f"Unexpected weather API response: {_reason(e)}"
        }


# =====================================================
# WEATHER FORECAST TOOL
# =====================================================

@mcp.tool()
def get_forecast(city: str):

    """
    Get upcoming weather forecast for a city.
    """

    print(
    f"Fetching weather forecast for {city}",
    file=sys.stderr,
    flush=True
    )

    try:

        response = requests.get(

            f"{BASE_URL}/forecast",

            params={
                "q": city,
                "appid": OPENWEATHER_API_KEY,
                "units": "metric"
            },

            timeout=15

        )

        response.raise_for_status()

        data = response.json()

        forecast = []

        # One midday entry per day (about 5 days)
        for item in [i for i in data.get("list", []) if "12:00" in i["dt_txt"]]:

            forecast.append({

                "datetime": item["dt_txt"],

                "temperature_c": item["main"]["temp"],

                "condition": item["weather"][0]["description"]

            })

        return {

            "city": data.get("city", {}).get("name", city),

            "forecast": forecast

        }

    except requests.RequestException as e:

        return {
            "error": f"Forecast API request failed: {_reason(e)}"
        }

    except (KeyError, IndexError) as e:

        return {
            "error": f"Unexpected forecast API response: {_reason(e)}"
        }


# =====================================================
# RUN MCP SERVER
# =====================================================

if __name__ == "__main__":

    print(
    "Starting Weather MCP Server...",
    file=sys.stderr,
    flush=True
    )

    mcp.run()
