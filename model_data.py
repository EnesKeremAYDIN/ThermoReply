"""Expanded task corpus. Labels use construction, never model outputs.

The frozen benchmark uses program wrappers absent from training. Numeric
variations are not independent semantic tasks; report family metrics as well.
No user source is executed. Model inference remains neural-only.
"""
from functools import lru_cache
from dataset import examples
from thermoreply import prompt_ids, ALPHABET, MAX_QUESTION, DIVISION, EMPTY_LIST, BOUNDS, OK, UNSURE

WRAPPERS = {
 'train': ('result = {x}', 'print({x})', 'answer = ({x}) + 1', 'print(({x}))'),
 'validation': ('out = 3 + ({x})', 'print(abs({x}))'),
 'test': ('out = ({x}) - 7', 'print(2 * ({x}))', 'out = abs(({x})) + 2'),
}
LIST_WRAPPERS = {
 'train': ('print(data[{i}])', 'result = data[{i}]', 'print(abs(data[{i}]))', 'result = (data[{i}],)'),
 'validation': ('result = 8 + data[{i}]', 'print(data[{i}] * 5)'),
 'test': ('print(3 - data[{i}])', 'result = abs(data[{i}]) + 7', 'result = (data[{i}] == 5)'),
}

def generated(split):
 for n in range(1, 19):
  for op in ('/', '//', '%'):
   for denominator in ('0', '2', '-0', '-3', f'({n}-{n})', f'({n}+1)'):
    zero=denominator in ('0','-0',f'({n}-{n})')
    for wrapper in WRAPPERS[split]:
     yield {'source':wrapper.format(x=f'{n} {op} {denominator}'), 'expected':DIVISION if zero else OK,'family':'arithmetic'}
 for length in range(5):
  for start in range(1, 13):
   values=','.join(str(start+k) for k in range(length))
   for index in range(-5, 6):
    label=EMPTY_LIST if not length else (OK if -length<=index<length else BOUNDS)
    for wrapper in LIST_WRAPPERS[split]:
     source=f'data = [{values}]\n'+wrapper.format(i=index)
     yield {'source':source,'expected':label,'family':'indexing'}
 # Safe/OOD counterexamples: no division or indexing is implied by a zero.
 for n in range(1, 26):
  for wrapper in WRAPPERS[split]:
   yield {'source':wrapper.format(x=f'{n} * 0'),'expected':UNSURE,'family':'unsupported'}
   yield {'source':wrapper.format(x=f'{n} + 0'),'expected':UNSURE,'family':'unsupported'}
 # Unknown runtime conditions cannot be resolved as an unconditional error.
 if split=='train':
  for n in range(1,19):
   for op in ('/','//','%'):
    yield {'source':f'if enabled:\n    print({n} {op} 0)','expected':UNSURE,'family':'conditional'}

def unique(records):
 result={}
 for item in records:
  key=tuple(prompt_ids(item['source']))
  if not 1<=len(key)<=MAX_QUESTION or any(t<5 or t>=len(ALPHABET) for t in key):continue
  old=result.get(key)
  if old and old['expected']!=item['expected']:raise ValueError('Contradictory corpus labels')
  result[key]=item
 return result

@lru_cache(None)
def corpus():
 # Expanded labels override legacy UNKNOWN examples for newly supported indices.
 train=unique(generated('train'))
 for source,label in examples('train'):
  key=tuple(prompt_ids(source))
  train.setdefault(key,{'source':source,'expected':label,'family':'legacy'})
 validation=unique(generated('validation'))
 validation={k:v for k,v in validation.items() if k not in train}
 test=unique(generated('test'))
 test={k:v for k,v in test.items() if k not in train and k not in validation}
 return {'train':list(train.values()),'validation':list(validation.values()),'test':list(test.values())}

def expanded_examples(split):
 records = [(x['source'],x['expected']) for x in corpus()[split]]
 if split == 'train':
  # Rehearsal weights preserve the original taught loop/list families.
  labels={tuple(prompt_ids(s)):a for s,a in records}
  rehearsal=[(s,a) for s,a in examples('train') if labels.get(tuple(prompt_ids(s)),a)==a]
  records += rehearsal * 3
 return records
