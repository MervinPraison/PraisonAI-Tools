"""Local data tools: the model sees each action and argument, and each argument arrives."""

import pytest
from action_cases import check_tool

from praisonai_tools import VisualizationTool

CASES = {
    "OpenCVTool": [
        "resize -> resize(image_path, width, height, output_path)",
        "grayscale -> grayscale(image_path, output_path)",
        "blur -> blur(image_path, kernel_size, output_path)",
        "detect_faces -> detect_faces(image_path)",
    ],
    "CSVTool": [
        "read -> read(file_path, limit)",
        "write -> write(file_path, data)",
        "query -> query(file_path, sql)",
    ],
    "PandasTool": [
        "read_csv -> read_csv(file_path, nrows)",
        "read_excel -> read_excel(file_path, sheet_name, nrows)",
        "read_json -> read_json(file_path)",
        "describe -> describe(file_path)",
        "query -> query(file_path, expr)",
    ],
    "VisualizationTool": [
        "bar_chart -> bar_chart(data, output_path, title)",
        "line_chart -> line_chart(data, output_path, title)",
        "pie_chart -> pie_chart(data, output_path, title)",
        "scatter -> scatter(x, y, output_path, title)",
    ],
    "JSONTool": [
        "read -> read(file_path)",
        "write -> write(file_path, data)",
        "query -> query(file_path, path)",
    ],
    "CalculatorTool": [
        "evaluate -> evaluate(expression)",
        "add -> add(a, b)",
        "subtract -> subtract(a, b)",
        "multiply -> multiply(a, b)",
        "divide -> divide(a, b)",
        "power -> power(a, b)",
        "sqrt -> sqrt(n=a)",
        "factorial -> factorial(n)",
        "is_prime -> is_prime(n)",
    ],
    "LangExtractTool": [
        "extract -> extract(text, extractions, document_id, output_path, auto_open)",
        "render_file -> render_file(file_path, extractions, output_path, auto_open)",
    ],
    "OpenBBTool": [
        "stock -> get_stock(symbol)",
        "news -> get_news(symbol)",
        "crypto -> get_crypto(symbol)",
    ],
    "YFinanceTool": [
        "get_stock -> get_stock(symbol)",
        "get_history -> get_history(symbol, period)",
        "get_info -> get_info(symbol)",
        "get_news -> get_news(symbol)",
    ],
    "SleepTool": [
        "wait -> wait(seconds)",
    ],
    "E2BTool": [
        "run_code -> run_code(code, language)",
    ],
}


@pytest.mark.parametrize("class_name", CASES)
def test_run(monkeypatch, class_name):
    check_tool(monkeypatch, class_name, CASES[class_name])


def test_scatter_values_are_shown_as_numbers():
    # For a list without a type the agent tells the model to send texts, which are plotted as categories.
    properties = VisualizationTool().get_schema()["function"]["parameters"]["properties"]
    for name in ("x", "y"):
        assert {"type": "array", "items": {"type": "number"}} in properties[name]["anyOf"]
