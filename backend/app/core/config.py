import json
import ipaddress
import math
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')
    app_name: str = 'ClaimGuard API'
    environment: str = 'development'
    api_prefix: str = '/api'
    database_url: str = Field(..., alias='DATABASE_URL')
    frontend_origins: str = 'http://localhost:5173,http://127.0.0.1:5173'
    gemini_api_key: str = ''
    gemini_model: str = 'gemini-3.5-flash-lite'
    groq_api_key: str = ''
    groq_model: str = 'openai/gpt-oss-120b'
    openrouter_api_key: str = ''
    openrouter_model: str = 'openai/gpt-oss-120b'
    ai_provider: str = 'groq'
    ai_routing_mode: str = 'automatic'
    ai_monthly_budget_usd: float = 5.0
    ai_cost_rates_json: str = '{}'
    ai_max_output_tokens: int = 1800
    ai_timeout_seconds: int = 35
    ai_max_retries: int = 1
    upload_dir: str = 'uploads'
    max_upload_mb: int = 12
    auth_enabled: bool = False
    auth_token_secret: str = ''
    auth_users_json: str = '{}'
    api_rate_limit_per_minute: int = Field(default=120, ge=1, le=10000)
    trusted_proxy_cidrs: str = ''

    @field_validator('trusted_proxy_cidrs')
    @classmethod
    def validate_trusted_proxy_cidrs(cls, value):
        for cidr in (part.strip() for part in value.split(',')):
            if cidr:
                try:
                    ipaddress.ip_network(cidr, strict=False)
                except ValueError as exc:
                    raise ValueError('TRUSTED_PROXY_CIDRS must be a comma-separated list of valid IP networks') from exc
        return value

    @field_validator('max_upload_mb')
    @classmethod
    def validate_upload_limit(cls, value):
        if not 1 <= value <= 50:
            raise ValueError('MAX_UPLOAD_MB must be between 1 and 50')
        return value

    @field_validator('ai_provider')
    @classmethod
    def validate_ai_provider(cls, value):
        if value not in {'groq', 'gemini', 'openrouter'}:
            raise ValueError('AI_PROVIDER must be groq, gemini, or openrouter')
        return value

    @field_validator('ai_routing_mode')
    @classmethod
    def validate_ai_routing_mode(cls, value):
        if value not in {'manual', 'automatic'}:
            raise ValueError('AI_ROUTING_MODE must be manual or automatic')
        return value

    @field_validator('ai_timeout_seconds')
    @classmethod
    def validate_timeout(cls, value):
        if not 5 <= value <= 180:
            raise ValueError('AI_TIMEOUT_SECONDS must be between 5 and 180')
        return value

    @field_validator('ai_monthly_budget_usd')
    @classmethod
    def validate_budget(cls, value):
        if not math.isfinite(value) or value <= 0:
            raise ValueError('AI_MONTHLY_BUDGET_USD must be finite and positive; budget enforcement cannot be disabled')
        return value

    @field_validator('ai_cost_rates_json')
    @classmethod
    def validate_cost_rates(cls, value):
        try:
            rates = json.loads(value or '{}')
        except json.JSONDecodeError as exc:
            raise ValueError('AI_COST_RATES_JSON must contain valid JSON') from exc
        if not isinstance(rates, dict):
            raise ValueError('AI_COST_RATES_JSON must be a JSON object')
        for provider, price in rates.items():
            if provider not in {'openai', 'gemini', 'groq', 'openrouter'} or not isinstance(price, dict):
                raise ValueError('AI_COST_RATES_JSON provider entries must be openai (legacy), gemini, groq, or openrouter objects')
            if not isinstance(price.get('model'), str) or not price['model'].strip():
                raise ValueError('Each AI_COST_RATES_JSON provider rate requires an exact model ID')
            for key in ('input_per_million_usd', 'output_per_million_usd'):
                if key not in price:
                    raise ValueError('Each provider rate requires input_per_million_usd and output_per_million_usd')
                rate = float(price[key])
                if not math.isfinite(rate) or rate < 0:
                    raise ValueError('Provider rates must be finite and non-negative')
        return value

settings = Settings()
