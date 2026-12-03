"""Raw neural evaluation, with separate development and locked audit evidence."""
import ctypes
from collections import Counter,defaultdict
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time
import torch
from thermoreply import WindowsModel,prompt_ids,decode,MAX_ANSWER,OK,DIVISION,BOUNDS,EMPTY_LIST
from train import CharacterGRU,predict
from dataset import examples

ROOT=Path(__file__).resolve().parent

def raw(model,source):
 tokens=prompt_ids(source)
 src=(ctypes.c_uint16*len(tokens))(*tokens);out=(ctypes.c_uint8*MAX_ANSWER)()
 count=model.generate(src,len(tokens),out,len(out))
 return decode(out[:count]),list(out[:count])

def score(records,predictions):
 classes=defaultdict(lambda:{'correct':0,'total':0});families=defaultdict(lambda:{'correct':0,'total':0})
 false_clear=issues=0;bad=0
 for row,pred in zip(records,predictions):
  expected=row['expected'];correct=pred==expected
  for entry in (classes[expected],families[row.get('family','legacy')]):entry['correct']+=correct;entry['total']+=1
  if expected in (DIVISION,BOUNDS,EMPTY_LIST):issues+=1;false_clear+=pred==OK
  if pred not in ('looks fine','not sure','division by zero','index out of range','accessing an empty list'):bad+=1
 confusion=Counter((x['expected'],p) for x,p in zip(records,predictions))
 for name,entry in classes.items():
  predicted_count=sum(p==name for p in predictions)
  entry['precision']=entry['correct']/predicted_count if predicted_count else 0
  entry['recall']=entry['correct']/entry['total'] if entry['total'] else 0
  pr,rc=entry['precision'],entry['recall'];entry['f1']=2*pr*rc/(pr+rc) if pr+rc else 0
 return {'correct':sum(x['expected']==p for x,p in zip(records,predictions)),'total':len(records),
   'false_clear':false_clear,'issue_total':issues,'false_clear_rate':false_clear/issues if issues else 0,
   'false_alarm':sum(x['expected']==OK and p in (DIVISION,BOUNDS,EMPTY_LIST) for x,p in zip(records,predictions)),
   'ood_total':sum(x['expected']=='not sure' for x in records),
   'ood_wrong_confident':sum(x['expected']=='not sure' and p!='not sure' for x,p in zip(records,predictions)),
   'malformed_outputs':bad,'classes':dict(classes),'families':dict(families),
   'confusion':[{'expected':e,'predicted':p,'count':n} for (e,p),n in sorted(confusion.items())]}

def build_candidate(directory,mode='int8'):
 subprocess.run([sys.executable,str(ROOT/'export_model.py'),'--artifacts',str(directory),'--mode',mode],check=True,cwd=ROOT,stdout=subprocess.DEVNULL)
 work=directory/'build_workspace';(work/'artifacts').mkdir(parents=True,exist_ok=True)
 for name in ('runtime.c','build.ps1'):shutil.copy2(ROOT/name,work/name)
 checkpoint=torch.load(directory/'model_fp32.pt',weights_only=True,map_location='cpu')
 hidden=checkpoint['state']['gru.weight_hh_l0'].shape[1]
 (work/'runtime.h').write_text(re.sub(r'#define THERMOREPLY_HIDDEN \d+',f'#define THERMOREPLY_HIDDEN {hidden}',(ROOT/'runtime.h').read_text()),encoding='utf-8')
 shutil.copy2(directory/'model_int8.h',work/'artifacts/model_int8.h')
 with (directory/'c-build.log').open('w') as log:subprocess.run(['powershell','-NoProfile','-File',str((work/'build.ps1').resolve())],cwd=work,check=True,stdout=log,stderr=subprocess.STDOUT)
 shutil.copy2(work/'artifacts/thermoreply.dll',directory/'thermoreply.dll')
 return hidden

def evaluate(directory,records):
 model=WindowsModel(directory/'thermoreply.dll');answers=[];raw_rows=[]
 for row in records:
  start=time.perf_counter_ns();answer,tokens=raw(model,row['source']);elapsed=(time.perf_counter_ns()-start)/1e6
  answers.append(answer);raw_rows.append({**row,'answer':answer,'answer_tokens':tokens,'windows_ms':elapsed})
 return score(records,answers),raw_rows

if __name__=='__main__':
 torch.set_num_threads(1)
 directory=Path(sys.argv[1]).resolve();build_candidate(directory)
 rec=json.loads((ROOT/'artifacts/candidates/frozen-test.json').read_text())
 metrics,rows=evaluate(directory,rec)
 (directory/'development-raw.json').write_text(json.dumps({'metrics':metrics,'results':rows},indent=2),encoding='utf-8')
 print(json.dumps(metrics),flush=True)
