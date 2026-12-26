"""ImageTool: editing, variations and saving, with a fake OpenAI client."""

import base64
from types import SimpleNamespace as NS

import pytest

from praisonai_tools import ImageTool


PNG = b"\x89PNG\r\n\x1a\n"


class Images:
    """Records the last request. Reads the files while they are open."""

    def edit(self, **sent):
        uploads = {k: v for k, v in sent.items() if isinstance(v, tuple)}
        self.types = {k: (name, kind) for k, (name, _, kind) in uploads.items()}
        self.files = [file for _, file, _ in uploads.values()]
        self.sent = {**sent, **{k: file.read() for k, (_, file, _) in uploads.items()}}
        return NS(data=[NS(url=None, revised_prompt=None, b64_json=base64.b64encode(b"new").decode())
                        for _ in range(sent["n"])])

    generate = edit

    def create_variation(self, *, image, size, n):
        self.edit(image=("", image, ""), n=n)
        return NS(data=[NS(url="http://server/a.png")] * n)


@pytest.fixture(autouse=True)
def _openai_itself(monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "cat.png"
    path.write_bytes(PNG + b"old")
    return str(path)


def _tool(**kwargs):
    tool = ImageTool(api_key="k", **kwargs)
    images = Images()
    tool._client = NS(images=images)
    return tool, images


def test_edit_with_the_default_model(picture):
    tool, images = _tool(quality="hd")
    result = tool.edit(picture, "add a hat")
    assert images.sent == {
        "model": "gpt-image-2.5-flare", "image": PNG + b"old", "prompt": "add a hat",
        "size": "1024x1024", "n": 1, "extra_body": {"quality": "high"},
    }
    assert all(f.closed for f in images.files)
    assert result["success"] and result["count"] == 1 and result["model"] == "gpt-image-2.5-flare"
    assert base64.b64decode(result["images"][0]["b64_json"]) == b"new"


def test_edit_with_mask_and_own_settings(picture, tmp_path):
    (tmp_path / "mask.png").write_bytes(PNG + b"mask")
    tool, images = _tool()
    tool.edit(picture, "add a hat", mask_path=str(tmp_path / "mask.png"), size="1536x1024", n=2, quality="low")
    assert images.sent["mask"] == PNG + b"mask"
    assert (images.sent["size"], images.sent["n"], images.sent["extra_body"]) == ("1536x1024", 2, {"quality": "low"})
    assert len(images.files) == 2 and all(f.closed for f in images.files)


@pytest.mark.parametrize("kwargs,error", [
    ({"image_path": "nope.png"}, "Image not found: nope.png"),
    ({"mask_path": "nope.png"}, "Mask not found: nope.png"),
    ({"prompt": ""}, "Prompt is required"),
    ({"quality": "hgh"}, "Invalid quality"),
])
def test_edit_refuses_wrong_input(picture, kwargs, error):
    tool, images = _tool()
    result = tool.edit(**{"image_path": picture, "prompt": "add a hat", **kwargs})
    assert error in result["error"]
    assert not hasattr(images, "sent")


@pytest.mark.parametrize("model", ["dall-e-2", "dall-e-3"])
def test_retired_models(picture, model, monkeypatch):
    tool, images = _tool(model=model)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    for result in (tool.generate("a cat"), tool.edit(picture, "add a hat")):
        assert model in result["error"] and "gpt-image-2.5-flare" in result["error"]
    assert not hasattr(images, "sent")

    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8000/v1")
    assert tool.edit(picture, "add a hat")["success"]
    assert images.sent["model"] == model and "extra_body" not in images.sent


@pytest.mark.parametrize("model", ["gpt-image-2.5-flare", "dall-e-2"])
def test_variation_points_to_edit(picture, model):
    assert "edit()" in _tool(model=model)[0].variation(picture)["error"]


def test_variation_on_another_server(picture, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:8000/v1")
    tool, images = _tool(model="dall-e-2")
    result = tool.variation(picture, n=2)
    assert all(f.closed for f in images.files)
    assert [i["url"] for i in result["images"]] == ["http://server/a.png"] * 2


def test_edit_uses_the_size_of_the_tool_and_returns_errors(picture):
    tool, images = _tool(size="1536x1024")
    tool.edit(picture, "add a hat")
    assert images.sent["size"] == "1536x1024"
    assert "error" in tool.edit(picture, "add a hat", n="x")
    assert all(f.closed for f in images.files)


@pytest.mark.parametrize("content, kind", [
    (PNG, "png"), (b"\xff\xd8\xff\xe0", "jpeg"), (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "webp"),
])
def test_the_type_comes_from_the_content(tmp_path, content, kind):
    path = tmp_path / "no-extension"
    path.write_bytes(content)
    tool, images = _tool()
    assert tool.edit(str(path), "add a hat")["success"]
    assert images.types == {"image": ("no-extension", f"image/{kind}")}
    assert images.sent["image"] == content


def test_a_file_that_is_no_picture_is_not_sent(picture, tmp_path):
    text = tmp_path / "notes.png"
    text.write_text("no picture")
    tool, images = _tool()
    for result in (tool.edit(str(text), "add a hat"), tool.edit(picture, "add a hat", mask_path=str(text))):
        assert "Not a PNG, JPEG or WebP picture" in result["error"]
    assert not hasattr(images, "sent")


def test_dall_e_with_a_client_for_another_server(picture):
    tool, _ = _tool(model="dall-e-2")
    tool._client.base_url = "http://localhost:8000/v1/"
    for result in (tool.generate("a cat"), tool.edit(picture, "add a hat"), tool.variation(picture)):
        assert result.get("success"), result


def test_requests_in_the_same_second_keep_all_images(tmp_path):
    tool, _ = _tool(save_path=str(tmp_path / "out"))
    for _ in range(3):
        tool.generate("a cat", n=2)
    assert len(list((tmp_path / "out").iterdir())) == 6


def test_every_image_is_saved(picture, tmp_path):
    out = tmp_path / "out"
    tool, _ = _tool(save_path=str(out))
    tool.generate("a cat", n=3)
    assert len(list(out.iterdir())) == 3
    tool.edit(picture, "add a hat")
    assert len(list(out.iterdir())) == 4
