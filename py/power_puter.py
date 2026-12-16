"""The Power Puter is a powerful node that can compute and evaluate Python-like code safely allowing
for complex operations for primitives and workflow items for output. From string concatenation, to
math operations, list comprehension, and node value output.

Originally based off https://github.com/pythongosssss/ComfyUI-Custom-Scripts/blob/aac13aa7ce35b07d43633c3bbe654a38c00d74f5/py/math_expression.py
under an MIT License https://github.com/pythongosssss/ComfyUI-Custom-Scripts/blob/aac13aa7ce35b07d43633c3bbe654a38c00d74f5/LICENSE
"""

import ast
import copy
import json
import random
import re
import time
import operator as op
import datetime
import torch
import numpy as np

from typing import Any, Iterable, Optional, Union
from types import BuiltinMethodType, FunctionType, MappingProxyType, MethodType
from zoneinfo import ZoneInfo

from .constants import get_category, get_name
from .utils import ByPassTypeTuple, FlexibleOptionalInputType, any_type, get_dict_value
from .log import log_node_error, log_node_warn, log_node_info
from .power_puter_builtins import PowerPuterBuiltins

AstNumConstantClasses = (ast.Num, ast.Constant) if hasattr(ast, "Num") else (ast.Constant)


class LoopBreak(Exception):
  """A special error type that is caught in a loop for correct breaking behavior."""

  def __init__(self):
    super().__init__('Cannot use "break" outside of a loop.')


class LoopContinue(Exception):
  """A special error type that is caught in a loop for correct continue behavior."""

  def __init__(self):
    super().__init__('Cannot use "continue" outside of a loop.')


_BUILTINS = PowerPuterBuiltins()

_INSPECTING_BUILTINS = ('type', 'str', 'print', 'bool', 'len', 'dir')
_REPACKING_BUILTINS = ('list', 'tuple', 'enumerate', 'choice')
_REPACKING_LIST_METHODS = ('append', 'extend', 'insert', 'pop', 'clear', 'copy', 'reverse')
_STORED_ARGUMENT_INDEX = {'append': 0, 'insert': 1}
_ITERATING_LIST_METHODS = ('extend',)
_MAX_DICTS_REMEMBERED = 64


def _public_names(obj, exclude=()) -> frozenset:
  return frozenset(n for n in dir(obj) if not n.startswith('_') and n not in exclude)


_DICT_VIEWS = (type({}.keys()), type({}.values()), type({}.items()))
# Reading what these hold would use it up or run it.
_UNREADABLE_TYPES = (enumerate, MappingProxyType)
_SCALAR_TYPE_IDS = frozenset(map(id, (str, bytes, int, float, complex, bool, type(None))))

_ALLOWED_ATTRS = MappingProxyType({
  type(_BUILTINS): _public_names(_BUILTINS),
  type(_BUILTINS.random): _public_names(_BUILTINS.random),
  type(_BUILTINS.datetime): _public_names(_BUILTINS.datetime),
  PowerPuterBuiltins.PowerLoraLoaderWrapper:
    _public_names(PowerPuterBuiltins.PowerLoraLoaderWrapper),
  **{
    typ: _public_names(typ) for typ in (
      int, float, complex, bytes, list, tuple, dict, set, frozenset, range, slice, type(...),
      type(None), MappingProxyType, *_DICT_VIEWS, enumerate, type(re.compile('').finditer('')),
      re.Pattern, re.Match, datetime.date, datetime.datetime, datetime.time, datetime.timedelta,
      datetime.timezone, datetime.tzinfo, ZoneInfo, type(datetime.date.min.isocalendar()),
      torch.Size, torch.dtype, torch.device, np.dtype
    )
  },
  # `format` and `format_map` can read attributes of their arguments.
  str: _public_names(str, exclude=('format', 'format_map')),
  # `tofile` and `dump` write files. `resize` can free memory that a view still reads.
  np.ndarray: _public_names(np.ndarray, exclude=('tofile', 'dump', 'resize')),
  np.generic: _public_names(np.generic, exclude=('tofile', 'dump')),
  # The hooks keep a callback to run later. The rest return memory that was never written.
  torch.Tensor: _public_names(
    torch.Tensor,
    exclude=(
      'register_hook', 'register_post_accumulate_grad_hook', 'new', 'new_empty',
      'new_empty_strided', 'resize_', 'resize_as_', 'resize_as_sparse_', 'set_', 'sparse_resize_'
    )
  ),
})

_ALLOWED_CLASSES = frozenset((
  *(v for v in vars(_BUILTINS.datetime).values() if isinstance(v, type)),
  *np.sctypeDict.values(),
))

_LISTED_TYPE_IDS = frozenset(map(id, _ALLOWED_ATTRS))

# Gates read a value through its listed type, never through the value: an object can fake its
# `__class__`, and a subclass can override how it describes or iterates itself. A class is likewise
# read through `type`, as its metaclass can override how it hashes, compares and gives attributes.
# pylint: disable=unnecessary-dunder-call,unidiomatic-typecheck
_mro_of = type.__dict__['__mro__'].__get__
_dict_of = type.__dict__['__dict__'].__get__
_name_of = type.__dict__['__name__'].__get__


