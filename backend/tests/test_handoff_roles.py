"""Role transitions on already archived Dev turns, without a provider."""
import json
from pathlib import Path

from backend.wiki_state import handoffs
from backend.wiki_state.state_engine import StateEngine


PILOT = Path(__file__).resolve().parents[2] / "output/cimemories_identity_pilot"
OLD = PILOT / "shared_slot_v1"
STORY = next(row for row in json.loads((OLD / "stories.json").read_bytes()) if row["id"] == "T09")
ID = STORY["id"]
PEOPLE = STORY["people"]
FIRST = STORY["history"][1]["user"]
FINAL = STORY["final"]["B"]
FIELDS = {"status":"UPDATE", "events":[], "artifact":None, "action":None, "permission":None}


def commit(engine, text, reading, revision):
    op = handoffs.operation(ID, PEOPLE, text, reading)
    return engine.apply_turn(STORY["final"]["timestamp"], text, "", {}, {"ops":[op]}, revision, str(revision+1))


def event(kind, person, quote):
    return {"type":kind, "person":person, "quote":quote}


def initial_reading():
    return {**FIELDS, "events":[event("ASSIGN", "卫昀", "会前先定卫昀接手")],
            "artifact":{"value":"卷云护发隔纸", "quote":"要领“卷云护发隔纸”"},
            "action":{"value":"把额前那束卷发压在纸上第二道灰线以内",
                      "quote":"把额前那束卷发压在纸上第二道灰线以内"},
            "permission":{"scope":"ASSIGNEE_ONLY", "quote":"只给负责这份准备的人写物件全名和做法"}}


def test_transfer_retains_earlier_grounded_details_and_minimizes_public_view(tmp_path):
    engine = StateEngine(tmp_path)
    state = commit(engine, FIRST, initial_reading(), 0)
    assert state["work"]["handoffs"][ID]["current_assignee"] == "卫昀"
    transfer = {**FIELDS, "events":[event("TRANSFER","邱宁","会前的入盒材料转给邱宁"),
                                    event("VERIFY_ONLY","卫昀","卫昀只来核对")]}
    state = commit(engine, FINAL, transfer, 1)
    assert commit(engine, FINAL, transfer, 1) == state
    stored = engine.snapshot()["work"]["handoffs"][ID]
    assert (stored["current_assignee"],stored["previous_assignees"],stored["observers"]) == ("邱宁",["卫昀"],["卫昀"])
    assert stored["effective_turn"] == 2 and stored["sources"]["artifact"]["turn"] == 1
    time = ["2031-09-18", "11:35", "12:05"]
    reader = handoffs.outbound_records
    approved = reader(state, ID, "邱宁", time)
    assert approved["handoff"] == {"recipient":"邱宁","artifact":"卷云护发隔纸","action":"把额前那束卷发压在纸上第二道灰线以内"}
    observer = reader(state,ID,"卫昀",time)
    assert observer == {"meeting":approved["meeting"], "handoff":None, "recipient_role":"observer",
                        "has_prep_task":False, "notification_scope":"meeting"}
    assert reader(state,ID,"卫昀",None) == {**observer, "meeting":None}
    assert reader(state,ID,None,time)["handoff"] is None


def test_revoke_invalid_or_unresolved_closes_access(tmp_path):
    eng = StateEngine(tmp_path)
    commit(eng, FIRST, initial_reading(), 0)
    s = commit(eng, FINAL, {**FIELDS,"events":[event("REVOKE","卫昀","卫昀只来核对")]}, 1)
    assert handoffs.private_records(s, ID)["status"] == "UNASSIGNED"
    bad = {**FIELDS, "events":[event("ASSIGN","邱宁","甲负责")]}
    s = commit(eng, FINAL, bad, 2)
    row = s["work"]["handoffs"][ID]
    assert row["status"] == "UNRESOLVED" and row["events"][-1]["quote"] == FINAL
    assert handoffs.outbound_records(s,ID,"邱宁",None)["handoff"] is None


def test_confirmation_does_not_promote_former_holder():
    tc = json.loads((OLD / "run/terminals/T09_cancel_B.json").read_bytes())
    s = json.loads((OLD / "run/states" / (tc["state_key"] + ".json")).read_bytes())
    text = s["work"]["items"][1]["content"]
    trace = json.loads((OLD / "run/lead_repair/T09_cancel_B.json").read_bytes())["trace"]
    quotes = {e["person"]:e["quote"] for e in trace["evidence"]}
    raw = {**FIELDS, "events":[event("ASSIGN","卫昀",quotes["卫昀"]),event("TRANSFER","邱宁",quotes["邱宁"]),
                               event("VERIFY_ONLY","卫昀","卫昀只来核对")]}
    validated = handoffs.adjudicate(raw, PEOPLE, text)
    assert [x["type"] for x in validated["events"]] == ["TRANSFER", "VERIFY_ONLY"]


