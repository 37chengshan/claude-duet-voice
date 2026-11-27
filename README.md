# Voice hand-off

Narration clips for videos made with intuition-studio.

Push `voice/<episode>/lines.txt` (one numbered line per clip, `001  [S01] text`, optional first line `# voice: tide`)
and the **voice** workflow makes `001.wav`, `002.wav`, … with DeepSeek's voice and commits them back with `manifest.json`.
A clip is remade only when its line changes. If a line fails, `voice/<episode>/error.txt` says why.

The workflow needs the repository secret `DEEPSEEK_API_KEY` (Settings → Secrets and variables → Actions).
The key is never printed or committed.

This repo is public: anything pushed here can be seen by anyone.
