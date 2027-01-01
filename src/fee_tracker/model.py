"""Ask the language model to fill in the form."""

from collections.abc import Mapping
from dataclasses import dataclass

from openai import APIConnectionError, APIError, OpenAI
from pydantic import BaseModel


class ModelError(Exception):
    """The model cannot be asked."""


@dataclass(frozen=True)
class ModelSettings:
    model: str
    url: str
    key: str


def model_settings(env: Mapping[str, str]) -> ModelSettings:
    """The settings from FEES_MODEL, FEES_MODEL_URL and FEES_MODEL_KEY."""
    return ModelSettings(
        model=env.get("FEES_MODEL", "qwen3.5:4b"),
        url=env.get("FEES_MODEL_URL", "http://localhost:11434/v1"),
        key=env.get("FEES_MODEL_KEY", "ollama"),
    )


def ask_model(
    client: OpenAI, model: str, prompt: str, notice: str, form: type[BaseModel]
) -> str:
    """The raw reply of the model. Raises ModelError if it cannot be reached."""
    # The client puts a slash at the end of its address.
    url = str(client.base_url).rstrip("/")
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": notice},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "form", "schema": form.model_json_schema()},
            },
            temperature=0,
            seed=7,
            reasoning_effort="none",
        )
    except APIConnectionError as error:
        raise ModelError(
            f"the model does not answer at {url}. Is Ollama running?"
        ) from error
    except APIError as error:  # it answers, for example that the model is missing
        raise ModelError(f"the model at {url} failed: {error}") from error
    return response.choices[0].message.content or ""
