"use strict";
// Follow the same public article links as a reader. Only use post-specific platform metadata.
const fs = require("node:fs/promises");
const {chromium} = require("playwright-core");
const domains = {"인스타그램":"instagram.com","페이스북":"facebook.com",X:"x.com","스레드":"threads.com"};
const postPaths = {"인스타그램":/^\/(?:p|reel)\/[\w-]+/, "페이스북":/\/(?:posts|photos|videos|reel|permalink)\/|^\/(?:story|permalink|photo)\.php$/, X:/^\/[^/]+\/status\/\d+/, "스레드":/^\/@[^/]+\/post\/[\w-]+/};
const imageDomains = {"인스타그램":["cdninstagram.com","fbcdn.net"],"스레드":["cdninstagram.com","fbcdn.net"],"페이스북":["fbcdn.net","fbsbx.com"],X:["pbs.twimg.com"]};
function hostIs(host,domain){return host===domain || host.endsWith("."+domain);}
function postURL(raw,platform){
  try{
    const u=new URL(raw);
    if(u.protocol==="https:" && !u.username && !u.password && !u.port && hostIs(u.hostname,domains[platform]) && postPaths[platform].test(u.pathname))return u.href;
  }catch{}
  return "";
}
async function inspect(context,row){
  const platform=row.platform;
  const direct=postURL(row.postUrl,platform)||postURL(row.url,platform);
  if(!direct && !row.url.startsWith("https://news.google.com/rss/articles/"))return;
  const p=await context.newPage();
  try{
    await p.route("**/*",route=>{
      const req=route.request(),u=new URL(req.url());
      if(req.isNavigationRequest() && req.frame()===p.mainFrame() &&
        (u.protocol!=="https:" || !(u.hostname==="news.google.com"||hostIs(u.hostname,domains[platform]))))return route.abort();
      const atPost=postURL(p.url(),platform);
      if(atPost && ["script","xhr","fetch","websocket"].includes(req.resourceType()))return route.abort();
      return ["image","media","font"].includes(req.resourceType())?route.abort():route.continue();
    });
    await p.goto(direct||row.url,{waitUntil:"domcontentloaded",timeout:12000});
    await p.waitForURL(u=>!!postURL(u.href,platform),{timeout:9500,waitUntil:"domcontentloaded"});
    const source=postURL(p.url(),platform);
    if(!source)return;
    const meta=await p.evaluate(()=>({
      image:document.querySelector('meta[property="og:image"]')?.content || document.querySelector('meta[name="twitter:image"]')?.content,
      title:document.querySelector('meta[property="og:title"]')?.content || document.title,
      canonical:document.querySelector('meta[property="og:url"]')?.content
    }));
    if(!meta.title || /^(?:log ?in|로그인|facebook|instagram|threads|x)\s*$/i.test(meta.title))return;
    if(meta.canonical && !postURL(new URL(meta.canonical,source).href,platform))return;
    row.postUrl=source;
    if(!meta.image)return;
    const image=new URL(meta.image,source);
    if(image.protocol==="https:" && imageDomains[platform].some(d=>hostIs(image.hostname,d)) && !/\/rsrc\.php\/|\/static\/|profile_images/.test(image.pathname))row.image=image.href;
  }finally{await p.close();}
}
async function main(){
  const file=process.argv[2]||"social-data.js",prefix="window.HANDI_SOCIAL = ";
  const source=await fs.readFile(file,"utf8");
  if(!source.startsWith(prefix))throw Error("Unexpected social data file");
  const feed=JSON.parse(source.slice(prefix.length).trim().replace(/;$/,""));
  const start=Date.now();
  const due=feed.items.filter(r=>domains[r.platform] && (!r.image || r.postUrl) && !(Date.parse(r.previewChecked)>start-86400000));
  if(due.length){
    const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||"/usr/bin/google-chrome",headless:true});
    try{
      const ctx=await browser.newContext({serviceWorkers:"block",locale:"ko-KR"});
      let next=0;
      async function worker(){
        while(next<due.length){
          const row=due[next++];
          try{await inspect(ctx,row);}catch{/* Unavailable public posts retain their last preview. */}
          row.previewChecked=new Date(start).toISOString();
        }
      }
      await Promise.all(Array.from({length:Math.min(4,due.length)},worker));
    }finally{await browser.close();}
  }
  for(const k of Object.keys(domains)){
    const rows=feed.items.filter(r=>r.platform===k);
    console.log(k,"preview URLs",rows.filter(r=>r.image).length,"of",rows.length);
  }
  await fs.writeFile(file+".tmp",prefix+JSON.stringify(feed)+";\n");
  await fs.rename(file+".tmp",file);
}
main().catch(err=>{console.error(err.message);process.exitCode=1;});
