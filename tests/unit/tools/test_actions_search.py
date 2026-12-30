"""Search tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

CASES = {
    "ExaTool": [
        "search -> search(query, num_results, use_autoprompt, include_domains, exclude_domains)",
        "find_similar -> find_similar(url, num_results)",
        "get_contents -> get_contents(urls)",
    ],
    "LinkUpTool": [
        "search -> search(query, depth, output_type)",
        "fetch -> fetch(url, render_js, include_raw_html, extract_images)",
    ],
    "SerperTool": [
        "search -> search(query, max_results)",
        "news -> news(query, max_results)",
        "images -> images(query, max_results)",
    ],
    "SerpAPITool": [
        "search -> search(query, num)",
        "images -> images(query, num)",
        "news -> news(query, num)",
    ],
    "SerplyTool": [
        "scholar -> scholar(query, max_results)",
    ],
    "TavilyTool": [
        "search -> search(query, max_results, include_raw_content)",
        "search_context -> search_context(query)",
        "extract -> extract(urls)",
    ],
    "BraveSearchTool": [
        "search -> search(query, count)",
        "news -> news(query, count)",
    ],
    "BaiduSearchTool": [
        "search -> search(query, num)",
    ],
    "DuckDuckGoTool": [
        "search -> search(query, max_results)",
        "news -> news(query, max_results)",
        "images -> images(query, max_results)",
    ],
    "KeenableSearchTool": [
        "search -> search(query, max_results)",
    ],
    "SearxNGTool": [
        "search -> search(query, categories, num)",
    ],
    "ValyuTool": [
        "search -> search(query, max_results)",
    ],
    "JinaTool": [
        "read -> read(url)",
        "search -> search(query)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])
