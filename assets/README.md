# assets — screen recordings

Har topic ke liye ek folder, folder ka naam = topic id (content_plan.json se).

Example:
```
assets/inv-01/
  1.mp4        <- pehla section
  2.mp4
  3.mp4
  ...
demo.mp4       <- ya ek hi poori recording (sections par apne aap baant di jayegi nahi — ek hi clip loop hoga)
```

- File ho to video usi clip se banti hai; na ho to automated cards se banti hai.
- Clip jitna bhi lamba ho, section ki awaaz ke hisaab se trim/loop ho jata hai.
- `assets/music/` mein ek mp3 daal dein to background music apne aap mix hoga (volume config.yaml se).
