"""Page reading, map and weather tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

from praisonai_tools import tools
from praisonai_tools.tools._actions import given

CASES = {
    "FirecrawlTool": [
        "scrape -> scrape(url, formats)",
        "crawl -> crawl(url, limit)",
        "search -> search(query, limit)",
    ],
    "Crawl4AITool": [
        "crawl -> crawl(url)",
    ],
    "SpiderTool": [
        "crawl -> crawl(url, limit)",
        "scrape -> scrape(url)",
    ],
    "TrafilaturaTool": [
        "extract -> extract(url, include_comments, include_tables)",
    ],
    "WebBrowserTool": [
        "get_page -> get_page(url)",
        "screenshot -> screenshot(url, output_path)",
        "click -> click(url, selector)",
    ],
    "BrowserBaseTool": [
        "scrape -> scrape(url)",
        "screenshot -> screenshot(url)",
    ],
    "BrightDataTool": [
        "scrape -> scrape(url)",
    ],
    "OxylabsTool": [
        "scrape -> scrape(url)",
    ],
    "ScrapeGraphTool": [
        "scrape -> scrape(url, prompt)",
    ],
    "AgentQLTool": [
        "query -> query(url, query)",
    ],
    "ApifyTool": [
        "run_actor -> run_actor(actor_id, input_data)",
        "get_dataset -> get_dataset(dataset_id)",
    ],
    "AgentIDTool": [
        "verify -> verify(agent_url)",
    ],
    "BrandfetchTool": [
        "get_brand -> get_brand(domain)",
    ],
    "GoogleMapsTool": [
        "geocode -> geocode(address)",
        "reverse_geocode -> reverse_geocode(lat, lng)",
        "search_places -> search_places(query, location, radius)",
        "place_details -> place_details(place_id)",
        "directions -> directions(origin, destination, mode)",
        "distance -> distance(origin, destination)",
    ],
    "WeatherTool": [
        "current -> get_current(location, lat, lon)",
        "forecast -> get_forecast(location, lat, lon, days)",
        "air_quality -> get_air_quality(location, lat, lon)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])


def test_given_leaves_out_only_none():
    values = {"zero": 0, "false": False, "text": "", "items": []}
    assert given(missing=None, **values) == values


@pytest.mark.parametrize("action, path", [
    ("current", "weather"), ("forecast", "forecast"), ("air_quality", "air_pollution"),
    ("air", "air_pollution"), ("pollution", "air_pollution"),
])
def test_weather_takes_zero_coordinates_and_the_older_names(monkeypatch, action, path):
    weather, requests = tools.WeatherTool("key"), []

    def request(url, params):
        requests.append((url.rsplit("/", 1)[1], params["lat"], params["lon"]))
        return {"error": "stop"}

    monkeypatch.setattr(weather, "_request", request)
    weather.run(action, lat=0, lon=0)
    assert requests == [(path, 0, 0)]
