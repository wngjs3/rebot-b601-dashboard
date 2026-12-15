import * as T from 'three';
import { OrbitControls } from '/OrbitControls.js';
import { STLLoader } from '/STLLoader.js';

const vector = (node, attr) => node.getAttribute(attr).split(/\s+/).map(Number);
const UP = new T.Vector3(0, 0, 1);
const xyz = (node, name) => new T.Vector3(...vector(node,name));
export async function createArm(canvas) {
  const scene = new T.Scene();
  const renderer = new T.WebGLRenderer({canvas, antialias:true, alpha:true});
  renderer.setPixelRatio(Math.min(2,devicePixelRatio));
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFShadowMap;
  const camera=new T.OrthographicCamera(-.5,.5,.5,-.5,.01,8);
  camera.up.copy(UP);
  const controls=new OrbitControls(camera,canvas);
  controls.enablePan=false;
  controls.minZoom=.56;
  controls.maxZoom=3.5;
  controls.minPolarAngle=.1;
  controls.maxPolarAngle=Math.PI*.49;
  controls.rotateSpeed=.62;
  const hemi=new T.HemisphereLight(0xffffff,0x94a8cb,1.75);
  hemi.position.set(0,0,2);
  scene.add(hemi);
  function lamp(position, strength, shade) {
    const light=new T.DirectionalLight(shade,strength);
    light.position.set(...position);
    scene.add(light);
    return light;
  }
  const key=lamp([.64,-.8,1.65],2.1,0xfffbf7);
  key.castShadow=true;
  key.shadow.mapSize.set(2048,2048);
  Object.assign(key.shadow.camera,{left:-.9,right:.9,top:.9,bottom:-.9,near:.1,far:4});
  key.shadow.normalBias=.001;
  key.shadow.bias=-.00012;
  key.shadow.radius=4;
  lamp([-.2,1.4,.76],2.15,0xc6e1ff);
  lamp([-1,-.45,.2],.6,0xffffff);
  const floor=new T.Mesh(new T.PlaneGeometry(4,4),new T.ShadowMaterial({opacity:.115,color:0x183265}));
  floor.position.z=-.002;
  floor.receiveShadow=true;
  scene.add(floor);
  // The tabletop grid fades with distance from the base in model space.
  const grid=new T.Mesh(new T.PlaneGeometry(4,4),new T.ShaderMaterial({
    transparent:true,depthWrite:false,
    vertexShader:`varying vec2 v;void main(){v=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader:`varying vec2 v;
      void main(){vec2 q=v*12.; vec2 d=abs(fract(q-.5)-.5)/fwidth(q);
        float lines=1.-smoothstep(.0,.98,min(d.x,d.y));
        float fade=1.-smoothstep(.22,1.23,length(v));
        float nearBase=.24*exp(-dot(v,v)*120.);
        gl_FragColor=vec4(.34,.46,.63,nearBase+lines*.21*fade);}`
  }));
  grid.position.z=-.003;
  scene.add(grid);
  const halo=new T.Mesh(new T.RingGeometry(.126,.127,128),new T.MeshBasicMaterial(
    {color:0x3772ff,transparent:true,opacity:.52,side:T.DoubleSide}));
  scene.add(halo);
  const xml=new DOMParser().parseFromString(await (await fetch('/arm.urdf')).text(),'application/xml');
  const links=new Map(), joints=[], loader=new STLLoader();
  const ink=0x263345, blue=0x3066ed, pearl=0xd9e1ee, metal=0x8798ae;
  const palette={base_link:ink,link1:blue,link2:pearl,link3:pearl,link4:blue,link5:pearl,
                 link6:metal,gripper_end:ink,gripper_left:metal,gripper_right:metal};
  await Promise.all([...xml.querySelectorAll('robot > link')].map(async node=>{
    const name=node.getAttribute('name');
    const geometry=await loader.loadAsync('/'+node.querySelector('visual mesh').getAttribute('filename'));
    geometry.computeVertexNormals();
    const material=new T.MeshStandardMaterial({color:palette[name],metalness:.23,roughness:.43});
    const mesh=new T.Mesh(geometry,material);
    mesh.castShadow=mesh.receiveShadow=true;
    mesh.name=name;
    links.set(name,mesh);
  }));
  scene.add(links.get('base_link'));
  for(const joint of xml.querySelectorAll('robot > joint')){
    const origin=joint.querySelector('origin'),frame=new T.Group();
    frame.position.copy(xyz(origin,'xyz'));
    frame.rotation.set(...vector(origin,'rpy'),'ZYX');
    links.get(joint.querySelector('parent').getAttribute('link')).add(frame);
    const link=links.get(joint.querySelector('child').getAttribute('link'));
    frame.add(link);
    if(joint.getAttribute('type')==='revolute'){
      joints.push({link,axis:xyz(joint.querySelector('axis'),'xyz').normalize()});
    }
  }
  if(joints.length!==6) throw Error('Invalid B601-RS model');
  // Virtual pickup and delivery fixtures at the two simulated gripper stops.
  const pickup=new T.Vector3(-.113,.260,.127), delivery=new T.Vector3(.109,.261,.127);
  const cup=new T.Group();
  scene.add(cup);
  function part(parent,geometry,color,z){
    const mesh=new T.Mesh(geometry,new T.MeshStandardMaterial({color,side:T.DoubleSide}));
    mesh.position.z=z;
    mesh.castShadow=mesh.receiveShadow=true;
    parent.add(mesh);
    return mesh;
  }
  const fixtures=[];
  for(const p of [pickup,delivery]){
    const stand=new T.Group();
    stand.position.set(p.x,p.y,0);
    scene.add(stand);
    fixtures.push(stand);
    part(stand,new T.CylinderGeometry(.056,.062,.08,48),0xc5d2e5,.04).rotation.x=Math.PI/2;
    part(stand,new T.CylinderGeometry(.056,.056,.004,48),p===pickup?0x5879cc:0x129989,.082).rotation.x=Math.PI/2;
  }
  part(cup,new T.CylinderGeometry(.036,.026,.086,64,1,true),0xff8e30,0).rotation.x=Math.PI/2;
  part(cup,new T.TorusGeometry(.036,.0025,10,64),0xfff1dc,.043);
  part(cup,new T.CircleGeometry(.026,48),0xed7424,-.042);
  cup.position.copy(pickup);
  let carrying=false, delivered=false, active=false;
  const target=new T.Vector3(0,-.012,.237);
  let dirty=true, reach=0;
  function frame(){
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h) return;
    const half=Math.max(.335 + .166*reach, .365*h/w);
    Object.assign(camera,{top:half,bottom:-half,left:-half*w/h,right:half*w/h});
    camera.updateProjectionMatrix();
    dirty=true;
  }
  function resize(){
    frame();
    renderer.setSize(Math.min(2300,canvas.parentElement.clientWidth),Math.min(1600,canvas.parentElement.clientHeight),false);
    dirty=true;
  }
  const observer=new ResizeObserver(resize);
  observer.observe(canvas);
  controls.addEventListener('change',()=>{dirty=true;});
  function view(az=-.86,tilt=.27){
    controls.target.copy(target);
    controls.target.z+=.119*reach;
    camera.position.set(-Math.sin(az)*Math.cos(tilt),-Math.cos(az)*Math.cos(tilt),Math.sin(tilt))
      .multiplyScalar(2).add(controls.target);
    camera.zoom=1;
    camera.updateProjectionMatrix();
    controls.update();
    dirty=true;
  }
  function zoom(step){
    camera.zoom=T.MathUtils.clamp(camera.zoom*step,controls.minZoom,controls.maxZoom);
    camera.updateProjectionMatrix();
    dirty=true;
  }
  let now=[],goal=[];
  function render(){
    requestAnimationFrame(render);
    if(document.hidden||!goal.length) return;
    for(let i=0;i<joints.length;i++){
      const diff=goal[i]-now[i];
      if(!dirty && !diff) continue;
      now[i]=Math.abs(diff)<.01 ? goal[i] : now[i]+diff*.36;
      const {link,axis}=joints[i];
      link.quaternion.setFromAxisAngle(axis,T.MathUtils.degToRad(now[i]));
      dirty=true;
    }
    if(!dirty) return;
    const tip=links.get('gripper_end').getWorldPosition(new T.Vector3());
    tip.z-=.045;
    if(active && !delivered && tip.distanceTo(pickup)<.017) carrying=true;
    if(carrying && tip.distanceTo(delivery)<.017){delivered=true;carrying=false;}
    cup.position.copy(delivered?delivery:carrying?tip:pickup);
    // Follow the measured elevation of the wrist. Keep the base at a stable screen height.
    const wrist=links.get('link5').getWorldPosition(new T.Vector3());
    const lift=T.MathUtils.clamp((wrist.z-.388)/.223,0,1);
    if(Math.abs(lift-reach)>.0001){
      const delta=.119*(lift-reach);
      camera.position.z+=delta;
      controls.target.z+=delta;
      reach=lift;
      frame();
    }
    renderer.render(scene,camera);
    dirty=false;
  }
  view();resize();render();
  return {pose(q,state){
    const moving=state.gesture==='handoff'&&state.phase==='moving';
    if(!now.length && (state.deliveries>0 || (state.gesture==='handoff' && state.phase==='done'))) delivered=true;
    if(moving&&!active){delivered=false;carrying=false;dirty=true;}
    if(!moving&&active){carrying=false;delivered=state.phase==='done';dirty=true;}
    active=moving;
    if(!now.length){now=q.slice();dirty=true;}
    goal=q;
  }, view,zoom};
}