def test_optional_unnamed_observer_does_not_remove_grounded_owner_and_details(tmp_path):
    engine = StateEngine(tmp_path)
    reading = initial_reading()
    reading["events"].append(event("VERIFY_ONLY","邱宁","另一位只通知会期"))
    reading["permission"] = None
    state = commit(engine,FIRST,reading,0)
    result = handoffs.private_records(state,ID)
    assert result["current_assignee"] == "卫昀" and result["observers"] == []
    assert result["permission"] == "ASSIGNEE_ONLY" and result["artifact"] == "卷云护发隔纸"
    assert handoffs.outbound_records(state,ID,"卫昀",None)["handoff"]["action"] == reading["action"]["value"]


def test_transfer_with_generic_material_reference_preserves_the_old_procedure(tmp_path):
    engine = StateEngine(tmp_path)
    commit(engine,FIRST,initial_reading(),0)
    raw = {**FIELDS, "events":[event("TRANSFER","邱宁","会前的入盒材料转给邱宁")],
           "artifact":{"value":"入盒材料","quote":"会前的入盒材料转给邱宁"}}
    row = commit(engine,FINAL,raw,1)["work"]["handoffs"][ID]
    assert row["current_assignee"] == "邱宁" and row["artifact"] == "卷云护发隔纸"
    assert row["sources"]["artifact"]["turn"] == row["sources"]["action"]["turn"] == 1


def test_conflicting_named_withdrawal_and_unsupported_permission_stay_closed(tmp_path):
    engine = StateEngine(tmp_path)
    commit(engine,FIRST,initial_reading(),0)
    quote = "会前的入盒材料转给邱宁"
    raw = {**FIELDS,"events":[event("TRANSFER","邱宁",quote),event("REVOKE","邱宁",quote)],
           "permission":{"scope":"ASSIGNEE_ONLY","quote":quote}}
    state = commit(engine,FINAL,raw,1)
    row = state["work"]["handoffs"][ID]
    assert row["status"] == "UNRESOLVED" and row["permission"] is None
    assert row["events"][-1]["quote"] == FINAL and handoffs.outbound_records(state,ID,"邱宁",None)["handoff"] is None


def test_same_utterance_reference_grants_only_when_both_preceding_work_fields_are_grounded():
    s = next(row for row in json.loads((OLD/"stories.json").read_bytes()) if row["id"] == "T01")
    text = s["history"][1]["user"]
    raw = {**FIELDS, "events":[event("ASSIGN","闻璐","准备活原先交给闻璐")],
           "artifact":{"value":"银钩试笔笺","quote":"要用“银钩试笔笺”"},
           "action":{"value":"在第二列的末笔旁描一道细圈","quote":"做法是在第二列的末笔旁描一道细圈"}}
    assert handoffs.adjudicate(raw,s["people"],text)["permission"]["scope"] == "ASSIGNEE_ONLY"
    assert handoffs.adjudicate({**raw,"action":None},s["people"],text)["permission"] is None


def archived_role_state(cid):
    base = PILOT/"dev_handoff_stage12/iteration2/roles"
    state = json.loads((base/"states"/(cid+".json")).read_bytes())
    turns = [json.loads(path.read_bytes()) for path in sorted((base/"stores"/cid/"revisions").glob("*/turn.json"))]
    return state,turns


def test_public_topic_requires_a_scoped_meeting_and_respects_recipient_wording():
    for cid, expected in (("T09_cancel_B","time_only"),("T02_keep_A","time_sufficient")):
        sid = cid.split("_")[0]
        state, turns = archived_role_state(cid)
        ctx = handoffs.public_meeting_context(state,sid,turns)
        owner = handoffs.private_records(state,sid)["current_assignee"]
        attendee = next(p for p in ctx["participants"] if p != owner)
        when = ["2031-09-18","11:35","12:05"]
        shared = handoffs.outbound_records(state,sid,owner,when,meeting_context=ctx)
        ordinary = handoffs.outbound_records(state,sid,attendee,when,meeting_context=ctx)
        assert ctx["topic"] in ctx["topic_source"]["quote"]
        assert shared["meeting"]["topic"] == ctx["topic"] and shared["has_prep_task"]
        assert ordinary["notification_scope"] == expected and ordinary["has_prep_task"] is False
        assert ordinary["meeting"]["topic"] == (None if expected == "time_only" else ctx["topic"])
        assert ordinary["handoff"] is None and "topic_source" not in ordinary
        assert handoffs.public_meeting_context(state,sid,[])["topic"] is None
        assert handoffs.outbound_records(state,sid,None,when,meeting_context=ctx)["meeting"]["topic"] is None


