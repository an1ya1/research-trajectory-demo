"""Two independent read-side interventions on the frozen bidirectional doctor grid."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
import importlib.util
from itertools import product
import os
from pathlib import Path
import sys
from types import SimpleNamespace

from memory_patch import build_snapshots

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = OUT.parent / '2026-12-03-bidirectional-recovery'
SPEC = importlib.util.spec_from_file_location('frozen_bidir', BASE / 'run.py')
prior = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prior)
grid = prior.grid
from backend.wiki_state.parttime_retrieval import retrieve_notes

ARMS = ('route_only', 'memory_only')
ROUTE_PROMPT = ('根据当前用户要处理的具体事项，选择其所属领域。候选标题来自两个库，只是匹配线索，可能无关。'
                '先用问句所指的对象和动作判断目标。用户说回来继续，可能正在换任务；只有对象仍难以判断时，'
                '才参考上一活动领域。仅在明确要求同时处理两域时选 cross_domain。'
                '返回 JSON 对象，只含 target_domain，取值 research、work 或 cross_domain。')


def candidates(snapshot, query):
    notes = [{'domain':domain, 'title':item['title'], 'content':item['title'] + '\n' + item.get('content', '')}
             for domain in ('research', 'work') for item in snapshot[domain]['items']
             if item['status'] in ('ACTIVE', 'PAUSED')]
    titles = {'research':[], 'work':[]}
    for row, score in retrieve_notes(query, notes, limit=len(notes)):
        selected = titles[row['domain']]
        if score > 0 and len(selected) < 3 and row['title'] not in selected:
            selected.append(row['title'])
    return titles


def check_target(value):
    if set(value) != {'target_domain'} or value['target_domain'] not in ('research', 'work', 'cross_domain'):
        raise ValueError('请只返回一个有效的 target_domain 字段。')


class InterventionClient(grid.RecordedClient):
    def __init__(self, key, directory, arm, baseline_route, snapshot):
        super().__init__(key, directory)
        self.cell = directory
        self.arm = arm
        self.original_route = baseline_route
        self.snapshot = snapshot

    def json_once_validated(self, system, payload, *, validate):
        if payload['stage'] != 'route':
            return super().json_once_validated(system, payload, validate=validate)
        effective = dict(self.original_route)
        source = 'archived baseline route response'
        if self.arm == 'route_only':
            packet = {**payload, 'candidate_titles':candidates(self.snapshot, payload['user_query'])}
            selection = super().json_once_validated(ROUTE_PROMPT, packet, validate=check_target)
            effective['target_domain'] = selection['target_domain']
            source = 'new provider selection from original unpatched titles'
        validate(effective)
        grid.save(self.cell / 'route_decision.json', {'mode':self.arm, 'source':source,
                  'baseline':self.original_route, 'effective':effective})
        return effective


def prepare():
    prior.prepare()
    patches = build_snapshots()
    baseline = grid.read(BASE / 'scoring.json')
    refs = []
    for r in baseline['rows']:
        path = BASE / r['answer_path']
        assert grid.digest(path) == r['answer_sha256']
        refs.append({**{k:r[k] for k in ('id','condition','order','target','system','answer_sha256')},
                     'answer_path':path.relative_to(ROOT).as_posix()})
    assert len(refs) == 24 and len(patches) == 4
    grid.save(OUT / 'baseline_refs.json', {'source':str(BASE.relative_to(ROOT).as_posix()), 'rows':refs})
    files = [OUT / name for name in ('run.py','memory_patch.py','baseline_refs.json','memory_diff.json',
                                      'preanalysis.md','protocol.md')]
    files += list((OUT / 'snapshots').glob('*/*/memory.json'))
    files += [BASE / name for name in ('design.json','rubric.md','manifest.json','scoring.json','diagnostics.json')]
    grid.save(OUT / 'manifest.json', {p.relative_to(ROOT).as_posix():grid.digest(p) for p in files})
    return patches


def run_cell(key, arm, status, order, question, patched):
    cell = OUT / 'cells' / arm / status / order / question
    old = BASE / 'cells' / status / order / question / 'state'
    previous, = (old / 'read_checkpoints').glob('*.json')
    route = grid.read(previous)['stages']['route']
    cell.mkdir(parents=True, exist_ok=True)
    with grid._write_lock(cell / '.query.lock'):
        if (cell / 'answer.json').exists():
            return
        state = grid.branch_path(status, order) / 'state'
        original = grid.new_state(None, state).engine.snapshot()
        assert original['revision'] == 35
        snapshot = original if arm == 'route_only' else patched
        client = InterventionClient(key, cell, arm, route, snapshot)
        reader = grid.new_state(client, state)
        reader.root = cell
        reader.engine = SimpleNamespace(snapshot=lambda:snapshot)
        probe = {'timestamp':prior.QUESTION_TIME, 'query':prior.QUESTIONS[question]}
        row = {'arm':arm, 'status_condition':status, 'order':order, 'question':question, 'system':'state'}
        try:
            text = reader.answer(probe)
        except grid.DeepSeekError as exc:
            if '本题已用尽一次格式校验重试' not in str(exc):
                raise
            row.update(status='validation_abstention', text='', reason=str(exc))
        else:
            assert isinstance(text, str) and text.strip()
            row.update(status='ok', text=text)
        grid.save(cell / 'answer.json', row)
        print(arm, status, order, question, row['status'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', action='store_true')
    mode.add_argument('--live', action='store_true')
    args = parser.parse_args()
    patched = prepare()
    if args.prepare:
        print('Verified original 24 responses, four baseline snapshots, and four additive memory patches.')
        return 0
    key = os.environ.get('DEEPSEEK_API_KEY') or getpass('DeepSeek token (hidden): ')
    grid.use_windows_proxy()
    errors = []
    for arm in ARMS:
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {pool.submit(run_cell, key, arm, status, order, query, patched[status, order]):
                    (arm,status,order,query) for status,order,query in
                    product(grid.STATES, grid.ORDERS, prior.QUESTIONS)}
            for job in as_completed(jobs):
                try:
                    job.result()
                except Exception as exc:
                    errors.append((*jobs[job],str(exc).replace(key,'[redacted]')))
    for error in errors:
        print(*error, file=sys.stderr, flush=True)
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
