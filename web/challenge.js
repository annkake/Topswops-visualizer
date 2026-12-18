// Lazy load: reading shared records needs no third-party challenge or script.
import { TURNSTILE_SITE_KEY } from './shared-config.js?v=seminar2';
let loading;
async function load(){
 if(globalThis.turnstile)return globalThis.turnstile;
 if(!loading)loading=new Promise((resolve,reject)=>{
  const script=document.createElement('script');
  const timeout=setTimeout(()=>{script.remove();reject(new Error('BOT対策を読み込めませんでした。'));},15000);
  script.src='https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
  script.async=true;
  script.onload=()=>{clearTimeout(timeout);globalThis.turnstile?resolve(globalThis.turnstile):reject(new Error('BOT対策が利用できません。'));};
  script.onerror=()=>{clearTimeout(timeout);script.remove();reject(new Error('BOT対策を読み込めませんでした。'));};
  document.head.append(script);
 }).catch(e=>{loading=null;throw e;});
 return loading;
}
export async function challengeToken(seminar = false){
 if(!TURNSTILE_SITE_KEY)throw new Error('一般投稿は準備中です。');
 const ts=await load();
 const container=document.getElementById('sharedChallenge');
 let widget=null,timer;
 try{
  return await new Promise((resolve,reject)=>{
   timer=setTimeout(()=>reject(new Error('認証がタイムアウトしました。再送してください。')),180000);
   widget=ts.render(container,{
    sitekey:TURNSTILE_SITE_KEY,action:seminar?'topswops_seminar':'topswops_submit',size:'compact',appearance:'interaction-only',execution:'execute',
    callback:resolve,'error-callback':()=>{reject(new Error('認証に失敗しました。再送してください。'));return true;},
    'expired-callback':()=>reject(new Error('認証期限切れです。再送してください。')),
    'timeout-callback':()=>reject(new Error('認証がタイムアウトしました。再送してください。'))
   });
   ts.execute(widget);
  });
 }finally{clearTimeout(timer);if(widget!==null)ts.remove(widget);}
}
