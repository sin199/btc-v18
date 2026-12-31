"""Portable raw attachment indexes, without network or model code."""
from collections import Counter
from io import StringIO
import csv
import hashlib
import json

FIRST = 1798707600000
SLOTS = tuple(FIRST+300000*i for i in range(265))
OFFSETS = (0,2,5,10,15,20,25,30,32,35,40,45,47,50,55,60,62,65)


def require(c,tag):
    if not c:
        raise ValueError(tag)


def typed(path):
    if not path.is_file():
        return None, None
    data=path.read_bytes()
    return json.loads(data),hashlib.sha256(data).hexdigest()


def as_csv(header,rows,sep=','):
    stream=StringIO()
    writer=csv.writer(stream,lineterminator='\n',delimiter=sep)
    writer.writerow(header.split())
    writer.writerows(rows)
    return stream.getvalue().encode('utf8')


def issue_list(folder,asof):
    """All nominal bars in fixed order. Never infer an issue from a candle or a trade."""
    data=[]
    ids=set()
    for slot,bar in enumerate(SLOTS,1):
        name=f'okx-{bar}.json'
        issue,h=typed(folder/'issues'/name)
        receipt,rh=typed(folder/'receipts'/name)
        miss,mh=typed(folder/'missing'/name)
        if not issue:
            require(not receipt,'receipt without issue')
            status='missed' if miss or asof>=bar+90000 else 'not due'
            data.append([slot,bar,None,None,status,None,None,mh])
            continue
        require(not miss and issue['bar']==bar and issue['slot']==slot,'bar slot')
        require((issue['venue'],bar) not in ids,'duplicate')
        ids.add((issue['venue'],bar))
        saved=None
        if not receipt:
            status='no receipt'
        else:
            require(receipt['hash']==h and issue['issued']==receipt['issued'] and
                    receipt['bar']==bar and receipt['saved']<=asof,'receipt')
            saved=receipt['savedExchange']
            status='late receipt' if not receipt['valid'] else 'valid' if issue['g3'] else 'no auxiliary'
        data.append([slot,bar,issue['issued'],saved,status,h,rh,None])
    return as_csv('slot bar issued saved_exchange status issue_sha256 receipt_sha256 missing_sha256',data,'\t')


def pair_rows(folder,asof):
    """Consecutive trade proof or explicit absence for every accepted time offset."""
    for slot,bar in enumerate(SLOTS,1):
        name=f'okx-{bar}.json'
        receipt,_=typed(folder/'receipts'/name)
        if not receipt or not receipt['valid']:
            continue
        require(receipt['bar']==bar and receipt['saved']<=asof,'snapshot')
        for off in OFFSETS:
            stem=f'{bar}-{off:02d}'
            due=receipt['issued']+off*60000
            proof,digest=typed(folder/'pairs'/(stem+'.json'))
            errors=0
            for attempt in range(1,6):
                f=folder/'pair-errors'/f'{stem}-{attempt}.json'
                if not f.exists():
                    break
                errors+=1
            prefix=[slot,bar,receipt['issued'],off,due]
            if proof:
                require(proof['bar']==bar and proof['offset']==off and proof['due']==due and
                        proof['issueSha256']==receipt['hash'] and proof['issued']==receipt['issued'],
                        'wrong origin or target')
                a,b=proof['previous'],proof['next']
                checked=proof['pages'][-1]['received']
                require(a['id']+1==b['id'] and a['t']<due<=b['t']<=due+15000 and b['t']<=checked<=asof,
                        'invalid sequence')
                yield prefix+['verified',a['id'],a['t'],a['price'],b['id'],b['t'],b['price'],
                              b['t']-due,checked,errors,digest]
            else:
                state='missing' if asof>=due+19000 else 'pending'
                yield prefix+[state]+[None]*8+[errors,None]


def tables(folder,asof):
    rows=list(pair_rows(folder,asof))
    times=as_csv('slot bar issued offset target status previous_id previous_ms previous_price '
                 'trade_id trade_ms price lag_ms checked_ms lookup_failures proof_sha256',rows)
    return {'issues.tsv':issue_list(folder,asof),'trades.csv':times},dict(Counter(r[5] for r in rows))


def check_initial(root):
    with (root/'initial-digests.tsv').open(encoding='utf8') as file:
        anchors=list(csv.DictReader(file,delimiter='\t'))
    with (root/'issues.tsv').open(encoding='utf8') as file:
        full=list(csv.DictReader(file,delimiter='\t'))
    require(len(anchors)==4 and len(full)==265,'index length')
    for a,b in zip(anchors,full):
        require(all(b[k]==v for k,v in a.items()),'initial digest mismatch')
