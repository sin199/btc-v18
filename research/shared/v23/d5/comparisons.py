"""Time splits and independent D1 refits. Training never sees a test label."""
import gzip
import hashlib
import io
from d5_model import HERE, d1, D, HORIZONS, STEP, np, pd, signed_price, sides
from core import COLS, BASE, validate

SHA = {
    'okx': '5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82',
    'bn': 'b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f',
    'recent_okx': '9657e1db1cc6db2b163f532b467e8d4f65afe5b553689603d2681673dc358f2f',
    'recent_bn': 'e94e43207971d9e8ab25c8970eba767ff9ce38a06e8fe01f3a5e70aaf39402a4',
}


def check_frame(data, start, days):
    validate(data)
    if list(data) != COLS or len(data) != days*D or data.t.iat[0] != start+STEP:
        raise ValueError('unexpected frame')
    return data


def extension(path):
    raw = gzip.decompress(path.read_bytes())
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != 'ae3bee2edc936c0e6d548a8374908ba6db719bf9c0d415f845952e97665a889a':
        raise ValueError('OKX extension changed')
    print('OKX extension SHA-256', checksum, flush=True)
    b = pd.read_csv(io.BytesIO(raw), float_precision='round_trip')
    return check_frame(b, d1.START-730*D*STEP, 730)


def archive(venue):
    if d1.digest(BASE / {'bn':'binance.bin','okx':'okx.bin'}[venue]) != SHA[venue]:
        raise ValueError('archive hash')
    return check_frame(d1.archive(venue, d1.END), d1.START, 365)


def recent(venue):
    path = HERE.parent/'joint-target'/'inputs'/f'{venue}.csv.gz'
    if d1.digest(path) != SHA['recent_'+venue]:
        raise ValueError('recent archive hash')
    return check_frame(pd.read_csv(path, float_precision='round_trip'), d1.CUTOFF+D*STEP, 12)


def folds(start_day, stop_day):
    day = start_day
    while day < stop_day:
        end = min(day+30, stop_day)
        if stop_day-end < 15:
            end = stop_day
        # [begin, start) is for fitting. [start, stop) includes a 12-bar embargo.
        yield max(0, day-365)*D, day*D, end*D
        day = end


def positions(start, stop):
    idx = np.arange(start, stop-12)
    if len(idx) < 1 or idx[-1]+12 >= stop:
        raise ValueError('invalid common test window')
    return idx


def d1_directions(x, close, index, begin=None, stop=None, venue=None):
    if venue is None:
        from train import fit_head
        pairs = []
        for h in HORIZONS:
            idx, y = d1.targets(close[begin:stop], h)
            assert idx[-1]+begin+h//5 < stop <= index[0]
            train = x[idx+begin]
            pairs.append([fit_head(name, train, y, train[::137]) for name in d1.FAMILIES])
    else:
        pairs = d1.load(venue)['heads']
    return sides(np.column_stack([sum(d1.probability(head, x[index])[:, 1] for head in pair)-1
                                  for pair in pairs]))


def frame(b, index, d1_sides):
    close = b.close.to_numpy()
    return pd.DataFrame({
        't': np.repeat(b.t.to_numpy()[index], 3), 'h': np.tile(HORIZONS,len(index)),
        'start': np.repeat(close[index], 3),
        'end': np.column_stack([close[index+h//5] for h in HORIZONS]).ravel(),
        'actual': np.column_stack([signed_price(close,index,h) for h in HORIZONS]).ravel(),
        'd1': d1_sides.ravel(),
        'trend': np.repeat(np.sign(close[index]-close[index-12]).astype('int8'), 3),
    })