def _listed_ancestor(cls: type) -> Optional[type]:
  return next((typ for typ in _mro_of(cls) if id(typ) in _LISTED_TYPE_IDS), None)


def _listed_type(value) -> Optional[type]:
  typ = _listed_ancestor(type(value))
  # An array of Python objects hands every operation on it to those objects.
  if typ in (np.ndarray, np.generic) and typ.dtype.__get__(value).hasobject:
    return None
  return typ


def _held(value, typ: type) -> Iterable:
  if typ is dict:
    held = (*dict.keys(value), *dict.values(value))
  elif typ in (list, tuple, set, frozenset):
    held = tuple(typ.__iter__(value))
  elif typ in _DICT_VIEWS:
    held = tuple(value)
  elif typ is slice:
    held = (value.start, value.stop, value.step)
  else:
    return ()
  # Scalars hold nothing, and one pass over the types is far cheaper than a visit to each.
  return () if _SCALAR_TYPE_IDS.issuperset(map(id, map(type, held))) else held


def _public_fields(cls: type) -> frozenset:
  declared = (_dict_of(typ).get('__match_args__') for typ in _mro_of(cls))
  fields = next((names for names in declared if names is not None), ())
  if type(fields) is not tuple:
    return frozenset()
  return frozenset(name for name in fields if type(name) is str and not name.startswith('_'))


def _is_allowed_class(value) -> bool:
  return type(value) is type and value in _ALLOWED_CLASSES


# pylint: enable=unnecessary-dunder-call,unidiomatic-typecheck


def _find_unlisted(values, deep=False):
  pending, seen = list(values), {}
  while pending:
    value = pending.pop()
    typ = _listed_type(value)
    if typ is None:
      return value
    if deep and id(value) not in seen:
      seen[id(value)] = value
      if typ in _UNREADABLE_TYPES:
        return value
      pending.extend(_held(value, typ))
  return None


def _allowed_attrs(instance) -> frozenset:
  if issubclass(type(instance), type):
    typ = _listed_ancestor(instance) if _is_allowed_class(instance) else None
  else:
    typ = _listed_type(instance)
  if typ is None:
    return frozenset()
  if typ is tuple:
    return _ALLOWED_ATTRS[tuple] | _public_fields(type(instance))
  return _ALLOWED_ATTRS[typ]


def _is_allowed_call(call) -> bool:
  if issubclass(type(call), type):
    return _is_allowed_class(call)
  if not issubclass(type(call), BuiltinMethodType):
    if not (issubclass(type(call), MethodType) and issubclass(type(call.__func__), FunctionType)):
      return False
  name, instance = call.__name__, call.__self__
  # A method object can be built from any function, so the name must give back this method.
  return name in _allowed_attrs(instance) and getattr(instance, name) == call


def _bound_instance(call):
  instance = getattr(call, '__self__', None)
  # A class method is bound to its class, which was allowed with the call.
  return None if issubclass(type(instance), type) else instance


def _repacks_list(call) -> bool:
  is_list = _listed_type(getattr(call, '__self__', None)) is list
  return is_list and call.__name__ in _REPACKING_LIST_METHODS


def is_repacking(operator: type, left, right) -> bool:
  """True when the operator only joins or repeats lists or tuples, which reads nothing they hold."""
  kinds = (type(left), type(right))
  if operator is ast.Add:
    return kinds[0] is kinds[1] and (kinds[0] is list or kinds[0] is tuple)
  if operator is ast.Mult:
    return any(a is int and (b is list or b is tuple) for a, b in (kinds, kinds[::-1]))
  return False


def _is_builtin(call, names) -> bool:
  instance = getattr(call, '__self__', None)
  return (instance is _BUILTINS or instance is _BUILTINS.random) and call.__name__ in names


def raise_if_unlisted(*values, deep=False):
  """Raises unless each value is listed. A deep check also covers what the values hold."""
  unlisted = _find_unlisted(values, deep)
  if unlisted is not None:
    raise ValueError(f'Disallowed use of {_name_of(type(unlisted))}.')


def raise_if_blocked_call(call):
  """Raises unless the call is an allowed class, or a method allowed for its bound instance."""
  if not _is_allowed_call(call):
    raise ValueError(f'Disallowed call to {_name_of(type(call))}.')


