import 'server-only';
import {
 chunkModelFailoverBatches,
 MODEL_ID_PATTERN,
 sanitizeAssistantText,
} from '../openrouter-free-utils';
import {database} from './db';
import {eligibleModelChain} from './openrouter-fallbacks';

export type AiMessage={role:'system'|'user'|'assistant';content:string};
export type AiResponse={
 text:string;
 modelUsed:string|null;
 freeFallbacksOffered:number;
};

let fallbackCache:{value:boolean;expires:number}|null=null;

async function fallbackEnabled():Promise<boolean>{
 if(fallbackCache&&fallbackCache.expires>Date.now())return fallbackCache.value;
 const r=await database().query<{value:boolean}>(`
  select value from vachaspati_private.vachaspati_platform_settings
  where key='openrouter_free_fallbacks_enabled' limit 1`);
 const val=r.rows[0]?.value!==false;
 fallbackCache={value:val,expires:Date.now()+60_000};
 return val;
}

async function requestBatch(
 apiKey:string,
 batch:string[],
 messages:AiMessage[],
 timeoutMs:number
):Promise<{text:string;modelUsed:string|null}>{
 const controller=new AbortController();
 const timer=setTimeout(()=>controller.abort(),timeoutMs);
 try{
  const res=await fetch('https://openrouter.ai/api/v1/chat/completions',{
   method:'POST',
   signal:controller.signal,
   headers:{
    'Content-Type':'application/json',
    Authorization:'Bearer '+apiKey,
    'HTTP-Referer':process.env.APP_ORIGIN||'https://localhost',
    'X-Title':'Vachaspati AI',
   },
   body:JSON.stringify({
    ...(batch.length>1?{models:batch}:{model:batch[0]}),
    max_tokens:1024,
    temperature:0.2,
    top_p:0.9,
    stream:false,
    messages,
   }),
   cache:'no-store',
  });
  if(!res.ok)throw new Error('OPENROUTER_'+res.status);
  const body=(await res.json()) as {
   model?:unknown;
   choices?:Array<{message?:{content?:unknown}}>;
  };
  const rawContent=body.choices?.[0]?.message?.content;
  const answer=sanitizeAssistantText(typeof rawContent==='string'?rawContent:'');
  if(!answer)throw new Error('OPENROUTER_EMPTY');
  return {
   text:answer.slice(0,6000),
   modelUsed:typeof body.model==='string'?body.model:null,
  };
 }finally{
  clearTimeout(timer);
 }
}

export async function generateReply(model:string,messages:AiMessage[]):Promise<AiResponse>{
 const apiKey=process.env.OPENROUTER_API_KEY;
 if(!apiKey)throw new Error('OPENROUTER_NOT_CONFIGURED');
 if(model.length>140||!MODEL_ID_PATTERN.test(model))throw new Error('INVALID_MODEL');

 let models=[model];
 try{
  if(await fallbackEnabled())models=await eligibleModelChain(model);
 }catch{
  // If neither live catalog nor recently verified free rows exist, stay strictly on primary.
  console.warn('OpenRouter free fallback catalog unavailable; using selected primary only');
 }

 const batches=chunkModelFailoverBatches(models,3,12);
 const deadline=Date.now()+45_000;
 let lastError:unknown=new Error('OPENROUTER_UNAVAILABLE');

 for(let i=0;i<batches.length;i++){
  const remaining=deadline-Date.now();
  if(remaining<2500)break;
  const isLastBatch=i===batches.length-1;
  const perAttemptMs=isLastBatch?remaining:Math.min(18_000,remaining);
  try{
   const result=await requestBatch(apiKey,batches[i],messages,perAttemptMs);
   return {
    text:result.text,
    modelUsed:result.modelUsed,
    freeFallbacksOffered:Math.max(0,models.length-1),
   };
  }catch(err){
   lastError=err;
  }
 }

 throw lastError;
}
