# Conventions

## Guards (added after a mistake repeated)
- Report a test, build or fix as passing only after running it in the same task; quote the command and its result, and write "Not verified:" otherwise.
- Before calling UI work done, render it in the browser at 390px and 1280px and check overflow, clipped text, overlap and contrast.
- Do not judge phone overflow by eye from a screenshot. A table inside a `.table-scroll` is clipped at the card edge by design; page overflow shows as content past the card border. Measure it (find the card's border columns and the maximum ink x in the PNG) before claiming either.
- The built-in browser tool cannot load this app here: the egress proxy answers `preview-check.vercel.run:3000` with 403. Verify with `browser_pane` against `http://127.0.0.1:3000` and say which browser was used.
- Fix overflow, clipped text, overlap and low contrast that the browser check reports before calling UI work done.
- Never hand-edit a number in `README.md` or `docs/`: every table is generated from `public/data/run.json` by `scripts/docs_numbers.py`, and `docs/reference/cli.md` from `--help` by `scripts/docs_reference.py`. After a rebuild run both with `--write`; `--check` fails CI on drift.
- `npm run build` needs the preview stopped first: kill the process on port 3000, `rm -rf .next`, build, then restart with the preview tool.

## Grid tracks that hold inputs need minmax(0, 1fr)
A `1fr` track is sized by min-content, and an `<input>` min-content is about 190px, so
`grid-template-columns: 1fr 1fr` inside a fixed column overflows: on `/audit` the second judge
input ran to x=1315 in a 1280 viewport, past the card border at 1259. Use
`repeat(2, minmax(0, 1fr))` plus `min-width: 0` (and `width: 100%`) on the control, then measure the
borders in the screenshot to prove both inputs sit inside the card.

## A full-page screenshot lazy-loads nothing below the fold
`app/audit/page.tsx` marks sheet thumbnails `loading="lazy"`. A full-page capture at 1280 showed
empty image boxes for the later rows; scrolling those rows into view rendered them normally, with no
failed requests. Scroll first, then judge whether an image is missing.
