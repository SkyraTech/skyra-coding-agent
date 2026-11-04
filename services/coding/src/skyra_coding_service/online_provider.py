"""NVIDIA text completion adapter. Pinned endpoint, one attempt, no remote tools."""
import json
import re
import urllib.request
import urllib.error
from .model_catalog import NoRedirect

# Transport capability verified by synthetic normal-chat calls on 2026-10-30.
# This is not a coding-quality rating, and discovery never enables other models.
NVIDIA_SCHEMA_MODELS=frozenset({'nvidia/nemotron-3-ultra-550b-a55b'})


class NvidiaHTTPFailure(RuntimeError):
    def __init__(self,status):
        self.status_code=status
        super().__init__(f'NVIDIA provider HTTP {status}')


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
        from jarvis_runtime.responses import IncompleteResponse
        payload={'model':self.model,'messages':[
            {'role':'system','content':system+'\nReturn only JSON matching this schema:\n'+json.dumps(schema,allow_nan=False)},
            {'role':'user','content':context}],
            'max_tokens':self.max_output_tokens,'stream':False}
        if self.structured_output:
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
        except urllib.error.HTTPError as error:raise NvidiaHTTPFailure(error.code) from None
        except TimeoutError:raise TimeoutError('NVIDIA request timed out') from None
        except urllib.error.URLError as error:
            if isinstance(error.reason,TimeoutError):raise TimeoutError('NVIDIA request timed out') from None
            raise ConnectionError('NVIDIA connection unavailable') from None
        except Exception:raise RuntimeError('NVIDIA completion unavailable; no automatic retry') from None


def create_online_provider(provider,*args,**settings):
    if provider=='nvidia':
        model=args[0] if args else settings.get('model')
        settings.setdefault('structured_output',model in NVIDIA_SCHEMA_MODELS)
        return NvidiaProvider(provider,*args,**settings)
    from jarvis_runtime.providers import OnlineProvider
    return OnlineProvider(provider,*args,**settings)
