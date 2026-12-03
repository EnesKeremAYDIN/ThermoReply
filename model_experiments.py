"""Isolated, reproducible candidate training. Never writes the active model."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent

def run(hidden, seed):
 directory=ROOT/f'artifacts/candidates/h{hidden}-s{seed}'
 directory.mkdir(parents=True,exist_ok=True)
 with (directory/'training.log').open('w',encoding='utf-8') as log:
  result=subprocess.run([sys.executable,'-B',str(ROOT/'train.py'),'--expanded',
    '--hidden',str(hidden),'--seed',str(seed),'--epochs','200','--threads','1',
    '--output',str(directory)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
 return {'hidden':hidden,'seed':seed,'exit_code':result.returncode}

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--workers',type=int,default=2)
 args=parser.parse_args()
 # Complete uniform sweep; every run has its own checkpoint and log.
 jobs=[(h,s) for h in (48,64,80) for s in (7,19,43)]
 with ThreadPoolExecutor(max_workers=args.workers) as pool:
  results=list(pool.map(lambda pair:run(*pair),jobs))
 print(json.dumps(results),flush=True)
