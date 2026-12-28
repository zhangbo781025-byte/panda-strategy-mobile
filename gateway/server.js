import http from "node:http";
import { URL } from "node:url";
const PORT=process.env.PORT||10000;
const HOSTS=["https://push2.eastmoney.com","https://push2delay.eastmoney.com"];
const ALLOW=new Set(["/api/health","/api/quote","/api/quotes","/api/kline","/api/klines","/api/stock-list","/api/recommendations"]);
const headers={"User-Agent":"Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1","Referer":"https://quote.eastmoney.com/","Accept":"application/json, text/plain, */*"};
async function upstream(urls){let last;for(const u of urls){try{const r=await fetch(u,{headers,signal:AbortSignal.timeout(9000)});if(!r.ok)throw new Error("upstream HTTP "+r.status);const j=await r.json();if(j?.data)return j;throw new Error("upstream empty data")}catch(e){last=e}}throw last||new Error("Eastmoney unavailable")}
function secid(code){const raw=String(code||"").toUpperCase();if(raw==="SH000001")return "1.000001";if(raw==="SH000688")return "1.000688";code=raw.replace(/\D/g,"");if(!/^\d{6}$/.test(code))throw new Error("invalid code");return (/^(5|6|9)/.test(code)?"1.":"0.")+code}

const STATIC_NAMES={"588110":"科创成长ETF","399006":"创业板指","SH000001":"上证指数","SH000688":"科创50指数"};
function invalidName(value){const n=String(value??"").trim();return !n||n.length>24||/[�]|锟斤拷|Ã|Â|æ|å|ä|ç|è/.test(n)||!/[㐀-鿿]/.test(n)}
function marketPrefix(code){return /^(5|6|9)/.test(String(code))?"sh":"sz"}
function parseEastmoneyKlines(j){return (j?.data?.klines||[]).map(x=>{const a=String(x).split(",");return {date:a[0],open:+a[1],close:+a[2],high:+a[3],low:+a[4],volume:+a[5],amount:+a[6],turnover:+a[10]||null}}).filter(x=>x.date&&x.close>0&&x.high>0&&x.low>0)}
async function tencentKlines(code,limit=120,fqt="0"){
 const c=String(code),market=marketPrefix(c),suffix=String(fqt)==="2"?"hfq":String(fqt)==="1"?"qfq":"";
 const param=[market+c,"day","","",String(Math.min(240,Math.max(60,limit))),suffix].join(",");
 const url="https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param="+encodeURIComponent(param)+"&_="+Date.now();
 const r=await fetch(url,{headers:{"User-Agent":headers["User-Agent"],"Referer":"https://gu.qq.com/"},signal:AbortSignal.timeout(12000)});
 if(!r.ok)throw new Error("腾讯日K HTTP "+r.status);
 const j=await r.json(),node=j?.data?.[market+c];
 const rows=(suffix&&node?.[suffix+"day"])||node?.day||node?.qfqday||[];
 const bars=rows.map(a=>({date:String(a[0]),open:Number(a[1]),close:Number(a[2]),high:Number(a[3]),low:Number(a[4]),volume:Number(a[5])||0,amount:Number(a[6])||0,turnover:null})).filter(x=>x.date&&x.close>0&&x.high>0&&x.low>0);
 if(bars.length<60)throw new Error("腾讯日K有效数据不足60根："+bars.length);
 return bars.slice(-Math.min(240,Math.max(60,limit)));
}
async function sinaKlines(code,limit=120){
 const c=String(code),market=marketPrefix(c),symbol=market+c;
 const bases=[
  "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
  "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketData.getKLineData",
  "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
 ];
 const errors=[];
 for(const base of bases){
  try{
   const url=new URL(base);url.searchParams.set("symbol",symbol);url.searchParams.set("scale","240");url.searchParams.set("ma","no");url.searchParams.set("datalen",String(Math.min(1023,Math.max(60,limit))));
   const r=await fetch(url,{headers:{"User-Agent":headers["User-Agent"],"Referer":"https://finance.sina.com.cn/","Accept":"application/json,text/plain,*/*"},signal:AbortSignal.timeout(12000)});
   if(!r.ok)throw new Error("HTTP "+r.status);
   const raw=(await r.text()).trim();let rows;
   try{rows=JSON.parse(raw)}catch{const m=raw.match(/^\\w+\\s*\\((.*)\\)\\s*;?$/s);if(m){try{rows=JSON.parse(m[1])}catch{}}}
   if(!Array.isArray(rows))throw new Error("响应不是日K数组："+raw.slice(0,120));
   const bars=rows.map(x=>{const volume=Number(x.volume)||0,close=Number(x.close)||0;return {date:String(x.day||"").slice(0,10),open:Number(x.open),close,high:Number(x.high),low:Number(x.low),volume,amount:Number(x.amount)||volume*close,turnover:null,source:"新浪财经日K",adjustment:"未复权"}}).filter(x=>/^\\d{4}-\\d{2}-\\d{2}$/.test(x.date)&&x.close>0&&x.high>0&&x.low>0);
   if(bars.length>=60)return bars.slice(-Math.min(240,Math.max(60,limit)));
   throw new Error("有效日K不足60根："+bars.length);
  }catch(e){errors.push(base.split("/")[2]+": "+String(e?.message||e))}
 }
 throw new Error(errors.join("；"));
}
async function fetchKlines(code,{limit=120,end="20500101",fqt="0"}={}){
 const id=secid(code),params={secid:id,fields1:"f1,f2,f3,f4,f5,f6",fields2:"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",klt:"101",fqt:String(fqt),end,lmt:String(Math.min(250,Math.max(60,Number(limit)||120))),ut:"7eea3edcaed734bea9cbfc24409ed989"};
 const urls=["https://push2his.eastmoney.com","https://push2delay.eastmoney.com","https://push2.eastmoney.com"].map(host=>{const q=new URL("/api/qt/stock/kline/get",host);for(const [k,v] of Object.entries(params))q.searchParams.set(k,v);return q.toString()});
 let errors=[];
 for(let attempt=0;attempt<3;attempt++){try{const j=await Promise.any(urls.map(url=>upstream([url])));const bars=parseEastmoneyKlines(j);if(bars.length>=60)return {klines:bars,source:"东方财富日K",serverTime:new Date().toISOString()};errors.push("东方财富有效K线不足60根："+bars.length)}catch(e){errors.push("东方财富："+String(e?.message||e))}if(attempt<2)await new Promise(r=>setTimeout(r,700*(attempt+1)))}
 for(let attempt=0;attempt<2;attempt++){try{const bars=await sinaKlines(code,limit);return {klines:bars,source:"新浪财经日K（未复权）",serverTime:new Date().toISOString(),fallback:true,adjustment:"未复权"}}catch(e){errors.push("新浪备用："+String(e?.message||e));if(attempt===0)await new Promise(r=>setTimeout(r,800))}}
 for(let attempt=0;attempt<2;attempt++){try{return {klines:await tencentKlines(code,limit,fqt),source:"腾讯财经备用日K",serverTime:new Date().toISOString(),fallback:true}}catch(e){errors.push("腾讯备用："+String(e?.message||e));if(attempt===0)await new Promise(r=>setTimeout(r,900))}}
 throw new Error(errors.join("；"));
}
async function getKlines(code,opts={}){
 const key=[String(code),String(opts.end||"20500101"),String(opts.fqt||"0"),String(opts.limit||120)].join(":");
 const cached=klineCache.get(key);
 if(cached&&Date.now()-cached.at<KLINE_CACHE_TTL)return {...cached.value,cacheHit:true};
 if(klineInflight.has(key))return klineInflight.get(key);
 const task=fetchKlines(code,opts).then(value=>{klineCache.set(key,{at:Date.now(),value});return value}).finally(()=>klineInflight.delete(key));
 klineInflight.set(key,task);
 return task;
}

