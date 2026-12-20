// Local synthetic player. Every browser request is intercepted, including the watch URL.
const {record,makeSelector,launchOptions}=require('../youtube-transcript/scripts/edge.cjs');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(path.resolve(process.argv[2],'browser/node_modules/playwright-core'));
function testSelector(){
  const pick=makeSelector();
  const kept=[];
  for(let n=0;n<122;n++){
    const data=new Uint8ClampedArray(400*240*4);
    for(let y=0;y<240;y++){
      data.fill(n===90?160:n>=60?40:255,1600*y,1600*y+1200);
      if(y>=90&&y<150) data.fill(50+n,1600*y+1200,1600*y+1600);
    }
    data.fill(0,4000+n*4,4008+n*4);
    const choice=pick(data,400,240,n);
    if (n===91) assert.deepEqual(choice,{repeat:1,t:91});
    if(choice===true) kept.push(n);
  }
  assert.deepEqual(kept,[0,60,90]);
  const edge=new Uint8ClampedArray(400*240*4).fill(255);
  assert.ok(pick(edge,400,240));
  const digit=edge.slice();
  for(let y=0;y<8;y++)digit.fill(0,1600*y+1592,1600*y+1600);
  assert.ok(pick(digit,400,240));
  const pale=digit.slice();
  pale.fill(180,8000,16000);
  assert.equal(pick(pale,400,240),true);
  const scroll=pale.slice();
  scroll.copyWithin(4000,8000);
  assert.equal(pick(scroll,400,240),true);
  assert.deepEqual(pick(pale,400,240,150),{repeat:5,t:150});
}
testSelector();
async function fixture(data) {
  const ctx=new AudioContext();
  const other=ctx.createOscillator(), gain=ctx.createGain();
  other.frequency.value=880;
  gain.gain.value=.05;
  other.connect(gain).connect(ctx.destination); other.start();
  const v=document.querySelector('video');
  v.src=URL.createObjectURL(new Blob([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],{type:'video/mp4'}));
  await new Promise(resolve=>v.onloadedmetadata=resolve);
  if (!isFinite(v.duration)) {
    v.currentTime=1e6;
    await new Promise(resolve=>v.onseeked=resolve);
  }
  document.querySelector('#movie_player').getVideoData=()=>({video_id:'abcDEfgHI_1'});
  window.prompts=0;
  window.actions=[];
  function login() {
    const d=document.querySelector('dialog');
    d.innerHTML='Sign in<button>Not now</button>';
    d.querySelector('button').onclick=()=>{
      window.actions.push('later');
      if (++window.prompts===2) d.remove();
      else {
        d.open=false;
        setTimeout(()=>d.open=true,100);
      }
    };
  }
  const d=document.querySelector('dialog');
  d.innerHTML='Войти в аккаунт Прежде чем перейти к YouTube Файлы cookie<button>Принять все</button><button aria-label="Запретить использование файлов cookie и данных в описанных выше целях">Отклонить все</button>';
  d.firstElementChild.onclick=()=>window.actions.push('accept');
  d.lastElementChild.onclick=()=>{window.actions.push('reject');setTimeout(login,200)};
}
(async()=>{
  const launch=launchOptions({audio:true,frames:true});
  assert.ok(launch.args.includes('--mute-audio') && launch.args.includes('--inprivate'));
  for (const opts of [{},{frames:true},{audio:true},{frames:true,audio:true}]) {
    assert.equal(launchOptions(opts).headless,true);
    const visible=launchOptions({...opts,showEdge:true});
    assert.equal(visible.headless,false);
    assert.deepEqual(visible.args,launch.args);
  }
  const browser=await chromium.launch(launch);
  try {
    const page=await browser.newPage({serviceWorkers:'block'});
    await page.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<div id="movie_player"><video class="html5-main-video"></video></div><dialog open aria-modal="true">Sign in<button>Not now</button></dialog>'}));
    await page.goto('https://www.youtube.com/watch?v=abcDEfgHI_1');
    const data=require('node:child_process').execFileSync(process.argv[3],['-B',path.join(__dirname,'edge_fixture.py')]);
    await page.evaluate(fixture,data.toString('base64'));
    const opts={id:'abcDEfgHI_1',start:1,end:5,audio:true,frames:true,rate:1};
    if (process.argv.includes('--dialogs-only')) {
      await record(page,{...opts,end:null});
      assert.deepEqual(await page.evaluate(()=>window.actions),['reject','later','later']);
    } else for (const rate of [1,2]) {
      const dir=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'yt-edge-'));
      try {
        await page.evaluate(()=>{
          const v=document.querySelector('video');
          window.captureStart=null;
          window.dismissed=null;
          const capture=HTMLVideoElement.prototype.captureStream;
          v.captureStream=function(){
            window.captureStart=[performance.now(),v.currentTime];
            return capture.call(v);
          };
          v.addEventListener('playing',()=>setTimeout(()=>{
            const d=document.createElement('dialog');
            d.open=true;
            d.innerHTML='Sign in<button>Not now</button>';
            d.onclick=()=>{
              d.remove();
              v.pause();
              v.dispatchEvent(new Event('waiting'));
              v.currentTime=0;
              window.dismissed=performance.now();
            };
            document.body.append(d);
          },300),{once:true});
        });
        const result=await record(page,{...opts,rate,dir});
        const [elapsed,start]=await page.evaluate(()=>[window.dismissed && window.captureStart[0]-window.dismissed,window.captureStart[1]]);
        assert.ok(elapsed>=2500 && Math.abs(start-opts.start)<=.05);
        const bytes=fs.readFileSync(path.join(dir,'audio.pcm'));
        console.log(rate,result.frames,bytes.length);
        assert.equal(await page.evaluate(()=>window.prompts),2);
        assert.deepEqual(await page.evaluate(()=>window.actions),['reject','later','later']);
        assert.equal(result.frames.length,2);
        assert.ok(Math.abs(bytes.length/32000-4/rate)<.2);
        function power(hz,from=4000,to=24000,mix=0) {
          let x=0,y=0;
          for(let i=from;i<to;i++){
            const phase=2*Math.PI*hz*i/16000;
            const value=bytes.readInt16LE(2*i)+mix*Math.sin(2*Math.PI*880*i/16000);
            x+=value*Math.cos(phase);
            y+=value*Math.sin(phase);
          }
          return Math.hypot(x,y);
        }
        assert.ok(power(440)>40*power(880));
        assert.ok(power(440)<40*power(880,4000,24000,1638));
        for(const offset of [.15,3.65]){
          const from=Math.round(offset*16000/rate),to=from+3200/rate;
          assert.ok(power(660,from,to)>power(440,from,to),'boundary tone '+offset);
        }
      } finally {
        for(const name of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir,name));
        fs.rmdirSync(dir);
      }
    }
    const inspect={...opts,end:null};
    for (const body of [
      'Sign in required<button>Not now</button>',
      'This video is private. Please sign in to view this video<button>Close</button>',
      'Войдите для просмотра<button>Закрыть</button>',
      'Sign in<button>Not now</button><button>Later</button><button>No thanks</button>',
      'Sign in<button disabled>Not now</button>',
      'Sign in<button hidden>Not now</button>',
      'Before you continue to YouTube cookies Sign in<button>Not now</button>',
      'Sign in CAPTCHA<button>Not now</button>',
      'Other<button>Close</button>',
      'Sign in<button aria-label="Sign in">Close</button>'
    ]) {
      await page.evaluate(body=>{
        const d=document.createElement('dialog');
        d.open=true;
        d.innerHTML=body;
        d.onclick=()=>window.actions.push('unsafe');
        document.body.append(d);
      },body);
      await assert.rejects(record(page,inspect),/GATE/);
      await page.evaluate(()=>document.querySelector('dialog').remove());
    }
    assert.deepEqual(await page.evaluate(()=>window.actions),['reject','later','later']);
    await page.evaluate(()=>{
      document.body.insertAdjacentHTML('beforeend','<dialog open>Before you continue to YouTube cookies<button>Reject all</button></dialog>');
      const d=document.querySelector('dialog');
      d.onclick=()=>{window.actions.push('stuck');d.innerHTML=d.innerHTML;};
      document.querySelector('#movie_player').getVideoData=()=>({video_id:'different'});
    });
    await assert.rejects(record(page,{...inspect,id:'different'}),/SOURCE/);
    await assert.rejects(record(page,inspect),/SOURCE/);
    await page.evaluate(()=>document.querySelector('#movie_player').getVideoData=()=>({video_id:'abcDEfgHI_1'}));
    await assert.rejects(record(page,inspect),/GATE/);
    assert.deepEqual(await page.evaluate(()=>window.actions),['reject','later','later','stuck']);
    await page.evaluate(()=>{
      document.querySelector('dialog').remove();
      document.querySelector('video').onplaying=()=>setTimeout(()=>{
        document.body.insertAdjacentHTML('beforeend','<dialog open>Войти в аккаунт<button>Не сейчас</button></dialog>');
        document.querySelector('button').onclick=()=>{
          window.actions.push('mid');
          document.querySelector('dialog').remove();
        };
      },200);
    });
    await record(page,{...opts,end:2,frames:false,audio:false});
    assert.equal(await page.evaluate(()=>window.actions.at(-1)),'mid');
    await page.evaluate(()=>{
      const v=document.querySelector('video');
      v.onplaying=()=>setTimeout(()=>{
        v.onplaying=null;
        v.dispatchEvent(new Event('waiting'));
        v.pause();
        setTimeout(()=>v.play(),350);
      },200);
    });
    const tmp=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'yt-frames-'));
    try {
      const result=await record(page,{...opts,end:2,frames:true,audio:false,dir:tmp});
      assert.equal(result.frames.length,1);
      assert.deepEqual(fs.readdirSync(tmp),['frame-0.png']);
    } finally {
      for(const name of fs.readdirSync(tmp)) fs.unlinkSync(path.join(tmp,name));
      fs.rmdirSync(tmp);
    }
    await page.evaluate(()=>{
      window.readPixels=CanvasRenderingContext2D.prototype.getImageData;
      CanvasRenderingContext2D.prototype.getImageData=()=>{throw Error('blocked')};
    });
    await assert.rejects(record(page,{...opts,audio:false}),/PIXELS/);
    await page.evaluate(()=>CanvasRenderingContext2D.prototype.getImageData=window.readPixels);
    for (const event of ['pause','waiting','seeking','ad','source']) {
      await page.evaluate(event=>{
        const v=document.querySelector('video'), p=document.querySelector('#movie_player');
        v.pause();
        v.onplaying=()=>setTimeout(()=>{
          v.onplaying=null;
          if(event==='pause') v.pause();
          if(event==='waiting') v.dispatchEvent(new Event('waiting'));
          if(event==='seeking') v.currentTime=5.1;
          if(event==='ad') p.className='ad-showing';
          if(event==='source') p.getVideoData=()=>({video_id:'different'});
        },200);
      },event);
      const expected=event==='ad'?/AD/:event==='source'?/SOURCE/:/INTERRUPTED/;
      await assert.rejects(record(page,{...opts,frames:false,audio:false}),expected);
      await page.evaluate(()=>{
        const p=document.querySelector('#movie_player');
        p.className='';
        p.getVideoData=()=>({video_id:'abcDEfgHI_1'});
      });
    }
    await page.evaluate(()=>document.querySelector('#movie_player').className='ad-showing');
    await assert.rejects(record(page,opts),/AD/);
    await page.evaluate(()=>{
      document.querySelector('#movie_player').className='';
      document.body.insertAdjacentHTML('beforeend','<div role="dialog">Sign in<button>Not now</button></div>');
      document.querySelector('button').onclick=()=>document.querySelector('[role=dialog]').outerHTML='<div role="alertdialog">Sign in required</div>';
    });
    await assert.rejects(record(page,{...opts,end:null}),/GATE/);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
