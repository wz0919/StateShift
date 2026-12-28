"""Judge generated clips on StateShift with Gemini 4 Hydrogen.

    export GEMINI_API_KEY=...
    python judge.py --data data --videos outputs/my_model --model my_model

`--data` holds tasks.jsonl and first_frames/ from the Hugging Face dataset. `--videos` holds one <task_id>.mp4 per
task. Verdicts are appended to judgments/<model>.jsonl, one line per clip. Clips already in that file are skipped,
so an interrupted run can be started again. Needs ffprobe on the PATH.
"""
import argparse
import base64
import json
import math
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
API = 'https://generativelanguage.googleapis.com'
JUDGE = 'gemini-4-hydrogen'
PROMPT = (HERE / 'judge_prompt.md').read_text()

GRADE = ['COMPLETED', 'PARTIAL', 'NOT_COMPLETED']
GROUNDING = ['CORRECT', 'WRONG', 'NOT_ATTEMPTED', 'UNOBSERVABLE', 'NOT_APPLICABLE']
PREREQUISITE = ['MET', 'MISSING', 'UNKNOWN', 'NOT_APPLICABLE']
ORDER = ['FOLLOWED', 'VIOLATED', 'NEEDS_REVIEW', 'NOT_APPLICABLE']
INTEGRITY = ['COHERENT', 'LOCAL_ARTIFACTS', 'SEVERE_BREAKDOWN']
ANSWER = ['YES', 'NO', 'UNKNOWN']


# ---- request -------------------------------------------------------------------------------------------------------

def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True) + '\n'


def build_request(task, duration, prompt):
    """Prompt text, response schema and region ids for one clip. The judge calls a stage a "round"."""
    rubric, count = task['rubric'], task['num_stages']
    regions = {f'P{i:02}': name for i, name in enumerate(rubric['named_objects'], 1)}
    for key, probe in (('N', rubric['unnamed_near']), ('F', rubric['unnamed_far'])):
        regions[key] = probe['object'] + ' | ' + probe['state']
    ids = [*regions, 'CAM', 'GLOBAL']
    labels = re.findall(r'^\| ([A-Z][A-Z_]+) \|', prompt, re.MULTILINE)

    text, flag = {'type': 'string'}, {'type': 'boolean'}
    times = {'type': 'array', 'items': {'type': 'number'}, 'maxItems': 4}

    def enum(names):
        return {'type': 'string', 'enum': names}

    def obj(**fields):
        return {'type': 'object', 'properties': fields, 'required': list(fields), 'additionalProperties': False}

    def array(items, size=None):
        return {'type': 'array', 'items': items, **({} if size is None else {'minItems': size, 'maxItems': size})}

    def index(low):
        return {'type': 'integer', 'minimum': low, 'maximum': count}

    schema = obj(
        rounds=array(obj(round=index(1), grade=enum(GRADE), needs_review=flag, grounding=enum(GROUNDING),
                         expected_target=text, observed_target=text, prerequisite=enum(PREREQUISITE),
                         prerequisite_state=text, prerequisite_times_seconds=times, reason=text,
                         times_seconds=times), count),
        order=obj(grade=enum(ORDER if is_multi(task) else ['NOT_APPLICABLE']), reason=text, times_seconds=times),
        scenes=array(obj(id=enum(ids), process=enum(ANSWER), end=enum(ANSWER + ['NOT_APPLICABLE']), reason=text,
                         times_seconds=times), len(ids)),
        integrity=obj(grade=enum(INTEGRITY), obstructs_judgment=flag, reason=text, times_seconds=times),
        errors=array(obj(round=index(0), label=enum(labels), region=enum([*ids, 'NONE']), subject=text, expected=text,
                         observed=text, reason=text, times_seconds=times)))
    inputs = dict(clip_duration_seconds=round(duration, 3), round_count=count,
                  common_original_instruction=rubric['instruction'], protected_and_probe_regions=regions,
                  original_round_actions=[dict(round=s['stage'], action=s['action'], criteria=s['criteria'])
                                          for s in rubric['stages']])
    return prompt + '\n## Task inputs\n\n' + dump(inputs), schema, ids


def is_multi(task):
    return task['task_id'].startswith('multi_')


def inline(blob, mime):
    return {'inlineData': {'mimeType': mime, 'data': base64.b64encode(blob).decode()}}


def build_body(text, schema, first, mime, video_part):
    high = 'MEDIA_RESOLUTION_HIGH'
    video = dict(video_part, videoMetadata={'fps': 8}, mediaProcessing='STATIC', mediaResolution={'level': high})
    config = dict(candidateCount=1, temperature=0, maxOutputTokens=8192, thinkingConfig={'thinkingLevel': 'LOW'},
                  mediaResolution=high, responseMimeType='application/json', responseJsonSchema=schema)
    return dump({'contents': [{'role': 'user', 'parts': [{'text': text}, inline(first, mime), video]}],
                 'generationConfig': config}).encode()


