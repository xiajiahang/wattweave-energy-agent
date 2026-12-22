/** Local creative asset workspace; replays saved output, never calls the Agent. */
import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, RotateCcw, Play, Pause } from 'lucide-react';
import { MessageList } from '../components/Chat/MessageList';
import { Composer } from '../components/Chat/Composer';
import { normalizeMessage } from '../state/agentState';
import { applyPresentation, emptyPresentations, restoreManifests } from '../state/presentations';
import type { PresentationAnswer } from '../state/presentationTypes';
import capture from './productAssets/conversation.json';
import './productAssets/assets.css';
const messages = capture.messages.map(normalizeMessage);
const allVisuals = capture.events.reduce((state, event) => applyPresentation(state,event),
  restoreManifests(emptyPresentations(),capture.manifests as PresentationAnswer[]));
const humanPositions = messages.flatMap((m,i)=>m.type==='human'?[i]:[]);
const answersByTurn = humanPositions.map(i=>capture.manifests.find(a=>a.human_message_id===messages[i].id));
const duration = 30;
export default function ProductAssetsPreview() {
 const [time,setTime]=useState(0); const [playing,setPlaying]=useState(false);
 const [rated,setRated]=useState(false); const shell=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(!playing)return;const id=setInterval(()=>setTime(t=>Math.min(duration,t+.1)),100);return()=>clearInterval(id);},[playing]);
 useEffect(()=>{if(time>=duration)setPlaying(false);},[time]);
 const turn=time>=26?1:time<10?0:time<18?1:2;
 const start=[0,10,18][turn]; const elapsed=time>=26?8:time-start;
 const prompt=String(messages[humanPositions[turn]]?.content??'');
 const sent=elapsed>=2; const answered=elapsed>=2.8;
 const end=humanPositions[turn+1]??messages.length;
 const visible=useMemo(()=>messages.slice(0,answered?end:sent?humanPositions[turn]+1:humanPositions[turn]),[answered,end,sent,turn]);
 const currentAnswer=answersByTurn[turn];
 const rateId=currentAnswer?.answer_id??visible.filter(m=>m.type==='ai'&&!m.tool_calls?.length).at(-1)?.id;
 const visuals=useMemo(()=>{const state=emptyPresentations();for(let i=0;i<=(answered?turn:turn-1);i++){
 const a=answersByTurn[i];if(a){state.answers[a.answer_id]=allVisuals.answers[a.answer_id];for(const event of capture.events)if(event.answer_id===a.answer_id)state.components[event.block_id]=allVisuals.components[event.block_id];}}
 return state;},[answered,turn]);
 useEffect(()=>{const el=shell.current?.querySelector('.message-list');if(el)el.scrollTo({top:el.scrollHeight,behavior:'smooth'});},[visible,answered]);
 useEffect(()=>{setRated(time>=28);},[time]);

 return <main className="product-assets-workspace"><header className="asset-controls"><div><strong>Product interface assets</strong><p>真实组件 · 已保存的三轮对话 · 本地动画回放</p></div><div><button onClick={()=>{setTime(0);setPlaying(true);}}><RotateCcw size={16}/>重播</button><button onClick={()=>setPlaying(p=>!p)}>{playing?<Pause size={16}/>:<Play size={16}/>} {playing?'暂停':'播放'}</button></div></header>
 <section className="asset-stage"><div className="asset-product" ref={shell}><header className="chat-header"><ArrowLeft size={20}/><div><strong>Home Energy Agent</strong><p>Maple House</p></div><span className="asset-online">●</span></header>
 <MessageList messages={visible} presentations={visuals} onRetry={()=>{}} loading={sent&&!answered} showProcess={false}
 feedback={rated&&rateId?[{assistant_message_id:rateId,rating:'up',comment:null,updated_at:'2026-10-08T09:22:00Z'}]:[]}
 onRate={async()=>setRated(true)} onRemove={async()=>setRated(false)}/>
 <Composer draftText={sent?'':prompt.slice(0,Math.floor(elapsed/2*prompt.length))} loading={sent&&!answered} onSend={()=>setTime(start+2)} onStop={()=>setPlaying(false)}/></div></section>
 <footer className="asset-controls"><span>{time.toFixed(1)} / 30s</span><input aria-label="预览时间" type="range" min="0" max="30" step=".1" value={time} onChange={e=>{setPlaying(false);setTime(Number(e.target.value));}}/><span>{turn+1} / 3</span></footer>
 <p className="asset-note">输入、回答与等待已编排加速；图表与表格来自已保存的真实场景结果。可实际操作图表和反馈，反馈仅在本页保存。</p></main>;
}