def raise_if_blocked_args(call, args, kwargs):
  """Raises unless what the call reads is listed all the way down.

  That is its bound instance and its arguments. An argument may instead be a callback, whose
  bound instance then counts as an argument. A list method that only repacks reads neither its
  list nor the value it stores, and one that iterates an argument reads no further than that.
  """
  if _is_builtin(call, _INSPECTING_BUILTINS):
    return
  if _is_allowed_call(call) and _repacks_list(call):
    stored = _STORED_ARGUMENT_INDEX.get(call.__name__)
    read = [value for index, value in enumerate(args) if index != stored]
    raise_if_unlisted(*read, deep=call.__name__ not in _ITERATING_LIST_METHODS)
    return
  values = (*args, *kwargs.values())
  data = [value for value in values if not _is_allowed_call(value)]
  callbacks = [value for value in values if _is_allowed_call(value)]
  if _is_allowed_call(call):
    raise_if_unlisted_lookup(_bound_instance(call))
  raise_if_unlisted(*map(_bound_instance, callbacks), deep=True)
  raise_if_unlisted(*data, deep=not _is_builtin(call, _REPACKING_BUILTINS))
  if _is_builtin(call, ('choice',)):
    # Picking by position is a lookup when it is done in a dict.
    for value in data:
      raise_if_unlisted_keys(value)


_DICTS_WITH_LISTED_KEYS = {}


def raise_if_unlisted_keys(item):
  """Raises when a dict has a key that is not listed all the way down. A lookup compares keys."""
  if _listed_type(item) is not dict or _DICTS_WITH_LISTED_KEYS.get(id(item)) is item:
    return
  raise_if_unlisted(dict.keys(item), deep=True)
  if len(_DICTS_WITH_LISTED_KEYS) >= _MAX_DICTS_REMEMBERED:
    _DICTS_WITH_LISTED_KEYS.clear()
  _DICTS_WITH_LISTED_KEYS[id(item)] = item


def raise_if_unlisted_lookup(item):
  """Raises unless the item is listed all the way down. Of a dict, a lookup reads only the keys."""
  if _listed_type(item) is dict:
    raise_if_unlisted_keys(item)
  else:
    raise_if_unlisted(item, deep=True)


def raise_if_blocked_key(item, key):
  """Raises unless the item is listed and its key is listed all the way down."""
  raise_if_unlisted(item)
  raise_if_unlisted_keys(item)
  raise_if_unlisted(key, deep=True)


def get_safe_attr(instance, attr, default: Any = '___UNSET___'):
  """Returns a dict key's value or an allowed attribute, else the default or raises."""
  if issubclass(type(instance), dict) and attr in dict.keys(instance):
    return dict.get(instance, attr)
  if attr in _allowed_attrs(instance):
    return getattr(instance, attr)
  if default == '___UNSET___':
    raise ValueError(f'Disallowed access to "{attr}" on {_name_of(type(instance))}.')
  return default


# Series of regex checks for usage of a non-deterministic function. Using these is fine, but means
# the output can't be cached because it's either random, or is associated with another node that is
# not connected to ours (like looking up a node in the prompt). Using these means downstream nodes
# would always be run; that is fine for something like a final JSON output, but less so for a prompt
# text.
_NON_DETERMINISTIC_FUNCTION_CHECKS = [r'(?<!input_)(nodes?)\(',]

_OPERATORS = {
  # operator
  ast.Add: op.add,
  ast.Sub: op.sub,
  ast.Mult: op.mul,
  ast.MatMult: op.matmul,
  ast.Div: op.truediv,
  ast.Mod: op.mod,
  ast.Pow: op.pow,
  ast.RShift: op.rshift,
  ast.LShift: op.lshift,
  ast.BitOr: op.or_,
  ast.BitXor: op.xor,
  ast.BitAnd: op.and_,
  ast.FloorDiv: op.floordiv,
  # boolop
  ast.And: lambda a, b: a and b,
  ast.Or: lambda a, b: a or b,
  # unaryop
  ast.Invert: op.invert,
  ast.Not: lambda a: 0 if a else 1,
  ast.USub: op.neg,
  # cmpop
  ast.Eq: op.eq,
  ast.NotEq: op.ne,
  ast.Lt: op.lt,
  ast.LtE: op.le,
  ast.Gt: op.gt,
  ast.GtE: op.ge,
  ast.Is: op.is_,
  ast.IsNot: op.is_not,
  ast.In: lambda a, b: a in b,
  ast.NotIn: lambda a, b: a not in b,
}

_NODE_NAME = get_name("Power Puter")


def _update_code(code: str, unique_id: str, log=False):
  """Updates the code to either newer syntax or general cleaning."""

  # Change usage of `input_node` so the passed variable is a string, if it isn't. So, instead of
  # `input_node(a)` it needs to be `input_node('a')`
  code = re.sub(r'input_node\(([^\'"].*?)\)', r'input_node("\1")', code)

  # Update use of `random_int` to `random.int`
  srch = re.compile(r'random_int\(')
  if re.search(srch, code):
    if log:
      log_node_warn(
        _NODE_NAME, f"Power Puter node #{unique_id} should update to use the `random.int`"
        " built-in instead of `random_int`."
      )
    code = re.sub(srch, 'random.int(', code)

  # Update use of `random_choice` to `random.choice`
  srch = re.compile(r'random_choice\(')
  if re.search(srch, code):
    if log:
      log_node_warn(
        _NODE_NAME, f"Power Puter node #{unique_id} should update to use the `random.choice`"
        " built-in instead of `random_choice`."
      )
    code = re.sub(srch, 'random.choice(', code)
  return code


