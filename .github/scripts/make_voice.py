#!/usr/bin/env python3
"""Make DeepSeek voice clips for every episode in voice/<slug>/lines.txt.

lines.txt: optional header lines starting with '#' (e.g. '# voice: tide'), then one line per clip:
    001  [S01] 一个班，23 个人。
Clip NNN.wav is the line numbered NNN. voice/<slug>/manifest.json records what each clip says, so a clip is
remade only when its line changes. On an error, voice/<slug>/error.txt says which line failed and why.
Only standard-library Python. The API key is read from DEEPSEEK_API_KEY and never printed or written.
"""
import glob, hashlib, json, os, re, sys, time, urllib.error, urllib.request, wave

URL = os.environ.get('DEEPSEEK_TTS_URL', 'https://api.deepseek.com/v1/tools/tts')  # override only for local tests
VOICES = ('stella', 'tide')
RATE = 24000          # DeepSeek pcm: 16-bit mono 24 kHz
DIG = '零一二三四五六七八九'

def cn_int(n):
    n = int(n)
    if n == 0: return '零'
    def four(k):
        out, zero = '', False
        for i, u in ((1000, '千'), (100, '百'), (10, '十'), (1, '')):
            d = k // i % 10
            if d: out += ('零' if zero and out else '') + DIG[d] + u; zero = False
            elif out: zero = True
        return out
    hi, lo = divmod(n, 10000)
    s = (four(hi) + '万' + ('零' if 0 < lo < 1000 else '') if hi else '') + (four(lo) if lo else '')
    return s[1:] if s.startswith('一十') else s

def cn_num(m):
    t = m.group(0).replace(',', '')
    pct = t.endswith('%'); t = t.rstrip('%')
    a, _, b = t.partition('.')
    s = cn_int(a) + ('点' + ''.join(DIG[int(c)] for c in b) if b else '')
    return ('百分之' + s) if pct else s

