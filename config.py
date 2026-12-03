import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    """Configuration settings for RarePath AI"""
    
    # API Keys
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    NCBI_API_KEY = os.getenv("NCBI_API_KEY", "")
    
    # Model: a stable Gemini model; check https://ai.google.dev/gemini-api/docs/deprecations
    # before changing it. Override with the GEMINI_MODEL environment variable.
    MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    
    # Retry Configuration
    MAX_RETRIES = 3
    INITIAL_RETRY_DELAY = 1.0
    MAX_RETRY_DELAY = 60.0
    
    # Gemini calls in flight at once within one diagnostic journey
    MAX_CONCURRENT_GEMINI_CALLS = 4

    # Usage limits for the public web app (diagnostic journeys per hour)
    JOURNEYS_PER_CLIENT_PER_HOUR = int(os.getenv("JOURNEYS_PER_CLIENT_PER_HOUR", "5"))
    JOURNEYS_PER_INSTANCE_PER_HOUR = int(os.getenv("JOURNEYS_PER_INSTANCE_PER_HOUR", "60"))

    # System instruction sent with every Gemini call
    SYSTEM_PROMPT = """You are RarePath AI, an expert medical assistant specializing in rare disease diagnosis support. 
    You help patients aggregate their symptoms, search medical literature, and connect with specialists.
    Always maintain a compassionate, clear, and professional tone. Never provide definitive diagnoses - only suggestions for discussion with healthcare providers."""
