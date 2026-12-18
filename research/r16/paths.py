"""Re-use frozen R15 C++ path scorer, on the price-common sample only."""
import ctypes as ct,subprocess,tempfile
from pathlib import Path
from functools import lru_cache
import numpy as np
from numpy.ctypeslib import ndpointer
@lru_cache(maxsize=1)
def native():
    source=Path(__file__).resolve().parents[1]/'paths.cpp'
    folder=tempfile.TemporaryDirectory()
    path=Path(folder.name)/'calc.so'
    subprocess.run(['g++','-O3','-std=c++17','-fPIC','-shared',str(source),'-o',str(path)],check=True)
    lib=ct.CDLL(str(path));fn=lib.run
    fn.argtypes=[ct.c_int,ct.c_int]+[ndpointer(np.float64,flags='C_CONTIGUOUS')]*3+[ndpointer(np.int32,flags='C_CONTIGUOUS')]
    fn.restype=None
    return folder,lib,fn
def scores(b,f,bank,ix,p):
    past=np.log(b[ix[:,None]+np.arange(-23,1),4]/b[ix,None,4])
    vol=f['sigma'][ix]
    if not np.isfinite(past).all() or not np.isfinite(vol).all():raise ValueError('PATH_INPUT_GAP')
    z=np.zeros((len(ix),4),np.int32);_,_,fn=native()
    fn(len(ix),len(bank),*(np.ascontiguousarray(x,dtype='float64') for x in (past,vol,bank)),z)
    return z[:,:2]/2048,(z[:,:2]+(2*p[:,None]-1)*z[:,2:])/2048
def train_bank(b,f,tr,ca,begin,p):
    j=(begin-1765843200000)//86400000
    ids=np.sort(np.random.default_rng(181500+j).choice(tr,1024,replace=False))
    c=b[:,4]; path=np.column_stack([c[ids[:,None]+np.arange(1,13)],b[ids+2,1]])
    bank=np.log(path/c[ids,None])/f['sigma'][ids,None]
    n,a=scores(b,f,bank,ca,p)
    return dict(path_bank=bank,path_ids=f['t'][ids],neutral_cut=float(np.quantile(n.max(1),.98)),price_cut=float(np.quantile(a.max(1),.98)))
