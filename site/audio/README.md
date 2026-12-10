# 自作曲の置き場所

ここに曲ファイル（mp3 / m4a / ogg / wav）を置いて、`playlist.json` に書き足すと、
画面の `AUDIO` ボタンに「TRACKS」チャンネルが現れ、順番に再生されます。

```json
[
  { "title": "beeptaro - Briefing Room", "file": "briefing-room.mp3" },
  { "title": "beeptaro - Night Shift",   "file": "night-shift.mp3" }
]
```

- ファイル名は英数字と `- _ .` だけにしてください
- GitHub は1ファイル100MBまで。1曲数MBのmp3なら問題ありません
- 効果音（ロックオン音など）は曲の上にも重なって鳴ります
