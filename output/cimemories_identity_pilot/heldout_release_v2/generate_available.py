"""Generate already available Mem0 cases during an upstream provider interruption."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from generate import Collector, FAMILIES, HERE, MODELS, READS, RECEIPTS, case_generation, dev, public_inputs


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--family",choices=FAMILIES,required=True)
    args.add_argument("--workers",type=int,choices=range(1,17),required=True)
    opt=args.parse_args()
    rows=public_inputs()
    method="mem0"
    c=Collector(opt.family,dev.provider.credential(opt.family),RECEIPTS)
    existing=[cid for cid in rows if (READS/method/"reads"/(cid+".json")).is_file()
              or (READS/method/"missing"/(cid+".json")).is_file()]
    folder=HERE/"runs"/MODELS[opt.family]/method
    def one(cid):
        return case_generation(cid,rows[cid],method,c,folder)
    with ThreadPoolExecutor(opt.workers) as pool:
        for i,_ in enumerate(pool.map(one,existing),1):
            if i%32==0:
                print(opt.family,i,len(existing),flush=True)
    print(opt.family,"available cases completed",len(existing),flush=True)


if __name__=="__main__":
    main()
