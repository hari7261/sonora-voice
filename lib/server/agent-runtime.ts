import 'server-only';
import {randomBytes} from 'node:crypto';
import {
 buildAgentSystemPrompt,
 isOpenRouterModelId,
 normalizeChatHistory,
} from '../openrouter-free-utils';
import {database} from './db';
import {sha256} from './credentials';
import {defaultAgentModel,hostAllowed} from './platform';
import {generateReply,AiMessage} from './openrouter';
import {flag} from './admin';
import {reserveCredits,finishUsage} from './credits';

const S='vachaspati_private';
type RuntimeAgent={
 id:string;
 account_id:string;
 name:string;
 avatar_emoji?:string;
 instructions:string;
 greeting:string;
 llm_model:string|null;
 status:string;
 language_code:string;
 voice_id:string|null;
 accent_color:string;
 interaction_mode:string;
};

export async function publicAgent(agentId:string,origin:string){
 const r=await database().query<RuntimeAgent & {domains:string[]}>(`
  select a.id,a.account_id,a.name,a.avatar_emoji,a.instructions,a.greeting,a.llm_model,a.status,a.language_code,a.voice_id,
   a.accent_color,a.interaction_mode,
   array(select domain from ${S}.vachaspati_agent_domains where agent_id=a.id) as domains
  from ${S}.vachaspati_agents a where a.id=$1 and a.status='active' limit 1`,[agentId]);
 const agent=r.rows[0];
 return agent&&hostAllowed(origin,agent.domains)?agent:null;
}

async function conversation(agentId:string,sessionToken:string|undefined){
 if(sessionToken){
  if(!/^[A-Za-z0-9_-]{43}$/.test(sessionToken))throw new Error('INVALID_SESSION');
  const r=await database().query<{id:string}>(`select id from ${S}.vachaspati_conversations
   where agent_id=$1 and session_token_hash=$2 and ended_at is null`,[agentId,sha256(sessionToken)]);
  if(!r.rows[0])throw new Error('INVALID_SESSION');
  return {id:r.rows[0].id,sessionToken};
 }
 const token=randomBytes(32).toString('base64url');
 const r=await database().query<{id:string}>(`insert into ${S}.vachaspati_conversations(agent_id,session_token_hash)
 values($1,$2) returning id`,[agentId,sha256(token)]);
 return {id:r.rows[0].id,sessionToken:token};
}

let hasProviderModelCol=true;

export async function agentChat(agent:RuntimeAgent,text:string,token?:string){
 const resolvedModel=agent.llm_model&&isOpenRouterModelId(agent.llm_model)?agent.llm_model:defaultAgentModel();
 const trimmedText=text.trim();
 if(!trimmedText||trimmedText.length>3000)throw new Error('INVALID_MESSAGE');
 const [maintenance,session]=await Promise.all([
  flag('maintenance_mode',false),
  conversation(agent.id,token),
 ]);
 if(maintenance)throw new Error('PLATFORM_MAINTENANCE');

 const rawHistory=token?(await database().query<{role:string;content:string}>(`
  select role,content from ${S}.vachaspati_messages where conversation_id=$1
  and role in ('user','assistant') order by created_at desc,id desc limit 30`,[session.id])).rows.reverse():[];

 const conversationTurns=normalizeChatHistory(
  [...rawHistory,{role:'user',content:trimmedText}],
  16000
 );
 const systemPrompt=buildAgentSystemPrompt({
  name:agent.name,
  instructions:agent.instructions,
  greeting:agent.greeting,
  voiceMode:agent.interaction_mode.includes('voice'),
 });
 const context:AiMessage[]=[{role:'system',content:systemPrompt},...conversationTurns];

 const reserved=await reserveCredits(agent.account_id,'agent',1);
 try{
  const answer=await generateReply(resolvedModel,context);
  if(hasProviderModelCol){
   try{
    await database().query(`
     with u as (insert into ${S}.vachaspati_messages(conversation_id,role,content) values($1,'user',$2))
     insert into ${S}.vachaspati_messages(conversation_id,role,content,provider_model_id) values($1,'assistant',$3,$4)`,
     [session.id,trimmedText,answer.text,answer.modelUsed]);
   }catch(err){
    if((err as {code?:string}).code!=='42703')throw err;
    hasProviderModelCol=false;
    await database().query(`
     insert into ${S}.vachaspati_messages(conversation_id,role,content)
     values($1,'user',$2),($1,'assistant',$3)`,
     [session.id,trimmedText,answer.text]);
   }
  }else{
   await database().query(`
    insert into ${S}.vachaspati_messages(conversation_id,role,content)
    values($1,'user',$2),($1,'assistant',$3)`,
    [session.id,trimmedText,answer.text]);
  }
  await finishUsage(agent.account_id,reserved.requestId,'agent',1,reserved.credits,200);
  return {
   text:answer.text,
   modelUsed:answer.modelUsed,
   sessionToken:session.sessionToken,
   conversationId:session.id,
  };
 }catch(e){
  await finishUsage(agent.account_id,reserved.requestId,'agent',1,reserved.credits,503);
  throw e;
 }
}
