"""Corpus contracts and train/evaluation contamination regression checks."""
import json
from pathlib import Path
import unittest
from model_data import corpus,expanded_examples
from thermoreply import prompt_ids,BOUNDS,OK,EMPTY_LIST

class ModelCorpusTest(unittest.TestCase):
 def test_primary_splits_have_no_exact_token_overlap(self):
  seen=set()
  for records in corpus().values():
   keys={tuple(prompt_ids(row['source'])) for row in records}
   self.assertEqual(len(keys),len(records))
   self.assertFalse(seen.intersection(keys));seen.update(keys)

 def test_final_audit_is_large_and_separate(self):
  path=Path(__file__).parent/'artifacts/candidates/final-audit.json'
  rows=json.loads(path.read_text(encoding='utf-8'))
  self.assertGreaterEqual(len(rows),1000)
  seen={tuple(prompt_ids(x['source'])) for group in corpus().values() for x in group}
  self.assertTrue(all(tuple(prompt_ids(x['source'])) not in seen for x in rows))

 def test_rehearsal_never_reintroduces_label_contradictions(self):
  labels={}
  for source,answer in expanded_examples('train'):
   key=tuple(prompt_ids(source))
   self.assertEqual(labels.setdefault(key,answer),answer)

 def test_negative_and_positive_boundary_labels(self):
  rows=corpus()['train'];labels={x['source']:x['expected'] for x in rows}
  self.assertEqual(labels['data = [1]\nprint(data[-1])'],OK)
  self.assertEqual(labels['data = [1]\nprint(data[-2])'],BOUNDS)
  self.assertEqual(labels['data = [1]\nprint(data[1])'],BOUNDS)
  self.assertEqual(labels['data = []\nprint(data[0])'],EMPTY_LIST)

 def test_comment_and_name_transformations_preserve_input(self):
  for row in corpus()['train'][:1000]:
   source=row['source'];self.assertEqual(prompt_ids(source),prompt_ids(source+' # explanatory comment'))

 def test_constructed_labels_match_independent_bounded_ast_oracle(self):
  from corpus_oracle import label
  for records in corpus().values():
   for row in records:
    if row['family']=='legacy':continue
    with self.subTest(source=row['source']):self.assertEqual(label(row['source']),row['expected'])
  rows=json.loads((Path(__file__).parent/'artifacts/candidates/final-audit.json').read_text(encoding='utf-8'))
  for row in rows:
   with self.subTest(audit=row['source']):self.assertEqual(label(row['source']),row['expected'])

if __name__=='__main__':unittest.main()
