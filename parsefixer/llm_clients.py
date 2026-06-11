# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from .config import ParseFixerConfig
from .io_utils import image_to_data_url
from .markdown_utils import strip_code_fence_if_wrapped


class VisionTextClient(ABC):
    @abstractmethod
    def generate_from_image(self, image_path: Path, system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
        raise NotImplementedError


class NullVisionTextClient(VisionTextClient):
    def generate_from_image(self, image_path: Path, system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
        return ""


class OpenAIVisionClient(VisionTextClient):
    def __init__(self, model: str, cfg: ParseFixerConfig):
        try:
            from openai import OpenAI  # type: ignore
            from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError  # type: ignore
        except Exception as e:
            raise RuntimeError("openai package is required for OpenAIVisionClient. Install openai.") from e
        self.OpenAI = OpenAI
        self.retry_errors = (APIConnectionError, APIStatusError, APITimeoutError, RateLimitError)
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set.")
        base_url = cfg.openai_base_url or os.environ.get("OPENAI_BASE_URL", "").strip() or None
        self.client = OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)
        self.model = model
        self.max_retries = cfg.max_retries
        self.retry_base_sleep = cfg.retry_base_sleep

    def _extract_output_text(self, response) -> str:
        text = getattr(response, "output_text", None)
        if text is not None:
            return str(text)
        chunks = []
        output = getattr(response, "output", None)
        if output:
            for item in output:
                content_list = getattr(item, "content", None) or []
                for content in content_list:
                    ctype = getattr(content, "type", "")
                    if ctype in {"output_text", "text"}:
                        value = getattr(content, "text", "")
                        if value:
                            chunks.append(str(value))
        return "\n".join(chunks).strip()

    def generate_from_image(self, image_path: Path, system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
        data_url = image_to_data_url(image_path)
        last_error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.client.responses.create(
                    model=self.model,
                    instructions=system_prompt,
                    input=[{
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": user_prompt},
                            {"type": "input_image", "image_url": data_url, "detail": "high"},
                        ],
                    }],
                    max_output_tokens=max_output_tokens,
                )
                return strip_code_fence_if_wrapped(self._extract_output_text(response).strip())
            except self.retry_errors as e:  # type: ignore[misc]
                last_error = e
                time.sleep(min(self.retry_base_sleep * (2 ** (attempt - 1)), 60))
        raise RuntimeError(f"OpenAI API failed after {self.max_retries} retries: {last_error}")


class GeminiVisionClient(VisionTextClient):
    """Google Gemini client using google-genai.

    Environment variable: GOOGLE_API_KEY or GEMINI_API_KEY.
    """

    def __init__(self, model: str, cfg: ParseFixerConfig):
        try:
            from google import genai  # type: ignore
            from google.genai import types  # type: ignore
        except Exception as e:
            raise RuntimeError("google-genai package is required for GeminiVisionClient. Install google-genai.") from e
        api_key = os.environ.get("GOOGLE_API_KEY", "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY or GEMINI_API_KEY is not set.")
        self.genai = genai
        self.types = types
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.max_retries = cfg.max_retries
        self.retry_base_sleep = cfg.retry_base_sleep

    def generate_from_image(self, image_path: Path, system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
        image_bytes = Path(image_path).read_bytes()
        mime = "image/png" if Path(image_path).suffix.lower() == ".png" else "image/jpeg"
        last_error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=[
                        self.types.Part.from_bytes(data=image_bytes, mime_type=mime),
                        user_prompt,
                    ],
                    config=self.types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        max_output_tokens=max_output_tokens,
                    ),
                )
                return strip_code_fence_if_wrapped((getattr(response, "text", None) or "").strip())
            except Exception as e:
                last_error = e
                time.sleep(min(self.retry_base_sleep * (2 ** (attempt - 1)), 60))
        raise RuntimeError(f"Gemini API failed after {self.max_retries} retries: {last_error}")


def build_client(provider: str, purpose: str, cfg: ParseFixerConfig) -> VisionTextClient:
    provider = (provider or "none").lower().strip()
    if provider == "none":
        return NullVisionTextClient()
    if provider == "openai":
        return OpenAIVisionClient(cfg.openai_model, cfg)
    if provider == "gemini":
        return GeminiVisionClient(cfg.gemini_model, cfg)
    raise ValueError(f"Unsupported provider for {purpose}: {provider}")
