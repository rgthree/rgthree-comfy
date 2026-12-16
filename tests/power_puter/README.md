# Power Puter tests

Three scripts check the node and the logo route. They need `torch` and `numpy`, and they do not
need ComfyUI: `harness.py` stubs the ComfyUI modules the node imports. Each exits 1 on a failure.

```
python tests/power_puter/run_regression.py
python tests/power_puter/run_gates.py
python tests/server/run_logo_route.py
```

- `run_regression.py` checks that code people actually run in the node gives the same results as
  a recorded baseline.
- `run_gates.py` checks which values the code may use. It gives the node a stand-in for a value of
  a type it has no rules for. A refused case must raise before anything but a comparison, a hash,
  `len()`, `str()` or a truth test reaches the stand-in. A kept case must return its value, also
  without reaching into the stand-in.
- `tests/server/run_logo_route.py` checks which `cssClass` values the logo route puts into the SVG.

## Files

- `cases.json`: the regression cases. Each has the code, the output types, a spec for the inputs,
  the prompt graph when the code calls `node()`, `nodes()` or `input_node()`, and where the code
  came from.
- `baseline.json`: the outcome of every regression case at commit 274be26.
- `harness.py`: loads the node, builds the inputs and runs code through `RgthreePowerPuter.main`.

## Where the regression cases come from

| `origin` | Source |
| --- | --- |
| `upstream-test` | `src_web/comfyui/tests/power_puter_tests.ts` and `power_puter_builtins_tests.ts`, with the output those tests assert in `expect` |
| `upstream-doc` | README, the wiki page for the node, the node's help text, comments in `py/power_puter.py` |
| `workflow` | Public workflow files on GitHub and workflows attached to issues that contain the node |
| `issue` | Code posted in issues and pull requests of this repository |
| `tutorial`, `third-party-doc` | Guides and READMEs of other projects that show code for the node |

A `workflow` case takes its input types from the workflow's links and its values from the widgets
of the nodes that feed it. Long strings are replaced with a short sample. When an input's type is
unknown, the case is repeated with an int, a float, a string, a list, an image and a latent, so
some of those repeats raise on every version.

## Reading the regression result

```
295 cases: error-type-changed=5, same=231, same-error=59
upstream expectations: 97 met, 1 not met
```

- `same`: the case returns the baseline value.
- `same-error`, `error-type-changed`: the case raised in the baseline and still raises.
- `REGRESSION`, `changed-value`: the case returned a value in the baseline and now does not, or
  returns a different one. These fail the run.
- `now-works`: the case raised in the baseline and now returns a value. This fails the run too,
  because the node may have stopped refusing something.

Cases that read the clock or call `random` without a seed are compared by result type only.
`now('utc')` depends on the time zone data of the machine, so its expectation can be unmet.

## Changing the baseline

After a change that is meant to alter results, record the new outcomes and review the diff:

```
python tests/power_puter/run_regression.py --update
git diff tests/power_puter/baseline.json
```
