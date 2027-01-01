import pytest
from pydantic import SecretStr

from app.agent.llm_router import router
from app.config import Settings


def test_all_roles_stay_on_deepseek_and_vision_uses_flash(monkeypatch):
    config = Settings(
        deepseek_api_key=SecretStr("test-only"),
        deepseek_model="deepseek-v4-pro",
        deepseek_vision_model="deepseek-flash",
        deepseek_vision=True,
    )
    monkeypatch.setattr("app.agent.llm_router.settings", lambda: config)
    monkeypatch.setattr("app.agent.llm_router.ChatOpenAI", lambda **kwargs: kwargs)
    for role in ("triage", "decision", "drafting", "vision_ocr"):
        model = router(role)
        assert model["base_url"] == "https://api.deepseek.com"
        assert model["model"] == ("deepseek-flash" if role == "vision_ocr" else "deepseek-v4-pro")
        assert model["extra_body"]["thinking"]["type"] == "disabled"
    config.deepseek_vision = False
    with pytest.raises(RuntimeError, match="DEEPSEEK_VISION is false"):
        router("vision_ocr")
