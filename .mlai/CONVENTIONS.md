# Conventions

## Guards (added after a mistake repeated)
- Report a test, build or fix as passing only after running it in the same task; quote the command and its result, and write "Not verified:" otherwise.
- Before calling UI work done, render it in the browser at 390px and 1280px and check overflow, clipped text, overlap and contrast.
- Do not judge phone overflow by eye from a screenshot. A table inside a `.table-scroll` is clipped at the card edge by design; page overflow shows as content past the card border. Measure it (find the card's border columns and the maximum ink x in the PNG) before claiming either.
- The built-in browser tool cannot load this app here: the egress proxy answers `preview-check.vercel.run:3000` with 403. Verify with `browser_pane` against `http://127.0.0.1:3000` and say which browser was used.
- Fix overflow, clipped text, overlap and low contrast that the browser check reports before calling UI work done.
