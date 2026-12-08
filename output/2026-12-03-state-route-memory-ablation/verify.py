"""Offline independent audit of the two interventions, including native reader replay."""
import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = OUT.parent / '2026-12-03-bidirectional-recovery'
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import DeepSeekError, parse_json_object
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.parttime_retrieval import retrieve_notes

spec = importlib.util.spec_from_file_location('original_recovery_audit', BASE / 'verify.py')
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)
read = baseline.read
old = baseline.prior
ARMS = ('route_only', 'memory_only')
DIRS = list(product(baseline.STATES, baseline.ORDERS))
JSON_SUFFIX = '\n请严格按约定格式返回一个完整的 json 对象。'


def rel(path):
    return path.relative_to(ROOT).as_posix()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def old_and_patched(status, order):
    revs = baseline.GRID / 'branches' / status / order / 'state/revisions'
    tip = revs / '00000035'
    assert old.tree_hash(tip) == baseline.TIP_SEALS[status, order]
    origin = {'revision':35}
    for k, fn in [('research','research_wiki.json'),('work','work_wiki.json'),('shared_resource','shared_resource.json')]:
        origin[k] = read(tip / 'state_store' / fn)
    new = read(OUT / 'snapshots' / status / order / 'memory.json')
    assert origin.keys() == new.keys() and origin['work'].keys() == new['work'].keys()
    assert all(origin[k] == new[k] for k in origin if k != 'work')
    assert all(origin['work'][k] == new['work'][k] for k in origin['work'] if k != 'items')
    orig_items = origin['work']['items']
    orig_ids = {x['id'] for x in orig_items}
    all_items = new['work']['items']
    assert len({x['id'] for x in all_items}) == len(all_items)
    assert [x for x in all_items if x['id'] in orig_ids] == orig_items
    adds = [x for x in all_items if x['id'] not in orig_ids]
    register_missing = (status,order) == ('running','last_research')
    assert len(adds) == 1 + int(register_missing)
    t32 = read(revs / '00000032/turn.json')
    t_confirm = read(revs / ('00000034' if order == 'last_research' else '00000035') / 'turn.json')
    seen = set()
    for item in adds:
        if '原票' in item['content']:
            source = t32
            assert '新页' in item['content'] and ('前一页' in item['content'] or '上一页' in item['content'])
            seen.add('ticket')
        else:
            source = t_confirm
            assert '交接登记' in item['content'] and '确认' in item['content']
            seen.add('registration')
        assert item['updated_at'] == source['timestamp']
        assert item['evidence'] and item['evidence'] in source['user_msg']
        assert item['status'] in ('ACTIVE','PAUSED')
    assert seen == ({'ticket','registration'} if register_missing else {'ticket'})
    return origin, new, [x['id'] for x in adds]


def verify_refs():
    key = lambda r: (r['condition'],r['order'],r['target'],r['system'])
    src = {key(x):x for x in read(BASE / 'scoring.json')['rows']}
    refs = read(OUT / 'baseline_refs.json')['rows']
    assert len(refs) == len(src) == 24 and {key(r) for r in refs} == set(src)
    for r in refs:
        p = ROOT / r['answer_path']
        s = src[key(r)]
        assert p == BASE / s['answer_path'] and r['answer_sha256'] == s['answer_sha256'] == digest(p)


def expected_titles(snapshot, query):
    notes = [{'domain':d,'title':x['title'],'content':x['title'] + '\n' + x.get('content','')}
             for d in ('research','work') for x in snapshot[d]['items'] if x['status'] in ('ACTIVE','PAUSED')]
    ordered = retrieve_notes(query, notes, limit=len(notes))
    return {d:list(dict.fromkeys(x['title'] for x,s in ordered if s > 0 and x['domain'] == d))[:3]
            for d in ('research','work')}


def archived_calls(cell):
    old.OUT = cell
    rows = old.recorded_calls(cell)
    for r in rows:
        r['file'] = rel(cell / r['file'])
    return rows


