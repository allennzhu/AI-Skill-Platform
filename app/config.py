from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "0.0.0.0"
    port: int = 8000
    llm_timeout_seconds: float = 900
    # 瞬时失败（524/502/超时）自动重试次数；免费模型冷启动常见第一次 524、第二次成功
    llm_retry_times: int = 1
    llm_retry_backoff_seconds: float = 1.0
    session_ttl_seconds: int = 3600
    # 51PM 业务后端（用户级 API Key resolve）
    biz_base_url: str = "http://127.0.0.1:8888"
    biz_internal_secret: str = ""
    biz_resolve_timeout_seconds: float = 5
    # 通用对话兜底
    chat_enabled: bool = True
    chat_system_prompt: str = ""
    chat_system_prompt_file: str = "config/chat_system_prompt.md"
    chat_history_limit: int = 10
    chat_temperature: float = 0.7
    # 数据查询工具
    tools_enabled: bool = True
    tools_max_rounds: int = 5

    def resolve_chat_system_prompt(self) -> str:
        if self.chat_system_prompt_file:
            path = Path(self.chat_system_prompt_file)
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        if self.chat_system_prompt.strip():
            return self.chat_system_prompt.strip()
        return (
            "你是 51PM 在飞书里的 AI 助手。用户问你是谁、能做什么时，"
            "用第一人称介绍 51PM 助手身份，并说明支持工作总结、填工时、查项目进展等能力。"
        )


def get_settings() -> Settings:
    return Settings()
