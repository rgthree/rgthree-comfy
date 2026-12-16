import json
import re
from aiohttp import web

from server import PromptServer

from ..pyproject import get_logo_svg
from .utils_server import is_param_truthy, get_param
from ..config import get_config, set_user_config, refresh_config

routes = PromptServer.instance.routes


@routes.get('/rgthree/config.js')
def api_get_user_config_file(request):
  """ Returns the user configuration as a javascript file. """
  data_str = json.dumps(get_config(), sort_keys=True, indent=2, separators=(",", ": "))
  text = f'export const rgthreeConfig = {data_str}'
  return web.Response(text=text, content_type='application/javascript')


@routes.get('/rgthree/api/config')
def api_get_user_config(request):
  """ Returns the user configuration. """
  if is_param_truthy(request, 'refresh'):
    refresh_config()
  return web.json_response(get_config())


@routes.post('/rgthree/api/config')
async def api_set_user_config(request):
  """ Returns the user configuration. """
  post = await request.post()
  data = json.loads(post.get("json"))
  set_user_config(data)
  return web.json_response({"status": "ok"})


@routes.get('/rgthree/logo.svg')
async def get_logo(request, as_markup=False):
  """ Returns the rgthree logo with color config. """
  bg = get_param(request, 'bg', 'transparent')
  fg = get_param(request, 'fg', '#111111')
  w = get_param(request, 'w')
  h = get_param(request, 'h')
  css_class = get_param(request, 'cssClass')
  svg = await get_logo_svg()
  # `str.format` raises on any stray `{` in the markup, which turns a cached
  # non-SVG response into a 500 for the whole route. Substitute the two
  # placeholders directly, and never serve non-SVG content.
  if '<svg' not in svg.lower():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"></svg>'
  color_pattern = r'^(transparent|#(?:[0-9a-fA-F]{3,4}){1,2})$'
  if re.match(color_pattern, bg):
    svg = svg.replace('{bg}', bg)
  if re.match(color_pattern, fg):
    svg = svg.replace('{fg}', fg)
  if w is not None:
    svg = re.sub(r'(<svg[^\>]*?)width="[^\"]+"', r'\1', svg)
    if str(w).isnumeric():
      svg = re.sub(r'<svg', f'<svg width="{w}"', svg)
  if h is not None:
    svg = re.sub(r'(<svg[^\>]*?)height="[^\"]+"', r'\1', svg)
    if str(h).isnumeric():
      svg = re.sub(r'<svg', f'<svg height="{h}"', svg)
  if css_class is not None and re.fullmatch(r'[a-zA-Z0-9_ -]+', css_class):
    svg = re.sub(r'<svg', f'<svg class="{css_class}"', svg)
  if as_markup:
    svg = re.sub(r'^.*?<svg', r'<svg', svg, flags=re.DOTALL)
  return web.Response(text=svg, content_type='image/svg+xml')


@routes.get('/rgthree/logo_markup.svg')
async def get_logo_markup(request):
  """ Returns the rgthree logo svg markup (no doctype) with options. """
  return await get_logo(request, as_markup=True)
