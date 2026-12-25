"""V23 D4. All input times are closed-at milliseconds. No label or network access."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'paired/confirmation'))
import capture as prior
from capture import d1, d2, require, np, pd, candidate

VERSION = 'V23-D4'
H = (30,45,60)
LAG = 1
FLOW = 24
DAY = 288
SYMBOL = 'BTC-USDT-SWAP'
WEIGHTS = HERE/'weights.json'


def design(frame, buy):
    """Align signed inputs with the last hour, without using its eventual outcome."""
    x = d2.inputs(frame)
    close, high, low, op, wap = (1e4*np.log(frame[k]) for k in ('close','high','low','open','vwap'))
    v = frame.volume
    require(isinstance(buy,pd.Series) and buy.index.equals(frame.index),'flow alignment')
    require((buy.isna() | ((buy>=0)&(buy<=v+1e-6))).all(),'bad taker volume')
    ret = close.diff()
    ref = np.sign(close.diff(12))
    for n in (6,3,1,24,72):
        ref = ref.mask(ref==0, np.sign(close.diff(n)))
    ref = ref.mask(ref==0,1)
    z = {}
    def directed(key,s):
        z[key] = s*ref
    def scale(n):
        return np.sqrt(ret.pow(2).rolling(n).sum().clip(lower=n))
    rv = scale(DAY)/np.sqrt(DAY)
    avg = v.rolling(DAY).mean()
    for n in (1,3,6,12,36,72,288):
        directed(f'move{n}',x[f'move{n}'])
        directed(f'eff{n}',x[f'eff{n}'])
        directed(f'edge{n}',x[f'pos{n}'])
        directed(f'wap{n}',x[f'wap{n}'])
    for n in (1,3,6,12,36):
        energy = scale(n)
        top, floor = high.rolling(n).max(),low.rolling(n).min()
        start = op.shift(n-1)
        upper = top - pd.concat([start,close],axis=1).max(axis=1)
        lower = pd.concat([start,close],axis=1).min(axis=1) - floor
        span = (top-floor).clip(lower=1)
        vol = np.log(v.rolling(n).mean()/avg).clip(-4,4)
        z[f'activity{n}'] = vol
        z[f'relative_volatility{n}'] = np.log(energy/np.sqrt(n)/rv).clip(-4,4)
        directed(f'wick{n}',(lower-upper)/span)
        directed(f'volume_pressure{n}',x[f'move{n}']*vol)
        directed(f'slowdown{n}',x[f'move{n}']-x[f'move{n}'].shift(n))
        directed(f'price_per_volume{n}',((close-start)/energy/(.5+np.exp(vol))).clip(-5,5))
    directed('prior_hour',x.move12.shift(12))
    directed('exhaustion',x.move3-x.move12.shift(3))
    directed('close_vwap',((close-wap)/rv).clip(-5,5))
    z['hour_effort'] = x.move12.abs()*x.eff12.abs()
    z['day_realized_volatility'] = np.log(rv)
    z['directional_persistence'] = x.move12*x.move12.shift(12)
    for k in ('index_px','mark_px'):
        for tag in ('dist','change1','change3','change12'):
            directed(k+'_'+tag,x[k+'_'+tag])
    # Only bars whose end is <= T-5m. A missing flow invalidates the sample.
    net = (2*buy-v).shift(LAG)
    size = v.shift(LAG)
    for n in (1,3,6,12):
        imbalance = net.rolling(n).sum()/size.rolling(n).sum()
        a = imbalance*ref
        aligned = x[f'move{n}'].shift(LAG)*ref
        z[f'flow{n}'] = a
        z[f'flow_change{n}'] = (imbalance-imbalance.shift(n))*ref
        z[f'flow_price{n}'] = aligned*a
        z[f'weak_response{n}'] = a/(.25+aligned.abs())
        z[f'flow_effort{n}'] = a*np.log(size.rolling(n).mean()/avg).clip(-4,4)
    features = pd.DataFrame(z).round(7)
    return features,ref


def raw_score(matrix,head):
    """Numeric export, no pickle or sklearn in the online prediction path."""
    require(np.isfinite(matrix).all(),'non-finite design')
    linear = matrix @ np.asarray(head['coef'])+head['offset']
    total = np.full(len(matrix),head['initial'],dtype=float)
    for tree in head['trees']:
        # Node arrays have shape [input, threshold, left, right, leaf_value].
        leaf = np.zeros(len(matrix),dtype=np.int32)
        nodes = np.asarray(tree)
        for _ in range(3):
            idx,cut,a,b,_ = nodes[leaf].T
            leaf = np.where(matrix[np.arange(len(matrix)),idx.astype(int)]<=cut,a,b).astype(np.int32)
        require(np.all(nodes[leaf,2]==leaf) and np.all(nodes[leaf,3]==leaf),'tree depth')
        total += nodes[leaf,4]
    return linear,total,(linear+total)/2


def load(file=WEIGHTS):
    m=json.loads(file.read_text())
    require(m['version']==VERSION and m['symbol']==SYMBOL and m['lag']==LAG and
            m['cutoff']==d1.CUTOFF and m['through']==d1.START+335*DAY*d1.STEP and
            [k['minutes'] for k in m['heads']]==list(H),'unexpected model')
    require(all(h['threshold']>0 and h['end']<m['through'] and
                len(h['coef'])==len(m['features']) for h in m['heads']), 'model boundary')
    return m


def predict(b,buys,model):
    require(len(b)==DAY+1 and len(buys)==FLOW,'wrong live input length')
    buy=pd.Series(np.nan,index=b.index)
    buy.iloc[-FLOW-LAG:-LAG]=buys
    x,ref=design(b,buy)
    require(list(x)==model['features'],'feature order')
    r=int(ref.iat[-1])
    terms=[raw_score(x.to_numpy()[-1:],h) for h in model['heads']]
    u,v,s=([float(q[i][0]) for q in terms] for i in range(3))
    return dict(reference=r,linear=u,tree=v,continuation_logits=s,
                directions=[r if a>0 else -r for a in s],
                strong=[abs(a)>=h['threshold'] for a,h in zip(s,model['heads'])])
