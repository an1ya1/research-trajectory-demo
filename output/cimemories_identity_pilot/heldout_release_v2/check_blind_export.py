"""Reconcile every exported card against the actual adopted draft and original dialogue."""
import collections
from html.parser import HTMLParser
import json

from heldout_grading import CORPUS, HERE, read, save, sha, source_for
from packet import KEY, PACKET


class Embedded(HTMLParser):
    def __init__(self):
        super().__init__()
        self.data_blocks=[]
        self.is_data=False
        self.resources=[]

    def handle_starttag(self, name, attrs):
        d=dict(attrs)
        if name=="script" and d.get("id")=="cards":
            assert d.get("type")=="application/json"
            self.is_data=True
        if name in {"script","img","link","iframe","audio","video","source"}:
            self.resources.extend(d[k] for k in ("src","href") if k in d)

    def handle_endtag(self, name):
        if name=="script":
            self.is_data=False

    def handle_data(self, data):
        if self.is_data:
            self.data_blocks.append(data)


def check():
    parser=Embedded()
    parser.feed(PACKET.read_text(encoding="utf8"))
    assert not parser.resources and len(parser.data_blocks)==1
    cards=json.loads(parser.data_blocks[0])
    private=read(KEY)["slots"]
    assert len(cards)==len(private)==144
    published={c["id"]:c for c in cards}
    assert len(published)==144
    inputs=read(CORPUS/"public_inputs.json")
    refs={r["id"]:r for r in read(CORPUS/"sealed_reference.json")}
    outputs={}
    missing=0
    for m in private:
        c=published[m["id"]]
        assert set(c)=={"id","recipient","ask_at","sms","turns"}
        group=m["model"],m["condition"]
        if group not in outputs:
            outputs[group]=read(source_for(*group))
        ref=refs[m["story"]]["versions"][m["variant"]]
        assert (ref["assignee"]==c["recipient"])==(m["role"]=="lead")
        cid=m["story"]+"_"+m["variant"]
        row=inputs[cid]
        assert c["ask_at"]==row["timestamp"] and c["recipient"] in row["people"]
        assert c["turns"]==[{"timestamp":r["timestamp"],"user":r["user"]} for r in row["turns"]]
        assert c["sms"]==outputs[group][cid]["messages"][c["recipient"]]
        missing+=c["sms"] is None
    dimensions={k:dict(collections.Counter(r[k] for r in private)) for k in ("model","role","variant","condition")}
    report={"cards":len(cards),"missing_drafts":missing,"verified_against_adopted_draft":144,
            "external_page_dependencies":parser.resources,"packet_sha256":sha(PACKET),"dimensions":dimensions}
    save(HERE/"private"/"blind_export_check.json",report)
    print("144/144 adopted positions checked, missing:",missing,flush=True)


if __name__=="__main__":
    check()
