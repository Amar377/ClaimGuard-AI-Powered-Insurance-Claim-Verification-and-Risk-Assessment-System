import time, asyncio
from dataclasses import dataclass
from typing import Callable
import httpx
from google import genai
from google.genai import errors as genai_errors
from app.core.config import settings

OPENROUTER_BASE_URL = 'https://openrouter.ai/api/v1'
OPENROUTER_PROVIDER = 'coreweave'
GROQ_BASE_URL = 'https://api.groq.com/openai/v1'

SUPPORTED_MODELS = {
    'groq': ('openai/gpt-oss-120b',),
    'gemini': ('gemini-3.5-flash-lite',),
    'openrouter': ('openai/gpt-oss-120b',),
}
FALLBACK_ORDER = ('groq', 'gemini', 'openrouter')

@dataclass
class LLMResult:
    provider:str; model:str; text:str; input_tokens:int=0; output_tokens:int=0; latency_ms:int=0; usage_estimated:bool=False; attempt_id:str|None=None

class ProviderError(Exception):
    category = 'provider_error'
    http_status = 502

    def __init__(self, message: str, *, category: str | None = None, http_status: int | None = None):
        super().__init__(message)
        if category is not None:
            self.category = category
        if http_status is not None:
            self.http_status = http_status


class ProviderAuthenticationError(ProviderError):
    category = 'invalid_credentials'
    http_status = 401


class ProviderPermissionError(ProviderError):
    category = 'permission_denied'
    http_status = 403


class ProviderModelUnavailableError(ProviderError):
    category = 'model_unavailable'
    http_status = 404


class ProviderRateLimitError(ProviderError):
    category = 'rate_limited'
    http_status = 429


class ProviderTimeoutError(ProviderError):
    category = 'timeout'
    http_status = 504


class ProviderNetworkError(ProviderError):
    category = 'network_error'
    http_status = 502


class ProviderResponseError(ProviderError):
    category = 'invalid_provider_response'
    http_status = 502


def _http_provider_error(provider: str, status_code: int) -> ProviderError:
    if status_code == 401:
        return ProviderAuthenticationError(
            f'{provider} authentication failed (HTTP 401): invalid API credentials.'
        )
    if status_code == 403:
        return ProviderPermissionError(
            f'{provider} denied access (HTTP 403): check model and account permissions.'
        )
    if status_code == 404:
        return ProviderModelUnavailableError(
            f'{provider} could not find the selected model or endpoint (HTTP 404).'
        )
    if status_code == 429:
        return ProviderRateLimitError(
            f'{provider} rate limit or quota reached (HTTP 429).'
        )
    return ProviderError(
        f'{provider} rejected the request (HTTP {status_code}).',
        category='provider_request_rejected' if status_code < 500 else 'provider_unavailable',
    )


def _usage_count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def validate_provider_model(provider: str, model: str) -> None:
    if provider not in SUPPORTED_MODELS:
        raise ProviderError(f'Unsupported AI provider: {provider}.')
    if model not in SUPPORTED_MODELS[provider]:
        raise ProviderError(f'Unsupported model for {provider}: {model}.')

