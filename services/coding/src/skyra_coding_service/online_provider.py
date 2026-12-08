"""Online completion adapters (Gemini, Groq, NVIDIA). Pinned endpoints, single attempt."""
import json
import os
import re
import urllib.request
import urllib.error
from .model_catalog import NoRedirect
from .responses import IncompleteResponse

# Transport capability verified by synthetic normal-chat calls on 2026-10-30.
# This is not a coding-quality rating, and discovery never enables other models.
NVIDIA_SCHEMA_MODELS=frozenset({'nvidia/nemotron-3-ultra-550b-a55b'})


class NvidiaHTTPFailure(RuntimeError):
    def __init__(self,status):
        self.status_code=status
        super().__init__(f'NVIDIA provider HTTP {status}')


class NvidiaStructuredRequestRejected(NvidiaHTTPFailure):
    """NVIDIA rejected a structured or line-anchored request."""


class NvidiaProvider:
    def __init__(self,provider,model,api_key,*,timeout=90,max_output_tokens=4096,force_official_endpoint=True,structured_output=False):
        if (provider!='nvidia' or not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9._/-]{1,128}',model)
            or not isinstance(api_key,str) or not 20<=len(api_key)<=1024 or any(c.isspace() for c in api_key)
            or type(timeout) is not int or not 1<=timeout<=120
            or type(max_output_tokens) is not int or not 256<=max_output_tokens<=8192
            or force_official_endpoint is not True or type(structured_output) is not bool):raise ValueError('Invalid NVIDIA configuration')
        self.provider,self.model,self._key=provider,model,api_key
        self.timeout,self.max_output_tokens=timeout,max_output_tokens
        self.thinking_level=None
        self.structured_output=structured_output

    def complete(self,system,context,schema):
        from .responses import IncompleteResponse
        payload={'model':self.model,'messages':[
            {'role':'system','content':system+'\nReturn only JSON matching this schema:\n'+json.dumps(schema,allow_nan=False)},
            {'role':'user','content':context}],
            'max_tokens':self.max_output_tokens,'stream':False}
        patch_fields = schema.get('properties', {}).get('patches', {}).get('items', {}).get('properties', {})
        line_anchored = 'start_line' in patch_fields
        use_structured_output = self.structured_output and not line_anchored
        if use_structured_output:
            payload['response_format']={'type':'json_schema','json_schema':{'name':'skyra_decision','schema':schema}}
        request=urllib.request.Request('https://integrate.api.nvidia.com/v1/chat/completions',
            data=json.dumps(payload,allow_nan=False).encode(),method='POST',
            headers={'Authorization':'Bearer '+self._key,'Content-Type':'application/json','Accept':'application/json'})
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        try:
            with opener.open(request,timeout=self.timeout) as response:raw=response.read(2_000_001)
            if len(raw)>2_000_000:raise ValueError('Response too large')
            data=json.loads(raw)
            usage=data.get('usage') or {}
            counts={key:usage[name] for key,name in [('input_tokens','prompt_tokens'),('output_tokens','completion_tokens'),('total_tokens','total_tokens')]
                    if type(usage.get(name)) is int and 0<=usage[name]<=1_000_000_000}
            choices=data.get('choices')
            if not isinstance(choices,list) or len(choices)!=1:raise ValueError('Invalid completion')
            choice=choices[0]
            if choice.get('finish_reason')!='stop':raise IncompleteResponse(output_limited=choice.get('finish_reason')=='length',usage=counts)
            content=choice.get('message',{}).get('content')
            if not isinstance(content,str) or not content.strip():raise ValueError('No final content')
            # Private reasoning fields are deliberately not returned or persisted.
            return content,counts
        except IncompleteResponse:raise
        except urllib.error.HTTPError as error:
            if error.code == 400 and (use_structured_output or line_anchored):
                raise NvidiaStructuredRequestRejected(error.code) from None
            raise NvidiaHTTPFailure(error.code) from None
        except TimeoutError:raise TimeoutError('NVIDIA request timed out') from None
        except urllib.error.URLError as error:
            if isinstance(error.reason,TimeoutError):raise TimeoutError('NVIDIA request timed out') from None
            raise ConnectionError('NVIDIA connection unavailable') from None
        except Exception:raise RuntimeError('NVIDIA completion unavailable; no automatic retry') from None


