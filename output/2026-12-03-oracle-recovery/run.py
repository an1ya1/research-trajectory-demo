"""Replay the frozen v4 reader with a question-defined target and common response draws."""
import argparse
from getpass import getpass
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = OUT.parent / '2026-12-03-bidirectional-recovery'
ABLATION = OUT.parent / '2026-12-03-state-route-memory-ablation'
ARMS = ('oracle_original', 'oracle_repaired')
spec = importlib.util.spec_from_file_location('doctor_bidir', BASE / 'run.py')
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
grid = prior.grid


def relative(path):
    return path.relative_to(ROOT).as_posix()


def packet_key(data):
    # The literal message strings are kept intact, including JSON embedded in content.
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode()).hexdigest()


def register(index, path):
    stem = path.name.removesuffix('_request.json')
    reply = path.with_name(stem + '_reply.json')
    usage = path.with_name(stem + '_usage.json')
    if not (reply.exists() and usage.exists() and grid.read(usage)['http_status'] == 200):
        return
    request = grid.read(path)
    if request['stage'] not in ('audit', 'answer'):
        return
    assert grid.read(reply)['model'] in (grid.MODEL, 'deepseek-v4-flash')
    index.setdefault(packet_key(request), (path, reply, usage))


def archive_index(live):
    index = {}
    locations = [(BASE, 'cells/*/*/*/state/messages/*_request.json')]
    for arm in ('memory_only', 'route_only'):
        locations.append((ABLATION, f'cells/{arm}/*/*/*/messages/*_request.json'))
    if live:
        locations.append((OUT, 'cells/*/*/*/*/messages/*_request.json'))
    for directory, pattern in locations:
        for file in sorted(directory.glob(pattern)):
            register(index, file)
    return index


class UnseenRequest(Exception):
    """A genuine model stage is required before replay can continue."""


class ExactReplayClient(grid.RecordedClient):
    def __init__(self, key, work, trail, index, original_route, question):
        super().__init__(key or 'offline-recorded-input-only', work)
        self.live = bool(key)
        self.trail = trail
        self.index = index
        self.original_route = original_route
        self.question = question

    def json_once_validated(self, system, payload, *, validate):
        if payload['stage'] != 'route':
            return super().json_once_validated(system, payload, validate=validate)
        route = {**self.original_route, 'target_domain': self.question}
        validate(route)
        grid.save(self.trail / 'route.json', {'baseline': self.original_route, 'effective': route})
        return route

    def _complete(self, messages, json_mode, *, stage, attempt):
        request = {**grid.SETTINGS, 'messages': messages, 'stage': stage, 'attempt': attempt}
        if json_mode:
            request['response_format'] = {'type': 'json_object'}
        fingerprint = packet_key(request)
        if fingerprint not in self.index:
            if not self.live:
                grid.save(self.trail / 'missing' / f'{stage}_{fingerprint}.json', request)
                raise UnseenRequest(stage, fingerprint)
            number = len(list(self.directory.glob('*_request.json'))) + 1
            super()._complete(messages, json_mode, stage=stage, attempt=attempt)
            register(self.index, self.directory / f'{number:02d}_{stage}_request.json')
        path, reply, usage = self.index[fingerprint]
        assert grid.read(path) == request
        source = {kind: {'path': relative(file), 'sha256': grid.digest(file)}
                  for kind, file in [('request', path), ('reply', reply), ('usage', usage)]}
        grid.save(self.trail / 'used' / f'{stage}_{fingerprint}.json', source)
        record = grid.read(reply)
        self.response_model = record['model']
        return record['content']


def verify_inputs():
    manifests = [BASE / 'manifest.json', ABLATION / 'manifest.json']
    for manifest in manifests:
        for path, expected in grid.read(manifest).items():
            assert grid.digest(ROOT / path) == expected, path
    design = grid.read(BASE / 'design.json')
    assert design['questions'] == prior.QUESTIONS and design['settings'] == grid.SETTINGS
    for branch, expected in design['r35_sha256'].items():
        status, order = branch.split('/')
        assert prior.revision_hash(grid.branch_path(status, order) / 'state/revisions/00000035') == expected
    sources = [*manifests, BASE / 'rubric.md', OUT / 'run.py', OUT / 'protocol.md']
    grid.save(OUT / 'manifest.json', {relative(p): grid.digest(p) for p in sources})


def run_cell(arm, status, order, question, index, key):
    cell = OUT / ('cells' if key else 'offline') / arm / status / order / question
    answer_file = cell / 'answer.json'
    cell.mkdir(parents=True, exist_ok=True)
    with grid._write_lock(cell / '.query.lock'):
        if answer_file.is_file():
            return grid.read(answer_file)
        baseline = BASE / 'cells' / status / order / question / 'state'
        checkpoint, = (baseline / 'read_checkpoints').glob('*.json')
        route = grid.read(checkpoint)['stages']['route']
        state = grid.branch_path(status, order) / 'state'
        if arm == 'oracle_original':
            snapshot = grid.new_state(None, state).engine.snapshot()
        else:
            snapshot = grid.read(ABLATION / 'snapshots' / status / order / 'memory.json')
        assert snapshot['revision'] == 35
        probe = {'timestamp': prior.QUESTION_TIME, 'query': prior.QUESTIONS[question]}
        row = {'arm': arm, 'condition': status, 'order': order, 'target': question}
        # An offline stop before an audit/retry must never consume a real query's retry.
        with TemporaryDirectory(dir=cell) as temporary:
            work = cell if key else Path(temporary)
            reader = grid.new_state(ExactReplayClient(key, work, cell, index, route, question), state)
            reader.root = work
            reader.engine = SimpleNamespace(snapshot=lambda: snapshot)
            try:
                answer = reader.answer(probe)
            except UnseenRequest as exc:
                stage, fingerprint = exc.args
                return {**row, 'status': 'unseen_request', 'first_missing_stage': stage,
                        'first_missing_sha256': fingerprint}
            except grid.DeepSeekError as exc:
                if '本题已用尽一次格式校验重试' not in str(exc):
                    raise
                row.update(status='validation_abstention', text='', reason=str(exc))
            else:
                assert isinstance(answer, str) and answer.strip()
                row.update(status='ok', text=answer)
        grid.save(answer_file, row)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', action='store_true', help='local archive only, zero API calls')
    mode.add_argument('--live', action='store_true', help='request unseen inputs and journal responses')
    args = parser.parse_args()
    verify_inputs()
    index = archive_index(args.live)
    key = None
    if args.live:
        key = os.environ.get('DEEPSEEK_API_KEY') or getpass('DeepSeek token (hidden): ')
        if not key.strip():
            raise SystemExit('Missing DeepSeek token.')
        grid.use_windows_proxy()
    folders = itertools.product(ARMS, grid.STATES, grid.ORDERS, prior.QUESTIONS)
    rows = []
    for arm, status, order, question in folders:
        try:
            row = run_cell(arm, status, order, question, index, key)
        except Exception as exc:
            message = str(exc).replace(key, '[redacted]') if key else str(exc)
            print(arm, status, order, question, type(exc).__name__, message, file=sys.stderr, flush=True)
            return 1
        print(arm, status, order, question, row['status'], flush=True)
        rows.append({k: v for k, v in row.items() if k != 'text'})
    grid.save(OUT / ('live_summary.json' if args.live else 'offline_plan.json'), rows)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
