import re, time, sys, signal
sys.path.insert(0,'.')
from app import contract_checks as CC
from app.aim_review import contract_code as K
INP={"sp":" "*50000+"x","mix":" \t"*25000+"x","wsp":"Schedule"+" "*50000+"x","wmix":"Schedule"+" \t"*25000+"x"}
class T(Exception): pass
def h(*a): raise T()
signal.signal(signal.SIGALRM,h)
for mod in (CC,K):
    for n,v in vars(mod).items():
        if isinstance(v,re.Pattern):
            for k,t in INP.items():
                for meth in ("match","fullmatch","search"):
                    signal.alarm(3); t0=time.perf_counter()
                    try:
                        getattr(v,meth)(t)
                        if time.perf_counter()-t0>0.05: print("SLOW",n,k,meth)
                    except T: print("TIMEOUT",n,k,meth)
                    signal.alarm(0)
