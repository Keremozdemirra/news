import sys, time, numpy as np, mlx.core as mx, soundfile as sf, resource
from huggingface_hub import snapshot_download
from mlx_audio.tts.utils import load_model
print(mx.metal.is_available(), mx.device_info() if hasattr(mx,'device_info') else mx.metal.device_info(), flush=True)
mx.set_cache_limit(int(5e8)); t0=time.time()
m = load_model(snapshot_download("mlx-community/VoxCPM2-4bit", revision="dc9e5c187858da5f4a13dc4c247e297339216381")); print('load', round(time.time()-t0,1), flush=True)
y,sr=sf.read('assets/voice/curious.flac'); sf.write('/tmp/ref.wav',y,sr)
T = "That's a pigeon on the Moon, and he's about to jump. He gets about six times higher than he would at home. The flapping isn't helping much, because there's basically no air up here. "
L=["Amazon has set the third season of Fallout for the summer of 2027 on Prime Video.","The company confirmed the date on Thursday, and says filming finished in October.","The second season drew 83 million viewers worldwide, according to Amazon."]
for i,t in enumerate(L):
    t0=time.time(); mx.random.seed(404); p=[]
    for x in m.generate(text=t, ref_audio='/tmp/ref.wav', prompt_audio='/tmp/ref.wav', prompt_text=T, inference_timesteps=int(sys.argv[1]), max_tokens=int(60+5*len(t.split())), verbose=False): p.append(np.array(x.audio).reshape(-1)); r=x.sample_rate
    y=np.clip(np.concatenate(p),-1,1); sf.write(f'out{sys.argv[1]}_{i}.wav',y,int(r)); d=len(y)/r; w=time.time()-t0
    print(i, round(d,2),'s audio', round(w,1),'s wall rtf',round(w/d,1),'rss',resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e9, flush=True)
