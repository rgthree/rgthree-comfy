"""Checks that the Power Puter still gives the results recorded in baseline.json.

  python tests/power_puter/run_regression.py            compare this checkout with the baseline
  python tests/power_puter/run_regression.py --update   record this checkout as the new baseline

Exits 1 when a case that returned a value in the baseline now raises or returns something else,
or when a case that raised in the baseline now returns a value.
"""

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import harness  # pylint: disable=wrong-import-position


def category(base, new):
  """Names how a case's outcome differs from the baseline."""
  if base['ok'] and new['ok']:
    return 'same' if base['value'] == new['value'] else 'changed-value'
  if base['ok']:
    return 'REGRESSION'
  if new['ok']:
    return 'now-works'
  return 'same-error' if base['error'] == new['error'] else 'error-type-changed'


def meets_expectation(case, result):
  """Checks the displayed output that upstream's own test asserts, when the case has one."""
  expect, mode = case.get('expect'), case.get('expect_mode')
  if expect is None:
    return None
  if mode == 'error' or not result['ok']:
    return (mode == 'error') == (not result['ok'])
  text = result['text'][0]
  checks = {
    'json': lambda: json.loads(text) == json.loads(expect),
    'regex': lambda: re.search(expect, text) is not None,
    'oneof': lambda: text in expect,
  }
  return checks.get(mode, lambda: text == expect)()


def main():
  """Runs every case and reports how it compares with the baseline."""
  cases = json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))
  node_class = harness.load()
  results = {case['id']: harness.run_case(node_class, case) for case in cases}

  if '--update' in sys.argv:
    baseline = {cid: {k: v for k, v in r.items() if k != 'text'} for cid, r in results.items()}
    (HERE / 'baseline.json').write_text(json.dumps(baseline, indent=1) + '\n', encoding='utf-8')
    print(f'Recorded {len(baseline)} cases in baseline.json.')
    return 0

  baseline = json.loads((HERE / 'baseline.json').read_text(encoding='utf-8'))
  counts, failures = {}, []
  for case in cases:
    cat = category(baseline[case['id']], results[case['id']])
    counts[cat] = counts.get(cat, 0) + 1
    if cat in ('REGRESSION', 'changed-value', 'now-works'):
      failures.append((cat, case))
  print(f'{len(cases)} cases: ' + ', '.join(f'{k}={v}' for k, v in sorted(counts.items())))
  checks = [meets_expectation(case, results[case['id']]) for case in cases]
  print(f'upstream expectations: {checks.count(True)} met, {checks.count(False)} not met')
  for cat, case in failures:
    base, new = baseline[case['id']], results[case['id']]
    code = case['code'][:160].replace('\n', ' / ')
    print(f"\n[{cat}] {case['id']} from {case['source']}\n  code: {code}")
    print(f"  baseline: {base.get('value') or base['error']}")
    print(f"  now:      {new.get('value') or new['error']}")
  return 1 if failures else 0


if __name__ == '__main__':
  sys.exit(main())
