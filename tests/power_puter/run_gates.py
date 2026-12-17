"""Checks which values Power Puter code may use, with a stand-in for a value it has no rules for.

  python tests/power_puter/run_gates.py

A refused case must raise the given error before anything but an inspection reaches the stand-in.
A kept case must return the given value, also without reaching into the stand-in. Exits 1 when a
case does neither.
"""

# pylint: disable=too-few-public-methods

import collections
import pathlib
import sys
from types import MethodType

import torch

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import harness  # pylint: disable=wrong-import-position


class Unlisted:
  """Stands in for a value of a type the node has no rules for, and records what reaches it.

  `len()`, `str()` and truth tests are inspections and are not recorded.
  """
  reached = []

  def __init__(self):
    self.public = 'public'
    self._hidden = 'hidden'

  def __repr__(self):
    return '<Unlisted>'

  def __len__(self):
    return 1

  def __getitem__(self, key):
    Unlisted.reached.append('__getitem__')
    if isinstance(key, int) and key > 0:
      raise IndexError(key)
    return 0


def _recorded(name, result):

  def method(_self, *_args, **_kwargs):
    Unlisted.reached.append(name)
    return iter([1]) if name == '__iter__' else result

  return method


for _name, _result in {
  '__iter__': None, '__contains__': True, '__call__': 0, '__index__': 1, '__int__': 1,
  '__float__': 1.0, '__add__': 0, '__radd__': 0, '__mul__': 0, '__rmul__': 0, '__mod__': 0,
  '__rmod__': 0, '__neg__': 0, '__array__': None, '__format__': '', 'method': 0, 'conjugate': 0,
  '__hash__': 0, '__eq__': False, '__lt__': False, '__gt__': False,
}.items():
  setattr(Unlisted, _name, _recorded(_name, _result))


class UnlistedDict(dict):
  """Stands in for a class the node has no rules for that extends a type it does."""

  def __init__(self):
    Unlisted.reached.append('UnlistedDict()')
    super().__init__()


class Disguised:
  """Stands in for a value that claims to be a string."""
  __class__ = str

  def startswith(self, _prefix):
    """Records that the claim was believed."""
    Unlisted.reached.append('startswith')
    return False


class Named:
  """Stands in for a callable that carries the name of a dict method."""

  @property
  def __name__(self):
    Unlisted.reached.append('__name__')
    return 'get'

  def __call__(self, *_args):
    Unlisted.reached.append('__call__')


def get(*_args):
  """Stands in for a function that carries the name of a dict method."""
  Unlisted.reached.append('get()')


class Recording(type):
  """A metaclass that records each hash, comparison and attribute read of its classes."""

  def __hash__(cls):
    Unlisted.reached.append('Recording.__hash__')
    return 0

  def __eq__(cls, other):
    Unlisted.reached.append('Recording.__eq__')
    return cls is other

  def __getattribute__(cls, name):
    Unlisted.reached.append(f'Recording.{name}')
    return type.__getattribute__(cls, name)


class Recorded(metaclass=Recording):
  """Stands in for a value whose class has a metaclass of its own."""


class Shaped(tuple, metaclass=Recording):
  """Stands in for a tuple whose class has a metaclass of its own."""
  __match_args__ = ('shown',)


class Odd(tuple):
  """Stands in for a tuple that declares its fields with something other than a tuple."""
  __match_args__ = Unlisted()  # pylint: disable=invalid-match-args-definition


class Asked(dict):
  """Stands in for a dict that answers `in` its own way."""

  def __contains__(self, key):
    Unlisted.reached.append('Asked.__contains__')
    return False


class Iterated(list):
  """Stands in for a list that iterates its own way."""

  def __iter__(self):
    Unlisted.reached.append('Iterated.__iter__')
    return iter(())


class Fields(tuple):
  """A tuple whose declared field starts with an underscore."""
  __match_args__ = ('_hidden', 'shown')
  _hidden = 'hidden'
  shown = 'shown'


def make_inputs():
  """Builds fresh inputs: `a` is the stand-in, the rest are values of listed types."""
  return {
    'a': Unlisted(),
    'b': b'ab',
    'c': UnlistedDict,
    'e': {Unlisted()},
    'g': MethodType(get, {}),
    'h': Recorded(),
    'j': Recorded,
    'k': {Unlisted(): 1},
    'l': Iterated([1]),
    'm': MethodType(Named(), {}),
    'o': Odd(),
    'p': Fields(),
    'q': Shaped(),
    's': Disguised(),
    't': torch.arange(4, dtype=torch.float32),
    'u': Asked(x=1),
    'v': collections.defaultdict(Unlisted()),
    'w': collections.OrderedDict({Unlisted(): 1}),
  }


