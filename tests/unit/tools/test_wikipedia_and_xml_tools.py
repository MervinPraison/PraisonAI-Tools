"""The language of the Wikipedia tools, and where the XML tools load files from."""

import importlib
import importlib.machinery
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock

import pytest

from praisonai_tools.tools.xml_tools import XMLTools

SCHEMA = '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">{}<xs:element name="a" type="xs:int"/></xs:schema>'


@pytest.fixture
def wikipedia(monkeypatch):
    module = types.ModuleType("wikipedia")
    module.__spec__ = importlib.machinery.ModuleSpec("wikipedia", None)
    module.set_lang = MagicMock()
    monkeypatch.setitem(sys.modules, "wikipedia", module)
    monkeypatch.delitem(sys.modules, "praisonai_tools.tools.wikipedia_tools", raising=False)
    yield importlib.import_module("praisonai_tools.tools.wikipedia_tools"), module.set_lang
    sys.modules.pop("praisonai_tools.tools.wikipedia_tools", None)


def test_wikipedia_language(wikipedia):
    tools, set_lang = wikipedia
    set_lang.reset_mock()
    for language in ("en", "simple", "zh-min-nan", "be-tarask", "ES"):
        assert tools.wiki_language(language) is True
        set_lang.assert_called_with(language)
    set_lang.reset_mock()
    for language in ("", "example.com/x", "en.example", "en#", "en@x", "en:80", "a b", "en\n", "-en", None):
        assert tools.wiki_language(language) is False
    set_lang.assert_not_called()


def test_the_schema_library_is_told_to_stay_local(monkeypatch):
    library = MagicMock(__spec__=importlib.machinery.ModuleSpec("xmlschema", None))
    monkeypatch.setitem(sys.modules, "xmlschema", library)
    for tools, allow in ((XMLTools(), "local"), (XMLTools(allow_remote=True), "all")):
        assert tools.validate_xml("a.xml", "a.xsd") == (True, None)
        library.XMLSchema.assert_called_with("a.xsd", allow=allow)
        library.XMLResource.assert_called_with("a.xml", allow=allow)


@pytest.fixture
def site():
    asked = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write((SCHEMA.format("") if self.path.endswith("xsd") else "<a>1</a>").encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


def test_validation_loads_files(tmp_path, site, caplog):
    pytest.importorskip("xmlschema")
    address, asked = site
    good, bad, schema, linked = (tmp_path / name for name in ("good.xml", "bad.xml", "a.xsd", "linked.xsd"))
    good.write_text("<a>1</a>")
    bad.write_text("<a>x</a>")
    xml_namespace = '<xs:import namespace="http://www.w3.org/XML/1998/namespace" schemaLocation="http://www.w3.org/2001/xml.xsd"/>'
    schema.write_text(SCHEMA.format(xml_namespace))
    linked.write_text(SCHEMA.format(f'<xs:include schemaLocation="{address}/b.xsd"/>').replace('name="a"', 'name="b"'))
    tools = XMLTools()
    assert tools.validate_xml(str(good), str(schema)) == (True, None)
    assert tools.validate_xml("<a>1</a>", str(schema)) == (True, None)
    assert tools.validate_xml(str(bad), str(schema))[0] is False
    for xml, xsd in ((f"{address}/a.xml", schema), (good, f"{address}/a.xsd"), (good, linked)):
        valid, error = tools.validate_xml(str(xml), str(xsd))
        assert valid is False and "allow_remote=True" in error
    assert tools.read_xml(str(good), parser="etree", validate_schema=f"{address}/a.xsd") is None
    assert "allow_remote=True" in caplog.records[-1].getMessage()
    assert asked == []
    assert XMLTools(allow_remote=True).validate_xml(f"{address}/a.xml", f"{address}/a.xsd") == (True, None)
    assert asked == ["/a.xsd", "/a.xml"]