class OnlineProvider:
    def __init__(self, provider, model, api_key, *, timeout=45, max_output_tokens=4096, thinking_level=None, force_official_endpoint=False):
        if (provider not in {'gemini', 'groq'} or not isinstance(model, str)
                or not re.fullmatch(r'[A-Za-z0-9._/-]{1,128}', model)
                or not isinstance(api_key, str) or not api_key.strip()
                or type(timeout) is not int or not 1 <= timeout <= 120
                or type(max_output_tokens) is not int
                or not 256 <= max_output_tokens <= (32768 if provider == 'gemini' else 8192)):
            raise ValueError('Invalid provider configuration')
        if thinking_level is not None and (not isinstance(thinking_level, str) or provider != 'gemini'
                or model != 'gemini-3.5-flash-lite'
                or thinking_level not in {'minimal', 'low', 'medium', 'high'}):
            raise ValueError('Unsupported explicit thinking configuration')
        if type(force_official_endpoint) is not bool:
            raise ValueError('Invalid endpoint policy')
        self.force_official_endpoint = force_official_endpoint
        self.provider, self.model, self._key = provider, model, api_key
        self.timeout, self.max_output_tokens = timeout, max_output_tokens
        self.thinking_level = thinking_level

    def complete(self, system, context, schema):
        if self.provider == 'gemini':
            from google import genai
            from google.genai import types
            options = {} if self.thinking_level is None else {
                'thinking_config': types.ThinkingConfig(thinking_level=self.thinking_level, include_thoughts=False)}
            with genai.Client(api_key=self._key, vertexai=False,
                    http_options=types.HttpOptions(timeout=self.timeout * 1000,
                        **({'base_url': 'https://generativelanguage.googleapis.com'} if self.force_official_endpoint else {}),
                        retry_options=types.HttpRetryOptions(attempts=1))) as client:
                response = client.models.generate_content(model=self.model, contents=context,
                    config=types.GenerateContentConfig(system_instruction=system,
                        response_mime_type='application/json', response_json_schema=schema,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        max_output_tokens=self.max_output_tokens, **options))
                candidates = response.candidates or []
                usage = response.usage_metadata
                counts = {k: v for k, v in {
                    'input_tokens': getattr(usage, 'prompt_token_count', None),
                    'output_tokens': getattr(usage, 'candidates_token_count', None),
                    'total_tokens': getattr(usage, 'total_token_count', None),
                    **({'reasoning_tokens': getattr(usage, 'thoughts_token_count', None)} if self.thinking_level else {})
                    }.items() if v is not None}
                reason = str(candidates[0].finish_reason).split('.')[-1] if len(candidates) == 1 else None
                if reason != 'STOP':
                    raise IncompleteResponse(output_limited=reason == 'MAX_TOKENS', usage=counts)
                return response.text, counts
        from groq import Groq
        # JSON object mode does not transmit a schema as Gemini does. Include the
        # actual host-owned shape so the model is not asked to follow an absent schema.
        output_system = system + '\nRequired output JSON Schema:\n' + json.dumps(
            schema, separators=(',', ':'), allow_nan=False)
        patch_fields = schema.get('properties', {}).get('patches', {}).get('items', {}).get('properties', {})
        # The host validates line anchors and JSON locally. Groq JSON mode can
        # reject a generated line-anchored patch before that validation runs.
        output_format = {} if 'start_line' in patch_fields else {'response_format': {'type': 'json_object'}}
        reasoning = {}
        if 'start_line' in patch_fields and self.model in {'openai/gpt-oss-20b', 'openai/gpt-oss-120b'}:
            reasoning = {'reasoning_effort': 'low', 'include_reasoning': False}
        if self.force_official_endpoint and os.environ.get('GROQ_CUSTOM_HEADERS'):
            raise ValueError('Custom environment headers are not permitted for a pinned provider')
        with Groq(api_key=self._key, timeout=self.timeout, max_retries=0,
                  **({'base_url': 'https://api.groq.com'} if self.force_official_endpoint else {})) as client:
            response = client.chat.completions.create(model=self.model,
                messages=[{'role': 'system', 'content': output_system}, {'role': 'user', 'content': context}],
                **output_format, **reasoning, max_completion_tokens=self.max_output_tokens,
                temperature=0,
                stream=False)
            usage = response.usage
            counts = {k: v for k, v in {
                'input_tokens': getattr(usage, 'prompt_tokens', None),
                'output_tokens': getattr(usage, 'completion_tokens', None),
                'total_tokens': getattr(usage, 'total_tokens', None)}.items() if v is not None}
            reason = response.choices[0].finish_reason if len(response.choices) == 1 else None
            if reason != 'stop':
                raise IncompleteResponse(output_limited=reason == 'length', usage=counts)
            return response.choices[0].message.content, counts


def generation_settings(provider):
    level = getattr(provider, 'thinking_level', None)
    return {'thinking_level': level} if level is not None else None


def create_online_provider(provider, *args, **settings):
    if provider == 'nvidia':
        model = args[0] if args else settings.get('model')
        settings.setdefault('structured_output', model in NVIDIA_SCHEMA_MODELS)
        return NvidiaProvider(provider, *args, **settings)
    if provider in {'gemini', 'groq'}:
        return OnlineProvider(provider, *args, **settings)
    raise ValueError(f'Unsupported provider: {provider}')
