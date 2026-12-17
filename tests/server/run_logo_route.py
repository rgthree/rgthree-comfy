"""Checks which `cssClass` values the logo route puts into the SVG it returns.

  python tests/server/run_logo_route.py

Exits 1 when a value made of class-name characters is left out, or any other value is put in.
"""

import asyncio
import importlib
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'power_puter'))
import harness  # pylint: disable=wrong-import-position

SVG = '<svg xmlns="http://www.w3.org/2000/svg"><path fill="{fg}"/></svg>'

CASES = [
  ('rgthree-logo', True),
  ('a b', True),
  ('a_b-1', True),
  ('', False),
  ('a.b', False),
  ('a"b', False),
  ('ab\n', False),
  ('ünï', False),
]


async def _logo_svg():
  return SVG


async def run(routes_config, css_class):
  """Returns the opening tag of the SVG the route returns for a `cssClass` value."""
  request = SimpleNamespace(rel_url=SimpleNamespace(query={'cssClass': css_class}))
  response = await routes_config.get_logo(request)
  return response.text[:response.text.index('>') + 1]


def main():
  """Runs every case and reports the ones the route got wrong."""
  harness.load()
  routes_config = importlib.import_module('rgthree_py.server.routes_config')
  routes_config.get_logo_svg = _logo_svg
  failures = []
  for css_class, inserted in CASES:
    tag = asyncio.run(run(routes_config, css_class))
    expected = SVG[:SVG.index('>') + 1]
    if inserted:
      expected = expected.replace('<svg', f'<svg class="{css_class}"')
    if tag != expected:
      failures.append((css_class, expected, tag))
  print(f'{len(CASES)} cases: {len(CASES) - len(failures)} passed, {len(failures)} failed')
  for css_class, expected, tag in failures:
    print(f'\n  cssClass: {css_class!r}\n  expected: {expected}\n  got:      {tag}')
  return 1 if failures else 0


if __name__ == '__main__':
  sys.exit(main())
