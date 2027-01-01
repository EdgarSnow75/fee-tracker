from types import SimpleNamespace

import httpx2
import openai
import pytest
from pydantic import BaseModel

from fee_tracker.model import ModelError, ModelSettings, ask_model, model_settings

URL = "http://localhost:11434/v1"


class Form(BaseModel):
    sentence: str | None


def fake_client(create):
    return SimpleNamespace(
        base_url=URL, chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )


def test_settings_have_defaults():
    assert model_settings({}) == ModelSettings("qwen3.5:4b", URL, "ollama")


def test_settings_come_from_the_environment():
    env = {"FEES_MODEL": "m", "FEES_MODEL_URL": "u", "FEES_MODEL_KEY": "k"}

    assert model_settings(env) == ModelSettings("m", "u", "k")


def test_request_to_the_model():
    sent = {}

    def create(**arguments):
        sent.update(arguments)
        message = SimpleNamespace(content='{"sentence": null}')
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    got = ask_model(fake_client(create), "m", "the prompt", "the notice", Form)

    assert got == '{"sentence": null}'
    assert sent["model"] == "m"
    assert sent["temperature"] == 0
    assert sent["seed"] == 7
    assert sent["reasoning_effort"] == "none"
    assert [message["content"] for message in sent["messages"]] == [
        "the prompt",
        "the notice",
    ]
    schema = sent["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == ["sentence"]


def test_model_that_does_not_answer():
    def create(**arguments):
        raise openai.APIConnectionError(request=httpx2.Request("POST", URL))

    with pytest.raises(ModelError) as error:
        ask_model(fake_client(create), "m", "the prompt", "the notice", Form)

    assert str(error.value) == (
        f"the model does not answer at {URL}. Is Ollama running?"
    )
