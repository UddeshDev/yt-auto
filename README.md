# YT Auto — free YouTube automation

Ek run = ek pura video: topic → script → voiceover → captions → visuals → render → thumbnail → YouTube upload.
Sab kuch GitHub Actions ke free runner par chalta hai. Aapka PC band rahe to bhi kaam chalta rehta hai, aur koi paid tool nahi chahiye.

## Ek run mein kya hota hai

1. `content_plan.json` se agla unused topic uthta hai
2. Gemini free tier se Hinglish script banti hai
3. `edge-tts` free neural voice se voiceover banta hai (koi API key nahi)
4. Captions apne aap lagti hain
5. Visuals: asli stock clips (Pixabay) background mein, ya `assets/<topic-id>/` ki recording, warna automated cards
6. ffmpeg se 1080p video render hota hai + thumbnail banti hai
7. YouTube Data API se upload hota hai (default `private` — aap dekh ke publish karenge)

Har stage file-based hai, isliye beech mein fail ho to dobara chalane par wahi stage se aage badhta hai.

## Pehli baar setup (ek hi baar)

1. **Secrets** — repo → Settings → Secrets and variables → Actions mein ye add karein:
   - `GEMINI_API_KEY` — aistudio.google.com se free
   - `PIXABAY_KEY` ya `PEXELS_KEY` — dono free; jo bhi mile wahi chalega (stock footage ke liye)
   - `YT_CLIENT_ID`, `YT_CLIENT_SECRET` — Google Cloud Console → OAuth client ("TVs and Limited Input devices")
   - `YT_REFRESH_TOKEN` — `tools/auth_device.py` chala kar milta hai
2. **Actions on** — repo → Actions tab → workflow enable.
3. **Test run** — Actions → `daily-video` → Run workflow → `dry_run: true`. Pehle ye chalaiye, video artifact mein milega.

YouTube secrets na hon to pipeline upload skip kar deta hai — video phir bhi ban jaata hai.

## Roz ka schedule

`.github/workflows/daily.yml` mein cron `30 3 * * *` = roz 09:00 IST.
Manual run: Actions → `daily-video` → Run workflow (topic id, privacy, dry_run ke saath).

## Screen recording kaise jodein

`assets/<topic-id>/` folder banaiye (topic id `content_plan.json` se), usme clips daal dein:

```
assets/inv-01/1.mp4
assets/inv-01/2.mp4
...
```

Clip na ho to video cards se ban jayegi — recording baad mein bhi add kar sakte hain, bas us topic ko dobara run karein (`topic: inv-01`).

Background music chahiye to `assets/music/` mein ek mp3 daal dein (volume `config.yaml` se).

## Badalne layak settings

- `config.yaml` — voice, video size, privacy, tags, music volume, captions on/off
- `content_plan.json` — 30 topics (id, title, promise); naye topics yahin add karein
- `pipeline.py` — pipeline ka pura code, stages alag-alag functions mein

## Publish gate

Default `privacy: private` hai: video draft ki tarah upload hota hai, aap YouTube Studio mein dekh ke publish karte hain.
Chaho to `config.yaml` ya manual run mein `unlisted`/`public` kar dein — pehle 20-30 videos draft rakhna behtar hai.

## AI disclosure

Video mein realistic AI scenes ya cloned voice ho to `config.yaml` mein `synthetic_media: true` kar dein — YouTube usse "altered content" ke roop mein dikhata hai.
AI se likha script ya AI voiceover (aapki asli recording ke saath) ke liye ye flag zaroori nahi.

## Troubleshooting

- **Run fail — `ffmpeg`** — workflow khud ffmpeg install karta hai; dobara run karein.
- **Script stage demo par chala** — `GEMINI_API_KEY` secret missing ya model name badal gaya; run log mein `HTTP 4xx` dekhein.
- **Upload skip** — YouTube secrets missing; video artifact se download kar lein.
- **Voice fail** — edge-tts ko network chahiye; retry usually kaam karta hai.