class RgthreePowerPuter:
  """A powerful node that can compute and evaluate expressions and output as various types."""

  NAME = _NODE_NAME
  CATEGORY = get_category()

  @classmethod
  def INPUT_TYPES(cls):  # pylint: disable = invalid-name, missing-function-docstring
    return {
      "required": {},
      "optional": FlexibleOptionalInputType(any_type),
      "hidden": {
        "unique_id": "UNIQUE_ID",
        "extra_pnginfo": "EXTRA_PNGINFO",
        "prompt": "PROMPT",
        "dynprompt": "DYNPROMPT"
      },
    }

  RETURN_TYPES = ByPassTypeTuple((any_type,))
  RETURN_NAMES = ByPassTypeTuple(("*",))
  FUNCTION = "main"

  @classmethod
  def IS_CHANGED(cls, **kwargs):
    """Forces a changed state if we could be unaware of data changes (like using `node()`)."""

    code = _update_code(kwargs['code'], unique_id=kwargs['unique_id'])
    # Strip string literals and comments.
    code = re.sub(r"'[^']+?'", "''", code)
    code = re.sub(r'"[^"]+?"', '""', code)
    code = re.sub(r'#.*\n', '\n', code)

    # If we have a non-deterministic function, then we'll always consider ourself changed since we
    # cannot be sure that the data would be the same (random, another unconnected node, etc).
    for check in _NON_DETERMINISTIC_FUNCTION_CHECKS:
      matches = re.search(check, code)
      if matches:
        log_node_warn(
          _NODE_NAME,
          f"Note, Power Puter (node #{kwargs['unique_id']}) cannot be cached b/c it's using a"
          f" non-deterministic function call. Matches function call for '{matches.group(1)}'."
        )
        return time.time()

    # Advanced checks.
    has_rand_seed = re.search(r'random\.seed\(', code)
    has_rand_int_or_choice = re.search(r'(?<!\.)(random\.(int|choice))\(', code)
    if has_rand_int_or_choice:
      if not has_rand_seed or has_rand_seed.span()[0] > has_rand_int_or_choice.span()[0]:
        log_node_warn(
          _NODE_NAME,
          f"Note, Power Puter (node #{kwargs['unique_id']}) cannot be cached b/c it's using a"
          " non-deterministic function call. Matches function call for"
          f" `{has_rand_int_or_choice.group(1)}`."
        )
        return time.time()
      if has_rand_seed:
        log_node_info(
          _NODE_NAME,
          f"Power Puter node #{kwargs['unique_id']} WILL be cached eventhough it's using"
          f" a non-deterministic random call `{has_rand_int_or_choice.group(1)}` because it also"
          f" calls `random.seed` first. NOTE: Please ensure that the seed value is deterministic."
        )

    return 42

  def main(self, **kwargs):
    """Does the nodes' work."""
    code = kwargs['code']
    unique_id = kwargs['unique_id']
    pnginfo = kwargs['extra_pnginfo']
    workflow = pnginfo["workflow"] if pnginfo and "workflow" in pnginfo else {"nodes": []}
    prompt = kwargs['prompt']
    dynprompt = kwargs['dynprompt']

    outputs = get_dict_value(kwargs, 'outputs.outputs', None)
    if not outputs:
      output = kwargs.get('output', None)
      if not output:
        output = 'STRING'
      outputs = [output]

    ctx = {}
    # Set variable names, defaulting to None instead of KeyErrors
    for c in list('abcdefghijklmnopqrstuvwxyz'):
      ctx[c] = kwargs[c] if c in kwargs else None

    code = _update_code(kwargs['code'], unique_id=kwargs['unique_id'], log=True)

    eva = _Puter(
      code=code,
      ctx=ctx,
      workflow=workflow,
      prompt=prompt,
      dynprompt=dynprompt,
      unique_id=unique_id
    )
    values = eva.execute()

    # Check if we have multiple outputs that the returned value is a tuple and raise if not.
    if len(outputs) > 1 and not isinstance(values, tuple):
      t = re.sub(r'^<[a-z]*\s(.*?)>$', r'\1', str(type(values)))
      msg = (
        f"When using multiple node outputs, the value from the code should be a 'tuple' with the"
        f" number of items equal to the number of outputs. But value from code was of type {t}."
      )
      log_node_error(_NODE_NAME, f'{msg}\n')
      raise ValueError(msg)

    if len(outputs) == 1:
      values = (values,)

    if len(values) > len(outputs):
      log_node_warn(
        _NODE_NAME,
        f"Expected value from code to be tuple with {len(outputs)} items, but value from code had"
        f" {len(values)} items. Extra values will be dropped."
      )
    elif len(values) < len(outputs):
      log_node_warn(
        _NODE_NAME,
        f"Expected value from code to be tuple with {len(outputs)} items, but value from code had"
        f" {len(values)} items. Extra outputs will be null."
      )

    # Now, we'll go over out return tuple, and cast as the output types.
    response = []
    for i, output in enumerate(outputs):
      value = values[i] if len(values) > i else None
      if value is not None:
        if output == 'INT':
          value = int(value)
        elif output == 'FLOAT':
          value = float(value)
        # Accidentally defined "BOOL" when should have been "BOOLEAN."
        # TODO: Can prob get rid of BOOl after a bit when UIs would be updated from sending
        # BOOL incorrectly.
        elif output in ('BOOL', 'BOOLEAN'):
          value = bool(value)
        elif output == 'STRING':
          if isinstance(value, (dict, list)):
            value = json.dumps(value, indent=2)
          else:
            value = str(value)
        elif output == '*':
          # Do nothing, the output will be passed as-is. This could be anything and it's up to the
          # user to control the intended output, like passing through an input value, etc.
          pass
      response.append(value)
    return tuple(response)


