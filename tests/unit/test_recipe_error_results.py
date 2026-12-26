"""A recipe tool that cannot do its work returns a result with the reason. No network is used."""

import logging
import sys
from unittest.mock import MagicMock

from praisonai_tools.recipe_tools import llm_tool
from praisonai_tools.recipe_tools.base import RecipeToolResult
from praisonai_tools.recipe_tools.chart_tool import ChartTool
from praisonai_tools.recipe_tools.email_tool import EmailTool, email_extract
from praisonai_tools.recipe_tools.vision_tool import VisionTool


def check(result, text):
    assert result.success is False
    assert result.message == result.error == text
    assert result.errors == [text]
    assert result.to_dict()["errors"] == [text]


def test_error_property():
    assert RecipeToolResult(success=True).error is None
    assert RecipeToolResult(success=False, errors=["a", "b"]).error == "a; b"


def test_vision_file_problems(tmp_path):
    tool = VisionTool(api_key="fake")
    check(tool.analyze("/nope.png"), "Image not found: /nope.png")

    document = tmp_path / "a.txt"
    document.write_text("x")
    check(tool.analyze(str(document)), "Unsupported format: .txt")


def test_vision_unknown_provider(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    check(VisionTool(provider="other", api_key="fake").analyze(str(image)), "Unsupported provider: other")


def test_vision_text_methods_return_nothing_and_log_the_reason(caplog):
    tool = VisionTool(api_key="fake")
    with caplog.at_level(logging.WARNING):
        assert tool.caption("/nope.png") == ""
        assert tool.extract_text("/nope.png") == ""
        assert tool.ask("/nope.png", "What is it?") == ""
        assert tool.tag("/nope.png") == []
    assert [record.getMessage() for record in caplog.records] == ["Image not found: /nope.png"] * 4


def test_email_file_not_found():
    tool = EmailTool()
    text = "Email file not found: /nope.eml"
    check(tool.parse("/nope.eml"), text)
    check(tool.extract_fields("/nope.eml", ["subject"]), text)
    assert tool.summarize("/nope.eml") == f"Error: {text}"


def test_email_extract_logs_the_reason(caplog):
    with caplog.at_level(logging.WARNING):
        assert email_extract("/nope.eml", ["subject"]) == {}
    assert [record.getMessage() for record in caplog.records] == ["Email file not found: /nope.eml"]


def test_email_model_call_fails(tmp_path, monkeypatch):
    path = tmp_path / "a.eml"
    path.write_text("Subject: Order\nFrom: Ada\n\nHello")
    model = MagicMock()
    model.return_value.extract_json.side_effect = RuntimeError("no credit")
    monkeypatch.setattr(llm_tool, "LLMTool", model)
    check(EmailTool().extract_fields(str(path), ["subject"], use_llm=True), "no credit")


def test_chart_csv_not_found(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "pandas", MagicMock())
    check(ChartTool().from_csv("/nope.csv", str(tmp_path / "a.png")), "CSV not found: /nope.csv")


def test_line_chart_of_wrong_data(tmp_path, monkeypatch):
    pyplot = MagicMock()
    pyplot.subplots.return_value = (MagicMock(), MagicMock())
    matplotlib = MagicMock(pyplot=pyplot)
    monkeypatch.setitem(sys.modules, "matplotlib", matplotlib)
    monkeypatch.setitem(sys.modules, "matplotlib.pyplot", pyplot)
    result = ChartTool().line({"a": 1}, str(tmp_path / "a.png"))
    check(result, "Invalid data format for line chart")
    pyplot.close.assert_called_once_with(pyplot.subplots.return_value[0])