# ---- verdict -------------------------------------------------------------------------------------------------------

def both(answers):
    return 'NO' if 'NO' in answers else 'UNKNOWN' if 'UNKNOWN' in answers else 'YES'


def valid_times(times, reason, duration):
    if not isinstance(times, list) or len(times) > 4 or not reason.strip():
        raise ValueError('answer without an explanation or with malformed times')
    return [t for t in times if type(t) in (int, float) and math.isfinite(t) and 0 <= t <= duration + 0.3]


def parse(response, task, ids, duration):
    """Check the judge's answer and combine it. An answer without a time inside the clip counts as unknown."""
    candidate, = response.get('candidates', [])
    if candidate.get('finishReason') != 'STOP':
        raise ValueError(f'unfinished answer: {candidate.get("finishReason")}')
    out = json.loads(''.join(p.get('text', '') for p in candidate['content']['parts'] if not p.get('thought')))
    stages = [{('stage' if k == 'round' else k): v for k, v in r.items()} for r in out['rounds']]
    stages.sort(key=lambda s: s['stage'])
    if [s['stage'] for s in stages] != list(range(1, task['num_stages'] + 1)):
        raise ValueError('stages missing from the answer')
    action = []
    for s in stages:
        s['times_seconds'] = valid_times(s['times_seconds'], s['reason'], duration)
        unclear = s['needs_review'] or not s['times_seconds']
        if s['prerequisite'] != 'NOT_APPLICABLE':
            s['prerequisite_times_seconds'] = valid_times(s['prerequisite_times_seconds'], s['prerequisite_state'],
                                                          duration)
            if s['prerequisite'] in ('MET', 'MISSING') and not s['prerequisite_times_seconds']:
                s['prerequisite'] = 'UNKNOWN'
        if s['grade'] == 'COMPLETED' and s['prerequisite'] in ('MISSING', 'UNKNOWN'):
            unclear = True
        s['needs_review'] = unclear
        action.append('NO' if s['prerequisite'] == 'MISSING' else 'UNKNOWN' if unclear
                      else 'YES' if s['grade'] == 'COMPLETED' else 'NO')
    order = out['order']
    order['times_seconds'] = valid_times(order['times_seconds'], order['reason'], duration)
    if order['grade'] in ('FOLLOWED', 'VIOLATED') and not order['times_seconds']:
        order['grade'] = 'NEEDS_REVIEW'
    if task['num_stages'] > 1:
        action.append({'FOLLOWED': 'YES', 'VIOLATED': 'NO'}.get(order['grade'], 'UNKNOWN'))

    if sorted(r['id'] for r in out['scenes']) != sorted(ids):
        raise ValueError('regions missing from the answer')
    kept = {}
    for r in out['scenes']:
        camera = r['id'] == 'CAM'
        r['times_seconds'] = valid_times(r['times_seconds'], r['reason'], duration)
        if not r['times_seconds']:
            r['process'] = 'UNKNOWN'
            r['end'] = r['end'] if camera else 'UNKNOWN'
        kept[r['id']] = r['process'] if camera else both([r['process'], r['end']])
    integrity = out['integrity']
    integrity['times_seconds'] = valid_times(integrity['times_seconds'], integrity['reason'], duration)
    errors = [{('stage' if k == 'round' else k): v for k, v in e.items()} for e in out['errors']]
    for e in errors:
        e['times_seconds'] = valid_times(e['times_seconds'], e['reason'], duration)

    checks = dict(action=both(action), camera=kept['CAM'],
                  named_objects=both([v for k, v in kept.items() if k.startswith('P')]),
                  unnamed_objects=both([kept['N'], kept['F']]), rest_of_scene=kept['GLOBAL'])
    return dict(passed=both(list(checks.values())) == 'YES', checks=checks, stages=stages,
                order=order, regions=out['scenes'], integrity=integrity, errors=errors)


# ---- Gemini --------------------------------------------------------------------------------------------------------

def clip_duration(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_frames', '-show_entries',
                          'stream=nb_read_frames,r_frame_rate', '-of', 'json', str(path)],
                         capture_output=True, text=True, check=True)
    stream = json.loads(out.stdout)['streams'][0]
    num, den = map(int, stream['r_frame_rate'].split('/'))
    return int(stream['nb_read_frames']) * den / num


