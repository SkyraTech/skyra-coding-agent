import {ModelBindingClient,bindingInput} from '../../../packages/client/src/modelBindings';
import type {Model} from '../../../packages/client/src/models';
import {transport} from './transport';

/** Reuses the existing protected-key binding journal. Creates no execution grant or task. */
export async function prepareModel(project:string,model:Model):Promise<string>{
  if(!navigator.locks)throw new Error('Model setup requires Windows WebView2 Web Locks support.');
  const key='skyra.code.model-binding-intent.v1.'+project;
  return navigator.locks.request(key,async()=>{
    const client=new ModelBindingClient(transport);
    const [bindings,status]=await Promise.all([client.list(project),transport.get('/v1/provider-credentials')]);
    const existing=bindings.find(b=>b.model_id===model.model_id&&b.is_enabled);
    if(existing)return existing.runtime_provider;
    const slots=(status as {credentials:{provider_id:string;key_slot:string;is_enabled:boolean}[]}).credentials;
    if(!Array.isArray(slots))throw new Error('Protected provider key status unavailable.');
    const primary:Record<string,string>={gemini:'GEMINI_API_KEY_1',groq:'GROQ_API_KEY_1',nvidia:'NVIDIA_API_KEY_1'};
    const slot=slots.find(s=>s.provider_id===model.provider_id&&s.is_enabled&&s.key_slot===primary[model.provider_code]);
    if(!slot)throw new Error('Connect this model’s primary protected key in Settings first.');
    const saved=localStorage.getItem(key);
    const body=saved?bindingInput(JSON.parse(saved)):bindingInput({model_id:model.model_id,key_slot:slot.key_slot,max_output_tokens:Math.min(4096,model.output_token_limit||4096),timeout_seconds:90,request_id:crypto.randomUUID()});
    if(body.model_id!==model.model_id)throw new Error('Reconcile the saved model setup in Settings before selecting another model.');
    localStorage.setItem(key,JSON.stringify(body));
    const binding=await client.create(project,body);
    if(binding.model_code!==model.model_code||binding.provider_code!==model.provider_code)throw new Error('Model setup returned a different provider or model. Preserve the request and reconcile in Settings.');
    localStorage.removeItem(key);
    return binding.runtime_provider;
  });
}