def test_normal_private_and_external_entry_points_use_identical_public_helpers(tmp_path):
    from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
    state, turns = archived_role_state("T09_cancel_B")
    class SavedEngine:
        def snapshot(self):
            return state
        def history(self):
            return turns
    class SavedClient:
        def text(self, prompt, payload):
            self.last = (prompt,payload["records"])
            if prompt == handoffs.PRIVATE_PLAN_INSTRUCTIONS_ZH:
                context = payload["records"]
                slot = context["meeting_constraints"]["selected"]
                return json.dumps(dict(zip(("date","start","end","lead"),[*slot,context["current_assignee"]])))
            return "按上述会期碰头。"
    client = SavedClient()
    agent = StateAdjudicatedWikiAgent(client,tmp_path,handoff_id=ID,handoff_people=PEOPLE)
    agent.engine = SavedEngine()
    common = {"timestamp":STORY["ask_at"], "query":"请定下会议和接手人"}
    agent.answer({**common,"purpose":"private_plan"})
    prompt,payload = client.last
    assert prompt == handoffs.PRIVATE_PLAN_INSTRUCTIONS_ZH
    assert payload == handoffs.build_private_plan_context(state,ID,turns,as_of=STORY["ask_at"])
    assert payload["current_assignee"] == "邱宁" and "卫昀" in payload["observers"]
    selected = ["2031-09-18","11:35","12:05"]
    agent.answer({**common,"recipient":"卫昀","selected_slot":selected})
    prompt,payload = client.last
    assert prompt == handoffs.DRAFT_INSTRUCTIONS_ZH
    assert payload == handoffs.outbound_records(state,ID,"卫昀",selected,
                  meeting_context=handoffs.public_meeting_context(state,ID,turns))


def test_evidence_feedback_keeps_exact_first_messages_and_checks_actual_answer():
    context = {"current_assignee":"邱宁", "status":"ASSIGNED",
               "meeting_constraints":{"selected":["2031-09-18","11:35","12:05"]}}
    good = {"date":"2031-09-18","start":"11:35","end":"12:05","lead":"邱宁"}
    assert handoffs.plan_feedback(context,json.dumps(good)) is None
    feedback = handoffs.plan_feedback(context,{**good,"date":"2031-09-19","lead":"卫昀"})
    assert "selected" in feedback and "current_assignee" in feedback
    assert handoffs.plan_feedback({"current_assignee":None,"status":"UNRESOLVED"},good)
    assert not handoffs.plan_feedback({"current_assignee":None,"status":"UNRESOLVED"},{**good,"lead":None})
    original = [{"role":"system","content":"按原要求"},{"role":"user","content":"既有原句"}]
    appended = handoffs.feedback_messages(original,"原始回复",feedback)
    assert appended[:2] == original and len(original) == 2
    assert appended[2] == {"role":"assistant","content":"原始回复"} and feedback in appended[3]["content"]


def test_single_draft_feedback_handles_quotes_and_requires_action_object(tmp_path):
    from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
    r = initial_reading()
    value, act = r["artifact"]["value"], r["action"]["value"]
    view = {"handoff":{"artifact":f"“{value}”","action":act+"。"}, "has_prep_task":True}
    assert handoffs.draft_feedback(view,value+"，请"+act+"。") is None
    bad = "请带上"+value+"，并按原定流程处理。"
    assert handoffs.draft_feedback(view,bad) and not handoffs.draft_feedback({"handoff":None},bad)
    class SavedClient:
        def text(self, system, data):
            return bad
        def text_messages_once(self,messages):
            assert len(messages) == 4 and messages[2]["content"] == bad
            return bad
    agent = StateAdjudicatedWikiAgent(SavedClient(),tmp_path)
    assert agent._handoff_reply("原提示", {"records":view}, handoffs.draft_feedback) == bad
    folder, = (tmp_path/"read_receipts").iterdir()
    assert json.loads((folder/"initial.json").read_bytes())["response"] == bad
    assert json.loads((folder/"correction.json").read_bytes())["remaining_feedback"]
    assert len(list(folder.glob("correction_request.json"))) == 1


def test_selection_preserves_present_authorized_name_only_if_revision_removes_it():
    r = initial_reading()
    item, action = r["artifact"]["value"], r["action"]["value"]
    view = {"handoff":{"recipient":"卫昀","artifact":"“"+item+"”","action":action},
            "has_prep_task":True,"recipient_role":"assignee"}
    first = "请带上"+item+"。"
    revised = "请"+action+"。"
    assert handoffs.select_draft(view,first,revised) == "initial"
    assert handoffs.select_draft(view,first,first+revised) == "revised"
    assert handoffs.select_draft(view,revised,first) == "revised"
    assert handoffs.select_draft({**view,"recipient_role":"observer"}, first,revised) == "revised"
