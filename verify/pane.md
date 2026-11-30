# Verify: pane

## Reach it

The mod's pane, rendered by the `ui.render` handler for the component `Pane` in
`hooks/register.tsx`, wherever the app shows a mod's pane (the code handles the placements `dock`
and `widget`). How a user opens it in the app is not written down anywhere in this repository.

## Drive it

```verify
log=$(mktemp)
claude plugin test . >"$log" 2>&1 || { cat "$log"; exit 1; }
grep -F "(pass) the count shows sessions that are working, archived ones left out" "$log"
```

It works when this exits 0. Nearly every test in `hooks/register.test.tsx` mounts the pane and
presses its buttons, so a failure there usually shows here too.

## Evidence

The `(pass)` line.

## Gotchas

- The widget placement shows 2 log lines, the dock 12; fewer lines is not a missing log.
- "Another session controls the bar" is shown in every session but the controller.
