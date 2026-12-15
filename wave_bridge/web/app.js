const $=id=>document.getElementById(id);
const set=(id,text)=>{if($(id).textContent!==text) $(id).textContent=text;};
const display=(id,text,cls='')=>{set(id,text);$(id).className=cls;};
const pause=ms=>new Promise(done=>setTimeout(done,ms));
let sim,source='meta',stream,recording=false,working=false,warning='',online=false;
let state={phase:'idle',phone:'off',available:false,remaining:0,calls:0};
let burstId=0,frames=[],frameIndex=0,azimuth=-.86,tilt=.27;
const limits=[[-150,150],[0,180],[0,180],[-90,90],[-90,90],[-90,90]];
const cells=limits.map((_,i)=>{
  const node=document.createElement('div');
  node.className='joint';
  node.innerHTML='J'+(i+1)+'<strong>—</strong><div class="track"><b></b></div>';
  $('joints').append(node);
  return [node.querySelector('strong'),node.querySelector('b')];
});
const phoneText={
  'opening':'iPhone에서 테스트 앱을 여는 중입니다.',
  'screen-open':'Meta AI 연결 상태를 확인하고 있습니다.',
  'unavailable':'iPhone에서 Meta AI 연결을 확인하세요.',
  'needs-approval':'iPhone에서 ‘Meta AI 연결’을 누르고 승인하세요.',
  'registering':'Meta AI 등록 응답을 기다립니다.',
  'registration-wait':'iPhone에서 Meta AI 개발자 모드와 등록 승인을 확인하세요.',
  'no-display-device':'안경을 착용하고 Meta AI의 기기 연결을 확인하세요.',
  'display-ready':'iPhone에서 ‘카메라 및 자동 감지 시작’을 한 번 누르세요.',
  'auto-ready':'엄지척을 2초간 유지하거나 손을 좌우로 흔드세요.',
  'hand-held':'다음 동작 전에 손을 화면 밖으로 잠시 내리세요.',
  'auto-wait':'손을 잠시 내리세요. 자동으로 감지를 재개합니다.',
  'auto-stopped':'자동 감지가 중지되었습니다. iPhone 안내를 확인하세요.',
  'paused':'iPhone 앱을 화면에 다시 열어 주세요.',
  'camera-off':'iPhone에서 카메라를 시작하면 자동으로 감지합니다.',
  'frames-ready':'iPhone에서 ‘인사 감지 시작’을 누르고 손을 좌우로 흔드세요.',
  'no-frames':'안경 영상이 중단됐습니다. iPhone에서 미리보기를 다시 시작하세요.',
  'armed':'손바닥을 펴고 두세 번 흔드세요.',
  'captured':'안경 영상 9장을 전송했습니다.',
  'transport-error':'iPhone의 로컬 네트워크 권한과 같은 Wi-Fi 연결을 확인하세요.',
  'launch-error':'iPhone 잠금과 Debug 앱 설치를 확인하고 다시 연결하세요.',
  'closed':'iPhone 앱을 닫았습니다. 연결 해제 후 다시 시작하세요.'
};
const live=()=>['frames-ready','armed','captured','hand-held','auto-ready','auto-wait'].includes(state.phone);
function feed(){
  const meta=source==='meta', isLive=meta?live():!!stream;
  const hasBurst=meta && !!frames.length;
  $('illustration').hidden=!meta||hasBurst;
  $('cameraPlaceholder').toggleAttribute('hidden',meta||!!stream);
  $('video').hidden=!stream;
  $('shot').hidden=!hasBurst;
  $('frameNumber').hidden=!hasBurst;
  $('feedState').classList.toggle('live',isLive||hasBurst);
  $('feedState').lastElementChild.textContent=hasBurst?'최근 입력':isLive?'카메라 켜짐':meta&&state.phone!=='off'?'기기 상태 확인':'연결 대기';
  set('feedName',meta?'Meta Ray-Ban Display':'웹캠');
  $('disconnect').hidden=meta?state.phone==='off':!stream;
}
function reflect(){
  const meta=source==='meta', paired=meta&&state.phone!=='off';
  const busy=working||recording||['analyzing','receiving','moving'].includes(state.phase);
  const nod=state.gesture==='nod', action=nod?'끄덕이는 중':'인사 중';
  const movement={idle:'대기 중',moving:action,done:nod?'끄덕임 완료':'인사 완료',analyzing:'동작 인식 중',none:'대기 중',error:'오류',held:'대기 중'};
  $('network').className=online?'online':'';
  const network=online?'서버 연결됨':'서버 연결 끊김';
  if($('network').lastChild.textContent!==network)$('network').lastChild.textContent=network;
  set('motion',!online?'연결 대기':!sim?'모델 준비 중':movement[state.phase]||'대기 중');
  set('count','인사 '+(state.waves||0)+' · 끄덕임 '+(state.nods||0));
  const detected=['WAVE','THUMBS_UP'].includes(state.decision);
  const analyzing=state.phase==='analyzing';
  display('decision',!online?'—':!state.available?'키 미설정':recording?'촬영 중':analyzing?'분석 중':
    state.source==='preview'?'사용 안 함':state.decision==='THUMBS_UP'?'엄지척':detected?'손 흔들기':state.decision==='NONE'?'미감지':'입력 대기',
    detected?'ok':analyzing||recording?'active':'');
  display('mcp',!online||!state.mcp?'연결 끊김':state.phase==='moving'?action:state.phase==='done'?'복귀 완료':'준비 완료',online&&state.mcp?'ok':'');
  $('preview').disabled=!online||!sim||busy||!state.mcp||paired;
  $('preview').title=paired?'안경 연결을 해제하면 미리보기를 사용할 수 있습니다.':'';
  $('nod').disabled=$('preview').disabled;
  $('nod').title=$('preview').title;
  const limited=state.calls>=10;
  let hint=meta ? (paired ? (phoneText[state.phone]||'iPhone에서 Meta AI 연결을 확인하세요.') :
    '안경과 페어링한 iPhone을 Mac에 USB로 연결하세요.') :
    stream?'2초간 엄지척을 하거나 손바닥을 흔드세요. 감지 시 사진 9장을 Astra로 전송하며 비용이 발생할 수 있습니다.':'Mac의 카메라를 사용합니다. 감지 버튼을 누를 때만 사진을 전송합니다.';
  if(paired&&state.phone==='captured'&&!busy) hint='한 번 더 인사하려면 iPhone에서 감지를 누르세요.';
  if(recording) hint='지금 손을 흔드세요. 손바닥이 화면에 보이도록 해 주세요.';
  if(!state.available) hint='Mac에서 OPENAI_API_KEY를 설정하고 서버를 다시 시작하세요.';
  if(limited) hint='판정 10회를 모두 사용했습니다. 서버를 다시 시작하세요.';
  if(paired&&state.remaining>0&&live()&&!recording) hint+=' · '+Math.ceil(state.remaining/60)+'분 남음 · API '+state.calls+'/10';
  if(!online) hint='Mac에서 Wave Studio 서버가 실행 중인지 확인하세요.';
  display('hint',warning||hint,warning||!online||!state.available?'error':'');
  const wait=state.cooldown>0;
  $('primary').disabled=!online||!state.available||limited||busy||!!paired||(!meta&&!!stream&&wait);
  $('primary').querySelector('use').setAttribute('href',meta?'#link':stream?'#spark':'#cam');
  $('primary').lastElementChild.textContent=recording?'촬영 중…':analyzing?'Astra 판정 중…':meta?
    (paired?limited?'감지 한도 도달':state.phone==='hand-held'?'손 내리기 대기':state.phone==='auto-ready'?'자동 감지 중':
      state.phone==='auto-wait'?(wait?Math.ceil(state.cooldown)+'초 후 자동 재개':'자동 재개 준비 중'):
      state.phone==='camera-off'?'카메라 꺼짐':live()?'iPhone에서 감지 대기':'iPhone 연결 요청됨':'안경 연결'):stream?
    (wait?Math.ceil(state.cooldown)+'초 후 감지':'인사 감지 시작'):'웹캠 켜기';
  $('meta').disabled=recording||working;
  $('webcam').disabled=recording||working||state.phone!=='off';
  $('webcam').title=state.phone!=='off'?'안경 연결을 먼저 해제하세요.':'';
  $('disconnect').disabled=working;
  set('notice',state.phase==='moving'?(state.source==='preview'?'MCP 동작 미리보기 · 인식 횟수 제외':nod?'엄지척을 인식해 로봇이 끄덕입니다.':'손 흔들기를 인식해 MCP가 인사합니다.'):
    state.phase==='analyzing'?'Astra가 연속 사진 9장을 확인하고 있습니다.':
    paired&&(!state.message||state.source==='preview')?'안경 연결 중에는 자동 감지를 사용합니다.':
    state.message||'카메라와 API 없이 동작을 확인합니다.');
  feed();
}
async function post(path,body={}){
  const response=await fetch('/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await response.json();
  if(!response.ok) throw Error(result.error||'요청을 완료할 수 없습니다.');
  return result;
}
async function run(action){
  if(working)return;
  working=true;warning='';reflect();
  try{await action();}
  catch(e){warning=e.message;}
  finally{working=false;recording=false;reflect();}
}
function clearFrames(){
  frames=[];frameIndex=0;
  $('shot').width=0;
}
async function decodeBurst(batch){
  if(!Array.isArray(batch.frames))return [];
  return Promise.all(batch.frames.map(async (jpeg,i)=>{
    const image=new Image();
    image.src='data:image/jpeg;base64,'+jpeg;
    await image.decode();
    return {image,points:batch.hands[i]||[]};
  }));
}
function drawHand({image,points}){
  const canvas=$('shot'),ctx=canvas.getContext('2d');
  canvas.width=image.naturalWidth;
  canvas.height=image.naturalHeight;
  ctx.drawImage(image,0,0);
  const joints=points.map(p=>p.length===2?[p[0]*canvas.width,p[1]*canvas.height]:null);
  ctx.lineCap='round';
  joints.forEach((point,i)=>{
    if(!point)return;
    const start=joints[i%4===1?0:i-1];
    const tint=i>0&&i<=4?'#ffde42':'#50ffca';
    if(start){
      ctx.beginPath();ctx.moveTo(...start);ctx.lineTo(...point);
      ctx.lineWidth=6;ctx.strokeStyle='#001832aa';ctx.stroke();
      ctx.lineWidth=3;ctx.strokeStyle=tint;ctx.stroke();
    }
    ctx.beginPath();ctx.arc(...point,4.5,0,2*Math.PI);
    ctx.fillStyle=tint;ctx.fill();ctx.lineWidth=1.5;ctx.strokeStyle='#001832';ctx.stroke();
  });
}
async function update(){
  try {
    const response=await fetch('/state',{signal:AbortSignal.timeout(2200)});
    if(!response.ok) throw Error('state');
    state=await response.json();
    online=true;
    if(state.phone!=='off'&&source!=='meta') choose('meta');
    if(state.burst!==burstId){
      clearFrames();
      if(state.burst) frames=await decodeBurst(await (await fetch('/overlay')).json());
      burstId=state.burst;
    }
    sim?.pose(state.angles);
    cells.forEach(([label,bar],i)=>{
      const a=state.angles[i], [low,high]=limits[i];
      const text=a.toFixed(1)+'°';
      if(label.textContent!==text){
        label.textContent=text;
        bar.style.width=Math.max(0,Math.min(100,(a-low)/(high-low)*100))+'%';
      }
    });
  }catch{online=false;clearFrames();burstId=0;}
  reflect();
  setTimeout(update,document.hidden?1000:state.phase==='moving'?45:250);
}
setInterval(()=>{
  if(!frames.length||source!=='meta')return;
  drawHand(frames[frameIndex]);
  set('frameNumber',(frameIndex+1)+' / '+frames.length);
  frameIndex=(frameIndex+1)%frames.length;
},200);
function stop(){
  stream?.getTracks().forEach(t=>t.stop());
  stream=null;$('video').srcObject=null;recording=false;
}
function choose(value){
  stop();source=value;warning='';
  for(const choice of ['meta','webcam']) $(choice).setAttribute('aria-pressed',String(value===choice));
  reflect();
}
async function camera(){
  try{
    stream=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:960},height:{ideal:720}},audio:false});
    $('video').srcObject=stream;
    stream.getVideoTracks()[0].onended=()=>{stop();warning='카메라 연결이 끊겼습니다.';reflect();};
    await $('video').play();
  }catch{stop();throw Error('카메라를 열지 못했습니다. 브라우저의 카메라 권한을 확인하세요.');}
}
async function detect(){
  const video=$('video');
  const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
  const scale=448/Math.max(video.videoWidth,video.videoHeight);
  canvas.width=Math.round(video.videoWidth*scale);
  canvas.height=Math.round(video.videoHeight*scale);
  recording=true;reflect();
  const burst=[],start=performance.now();
  for(let i=0;i<9;i++){
    await pause(Math.max(0,start+i*200-performance.now()));
    if(!recording||document.hidden||video.readyState<2||performance.now()-start>2400)
      throw Error('촬영을 중단했습니다. 화면을 열어 둔 상태에서 다시 시도하세요.');
    ctx.drawImage(video,0,0,canvas.width,canvas.height);
    burst.push(canvas.toDataURL('image/jpeg',.76).split(',')[1]);
  }
  recording=false;
  await post('webcam',burst);
}
$('meta').onclick=()=>choose('meta');
$('webcam').onclick=()=>choose('webcam');
$('primary').onclick=()=>run(async()=>{
  if(source==='meta'){ $('pair').returnValue='';$('pair').showModal();return; }
  if(!stream)return camera();
  return detect();
});
$('launchPhone').onclick=()=>{
  $('pair').close();
  run(()=>post('connect'));
};
$('disconnect').onclick=()=>run(async()=>{if(source==='meta')await post('disconnect');else stop();clearFrames();});
$('preview').onclick=()=>run(()=>post('preview',{gesture:'wave'}));
$('nod').onclick=()=>run(()=>post('preview',{gesture:'nod'}));
$('helpButton').onclick=()=>$('guide').showModal();
$('dismiss').onclick=()=>$('guide').close();
$('expand').onclick=()=>{
  const big=$('stage').classList.toggle('expanded');
  $('expand').title=big?'뷰어 축소':'뷰어 확대';
  $('expand').setAttribute('aria-label',$('expand').title);
};
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&$('stage').classList.contains('expanded'))$('expand').click();
});
$('reset').onclick=()=>{azimuth=-.86;tilt=.27;sim?.view();};
$('out').onclick=()=>sim?.zoom(1/1.18);
$('in').onclick=()=>sim?.zoom(1.18);
$('arm').onkeydown=e=>{
  if(!e.key.startsWith('Arrow'))return;
  e.preventDefault();
  azimuth+=e.key==='ArrowRight'?.15:e.key==='ArrowLeft'?-.15:0;
  tilt=Math.max(.04,Math.min(1.42,tilt+(e.key==='ArrowUp'?.1:e.key==='ArrowDown'?-.1:0)));
  sim?.view(azimuth,tilt);
};
window.addEventListener('pagehide',stop);
update();
try{
  const {createArm}=await import('/robot.js');
  sim=await createArm($('arm'));
  if(state.angles)sim.pose(state.angles);
  $('loading').hidden=true;
}catch(error){
  console.error(error);
  set('loading','3D 모델을 열 수 없습니다. WebGL 지원을 확인하세요.');
}