async function tencentQuote(code){const rawCode=String(code),c=rawCode.replace(/\D/g,""),prefix=(rawCode==="SH000001"||rawCode==="SH000688"||/^(5|6|9)/.test(c))?"sh":"sz";const r=await fetch("https://qt.gtimg.cn/q="+prefix+c,{headers:{"User-Agent":headers["User-Agent"]},signal:AbortSignal.timeout(7000)});if(!r.ok)throw new Error("Tencent HTTP "+r.status);const raw=await r.text(),m=raw.match(/="([^"]+)"/);if(!m)throw new Error("Tencent empty quote");const a=m[1].split("~"),price=Number(a[3]),preClose=Number(a[4]);if(!(price>0&&preClose>0))throw new Error("Tencent invalid price");return {code:rawCode,name:a[1]||"",price,preClose,open:Number(a[5])||null,change:price-preClose,changePct:(price-preClose)/preClose*100,updateTime:a[30]||null,source:"腾讯财经备用行情"}}

const ETF_POOL=[
{code:"159865",name:"养殖ETF国泰",type:"农业养殖"},{code:"159992",name:"创新药ETF银华",type:"医药健康"},{code:"512170",name:"医疗ETF华宝",type:"医药健康"},{code:"159985",name:"豆粕ETF华夏",type:"农产品"},{code:"512480",name:"半导体ETF国联安",type:"半导体芯片"},{code:"159825",name:"农业ETF富国",type:"农业养殖"},{code:"159732",name:"消费电子ETF华夏",type:"消费科技"},{code:"515230",name:"软件ETF国泰",type:"软件科技"},{code:"159995",name:"芯片ETF华夏",type:"半导体芯片"},{code:"159851",name:"金融科技ETF华宝",type:"金融科技"},{code:"516110",name:"汽车ETF国泰",type:"汽车产业"},{code:"588200",name:"科创芯片ETF嘉实",type:"半导体芯片"},{code:"159363",name:"创业板人工智能ETF",type:"人工智能"},{code:"512070",name:"证券保险ETF易方达",type:"金融证券"},{code:"159755",name:"电池ETF广发",type:"新能源"},{code:"560080",name:"中药ETF汇添富",type:"医药健康"},{code:"518880",name:"黄金ETF华安",type:"黄金商品"},{code:"588110",name:"科创成长ETF广发",type:"科创成长"},{code:"512200",name:"房地产ETF南方",type:"房地产"},{code:"159766",name:"旅游ETF富国",type:"旅游消费"},{code:"512690",name:"酒ETF鹏华",type:"消费食品"},{code:"159218",name:"卫星ETF招商",type:"卫星航天"},{code:"159928",name:"消费ETF汇添富",type:"消费食品"},{code:"159263",name:"价值ETF易方达",type:"价值风格"},{code:"515220",name:"煤炭ETF国泰",type:"周期资源"},{code:"515790",name:"光伏ETF华泰柏瑞",type:"新能源"},{code:"515080",name:"中证红利ETF招商",type:"红利低波"},{code:"515180",name:"红利ETF易方达",type:"红利低波"},{code:"510030",name:"价值ETF华宝",type:"价值风格"},{code:"512800",name:"银行ETF华宝",type:"金融证券"},{code:"512880",name:"证券ETF国泰",type:"金融证券"},{code:"510230",name:"金融ETF国泰",type:"金融证券"},{code:"516020",name:"化工ETF华宝",type:"周期化工"},{code:"515880",name:"通信ETF国泰",type:"通信科技"},{code:"159259",name:"成长ETF易方达",type:"成长风格"},{code:"512710",name:"军工龙头ETF富国",type:"军工航天"},{code:"515210",name:"钢铁ETF国泰",type:"周期资源"},{code:"159967",name:"创业板成长ETF",type:"成长风格"},{code:"159046",name:"绿电ETF天弘",type:"绿色电力"},{code:"562550",name:"绿电ETF华夏",type:"绿色电力"},{code:"159611",name:"电力ETF广发",type:"绿色电力"},{code:"516970",name:"基建ETF广发",type:"基建工程"},{code:"159638",name:"航空航天ETF嘉实",type:"军工航天"},{code:"516160",name:"新能源ETF南方",type:"新能源"}
];
let etfCache=null;
// Process-local validated K-line cache: prevents repeated upstream bursts and coalesces duplicate requests.
const klineCache=new Map(),klineInflight=new Map();
const KLINE_CACHE_TTL=6*60*60*1000;
async function etfKline(code,end){return (await getKlines(code,{limit:240,end,fqt:"1"})).klines}
function avg(a,n){return a.slice(-n).reduce((s,x)=>s+x,0)/n}
function backtestEtf(bars){
 const n=bars.length,warmup=60,fee=0.00125;
 if(n<=warmup+10)return {available:false,reason:"有效日线不足以完成回测",bars:n};
 let equity=1,peak=1,maxDD=0,inPosition=false,entryPrice=0,closedTrades=[],positionDays=0;
 for(let i=warmup;i<n;i++){
  const close=bars[i].close,prev=bars[i-1].close;
  const ma10=bars.slice(i-9,i+1).reduce((sum,x)=>sum+x.close,0)/10;
  const prevMa10=bars.slice(i-10,i).reduce((sum,x)=>sum+x.close,0)/10;
  const prev2Ma10=bars.slice(i-11,i-1).reduce((sum,x)=>sum+x.close,0)/10;
  const ma20=bars.slice(i-19,i+1).reduce((sum,x)=>sum+x.close,0)/20;
  const buy=prev>prevMa10&&close>ma10&&close>ma20;
  const sell=prev<prevMa10&&close<ma10;
  if(inPosition){
   positionDays++;
   equity*=close/prev;
   if(sell){equity*=1-fee;closedTrades.push((close/entryPrice)*(1-fee)*(1-fee)-1);inPosition=false;entryPrice=0;}
  }else if(buy){equity*=1-fee;inPosition=true;entryPrice=close;}
  peak=Math.max(peak,equity);maxDD=Math.max(maxDD,(peak-equity)/peak);
 }
 const openTradeReturn=inPosition&&entryPrice>0?(bars[n-1].close/entryPrice)*(1-fee)*(1-fee)-1:null;
 const finalEquity=inPosition?equity*(1-fee):equity;
 const totalReturn=(finalEquity-1)*100,days=Math.max(1,n-warmup);
 const annualized=(Math.pow(Math.max(.000001,finalEquity),250/days)-1)*100;
 const buyHold=(bars[n-1].close/bars[warmup-1].close-1)*100;
 return {available:true,bars:n,testBars:days,warmupBars:warmup,totalReturn,annualizedReturn:annualized,maxDrawdown:maxDD*100,trades:closedTrades.length,winRate:closedTrades.length?closedTrades.filter(x=>x>0).length/closedTrades.length*100:null,buyHoldReturn:buyHold,excessReturn:totalReturn-buyHold,exposurePct:positionDays/days*100,openPosition:inPosition,openTradeReturnPct:openTradeReturn===null?null:openTradeReturn*100,feePerSidePct:fee*100,method:"MA10连续两日站上且收盘高于MA20买入；连续两日跌破MA10卖出；单边成本按佣金0.025%+滑点0.1%估算，ETF不计印花税"}
}
async function buildEtfRecommendations(end){let cursor=0;const out=new Array(ETF_POOL.length);async function worker(){while(true){const i=cursor++;if(i>=ETF_POOL.length)return;const e=ETF_POOL[i];try{const bars=await etfKline(e.code,end);if(bars.length<60)throw new Error("历史K线不足60日");const bt=backtestEtf(bars),c=bars.map(x=>x.close),last=c.at(-1),prev=c.at(-2),ma10=avg(c,10),prevMa10=avg(c.slice(0,-1),10),ma20=avg(c,20),ma60=avg(c,60),r5=(last/c.at(-6)-1)*100,r20=(last/c.at(-21)-1)*100,r60=(last/c.at(-61)-1)*100,amount20=avg(bars.map(x=>x.amount),20)/1e8,rets=c.slice(-21).slice(1).map((v,i)=>v/c.slice(-21)[i]-1),vol=Math.sqrt(rets.reduce((s,x)=>s+x*x,0)/Math.max(1,rets.length))*Math.sqrt(250)*100,trend=(last>ma10?1:0)+(last>ma20?1:0)+(ma20>ma60?1:0),momentum=Math.max(0,Math.min(100,50+r5*4+r20*1.6+r60*.55)),liquidity=Math.max(0,Math.min(100,amount20/10*100)),volQuality=Math.max(0,Math.min(100,100-vol*2)),score=Math.round(Math.max(0,Math.min(100,momentum*.45+trend/3*30+liquidity*.15+volQuality*.10))),prevAbove=prev>prevMa10,nowAbove=last>ma10,buy=prevAbove&&nowAbove&&last>ma20&&score>=55,sell=prev<prevMa10&&last<ma10,signal=buy?"买入信号":sell?"卖出信号":last>ma10?"站上MA10·观察":last<ma10?"跌破MA10·观察":"MA10附近·观察",signalReason=buy?"连续两日站上各自MA10，且收盘高于MA20、评分达标":sell?"连续两日收盘跌破各自MA10，触发退出复核":"尚未满足连续两日买卖确认";out[i]={...e,asOf:bars.at(-1).date,close:last,changePct:(last/bars.at(-2).close-1)*100,ma10,prevMa10,prevClose:prev,ma20,ma60,r5,r20,r60,amount20,volatility:vol,score,trend,signal,signalReason,buySignal:buy,sellSignal:sell,backtest:bt,bars:bars.length,dataSource:bars.at(-1)?.source||"东方财富日K",adjustment:bars.at(-1)?.adjustment||"前复权"}}catch(err){const reason=String(err?.message||err);console.warn("[ETF-KLINE]",e.code,reason);out[i]={...e,error:reason}}}}await Promise.all(Array.from({length:4},worker));const ranked=out.filter(x=>!x.error).sort((a,b)=>b.score-a.score);return {ok:ranked.length>0,asOf:ranked[0]?.asOf||null,generatedAt:new Date().toISOString(),basis:end==="20261225"?"2026-12-25收盘历史快照":"最新可用日线/当前交易日数据",method:"45%动量 + 30%趋势 + 15%近20日成交额流动性 - 波动惩罚；只作候选排序，不等于买入信号",items:ranked,unavailable:out.filter(x=>x.error)}}
async function mapLimit(items,limit,fn){const out=new Array(items.length);let cursor=0;await Promise.all(Array.from({length:Math.min(limit,items.length)},async()=>{while(true){const i=cursor++;if(i>=items.length)return;out[i]=await fn(items[i],i)}}));return out}
function send(res,status,obj){res.writeHead(status,{"Content-Type":"application/json; charset=utf-8","Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,OPTIONS","Cache-Control":"no-store, max-age=0","Access-Control-Allow-Headers":"Content-Type"});res.end(JSON.stringify(obj))}
const server=http.createServer(async(req,res)=>{if(req.method==="OPTIONS"){res.writeHead(204,{"Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,OPTIONS","Access-Control-Allow-Headers":"Content-Type"});return res.end()}const u=new URL(req.url,"http://localhost");if(!ALLOW.has(u.pathname))return send(res,404,{ok:false,error:"not found"});if(u.pathname==="/api/health")return send(res,200,{ok:true,service:"panda-eastmoney-gateway",primary:"东方财富网页行情接口（非官方开放API）",quoteFallback:["东方财富延迟集群","腾讯财经"],klineFallback:["腾讯财经日K（东方财富不可用时）"],serverTime:new Date().toISOString(),uptimeSeconds:Math.round(process.uptime()),refreshPolicy:"client polling; upstream availability not guaranteed",productionReady:false,notes:"此健康检查只证明网关进程存活，不代表上游行情可用"});if(u.pathname==="/api/recommendations"){const end=u.searchParams.get("end")==="20261225"?"20261225":"20500101";if(end==="20500101"&&u.searchParams.get("refresh")!=="1"&&etfCache&&Date.now()-etfCache._at<10*60*1000)return send(res,200,{...etfCache,_cache:"10分钟缓存"});const result=await buildEtfRecommendations(end);if(end==="20500101")etfCache={...result,_at:Date.now()};return send(res,result.ok?200:502,result)}try{
if(u.pathname==="/api/quote"||u.pathname==="/api/quotes"){const codes=(u.searchParams.get("codes")||u.searchParams.get("code")||"588110").split(",").slice(0,40);const fields="f43,f44,f45,f46,f47,f48,f57,f58,f60,f86,f169,f170,f168,f9,f23";const items=await mapLimit(codes,5,async code=>{try{const id=secid(code);const q=new URL("/api/qt/stock/get",HOSTS[0]);q.searchParams.set("secid",id);q.searchParams.set("fields",fields);q.searchParams.set("_",Date.now());const j=await upstream([q.toString(),q.toString().replace("push2.eastmoney.com","push2delay.eastmoney.com")]);const d=j.data;let resolvedName=String(d.f58||"").trim();if(invalidName(resolvedName)){resolvedName=STATIC_NAMES[String(code)]||"";if(!resolvedName){try{resolvedName=String((await tencentQuote(code)).name||"").trim()}catch{}}}return {code:String(code),name:invalidName(resolvedName)?String(code):resolvedName,price:Number(d.f43)/1000,preClose:Number(d.f60)/1000,open:Number(d.f46)/1000,high:Number(d.f44)/1000,low:Number(d.f45)/1000,volume:Number(d.f47),amount:Number(d.f48),change:Number(d.f169)/1000,changePct:Number(d.f170),turnover:Number(d.f168),pe:Number(d.f9),pb:Number(d.f23),updateTime:d.f86||null,source:"东方财富"}}catch(e){try{return await tencentQuote(code)}catch(t){return {code:String(code),error:String(e?.message||e)+"; 腾讯备用源："+String(t?.message||t),source:"行情源不可用"}}}});const good=items.filter(x=>x.price>0);return send(res,good.length?200:502,{ok:good.length>0,source:"东方财富优先/腾讯备用",serverTime:new Date().toISOString(),data:items,success:good.length,failed:items.length-good.length})}
if(u.pathname==="/api/kline"){const code=u.searchParams.get("code");const result=await getKlines(code,{limit:Number(u.searchParams.get("limit")||120),end:u.searchParams.get("end")||"20500101",fqt:u.searchParams.get("fqt")||"0"});return send(res,200,{ok:true,code:String(code),...result})}
if(u.pathname==="/api/klines"){const codes=(u.searchParams.get("codes")||"").split(",").filter(Boolean).slice(0,120);if(!codes.length)throw new Error("codes required");const end=u.searchParams.get("end")||"20500101",fqt=u.searchParams.get("fqt")||"0";const data=await mapLimit(codes,4,async code=>{try{const r=await getKlines(code,{limit:160,end,fqt});return {code,...r}}catch(e){return {code,error:String(e?.message||e),klines:[]}}});const success=data.filter(x=>x.klines.length>=60).length;return send(res,success?200:502,{ok:success>0,source:"东方财富优先/腾讯备用",end,serverTime:new Date().toISOString(),data,success,failed:data.length-success})}
if(u.pathname==="/api/stock-list"){const q=new URL("/api/qt/clist/get",HOSTS[0]);for(const [k,v] of Object.entries({pn:"1",pz:"5000",po:"1",np:"1",fltt:"2",invt:"2",fid:"f3",fs:"m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",fields:"f12,f14,f2,f3,f4,f5,f6,f7,f15,f16,f17,f18"}))q.searchParams.set(k,v);const j=await upstream([q.toString(),q.toString().replace("push2.eastmoney.com","push2delay.eastmoney.com")]);return send(res,200,{ok:true,source:"东方财富",data:j.data.diff||[],total:j.data.total||0,serverTime:new Date().toISOString()})}
}catch(e){return send(res,502,{ok:false,source:"东方财富",error:String(e?.message||e),serverTime:new Date().toISOString()})}});
server.listen(PORT,"0.0.0.0",()=>console.log("Eastmoney gateway listening on "+PORT));