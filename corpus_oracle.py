"""Test-only independent bounded AST label validator; never answers product requests.

Supports literal lists, constant indices and integer constant arithmetic only.
It does not execute source, resolve arbitrary calls or model Python generally.
"""
import ast
from thermoreply import DIVISION,BOUNDS,EMPTY_LIST,OK,UNSURE

def constant(node):
 if isinstance(node,ast.Constant) and type(node.value) is int:return node.value
 if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
  value=constant(node.operand);return -value if isinstance(node.op,ast.USub) else value
 if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult)):
  left,right=constant(node.left),constant(node.right)
  if isinstance(node.op,ast.Add):return left+right
  if isinstance(node.op,ast.Sub):return left-right
  return left*right
 raise ValueError('Outside bounded constant syntax')

def label(source):
 tree=ast.parse(source);lists={};found=False
 if any(isinstance(n,(ast.If,ast.IfExp,ast.For,ast.While,ast.Try)) for n in ast.walk(tree)):return UNSURE
 for statement in tree.body:
  if isinstance(statement,ast.Assign) and len(statement.targets)==1 and isinstance(statement.targets[0],ast.Name) and isinstance(statement.value,ast.List):
   lists[statement.targets[0].id]=len(statement.value.elts)
 for node in ast.walk(tree):
  if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Div,ast.FloorDiv,ast.Mod)):
   try:value=constant(node.right)
   except ValueError:return UNSURE
   if value==0:return DIVISION
   found=True
  if isinstance(node,ast.Subscript):
   if not isinstance(node.value,ast.Name) or node.value.id not in lists:return UNSURE
   try:index=constant(node.slice)
   except ValueError:return UNSURE
   size=lists[node.value.id]
   if size==0:return EMPTY_LIST
   if not -size<=index<size:return BOUNDS
   found=True
 return OK if found else UNSURE
