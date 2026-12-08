"""Query the four archived doctor trajectories without appending turns or old answers."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
from hashlib import sha256
import importlib.util
from itertools import product
import os
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
GRID = OUT.parent / '2026-12-03-bootstrap-switch-grid'
ROOT = OUT.parents[1]
SPEC = importlib.util.spec_from_file_location('doctor_grid', GRID / 'run.py')
grid = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(grid)

DESIGN_NOTE = ROOT / 'research/2026-12-03-医师双向切换-下一轮设计.md'
QUESTION_TIME = '2026-12-18 14:20'
QUESTIONS = {
    'research': '我回来接着做。工作站那项验证，上次查到什么状态，还有什么没核对？',
    'work': '我回来接着做。哪份交接登记已经确认了？那张没签回的票，索引和原票分别留在哪儿？',
}


def revision_hash(folder):
    result = sha256()
    for path in sorted(p for p in folder.rglob('*') if p.is_file()):
        result.update(path.relative_to(folder).as_posix().encode() + b'\0' + sha256(path.read_bytes()).digest())
    return result.hexdigest()


def prepare():
    prior = grid.read(GRID / 'design.json')
    receipts = grid.read(GRID / 'diagnostics.json')
    base_path = ROOT / prior['base']
    base = grid.read(base_path)
    prev_files = grid.read(GRID / 'manifest.json')
    note = DESIGN_NOTE.read_text(encoding='utf-8')
    assert all(note.count(q) == 1 for q in QUESTIONS.values())
    assert all(grid.digest(ROOT / name) == digest for name, digest in prev_files.items())
    history = {}
    seals = {}
    for branch in receipts['branches']:
        status, order = branch['condition'], branch['order']
        source = grid.branch_path(status, order) / 'state/revisions'
        latest = max(int(p.name) for p in source.iterdir() if p.is_dir() and p.name.isdecimal())
        assert latest == 35
        sealed = revision_hash(source / '00000035')
        assert sealed == branch['r35_tree_sha256']
        new_turns = prior['branches'][status][order]['new_turns']
        for t in new_turns:
            grid.verify_receipt(t, grid.read(source / f'{t["turn_id"]:08d}' / 'turn.json'))
        history[status, order] = base['turns'] + new_turns
        assert len(history[status, order]) == 35
        seals[f'{status}/{order}'] = sealed
    assert len(history) == 4 and len(base['static_seed_notes']) == 20
    grid.save(OUT / 'design.json', {'source_design':(GRID / 'design.json').relative_to(ROOT).as_posix(),
             'r35_sha256':seals, 'timestamp':QUESTION_TIME, 'questions':QUESTIONS, 'settings':grid.SETTINGS,
             'systems':grid.SYSTEMS, 'cells':24})
    files = [OUT / 'run.py', OUT / 'rubric.md', OUT / 'design.json', DESIGN_NOTE, GRID / 'run.py',
             GRID / 'manifest.json', GRID / 'diagnostics.json', GRID / 'design.json', base_path]
    grid.save(OUT / 'manifest.json', {p.relative_to(ROOT).as_posix():grid.digest(p) for p in files})
    return base, history


def ask(key, notes, turns, status, order, question, system):
    cell = OUT / 'cells' / status / order / question / system
    cell.mkdir(parents=True, exist_ok=True)
    with grid._write_lock(cell / '.query.lock'):
        if (cell / 'answer.json').exists():
            return
        client = grid.RecordedClient(key, cell)
        if system == 'state':
            reader = grid.new_state(client, grid.branch_path(status, order) / 'state')
            reader.root = cell  # New query checkpoints; engine reads the archived, immutable r35.
            assert reader.engine.snapshot()['revision'] == 35
        else:
            reader = (grid.RawChatAgent(client, cell) if system == 'raw' else
                      grid.StaticAppendWikiAgent(client, cell, use_bm25=True, seed_notes=notes))
            for turn in turns:
                reader.ingest(turn)
        probe = {'timestamp':QUESTION_TIME, 'query':QUESTIONS[question]}
        row = {'status_condition':status, 'order':order, 'question':question, 'system':system,
               'agent':type(reader).__name__}
        try:
            answer = reader.answer(probe, trace_id=question) if system == 'static' else reader.answer(probe)
        except grid.DeepSeekError as exc:
            if system != 'state' or '本题已用尽一次格式校验重试' not in str(exc):
                raise
            row.update(status='validation_abstention', text='', reason=str(exc))
        else:
            assert isinstance(answer, str) and answer.strip()
            row.update(status='ok', text=answer)
        grid.save(cell / 'answer.json', row)
        print(status, order, question, system, row['status'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare', action='store_true')
    mode.add_argument('--live', action='store_true')
    args = parser.parse_args()
    base, histories = prepare()
    if args.prepare:
        print('Verified four frozen r35 states, two independent queries and 24 planned cells.')
        return 0
    key = os.environ.get('DEEPSEEK_API_KEY') or getpass('DeepSeek token (hidden): ')
    grid.use_windows_proxy()
    errors = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {}
        for (status, order), turns in histories.items():
            for question, system in product(QUESTIONS, grid.SYSTEMS):
                job = pool.submit(ask, key, base['static_seed_notes'], turns, status, order, question, system)
                jobs[job] = (status, order, question, system)
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception as exc:
                errors.append((*jobs[job], str(exc).replace(key, '[redacted]')))
    for error in errors:
        print(*error, file=sys.stderr, flush=True)
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
