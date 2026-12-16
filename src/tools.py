"""Calculator, weather, stock price and (simulated) stock purchase tools."""

import math
import os

import requests
from langchain_core.tools import tool
from langgraph.types import interrupt
from simpleeval import simple_eval


@tool
def calculator(expression: str) -> str:
    """Evaluate a math expression. Examples: 2 + 2, math.sqrt(16), 10 * 5"""
    blocked = {"factorial", "comb", "perm"}  # can hang the server on large inputs
    functions = {
        name: getattr(math, name)
        for name in dir(math)
        if not name.startswith("_") and callable(getattr(math, name)) and name not in blocked
    }
    functions.update(abs=abs, round=round, min=min, max=max)
    try:
        result = simple_eval(
            expression.replace("math.", ""),
            functions=functions,
            names={"pi": math.pi, "e": math.e},
        )
        return str(result)
    except Exception as e:
        return f"Calculation error: {e}"


@tool
def get_stock_price(symbol: str) -> dict:
    """Fetch the latest stock price for a ticker symbol, e.g. 'AAPL' or 'TSLA'."""
    api_key = os.getenv("ALPHA_VANTAGE_API_KEY")
    if not api_key:
        return {"error": "ALPHA_VANTAGE_API_KEY is not set."}
    try:
        response = requests.get(
            "https://www.alphavantage.co/query",
            params={"function": "GLOBAL_QUOTE", "symbol": symbol, "apikey": api_key},
            timeout=10,
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as e:
        # Do not return str(e): request errors contain the URL, including the API key
        return {"error": f"Stock service request failed ({type(e).__name__})."}


@tool
def purchase_stock(symbol: str, quantity: int) -> dict:
    """Simulate buying shares of a stock. Pauses for human approval first."""
    if quantity <= 0:
        return {"status": "error", "message": "Quantity must be a positive number."}

    decision = interrupt(f"Approve buying {quantity} shares of {symbol}?")
    approved = isinstance(decision, str) and decision.lower() == "yes"
    return {
        "status": "success" if approved else "cancelled",
        "message": (
            f"Simulated order placed for {quantity} shares of {symbol}."
            if approved
            else f"Purchase of {quantity} shares of {symbol} was declined."
        ),
    }


@tool
def get_current_weather(location: str) -> str:
    """Get the current weather for a city, e.g. 'Indore' or 'London, UK'."""
    api_key = os.getenv("OPENWEATHER_API_KEY")
    if not api_key:
        return "OPENWEATHER_API_KEY is not set."
    try:
        geo = requests.get(
            "https://api.openweathermap.org/geo/1.0/direct",
            params={"q": location, "limit": 1, "appid": api_key},
            timeout=10,
        )
        geo.raise_for_status()
        places = geo.json()
        if not places:
            return f"Could not find the location: {location}"
        place = places[0]

        response = requests.get(
            "https://api.openweathermap.org/data/2.5/weather",
            params={"lat": place["lat"], "lon": place["lon"], "appid": api_key, "units": "metric"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()
        main = data["main"]
        name = ", ".join(x for x in (place.get("name"), place.get("state"), place.get("country")) if x)
        visibility = data.get("visibility")
        return (
            f"Current weather in {name}:\n"
            f"- Condition: {data['weather'][0]['description'].title()}\n"
            f"- Temperature: {main['temp']}°C (feels like {main['feels_like']}°C)\n"
            f"- Humidity: {main['humidity']}%\n"
            f"- Pressure: {main['pressure']} hPa\n"
            f"- Wind speed: {data.get('wind', {}).get('speed', 'N/A')} m/s\n"
            f"- Visibility: {round(visibility / 1000, 1) if visibility is not None else 'N/A'} km"
        )
    except requests.Timeout:
        return "The weather service timed out. Please try again."
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 401:
            return "The OpenWeather API key is invalid or not active yet."
        return "The weather service returned an error."
    except requests.RequestException:
        return "Could not connect to the weather service."
    except (KeyError, TypeError, ValueError):
        return "Unexpected response from the weather service."
