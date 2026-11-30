## What and why


## Checks

- [ ] Every path in the changed feature's `change` list in `docs/features.toml` is touched, or says why not.
- [ ] Shipped files changed: the version in `.claude-plugin/plugin.json` is raised.
- [ ] Feature tests run locally (`claude plugin test .` and `python window/test_*.py`).
- [ ] Each new test was seen failing before the fix. Record only a failure you actually saw; if you could not run the test against the unfixed code, say so here.

## The perfection loop

If this fixes a defect that came from copying an example, is the example or its recipe fixed in
this pull request?
