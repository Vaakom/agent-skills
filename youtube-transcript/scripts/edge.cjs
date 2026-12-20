'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');

// Kept independent of the DOM so cached RGBA samples can exercise the same selector.
function makeSelector() {
  const recent=[];
  let count=0, bytes=0;
  function sidebar(data,w,h) {
    // Detect a small centered speaker tile surrounded by black bands. Never
    // discard the whole right column: headings and footers still count.
    const lit=(x,y)=>data[(y*w+x)*4+1]>32;
    let start=w;
    for(let x=w-1;x>=w*.65;x-=3) {
      if ([.18,.27,.32,.68,.75,.85].some(f=>lit(x,Math.floor(h*f)))) break;
      start=x;
    }
    if (start>w*.85 || start<w*.67) return w;
    let hits=0;
    for(let x=start;x<w;x+=5) if(lit(x,Math.floor(h/2))) hits++;
    return hits*5>(w-start)*.25 ? start : w;
  }
  return (data,w,h,t)=>{
    const side=sidebar(data,w,h);
    for (const [index,prior] of recent.entries()) {
      if (prior.w!==w || prior.h!==h) continue;
      let changed=0, strong=0, moderate=0;
      const area=Math.max(100,Math.ceil(w*h*.001));
      const right=Math.max(side,prior.side);
      for (let y=0;y<h && changed<65 && strong<12 && moderate<area;y++) {
        const limit=y>=h*.37 && y<h*.63 ? right : w;
        for(let x=0,i=y*w*4;x<limit;x++,i+=4) {
          const d=Math.abs(data[i]-prior.data[i])+Math.abs(data[i+1]-prior.data[i+1])+Math.abs(data[i+2]-prior.data[i+2]);
          if(d>90) moderate++;
          if(d>240) changed++;
          if(d>460) strong++;
          if(changed>=65 || strong>=12 || moderate>=area) break;
        }
      }
      if (changed<65 && strong<12 && moderate<area) {
        if (!index) return false;
        recent.splice(index,1);
        recent.unshift(prior);
        return {repeat:prior.id,t};
      }
    }
    recent.unshift({data,w,h,side,id:count++});
    bytes+=data.byteLength;
    while(recent.length>1 && (bytes>32*1024*1024 || recent.length>24))
      bytes-=recent.pop().data.byteLength;
    return true;
  };
}

