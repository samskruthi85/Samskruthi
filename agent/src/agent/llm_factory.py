import os
from dotenv import load_dotenv

load_dotenv(override=True)

def get_llm():
    """
    Initializes and returns an LLM based on environment variables.
    Preference: Environment variable LLM_PROVIDER ('openai' or 'gemini').
    If not set, picks based on available keys.
    """
    openai_key = os.getenv("OPENAI_API_KEY")
    gemini_key = os.getenv("GOOGLE_API_KEY")
    provider = os.getenv("LLM_PROVIDER", "").lower()

    if provider == "gemini" and gemini_key:
        return _init_gemini()
    elif provider == "openai" and openai_key:
        return _init_openai()
    
    # Fallback logic if provider not explicitly set
    if openai_key:
        return _init_openai()
    elif gemini_key:
        return _init_gemini()
    else:
        raise ValueError("No API keys found for OpenAI (OPENAI_API_KEY) or Gemini (GOOGLE_API_KEY).")

def _init_openai():
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(model="gpt-4o", temperature=0.7)

def _init_gemini():
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model="gemini-1.5-pro", temperature=0.7)