def speakable(text):
    """Same rule as intuition-studio's voiceover.py: numbers spelled out in Mandarin, quotes dropped."""
    text = re.sub(r'[“”"「」『』]', '', text)
    text = text.replace('≈', '约').replace('~', '约')
    text = re.sub(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?%?|\d+(?:\.\d+)?%?', cn_num, text)
    return re.sub(r'(?<=[　-鿿＀-￯])\s+|\s+(?=[　-鿿＀-￯])', '', text)

def parse(path):
    voice, lines = 'stella', {}
    for raw in open(path, encoding='utf-8'):
        s = raw.strip()
        if not s: continue
        if s.startswith('#'):
            m = re.match(r'#\s*voice\s*:\s*(\w+)', s)
            if m: voice = m.group(1)
            continue
        m = re.match(r'(\d{1,3})\s+(?:\[[^\]]*\]\s*)?(.+)$', s)
        if not m: raise ValueError(f'cannot read line: {s[:80]}')
        lines[int(m.group(1))] = m.group(2).strip()
    if voice not in VOICES: raise ValueError(f'voice must be one of {", ".join(VOICES)}, not {voice}')
    if not lines: raise ValueError('no lines')
    return voice, lines

class Fail(Exception): pass

def tts(key, text, voice):
    body = json.dumps({'text': text, 'voice_id': voice, 'format': 'pcm', 'filter_markdown': False}).encode()
    for attempt in range(6):
        req = urllib.request.Request(URL, data=body, method='POST',
                                     headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                pcm = r.read()
            if len(pcm) < 2400 or len(pcm) % 2:
                if attempt < 5: time.sleep(2 ** attempt); continue
                raise Fail(f'DeepSeek returned only {len(pcm)} bytes (cut-off response)')
            return pcm
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode('utf-8', 'replace').replace(key, '***')
            if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                time.sleep(2 ** attempt); continue
            hint = {400: 'no readable text, or the line did not pass content review: reword it',
                    401: 'the key was refused: check the DEEPSEEK_API_KEY secret',
                    402: 'the DeepSeek account has no balance'}.get(e.code, '')
            raise Fail(f'HTTP {e.code}. {hint} {msg}'.strip())
        except urllib.error.URLError as e:
            if attempt < 5: time.sleep(2 ** attempt); continue
            raise Fail(f'could not reach DeepSeek: {e.reason}')

def digest(voice, spoken):
    return hashlib.sha256(f'{voice}|{spoken}'.encode()).hexdigest()[:16]

def needs_work(d, lt):
    """Auto mode (on push): an episode needs clips when its lines.txt differs from what manifest.json last saw,
    or it has no manifest and no clips yet. Folders made by hand (clips, no manifest) are left alone."""
    mf = os.path.join(d, 'manifest.json')
    if not os.path.exists(mf): return not glob.glob(os.path.join(d, '*.wav'))
    m = json.load(open(mf, encoding='utf-8'))
    return m.get('lines_sha') != hashlib.sha256(open(lt, 'rb').read()).hexdigest()[:16] or not m.get('complete')

def main():
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not key: sys.exit('DEEPSEEK_API_KEY secret is not set (Settings > Secrets and variables > Actions)')
    only = [s for s in os.environ.get('ONLY_SLUG', '').split(',') if s.strip()]
    failed, made_total = False, 0
    for lt in sorted(glob.glob('voice/*/lines.txt')):
        d = os.path.dirname(lt); slug = os.path.basename(d)
        if only and slug not in only: continue
        if not only and not needs_work(d, lt): continue
        mf, err = os.path.join(d, 'manifest.json'), os.path.join(d, 'error.txt')
        try:
            voice, lines = parse(lt)
        except ValueError as e:
            open(err, 'w', encoding='utf-8').write(f'{slug}: {e}\n'); print(f'{slug}: {e}'); failed = True; continue
        man = json.load(open(mf, encoding='utf-8')) if os.path.exists(mf) else {}
        clips = man.get('clips', {})
        made, kept, billed = 0, 0, 0
        try:
            for n, text in sorted(lines.items()):
                spoken = speakable(text)
                h, wav = digest(voice, spoken), os.path.join(d, f'{n:03}.wav')
                if clips.get(f'{n:03}', {}).get('hash') == h and os.path.exists(wav): kept += 1; continue
                pcm = tts(key, spoken, voice)
                with wave.open(wav, 'wb') as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)
                clips[f'{n:03}'] = {'hash': h, 'text': text, 'spoken': spoken, 'seconds': round(len(pcm) / 2 / RATE, 2)}
                made += 1; billed += sum(2 if '一' <= c <= '鿿' else 1 for c in spoken)
                print(f'{slug} {n:03} ok ({clips[f"{n:03}"]["seconds"]} s)')
        except Fail as e:
            open(err, 'w', encoding='utf-8').write(f'{slug} line {n:03} ({text}): {e}\n')
            print(f'{slug} line {n:03} failed: {e}'); failed = True
        for k in list(clips):                       # drop clips whose line was removed
            if int(k) not in lines:
                clips.pop(k)
                if os.path.exists(os.path.join(d, f'{k}.wav')): os.remove(os.path.join(d, f'{k}.wav'))
        man = {'slug': slug, 'voice': voice, 'lines': len(lines), 'lines_sha': hashlib.sha256(open(lt, 'rb').read()).hexdigest()[:16],
               'complete': all(clips.get(f'{n:03}', {}).get('hash') == digest(voice, speakable(t)) for n, t in lines.items()),
               'clips': dict(sorted(clips.items()))}
        if man['complete'] and os.path.exists(err): os.remove(err)
        json.dump(man, open(mf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f'{slug}: {made} made, {kept} unchanged, ~{billed} billed chars, complete={man["complete"]}')
        made_total += made
    # never let the key reach the repo
    for f in glob.glob('voice/**/*', recursive=True):
        if os.path.isfile(f) and key.encode() in open(f, 'rb').read():
            os.remove(f); sys.exit(f'stopped: the key appeared in {f}; removed it, nothing committed')
    sys.exit(1 if failed else 0)

if __name__ == '__main__':
    main()
