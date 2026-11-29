import 'server-only';
import {database} from './db';
import {
 arrangeFallbacks,
 extractFreeTextModels,
 type FreeTextModel,
 type FallbackPreference
} from '../openrouter-free-utils';

const S='vachaspati_private';

export async function liveFreeModels(forceFresh=false):Promise<FreeTextModel[]>{
 const url='https://openrouter.ai/api/v1/models';
 const controller=new AbortController();
 const timer=setTimeout(()=>controller.abort(),9000);
 try{
  const response=await fetch(url,{
   signal:controller.signal,
   ...(forceFresh?{cache:'no-store' as const}:{next:{revalidate:180}}),
  });
  if(!response.ok)throw new Error('OPENROUTER_CATALOG_'+response.status);
  const body:unknown=await response.json();
  if(!body||typeof body!=='object'||!('data' in body))throw new Error('OPENROUTER_CATALOG_INVALID');
  const models=extractFreeTextModels((body as {data:unknown}).data);
  if(models.length===0)throw new Error('OPENROUTER_CATALOG_NO_ELIGIBLE_MODELS');
  return models;
 }finally{clearTimeout(timer);}
}

let prefsCache:{rows:FallbackPreference[];expires:number}|null=null;

export function clearFallbackPrefsCache(){
 prefsCache=null;
}

export async function fallbackPreferences():Promise<FallbackPreference[]>{
 if(prefsCache&&prefsCache.expires>Date.now())return prefsCache.rows;
 try{
  const r=await database().query<FallbackPreference>(`select model_id,enabled,priority
    from ${S}.vachaspati_openrouter_fallbacks order by priority,model_id`);
  prefsCache={rows:r.rows,expires:Date.now()+60_000};
  return r.rows;
 }catch(e){
  if((e as {code?:string}).code==='42P01'){
   prefsCache={rows:[],expires:Date.now()+60_000};
   return [];
  }
  throw e;
 }
}

async function verifiedDbFreeModels():Promise<FreeTextModel[]>{
 try{
  const r=await database().query<{model_id:string;name:string;context_length:number}>(`
   select model_id,name,context_length
   from ${S}.vachaspati_openrouter_fallbacks
   where enabled=true
     and catalog_available=true
     and prompt_price=0
     and completion_price=0
     and context_length>=8192
     and (model_id like '%:free' or model_id='openrouter/free')
     and last_verified_at>now()-interval '24 hours'
   order by priority,model_id`);
  return r.rows.map(row=>({id:row.model_id,name:row.name,context_length:row.context_length}));
 }catch{
  return [];
 }
}

export async function eligibleModelChain(primary:string):Promise<string[]>{
 const prefsPromise=fallbackPreferences();
 try{
  const [catalog,prefs]=await Promise.all([liveFreeModels(false),prefsPromise]);
  return arrangeFallbacks(primary,catalog,prefs);
 }catch(err){
  const [recentCatalog,prefs]=await Promise.all([verifiedDbFreeModels(),prefsPromise]);
  if(recentCatalog.length>0){
   return arrangeFallbacks(primary,recentCatalog,prefs);
  }
  throw err;
 }
}

export async function syncFreeFallbackRegistry():Promise<{models:number;nowUnavailable:number}>{
 const models=await liveFreeModels(true);
 const client=await database().connect();
 try{
  await client.query('begin');
  await client.query(`update ${S}.vachaspati_openrouter_fallbacks
    set catalog_available=false,updated_at=now()`);
  for(let i=0;i<models.length;i++){
   const model=models[i];
   // A real-time check has established text input/output and zero fees.
   const rank=model.id==='openrouter/free'?99999:500+i;
   await client.query(`insert into ${S}.vachaspati_openrouter_fallbacks
     (model_id,name,priority,enabled,catalog_available,context_length,prompt_price,completion_price,last_verified_at)
     values($1,$2,$3,true,true,$4,0,0,now())
     on conflict(model_id) do update set
       name=excluded.name,catalog_available=true,context_length=excluded.context_length,
       prompt_price=0,completion_price=0,last_verified_at=now(),updated_at=now()`,
     [model.id,model.name,rank,model.context_length]);
  }
  const r=await client.query<{count:string}>(`select count(*)::text as count
    from ${S}.vachaspati_openrouter_fallbacks where catalog_available=false`);
  await client.query('commit');
  clearFallbackPrefsCache();
  return {models:models.length,nowUnavailable:Number(r.rows[0].count)};
 }catch(e){await client.query('rollback');throw e;}finally{client.release();}
}