// This closure lives only in the selected page. No page-wide audio or screenshots.
async function prepare({id, start, end, rate, audio, frames, visualStart=start, visualEnd=end, select}) {
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const fail = code => { throw Error(code); };
  const visible = el => el.checkVisibility({opacityProperty:true,visibilityProperty:true}) &&
    el.getBoundingClientRect().width>0 && el.getBoundingClientRect().height>0;
  const normalize = s => (s || '').replace(/\s+/g,' ').trim();
  const dialogs = '[role=dialog],[role=alertdialog],tp-yt-paper-dialog,yt-confirm-dialog-renderer,[aria-modal=true],dialog[open]';
  function checkPage() {
    if (location.origin !== 'https://www.youtube.com' || location.pathname !== '/watch' ||
        new URL(location.href).searchParams.get('v') !== id) fail('SOURCE');
    if ([...document.querySelectorAll('iframe[src*="recaptcha"],#captcha-form,#error-screen yt-player-error-message-renderer,.ytp-error')].some(visible)) fail('GATE');
    if (document.querySelector('#movie_player.ad-showing,#movie_player.ad-interrupting')) fail('AD');
    const current = document.querySelector('#movie_player')?.getVideoData?.()?.video_id;
    if (current && current!==id) fail('SOURCE');
  }
  let interruptions=0;
  async function guard(attempt=0) {
    checkPage();
    const active = [...document.querySelectorAll(dialogs)].filter(visible);
    if (active.length) {
      interruptions++;
      const dialog = active[0];
      if (attempt>=6 || active.some((el,i)=>i && !active[i-1].contains(el))) fail('GATE');
      const title = normalize(dialog.innerText);
      if (/captcha|robot|робот|confirm your age|verify your age|подтвердите возраст|подтвердите,? что|sign in (is )?required|must sign in|sign in to (watch|continue|confirm)|требуется вход|необходимо войти|для просмотра войдите|войдите,? чтобы (продолжить|посмотреть|подтвердить)/i.test(title)) fail('GATE');
      const consent = /cookies?/i.test(title);
      if (consent) {
        if (!dialog.closest('ytd-consent-bump-v2-lightbox') &&
            !/before you continue to youtube|прежде чем перейти к youtube/i.test(title)) fail('GATE');
      } else if (!/sign in|log in|войти|войдите|вход в аккаунт/i.test(title) ||
                 /private video|video is private|sign in to view|для просмотра|закрытый доступ|подтвердить возраст/i.test(title)) fail('GATE');
      const reject = consent ? /^(отклонить вс[её]|reject all)$/i :
        /^(no thanks|not now|maybe later|нет,? спасибо|не сейчас|позже)$/i;
      const choices = [...dialog.querySelectorAll('button')].filter(b =>
        visible(b) && !b.matches(':disabled') && !b.closest('[inert],[aria-disabled=true],a') &&
        reject.test(normalize(b.innerText) || normalize(b.ariaLabel)) &&
        (!b.ariaLabel || reject.test(normalize(b.ariaLabel)) ||
         (consent && /^(запретить использование файлов cookie|reject all|reject the use of cookies)/i.test(normalize(b.ariaLabel)))));
      if (choices.length!==1) fail('GATE');
      const close = choices[0];
      close.click();
      for (let i=0;i<60;i++) {
        await wait(50);
        checkPage();
        if (!visible(dialog)) {
          await wait(120);
          return guard(attempt+1);
        }
        if (!visible(close) && normalize(dialog.innerText)!==title) return guard(attempt+1);
      }
      fail('GATE');
    }
    const p = document.querySelector('#movie_player');
    if (p?.matches('.ad-showing,.ad-interrupting')) fail('AD');
    if (p?.getVideoData?.()?.video_id !== id) return null;
    const videos = p.querySelectorAll('video.html5-main-video');
    return videos.length === 1 ? videos[0] : null;
  }
  let v;
  for (let i=0; i<150; i++) {
    v = await guard();
    if (v?.readyState >= 1) break;
    await wait(100);
  }
  if (!v?.readyState || !Number.isFinite(v.duration) || v.duration <= 0 ||
      document.querySelector('.ytp-live') || v.mediaKeys) fail('SOURCE');
  v.pause();
  const meta = {id, duration:v.duration, title:document.title,
    description:document.querySelector('ytd-watch-metadata #description-inline-expander')?.innerText || ''};
  if (end == null) return {meta};
  if (start >= v.duration || end > Math.ceil(v.duration)) fail('SOURCE');
  end = Math.min(end,v.duration);
  v.playbackRate = rate;
  if (audio) {
    // Warm up the player before connecting captureStream or sampling pixels.
    const deadline=performance.now()+20000;
    const available=1000*v.duration/rate;
    const required=available>=2700 ? 2500 : .8*available;
    const interval=Math.max(10,Math.min(100,available/30));
    const events=new AbortController();
    for (const name of ['pause','waiting','stalled','seeking','ratechange','ended'])
      v.addEventListener(name,()=>interruptions++,{signal:events.signal});
    let since=0, origin=0, epoch=-1, last=v.currentTime, previous=performance.now();
    try {
      if (v.duration-v.currentTime<rate*4) v.currentTime=Math.max(0,v.duration-rate*6);
      for (;;) {
        if (await guard()!==v || v.mediaKeys || v.playbackRate!==rate) fail('SOURCE');
        const now=performance.now(), t=v.currentTime;
        if (now>=deadline) fail('INTERRUPTED');
        if (v.ended) v.currentTime=Math.max(0,v.duration-rate*6);
        if (v.paused && !v.seeking) v.play().catch(()=>{interruptions++;});
        if (epoch!==interruptions || v.paused || v.seeking || v.readyState<3 ||
            t<=last || now-previous>500 || t-last>rate*(now-previous)/1000+.2) {
          since=now;
          origin=t;
          epoch=interruptions;
        } else if (now-since>=required && Math.abs((t-origin)/rate-(now-since)/1000)<.2) {
          break;
        }
        last=t;
        previous=now;
        await wait(interval);
      }
    } finally {
      events.abort();
      v.pause();
    }
  }
  for (let attempt=0;attempt<2;attempt++) {
    v.pause();
    v.currentTime = start;
    for (let i=0; i<150 && (v.seeking || v.readyState<2); i++) {
      await wait(100);
      if (i%5===0 && await guard()!==v) fail('SOURCE');
    }
    if (await guard()!==v || v.mediaKeys || v.playbackRate!==rate) fail('SOURCE');
    if (!v.seeking && v.paused && v.readyState>=2 && Math.abs(v.currentTime-start)<=.05) break;
    if (attempt===1) fail('SEEK');
  }
  let error, track, ctx, processor, source, samples=0, peak=0;
  let queue=[], last=start, wall=performance.now(), next=start;
  const abort = code => { error ||= code; };
  if (audio) {
    const stream = v.captureStream();
    [track] = stream.getAudioTracks();
    if (!track || stream.getAudioTracks().length !== 1) fail('TRACK');
    ctx = new AudioContext({sampleRate:16000});
    source = ctx.createMediaStreamSource(new MediaStream([track]));
    for (const event of ['mute','ended']) track.addEventListener(event,()=>{
      if (!v.ended && v.currentTime<end) abort('TRACK');
    });
    processor = ctx.createScriptProcessor(512,1,1);
    source.connect(processor);
    processor.connect(ctx.destination); // output remains silent
    processor.onaudioprocess = e => {
      if (v.paused || error) return;
      const input = e.inputBuffer.getChannelData(0);
      const data = new Int16Array(input.length);
      for (let i=0; i<input.length; i++) {
        peak = Math.max(peak,Math.abs(input[i]));
        data[i] = Math.max(-32768, Math.min(32767, input[i]*32768));
      }
      samples += data.length;
      queue.push(btoa(String.fromCharCode(...new Uint8Array(data.buffer))));
    };
    await ctx.resume();
  }
  for (const name of ['seeking','waiting','stalled','emptied','error','ratechange','pause']) {
    v.addEventListener(name, () => {
      if (frames && !audio && ['waiting','stalled','pause'].includes(name)) return;
      if (name==='seeking' || name==='emptied' || name==='error' ||
          (!v.ended && v.currentTime < end)) abort('INTERRUPTED');
    });
  }
  const observer = new MutationObserver(records => {
    if (records.some(r => /\bad-(showing|interrupting)\b/.test(r.oldValue || '')) ||
        v.closest('#movie_player')?.matches('.ad-showing,.ad-interrupting')) abort('AD');
  });
  observer.observe(v.closest('#movie_player'),{attributes:true,attributeFilter:['class'],attributeOldValue:true});
  const canvas = frames && document.createElement('canvas');
  const c = frames && canvas.getContext('2d',{willReadFrequently:true});
  function picture(t) {
    if (!v.videoWidth || !v.videoHeight) fail('PIXELS');
    if (canvas.width!==v.videoWidth) canvas.width=v.videoWidth;
    if (canvas.height!==v.videoHeight) canvas.height=v.videoHeight;
    c.drawImage(v,0,0);
    let data;
    try { data=c.getImageData(0,0,canvas.width,canvas.height).data; }
    catch { fail('PIXELS'); }
    const decision=select(data,canvas.width,canvas.height,t);
    if (!decision) return;
    if (decision.repeat!==undefined) return decision;
    const png=canvas.toDataURL().split(',')[1];
    if (!png) fail('PIXELS');
    return {t,png};
  }
  const initial = frames && start===visualStart ? picture(start) : undefined;
  await v.play();
  wall=performance.now();
  next=initial ? start+1 : visualStart;
  return {meta,initial,async poll() {
    if (error) fail(error);
    if (await guard() !== v || v.mediaKeys || v.playbackRate !== rate) fail('SOURCE');
    if (error) fail(error);
    const t=v.currentTime, now=performance.now();
    if (frames && !audio && !v.ended && !v.seeking &&
        (v.paused || v.readyState<2 || t===last) &&
        now-wall<(v.paused?5000:20000) && t>=last && t-last<.3)
      return {done:false,chunks:[]};
    if (t<last || t-last > rate*(now-wall)/1000+.2 || v.seeking ||
        (v.paused && t<end) || (!v.ended && v.readyState<2)) fail('INTERRUPTED');
    if (t>last) { wall=now; last=t; }
    else if (now-wall>2000) fail('INTERRUPTED');
    if (audio && ((!v.ended && (track.readyState!=='live' || track.muted && t-start>.25)) ||
        ctx.state!=='running' || Math.abs(samples/16000-(t-start)/rate)>.22)) fail('TRACK');
    // Audio callbacks can trail the media clock. Drain through the boundary
    // while continuing all identity and interruption checks, then trim in PyAV.
    const done=t>=end && (!audio || samples>=Math.round((end-start)*16000/rate) || v.ended);
    let frame;
    if (frames && next<visualEnd && Math.min(t,visualEnd)-next>.85) fail('INTERRUPTED');
    if (frames && t>=next && t<visualEnd && !done) {
      frame=picture(t);
      next=t+1;
    }
    if (done) {
      if (audio && (peak<.0001 || samples/16000 < (end-start)/rate-.055)) fail('TRACK');
      v.pause();
      observer.disconnect();
    }
    return {done,frame,chunks:queue.splice(0)};
  }};
}

