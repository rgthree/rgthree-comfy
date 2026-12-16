"""Builtins wrapper for the Power Puter."""

import builtins
import datetime
import math
import random
import re
import hashlib
import torch
from functools import wraps

from zoneinfo import ZoneInfo

from nodes import ImageBatch
from comfy_extras.nodes_latent import LatentBatch

from .power_lora_loader import RgthreePowerLoraLoader


def provide_attribute_instance(func):
  """Wraps a function setting _power_puter_provide_attribute_instance so the caller knows to pass
  the instance its called in through as the first positional argument.
  """

  @wraps(func)
  def wrapper(*args, **kwargs):
    return func(*args, **kwargs)

  wrapper._power_puter_provide_attribute_instance = True
  return wrapper


class PowerPuterBuiltins:
  """Exposes and wraps builtins made available to the power puter."""

  def __init__(self) -> None:
    self.node = 'power_puter._get_node'
    self.nodes = 'power_puter._get_nodes'
    self.input_node = 'power_puter._get_input_node'
    self.datetime = self._datetime()
    self.random = self._random()
    setattr(self, RgthreePowerLoraLoader.NAME, self.PowerLoraLoaderWrapper())

  class _random:
    """random namespace wrappers."""

    def int(self, min_val, max_val):
      return random.randint(min_val, max_val)

    def choice(self, items):
      return random.choice(items)

    def seed(self, val):
      return random.seed(val)

  class _datetime:
    """datetime namespace wrappers. TODO: Wrap entire module."""

    def __init__(self) -> None:
      self.MAXYEAR = datetime.MAXYEAR
      self.MINYEAR = datetime.MINYEAR
      self.date = datetime.date
      self.datetime = datetime.datetime
      self.time = datetime.time
      self.timedelta = datetime.timedelta
      self.timezone = datetime.timezone
      self.tzinfo = datetime.tzinfo

  class PowerLoraLoaderWrapper:
    """Power Lora Loader wrappers."""

    @provide_attribute_instance
    def loras(self, prompt_node):
      return RgthreePowerLoraLoader.get_enabled_loras_from_prompt_node(prompt_node)

    @provide_attribute_instance
    def triggers(self, prompt_node, max_each=1):
      return RgthreePowerLoraLoader.get_enabled_triggers_from_prompt_node(prompt_node, max_each)

  def round(self, number, ndigits=None):
    return builtins.round(number, ndigits)

  def ceil(self, number):
    return math.ceil(number)

  def floor(self, number):
    return math.floor(number)

  def sqrt(self, number):
    return math.sqrt(number)

  def min(self, *args, **kwargs):
    return builtins.min(*args, **kwargs)

  def max(self, *args, **kwargs):
    return builtins.max(*args, **kwargs)

  def re(self, pattern):
    return re.compile(pattern)

  def len(self, val):
    return builtins.len(val)

  def enumerate(self, val):
    return builtins.enumerate(val)

  def range(self, *args):
    return builtins.range(*args)

  def now(self, tz=None):
    tz = ZoneInfo(tz) if isinstance(tz, str) else None
    return datetime.datetime.now(tz)

  def strftime(self, f):
    return datetime.datetime.now().strftime(f)

  def int(self, v):
    return builtins.int(self.float(v))  # Case to float first, which allows decimal strings.

  def float(self, v):
    return builtins.float(v)

  def str(self, v):
    return builtins.str(v)

  def bool(self, v):
    return builtins.bool(v)

  def list(self, v=None):
    return builtins.list(v) if v is not None else builtins.list()

  def tuple(self, v=None):
    return builtins.tuple(v) if v is not None else builtins.tuple()

  def dir(self, v):
    return builtins.dir(v)

  def type(self, v):
    return self.str(builtins.type(v))

  def print(self, *args, sep=' ', end='\n', flush=False):
    return builtins.print(*args, sep=sep, end=end, flush=flush)

  def sha264(self, v):
    if isinstance(v, str):
      return hashlib.sha256(v.encode()).hexdigest()
    return None

  def purge_vram(self, purge_models=True):
    """Purges vram and, optionally, unloads models."""
    import gc
    gc.collect()
    if torch.cuda.is_available():
      torch.cuda.empty_cache()
      torch.cuda.ipc_collect()
    if purge_models:
      import comfy
      comfy.model_management.unload_all_models()
      comfy.model_management.soft_empty_cache()

  def batch(self, *args):
    """Batches multiple image or latents together."""

    def check_is_latent(item) -> bool:
      return isinstance(item, dict) and 'samples' in item

    args = list(args)
    result = args.pop(0)
    is_latent = check_is_latent(result)
    node = LatentBatch() if is_latent else ImageBatch()
    ref = getattr(node, 'batch', None)
    ref = ref if ref is not None else node.execute

    for arg in args:
      if is_latent != check_is_latent(arg):
        raise ValueError(
          f'batch() error: Expecting "{"LATENT" if is_latent else "IMAGE"}"'
          f' but got "{"IMAGE" if is_latent else "LATENT"}".'
        )
      result = ref(result, arg)[0]
    return result
