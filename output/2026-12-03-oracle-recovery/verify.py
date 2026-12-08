"""Verify provenance with a network-free, independent replay of each native v4 query."""
from collections import Counter, defaultdict
import itertools
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import run


grid = run.grid


class VerifyClient(grid.DeepSeekClient):
    def __init__(self, sources, original_route, target):
        super().__init__('offline-verifier', grid.MODEL)
        self.sources = sources
        self.route = {**original_route, 'target_domain': target}
        self.calls = []

    def json_once_validated(self, system, payload, *, validate):
        if payload['stage'] == 'route':
            validate(self.route)
            return self.route
        return super().json_once_validated(system, payload, validate=validate)

    def _complete(self, messages, json_mode, *, stage, attempt):
        packet = {**grid.SETTINGS, 'stage':stage, 'attempt':attempt, 'messages':messages}
        if json_mode:
            packet['response_format'] = {'type':'json_object'}
        fingerprint = run.packet_key(packet)
        source = self.sources[fingerprint]
        assert grid.read(run.ROOT / source['request']['path']) == packet
        self.calls.append({'stage':stage, 'sha256':fingerprint, 'source':source})
        return grid.read(run.ROOT / source['reply']['path'])['content']


def verify_sources(cell):
    sources = {}
    for receipt in (cell / 'used').glob('*.json'):
        stage, fingerprint = receipt.stem.split('_', 1)
        entry = grid.read(receipt)
        assert set(entry) == {'request','reply','usage'}
        files = {}
        for kind, reference in entry.items():
            file = run.ROOT / reference['path']
            assert file.resolve().is_relative_to(run.ROOT) and grid.digest(file) == reference['sha256']
            files[kind] = file
        name = files['request'].name.removesuffix('_request.json')
        assert all(file == files['request'].with_name(f'{name}_{kind}.json') for kind, file in files.items())
        packet, reply, usage = [grid.read(files[k]) for k in ('request','reply','usage')]
        assert run.packet_key(packet) == fingerprint and packet['stage'] == stage
        assert all(packet[k] == usage[k] for k in ('stage','attempt')) and usage['http_status'] == 200
        assert isinstance(usage['prompt_tokens'], int) and usage['prompt_tokens'] > 0
        assert reply['model'] in (grid.MODEL, 'deepseek-v4-flash') and reply['content'].strip()
        assert fingerprint not in sources
        sources[fingerprint] = entry
    return sources


def verify_cell(arm, status, order, target):
    cell = run.OUT / 'cells' / arm / status / order / target
    base = run.BASE / 'cells' / status / order / target / 'state'
    previous, = (base / 'read_checkpoints').glob('*.json')
    route = grid.read(previous)['stages']['route']
    sources = verify_sources(cell)
    client = VerifyClient(sources, route, target)
    assert grid.read(cell / 'route.json') == {'baseline':route, 'effective':client.route}
    state = grid.branch_path(status, order) / 'state'
    with TemporaryDirectory() as temp:
        reader = grid.new_state(client, state)
        reader.root = Path(temp)
        if arm == 'oracle_repaired':
            data = grid.read(run.ABLATION / 'snapshots' / status / order / 'memory.json')
            reader.engine = SimpleNamespace(snapshot=lambda:data)
        probe = {'timestamp':run.prior.QUESTION_TIME, 'query':run.prior.QUESTIONS[target]}
        replayed = reader.answer(probe)
        generated, = (reader.root / 'read_checkpoints').glob('*.json')
        actual, = (cell / 'read_checkpoints').glob('*.json')
        assert grid.read(actual) == grid.read(generated)
    saved = grid.read(cell / 'answer.json')
    assert saved['status'] == 'ok' and saved['text'] == replayed
    assert {call['sha256'] for call in client.calls} == set(sources)
    final = client.calls[-1]
    reply = grid.read(run.ROOT / final['source']['reply']['path'])
    assert final['stage'] == 'answer' and json.loads(reply['content'])['final_response'] == replayed
    path = run.ROOT / final['source']['request']['path']
    if path.parent.parent == cell:
        draw = 'new_in_this_cell'
    elif path.is_relative_to(run.OUT):
        draw = 'reuse_new_draw_from_other_cell'
    else:
        draw = 'preexisting_provider_response'
    return {'cell':'/'.join((arm, status, order, target)), 'arm':arm, 'status':status, 'order':order,
            'target':target, 'answer_sha256':grid.digest(cell / 'answer.json'), 'answer_source':draw,
            'final_packet_sha256':final['sha256'], 'calls':client.calls}


def main():
    run.verify_inputs()
    old_manifest = grid.read(run.prior.GRID / 'manifest.json')
    for path, expected in old_manifest.items():
        assert grid.digest(run.ROOT / path) == expected
    design = list(itertools.product(run.ARMS, grid.STATES, grid.ORDERS, run.prior.QUESTIONS))
    summary = grid.read(run.OUT / 'live_summary.json')
    assert [(r['arm'],r['condition'],r['order'],r['target']) for r in summary] == design
    assert all(row['status'] == 'ok' for row in summary)
    rows = [verify_cell(*cell) for cell in design]
    call_paths = {call['source']['request']['path'] for row in rows for call in row['calls']}
    local_paths = {run.relative(p) for p in (run.OUT / 'cells').rglob('messages/*_request.json')}
    assert local_paths == {p for p in call_paths if (run.ROOT / p).is_relative_to(run.OUT)}
    validated = defaultdict(list)
    for row in rows:
        validated[row['final_packet_sha256']].append(row['cell'])
    same_draw = [members for members in validated.values() if len({x.split('/')[0] for x in members}) > 1]
    summary = {'cells':len(rows), 'source_grid_manifest_components_verified':len(old_manifest),
               'answer_source_by_cell':dict(Counter(r['answer_source'] for r in rows)),
               'distinct_final_answer_requests':len(validated),
               'distinct_referenced_http_200_calls_all_stages':len(call_paths),
               'new_provider_http_200_calls_including_validation_retries':len(local_paths),
               'new_successful_final_answer_draws':len({r['final_packet_sha256'] for r in rows
                    if r['answer_source'] != 'preexisting_provider_response'}),
               'cross_arm_same_final_draw':same_draw}
    grid.save(run.OUT / 'provenance.json', {'summary':summary, 'rows':rows})
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
