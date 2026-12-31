"""Image Generation Tool for PraisonAI Agents.

Generate images using AI models (OpenAI GPT-Image, Stability AI, etc.).

Usage:
    from praisonai_tools import ImageTool
    
    # Using OpenAI GPT-Image
    img = ImageTool()  # Uses OPENAI_API_KEY env var
    result = img.generate("A sunset over mountains")
    
    # With custom settings
    img = ImageTool(
        model="gpt-image-2.5-flare",
        size="1024x1024",
        quality="high"
    )
    result = img.generate("A futuristic city")

Environment Variables:
    OPENAI_API_KEY: OpenAI API key for image generation
"""

import os
import logging
from contextlib import nullcontext
from typing import Any, Dict, Literal, Optional, Union

from praisonai_tools._transcription import is_openai_url
from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)

# Valid sizes for different models
GPT_IMAGE_SIZES = ["1024x1024", "1536x1024", "1024x1536", "auto"]
DALLE3_SIZES = ["1024x1024", "1792x1024", "1024x1792"]
DALLE2_SIZES = ["256x256", "512x512", "1024x1024"]

SUPPORTED_IMAGE_MODELS = (
    "gpt-image-2.5-flare",
    "gpt-image-2.6-flare",
    "gpt-image-2.6-sunburst",
    "gpt-image-2",
    "dall-e-3",
    "dall-e-2",
)
_GPT_IMAGE_QUALITY_MAP = {
    "standard": "medium",
    "hd": "high",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "auto": "auto",
}


def _picture(file: Any) -> tuple:
    """The upload for an open picture. By name alone the client misses WebP on some systems."""
    head = file.read(12)
    file.seek(0)
    for kind, found in (
        ("png", head.startswith(b"\x89PNG")), ("jpeg", head.startswith(b"\xff\xd8")), ("webp", head[8:] == b"WEBP"),
    ):
        if found:
            return os.path.basename(file.name), file, f"image/{kind}"
    raise ValueError(f"Not a PNG, JPEG or WebP picture: {file.name}")