async function record(page, opts) {
  const select=opts.frames ? await page.evaluateHandle(makeSelector) : null;
  const handle = await page.evaluateHandle(prepare,{...opts,select});
  const result = await handle.evaluate(h=>h.meta);
  if (opts.end == null) return result;
  result.frames=[];
  // Keep tiny exact fingerprints even after the bounded RGBA history evicts a slide.
  const hashes=new Map(), encoded=[];
  function save(frame) {
    if (!frame) return;
    if (frame.repeat!==undefined) {
      (encoded[frame.repeat].repeats??=[]).push(frame.t);
      return;
    }
    const png=Buffer.from(frame.png,'base64');
    const hash=createHash('sha256').update(png).digest('hex');
    const previous=hashes.get(hash);
    if (previous) {
      encoded.push(previous);
      (previous.repeats??=[]).push(frame.t);
      return;
    }
    const file = 'frame-'+result.frames.length+'.png';
    fs.writeFileSync(path.join(opts.dir,file),png,{flag:'wx'});
    const entry={time:frame.t,file,sha256:hash};
    hashes.set(hash,entry);
    encoded.push(entry);
    result.frames.push(entry);
  }
  save(await handle.evaluate(h=>h.initial));
  for (;;) {
    await page.waitForTimeout(50);
    const {done,frame,chunks} = await handle.evaluate(h=>h.poll());
    if (chunks.length) fs.appendFileSync(path.join(opts.dir,'audio.pcm'),
      Buffer.concat(chunks.map(chunk=>Buffer.from(chunk,'base64'))));
    save(frame);
    if (done) return result;
  }
}

