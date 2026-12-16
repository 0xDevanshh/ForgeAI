from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )

    # Local Docker: 8000
    # Hugging Face Spaces: 7860
    ai_service_port: int = 8000

    database_url: str = ""
    redis_url: str = ""
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    internal_service_secret: str = ""
    node_backend_url: str = ""
    groq_api_key: str = ""

    langsmith_api_key: str = ""
    langsmith_project: str = "ai-codebase-copilot"
    langchain_tracing_v2: bool = True


settings = Settings()


class AgentModelConfig(BaseSettings):
    """Groq model per agent. Override any one with an env var, e.g.
    LLM_MODEL_REVIEWER=openai/gpt-oss-20b — Groq retires models often, and
    this avoids a code change and redeploy for each one.

    The planner and reviewer need Groq's strict structured outputs
    (json_schema), which only some Groq models support — keep those two on a
    gpt-oss model unless the replacement is on Groq's structured-outputs list.

    Same split as before: the larger model where the reasoning is hardest
    (architecture, bug investigation, reviewing), the smaller, faster one for
    routing, commit summaries and docs.
    """

    model_config = SettingsConfigDict(env_prefix="LLM_MODEL_", env_file=".env", extra="ignore")

    planner: str = "openai/gpt-oss-20b"
    architecture: str = "openai/gpt-oss-120b"
    bug_investigation: str = "openai/gpt-oss-120b"
    pr_summary: str = "openai/gpt-oss-20b"
    documentation: str = "openai/gpt-oss-20b"
    reviewer: str = "openai/gpt-oss-120b"


agent_models = AgentModelConfig()
