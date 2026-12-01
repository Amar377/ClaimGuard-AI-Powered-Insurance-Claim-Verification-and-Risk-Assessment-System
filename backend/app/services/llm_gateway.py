import time, asyncio
from dataclasses import dataclass
from typing import Callable
import httpx
from google import genai
from app.core.config import settings

OPENROUTER_BASE_URL = 'https://openrouter.ai/api/v1'
OPENROUTER_PROVIDER = 'coreweave'
GROQ_BASE_URL = 'https://api.groq.com/openai/v1'

@dataclass
class LLMResult:
    provider:str; model:str; text:str; input_tokens:int=0; output_tokens:int=0; latency_ms:int=0; usage_estimated:bool=False; attempt_id:str|None=None

class ProviderError(Exception): pass

class ProviderRateLimitError(ProviderError): pass

def _estimate_tokens(text: str) -> int:
    """Conservative character-based fallback when a provider omits usage metadata."""
    return max(1, (len(text) + 3) // 4)

def _estimate_failed_input_tokens(text: str) -> int:
    # Reserve for provider message framing when actual usage is unavailable.
    return len(text.encode('utf-8')) + 32

def _failure_reason(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f'HTTP {error.response.status_code}'
    if isinstance(error, ProviderError):
        return str(error)
    return type(error).__name__

class LLMGateway:
    def available(self):
        a=[]
        if settings.groq_api_key: a.append(('groq',settings.groq_model))
        if settings.gemini_api_key: a.append(('gemini',settings.gemini_model))
        if settings.openrouter_api_key: a.append(('openrouter',settings.openrouter_model))
        return a

    def _preference_order(self, text:str, task:str='extract'):
        choices=self.available()
        if not choices: raise ProviderError('No LLM provider is configured.')
        preferred=['groq','gemini','openrouter']
        return [item for provider in preferred for item in choices if item[0]==provider]

    def route(self, text:str, task:str='extract', max_tokens:int|None=None):
        ordered=self._preference_order(text,task)
        selected=ordered[0]
        return selected, f'{selected[0]} selected by configured {task} provider order'

    async def _call(self, provider:str, model:str, system:str, user:str, max_tokens:int) -> LLMResult:
        start=time.perf_counter()
        if provider in ('groq','openrouter'):
            if provider == 'groq':
                key, base_url = settings.groq_api_key, GROQ_BASE_URL
            else:
                key, base_url = settings.openrouter_api_key, OPENROUTER_BASE_URL
            request_options={
                'model':model,
                'messages':[{'role':'system','content':system},{'role':'user','content':user}],
                'temperature':0.1,
                'top_p':0.9,
                'response_format':{'type':'json_object'},
            }
            if provider == 'openrouter':
                request_options['provider'] = {
                    'only': [OPENROUTER_PROVIDER],
                    'allow_fallbacks': False,
                    'require_parameters': True,
                }
            if provider == 'groq' and model.startswith('openai/gpt-oss'):
                # Groq GPT-OSS requires explicit reasoning_format with JSON mode.
                request_options['max_completion_tokens']=max_tokens
                request_options['reasoning_format']='hidden'
            else:
                request_options['max_tokens']=max_tokens
            async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
                response = await client.post(
                    f'{base_url}/chat/completions',
                    headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                    json=request_options,
                )
            if response.status_code == 429:
                raise ProviderRateLimitError(f'{provider} returned HTTP 429.')
            response.raise_for_status()
            payload=response.json()
            choices=payload.get('choices') or []
            message=choices[0].get('message') if choices else None
            output=message.get('content') if isinstance(message, dict) else None
            if not isinstance(output, str) or not output.strip():
                raise ProviderError(f'{provider} returned an empty response.')
            usage=payload.get('usage') or {}
            prompt='\n'.join((system,user))
            input_count=usage.get('prompt_tokens')
            output_count=usage.get('completion_tokens')
            has_input=input_count is not None
            has_output=output_count is not None
            input_tokens=input_count if has_input else _estimate_tokens(prompt)
            output_tokens=output_count if has_output else _estimate_tokens(output)
            return LLMResult(provider,model,output,input_tokens,output_tokens,int((time.perf_counter()-start)*1000),not (has_input and has_output))
        if provider=='gemini':
            client=genai.Client(api_key=settings.gemini_api_key)
            prompt=system+'\nReturn valid JSON only.\n'+user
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
            usage=getattr(res,'usage_metadata',None)
            output=res.text
            if not isinstance(output, str) or not output.strip():
                raise ProviderError('gemini returned an empty response.')
            input_count=getattr(usage,'prompt_token_count',None)
            output_count=getattr(usage,'candidates_token_count',None)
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
    ):
        if on_attempt is None or on_failure is None:
            raise ProviderError('Provider-attempt accounting is required; no provider request was made.')
        request_text=system+'\n'+user
        token_limit=max_tokens or settings.ai_max_output_tokens
        errors=[]; failed_providers=[]
        excluded=set(exclude_provider if isinstance(exclude_provider,list) else [exclude_provider] if exclude_provider else [])
        choices=[x for x in self._preference_order(request_text,task) if x[0] not in excluded]
        if not choices: raise ProviderError('No independent provider is configured for verification.')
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
                except Exception as e:
                    failed_providers.append(provider)
                    failure_reason=_failure_reason(e)
                    errors.append(f'{provider}/{model}: {failure_reason}')
                    on_failure(attempt_id,provider,model,failure_reason,int((time.perf_counter()-start)*1000))
                    is_rate_limited=isinstance(e, ProviderRateLimitError) or type(e).__name__ in {'RateLimitError','ResourceExhausted'}
                    if attempt < retries and not is_rate_limited:
                        await asyncio.sleep(0.6*(attempt+1))
                        continue
                    break
        raise ProviderError('All configured providers failed. '+' | '.join(errors))