def _estimate_tokens(text: str) -> int:
    """Conservative character-based fallback when a provider omits usage metadata."""
    return max(1, (len(text) + 3) // 4)

def _estimate_failed_input_tokens(text: str) -> int:
    # Reserve for provider message framing when actual usage is unavailable.
    return len(text.encode('utf-8')) + 32

def _failure_reason(error: Exception) -> str:
    if isinstance(error, ProviderError):
        return error.category
    if isinstance(error, (httpx.TimeoutException, asyncio.TimeoutError, TimeoutError)):
        return 'timeout'
    if isinstance(error, httpx.RequestError):
        return 'network_error'
    if isinstance(error, httpx.HTTPStatusError):
        return _http_provider_error('Provider', error.response.status_code).category
    return type(error).__name__

class LLMGateway:
    def _db_configuration(self, db=None):
        if db is None:
            return None
        from app.models.entities import AIProviderConfiguration
        return db.get(AIProviderConfiguration, 1)

    def available(self, db=None):
        config = self._db_configuration(db)
        if config:
            validate_provider_model(config.provider, config.model)
        a = []
        for provider in FALLBACK_ORDER:
            if not getattr(settings, f'{provider}_api_key').strip():
                continue
            model = (
                config.model
                if config and provider == config.provider
                else getattr(settings, f'{provider}_model')
            )
            if model in SUPPORTED_MODELS[provider]:
                a.append((provider, model))
        return a

    def routing_config(self, db=None):
        config = self._db_configuration(db)
        if config:
            validate_provider_model(config.provider, config.model)
            if config.routing_mode not in {'manual', 'automatic'}:
                raise ProviderError(f'Unsupported AI routing mode: {config.routing_mode}.')
            return config.routing_mode, config.provider, config.model
        provider = settings.ai_provider
        model = getattr(settings, f'{provider}_model')
        return settings.ai_routing_mode, provider, model

    def _preference_order(self, text:str, task:str='extract', db=None):
        choices = self.available(db)
        mode, preferred_provider, preferred_model = self.routing_config(db)
        validate_provider_model(preferred_provider, preferred_model)
        if mode == 'manual':
            if not getattr(settings, f'{preferred_provider}_api_key').strip():
                raise ProviderError(f'Selected provider {preferred_provider} is not configured with backend credentials.')
            if (preferred_provider, preferred_model) not in choices:
                raise ProviderError(f'Selected model {preferred_provider}/{preferred_model} is unavailable or unsupported.')
            return [(preferred_provider, preferred_model)]
        if not choices:
            raise ProviderError('No supported AI provider with backend credentials is configured.')
        preferred = [preferred_provider] + [provider for provider in FALLBACK_ORDER if provider != preferred_provider]
        ordered = [item for provider in preferred for item in choices if item[0] == provider]
        return ordered

    def route(self, text:str, task:str='extract', max_tokens:int|None=None, db=None):
        ordered=self._preference_order(text,task,db)
        if not ordered:
            raise ProviderError(f'No configured provider is available for {task}.')
        selected=ordered[0]
        return selected, f'{selected[0]} selected by configured {task} provider order'

    async def _call(self, provider:str, model:str, system:str, user:str, max_tokens:int) -> LLMResult:
        validate_provider_model(provider, model)
        start=time.perf_counter()
        if provider in ('groq','openrouter'):
            if provider == 'groq':
                key, base_url = settings.groq_api_key.strip(), GROQ_BASE_URL
            else:
                key, base_url = settings.openrouter_api_key.strip(), OPENROUTER_BASE_URL
            request_options={
                'model':model,
                'messages':[{'role':'system','content':system},{'role':'user','content':user}],
                'temperature':0.1,
                'top_p':0.9,
                'response_format':{'type':'json_object'},
                'stream':False,
            }
            if provider == 'openrouter':
                request_options['provider'] = {
                    'only': [OPENROUTER_PROVIDER],
                    'allow_fallbacks': False,
                    'require_parameters': True,
                }
            if provider == 'groq' and model.startswith('openai/gpt-oss'):
                # Groq documents reasoning_format=hidden for JSON-only GPT-OSS output.
                request_options['max_completion_tokens']=max_tokens
                request_options['reasoning_format']='hidden'
            else:
                request_options['max_tokens']=max_tokens
            try:
                async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
                    response = await client.post(
                        f'{base_url}/chat/completions',
                        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                        json=request_options,
                    )
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError(f'{provider} request timed out.') from exc
            except httpx.RequestError as exc:
                raise ProviderNetworkError(f'{provider} network request failed.') from exc
            if response.is_error:
                raise _http_provider_error(provider, response.status_code)
            try:
                payload=response.json()
            except ValueError as exc:
                raise ProviderResponseError(f'{provider} returned invalid JSON.') from exc
            if not isinstance(payload, dict):
                raise ProviderResponseError(f'{provider} returned an invalid response object.')
            choices=payload.get('choices') or []
            message=choices[0].get('message') if choices else None
            output=message.get('content') if isinstance(message, dict) else None
            if not isinstance(output, str) or not output.strip():
                raise ProviderResponseError(f'{provider} returned an empty response.')
            usage=payload.get('usage') or {}
            if not isinstance(usage, dict):
                usage={}
            prompt='\n'.join((system,user))
            input_count=_usage_count(usage.get('prompt_tokens'))
            output_count=_usage_count(usage.get('completion_tokens'))
            has_input=input_count is not None
            has_output=output_count is not None
            input_tokens=input_count if has_input else _estimate_tokens(prompt)
            output_tokens=output_count if has_output else _estimate_tokens(output)
            return LLMResult(provider,model,output,input_tokens,output_tokens,int((time.perf_counter()-start)*1000),not (has_input and has_output))
        if provider=='gemini':
            client=genai.Client(api_key=settings.gemini_api_key)
            prompt=system+'\nReturn valid JSON only.\n'+user
            try:
                res=await asyncio.wait_for(
                    asyncio.to_thread(
                        client.models.generate_content,
                        model=model,
                        contents=prompt,
                        config={
                            'temperature':0.1,
                            'top_p':0.9,
                            'max_output_tokens':max_tokens,
                            'response_mime_type':'application/json',
                        },
                    ),
                    timeout=settings.ai_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                raise ProviderTimeoutError('gemini request timed out.') from exc
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError('gemini request timed out.') from exc
            except httpx.RequestError as exc:
                raise ProviderNetworkError('gemini network request failed.') from exc
            except genai_errors.APIError as exc:
                status_code = getattr(exc, 'code', None)
                if not isinstance(status_code, int):
                    status_code = {
                        'UNAUTHENTICATED': 401,
                        'PERMISSION_DENIED': 403,
                        'NOT_FOUND': 404,
                        'RESOURCE_EXHAUSTED': 429,
                    }.get(getattr(exc, 'status', None))
                if status_code is not None:
                    raise _http_provider_error('gemini', status_code) from exc
                raise ProviderError(
                    'gemini provider returned an API error.',
                    category='provider_api_error',
                ) from exc
            except OSError as exc:
                raise ProviderNetworkError('gemini network request failed.') from exc
            usage=getattr(res,'usage_metadata',None)
            try:
                output=res.text
            except (AttributeError, ValueError) as exc:
                raise ProviderResponseError('gemini returned an invalid response.') from exc
            if not isinstance(output, str) or not output.strip():
                raise ProviderResponseError('gemini returned an empty response.')
            input_count=_usage_count(getattr(usage,'prompt_token_count',None))
            output_count=_usage_count(getattr(usage,'candidates_token_count',None))
            has_input=input_count is not None
            has_output=output_count is not None
            return LLMResult(provider,model,output,input_count if has_input else _estimate_tokens(system+'\n'+prompt),output_count if has_output else _estimate_tokens(output),int((time.perf_counter()-start)*1000),not (has_input and has_output))
        raise ProviderError('Unsupported provider')

    async def generate(
        self,
        system: str,
        user: str,
        task: str = 'extract',
        max_tokens: int | None = None,
        exclude_provider: str | list[str] | None = None,
        on_attempt: Callable[[str, str, int, int], str | None] | None = None,
        on_failure: Callable[[str, str, str, str, int], None] | None = None,
        db=None,
    ):
        if on_attempt is None or on_failure is None:
            raise ProviderError('Provider-attempt accounting is required; no provider request was made.')
        request_text=system+'\n'+user
        token_limit=max_tokens or settings.ai_max_output_tokens
        errors=[]; failed_providers=[]
        excluded=set(exclude_provider if isinstance(exclude_provider,list) else [exclude_provider] if exclude_provider else [])
        mode, preferred_provider, _ = self.routing_config(db)
        ordered = self._preference_order(request_text, task, db)
        choices = [item for item in ordered if item[0] not in excluded]
        if not choices:
            if task == 'verify' and mode == 'manual' and preferred_provider in excluded:
                raise ProviderError(
                    f'Manual routing selected {preferred_provider}, which was already used for extraction. '
                    'Independent verification requires a different provider; select automatic routing or configure a separate verification policy.'
                )
            if task == 'verify':
                raise ProviderError('No independent provider is configured for verification; verification cannot reuse an extraction provider.')
            raise ProviderError(f'No configured provider is available for {task}.')
        selected=choices[0]
        reason=f'{selected[0]} selected by configured {task} provider order'
        retries=min(max(settings.ai_max_retries,0),1)
        estimated_input_tokens=_estimate_failed_input_tokens(request_text)
        for provider,model in choices:
            for attempt in range(retries+1):
                attempt_id=on_attempt(provider,model,estimated_input_tokens,token_limit)
                if not attempt_id:
                    raise ProviderError(f'Could not reserve a model-run record for {provider}/{model}; no provider request was made.')
                start=time.perf_counter()
                try:
                    result=await self._call(provider,model,system,user,token_limit)
                    result.attempt_id=attempt_id
                    if (provider,model)==selected:
                        return result, reason
                    return result, f"Fallback used after failures from: {', '.join(dict.fromkeys(failed_providers))}; selected {provider}"
                except ProviderError as e:
                    failed_providers.append(provider)
                    failure_reason=_failure_reason(e)
                    errors.append(f'{provider}/{model}: {failure_reason}')
                    on_failure(attempt_id,provider,model,failure_reason,int((time.perf_counter()-start)*1000))
                    no_retry = isinstance(
                        e,
                        (
                            ProviderAuthenticationError,
                            ProviderPermissionError,
                            ProviderModelUnavailableError,
                            ProviderRateLimitError,
                        ),
                    )
                    if attempt < retries and not no_retry:
                        await asyncio.sleep(0.6*(attempt+1))
                        continue
                    break
        raise ProviderError('All configured providers failed. '+' | '.join(errors))
