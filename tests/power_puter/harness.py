"""Runs Power Puter cases against this checkout, with the ComfyUI modules it imports stubbed."""

# pylint: disable=too-few-public-methods

import contextlib
import copy
import importlib
import importlib.util
import io
import pathlib
import re
import sys
import types
from types import SimpleNamespace

import numpy as np
import torch

REPO = pathlib.Path(__file__).resolve().parents[2]


class _AnyName(list):
  def __contains__(self, _name):
    return True


class _ImageBatch:
  def batch(self, image1, image2):
    """Joins two image batches."""
    return (torch.cat((image1, image2), dim=0),)


class _LatentBatch:
  def batch(self, samples1, samples2):
    """Joins two latent batches."""
    return ({'samples': torch.cat((samples1['samples'], samples2['samples']), dim=0)},)


class _Routes:
  def __getattr__(self, _name):
    return lambda *_args, **_kwargs: (lambda func: func)


def load(repo=REPO):
  """Imports the Power Puter node class from a checkout of this repository."""

  def stub(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module

  stub(
    'folder_paths',
    get_filename_list=lambda _type: _AnyName(),
    get_full_path=lambda model_type, name: f'/models/{model_type}/{name}'
  )
  stub('nodes', LoraLoader=object, ImageBatch=_ImageBatch)
  stub('comfy_extras')
  stub('comfy_extras.nodes_latent', LatentBatch=_LatentBatch)
  stub('server', PromptServer=SimpleNamespace(instance=SimpleNamespace(routes=_Routes())))
  # Load `py/` under its own package name so it cannot collide with an installed `py` module.
  for name in [n for n in sys.modules if n == 'rgthree_py' or n.startswith('rgthree_py.')]:
    del sys.modules[name]
  package_dir = pathlib.Path(repo) / 'py'
  spec = importlib.util.spec_from_file_location(
    'rgthree_py', package_dir / '__init__.py', submodule_search_locations=[str(package_dir)]
  )
  package = importlib.util.module_from_spec(spec)
  sys.modules['rgthree_py'] = package
  spec.loader.exec_module(package)
  return importlib.import_module('rgthree_py.power_puter').RgthreePowerPuter


class Opaque:
  """Stands in for a value such as a MODEL, VAE or CLIP that the code can only pass along."""

  def __init__(self, kind, slot):
    self._kind, self._slot = kind, slot

  def __repr__(self):
    return f'<{self._kind} {self._slot}>'


def _tensor(shape):
  count = int(np.prod(shape))
  return (torch.arange(count, dtype=torch.float32) / max(count, 1)).reshape(shape)


def make_value(spec, slot):
  """Builds an input value from its spec."""
  if 'lit' in spec:
    return copy.deepcopy(spec['lit'])
  kind = spec['t']
  if kind in ('IMAGE', 'MASK', 'SIGMAS', 'TENSOR'):
    return _tensor(spec['shape'])
  if kind == 'LATENT':
    return {'samples': _tensor(spec['shape'])}
  if kind == 'CONDITIONING':
    return [[_tensor([1, 77, 768]), {'pooled_output': _tensor([1, 1280])}]]
  return Opaque(spec.get('name', kind), slot)


class _DynPrompt:
  def __init__(self, graph):
    self._nodes = {
      str(node['id']): {
        'class_type': node['class_type'],
        'inputs': copy.deepcopy(node.get('inputs', {})),
        '_meta': {'title': node.get('title') or node['class_type']},
      }
      for node in graph
    }

  def all_node_ids(self):
    """Returns the id of every node in the graph."""
    return list(self._nodes)

  def get_node(self, node_id):
    """Returns one node of the prompt itself, as ComfyUI does."""
    return self._nodes[node_id]


def normalize(value):
  """A stable, comparable description of an output value."""
  if isinstance(value, torch.Tensor):
    return f'tensor{tuple(value.shape)}/{value.dtype}/{float(value.double().sum()):.6g}'
  if isinstance(value, np.ndarray):
    return f'ndarray{value.shape}/{value.dtype}/{float(value.astype(np.float64).sum()):.6g}'
  if isinstance(value, Opaque):
    return repr(value)
  if isinstance(value, dict):
    return '{' + ', '.join(f'{k!r}: {normalize(v)}' for k, v in value.items()) + '}'
  if isinstance(value, (list, tuple)):
    body = ', '.join(normalize(v) for v in value)
    return f'[{body}]' if isinstance(value, list) else f'({body})'
  return repr(value)


_VOLATILE = re.compile(r'\bnow\(|strftime\(|\.today\(|datetime\.now\(|random_int|random_choice')


def is_volatile(code):
  """True when the result depends on the clock or on an unseeded random call."""
  if _VOLATILE.search(code):
    return True
  return bool(re.search(r'random\.(int|choice)\(', code)) and 'random.seed(' not in code


def run_code(node_class, case, inputs):
  """Runs a case's code through the node with its printing silenced and returns its outputs."""
  sink = io.StringIO()
  with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
    return node_class().main(
      code=case['code'],
      outputs={'outputs': case.get('outputs', ['*'])},
      unique_id=str(case.get('unique_id', '1')),
      extra_pnginfo={'workflow': {'nodes': []}},
      prompt={},
      dynprompt=_DynPrompt(case.get('graph', [])),
      **inputs
    )


def run_case(node_class, case):
  """Runs one case through the node and returns a comparable outcome."""
  inputs = {slot: make_value(spec, slot) for slot, spec in case.get('inputs', {}).items()}
  try:
    result = run_code(node_class, case, inputs)
  except Exception as e:  # pylint: disable=broad-except
    return {'ok': False, 'error': type(e).__name__}
  text = [str(v) for v in result]
  if is_volatile(case['code']):
    return {'ok': True, 'value': [type(v).__name__ for v in result], 'text': text}
  return {'ok': True, 'value': [normalize(v) for v in result], 'text': text}
