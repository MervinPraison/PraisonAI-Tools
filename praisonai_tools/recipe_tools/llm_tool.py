"""
LLM Tool - Unified LLM interface for all recipes.

Provides a consistent interface for interacting with various LLM providers
(OpenAI, Anthropic, Google, etc.) with streaming, JSON schema outputs,
and prompt versioning support.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, Generator

try:
    from .base import ProviderToolBase, RecipeToolResult, DependencyError
    from .._openai_params import chat_params, is_gpt6_luna
except ImportError:
    from base import ProviderToolBase, RecipeToolResult
    import os.path as _path
    import sys
    sys.path.append(_path.dirname(_path.dirname(_path.abspath(__file__))))
    from _openai_params import chat_params, is_gpt6_luna

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse(RecipeToolResult):
    """Result from LLM completion."""
    content: str = ""
    model: str = ""
    provider: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    finish_reason: str = ""
    raw_response: Optional[Dict[str, Any]] = None


@dataclass
class LLMMessage:
    """A message in a conversation."""
    role: str  # system, user, assistant
    content: str


class LLMTool(ProviderToolBase):
    """Unified LLM interface supporting multiple providers."""
    
    SUPPORTED_PROVIDERS = ["openai", "anthropic", "google", "ollama"]
    DEFAULT_MODELS = {**ProviderToolBase.DEFAULT_MODELS, "ollama": "llama3.2"}
    
    def __init__(
        self,
        provider: str = "openai",
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ):
        self.provider = provider.lower()
        self.model = model or self._default_model()
        self.api_key = api_key or self._get_api_key()
        self.base_url = base_url
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._client = None
    
    def check_dependencies(self) -> Dict[str, bool]:
        """Check if required dependencies are available."""
        deps = super().check_dependencies()
        if self.provider == "ollama":
            deps["api_key"] = True
        return deps
    
    def _get_client(self):
        """Get or create the LLM client."""
        if self._client is None and self.provider == "ollama":
            import openai
            self._client = openai.OpenAI(
                api_key="ollama",
                base_url=self.base_url or "http://localhost:11434/v1",
            )
        return super()._get_client()
    
    def complete(
        self,
        prompt: str,
        system: Optional[str] = None,
        messages: Optional[List[LLMMessage]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        seed: Optional[int] = None,
    ) -> LLMResponse:
        """
        Generate a completion from the LLM.
        
        Args:
            prompt: The user prompt
            system: Optional system message
            messages: Optional conversation history
            temperature: Override default temperature (not sent to Anthropic, which refuses it)
            max_tokens: Override default max tokens
            json_schema: Ask for JSON output (not sent to Anthropic)
            seed: Optional seed for reproducibility (not sent to Anthropic)
            
        Returns:
            LLMResponse with the completion
        
        Raises:
            ValueError: If Anthropic or Google returns no text, for example a blocked request
        """
        temp = temperature if temperature is not None else self.temperature
        max_tok = max_tokens if max_tokens is not None else self.max_tokens
        
        # Build messages
        msg_list = []
        if system:
            msg_list.append({"role": "system", "content": system})
        if messages:
            for m in messages:
                msg_list.append({"role": m.role, "content": m.content})
        msg_list.append({"role": "user", "content": prompt})
        
        client = self._get_client()
        
        if self.provider in ["openai", "ollama"]:
            return self._complete_openai(client, msg_list, temp, max_tok, json_schema, seed)
        elif self.provider == "anthropic":
            if json_schema:
                logger.debug("json_schema is not sent to Anthropic; ask for JSON in the prompt")
            if seed is not None:
                logger.debug("seed is not sent to Anthropic: it has no such setting")
            return self._complete_anthropic(client, msg_list, max_tok)
        elif self.provider == "google":
            return self._complete_google(client, msg_list, temp, max_tok, json_schema, seed)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
    
    @staticmethod
    def _split_system(messages: List[Dict]) -> tuple:
        """Return the joined system texts and the other messages."""
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system" and m["content"])
        return system, [m for m in messages if m["role"] != "system"]
    
    def _anthropic_request(self, messages: List[Dict], max_tokens: int) -> Dict[str, Any]:
        """Arguments for Anthropic's ``messages.create`` and ``messages.stream``.
        
        There is no temperature: Anthropic's current API refuses it for every model.
        """
        system, messages = self._split_system(messages)
        request = {"model": self.model, "messages": messages, "max_tokens": max_tokens}
        if system:
            request["system"] = system
        return request
    
    def _google_request(
        self,
        messages: List[Dict],
        temperature: float,
        max_tokens: int,
        json_schema: Optional[Dict] = None,
        seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Arguments for ``models.generate_content`` and its streaming twin."""
        system, messages = self._split_system(messages)
        config: Dict[str, Any] = {"temperature": temperature, "max_output_tokens": max_tokens}
        if system:
            config["system_instruction"] = system
        if seed is not None:
            config["seed"] = seed
        if json_schema:
            config["response_mime_type"] = "application/json"
        return {
            "model": self.model,
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            "config": config,
        }
    
    def _chat_params(self, temperature: float, max_tokens: int) -> Dict[str, Any]:
        """Output limit and temperature for the OpenAI-compatible chat API."""
        custom_server = self.base_url or self.provider == "ollama"
        if custom_server and not is_gpt6_luna(self.model):
            # The name says nothing certain about the model behind another server.
            return {"temperature": temperature, "max_tokens": max_tokens}
        return chat_params(self.model, max_tokens=max_tokens, temperature=temperature)
    
    def _complete_openai(
        self,
        client,
        messages: List[Dict],
        temperature: float,
        max_tokens: int,
        json_schema: Optional[Dict] = None,
        seed: Optional[int] = None,
    ) -> LLMResponse:
        """Complete using OpenAI-compatible API."""
        kwargs = {
            "model": self.model,
            "messages": messages,
            **self._chat_params(temperature, max_tokens),
        }
        
        if seed is not None:
            kwargs["seed"] = seed
        
        if json_schema:
            kwargs["response_format"] = {"type": "json_object"}
        
        response = client.chat.completions.create(**kwargs)
        
        return LLMResponse(
            success=True,
            content=response.choices[0].message.content,
            model=response.model,
            provider=self.provider,
            usage={
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
            },
            finish_reason=response.choices[0].finish_reason,
        )
    
    def _complete_anthropic(
        self,
        client,
        messages: List[Dict],
        max_tokens: int,
    ) -> LLMResponse:
        """Complete using Anthropic API."""
        response = client.messages.create(**self._anthropic_request(messages, max_tokens))
        
        # Newer models can put a thinking block before the text.
        content = "".join(block.text for block in response.content if block.type == "text")
        if not content:
            raise ValueError(f"Anthropic returned no text (reason: {response.stop_reason})")
        
        return LLMResponse(
            success=True,
            content=content,
            model=response.model,
            provider=self.provider,
            usage={
                "prompt_tokens": response.usage.input_tokens,
                "completion_tokens": response.usage.output_tokens,
                "total_tokens": response.usage.input_tokens + response.usage.output_tokens,
            },
            finish_reason=response.stop_reason,
        )
    
    @staticmethod
    def _google_reason(response) -> str:
        """Why Google stopped, or why it blocked the prompt; empty when it does not say."""
        if response.candidates:
            reason = response.candidates[0].finish_reason
        else:  # the prompt itself was blocked
            reason = response.prompt_feedback.block_reason if response.prompt_feedback else None
        return reason.name.lower() if reason else ""
    
    def _complete_google(
        self,
        client,
        messages: List[Dict],
        temperature: float,
        max_tokens: int,
        json_schema: Optional[Dict] = None,
        seed: Optional[int] = None,
    ) -> LLMResponse:
        """Complete using the Google Gen AI SDK."""
        response = client.models.generate_content(
            **self._google_request(messages, temperature, max_tokens, json_schema, seed)
        )
        finish_reason = self._google_reason(response)
        if not response.text:
            raise ValueError(f"Google returned no text (reason: {finish_reason or 'unknown'})")
        
        counts = response.usage_metadata
        usage = {}
        if counts:
            prompt_tokens = counts.prompt_token_count or 0
            total_tokens = counts.total_token_count or 0
            usage = {
                "prompt_tokens": prompt_tokens,
                # The hidden reasoning is billed as output, so it counts as completion.
                "completion_tokens": (counts.candidates_token_count or 0) + (counts.thoughts_token_count or 0),
                "total_tokens": total_tokens,
            }
        
        return LLMResponse(
            success=True,
            content=response.text,
            model=self.model,
            provider=self.provider,
            usage=usage,
            finish_reason=finish_reason,
        )
    
    def stream(
        self,
        prompt: str,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Generator[str, None, None]:
        """
        Stream a completion from the LLM.
        
        Yields chunks of the response as they arrive.
        """
        temp = temperature if temperature is not None else self.temperature
        max_tok = max_tokens if max_tokens is not None else self.max_tokens
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        client = self._get_client()
        
        if self.provider in ["openai", "ollama"]:
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,
                stream=True,
                **self._chat_params(temp, max_tok),
            )
            for chunk in response:
                # Some servers send a last chunk with the token counts and no choices.
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        
        elif self.provider == "anthropic":
            with client.messages.stream(**self._anthropic_request(messages, max_tok)) as stream:
                for text in stream.text_stream:
                    yield text
        
        elif self.provider == "google":
            response = client.models.generate_content_stream(
                **self._google_request(messages, temp, max_tok)
            )
            answered, reason = False, ""
            for chunk in response:
                reason = self._google_reason(chunk) or reason
                if chunk.text:
                    answered = True
                    yield chunk.text
            if not answered:
                raise ValueError(f"Google returned no text (reason: {reason or 'unknown'})")
    
    def extract_json(
        self,
        prompt: str,
        schema: Dict[str, Any],
        system: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Extract structured JSON from LLM response.
        
        Args:
            prompt: The prompt describing what to extract
            schema: JSON schema describing expected output
            system: Optional system message
            
        Returns:
            Parsed JSON dictionary
        """
        schema_str = json.dumps(schema, indent=2)
        enhanced_prompt = f"""{prompt}

Respond with valid JSON matching this schema:
{schema_str}

Output only the JSON, no other text."""
        
        response = self.complete(
            prompt=enhanced_prompt,
            system=system or "You are a helpful assistant that outputs valid JSON.",
            json_schema=schema,
        )
        
        try:
            return json.loads(response.content)
        except json.JSONDecodeError:
            # Try to extract JSON from response
            import re
            json_match = re.search(r'\{[\s\S]*\}', response.content)
            if json_match:
                return json.loads(json_match.group())
            raise ValueError(f"Could not parse JSON from response: {response.content[:200]}")


# Convenience functions
def llm_complete(
    prompt: str,
    provider: str = "openai",
    model: Optional[str] = None,
    system: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: int = 4096,
) -> str:
    """Quick completion with default settings."""
    tool = LLMTool(provider=provider, model=model, temperature=temperature, max_tokens=max_tokens)
    response = tool.complete(prompt, system=system)
    return response.content


def llm_extract_json(
    prompt: str,
    schema: Dict[str, Any],
    provider: str = "openai",
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Quick JSON extraction."""
    tool = LLMTool(provider=provider, model=model)
    return tool.extract_json(prompt, schema)


__all__ = [
    "LLMTool",
    "LLMResponse",
    "LLMMessage",
    "llm_complete",
    "llm_extract_json",
]
