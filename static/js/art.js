// A procedural point-cloud illustration. These coordinates contain no face samples.
function drawFace(canvas) {
  const ctx = canvas.getContext('2d'), w = canvas.width = 420, h = canvas.height = 275;
  ctx.clearRect(0, 0, w, h);
  for (let lat = -1.42; lat < 1.47; lat += .056) {
    for (let lon = -1.65; lon < 1.65; lon += .067) {
      const y = Math.sin(lat), x = Math.cos(lat)*Math.sin(lon)*(y > 0 ? 1-.22*y : 1);
      let z = Math.cos(lat)*Math.cos(lon);
      const bump = (cx, cy, a, b) => Math.exp(-((x-cx)**2/a + (y-cy)**2/b));
      z += .43*bump(0,.08,.013,.10) - .21*(bump(-.35,-.14,.035,.015)+bump(.35,-.14,.035,.015)) + .12*bump(0,.44,.09,.006);
      const px = 216+83*(x*.9+z*.43), py=136+116*y-4*z;
      ctx.fillStyle = 'rgba(128,244,214,'+Math.max(.12,.2+.66*z)+')';
      ctx.beginPath(); ctx.arc(px,py,.65+.5*Math.max(0,z),0,Math.PI*2); ctx.fill();
    }
  }
  ctx.strokeStyle='#7ae5c8';ctx.lineWidth=1.5;
  for (const [x,y,s,t] of [[123,30,1,1],[322,30,-1,1],[123,247,1,-1],[322,247,-1,-1]]) {
    ctx.beginPath();ctx.moveTo(x+s*18,y);ctx.lineTo(x,y);ctx.lineTo(x,y+t*18);ctx.stroke();
  }
}
document.querySelectorAll('.face-art').forEach(drawFace);
