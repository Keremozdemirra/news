import time, soundfile as sf, torch, numpy as np
from voxcpm import VoxCPM
torch.set_num_threads(4); t0=time.time()
m=VoxCPM.from_pretrained("openbmb/VoxCPM2", load_denoiser=False, optimize=False); print('load',round(time.time()-t0,1),flush=True)
y,sr=sf.read('assets/voice/curious.flac'); sf.write('/tmp/ref.wav',y,sr)
T = "That's a pigeon on the Moon, and he's about to jump. He gets about six times higher than he would at home. The flapping isn't helping much, because there's basically no air up here. "
for i,t in enumerate(["Amazon has set the third season of Fallout for the summer of 2027 on Prime Video.","The second season drew 83 million viewers worldwide, according to Amazon."]):
    t0=time.time(); y=m.generate(text=t,prompt_wav_path='/tmp/ref.wav',prompt_text=T,reference_wav_path='/tmp/ref.wav',cfg_value=2.0,inference_timesteps=10)
    d=len(y)/m.tts_model.sample_rate; sf.write(f'cpu_{i}.wav',y,m.tts_model.sample_rate); w=time.time()-t0; print(i,round(d,2),round(w,1),'rtf',round(w/d,1),flush=True)