class ImageTool(BaseTool):
    """Tool for generating images using AI models.
    
    Supports OpenAI GPT-Image models (e.g. gpt-image-2.5-flare, gpt-image-2.6-flare,
    gpt-image-2.6-sunburst, gpt-image-2) and legacy DALL-E models.
    
    Attributes:
        name: Tool identifier
        description: Tool description for LLM
        model: Image model to use
        size: Image dimensions
        quality: Image quality (auto/low/medium/high for GPT-Image; standard/hd for DALL-E 3)
        style: Image style (vivid/natural, DALL-E 3 only)
    """
    
    name = "image_generate"
    description = "Generate images from text descriptions using AI. Returns image URLs."
    approval_actions = {"generate": "high", "edit": "high", "variation": "high"}
    
    def __init__(
        self,
        model: str = "gpt-image-2.5-flare",
        size: str = "1024x1024",
        quality: Optional[str] = None,
        style: Literal["vivid", "natural"] = "vivid",
        api_key: Optional[str] = None,
        save_path: Optional[str] = None,
    ):
        """Initialize ImageTool.
        
        Args:
            model: Model to use (default "gpt-image-2.5-flare"; supports gpt-image-* and legacy dall-e-3/dall-e-2)
            size: Image size (e.g., "1024x1024", "1536x1024", "1024x1536", "auto")
            quality: "low", "medium", "high", or "auto" for GPT-Image; "standard" or "hd" for DALL-E 3
            style: "vivid" or "natural" (DALL-E 3 only)
            api_key: OpenAI API key (or use OPENAI_API_KEY env var)
            save_path: Optional directory to save generated images
        """
        self.model = model
        self.size = size
        self.quality = quality if quality is not None else ("standard" if model == "dall-e-3" else "auto")
        self.style = style
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.save_path = save_path
        self._client = None
        
        # Validate settings
        self._validate_settings()
        
        super().__init__()
    
    def _is_gpt_image_model(self) -> bool:
        """Return True if the configured model is an OpenAI GPT-Image model."""
        return self.model.startswith("gpt-image")
    
    def _validate_settings(self):
        """Validate model and size combinations."""
        if self.model not in SUPPORTED_IMAGE_MODELS and not self._is_gpt_image_model():
            raise ValueError(
                f"Invalid model: {self.model}. Use a GPT-Image model "
                f"(e.g. 'gpt-image-2.5-flare', 'gpt-image-2.6-flare', 'gpt-image-2.6-sunburst', 'gpt-image-2') "
                f"or legacy 'dall-e-3'/'dall-e-2'."
            )
        
        if self._is_gpt_image_model() and self.size not in GPT_IMAGE_SIZES:
            raise ValueError(f"Invalid size for {self.model}: {self.size}. Use one of {GPT_IMAGE_SIZES}")
        
        if self._is_gpt_image_model() and self.quality not in _GPT_IMAGE_QUALITY_MAP:
            raise ValueError(f"Invalid quality for {self.model}: {self.quality}. Use one of {list(_GPT_IMAGE_QUALITY_MAP)}")
        
        if self.model == "dall-e-3" and self.size not in DALLE3_SIZES:
            raise ValueError(f"Invalid size for DALL-E 3: {self.size}. Use one of {DALLE3_SIZES}")
        
        if self.model == "dall-e-2" and self.size not in DALLE2_SIZES:
            raise ValueError(f"Invalid size for DALL-E 2: {self.size}. Use one of {DALLE2_SIZES}")
    
    @property
    def client(self):
        """Lazy-load OpenAI client."""
        if self._client is None:
            if not self.api_key:
                raise ValueError("OPENAI_API_KEY not configured. Set OPENAI_API_KEY environment variable.")
            try:
                from openai import OpenAI
            except ImportError:
                raise ImportError("openai not installed. Install with: pip install openai")
            self._client = OpenAI(api_key=self.api_key)
        return self._client
    
    def _retired_error(self) -> Optional[Dict[str, Any]]:
        """Error result if the model is a DALL-E model and requests go to OpenAI itself."""
        # A client that was set knows its server. A new one reads the variable.
        base_url = getattr(self._client, "base_url", None) or os.getenv("OPENAI_BASE_URL")
        if self.model.startswith("dall-e") and is_openai_url(str(base_url or "")):
            return {"error": f"OpenAI retired {self.model} on May 12, 2026. "
                             "Use a GPT-Image model, for example gpt-image-2.5-flare."}
        return None
    
    def run(
        self,
        prompt: str,
        size: Optional[str] = None,
        quality: Optional[str] = None,
        style: Optional[str] = None,
        n: int = 1,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Generate an image from a text prompt.
        
        Args:
            prompt: Text description of the image to generate
            size: Override default size
            quality: Override default quality
            style: Override default style
            n: Number of images (only 1 for DALL-E 3)
            
        Returns:
            Image URL(s) or error message
        """
        return self.generate(
            prompt=prompt,
            size=size,
            quality=quality,
            style=style,
            n=n
        )
    
    def generate(
        self,
        prompt: str,
        size: Optional[str] = None,
        quality: Optional[str] = None,
        style: Optional[str] = None,
        n: int = 1,
    ) -> Dict[str, Any]:
        """Generate an image from a text prompt.
        
        Args:
            prompt: Text description of the image
            size: Image size (overrides default)
            quality: Image quality (overrides default)
            style: Image style (overrides default)
            n: Number of images to generate
            
        Returns:
            Dict with image URLs and metadata
        """
        if not prompt:
            return {"error": "Prompt is required"}
        
        if not self.api_key:
            return {"error": "OPENAI_API_KEY not configured"}
        
        retired = self._retired_error()
        if retired:
            return retired
        
        # Use defaults if not specified
        size = size or self.size
        quality = quality or self.quality
        style = style or self.style
        
        # DALL-E 3 only supports n=1
        if self.model == "dall-e-3" and n > 1:
            logger.warning("DALL-E 3 only supports n=1. Setting n=1.")
            n = 1
        
        try:
            logger.info(f"Generating image with prompt: {prompt[:50]}...")
            
            kwargs = {
                "prompt": prompt,
                "model": self.model,
                "size": size,
                "n": n,
            }
            
            # Model-specific options
            if self._is_gpt_image_model():
                if quality not in _GPT_IMAGE_QUALITY_MAP:
                    return {"error": f"Invalid quality for {self.model}: {quality}. Use one of {list(_GPT_IMAGE_QUALITY_MAP)}"}
                kwargs["quality"] = _GPT_IMAGE_QUALITY_MAP[quality]
            elif self.model == "dall-e-3":
                kwargs["quality"] = quality
                kwargs["style"] = style
            
            return self._result(self.client.images.generate(**kwargs), prompt)
            
        except Exception as e:
            logger.error(f"Image generation error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def _result(self, response: Any, prompt: str) -> Dict[str, Any]:
        """Turn an answer of the images API into the result dict, and save the images."""
        images = []
        for img in response.data:
            image_data = {
                "url": getattr(img, "url", None),
                "revised_prompt": getattr(img, "revised_prompt", None),
            }
            b64_json = getattr(img, "b64_json", None)
            if b64_json:
                image_data["b64_json"] = b64_json
            images.append(image_data)
            
            # Save image if path specified
            if self.save_path and (image_data["url"] or b64_json):
                self._save_image(image_data["url"], prompt, b64_json=b64_json)
        
        return {
            "success": True,
            "model": self.model,
            "prompt": prompt,
            "images": images,
            "count": len(images),
        }
    
    def _save_image(self, url: Optional[str], prompt: str, b64_json: Optional[str] = None) -> Optional[str]:
        """Save image from URL (or base64 data) to local file.
        
        Args:
            url: Image URL
            prompt: Original prompt (for filename)
            b64_json: Base64-encoded image data, used when no URL is returned
            
        Returns:
            Local file path or None
        """
        try:
            import hashlib
            from datetime import datetime
            
            # Create filename from prompt hash
            prompt_hash = hashlib.md5(prompt.encode()).hexdigest()[:8]
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = os.path.join(self.save_path, f"image_{timestamp}_{prompt_hash}")
            os.makedirs(self.save_path, exist_ok=True)
            
            if url:
                import requests
                response = requests.get(url, timeout=30)
                response.raise_for_status()
                content = response.content
            else:
                import base64
                content = base64.b64decode(b64_json)
            
            # "x" never overwrites a picture of the same or another request
            filepath, number = f"{base}.png", 1
            while True:
                try:
                    with open(filepath, "xb") as f:
                        f.write(content)
                    break
                except FileExistsError:
                    number += 1
                    filepath = f"{base}_{number}.png"
            
            logger.info(f"Image saved to {filepath}")
            return filepath
            
        except Exception as e:
            logger.error(f"Failed to save image: {error_text(e)}")
            return None
    
    def edit(
        self,
        image_path: str,
        prompt: str,
        mask_path: Optional[str] = None,
        size: Optional[str] = None,
        n: int = 1,
        quality: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Edit an existing image.
        
        Args:
            image_path: Path to the image to edit (PNG, WebP or JPEG)
            prompt: Description of the edit
            mask_path: Optional PNG of the same size (fully transparent areas will be edited)
            size: Output size (overrides default)
            n: Number of images to generate
            quality: Image quality (overrides default)
            
        Returns:
            Dict with the edited images, in the same form as generate()
        """
        if not prompt:
            return {"error": "Prompt is required"}
        
        retired = self._retired_error()
        if retired:
            return retired
        
        if not os.path.isfile(image_path):
            return {"error": f"Image not found: {image_path}"}
        if mask_path and not os.path.isfile(mask_path):
            return {"error": f"Mask not found: {mask_path}"}
        
        kwargs = {"model": self.model, "prompt": prompt, "size": size or self.size, "n": n}
        if self._is_gpt_image_model():
            quality = quality or self.quality
            if quality not in _GPT_IMAGE_QUALITY_MAP:
                return {"error": f"Invalid quality for {self.model}: {quality}. Use one of {list(_GPT_IMAGE_QUALITY_MAP)}"}
            # openai before 1.76 has no quality argument here
            kwargs["extra_body"] = {"quality": _GPT_IMAGE_QUALITY_MAP[quality]}
        
        try:
            with open(image_path, "rb") as image, (open(mask_path, "rb") if mask_path else nullcontext()) as mask:
                if mask:
                    kwargs["mask"] = _picture(mask)
                response = self.client.images.edit(image=_picture(image), **kwargs)
            return self._result(response, prompt)
            
        except Exception as e:
            logger.error(f"Image edit error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def variation(
        self,
        image_path: str,
        size: str = "1024x1024",
        n: int = 1,
    ) -> Dict[str, Any]:
        """Create variations of an image with a server that still offers dall-e-2.
        
        OpenAI itself has no such function any more. Use edit() with a prompt there.
        
        Args:
            image_path: Path to the source image
            size: Output size
            n: Number of variations
            
        Returns:
            Dict with variation image URLs
        """
        if self.model != "dall-e-2" or self._retired_error():
            return {"error": "OpenAI no longer offers image variations. "
                             "Use edit() with a GPT-Image model and a prompt that describes the variation."}
        
        if not os.path.isfile(image_path):
            return {"error": f"Image not found: {image_path}"}
        
        try:
            with open(image_path, "rb") as image:
                response = self.client.images.create_variation(image=image, size=size, n=n)
            return self._result(response, "variation")
            
        except Exception as e:
            logger.error(f"Image variation error: {error_text(e)}")
            return {"error": error_text(e)}


# Convenience function
@approval_action("high")
def generate_image(
    prompt: str,
    model: str = "gpt-image-2.5-flare",
    size: str = "1024x1024",
    quality: Optional[str] = None,
    style: str = "vivid",
) -> Dict[str, Any]:
    """Generate an image using environment credentials.
    
    Args:
        prompt: Text description of the image
        model: Model to use
        size: Image size
        quality: Image quality
        style: Image style
        
    Returns:
        Dict with image URL and metadata
    """
    tool = ImageTool(model=model, size=size, quality=quality, style=style)
    return tool.generate(prompt=prompt)
