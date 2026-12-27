"""Thin async wrapper around the Gemini generateContent REST API."""

import asyncio
import base64
import logging
import os

import aiohttp

log = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_TOKEN")
GEMINI_MODEL = "gemini-2.5-flash-lite"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

# For features that repeat members' own words back, where swearing and dark jokes are normal.
UNFILTERED = [
    {"category": f"HARM_CATEGORY_{name}", "threshold": "BLOCK_NONE"}
    for name in ("HARASSMENT", "HATE_SPEECH", "SEXUALLY_EXPLICIT", "DANGEROUS_CONTENT")
]


async def gemini_generate(
    session,
    system_prompt,
    user_parts,
    temperature=0.4,
    max_output_tokens=600,
    timeout=90,
    model=GEMINI_MODEL,
    thinking_level=None,
    safety_settings=None,
):
    """
    Call Gemini and return (text, error).

    user_parts is a list of dicts in Gemini API shape, e.g.
    [{"text": "..."}, {"inline_data": {"mime_type": "image/png", "data": "<base64>"}}]

    temperature=None leaves it at the model's default. thinking_level ("low", "high", ...) is for
    Gemini 3 and later; thinking tokens count towards max_output_tokens.
    """
    if not GEMINI_API_KEY:
        return None, "GEMINI_TOKEN not configured"

    generation_config = {"maxOutputTokens": max_output_tokens}
    if temperature is not None:
        generation_config["temperature"] = temperature
    if thinking_level:
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": user_parts}],
        "generationConfig": generation_config,
    }
    if safety_settings:
        payload["safetySettings"] = safety_settings

    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession()
    try:
        async with session.post(
            GEMINI_URL.format(model=model),
            params={"key": GEMINI_API_KEY},
            json=payload,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            body = await resp.json()
            if resp.status != 200:
                return None, f"HTTP {resp.status}: {body}"
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        return None, f"request failed: {exc}"
    finally:
        if own_session:
            await session.close()

    try:
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    except (KeyError, IndexError, TypeError):
        text = ""
    if not text:
        return None, f"unexpected response: {body}"
    return text, None


async def gemini_transcribe(audio, mime_type, model, vocabulary=(), timeout=90):
    """
    Turn speech into text with one of Google's transcription models and return (text, error).

    These models use the interactions endpoint, not generateContent. Silence is ("", None).
    vocabulary is names and words the model should know how to spell.
    """
    if not GEMINI_API_KEY:
        return None, "GEMINI_TOKEN not configured"

    transcription = {"mode": "verbatim"}
    if vocabulary:
        transcription["custom_vocabulary"] = list(vocabulary)
    payload = {
        "model": model,
        "store": False,  # interactions are kept on Google's side by default
        "input": [{"type": "audio", "mime_type": mime_type, "data": base64.b64encode(audio).decode()}],
        "generation_config": {"transcription_config": transcription},
    }
    try:
        async with aiohttp.ClientSession() as session, session.post(
            GEMINI_INTERACTIONS_URL,
            headers={"x-goog-api-key": GEMINI_API_KEY},
            json=payload,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            body = await resp.json()
            if resp.status != 200:
                return None, f"HTTP {resp.status}: {body}"
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        return None, f"request failed: {exc}"

    if body.get("status") != "completed":
        return None, f"unexpected response: {body}"
    return "".join(
        part.get("text", "")
        for step in body.get("steps") or []
        for part in step.get("content") or []
        if part.get("type") == "text"
    ).strip(), None