class _Puter:
  """The main computation evaluator, using ast.parse the code.

  See https://www.basicexamples.com/example/python/ast for examples.
  """

  def __init__(self, *, code: str, ctx: dict[str, Any], workflow, prompt, dynprompt, unique_id):
    ctx = ctx or {}
    self._ctx = {**ctx}
    self._code = code
    self._workflow = workflow
    self._prompt = prompt
    self._unique_id = unique_id
    self._dynprompt = dynprompt
    # These are now expanded lazily when needed.
    self._prompt_nodes = None
    self._prompt_node = None

  def execute(self, code=Optional[str]) -> Any:
    """Evaluates a the code block."""

    # Always store random state and initialize a new seed. We'll restore the state later.
    initial_random_state = random.getstate()
    random.seed(datetime.datetime.now().timestamp())
    last_value = None
    try:
      code = code or self._code
      node = ast.parse(self._code)
      ctx = {**self._ctx}
      for body in node.body:
        last_value = self._eval_statement(body, ctx)
        # If we got a return, then that's it folks.
        if isinstance(body, ast.Return):
          break
    except:
      random.setstate(initial_random_state)
      raise
    finally:
      _DICTS_WITH_LISTED_KEYS.clear()
    random.setstate(initial_random_state)
    return last_value

  def _get_prompt_nodes(self):
    """Expands the prompt nodes lazily from the dynamic prompt.

    https://github.com/comfyanonymous/ComfyUI/blob/fc657f471a29d07696ca16b566000e8e555d67d1/comfy_execution/graph.py#L22
    """
    if self._prompt_nodes is None:
      self._prompt_nodes = []
      if self._dynprompt:
        all_ids = self._dynprompt.all_node_ids()
        self._prompt_nodes = [{'id': k} | {**self._dynprompt.get_node(k)} for k in all_ids]
    return self._prompt_nodes

  def _get_prompt_node(self):
    if self._prompt_nodes is None:
      self._prompt_node = [n for n in self._get_prompt_nodes() if n['id'] == self._unique_id][0]
    return self._prompt_node

  def _get_nodes(self, node_id: Union[int, str, re.Pattern, None] = None) -> list[Any]:
    """Get a list of the nodes that match the node_id, or all the nodes in the prompt."""
    return copy.deepcopy(self._find_nodes(node_id))

  def _find_nodes(self, node_id: Union[int, str, re.Pattern, None] = None) -> list[Any]:
    nodes = self._get_prompt_nodes().copy()
    if not node_id:
      return nodes

    if isinstance(node_id, re.Pattern):
      found = [n for n in nodes if re.search(node_id, get_dict_value(n, '_meta.title', ''))]
    else:
      node_id = str(node_id)
      found = None
      if re.match(r'\d+$', node_id):
        found = [n for n in nodes if node_id == n['id']]
      if not found:
        found = [n for n in nodes if node_id == get_dict_value(n, '_meta.title', '')]
    return found

  def _get_node(self, node_id: Union[int, str, re.Pattern, None] = None) -> Union[Any, None]:
    """Returns a prompt-node from the hidden prompt."""
    if node_id is None:
      return copy.deepcopy(self._get_prompt_node())
    nodes = self._find_nodes(node_id)
    if nodes and len(nodes) > 1:
      log_node_warn(_NODE_NAME, f"More than one node found for '{node_id}'. Returning first.")
    return copy.deepcopy(nodes[0]) if nodes else None

  def _get_input_node(self, input_name, node=None):
    """Gets the (non-muted) node of an input connection from a node (default to the power puter)."""
    node = node if node else self._get_prompt_node()
    try:
      connected_node_id = node['inputs'][input_name][0]
      found = [n for n in self._get_prompt_nodes() if n['id'] == connected_node_id][0]
      return copy.deepcopy(found)
    except (TypeError, IndexError, KeyError):
      log_node_warn(_NODE_NAME, f'No input node found for "{input_name}". ')
    return None

  def _eval_statement(self, stmt: ast.AST, ctx: dict, prev_stmt: Union[ast.AST, None] = None):
    """Evaluates an ast.stmt."""

    if '__returned__' in ctx:
      return ctx['__returned__']

    # print('\n\n----: _eval_statement')
    # print(type(stmt))
    # print(ctx)

    if isinstance(stmt, (ast.FormattedValue, ast.Expr)):
      return self._eval_statement(stmt.value, ctx=ctx)

    if isinstance(stmt, AstNumConstantClasses):
      return stmt.n if hasattr(stmt, "n") else stmt.value

    if isinstance(stmt, ast.BinOp):
      left = self._eval_statement(stmt.left, ctx=ctx)
      right = self._eval_statement(stmt.right, ctx=ctx)
      if not is_repacking(type(stmt.op), left, right):
        raise_if_unlisted(left, right, deep=True)
      return _OPERATORS[type(stmt.op)](left, right)

    if isinstance(stmt, ast.BoolOp):
      is_and = isinstance(stmt.op, ast.And)
      is_or = isinstance(stmt.op, ast.Or)
      stmt_value_eval = None
      for stmt_value in stmt.values:
        stmt_value_eval = self._eval_statement(stmt_value, ctx=ctx)
        # If we're an and operator and have a falsyt value, then we stop and return. Likewise, if
        # we're an or operator and have a truthy value, we can stop and return.
        if (is_and and not stmt_value_eval) or (is_or and stmt_value_eval):
          return stmt_value_eval
      # Always return the last if we made it here w/o success.
      return stmt_value_eval

    if isinstance(stmt, ast.UnaryOp):
      operand = self._eval_statement(stmt.operand, ctx=ctx)
      if not isinstance(stmt.op, ast.Not):
        raise_if_unlisted(operand, deep=True)
      return _OPERATORS[type(stmt.op)](operand)

    if isinstance(stmt, ast.Subscript):
      item = self._eval_statement(stmt.value, ctx=ctx)
      key = self._eval_statement(stmt.slice, ctx=ctx)
      raise_if_blocked_key(item, key)
      if isinstance(item, dict) and key not in item:
        return None
      return item[key]

    if isinstance(stmt, ast.Attribute):
      item = self._eval_statement(stmt.value, ctx=ctx)
      attr = stmt.attr
      raise_if_unlisted_keys(item)
      try:
        val = get_safe_attr(item, attr)
      except ValueError:
        # Don't throw on trying to access a key on a dict, just return None.
        if issubclass(type(item), dict):
          val = None
          # Check that this dict in particular is data returned by a `node()` builtin by looking
          # for the class_type and matching that against any functions for the node class_type in
          # the power_puter_builtins.
          class_type = get_dict_value(item, "class_type", None)
          # pylint: disable-next=unidiomatic-typecheck
          if type(class_type) is str:
            class_wrapper = get_safe_attr(_BUILTINS, class_type, None)
            if class_wrapper is not None:
              val = get_safe_attr(class_wrapper, attr, None)
        else:
          raise
      # If our previous statement was a call, return the reference and instance back to the astCall
      # handler.
      if isinstance(prev_stmt, ast.Call) and val is not None:
        return (val, item)
      return val

    if isinstance(stmt, (ast.List, ast.Tuple)):
      value = []
      for elt in stmt.elts:
        value.append(self._eval_statement(elt, ctx=ctx))
      return tuple(value) if isinstance(stmt, ast.Tuple) else value

    if isinstance(stmt, ast.Dict):
      the_dict = {}
      if stmt.keys:
        if len(stmt.keys) != len(stmt.values):
          raise ValueError('Expected same number of keys as values for dict.')
        for i, k in enumerate(stmt.keys):
          item_key = self._eval_statement(k, ctx=ctx)
          raise_if_unlisted(item_key, deep=True)
          item_value = self._eval_statement(stmt.values[i], ctx=ctx)
          the_dict[item_key] = item_value
      return the_dict

    # f-strings: https://www.basicexamples.com/example/python/ast-JoinedStr
    # Note, this will str() all evaluated items in the fstrings, and doesn't handle f-string
    # directives, like padding, etc.
    if isinstance(stmt, ast.JoinedStr):
      vals = [str(self._eval_statement(v, ctx=ctx)) for v in stmt.values]
      val = ''.join(vals)
      return val

    if isinstance(stmt, ast.Slice):
      if not stmt.lower or not stmt.upper:
        raise ValueError('Unhandled Slice w/o lower or upper.')
      slice_lower = self._eval_statement(stmt.lower, ctx=ctx)
      slice_upper = self._eval_statement(stmt.upper, ctx=ctx)
      if stmt.step:
        slice_step = self._eval_statement(stmt.step, ctx=ctx)
        return slice(slice_lower, slice_upper, slice_step)
      return slice(slice_lower, slice_upper)

    if isinstance(stmt, ast.Name):
      if stmt.id in ctx:
        val = ctx[stmt.id]
        return val
      val = get_safe_attr(_BUILTINS, stmt.id, None)
      if val is not None:
        return val
      raise NameError(f"Name not found: {stmt.id}")

    if isinstance(stmt, ast.For):
      for_iter = self._eval_statement(stmt.iter, ctx=ctx)
      raise_if_unlisted(for_iter)
      for item in for_iter:
        # Set the for var(s)
        if isinstance(stmt.target, ast.Name):
          ctx[stmt.target.id] = item
        elif isinstance(stmt.target, ast.Tuple):  # dict, like `for k, v in d.entries()`
          raise_if_unlisted(item)
          raise_if_unlisted_keys(item)
          for i, elt in enumerate(stmt.target.elts):
            ctx[elt.id] = item[i]
        bodies = stmt.body if isinstance(stmt.body, list) else [stmt.body]
        breaked = False
        for body in bodies:
          # Catch any breaks or continues and handle inside the loop normally.
          try:
            value = self._eval_statement(body, ctx=ctx)
          except (LoopBreak, LoopContinue) as e:
            breaked = isinstance(e, LoopBreak)
            break
        if breaked:
          break
      return None

    if isinstance(stmt, ast.While):
      while self._eval_statement(stmt.test, ctx=ctx):
        bodies = stmt.body if isinstance(stmt.body, list) else [stmt.body]
        breaked = False
        for body in bodies:
          # Catch any breaks or continues and handle inside the loop normally.
          try:
            value = self._eval_statement(body, ctx=ctx)
          except (LoopBreak, LoopContinue) as e:
            breaked = isinstance(e, LoopBreak)
            break
        if breaked:
          break
      return None

    if isinstance(stmt, ast.ListComp):
      # Like: [v.lora for name, v in node(19).inputs.items() if name.startswith('lora_')]
      # Like: [v.lower() for v in lora_list]
      # Like: [v for v in l if v.startswith('B')]
      # Like: [v.lower() for v in l if v.startswith('B') or v.startswith('F')]
      # ---
      # Like: [l for n in nodes(re('Loras')).values() if (l := n.loras)]
      final_list = []

      gen_ctx = {**ctx}

      generators = [*stmt.generators]

      def handle_gen(generators: list[ast.comprehension]):
        gen = generators.pop(0)
        if isinstance(gen.target, ast.Name):
          gen_ctx[gen.target.id] = None
        elif isinstance(gen.target, ast.Tuple):  # dict, like `for k, v in d.entries()`
          for elt in gen.target.elts:
            gen_ctx[elt.id] = None
        else:
          raise ValueError('Na')

        gen_iters = None
        # A call, like my_dct.items(), or a named ctx list
        if isinstance(gen.iter, ast.Call):
          gen_iters = self._eval_statement(gen.iter, ctx=gen_ctx)
        elif isinstance(gen.iter, (ast.Name, ast.Attribute, ast.List, ast.Tuple)):
          gen_iters = self._eval_statement(gen.iter, ctx=gen_ctx)

        raise_if_unlisted(gen_iters)
        if not isinstance(gen_iters, Iterable):
          raise ValueError('No iteraors found for list comprehension')

        for gen_iter in gen_iters:
          if_ctx = {**gen_ctx}
          if isinstance(gen.target, ast.Tuple):  # dict, like `for k, v in d.entries()`
            raise_if_unlisted(gen_iter)
            raise_if_unlisted_keys(gen_iter)
            for i, elt in enumerate(gen.target.elts):
              if_ctx[elt.id] = gen_iter[i]
          else:
            if_ctx[gen.target.id] = gen_iter
          good = True
          for ifcall in gen.ifs:
            if not self._eval_statement(ifcall, ctx=if_ctx):
              good = False
              break
          if not good:
            continue
          gen_ctx.update(if_ctx)
          if len(generators):
            handle_gen(generators)
          else:
            final_list.append(self._eval_statement(stmt.elt, gen_ctx))
        generators.insert(0, gen)

      handle_gen(generators)
      return final_list

    if isinstance(stmt, ast.Call):
      check_call = True
      call = None
      instance = None
      if isinstance(stmt.func, ast.Attribute):
        call = self._eval_statement(stmt.func, prev_stmt=stmt, ctx=ctx)
        if call is None:
          raise ValueError(f'No call for ast.Call {stmt.func}')
        call, instance = call

      name = ''
      if isinstance(stmt.func, ast.Name):
        name = stmt.func.id
        builtin = get_safe_attr(_BUILTINS, name, None)
        if builtin is not None:
          call = builtin

      # Handle special power_puter (self) calls.
      if issubclass(type(call), str) and call.startswith('power_puter.'):
        if call == 'power_puter._get_node':
          call = self._get_node
          check_call = False  # Skip check, we know the prefixed call.
        elif call == 'power_puter._get_nodes':
          call = self._get_nodes
          check_call = False  # Skip check, we know the prefixed call.
        elif call == 'power_puter._get_input_node':
          call = self._get_input_node
          check_call = False  # Skip check, we know the prefixed call.

      if call is None:
        raise ValueError(f'No call for ast.Call {name}')
      if check_call:
        raise_if_blocked_call(call)

      args = []
      if getattr(call, '_power_puter_provide_attribute_instance', False):
        args.append(instance)
      for arg in stmt.args:
        args.append(self._eval_statement(arg, ctx=ctx))
      kwargs = {}
      for kwarg in stmt.keywords:
        kwargs[kwarg.arg] = self._eval_statement(kwarg.value, ctx=ctx)
      raise_if_blocked_args(call, args, kwargs)
      return call(*args, **kwargs)

    if isinstance(stmt, ast.Compare):
      l = self._eval_statement(stmt.left, ctx=ctx)
      r = self._eval_statement(stmt.comparators[0], ctx=ctx)
      # Asking whether a value equals None is asking whether it is None, which no value decides.
      if (l is None or r is None) and isinstance(stmt.ops[0], (ast.Eq, ast.NotEq)):
        return int((l is r) == isinstance(stmt.ops[0], ast.Eq))
      if isinstance(stmt.ops[0], ast.In):
        raise_if_unlisted(l, deep=True)
        raise_if_unlisted_lookup(r)
      elif not isinstance(stmt.ops[0], (ast.Is, ast.IsNot)):
        raise_if_unlisted(l, r, deep=True)
      if isinstance(stmt.ops[0], ast.Eq):
        return 1 if l == r else 0
      if isinstance(stmt.ops[0], ast.NotEq):
        return 1 if l != r else 0
      if isinstance(stmt.ops[0], ast.Gt):
        return 1 if l > r else 0
      if isinstance(stmt.ops[0], ast.GtE):
        return 1 if l >= r else 0
      if isinstance(stmt.ops[0], ast.Lt):
        return 1 if l < r else 0
      if isinstance(stmt.ops[0], ast.LtE):
        return 1 if l <= r else 0
      if isinstance(stmt.ops[0], ast.In):
        return 1 if l in r else 0
      if isinstance(stmt.ops[0], ast.Is):
        return 1 if l is r else 0
      if isinstance(stmt.ops[0], ast.IsNot):
        return 1 if l is not r else 0
      raise NotImplementedError("Operator " + stmt.ops[0].__class__.__name__ + " not supported.")

    if isinstance(stmt, (ast.If, ast.IfExp)):
      value = self._eval_statement(stmt.test, ctx=ctx)
      if value:
        # ast.If is a list, ast.IfExp is an object.
        bodies = stmt.body if isinstance(stmt.body, list) else [stmt.body]
        for body in bodies:
          value = self._eval_statement(body, ctx=ctx)
      elif stmt.orelse:
        # ast.If is a list, ast.IfExp is an object. TBH, I don't know why the If is a list, it's
        # only ever one item AFAICT.
        orelses = stmt.orelse if isinstance(stmt.orelse, list) else [stmt.orelse]
        for orelse in orelses:
          value = self._eval_statement(orelse, ctx=ctx)
      return value

    # Assign a variable and add it to our ctx.
    if isinstance(stmt, (ast.Assign, ast.AugAssign)):
      if isinstance(stmt, ast.AugAssign):
        left = self._eval_statement(stmt.target, ctx=ctx)
        right = self._eval_statement(stmt.value, ctx=ctx)
        if not is_repacking(type(stmt.op), left, right):
          raise_if_unlisted(left, right, deep=True)
        value = _OPERATORS[type(stmt.op)](left, right)
        target = stmt.target
      else:
        value = self._eval_statement(stmt.value, ctx=ctx)
        if len(stmt.targets) != 1:
          raise ValueError('Expected length of assign targets to be 1')
        target = stmt.targets[0]

      if isinstance(target, ast.Tuple):  # like `a, z = (1,2)` (ast.Assign only)
        raise_if_unlisted(value)
        raise_if_unlisted_keys(value)
        for i, elt in enumerate(target.elts):
          ctx[elt.id] = value[i]
      elif isinstance(target, ast.Name):  # like `a = 1``
        ctx[target.id] = value
      elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):  # `a[0] = 1`
        item = ctx[target.value.id]
        key = self._eval_statement(target.slice, ctx=ctx)
        raise_if_blocked_key(item, key)
        if _listed_type(item) not in (list, dict) or _listed_type(key) is slice:
          raise_if_unlisted(value, deep=True)
        item[key] = value
      else:
        raise ValueError('Unhandled target type for Assign.')
      return value

    # For assigning a var in a list comprehension.
    # Like [name for node in node_list if (name := node.name)]
    if isinstance(stmt, ast.NamedExpr):
      value = self._eval_statement(stmt.value, ctx=ctx)
      ctx[stmt.target.id] = value
      return value

    if isinstance(stmt, ast.Return):
      if stmt.value is None:
        value = None
      else:
        value = self._eval_statement(stmt.value, ctx=ctx)
      # Mark that we have a return value, as we may be deeper in evaluation, like going through an
      # if condition's body.
      ctx['__returned__'] = value
      return value

    # Raise an error for break or continue, which should be caught and handled inside of loops,
    # otherwise the error will be raised (which is desired when used outside of a loop).
    if isinstance(stmt, ast.Break):
      raise LoopBreak()
    if isinstance(stmt, ast.Continue):
      raise LoopContinue()

    # Literally nothing.
    if isinstance(stmt, ast.Pass):
      return None

    raise TypeError(stmt)
