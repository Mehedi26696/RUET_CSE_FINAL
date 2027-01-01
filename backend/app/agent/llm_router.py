from langchain_openai import ChatOpenAI

from app.config import settings


def router(role: str):
    """All roles use DeepSeek, per the team's provider constraint."""
    s = settings()
    if not s.deepseek_api_key.get_secret_value() or not s.deepseek_model:
        raise RuntimeError(f"DeepSeek not configured for {role}")
    if role == "vision_ocr" and not s.deepseek_vision:
        raise RuntimeError(
            "Scanned PDF requires a vision-capable DeepSeek endpoint; DEEPSEEK_VISION is false"
        )
    return ChatOpenAI(
        model=s.deepseek_vision_model if role == "vision_ocr" else s.deepseek_model,
        api_key=s.deepseek_api_key.get_secret_value(),
        base_url=s.deepseek_base_url,
        temperature=0,
        timeout=5,
        max_retries=0,
        max_tokens=4096 if role == "vision_ocr" else 2048,
        extra_body={"thinking": {"type": "disabled"}},
        model_kwargs={"response_format": {"type": "json_object"}} if role != "vision_ocr" else {},
    )
