"""Build source-anchored work-memory repairs on copies of the four frozen r35s."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BRANCHES = OUT.parent / '2026-12-03-bootstrap-switch-grid/branches'
BASE = OUT.parent / '2026-12-03-bidirectional-recovery'
sys.path.insert(0, str(ROOT))
from backend.wiki_state.state_engine import JSON_FILES, _validate_state, _write_lock

TICKET = 'wk_receipt_folder_ticket_position'
REGISTER = '值班台的交接登记我刚确认过了。'
MISSING = ('running', 'last_research')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_once(path, obj):
    data = (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f'Previously frozen file differs: {path}')
        return
    with TemporaryDirectory(dir=path.parent) as scratch:
        tmp = Path(scratch) / 'new.json'
        tmp.write_bytes(data)
        tmp.rename(path)


def tree_digest(folder):
    result = sha256()
    for p in sorted(f for f in folder.rglob('*') if f.is_file()):
        result.update(p.relative_to(folder).as_posix().encode() + b'\0' + sha256(p.read_bytes()).digest())
    return result.hexdigest()


def verified_source(status, order, expected_hash):
    revisions = BRANCHES / status / order / 'state/revisions'
    r35 = revisions / '00000035'
    assert tree_digest(r35) == expected_hash
    source = {'revision':35, **{k:read(r35 / 'state_store' / name) for k,name in JSON_FILES.items()}}
    return revisions, source


def ticket_item(turn):
    quote = '办公回执夹的日期隔页换成周五了，前一页有一张未签回的票，索引贴在新页，原票继续夹在原处'
    assert turn['turn_id'] == '32' and turn['timestamp'] == '2026-12-18 00:01'
    assert quote in turn['user_msg']
    assert not turn['extraction']['state_candidates'] and not turn['decision']['ops']
    return {'id':TICKET, 'slot':'task', 'cardinality':'multi', 'title':'办公回执夹中的未签回票据',
            'content':'周五更换办公回执夹日期隔页时，未签回票的索引贴在新页，原票仍夹在前一页。',
            'status':'ACTIVE', 'status_reason':'用户报告日期隔页更换后的票据存放位置',
            'evidence':quote, 'checkpoint':None, 'superseded_by':None, 'updated_at':turn['timestamp']}


def build_snapshots():
    design = read(BASE / 'design.json')
    snapshots, diffs = {}, {}
    reference_source = BRANCHES / 'completed/last_research/state/revisions/00000035/state_store/work_wiki.json'
    template, = [r for r in read(reference_source)['items'] if r.get('evidence') == REGISTER]
    assert template['content'] == '值班台交接登记已确认完毕。'
    with _write_lock(OUT / '.memory_build.lock'):
        for name, original_hash in design['r35_sha256'].items():
            status, order = name.split('/')
            revisions, original = verified_source(status, order, original_hash)
            original_items = original['work']['items']
            duplicate = [i for i in original_items if i.get('id') == TICKET or '原票' in i.get('content','')]
            assert not duplicate
            snapshot = deepcopy(original)
            items = snapshot['work']['items']
            t32 = revisions / '00000032/turn.json'
            assert '前一页有一张未签回的票' in read(t32)['user_msg']
            entries = [(ticket_item(read(t32)), t32, None)]
            rnum = 34 if order == 'last_research' else 35
            t_register = revisions / f'{rnum:08d}' / 'turn.json'
            record = read(t_register)
            assert record['user_msg'] == REGISTER and str(rnum) == record['turn_id']
            existing = [i for i in items if i.get('evidence') == REGISTER]
            if (status, order) == MISSING:
                assert not existing and template['updated_at'] == record['timestamp']
                assert record['extraction']['state_candidates']
                assert all(op['op'] == 'UPDATE_SHARED' for op in record['decision']['ops'])
                entries.append((deepcopy(template), t_register, reference_source))
            else:
                assert len(existing) == 1 and existing[0]['updated_at'] == record['timestamp']
            ops = []
            for item, evidence_path, reference in entries:
                assert all(r['id'] != item['id'] for r in items)
                ops.append({'path':f'/work/items/{len(items)}', 'op':'add', 'value':item,
                            'source_turn':evidence_path.relative_to(ROOT).as_posix(), 'source_turn_sha256':digest(evidence_path),
                            'matching_native_registration_source':reference.relative_to(ROOT).as_posix() if reference else None})
                items.append(item)
            before_repaired_entries = deepcopy(snapshot)
            del before_repaired_entries['work']['items'][len(original_items):]
            assert before_repaired_entries == original
            assert snapshot['research'] == original['research'] and snapshot['shared_resource'] == original['shared_resource']
            _validate_state(snapshot)
            dest = OUT / 'snapshots' / status / order / 'memory.json'
            write_once(dest, snapshot)
            snapshots[status, order] = snapshot
            diffs[name] = {'original_r35':(revisions/'00000035').relative_to(ROOT).as_posix(),
                           'original_tree_sha256':original_hash,
                           'original_state_file_sha256':{f:digest(revisions/'00000035/state_store'/f) for f in JSON_FILES.values()},
                           'patched_snapshot':dest.relative_to(OUT).as_posix(), 'patched_file_sha256':digest(dest),
                           'work_items_before':len(original_items), 'work_items_after':len(items), 'operations':ops}
            assert tree_digest(revisions / '00000035') == original_hash
        write_once(OUT / 'memory_diff.json', diffs)
    return snapshots


if __name__ == '__main__':
    result = build_snapshots()
    print(f'Verified {len(result)} memory snapshots, four T32 additions and one missing registration restored.')