function launchOptions(opts) {
  // Silence only this isolated browser's output. Keep captureStream audio intact.
  return {channel:'msedge',headless:opts.showEdge!==true,chromiumSandbox:true,
    args:['--inprivate','--mute-audio','--disable-extensions','--autoplay-policy=no-user-gesture-required']};
}

async function main(opts) {
  const {chromium} = require(path.join(opts.tools,'browser/node_modules/playwright-core'));
  const browser = await chromium.launch(launchOptions(opts));
  try {
    const context = await browser.newContext({serviceWorkers:'block'});
    const page = await context.newPage();
    const url='https://www.youtube.com/watch?v='+opts.id+(opts.start ? '&t='+opts.start+'s' : '');
    await context.route('**/*', route => {
      const req=route.request();
      if (req.isNavigationRequest() && !req.frame().parentFrame() &&
          (req.frame()!==page.mainFrame() || req.url()!==url)) return route.abort();
      return route.continue();
    });
    await page.goto(url,{waitUntil:'domcontentloaded'});
    return await record(page,opts);
  } finally { await browser.close(); }
}

module.exports={record,makeSelector,launchOptions};
if (require.main===module) main(JSON.parse(process.argv[2])).then(
  data=>console.log(JSON.stringify(data)),
  err=>{ console.error(err.message.match(/\b(GATE|AD|SOURCE|SEEK|TRACK|INTERRUPTED|PIXELS)\b/)?.[0] || 'EDGE'); process.exitCode=1; }
);
