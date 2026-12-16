from langchain_groq import ChatGroq
from pydantic import SecretStr

from app.config import agent_models, settings

_llm_cache: dict[str, ChatGroq] = {}

# Low temperature: answers should stick to the retrieved code, not vary
# creatively between runs (and the reviewer's verdicts should be repeatable).
TEMPERATURE = 0.2

# Covers the answer *and* the model's reasoning tokens — the gpt-oss models
# reason before answering and both count against this budget, so too small a
# value truncates longer answers (documentation especially) mid-response.
MAX_TOKENS = 8192


def get_llm(agent_name: str) -> ChatGroq:
    model_name = getattr(agent_models, agent_name)
    if model_name not in _llm_cache:
        _llm_cache[model_name] = ChatGroq(
            model=model_name,
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            # Falls back to the GROQ_API_KEY env var when unset here.
            api_key=SecretStr(settings.groq_api_key) if settings.groq_api_key else None,
        )
    return _llm_cache[model_name]
