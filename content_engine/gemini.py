"""عميل Gemini واحد لكل المراحل: اختيار المواقف، قراية الكتابة في السنابات، وتصحيح الترجمة.

- يقبل نص + تصاور + صوت (inlineData).
- يجرّب الموديلات بالترتيب ويتفكر اللي خدم (ما يعاودش يجرّب اللي طاحو).
- يستنّى شوية بين الطلبات باش ما نفوتوش الحد المجاني في الدقيقة.
"""
import base64
import json
import re
import time

import requests

from . import config

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

_working_model = None
_last_call = 0.0
_blocked = ""  # إذا كل الموديلات قالو 429 (الحد المجاني خلص) ما نعاودوش نضيّعو الوقت


class GeminiError(RuntimeError):
    pass


def text_part(text):
    return {"text": text}


def media_part(data, mime):
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode("ascii")}}


def _extract_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise GeminiError("Gemini ما رجّعش JSON.")
    return json.loads(text[start:end + 1])


def _pace():
    """نخليو على الأقل GEMINI_INTERVAL ثانية بين طلب وطلب."""
    global _last_call
    wait = config.GEMINI_INTERVAL - (time.time() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.time()


def _post(model, parts, schema, temperature):
    generation = {"responseMimeType": "application/json", "temperature": temperature}
    if schema:
        generation["responseSchema"] = schema
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": generation}
    _pace()
    # المفتاح في الـ header ماشي في الرابط، باش ما يبانش في السجلات
    return requests.post(
        API_URL.format(model=model), json=body, timeout=(15, 300),
        headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
    )


def generate(parts, schema=None, log=print, label="Gemini", temperature=0.6, sticky=True):
    """يبعث الطلب ويرجّع JSON (dict). يطلّع GeminiError إذا كل الموديلات طاحو."""
    global _working_model, _blocked
    if not config.GEMINI_API_KEY:
        raise GeminiError("GEMINI_API_KEY ماهوش موجود.")
    if _blocked:
        raise GeminiError(_blocked)
    models = config.GEMINI_MODELS
    # sticky=False (الاختيار والترجمة): نبداو ديما بأحسن موديل، حتى لو طاح قبل (503 يكون مؤقت)
    if sticky and _working_model:
        models = [_working_model] + [m for m in models if m != _working_model]

    last_error = "ما جرّبنا حتى موديل"
    for model in models:
        use_schema = bool(schema)
        for attempt in range(3):
            try:
                response = _post(model, parts, schema if use_schema else None, temperature)
            except requests.RequestException as error:
                last_error = f"{model}: مشكل اتصال ({type(error).__name__})"
                time.sleep(5)
                continue
            status = response.status_code
            if status == 200:
                try:
                    data = response.json()
                    content = data["candidates"][0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in content if not p.get("thought"))
                    result = _extract_json(text)
                    _working_model = model
                    return result
                except (KeyError, IndexError, ValueError, GeminiError) as error:
                    last_error = f"{model}: رد ماهوش مفهوم ({error})"
                    use_schema = False
                    continue
            message = ""
            try:
                message = response.json().get("error", {}).get("message", "")[:200]
            except ValueError:
                pass
            last_error = f"{model}: HTTP {status} {message}"
            if status == 400 and use_schema and "schema" in message.lower():
                use_schema = False      # الموديل ما يقبلش الـ schema → نعاودو بلاه
                continue
            if status in (429, 500, 503) and attempt < 2:
                time.sleep((8 if status == 503 else 20) * (attempt + 1))
                continue
            break                       # 404 (موديل ماكانش) / 403 / ... → الموديل الجاي
        log(f"⚠️ {label}: {last_error}")
    if "HTTP 429" in last_error:
        _blocked = f"الحد المجاني تاع Gemini خلص لليوم ({last_error})"
    raise GeminiError(last_error)


def model_name():
    return _working_model or (config.GEMINI_MODELS[0] if config.GEMINI_MODELS else "?")
