"""Talks to the language model. Gemini and Groq both accept the same OpenAI-style request."""
import os
import time

import requests

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"

# name, url, key variable, USD per 1M input tokens, USD per 1M output tokens (list prices, Dec 2026)
PROVIDERS = [
    {"model": "gemini-3.5-flash-lite", "url": GEMINI, "key": "GEMINI_API_KEY", "in": 0.30, "out": 2.50},
    {"model": "openai/gpt-oss-120b", "url": GROQ, "key": "GROQ_API_KEY", "in": 0.33, "out": 0.71},
    {"model": "openai/gpt-oss-20b", "url": GROQ, "key": "GROQ_API_KEY", "in": 0.17, "out": 0.36},
]
_resting = {}       # model -> time when we may try it again


class ModelDown(Exception):
    pass


def available() -> list[dict]:
    only = os.getenv("OPSLEDGER_MODEL")
    return [p for p in PROVIDERS if os.getenv(p["key"]) and (not only or p["model"] == only)]


def ready() -> list[dict]:
    return [p for p in available() if _resting.get(p["model"], 0) < time.time()]


def chat(provider, messages, tools, patient=False) -> dict:
    """One request. Raises ModelDown so the caller can move to the next model. Evals use patient=True to wait."""
    body = {"model": provider["model"], "messages": messages, "temperature": 0, "max_tokens": 1500}
    if tools:
        body |= {"tools": tools, "tool_choice": "auto"}
    if "gpt-oss" in provider["model"]:
        body["reasoning_effort"] = "low"
    waited = 0.0
    for attempt in range(5 if patient else 1):
        try:
            r = requests.post(provider["url"], json=body, timeout=30 if patient else 12,
                              headers={"Authorization": f"Bearer {os.environ[provider['key']]}"})
        except requests.RequestException as error:
            problem, wait = type(error).__name__, 5
        else:
            if r.ok:
                data = r.json()
                usage = data.get("usage") or {}
                tokens_in, tokens_out = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
                return {"message": data["choices"][0]["message"], "tokens_in": tokens_in, "tokens_out": tokens_out,
                        "waited": waited, "usd": (tokens_in * provider["in"] + tokens_out * provider["out"]) / 1e6}
            problem = f"HTTP {r.status_code}: {r.text[:200]}"
            try:
                wait = min(float(r.headers.get("retry-after", 20)), 65)
            except ValueError:
                wait = 20
            if r.status_code in (400, 401, 403, 404):
                wait = 600      # waiting will not fix these
        if patient and wait < 600:
            time.sleep(wait)
            waited += wait
            continue
        break
    _resting[provider["model"]] = time.time() + wait
    raise ModelDown(problem)