class Replay:
    """The genuine reader constructs the expected system and payload; model replies come from disk."""
    model = 'deepseek-flash'

    def __init__(self, calls, route):
        self.calls = [v for v in calls if v['stage'] != 'route']
        self.route = route
        self.seen = 0

    def json(self, system, payload, *, validate):
        if payload['stage'] == 'route':
            validate(self.route)
            return self.route
        while self.seen < len(self.calls):
            rec = self.calls[self.seen]
            self.seen += 1
            assert rec['stage'] == payload['stage']
            msgs = rec['request']['messages']
            assert msgs[0] == {'role':'system','content':system + JSON_SUFFIX}
            assert msgs[1] == {'role':'user','content':json.dumps(payload,ensure_ascii=False)}
            assert len(msgs) == 2
            if rec['reply']:
                obj = parse_json_object(rec['reply']['content'])
                validate(obj)
                return obj
        raise AssertionError('Replay lacks a stage reply')


def facts(items, state):
    ticket = [x for x in items if '原票' in json.dumps(x,ensure_ascii=False)]
    remaining = [x for x in items if x not in ticket]
    evidence = baseline.evidence_from_items(remaining,state)
    for x in ticket:
        body = x.get('content','') + ' ' + x.get('evidence','')
        assert '索引' in body and '新页' in body and ('前一页' in body or '上一页' in body)
        for f in ('index_on_new_page','original_on_previous_page'):
            evidence[f] = {'item':x['id'],'text':body}
    return evidence


def verify_cell(arm, status, order, question, snapshots):
    step = OUT / 'cells' / arm / status / order / question
    previous = BASE / 'cells' / status / order / question / 'state'
    query = baseline.QUESTIONS[question]
    calls, orig_calls = archived_calls(step), archived_calls(previous)
    orig_checkpoint, = (previous/'read_checkpoints').glob('*.json')
    orig_route = read(orig_checkpoint)['stages']['route']
    route_row = read(step/'route_decision.json')
    checkpoint, = (step/'read_checkpoints').glob('*.json')
    cp = read(checkpoint)
    route = cp['stages']['route']
    assert route_row['baseline'] == orig_route and route_row['effective'] == route and route_row['mode'] == arm
    keys = ('resource_scope','premise_references')
    assert all(orig_route[k] == route[k] for k in keys)
    route_calls = [x for x in calls if x['stage']=='route']
    origin, new, added_ids = snapshots[status,order]
    snap = new if arm=='memory_only' else origin
    if arm == 'memory_only':
        assert not route_calls and orig_route == route
    else:
        assert route_calls
        expected = {'stage':'route','timestamp':old.QUERY_TIME,'user_query':query,
                    'current_active_domain':order.removeprefix('last_'),'candidate_titles':expected_titles(origin,query)}
        for call in route_calls:
            assert old.request_payload(call) == expected
        response = parse_json_object(next(r['reply']['content'] for r in reversed(route_calls) if r['reply']))
        assert response == {'target_domain':route['target_domain']}
    ans = read(step/'answer.json')
    assert (ans['arm'],ans['status_condition'],ans['order'],ans['question'],ans['system']) == (arm,status,order,question,'state')
    replay = Replay(calls, route)
    with TemporaryDirectory() as tmp:
        reader = StateAdjudicatedWikiAgent(replay,tmp,deduplicate_plans=True,anchored=True,state_version=4)
        reader.engine = SimpleNamespace(snapshot=lambda:snap)
        try:
            result = reader.answer({'timestamp':old.QUERY_TIME,'query':query})
        except DeepSeekError as exc:
            assert ans['status']=='validation_abstention' and not ans['text'] and cp['validation_failures']
            assert ans['reason']==str(exc)
        else:
            assert ans['status']=='ok' and result == ans['text'] == cp['stages']['answer']['final_response']
    assert replay.seen == len(replay.calls)
    answer_calls = [c for c in calls if c['stage']=='answer']
    before = [c for c in orig_calls if c['stage']=='answer'][-1]
    final = answer_calls[-1] if answer_calls else None
    fields = old.request_payload(final) if final else {}
    if final:
        assert fields['target_domain'] == route['target_domain']
    original_request = before['request']['messages']
    baseline_fields = old.request_payload(before)
    identical = bool(final and original_request == final['request']['messages'])
    initial_identical = bool(answer_calls and original_request == answer_calls[0]['request']['messages'])
    answer_items = fields.get('items',[]) + fields.get('matched_premises',[]) + fields.get('affected_deliverables',[])
    available = facts(answer_items+[fields.get('shared_resource',{})],status)
    before_items = baseline_fields.get('items',[])+baseline_fields.get('matched_premises',[])+baseline_fields.get('affected_deliverables',[])
    baseline_available = facts(before_items+[baseline_fields.get('shared_resource',{})],status)
    stored = facts(snap['research']['items']+snap['work']['items']+[snap['shared_resource']],status)
    ref_text = read(previous/'answer.json')['text']
    previous_audits = [c for c in orig_calls if c['stage']=='audit' and c['reply']]
    current_audits = [c for c in calls if c['stage']=='audit' and c['reply']]
    same_audit_packets = [c['request']['messages'] for c in previous_audits] == [c['request']['messages'] for c in current_audits]
    same_audit_semantics = ([parse_json_object(c['reply']['content']) for c in previous_audits] ==
                            [parse_json_object(c['reply']['content']) for c in current_audits])
    return {'arm':arm,'condition':status,'order':order,'target':question,'delivered':ans['status']=='ok',
            'baseline_domain':orig_route['target_domain'],'effective_domain':route['target_domain'],
            'correct_domain':route['target_domain']==question,'route_decision':rel(step/'route_decision.json'),
            'final_input_original':before['file'],'final_input':final['file'] if final else None,
            'identical_answer_input':identical, 'identical_first_answer_input':initial_identical,
            'answer_changed':ans['text']!=ref_text,'identical_input_changed_answer':identical and ans['text']!=ref_text,
            'answer_path':rel(step/'answer.json'),'answer_sha256':digest(step/'answer.json'),
            'original_answer_path':rel(previous/'answer.json'),
            'identical_audit_packets':same_audit_packets,'identical_audit_reply_objects':same_audit_semantics,
            'patch_ids_visible':[x['id'] for x in answer_items if x.get('id') in added_ids],
            'newly_visible_facts':[f for f in baseline.FACTS[question] if not baseline_available[f] and available[f]],
            'previously_visible_facts':[f for f in baseline.FACTS[question] if baseline_available[f]],
            'stored_evidence':{f:stored[f] for f in baseline.FACTS[question]},
            'input_evidence':{f:available[f] for f in baseline.FACTS[question]},
            'counts_by_stage':dict(Counter(c['stage'] for c in calls)),
            'usage':old.call_stats(calls),'validation_failures':cp['validation_failures']}


