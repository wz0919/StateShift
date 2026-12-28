"""Turn judgments into the StateShift scores.

    python score.py                                  # the leaderboard, from results/clips.csv
    python score.py judgments/my_model.jsonl ...     # your own models
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAPABILITIES = {
    'grounding': {'WRONG_TARGET', 'ORIGINAL_IDENTITY_LOST'},
    'execution': {'WRONG_LOCATION_OR_ORIENTATION', 'ACTION_INCOMPLETE', 'INCORRECT_RESULT', 'STOP_BOUNDARY_OVERSHOOT',
                  'NO_MEANINGFUL_ACTION', 'ACTION_RESPONSE_MISMATCH'},
    'preservation': {'DUPLICATION', 'NAMED_PROTECTED_OBJECT_CHANGE', 'OTHER_SCENE_CHANGE', 'CAMERA_CHANGE',
                     'EXTRA_OBJECT_CHANGE'},
    'composition': {'ORDER_VIOLATION', 'PREREQUISITE_STATE_SKIPPED', 'EARLIER_STAGE_UNDONE', 'ACHIEVED_STATE_REVERTED'},
}
SCENE_CHECKS = ('camera', 'named_objects', 'unnamed_objects', 'rest_of_scene')
TASKS = {'single': 140, 'multi': 110}      # a task without a clip counts as a failure


def is_multi(task_id):
    return task_id.startswith('multi_')


def clip_result(record):
    """One clip: pass or fail, and the four capabilities.

    A passing clip has all four capabilities. A failed clip loses each capability that one of its error labels belongs to,
    and all of them if nothing meaningful happened. It also loses preservation if the judge saw anything else change.
    Composition applies to multi-stage tasks only. With a single stage, its labels count against execution: for example,
    the object reached the intended state and then went back.
    A failed clip can keep all four when the judge saw no error but could not see part of the scene.
    """
    passed = record['passed']
    labels = {e['label'] for e in record['errors']}
    idle = 'NO_MEANINGFUL_ACTION' in labels
    result = {'pass': passed}
    for name, bad in CAPABILITIES.items():
        result[name] = passed or not (idle or labels & bad)
    if not passed and any(record['checks'][c] == 'NO' for c in SCENE_CHECKS):
        result['preservation'] = False
    if not is_multi(record['task_id']):
        result['execution'] = result['execution'] and result['composition']
        result['composition'] = None
    return result


def summarize(rows):
    """rows: clip results of one model, with task_id. Percentages over all tasks the model is evaluated on."""
    single_only = not any(is_multi(r['task_id']) for r in rows)
    n = TASKS['single'] + (0 if single_only else TASKS['multi'])

    def pct(key, subset, total):
        return round(100 * sum(r[key] is True for r in subset) / total, 1)

    multi = [r for r in rows if is_multi(r['task_id'])]
    single = [r for r in rows if not is_multi(r['task_id'])]
    return {
        'clips': len(rows),
        'pass': None if single_only else pct('pass', rows, n),
        'pass_single': pct('pass', single, TASKS['single']),
        'pass_multi': None if single_only else pct('pass', multi, TASKS['multi']),
        'grounding': pct('grounding', rows, n),
        'execution': pct('execution', rows, n),
        'preservation': pct('preservation', rows, n),
        'composition': None if single_only else pct('composition', multi, TASKS['multi']),
    }


def leaderboard(results):
    """results: {model: rows}. Models run on all tasks first, then the single-stage ones, best first."""
    board = [dict(model=m, **summarize(rows)) for m, rows in results.items()]
    return sorted(board, key=lambda r: (r['pass'] is None, -(r['pass'] if r['pass'] is not None else r['pass_single'])))


def read_clips(path):
    parse = {'True': True, 'False': False, '': None}
    results = {}
    for row in csv.DictReader(open(path, newline='')):
        row.update({k: parse[row[k]] for k in ('pass', *CAPABILITIES)})
        results.setdefault(row['model'], []).append(row)
    return results


def read_judgments(paths):
    results = {}
    for path in paths:
        for line in open(path):
            record = json.loads(line)
            results.setdefault(record['model'], []).append({'task_id': record['task_id'], **clip_result(record)})
    return results


def main():
    results = read_judgments(sys.argv[1:]) if len(sys.argv) > 1 else read_clips(HERE / 'results/clips.csv')
    board = leaderboard(results)
    names = {}
    if (HERE / 'results/models.csv').exists():
        names = {r['model']: r['name'] for r in csv.DictReader(open(HERE / 'results/models.csv', newline=''))}
    columns = ['clips', 'pass', 'pass_single', 'pass_multi', *CAPABILITIES]
    print(f'{"":24s}' + ''.join(f'{c:>14s}' for c in columns))
    for row in board:
        print(f'{names.get(row["model"], row["model"]):24s}'
              + ''.join(f'{"-" if row[c] is None else row[c]:>14}' for c in columns))


if __name__ == '__main__':
    main()
