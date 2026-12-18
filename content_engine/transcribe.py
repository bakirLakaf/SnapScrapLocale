"""الكلام ← نص بـ faster-whisper، مع توقيت كل كلمة (نحتاجوه للترجمة كلمة بكلمة).

أول تشغيل يحمّل الموديل من Hugging Face (medium ≈ 1.5GB). في Actions يتحفظ في الكاش.
"""
import os
import re
import time

from . import config

# جمل يخترعها Whisper في السكات (معروفة في العربية) — نحيّوها
HALLUCINATIONS = (
    "اشتركوا في القناة", "اشترك في القناة", "ترجمة نانسي قنقر", "نانسي قنقر",
    "شكرا للمشاهدة", "شكراً للمشاهدة", "لا تنسوا الاشتراك", "تابعونا", "موسيقى",
    "Subtitles by", "Amara.org",
)

_model = None
_device = None


def load_model(log=print):
    global _model
    if _model is not None:
        return _model
    from faster_whisper import WhisperModel

    device = _device or config.WHISPER_DEVICE
    if device == "auto":
        try:
            import ctranslate2

            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    compute = config.WHISPER_COMPUTE if device == "cpu" else "float16"
    started = time.time()
    log(f"🎙️ نحمّلو Whisper ({config.WHISPER_MODEL} على {device})...")
    _model = WhisperModel(
        config.WHISPER_MODEL, device=device, compute_type=compute,
        cpu_threads=os.cpu_count() or 4,
    )
    log(f"🎙️ Whisper واجد ({time.time() - started:.0f} ثانية).")
    return _model


def _clean(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text


def _is_hallucination(text):
    return any(h in text for h in HALLUCINATIONS)


def _gpu_failed(error):
    """GPU كاين بصح مكتبات CUDA (cuBLAS/cuDNN) ناقصة: الخطأ ما يبان حتى وقت الترجمة."""
    text = str(error).lower()
    return any(key in text for key in ("cuda", "cublas", "cudnn", "libcu", ".dll", "gpu"))


def transcribe(snap, log=print):
    """يرجّع قائمة جمل: [{start, end, text, words: [{start, end, w}]}] (الأوقات من بداية السناب)."""
    global _model, _device
    try:
        return _transcribe_once(snap, log)
    except Exception as error:
        if _device == "cpu" or not _gpu_failed(error):
            raise
        log(f"⚠️ GPU ما خدمش ({str(error)[:120]}) — نكمّلو بالـCPU.")
        _model, _device = None, "cpu"
        return _transcribe_once(snap, log)


def _transcribe_once(snap, log=print):
    if not snap.has_audio:
        return []
    model = load_model(log)
    segments, _info = model.transcribe(
        str(snap.path), language="ar", task="transcribe",
        beam_size=config.WHISPER_BEAM, vad_filter=True, word_timestamps=True,
        # VAD أخف: ما يحيّش الكلام الواطي وسط الضجة (Gemini يصحح من بعد)
        vad_parameters={"threshold": 0.35, "min_silence_duration_ms": 500, "speech_pad_ms": 300},
        condition_on_previous_text=False, initial_prompt=config.WHISPER_PROMPT,
    )
    result = []
    for seg in segments:
        text = _clean(seg.text)
        if not text or _is_hallucination(text):
            continue
        # جملة شكّاكة: Whisper نفسو يقول ما فيهاش كلام
        if getattr(seg, "no_speech_prob", 0) > 0.6 and getattr(seg, "avg_logprob", 0) < -1.0:
            continue
        words = []
        for w in seg.words or []:
            token = _clean(w.word)
            if token and w.end > w.start:
                words.append({"start": round(w.start, 2), "end": round(w.end, 2), "w": token})
        result.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": text, "words": words})
    return result