GRAPH = [
  {'id': 1, 'class_type': 'Power Puter (rgthree)', 'inputs': {'a': ['2', 0]}},
  {'id': 2, 'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'one.safetensors'}},
]

CASES = [
  ('a.public', ValueError),
  ('a.method()', ValueError),
  ('f = a.method\n1', ValueError),
  ('p._hidden', ValueError),
  ('p.shown', "'shown'"),
  ('q.count(1)', '0'),
  ('o.count(1)', '0'),
  ('u.x', '1'),
  ("f = '{}'.format\n1", ValueError),
  ("f = '{}'.format_map\n1", ValueError),
  ('f = t.numpy().tofile\n1', ValueError),
  ('f = t.numpy().dump\n1', ValueError),
  ('f = t.numpy().resize\n1', ValueError),
  ('f = t.new\n1', ValueError),
  ('f = t.numpy().dtype.type(3).tofile\n1', ValueError),
  ('f = t.new_empty\n1', ValueError),
  ('f = t.new_empty_strided\n1', ValueError),
  ('f = t.resize_\n1', ValueError),
  ('f = t.resize_as_\n1', ValueError),
  ('f = t.sparse_resize_\n1', ValueError),
  ('f = t.resize_as_sparse_\n1', ValueError),
  ('f = t.set_\n1', ValueError),
  ('f = t.register_hook\n1', ValueError),
  ('f = t.register_post_accumulate_grad_hook\n1', ValueError),
  ('t.shape[0]', '4'),
  ("'a-b'.split('-')", "['a', 'b']"),
  ('datetime.date(2020, 1, 2).year', '2020'),
  ('a + 1', ValueError),
  ('1 + a', ValueError),
  ('-a', ValueError),
  ("'%d' % (a,)", ValueError),
  ('t.numpy() * [a]', ValueError),
  ("n = t.numpy().astype('O')\nn + 1", ValueError),
  ("'%d-%s' % (1, 'x')", "'1-x'"),
  ('[1] + [2]', '[1, 2]'),
  ('x = a\nx += 1', ValueError),
  ('x = t.numpy()\nx *= [a]', ValueError),
  ('[a] + [a]', '[<Unlisted>, <Unlisted>]'),
  ('(a,) + (1,)', '(<Unlisted>, 1)'),
  ('[a] * 2', '[<Unlisted>, <Unlisted>]'),
  ('x = [a]\nx += [1]\nx', '[<Unlisted>, 1]'),
  ('[a] + (1,)', ValueError),
  ('[a] * a', ValueError),
  ('[a] * 1.5', ValueError),
  ('h + 1', ValueError),
  ('[h] == [1]', ValueError),
  ('[(a,)] == [(1,)]', ValueError),
  ('0 in e', ValueError),
  ('[l] == [[1]]', '1'),
  ('t.add(j)', ValueError),
  ('j.x', ValueError),
  ('x = [h, j]\nx[0] is h', '1'),
  ('a[0]', ValueError),
  ('[1, 2][a]', ValueError),
  ('[1, 2, 3][a:2]', ValueError),
  ('t[[a]]', ValueError),
  ('x = t.numpy()\nx[0] = a', ValueError),
  ('x = [1, 2]\nx[a] = 1', ValueError),
  ('[a, 1][0]', '<Unlisted>'),
  ('{a: 1}', ValueError),
  ('{(a,): 1}', ValueError),
  ("{'k': a}['k']", '<Unlisted>'),
  ("{'k': a}.get('k')", '<Unlisted>'),
  ('k[1]', ValueError),
  ('k.x', ValueError),
  ('1 in k', ValueError),
  ('k.get(1)', ValueError),
  ('w[0]', ValueError),
  ('v[0]', 'None'),
  ('[k] == [1]', ValueError),
  ("{'k': a}.keys().mapping.get('k')", ValueError),
  ('x, y = k', ValueError),
  ('for x, y in [k]:\n  pass', ValueError),
  ('[y for x, y in [k]]', ValueError),
  ('random.choice(k)', ValueError),
  ("x = {'k': a}\nx.foo", 'None'),
  ("x = {'class_type': a}\nx.foo", 'None'),
  ('x = [a]\nx.append(1)\nx[0]', '<Unlisted>'),
  ('x = []\nx.append(a)\nx[0]', '<Unlisted>'),
  ('x = [1]\nx.insert(0, a)\nx[0]', '<Unlisted>'),
  ('x = []\nx.extend([a, a])\nlen(x)', '2'),
  ('x = []\nx.extend(a)', ValueError),
  ('x = [1]\nx.insert(a, 1)', ValueError),
  ('x = [1]\nx.pop(a)', ValueError),
  ('x = [a]\nx.index(1)', ValueError),
  ('x = [a]\nx.remove(1)', ValueError),
  ('x = [1, 2]\nx[0:1] = a', ValueError),
  ('x = [1]\nx[0] = a\nx[0]', '<Unlisted>'),
  ('t[1:3].shape[0]', '2'),
  ('for x in a:\n  pass', ValueError),
  ('[x for x in a]', ValueError),
  ('x, y = a', ValueError),
  ('for x, y in [a]:\n  pass', ValueError),
  ('[y for x, y in [a]]', ValueError),
  ('[x for x in [a, a]]', '[<Unlisted>, <Unlisted>]'),
  ('1 in a', ValueError),
  ('a in b', ValueError),
  ('t.numpy() == a', ValueError),
  ('a == a', ValueError),
  ("a == 'x'", ValueError),
  ('a in [a]', ValueError),
  ('a in [t.numpy()]', ValueError),
  ('[t.numpy()] == [a]', ValueError),
  ('a is a', '1'),
  ('a == None', '0'),
  ('a != None', '1'),
  ("'k' in {'k': a}", '1'),
  ('1 if a else 0', '1'),
  ('list(a)', ValueError),
  ('t.new_tensor([a])', ValueError),
  ('max([a], key=list)', ValueError),
  ('x = [a]\nx.sort(key=tuple)', ValueError),
  ('x = [a, t.numpy()]\nx.sort()', ValueError),
  ('x = [a]\nx.count(t.numpy())', ValueError),
  ('max([a], key=t.apply_)', ValueError),
  ('t.long().apply_([a].pop)', ValueError),
  ('max([1], key=[a].append)', ValueError),
  ('max([1, 2], key={1: a, 2: a}.get)', ValueError),
  ('x = [1, 2]\nx.sort(key={1: a, 2: a}.pop)', ValueError),
  ('min([1, 2], key={1: a, 2: a}.setdefault)', ValueError),
  ('t.long().apply_({0: a, 1: a, 2: a, 3: a}.get)', ValueError),
  ('max([1, 2], key={1: 5, 2: 3}.get)', '1'),
  ("x = nodes()[0]\nx['id'] = a\nnode('2').class_type", "'CheckpointLoaderSimple'"),
  ("x = nodes()[1]\nx['_meta'] = {'title': a}\nlen(nodes(re('Loader')))", '1'),
  ("x = node()\nx['inputs'] = a\ninput_node('a').id", "'2'"),
  ("input_node('a', a)", ValueError),
  ("x = node('2').inputs\nx['ckpt_name'] = 'two'\nnode('2').inputs.ckpt_name", "'one.safetensors'"),
  (
    "x = input_node('a').inputs\nx['ckpt_name'] = 'two'\nnode('2').inputs.ckpt_name",
    "'one.safetensors'"
  ),
  ('max(enumerate([a]), key=t.new_tensor)', ValueError),
  ("d = {'c': c}\nd.c()", ValueError),
  ("d = {'c': c}\nd.c.fromkeys([1])", ValueError),
  ("d = {'g': a}\nd.g()", ValueError),
  ("d = {'g': m}\nd.g(1)", ValueError),
  ("d = {'g': g}\nd.g(1)", ValueError),
  ("d = {'g': s}\nd.g()", ValueError),
  ("print('x', file=None)", TypeError),
  ("print('x', 'y', sep='-', end='')", 'None'),
  ('len(a)', '1'),
  ("f'{a}'", "'<Unlisted>'"),
  ('random.choice([a, a])', '<Unlisted>'),
  ('list((a, a))', '[<Unlisted>, <Unlisted>]'),
  ('[i for i, x in enumerate([a, a])]', '[0, 1]'),
  ("max(['aa', 'b'], key=len)", "'aa'"),
  ('t.numpy().dtype.type(3)', 'np.float32(3.0)'),
  ("', '.join({'k': 1}.keys())", "'k'"),
]


def run(node_class, code, inputs=None):
  """Runs the code as node 1 of the prompt and returns the error it raised or its value's repr."""
  inputs = inputs or make_inputs()
  case = {'code': code, 'graph': GRAPH, 'unique_id': 1}
  Unlisted.reached.clear()
  try:
    return repr(harness.run_code(node_class, case, inputs)[0])
  except Exception as e:  # pylint: disable=broad-except
    return type(e)


def check(node_class, code, expected, inputs=None):
  """Runs one case and returns it as a failure when it did not do what it must."""
  outcome = run(node_class, code, inputs)
  if outcome == expected and not Unlisted.reached:
    return []
  return [(code, expected, outcome, list(Unlisted.reached))]


def check_dict_changed_between_runs(node_class):
  """Checks that a dict which gains a key between two runs is looked at again in the second."""
  inputs = {'d': {'x': 1}}
  run(node_class, "d['x']", inputs)
  inputs['d'][Unlisted()] = 2
  return check(node_class, "d['x']", ValueError, inputs)


def main():
  """Runs every case and reports the ones that did not do what they must."""
  node_class = harness.load()
  results = [check(node_class, code, expected) for code, expected in CASES]
  results.append(check_dict_changed_between_runs(node_class))
  failures = [failure for result in results for failure in result]
  print(f'{len(results)} cases: {len(results) - len(failures)} passed, {len(failures)} failed')
  for code, expected, outcome, reached in failures:
    print(f"\n  code:     {code!r}\n  expected: {expected}\n  got:      {outcome}")
    if reached:
      print(f'  reached:  {reached}')
  return 1 if failures else 0


if __name__ == '__main__':
  sys.exit(main())