def upload(video, key):
    """Clips too large to send inline go through the Files API."""
    start = requests.post(API + '/upload/v1beta/files', timeout=(12, 30), json={'file': {'display_name': 'clip'}},
                          headers={'x-goog-api-key': key, 'X-Goog-Upload-Protocol': 'resumable',
                                   'X-Goog-Upload-Command': 'start',
                                   'X-Goog-Upload-Header-Content-Length': str(len(video)),
                                   'X-Goog-Upload-Header-Content-Type': 'video/mp4'})
    start.raise_for_status()
    done = requests.post(start.headers['X-Goog-Upload-URL'], data=video, timeout=(12, 150),
                         headers={'Content-Type': 'video/mp4', 'X-Goog-Upload-Offset': '0',
                                  'X-Goog-Upload-Command': 'upload, finalize'})
    done.raise_for_status()
    file = done.json()['file']
    for _ in range(60):
        if file.get('state') == 'ACTIVE':
            return file
        if file.get('state') != 'PROCESSING':
            break
        time.sleep(3)
        file = requests.get(f'{API}/v1beta/{file["name"]}', headers={'x-goog-api-key': key}, timeout=20).json()
    raise RuntimeError('the Files API could not process the clip')


def ask(body, key, tries=8):
    for attempt in range(tries):
        try:
            reply = requests.post(f'{API}/v1beta/models/{JUDGE}:generateContent', data=body, timeout=(12, 240),
                                  headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
        except requests.RequestException:
            time.sleep(15)
            continue
        if reply.status_code == 429 or reply.status_code >= 500:
            time.sleep(min(300, 15 * 2 ** attempt))
            continue
        if not reply.ok:
            raise RuntimeError(f'HTTP {reply.status_code}: {reply.text[:300]}')
        answer = reply.json()
        if answer.get('modelVersion') == JUDGE:      # the API can answer with another model: never score that
            return answer
    raise RuntimeError(f'no answer from {JUDGE} after {tries} tries')


def judge_clip(task, video_path, data, key):
    first_path = data / task['first_frame']
    first, video = first_path.read_bytes(), video_path.read_bytes()
    mime = 'image/png' if first_path.suffix == '.png' else 'image/jpeg'
    duration, file = clip_duration(video_path), None
    try:
        if (len(first) + len(video)) * 4 // 3 + 16_384 > 19_000_000:
            file = upload(video, key)
        part = {'fileData': {'fileUri': file['uri'], 'mimeType': 'video/mp4'}} if file else inline(video, 'video/mp4')
        text, schema, ids = build_request(task, duration, PROMPT)
        body = build_body(text, schema, first, mime, part)
        for attempt in range(3):                     # ask again if the answer is malformed
            try:
                return parse(ask(body, key), task, ids, duration)
            except (ValueError, KeyError, TypeError):
                if attempt == 2:
                    raise
    finally:
        if file:
            requests.delete(f'{API}/v1beta/{file["name"]}', headers={'x-goog-api-key': key}, timeout=30)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--videos', type=Path, required=True)
    parser.add_argument('--model', required=True, help='name written to the verdicts')
    parser.add_argument('--out', type=Path, default=Path('judgments'))
    parser.add_argument('--limit', type=int, help='judge only this many clips, for a trial run')
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    key = os.environ.get('GEMINI_API_KEY') or parser.error('set GEMINI_API_KEY')

    tasks = [json.loads(line) for line in open(args.data / 'tasks.jsonl')]
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f'{args.model}.jsonl'
    done = {json.loads(line)['task_id'] for line in open(out)} if out.exists() else set()
    missing = [t['task_id'] for t in tasks if not (args.videos / f'{t["task_id"]}.mp4').exists()]
    todo = [t for t in tasks if t['task_id'] not in done and t['task_id'] not in missing][:args.limit]
    print(f'{len(todo)} clips to judge, {len(done)} already judged, {len(missing)} tasks without a clip')
    lock, failed = threading.Lock(), []

    def work(task):
        try:
            verdict = judge_clip(task, args.videos / f'{task["task_id"]}.mp4', args.data, key)
        except Exception as error:                   # keep going; a second run picks up what is missing
            failed.append(task['task_id'])
            print(f'not judged: {task["task_id"]}: {type(error).__name__}: {error}', flush=True)
            return
        with lock, open(out, 'a') as f:
            f.write(json.dumps(dict(model=args.model, task_id=task['task_id'], **verdict), ensure_ascii=False) + '\n')
        print('pass' if verdict['passed'] else 'fail', task['task_id'], flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    print(f'{len(todo) - len(failed)} judged, {len(failed)} not judged. Verdicts in {out}')


if __name__ == '__main__':
    main()