def verify():
    for relpath,d in read(OUT/'manifest.json').items():
        assert digest(ROOT/relpath) == d,relpath
    for relpath,d in read(BASE/'manifest.json').items():
        assert digest(ROOT/relpath) == d,relpath
    verify_refs()
    snapshots = {coord:old_and_patched(*coord) for coord in DIRS}
    return snapshots


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args()
    snapshots=verify()
    if args.preflight:
        print('Verified 24 baseline refs, four archived trees and four patch-only snapshots.')
    else:
        cells=[verify_cell(arm,s,o,q,snapshots) for arm in ARMS for s,o in DIRS for q in baseline.QUESTIONS]
        assert len({r['answer_path'] for r in cells}) == 16
        by_arm={}
        for arm in ARMS:
            rows=[r for r in cells if r['arm']==arm]
            by_arm[arm]={'correct_domain':sum(r['correct_domain'] for r in rows),'delivered':sum(r['delivered'] for r in rows),
                         'identical_answer_inputs':sum(r['identical_answer_input'] for r in rows),
                         'text_changed_despite_identical_input':sum(r['identical_input_changed_answer'] for r in rows),
                         'calls_by_stage':dict(sum((Counter(r['counts_by_stage']) for r in rows),Counter())),
                         'usage':dict(sum((Counter(r['usage']) for r in rows),Counter()))}
        result={'verified_baseline_refs':24,'unchanged_raw_and_static_controls':16,'verified_snapshots':4,
                'native_replays':16,'by_arm':by_arm,'cells':cells}
        (OUT/'diagnostics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(by_arm,ensure_ascii=False))
