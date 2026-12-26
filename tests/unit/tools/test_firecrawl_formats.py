"""FirecrawlTool.scrape returns the formats that were asked for, not only markdown."""

from types import SimpleNamespace

from praisonai_tools.tools import FirecrawlTool


def _tool(**document):
    tool = FirecrawlTool(api_key="key")
    tool.calls = []

    def scrape(url, **kwargs):
        tool.calls.append(kwargs)
        return SimpleNamespace(metadata=None, **document)

    tool._client = SimpleNamespace(scrape=scrape)
    return tool


def test_the_formats_asked_for_are_returned():
    tool = _tool(html="<p>" + "x" * 6000, raw_html="<html>", links=["https://example.com/a"])
    page = tool.run(action="scrape", url="https://example.com", formats=["html", "rawHtml", "links"])

    assert tool.calls == [{"formats": ["html", "rawHtml", "links"]}]
    assert page["html"] == ("<p>" + "x" * 6000)[:5000]
    assert page["rawHtml"] == "<html>"
    assert page["links"] == ["https://example.com/a"]
    assert page["markdown"] == ""


def test_without_formats_the_result_is_as_before():
    tool = _tool(markdown="# Title", html=None)
    page = tool.run(action="scrape", url="https://example.com")

    assert tool.calls == [{}]
    assert page == {"url": "https://example.com", "markdown": "# Title", "metadata": {}}
